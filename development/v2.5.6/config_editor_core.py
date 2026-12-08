# coding: utf-8
"""Bounded, explicit config edits with exact backups and BOM-free UTF-8."""
import codecs
import difflib
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import tempfile
import uuid
import xml.etree.ElementTree as ET

from .diagnostic_core import bounded_read, regular, DiagnosticError

LIMIT = 2 * 1024 * 1024
EXTENSIONS = {".ini", ".toml", ".json", ".cfg", ".xml"}
PROFILE_FILES = {"skyrim.ini", "skyrimprefs.ini", "skyrimcustom.ini"}
GAME_FILES = {"enblocal.ini", "enbseries.ini"}
PROTECTED = {"meta.ini", "modorganizer.ini", "settings.ini", "version.ini"}


def _under(path, parent):
    try:
        path.relative_to(parent)
        return True
    except ValueError:
        return False


def approved(path, scope):
    path = Path(path)
    if not path.is_absolute() or path.suffix.casefold() not in EXTENSIONS or path.name.casefold() in PROTECTED:
        raise DiagnosticError("仅允许编辑当前实例内受支持的配置文件；不编辑 MO2 自身元数据")
    regular(path)
    resolved = path.resolve(strict=True)
    name = resolved.name.casefold()
    if name in PROTECTED:
        raise DiagnosticError("受保护的配置")
    roots = {key: Path(value).resolve() for key, value in scope.items() if value}
    allowed = ((name in PROFILE_FILES and resolved.parent in [roots.get("profile"), roots.get("documents")])
               or (name in GAME_FILES and resolved.parent == roots.get("game"))
               or ("data" in roots and _under(resolved, roots["data"] / "SKSE"))
               or ("mods" in roots and _under(resolved, roots["mods"]) and len(resolved.relative_to(roots["mods"]).parts) >= 2)
               or ("overwrite" in roots and _under(resolved, roots["overwrite"] / "SKSE")))
    if not allowed:
        raise DiagnosticError("文件不在当前 MO2 档案、游戏配置或 MOD 目录白名单内")
    return resolved


def decode(raw, legacy=None):
    if raw.startswith((codecs.BOM_UTF32_LE, codecs.BOM_UTF32_BE)):
        codec = "utf-32"
    elif raw.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        codec = "utf-16"
    elif raw.startswith(codecs.BOM_UTF8):
        codec = "utf-8-sig"
    else:
        codec = legacy or "utf-8"
    if codec not in ("utf-8", "utf-8-sig", "utf-16", "utf-32", "gb18030", "cp1252"):
        raise DiagnosticError("不支持的输入编码")
    try:
        text = raw.decode(codec, errors="strict")
    except UnicodeError:
        raise DiagnosticError("无法按指定编码读取；请明确选择原始编码（不会丢弃乱码字节）") from None
    if "\x00" in text or "\u2028" in text or "\u2029" in text:
        raise DiagnosticError("配置包含 NUL 或特殊 Unicode 行分隔符，拒绝编辑以免改变原内容")
    crlf = text.count("\r\n")
    lf = text.count("\n") - crlf
    cr = text.count("\r") - crlf
    newline = max(((crlf, "\r\n"), (lf, "\n"), (cr, "\r")), key=lambda item: item[0])[1] if crlf+lf+cr else "\r\n"
    mixed = sum(n > 0 for n in (crlf, lf, cr)) > 1
    return text.replace("\r\n", "\n").replace("\r", "\n"), codec, newline, mixed


def load(path, scope, legacy=None):
    path = approved(path, scope)
    raw = bounded_read(path, LIMIT)
    text, codec, newline, mixed = decode(raw, legacy)
    return {"path": path, "raw": raw, "text": text, "codec": codec, "newline": newline, "mixed": mixed}


def encode(doc, text):
    if "\x00" in text or text.startswith("\ufeff"):
        raise DiagnosticError("不允许 NUL 或开头的 BOM 字符")
    suffix = doc["path"].suffix.casefold()
    if suffix == ".json":
        try:
            json.loads(text)
        except ValueError as exc:
            raise DiagnosticError("JSON 语法错误：" + str(exc)) from None
    elif suffix == ".xml":
        if re.search(r"<!\s*(?:DOCTYPE|ENTITY)\b", text, re.I):
            raise DiagnosticError("不允许含 DTD / ENTITY 的 XML 配置")
        # Do not silently rewrite encoding declarations for legacy XML.
        decl = re.match(r"\s*<\?xml[^?]*encoding\s*=\s*(['\"])(.*?)\1", text, re.I)
        if decl and decl.group(2).casefold() not in ("utf-8", "utf8"):
            raise DiagnosticError("XML 声明的编码不是 UTF-8；请先将 encoding 明确改为 UTF-8")
        try:
            ET.fromstring(text)
        except ET.ParseError as exc:
            raise DiagnosticError("XML 语法错误：" + str(exc)) from None
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    data = text.replace("\n", doc["newline"]).encode("utf-8")
    if len(data) > LIMIT:
        raise DiagnosticError("保存文件超过 2 MiB 上限")
    return data


def diff(doc, text):
    new = encode(doc, text)
    # Avoid an expensive diff for huge generated repetitive configs.
    old_lines, new_lines = doc["text"].splitlines(True), text.splitlines(True)
    lines = (list(difflib.unified_diff(old_lines, new_lines, fromfile="原配置", tofile="保存后", n=3))
             if max(len(old_lines), len(new_lines)) <= 12000 else ["配置行数过多，未生成逐行差异；请确认完整编辑内容。\n"])
    note = "编码：%s → UTF-8（无 BOM）；%s换行。" % (doc["codec"], "混合换行将统一为原主" if doc["mixed"] else "保持原")
    if new == doc["raw"]:
        return note + "\n无变更。"
    details = "".join(lines)
    if len(details) > 100000:
        details = details[:100000] + "\n……差异预览已截断，请检查编辑区完整内容。"
    return note + "\n" + (details or "仅编码/换行发生变化。")


def _atomic(path, data, mode=None):
    fd, temp = tempfile.mkstemp(prefix=".xingli-config-", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        if mode is not None:
            os.chmod(temp, stat.S_IMODE(mode))
        os.replace(temp, str(path))
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


def save(doc, text, scope, backup_root):
    path = approved(doc["path"], scope)
    new = encode(doc, text)
    old = bounded_read(path, LIMIT)
    if old != doc["raw"]:
        raise DiagnosticError("文件已被其他程序修改，请重新载入；本次未覆盖")
    if old == new:
        return None
    backup_root = Path(backup_root)
    # Backup is under the caller-supplied MO2 plugin data directory.
    if not backup_root.is_absolute():
        raise DiagnosticError("插件数据备份路径无效")
    for parent in (backup_root, *backup_root.parents):
        if os.path.lexists(str(parent)):
            st = parent.lstat()
            if not stat.S_ISDIR(st.st_mode) or getattr(st, "st_file_attributes", 0) & 0x400:
                raise DiagnosticError("备份目录存在链接或特殊路径")
    backup_root.mkdir(parents=True, exist_ok=True)
    folder = backup_root / uuid.uuid4().hex
    folder.mkdir()
    backup = folder / "original.bin"
    _atomic(backup, old)
    _atomic(folder / "record.json", json.dumps({"path": str(path), "old_sha256": hashlib.sha256(old).hexdigest(),
            "new_sha256": hashlib.sha256(new).hexdigest()}, ensure_ascii=False).encode("utf-8"))
    if backup.read_bytes() != old or bounded_read(approved(path, scope), LIMIT) != old:
        raise DiagnosticError("备份校验失败或文件已变化，未保存。备份：" + str(folder))
    try:
        _atomic(path, new, regular(path).stat().st_mode)
        if bounded_read(path, LIMIT) != new:
            raise DiagnosticError("写入后校验失败")
    except Exception as exc:
        raise DiagnosticError("保存失败，请检查文件和原始备份：" + str(folder)) from exc
    return backup
