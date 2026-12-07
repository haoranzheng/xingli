# coding: utf-8
"""One-click local update installation; MO2 access stays on the GUI thread."""
from pathlib import Path
try:
    from PyQt6 import QtCore, QtWidgets
except ImportError:
    from PyQt5 import QtCore, QtWidgets

from . import local_update_core as core
from . import dialog_ownership
from . import local_update_launcher


def _exec(dialog):
    return dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()


def _standard(name):
    return getattr(getattr(QtWidgets.QMessageBox, "StandardButton", QtWidgets.QMessageBox), name)


def _check_mo2(organizer, root, changes):
    for name, exists in changes.items():
        mod = organizer.modList().getMod(name)
        if exists:
            if mod is None or any(callable(getattr(mod, flag, None)) and getattr(mod, flag)()
                                  for flag in ("isSeparator", "isOverwrite", "isForeign")):
                raise core.UpdateError("目标不是 MO2 普通托管 MOD：" + name)
            if Path(str(mod.absolutePath())).resolve(strict=True) != root / name:
                raise core.UpdateError("MO2 MOD 路径与更新目标不一致：" + name)
        elif mod is not None:
            raise core.UpdateError("MOD 名称已被 MO2 使用：" + name)


def _qt_enum(group, name):
    return getattr(getattr(QtCore.Qt, group, QtCore.Qt), name)


def _dialog_code(name):
    return getattr(getattr(QtWidgets.QDialog, "DialogCode", QtWidgets.QDialog), name)


class SelectionDialog(QtWidgets.QDialog):
    def __init__(self, parent, root, info, states):
        super().__init__(parent)
        self.setWindowTitle("选择本地更新内容")
        self.resize(730, 560)
        self.setModal(True)
        self.info, self.states = info, states
        self.items = {}
        layout = QtWidgets.QVBoxLayout(self)
        heading = QtWidgets.QLabel("更新包版本：%s\n目标 MOD 目录：%s" % (info["version"], root))
        heading.setWordWrap(True)
        layout.addWidget(heading)
        hint = QtWidgets.QLabel("仅安装勾选的 MOD。取消勾选可保留现有版本；排序默认不更新。")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        row = QtWidgets.QHBoxLayout()
        for title, checked in (("全选", True), ("全不选", False)):
            button = QtWidgets.QPushButton(title)
            button.clicked.connect(lambda _=False, value=checked: self.set_all(value))
            row.addWidget(button)
        self.search = QtWidgets.QLineEdit()
        self.search.setPlaceholderText("搜索 MOD 名称")
        row.addWidget(self.search, 1)
        layout.addLayout(row)
        self.list = QtWidgets.QListWidget()
        layout.addWidget(self.list, 1)
        for name, files in info["groups"].items():
            state = states[name]
            valid = type(state) is bool
            size = sum(entry[1] for entry in files) / 1024**2
            status = ("更新" if state else "新增") if valid else "不可安装"
            description = "%s  %s  |  %.2f MiB" % (status, name, size)
            details = info.get("version_labels", {}).get(name)
            if details:
                mode = {"merge": "增量覆盖", "replace": "完整替换", "delta": "差异同步"}[details["mode"]]
                description += "  |  %s → %s  |  %s" % (details["current"], details["target"], mode)
                if details["remove"]:
                    description += "  |  删除 %d 项" % details["remove"]
            item = QtWidgets.QListWidgetItem(description)
            if details:
                item.setToolTip("源版本和完整文件指纹将在退出 MO2 后验证。\n依赖：" +
                                ("、".join(k + "@" + v for k, v in details["requires"].items()) or "无"))
            item.setFlags(item.flags() | _qt_enum("ItemFlag", "ItemIsUserCheckable"))
            item.setCheckState(_qt_enum("CheckState", "Checked" if valid else "Unchecked"))
            if not valid:
                item.setFlags(item.flags() & ~_qt_enum("ItemFlag", "ItemIsEnabled"))
                item.setToolTip(str(state))
            self.items[name] = item
            self.list.addItem(item)
        self.apply_order = QtWidgets.QCheckBox("同时应用作者完整 MOD / 插件排序（当前 Profile）")
        self.apply_order.setChecked(False)
        self.apply_order.setEnabled(bool(info["order"]))
        layout.addWidget(self.apply_order)
        self.warning = QtWidgets.QLabel(
            "不更新排序：保留当前 Profile，不自动启用新增 MOD。"
            "勾选排序时，缺失 MOD/插件或额外自定义 MOD 会阻止应用，"
            "并可返回取消排序选项。新增 MOD 的启用状态以作者排序为准。"
            "带版本清单的更新必须退出 MO2，校验旧版文件及依赖；完整替换会移除旧目录中"
            "未包含在新版中的文件，并保留旧目录备份。")
        self.warning.setWordWrap(True)
        layout.addWidget(self.warning)
        self.summary = QtWidgets.QLabel()
        layout.addWidget(self.summary)
        buttons = QtWidgets.QHBoxLayout()
        buttons.addStretch()
        cancel = QtWidgets.QPushButton("取消")
        cancel.clicked.connect(self.reject)
        buttons.addWidget(cancel)
        self.install_button = QtWidgets.QPushButton("确认安装选中内容")
        self.install_button.clicked.connect(self.accept)
        buttons.addWidget(self.install_button)
        layout.addLayout(buttons)
        self.list.itemChanged.connect(self.sync)
        self.apply_order.toggled.connect(self.sync)
        self.search.textChanged.connect(self.filter)
        self.sync()

    def selected(self):
        return [name for name, item in self.items.items()
                if type(self.states[name]) is bool
                and item.checkState() == _qt_enum("CheckState", "Checked")]

    def set_all(self, checked):
        self.list.blockSignals(True)
        try:
            for name, item in self.items.items():
                if type(self.states[name]) is bool:
                    item.setCheckState(_qt_enum("CheckState", "Checked" if checked else "Unchecked"))
        finally:
            self.list.blockSignals(False)
        self.sync()

    def filter(self, text):
        for name, item in self.items.items():
            item.setHidden(text.casefold() not in name.casefold())

    def sync(self, *_):
        selected = self.selected()
        size = sum(entry[1] for name in selected for entry in self.info["groups"][name])
        ordered = self.apply_order.isChecked() and self.apply_order.isEnabled()
        if ordered:
            size += sum(len(blob) for blob in self.info["order"].values())
        self.summary.setText("已选 %d / %d 个 MOD  |  %.2f MiB  |  %s" %
                             (len(selected), len(self.items), size / 1024**2,
                              "应用作者排序" if ordered else "保留当前排序"))
        self.install_button.setEnabled(bool(selected or ordered))

    def accept(self):
        if self.install_button.isEnabled():
            super().accept()


class InstallWorker(QtCore.QThread):
    progress = QtCore.pyqtSignal(str)

    def __init__(self, archive, root, info, changes, parent):
        super().__init__(parent)
        self.archive, self.root, self.info, self.changes = archive, root, info, changes
        self.result = None
        self.error = None

    def run(self):
        try:
            self.result = core.install_package(
                self.archive, self.root, self.info["digest"], self.changes, self.progress.emit,
                selected_mods=list(self.changes), apply_order=False)
        except Exception as exc:
            self.error = str(exc)


class InstallDialog(QtWidgets.QDialog):
    def __init__(self, controller, archive, root, info, changes):
        super().__init__(dialog_ownership.owner(controller))
        self.controller = controller
        self.setWindowTitle("星黎 · 本地更新包安装")
        self.resize(520, 180)
        layout = QtWidgets.QVBoxLayout(self)
        self.label = QtWidgets.QLabel("正在准备更新，请勿关闭 MO2 或启动游戏。")
        self.label.setWordWrap(True)
        layout.addWidget(self.label)
        self.bar = QtWidgets.QProgressBar()
        self.bar.setRange(0, 0)
        layout.addWidget(self.bar)
        self.close_button = QtWidgets.QPushButton("关闭")
        self.close_button.setEnabled(False)
        self.close_button.clicked.connect(self.accept)
        layout.addWidget(self.close_button)
        self.worker = InstallWorker(archive, root, info, changes, self)
        self.worker.progress.connect(self.label.setText)
        self.worker.finished.connect(self._finished)
        self.setModal(True)

    def start(self):
        self.worker.start()
        _exec(self)

    def reject(self):
        if not self.worker.isRunning():
            super().reject()

    def closeEvent(self, event):
        if self.worker.isRunning():
            event.ignore()
        else:
            super().closeEvent(event)

    def _finished(self):
        self.bar.setRange(0, 1)
        self.close_button.setEnabled(True)
        if self.worker.error is not None:
            self.bar.setValue(0)
            self.label.setText("安装失败：" + self.worker.error)
            QtWidgets.QMessageBox.critical(self, "本地更新未完成", self.worker.error)
            return
        result = self.worker.result
        if result is None:
            self.label.setText("安装未返回结果，请检查备份与日志。")
            return
        self.bar.setValue(1)
        detail = "已部署 %d 个 MOD。\n旧版完整备份：\n%s\n\n新增 MOD 请按需要手动启用；未修改档案或排序。" % (
            len(result["mods"]), result["backup"])
        try:
            self.controller.organizer.refresh(True)
        except Exception as exc:
            detail += "\n\n文件已部署，但 MO2 刷新失败，请重新启动 MO2：" + str(exc)
        if result.get("warning"):
            detail += "\n\n" + result["warning"]
        self.label.setText(detail)
        QtWidgets.QMessageBox.information(self, "更新包部署完成", detail)


def show_installer(controller):
    parent = dialog_ownership.owner(controller)
    archive, _ = QtWidgets.QFileDialog.getOpenFileName(
        parent, "选择从网盘下载的星黎更新包", str(controller.organizer.downloadsPath()),
        "星黎更新包 (*.zip)")
    if not archive:
        return
    try:
        root = core.mods_directory(str(controller.organizer.modsPath()))
        info = core.inspect_package(archive)
        states = core.preview_targets(root, info)
        for name, state in list(states.items()):
            if type(state) is bool:
                try:
                    _check_mo2(controller.organizer, root, {name: state})
                except Exception as exc:
                    states[name] = str(exc)
        info["version_labels"] = core.versions.preview(core, root, info, states)
        preview = SelectionDialog(parent, root, info, states)
        while True:
            if _exec(preview) != _dialog_code("Accepted"):
                return
            selected = preview.selected()
            apply_order = preview.apply_order.isChecked() and preview.apply_order.isEnabled()
            plan = core.select_package(info, selected, apply_order)
            changes = core.targets(root, plan)
            if changes != {name: states[name] for name in selected}:
                raise core.UpdateError("MOD 状态在选择后发生变化，请重新打开安装器")
            _check_mo2(controller.organizer, root, changes)
            profile, data_dirs = None, []
            if apply_order:
                try:
                    profile = core.profile_directory(str(controller.organizer.profilePath()), root)
                    core.check_order_targets(root, profile, plan)
                    raw = controller.organizer.managedGame().dataDirectory()
                    game_data = raw.absolutePath() if callable(getattr(raw, "absolutePath", None)) else str(raw)
                    data_dirs = [Path(str(game_data)).resolve(strict=True)]
                    overwrite = Path(str(controller.organizer.overwritePath()))
                    if overwrite.is_dir():
                        data_dirs.append(overwrite.resolve(strict=True))
                except Exception as exc:
                    QtWidgets.QMessageBox.warning(
                        parent, "作者排序不兼容",
                        str(exc) + "\n\n可取消勾选作者排序，仅安装选中的 MOD；本次尚未写入文件。")
                    preview.apply_order.setChecked(False)
                    continue
            break
        info = plan
        if profile is not None or info["schema"] == 3:
            job = local_update_launcher.launch(controller.organizer, archive, root, profile,
                                               info, changes, data_dirs)
            QtWidgets.QMessageBox.information(
                parent, "请正常退出 MO2",
                "离线安装器已就绪，请关闭小助手并正常退出 MO2。\n"
                "安装结束前不要重启 MO2；完成后会弹出结果。\n日志目录：" + str(job))
            return
        dialog = InstallDialog(controller, archive, root, info, changes)
        dialog.start()
    except Exception as exc:
        QtWidgets.QMessageBox.critical(parent, "无法安装本地更新包", str(exc))
