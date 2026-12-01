# coding: utf-8
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile
import local_update_core as core
import local_update_order as order
from offline_update import perform, wait_for_mo2, no_mo2
import shutil
import subprocess
import threading
import time


class CombinedTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        home = Path(temp.name)
        self.root = home / "mods"
        self.profile = home / "profiles" / "User"
        self.author = home / "author-profile"
        self.data = home / "Data"
        self.source = home / "payload"
        for folder in (self.root / "A", self.profile, self.author, self.data, self.source / "A", self.source / "B"):
            folder.mkdir(parents=True)
        (self.root / "A" / "file.txt").write_bytes(b"old")
        (self.root / "A" / "A.esp").write_bytes(b"old")
        (self.source / "A" / "file.txt").write_bytes(b"new")
        (self.source / "B" / "B.esp").write_bytes(b"new plugin")
        (self.data / "Skyrim.esm").write_bytes(b"base")
        (self.data / "Dawnguard.esm").write_bytes(b"base")
        self.old = {"modlist.txt": b"+A\r\n*DLC: Dawnguard\r\n", "plugins.txt": b"*A.esp\r\n",
                    "loadorder.txt": b"Skyrim.esm\r\nDawnguard.esm\r\nA.esp\r\n", "lockedorder.txt": b""}
        self.new = {"modlist.txt": b"+B\r\n+A\r\n*DLC: Dawnguard\r\n", "plugins.txt": b"*A.esp\r\n*B.esp\r\n",
                    "loadorder.txt": b"Skyrim.esm\r\nDawnguard.esm\r\nA.esp\r\nB.esp\r\n", "lockedorder.txt": b"B.esp|3\r\n"}
        for name, blob in self.old.items():
            (self.profile / name).write_bytes(blob)
        for name, blob in self.new.items():
            (self.author / name).write_bytes(blob)
        (self.profile / "Skyrim.ini").write_bytes(b"keep")
        self.archive = home / "update.zip"

    def package(self):
        core.build_package(self.source, self.archive, "test", profile=self.author)
        info = core.inspect_package(self.archive)
        return {"archive": str(self.archive), "mods": str(self.root),
                "digest": info["digest"], "targets": core.targets(self.root, info),
                "profile": str(self.profile), "data_dirs": [str(self.data)]}

    def verify_originals(self):
        self.assertEqual((self.root / "A" / "file.txt").read_bytes(), b"old")
        self.assertFalse((self.root / "B").exists())
        self.assertEqual(core.read_order_files(self.profile), self.old)

    def test_combined_commit(self):
        job = self.package()
        result = perform(job, guard=lambda: None)
        self.assertEqual((self.root / "A" / "file.txt").read_bytes(), b"new")
        self.assertTrue((self.root / "B" / "B.esp").is_file())
        self.assertEqual(core.read_order_files(self.profile), self.new)
        self.assertEqual(core.read_order_files(Path(result["profile_backup"])), self.old)
        self.assertEqual((self.profile / "Skyrim.ini").read_bytes(), b"keep")
        self.assertEqual((Path(result["backup"]) / "A" / "file.txt").read_bytes(), b"old")

    def test_failed_order_write_rolls_back_mods_and_order(self):
        job = self.package()
        real = order.atomic_write
        def fail_once(path, blob):
            if path.name == "plugins.txt" and path.parent.samefile(self.profile) and blob == self.new["plugins.txt"]:
                raise OSError("simulated profile write failure")
            return real(path, blob)
        with patch.object(core.order, "atomic_write", side_effect=fail_once):
            with self.assertRaises(OSError):
                perform(job, guard=lambda: None)
        self.verify_originals()

    def test_missing_locked_file_rolls_back_if_late_verification_fails(self):
        job = self.package()
        (self.profile / "lockedorder.txt").unlink()
        real = core.read_order_files
        def fail_after_write(profile, allow_missing_lock=False):
            data = real(profile, allow_missing_lock)
            if not allow_missing_lock and profile.samefile(self.profile):
                raise OSError("simulated verification failure after all four writes")
            return data
        with patch.object(core, "read_order_files", side_effect=fail_after_write):
            with self.assertRaises(OSError):
                perform(job, guard=lambda: None)
        self.assertFalse((self.profile / "lockedorder.txt").exists())
        self.assertFalse((self.root / "B").exists())
        self.assertEqual((self.root / "A" / "file.txt").read_bytes(), b"old")
        for name in ("modlist.txt", "plugins.txt", "loadorder.txt"):
            self.assertEqual((self.profile / name).read_bytes(), self.old[name])

    def test_missing_plugin_fails_before_commit(self):
        (self.source / "B" / "B.esp").rename(self.source / "B" / "missing.esp")
        job = self.package()
        with self.assertRaisesRegex(ValueError, "缺失的插件"):
            perform(job, guard=lambda: None)
        self.verify_originals()

    def test_extra_local_mod_is_not_silently_disabled(self):
        job = self.package()
        (self.root / "LocalOnly").mkdir()
        (self.profile / "modlist.txt").write_bytes(b"+LocalOnly\r\n+A\r\n*DLC: Dawnguard\r\n")
        with self.assertRaisesRegex(ValueError, "未包含当前档案 MOD"):
            perform(job, guard=lambda: None)
        self.assertFalse((self.root / "B").exists())

    def test_guard_blocks_live_mo2(self):
        job = self.package()
        def denied():
            raise RuntimeError("MO2 running")
        with self.assertRaisesRegex(RuntimeError, "MO2 running"):
            perform(job, guard=denied)
        self.verify_originals()

    @unittest.skipUnless(os.name == "nt", "Windows process-handle test")
    def test_wait_for_exact_mo2_named_process_before_install(self):
        # Use an inert system executable with the MO2 image name, not a real game.
        folder = self.profile.parent / "process-fixture"
        folder.mkdir()
        binary = folder / "ModOrganizer.exe"
        shutil.copyfile(Path(os.environ["SystemRoot"]) / "System32" / "ping.exe", binary)
        proc = subprocess.Popen([str(binary), "-n", "20", "127.0.0.1"],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                creationflags=0x08000000)
        finished, errors = [], []
        def wait():
            try:
                wait_for_mo2(proc.pid, folder)
                finished.append(True)
            except Exception as exc:
                errors.append(exc)
        thread = threading.Thread(target=wait, daemon=True)
        try:
            thread.start()
            deadline = time.monotonic() + 10
            while not (folder / "ready").is_file() and not errors and time.monotonic() < deadline:
                time.sleep(0.05)
            self.assertTrue((folder / "ready").is_file(), repr(errors))
            self.assertFalse(finished)
            with self.assertRaisesRegex(RuntimeError, "MO2 正在运行"):
                no_mo2()
            self.verify_originals()
        finally:
            if proc.poll() is None:
                proc.terminate()
            proc.wait(timeout=10)
            thread.join(timeout=10)
        self.assertFalse(thread.is_alive())
        self.assertEqual(errors, [])
        self.assertEqual(finished, [True])

    def test_partial_update_ignores_author_order_and_keeps_custom_mods(self):
        job = self.package()
        custom = self.root / "Custom"
        custom.mkdir()
        (custom / "custom.txt").write_bytes(b"keep")
        (self.profile / "modlist.txt").write_bytes(b"+Custom\r\n" + self.old["modlist.txt"])
        original = core.read_order_files(self.profile)
        result = core.install_package(job["archive"], job["mods"], job["digest"],
                                      {"A": True}, selected_mods=["A"], apply_order=False)
        self.assertEqual(result["mods"], ["A"])
        self.assertFalse(result["order_applied"])
        self.assertEqual((self.root / "A" / "file.txt").read_bytes(), b"new")
        self.assertFalse((self.root / "B").exists())
        self.assertEqual((custom / "custom.txt").read_bytes(), b"keep")
        self.assertEqual(core.read_order_files(self.profile), original)
        self.assertIsNone(result["profile_backup"])

    def test_only_new_mod_keeps_old_mod_and_order_untouched(self):
        job = self.package()
        result = core.install_package(job["archive"], job["mods"], job["digest"],
                                      {"B": False}, selected_mods=["B"], apply_order=False)
        self.assertEqual(result["mods"], ["B"])
        self.assertEqual((self.root / "A" / "file.txt").read_bytes(), b"old")
        self.assertTrue((self.root / "B" / "B.esp").is_file())
        self.assertEqual(core.read_order_files(self.profile), self.old)

    def test_partial_author_order_can_use_existing_unselected_mod(self):
        job = self.package()
        job.update(selected_mods=["B"], targets={"B": False}, apply_order=True)
        result = perform(job, guard=lambda: None)
        self.assertEqual(result["mods"], ["B"])
        self.assertTrue(result["order_applied"])
        self.assertEqual((self.root / "A" / "file.txt").read_bytes(), b"old")
        self.assertEqual(core.read_order_files(self.profile), self.new)

    def test_partial_author_order_rejects_skipped_missing_new_mod(self):
        job = self.package()
        job.update(selected_mods=["A"], targets={"A": True}, apply_order=True)
        with self.assertRaisesRegex(ValueError, "缺失或名称不一致的 MOD"):
            perform(job, guard=lambda: None)
        self.verify_originals()

    def test_empty_unknown_or_duplicate_selection_refused(self):
        job = self.package()
        for selection in ([], ["missing"], ["A", "A"], "A"):
            with self.subTest(selection=selection), self.assertRaises(core.UpdateError):
                core.install_package(job["archive"], job["mods"], job["digest"],
                                     {}, selected_mods=selection, apply_order=False)
        self.verify_originals()

    def test_preview_allows_skipping_unavailable_target(self):
        job = self.package()
        (self.root / "B").write_bytes(b"not a mod directory")
        info = core.inspect_package(self.archive)
        states = core.preview_targets(self.root, info)
        self.assertIs(states["A"], True)
        self.assertIsInstance(states["B"], str)
        result = core.install_package(job["archive"], job["mods"], job["digest"],
                                      {"A": True}, selected_mods=["A"], apply_order=False)
        self.assertEqual(result["mods"], ["A"])
        self.assertEqual((self.root / "B").read_bytes(), b"not a mod directory")

    def test_sorted_package_rejected_in_live_mode(self):
        job = self.package()
        with self.assertRaises(core.UpdateError):
            core.install_package(job["archive"], job["mods"], job["digest"], job["targets"])
        self.verify_originals()

    def test_tampered_order_rejected(self):
        self.package()
        with zipfile.ZipFile(self.archive) as z:
            entries = {i.filename: z.read(i) for i in z.infolist()}
        entries["order/modlist.txt"] = self.new["modlist.txt"].replace(b"+B", b"-B")
        with zipfile.ZipFile(self.archive, "w") as z:
            for name, blob in entries.items():
                z.writestr(name, blob)
        with self.assertRaises(core.UpdateError):
            core.inspect_package(self.archive)
        self.verify_originals()

    def test_author_missing_new_mod_rejected(self):
        (self.author / "modlist.txt").write_bytes(self.old["modlist.txt"])
        with self.assertRaisesRegex(ValueError, "未列入作者排序"):
            self.package()

    def test_absent_original_locked_file_backed_up_as_absent(self):
        job = self.package()
        (self.profile / "lockedorder.txt").unlink()
        result = perform(job, guard=lambda: None)
        self.assertEqual((self.profile / "lockedorder.txt").read_bytes(), self.new["lockedorder.txt"])
        self.assertFalse((Path(result["profile_backup"]) / "lockedorder.txt").exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
