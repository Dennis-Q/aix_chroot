# Copyright: aix_chroot contributors
# GNU General Public License v3.0+ (see LICENSE or https://www.gnu.org/licenses/gpl-3.0.txt)
"""Action plugin: install the chroot interpreter wrapper and return its path.

Use the returned ``interpreter`` as ``ansible_python_interpreter`` on a block,
together with ``ansible_pipelining: true``, to run the block's tasks unchanged
inside the chroot.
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


class ActionModule(ActionBase):

    TRANSFERS_FILES = False
    _VALID_ARGS = frozenset(WRAPPER_ARGUMENT_SPEC)
    _supports_check_mode = True
    _supports_async = False

    def run(self, tmp=None, task_vars=None):
        result = super().run(tmp, task_vars)
        del tmp

        params = self.validate_argument_spec(argument_spec=WRAPPER_ARGUMENT_SPEC)[1]
        python, source = resolve_python(self, task_vars, params['python'])
        chroot_dir = check_paths(params['chroot_dir'], python)

        if not getattr(self._connection, 'has_pipelining', False):
            raise AnsibleActionFail(
                f"connection {self._connection.transport!r} does not support pipelining, "
                "which running tasks inside the chroot requires.")

        # Installed in check mode too: the tasks that use it may run in check mode as well.
        interpreter = install_wrapper(
            self, chroot_dir, python, params['chroot_bin'], params['inuclients'], source)

        result.update(
            changed=False,
            interpreter=interpreter,
            chroot_dir=chroot_dir,
            python=python,
            msg=(f"Use interpreter {interpreter} with ansible_pipelining: true "
                 f"to run tasks inside {chroot_dir}."),
        )
        return result
