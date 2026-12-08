#!/usr/bin/env python3
# coding: utf-8
"""Build v2.5.6 from published v2.5.4, verify minimal delta and legacy updater."""
import ast
import configparser
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import zipfile

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
PREFIX = 'xingli_Little_assistant/'
VERSION = '2.5.6'
BASE = ROOT / 'update/releases/xingli_Little_assistant_v2.5.4_update.zip'
BASE_SHA = '825df60c8785930697a86321aaad80205a14979a4828e0608ff307c2f8ddfab8'
RELEASE = ROOT / 'qa-build/v256-release'
OUTPUT = RELEASE / ('xingli_Little_assistant_v' + VERSION + '_update.zip')
TEST_DIR = ROOT / 'qa-build/v256-runtime'
ADDED = ('diagnostic_core.py', 'diagnostic_ui.py', 'config_editor_core.py', 'DIAGNOSTIC_CONFIG_README.md')


def once(s, old, new):
    if s.count(old) != 1:
        raise RuntimeError('Expected one anchor: ' + old[:160])
    return s.replace(old, new, 1)


def patch_controller(text, old_version='2.5.4'):
    for old,new in [(f'DEFAULT_VERSION = "{old_version}"', f'DEFAULT_VERSION = "{VERSION}"'),
                    (f'version() 返回版本 {old_version}-user', f'version() 返回版本 {VERSION}-user'),
                    ('return mobase.VersionInfo(' + ', '.join(old_version.split('.')) + ')', 'return mobase.VersionInfo(2, 5, 6)')]:
        text = once(text,old,new)
    if old_version == '2.5.4':
        anchor='        daily_grid.addWidget(improved_button, 4, 0, 1, 2)'
        row=5
    else:
        anchor='        daily_grid.addWidget(obody_button, 5, 0, 1, 2)'
        row=6
    text=once(text,anchor,anchor + '\n'
              '        diag_button = QtWidgets.QPushButton("智能诊断与解决方案")\n'
              '        diag_button.setToolTip("本地日志分析、可选 AI 和社区解决方案查找。")\n'
              '        diag_button.clicked.connect(self.show_ai_diagnostics)\n'
              f'        daily_grid.addWidget(diag_button, {row}, 0)\n'
              '        config_button = QtWidgets.QPushButton("INI / 配置编辑器")\n'
              '        config_button.setToolTip("定位当前实例配置、搜索、备份并保存无 BOM UTF-8。")\n'
              '        config_button.clicked.connect(self.show_config_editor)\n'
              f'        daily_grid.addWidget(config_button, {row}, 1)')
    text=once(text, '    def show_mod_manager(self):', '''    def show_ai_diagnostics(self):
        try:
            from . import diagnostic_ui
            diagnostic_ui.show_diagnostic(self)
        except Exception as exc:
            QtWidgets.QMessageBox.critical(self.window, "智能诊断无法打开", str(exc))

    def show_config_editor(self):
        try:
            from . import diagnostic_ui
            diagnostic_ui.show_config(self)
        except Exception as exc:
            QtWidgets.QMessageBox.critical(self.window, "配置编辑器无法打开", str(exc))

    def show_mod_manager(self):''')
    # New controls add a row; allow Qt layout to determine the final minimum.
    text=text.replace('self.window.resize(610, 545 if self.experience_mode == "advanced" else 445)',
                      'self.window.resize(610, 595 if self.experience_mode == "advanced" else 495)')
    return text


def load_zip(path):
    with zipfile.ZipFile(path) as z:
        assert z.testzip() is None
        names=[i.filename for i in z.infolist() if not i.is_dir()]
        assert len(set(names))==len(names)
        assert all(n.startswith(PREFIX) and '\\' not in n and all(x and x not in ('.','..') and ':' not in x for x in n.split('/')) for n in names)
        return {n:z.read(n) for n in names}


def compose(base, src, output, old_version='2.5.4'):
    original=load_zip(base)
    files=dict(original)
    key=PREFIX+'consolidation_controller.py'
    files[key]=patch_controller(files[key].decode('utf-8-sig'),old_version).encode('utf-8')
    files[PREFIX+'version.ini']=b'[Version]\nlocal = 2.5.6\n'
    for name in ADDED:
        assert PREFIX+name not in files
        files[PREFIX+name]=(src/name).read_bytes()
    files[PREFIX+'CHANGELOG_v2.5.6.md']=('''# 星黎小助手 v2.5.6

新增本地日志诊断、当前档案事实、可选 DeepSeek/OpenAI/自定义兼容 AI 服务、社区解决方案查找；新增 INI/配置编辑器，支持搜索、差异预览、原始字节备份和 UTF-8 无 BOM 保存。默认离线，无自动写入或 AI 自动修复，不存储 API Key。保留原网盘更新、增强设置和公告。详细范围及使用见 DIAGNOSTIC_CONFIG_README.md。
''').encode('utf-8')
    for name, data in files.items():
        if name.endswith('.py'):
            ast.parse(data.decode('utf-8-sig'),filename=name,feature_version=(3,8))
        elif name.endswith('.json'):
            json.loads(data.decode('utf-8-sig'))
    assert set(original)<=set(files)
    assert {n for n in original if files[n]!=original[n]}=={key,PREFIX+'version.ini'}
    assert set(files)-set(original)=={PREFIX+n for n in (*ADDED,'CHANGELOG_v2.5.6.md')}
    output.parent.mkdir(parents=True,exist_ok=True)
    with zipfile.ZipFile(output,'w',zipfile.ZIP_DEFLATED,compresslevel=9) as z:
        for name,data in sorted(files.items()): z.writestr(name,data)
    assert load_zip(output)==files
    print('BUILD_VERIFIED',len(files),'UNCHANGED',len(original)-2,'OF',len(original),output.stat().st_size,hashlib.sha256(output.read_bytes()).hexdigest())
    return files


def check_updater(files, output, destination):
    tree=ast.parse(files[PREFIX+'auto_updater.py'].decode('utf-8-sig'))
    wanted_constants={'RUNTIME_ARTIFACT_DIRS','RUNTIME_ARTIFACT_SUFFIXES'}
    wanted_functions={'_archive_member_is_runtime_artifact','_validate_update_archive_hygiene','_safe_extract_zip','_find_plugin_source','_read_staged_version'}
    nodes=[n for n in tree.body if (isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id in wanted_constants for t in n.targets)) or (isinstance(n,ast.FunctionDef) and n.name in wanted_functions)]
    assert len(nodes)==7
    ns={'os':os,'zipfile':zipfile,'configparser':configparser,'PRODUCT_ID':'xingli_Little_assistant'}
    exec(compile(ast.Module(body=nodes,type_ignores=[]),'<original updater>','exec'),ns)
    destination.mkdir(parents=True,exist_ok=True)
    with zipfile.ZipFile(output) as z:
        ns['_validate_update_archive_hygiene'](z)
        ns['_safe_extract_zip'](z,str(destination))
    source=ns['_find_plugin_source'](str(destination))
    assert ns['_read_staged_version'](source)==VERSION
    print('LEGACY_UPDATER_STAGING_PASS',source)


def main():
    assert hashlib.sha256(BASE.read_bytes()).hexdigest()==BASE_SHA
    files=compose(BASE,HERE,OUTPUT)
    check_updater(files,OUTPUT,TEST_DIR)
    data=OUTPUT.read_bytes(); digest=hashlib.sha256(data).hexdigest()
    manifest=json.loads((ROOT/'update/latest.json').read_text(encoding='utf-8-sig'))
    assert manifest['version']=='2.5.4'
    manifest.update({'version':VERSION,'title':'星黎 MO2 小助手 2.5.6：智能诊断与配置编辑器',
        'published_at':datetime.now(timezone.utc).isoformat(timespec='seconds'),
        'changelog':'新增离线日志与当前 Profile 规则诊断、可选 DeepSeek/OpenAI/自定义兼容 AI 接口（逐次确认发送、密钥仅会话）、社区解决方案查找；新增 INI 与配置编辑器，支持定位实际配置文件、参数搜索、差异预览、原始字节备份和 UTF-8 无 BOM 保存。默认离线，不自动修复或改写排序。保留 v2.5.4 既有功能；OBody 私有 QA 模块未纳入正式发布。',
        'package':{'filename':OUTPUT.name,'size':len(data),'sha256':digest,'mirrors':[
            {'name':'Gitee 国内主源','url':'https://gitee.com/HR-world/xingli/raw/main/update/releases/'+OUTPUT.name},
            {'name':'GitHub 备用源','url':'https://raw.githubusercontent.com/haoranzheng/xingli/main/update/releases/'+OUTPUT.name}]}})
    (RELEASE/'latest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    (RELEASE/'SHA256.txt').write_text(digest+'  '+OUTPUT.name+'\n',encoding='ascii')

if __name__=='__main__':main()
