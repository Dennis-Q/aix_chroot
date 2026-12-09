# Copyright: aix_chroot contributors
# GNU General Public License v3.0+ (see LICENSE or https://www.gnu.org/licenses/gpl-3.0.txt)
"""Controller-side helpers shared by the chroot_exec and chroot_setup action plugins.

They install, on the managed host, a small interpreter wrapper that runs
``chroot <chroot_dir> <python>``. A module run with that wrapper as its Python
interpreter, with pipelining on, runs entirely inside the chroot.
"""
from __future__ import annotations

import hashlib
import posixpath
import shlex

from ansible.errors import AnsibleActionFail

WRAPPER_ARGUMENT_SPEC = dict(
    chroot_dir=dict(type='path', required=True),
    python=dict(type='str'),
    chroot_bin=dict(type='str', default='/usr/sbin/chroot'),
    inuclients=dict(type='bool', default=True),
)

DEFAULT_PYTHON = '/opt/freeware/bin/python3'
WRAPPER_DIR = '.ansible/aix_chroot'
RC_NO_CHROOT, RC_NO_PYTHON, RC_NO_CHROOT_BIN = 3, 4, 5


def resolve_python(action, task_vars, python):
    """Return (python, source): the interpreter to run inside the chroot, and where it came from.

    Order: the python option, then the host's ansible_python_interpreter when it is an
    absolute path, then DEFAULT_PYTHON. The chroot is a clone of the host's rootvg, so the
    host's interpreter normally exists inside it at the same path.
    """
    if python:
        return python, 'the python option'
    value = (task_vars or {}).get('ansible_python_interpreter')
    if isinstance(value, str) and value.strip():
        value = action._templar.template(value)
    if isinstance(value, str):
        value = value.strip()
        # 'auto', 'auto_silent' etc. and relative names are ignored; so is a chroot wrapper,
        # which is what ansible_python_interpreter is inside a chroot_setup block.
        if posixpath.isabs(value) and f'/{WRAPPER_DIR}/python_' not in value:
            return value, 'ansible_python_interpreter'
    return DEFAULT_PYTHON, 'the default'


def check_paths(chroot_dir, python):
    """Validate chroot_dir and python; return the normalised chroot_dir."""
    chroot_dir = posixpath.normpath(chroot_dir)
    if not posixpath.isabs(chroot_dir) or chroot_dir == '/':
        raise AnsibleActionFail(f"chroot_dir must be an absolute path other than '/', got {chroot_dir!r}.")
    if not posixpath.isabs(python):
        raise AnsibleActionFail(f"python must be an absolute path inside the chroot, got {python!r}.")
    return chroot_dir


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


def install_wrapper(action, chroot_dir, python, chroot_bin, inuclients, source='the python option'):
    """Install the wrapper through an action plugin's connection and return its path."""
    res = action._low_level_execute_command(install_command(chroot_bin, chroot_dir, python, inuclients))
    rc = res.get('rc')
    if rc == RC_NO_CHROOT:
        raise AnsibleActionFail(f"{chroot_dir} does not exist on the managed host. Is the alternate rootvg mounted?")
    if rc == RC_NO_PYTHON:
        raise AnsibleActionFail(
            f"{python} (from {source}) not found inside {chroot_dir}. Set the python option.")
    if rc == RC_NO_CHROOT_BIN:
        raise AnsibleActionFail(f"{chroot_bin} not found on the managed host.")
    stdout_lines = [line for line in res.get('stdout', '').splitlines() if line.strip()]
    if rc != 0 or not stdout_lines:
        raise AnsibleActionFail(
            f"Failed to install the chroot interpreter wrapper (rc={rc}): {res.get('stderr', '').strip()}")
    return stdout_lines[-1].strip()
