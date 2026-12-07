#!/usr/bin/env python3
# coding: utf-8
"""Build a v2.5.1 QA candidate without changing the stable update manifest."""
import ast
import hashlib
from pathlib import Path
import zipfile

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
BASE = ROOT / "update/releases/xingli_Little_assistant_v2.5.0_update.zip"
OUT = ROOT / "qa-build/xingli_Little_assistant_v2.5.1_update.zip"
PREFIX = "xingli_Little_assistant/"
BASE_SHA256 = "3e6e1779d077cdc5b82bed65152dafe96a775ba526dba9cab63cab6515c4b3bd"

def once(text, old, new):
    if text.count(old) != 1:
        raise RuntimeError("Unexpected baseline anchor: " + old)
    return text.replace(old, new, 1)

def main():
    if hashlib.sha256(BASE.read_bytes()).hexdigest() != BASE_SHA256:
        raise RuntimeError("Unexpected v2.5.0 baseline SHA256")
    with zipfile.ZipFile(BASE) as z:
        if z.testzip() is not None:
            raise RuntimeError("Baseline ZIP corrupt")
        files = {i.filename: z.read(i) for i in z.infolist() if not i.is_dir()}
    if files[PREFIX + "version.ini"] != b"[Version]\nlocal = 2.5.0\n":
        raise RuntimeError("Unexpected baseline version")
    key = PREFIX + "consolidation_controller.py"
    source = files[key].decode("utf-8-sig").replace("\r\n", "\n")
    for old, new in (
        ('DEFAULT_VERSION = "2.5.0"', 'DEFAULT_VERSION = "2.5.1"'),
        ("version() 返回版本 2.5.0-user", "version() 返回版本 2.5.1-user"),
        ("return mobase.VersionInfo(2, 5, 0)", "return mobase.VersionInfo(2, 5, 1)"),
        ("from . import announcement_ui\n", "from . import announcement_ui\nfrom . import local_update_ui\n"),
        ("        daily_grid.addWidget(announcement_button, 2, 1)",
         "        daily_grid.addWidget(announcement_button, 2, 1)\n"
         "        local_update_button = QtWidgets.QPushButton(\"本地更新包安装\")\n"
         "        local_update_button.setToolTip(\"选择网盘下载的星黎更新 ZIP，一键校验、备份并部署。\")\n"
         "        local_update_button.clicked.connect(lambda: local_update_ui.show_installer(self))\n"
         "        daily_grid.addWidget(local_update_button, 3, 0, 1, 2)"),
    ):
        source = once(source, old, new)
    files[key] = source.encode("utf-8")
    files[PREFIX + "version.ini"] = b"[Version]\nlocal = 2.5.1\n"
    for name in ("local_update_core.py", "local_update_ui.py", "local_update_order.py", "local_update_launcher.py", "local_update_versions.py"):
        files[PREFIX + name] = (HERE / name).read_bytes()
    helper = ROOT / "qa-build/offline/xingli_offline_update.exe"
    if not helper.is_file():
        raise RuntimeError("Missing built Windows offline installer")
    files[PREFIX + helper.name] = helper.read_bytes()
    files[PREFIX + "CHANGELOG_v2.5.1.md"] = (
        "# v2.5.1 测试版\n\n新增单包选择性安装、可选排序、稳定 MOD ID、旧版指纹、三种更新模式、依赖检查及事务版本数据库。\n"
    ).encode("utf-8")
    for name, content in files.items():
        if name.endswith(".py"):
            ast.parse(content.decode("utf-8-sig"), filename=name, feature_version=(3, 8))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for name in sorted(files):
            z.writestr(name, files[name])
    with zipfile.ZipFile(BASE) as old, zipfile.ZipFile(OUT) as new:
        assert new.testzip() is None
        a = {i.filename: old.read(i) for i in old.infolist() if not i.is_dir()}
        b = {i.filename: new.read(i) for i in new.infolist() if not i.is_dir()}
        assert not (set(a) - set(b))
        assert {k for k in a if a[k] != b[k]} == {key, PREFIX + "version.ini"}
        assert set(b) - set(a) == {PREFIX + name for name in (
            "local_update_core.py", "local_update_ui.py", "local_update_order.py",
            "local_update_launcher.py", "local_update_versions.py", "xingli_offline_update.exe", "CHANGELOG_v2.5.1.md")}
    digest = hashlib.sha256(OUT.read_bytes()).hexdigest()
    OUT.with_suffix(".zip.sha256").write_text(digest + "  " + OUT.name + "\n", encoding="ascii")
    print("QA_BUILD", OUT, OUT.stat().st_size, digest)

if __name__ == "__main__":
    main()
