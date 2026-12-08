# coding: utf-8
"""First-party OBody entry and opt-in, local-only import of the official archive.

No upstream OBody Auto Setup source is distributed in the public assistant.
"""
import hashlib
import importlib
import importlib.util
import io
import os
from pathlib import Path
import stat
import sys
import tempfile
import zipfile

SOURCE_VERSION = '1.2.0'
SOURCE_BYTES = 77914
SOURCE_SHA256 = 'c4871c10404748b33f9c659e2c268c111fe55900a6983a7f47493e442f4b489e'
SOURCE_URL = 'https://www.nexusmods.com/skyrimspecialedition/mods/198775?tab=files'
SOURCE_MEMBERS = frozenset('obody_auto_setup/' + name for name in (
    '__init__.py', 'bodyslide_scanner.py', 'dependencies.py', 'diagnostics.py', 'i18n.py',
    'mo2_context.py', 'models.py', 'plugin.py', 'qt_compat.py', 'resolver.py', 'runner.py',
    'settings_store.py', 'ui_dialog.py', 'verifier.py', 'vfs_meshes.py', 'README.md',
    'translations/TRANSLATING.md', 'translations/obody_auto_setup.ts'))
ARCHIVE_NAME = 'obody-auto-setup-1.2.0-original.zip'
_NAMESPACE = __package__ + '._local_obody_vendor'
_vendor = None
_work = None


class OBodyImportError(RuntimeError):
    pass


def _regular(path, directory=False):
    s = path.lstat()
    if (stat.S_ISLNK(s.st_mode) or getattr(s, 'st_file_attributes', 0) & 0x400
            or not (stat.S_ISDIR(s.st_mode) if directory else stat.S_ISREG(s.st_mode))):
        raise OBodyImportError('拒绝符号链接、重解析点或特殊文件：' + str(path))
    return s


def _exists(path):
    return os.path.lexists(str(path))


def addon_dir(organizer, create=False):
    base = Path(str(organizer.pluginDataPath()))
    if not base.is_absolute():
        raise OBodyImportError('MO2 插件数据目录无效')
    if not _exists(base):
        if not create:
            return base / 'xingli_assistant' / 'obody_local'
        base.mkdir(parents=True)
    _regular(base, True)
    base = base.resolve(strict=True)
    plugin = Path(__file__).resolve().parent
    if base == plugin or plugin in base.parents:
        raise OBodyImportError('本地扩展不能存放于助手程序目录内')
    for getter in ('modsPath', 'profilePath', 'overwritePath'):
        try:
            other = Path(str(getattr(organizer, getter)())).resolve(strict=False)
        except (AttributeError, OSError, ValueError):
            continue
        if other == base or other in base.parents:
            raise OBodyImportError('插件数据目录与游戏模组/档案目录重叠')
    for name in ('xingli_assistant', 'obody_local'):
        base = base / name
        if _exists(base):
            _regular(base, True)
        elif create:
            base.mkdir()
    return base


def read_verified_archive(path):
    path = Path(path)
    if _regular(path).st_size != SOURCE_BYTES:
        raise OBodyImportError('请选择官方 OBody NG Auto Setup 1.2.0 原始 ZIP（文件大小不匹配）')
    with path.open('rb') as f:
        raw = f.read(SOURCE_BYTES + 1)
    if len(raw) != SOURCE_BYTES or hashlib.sha256(raw).hexdigest() != SOURCE_SHA256:
        raise OBodyImportError('原始 ZIP 的 SHA256 不匹配；未接入任何代码')
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        infos = z.infolist()
        if len(infos) != len(SOURCE_MEMBERS) or {i.filename for i in infos} != SOURCE_MEMBERS:
            raise OBodyImportError('原始 ZIP 文件清单异常')
        if sum(i.file_size for i in infos) > 2 * 1024 * 1024:
            raise OBodyImportError('原始 ZIP 解压大小异常')
        for item in infos:
            mode = stat.S_IFMT(item.external_attr >> 16)
            if (item.orig_filename != item.filename or item.is_dir() or item.flag_bits & 1
                    or item.external_attr & 0x400 or mode not in (0, stat.S_IFREG)):
                raise OBodyImportError('原始 ZIP 包含不支持的成员')
        if z.testzip() is not None:
            raise OBodyImportError('原始 ZIP CRC 检查失败')
    return raw


def store_archive(organizer, source):
    raw = read_verified_archive(source)
    directory = addon_dir(organizer, create=True)
    target = directory / ARCHIVE_NAME
    if _exists(target):
        read_verified_archive(target)
        return target
    fd, temp = tempfile.mkstemp(prefix='.import-', suffix='.zip', dir=str(directory))
    try:
        with os.fdopen(fd, 'wb') as f:
            f.write(raw)
            f.flush()
            os.fsync(f.fileno())
        if _exists(target):
            raise OBodyImportError('接入目标发生变化，请重试')
        os.rename(temp, str(target))
    finally:
        if os.path.exists(temp):
            os.unlink(temp)
    return target


def stored_archive(organizer):
    target = addon_dir(organizer) / ARCHIVE_NAME
    if not _exists(target):
        return None
    read_verified_archive(target)
    return target


def supported_game(game):
    if game is None:
        return False
    return str(game.gameShortName()).strip().casefold() in (
        'skyrimse', 'skyrimvr', 'skyrimae', 'skyrim special edition', 'skyrim anniversary edition')


def standalone_present():
    plugins = Path(__file__).resolve().parent.parent
    return 'obody_auto_setup' in sys.modules or any(
        p.name.casefold() in ('obody_auto_setup', 'obody_auto_setup.py') for p in plugins.iterdir())


def load_vendor(archive):
    global _vendor, _work
    raw = read_verified_archive(archive)
    if _vendor is not None:
        return _vendor
    work = tempfile.TemporaryDirectory(prefix='xingli-verified-obody-')
    try:
        # The archive is already checked byte-for-byte and has an exact member whitelist.
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            z.extractall(work.name)
        folder = Path(work.name) / 'obody_auto_setup'
        spec = importlib.util.spec_from_file_location(_NAMESPACE, folder / '__init__.py',
                                                      submodule_search_locations=[str(folder)])
        if spec is None or spec.loader is None:
            raise OBodyImportError('无法创建 OBody 模块加载器')
        module = importlib.util.module_from_spec(spec)
        sys.modules[_NAMESPACE] = module
        spec.loader.exec_module(module)
        # Never call createPlugin(): this is a child tool, not a second MO2 tool registration.
        dialog_module = importlib.import_module(_NAMESPACE + '.ui_dialog')
        _vendor = (module, dialog_module.OBodyAutoSetupDialog)
        _work = work
        return _vendor
    except BaseException:
        for name in list(sys.modules):
            if name == _NAMESPACE or name.startswith(_NAMESPACE + '.'):
                sys.modules.pop(name, None)
        work.cleanup()
        raise


def _exec(dialog):
    return dialog.exec() if hasattr(dialog, 'exec') else dialog.exec_()


def _run_original(controller, archive, parent):
    try:
        from PyQt6 import QtWidgets
    except ImportError:
        from PyQt5 import QtWidgets
    buttons = getattr(QtWidgets.QMessageBox, 'StandardButton', QtWidgets.QMessageBox)
    if QtWidgets.QMessageBox.question(parent, '打开 OBody 原版工具',
            '将打开本地接入的原版 OBody Auto Setup。原版功能由其作者提供；构建操作可能修改 BodySlide 配置、输出模组及其排序。请先备份当前 Profile、配置和输出，并确认游戏及其他构建工具已关闭。是否继续？',
            buttons.Yes | buttons.No, buttons.No) != buttons.Yes:
        return
    _, dialog_class = load_vendor(archive)
    i18n = importlib.import_module(_NAMESPACE + '.i18n')
    i18n.install_translator(controller.organizer)
    dlg = dialog_class(controller.organizer, parent)
    controller._xingli_obody_dialog = dlg
    dlg.setModal(True)
    try:
        _exec(dlg)
    finally:
        controller._xingli_obody_dialog = None
        dlg.deleteLater()


def show_setup(controller):
    """A local licensed copy is launched in-process; the public package contains only this adapter."""
    try:
        from PyQt6 import QtCore, QtWidgets
    except ImportError:
        from PyQt5 import QtCore, QtWidgets
    from .dialog_ownership import owner
    parent = owner(controller)
    try:
        if not supported_game(controller.organizer.managedGame()):
            QtWidgets.QMessageBox.warning(parent, 'OBody 自动配置', '仅支持 Skyrim SE / AE / VR。')
            return
        busy = getattr(controller, '_is_mo2_managed_app_running', lambda: False)
        if busy():
            QtWidgets.QMessageBox.warning(parent, 'OBody 自动配置', '请先关闭通过 MO2 启动的游戏或工具。')
            return
        # Private, locally supplied complete Chinese edition is not included in public builds.
        local = Path(__file__).with_name('obody_local_bridge.py')
        if local.is_file():
            from . import obody_local_bridge
            return obody_local_bridge.show_setup(controller)
        if standalone_present():
            QtWidgets.QMessageBox.information(parent, 'OBody 自动配置',
                '检测到独立版 OBody Auto Setup。请先退出 MO2，将独立版移至 plugins 之外，避免重复加载。\n原 Profile 配置不会被删除。')
            return
        archive = stored_archive(controller.organizer)
        if archive is not None:
            _run_original(controller, archive, parent)
            return
        dlg = QtWidgets.QDialog(parent)
        dlg.setWindowTitle('OBody 自动配置')
        dlg.setModal(True)
        dlg.resize(540, 330)
        dlg.setObjectName('OBodyConnect')
        dlg.setStyleSheet('QDialog#OBodyConnect { background:#f5f6f8; } QFrame#OBodyCard { background:white; border:1px solid #dfe4eb; border-radius:9px; } QPushButton { min-height:30px; padding:5px 12px; } QPushButton#OBodyImport { background:#3f78d7; color:white; border-radius:6px; border:1px solid #3f78d7; }')
        layout = QtWidgets.QVBoxLayout(dlg)
        layout.setContentsMargins(16, 16, 16, 16)
        title = QtWidgets.QLabel('OBody 自动配置 · 首次接入')
        title.setStyleSheet('font-size:18px; font-weight:600; color:#182230;')
        layout.addWidget(title)
        frame = QtWidgets.QFrame()
        frame.setObjectName('OBodyCard')
        content = QtWidgets.QVBoxLayout(frame)
        content.setContentsMargins(14, 14, 14, 14)
        text = QtWidgets.QLabel('从原作者页面手动下载 OBody NG Auto Setup 1.2.0，然后选择原始 ZIP。\n\n接入后可直接从小助手打开完整的依赖检查、优先级规则、冲突处理、BodySlide 批量构建与验证。\n\n原始文件仅保存在当前 MO2 的插件数据目录，不随星黎更新包分发或注册独立工具。实际构建请先备份输出、配置和排序，关闭游戏及其他 BodySlide 进程。')
        text.setWordWrap(True)
        content.addWidget(text)
        content.addStretch(1)
        layout.addWidget(frame, 1)
        row = QtWidgets.QHBoxLayout()
        official = QtWidgets.QPushButton('打开原作者下载页')
        def browse_page():
            try:
                from PyQt6.QtGui import QDesktopServices
            except ImportError:
                from PyQt5.QtGui import QDesktopServices
            QDesktopServices.openUrl(QtCore.QUrl(SOURCE_URL))
        official.clicked.connect(browse_page)
        row.addWidget(official)
        install = QtWidgets.QPushButton('选择官方 ZIP 并接入')
        install.setObjectName('OBodyImport')
        row.addWidget(install)
        layout.addLayout(row)
        result = {'archive': None}
        def choose():
            path, _ = QtWidgets.QFileDialog.getOpenFileName(dlg, '选择原作者 OBody 1.2.0 ZIP', '', 'ZIP (*.zip)')
            if not path:
                return
            try:
                result['archive'] = store_archive(controller.organizer, path)
                dlg.accept()
            except Exception as exc:
                QtWidgets.QMessageBox.warning(dlg, '接入失败', str(exc))
        install.clicked.connect(choose)
        _exec(dlg)
        if result['archive'] is not None:
            _run_original(controller, result['archive'], parent)
    except Exception as exc:
        from . import stability
        stability.get_logger('obody_bridge').exception('Unable to open local OBody')
        QtWidgets.QMessageBox.critical(parent, 'OBody 自动配置', str(exc))
