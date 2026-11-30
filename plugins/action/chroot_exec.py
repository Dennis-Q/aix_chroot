# Copyright: aix_chroot contributors
# GNU General Public License v3.0+ (see LICENSE or https://www.gnu.org/licenses/gpl-3.0.txt)
"""Action plugin: run another module inside a chroot on the managed host.

The plugin installs a small interpreter wrapper on the managed host that runs
``chroot <chroot_dir> <python>``, then executes the requested module through
that wrapper with pipelining enabled for this one call. Because pipelining
sends the module on stdin, nothing has to be written outside the chroot and
the module needs no changes.
"""
from __future__ import annotations

import hashlib
import posixpath
import shlex

from ansible.errors import AnsibleActionFail
from ansible.plugins.action import ActionBase

BUILTIN_PREFIXES = ('ansible.builtin.', 'ansible.legacy.')

# Built-in actions that cannot run through a chroot interpreter.
UNSUPPORTED_BUILTINS = {
    'copy': 'uploads files from the controller, which the chroot cannot see',
    'template': 'uploads files from the controller, which the chroot cannot see',
    'script': 'uploads files from the controller, which the chroot cannot see',
    'unarchive': 'uploads files from the controller, which the chroot cannot see',
    'assemble': 'uploads files from the controller, which the chroot cannot see',
    'fetch': 'transfers files outside of a module',
    'raw': 'does not run Python; use ansible.builtin.command instead',
    'reboot': 'reboots the live system',
    'wait_for_connection': 'runs on the controller',
    'gather_facts': 'use ansible.builtin.setup instead',
    'package': 'use ansible.builtin.dnf instead',
    'service': 'manages services of the live system',
    'async_status': 'runs on the controller',
    'add_host': 'runs on the controller',
    'group_by': 'runs on the controller',
    'set_fact': 'runs on the controller',
    'set_stats': 'runs on the controller',
    'include_vars': 'runs on the controller',
    'debug': 'runs on the controller',
    'assert': 'runs on the controller',
    'fail': 'runs on the controller',
    'pause': 'runs on the controller',
    'validate_argument_spec': 'runs on the controller',
    'chroot_exec': 'cannot be nested',
}

# Collection modules that must not run inside an alternate rootvg chroot.
UNSUPPORTED_MODULES = {
    'ibm.power_aix.alt_disk': 'manages the alternate disk itself; run it on the live system',
    'ibm.power_aix.bosboot': 'alt_disk_copy phase 3 builds the boot image of the alternate disk',
    'ibm.power_aix.bootlist': 'alt_disk_copy phase 3 sets the bootlist; run bootlist on the live system',
    'ibm.power_aix.reboot': 'reboots the live system',
    'ibm.power_aix.lku': 'live kernel update acts on the running kernel',
    'local.aix_chroot.chroot_exec': 'cannot be nested',
}

# Module options that are unsafe inside a chroot, with the value enforced.
ENFORCED_ARGS = {
    # chfs inside the chroot reads /etc/filesystems of the alternate rootvg, whose
    # entries name the live logical volumes (hd3, hd9var), so it could grow the
    # live file systems instead of the alt_* ones.
    'ibm.power_aix.flrtvc': {'extend_fs': False},
}

ARGUMENT_SPEC = dict(
    chroot_dir=dict(type='path', required=True),
    module=dict(type='str', required=True),
    args=dict(type='dict', default={}),
    python=dict(type='str', default='/opt/freeware/bin/python3'),
    chroot_bin=dict(type='str', default='/usr/sbin/chroot'),
    inuclients=dict(type='bool', default=True),
)

WRAPPER_DIR = '.ansible/aix_chroot'
RC_NO_CHROOT, RC_NO_PYTHON, RC_NO_CHROOT_BIN = 3, 4, 5


def builtin_short_name(module):
    """Return the short name of a built-in module, or None for collection modules."""
    for prefix in BUILTIN_PREFIXES:
        if module.startswith(prefix):
            return module[len(prefix):]
    return module if '.' not in module else None


def prepare_call(module, args):
    """Validate the requested module and return the (module, args) to execute.

    Raises AnsibleActionFail for modules or options that cannot run in a chroot.
    """
    args = dict(args or {})
    short = builtin_short_name(module)

    if short is not None and short in UNSUPPORTED_BUILTINS:
        raise AnsibleActionFail(f"{module} cannot run through chroot_exec: {UNSUPPORTED_BUILTINS[short]}.")
    if module in UNSUPPORTED_MODULES:
        raise AnsibleActionFail(f"{module} cannot run through chroot_exec: {UNSUPPORTED_MODULES[module]}.")

    for option, value in ENFORCED_ARGS.get(module, {}).items():
        if option in args and args[option] != value:
            raise AnsibleActionFail(
                f"{module} option {option}={args[option]!r} is unsafe inside a chroot; it must be {value!r}.")
        args[option] = value

    if short == 'shell':
        # ansible.builtin.shell is an action plugin over the command module.
        module = 'ansible.legacy.command'
        args['_uses_shell'] = True
    elif short == 'command':
        module = 'ansible.legacy.command'

    return module, args


def wrapper_script(chroot_bin, chroot_dir, python, inuclients):
    """Return the text of the interpreter wrapper installed on the managed host."""
    lines = ['#!/bin/sh']
    if inuclients:
        lines.append('INUCLIENTS=1; export INUCLIENTS')
    lines.append(f'exec {shlex.quote(chroot_bin)} {shlex.quote(chroot_dir)} {shlex.quote(python)} "$@"')
    return '\n'.join(lines) + '\n'


def install_command(chroot_bin, chroot_dir, python, inuclients):
    """Return a POSIX shell command that checks the chroot and installs the wrapper.

    The command prints the absolute path of the wrapper as its last line.
    """
    body = wrapper_script(chroot_bin, chroot_dir, python, inuclients)
    tag = hashlib.sha256(body.encode('utf-8')).hexdigest()[:16]
    inner_python = posixpath.join(chroot_dir, python.lstrip('/'))
    q = shlex.quote
    return (
        f'test -d {q(chroot_dir)} || exit {RC_NO_CHROOT}; '
        f'test -x {q(inner_python)} || exit {RC_NO_PYTHON}; '
        f'test -x {q(chroot_bin)} || exit {RC_NO_CHROOT_BIN}; '
        'umask 077; '
        f'd="${{HOME:-/}}"; d="${{d%/}}/{WRAPPER_DIR}"; '
        'mkdir -p "$d" || exit 1; '
        f'f="$d/python_{tag}"; '
        f'printf %s {q(body)} > "$f.$$" && chmod 700 "$f.$$" && mv -f "$f.$$" "$f" || exit 1; '
        'echo "$f"'
    )


class ActionModule(ActionBase):

    TRANSFERS_FILES = False
    _VALID_ARGS = frozenset(ARGUMENT_SPEC)
    _supports_check_mode = True
    _supports_async = False

    def run(self, tmp=None, task_vars=None):
        result = super().run(tmp, task_vars)
        del tmp

        params = self.validate_argument_spec(argument_spec=ARGUMENT_SPEC)[1]
        chroot_dir = posixpath.normpath(params['chroot_dir'])
        if not posixpath.isabs(chroot_dir) or chroot_dir == '/':
            raise AnsibleActionFail(f"chroot_dir must be an absolute path other than '/', got {chroot_dir!r}.")
        python = params['python']
        if not posixpath.isabs(python):
            raise AnsibleActionFail(f"python must be an absolute path inside the chroot, got {python!r}.")

        module, module_args = prepare_call(params['module'], params['args'])

        if not getattr(self._connection, 'has_pipelining', False):
            raise AnsibleActionFail(
                f"connection {self._connection.transport!r} does not support pipelining, which chroot_exec requires.")

        res = self._low_level_execute_command(
            install_command(params['chroot_bin'], chroot_dir, python, params['inuclients']))
        rc = res.get('rc')
        if rc == RC_NO_CHROOT:
            raise AnsibleActionFail(f"{chroot_dir} does not exist on the managed host. Is the alternate rootvg mounted?")
        if rc == RC_NO_PYTHON:
            raise AnsibleActionFail(f"{python} not found inside {chroot_dir}. Set the python option.")
        if rc == RC_NO_CHROOT_BIN:
            raise AnsibleActionFail(f"{params['chroot_bin']} not found on the managed host.")
        stdout_lines = [line for line in res.get('stdout', '').splitlines() if line.strip()]
        if rc != 0 or not stdout_lines:
            raise AnsibleActionFail(
                f"Failed to install the chroot interpreter wrapper (rc={rc}): {res.get('stderr', '').strip()}")
        wrapper = stdout_lines[-1].strip()

        module_vars = dict(task_vars or {})
        module_vars['ansible_python_interpreter'] = wrapper

        previous = self._connection.get_option('pipelining')
        self._connection.set_option('pipelining', True)
        try:
            module_result = self._execute_module(
                module_name=module, module_args=module_args, task_vars=module_vars)
        finally:
            self._connection.set_option('pipelining', previous)
            self._remove_tmp_path(self._connection._shell.tmpdir)

        result.update(module_result)
        result['chroot_dir'] = chroot_dir
        result['chroot_module'] = params['module']
        return result
