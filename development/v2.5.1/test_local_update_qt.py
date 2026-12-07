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
            if isinstance(dialog, self.ui.SelectionDialog):
                self.assertIs(dialog.parentWidget(), self.main)
                self.assertEqual(set(dialog.selected()), {"Old", "New"})
                self.assertFalse(dialog.apply_order.isChecked())
                self.assertIn("更新  Old", dialog.items["Old"].text())
                self.assertIn("新增  New", dialog.items["New"].text())
                previews.append(True)
                return self.ui._dialog_code("Accepted")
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
                mock.patch.object(self.ui, "_exec", return_value=self.ui._dialog_code("Rejected")):
            self.ui.show_installer(self.controller)
        self.assertEqual((self.mods / "Old" / "file.txt").read_bytes(), b"old")
        self.assertFalse((self.mods / "New").exists())
        self.refresh.assert_not_called()

    def test_combined_package_requests_offline_install_only(self):
        home = self.mods.parent
        author, profile, game_data = home / "author", home / "current", home / "Data"
        for folder in (author, profile, game_data):
            folder.mkdir()
        (game_data / "Skyrim.esm").write_bytes(b"base")
        (self.mods / "Old" / "Old.esp").write_bytes(b"plugin")
        (home / "payload" / "New" / "New.esp").write_bytes(b"plugin")
        old = {"modlist.txt": b"+Old\r\n", "plugins.txt": b"*Old.esp\r\n",
               "loadorder.txt": b"Skyrim.esm\r\nOld.esp\r\n", "lockedorder.txt": b""}
        new = {"modlist.txt": b"+New\r\n+Old\r\n", "plugins.txt": b"*Old.esp\r\n*New.esp\r\n",
               "loadorder.txt": b"Skyrim.esm\r\nOld.esp\r\nNew.esp\r\n", "lockedorder.txt": b""}
        for name, blob in old.items():
            (profile / name).write_bytes(blob)
        for name, blob in new.items():
            (author / name).write_bytes(blob)
        archive = self.core.build_package(home / "payload", home / "sorted.zip", "test-2", profile=author)
        self.organizer.profilePath = lambda: str(profile)
        self.organizer.managedGame = lambda: types.SimpleNamespace(dataDirectory=lambda: str(game_data))
        self.organizer.overwritePath = lambda: str(home / "overwrite")
        def choose(dialog):
            self.assertIsInstance(dialog, self.ui.SelectionDialog)
            self.assertFalse(dialog.apply_order.isChecked())
            dialog.apply_order.setChecked(True)
            return self.ui._dialog_code("Accepted")
        with mock.patch.object(QtWidgets.QFileDialog, "getOpenFileName", return_value=(str(archive), "")), \
                mock.patch.object(self.ui, "_exec", side_effect=choose), \
                mock.patch.object(self.ui.local_update_launcher, "launch", return_value=home / "job") as launch, \
                mock.patch.object(QtWidgets.QMessageBox, "information"), \
                mock.patch.object(QtWidgets.QMessageBox, "critical") as critical:
            self.ui.show_installer(self.controller)
        critical.assert_not_called()
        launch.assert_called_once()
        args = launch.call_args.args
        self.assertEqual(args[2], self.mods.resolve())
        self.assertEqual(args[3], profile.resolve())
        self.assertEqual(args[4]["order"], new)
        self.assertFalse((self.mods / "New").exists())
        self.assertEqual((profile / "modlist.txt").read_bytes(), old["modlist.txt"])
        self.refresh.assert_not_called()

    def test_selection_only_updates_checked_mod(self):
        real_exec = self.ui._exec
        def choose(dialog):
            if isinstance(dialog, self.ui.SelectionDialog):
                dialog.set_all(False)
                self.assertFalse(dialog.install_button.isEnabled())
                dialog.items["Old"].setCheckState(self.ui._qt_enum("CheckState", "Checked"))
                self.assertEqual(dialog.selected(), ["Old"])
                self.assertTrue(dialog.install_button.isEnabled())
                return self.ui._dialog_code("Accepted")
            return real_exec(dialog)
        with mock.patch.object(QtWidgets.QFileDialog, "getOpenFileName", return_value=(str(self.archive), "")), \
                mock.patch.object(self.ui, "_exec", side_effect=choose), \
                mock.patch.object(QtWidgets.QMessageBox, "information", side_effect=lambda d, *_: d.accept()), \
                mock.patch.object(QtWidgets.QMessageBox, "critical") as critical:
            self.ui.show_installer(self.controller)
        critical.assert_not_called()
        self.assertEqual((self.mods / "Old" / "file.txt").read_bytes(), b"updated")
        self.assertFalse((self.mods / "New").exists())
        self.refresh.assert_called_once_with(True)

    def test_versioned_package_default_no_order_requests_offline(self):
        home = self.mods.parent
        source = home / "payload"
        old = home / "baseline"
        (old / "Old").mkdir(parents=True)
        (old / "Old" / "file.txt").write_bytes(b"old")
        # Build the schema 3 manifest via the packaged core and fingerprints.
        # Only the existing MOD is selected; this package has no author order.
        versions = self.core.versions
        base_hash = versions.fingerprint(versions.inventory(self.core, old / "Old"))
        target_hash = versions.fingerprint(versions.inventory(self.core, source / "Old"))
        import hashlib
        import json
        archive = home / "versioned.zip"
        blob = (source / "Old" / "file.txt").read_bytes()
        data = {"schema": 3, "product": self.core.PRODUCT, "version": "test-3", "order": None,
                "files": [{"mod": "Old", "path": "file.txt", "size": len(blob),
                           "sha256": hashlib.sha256(blob).hexdigest()}],
                "updates": {"Old": {"id": "old-mod", "version": "2", "mode": "replace",
                                    "base": {"version": "1", "sha256": base_hash},
                                    "target_sha256": target_hash, "remove": {}, "requires": {}}}}
        with zipfile.ZipFile(archive, "w") as z:
            z.writestr("mods/Old/file.txt", blob)
            z.writestr(self.core.MANIFEST, json.dumps(data))
        def choose(dialog):
            self.assertIsInstance(dialog, self.ui.SelectionDialog)
            self.assertFalse(dialog.apply_order.isEnabled())
            self.assertIn("未登记 → 2", dialog.items["Old"].text())
            self.assertIn("完整替换", dialog.items["Old"].text())
            return self.ui._dialog_code("Accepted")
        with mock.patch.object(QtWidgets.QFileDialog, "getOpenFileName", return_value=(str(archive), "")), \
                mock.patch.object(self.ui, "_exec", side_effect=choose), \
                mock.patch.object(self.ui.local_update_launcher, "launch", return_value=home / "job") as launch, \
                mock.patch.object(QtWidgets.QMessageBox, "information"), \
                mock.patch.object(QtWidgets.QMessageBox, "critical") as critical:
            self.ui.show_installer(self.controller)
        critical.assert_not_called()
        launch.assert_called_once()
        self.assertIsNone(launch.call_args.args[3])
        self.assertEqual((self.mods / "Old" / "file.txt").read_bytes(), b"old")
        self.refresh.assert_not_called()

    def test_special_mod_rejected(self):
        special = types.SimpleNamespace(isSeparator=lambda: True, absolutePath=lambda: str(self.mods / "Old"))
        organizer = types.SimpleNamespace(modList=lambda: types.SimpleNamespace(getMod=lambda name: special))
        with self.assertRaises(self.core.UpdateError):
            self.ui._check_mo2(organizer, self.mods, {"Old": True})


if __name__ == "__main__":
    unittest.main(verbosity=2)
