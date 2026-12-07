# coding: utf-8
"""Create a single versioned ZIP from author snapshots; no network access."""
import hashlib
import json
import os
from pathlib import Path
import tempfile
import zipfile
import local_update_core as core
import local_update_versions as versions


def _read_plan(path):
    path = Path(path)
    if core._regular(path).st_size > core.MAX_MANIFEST:
        raise core.UpdateError("作者更新计划超出大小限制")
    data = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=core._json_unique)
    if (not isinstance(data, dict) or set(data) != {"schema", "mods"}
            or type(data["schema"]) is not int or data["schema"] != 1
            or not isinstance(data["mods"], list) or not 1 <= len(data["mods"]) <= versions.MAX_MODS):
        raise core.UpdateError("作者更新计划格式无效")
    return data["mods"]


def build_versioned(source, output, version, plan_path, baseline=None, profile=None):
    """Merge takes changed files; replace/delta take complete new MOD snapshots."""
    versions._version(core, version)
    source = core.mods_directory(Path(source).absolute())
    baseline = core.mods_directory(Path(baseline).absolute()) if baseline is not None else None
    if baseline is not None and (baseline == source or baseline in source.parents or source in baseline.parents):
        raise core.UpdateError("新旧版本目录必须相互独立")
    output = Path(output).absolute()
    if (output.suffix.lower() != ".zip" or core._exists(output) or not output.parent.is_dir()
            or source in output.resolve().parents
            or (baseline is not None and baseline in output.resolve().parents)):
        raise core.UpdateError("输出 ZIP 必须是独立的新文件，不得位于新旧 MOD 目录内")
    plan = _read_plan(plan_path)
    source_names, ids = set(), set()
    policies, selected = {}, {}
    for row in plan:
        if not isinstance(row, dict) or set(row) != {"id", "name", "version", "base_version", "mode", "requires"}:
            raise core.UpdateError("每项计划必须包含 id/name/version/base_version/mode/requires")
        name = core._mod_name(row["name"])
        ident = versions._id(core, row["id"])
        target_version = versions._version(core, row["version"])
        mode = row["mode"]
        if (name.casefold() in source_names or ident in ids or not isinstance(mode, str)
                or mode not in versions.MODES):
            raise core.UpdateError("MOD 名称、ID 重复或模式无效")
        source_names.add(name.casefold())
        ids.add(ident)
        requires = versions._requires(core, row["requires"], ident)
        new = versions.inventory(core, source / name)
        base_version = row["base_version"]
        old, base = {}, None
        if base_version is not None:
            versions._version(core, base_version)
            if base_version == target_version or baseline is None:
                raise core.UpdateError("已有 MOD 需要指定不同目标版本及旧版目录：" + name)
            old = versions.inventory(core, baseline / name)
            base = {"version": base_version, "sha256": versions.fingerprint(old)}
        elif mode != "replace":
            raise core.UpdateError("新增 MOD 必须为完整替换模式：" + name)
        if mode == "merge":
            final = dict(old)
            final.update(new)
            removals = {}
            changes = {p: v for p, v in new.items() if old.get(p) != v}
        elif mode == "delta":
            final = new
            removals = {p: digest for p, (_, digest) in old.items() if p not in new}
            changes = {p: v for p, v in new.items() if old.get(p) != v}
        else:
            final, removals, changes = new, {}, new
        if not final:
            raise core.UpdateError("不得打包空的最终 MOD：" + name)
        # Reject Windows case aliases and file/directory transitions in this
        # release. Authors can use full replacement for such changes.
        index = {}
        for path in final:
            core._register(index, core._parts(path))
        policies[name] = {"id": ident, "version": target_version, "mode": mode,
                          "base": base, "target_sha256": versions.fingerprint(final),
                          "remove": removals, "requires": requires}
        selected[name] = changes
    actual = list(source.iterdir())
    for path in actual:
        core._regular(path, directory=True)
    if {p.name for p in actual} != set(policies):
        raise core.UpdateError("源目录一级 MOD 文件夹必须与作者更新计划完全一致")
    payload_index = {}
    for name, files in selected.items():
        payload_index[name] = [(core._parts(p), size, sha, "mods/" + name + "/" + p)
                               for p, (size, sha) in files.items()]
    versions.validate_policy(core, policies, payload_index)
    ordering = None
    if profile is not None:
        ordering = core.read_order_files(core.mods_directory(Path(profile).absolute()))
        core.order.validate_payload(ordering, policies)
    files, total = [], 0
    fd, temp = tempfile.mkstemp(prefix=".xingli-v3-", suffix=".zip", dir=str(output.parent))
    os.close(fd)
    try:
        with zipfile.ZipFile(temp, "w", compression=zipfile.ZIP_DEFLATED, allowZip64=True) as z:
            for name, entries in payload_index.items():
                for parts, size, sha, member in entries:
                    total += size
                    if len(files) >= core.MAX_FILES or total > core.MAX_BYTES:
                        raise core.UpdateError("负载超过 ZIP 限制")
                    path = source / name
                    for part in parts:
                        path = path / part
                    core._regular(path)
                    with path.open("rb") as handle, z.open(member, "w", force_zip64=True) as dest:
                        actual_size, actual_sha = core._stream(handle, dest, size)
                    if actual_sha != sha:
                        raise core.UpdateError("打包期间作者文件发生变化：" + str(path))
                    files.append({"mod": name, "path": "/".join(parts), "size": actual_size,
                                  "sha256": actual_sha})
            descriptors = None
            if ordering is not None:
                descriptors = {}
                for name, blob in ordering.items():
                    z.writestr("order/" + name, blob)
                    descriptors[name] = {"size": len(blob), "sha256": hashlib.sha256(blob).hexdigest()}
            manifest = {"schema": 3, "product": core.PRODUCT, "version": version, "files": files,
                        "updates": policies, "order": descriptors}
            raw = json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8")
            if len(raw) > core.MAX_MANIFEST:
                raise core.UpdateError("清单超过大小限制")
            z.writestr(core.MANIFEST, raw)
        core.inspect_package(temp)
        if core._exists(output):
            raise core.UpdateError("输出 ZIP 已存在")
        os.rename(temp, str(output))
    finally:
        if os.path.exists(temp):
            os.unlink(temp)
    return output
