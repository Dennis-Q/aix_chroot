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

from ansible.errors import AnsibleActionFail
from ansible.plugins.action import ActionBase
from ansible_collections.local.aix_chroot.plugins.plugin_utils.wrapper import (
    WRAPPER_ARGUMENT_SPEC,
    check_paths,
    install_wrapper,
    resolve_python,
)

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
    module=dict(type='str', required=True),
    args=dict(type='dict', default={}),
    **WRAPPER_ARGUMENT_SPEC,
)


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

    if short in ('shell', 'command'):
        if 'cmd' in args:
            # For a normal task, ansible-core turns 'cmd' into '_raw_params' while parsing
            # the task; before 2.19 the command module itself does not accept 'cmd'.
            if '_raw_params' in args:
                raise AnsibleActionFail(f"{module}: use either 'cmd' or '_raw_params' in args, not both.")
            args['_raw_params'] = args.pop('cmd')
        if short == 'shell':
            # ansible.builtin.shell is an action plugin over the command module.
            args['_uses_shell'] = True
        module = 'ansible.legacy.command'

    return module, args


class ActionModule(ActionBase):

    TRANSFERS_FILES = False
    _VALID_ARGS = frozenset(ARGUMENT_SPEC)
    _supports_check_mode = True
    _supports_async = False

    def run(self, tmp=None, task_vars=None):
        result = super().run(tmp, task_vars)
        del tmp

        params = self.validate_argument_spec(argument_spec=ARGUMENT_SPEC)[1]
        python, source = resolve_python(self, task_vars, params['python'])
        chroot_dir = check_paths(params['chroot_dir'], python)

        module, module_args = prepare_call(params['module'], params['args'])

        if not getattr(self._connection, 'has_pipelining', False):
            raise AnsibleActionFail(
                f"connection {self._connection.transport!r} does not support pipelining, which chroot_exec requires.")

        wrapper = install_wrapper(
            self, chroot_dir, python, params['chroot_bin'], params['inuclients'], source)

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
        result['chroot_python'] = python
        return result
