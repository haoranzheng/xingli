# coding: utf-8
import codecs
import hashlib
import importlib
import json
from pathlib import Path
import sys
import tempfile
import threading
import types
import unittest
from unittest.mock import patch
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = Path(__file__).resolve().parent
PACKAGE = Path(sys.argv.pop(1)).resolve() if len(sys.argv) > 1 and not sys.argv[1].startswith('-') else ROOT.parent / 'src'
pkg = types.ModuleType('xingli_diag_test'); pkg.__path__ = [str(PACKAGE)]; sys.modules[pkg.__name__] = pkg
d = importlib.import_module(pkg.__name__ + '.diagnostic_core')
c = importlib.import_module(pkg.__name__ + '.config_editor_core')

class Tests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup); self.home = Path(temp.name)
        self.scope = {key:self.home/key for key in ('profile','mods','game','documents','data','overwrite')}
        for path in self.scope.values(): path.mkdir()
        self.backup = self.home/'plugin-data'/'backups'
        self.ini = self.scope['profile']/'Skyrim.ini'; self.ini.write_bytes(codecs.BOM_UTF8+b'[Display]\r\niSize W=1920\r\n;keep\r\n')

    def test_read_and_save_no_bom_backup_exact(self):
        old=self.ini.read_bytes(); doc=c.load(self.ini,self.scope)
        backup=c.save(doc,doc['text'].replace('1920','2560'),self.scope,self.backup)
        self.assertEqual(self.ini.read_bytes(),b'[Display]\r\niSize W=2560\r\n;keep\r\n')
        self.assertEqual(backup.read_bytes(),old); self.assertEqual(json.loads((backup.parent/'record.json').read_text(encoding='utf-8'))['old_sha256'],hashlib.sha256(old).hexdigest())

    def test_utf16_legacy_mixed_newlines(self):
        self.ini.write_bytes('[X]\r\n键=值\n'.encode('utf-16')); doc=c.load(self.ini,self.scope)
        self.assertTrue(doc['mixed']); self.assertEqual(c.encode(doc,doc['text']),'[X]\r\n键=值\r\n'.encode('utf-8'))
        self.ini.write_bytes('名称=测试'.encode('gb18030'))
        with self.assertRaises(d.DiagnosticError): c.load(self.ini,self.scope)
        self.assertEqual(c.load(self.ini,self.scope,'gb18030')['text'],'名称=测试')

    def test_unchanged_utf8_no_backup(self):
        self.ini.write_bytes(b'[X]\na=1\n'); doc=c.load(self.ini,self.scope)
        self.assertIsNone(c.save(doc,doc['text'],self.scope,self.backup)); self.assertFalse(self.backup.exists())

    def test_external_change_conflict(self):
        doc=c.load(self.ini,self.scope); self.ini.write_bytes(b'other')
        with self.assertRaisesRegex(d.DiagnosticError,'其他程序'): c.save(doc,'[X]\na=1',self.scope,self.backup)
        self.assertEqual(self.ini.read_bytes(),b'other')

    def test_denied_other_profiles_meta_and_outside(self):
        for path in (self.home/'Other.ini',self.scope['mods']/'meta.ini',self.scope['profile']/'Other.ini',self.scope['game']/'Skyrim.ini'):
            path.write_text('abc')
            with self.subTest(path=path), self.assertRaises(d.DiagnosticError): c.load(path,self.scope)

    def test_config_json_and_xml_validation(self):
        folder=self.scope['mods']/'MOD';folder.mkdir()
        for name,original,invalid in [('a.json','{}','{bad'),('a.xml','<x/>','<!DOCTYPE x [<!ENTITY y "z">]><x>&y;</x>'),('b.xml','<x/>','<?xml version="1.0" encoding="UTF-16"?><x/>')]:
            path=folder/name;path.write_text(original);doc=c.load(path,self.scope)
            with self.assertRaises(d.DiagnosticError): c.save(doc,invalid,self.scope,self.backup)
            self.assertEqual(path.read_text(),original)

    def test_no_write_when_backup_fails(self):
        old=self.ini.read_bytes(); doc=c.load(self.ini,self.scope)
        self.backup.parent.mkdir();self.backup.write_bytes(b'x')
        with self.assertRaises(d.DiagnosticError): c.save(doc,'new',self.scope,self.backup)
        self.assertEqual(self.ini.read_bytes(),old)

    def test_link_denied(self):
        path=self.scope['mods']/'M';path.mkdir(); target=self.home/'outside.ini';target.write_text('secret')
        try:(path/'config.ini').symlink_to(target)
        except OSError:self.skipTest('symbolic link unavailable')
        with self.assertRaises(d.DiagnosticError): c.load(path/'config.ini',self.scope)

    def test_rule_evidence_and_module_inventory_not_cause(self):
        profile=self.scope['profile'];(profile/'plugins.txt').write_text('*A.esp\nB.esp');(profile/'modlist.txt').write_text('+MOD\n-OFF');(profile/'loadorder.txt').write_text('A.esp\nB.esp')
        facts=d.snapshot(profile);self.assertEqual(facts['active'],['A.esp']);self.assertEqual(facts['mods_active'],1)
        report=d.analyze('Unhandled exception EXCEPTION_ACCESS_VIOLATION\n[0] SkyrimSE.exe+123\n[1] CommunityShaders.dll\nMODULES:\nNotEvidence.dll\nA.esp','室内崩溃',facts)
        self.assertIn('L1:',report);self.assertIn('CommunityShaders.dll',report);self.assertNotIn('NotEvidence.dll',report);self.assertIn('并不等同于空指针',report)

    def test_unknown_has_no_claim(self):
        report=d.analyze('startup complete','unknown',{})
        self.assertIn('未匹配内置错误规则',report);self.assertIn('未知',report)

    def test_redaction_and_limits(self):
        text=d.outgoing(r'C:\Users\Alice\x API_KEY=abc sk-test123456789 alice@example.org','',{},'')
        for secret in ('Alice','abc','sk-test123456789','alice@example.org'):self.assertNotIn(secret,text)
        self.assertLessEqual(len(d.outgoing('a'*100000,'b'*50000,{},'c'*30000)),d.MAX_PROMPT)

    def test_reject_bad_endpoints(self):
        for endpoint in ('http://example.com/v1/chat/completions','file:///x/chat/completions','https://user:pass@example.com/chat/completions','https://example.com/chat/completions?key=abc','https://example.com/chat/completions#x','https://example.com','https://example.com:bad/chat/completions'):
            with self.subTest(endpoint=endpoint),self.assertRaises(d.DiagnosticError):d.validate_endpoint(endpoint)
        self.assertTrue(d.validate_endpoint('http://127.0.0.1:11434/v1/chat/completions')[1]);self.assertFalse(d.validate_endpoint(d.PROVIDERS['OpenAI'])[1])

    def test_chat_contract_image_and_no_key_in_body(self):
        def fetch(req):
            body=json.loads(req.data);self.assertEqual(body['model'],'chosen');self.assertEqual(req.get_header('Authorization'),'Bearer abcdef123456');self.assertNotIn('abcdef123456',req.data.decode());self.assertEqual(body['messages'][1]['content'][1]['type'],'image_url')
            return {'choices':[{'message':{'content':'evidence abcdef123456'}}]}
        result=d.chat(d.PROVIDERS['DeepSeek'],'chosen','abcdef123456','log',image={'mime':'image/png','data':b'png'},fetch=fetch)
        self.assertEqual(result,'evidence <SECRET>')
        with self.assertRaises(d.DiagnosticError): d.chat(d.PROVIDERS['OpenAI'],'chosen','','log',fetch=fetch)
        with self.assertRaises(d.DiagnosticError): d.chat(d.PROVIDERS['OpenAI'],'chosen','key','log',fetch=lambda req:{})

    def test_no_redirect_with_bearer(self):
        seen=[]
        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                seen.append((self.path,self.headers.get('Authorization')))
                if self.path=='/v1/chat/completions':
                    self.send_response(302); self.send_header('Location','/receiver');self.end_headers()
                else:self.send_error(400)
            def do_GET(self):seen.append((self.path,self.headers.get('Authorization')));self.send_error(400)
            def log_message(self,*args):pass
        with ThreadingHTTPServer(('127.0.0.1',0),Handler) as server:
            thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
            try:
                with self.assertRaisesRegex(d.DiagnosticError,'HTTP 302'):d.chat('http://127.0.0.1:%d/v1/chat/completions'%server.server_port,'chosen','test-key','test')
                self.assertEqual(seen,[('/v1/chat/completions','Bearer test-key')])
            finally: server.shutdown();thread.join()

    def test_community_source_links_validated(self):
        data={'data':{'children':[{'data':{'title':'real','permalink':'/r/skyrimmods/comments/abc/topic/','selftext':'details'}},{'data':{'title':'fake','permalink':'//evil.example/'}},{'data':{'title':'fake','permalink':'/r/skyrimmods/comments/abc/../../evil'}}]}}
        def fetch(req):self.assertIsNone(req.get_header('Authorization'));self.assertIn('search.json?',req.full_url);return data
        result=d.community_search('Shader crash',fetch);self.assertEqual(len(result),1);self.assertEqual(result[0]['url'],'https://www.reddit.com/r/skyrimmods/comments/abc/topic/')

    def test_image_validation(self):
        p=self.home/'x.png';p.write_bytes(b'not png')
        with self.assertRaises(d.DiagnosticError):d.image_attachment(p)
        p.write_bytes(b'\x89PNG\r\n\x1a\n' + b'fixture');self.assertEqual(d.image_attachment(p)['mime'],'image/png')

    def test_size_and_binary_config_denied(self):
        self.ini.write_bytes(b'x\x00y');
        with self.assertRaises(d.DiagnosticError):c.load(self.ini,self.scope)
        self.ini.write_bytes(b'x'*(c.LIMIT+1));
        with self.assertRaises(d.DiagnosticError):c.load(self.ini,self.scope)

if __name__=='__main__':unittest.main(verbosity=2)
