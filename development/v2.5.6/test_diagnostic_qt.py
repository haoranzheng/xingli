# coding: utf-8
"""Real PyQt5 dialogs with mock MO2 host; no external network or game execution."""
import codecs
import importlib
import os
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest.mock import patch
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
from PyQt5 import QtWidgets as W
from PyQt5.QtTest import QTest

PACKAGE = Path(sys.argv.pop(1)).resolve()
pkg=types.ModuleType('xingli_diag_qt_test');pkg.__path__=[str(PACKAGE)];sys.modules[pkg.__name__]=pkg
u=importlib.import_module(pkg.__name__+'.diagnostic_ui')
APP=W.QApplication.instance() or W.QApplication([])

class Tests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup); self.root=Path(temp.name)
        for name in ('profile','mods','game','documents','data','overwrite','plugin-data'):(self.root/name).mkdir()
        self.profile=self.root/'profile'; self.ini=self.profile/'Skyrim.ini'; self.original=codecs.BOM_UTF8+b'[Display]\r\niSize W=1920\r\n';self.ini.write_bytes(self.original)
        (self.profile/'modlist.txt').write_bytes(b'+A\n-B'); (self.profile/'plugins.txt').write_bytes(b'*A.esp'); (self.profile/'loadorder.txt').write_bytes(b'A.esp')
        mod=self.root/'mods'/'Test'/'SKSE'/'Plugins';mod.mkdir(parents=True); self.modini=mod/'CrashLogger.ini';self.modini.write_text('x=1',encoding='utf-8')
        game=types.SimpleNamespace(gameDirectory=lambda:str(self.root/'game'),documentsDirectory=lambda:str(self.root/'documents'),dataDirectory=lambda:str(self.root/'data'))
        org=types.SimpleNamespace(managedGame=lambda:game,profilePath=lambda:str(self.profile),modsPath=lambda:str(self.root/'mods'),overwritePath=lambda:str(self.root/'overwrite'),pluginDataPath=lambda:str(self.root/'plugin-data'),findFiles=lambda sub,patt:[str(self.modini)] if sub=='SKSE/Plugins' and patt=='*.ini' else [],resolvePath=lambda name:str(self.modini) if name.endswith('CrashLogger.ini') else '')
        self.main=W.QDialog();self.main.show();APP.processEvents();self.addCleanup(self.main.close)
        self.controller=types.SimpleNamespace(window=self.main,organizer=org)

    def diag(self):
        dlg=u.DiagnosticDialog(self.controller);self.addCleanup(dlg.close);return dlg
    def config(self):
        dlg=u.ConfigDialog(self.controller);self.addCleanup(dlg.close);return dlg

    def test_config_discovery_save_real_widgets(self):
        dlg=self.config();self.assertIs(dlg.parentWidget(),self.main);self.assertEqual(self.ini.read_bytes(),self.original)
        self.assertIn(str(self.modini.resolve()),[dlg.files.itemData(i) for i in range(dlg.files.count())]);dlg.open_file(str(self.ini));self.assertIn('1920',dlg.editor.toPlainText());dlg.query.setText('iSize');dlg.find();self.assertTrue(dlg.editor.textCursor().hasSelection());dlg.editor.setPlainText('[Display]\niSize W=2560\n')
        with patch.object(u,'_confirm',return_value=True),patch.object(W.QMessageBox,'information') as success,patch.object(W.QMessageBox,'warning') as fail:dlg.save();fail.assert_not_called();success.assert_called_once()
        self.assertEqual(self.ini.read_bytes(),b'[Display]\r\niSize W=2560\r\n');self.assertEqual(next((self.root/'plugin-data').rglob('original.bin')).read_bytes(),self.original)

    def test_config_cancel_never_writes(self):
        dlg=self.config();dlg.open_file(str(self.ini));dlg.editor.setPlainText('new')
        with patch.object(u,'_confirm',return_value=False):dlg.save();self.assertEqual(self.ini.read_bytes(),self.original)
        dlg.editor.setPlainText(dlg.doc['text'])

    def test_local_default_and_send_requires_confirmation(self):
        dlg=self.diag();self.assertIs(dlg.parentWidget(),self.main);dlg.log.setPlainText('Unhandled exception EXCEPTION_ACCESS_VIOLATION\n[0] SkyrimSE.exe\nA.esp');dlg.symptom.setText('室内闪退');dlg.local();self.assertIn('访问冲突',dlg.report.toPlainText());dlg.provider.setCurrentText('DeepSeek');dlg.model.setText('user-model');dlg.key.setText('test-key')
        with patch.object(u,'_confirm',return_value=False),patch.object(u.diag,'chat') as chat:dlg.ai();chat.assert_not_called();self.assertIsNone(dlg.worker)
        dlg.provider.setCurrentText('OpenAI');self.assertEqual(dlg.key.text(),'');self.assertEqual(dlg.endpoint.text(),u.diag.PROVIDERS['OpenAI'])

    def test_ai_worker_result_and_failure_preserve_local(self):
        dlg=self.diag();dlg.symptom.setText('闪退');dlg.log.setPlainText('EXCEPTION_ACCESS_VIOLATION');dlg.provider.setCurrentText('OpenAI');dlg.model.setText('test-model');dlg.key.setText('test-key')
        with patch.object(u,'_confirm',return_value=True),patch.object(u.diag,'chat',return_value='建议：人工核对'),patch.object(W.QMessageBox,'warning') as warn:
            dlg.ai()
            for _ in range(100):
                if dlg.worker is None:break
                QTest.qWait(20)
            self.assertIsNone(dlg.worker);self.assertIn('AI 建议',dlg.report.toPlainText());self.assertIn('访问冲突',dlg.report.toPlainText());warn.assert_not_called()
        with patch.object(u,'_confirm',return_value=True),patch.object(u.diag,'chat',side_effect=u.diag.DiagnosticError('网络失败')),patch.object(W.QMessageBox,'warning') as warn:
            dlg.ai()
            for _ in range(100):
                if dlg.worker is None:break
                QTest.qWait(20)
            self.assertIsNone(dlg.worker);self.assertIn('访问冲突',dlg.report.toPlainText());warn.assert_called_once()

    def test_search_result_no_automatic_navigation(self):
        dlg=self.diag();dlg.query.setText('shader crash');post={'title':'Example','url':'https://www.reddit.com/r/skyrimmods/comments/abc/topic/','excerpt':'text'}
        with patch.object(u,'_confirm',return_value=True),patch.object(u.diag,'community_search',return_value=[post]),patch.object(u.webbrowser,'open') as nav:
            dlg.search()
            for _ in range(100):
                if dlg.worker is None:break
                QTest.qWait(20)
            self.assertIsNone(dlg.worker);self.assertEqual(dlg.results.count(),1);nav.assert_not_called();dlg.results.setCurrentRow(0);dlg.open_result();nav.assert_called_once_with(post['url'])

    def test_visible_dialog_layout(self):
        for dlg in (self.diag(),self.config()):
            dlg.show();APP.processEvents();self.assertTrue(dlg.isVisible());self.assertGreater(dlg.width(),700);self.assertTrue(dlg.grab().width()>0);dlg.close()

if __name__=='__main__':unittest.main(verbosity=2)
