import unittest, tempfile, json, subprocess, sys
from pathlib import Path
from unittest.mock import patch
import build, shiye

class TestShiye(unittest.TestCase):
    def test_demo(self):
        d=build.enrich(build.demo())
        self.assertIn('时间', [x['term'] for x in shiye.clues(d['rows'])])
        self.assertTrue(all(not x['files'] for x in d['docs']))
    def test_tools(self):
        req=dict(jsonrpc='2.0',id=1,method='tools/list')
        out=subprocess.check_output([sys.executable,'shiye.py'], input=(json.dumps(req)+'\n').encode())
        self.assertEqual(len(json.loads(out)['result']['tools']),5)
    def test_share(self):
        with tempfile.TemporaryDirectory(dir='.') as root, patch.object(build,'private',Path(root)):
            item=dict(space=shiye.scope(),id='a'*24,title='Test',topic='',body='ok',refs=[])
            shiye.publish(item)
            self.assertEqual(shiye.query('shared_notes',{})[0]['body'],'ok')
            shiye.publish(dict(item,withdraw=True))
            self.assertEqual(shiye.query('shared_notes',{}),[])
