# Changelog

## 1.0.0

- Design doc `docs/servicing-alt-rootvg.md` with background, upstream status, flow diagram and test results.

- New action plugin `chroot_exec`: run any module inside a chroot on the managed host, with
  safety rules for servicing an AIX alternate rootvg.
- Example playbook `playbooks/alt_disk_update.yml` for the full alt_disk_copy phase 1, 2, 3 flow.
- Unit tests and a chroot integration test (local and SSH with become).
