#!/usr/bin/env python3
# coding: utf-8
"""Build the authorized v2.5.4 integration from the v2.5.0 + v2.5.1 reproducible base."""
import ast
import configparser
import hashlib
import io
import json
import os
from pathlib import Path
import zipfile
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
PREFIX = "xingli_Little_assistant/"
BASE = ROOT / "qa-build/xingli_Little_assistant_v2.5.1_update.zip"
OVERLAY = HERE / "integration_overlay.zip"
OVERLAY_SHA = "b4094442c95f5f1a4f76350796a4798c290ae65cbe8120c94c8607315f334c29"
VERSION = "2.5.4"
OUTPUT = ROOT / "qa-build" / ("xingli_Little_assistant_v" + VERSION + "_update.zip")
TEST_DIR = ROOT / "qa-build/v254-tests"
RELEASE_DIR = ROOT / "qa-build/v254-release"


def load_zip(path):
    with zipfile.ZipFile(path) as z:
        assert z.testzip() is None
        names = [i.filename for i in z.infolist() if not i.is_dir()]
        assert len(set(names)) == len(names)
        for n in names:
            assert not n.startswith(("/", "\\")) and "\\" not in n
            assert all(x and x not in (".", "..") and ":" not in x for x in n.split("/"))
        return {n: z.read(n) for n in names}


def exact_updater_check(files):
    tree = ast.parse(files[PREFIX + "auto_updater.py"].decode("utf-8-sig"))
    wanted_constants = {"RUNTIME_ARTIFACT_DIRS", "RUNTIME_ARTIFACT_SUFFIXES"}
    wanted_functions = {"_archive_member_is_runtime_artifact", "_validate_update_archive_hygiene", "_safe_extract_zip", "_find_plugin_source", "_read_staged_version"}
    nodes = [n for n in tree.body if (isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id in wanted_constants for t in n.targets)) or (isinstance(n, ast.FunctionDef) and n.name in wanted_functions)]
    assert len(nodes) == 7
    ns = {"os": os, "zipfile": zipfile, "configparser": configparser, "PRODUCT_ID": "xingli_Little_assistant"}
    exec(compile(ast.Module(body=nodes, type_ignores=[]), "<original updater>", "exec"), ns)
    with zipfile.ZipFile(OUTPUT) as z:
        ns["_validate_update_archive_hygiene"](z)
        TEST_DIR.mkdir(parents=True, exist_ok=True)
        ns["_safe_extract_zip"](z, str(TEST_DIR))
    source = ns["_find_plugin_source"](str(TEST_DIR))
    assert ns["_read_staged_version"](source) == VERSION
    return Path(source)


def main():
    assert hashlib.sha256(OVERLAY.read_bytes()).hexdigest() == OVERLAY_SHA
    original = load_zip(BASE)
    overlay = load_zip(OVERLAY)
    test_source = overlay.pop("tests/test_qt_settings.py").decode("utf-8")
    # Search the exact checkbox label, avoiding ambiguity from other tooltip text.
    old = "d.search.setText('悬停');app.processEvents()"
    assert test_source.count(old) == 1
    test_source = test_source.replace(old, "d.search.setText(d.checks['hover_card'].text());app.processEvents()")
    assert len(overlay) == 89
    assert all(n.startswith(PREFIX) and not n.endswith(".exe") for n in overlay)
    allowed_modified = {
        PREFIX + "__init__.py", PREFIX + "consolidation_controller.py", PREFIX + "version.ini",
    }
    assert set(overlay).intersection(original) == allowed_modified
    files = dict(original)
    files.update(overlay)
    assert files[PREFIX + "version.ini"] == b"[Version]\nlocal = 2.5.4\n"
    assert files[PREFIX + "xingli_offline_update.exe"] == original[PREFIX + "xingli_offline_update.exe"]
    for name, content in files.items():
        if name.endswith(".py"):
            ast.parse(content.decode("utf-8-sig"), filename=name, feature_version=(3, 8))
        elif name.endswith(".json"):
            json.loads(content.decode("utf-8-sig"))
    with zipfile.ZipFile(OUTPUT, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for name, data in sorted(files.items()):
            z.writestr(name, data)
    assert load_zip(OUTPUT) == files
    source = exact_updater_check(files)
    plugin_ast = ast.parse((source / "mo2_improved/plugin.py").read_text(encoding="utf-8"))
    klass = next(n for n in plugin_ast.body if isinstance(n, ast.ClassDef) and n.name == "MO2ImprovedPlugin")
    assert ast.unparse(klass.bases[0]) == "mobase.IPlugin"
    assert not {"display", "displayName", "tooltip", "icon", "setParentWidget"}.intersection(
        n.name for n in klass.body if isinstance(n, ast.FunctionDef))
    (TEST_DIR / "test_qt_settings.py").write_text(test_source, encoding="utf-8")
    blob = OUTPUT.read_bytes()
    digest = hashlib.sha256(blob).hexdigest()
    latest = json.loads((ROOT / "update/latest.json").read_text(encoding="utf-8-sig"))
    assert latest["version"] == "2.5.0", "unexpected stable release baseline"
    latest.update({
        "version": VERSION,
        "title": "星黎 MO2 小助手 2.5.4：模组更新包与增强设置",
        "published_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "changelog": "新增网盘 ZIP 选择性安装、版本化增量/完整替换/差异更新、依赖检查、可选排序和失败回滚；集成经授权的 MO2 Improved 1.1.5.0 PyQt5 兼容版及简体中文。修复分隔符箭头；增强设置仅从小助手工具入口打开，默认启用推荐分隔符、右键菜单和悬浮信息功能；统一白色卡片及蓝色界面风格。保留现有用户配置，不自动修改模组排序。",
        "package": {"filename": OUTPUT.name, "size": len(blob), "sha256": digest, "mirrors": [
            {"name": "Gitee 国内主源", "url": "https://gitee.com/HR-world/xingli/raw/main/update/releases/" + OUTPUT.name},
            {"name": "GitHub 备用源", "url": "https://raw.githubusercontent.com/haoranzheng/xingli/main/update/releases/" + OUTPUT.name},
        ]}
    })
    RELEASE_DIR.mkdir(parents=True, exist_ok=True)
    (RELEASE_DIR / "latest.json").write_text(json.dumps(latest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (RELEASE_DIR / OUTPUT.name).write_bytes(blob)
    (RELEASE_DIR / "SHA256.txt").write_text(digest + "  " + OUTPUT.name + "\n", encoding="ascii")
    print("V254_BUILD_VERIFIED", len(files), len(blob), digest)
    print("V251_UNCHANGED", len(original) - len(allowed_modified), "of", len(original))
    print("V254_QT_TEST_DIR", TEST_DIR)

if __name__ == "__main__":
    main()
