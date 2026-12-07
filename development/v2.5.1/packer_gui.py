# coding: utf-8
"""Standalone Xingli author update-pack builder; native Windows Tk frontend."""
import argparse
import copy
import hashlib
import json
import os
from pathlib import Path
import queue
import sys
import tempfile
import threading
import traceback
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
import zipfile

import local_update_core as core
import local_update_versions as versions
from versioned_pack import build_versioned

VERSION = "2.5.1"
MODE_LABELS = {"merge": "增量覆盖", "replace": "完整替换", "delta": "差异同步"}
MODE_KEYS = {v: k for k, v in MODE_LABELS.items()}


def discover(source, baseline, previous):
    source = core.mods_directory(Path(source).absolute())
    old = core.mods_directory(Path(baseline).absolute()) if baseline else None
    result = []
    by_name = {r["name"]: r for r in previous}
    for folder in sorted(source.iterdir(), key=lambda p: p.name.casefold()):
        core._regular(folder, directory=True)
        name = core._mod_name(folder.name)
        if name in by_name:
            result.append(copy.deepcopy(by_name[name]))
            continue
        # Stable for the same exact directory name; authors may override it.
        ident = "mod-" + hashlib.sha256(name.encode("utf-8")).hexdigest()[:16]
        existing = old is not None and (old / name).is_dir()
        result.append({"id": ident, "name": name, "version": "",
                       "base_version": "" if existing or old is None else None,
                       "mode": "delta" if existing else "replace", "requires": {}})
    return result


def validate_rows(rows):
    if not rows:
        raise core.UpdateError("请先扫描新版目录并配置 MOD")
    if len(rows) > versions.MAX_MODS:
        raise core.UpdateError("MOD 数量超限")
    ids, names = set(), set()
    for row in rows:
        if not isinstance(row, dict) or set(row) != {"id", "name", "version", "base_version", "mode", "requires"}:
            raise core.UpdateError("更新计划字段错误")
        name = core._mod_name(row["name"])
        ident = versions._id(core, row["id"])
        if ident in ids or name.casefold() in names:
            raise core.UpdateError("重复 MOD ID 或目录名：" + name)
        ids.add(ident)
        names.add(name.casefold())
        try:
            target = versions._version(core, row["version"])
            base = row["base_version"]
            if base is not None:
                versions._version(core, base)
                if base == target:
                    raise core.UpdateError("新旧版本不能相同")
            elif row["mode"] != "replace":
                raise core.UpdateError("新增 MOD 必须使用完整替换")
            if row["mode"] not in MODE_LABELS:
                raise core.UpdateError("更新模式错误")
            versions._requires(core, row["requires"], ident)
        except (ValueError, TypeError, core.UpdateError) as exc:
            raise core.UpdateError(name + "：" + str(exc)) from exc


def plan_bytes(rows):
    return (json.dumps({"schema": 1, "mods": rows}, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def load_plan(path):
    path = Path(path)
    if core._regular(path).st_size > core.MAX_MANIFEST:
        raise core.UpdateError("更新计划文件过大")
    data = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=core._json_unique)
    if not isinstance(data, dict) or set(data) != {"schema", "mods"} or type(data["schema"]) is not int or data["schema"] != 1:
        raise core.UpdateError("不支持的更新计划格式")
    if not isinstance(data["mods"], list):
        raise core.UpdateError("更新计划 MOD 列表无效")
    validate_rows(data["mods"])
    return data["mods"]


def parse_dependencies(text):
    result = {}
    for line in text.splitlines():
        if not line.strip():
            continue
        ident, sep, version = line.partition("=")
        ident, version = ident.strip(), version.strip()
        if not sep or not ident or not version or ident in result:
            raise core.UpdateError("依赖格式应为 MOD-ID=精确版本，每行一项")
        result[ident] = version
    return result


def package(config, report=lambda text: None):
    source, output = Path(config["source"]), Path(config["output"])
    if not config["source"].strip() or not config["output"].strip():
        raise core.UpdateError("请填写新版 MOD 目录和输出 ZIP")
    version = config["version"].strip()
    versions._version(core, version)
    if core._exists(output):
        raise core.UpdateError("输出 ZIP 已存在，请选择新文件；不会覆盖")
    profile = config.get("profile") or None
    baseline = config.get("baseline") or None
    report("正在扫描文件、计算指纹并压缩，请勿修改源文件。")
    if config["versioned"]:
        rows = config["rows"]
        validate_rows(rows)
        if any(row["base_version"] is not None for row in rows) and not baseline:
            raise core.UpdateError("已有 MOD 需要上一版目录快照")
        with tempfile.TemporaryDirectory(prefix="xingli-plan-") as tmp:
            plan = Path(tmp) / "update-plan.json"
            plan.write_bytes(plan_bytes(rows))
            path = build_versioned(source, output, version, plan, baseline=baseline, profile=profile)
    else:
        path = core.build_package(source, output, version, profile=profile)
    report("正在核验 ZIP 内容与每个负载的 SHA256。")
    info = core.inspect_package(path)
    with zipfile.ZipFile(path) as z:
        for files in info["groups"].values():
            for _, size, digest, member in files:
                with z.open(member) as f:
                    h, count = hashlib.sha256(), 0
                    for chunk in iter(lambda: f.read(core.BLOCK), b""):
                        h.update(chunk)
                        count += len(chunk)
                if count != size or h.hexdigest() != digest:
                    raise core.UpdateError("生成包校验失败：" + member)
    report("正在计算整个更新包 SHA256。")
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(core.BLOCK), b""):
            h.update(chunk)
    return {"path": str(path.resolve()), "sha256": h.hexdigest(), "schema": info["schema"],
            "mods": len(info["groups"]), "files": info["count"], "size": path.stat().st_size,
            "removed": sum(len(x["remove"]) for x in info["updates"].values()),
            "order": bool(info["order"])}


class PackerApp:
    def __init__(self, root):
        self.root = root
        root.title("星黎 · 更新包制作工具 v" + VERSION)
        root.geometry("1100x790")
        root.minsize(900, 690)
        root.configure(background="#f4f6f9")
        self.rows = []
        self.busy = False
        self.events = queue.Queue()
        self.last_result = None
        self.vars = {key: tk.StringVar(root) for key in ("source", "baseline", "profile", "output", "version")}
        self.versioned = tk.BooleanVar(root, True)
        self.include_order = tk.BooleanVar(root, False)
        self.status = tk.StringVar(root, "就绪：选择更新后的 MOD 目录，然后扫描。")
        self.summary = tk.StringVar(root, "尚未扫描 MOD")
        self.hash_value = tk.StringVar(root, "")
        self.controls = []
        style = ttk.Style(root)
        if "vista" in style.theme_names():
            style.theme_use("vista")
        root.option_add("*Font", ("Microsoft YaHei UI", 10))
        style.configure("Treeview", rowheight=28)
        style.configure("TButton", padding=(8, 5))
        shell = ttk.Frame(root, padding=20)
        shell.pack(fill="both", expand=True)
        shell.columnconfigure(0, weight=1)
        shell.rowconfigure(2, weight=1)
        header = ttk.Frame(shell)
        header.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        ttk.Label(header, text="星黎更新包制作工具", font=("Microsoft YaHei UI", 19, "bold")).pack(anchor="w")
        ttk.Label(header, text="作者端  /  本地 ZIP  /  不连接网络或修改 MO2 源目录").pack(anchor="w", pady=(4, 0))
        paths = ttk.LabelFrame(shell, text="1  输入与输出", padding=12)
        paths.grid(row=1, column=0, sticky="ew", pady=(0, 12))
        paths.columnconfigure(1, weight=1)
        self.path_row(paths, 0, "新版 / 更新负载目录", "source")
        self.path_row(paths, 1, "旧版 MOD 快照目录", "baseline")
        self.path_row(paths, 2, "作者排序 Profile", "profile")
        self.path_row(paths, 3, "输出 ZIP 文件", "output")
        ttk.Label(paths, text="更新包版本").grid(row=4, column=0, sticky="w", pady=3)
        entry = ttk.Entry(paths, textvariable=self.vars["version"], width=24)
        entry.grid(row=4, column=1, sticky="w", padx=8, pady=3)
        self.controls.append(entry)
        opts = ttk.Frame(paths)
        opts.grid(row=5, column=0, columnspan=3, sticky="w", pady=(6, 0))
        for title, var in (("版本化更新包（推荐）", self.versioned), ("打包作者排序四文件", self.include_order)):
            cb = ttk.Checkbutton(opts, text=title, variable=var, command=self.refresh_summary)
            cb.pack(side="left", padx=(0, 18))
            self.controls.append(cb)
        plan = ttk.LabelFrame(shell, text="2  MOD 更新计划", padding=12)
        plan.grid(row=2, column=0, sticky="nsew", pady=(0, 12))
        plan.columnconfigure(0, weight=1)
        plan.rowconfigure(1, weight=1)
        bar = ttk.Frame(plan)
        bar.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 8))
        for title, action in (("扫描新版目录", self.scan), ("编辑选中 MOD", self.edit),
                              ("批量填写目标版本", self.fill_version), ("导入计划", self.import_plan),
                              ("保存计划", self.export_plan)):
            self.button(bar, title, action).pack(side="left", padx=(0, 6))
        columns = ("name", "id", "old", "new", "mode", "requires")
        self.table = ttk.Treeview(plan, columns=columns, show="headings", selectmode="extended")
        for col, title, width in zip(columns, ("MOD 目录名", "稳定 ID", "源版本", "目标版本", "更新方式", "依赖"),
                                     (260, 190, 100, 100, 100, 150)):
            self.table.heading(col, text=title)
            self.table.column(col, width=width, minwidth=75, stretch=col in ("name", "id", "requires"))
        self.table.grid(row=1, column=0, sticky="nsew")
        scroll = ttk.Scrollbar(plan, orient="vertical", command=self.table.yview)
        scroll.grid(row=1, column=1, sticky="ns")
        self.table.configure(yscrollcommand=scroll.set)
        horizontal = ttk.Scrollbar(plan, orient="horizontal", command=self.table.xview)
        horizontal.grid(row=2, column=0, sticky="ew")
        self.table.configure(xscrollcommand=horizontal.set)
        self.table.bind("<Double-1>", lambda _: self.edit())
        self.controls.append(self.table)
        ttk.Label(plan, textvariable=self.summary, wraplength=920).grid(row=3, column=0, sticky="w", pady=(7, 0))
        ttk.Label(plan, text="增量覆盖：保留旧文件   |   完整替换：新版完整目录   |   差异同步：对比新旧完整目录并删除废弃文件",
                  wraplength=950).grid(row=4, column=0, sticky="w", pady=(4, 0))
        foot = ttk.LabelFrame(shell, text="3  生成与校验", padding=12)
        foot.grid(row=3, column=0, sticky="ew")
        foot.columnconfigure(0, weight=1)
        ttk.Label(foot, textvariable=self.status, wraplength=930).grid(row=0, column=0, columnspan=3, sticky="w")
        self.progress = ttk.Progressbar(foot, mode="indeterminate")
        self.progress.grid(row=1, column=0, columnspan=3, sticky="ew", pady=7)
        self.hash_entry = ttk.Entry(foot, textvariable=self.hash_value, state="readonly")
        self.hash_entry.grid(row=2, column=0, sticky="ew", padx=(0, 8))
        self.copy_button = ttk.Button(foot, text="复制 SHA256", command=self.copy_hash, state="disabled")
        self.copy_button.grid(row=2, column=1, padx=(0, 8))
        self.open_button = ttk.Button(foot, text="打开输出目录", command=self.open_output, state="disabled")
        self.open_button.grid(row=2, column=2)
        self.start_button = self.button(foot, "生成并校验更新 ZIP", self.start)
        self.start_button.grid(row=3, column=0, columnspan=3, sticky="ew", pady=(10, 0))
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.after(100, self.poll)

    def button(self, parent, title, command):
        b = ttk.Button(parent, text=title, command=command)
        self.controls.append(b)
        return b

    def path_row(self, frame, row, title, key):
        ttk.Label(frame, text=title).grid(row=row, column=0, sticky="w", pady=3)
        e = ttk.Entry(frame, textvariable=self.vars[key])
        e.grid(row=row, column=1, sticky="ew", padx=8, pady=3)
        self.controls.append(e)
        self.button(frame, "浏览…", lambda: self.browse(key)).grid(row=row, column=2, pady=3)

    def browse(self, key):
        if key == "output":
            value = filedialog.asksaveasfilename(parent=self.root, title="选择输出 ZIP", defaultextension=".zip",
                                                  filetypes=[("ZIP 更新包", "*.zip")])
        else:
            value = filedialog.askdirectory(parent=self.root, title="选择目录", mustexist=True)
        if value:
            self.vars[key].set(value)
            if key == "profile":
                self.include_order.set(True)
            if key == "source" and not self.vars["output"].get():
                self.vars["output"].set(str(Path(value).parent / "Xingli-Update.zip"))
            self.refresh_summary()

    def refresh_summary(self):
        count = len(self.rows)
        pending = sum(not r["version"] or r["base_version"] == "" for r in self.rows)
        text = ("版本化：%d 个 MOD，%d 个待填写版本" % (count, pending) if self.versioned.get()
                else "简易覆盖 / 仅排序：使用兼容旧格式，不读取版本计划。")
        text += "  ·  " + ("包含作者排序" if self.include_order.get() else "不包含排序")
        self.summary.set(text)

    def render(self):
        self.table.delete(*self.table.get_children())
        for i, row in enumerate(self.rows):
            old = "新增" if row["base_version"] is None else (row["base_version"] or "待确认")
            deps = ", ".join(k + "=" + v for k, v in row["requires"].items()) or "—"
            self.table.insert("", "end", iid=str(i), values=(
                row["name"], row["id"], old, row["version"] or "待填写", MODE_LABELS.get(row["mode"], "?"), deps))
        self.refresh_summary()

    def scan(self):
        if self.busy:
            return
        try:
            if not self.vars["source"].get().strip():
                raise core.UpdateError("请先选择新版目录")
            rows = discover(self.vars["source"].get(), self.vars["baseline"].get(), self.rows)
            removed = {r["name"] for r in self.rows} - {r["name"] for r in rows}
            if removed and not messagebox.askyesno("扫描计划", "新目录不包含原计划中的 %d 个 MOD。仅保留当前目录的条目？" % len(removed), parent=self.root):
                return
            self.rows = rows
            self.render()
            self.status.set("扫描完成。请核对源版本、目标版本、稳定 ID 和更新模式。")
        except Exception as exc:
            messagebox.showerror("扫描失败", str(exc), parent=self.root)

    def edit(self):
        if self.busy:
            return
        selection = self.table.selection()
        if len(selection) != 1:
            messagebox.showinfo("编辑 MOD", "请选择一个 MOD 后编辑（双击也可）。", parent=self.root)
            return
        index = int(selection[0])
        row = self.rows[index]
        dialog = tk.Toplevel(self.root)
        dialog.title("编辑 MOD · " + row["name"])
        dialog.transient(self.root)
        dialog.grab_set()
        frame = ttk.Frame(dialog, padding=18)
        frame.pack(fill="both", expand=True)
        frame.columnconfigure(1, weight=1)
        fields = {key: tk.StringVar(dialog, "" if row[key] is None else str(row[key]))
                  for key in ("id", "version", "base_version")}
        new = tk.BooleanVar(dialog, row["base_version"] is None)
        mode = tk.StringVar(dialog, MODE_LABELS[row["mode"]])
        ttk.Label(frame, text=row["name"], font=("Microsoft YaHei UI", 13, "bold"), wraplength=520).grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 12))
        for i, (label, key) in enumerate((("稳定 MOD ID", "id"), ("目标版本", "version"), ("源版本", "base_version")), 1):
            ttk.Label(frame, text=label).grid(row=i, column=0, sticky="w", pady=5)
            ttk.Entry(frame, textvariable=fields[key], width=48).grid(row=i, column=1, sticky="ew", pady=5)
        ttk.Checkbutton(frame, text="这是新增 MOD（无旧版）", variable=new,
                        command=lambda: mode.set("完整替换") if new.get() else None).grid(row=4, column=1, sticky="w", pady=4)
        ttk.Label(frame, text="更新模式").grid(row=5, column=0, sticky="w", pady=5)
        ttk.Combobox(frame, state="readonly", textvariable=mode, values=list(MODE_KEYS)).grid(row=5, column=1, sticky="ew", pady=5)
        ttk.Label(frame, text="依赖（每行 ID=版本）").grid(row=6, column=0, sticky="nw", pady=5)
        deps = tk.Text(frame, width=45, height=5, font=("Microsoft YaHei UI", 10))
        deps.grid(row=6, column=1, sticky="ew", pady=5)
        deps.insert("1.0", "\n".join(k + "=" + v for k, v in row["requires"].items()))
        ttk.Label(frame, text="稳定 ID 一旦发布，请在后续版本保持一致。已有 MOD 必须填写真实旧版本。",
                  wraplength=520).grid(row=7, column=0, columnspan=2, sticky="w", pady=8)
        def save():
            try:
                updated = {"name": row["name"], "id": fields["id"].get().strip(), "version": fields["version"].get().strip(),
                           "base_version": None if new.get() else fields["base_version"].get().strip(),
                           "mode": MODE_KEYS[mode.get()], "requires": parse_dependencies(deps.get("1.0", "end-1c"))}
                validate_rows([updated])
                if any(r["id"] == updated["id"] for j, r in enumerate(self.rows) if j != index):
                    raise core.UpdateError("稳定 ID 与其他 MOD 冲突")
                self.rows[index] = updated
                self.render()
                self.table.selection_set(str(index))
                dialog.destroy()
            except Exception as exc:
                messagebox.showerror("计划无效", str(exc), parent=dialog)
        bar = ttk.Frame(frame)
        bar.grid(row=8, column=0, columnspan=2, sticky="e")
        ttk.Button(bar, text="取消", command=dialog.destroy).pack(side="left", padx=5)
        ttk.Button(bar, text="保存", command=save).pack(side="left", padx=5)

    def fill_version(self):
        if self.busy:
            return
        try:
            value = versions._version(core, self.vars["version"].get().strip())
            indices = [int(i) for i in self.table.selection()] or list(range(len(self.rows)))
            if indices and messagebox.askyesno("批量版本", "用更新包版本 %s 填充 %d 个条目中尚未填写的目标版本？" % (value, len(indices)), parent=self.root):
                for i in indices:
                    if not self.rows[i]["version"]:
                        self.rows[i]["version"] = value
                self.render()
        except Exception as exc:
            messagebox.showerror("版本无效", str(exc), parent=self.root)

    def import_plan(self):
        if self.busy:
            return
        path = filedialog.askopenfilename(parent=self.root, title="导入已有更新计划", filetypes=[("JSON 计划", "*.json")])
        if not path:
            return
        try:
            rows = load_plan(path)
            self.rows = rows
            self.versioned.set(True)
            self.render()
            self.status.set("已导入计划；请核对新版目录与计划是否一致。")
        except Exception as exc:
            messagebox.showerror("导入失败", str(exc), parent=self.root)

    def export_plan(self):
        if self.busy:
            return
        try:
            validate_rows(self.rows)
            path = filedialog.asksaveasfilename(parent=self.root, defaultextension=".json",
                                                initialfile="update-plan.json", filetypes=[("JSON 计划", "*.json")])
            if path:
                Path(path).write_bytes(plan_bytes(self.rows))
                self.status.set("计划已保存：" + path)
        except Exception as exc:
            messagebox.showerror("计划无效", str(exc), parent=self.root)

    def config(self):
        cfg = {k: v.get().strip() for k, v in self.vars.items()}
        cfg["profile"] = cfg["profile"] if self.include_order.get() else ""
        if self.include_order.get() and not cfg["profile"]:
            raise core.UpdateError("已勾选打包排序，请选择作者 Profile")
        cfg["versioned"] = self.versioned.get()
        cfg["rows"] = copy.deepcopy(self.rows)
        if not cfg["source"] or not cfg["output"]:
            raise core.UpdateError("请选择新版 MOD 目录及输出 ZIP 文件")
        versions._version(core, cfg["version"])
        if cfg["versioned"]:
            validate_rows(cfg["rows"])
            if not cfg["baseline"] and any(r["base_version"] is not None for r in cfg["rows"]):
                raise core.UpdateError("已有 MOD 需要上一版目录快照")
        return cfg

    def start(self):
        if self.busy:
            return
        try:
            cfg = self.config()
            if core._exists(Path(cfg["output"])):
                raise core.UpdateError("输出 ZIP 已存在，请选择新文件")
        except Exception as exc:
            messagebox.showerror("无法打包", str(exc), parent=self.root)
            return
        self.busy = True
        self.last_result = None
        self.hash_value.set("")
        for widget in self.controls + [self.copy_button, self.open_button]:
            widget.state(["disabled"])
        self.progress.start(12)
        self.status.set("正在启动打包任务…")
        def worker():
            try:
                result = package(cfg, lambda s: self.events.put(("status", s)))
                self.events.put(("success", result))
            except Exception:
                self.events.put(("error", traceback.format_exc()))
        threading.Thread(target=worker, daemon=True).start()

    def poll(self):
        try:
            while True:
                kind, value = self.events.get_nowait()
                if kind == "status":
                    self.status.set(value)
                    continue
                self.busy = False
                self.progress.stop()
                for widget in self.controls:
                    widget.state(["!disabled"])
                if kind == "success":
                    self.last_result = value
                    self.hash_value.set(value["sha256"])
                    self.copy_button.state(["!disabled"])
                    self.open_button.state(["!disabled"])
                    self.status.set("完成：%d 个 MOD，%d 个负载文件，%d 个删除项，%.2f MiB；ZIP 已校验。" %
                                    (value["mods"], value["files"], value["removed"], value["size"]/1024**2))
                    messagebox.showinfo("打包完成", value["path"] + "\n\nSHA256:\n" + value["sha256"], parent=self.root)
                else:
                    self.status.set("打包失败。请检查错误信息；不要发布未通过校验的 ZIP。")
                    messagebox.showerror("打包失败", value[-5000:], parent=self.root)
        except queue.Empty:
            pass
        self.root.after(100, self.poll)

    def copy_hash(self):
        if self.last_result:
            self.root.clipboard_clear()
            self.root.clipboard_append(self.last_result["sha256"])

    def open_output(self):
        if self.last_result:
            os.startfile(str(Path(self.last_result["path"]).parent))

    def close(self):
        if self.busy:
            messagebox.showinfo("正在打包", "请等待当前打包完成，避免产生不完整文件。", parent=self.root)
        else:
            self.root.destroy()


def self_test(log):
    root = None
    try:
        with tempfile.TemporaryDirectory(prefix="星黎测试-") as tmp:
            home = Path(tmp)
            source = home / "新版"
            baseline = home / "旧版"
            for folder in (source / "着色器", source / "扩展", baseline / "着色器"):
                folder.mkdir(parents=True)
            (baseline / "着色器" / "old.dll").write_bytes(b"old")
            (baseline / "着色器" / "keep.txt").write_bytes(b"keep")
            (source / "着色器" / "keep.txt").write_bytes(b"keep")
            (source / "着色器" / "new.dll").write_bytes(b"new")
            (source / "扩展" / "addon.esp").write_bytes(b"addon")
            root = tk.Tk()
            root.withdraw()
            app = PackerApp(root)
            for key, value in {"source": str(source), "baseline": str(baseline),
                               "output": str(home / "测试.zip"), "version": "12.07"}.items():
                app.vars[key].set(value)
            app.rows = discover(source, baseline, [])
            assert len(app.rows) == 2
            by_name = {row["name"]: row for row in app.rows}
            shader, addon = by_name["着色器"], by_name["扩展"]
            assert shader["base_version"] == "" and addon["base_version"] is None
            shader.update(version="2", base_version="1", mode="delta")
            addon.update(version="1", requires={shader["id"]: "2"})
            app.render()
            root.update_idletasks()
            assert len(app.table.get_children()) == 2
            plan = home / "plan.json"
            plan.write_bytes(plan_bytes(app.rows))
            assert load_plan(plan) == app.rows
            assert parse_dependencies(shader["id"] + "=2") == {shader["id"]: "2"}
            assert discover(source, baseline, load_plan(plan)) == app.rows
            result = package(app.config())
            assert result["schema"] == 3 and result["mods"] == 2 and result["removed"] == 1
            assert result["files"] == 2 and not result["order"]
            with zipfile.ZipFile(result["path"]) as z:
                assert z.testzip() is None
                assert "mods/着色器/keep.txt" not in z.namelist()
            assert hashlib.sha256(Path(result["path"]).read_bytes()).hexdigest() == result["sha256"]
            # Exercise optional four-file sorting and old-format compatibility.
            profile = home / "作者排序"
            profile.mkdir()
            for name, blob in {"modlist.txt": "+扩展\n+着色器\n".encode("utf-8"),
                               "plugins.txt": b"*addon.esp\n",
                               "loadorder.txt": b"Skyrim.esm\naddon.esp\n",
                               "lockedorder.txt": b""}.items():
                (profile / name).write_bytes(blob)
            app.vars["profile"].set(str(profile))
            app.include_order.set(True)
            app.vars["output"].set(str(home / "带排序.zip"))
            second = package(app.config())
            assert second["order"] and second["schema"] == 3
            app.versioned.set(False)
            app.include_order.set(False)
            app.vars["output"].set(str(home / "legacy.zip"))
            assert package(app.config())["schema"] == 1
            root.destroy()
            root = None
        Path(log).write_text("PASS: Tk frontend, Unicode paths, scan, plan roundtrip, schema 3 delta/dependency payload, SHA256, optional sorting, schema 1\n", encoding="utf-8")
        return 0
    except Exception:
        Path(log).write_text(traceback.format_exc(), encoding="utf-8")
        return 1
    finally:
        if root is not None:
            root.destroy()


def main():
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--self-test", type=Path)
    args = parser.parse_args()
    if args.self_test:
        return self_test(args.self_test)
    root = tk.Tk()
    PackerApp(root)
    root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
