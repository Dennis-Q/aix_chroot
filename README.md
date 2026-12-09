# local.aix_chroot

Run Ansible modules inside a `chroot` on a remote AIX host, from a normal Linux controller,
without changing the modules.

It is built for one job: servicing an **AIX alternate rootvg** (`/alt_inst`) between
`alt_disk_copy` phase 2 and phase 3. You can then use `ibm.power_aix.emgr`, `ibm.power_aix.flrtvc`,
`dnf` and other modules on the alternate disk instead of the running system.

For the background, the design decisions and test results, see
[docs/servicing-alt-rootvg.md](docs/servicing-alt-rootvg.md).

## Installing a version

Pin a released version in your playbook project's `requirements.yml`, so new commits on `main`
never change existing setups:

```yaml
collections:
  - name: https://github.com/Dennis-Q/aix_chroot.git
    type: git
    version: 1.2.0          # a release tag; "main" would mean "latest, unreleased"
  - name: ibm.power_aix
```

```sh
ansible-galaxy collection install -r requirements.yml
```

To upgrade a setup, change `version:` to a newer tag and install again with `--force`
(a plain install skips a collection that is already installed). Each release on GitHub also
has the built `local-aix_chroot-<version>.tar.gz` attached, for hosts without git access:
`ansible-galaxy collection install local-aix_chroot-1.2.0.tar.gz`.

Versions follow [semantic versioning](https://semver.org): `1.1.x` = fixes, `1.x.0` = new
features that keep existing playbooks working, `2.0.0` = changes that may break them. See
[CHANGELOG.md](CHANGELOG.md) for what changed.

## Two ways to use it

**A block of ordinary tasks** with `chroot_setup`. Tasks are written exactly as for the live
system; everything in the block runs inside the chroot:

```yaml
- local.aix_chroot.chroot_setup:
    chroot_dir: /alt_inst
  register: alt

- name: Tasks in this block run inside /alt_inst
  vars:
    ansible_python_interpreter: "{{ alt.interpreter }}"
    ansible_pipelining: true
  block:
    - ibm.power_aix.emgr:
        action: install
        ifix_package: /mnt/fixes/libxml2_fix9/IJ55266sAa.250716.epkg.Z
    - ibm.power_aix.flrtvc:
        apar: sec
        check_only: true
        extend_fs: false     # required inside a chroot; see the safety rules
```

**One guarded task** with `chroot_exec`. The module and its options are passed as arguments,
and the plugin refuses or corrects anything unsafe inside a chroot:

```yaml
- local.aix_chroot.chroot_exec:
    chroot_dir: /alt_inst
    module: ibm.power_aix.emgr
    args:
      action: install
      ifix_package: /mnt/fixes/libxml2_fix9/IJ55266sAa.250716.epkg.Z
```

| | Block with `chroot_setup` | `chroot_exec` |
| --- | --- | --- |
| Tasks written as usual | Yes | No, under `module:` and `args:` |
| Safety rules (below) | **None**: you must follow them yourself | Enforced |
| Pipelining | You set `ansible_pipelining: true` on the block | Switched on automatically |
| Best for | Several tasks in a row, readable playbooks | Single tasks, shared playbooks, guard rails |

Both can be mixed in one playbook; they install and use the same wrapper.

## How it works

1. A plain remote command checks on the managed host that `chroot_dir`, the Python inside it and
   `chroot` exist, and installs a small wrapper under `$HOME/.ansible/aix_chroot/` of the
   connecting (or become) user, mode `0700`:
   ```sh
   #!/bin/sh
   INUCLIENTS=1; export INUCLIENTS
   exec /usr/sbin/chroot /alt_inst /opt/freeware/bin/python3 "$@"
   ```
2. Modules run with that wrapper as their Python interpreter, with pipelining on. Pipelining
   sends the module on stdin, so nothing is written outside the chroot. Every command a module
   runs and every file it reads or writes is inside `chroot_dir`.

`chroot_setup` does step 1 and returns the wrapper path; your block does step 2.
`chroot_exec` does both for a single module call.

No `ibm.power_aix` module is modified, so upgrading that collection needs no changes here.

## Requirements

- ansible-core 2.15 or later on the controller (tested with 2.18 and 2.22).
- A connection that supports pipelining (`ssh`, `local`).
- With `become` through `sudo`, `requiretty` must be off.
- Use the same `become` settings for `chroot_setup` and the block, because the wrapper lives in
  that user's home directory.
- Python inside the chroot, by default at the same path as the host's `ansible_python_interpreter`
  (see [Which Python runs inside the chroot](#which-python-runs-inside-the-chroot)). An alternate
  rootvg is a clone of rootvg, so it already has it.
- Modules used inside the chroot must be installed on the controller as usual, for example
  `ansible-galaxy collection install ibm.power_aix`.

## Options

Both plugins:

| Option | Default | Description |
| --- | --- | --- |
| `chroot_dir` | required | Absolute path of the chroot, for example `/alt_inst`. |
| `python` | host's `ansible_python_interpreter`, else `/opt/freeware/bin/python3` | Python inside the chroot. |
| `chroot_bin` | `/usr/sbin/chroot` | `chroot` command on the managed host. |
| `inuclients` | `true` | Set `INUCLIENTS=1`, so `emgr` and `installp` treat the target as an alternate root (they skip `bosboot`). |

`chroot_exec` only:

| Option | Default | Description |
| --- | --- | --- |
| `module` | required | Module to run, for example `ibm.power_aix.emgr`. |
| `args` | `{}` | Options for that module. Paths are as seen inside the chroot. |

`chroot_setup` returns `interpreter` (the wrapper path), `chroot_dir` and `python`.
`chroot_exec` adds `chroot_dir`, `chroot_module` and `chroot_python` to the module's result.

### Which Python runs inside the chroot

1. The `python` option, if set.
2. Otherwise the host's `ansible_python_interpreter`, if it is an absolute path. Group or host
   vars such as `ansible_python_interpreter: /opt/freeware/libexec/python3.9_32` (needed for
   `dnf` on AIX) therefore apply inside the chroot too, at the same path.
3. Otherwise `/opt/freeware/bin/python3`. Interpreter discovery values such as `auto` are ignored.

`chroot_setup` runs before the block, so it sees the host's value, not the wrapper that the
block sets. To use a different Python for some tasks in the chroot, register a second wrapper
and set it on those tasks:

```yaml
- local.aix_chroot.chroot_setup:
    chroot_dir: /alt_inst
    python: /opt/freeware/bin/python3
  register: alt_py3

- ansible.builtin.command: /opt/freeware/bin/python3 --version
  vars:
    ansible_python_interpreter: "{{ alt_py3.interpreter }}"
    ansible_pipelining: true
```

Use the task `environment:` keyword for other environment variables. Check mode is passed to
the modules. Full documentation: `ansible-doc local.aix_chroot.chroot_setup` and
`ansible-doc local.aix_chroot.chroot_exec`.

## Safety rules

`chroot_exec` enforces these. **Inside a `chroot_setup` block, nothing enforces them**, so
follow them yourself:

| Rule | Why |
| --- | --- |
| No `copy`, `template`, `script`, `unarchive`, `assemble`, `fetch` | They upload files from the controller outside of the module, so the chroot cannot see them. Put files under `/alt_inst/...` with a normal task first. |
| No controller-side actions (`set_fact`, `debug`, `add_host`, ...), `raw`, `reboot`, `service`, `package`, `gather_facts` through `chroot_exec` | They do not run a module on the target, or act on the live system. Use `setup` and `dnf` directly. In a block, controller-side actions such as `debug` and `set_fact` work normally. |
| No `ibm.power_aix.alt_disk`, `bosboot`, `bootlist`, `reboot`, `lku` inside the chroot | They act on the live system or the disk itself. `alt_disk_copy` phase 3 builds the boot image and sets the bootlist. Run them outside the block. |
| `ibm.power_aix.flrtvc` needs `extend_fs: false` | Inside the chroot, `/etc/filesystems` names the live logical volumes (`hd3`, `hd9var`), so `chfs` could grow the **live** file systems. `chroot_exec` forces it; in a block, set it yourself. |

## Alternate rootvg workflow

Two equivalent playbooks run the whole flow:
[`playbooks/alt_disk_update_block.yml`](playbooks/alt_disk_update_block.yml) (blocks) and
[`playbooks/alt_disk_update.yml`](playbooks/alt_disk_update.yml) (`chroot_exec`).

1. Phase 1: `ibm.power_aix.alt_disk` clones rootvg and mounts `/alt_inst`.
2. Inside the chroot: list and remove blocking ifixes.
3. Phase 2: `alt_disk_copy -P 2` applies installp updates. This uses `command` until
   [IBM/ansible-power-aix#798](https://github.com/IBM/ansible-power-aix/issues/798) is fixed;
   `ibm.power_aix.alt_disk` currently rejects phase 2 for `action: install`.
4. Inside the chroot: install ifixes, run a flrtvc report and `dnf update`.
5. Phase 3: `ibm.power_aix.alt_disk` builds the boot image (with the new ifixes), unmounts and
   sets the bootlist.

Do all chroot work before phase 3: with `INUCLIENTS=1`, `emgr` skips `bosboot`, and phase 3
rebuilds the boot image.

## Limitations

- `async` is not supported.
- `chroot_exec` calls modules directly. `command` and `shell` are handled; others that rely on
  controller-side work are refused (see above).
- Not yet run on AIX. Tested on Linux with a real chroot over `local` and over `ssh` with
  `become` (sudo).

## Development

```sh
# unit tests (from a directory containing ansible_collections/local/aix_chroot)
python -m pytest tests/unit

# integration test against a real chroot (Linux, root)
sudo tests/integration/local_chroot/run.sh
sudo tests/integration/local_chroot/run.sh -i 'host,' -e ansible_host=127.0.0.1 -e ansible_user=admin -b
```

To publish under your own Galaxy namespace, change `namespace` in `galaxy.yml`, the author lines
in `galaxy.yml` and `plugins/modules/*.py`, and the `local.aix_chroot` references in the
plugins, docs and playbooks.

## Releasing a version

1. Set `version:` in `galaxy.yml` and add a `CHANGELOG.md` entry; commit and push to `main`.
2. Tag that commit and push the tag (a plain `git push` does not send tags):
   ```sh
   git tag -a 1.2.0 -m "local.aix_chroot 1.2.0"
   git push origin 1.2.0
   ```
3. On GitHub, **Releases** → **Draft a new release**: choose the tag, paste the changelog
   entry, attach the tarball from `ansible-galaxy collection build`, and publish.

Release tags are protected by a tag ruleset, so a published version always means the same code.

## License

GNU General Public License v3.0 or later. See [LICENSE](LICENSE).
