# coding: utf-8
import ast
import importlib
import os
import pathlib
import sys
import types
import unittest
from unittest import mock
from PyQt5 import QtCore, QtGui, QtWidgets
from PyQt5.QtTest import QTest

RUNTIME = pathlib.Path(sys.argv.pop(1)).resolve()
PKG = 'xingli_v257_home_test'
pkg = types.ModuleType(PKG)
pkg.__path__ = [str(RUNTIME)]
sys.modules[PKG] = pkg
home = importlib.import_module(PKG + '.home_ui')
bridge = importlib.import_module(PKG + '.obody_bridge')
app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


class Controller:
    def __init__(self):
        self.experience_mode = 'novice'
        self.local_version = '2.5.7'
        self.game_path = r'E:\XLSkyrim3.0\Mod Organizer 2\Stock Game'
        self._xingli_update_status = {'state':'up_to_date'}
        self._xingli_modpack_update_status = {'state':'error', 'message':'测试错误'}
        self.update_status_label = self.assistant_update_button = None
        self.modpack_update_status_label = self.modpack_update_button = None
        self.compressor_button = self.lod_pipeline_button = self.mod_manager_button = None
        self._write_experience_mode = mock.Mock()
        self.mo2 = QtWidgets.QMainWindow()
        self.mo2.setWindowTitle('Mod Organizer')
        for name in ('_manually_set_game_path_and_refresh_ui', 'show_auto_updater', 'show_modpack_update',
                     'show_user_assistant', 'open_tutorial', 'check_all_updates', 'show_announcements',
                     'show_profile_downloads', 'show_modpack_health', 'show_ai_diagnostics', 'show_config_editor',
                     'show_mod_manager', 'show_lod_pipeline', 'show_mod_compressor', 'manage_enb',
                     'show_dsd_config_dialog', 'show_crash_log_viewer', 'launch_pgpatcher',
                     '_get_page_file_info', '_open_system_settings'):
            setattr(self,name,mock.Mock())
    def _parentWidget(self):
        return self.mo2


# Exercise the exact packaged controller methods, without loading MO2's proprietary host module.
ctl = ast.parse((RUNTIME/'consolidation_controller.py').read_text(encoding='utf-8'))
klass = next(n for n in ctl.body if isinstance(n,ast.ClassDef) and n.name=='ConsolidationController')
wanted = {'_set_update_home_status','_set_modpack_update_home_status','_apply_experience_mode_ui','_on_experience_mode_changed'}
ns = {}
exec(compile(ast.Module(body=[n for n in klass.body if isinstance(n,ast.FunctionDef) and n.name in wanted],type_ignores=[]),'<controller hooks>','exec'),ns)
for name in wanted:
    setattr(Controller,name,ns[name])


class Tests(unittest.TestCase):
    def setUp(self):
        self.c=Controller()
        self.local_update, self.enhancement, self.obody = mock.Mock(), mock.Mock(), mock.Mock()
        self.win = home.build_home(self.c,self.local_update,self.enhancement,self.obody)
        self.win.show()
        app.processEvents()
        self.addCleanup(self.close)

    def close(self):
        self.win.close()
        self.c.mo2.close()
        app.processEvents()

    def buttons(self):
        return {b.property('actionKey'):b for b in self.win.findChildren(QtWidgets.QPushButton) if b.property('actionKey')}

    def test_full_navigation_visible_and_actions_wired(self):
        callbacks={'user_assistant':self.c.show_user_assistant,'tutorial':self.c.open_tutorial,
                   'check_updates':self.c.check_all_updates,'local_update':self.local_update,
                   'announcements':self.c.show_announcements,'profiles':self.c.show_profile_downloads,
                   'enhancements':self.enhancement,'obody':self.obody,'health':self.c.show_modpack_health,
                   'diagnostic':self.c.show_ai_diagnostics,'config':self.c.show_config_editor}
        buttons=self.buttons()
        self.assertIs(self.win.parentWidget(),self.c.mo2)
        self.assertEqual(len(buttons),15)
        for name,callback in callbacks.items():
            self.assertTrue(buttons[name].isVisible(),name)
            buttons[name].click()
            self.assertEqual(callback.call_count,1,name)
        self.assertFalse(self.c.advanced_card.isVisible())
        self.assertEqual(self.c.update_button,buttons['check_updates'])
        self.assertEqual(self.c.version_label.text(),'v2.5.7')
        self.assertTrue(self.c.game_path_label.isReadOnly())

    def test_status_callbacks_preserved(self):
        self.assertIn('2.5.7',self.c.update_status_label.text())
        self.assertIn('暂时无法检查',self.c.modpack_update_status_label.text())
        self.c._set_update_home_status({'state':'update_available','latest':'2.5.8'})
        self.assertIn('2.5.8',self.c.update_status_label.text())
        self.assertEqual(self.c.assistant_update_button.text(),'更新助手')
        self.c.assistant_update_button.click()
        self.c.show_auto_updater.assert_called_once()
        self.c._set_modpack_update_home_status({'state':'checking'})
        self.assertIn('正在检查',self.c.modpack_update_status_label.text())

    def test_mode_change_does_not_resize_or_hide_standard_features(self):
        self.win.resize(760,660)
        app.processEvents()
        before=self.win.size()
        self.c.mode_combo.setCurrentIndex(1)
        app.processEvents()
        self.assertTrue(self.c.advanced_card.isVisible())
        self.assertEqual(self.win.size(),before)
        self.assertTrue(self.buttons()['obody'].isVisible())
        self.buttons()['lod_pipeline'].click()
        self.c.show_lod_pipeline.assert_called_once()
        self.assertEqual(len(self.c.more_tools_button.menu().actions()),6)
        self.c.mode_combo.setCurrentIndex(0)
        app.processEvents()
        self.assertFalse(self.c.advanced_card.isVisible())
        self.assertEqual(self.win.size(),before)
        self.c._write_experience_mode.assert_called_with('novice')

    def test_narrow_window_scroll_and_all_regular_buttons_within_width(self):
        self.win.resize(540,460)
        app.processEvents()
        scroll=self.win.findChild(QtWidgets.QScrollArea,'HomeScroll')
        viewport=scroll.viewport()
        for name,b in self.buttons().items():
            if b.isVisible():
                pt=b.mapTo(viewport,QtCore.QPoint(0,0))
                self.assertGreaterEqual(pt.x(),0,name)
                self.assertLessEqual(pt.x()+b.width(),viewport.width()+1,name)
        self.assertEqual(scroll.horizontalScrollBar().maximum(),0)
        self.assertGreater(scroll.verticalScrollBar().maximum(),0)

    def test_render_actual_dashboard(self):
        self.win.resize(700,610)
        app.processEvents()
        QTest.qWait(100)
        screenshot=os.environ.get('XINGLI_HOME_SCREENSHOT')
        if screenshot:
            self.assertTrue(self.win.grab().save(screenshot))
        self.assertEqual(self.win.objectName(),'XingliHome')
        self.assertIn('OBody',self.buttons()['obody'].text())
        self.assertEqual(len([b for b in self.buttons().values() if b.property('actionKey')=='obody']),1)
        # Confirm production display connects the same builder and OBody entry.
        display=next(n for n in klass.body if isinstance(n,ast.FunctionDef) and n.name=='display')
        source=ast.dump(display)
        self.assertIn('build_home',source)
        self.assertIn('obody_bridge',source)
        self.assertNotIn('daily_grid',source)

    def test_obody_direct_entry_invokes_verified_local_module(self):
        self.c.organizer=types.SimpleNamespace(managedGame=lambda:types.SimpleNamespace(gameShortName=lambda:'SkyrimSE'))
        with mock.patch.object(bridge,'standalone_present',return_value=False), \
             mock.patch.object(bridge,'stored_archive',return_value=pathlib.Path('test.zip')), \
             mock.patch.object(bridge,'_run_original') as launch:
            bridge.show_setup(self.c)
        launch.assert_called_once_with(self.c,pathlib.Path('test.zip'),self.win)

    def test_busy_and_wrong_game_do_not_import_or_launch(self):
        self.c.organizer=types.SimpleNamespace(managedGame=lambda:types.SimpleNamespace(gameShortName=lambda:'Fallout4'))
        with mock.patch.object(QtWidgets.QMessageBox,'warning') as warn, mock.patch.object(bridge,'stored_archive') as stored:
            bridge.show_setup(self.c)
            self.c.organizer.managedGame=lambda:types.SimpleNamespace(gameShortName=lambda:'SkyrimSE')
            self.c._is_mo2_managed_app_running=lambda:True
            bridge.show_setup(self.c)
            self.assertEqual(warn.call_count,2)
            stored.assert_not_called()


if __name__=='__main__':
    unittest.main(verbosity=2)
