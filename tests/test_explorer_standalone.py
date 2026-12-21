"""Exercise the browser boundary over real loopback connections."""
from http.client import HTTPConnection
import json
from pathlib import Path
import tempfile
import threading
import unittest

from flowpilot_core.standalone import CanvasServer


class StandaloneTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        (self.root / "sample.py").write_text("def hello(): return 42\n")
        self.server = CanvasServer(self.root)
        self.launch = self.server.key
        self.worker = threading.Thread(target=self.server.serve)
        self.worker.start()
        self.addCleanup(self.stop)

    def stop(self):
        self.server.stopping.set()
        self.worker.join(5)
        self.assertFalse(self.worker.is_alive())

    def request(self, path, status, key="", payload=None, method="POST", **headers):
        conn = HTTPConnection(self.server.host, timeout=4)
        with self.subTest(path=path, expected=status):
            try:
                fields = {"Authorization": "Bearer " + key, "Content-Type": "application/json",
                          "Origin": self.server.origin, **headers}
                conn.request(method, path, json.dumps(payload or {}) if method == "POST" else None, fields)
                result = conn.getresponse()
                self.assertEqual(result.status, status)
                self.assertIsNone(result.getheader("Access-Control-Allow-Origin"))
                self.assertEqual(result.getheader("Cache-Control"), "no-store")
                body = result.read()
                return body.decode() if method == "GET" else json.loads(body)
            finally:
                conn.close()

    def test_new_origin_recalls_profile(self):
        (self.root/'project.godot').write_text('[application]\nrun/main_scene="res://main.tscn"\nrun/main_scene.demo="res://demo.tscn"')
        for scene in ('main', 'demo'):
            (self.root/(scene+'.tscn')).write_text('[gd_scene format=3]')
        key = self.request('/connect', 200, self.launch)['token']
        summary = self.request('/action', 200, key, dict(operation='initialize', version={}, args={}))
        demo = summary['launch']['options'][1]['key']
        payload = dict(operation='save_startup', version=summary['version'], args=dict(key=demo, revision=None))
        saved = self.request('/action', 200, key, payload)
        with CanvasServer(self.root) as second:
            self.addCleanup(second.sessions.shutdown)
            self.assertNotEqual(second.origin, self.server.origin)
            _, data = second.dispatch('/connect', 'Bearer '+second.key, {})
            self.assertEqual(data['map']['startup']['key'], demo)
        self.request('/action', 409, key, payload)
        payload['args'] = dict(key=None, revision=saved['revision'])
        self.assertIsNone(self.request('/action', 200, key, payload)['key'])
        (self.root/'.flowpilot/startup.json').write_text('{')
        reopened = self.request('/connect', 200, key)
        key = reopened['token']
        startup = reopened['map']['startup']
        self.assertTrue(startup['damaged'])
        payload['args'] = dict(key=None, revision=startup['revision'])
        reset = self.request('/action', 200, key, payload)
        self.assertIsNone(reset['key'])
        backup, = (self.root/'.flowpilot').glob('startup-*.bak')
        self.assertEqual(backup.read_bytes(), b'{')
        self.request('/action', 409, key, payload)
        payload['args'] = dict(key=demo, revision=reset['revision'])
        self.assertEqual(self.request('/action', 200, key, payload)['key'], demo)
        self.assertEqual(self.request('/connect', 200, key)['map']['startup']['key'], demo)

    def test_shell_has_no_private_data(self):
        shell = self.request("/", 200, method="GET")
        for value in (self.launch, self.root.name, "sample.py", "parent.postMessage"):
            self.assertNotIn(value, shell)
        self.request("/sample.py", 404, method="GET")
        self.request("/", 404, method="GET", Host="foreign.invalid")

    def test_reject_foreign_overrides_and_expiry(self):
        for _ in range(8):
            self.request("/connect", 403, self.launch, {"pad": "x" * 40960}, Origin="https://other.invalid")
        self.request("/connect", 403)
        self.request("/connect", 403, self.launch, Origin="null")
        self.request("/connect", 403, self.launch, Origin="https://other.invalid")
        self.request("/connect", 403, self.launch, Host="other.invalid")
        self.request("/action", 403, self.launch)
        self.request("/connect", 400, self.launch, {"workspace": str(self.root.parent)})
        self.request("/connect", 400, self.launch, **{"Content-Type": "text/plain"})
        # Test the deadline inside dispatch independently of the listener's idle timer.
        with self.server.lock:
            self.server.expires = 0
        self.assertEqual(self.server.dispatch("/connect", "Bearer " + self.launch, {})[0], 403)
        self.worker.join(3)
        self.assertFalse(self.worker.is_alive())
        self.assertFalse((self.root / ".flowpilot").exists())

    def test_rotation_consent_and_shutdown(self):
        first = self.request("/connect", 200, self.launch)
        self.assertEqual(first["confirm"], str(self.root))
        key = first["token"]
        self.request("/connect", 403, self.launch)
        action = {"operation": "initialize", "version": {}, "args": {}}
        self.request("/action", 403, key, action, Origin="https://other.invalid")
        self.request("/action", 400, key, dict(action, workspace=str(self.root.parent)))
        self.assertFalse((self.root / ".flowpilot").exists())
        summary = self.request("/action", 200, key, action)
        expires = self.server.expires
        self.request("/action", 200, key, dict(operation="sync", version=summary["version"], args={}))
        self.assertEqual(expires, self.server.expires)
        again = self.request("/connect", 200, key)
        self.assertEqual(summary["version"], again["map"]["version"])
        self.assertNotEqual(key, again["token"])
        self.request("/close", 403, key)
        self.request("/close", 200, again["token"])
        self.worker.join(3)
        self.assertFalse(self.worker.is_alive())
        self.assertTrue((self.root / ".flowpilot/project.json").is_file())
