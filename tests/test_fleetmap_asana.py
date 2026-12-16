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
from fleetmap.asana import AsanaClient, INITIATIVE_FIELD, NEW_SECTION, PROJECT, SUPPORT_FIELD, WORK_TYPE_FIELD

TASK = {'data': {'name': 'Fleet map table', 'permalink_url': 'https://app.asana.com/0/1/9',
                 'completed': True, 'assignee': {'gid': 'ME'},
                 'memberships': [{'project': {'gid': '5'}, 'section': {'name': 'Elsewhere'}},
                                 {'project': {'gid': PROJECT}, 'section': {'name': 'Closed'}}],
                 'custom_fields': [{'gid': '1', 'enum_value': {'name': 'Other'}},
                                   {'gid': INITIATIVE_FIELD, 'enum_value': {'name': 'Nekotron'}},
                                   {'gid': WORK_TYPE_FIELD, 'enum_value': {'name': 'Build'}}]}}


def support_task(name, created, section_gid='2', flagged=False, assignee=None):
    return {'name': name, 'permalink_url': 'https://app.asana.com/0/1/' + name, 'created_at': created,
            'created_by': {'name': 'Rep'}, 'assignee': assignee,
            'memberships': [{'project': {'gid': PROJECT}, 'section': {'gid': section_gid, 'name': 'Sec'}}],
            'custom_fields': [{'gid': SUPPORT_FIELD, 'display_value': 'Support ' if flagged else None}]}


class Opener:
    def __init__(self, fail=False, body=TASK):
        self.calls, self.fail, self.body = [], fail, body

    def open(self, request, timeout=None):
        if '/users/me' in request.full_url:
            if self.fail:
                raise OSError('down')
            return io.BytesIO(json.dumps({'data': {'gid': 'ME'}}).encode())
        self.calls.append((request.get_method(), request.full_url, timeout))
        if self.fail:
            raise OSError('down')
        return io.BytesIO(json.dumps(self.body).encode())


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
        want = {'name': 'Fleet map table', 'url': 'https://app.asana.com/0/1/9', 'initiative': 'Nekotron', 'work_type': 'Build',
                'section': 'Closed', 'completed': True, 'member': True, 'mine': True}
        self.assertEqual(client.lookup('9'), want)
        self.now = 299
        self.assertEqual(client.lookup('9'), want)
        self.assertEqual([call[0] for call in opener.calls], ['GET'])
        self.assertEqual(opener.calls[0][2], 5)
        self.now = 301
        client.lookup('9')
        self.assertEqual(len(opener.calls), 2)

    def test_task_outside_ticket_triage_is_not_a_member(self):
        body = {'data': dict(TASK['data'], memberships=[{'project': {'gid': '5'}, 'section': {'name': 'X'}}])}
        got = self.client(Opener(body=body)).lookup('9')
        self.assertEqual((got['member'], got['section']), (False, None))

    def test_task_assigned_to_someone_else_or_nobody_is_not_mine(self):
        for assignee in ({'gid': 'OTHER'}, None):
            body = {'data': dict(TASK['data'], assignee=assignee)}
            self.assertIs(self.client(Opener(body=body)).lookup('9')['mine'], False)

    def test_support_keeps_new_section_and_flagged_tasks_oldest_first_and_is_cached(self):
        body = {'data': [support_task('late', '2026-12-02T00:00:00Z', NEW_SECTION),
                         support_task('skip', '2026-12-01T00:00:00Z'),
                         support_task('early', '2026-12-01T00:00:00Z', flagged=True, assignee={'gid': 'ME', 'name': 'Ann'}),
                         support_task('other', '2026-12-01T00:00:00Z', NEW_SECTION, assignee={'gid': 'X', 'name': 'Bo'})]}
        opener = Opener(body=body)
        client = self.client(opener)
        rows = client.support()
        self.assertEqual([(r['name'], r['requester'], r['assignee']) for r in rows],
                         [('early', 'Rep', 'Ann'), ('late', 'Rep', None)])
        self.now = 299
        client.support()
        self.assertEqual(len(opener.calls), 1)
        self.assertIn('completed_since=now', opener.calls[0][1])

    def test_support_follows_next_page_and_returns_none_on_failure(self):
        class Paged(Opener):
            def open(self, request, timeout=None):
                if '/users/me' in request.full_url:
                    return super().open(request, timeout)
                self.calls.append(request.full_url)
                page = {'data': [support_task('a', '1', NEW_SECTION)],
                        'next_page': {'uri': 'https://app.asana.com/next'} if len(self.calls) == 1 else None}
                return io.BytesIO(json.dumps(page).encode())
        paged = Paged()
        self.assertEqual(len(self.client(paged).support()), 2)
        self.assertEqual(paged.calls[1], 'https://app.asana.com/next')
        self.assertIsNone(self.client(Opener(fail=True)).support())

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
