import sys
import json
import re
import shutil
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path


ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT / "tools"))

from build_portable_release import build_portable_release  # noqa: E402


class PortableReleaseBuilderTests(unittest.TestCase):
    def test_tracked_text_has_no_local_user_path_email_or_named_author_field(self):
        tracked = subprocess.run(
            ["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, check=True,
        ).stdout.decode("utf-8").split("\0")
        text_suffixes = {".bat", ".csv", ".json", ".md", ".py", ".txt", ".yaml", ".yml"}
        violations = []
        for relative in tracked:
            path = ROOT / relative
            if not relative or not path.is_file() or path.suffix.casefold() not in text_suffixes:
                continue
            text = path.read_text(encoding="utf-8", errors="ignore")
            if re.search(r"(?i)[a-z]:[\\/]users[\\/]", text):
                violations.append(f"{relative}: local user path")
            if re.search(r"(?i)\b[\w.+-]+@[\w.-]+\.[a-z]{2,}\b", text):
                violations.append(f"{relative}: email")
            if re.search(r"(?im)^[ \t]*Автор предметных решений:[ \t]*\S", text):
                violations.append(f"{relative}: named author field")
        self.assertEqual(violations, [])

    def test_never_archives_library_missing_a_clip_excluded_by_copy_filter(self):
        from crane_plan.pprk_assets import validate_asset_library
        for ignored in ['__pycache__', '.pytest_cache']:
            with self.subTest(directory=ignored), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp) / 'project'
                runtime = Path(tmp) / 'runtime'
                output = Path(tmp) / 'exports'
                for directory in ['02_processed_data', '05_src', 'library', '07_docs']:
                    (root / directory).mkdir(parents=True)
                for filename in ['README.md', 'requirements-lock.txt', 'Запустить КранПлан.bat',
                                 '07_docs/USER_GUIDE.md']:
                    (root / filename).write_text('fixture', encoding='utf-8')
                (root / 'VERSION').write_text('2.1.0', encoding='utf-8')
                runtime.mkdir()
                (runtime / 'python.exe').write_bytes(b'runtime')
                assets = root / '05_src/crane_plan/assets/pprk'
                shutil.copytree(ROOT / '05_src/crane_plan/assets/pprk', assets)
                manifest = assets / 'manifest.json'
                records = json.loads(manifest.read_text(encoding='utf-8'))
                (assets / ignored).mkdir()
                (assets / 'storage.png').rename(assets / ignored / 'storage.png')
                next(r for r in records if r['asset_id'] == 'storage')['file_name'] = ignored + '/storage.png'
                manifest.write_text(json.dumps(records), encoding='utf-8')
                self.assertEqual(validate_asset_library(assets), [])
                with self.assertRaisesRegex(ValueError, 'packaged'):
                    build_portable_release(root, runtime, output)
                self.assertFalse((output / 'CranePlan_Portable_2.1.0_Windows.zip').exists())

    def test_build_contains_application_runtime_library_and_no_bytecode(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "project"
            runtime = Path(tmp) / "runtime"
            output = Path(tmp) / "exports"
            for relative in (
                "02_processed_data/cranes",
                "05_src/crane_plan/__pycache__",
                "library/cranes",
                "07_docs",
            ):
                (root / relative).mkdir(parents=True, exist_ok=True)
            (root / "02_processed_data/cranes/catalog.json").write_text("{}", encoding="utf-8")
            (root / "05_src/main.py").write_text("print('ok')", encoding="utf-8")
            (root / "05_src/crane_plan/__pycache__/ignored.pyc").write_bytes(b"cache")
            (root / "library/cranes/manifest.json").write_text("{}", encoding="utf-8")
            (root / "07_docs/USER_GUIDE.md").write_text("guide", encoding="utf-8")
            (root / "README.md").write_text("readme", encoding="utf-8")
            (root / "requirements-lock.txt").write_text("", encoding="utf-8")
            (root / "VERSION").write_text("2.1.0\n", encoding="utf-8")
            (root / "Запустить КранПлан.bat").write_text("@echo off", encoding="utf-8")
            runtime.mkdir()
            (runtime / "python.exe").write_bytes(b"runtime")
            removed = ('Lib/site-packages/numpy/tests/test_smoke.py',
                       'Lib/site-packages/pkg/test/check.py', 'Lib/test/check.py')
            retained = ('Lib/site-packages/numpy/testing/__init__.py',
                        'Lib/unittest/__init__.py', 'DLLs/_tkinter.pyd',
                        'tcl/tk8.6/tk.tcl', 'Lib/site-packages/pkg-1.dist-info/METADATA')
            for relative in removed + retained:
                target = runtime / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(b'fixture')
            (root / '05_src/tests').mkdir()
            (root / '05_src/tests/production-data.txt').write_text('keep', encoding='utf-8')
            assets = root / '05_src/crane_plan/assets/pprk'
            shutil.copytree(ROOT / '05_src/crane_plan/assets/pprk', assets)
            source_name = 'source_analogue.pdf'
            (root / 'library' / source_name).write_bytes(b'private source reference')

            # A missing manifest-listed clip must stop the build before output.
            clip = assets / 'storage.png'
            original = clip.read_bytes()
            clip.unlink()
            with self.assertRaises(ValueError):
                build_portable_release(root, runtime, output / 'invalid')
            self.assertFalse((output / 'invalid/CranePlan_Portable_2.1.0').exists())
            clip.write_bytes(original)

            release_dir, archive = build_portable_release(root, runtime, output)

            self.assertEqual(release_dir.name, "CranePlan_Portable_2.1.0")
            self.assertTrue((release_dir / "app/05_src/main.py").is_file())
            self.assertTrue((release_dir / "app/library/cranes/manifest.json").is_file())
            self.assertTrue((release_dir / "runtime/python.exe").is_file())
            for relative in removed:
                self.assertFalse((release_dir / 'runtime' / relative).exists(), relative)
            for relative in retained:
                self.assertTrue((release_dir / 'runtime' / relative).is_file(), relative)
            self.assertTrue((release_dir / 'app/05_src/tests/production-data.txt').is_file())
            self.assertTrue((release_dir / "Руководство пользователя.md").is_file())
            self.assertFalse((release_dir / "app/05_src/crane_plan/__pycache__").exists())
            self.assertFalse((release_dir / 'app/library' / source_name).exists())
            from crane_plan.pprk_assets import load_asset_manifest, validate_asset_library
            packaged_assets = release_dir / 'app/05_src/crane_plan/assets/pprk'
            self.assertEqual(validate_asset_library(packaged_assets), [])
            self.assertTrue(archive.is_file())
            with zipfile.ZipFile(archive) as package:
                names = set(package.namelist())
            for relative in removed:
                self.assertNotIn('CranePlan_Portable_2.1.0/runtime/' + relative, names)
            for relative in retained:
                self.assertIn('CranePlan_Portable_2.1.0/runtime/' + relative, names)
            self.assertIn(
                "CranePlan_Portable_2.1.0/app/05_src/main.py",
                names,
            )
            for record in load_asset_manifest():
                self.assertIn('CranePlan_Portable_2.1.0/app/05_src/crane_plan/assets/pprk/'
                              + record.file_name, names)
            self.assertFalse(any(name.endswith(source_name) for name in names))

    def test_missing_required_input_does_not_leave_partial_release(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "project"
            runtime = Path(tmp) / "runtime"
            output = Path(tmp) / "exports"
            (root / "02_processed_data").mkdir(parents=True)
            (root / "05_src").mkdir()
            (root / "VERSION").write_text("2.1.0\n", encoding="utf-8")
            runtime.mkdir()
            (runtime / "python.exe").write_bytes(b"runtime")

            with self.assertRaises(FileNotFoundError):
                build_portable_release(root, runtime, output)

            self.assertFalse((output / "CranePlan_Portable_2.1.0").exists())


if __name__ == "__main__":
    unittest.main()
