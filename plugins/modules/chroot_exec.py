#!/usr/bin/python
# Copyright: aix_chroot contributors
# GNU General Public License v3.0+ (see LICENSE or https://www.gnu.org/licenses/gpl-3.0.txt)
# This file holds documentation only; the work is done by the action plugin of the same name.
from __future__ import annotations

DOCUMENTATION = r'''
---
module: chroot_exec
short_description: Run any module inside a chroot on the managed host
version_added: 1.0.0
description:
  - Runs another module inside a C(chroot) on the managed host, without modifying that module.
  - Built for servicing an AIX alternate rootvg mounted at C(/alt_inst) between C(alt_disk_copy)
    phase 2 and phase 3, for example with M(ibm.power_aix.emgr), M(ibm.power_aix.flrtvc) or
    M(ansible.builtin.dnf), from a remote controller.
  - Installs a small interpreter wrapper on the managed host under C($HOME/.ansible/aix_chroot)
    of the connecting (or become) user. The wrapper runs C(chroot <chroot_dir> <python>).
  - The module is sent to the wrapper on stdin (pipelining), which is switched on for this
    task only. Every command the module runs and every file it reads or writes is inside
    I(chroot_dir).
options:
  chroot_dir:
    description:
      - Absolute path of the chroot on the managed host, for example C(/alt_inst).
    type: path
    required: true
  module:
    description:
      - Name of the module to run inside the chroot, for example C(ibm.power_aix.emgr).
      - Modules that transfer files from the controller (C(copy), C(template), C(script),
        C(unarchive), C(assemble), C(fetch)), controller-side actions, and modules that act on
        the live system (C(ibm.power_aix.alt_disk), C(ibm.power_aix.bosboot),
        C(ibm.power_aix.bootlist), C(ibm.power_aix.reboot), C(ibm.power_aix.lku)) are refused.
      - M(ansible.builtin.shell) and M(ansible.builtin.command) are supported.
    type: str
    required: true
  args:
    description:
      - Options passed to I(module). Paths are as seen inside the chroot.
      - For M(ibm.power_aix.flrtvc), C(extend_fs) is forced to C(false). Setting it to C(true)
        fails, because C(chfs) inside the chroot can resize the live file systems.
    type: dict
    default: {}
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
      - Set C(INUCLIENTS=1) for the module, so AIX install tools such as C(emgr) and C(installp)
        do not treat the chroot as the running system (for example, they skip C(bosboot)).
      - Keep the default when servicing an alternate rootvg, and run C(alt_disk_copy) phase 3
        afterwards so the boot image is rebuilt.
    type: bool
    default: true
notes:
  - Requires a connection plugin that supports pipelining, such as C(ssh) or C(local).
  - With C(become) through C(sudo), C(requiretty) must be disabled, because pipelining needs it off.
  - C(async) is not supported.
  - Use the task C(environment) keyword to pass extra environment variables into the chroot.
  - Check mode is passed to the wrapped module; the wrapper is still installed in check mode.
  - The chroot must contain I(python), and the modules' own Python dependencies.
    For an alternate rootvg this is true, because it is a clone of rootvg.
seealso:
  - module: local.aix_chroot.chroot_setup
    description: Run a block of unchanged tasks inside the chroot instead, without these safety rules.
  - module: ibm.power_aix.alt_disk
author:
  - Your Name (@your_github_handle)
'''

EXAMPLES = r'''
- name: List ifixes on the alternate rootvg
  local.aix_chroot.chroot_exec:
    chroot_dir: /alt_inst
    module: ibm.power_aix.emgr
    args:
      action: list

- name: Install an ifix on the alternate rootvg
  local.aix_chroot.chroot_exec:
    chroot_dir: /alt_inst
    module: ibm.power_aix.emgr
    args:
      action: install
      ifix_package: /mnt/fixes/libxml2_fix9/IJ55266sAa.250716.epkg.Z

- name: Security report for the alternate rootvg
  local.aix_chroot.chroot_exec:
    chroot_dir: /alt_inst
    module: ibm.power_aix.flrtvc
    args:
      apar: sec
      check_only: true

- name: Update open source packages on the alternate rootvg
  local.aix_chroot.chroot_exec:
    chroot_dir: /alt_inst
    module: ansible.builtin.command
    args:
      cmd: /opt/freeware/bin/dnf -y update
'''

RETURN = r'''
chroot_dir:
  description: The chroot the module ran in.
  returned: always
  type: str
  sample: /alt_inst
chroot_python:
  description: Python interpreter used inside the chroot.
  returned: when the module ran
  type: str
  sample: /opt/freeware/libexec/python3.9_32
  version_added: 1.2.0
chroot_module:
  description: The module that ran inside the chroot, as requested.
  returned: always
  type: str
  sample: ibm.power_aix.emgr
'''
# All other return values are those of the wrapped module.
