#!/usr/bin/python
# Copyright: aix_chroot contributors
# GNU General Public License v3.0+ (see LICENSE or https://www.gnu.org/licenses/gpl-3.0.txt)
# This file holds documentation only; the work is done by the action plugin of the same name.
from __future__ import annotations

DOCUMENTATION = r'''
---
module: chroot_setup
short_description: Prepare a chroot so a block of unchanged tasks can run inside it
version_added: 1.1.0
description:
  - Installs on the managed host a small interpreter wrapper that runs C(chroot <chroot_dir> <python>),
    and returns its path as RV(interpreter).
  - Set that path as C(ansible_python_interpreter) on a block, together with C(ansible_pipelining=true).
    Every task in the block then runs inside I(chroot_dir), written exactly as it would be for the live
    system.
  - Unlike M(local.aix_chroot.chroot_exec), a block has no safety rules. Modules that act on the live
    system (M(ibm.power_aix.alt_disk), M(ibm.power_aix.bosboot), M(ibm.power_aix.bootlist),
    M(ibm.power_aix.reboot)) would run inside the chroot, C(copy) and C(template) fail because their files
    are uploaded outside the chroot, and you must set C(extend_fs=false) for M(ibm.power_aix.flrtvc)
    yourself.
  - The wrapper is installed under C($HOME/.ansible/aix_chroot) of the connecting (or become) user.
    The same user must run the block, so use the same C(become) settings for this task and the block.
options:
  chroot_dir:
    description:
      - Absolute path of the chroot on the managed host, for example C(/alt_inst).
    type: path
    required: true
  python:
    description:
      - Absolute path of the Python interpreter inside the chroot.
      - If not set, the host's C(ansible_python_interpreter) is used when it is an absolute path,
        because the alternate rootvg is a clone of rootvg and has the same interpreter at the same
        path. Otherwise C(/opt/freeware/bin/python3) is used.
      - C(auto) and other interpreter discovery values of C(ansible_python_interpreter) are ignored.
    type: str
  chroot_bin:
    description:
      - Path of the C(chroot) command on the managed host.
    type: str
    default: /usr/sbin/chroot
  inuclients:
    description:
      - Set C(INUCLIENTS=1) for tasks run through the wrapper, so AIX install tools such as C(emgr) and
        C(installp) do not treat the chroot as the running system (for example, they skip C(bosboot)).
      - Keep the default when servicing an alternate rootvg, and run C(alt_disk_copy) phase 3 afterwards
        so the boot image is rebuilt.
    type: bool
    default: true
notes:
  - Requires a connection plugin that supports pipelining, such as C(ssh) or C(local).
  - Pipelining must be on for the block (C(ansible_pipelining=true)); without it, every task in the
    block fails because its module file is written outside the chroot.
  - With C(become) through C(sudo), C(requiretty) must be disabled.
  - Facts gathered inside the block with M(ansible.builtin.setup) describe the chroot, not the host.
  - The wrapper is also installed in check mode, so the block can run in check mode.
seealso:
  - module: local.aix_chroot.chroot_exec
author:
  - Your Name (@your_github_handle)
'''

EXAMPLES = r'''
- name: Prepare the alternate rootvg chroot
  local.aix_chroot.chroot_setup:
    chroot_dir: /alt_inst
  register: alt

- name: Tasks in this block run inside /alt_inst, written as usual
  vars:
    ansible_python_interpreter: "{{ alt.interpreter }}"
    ansible_pipelining: true
  block:
    - name: List ifixes
      ibm.power_aix.emgr:
        action: list

    - name: Security report
      ibm.power_aix.flrtvc:
        apar: sec
        check_only: true
        extend_fs: false   # required inside a chroot; chroot_exec enforces this, a block does not

    - name: Update open source packages
      ansible.builtin.command: /opt/freeware/bin/dnf -y update
'''

RETURN = r'''
interpreter:
  description: Path of the interpreter wrapper on the managed host. Use it as C(ansible_python_interpreter).
  returned: success
  type: str
  sample: /.ansible/aix_chroot/python_485f87d587b1b025
chroot_dir:
  description: The chroot the wrapper runs.
  returned: success
  type: str
  sample: /alt_inst
python:
  description: Python interpreter the wrapper runs inside the chroot.
  returned: success
  type: str
  sample: /opt/freeware/libexec/python3.9_32
  version_added: 1.2.0
'''
