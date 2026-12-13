"""Run every standalone real Chromium scenario, reporting all failures before exiting."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


def main():
    if os.path.lexists(ROOT / 'Library'):
        raise SystemExit('Use a clean checkout without a seed Library')
    with tempfile.TemporaryDirectory(prefix='wj-browser-home-') as home:
        # Pass only platform prerequisites and explicitly selected test tools.
        allowed = {'PATH', 'SYSTEMROOT', 'WINDIR', 'SYSTEMDRIVE', 'COMSPEC',
                   'PATHEXT', 'LANG', 'LC_ALL', 'LC_CTYPE', 'NODE_PATH',
                   'CHROMIUM_PATH', 'WJ_TEST_CHROMIUM', 'WJ_EDITOR_MIN_SECONDS'}
        env = {k: v for k, v in os.environ.items() if k.upper() in allowed}
        env.update(PYTHON=sys.executable, HOME=home, USERPROFILE=home,
                   LOCALAPPDATA=home, APPDATA=home, XDG_CONFIG_HOME=home,
                   XDG_CACHE_HOME=home, XDG_DATA_HOME=home, TMP=home,
                   TEMP=home, TMPDIR=home, PYTHONDONTWRITEBYTECODE='1',
                   PYTHONNOUSERSITE='1', PYTHONIOENCODING='utf-8')
        with patch.dict(os.environ, env, clear=True):
            return run(env)


# These real Store scenarios use a different naming convention from *_ui.cjs.
# The mock-host wj_ui_integration_browser.cjs is run separately by the workflow.
REQUIRED_REAL = ('wj_standalone_layout_browser.cjs', 'wj_standalone_draft_browser.cjs',
                 'wj_learning_bundle_ui.cjs', 'wj_backup_recovery_ui.cjs',
                 'wj_workbench_layout_persistence_browser.cjs', 'wj151_history_browser.cjs',
                 'wj_rc1_editor_session.cjs')


def scenarios(directory):
    cases = set(directory.glob('*_ui.cjs'))
    for name in REQUIRED_REAL:
        path = directory / name
        if not path.is_file():
            raise RuntimeError('missing required Chromium scenario: ' + name)
        cases.add(path)
    return sorted(cases)


def run(env):
    cases = scenarios(ROOT / 'tests')
    assert cases, 'missing Chromium tests'
    failed = []
    for script in cases:
        print(f'\n=== {script.name}', flush=True)
        start = time.perf_counter()
        code = subprocess.call(['node', str(script)], env=env)
        if code:
            failed.append(script.name)
        print(f'{"FAIL" if code else "PASS"} {script.name} {time.perf_counter()-start:.2f} s', flush=True)
    print(f'Chromium scripts: {len(cases)-len(failed)} passed, {len(failed)} failed, 0 skipped', *failed)
    return bool(failed)


if __name__ == '__main__':
    raise SystemExit(main())
