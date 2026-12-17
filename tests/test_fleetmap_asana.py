from __future__ import annotations

"""Asana client: cached reads that never raise, and four guarded writes."""
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kitty'))
from fleetmap.asana import (AsanaClient, AsanaError, FDE_PROJECT, FDE_SECTIONS, INITIATIVE_FIELD, PROJECT, SECTIONS, WORK_TYPE_FIELD,
                            WORK_TYPES)


def task(gid, name, section='In Progress', assignee='ME', work_type=None, completed=False, project=PROJECT):
    fields = [{'gid': INITIATIVE_FIELD, 'enum_value': {'name': 'Nekotron'}}]
    if work_type:
        fields.append({'gid': WORK_TYPE_FIELD, 'enum_value': {'name': work_type}})
    return {'gid': gid, 'name': name, 'permalink_url': 'https://app.asana.com/0/1/' + gid,
            'created_at': '2026-12-01T00:00:00Z', 'completed': completed,
            'assignee': {'gid': assignee} if assignee else None,
            'memberships': [{'project': {'gid': '5'}, 'section': {'name': 'Elsewhere'}},
                            {'project': {'gid': project}, 'section': {'name': section}}],
            'custom_fields': fields}


class Opener:
    """Records every request; answers /users/me, then `body`. `body` may be a function of the URL."""

    def __init__(self, fail=False, body=None):
        self.calls, self.fail, self.body = [], fail, body

    def open(self, request, timeout=None):
        if '/users/me' in request.full_url:
            if self.fail:
                raise OSError('down')
            return io.BytesIO(json.dumps({'data': {'gid': 'ME'}}).encode())
        self.calls.append((request.get_method(), request.full_url, timeout, request.data))
        if self.fail:
            raise OSError('down')
        body = self.body(request) if callable(self.body) else self.body
        return io.BytesIO(json.dumps(body).encode())


class ClientCase(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.env = Path(self.dir.name) / 'asana.env'
        self.env.write_text('ASANA_PAT_TOKEN=secret\n')
        self.now = 0

    def client(self, opener, env=None):
        return AsanaClient(env or self.env, opener, lambda: self.now)


def both(gid, name, triage='In Progress', fde='Blocked', **kw):
    t = task(gid, name, section=triage, **kw)
    t['memberships'].append({'project': {'gid': FDE_PROJECT}, 'section': {'name': fde}})
    return t


class AsanaClientTest(ClientCase):
    def by_project(self, triage, fde):
        return Opener(body=lambda r: {'data': fde if f'/projects/{FDE_PROJECT}/' in r.full_url else triage})

    def test_task_only_in_fde_appears_and_task_in_both_shows_the_fde_section_once(self):
        fde_only = task('1', 'fde only', section='New', project=FDE_PROJECT)
        fde_only['custom_fields'] = [{'gid': '1221602258621225', 'enum_value': {'name': 'Pay'}}]
        opener = self.by_project([both('2', 'both')], [fde_only, both('2', 'both')])
        rows = self.client(opener).tickets()
        self.assertEqual([(r['gid'], r['section'], r['initiative']) for r in rows],
                         [('1', 'New', 'Pay'), ('2', 'Blocked', 'Nekotron')])


    def test_tickets_keep_my_tasks_and_untaken_new_or_support_ones_and_are_cached(self):
        body = {'data': [task('1', 'mine'), task('2', 'theirs', assignee='OTHER'),
                         task('3', 'new', section='New', assignee=None),
                         task('4', 'support', assignee=None, work_type='Support'),
                         task('5', 'nobody', assignee=None), task('6', 'done', completed=True, work_type='Build')]}
        opener = Opener(body=body)
        client = self.client(opener)
        rows = client.tickets()
        self.assertEqual([r['gid'] for r in rows], ['1', '3', '4', '6'])
        self.assertEqual((rows[0]['section'], rows[0]['initiative'], rows[0]['assignee']), ('In Progress', 'Nekotron', 'ME'))
        self.assertEqual((rows[3]['work_type'], rows[3]['completed']), ('Build', True))
        self.now = 299
        client.tickets()
        self.assertEqual(len(opener.calls), 2)
        self.assertIn('completed_since=', opener.calls[0][1])
        self.assertNotIn('completed_since=now', opener.calls[0][1])

    def test_tickets_read_priority_waiting_on_and_days_open(self):
        mine = task('1', 'mine')
        mine['custom_fields'] += [{'gid': '1205933073583868', 'enum_value': {'name': 'High'}},
                                  {'gid': '1221629319079618', 'enum_value': {'name': 'Samad'}},
                                  {'gid': '1221629457630709', 'number_value': 4}]
        rows = self.client(Opener(body={'data': [mine, task('2', 'bare')]})).tickets()
        self.assertEqual([(r['priority'], r['waiting_on'], r['days_open']) for r in rows],
                         [('High', 'Samad', 4), (None, None, None)])

    def test_tickets_follow_next_page_and_return_none_on_failure_or_no_token(self):
        class Paged(Opener):
            def open(self, request, timeout=None):
                if '/users/me' in request.full_url:
                    return super().open(request, timeout)
                self.calls.append(request.full_url)
                page = {'data': [task(str(len(self.calls)), 'a')],
                        'next_page': {'uri': 'https://app.asana.com/next'} if len(self.calls) == 1 else None}
                return io.BytesIO(json.dumps(page).encode())
        paged = Paged()
        self.assertEqual(len(self.client(paged).tickets()), 3)
        self.assertEqual(paged.calls[1], 'https://app.asana.com/next')
        self.assertIsNone(self.client(Opener(fail=True)).tickets())
        opener = Opener()
        self.assertIsNone(self.client(opener, Path(self.dir.name) / 'none.env').tickets())
        self.env.write_text('OTHER=1\n')
        self.assertIsNone(self.client(opener).tickets())
        self.assertEqual(opener.calls, [])

    def test_failure_is_cached_for_a_minute(self):
        class TasksDown(Opener):
            def open(self, request, timeout=None):
                if '/users/me' not in request.full_url:
                    self.calls.append(request.full_url)
                    raise OSError('down')
                return super().open(request, timeout)
        opener = TasksDown()
        client = self.client(opener)
        self.assertIsNone(client.tickets())
        self.now = 59
        self.assertIsNone(client.tickets())
        self.assertEqual(len(opener.calls), 1)
        self.now = 61
        client.tickets()
        self.assertEqual(len(opener.calls), 2)


class AsanaWritesTest(ClientCase):
    def opener(self, **fields):
        return Opener(body=lambda request: {'data': dict(task('9', 'x', **fields))})

    def writes(self, opener):
        return [(m, u.split('/api/1.0')[1], json.loads(d)) for m, u, _, d in opener.calls if d]

    def test_each_write_sends_its_request_shape_after_one_guard_read(self):
        opener = self.opener()
        client = self.client(opener)
        client.complete('9')
        client.move('9', 'Closed')
        client.assign('9')
        client.set_work_type('9', 'Support')
        self.assertEqual(self.writes(opener), [
            ('PUT', '/tasks/9', {'data': {'completed': True}}),
            ('POST', f'/sections/{SECTIONS["Closed"]}/addTask', {'data': {'task': '9'}}),
            ('PUT', '/tasks/9', {'data': {'assignee': 'ME'}}),
            ('PUT', '/tasks/9', {'data': {'custom_fields': {WORK_TYPE_FIELD: WORK_TYPES['Support']}}})])
        reads = [c for c in opener.calls if not c[3]]
        self.assertEqual(len(reads), 4)
        self.assertIn('/tasks/9?opt_fields=', reads[0][1])
        self.assertEqual(set(SECTIONS), {'Backlog', 'New', 'Blocked', 'Assigned', 'In Progress', 'Pending Review',
                                         'Merged to Master', 'Closed'})

    def test_move_writes_to_every_board_that_holds_the_task(self):
        opener = Opener(body=lambda r: {'data': both('9', 'x')})
        self.client(opener).move('9', 'Closed')
        self.assertEqual([u for _, u, _ in self.writes(opener)],
                         [f'/sections/{FDE_SECTIONS["Closed"]}/addTask', f'/sections/{SECTIONS["Closed"]}/addTask'])

    def test_fde_only_task_is_accepted_and_moved_in_fde_only(self):
        opener = self.opener(project=FDE_PROJECT)
        self.client(opener).move('9', 'Closed')
        self.assertEqual([u for _, u, _ in self.writes(opener)], [f'/sections/{FDE_SECTIONS["Closed"]}/addTask'])
        other = self.opener(project=FDE_PROJECT, assignee='OTHER')
        with self.assertRaisesRegex(AsanaError, 'someone else'):
            self.client(other).complete('9')
        self.assertEqual(self.writes(other), [])

    def test_task_outside_ticket_triage_is_refused_and_nothing_is_written(self):
        opener = self.opener(project='5')
        with self.assertRaisesRegex(AsanaError, 'not in Ticket Triage or FDE'):
            self.client(opener).complete('9')
        self.assertEqual(self.writes(opener), [])

    def test_task_assigned_to_another_person_is_refused_for_every_write(self):
        opener = self.opener(assignee='OTHER')
        client = self.client(opener)
        for call in (lambda: client.complete('9'), lambda: client.move('9', 'Closed'),
                     lambda: client.assign('9', unassigned_ok=True), lambda: client.set_work_type('9', 'Build')):
            with self.assertRaisesRegex(AsanaError, 'someone else'):
                call()
        self.assertEqual(self.writes(opener), [])

    def test_unassigned_task_is_allowed_only_when_asked(self):
        opener = self.opener(assignee=None)
        client = self.client(opener)
        with self.assertRaisesRegex(AsanaError, 'no assignee'):
            client.assign('9')
        client.assign('9', unassigned_ok=True)
        self.assertEqual(len(self.writes(opener)), 1)

    def test_unknown_section_work_type_and_bad_id_are_refused_before_any_request(self):
        opener = self.opener()
        client = self.client(opener)
        for call in (lambda: client.move('9', 'Nowhere'), lambda: client.set_work_type('9', 'Other'),
                     lambda: client.complete('9/../1')):
            with self.assertRaises(AsanaError):
                call()
        self.assertEqual([c for c in opener.calls if c[3]], [])

    def test_failed_write_raises_and_a_write_drops_the_cache(self):
        class Failing(Opener):
            def open(self, request, timeout=None):
                if request.get_method() != 'GET':
                    self.calls.append((request.get_method(), request.full_url, timeout, request.data))
                    raise OSError('boom')
                return super().open(request, timeout)
        opener = Failing(body=lambda request: {'data': task('9', 'x')} if '/tasks/9' in request.full_url
                         else {'data': [task('9', 'x')]})
        client = self.client(opener)
        client.tickets()
        self.assertIn('tickets', client._cache)
        with self.assertRaisesRegex(AsanaError, 'boom'):
            client.complete('9')
        self.assertNotIn('tickets', client._cache)

    def test_missing_token_refuses_a_write(self):
        with self.assertRaisesRegex(AsanaError, 'No Asana token'):
            self.client(self.opener(), Path(self.dir.name) / 'none.env').complete('9')


if __name__ == '__main__':
    unittest.main()
