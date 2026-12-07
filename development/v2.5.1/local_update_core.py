# coding: utf-8
"""Local, manifest-based MO2 mod updates. No MO2 API calls in worker threads."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import sys
import tempfile
import zipfile
try:
    from . import local_update_order as order
    from . import local_update_versions as versions
except ImportError:
    import local_update_order as order
    import local_update_versions as versions

PRODUCT = "xingli_local_mod_update"
MANIFEST = "xingli-update.json"
MAX_FILES = 100000
MAX_BYTES = 128 * 1024**3
MAX_MANIFEST = 32 * 1024**2
BLOCK = 1024**2
RESERVED = re.compile(r"^(CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|COM[1-9¹²³]|LPT[1-9¹²³])(?:\.|$)", re.I)
SHA = re.compile(r"^[0-9a-f]{64}$")
VERSION = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


class UpdateError(RuntimeError):
    pass


def _component(name):
    if (not isinstance(name, str) or not name or len(name) > 180
            or name in (".", "..") or name[-1] in " ."
            or name[0] == " " or any(ord(c) < 32 or c in '<>:"/\\|?*' for c in name)
            or RESERVED.match(name) or "~" in name):
        raise UpdateError("不安全的 Windows 路径名称：" + str(name))
    return name


def _mod_name(name):
    _component(name)
    if name.casefold() in ("overwrite", "data", "mods") or name.casefold().endswith("_separator"):
        raise UpdateError("不允许写入特殊 MOD：" + name)
    return name


def _parts(path):
    if not isinstance(path, str) or len(path) > 1024:
        raise UpdateError("文件相对路径无效")
    parts = tuple(_component(x) for x in path.split("/"))
    if parts[0].casefold() == "meta.ini":
        raise UpdateError("更新包不得覆盖 MO2 的 meta.ini")
    return parts


def _register(index, parts):
    """Reject Windows case aliases, duplicate files and file/directory collisions."""
    for i in range(1, len(parts) + 1):
        prefix = parts[:i]
        key = tuple(p.casefold() for p in prefix)
        is_file = i == len(parts)
        previous = index.get(key)
        if previous is not None and (previous != (prefix, is_file) or is_file):
            raise UpdateError("重复或冲突的目标路径：" + "/".join(parts))
        index[key] = (prefix, is_file)


def _regular(path, directory=False):
    st = path.lstat()
    if (stat.S_ISLNK(st.st_mode)
            or getattr(st, "st_file_attributes", 0) & 0x400
            or not (stat.S_ISDIR(st.st_mode) if directory else stat.S_ISREG(st.st_mode))):
        raise UpdateError("拒绝符号链接、重解析点或特殊文件：" + str(path))
    return st


def _exists(path):
    return os.path.lexists(str(path))


def _child(parent, name, cache):
    """Index each directory once; reject ambiguous Windows case aliases."""
    if parent not in cache:
        names = {}
        for p in parent.iterdir():
            names.setdefault(p.name.casefold(), []).append(p.name)
        cache[parent] = names
    matches = cache[parent].get(name.casefold(), [])
    if matches and (len(matches) != 1 or matches[0] != name):
        raise UpdateError("目录存在大小写冲突，请核对原始 MOD 名称：" + str(parent / name))
    return parent / name


def _added(path, cache):
    cache[path.parent][path.name.casefold()] = [path.name]


def mods_directory(value):
    root = Path(value)
    if not root.is_absolute():
        raise UpdateError("MO2 未提供有效的绝对 MOD 目录")
    _regular(root, directory=True)
    root = root.resolve(strict=True)
    if root.parent == root:
        raise UpdateError("不能将磁盘根目录作为 MOD 目录")
    return root


def _walk(root):
    _regular(root, directory=True)
    def onerror(error):
        raise error
    for parent, dirs, files in os.walk(str(root), followlinks=False, onerror=onerror):
        parent = Path(parent)
        for name in dirs:
            _regular(parent / name, directory=True)
        for name in files:
            path = parent / name
            yield path, _regular(path).st_size


def _json_unique(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise UpdateError("清单包含重复 JSON 字段：" + key)
        obj[key] = value
    return obj


def _read_manifest(z):
    entries = {}
    if len(z.infolist()) > MAX_FILES + 1 + len(order.NAMES):
        raise UpdateError("压缩包文件数量超限")
    for info in z.infolist():
        mode = stat.S_IFMT(info.external_attr >> 16)
        if (info.orig_filename != info.filename or info.is_dir() or info.flag_bits & 1
                or mode not in (0, stat.S_IFREG)
                or info.external_attr & 0x400
                or info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)):
            raise UpdateError("ZIP 含不受支持的文件或加密条目")
        if info.filename in entries:
            raise UpdateError("ZIP 存在重复条目：" + info.filename)
        entries[info.filename] = info
    info = entries.get(MANIFEST)
    if info is None or info.file_size > MAX_MANIFEST:
        raise UpdateError("缺少有效的星黎更新清单，请勿直接选择普通 MOD 压缩包")
    raw = z.read(info)
    try:
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=_json_unique)
    except (UnicodeError, ValueError) as exc:
        raise UpdateError("更新清单无法解析") from exc
    if (not isinstance(data, dict) or type(data.get("schema")) is not int
            or data["schema"] not in (1, 2, 3)
            or set(data) != ({"schema", "product", "version", "files"} |
                             ({"order"} if data["schema"] == 2 else set()) |
                             ({"updates", "order"} if data["schema"] == 3 else set()))
            or data["product"] != PRODUCT
            or not isinstance(data["version"], str) or not VERSION.fullmatch(data["version"])):
        raise UpdateError("不是受支持的星黎本地 MOD 更新包")
    files = data["files"]
    if not isinstance(files, list) or not (0 if data["schema"] in (2, 3) else 1) <= len(files) <= MAX_FILES:
        raise UpdateError("更新文件数量无效")
    index, grouped, expected = {}, {}, {MANIFEST}
    total = 0
    for item in files:
        if not isinstance(item, dict) or set(item) != {"mod", "path", "size", "sha256"}:
            raise UpdateError("无效的更新条目")
        mod = _mod_name(item["mod"])
        parts = _parts(item["path"])
        _register(index, (mod,) + parts)
        size, digest = item["size"], item["sha256"]
        if type(size) is not int or not 0 <= size <= MAX_BYTES or not isinstance(digest, str) or not SHA.fullmatch(digest):
            raise UpdateError("文件大小或 SHA256 格式无效")
        member = "mods/" + mod + "/" + item["path"]
        if member not in entries or entries[member].file_size != size:
            raise UpdateError("清单和 ZIP 内容不匹配：" + member)
        expected.add(member)
        total += size
        if total > MAX_BYTES:
            raise UpdateError("更新解压总大小超限")
        grouped.setdefault(mod, []).append((parts, size, digest, member))
    updates = {}
    if data["schema"] == 3:
        updates = versions.validate_policy(sys.modules[__name__], data["updates"], grouped)
        grouped = {name: grouped.get(name, []) for name in updates}
    ordering = {}
    if data["schema"] == 2 or (data["schema"] == 3 and data["order"] is not None):
        descriptors = data["order"]
        if not isinstance(descriptors, dict) or set(descriptors) != set(order.NAMES):
            raise UpdateError("排序清单必须包含四个原生文件")
        for name in order.NAMES:
            desc = descriptors[name]
            member = "order/" + name
            if (not isinstance(desc, dict) or set(desc) != {"size", "sha256"}
                    or type(desc["size"]) is not int or not 0 <= desc["size"] <= order.LIMIT
                    or not isinstance(desc["sha256"], str) or not SHA.fullmatch(desc["sha256"])
                    or member not in entries or entries[member].file_size != desc["size"]):
                raise UpdateError("排序描述无效：" + name)
            blob = z.read(member)
            if hashlib.sha256(blob).hexdigest() != desc["sha256"]:
                raise UpdateError("排序 SHA256 不匹配：" + name)
            ordering[name] = blob
            total += len(blob)
            expected.add(member)
        order.validate_payload(ordering, grouped)
    if total > MAX_BYTES or set(entries) != expected:
        raise UpdateError("ZIP 超限或含未声明文件")
    return {"version": data["version"], "groups": grouped, "size": total,
            "count": len(files), "digest": hashlib.sha256(raw).hexdigest(), "order": ordering,
            "schema": data["schema"], "updates": updates}


def inspect_package(archive):
    with zipfile.ZipFile(str(archive), "r") as z:
        return _read_manifest(z)


def select_package(info, selected_mods=None, apply_order=None):
    """Build an explicit installation plan without changing the archive digest."""
    all_mods = info["groups"]
    if selected_mods is None:
        selected = list(all_mods)
    else:
        if (not isinstance(selected_mods, (list, tuple))
                or any(not isinstance(name, str) for name in selected_mods)
                or len(set(selected_mods)) != len(selected_mods)
                or not set(selected_mods) <= set(all_mods)):
            raise UpdateError("选中的 MOD 不在更新包内或存在重复")
        selected = list(selected_mods)
    if apply_order is None:
        apply_order = bool(info["order"])
    if type(apply_order) is not bool or (apply_order and not info["order"]):
        raise UpdateError("当前更新包不包含可应用的排序")
    if not selected and not apply_order:
        raise UpdateError("请选择至少一个 MOD 或应用作者排序")
    selected_set = set(selected)
    groups = {name: files for name, files in all_mods.items() if name in selected_set}
    ordering = info["order"] if apply_order else {}
    return dict(info, groups=groups, order=ordering,
                updates={name: info.get("updates", {})[name] for name in groups
                         if name in info.get("updates", {})},
                count=sum(len(files) for files in groups.values()),
                size=sum(item[1] for files in groups.values() for item in files)
                     + sum(len(blob) for blob in ordering.values()))


def preview_targets(root, info):
    """Report invalid targets separately so one conflict never blocks selection."""
    root = mods_directory(root)
    result, cache = {}, {}
    for mod in info["groups"]:
        try:
            target = _child(root, mod, cache)
            exists = _exists(target)
            if exists:
                _regular(target, directory=True)
            result[mod] = exists
        except (UpdateError, OSError) as exc:
            result[mod] = str(exc)
    return result


def targets(root, info):
    root = mods_directory(root)
    result, cache = {}, {}
    for mod in info["groups"]:
        target = _child(root, mod, cache)
        exists = _exists(target)
        if exists:
            _regular(target, directory=True)
        result[mod] = exists
    return result


def _stream(source, dest, expected=None):
    digest = hashlib.sha256()
    count = 0
    while True:
        chunk = source.read(BLOCK)
        if not chunk:
            break
        count += len(chunk)
        if count > MAX_BYTES or (expected is not None and count > expected):
            raise UpdateError("文件实际大小超过清单限制")
        digest.update(chunk)
        dest.write(chunk)
    if expected is not None and count != expected:
        raise UpdateError("文件实际大小与清单不符")
    return count, digest.hexdigest()


def _overlay(stage, parts, source, size, digest, cache):
    parent = stage
    for name in parts[:-1]:
        parent = _child(parent, name, cache)
        if not _exists(parent):
            parent.mkdir()
            _added(parent, cache)
        _regular(parent, directory=True)
    output = _child(parent, parts[-1], cache)
    if _exists(output):
        _regular(output)
    # Never mutate a hardlinked original file. Stage is a private copy.
    with output.open("wb") as target:
        _, actual = _stream(source, target, size)
    _added(output, cache)
    if actual != digest:
        raise UpdateError("SHA256 校验失败：" + "/".join(parts))


def _journal(tx, data):
    tmp = tx / "journal.tmp"
    with tmp.open("w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.flush()
        os.fsync(f.fileno())
    os.replace(str(tmp), str(tx / "journal.json"))


def profile_directory(value, root):
    profile = mods_directory(value)
    if profile == root or root in profile.parents or profile in root.parents:
        raise UpdateError("当前 Profile 路径不合法")
    return profile


def read_order_files(profile, allow_missing_lock=False):
    result = {}
    for name in order.NAMES:
        path = profile / name
        if name == "lockedorder.txt" and allow_missing_lock and not _exists(path):
            result[name] = None
            continue
        if _regular(path).st_size > order.LIMIT:
            raise UpdateError("排序文件过大：" + name)
        result[name] = path.read_bytes()
    return result


def check_order_targets(root, profile, info):
    current = read_order_files(profile, allow_missing_lock=True)
    dirs = [p.name for p in root.iterdir() if p.is_dir()]
    order.validate_targets(info["order"], current, dirs, info["groups"])
    return current


def _effective_plugins(root, staged, ordering, groups, data_dirs):
    mods, _, _ = order.validate(ordering)
    locations = list(data_dirs)
    for _, (name, state) in mods.items():
        if state == "+":
            locations.append(staged / name if name in groups else root / name)
    found = set()
    for folder in locations:
        folder = Path(folder)
        _regular(folder, directory=True)
        for path in folder.iterdir():
            if path.suffix.casefold() in (".esm", ".esp", ".esl") and path.is_file():
                _regular(path)
                found.add(path.name)
    return found


def install_package(archive, root, expected_digest, expected_targets, progress=None,
                    profile=None, data_dirs=(), guard=None, selected_mods=None, apply_order=None,
                    offline=False):
    """Prepare every MOD before swapping any live directory; rollback on failure."""
    progress = progress or (lambda message: None)
    guard = guard or (lambda: None)
    guard()
    root = mods_directory(root)
    profile = profile_directory(profile, root) if profile is not None else None
    state = versions.state_directory(root)
    state.mkdir(exist_ok=True)
    _regular(state, directory=True)
    lock = state / "install.lock"
    try:
        lock.mkdir()
    except FileExistsError as exc:
        raise UpdateError("已有安装任务或上次安装意外中断；请先退出 MO2 并检查：" + str(state)) from exc
    tx = None
    stages = backups = None
    keep_lock = False
    moved_old, moved_new = [], []
    journal = {}
    result = None
    original_order, written_order = {}, []
    ledger_before, ledger_written = None, False
    try:
        with zipfile.ZipFile(str(archive), "r") as z:
            info = select_package(_read_manifest(z), selected_mods, apply_order)
            if info["digest"] != expected_digest or targets(root, info) != expected_targets:
                raise UpdateError("更新包或目标目录在预览后发生变化，请重新选择")
            if info["schema"] == 3 and not offline:
                raise UpdateError("带版本清单的更新必须在 MO2 退出后部署")
            if bool(info["order"]) != (profile is not None):
                raise UpdateError("带排序的更新必须在 MO2 退出后部署")
            api = sys.modules[__name__]
            ledger_before, records = versions.read_ledger(api, state)
            projected, base_fingerprints = versions.prepare(api, root, info, expected_targets, records)
            ledger_after = versions.ledger_bytes(projected) if info["updates"] else None
            if profile is not None:
                if not data_dirs:
                    raise UpdateError("缺少游戏 Data 目录，无法验证插件排序")
                original_order = check_order_targets(root, profile, info)
            needed = info["size"] + 256 * 1024**2
            for mod, exists in expected_targets.items():
                if exists:
                    needed += sum(size for _, size in _walk(root / mod))
            if shutil.disk_usage(str(state)).free < needed:
                raise UpdateError("剩余磁盘空间不足，无法准备完整更新和备份")
            tx = Path(tempfile.mkdtemp(prefix="update-", dir=str(state)))
            stages, backups = tx / "stage", tx / "backup"
            stages.mkdir()
            backups.mkdir()
            journal = {"version": info["version"], "mods_root": str(root),
                       "targets": expected_targets, "status": "preparing",
                       "apply_order": bool(info["order"]),
                       "moved_old": [], "moved_new": []}
            if ledger_after is not None:
                journal["ledger_before_present"] = ledger_before is not None
                journal["ledger_after_sha256"] = hashlib.sha256(ledger_after).hexdigest()
                journal["mod_updates"] = info["updates"]
                if ledger_before is not None:
                    order.atomic_write(tx / "versions-before.json", ledger_before)
                order.atomic_write(tx / "versions-after.json", ledger_after)
            if profile is not None:
                journal["profile"] = str(profile)
                journal["original_order_missing"] = [name for name, blob in original_order.items() if blob is None]
                old_order = tx / "profile-backup"
                old_order.mkdir()
                for name, blob in original_order.items():
                    if blob is not None:
                        order.atomic_write(old_order / name, blob)
                journal["written_order"] = []
            _journal(tx, journal)
            for mod, files in info["groups"].items():
                progress("准备并校验：" + mod)
                staged = stages / mod
                if mod in info["updates"]:
                    versions.stage_mod(api, z, root, staged, mod, files,
                                       info["updates"][mod], expected_targets[mod])
                else:
                    if expected_targets[mod]:
                        shutil.copytree(str(root / mod), str(staged))
                    else:
                        staged.mkdir()
                    cache = {}
                    for parts, size, digest, member in files:
                        with z.open(member, "r") as source:
                            _overlay(staged, parts, source, size, digest, cache)
            if targets(root, info) != expected_targets:
                raise UpdateError("准备期间目标目录发生变化，取消安装")
            if profile is not None:
                if check_order_targets(root, profile, info) != original_order:
                    raise UpdateError("准备期间 Profile 已变化，取消安装")
                known = _effective_plugins(root, stages, info["order"], info["groups"], data_dirs)
                dirs = [p.name for p in root.iterdir() if p.is_dir()]
                order.validate_targets(info["order"], original_order, dirs, info["groups"], known)
            if versions.read_ledger(api, state)[0] != ledger_before:
                raise UpdateError("准备期间版本数据库已变化，取消安装")
            versions.recheck(api, root, base_fingerprints)
            guard()
            journal["status"] = "committing"
            _journal(tx, journal)
            for mod in info["groups"]:
                guard()
                progress("部署：" + mod)
                target = root / mod
                if expected_targets[mod]:
                    os.rename(str(target), str(backups / mod))
                    moved_old.append(mod)
                    journal["moved_old"] = list(moved_old)
                    _journal(tx, journal)
                if _exists(target):
                    raise UpdateError("部署时出现意外的目标目录：" + mod)
                os.rename(str(stages / mod), str(target))
                moved_new.append(mod)
                journal["moved_new"] = list(moved_new)
                _journal(tx, journal)
            if profile is not None:
                progress("应用当前 Profile 的 MOD 与插件排序")
                for name in order.NAMES:
                    guard()
                    order.atomic_write(profile / name, info["order"][name])
                    written_order.append(name)
                    journal["written_order"] = list(written_order)
                    _journal(tx, journal)
                if read_order_files(profile) != info["order"]:
                    raise UpdateError("排序文件写入后校验失败")
            if ledger_after is not None:
                guard()
                order.atomic_write(state / versions.LEDGER, ledger_after)
                ledger_written = True
                journal["ledger_written"] = True
                _journal(tx, journal)
            journal["status"] = "completed"
            _journal(tx, journal)
            result = {"version": info["version"], "mods": list(info["groups"]),
                      "backup": str(backups), "journal": str(tx / "journal.json"),
                      "profile_backup": str(tx / "profile-backup") if profile is not None else None,
                      "order_applied": bool(info["order"]),
                      "versioned": bool(info["updates"])}
            return result
    except BaseException as exc:
        errors = []
        if tx is not None:
            # Never perform recovery into a running MO2 instance.
            if (profile is not None or offline) and (written_order or moved_new or moved_old or ledger_written):
                try:
                    guard()
                except Exception as err:
                    keep_lock = True
                    journal["status"] = "recovery_required"
                    journal["error"] = str(exc)
                    journal["rollback_errors"] = [str(err)]
                    _journal(tx, journal)
                    raise UpdateError("MO2 已重新启动，停止写入；退出后检查事务备份：" + str(tx)) from exc
            if ledger_written:
                try:
                    if ledger_before is None:
                        (state / versions.LEDGER).unlink()
                    else:
                        order.atomic_write(state / versions.LEDGER, ledger_before)
                except Exception as err:
                    errors.append(str(err))
            for name in reversed(written_order):
                try:
                    if original_order[name] is None:
                        (profile / name).unlink()
                    else:
                        order.atomic_write(profile / name, original_order[name])
                except Exception as err:
                    errors.append(str(err))
            for mod in reversed(moved_new):
                try:
                    os.rename(str(root / mod), str(stages / mod))
                except OSError as err:
                    errors.append(str(err))
            for mod in reversed(moved_old):
                try:
                    if _exists(root / mod):
                        raise UpdateError("恢复目标已存在：" + mod)
                    os.rename(str(backups / mod), str(root / mod))
                except (OSError, UpdateError) as err:
                    errors.append(str(err))
            journal["status"] = "recovery_required" if errors else "rolled_back"
            journal["error"] = str(exc)
            journal["rollback_errors"] = errors
            try:
                _journal(tx, journal)
            except OSError as err:
                errors.append(str(err))
            if errors:
                keep_lock = True
                raise UpdateError("安装失败且需要人工恢复。请退出 MO2，保留目录：%s\n%s" %
                                  (tx, "\n".join(errors))) from exc
            if stages is not None and stages.exists():
                shutil.rmtree(str(stages), ignore_errors=True)
        raise
    finally:
        if not keep_lock:
            try:
                lock.rmdir()
            except OSError as exc:
                if result is not None:
                    result["warning"] = "文件已部署，但安装锁清理失败；退出 MO2 后检查：%s (%s)" % (lock, exc)


def build_package(source, output, version, profile=None):
    """Author packs final installed MOD files from a directory of MOD folders."""
    if not isinstance(version, str) or not VERSION.fullmatch(version):
        raise UpdateError("版本号只允许字母、数字、点、下划线和连字符")
    source = Path(source).resolve(strict=True)
    _regular(source, directory=True)
    output = Path(output).absolute()
    if output.suffix.lower() != ".zip":
        raise UpdateError("输出文件必须为 ZIP")
    if source in output.resolve().parents or _exists(output):
        raise UpdateError("输出 ZIP 必须位于源目录之外且尚不存在")
    if not output.parent.is_dir():
        raise UpdateError("输出目录不存在")
    index, files, total = {}, [], 0
    fd, temporary = tempfile.mkstemp(prefix=".xingli-pack-", suffix=".zip", dir=str(output.parent))
    os.close(fd)
    try:
        with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_DEFLATED, allowZip64=True) as z:
            for mod_dir in sorted(source.iterdir(), key=lambda p: p.name.casefold()):
                _regular(mod_dir, directory=True)
                mod = _mod_name(mod_dir.name)
                before = len(files)
                for path, size in sorted(_walk(mod_dir), key=lambda pair: str(pair[0]).casefold()):
                    parts = path.relative_to(mod_dir).parts
                    if len(parts) == 1 and parts[0].casefold() == "meta.ini":
                        continue
                    relative = "/".join(parts)
                    parts = _parts(relative)
                    _register(index, (mod,) + parts)
                    total += size
                    if len(files) >= MAX_FILES or total > MAX_BYTES:
                        raise UpdateError("更新包超出容量限制")
                    with path.open("rb") as f, z.open("mods/" + mod + "/" + relative, "w", force_zip64=True) as dest:
                        actual, digest = _stream(f, dest, size)
                    files.append({"mod": mod, "path": relative, "size": actual, "sha256": digest})
                if len(files) == before:
                    raise UpdateError("MOD 文件夹为空：" + mod)
            data = {"schema": 1, "product": PRODUCT, "version": version, "files": files}
            if profile is not None:
                profile = mods_directory(Path(profile).absolute())
                ordering = read_order_files(profile)
                order.validate(ordering)
                data["schema"] = 2
                data["order"] = {}
                for name, blob in ordering.items():
                    z.writestr("order/" + name, blob)
                    data["order"][name] = {"size": len(blob), "sha256": hashlib.sha256(blob).hexdigest()}
            z.writestr(MANIFEST, json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8"))
        inspect_package(temporary)
        if _exists(output):
            raise UpdateError("输出文件已存在")
        os.rename(temporary, str(output))
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    return output
