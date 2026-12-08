# coding: utf-8
"""MO2-owned Qt5/Qt6 diagnostics and config editor dialogs."""
import os
from pathlib import Path
import webbrowser
import json
import stat
import time
try:
    from PyQt6 import QtCore, QtGui, QtWidgets as W
except ImportError:
    from PyQt5 import QtCore, QtGui, QtWidgets as W
from . import diagnostic_core as diag, config_editor_core as config, dialog_ownership


def _enum(obj, group, name):
    return getattr(getattr(obj, group, obj), name)


def _exec(d):
    return d.exec() if hasattr(d, 'exec') else d.exec_()


def _plain(text='', readonly=False):
    w = W.QPlainTextEdit()
    w.setPlainText(text)
    w.setReadOnly(readonly)
    return w


def _button(layout, name, fn, primary=False):
    w = W.QPushButton(name)
    if primary:
        w.setObjectName('PrimaryAction')
    w.clicked.connect(fn)
    layout.addWidget(w)
    return w


def _label(text):
    w = W.QLabel(text)
    w.setTextFormat(_enum(QtCore.Qt, 'TextFormat', 'PlainText'))
    w.setWordWrap(True)
    return w


def _confirm(parent, title, description, detail):
    d = W.QDialog(parent)
    d.setWindowTitle(title)
    d.resize(790, 540)
    layout = W.QVBoxLayout(d)
    layout.addWidget(_label(description))
    layout.addWidget(_plain(detail, True), 1)
    row = W.QHBoxLayout()
    row.addStretch()
    _button(row, '取消', d.reject)
    _button(row, '确认', d.accept, True)
    layout.addLayout(row)
    return _exec(d) == _enum(W.QDialog, 'DialogCode', 'Accepted')


def _path(value):
    if callable(getattr(value, 'absolutePath', None)):
        value = value.absolutePath()
    if not value:
        return None
    p = Path(str(value))
    return p if p.is_absolute() and p.is_dir() else None


def scope_for(organizer):
    """Snapshot paths on GUI thread using APIs already used by Xingli."""
    result = {}
    try:
        game = organizer.managedGame()
    except Exception:
        game = None
    for name, obj, method in [('profile', organizer, 'profilePath'), ('mods', organizer, 'modsPath'),
                              ('overwrite', organizer, 'overwritePath'), ('game', game, 'gameDirectory'),
                              ('documents', game, 'documentsDirectory'), ('data', game, 'dataDirectory')]:
        try:
            value = _path(getattr(obj, method)())
            if value is not None:
                result[name] = value
        except Exception:
            continue
    if 'data' not in result and 'game' in result and (result['game'] / 'Data').is_dir():
        result['data'] = result['game'] / 'Data'
    return result


def discover_configs(organizer, scope):
    results = []
    seen = set()
    def add(path, label):
        try:
            path = config.approved(path, scope)
            key = str(path).casefold()
            if key not in seen:
                results.append((label + ' · ' + path.name, path))
                seen.add(key)
        except (OSError, ValueError, diag.DiagnosticError):
            pass
    for area, label, names in [('profile','当前 Profile',('Skyrim.ini','SkyrimPrefs.ini','SkyrimCustom.ini')),
                               ('documents','游戏文档',('Skyrim.ini','SkyrimPrefs.ini','SkyrimCustom.ini')),
                               ('game','ENB',('enblocal.ini','enbseries.ini'))]:
        if area in scope:
            for name in names:
                add(scope[area]/name, label)
    # Resolve virtual paths to their actual physical source; never invent a target.
    for sub, pattern in [('SKSE','SKSE.ini')] + [('SKSE/Plugins', '*' + ext) for ext in sorted(config.EXTENSIONS)]:
        names = set()
        if pattern == 'SKSE.ini':
            names.add(pattern)
        try:
            for raw in list(organizer.findFiles(sub, pattern) or [])[:2000]:
                names.add(Path(str(raw).replace('\\', '/')).name)
        except Exception:
            pass
        for name in sorted(names, key=str.casefold):
            if not name or '/' in name or '\\' in name:
                continue
            try:
                raw = organizer.resolvePath(sub + '/' + name)
                if raw:
                    add(Path(str(raw)), 'VFS 胜出文件')
            except Exception:
                pass
        for area in ('overwrite', 'data'):
            if area in scope:
                try:
                    for path in (scope[area] / sub).glob(pattern):
                        add(path, 'Overwrite' if area=='overwrite' else '游戏 Data')
                except OSError:
                    pass
    return results


def discover_logs(scope):
    dirs = []
    if 'documents' in scope:
        dirs.extend([scope['documents']/'SKSE', scope['documents']/'Logs'/'Script', scope['documents']])
    if 'overwrite' in scope:
        dirs.extend([scope['overwrite']/'NetScriptFramework'/'Crash', scope['overwrite']/'SKSE', scope['overwrite']/'CrashLogger'])
    found = {}
    for folder in dirs:
        try:
            for path in folder.iterdir():
                if path.suffix.casefold() not in ('.log','.txt'):
                    continue
                if folder.name == 'Script' or any(x in path.name.casefold() for x in ('crash','skse','papyrus','communityshaders')):
                    try:
                        diag.regular(path)
                        found[str(path)] = path.stat().st_mtime
                    except (OSError, diag.DiagnosticError):
                        pass
        except OSError:
            pass
    return [Path(p) for p in sorted(found, key=found.get, reverse=True)[:80]]


STYLE = '''QDialog {background:#f5f6f8;color:#202124;} QFrame#Card {background:white;border:1px solid #dfe3e8;border-radius:9px;}
QPushButton {padding:6px 12px;min-height:26px;border:1px solid #cfd5dc;border-radius:6px;background:white;color:#202124;}
QPushButton:hover {background:#eef3fa;} QPushButton#PrimaryAction {background:#3f78d7;color:white;border-color:#3f78d7;font-weight:bold;}
QPushButton:disabled {color:#969ca4;background:#edf0f4;} QLineEdit,QComboBox,QPlainTextEdit,QListWidget {background:white;color:#202124;border:1px solid #d8dde4;border-radius:5px;padding:4px;}
QLabel#Title {font-size:20px;font-weight:bold;color:#202124;} QTabWidget::pane {border:1px solid #dfe3e8;background:#ffffff;}'''


class NetworkWorker(QtCore.QThread):
    success = QtCore.pyqtSignal(object)
    failure = QtCore.pyqtSignal(str)
    def __init__(self, fn, parent):
        super().__init__(parent)
        self.fn = fn
    def run(self):
        try:
            self.success.emit(self.fn())
        except diag.DiagnosticError as exc:
            self.failure.emit(str(exc))
        except Exception:
            self.failure.emit('请求失败；未更改本地诊断结果。')
        finally:
            self.fn = None


class DiagnosticDialog(W.QDialog):
    def __init__(self, controller):
        super().__init__(dialog_ownership.owner(controller))
        self.organizer = controller.organizer
        self.scope = scope_for(self.organizer)
        self.worker = None
        self.image_path = None
        self.source_note = ''
        self.setWindowTitle('星黎 · 智能诊断与解决方案')
        self.resize(990, 740)
        self.setStyleSheet(STYLE)
        root = W.QVBoxLayout(self)
        title = _label('智能诊断与解决方案'); title.setObjectName('Title'); root.addWidget(title)
        root.addWidget(_label('离线分析默认启用。AI 只读、按次确认发送，不自动执行修复。'))
        tabs = W.QTabWidget(); root.addWidget(tabs, 1)
        page = W.QWidget(); tabs.addTab(page, '日志诊断'); layout = W.QVBoxLayout(page)
        self.symptom = W.QLineEdit(); self.symptom.setMaxLength(2000); self.symptom.setPlaceholderText('描述故障：例如室内闪退、贴图丢失、着色器编译失败'); layout.addWidget(self.symptom)
        row = W.QHBoxLayout(); self.logs = W.QComboBox(); row.addWidget(self.logs, 1)
        _button(row,'载入所选日志',self.pick_discovered); _button(row,'浏览日志…',self.browse_log); _button(row,'刷新列表',self.refresh_logs); layout.addLayout(row)
        split = W.QSplitter(_enum(QtCore.Qt,'Orientation','Horizontal'))
        self.log = _plain(); self.log.setPlaceholderText('选择日志或粘贴 Crash Logger / SKSE / Papyrus 日志'); split.addWidget(self.log)
        self.report = _plain('',True); split.addWidget(self.report); layout.addWidget(split,1)
        row = W.QHBoxLayout(); _button(row,'本地诊断',self.local,True); _button(row,'复制报告',lambda: W.QApplication.clipboard().setText(self.report.toPlainText())); _button(row,'导出报告…',self.export); layout.addLayout(row)
        api = W.QGroupBox('可选 AI 增强'); form = W.QFormLayout(api)
        self.provider = W.QComboBox(); self.provider.addItems(['自定义兼容服务','DeepSeek','OpenAI']); form.addRow('服务商',self.provider)
        self.endpoint = W.QLineEdit(); self.endpoint.setPlaceholderText('完整 HTTPS /chat/completions 地址'); form.addRow('API 地址',self.endpoint)
        self.model = W.QLineEdit(); self.model.setPlaceholderText('服务商提供的实际模型 ID'); form.addRow('模型',self.model)
        self.key = W.QLineEdit(); self.key.setEchoMode(_enum(W.QLineEdit,'EchoMode','Password')); form.addRow('API Key（仅会话）',self.key)
        self.provider.currentTextChanged.connect(lambda name:self.endpoint.setText(diag.PROVIDERS.get(name,'')))
        self.endpoint.textChanged.connect(self.key.clear)
        img = W.QHBoxLayout(); self.image_label = _label('未附加截图'); img.addWidget(self.image_label,1); _button(img,'选择截图…',self.choose_image); _button(img,'移除',self.remove_image); form.addRow('可选视觉输入',img)
        actions = W.QHBoxLayout(); self.test_button = _button(actions,'测试 API',self.test_api); self.ai_button = _button(actions,'预览并发送 AI 诊断',self.ai,True); form.addRow(actions)
        layout.addWidget(api)
        search = W.QWidget(); tabs.addTab(search,'解决方案查找'); sl = W.QVBoxLayout(search)
        sl.addWidget(_label('输入症状、插件名或 FormID。仅发送该搜索词，不发送日志、档案或 API Key。社区结果不是已验证修复。'))
        self.query = W.QLineEdit(); self.query.setMaxLength(240); self.query.setPlaceholderText('例如：室内闪退 EXCEPTION_ACCESS_VIOLATION'); sl.addWidget(self.query)
        row = W.QHBoxLayout(); self.search_button = _button(row,'查找社区方案',self.search,True); _button(row,'在浏览器搜索',self.browser_search); _button(row,'转入本地 / AI 排查',lambda: self.query_diagnostic(tabs)); sl.addLayout(row)
        self.results = W.QListWidget(); sl.addWidget(self.results,1); self.details = _plain('',True); sl.addWidget(self.details,1)
        self.results.currentRowChanged.connect(self.result_details); _button(sl,'打开选中的原帖',self.open_result)
        self.hits = []
        self.status = _label('就绪'); root.addWidget(self.status)
        self.refresh_logs()

    def error(self, exc):
        W.QMessageBox.warning(self,'操作未完成',str(exc))

    def refresh_logs(self):
        self.logs.clear()
        for path in discover_logs(self.scope):
            try:
                stamp = time.strftime('%Y-%m-%d %H:%M',time.localtime(path.stat().st_mtime))
                self.logs.addItem(path.name + ' · ' + stamp,str(path))
            except OSError:
                continue

    def pick_discovered(self):
        path = self.logs.currentData()
        if path:
            self.load_log(path)

    def browse_log(self):
        path,_ = W.QFileDialog.getOpenFileName(self,'选择日志','','日志 (*.log *.txt);;所有文件 (*)')
        if path: self.load_log(path)

    def load_log(self,path):
        try:
            text,truncated=diag.log_text(path); self.log.setPlainText(text)
            self.source_note='日志文件：'+Path(path).name+('（仅读取前 2 MiB）' if truncated else '')
        except Exception as exc: self.error(exc)

    def inputs(self):
        text=self.log.toPlainText()
        if len(text.encode('utf-8'))>diag.MAX_LOG: raise diag.DiagnosticError('日志超过 2 MiB，请缩小到异常段与调用栈')
        if not text.strip() and not self.symptom.text().strip(): raise diag.DiagnosticError('请先输入故障描述或日志')
        facts=diag.snapshot(self.scope['profile']) if 'profile' in self.scope else {'warnings':['当前 Profile 路径不可用']}
        return text,self.symptom.text(),facts

    def local(self):
        try:
            text,symptom,facts=self.inputs(); report=diag.analyze(text,symptom,facts,self.source_note)
            self.report.setPlainText(report); self.status.setText('本地诊断完成（未联网）'); return report
        except Exception as exc: self.error(exc); return None

    def export(self):
        if not self.report.toPlainText().strip(): return
        path,_=W.QFileDialog.getSaveFileName(self,'导出诊断报告','Xingli-Diagnostic.txt','文本 (*.txt)')
        if path:
            try:
                with open(path,'x',encoding='utf-8',newline='\n') as f: f.write(diag.redact(self.report.toPlainText()))
            except Exception as exc: self.error(exc)

    def choose_image(self):
        path,_=W.QFileDialog.getOpenFileName(self,'选择可发送的截图','','图片 (*.png *.jpg *.jpeg)')
        if path:
            try:
                diag.image_attachment(path); self.image_path=Path(path); self.image_label.setText(self.image_path.name)
            except Exception as exc: self.error(exc)

    def remove_image(self): self.image_path=None; self.image_label.setText('未附加截图')

    def start_task(self,fn,done):
        if self.worker is not None: return
        for w in (self.ai_button,self.test_button,self.search_button): w.setEnabled(False)
        self.worker=NetworkWorker(fn,self)
        self.worker.success.connect(done); self.worker.failure.connect(self.network_failed)
        self.worker.finished.connect(self.finish_task); self.status.setText('请求中…'); self.worker.start()

    def finish_task(self):
        worker=self.worker; self.worker=None; worker.deleteLater()
        for w in (self.ai_button,self.test_button,self.search_button): w.setEnabled(True)

    def network_failed(self,message): self.status.setText('网络请求未完成；本地结果保留'); self.error(message)

    def credentials(self):
        endpoint,_=diag.validate_endpoint(self.endpoint.text()); return endpoint,self.model.text().strip(),self.key.text().strip()

    def test_api(self):
        try:
            creds=self.credentials(); text='请仅回复 OK。这是连接测试，不含用户日志。'
            if _confirm(self,'确认测试 API','将向以下服务发送一条测试消息，不包含日志。\n'+creds[0],text):
                self.start_task(lambda:diag.chat(*creds,text),lambda result:self.status.setText('API 响应成功；模型已返回文本。'))
        except Exception as exc: self.error(exc)

    def ai(self):
        try:
            creds=self.credentials(); log,symptom,facts=self.inputs(); report=diag.analyze(log,symptom,facts,self.source_note); self.report.setPlainText(report)
            text=diag.outgoing(log,symptom,facts,report); image=diag.image_attachment(self.image_path) if self.image_path else None
            detail=text.replace(creds[2],'<SECRET>') if creds[2] else text
            desc='将以下内容发送至 '+creds[0]+'，模型 '+creds[1]+'。API 可能收费；请检查残留隐私。'
            if image: desc+='\n同时发送所选截图（原始图像，未脱敏），大小 %d 字节；请自行确认截图内容。'%len(image['data'])
            if not _confirm(self,'确认发送诊断资料',desc,detail): return
            self.start_task(lambda:diag.chat(*creds,detail,image=image),lambda result:self.ai_done(report,result))
        except Exception as exc: self.error(exc)

    def ai_done(self,report,result): self.report.setPlainText(report+'\n\n【AI 建议 · 未验证】\n'+result); self.status.setText('AI 诊断完成，建议须人工核实')

    def query_diagnostic(self,tabs):
        if self.query.text().strip():
            self.symptom.setText(self.query.text()); tabs.setCurrentIndex(0); self.local()

    def search(self):
        try:
            q=self.query.text().strip(); urls=diag.search_urls(q)
            if _confirm(self,'确认社区搜索','仅向 Reddit 发送下列搜索词；不发送日志。',urls['reddit']): self.start_task(lambda:diag.community_search(q),self.search_done)
        except Exception as exc: self.error(exc)

    def search_done(self,results):
        self.hits=results; self.results.clear(); self.details.clear()
        for item in results: self.results.addItem(item['title'])
        self.status.setText('找到 %d 条社区帖子；请核对原文。'%len(results))

    def result_details(self,i):
        if 0<=i<len(self.hits): self.details.setPlainText(self.hits[i]['excerpt']+'\n\n'+self.hits[i]['url'])

    def open_result(self):
        i=self.results.currentRow()
        if 0<=i<len(self.hits): webbrowser.open(self.hits[i]['url'])

    def browser_search(self):
        try:
            url=diag.search_urls(self.query.text())['browser']
            if _confirm(self,'确认浏览器搜索','只发送下列搜索词，不发送日志。',url): webbrowser.open(url)
        except Exception as exc: self.error(exc)

    def closeEvent(self,event):
        if self.worker is not None: event.ignore(); self.status.setText('请求结束前不能关闭窗口')
        else: self.key.clear(); super().closeEvent(event)

    def reject(self):
        if self.worker is None: self.key.clear(); super().reject()


class ConfigDialog(W.QDialog):
    def __init__(self,controller):
        super().__init__(dialog_ownership.owner(controller)); self.organizer=controller.organizer; self.scope=scope_for(self.organizer)
        self.doc=None; self.backup_root=Path(str(self.organizer.pluginDataPath()))/'xingli_assistant'/'config_backups'
        self.setWindowTitle('星黎 · INI 与配置编辑器'); self.resize(990,710); self.setStyleSheet(STYLE)
        layout=W.QVBoxLayout(self); title=_label('INI 与配置编辑器'); title.setObjectName('Title'); layout.addWidget(title)
        layout.addWidget(_label('保存为 UTF-8 无 BOM。原始字节自动备份；修改前请关闭游戏和相关工具。'))
        row=W.QHBoxLayout(); self.files=W.QComboBox(); row.addWidget(self.files,1); _button(row,'打开所选',self.open_selected); _button(row,'浏览配置…',self.browse); layout.addLayout(row)
        for label,path in discover_configs(self.organizer,self.scope): self.files.addItem(label,str(path))
        row=W.QHBoxLayout(); self.encoding=W.QComboBox(); self.encoding.addItems(['自动（UTF-8 / BOM）','GB18030','Windows-1252']); row.addWidget(_label('原始编码')); row.addWidget(self.encoding); row.addStretch(); layout.addLayout(row)
        self.path_label=_label('尚未打开文件'); layout.addWidget(self.path_label)
        row=W.QHBoxLayout(); self.query=W.QLineEdit(); self.query.setPlaceholderText('搜索参数、节名或文本'); row.addWidget(self.query,1); _button(row,'查找下一个',self.find); self.query.returnPressed.connect(self.find); layout.addLayout(row)
        self.editor=_plain(); self.editor.setReadOnly(True); self.editor.cursorPositionChanged.connect(self.position); layout.addWidget(self.editor,1)
        self.status=_label('请选择配置文件'); layout.addWidget(self.status)
        row=W.QHBoxLayout(); _button(row,'重新载入',self.reload); _button(row,'打开备份目录',self.open_backups); row.addStretch(); self.save_button=_button(row,'预览并保存（无 BOM）',self.save,True); self.save_button.setEnabled(False); layout.addLayout(row)

    def discard(self):
        if self.doc and self.editor.toPlainText()!=self.doc['text']:
            return _confirm(self,'未保存的修改','继续将丢弃当前未保存修改。','请先保存，或确认丢弃。')
        return True

    def open_selected(self):
        path=self.files.currentData()
        if path: self.open_file(path)

    def browse(self):
        path,_=W.QFileDialog.getOpenFileName(self,'选择当前实例配置',str(self.scope.get('profile','')),'配置 (*.ini *.toml *.json *.cfg *.xml)')
        if path: self.open_file(path)

    def open_file(self,path):
        if not self.discard(): return
        try:
            legacy={1:'gb18030',2:'cp1252'}.get(self.encoding.currentIndex()); doc=config.load(path,self.scope,legacy)
            self.doc=doc; self.editor.setPlainText(doc['text']); self.editor.setReadOnly(False); self.save_button.setEnabled(True)
            self.path_label.setText(str(doc['path'])+' · '+doc['codec']+(' · 混合换行' if doc['mixed'] else '')); self.position()
        except Exception as exc: W.QMessageBox.warning(self,'无法打开配置',str(exc))

    def reload(self):
        if self.doc: self.open_file(self.doc['path'])

    def find(self):
        text=self.query.text()
        if text and not self.editor.find(text):
            cursor=self.editor.textCursor(); cursor.movePosition(_enum(QtGui.QTextCursor,'MoveOperation','Start')); self.editor.setTextCursor(cursor)
            if not self.editor.find(text): self.status.setText('未找到匹配项')

    def position(self):
        cursor=self.editor.textCursor(); self.status.setText('行 %d · 列 %d'%(cursor.blockNumber()+1,cursor.positionInBlock()+1))

    def save(self):
        if not self.doc: return
        try:
            text=self.editor.toPlainText(); detail=config.diff(self.doc,text)
            if not _confirm(self,'确认保存配置','将备份原始文件后保存为 UTF-8 无 BOM。INI/TOML/CFG 不进行游戏级语义验证。',detail): return
            backup=config.save(self.doc,text,self.scope,self.backup_root)
            self.doc=config.load(self.doc['path'],self.scope); self.editor.setPlainText(self.doc['text']); self.path_label.setText(str(self.doc['path'])+' · UTF-8（无 BOM）')
            W.QMessageBox.information(self,'保存完成','无变更。' if backup is None else '已校验保存结果。原始字节备份：\n'+str(backup))
        except Exception as exc: W.QMessageBox.warning(self,'未完成保存',str(exc))

    def open_backups(self):
        if self.backup_root.is_dir(): QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(str(self.backup_root)))
        else: self.status.setText('尚无备份')

    def reject(self):
        if self.discard(): super().reject()

    def closeEvent(self,event):
        if self.discard(): event.accept()
        else: event.ignore()


def show_diagnostic(controller):
    _exec(DiagnosticDialog(controller))


def show_config(controller):
    _exec(ConfigDialog(controller))
