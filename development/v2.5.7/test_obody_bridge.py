# coding: utf-8
import hashlib
import importlib
import io
import pathlib
import sys
import tempfile
import types
import unittest
from unittest import mock
import zipfile

RUNTIME = pathlib.Path(sys.argv.pop(1)).resolve()
PKG = 'xingli_v257_bridge_test'
pkg = types.ModuleType(PKG)
pkg.__path__ = [str(RUNTIME)]
sys.modules[PKG] = pkg
bridge = importlib.import_module(PKG + '.obody_bridge')


class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = pathlib.Path(self.tmp.name)
        self.organizer = types.SimpleNamespace(pluginDataPath=lambda: str(self.home/'data'),
            modsPath=lambda: str(self.home/'mods'), profilePath=lambda: str(self.home/'profiles'/'User'),
            overwritePath=lambda: str(self.home/'overwrite'))
        self.source = self.home/'vendor.zip'
        self.files = {'obody_auto_setup/__init__.py': b'def createPlugin():\n    raise AssertionError("must not register a new MO2 tool")\n',
                      'obody_auto_setup/ui_dialog.py': b'class OBodyAutoSetupDialog:\n    pass\n',
                      'obody_auto_setup/i18n.py': b'def install_translator(organizer):\n    pass\n',
                      'obody_auto_setup/README.md': b'first-party test fixture only'}
        self.source.write_bytes(self.make_zip(self.files))
        self.pin = mock.patch.multiple(bridge, SOURCE_SHA256=hashlib.sha256(self.source.read_bytes()).hexdigest(),
                                      SOURCE_BYTES=self.source.stat().st_size, SOURCE_MEMBERS=frozenset(self.files))
        self.pin.start()
        self.addCleanup(self.pin.stop)
        self.addCleanup(self.unload)

    def unload(self):
        for key in list(sys.modules):
            if key == bridge._NAMESPACE or key.startswith(bridge._NAMESPACE+'.'):
                del sys.modules[key]
        bridge._vendor = None
        if bridge._work is not None:
            bridge._work.cleanup()
            bridge._work = None

    def make_zip(self, files):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as z:
            for name, data in files.items():
                z.writestr(name, data)
        return buf.getvalue()

    def test_verified_store_and_reuse_preserves_exact_original(self):
        self.assertIsNone(bridge.stored_archive(self.organizer))
        path = bridge.store_archive(self.organizer, self.source)
        self.assertEqual(path.read_bytes(), self.source.read_bytes())
        self.assertEqual(path, bridge.stored_archive(self.organizer))
        self.assertEqual(path, bridge.store_archive(self.organizer, self.source))
        self.assertEqual(list(path.parent.iterdir()), [path])
        self.assertFalse((self.home/'mods').exists())
        self.assertFalse((self.home/'profiles').exists())

    def test_bad_bytes_refused_without_writes(self):
        data = bytearray(self.source.read_bytes())
        data[10] ^= 1
        self.source.write_bytes(data)
        with self.assertRaisesRegex(bridge.OBodyImportError, 'SHA256'):
            bridge.store_archive(self.organizer, self.source)
        self.assertFalse((self.home/'data').exists())

    def test_path_traversal_even_with_matching_hash_refused(self):
        bad = dict(self.files)
        bad['../evil.py'] = b'raise Exception()'
        raw = self.make_zip(bad)
        self.source.write_bytes(raw)
        with mock.patch.multiple(bridge, SOURCE_SHA256=hashlib.sha256(raw).hexdigest(), SOURCE_BYTES=len(raw)):
            with self.assertRaisesRegex(bridge.OBodyImportError, '清单'):
                bridge.store_archive(self.organizer, self.source)
        self.assertFalse((self.home/'evil.py').exists())

    def test_corrupt_cached_file_refused(self):
        path = bridge.store_archive(self.organizer, self.source)
        path.write_bytes(b'bad')
        with self.assertRaises(bridge.OBodyImportError):
            bridge.stored_archive(self.organizer)
        with self.assertRaises(bridge.OBodyImportError):
            bridge.store_archive(self.organizer, self.source)
        self.assertEqual(path.read_bytes(), b'bad')

    def test_data_root_inside_mods_refused(self):
        self.organizer.pluginDataPath = lambda: str(self.home/'mods'/'data')
        (self.home/'mods'/'data').mkdir(parents=True)
        with self.assertRaisesRegex(bridge.OBodyImportError, '重叠'):
            bridge.store_archive(self.organizer, self.source)
        self.assertFalse((self.home/'mods'/'data'/'xingli_assistant').exists())

    def test_loaded_module_is_namespaced_and_never_registered(self):
        archive = bridge.store_archive(self.organizer, self.source)
        module, cls = bridge.load_vendor(archive)
        self.assertEqual(cls.__name__, 'OBodyAutoSetupDialog')
        self.assertEqual(module.__name__, bridge._NAMESPACE)
        self.assertNotIn('obody_auto_setup', sys.modules)
        self.assertIs(bridge.load_vendor(archive)[1], cls)
        for member, original in self.files.items():
            self.assertEqual((pathlib.Path(bridge._work.name)/member).read_bytes(), original)
        # Always verify stored bytes before reusing the already-loaded module.
        archive.write_bytes(b'bad')
        with self.assertRaises(bridge.OBodyImportError):
            bridge.load_vendor(archive)

    def test_supported_game(self):
        for name in ('SkyrimSE', 'SkyrimVR', 'SkyrimAE'):
            self.assertTrue(bridge.supported_game(types.SimpleNamespace(gameShortName=lambda: name)))
        self.assertFalse(bridge.supported_game(types.SimpleNamespace(gameShortName=lambda: 'Fallout4')))
        self.assertFalse(bridge.supported_game(None))


if __name__ == '__main__':
    unittest.main(verbosity=2)
