# coding: utf-8
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch
import zipfile
import local_update_core as core
import local_update_versions as versions
from versioned_pack import build_versioned
from offline_update import perform


class VersionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.old = self.home / "baseline"
        self.new = self.home / "payload"
        self.root = self.home / "mods"
        self.plan = self.home / "plan.json"
        self.archive = self.home / "update.zip"
        for folder in (self.old / "A", self.new / "A", self.new / "B", self.root):
            folder.mkdir(parents=True)
        for name, blob in {"keep.txt": b"keep", "old.dll": b"old",
                           "change.txt": b"before", "meta.ini": b"metadata"}.items():
            (self.old / "A" / name).write_bytes(blob)
        shutil.copytree(self.old / "A", self.root / "A")
        for name, blob in {"keep.txt": b"keep", "change.txt": b"after",
                           "new.dll": b"new"}.items():
            (self.new / "A" / name).write_bytes(blob)
        (self.new / "B" / "addon.esp").write_bytes(b"new addon")
        self.rows = [
            {"id": "mod-a", "name": "A", "version": "2.0", "base_version": "1.0",
             "mode": "delta", "requires": {}},
            {"id": "mod-b", "name": "B", "version": "1.0", "base_version": None,
             "mode": "replace", "requires": {"mod-a": "2.0"}},
        ]

    def pack(self, output=None, profile=None):
        archive = output or self.archive
        self.plan.write_text(json.dumps({"schema": 1, "mods": self.rows}), encoding="utf-8")
        build_versioned(self.new, archive, "pack-2", self.plan, self.old, profile)
        return core.inspect_package(archive)

    def install(self, info, names=None, archive=None, profile=None, data_dirs=()):
        plan = core.select_package(info, names, bool(profile))
        return core.install_package(archive or self.archive, self.root, info["digest"],
                                    core.targets(self.root, plan), profile=profile,
                                    data_dirs=data_dirs, selected_mods=names,
                                    apply_order=bool(profile), offline=True)

    def ledger(self):
        return versions.read_ledger(core, versions.state_directory(self.root))

    def original(self):
        self.assertEqual((self.root / "A" / "old.dll").read_bytes(), b"old")
        self.assertEqual((self.root / "A" / "change.txt").read_bytes(), b"before")
        self.assertFalse((self.root / "B").exists())

    def test_delta_only_changed_files_and_explicit_deletes_then_record_versions(self):
        info = self.pack()
        self.assertEqual(info["schema"], 3)
        with zipfile.ZipFile(self.archive) as z:
            self.assertNotIn("mods/A/keep.txt", z.namelist())
            self.assertNotIn("mods/A/old.dll", z.namelist())
            self.assertIn("mods/A/change.txt", z.namelist())
        self.assertEqual(set(info["updates"]["A"]["remove"]), {"old.dll"})
        result = self.install(info)
        self.assertTrue(result["versioned"])
        self.assertFalse((self.root / "A" / "old.dll").exists())
        self.assertEqual((self.root / "A" / "keep.txt").read_bytes(), b"keep")
        self.assertEqual((self.root / "A" / "change.txt").read_bytes(), b"after")
        self.assertEqual((self.root / "A" / "meta.ini").read_bytes(), b"metadata")
        self.assertTrue((self.root / "B" / "addon.esp").is_file())
        raw, records = self.ledger()
        self.assertEqual(records["mod-a"]["version"], "2.0")
        self.assertEqual(records["mod-b"]["requires"], {"mod-a": "2.0"})
        self.assertEqual((Path(result["backup"]) / "A" / "old.dll").read_bytes(), b"old")
        self.assertEqual((Path(result["journal"]).parent / "versions-after.json").read_bytes(), raw)

    def test_partial_selection_preserves_unselected_and_custom_mod(self):
        info = self.pack()
        custom = self.root / "Custom"
        custom.mkdir()
        (custom / "file").write_bytes(b"custom")
        result = self.install(info, ["A"])
        self.assertEqual(result["mods"], ["A"])
        self.assertFalse((self.root / "B").exists())
        self.assertEqual((custom / "file").read_bytes(), b"custom")
        self.assertEqual(set(self.ledger()[1]), {"mod-a"})
        # A subsequent selection can use the already verified/registered dependency.
        self.install(info, ["B"])
        self.assertEqual(set(self.ledger()[1]), {"mod-a", "mod-b"})

    def test_dependency_missing_rejects_before_any_live_write(self):
        info = self.pack()
        with self.assertRaisesRegex(core.UpdateError, "依赖不满足"):
            self.install(info, ["B"])
        self.original()
        self.assertIsNone(self.ledger()[0])

    def test_modified_old_files_refuse_even_if_same_name(self):
        info = self.pack()
        (self.root / "A" / "keep.txt").write_bytes(b"user edited")
        with self.assertRaisesRegex(core.UpdateError, "旧版文件指纹"):
            self.install(info)
        self.original()
        self.assertEqual((self.root / "A" / "keep.txt").read_bytes(), b"user edited")

    def test_full_replace_removes_undeclared_old_payload_preserves_meta(self):
        self.rows[0]["mode"] = "replace"
        info = self.pack()
        self.install(info, ["A"])
        self.assertFalse((self.root / "A" / "old.dll").exists())
        self.assertEqual((self.root / "A" / "meta.ini").read_bytes(), b"metadata")
        self.assertEqual((self.root / "A" / "new.dll").read_bytes(), b"new")

    def test_merge_preserves_old_files(self):
        self.rows[0]["mode"] = "merge"
        info = self.pack()
        self.install(info, ["A"])
        self.assertEqual((self.root / "A" / "old.dll").read_bytes(), b"old")
        self.assertEqual((self.root / "A" / "change.txt").read_bytes(), b"after")

    def test_versioned_package_rejected_while_online(self):
        info = self.pack()
        with self.assertRaisesRegex(core.UpdateError, "MO2 退出"):
            core.install_package(self.archive, self.root, info["digest"], core.targets(self.root, info))
        self.original()

    def test_existing_same_name_new_mod_is_never_overwritten(self):
        info = self.pack()
        (self.root / "B").mkdir()
        (self.root / "B" / "mine").write_bytes(b"custom")
        with self.assertRaises(core.UpdateError):
            self.install(info)
        self.assertEqual((self.root / "B" / "mine").read_bytes(), b"custom")

    def test_ledger_and_mods_rollback_on_final_journal_failure(self):
        info = self.pack()
        journal = core._journal
        def fail_completed(tx, data):
            if data["status"] == "completed":
                raise OSError("injected journal failure")
            return journal(tx, data)
        with patch.object(core, "_journal", side_effect=fail_completed):
            with self.assertRaises(OSError):
                self.install(info)
        self.original()
        self.assertIsNone(self.ledger()[0])

    def test_tracked_dependency_must_match_actual_files(self):
        info = self.pack()
        self.install(info, ["A"])
        (self.root / "A" / "keep.txt").write_bytes(b"tampered")
        with self.assertRaisesRegex(core.UpdateError, "依赖 MOD"):
            self.install(info, ["B"])
        self.assertFalse((self.root / "B").exists())

    def test_no_repeat_or_legacy_overwrite_of_versioned_mod(self):
        info = self.pack()
        self.install(info, ["A"])
        states = core.preview_targets(self.root, info)
        labels = versions.preview(core, self.root, info, states)
        self.assertEqual(labels["A"]["current"], "2.0")
        self.assertIsInstance(states["A"], str)
        with self.assertRaisesRegex(core.UpdateError, "源版本"):
            self.install(info, ["A"])
        legacy = self.home / "legacy"
        (legacy / "A").mkdir(parents=True)
        (legacy / "A" / "change.txt").write_bytes(b"legacy")
        archive = core.build_package(legacy, self.home / "legacy.zip", "legacy")
        other = core.inspect_package(archive)
        with self.assertRaisesRegex(core.UpdateError, "旧格式"):
            core.install_package(archive, self.root, other["digest"], {"A": True})
        self.assertEqual(self.ledger()[1]["mod-a"]["version"], "2.0")

    def test_id_collision_rejected(self):
        info = self.pack()
        self.install(info, ["A"])
        self.rows[0]["id"] = "other-a"
        self.rows[1]["requires"] = {"other-a": "2.0"}
        next_zip = self.home / "renamed-id.zip"
        other = self.pack(next_zip)
        with self.assertRaisesRegex(core.UpdateError, "MOD ID"):
            self.install(other, ["A"], archive=next_zip)

    def test_second_update_blocked_by_existing_reverse_dependency(self):
        info = self.pack()
        self.install(info)
        shutil.rmtree(self.old / "A")
        shutil.copytree(self.root / "A", self.old / "A")
        shutil.rmtree(self.new / "B")
        self.rows = [{"id": "mod-a", "name": "A", "version": "3.0", "base_version": "2.0",
                      "mode": "delta", "requires": {}}]
        (self.new / "A" / "change.txt").write_bytes(b"v3")
        second = self.home / "second.zip"
        other = self.pack(second)
        with self.assertRaisesRegex(core.UpdateError, "依赖不满足"):
            self.install(other, archive=second)
        self.assertEqual(self.ledger()[1]["mod-a"]["version"], "2.0")
        self.assertEqual((self.root / "A" / "change.txt").read_bytes(), b"after")

    def test_delete_only_delta(self):
        shutil.rmtree(self.new / "B")
        self.rows = self.rows[:1]
        shutil.rmtree(self.new / "A")
        shutil.copytree(self.old / "A", self.new / "A")
        (self.new / "A" / "old.dll").unlink()
        info = self.pack()
        self.assertEqual(info["count"], 0)
        self.assertEqual(info["groups"]["A"], [])
        self.install(info)
        self.assertFalse((self.root / "A" / "old.dll").exists())

    def test_versioned_order_and_ledger_transaction(self):
        profile = self.home / "current"
        author = self.home / "author"
        data = self.home / "Data"
        for folder in (profile, author, data):
            folder.mkdir()
        (data / "Skyrim.esm").write_bytes(b"base")
        (data / "Base.esp").write_bytes(b"base plugin")
        old = {"modlist.txt": b"+A\r\n", "plugins.txt": b"*Base.esp\r\n",
               "loadorder.txt": b"Skyrim.esm\r\nBase.esp\r\n", "lockedorder.txt": b""}
        new = {"modlist.txt": b"+B\r\n+A\r\n", "plugins.txt": b"*Base.esp\r\n*addon.esp\r\n",
               "loadorder.txt": b"Skyrim.esm\r\nBase.esp\r\naddon.esp\r\n", "lockedorder.txt": b""}
        for name in core.order.NAMES:
            (profile / name).write_bytes(old[name])
            (author / name).write_bytes(new[name])
        info = self.pack(profile=author)
        job = {"archive": str(self.archive), "mods": str(self.root), "digest": info["digest"],
               "targets": core.targets(self.root, info), "profile": str(profile),
               "data_dirs": [str(data)], "selected_mods": ["A", "B"], "apply_order": True}
        journal = core._journal
        def fail(tx, data):
            if data["status"] == "completed":
                raise OSError("commit fault")
            return journal(tx, data)
        with patch.object(core, "_journal", side_effect=fail):
            with self.assertRaises(OSError):
                perform(job, guard=lambda: None)
        self.original()
        self.assertEqual(core.read_order_files(profile), old)
        self.assertIsNone(self.ledger()[0])
        result = perform(job, guard=lambda: None)
        self.assertTrue(result["order_applied"])
        self.assertEqual(core.read_order_files(profile), new)
        self.assertEqual(len(self.ledger()[1]), 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
