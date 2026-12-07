# coding: utf-8
"""Prepare a detached offline update job. No shell invocation."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time


def launch(organizer, archive, root, profile, info, changes, data_dirs):
    helper = Path(__file__).with_name("xingli_offline_update.exe")
    if os.name != "nt" or not helper.is_file():
        raise RuntimeError("缺少 Windows 离线安装组件，请安装完整测试包")
    base = Path(str(organizer.pluginDataPath()))
    if not base.is_absolute():
        raise RuntimeError("无效的插件数据目录")
    base.mkdir(parents=True, exist_ok=True)
    for previous in base.glob("xingli-offline-*"):
        try:
            pending = json.loads((previous / "job.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if (pending.get("pid") == os.getpid() and not (previous / "result.json").exists()
                and not (previous / "cancel").exists()):
            raise RuntimeError("已有等待退出 MO2 的更新任务：" + str(previous))
    folder = Path(tempfile.mkdtemp(prefix="xingli-offline-", dir=str(base)))
    job = {"pid": os.getpid(), "archive": str(Path(archive).resolve(strict=True)),
           "mods": str(root), "profile": str(profile) if profile is not None else None, "digest": info["digest"],
           "targets": changes, "data_dirs": [str(p) for p in data_dirs],
           "selected_mods": list(changes), "apply_order": bool(info["order"])}
    path = folder / "job.json"
    path.write_text(json.dumps(job, ensure_ascii=False, indent=2), encoding="utf-8")
    proc = subprocess.Popen([str(helper), "--job", str(path)], cwd=str(folder),
                            creationflags=subprocess.CREATE_NEW_CONSOLE)
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        if (folder / "ready").is_file():
            return folder
        if proc.poll() is not None or (folder / "result.json").is_file():
            break
        time.sleep(0.1)
    # The helper still waits for the original MO2; cancel even if its
    # onefile bootloader outlives this process by writing a cancellation flag.
    (folder / "cancel").write_text("cancel", encoding="ascii")
    raise RuntimeError("离线安装程序未就绪，已请求取消：" + str(folder))
