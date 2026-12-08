#!/usr/bin/env python3
# coding: utf-8
"""v2.5.7 reproducible release from exact v2.5.6 stable; local OBody edition separate."""
import ast
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import os
import configparser
import zipfile

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
PREFIX = 'xingli_Little_assistant/'
VERSION = '2.5.7'
BASE = ROOT / 'update/releases/xingli_Little_assistant_v2.5.6_update.zip'
BASE_SHA = '9ef08562da535e43c4d194a473db683c064769093ea8cd56abd113b0d506764f'
PRIVATE_SHA = '84a2151cbd26b4cc0a20a86daa06bbc30b296b097652582577b2653e7f755e79'
ADDED = ('home_ui.py', 'obody_bridge.py', 'HOME_OBODY_README.md', 'CHANGELOG_v2.5.7.md')


def once(s, old, new):
    if s.count(old) != 1:
        raise RuntimeError('Unexpected anchor: ' + old[:120])
    return s.replace(old, new, 1)


def patch_controller(source):
    for old, new in (('DEFAULT_VERSION = "2.5.6"', 'DEFAULT_VERSION = "2.5.7"'),
                     ('version() 返回版本 2.5.6-user', 'version() 返回版本 2.5.7-user'),
                     ('return mobase.VersionInfo(2, 5, 6)', 'return mobase.VersionInfo(2, 5, 7)')):
        source = once(source, old, new)
    source = once(source, 'from . import improved_bridge\n',
                  'from . import improved_bridge\nfrom . import home_ui\n')
    start = source.index('    def display(self) -> None:\n')
    end = source.index('    def show_ai_diagnostics(self):', start)
    old = source[start:end]
    assert 'daily_grid.addWidget' in old and 'self.window.exec()' in old
    source = source[:start] + '''    def display(self) -> None:
        from . import obody_bridge
        home_ui.build_home(self,
            lambda: local_update_ui.show_installer(self),
            lambda: improved_bridge.show_settings(self),
            lambda: obody_bridge.show_setup(self))
        if hasattr(self.window, "exec"):
            self.window.exec()
        else:
            self.window.exec_()


''' + source[end:]
    # Preserve a manually resized window when toggling modes; scrolling handles extra rows.
    source = once(source, '''        try:
            if getattr(self, "window", None):
                self.window.resize(610, 595 if self.experience_mode == "advanced" else 495)
        except Exception:
            pass
''', '')
    source = once(source, 'self.compressor_button.setText("🗜 模组压缩")', 'self.compressor_button.setText("模组压缩")')
    return source


def load_zip(path):
    with zipfile.ZipFile(path) as z:
        assert z.testzip() is None
        names = [i.filename for i in z.infolist() if not i.is_dir()]
        assert len(names) == len(set(names))
        assert all(n.startswith(PREFIX) and '\\' not in n and all(x and x not in ('.','..') and ':' not in x for x in n.split('/')) for n in names)
        return {n: z.read(n) for n in names}


def compose(base, src, output, private=None):
    original = load_zip(base)
    files = dict(original)
    key = PREFIX + 'consolidation_controller.py'
    files[key] = patch_controller(original[key].decode('utf-8-sig').replace('\r\n','\n')).encode('utf-8')
    files[PREFIX+'version.ini'] = b'[Version]\nlocal = 2.5.7\n'
    for name in ADDED:
        assert PREFIX+name not in original
        files[PREFIX+name] = (src/name).read_bytes()
    if private is not None:
        assert hashlib.sha256(Path(private).read_bytes()).hexdigest() == PRIVATE_SHA
        p = load_zip(private)
        for name, data in p.items():
            if name.startswith(PREFIX+'obody_auto_setup/'):
                files[name] = data
        files[PREFIX+'obody_local_bridge.py'] = p[PREFIX+'obody_bridge.py']
    else:
        assert not any(n.startswith(PREFIX+'obody_auto_setup/') or n.endswith('obody_local_bridge.py') for n in files)
    for name, data in files.items():
        if name.endswith('.py'):
            ast.parse(data.decode('utf-8-sig'), filename=name, feature_version=(3,8))
        elif name.endswith('.json'):
            json.loads(data.decode('utf-8-sig'))
    assert set(original) <= set(files)
    assert {n for n in original if files[n] != original[n]} == {key, PREFIX+'version.ini'}
    assert {PREFIX+n for n in ADDED} <= set(files)-set(original)
    output.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(output, 'w', zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for name, data in sorted(files.items()):
            info = zipfile.ZipInfo(name, (2026,12,8,0,0,0))
            info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, data, compresslevel=9)
    assert load_zip(output) == files
    print('BUILD_VERIFIED', len(files), 'UNCHANGED', len(original)-2, 'OF', len(original),
          output.stat().st_size, hashlib.sha256(output.read_bytes()).hexdigest())
    return files


def check_updater(files, output, destination):
    tree = ast.parse(files[PREFIX+'auto_updater.py'].decode('utf-8-sig'))
    wanted_constants = {'RUNTIME_ARTIFACT_DIRS','RUNTIME_ARTIFACT_SUFFIXES'}
    wanted_functions = {'_archive_member_is_runtime_artifact','_validate_update_archive_hygiene','_safe_extract_zip','_find_plugin_source','_read_staged_version'}
    nodes = [n for n in tree.body if (isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id in wanted_constants for t in n.targets)) or (isinstance(n,ast.FunctionDef) and n.name in wanted_functions)]
    assert len(nodes)==7
    ns={'os':os,'zipfile':zipfile,'configparser':configparser,'PRODUCT_ID':'xingli_Little_assistant'}
    exec(compile(ast.Module(body=nodes,type_ignores=[]),'<actual legacy updater>','exec'),ns)
    destination.mkdir(parents=True,exist_ok=True)
    with zipfile.ZipFile(output) as z:
        ns['_validate_update_archive_hygiene'](z)
        ns['_safe_extract_zip'](z,str(destination))
    source=ns['_find_plugin_source'](str(destination))
    assert ns['_read_staged_version'](source)==VERSION
    print('LEGACY_UPDATER_STAGING_PASS',source)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--base',type=Path,default=BASE)
    parser.add_argument('--out',type=Path,default=ROOT/'qa-build/v257-release/xingli_Little_assistant_v2.5.7_update.zip')
    parser.add_argument('--runtime',type=Path,default=ROOT/'qa-build/v257-runtime')
    parser.add_argument('--private-local',type=Path)
    parser.add_argument('--local-only',action='store_true')
    args=parser.parse_args()
    if args.private_local and not args.local_only:
        parser.error('private OBody files cannot be used for stable release')
    assert hashlib.sha256(args.base.read_bytes()).hexdigest()==BASE_SHA
    files=compose(args.base,HERE,args.out,args.private_local)
    check_updater(files,args.out,args.runtime)
    if args.local_only:
        return
    assert not args.private_local
    data=args.out.read_bytes();digest=hashlib.sha256(data).hexdigest()
    manifest=json.loads((ROOT/'update/latest.json').read_text(encoding='utf-8-sig'))
    assert manifest['version']=='2.5.6' and manifest['package']['sha256']==BASE_SHA
    manifest.update({'version':VERSION,'title':'星黎 MO2 小助手 2.5.7：主界面与 OBody 本地接入',
        'published_at':datetime.now(timezone.utc).isoformat(timespec='seconds'),
        'changelog':'主界面按快速开始、更新与档案、模组与身形、诊断与配置分类；状态区精简，支持滚动及新手/高级模式，保留全部旧功能。新增 OBody 自动配置入口：首次选择用户自行下载的 OBody NG Auto Setup 1.2.0 原始 ZIP，校验后在当前实例本地接入并直接打开原版完整工具；不分发第三方源码，不增加独立工具菜单，不自动构建。中文增强版仍为本地专用。',
        'package':{'filename':args.out.name,'size':len(data),'sha256':digest,'mirrors':[
            {'name':'Gitee 国内主源','url':'https://gitee.com/HR-world/xingli/raw/main/update/releases/'+args.out.name},
            {'name':'GitHub 备用源','url':'https://raw.githubusercontent.com/haoranzheng/xingli/main/update/releases/'+args.out.name}]}})
    (args.out.parent/'latest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    (args.out.parent/'SHA256.txt').write_text(digest+'  '+args.out.name+'\n',encoding='ascii')

if __name__=='__main__':main()
