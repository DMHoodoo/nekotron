from __future__ import annotations

"""Asana client: GET only, cached, never raises."""
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kitty'))
from fleetmap.asana import AsanaClient, INITIATIVE_FIELD

TASK = {'data': {'name': 'Fleet map table', 'permalink_url': 'https://app.asana.com/0/1/9',
                 'custom_fields': [{'gid': '1', 'enum_value': {'name': 'Other'}},
                                   {'gid': INITIATIVE_FIELD, 'enum_value': {'name': 'Nekotron'}}]}}


class Opener:
    def __init__(self, fail=False):
        self.calls, self.fail = [], fail

    def open(self, request, timeout=None):
        self.calls.append((request.get_method(), request.full_url, timeout))
        if self.fail:
            raise OSError('down')
        return io.BytesIO(json.dumps(TASK).encode())


class AsanaClientTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.env = Path(self.dir.name) / 'asana.env'
        self.env.write_text('ASANA_PAT_TOKEN=secret\n')
        self.now = 0

    def client(self, opener, env=None):
        return AsanaClient(env or self.env, opener, lambda: self.now)

    def test_hit_returns_name_initiative_and_url_and_is_cached(self):
        opener = Opener()
        client = self.client(opener)
        want = {'name': 'Fleet map table', 'url': 'https://app.asana.com/0/1/9', 'initiative': 'Nekotron'}
        self.assertEqual(client.lookup('9'), want)
        self.now = 299
        self.assertEqual(client.lookup('9'), want)
        self.assertEqual([call[0] for call in opener.calls], ['GET'])
        self.assertEqual(opener.calls[0][2], 5)
        self.now = 301
        client.lookup('9')
        self.assertEqual(len(opener.calls), 2)

    def test_failure_returns_none_and_is_cached_for_a_minute(self):
        opener = Opener(fail=True)
        client = self.client(opener)
        self.assertIsNone(client.lookup('9'))
        self.now = 59
        self.assertIsNone(client.lookup('9'))
        self.assertEqual(len(opener.calls), 1)
        self.now = 61
        client.lookup('9')
        self.assertEqual(len(opener.calls), 2)

    def test_missing_token_file_or_line_returns_none_without_a_request(self):
        opener = Opener()
        self.assertIsNone(self.client(opener, Path(self.dir.name) / 'none.env').lookup('9'))
        self.env.write_text('OTHER=1\n')
        self.assertIsNone(self.client(opener).lookup('9'))
        self.assertEqual(opener.calls, [])


if __name__ == '__main__':
    unittest.main()
