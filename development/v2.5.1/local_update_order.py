# coding: utf-8
"""Validate and preserve native Skyrim SE MO2 profile sorting bytes."""
import os
import re
import tempfile

NAMES = ("modlist.txt", "plugins.txt", "loadorder.txt", "lockedorder.txt")
LIMIT = 8 * 1024**2
PLUGIN = re.compile(r'^[^<>:"/\\|?*\x00-\x1f]+\.(esm|esp|esl)$', re.I)


def lines(blob):
    if len(blob) > LIMIT or b"\0" in blob:
        raise ValueError("排序文件过大或含非法字符")
    return [line.strip() for line in blob.decode("utf-8-sig").splitlines()
            if line.strip() and not line.lstrip().startswith("#")]


def unique(pairs):
    result = {}
    for name, state in pairs:
        key = name.casefold()
        if key in result:
            raise ValueError("排序包含重复条目：" + name)
        result[key] = (name, state)
    return result


def mod_entries(blob):
    pairs = []
    for line in lines(blob):
        name = line[1:]
        # MO2 unmanaged DLC display names contain colons, e.g. *DLC: Dawnguard.
        # They are logical names only and never used to construct disk paths.
        forbidden = '<>"/\\|?*' if line[0] == "*" else '<>:"/\\|?*'
        if (len(line) < 2 or line[0] not in "+-*"
                or name in (".", "..") or name != name.strip()
                or any(ord(c) < 32 or c in forbidden for c in name)):
            raise ValueError("无效的 MOD 排序：" + line)
        pairs.append((name, line[0]))
    return unique(pairs)


def plugins(blob, star=False):
    pairs = []
    for line in lines(blob):
        active = star and line.startswith("*")
        name = line[1:] if active else line
        if not PLUGIN.fullmatch(name):
            raise ValueError("无效插件：" + line)
        pairs.append((name, active))
    return unique(pairs)


def validate(blobs):
    if set(blobs) != set(NAMES):
        raise ValueError("排序必须同时提供四个原生 TXT")
    mods = mod_entries(blobs["modlist.txt"])
    enabled = plugins(blobs["plugins.txt"], True)
    load = plugins(blobs["loadorder.txt"])
    active = {k for k, (_, state) in enabled.items() if state}
    if not mods or not load or not active or not set(enabled) <= set(load):
        raise ValueError("排序为空或插件清单不匹配；要求 Skyrim SE 星号启用格式")
    if [k for k in enabled if k in active] != [k for k in load if k in active]:
        raise ValueError("plugins.txt 与 loadorder.txt 顺序不一致")
    locks, positions = [], set()
    for line in lines(blobs["lockedorder.txt"]):
        name, sep, position = line.rpartition("|")
        if not sep or not PLUGIN.fullmatch(name) or not position.isdecimal():
            raise ValueError("无效锁定排序：" + line)
        number = int(position)
        if name.casefold() not in load or number in positions or number >= len(load):
            raise ValueError("锁定排序与插件清单不匹配：" + line)
        positions.add(number)
        locks.append((name, number))
    unique(locks)
    return mods, load, active


def validate_payload(blobs, groups):
    mods, _, _ = validate(blobs)
    for name in groups:
        item = mods.get(name.casefold())
        if item is None or item[0] != name or item[1] == "*":
            raise ValueError("更新包 MOD 未列入作者排序：" + name)


def validate_targets(blobs, current, dirs, payload, available_plugins=None):
    mods, load, _ = validate(blobs)
    validate_payload(blobs, payload)
    previous = mod_entries(current["modlist.txt"])
    directories = {n.casefold(): n for n in dirs}
    supplied = {n.casefold(): n for n in payload}
    missing = []
    for key, (name, state) in mods.items():
        if state == "*":
            if key not in previous or previous[key][1] != "*":
                missing.append(name)
        elif directories.get(key, supplied.get(key)) != name:
            missing.append(name)
    if missing:
        raise ValueError("排序引用了缺失或名称不一致的 MOD：" + "、".join(missing[:20]))
    extras = [name for key, (name, state) in previous.items()
              if key not in mods and (state == "*" or key in directories)]
    # Also refuse unlisted installed regular folders, including ones not yet
    # represented in the current profile. Backup/separator handling is explicit.
    extras += [n for k, n in directories.items() if k not in mods and k not in previous]
    if extras:
        raise ValueError("作者排序未包含当前档案 MOD，已取消：" + "、".join(extras[:20]))
    if available_plugins is not None:
        known = {name.casefold() for name in available_plugins}
        missing = [name for key, (name, _) in load.items() if key not in known]
        if missing:
            raise ValueError("排序引用了缺失的插件：" + "、".join(missing[:20]))
        extras = sorted(known - set(load))
        if extras:
            raise ValueError("作者 loadorder.txt 未包含当前启用来源的插件：" + "、".join(extras[:20]))


def atomic_write(path, content):
    fd, temp = tempfile.mkstemp(prefix=".xingli-order-", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp, str(path))
    finally:
        if os.path.exists(temp):
            os.unlink(temp)
