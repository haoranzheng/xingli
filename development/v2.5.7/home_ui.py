# coding: utf-8
"""Compact first-party dashboard. No game or profile writes during construction."""
try:
    from PyQt6 import QtCore, QtGui, QtWidgets
except ImportError:
    from PyQt5 import QtCore, QtGui, QtWidgets


def _enum(owner, group, key):
    return getattr(getattr(owner, group, owner), key)


STYLE = '''
QDialog#XingliHome { background: #f5f6f8; }
QWidget#HomeScrollBody { background: #f5f6f8; }
QFrame#HomeCard { background: #fff; border: 1px solid #dfe4eb; border-radius: 10px; }
QLabel#HomeHeading { color: #182230; font-weight: 700; font-size: 22px; }
QLabel#HomeCardTitle { color: #253247; font-weight: 600; font-size: 14px; }
QLabel#HomeCaption { color: #657184; font-size: 11px; }
QLabel#HomeStatus { color: #344054; }
QPushButton[homeAction="true"] { background: #f8fafc; color: #273549; text-align: left;
 border: 1px solid #e3e8ef; border-radius: 6px; padding: 5px 10px; min-height: 23px; }
QPushButton[homeAction="true"]:hover { background: #eaf1fc; border-color: #b1c8ec; }
QPushButton[homeAction="true"]:pressed { background: #dde9fc; }
QPushButton#HomePrimary { color: white; background: #3f78d7; border-color: #3f78d7; font-weight: 600; }
QPushButton#HomePrimary:hover { background: #3269c5; }
QPushButton#HomePrimary:pressed { background: #2859ac; }
QPushButton[homeAction="true"]:disabled { color: #8993a1; background: #f1f3f5; }
QPushButton#HomeStatusAction { background: white; border: 1px solid #d4dce6; border-radius: 5px;
 padding: 4px 9px; min-height: 22px; color: #344054; }
QPushButton#HomeStatusAction:hover { background: #eef4ff; }
QLineEdit#HomeGamePath { background: #f8fafc; border: 1px solid #e1e6ed; border-radius: 5px;
 padding: 4px 8px; color: #344054; min-height: 23px; }
QComboBox#HomeMode { background: #fff; border: 1px solid #d4dce6; border-radius: 5px;
 padding: 4px 8px; min-height: 24px; }
QScrollArea#HomeScroll { border: none; background: transparent; }
'''


def label(text, name):
    w = QtWidgets.QLabel(text)
    w.setObjectName(name)
    return w


def button(title, action, tooltip='', primary=False, name=''):
    w = QtWidgets.QPushButton(title)
    w.setProperty('homeAction', True)
    if primary:
        w.setObjectName('HomePrimary')
    if name:
        w.setProperty('actionKey', name)
    w.setToolTip(tooltip or title)
    w.clicked.connect(action)
    w.setSizePolicy(_enum(QtWidgets.QSizePolicy, 'Policy', 'Expanding'),
                    _enum(QtWidgets.QSizePolicy, 'Policy', 'Fixed'))
    return w


def card(title):
    frame = QtWidgets.QFrame()
    frame.setObjectName('HomeCard')
    layout = QtWidgets.QVBoxLayout(frame)
    layout.setContentsMargins(12, 10, 12, 10)
    layout.setSpacing(6)
    layout.addWidget(label(title, 'HomeCardTitle'))
    return frame, layout


def build_home(c, local_update, enhancements, obody):
    try:
        parent = c._parentWidget()
        if not isinstance(parent, QtWidgets.QWidget):
            parent = None
    except Exception:
        parent = None
    c.window = win = QtWidgets.QDialog(parent)
    c.version_label = None
    c._advanced_mode_widgets = []
    win.setObjectName('XingliHome')
    win.setWindowTitle('星黎 MO2 小助手')
    win.setWindowFlags(win.windowFlags() | _enum(QtCore.Qt, 'WindowType', 'WindowMinMaxButtonsHint') |
                       _enum(QtCore.Qt, 'WindowType', 'WindowCloseButtonHint'))
    font = QtGui.QFont('Microsoft YaHei UI', 10)
    win.setFont(font)
    win.setStyleSheet(STYLE)
    outer = QtWidgets.QVBoxLayout(win)
    outer.setContentsMargins(16, 14, 16, 12)
    outer.setSpacing(9)
    header = QtWidgets.QHBoxLayout()
    heading = QtWidgets.QVBoxLayout()
    heading.setSpacing(2)
    heading.addWidget(label('星黎 MO2 小助手', 'HomeHeading'))
    heading.addWidget(label('整合包管理与游戏维护', 'HomeCaption'))
    header.addLayout(heading)
    header.addStretch(1)
    header.addWidget(label('使用模式', 'HomeCaption'))
    c.mode_combo = QtWidgets.QComboBox()
    c.mode_combo.setObjectName('HomeMode')
    c.mode_combo.addItem('新手玩家', 'novice')
    c.mode_combo.addItem('高级玩家', 'advanced')
    c.mode_combo.setCurrentIndex(1 if c.experience_mode == 'advanced' else 0)
    c.mode_combo.setToolTip('高级模式显示额外的整合包维护工具。')
    c.mode_combo.currentIndexChanged.connect(c._on_experience_mode_changed)
    header.addWidget(c.mode_combo)
    outer.addLayout(header)

    status, sl = card('实例概览')
    pathrow = QtWidgets.QHBoxLayout()
    pathrow.addWidget(label('游戏路径', 'HomeCaption'))
    c.game_path_label = QtWidgets.QLineEdit()
    c.game_path_label.setObjectName('HomeGamePath')
    c.game_path_label.setReadOnly(True)
    path = str(c.game_path or '')
    c.game_path_label.setText(path or '未找到有效游戏路径')
    c.game_path_label.setToolTip(path or '请重新扫描或手动设置游戏路径。')
    c.game_path_label.setCursorPosition(0)
    pathrow.addWidget(c.game_path_label, 1)
    pathbtn = QtWidgets.QPushButton('路径设置')
    pathbtn.setObjectName('HomeStatusAction')
    pathbtn.clicked.connect(c._manually_set_game_path_and_refresh_ui)
    pathrow.addWidget(pathbtn)
    sl.addLayout(pathrow)
    states = QtWidgets.QGridLayout()
    states.setColumnStretch(1, 1)
    states.setColumnStretch(4, 1)
    states.setHorizontalSpacing(8)
    for col, title, key, btnkey, action, initial in (
        (0, '助手版本', 'update_status_label', 'assistant_update_button', c.show_auto_updater, '检查助手'),
        (3, '整合包', 'modpack_update_status_label', 'modpack_update_button', c.show_modpack_update, '检查整合包'),
    ):
        states.addWidget(label(title, 'HomeCaption'), 0, col, 1, 2)
        status_label = label('', 'HomeStatus')
        status_label.setWordWrap(True)
        status_label.setMinimumWidth(0)
        setattr(c, key, status_label)
        states.addWidget(status_label, 1, col, 1, 2)
        action_btn = QtWidgets.QPushButton(initial)
        action_btn.setObjectName('HomeStatusAction')
        action_btn.clicked.connect(action)
        setattr(c, btnkey, action_btn)
        states.addWidget(action_btn, 0, col+2, 2, 1)
    sl.addLayout(states)
    outer.addWidget(status)

    scroll = QtWidgets.QScrollArea()
    scroll.setObjectName('HomeScroll')
    scroll.setWidgetResizable(True)
    scroll.setHorizontalScrollBarPolicy(_enum(QtCore.Qt, 'ScrollBarPolicy', 'ScrollBarAlwaysOff'))
    body = QtWidgets.QWidget()
    body.setObjectName('HomeScrollBody')
    grid = QtWidgets.QGridLayout(body)
    grid.setContentsMargins(0, 0, 1, 0)
    grid.setSpacing(9)
    grid.setColumnStretch(0, 1)
    grid.setColumnStretch(1, 1)
    groups = (
        ('快速开始', (('user_assistant', '用户助手', c.show_user_assistant, '启动游戏、环境自检及常见问题修复。', True),
                    ('tutorial', '新手指南', c.open_tutorial, '查看整合包使用教程。', False))),
        ('更新与档案', (('check_updates', '检查全部更新', c.check_all_updates, '刷新助手和整合包更新状态。', False),
                     ('local_update', '本地更新包安装', local_update, '校验并选择性安装网盘 ZIP 更新包。', False),
                     ('announcements', '更新公告', c.show_announcements, '查看作者发布的公告和下载入口。', False),
                     ('profiles', '档案下载', c.show_profile_downloads, '下载作者 Profile，不覆盖现有档案。', False))),
        ('模组与身形', (('enhancements', 'MO2 增强设置', enhancements, '分隔符、模组组、冲突与排序快照。', False),
                     ('obody', 'OBody 自动配置', obody, '依赖检查、BodySlide 冲突处理和构建工具。', False))),
        ('诊断与配置', (('health', '整合包检查', c.show_modpack_health, '检测整合包状态及基准偏差。', False),
                     ('diagnostic', '智能诊断与解决方案', c.show_ai_diagnostics, '本地日志分析和可选 AI 诊断。', False),
                     ('config', 'INI / 配置编辑器', c.show_config_editor, '搜索、备份及 UTF-8 无 BOM 保存。', False))),
    )
    # Independent column stacks prevent blank rows in shorter cards.
    cols = [QtWidgets.QVBoxLayout(), QtWidgets.QVBoxLayout()]
    for column in cols:
        column.setSpacing(9)
    for i, (title, actions) in enumerate(groups):
        frame, layout = card(title)
        for key, text, callback, hint, primary in actions:
            btn = button(text, callback, hint, primary, key)
            if key == 'check_updates':
                c.update_button = btn
            layout.addWidget(btn)
        cols[0 if i < 2 else 1].addWidget(frame)
    for i, column in enumerate(cols):
        column.addStretch(1)
        grid.addLayout(column, 0, i)
    c.advanced_card, advanced = card('高级维护工具')
    c.advanced_section_title = advanced.itemAt(0).widget()
    advanced_grid = QtWidgets.QGridLayout()
    advanced_grid.setSpacing(6)
    c.mod_manager_button = button('模组管理', c.show_mod_manager, name='mod_manager')
    c.lod_pipeline_button = button('LOD 自动化', c.show_lod_pipeline, name='lod_pipeline')
    c.compressor_button = button('模组压缩', c.show_mod_compressor, name='compressor')
    c.more_tools_button = button('更多维护工具', lambda: None, name='more')
    more = QtWidgets.QMenu(c.more_tools_button)
    for text, action in (('ENB 管理', c.manage_enb), ('生成 DSD 配置', c.show_dsd_config_dialog),
                         ('崩溃日志查看器', c.show_crash_log_viewer), ('PBR / PGPatcher', c.launch_pgpatcher),
                         ('虚拟内存信息', c._get_page_file_info), ('打开系统设置', c._open_system_settings)):
        more.addAction(text).triggered.connect(action)
    c.more_tools_button.setMenu(more)
    for i, btn in enumerate((c.mod_manager_button, c.lod_pipeline_button, c.compressor_button, c.more_tools_button)):
        advanced_grid.addWidget(btn, i//2, i%2)
    advanced.addLayout(advanced_grid)
    grid.addWidget(c.advanced_card, 1, 0, 1, 2)
    grid.setRowStretch(2, 1)
    c._advanced_mode_widgets = [c.advanced_card]
    scroll.setWidget(body)
    outer.addWidget(scroll, 1)
    footer = QtWidgets.QHBoxLayout()
    footer.addWidget(label('游戏启动及教程也可使用桌面快捷入口。', 'HomeCaption'))
    footer.addStretch(1)
    c.version_label = label('v' + str(c.local_version), 'HomeCaption')
    footer.addWidget(c.version_label)
    outer.addLayout(footer)
    c._set_update_home_status(getattr(c, '_xingli_update_status', {}))
    c._set_modpack_update_home_status(getattr(c, '_xingli_modpack_update_status', {}))
    c._apply_experience_mode_ui()
    win.setMinimumSize(540, 460)
    win.resize(700, 610)
    return win
