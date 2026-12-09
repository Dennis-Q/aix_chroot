# Changelog

## 1.2.0

- `chroot_exec` and `chroot_setup`: when `python` is not set, use the host's
  `ansible_python_interpreter` if it is an absolute path (for example
  `/opt/freeware/libexec/python3.9_32` for `dnf`), else `/opt/freeware/bin/python3` as before.
  Setups that already set `python`, or whose `ansible_python_interpreter` is unset or `auto`,
  behave as in 1.1.1.
- New return values: `python` (`chroot_setup`) and `chroot_python` (`chroot_exec`).
- The "not found inside the chroot" error says where the interpreter path came from.

## 1.1.1

- `chroot_exec`: `cmd` in `args` of `ansible.builtin.command` and `ansible.builtin.shell` failed
  with "Unsupported parameters ... cmd" on ansible-core 2.18 and older. It is now passed as
  `_raw_params`, as ansible-core does for normal tasks.
- README: how to pin a version in `requirements.yml`, and how to release one.

## 1.1.0

- New action plugin `chroot_setup`: installs the chroot interpreter wrapper and returns its path,
  so a block of ordinary, unchanged tasks can run inside the chroot.
- Example playbook `playbooks/alt_disk_update_block.yml` using blocks.
- Wrapper code moved to `plugins/plugin_utils/wrapper.py`, shared by both plugins.
- Integration test covers block-style tasks.

## 1.0.0

- Design doc `docs/servicing-alt-rootvg.md` with background, upstream status, flow diagram and test results.

- New action plugin `chroot_exec`: run any module inside a chroot on the managed host, with
  safety rules for servicing an AIX alternate rootvg.
- Example playbook `playbooks/alt_disk_update.yml` for the full alt_disk_copy phase 1, 2, 3 flow.
- Unit tests and a chroot integration test (local and SSH with become).
