# Servicing AIX alternate rootvg with Ansible (chroot)

As of 2026-11-30. Exported from the team's shared design doc.

## Summary

We update and patch an AIX alternate rootvg (`/alt_inst`) entirely from our Linux Ansible controller, with our own small collection `local.aix_chroot`. It runs any module (emgr, flrtvc, dnf, command) inside the chroot on the AIX host. **No IBM module is changed**, so upgrading `ibm.power_aix` never conflicts with our code.

There are two ways to use it:

- **A block of ordinary tasks** (`chroot_setup`): tasks are written exactly as for the live system, and everything in the block runs inside `/alt_inst`. No safety rules are enforced.
- **One guarded task** (`chroot_exec`): the module goes under `module:` and `args:`, and the plugin refuses or corrects anything unsafe in a chroot.

```yaml
- local.aix_chroot.chroot_setup:
    chroot_dir: /alt_inst
  register: alt

- vars:
    ansible_python_interpreter: "{{ alt.interpreter }}"
    ansible_pipelining: true
  block:
    - ibm.power_aix.emgr: { action: install, ifix_package: /mnt/fixes/libxml2_fix9/IJ55266sAa.250716.epkg.Z }

- local.aix_chroot.chroot_exec:
    chroot_dir: /alt_inst
    module: ibm.power_aix.emgr
    args: { action: list }
```

1. **Now:** install `local.aix_chroot` 1.2.0 on the controller and use [`playbooks/alt_disk_update_block.yml`](../playbooks/alt_disk_update_block.yml) or [`playbooks/alt_disk_update.yml`](../playbooks/alt_disk_update.yml).
2. **Upstream:** the alt_disk phase 2 bug (IBM issue 798) still needs fixing in `ibm.power_aix`. Until then the playbook runs phase 2 with `alt_disk_copy` directly.
3. **Optional:** IBM could later add chroot support to its own modules. We don't depend on it.

The controller-side `community.general.chroot` connection plugin is **not** an option: it runs `chroot` on the controller, not on the managed AIX host.

## Background

We update a clone of rootvg on a spare disk instead of the running system, then boot from it. `alt_disk_copy` splits that work into three phases. We do our own patching between phase 2 and phase 3:

| Phase | What `alt_disk_copy` does | What we add after it |
| --- | --- | --- |
| 1 | Creates `altinst_rootvg`, copies rootvg, mounts it at `/alt_inst` | Remove old ifixes inside the chroot |
| 2 | Runs installp (for example `update_all`) inside `/alt_inst` | Install ifixes, run flrtvc, `dnf update`, all inside the chroot |
| 3 | Runs bosboot, unmounts, sets the bootlist | Nothing: reboot onto the new disk when ready |

The manual version we run today:

```bash
alt_disk_copy -P 1 -d ${ALTDISK} -V
INUCLIENTS=1 chroot /alt_inst /usr/sbin/emgr -l
chroot /alt_inst /usr/sbin/emgr -r -L <label>
alt_disk_copy -P 2 -b "update_all" -I "acgXY" -l /mnt -d ${ALTDISK}
INUCLIENTS=1 chroot /alt_inst /usr/sbin/emgr -e /mnt/fixes/libxml2_fix9/IJ55266sAa.250716.epkg.Z
INUCLIENTS=1 chroot /alt_inst /opt/freeware/bin/dnf update
alt_disk_copy -P 3 -d ${ALTDISK} -V
```

`INUCLIENTS=1` tells AIX install tools that they are not changing the running system. For emgr this means it skips `bosboot`. That is safe only because phase 3 runs `bosboot` afterwards, so **all chroot work must happen before phase 3**.

## Upstream status (IBM issues 797 and 798)

With `chroot_exec` we no longer need emgr changes from IBM. Only the alt_disk phase fix (798) still matters, because it is a bug in IBM's module itself.

| Change on [Mik3yZ/ansible-power-aix, branch dev-collection](https://github.com/Mik3yZ/ansible-power-aix/tree/dev-collection) | Issue | Status for us |
| --- | --- | --- |
| `alt_disk`, `action: install` rejected phase `2` and `23` and allowed `3` and `12`. Fixed to allow only valid phases; `existing_altinst_rootvg` now required. | [798](https://github.com/IBM/ansible-power-aix/issues/798) | **Needed.** Until merged, our playbook runs phase 2 with `alt_disk_copy` directly. |
| `emgr`: new `chroot_dir` and `inuclients` options | [797](https://github.com/IBM/ansible-power-aix/issues/797) | Optional. `chroot_exec` covers it without module changes. |
| `emgr`: temp list file uses `mkstemp`; a `list_file` you supply yourself is no longer deleted | 797 | Good fixes for IBM to take either way. |

The review fixes are prepared on branch `alt-rootvg-chroot` of `ansible-power-aix` (commit `489a5ab`, in the bundle `ansible-power-aix-alt-rootvg.bundle`):

- [x] alt_disk: reject `all` for `action: install` too, so only `2` and `23` are allowed.
- [x] alt_disk: unit tests for allowed and rejected phases (29 of 29 emgr and alt_disk tests pass).
- [x] emgr docs: run chroot work between phase 2 and phase 3.
- [ ] emgr: confirm `/usr/sbin/emgr_sec` and `/usr/sbin/emgr_sec_patch` are the real paths.
- [ ] Submit the alt_disk fix to IBM as its own small pull request.

Check mode in emgr is broken upstream too, not caused by this change: `(action in [...]) and (action == 'remove' and ...)` can never be true.

## How it works

Both plugins are action plugins: they run on the controller. `chroot_exec` drives one module call on the AIX host; `chroot_setup` does steps 1 and 2 only and returns the wrapper path, and your block does step 3. For each `chroot_exec` task:

1. Checks on the AIX host that `/alt_inst`, the Python inside it and `/usr/sbin/chroot` exist. A missing chroot fails with "Is the alternate rootvg mounted?".
2. Writes a small wrapper to `$HOME/.ansible/aix_chroot/` of the connecting (or become) user, mode `0700`, using a plain remote command:

   ```sh
   #!/bin/sh
   INUCLIENTS=1; export INUCLIENTS
   exec /usr/sbin/chroot /alt_inst /opt/freeware/bin/python3 "$@"
   ```
3. Runs the requested module with that wrapper as its Python and pipelining switched on for this call only. Pipelining sends the module on stdin, so nothing is written outside the chroot. Every command the module runs and every file it reads or writes is inside `/alt_inst`.

![chroot_exec flow (a chroot_setup block works the same way): the controller task installs the wrapper on the AIX host, pipes the module to it, the module runs inside /alt_inst, and its JSON result returns to the task](images/chroot_exec_flow.png)

(1) An SSH command checks the paths and writes the wrapper. (2) A second SSH call pipes the module to the wrapper on stdin. (3) The wrapper starts Python inside `/alt_inst` with `INUCLIENTS=1`, and the module runs there. (4) The module's JSON result goes back to the task.

Tested on 2026-11-30 on Linux with a real chroot (ansible-core 2.22). Not yet run on AIX.

| Test | Result |
| --- | --- |
| Unit tests | 42 of 42 pass |
| Integration test, `local` connection | All 18 checks pass: commands, files and `INUCLIENTS` inside the chroot, both through `chroot_exec` and in a `chroot_setup` block; task `environment` passed through; check mode respected; refusals work; tasks after the block run on the live system again |
| Same integration test over SSH, non-root user with `become` (sudo) | All checks pass; wrapper installed in the become user's home |
| An `ibm.power_aix.emgr` task through `chroot_exec` | The IBM module loaded and ran inside the chroot (it tried `emgr -l`, which doesn't exist on Linux) |
| `ansible-doc`, `validate-modules`, pycodestyle, yamllint, `ansible-galaxy collection build` and install | Clean |

The Python run inside the chroot is the `python` option if set, otherwise the host's `ansible_python_interpreter` when it is an absolute path (the clone has it at the same path), otherwise `/opt/freeware/bin/python3`.

Current ansible-core treats an interpreter setting such as `env INUCLIENTS=1 chroot … python3` as one file path, so a wrapper file on the host is required. The plugin creates it for you.

## Installing and using the collection

Each setup pins a released version in its `requirements.yml`, so new commits on `main` never change existing setups:

```yaml
collections:
  - name: https://github.com/Dennis-Q/aix_chroot.git
    type: git
    version: 1.2.0
  - name: ibm.power_aix
```

```bash
ansible-galaxy collection install -r requirements.yml
```

To upgrade, change `version:` to a newer release tag and install again with `--force`. The [README](../README.md#installing-a-version) explains versions and how to release one.

The inventory needs nothing special: just the AIX hosts in group `aix`, with root or sudo access. The full update flow is in two equivalent playbooks: [`playbooks/alt_disk_update_block.yml`](../playbooks/alt_disk_update_block.yml) (blocks of ordinary tasks) and [`playbooks/alt_disk_update.yml`](../playbooks/alt_disk_update.yml) (`chroot_exec` per task):

```bash
ansible-playbook -i inventory playbooks/alt_disk_update_block.yml -l aixhost -e altdisk=hdisk1
```

Notes:

- **Phase 3 sets `bootlist: true`.** `ibm.power_aix.alt_disk` otherwise passes `-B` and leaves the bootlist alone, unlike our manual `alt_disk_copy`.
- **The playbooks passed a syntax check, but have not run on AIX yet.** Start with one test LPAR.
- **To publish under our own Galaxy namespace**, change `local` in `galaxy.yml`, the author lines, and the `local.aix_chroot` references. The [README](../README.md) lists them.

## Caveats and safety rules

`chroot_exec` enforces the dangerous cases itself. **Inside a `chroot_setup` block nothing is enforced**, so the rules in the first four rows are up to us there.

| Rule | Enforced by `chroot_exec`? | Why |
| --- | --- | --- |
| No `copy`, `template`, `script`, `unarchive`, `assemble`, `fetch` through `chroot_exec` | Yes, refused | They upload files from the controller, which the chroot cannot see. Put files under `/alt_inst/...` with a normal task first. |
| No `ibm.power_aix.alt_disk`, `bosboot`, `bootlist`, `reboot`, `lku` inside the chroot | Yes, refused | They act on the live system or on the disk itself. Phase 3 builds the boot image and sets the bootlist. |
| No controller-side actions (`set_fact`, `debug`, `add_host`, ...), `raw`, `service`, `package`, `gather_facts` | Yes, refused | They don't run a module on the target, or act on the live system. Use `setup` and `dnf` directly. |
| flrtvc `extend_fs` must be `false` | Yes, forced; `true` fails | Inside the chroot, `/etc/filesystems` names the live `hd3`/`hd9var`, so `chfs` could resize the **live** filesystems. |
| The connection must support pipelining | Yes, checked (also by `chroot_setup`) | `ssh` and `local` do. In a block, also set `ansible_pipelining: true`. |
| With `become` through sudo, `requiretty` must be off | No | Pipelining does not work when sudo requires a TTY. Root over SSH also works. |
| Do all chroot work between phase 2 and phase 3 | No (the playbook does it in that order) | `INUCLIENTS=1` makes emgr skip bosboot. Phase 3 rebuilds the boot image with the new ifixes. |
| Fix files must be visible inside the chroot | No | Paths in `args` are relative to `/alt_inst`. In our example, `/mnt` is visible inside the chroot after phase 2. |
| The chroot needs network access for flrtvc and dnf | No | DNS config and certificates are cloned from rootvg, so they should already be there. |
| `async` | Not supported | Run long tasks normally. |

## Why this approach, and next steps

We chose a separate collection over patching IBM's modules because it survives every `ibm.power_aix` upgrade and covers all modules, not just emgr.

| Option | Changes to IBM modules | Survives `ibm.power_aix` upgrades | Covers flrtvc and dnf |
| --- | --- | --- | --- |
| Patch emgr (Mik3yZ's change, issue 797) | Large, per module | Needs rebasing | No |
| Shared chroot helper inside IBM's collection | Small, per module; IBM must accept it | Yes, once merged | Yes |
| Interpreter wrapper plus dynamic `-alt` hosts (our first prototype) | None | Yes | Yes, but needs a wrapper file and alias hosts |
| **`local.aix_chroot`: `chroot_setup` blocks or `chroot_exec`** | **None** | **Yes** | **Yes** |

Next steps:

- [ ] Run `playbooks/alt_disk_update_block.yml` against one test LPAR and confirm the block style and `chroot_exec` work over SSH on AIX.
- [ ] Push `aix_chroot` to our own Git repository; choose a Galaxy namespace if we want to publish it.
- [ ] Submit the alt_disk phase fix (798) to IBM as its own small pull request; then switch phase 2 in the playbook back to `ibm.power_aix.alt_disk`.
- [ ] Optionally offer IBM the emgr fixes from 797 (`mkstemp`, not deleting a user's `list_file`).
- [ ] Optionally propose `chroot_exec` to IBM, since servicing an alternate rootvg is AIX-specific.
