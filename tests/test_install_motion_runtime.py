"""Exercise the installed motion bundle outside the development dependency tree."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which('node')
pytestmark = pytest.mark.skipif(NODE is None, reason='Node is required for the installed recorder')


def fixture_package(tmp_path: Path) -> tuple[Path, Path, dict[str, str]]:
    package = tmp_path / 'plugin'
    helper = package / 'scripts/extract/motion-runtime.mjs'
    helper.parent.mkdir(parents=True)
    shutil.copy2(ROOT / 'scripts/extract/motion-runtime.mjs', helper)
    shutil.copy2(ROOT / 'scripts/extract/motion-runtime-lock.json',helper.with_name('motion-runtime-lock.json'))
    for filename in ('package.json', 'package-lock.json'):
        shutil.copy2(ROOT / filename, package / filename)
    env = os.environ.copy()
    env.update(HOME=str(tmp_path / 'home'), XDG_CACHE_HOME=str(tmp_path / 'cache'))
    return package, helper, env


def node(helper: Path, env: dict[str, str], *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([NODE or 'node', str(helper), *args], cwd=helper.parent,
                          env=env, capture_output=True, text=True, timeout=15)


def write_runtime(folder: Path, version: str) -> None:
    runtime = folder / 'node_modules/playwright-core'
    runtime.mkdir(parents=True)
    (runtime / 'package.json').write_text(json.dumps({'version': version, 'main': 'index.cjs'}))
    (runtime / 'index.cjs').write_text('module.exports={chromium:{marker:"pinned-runtime"}};')


def test_recorder_missing_runtime_fails_without_installing(tmp_path: Path) -> None:
    package, helper, env = fixture_package(tmp_path)
    result = node(helper, env, '--check')
    assert result.returncode == 1
    version = json.loads((package / 'package.json').read_text())['dependencies']['playwright-core']
    assert f'playwright-core {version} is unavailable' in result.stderr
    assert '--no-deps' in result.stderr
    assert not (tmp_path / 'cache').exists()
    assert not (package / 'node_modules').exists()


def test_only_pinned_local_or_shared_runtime_resolves(tmp_path: Path) -> None:
    package, helper, env = fixture_package(tmp_path)
    version = json.loads((package / 'package.json').read_text())['dependencies']['playwright-core']
    write_runtime(package, '0.0.1')
    env['NODE_PATH'] = str(ROOT / 'node_modules')
    assert node(helper, env, '--check').returncode == 1
    code = "import {runtimePlan} from './motion-runtime.mjs'; console.log(runtimePlan().cache);"
    query = subprocess.run([NODE or 'node', '--input-type=module', '-e', code], cwd=helper.parent,
                           env=env, capture_output=True, text=True, check=True, timeout=15)
    shared = Path(query.stdout.strip())
    write_runtime(shared, version)
    assert node(helper, env, '--check').stdout.strip() == f'playwright-core {version}'
    shutil.rmtree(package / 'node_modules')
    assert node(helper, env, '--check').returncode == 0
    env['PATH'] = ''
    env['npm_config_offline'] = 'true'
    assert node(helper, env, '--install').returncode == 0


def test_runtime_rejects_manifest_lock_disagreement(tmp_path: Path) -> None:
    package, helper, env = fixture_package(tmp_path)
    lock = json.loads((package / 'package-lock.json').read_text())
    lock['packages']['node_modules/playwright-core']['version'] = '0.0.1'
    (package / 'package-lock.json').write_text(json.dumps(lock))
    result = node(helper, env, '--check')
    assert result.returncode == 1
    assert 'matching package-lock.json integrity' in result.stderr


def test_real_staging_keeps_runtime_pins_and_three_public_skills(tmp_path: Path) -> None:
    """A relocated host source cannot rely on the checkout or its node_modules."""
    source = tmp_path / 'candidate'
    source.mkdir()
    installer = (ROOT / 'install.sh').read_text()
    match = re.search(r'^CODEX_PLUGIN_PROJECTION_ITEMS="([^"]+)"', installer, re.M)
    assert match
    ignored = shutil.ignore_patterns('node_modules', '.venv', '__pycache__', '*.pyc')
    for item in match[1].split() + ['skills']:
        old = ROOT / item
        if old.is_dir():
            shutil.copytree(old, source / item, ignore=ignored)
        elif old.exists():
            shutil.copy2(old, source / item)
    functions = installer.rsplit('\nmain "$@"', 1)[0]
    functions += '\nINSTALL_CLAUDE=0\nprepare_plugin_projection\nprepare_claude_plugin_source\n'
    (source / 'functions.sh').write_text(functions)
    home = tmp_path / 'home'
    stage = tmp_path / 'staged'
    env = os.environ.copy()
    env.update(HOME=str(home), CODEX_HOME=str(home / '.codex'),
               UI_CLONE_CLAUDE_SRC_DIR=str(stage), XDG_CACHE_HOME=str(tmp_path / 'cache'))
    result = subprocess.run(['bash', str(source / 'functions.sh'), '--no-deps', '--no-marketplace'],
                            cwd=tmp_path, env=env, capture_output=True, text=True, timeout=45)
    assert result.returncode == 0, result.stdout + result.stderr
    relocated = tmp_path / 'relocated'
    shutil.copytree(stage, relocated)
    shutil.rmtree(source)
    shutil.rmtree(stage)
    assert sorted(p.name for p in (relocated / 'skills').iterdir()) == [
        'ui-capture', 'ui-reverse-engineering', 'visual-debug']
    assert not list(relocated.rglob('node_modules'))
    assert not [p for p in relocated.rglob('*') if p.is_symlink()]
    assert (relocated / 'package-lock.json').read_bytes() == (ROOT / 'package-lock.json').read_bytes()
    for recorder in ('capture-replay-track', 'capture-timing-audit', 'capture-input-audit'):
        text = (relocated / 'scripts/extract' / f'{recorder}.mjs').read_text()
        assert 'loadMotionRuntime()' in text
        assert 'from "playwright-core"' not in text
    helper = relocated / 'scripts/extract/motion-runtime.mjs'
    assert node(helper, env, '--check').returncode == 1
    version = json.loads((relocated / 'package.json').read_text())['dependencies']['playwright-core']
    code = "import {runtimePlan} from './motion-runtime.mjs'; console.log(runtimePlan().cache);"
    shared = subprocess.run([NODE or 'node', '--input-type=module', '-e', code], cwd=helper.parent,
                            env=env, capture_output=True, text=True, check=True, timeout=15)
    write_runtime(Path(shared.stdout.strip()), version)
    assert node(helper, env, '--check').returncode == 0


def test_runtime_entrypoint_works_through_a_symlink(tmp_path: Path) -> None:
    package, helper, env = fixture_package(tmp_path)
    link = tmp_path / 'runtime.mjs'
    link.symlink_to(helper)
    result = node(link, env, '--check')
    assert result.returncode == 1
    assert 'is unavailable' in result.stderr


def test_npm_style_bundle_uses_shipped_runtime_integrity(tmp_path: Path) -> None:
    package, helper, env = fixture_package(tmp_path)
    (package / 'package-lock.json').unlink()
    version = json.loads((package / 'package.json').read_text())['dependencies']['playwright-core']
    write_runtime(package, version)
    assert node(helper, env, '--check').stdout.strip() == f'playwright-core {version}'


def test_shipped_runtime_integrity_agrees_with_lockfile() -> None:
    pin = json.loads((ROOT / 'scripts/extract/motion-runtime-lock.json').read_text())
    lock = json.loads((ROOT / 'package-lock.json').read_text())
    assert pin == lock['packages']['node_modules/playwright-core']
