# GNU General Public License v3.0+ (see LICENSE or https://www.gnu.org/licenses/gpl-3.0.txt)
from __future__ import annotations

import subprocess
from unittest import mock

import pytest

from ansible.errors import AnsibleActionFail
from ansible.playbook.task import Task

from ansible_collections.local.aix_chroot.plugins.action import chroot_exec as ce
from ansible_collections.local.aix_chroot.plugins.action import chroot_setup as cs
from ansible_collections.local.aix_chroot.plugins.plugin_utils import wrapper as wr


# --- prepare_call ---------------------------------------------------------

@pytest.mark.parametrize('module', ['copy', 'ansible.builtin.template', 'ansible.legacy.script',
                                    'fetch', 'raw', 'reboot', 'set_fact', 'gather_facts'])
def test_prepare_call_refuses_builtin_actions(module):
    with pytest.raises(AnsibleActionFail, match='cannot run through chroot_exec'):
        ce.prepare_call(module, {})


@pytest.mark.parametrize('module', ['ibm.power_aix.alt_disk', 'ibm.power_aix.bosboot',
                                    'ibm.power_aix.bootlist', 'ibm.power_aix.reboot',
                                    'ibm.power_aix.lku', 'local.aix_chroot.chroot_exec'])
def test_prepare_call_refuses_live_system_modules(module):
    with pytest.raises(AnsibleActionFail, match='cannot run through chroot_exec'):
        ce.prepare_call(module, {})


def test_prepare_call_collection_module_with_builtin_short_name_is_allowed():
    # A collection module named like a refused built-in is not a built-in.
    assert ce.prepare_call('community.general.copy', {'a': 1}) == ('community.general.copy', {'a': 1})


def test_prepare_call_maps_shell_to_command():
    module, args = ce.prepare_call('ansible.builtin.shell', {'cmd': '/usr/bin/oslevel -s'})
    assert module == 'ansible.legacy.command'
    assert args == {'_raw_params': '/usr/bin/oslevel -s', '_uses_shell': True}


def test_prepare_call_maps_command():
    assert ce.prepare_call('command', {'cmd': 'true'}) == ('ansible.legacy.command', {'_raw_params': 'true'})


@pytest.mark.parametrize('module', ['shell', 'ansible.builtin.command'])
def test_prepare_call_keeps_raw_params_and_argv(module):
    assert ce.prepare_call(module, {'_raw_params': 'true'})[1]['_raw_params'] == 'true'
    args = ce.prepare_call(module, {'argv': ['/usr/bin/oslevel', '-s'], 'chdir': '/tmp'})[1]
    assert args['argv'] == ['/usr/bin/oslevel', '-s'] and args['chdir'] == '/tmp' and 'cmd' not in args


def test_prepare_call_rejects_cmd_and_raw_params_together():
    with pytest.raises(AnsibleActionFail, match="either 'cmd' or '_raw_params'"):
        ce.prepare_call('shell', {'cmd': 'true', '_raw_params': 'false'})


def test_prepare_call_leaves_cmd_of_other_modules_alone():
    assert ce.prepare_call('community.general.foo', {'cmd': 'x'})[1] == {'cmd': 'x'}


def test_prepare_call_forces_flrtvc_extend_fs_false():
    module, args = ce.prepare_call('ibm.power_aix.flrtvc', {'apar': 'sec'})
    assert module == 'ibm.power_aix.flrtvc'
    assert args == {'apar': 'sec', 'extend_fs': False}


def test_prepare_call_rejects_flrtvc_extend_fs_true():
    with pytest.raises(AnsibleActionFail, match='extend_fs'):
        ce.prepare_call('ibm.power_aix.flrtvc', {'extend_fs': True})


def test_prepare_call_does_not_mutate_input():
    original = {'apar': 'sec'}
    ce.prepare_call('ibm.power_aix.flrtvc', original)
    assert original == {'apar': 'sec'}


def test_prepare_call_passes_other_modules_through():
    args = {'action': 'list'}
    assert ce.prepare_call('ibm.power_aix.emgr', args) == ('ibm.power_aix.emgr', args)


# --- wrapper script and install command -----------------------------------

def test_wrapper_script_with_inuclients():
    text = wr.wrapper_script('/usr/sbin/chroot', '/alt_inst', '/opt/freeware/bin/python3', True)
    assert text == ('#!/bin/sh\nINUCLIENTS=1; export INUCLIENTS\n'
                    'exec /usr/sbin/chroot /alt_inst /opt/freeware/bin/python3 "$@"\n')


def test_wrapper_script_without_inuclients_quotes_paths():
    text = wr.wrapper_script('/usr/sbin/chroot', "/alt inst", '/opt/freeware/bin/python3', False)
    assert 'INUCLIENTS' not in text
    assert "exec /usr/sbin/chroot '/alt inst' /opt/freeware/bin/python3" in text


def _run_install(tmp_path, chroot_dir, python, chroot_bin):
    cmd = wr.install_command(str(chroot_bin), str(chroot_dir), python, True)
    env = {'HOME': str(tmp_path / 'home'), 'PATH': '/usr/bin:/bin'}
    return subprocess.run(['/bin/sh', '-c', cmd], capture_output=True, text=True, env=env)


@pytest.fixture
def fake_tree(tmp_path):
    root = tmp_path / 'alt_inst'
    (root / 'opt/freeware/bin').mkdir(parents=True)
    py = root / 'opt/freeware/bin/python3'
    py.write_text('#!/bin/sh\n')
    py.chmod(0o755)
    chroot_bin = tmp_path / 'chroot'
    chroot_bin.write_text('#!/bin/sh\n')
    chroot_bin.chmod(0o755)
    (tmp_path / 'home').mkdir()
    return root, chroot_bin


def test_install_command_writes_wrapper(tmp_path, fake_tree):
    root, chroot_bin = fake_tree
    res = _run_install(tmp_path, root, '/opt/freeware/bin/python3', chroot_bin)
    assert res.returncode == 0, res.stderr
    path = res.stdout.strip().splitlines()[-1]
    assert path.startswith(str(tmp_path / 'home/.ansible/aix_chroot/python_'))
    with open(path) as f:
        assert f.read() == wr.wrapper_script(str(chroot_bin), str(root), '/opt/freeware/bin/python3', True)
    import os
    import stat
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o700


@pytest.mark.parametrize('case, expected', [
    ('no_chroot', wr.RC_NO_CHROOT),
    ('no_python', wr.RC_NO_PYTHON),
    ('no_chroot_bin', wr.RC_NO_CHROOT_BIN),
])
def test_install_command_checks(tmp_path, fake_tree, case, expected):
    root, chroot_bin = fake_tree
    if case == 'no_chroot':
        root = tmp_path / 'missing'
    python = '/usr/bin/python3' if case == 'no_python' else '/opt/freeware/bin/python3'
    if case == 'no_chroot_bin':
        chroot_bin = tmp_path / 'missing_chroot'
    assert _run_install(tmp_path, root, python, chroot_bin).returncode == expected


# --- run() ------------------------------------------------------------------

def _action(args, install_rc=0, install_out='/root/.ansible/aix_chroot/python_abc\n', pipelining=False,
            plugin=ce):
    task = Task()
    task.args = args
    task.async_val = 0
    task.check_mode = False
    connection = mock.MagicMock()
    connection.has_pipelining = True
    connection.transport = 'ssh'
    options = {'pipelining': pipelining}
    connection.get_option.side_effect = options.get
    connection.set_option.side_effect = options.__setitem__
    connection._shell.tmpdir = None
    templar = mock.MagicMock()
    templar.template.side_effect = lambda v: v.replace('{{ host_python }}', '/opt/freeware/libexec/python3.9_32')
    action = plugin.ActionModule(task, connection, mock.MagicMock(), loader=None, templar=templar,
                                 shared_loader_obj=None)
    action._low_level_execute_command = mock.MagicMock(
        return_value={'rc': install_rc, 'stdout': install_out, 'stderr': 'boom'})
    seen = {}

    def execute_module(module_name, module_args, task_vars):
        seen.update(module=module_name, args=module_args,
                    interpreter=task_vars['ansible_python_interpreter'], pipelining=options['pipelining'])
        return {'changed': True, 'rc': 0}

    action._execute_module = mock.MagicMock(side_effect=execute_module)
    return action, seen, options


def test_run_executes_module_through_wrapper_with_pipelining():
    action, seen, options = _action({'chroot_dir': '/alt_inst/', 'module': 'ibm.power_aix.flrtvc',
                                     'args': {'apar': 'sec'}})
    result = action.run(task_vars={'ansible_python_interpreter': '/opt/freeware/bin/python3'})
    assert seen == {'module': 'ibm.power_aix.flrtvc', 'args': {'apar': 'sec', 'extend_fs': False},
                    'interpreter': '/root/.ansible/aix_chroot/python_abc', 'pipelining': True}
    assert options['pipelining'] is False  # restored afterwards
    assert result['changed'] is True
    assert result['chroot_dir'] == '/alt_inst'
    assert result['chroot_module'] == 'ibm.power_aix.flrtvc'


@pytest.mark.parametrize('rc, message', [
    (wr.RC_NO_CHROOT, 'Is the alternate rootvg mounted'),
    (wr.RC_NO_PYTHON, 'Set the python option'),
    (wr.RC_NO_CHROOT_BIN, 'not found on the managed host'),
    (1, 'Failed to install'),
])
def test_run_reports_install_failures(rc, message):
    action, seen, _ = _action({'chroot_dir': '/alt_inst', 'module': 'ibm.power_aix.emgr'}, install_rc=rc)
    with pytest.raises(AnsibleActionFail, match=message):
        action.run(task_vars={})
    assert not seen


@pytest.mark.parametrize('chroot_dir', ['/', 'alt_inst'])
def test_run_rejects_bad_chroot_dir(chroot_dir):
    action, _, _ = _action({'chroot_dir': chroot_dir, 'module': 'ibm.power_aix.emgr'})
    with pytest.raises(AnsibleActionFail, match='absolute path'):
        action.run(task_vars={})
    action._low_level_execute_command.assert_not_called()


def test_run_requires_pipelining_capable_connection():
    action, _, _ = _action({'chroot_dir': '/alt_inst', 'module': 'ibm.power_aix.emgr'})
    action._connection.has_pipelining = False
    with pytest.raises(AnsibleActionFail, match='pipelining'):
        action.run(task_vars={})


def test_run_restores_pipelining_when_module_raises():
    action, _, options = _action({'chroot_dir': '/alt_inst', 'module': 'ibm.power_aix.emgr'}, pipelining=False)
    action._execute_module.side_effect = RuntimeError('module crashed')
    with pytest.raises(RuntimeError):
        action.run(task_vars={})
    assert options['pipelining'] is False


# --- chroot_setup -------------------------------------------------------------

def test_setup_returns_interpreter_without_running_a_module():
    action, seen, options = _action({'chroot_dir': '/alt_inst/'}, plugin=cs)
    result = action.run(task_vars={})
    assert result['interpreter'] == '/root/.ansible/aix_chroot/python_abc'
    assert result['chroot_dir'] == '/alt_inst'
    assert result['changed'] is False
    assert 'ansible_pipelining: true' in result['msg']
    assert not seen
    assert options['pipelining'] is False
    cmd = action._low_level_execute_command.call_args[0][0]
    assert cmd == wr.install_command('/usr/sbin/chroot', '/alt_inst', '/opt/freeware/bin/python3', True)


def test_setup_passes_options_to_wrapper():
    action, _, _ = _action({'chroot_dir': '/alt_inst', 'python': '/usr/bin/python3',
                            'chroot_bin': '/usr/bin/chroot', 'inuclients': False}, plugin=cs)
    action.run(task_vars={})
    cmd = action._low_level_execute_command.call_args[0][0]
    assert cmd == wr.install_command('/usr/bin/chroot', '/alt_inst', '/usr/bin/python3', False)


def test_setup_rejects_module_option():
    action, _, _ = _action({'chroot_dir': '/alt_inst', 'module': 'ibm.power_aix.emgr'}, plugin=cs)
    with pytest.raises(AnsibleActionFail):
        action.run(task_vars={})


@pytest.mark.parametrize('rc, message', [
    (wr.RC_NO_CHROOT, 'Is the alternate rootvg mounted'),
    (wr.RC_NO_PYTHON, 'Set the python option'),
])
def test_setup_reports_install_failures(rc, message):
    action, _, _ = _action({'chroot_dir': '/alt_inst'}, install_rc=rc, plugin=cs)
    with pytest.raises(AnsibleActionFail, match=message):
        action.run(task_vars={})


def test_setup_requires_pipelining_capable_connection():
    action, _, _ = _action({'chroot_dir': '/alt_inst'}, plugin=cs)
    action._connection.has_pipelining = False
    with pytest.raises(AnsibleActionFail, match='pipelining'):
        action.run(task_vars={})


# --- python resolution -------------------------------------------------------

HOST_PY = '/opt/freeware/libexec/python3.9_32'


@pytest.mark.parametrize('plugin', [ce, cs])
@pytest.mark.parametrize('host_value, expected', [
    (HOST_PY, HOST_PY),
    ('{{ host_python }}', HOST_PY),                         # templated
    (None, wr.DEFAULT_PYTHON),                              # not set
    ('auto', wr.DEFAULT_PYTHON),                            # discovery
    ('auto_silent', wr.DEFAULT_PYTHON),
    ('python3', wr.DEFAULT_PYTHON),                         # not absolute
    ('/root/.ansible/aix_chroot/python_abc', wr.DEFAULT_PYTHON),  # inside a chroot_setup block
])
def test_python_comes_from_host_interpreter(plugin, host_value, expected):
    args = {'chroot_dir': '/alt_inst'}
    if plugin is ce:
        args['module'] = 'ansible.builtin.ping'
    action, _, _ = _action(args, plugin=plugin)
    task_vars = {} if host_value is None else {'ansible_python_interpreter': host_value}
    result = action.run(task_vars=task_vars)
    cmd = action._low_level_execute_command.call_args[0][0]
    assert cmd == wr.install_command('/usr/sbin/chroot', '/alt_inst', expected, True)
    assert result['chroot_python' if plugin is ce else 'python'] == expected


@pytest.mark.parametrize('plugin', [ce, cs])
def test_python_option_wins_over_host_interpreter(plugin):
    args = {'chroot_dir': '/alt_inst', 'python': '/usr/bin/python3'}
    if plugin is ce:
        args['module'] = 'ansible.builtin.ping'
    action, _, _ = _action(args, plugin=plugin)
    action.run(task_vars={'ansible_python_interpreter': HOST_PY})
    cmd = action._low_level_execute_command.call_args[0][0]
    assert cmd == wr.install_command('/usr/sbin/chroot', '/alt_inst', '/usr/bin/python3', True)


def test_missing_python_error_names_its_source():
    action, _, _ = _action({'chroot_dir': '/alt_inst', 'module': 'ansible.builtin.ping'},
                           install_rc=wr.RC_NO_PYTHON)
    with pytest.raises(AnsibleActionFail, match=r'python3.9_32 \(from ansible_python_interpreter\) not found'):
        action.run(task_vars={'ansible_python_interpreter': HOST_PY})
