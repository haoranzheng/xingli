# coding: utf-8
"""Author-controlled, exact-content MOD transitions and transactional receipts."""
import hashlib
import json
import re

ID = re.compile(r"^[a-z][a-z0-9_-]{2,79}$")
LEDGER = "versions.json"
MAX_MODS = 10000
MAX_LEDGER = 32 * 1024**2
MODES = {"merge", "replace", "delta"}


def encoded(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":")).encode("utf-8")


def _version(core, value):
    if not isinstance(value, str) or not core.VERSION.fullmatch(value):
        raise core.UpdateError("MOD 版本格式无效")
    return value


def _id(core, value):
    if not isinstance(value, str) or not ID.fullmatch(value):
        raise core.UpdateError("MOD ID 无效：" + str(value))
    return value


def _sha(core, value):
    if not isinstance(value, str) or not core.SHA.fullmatch(value):
        raise core.UpdateError("MOD 文件指纹格式无效")
    return value


def _requires(core, value, own):
    if not isinstance(value, dict) or len(value) > MAX_MODS:
        raise core.UpdateError("MOD 依赖格式无效")
    for ident, version in value.items():
        _id(core, ident)
        _version(core, version)
        if ident == own:
            raise core.UpdateError("MOD 不得依赖自身")
    return dict(value)


def file_sha(core, path):
    core._regular(path)
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(core.BLOCK), b""):
            digest.update(block)
    return digest.hexdigest()


def inventory(core, folder):
    """Hash exact regular MOD files; MO2-owned root meta.ini is excluded."""
    result, index = {}, {}
    for path, size in core._walk(folder):
        relative = path.relative_to(folder).as_posix()
        if relative.casefold() == "meta.ini":
            continue
        parts = core._parts(relative)
        core._register(index, parts)
        if len(result) >= core.MAX_FILES:
            raise core.UpdateError("MOD 文件数超过指纹上限")
        digest = file_sha(core, path)
        if core._regular(path).st_size != size:
            raise core.UpdateError("计算指纹时文件发生变化：" + relative)
        result[relative] = (size, digest)
    return result


def fingerprint(files):
    return hashlib.sha256(encoded([[name, size, digest]
                                   for name, (size, digest) in sorted(files.items())])).hexdigest()


def validate_policy(core, value, groups):
    if not isinstance(value, dict) or not 1 <= len(value) <= MAX_MODS:
        raise core.UpdateError("版本化更新清单无效")
    if not set(groups) <= set(value):
        raise core.UpdateError("存在没有 MOD 更新策略的负载")
    ids, names = set(), set()
    result = {}
    for name, item in value.items():
        core._mod_name(name)
        if name.casefold() in names:
            raise core.UpdateError("重复 MOD 目录")
        names.add(name.casefold())
        if not isinstance(item, dict) or set(item) != {
                "id", "version", "mode", "base", "target_sha256", "remove", "requires"}:
            raise core.UpdateError("MOD 更新策略字段无效：" + name)
        ident = _id(core, item["id"])
        if ident in ids:
            raise core.UpdateError("MOD ID 重复：" + ident)
        ids.add(ident)
        target = _version(core, item["version"])
        mode = item["mode"]
        if not isinstance(mode, str) or mode not in MODES:
            raise core.UpdateError("未知更新模式：" + str(mode))
        base = item["base"]
        if base is None:
            if mode != "replace":
                raise core.UpdateError("新 MOD 必须提供完整替换负载")
        else:
            if not isinstance(base, dict) or set(base) != {"version", "sha256"}:
                raise core.UpdateError("旧版基线格式无效")
            if _version(core, base["version"]) == target:
                raise core.UpdateError("源版本与目标版本不能相同")
            _sha(core, base["sha256"])
        _sha(core, item["target_sha256"])
        _requires(core, item["requires"], ident)
        removals = item["remove"]
        if not isinstance(removals, dict) or len(removals) > core.MAX_FILES:
            raise core.UpdateError("删除清单无效")
        if removals and mode != "delta":
            raise core.UpdateError("只有差异同步支持显式删除清单")
        index = {}
        for parts, _, _, _ in groups.get(name, []):
            core._register(index, parts)
        for path, digest in removals.items():
            core._register(index, core._parts(path))
            _sha(core, digest)
        if mode == "replace" and not groups.get(name):
            raise core.UpdateError("完整替换不能是空 MOD：" + name)
        result[name] = item
    return result


def read_ledger(core, state):
    path = state / LEDGER
    if not core._exists(state):
        return None, {}
    core._regular(state, directory=True)
    if not core._exists(path):
        return None, {}
    if core._regular(path).st_size > MAX_LEDGER:
        raise core.UpdateError("本地版本数据库超出大小限制")
    raw = path.read_bytes()
    try:
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=core._json_unique)
    except (UnicodeError, ValueError) as exc:
        raise core.UpdateError("本地版本数据库无法读取，已停止更新") from exc
    if (not isinstance(data, dict) or set(data) != {"schema", "mods"}
            or type(data["schema"]) is not int or data["schema"] != 1
            or not isinstance(data["mods"], dict) or len(data["mods"]) > MAX_MODS):
        raise core.UpdateError("本地版本数据库格式异常")
    names = set()
    for ident, record in data["mods"].items():
        _id(core, ident)
        if not isinstance(record, dict) or set(record) != {"name", "version", "sha256", "requires"}:
            raise core.UpdateError("本地 MOD 版本记录异常")
        name = core._mod_name(record["name"]).casefold()
        if name in names:
            raise core.UpdateError("本地 MOD 版本数据库存在目录冲突")
        names.add(name)
        _version(core, record["version"])
        _sha(core, record["sha256"])
        _requires(core, record["requires"], ident)
    return raw, data["mods"]


def ledger_bytes(records):
    return encoded({"schema": 1, "mods": records}) + b"\n"


def state_directory(root):
    return root.parent / (".xingli-local-updates-" + root.name)


def preview(core, root, info, states):
    """Cheap metadata preview. Actual base hashes are checked offline."""
    _, records = read_ledger(core, state_directory(root))
    by_name = {r["name"].casefold(): ident for ident, r in records.items()}
    updates = info.get("updates", {})
    labels = {}
    for name, exists in list(states.items()):
        if type(exists) is not bool:
            continue
        ident = by_name.get(name.casefold())
        policy = updates.get(name)
        if policy is None:
            if ident is not None:
                states[name] = "已登记版本，需使用带版本清单的更新包"
            continue
        base = policy["base"]
        tracked = records.get(policy["id"])
        current = tracked["version"] if tracked else ("未登记" if exists else "未安装")
        labels[name] = {"current": current, "target": policy["version"], "mode": policy["mode"],
                        "remove": len(policy["remove"]), "requires": policy["requires"]}
        if (ident is not None and ident != policy["id"]) or (tracked and tracked["name"] != name):
            states[name] = "MOD ID 与本地目录映射冲突"
        elif tracked and not exists:
            states[name] = "版本数据库记录存在，但 MOD 目录缺失"
        elif exists and base is None:
            states[name] = "该包仅用于新增 MOD，不能覆盖已有同名目录"
        elif not exists and base is not None:
            states[name] = "缺少指定旧版 MOD，需先安装基线版本"
        elif tracked and tracked["version"] == policy["version"]:
            states[name] = "已登记为目标版本（如需修复请使用专用恢复流程）"
        elif tracked and (tracked["version"] != base["version"] or tracked["sha256"] != base["sha256"]):
            states[name] = "已安装版本不符合更新包的源版本"
    return labels


def prepare(core, root, info, targets, records):
    """Validate identity, allowed transitions, exact bases and projected dependencies."""
    updates = info.get("updates", {})
    by_name = {r["name"].casefold(): ident for ident, r in records.items()}
    if not updates:
        if any(name.casefold() in by_name for name in targets):
            raise core.UpdateError("旧格式更新包不能覆盖已登记版本的 MOD")
        return dict(records), {}
    states = dict(targets)
    # Recheck identities here; preview is advisory only.
    for name, exists in states.items():
        policy = updates[name]
        ident, base = policy["id"], policy["base"]
        tracked = records.get(ident)
        previous_id = by_name.get(name.casefold())
        if ((previous_id is not None and previous_id != ident)
                or (tracked is not None and tracked["name"] != name)):
            raise core.UpdateError("MOD ID 与目录冲突：" + name)
        if exists != (base is not None) or (tracked is not None and not exists):
            raise core.UpdateError("更新包与已安装 MOD 的存在状态不符：" + name)
        if tracked and (tracked["version"] != base["version"] or tracked["sha256"] != base["sha256"]):
            raise core.UpdateError("源版本不匹配或已安装目标版本：" + name)
    projected = dict(records)
    fingerprints = {}
    selected_ids = set()
    for name, policy in updates.items():
        ident, base = policy["id"], policy["base"]
        selected_ids.add(ident)
        if base is not None:
            actual = fingerprint(inventory(core, root / name))
            if actual != base["sha256"]:
                raise core.UpdateError("旧版文件指纹不匹配，可能存在自定义修改：" + name)
            fingerprints[name] = actual
        projected[ident] = {"name": name, "version": policy["version"],
                            "sha256": policy["target_sha256"], "requires": policy["requires"]}
    # Verify selected MOD dependencies and reverse dependencies affected by this
    # transaction. No dependency is silently installed or upgraded.
    affected = selected_ids | {ident for ident, record in projected.items()
                               if selected_ids.intersection(record["requires"])}
    verify_ids = set()
    for ident in affected:
        record = projected[ident]
        if ident not in selected_ids:
            verify_ids.add(ident)
        for dependency, version in record["requires"].items():
            target = projected.get(dependency)
            if target is None or target["version"] != version:
                raise core.UpdateError("MOD 依赖不满足：%s 需要 %s@%s" %
                                       (record["name"], dependency, version))
            if dependency not in selected_ids:
                verify_ids.add(dependency)
    for ident in verify_ids:
        record = projected[ident]
        name = record["name"]
        if fingerprint(inventory(core, root / name)) != record["sha256"]:
            raise core.UpdateError("依赖 MOD 实际文件与登记版本不一致：" + name)
        fingerprints[name] = record["sha256"]
    if len(projected) > MAX_MODS or len(ledger_bytes(projected)) > MAX_LEDGER:
        raise core.UpdateError("更新后版本数据库超限")
    return projected, fingerprints


def recheck(core, root, expected):
    for name, digest in expected.items():
        if fingerprint(inventory(core, root / name)) != digest:
            raise core.UpdateError("准备期间 MOD 文件已变化：" + name)


def stage_mod(core, z, root, staged, name, files, policy, exists):
    import shutil
    if exists and policy["mode"] != "replace":
        shutil.copytree(str(root / name), str(staged))
    else:
        staged.mkdir()
        if exists:
            meta = [p for p in (root / name).iterdir() if p.name.casefold() == "meta.ini"]
            if len(meta) > 1:
                raise core.UpdateError("MO2 元数据文件名称冲突")
            for path in meta:
                core._regular(path)
                shutil.copy2(str(path), str(staged / path.name))
    # A delta removes only exact, explicitly declared old regular files.
    cache = {}
    for relative, digest in policy["remove"].items():
        parts = core._parts(relative)
        path = staged
        for part in parts:
            path = core._child(path, part, cache)
        if file_sha(core, path) != digest:
            raise core.UpdateError("废弃文件内容与作者声明不符：" + relative)
        path.unlink()
        cache[path.parent].pop(path.name.casefold(), None)
    for parts, size, digest, member in files:
        with z.open(member, "r") as source:
            core._overlay(staged, parts, source, size, digest, cache)
    if fingerprint(inventory(core, staged)) != policy["target_sha256"]:
        raise core.UpdateError("更新后 MOD 完整指纹不匹配：" + name)
