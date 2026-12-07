# coding: utf-8
"""Windows helper: wait on the exact MO2 process handle before any writes."""
import argparse
import ctypes
from ctypes import wintypes
import csv
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import traceback
import local_update_core as core


def wait_for_mo2(pid, folder):
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.QueryFullProcessImageNameW.argtypes = (wintypes.HANDLE, wintypes.DWORD,
                                                 wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD))
    kernel.QueryFullProcessImageNameW.restype = wintypes.BOOL
    kernel.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    kernel.WaitForSingleObject.restype = wintypes.DWORD
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    handle = kernel.OpenProcess(0x00100000 | 0x1000, False, pid)
    if not handle:
        raise OSError("无法获取 MO2 进程句柄；未执行更新")
    try:
        name = ctypes.create_unicode_buffer(32768)
        size = wintypes.DWORD(len(name))
        if not kernel.QueryFullProcessImageNameW(handle, 0, name, ctypes.byref(size)):
            raise OSError("无法确认 MO2 进程")
        if Path(name.value).name.casefold() != "modorganizer.exe":
            raise RuntimeError("指定进程不是 ModOrganizer.exe")
        (folder / "ready").write_text("ready", encoding="ascii")
        print("请正常退出 MO2。退出前不会写入 MOD 或排序。", flush=True)
        deadline = time.monotonic() + 15 * 60
        while time.monotonic() < deadline:
            if (folder / "cancel").exists():
                raise RuntimeError("更新已取消")
            code = kernel.WaitForSingleObject(handle, 500)
            if code == 0:
                if (folder / "cancel").exists():
                    raise RuntimeError("更新已取消")
                return
            if code != 258:
                raise RuntimeError("等待 MO2 退出失败")
        raise RuntimeError("等待 MO2 退出超时，未安装")
    finally:
        kernel.CloseHandle(handle)


def no_mo2():
    tasklist = Path(os.environ["SystemRoot"]) / "System32" / "tasklist.exe"
    proc = subprocess.run([str(tasklist), "/FO", "CSV", "/NH", "/FI", "IMAGENAME eq ModOrganizer.exe"],
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True,
                          creationflags=0x08000000, timeout=15)
    for row in csv.reader(io.StringIO(proc.stdout.decode("mbcs", errors="replace"))):
        if row and row[0].casefold() == "modorganizer.exe":
            raise RuntimeError("检测到 MO2 正在运行，请关闭全部 MO2 实例")


def perform(job, guard=no_mo2):
    return core.install_package(job["archive"], job["mods"], job["digest"], job["targets"],
                                progress=lambda msg: print(msg, flush=True),
                                profile=job["profile"], data_dirs=job["data_dirs"], guard=guard,
                                selected_mods=job.get("selected_mods"), apply_order=job.get("apply_order"),
                                offline=True)


def main():
    # Frozen Windows executables may inherit a legacy console/pipe encoding.
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    parser = argparse.ArgumentParser(description="星黎 MO2 离线更新组件")
    parser.add_argument("--job", type=Path, required=True)
    args = parser.parse_args()
    path = args.job.resolve(strict=True)
    try:
        job = json.loads(path.read_text(encoding="utf-8"))
        wait_for_mo2(int(job["pid"]), path.parent)
        result = perform(job)
        result["success"] = True
        message = ("MOD 和排序已部署完成。" if result["order_applied"] else "所选 MOD 已部署完成，未应用作者排序。")
        message += "\n请重新打开原 MO2 实例及 Profile。\n备份：" + result["backup"]
        if result.get("warning"):
            message += "\n" + result["warning"]
        code = 0
    except Exception as exc:
        traceback.print_exc()
        message = "更新未完成：" + str(exc)
        result = {"success": False, "error": str(exc)}
        code = 1
    core.order.atomic_write(path.parent / "result.json",
                            json.dumps(result, ensure_ascii=False, indent=2).encode("utf-8"))
    print(message, flush=True)
    ctypes.windll.user32.MessageBoxW(None, message, "星黎 MO2 更新", 0x40 if code == 0 else 0x10)
    return code


if __name__ == "__main__":
    sys.exit(main())
