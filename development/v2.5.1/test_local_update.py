# coding: utf-8
import hashlib
import json
import os
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import patch
import zipfile
import local_update_core as core


class UpdateTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name)
        self.source = self.home / "payload"
        self.root = self.home / "mods"
        self.source.mkdir()
        self.root.mkdir()
        (self.root / "A").mkdir()
        (self.root / "A" / "old.txt").write_bytes(b"old")
        (self.root / "A" / "keep.txt").write_bytes(b"keep")
        (self.root / "A" / "meta.ini").write_bytes(b"metadata")
        (self.source / "A").mkdir()
        (self.source / "A" / "old.txt").write_bytes(b"new")
        (self.source / "A" / "meta.ini").write_bytes(b"do not copy")
        (self.source / "B").mkdir()
        (self.source / "B" / "new.txt").write_bytes(b"new B")
        (self.home / "profiles").mkdir()
        (self.home / "profiles" / "modlist.txt").write_bytes(b"untouched")
        self.archive = self.home / "test.zip"

    def pack(self):
        core.build_package(self.source, self.archive, "11.24")
        info = core.inspect_package(self.archive)
        return info, core.targets(self.root, info)

    def install(self, info, targets):
        return core.install_package(self.archive, self.root, info["digest"], targets)

    def test_multi_mod_merge_new_backup_and_no_profile_change(self):
        info, targets = self.pack()
        self.assertEqual(targets, {"A": True, "B": False})
        result = self.install(info, targets)
        self.assertEqual((self.root / "A" / "old.txt").read_bytes(), b"new")
        self.assertEqual((self.root / "A" / "keep.txt").read_bytes(), b"keep")
        self.assertEqual((self.root / "A" / "meta.ini").read_bytes(), b"metadata")
        self.assertEqual((self.root / "B" / "new.txt").read_bytes(), b"new B")
        self.assertEqual((Path(result["backup"]) / "A" / "old.txt").read_bytes(), b"old")
        self.assertEqual((self.home / "profiles" / "modlist.txt").read_bytes(), b"untouched")
        self.assertEqual(json.loads(Path(result["journal"]).read_text(encoding="utf-8"))["status"], "completed")

    def test_hash_mismatch_never_changes_originals(self):
        info, targets = self.pack()
        with zipfile.ZipFile(self.archive) as z:
            files = {i.filename: z.read(i) for i in z.infolist()}
        files["mods/B/new.txt"] = b"bad!!"
        with zipfile.ZipFile(self.archive, "w") as z:
            for name, data in files.items():
                z.writestr(name, data)
        with self.assertRaises(core.UpdateError):
            self.install(info, targets)
        self.assertEqual((self.root / "A" / "old.txt").read_bytes(), b"old")
        self.assertFalse((self.root / "B").exists())

    def test_rollback_on_second_mod_swap_failure(self):
        info, targets = self.pack()
        rename = os.rename
        def failing(src, dst):
            if Path(src).name == "B" and Path(src).parent.name == "stage":
                raise OSError("simulated locked file")
            return rename(src, dst)
        with patch.object(core.os, "rename", side_effect=failing):
            with self.assertRaises(OSError):
                self.install(info, targets)
        self.assertEqual((self.root / "A" / "old.txt").read_bytes(), b"old")
        self.assertFalse((self.root / "B").exists())

    def test_preview_changed_target_rejected(self):
        info, targets = self.pack()
        (self.root / "B").mkdir()
        with self.assertRaises(core.UpdateError):
            self.install(info, targets)
        self.assertEqual((self.root / "A" / "old.txt").read_bytes(), b"old")

    def test_unlisted_file_rejected(self):
        self.pack()
        with zipfile.ZipFile(self.archive, "a") as z:
            z.writestr("../../outside.txt", b"bad")
        with self.assertRaises(core.UpdateError):
            core.inspect_package(self.archive)

    def test_unsafe_paths_and_aliases(self):
        for name in ("../outside", "C:/foo", "/absolute", "a\\b", "a:ads",
                     "NUL.txt", "COM1.foo", "bad. ", "meta.ini", "META.INI/foo", "x/../a"):
            with self.subTest(name=name), self.assertRaises(core.UpdateError):
                core._parts(name)
        for paths in ((("A", "x"), ("a", "y")), (("A", "x"), ("A", "X")),
                      (("A", "x"), ("A", "x", "y"))):
            index = {}
            core._register(index, paths[0])
            with self.assertRaises(core.UpdateError):
                core._register(index, paths[1])

    def test_symlink_zip_rejected(self):
        self.pack()
        with zipfile.ZipFile(self.archive, "a") as z:
            entry = zipfile.ZipInfo("mods/evil/link")
            entry.create_system = 3
            entry.external_attr = (stat.S_IFLNK | 0o777) << 16
            z.writestr(entry, "../escape")
        with self.assertRaises(core.UpdateError):
            core.inspect_package(self.archive)

    def test_lock_prevents_concurrent_install(self):
        info, targets = self.pack()
        state = self.root.parent / ".xingli-local-updates-mods"
        state.mkdir()
        (state / "install.lock").mkdir()
        with self.assertRaises(core.UpdateError):
            self.install(info, targets)
        self.assertEqual((self.root / "A" / "old.txt").read_bytes(), b"old")

    def test_existing_file_directory_conflict(self):
        (self.source / "A" / "old.txt").unlink()
        (self.source / "A" / "old.txt").mkdir()
        (self.source / "A" / "old.txt" / "nested").write_bytes(b"x")
        info, targets = self.pack()
        with self.assertRaises(core.UpdateError):
            self.install(info, targets)
        self.assertEqual((self.root / "A" / "old.txt").read_bytes(), b"old")

    def test_packer_rejects_output_inside_source(self):
        with self.assertRaises(core.UpdateError):
            core.build_package(self.source, self.source / "bad.zip", "test")

    def test_existing_symlink_is_refused(self):
        target = self.home / "protected.txt"
        target.write_bytes(b"protected")
        try:
            (self.root / "A" / "link.txt").symlink_to(target)
        except (OSError, NotImplementedError):
            self.skipTest("symlink creation unavailable")
        info, targets = self.pack()
        with self.assertRaises(core.UpdateError):
            self.install(info, targets)
        self.assertEqual(target.read_bytes(), b"protected")


if __name__ == "__main__":
    unittest.main(verbosity=2)
