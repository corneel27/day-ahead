"""Verify preview isolation and preservation without installing dependencies."""

import importlib.util
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import yaml

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("setup_environment", ROOT / "scripts/setup_environment.py")
SETUP = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(SETUP)


class PreviewSetupTests(unittest.TestCase):
    def test_bootstrap_imports_without_site_packages(self):
        subprocess.run([
            sys.executable, "-I", "-S", "-c",
            "import runpy; runpy.run_path(__import__('sys').argv[1])",
            str(ROOT / "scripts/setup_environment.py"),
        ], check=True, capture_output=True, text=True)

    def test_preview_preparation_runs_in_installed_environment(self):
        with tempfile.TemporaryDirectory() as directory:
            python = Path(directory) / "python"
            python.touch()
            with patch.object(SETUP, "PYTHON", python), patch.object(sys, "platform", "linux"), \
                    patch.object(SETUP, "run") as run, patch.object(SETUP, "prepare_preview") as prepare:
                SETUP.main()
        prepare.assert_not_called()
        self.assertIn(
            ((str(python), str(ROOT / "scripts/setup_environment.py"), "--prepare-preview"), {}),
            run.call_args_list,
        )

    def test_repeat_setup_preserves_preview_and_application_data(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            application = root / "dao/data"
            application.mkdir(parents=True)
            (application / "options_example.yaml").write_text("homeassistant: {}\n")
            original = application / "options.yaml"
            original.write_text("private: unchanged\n")
            preview = root / ".local/web-data"
            with patch.object(SETUP, "ROOT", root), patch.object(SETUP, "DATA", preview):
                SETUP.prepare_preview()
                self.assertEqual(yaml.safe_load((preview / "options.yaml").read_text())["homeassistant"]["address"], "http://127.0.0.1:8123")
                self.assertEqual((preview / "secrets.yaml").read_text(), "{}\n")
                (preview / "options.yaml").write_text("edited: true\n")
                (preview / "secrets.yaml").write_text('{"edited": true}')
                SETUP.prepare_preview()
                self.assertEqual((preview / "options.yaml").read_text(), "edited: true\n")
                self.assertEqual((preview / "secrets.yaml").read_text(), '{"edited": true}')
                self.assertEqual(original.read_text(), "private: unchanged\n")
                self.assertTrue((preview / "images").is_dir())
                self.assertTrue((preview / "log").is_dir())


if __name__ == "__main__":
    unittest.main()
