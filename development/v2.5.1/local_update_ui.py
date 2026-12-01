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
                self.archive, self.root, self.info["digest"], self.changes, self.progress.emit)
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
        changes = core.targets(root, info)
        _check_mo2(controller.organizer, root, changes)
        profile, data_dirs = None, []
        if info["order"]:
            profile = core.profile_directory(str(controller.organizer.profilePath()), root)
            core.check_order_targets(root, profile, info)
            raw = controller.organizer.managedGame().dataDirectory()
            game_data = raw.absolutePath() if callable(getattr(raw, "absolutePath", None)) else str(raw)
            data_dirs = [Path(str(game_data)).resolve(strict=True)]
            overwrite = Path(str(controller.organizer.overwritePath()))
            if overwrite.is_dir():
                data_dirs.append(overwrite.resolve(strict=True))
        preview = QtWidgets.QMessageBox(parent)
        preview.setWindowTitle("确认本地更新")
        preview.setText("版本：%s\n目标：%s\nMOD：%d 个，文件：%d 个，解压大小：%.2f MiB" %
                        (info["version"], root, len(changes), info["count"], info["size"] / 1024**2))
        if profile is not None:
            preview.setInformativeText(
                "更新同时部署 MOD 与四个排序文件，按作者排序设置启用状态。\n"
                "请确认游戏及其他安装器已关闭，正常退出所有 MO2 实例。\n"
                "完成后请重新打开同一实例及当前 Profile：" + str(profile))
        else:
            preview.setInformativeText("现有 MOD 仅覆盖包内文件并保留完整旧版备份；新增 MOD 不自动启用。\n"
                                      "请确认来源可信，游戏及其他安装器均已关闭。不会修改游戏根目录、存档或排序。")
        preview.setDetailedText("\n".join(("更新  " if exists else "新增  ") + name
                                           for name, exists in changes.items()))
        preview.setStandardButtons(_standard("Ok") | _standard("Cancel"))
        preview.setDefaultButton(_standard("Cancel"))
        if _exec(preview) != _standard("Ok"):
            return
        if profile is not None:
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
