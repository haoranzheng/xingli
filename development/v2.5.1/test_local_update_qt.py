# coding: utf-8
"""Exercise the actual packaged local installer dialog using mocked MO2 APIs."""
import importlib
import os
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest import mock
import zipfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    from PyQt6 import QtWidgets
except ImportError:
    from PyQt5 import QtWidgets

ROOT = Path(__file__).resolve().parents[2]
APP = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


class QtInstallTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.package_path = Path(cls.temp.name)
        with zipfile.ZipFile(ROOT / "qa-build/xingli_Little_assistant_v2.5.1_update.zip") as z:
            z.extractall(cls.package_path)
        cls.pkg = "xingli_v251_qt_test"
        package = types.ModuleType(cls.pkg)
        package.__path__ = [str(cls.package_path / "xingli_Little_assistant")]
        sys.modules[cls.pkg] = package
        cls.core = importlib.import_module(cls.pkg + ".local_update_core")
        cls.ui = importlib.import_module(cls.pkg + ".local_update_ui")

    @classmethod
    def tearDownClass(cls):
        for name in list(sys.modules):
            if name == cls.pkg or name.startswith(cls.pkg + "."):
                del sys.modules[name]
        cls.temp.cleanup()

    def setUp(self):
        self.temp2 = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp2.cleanup)
        home = Path(self.temp2.name)
        self.mods = home / "mods"
        self.mods.mkdir()
        (self.mods / "Old").mkdir()
        (self.mods / "Old" / "file.txt").write_bytes(b"old")
        source = home / "payload"
        (source / "Old").mkdir(parents=True)
        (source / "Old" / "file.txt").write_bytes(b"updated")
        (source / "New").mkdir()
        (source / "New" / "file.txt").write_bytes(b"new")
        self.archive = self.core.build_package(source, home / "update.zip", "test-1")
        self.refresh = mock.Mock()
        mod = types.SimpleNamespace(absolutePath=lambda: str(self.mods / "Old"))
        self.organizer = types.SimpleNamespace(
            modsPath=lambda: str(self.mods),
            downloadsPath=lambda: str(home),
            refresh=self.refresh,
            modList=lambda: types.SimpleNamespace(getMod=lambda name: mod if name == "Old" else None))
        self.main = QtWidgets.QDialog()
        self.main.show()
        APP.processEvents()
        self.addCleanup(self.main.close)
        self.controller = types.SimpleNamespace(window=self.main, organizer=self.organizer)
    
    def test_select_confirm_deploy_and_refresh(self):
        real_exec = self.ui._exec
        previews, successes = [], []
        def execute(dialog):
            if isinstance(dialog, QtWidgets.QMessageBox):
                self.assertIs(dialog.parentWidget(), self.main)
                self.assertIn("更新  Old", dialog.detailedText())
                self.assertIn("新增  New", dialog.detailedText())
                previews.append(True)
                return self.ui._standard("Ok")
            self.assertIs(dialog.parentWidget(), self.main)
            self.assertTrue(dialog.isModal())
            return real_exec(dialog)
        def done(dialog, title, body):
            successes.append(body)
            dialog.accept()
        def failed(dialog, title, body):
            if isinstance(dialog, self.ui.InstallDialog):
                dialog.accept()
            self.fail("Unexpected installer failure: " + body)
        with mock.patch.object(QtWidgets.QFileDialog, "getOpenFileName", return_value=(str(self.archive), "")), \
                mock.patch.object(self.ui, "_exec", side_effect=execute), \
                mock.patch.object(QtWidgets.QMessageBox, "information", side_effect=done), \
                mock.patch.object(QtWidgets.QMessageBox, "critical", side_effect=failed):
            self.ui.show_installer(self.controller)
        self.assertEqual(previews, [True])
        self.assertEqual(len(successes), 1)
        self.assertEqual((self.mods / "Old" / "file.txt").read_bytes(), b"updated")
        self.assertEqual((self.mods / "New" / "file.txt").read_bytes(), b"new")
        self.refresh.assert_called_once_with(True)

    def test_cancel_before_writes(self):
        with mock.patch.object(QtWidgets.QFileDialog, "getOpenFileName", return_value=(str(self.archive), "")), \
                mock.patch.object(self.ui, "_exec", return_value=self.ui._standard("Cancel")):
            self.ui.show_installer(self.controller)
        self.assertEqual((self.mods / "Old" / "file.txt").read_bytes(), b"old")
        self.assertFalse((self.mods / "New").exists())
        self.refresh.assert_not_called()

    def test_special_mod_rejected(self):
        special = types.SimpleNamespace(isSeparator=lambda: True, absolutePath=lambda: str(self.mods / "Old"))
        organizer = types.SimpleNamespace(modList=lambda: types.SimpleNamespace(getMod=lambda name: special))
        with self.assertRaises(self.core.UpdateError):
            self.ui._check_mo2(organizer, self.mods, {"Old": True})


if __name__ == "__main__":
    unittest.main(verbosity=2)
