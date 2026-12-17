import json
from pathlib import Path
import tempfile
import unittest

from flowpilot_core.bundle import NAME, VERSION, build
from flowpilot_core.project import Project
from flowpilot_core.store import MapError


class DeliveryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name).resolve()
        self.source = self.work / 'Test shop'
        self.source.mkdir()
        (self.source / 'demo.py').write_text('def rule(): return 42\n')

    def test_conflicts_before_indexing(self):
        for name in ('', 'bad/name', '../test', 'bad@demo', 'A B'):
            with self.assertRaisesRegex(MapError, 'invalid_marketplace'):
                build(self.source, self.work / 'out', marketplace=name)
        for out in (self.source, self.source / 'dist', self.work):
            with self.assertRaisesRegex(MapError, 'choose_new_folder'):
                build(self.source, out, marketplace='test-local')
        with self.assertRaisesRegex(MapError, 'missing_destination_parent'):
            build(self.source, self.work / 'missing' / 'dist')
        self.assertFalse((self.source / '.flowpilot').exists())

    def test_rebuild_keeps_work_and_plain_package(self):
        plain = build(self.source, self.work / 'plain')
        doc = Project(self.source).read()
        key = doc['index']['files']['demo.py']['symbols'][-1]['id']
        saved, _ = Project(self.source).save_reference(doc, 'note', key, 'PRIVATE_AUTHOR')
        market = build(self.source, self.work / 'local market', marketplace='team-review')
        self.assertEqual(Project(self.source).read(), saved)
        catalog = json.loads((market / '.agents/plugins/marketplace.json').read_text())
        self.assertEqual(catalog['name'], 'team-review')
        self.assertEqual(catalog['plugins'][0]['source'], {'source': 'local', 'path': './'+NAME})
        plugin = market / NAME
        self.assertEqual(json.loads((plugin / 'plugin.json').read_text())['version'], VERSION)
        config = json.loads((plugin / 'mcp.json').read_text())
        self.assertEqual(config['$schema'], 'https://agent-plugins.org/schemas/1.0.0/mcp.schema.json')
        self.assertEqual(list(config['mcpServers']), [NAME])
        self.assertEqual(config['mcpServers'][NAME]['command'], 'python')
        html = (plugin / 'canvas.html').read_text(encoding='utf-8')
        self.assertIn("version:'"+VERSION+"'", html)
        self.assertNotIn('__EXPLORER_VERSION__', html)
        for file in plugin.rglob('*'):
            if file.is_file():
                self.assertEqual(file.read_bytes(), (plain / file.relative_to(plugin)).read_bytes())
                self.assertNotIn(b'PRIVATE_AUTHOR', file.read_bytes())
        self.assertFalse((plugin / 'demo.py').exists())
        self.assertFalse((plugin / '.flowpilot').exists())
