"""Behavioral coverage for CLI dispatch and the real Windows launcher."""
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from types import ModuleType

import pytest
from pypdf import PdfReader


ROOT = Path(__file__).parents[1]


def test_production_headless_smoke_uses_real_engine_and_writes_reproducible_evidence(tmp_path):
    from crane_plan.portable_smoke import run_headless_smoke

    result = run_headless_smoke(tmp_path / "smoke")

    assert result["status"] == "PASS"
    assert result["one_crane"]["search_status"] == "COMPLETE"
    assert result["one_crane"]["checked"] > 0
    assert result["one_crane"]["operation_count"] == 5
    assert result["one_crane"]["protocol_failures"] == 0
    assert result["one_crane"]["stage2_gate"] == "CURRENT"
    assert len(PdfReader(result["one_crane"]["report_path"]).pages) == 2
    assert result["two_crane"]["search_status"] == "COMPLETE"
    assert result["two_crane"]["crane_count"] == 2
    assert len(PdfReader(result["two_crane"]["report_path"]).pages) == 3
    assert result["impossible"]["search_status"] == "NO_FEASIBLE"
    assert result["impossible"]["diagnostic_count"] > 0
    assert result["deadline"]["search_status"] == "TIME_LIMITED"
    assert (tmp_path / "smoke" / "summary.json").is_file()
    assert all(len(value) == 64 for value in result["sha256"].values())


@pytest.mark.parametrize('mode,entry', [
    ('--headless-smoke', 'run_headless_smoke'),
    ('--gui-smoke', 'run_gui_smoke'),
])
def test_cli_smoke_dispatches_without_starting_normal_gui(tmp_path, monkeypatch, capsys, mode, entry):
    # GUI creation and slow smoke execution are separate integration boundaries.
    app = ModuleType('crane_plan.app')
    app.run = lambda: pytest.fail('normal GUI must not start in smoke mode')
    smoke = ModuleType('crane_plan.portable_smoke')
    def execute(output):
        output.mkdir()
        (output / 'executed').write_text(entry)
        return {'mode': entry}
    setattr(smoke, entry, execute)
    monkeypatch.setitem(sys.modules, 'crane_plan.app', app)
    monkeypatch.setitem(sys.modules, 'crane_plan.portable_smoke', smoke)
    spec = importlib.util.spec_from_file_location('launcher_main', ROOT / '05_src/main.py')
    main = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(main)
    assert callable(getattr(main, 'main', None)), 'CLI dispatch entry point is missing'
    output = tmp_path / 'smoke output'
    assert main.main([mode, '--output', str(output)]) == 0
    assert (output / 'executed').read_text() == entry
    assert json.loads(capsys.readouterr().out) == {'mode': entry}


def test_cli_reports_smoke_failure_as_nonzero(tmp_path, monkeypatch, capsys):
    app = ModuleType('crane_plan.app')
    app.run = lambda: None
    smoke = ModuleType('crane_plan.portable_smoke')
    def execute(_output):
        raise ValueError('smoke verification failed')
    smoke.run_headless_smoke = execute
    monkeypatch.setitem(sys.modules, 'crane_plan.app', app)
    monkeypatch.setitem(sys.modules, 'crane_plan.portable_smoke', smoke)
    spec = importlib.util.spec_from_file_location('launcher_main', ROOT / '05_src/main.py')
    main = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(main)
    assert callable(getattr(main, 'main', None)), 'CLI dispatch entry point is missing'
    assert main.main(['--headless-smoke', '--output', str(tmp_path)]) == 1
    captured = capsys.readouterr()
    assert not captured.out
    assert 'smoke verification failed' in captured.err


@pytest.mark.skipif(os.name != 'nt', reason='Windows BAT launcher')
def test_portable_launcher_forwards_arguments_and_python_exit_code():
    # cmd.exe still has legacy path limits.  A partition runner may set TEMP to
    # a deeply nested evidence directory, so keep this real CreateProcess/BAT
    # boundary in the repository's ignored, bounded-length evidence root.
    evidence_temp = ROOT / '.superpowers'
    evidence_temp.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='launcher-', dir=evidence_temp) as temp_dir:
        tmp_path = Path(temp_dir)
        root = tmp_path / 'КранПлан spaces'
        runtime = root / 'runtime'
        runtime.mkdir(parents=True)
        base = Path(sys.base_prefix)
        for name in ('python.exe', 'python312.dll', 'python3.dll', 'vcruntime140.dll', 'vcruntime140_1.dll'):
            if (base / name).is_file():
                shutil.copy2(base / name, runtime / name)
        shutil.copytree(base / 'Lib/encodings', runtime / 'Lib/encodings',
                        ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
        shutil.copy2(base / 'Lib/os.py', runtime / 'Lib/os.py')
        source = root / 'app/05_src'
        source.mkdir(parents=True)
        (source / 'main.py').write_text(
            "import sys\nwith open(sys.argv[1], 'w', encoding='utf-8') as f:\n"
            "    f.write('|'.join(sys.argv[2:]))\nraise SystemExit(23)\n", encoding='utf-8')
        launcher = root / 'Запустить КранПлан.bat'
        shutil.copy2(ROOT / launcher.name, launcher)
        result_path = tmp_path / 'аргументы result.txt'
        command = f'""{launcher}" "{result_path}" --headless-smoke "value with spaces""'
        result = subprocess.run(f'cmd.exe /d /s /c {command}', cwd=tmp_path,
                                capture_output=True, timeout=30)
        assert result.returncode == 23, (result.stdout, result.stderr)
        assert result_path.read_text(encoding='utf-8') == '--headless-smoke|value with spaces'
