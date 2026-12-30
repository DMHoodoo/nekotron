from __future__ import annotations

"""Exercise the fleet map over loopback without live collectors or terminals."""
import contextlib
from datetime import date
import io
import json
import os
from pathlib import Path
import stat
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kitty'))
from fleetmap.actions import ActionError, Actions
from fleetmap.clusters import load, stage_for
from fleetmap import clusters
from fleetmap import server
from fleetmap.asana import AsanaClient, PROJECT, SECTIONS, WORK_TYPE_FIELD, WORK_TYPES


NODE = {'kind': 'claude', 'cluster': 'Review', 'id': 'local:sid:s1', 'host': 'local', 'hosting': 'orca', 'terminal': 'term_one'}


class StubCollector:
    def __init__(self, config_path):
        self.config_path = config_path
        self.value = {'nodes': [NODE], 'edges': [], 'generated_at': 123}
        self.error = None
        self.attempted = threading.Event()
        self.block = threading.Event()
        self.block.set()

    def snapshot(self):
        self.attempted.set()
        self.block.wait(2)
        if self.error:
            raise self.error
        return self.value


class StubActions:
    def __init__(self):
        self.calls = []

    peek_error = None
    peek_output = 'screen café\n'

    def peek(self, node):
        self.calls.append(('peek', node))
        if self.peek_error:
            raise self.peek_error
        return self.peek_output

    def jump(self, node):
        self.calls.append(('jump', node))

    def send(self, node, text):
        self.calls.append(('send', node, text))

    close_error = ActionError('terminal_not_found')

    def close(self, node):
        self.calls.append(('close', node))
        if self.close_error:
            raise self.close_error

    def broadcast(self, nodes, text):
        return Actions.broadcast(self, nodes, text)

    def open_plan(self, path):
        self.calls.append(('open_plan', path))

    def describe_close(self, node):
        self.calls.append(('describe_close', node))
        return 'Close Orca terminal term_one on local.'


class FleetMapHTTP(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='fleetmap-server-')
        self.base = Path(self.tmp.name)
        self.info = self.base / 'fleet-map.server.json'
        self.page = self.base / 'page.html'
        self.page.write_text('<!doctype html><title>Fleet café</title>', encoding='utf-8')
        self.collector = StubCollector(self.base / 'fleet-map.json')
        self.actions = StubActions()
        self.info_patch = patch.object(server, 'SERVER_INFO', self.info)
        self.info_patch.start()
        self.running = []
        self.start_server()

    def tearDown(self):
        if hasattr(self.collector, 'block'):
            self.collector.block.set()
        for instance, thread in self.running:
            instance.stop()
            thread.join(2)
            self.assertFalse(thread.is_alive(), 'serve_forever did not stop')
        self.info_patch.stop()
        self.tmp.cleanup()

    def start_server(self, **options):
        self.instance = server.FleetMapServer(self.collector, self.actions,
                                              page_path=self.page, **options)
        self.port, self.key = self.instance.start()
        self.url = f'http://127.0.0.1:{self.port}'
        self.thread = threading.Thread(target=self.instance.serve_forever, daemon=True)
        self.running.append((self.instance, self.thread))
        self.thread.start()

    def request(self, path, *, body=None, key=True, headers=None, method=None):
        if key:
            path += ('&' if '?' in path else '?') + urlencode({'key': self.key})
        data = json.dumps(body).encode() if body is not None else None
        req = Request(self.url + path, data=data, headers=headers or {}, method=method)
        return urlopen(req, timeout=1)

    def json_request(self, path, **options):
        with self.request(path, **options) as response:
            self.assertEqual(response.status, 200)
            return json.load(response)

    def wait_for_snapshot(self, generated_at=123):
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            value = self.json_request('/api/state')
            if value.get('generated_at') == generated_at:
                return value
            time.sleep(0.01)
        self.fail('snapshot was not published')

    def test_requests_without_key_are_403(self):
        for path, body in [('/', None), ('/api/state', None),
                           ('/api/confirm?node=local:sid:s1', None),
                           ('/api/action', {'node': NODE['id'], 'action': 'close'}),
                           ('/api/assign', {'node': NODE['id'], 'initiative': 'Pin'}),
                           ('/api/promote', {}), ('/api/move', {}),
                           ('/api/broadcast', {}), ('/api/open-plan', {}),
                           ('/api/confirm-answer', None), ('/api/answer', {}),
                           ('/missing', None)]:
            for query in ('', '?key=wrong'):
                with self.subTest(path=path, query=query):
                    with self.assertRaises(HTTPError) as caught:
                        self.request(path + query, body=body, key=False)
                    self.assertEqual(caught.exception.code, 403)
                    caught.exception.close()
        self.assertEqual(self.actions.calls, [])
        self.assertFalse(self.collector.config_path.exists())

    def test_unsupported_method_still_requires_key(self):
        with self.assertRaises(HTTPError) as caught:
            self.request('/', method='DELETE', key=False)
        self.assertEqual(caught.exception.code, 403)
        caught.exception.close()

    def test_state_serves_latest_snapshot(self):
        value = self.wait_for_snapshot()
        self.assertEqual(value['nodes'], [NODE])
        self.assertEqual(value['poll_seconds'], 3)
        self.assertNotIn('poll_seconds', self.collector.value)

    def test_page_and_header_authentication(self):
        with self.request('/', key=False, headers={'X-Fleet-Key': self.key}) as response:
            self.assertEqual(response.headers.get_content_type(), 'text/html')
            self.assertEqual(response.read(), self.page.read_bytes())
        self.assertIn('nodes', self.json_request('/api/state', key=False,
                                                headers={'X-Fleet-Key': self.key}))

    def test_action_routes_and_reports_error(self):
        self.wait_for_snapshot()
        for action, output in [('peek', 'screen café\n'), ('jump', ''), ('send', '')]:
            with self.subTest(action=action):
                expected = {'ok': True, 'output': output}
                if action == 'peek':
                    expected['reason'] = None
                self.assertEqual(self.json_request('/api/action', body={
                    'node': NODE['id'], 'action': action, 'text': 'hello café'}), expected)
        token = self.json_request('/api/confirm?node=' + NODE['id'])['token']
        self.assertEqual(self.json_request('/api/action', body={
            'node': NODE['id'], 'action': 'close', 'token': token}),
            {'ok': False, 'error': 'terminal_not_found'})
        self.assertEqual(self.actions.calls, [
            ('peek', NODE), ('jump', NODE), ('send', NODE, 'hello café'), ('describe_close', NODE), ('close', NODE)])

    def test_peek_response_states_its_reason(self):
        self.wait_for_snapshot()
        body = {'node': NODE['id'], 'action': 'peek'}
        self.actions.peek_output = ''
        self.assertEqual(self.json_request('/api/action', body=body),
                         {'ok': True, 'output': '', 'reason': 'empty'})
        for reason in ('no_terminal', 'host_unreachable'):
            with self.subTest(reason=reason):
                self.actions.peek_error = ActionError('gone', reason)
                self.assertEqual(self.json_request('/api/action', body=body),
                                 {'ok': False, 'error': 'gone', 'reason': reason})
        self.actions.peek_error = ActionError('boom')
        self.assertEqual(self.json_request('/api/action', body=body),
                         {'ok': False, 'error': 'boom', 'reason': 'error'})

    def test_invalid_actions_and_nodes_do_not_call_actions(self):
        self.wait_for_snapshot()
        for body in ({'node': 'missing', 'action': 'close'},
                     {'node': NODE['id'], 'action': 'describe_close'},
                     {'node': NODE['id'], 'action': '__init__'},
                     {'node': NODE['id'], 'action': 'send', 'text': 7}, {}, []):
            with self.subTest(body=body):
                response = self.json_request('/api/action', body=body)
                self.assertFalse(response['ok'])
                self.assertIsInstance(response['error'], str)
        self.assertEqual(self.actions.calls, [])

    def test_malformed_json_reports_failure(self):
        request = Request(self.url + '/api/action?key=' + self.key, data=b'{oops')
        with urlopen(request, timeout=1) as response:
            self.assertEqual(response.status, 200)
            self.assertFalse(json.load(response)['ok'])

    def test_confirm_uses_latest_node(self):
        self.wait_for_snapshot()
        confirmation = self.json_request('/api/confirm?' + urlencode({'node': NODE['id']}))
        self.assertEqual(confirmation['text'], 'Close Orca terminal term_one on local.')
        self.assertTrue(confirmation['token'])
        self.assertEqual(self.actions.calls, [('describe_close', NODE)])

    def test_close_rejects_changed_unknown_expired_and_cross_node_tokens(self):
        self.wait_for_snapshot()
        for change in ({'terminal': 'term_different'}, {'host': 'laptop2'}, {'hosting': 'unknown'},
                       {'hosting': 'tmux', 'tmux': 'neko-other'}):
            token = self.json_request('/api/confirm?node=' + NODE['id'])['token']
            with self.instance._lock:
                self.instance._snapshot = dict(self.instance._snapshot, nodes=[dict(NODE, **change)])
            result = self.json_request('/api/action', body={
                'node': NODE['id'], 'action': 'close', 'token': token})
            self.assertEqual(result, {'ok': False, 'error': 'destination changed, confirm again'})
            with self.instance._lock:
                self.instance._snapshot = dict(self.instance._snapshot, nodes=[NODE])
        for token in (None, 'unknown', []):
            self.assertFalse(self.json_request('/api/action', body={
                'node': NODE['id'], 'action': 'close', 'token': token})['ok'])
        token = self.json_request('/api/confirm?node=' + NODE['id'])['token']
        stamp, destination = self.instance._confirmations[token]
        self.instance._confirmations[token] = (stamp - 301, destination)
        self.assertFalse(self.json_request('/api/action', body={
            'node': NODE['id'], 'action': 'close', 'token': token})['ok'])
        other = dict(NODE, id='local:sid:other')
        token = self.json_request('/api/confirm?node=' + NODE['id'])['token']
        with self.instance._lock:
            self.instance._snapshot = dict(self.instance._snapshot, nodes=[NODE, other])
        self.assertFalse(self.json_request('/api/action', body={
            'node': other['id'], 'action': 'close', 'token': token})['ok'])
        self.assertFalse([call for call in self.actions.calls if call[0] == 'close'])

    def test_each_batch_target_requires_its_own_unchanged_confirmation(self):
        self.wait_for_snapshot()
        other = dict(NODE, id='local:sid:other', terminal='term_two')
        with self.instance._lock:
            self.instance._snapshot = dict(self.instance._snapshot, nodes=[NODE, other])
        tokens = [self.json_request('/api/confirm?node=' + n['id'])['token'] for n in (NODE, other)]
        with self.instance._lock:
            self.instance._snapshot = dict(self.instance._snapshot,
                                           nodes=[NODE, dict(other, terminal='term_changed')])
        with patch.object(self.actions, 'close', return_value=None) as close:
            results = [self.json_request('/api/action', body={
                'node': n['id'], 'action': 'close', 'token': token})
                for n, token in zip((NODE, other), tokens)]
        self.assertEqual([result['ok'] for result in results], [True, False])
        close.assert_called_once_with(NODE)
        self.assertFalse(self.json_request('/api/action', body={
            'node': NODE['id'], 'action': 'close', 'token': tokens[0]})['ok'])

    def asana(self, **task):
        """A real client over a mock transport. The guard read answers `task`; every other request is recorded."""
        calls = []
        guard = {'assignee': {'gid': 'ME'}, 'memberships': [{'project': {'gid': PROJECT}}]}
        guard.update(task)

        class Opener:
            def open(self_, request, timeout=None):
                if '/users/me' in request.full_url:
                    return io.BytesIO(b'{"data": {"gid": "ME"}}')
                calls.append((request.get_method(), request.full_url.split('/api/1.0')[1],
                              json.loads(request.data) if request.data else None))
                return io.BytesIO(json.dumps({'data': guard}).encode())
        env = self.base / 'asana.env'
        env.write_text('ASANA_PAT_TOKEN=secret\n')
        self.collector.asana = AsanaClient(env, Opener(), time.monotonic)
        return [c for c in calls], calls

    def ticket_state(self, **extra):
        other = dict(NODE, id='local:sid:two', title='Two', terminal='term_two')
        row = dict({'gid': '9', 'name': 'Fix it', 'sessions': [{'id': NODE['id'], 'title': 'One'},
                                                              {'id': 'local:sid:two', 'title': 'Two'}],
                    'pr': {'number': 5, 'state': 'OPEN'}}, **extra)
        elsewhere = {'gid': '10', 'name': 'Other', 'sessions': [{'id': 'local:sid:two', 'title': 'Two'}]}
        self.wait_for_snapshot()
        with self.instance._lock:
            self.instance._snapshot = {'nodes': [dict(NODE, title='One'), other], 'edges': [], 'generated_at': 124,
                                       'tickets': [row, elsewhere]}

    def ticket_post(self, **body):
        return self.json_request('/api/ticket', body=body)

    def test_ticket_write_outside_ticket_triage_is_refused_and_sends_nothing(self):
        _, calls = self.asana(memberships=[{'project': {'gid': '5'}}])
        for body in ({'op': 'section', 'value': 'Closed'}, {'op': 'worktype', 'value': 'Build'},
                     {'op': 'take'}, {'op': 'close'}):
            result = self.ticket_post(gid='9', **body)
            self.assertEqual(result, {'ok': False, 'error': 'The task is not in Ticket Triage or FDE - Sales'})
        self.assertEqual([c for c in calls if c[2]], [])

    def test_ticket_write_on_a_task_assigned_to_another_person_is_refused(self):
        _, calls = self.asana(assignee={'gid': 'OTHER'})
        for body in ({'op': 'section', 'value': 'Closed'}, {'op': 'take'}, {'op': 'close'}):
            result = self.ticket_post(gid='9', **body)
            self.assertEqual(result, {'ok': False, 'error': 'The task is assigned to someone else'})
        self.assertEqual([c for c in calls if c[2]], [])

    def test_unassigned_task_allows_take_and_close_but_not_a_plain_move(self):
        _, calls = self.asana(assignee=None)
        self.assertFalse(self.ticket_post(gid='9', op='section', value='Closed')['ok'])
        self.assertFalse(self.ticket_post(gid='9', op='worktype', value='Build')['ok'])
        self.assertEqual([c for c in calls if c[2]], [])
        self.assertTrue(self.ticket_post(gid='9', op='take')['ok'])

    def test_take_assigns_sets_support_and_moves_to_assigned(self):
        _, calls = self.asana(assignee=None)
        self.ticket_post(gid='9', op='take')
        self.assertEqual([c for c in calls if c[2]], [
            ('PUT', '/tasks/9', {'data': {'assignee': 'ME'}}),
            ('PUT', '/tasks/9', {'data': {'custom_fields': {WORK_TYPE_FIELD: WORK_TYPES['Support']}}}),
            ('POST', f'/sections/{SECTIONS["Assigned"]}/addTask', {'data': {'task': '9'}})])

    def test_section_and_work_type_writes_and_their_bad_input(self):
        _, calls = self.asana()
        self.assertTrue(self.ticket_post(gid='9', op='section', value='In Progress')['ok'])
        self.assertTrue(self.ticket_post(gid='9', op='worktype', value='Lead')['ok'])
        self.assertEqual([c for c in calls if c[2]], [
            ('POST', f'/sections/{SECTIONS["In Progress"]}/addTask', {'data': {'task': '9'}}),
            ('PUT', '/tasks/9', {'data': {'custom_fields': {WORK_TYPE_FIELD: WORK_TYPES['Lead']}}})])
        self.assertFalse(self.ticket_post(gid='9', op='section', value='Nowhere')['ok'])
        self.assertFalse(self.ticket_post(gid='', op='section', value='Closed')['ok'])
        self.assertEqual(self.ticket_post(gid='9', op='bogus'), {'ok': False, 'error': 'Unknown ticket operation'})

    def test_confirm_ticket_names_the_sessions_and_warns_about_an_open_pr(self):
        self.ticket_state()
        confirmation = self.json_request('/api/confirm-ticket?gid=9')
        self.assertEqual(set(confirmation['tokens']), {NODE['id'], 'local:sid:two'})
        for part in ('"Fix it"', 'Closed', 'PR #5 is still open', 'One', 'Two (also on 1 other open tickets)'):
            self.assertIn(part, confirmation['text'])
        self.assertFalse(self.json_request('/api/confirm-ticket?gid=404')['ok'])

    def test_close_out_closes_each_linked_session_after_the_writes_and_needs_its_tokens(self):
        self.ticket_state()
        self.actions.close_error = None
        _, calls = self.asana()
        tokens = self.json_request('/api/confirm-ticket?gid=9')['tokens']
        short = dict(tokens)
        del short['local:sid:two']
        self.assertFalse(self.ticket_post(gid='9', op='close', tokens=short)['ok'])
        self.assertEqual(([c for c in calls if c[2]], [c for c in self.actions.calls if c[0] == 'close']), ([], []))
        tokens = self.json_request('/api/confirm-ticket?gid=9')['tokens']
        result = self.ticket_post(gid='9', op='close', tokens=tokens)
        self.assertEqual(result, {'ok': True, 'closed': 2, 'errors': []})
        self.assertEqual([c for c in calls if c[2]], [
            ('POST', f'/sections/{SECTIONS["Closed"]}/addTask', {'data': {'task': '9'}}),
            ('PUT', '/tasks/9', {'data': {'completed': True}})])
        self.assertEqual([c[1]['id'] for c in self.actions.calls if c[0] == 'close'], [NODE['id'], 'local:sid:two'])

    def test_failed_write_closes_no_session_and_reports_a_failed_close_per_session(self):
        self.ticket_state()
        self.asana(assignee={'gid': 'OTHER'})
        tokens = self.json_request('/api/confirm-ticket?gid=9')['tokens']
        self.assertFalse(self.ticket_post(gid='9', op='close', tokens=tokens)['ok'])
        self.assertEqual([c for c in self.actions.calls if c[0] == 'close'], [])
        self.asana()
        self.actions.close_error = ActionError('gone')
        tokens = self.json_request('/api/confirm-ticket?gid=9')['tokens']
        result = self.ticket_post(gid='9', op='close', tokens=tokens)
        self.assertEqual((result['ok'], result['closed'], result['errors']), (True, 0, ['One: gone', 'Two: gone']))

    def start_state(self, **extra):
        self.wait_for_snapshot()
        with self.instance._lock:
            self.instance._snapshot = {'nodes': [], 'edges': [], 'generated_at': 124, 'tickets': [
                dict({'gid': '9', 'name': 'Fix it', 'sessions': []}, **extra),
                {'gid': '10', 'name': 'Has one', 'sessions': [{'id': 'x', 'title': 'X'}]}]}
        self.actions.start_calls = []
        self.actions.start_claude = lambda title, prompt, cwd: self.actions.start_calls.append((title, prompt))

    def test_start_needs_a_confirm_token_and_launches_claude_with_the_ticket_prompt(self):
        self.start_state()
        self.asana(notes='Do the thing')
        self.assertFalse(self.ticket_post(gid='9', op='start')['ok'])
        self.assertFalse(self.ticket_post(gid='9', op='start', token='bad')['ok'])
        self.assertEqual(self.actions.start_calls, [])
        confirmation = self.json_request('/api/confirm-start?gid=9')
        self.assertIn('"Fix it"', confirmation['text'])
        self.assertEqual(self.ticket_post(gid='9', op='start', token=confirmation['token']), {'ok': True})
        [(title, prompt)] = self.actions.start_calls
        self.assertEqual(title, 'Fix it')
        self.assertIn('https://app.asana.com/0/1221602195624880/9', prompt)
        self.assertIn('Do the thing', prompt)
        self.assertFalse(self.ticket_post(gid='9', op='start', token=confirmation['token'])['ok'])

    def test_start_refuses_a_ticket_with_a_session_an_unknown_one_and_another_persons(self):
        self.start_state()
        self.asana(assignee={'gid': 'OTHER'})
        self.assertFalse(self.json_request('/api/confirm-start?gid=10')['ok'])
        self.assertFalse(self.json_request('/api/confirm-start?gid=404')['ok'])
        self.assertEqual(self.json_request('/api/confirm-start?gid=9'),
                         {'ok': False, 'error': 'The task is assigned to someone else'})
        self.asana(memberships=[{'project': {'gid': '5'}}])
        self.assertEqual(self.json_request('/api/confirm-start?gid=9'),
                         {'ok': False, 'error': 'The task is not in Ticket Triage or FDE - Sales'})
        self.assertEqual(self.actions.start_calls, [])

    def test_followup_needs_a_token_and_opens_claude_with_kits_record(self):
        self.start_state(tab='Support')
        self.asana(notes='Do the thing')
        ledger = self.base / 'ledger.jsonl'
        ledger.write_text(json.dumps({'thread_ts': '1.2', 'channel': 'C9', 'lead_id': 'L', 'type': 't',
                                      'status': 'open', 'note': 'asana:9'}) + '\n', encoding='utf-8')
        with patch.dict(os.environ, {'HELP_DESK_LEDGER': str(ledger)}):
            self.assertFalse(self.ticket_post(gid='9', op='followup')['ok'])
            self.assertEqual(self.actions.start_calls, [])
            confirmation = self.json_request('/api/confirm-followup?gid=9')
            self.assertIn('"Fix it"', confirmation['text'])
            self.assertEqual(self.ticket_post(gid='9', op='followup', token=confirmation['token']), {'ok': True})
            self.assertFalse(self.ticket_post(gid='9', op='followup', token=confirmation['token'])['ok'])
        [(title, prompt)] = self.actions.start_calls
        self.assertEqual(title, 'Fix it')
        self.assertIn('Do the thing', prompt)
        self.assertIn("Kit's record:", prompt)
        self.assertIn('"thread_ts": "1.2"', prompt)

    def test_followup_works_with_linked_sessions_and_refuses_a_non_support_ticket(self):
        self.start_state(tab='Build')
        self.asana()
        self.assertEqual(self.json_request('/api/confirm-followup?gid=9'),
                         {'ok': False, 'error': 'The ticket is not a Support ticket'})
        self.assertFalse(self.ticket_post(gid='9', op='followup', token='x')['ok'])
        with self.instance._lock:
            self.instance._snapshot['tickets'][1]['tab'] = 'Support'
        self.assertTrue(self.json_request('/api/confirm-followup?gid=10')['token'])
        self.assertEqual(self.actions.start_calls, [])

    def chief_state(self, *nodes):
        self.start_state(tab='Build')
        with self.instance._lock:
            self.instance._snapshot['nodes'] = list(nodes)
            self.instance._snapshot['tickets'] += [{'gid': '11', 'name': 'Help', 'tab': 'Support', 'sessions': []},
                                                   {'gid': '12', 'name': 'Lead', 'tab': 'Lead', 'sessions': []}]
        self.actions.sent = []
        self.actions.send = lambda node, text: self.actions.sent.append((node['id'], text))
        self.asana(notes='Do the thing')

    def test_send_to_an_existing_chief_sends_the_ticket_prompt(self):
        self.chief_state(dict(NODE, title='Other'), dict(NODE, id='local:sid:chief', title='Chief'))
        self.assertFalse(self.ticket_post(gid='9', op='chief')['ok'])
        confirmation = self.json_request('/api/confirm-chief?gid=9')
        self.assertIn('Send "Fix it" to the Chief session', confirmation['text'])
        self.assertEqual(self.ticket_post(gid='9', op='chief', token=confirmation['token']), {'ok': True})
        [(node_id, text)] = self.actions.sent
        self.assertEqual(node_id, 'local:sid:chief')
        self.assertTrue(text.startswith('New ticket from Hassan for your queue:\nWork on this ticket: Fix it'))
        self.assertIn('Do the thing', text)
        self.assertEqual(self.actions.start_calls, [])

    def test_send_to_chief_starts_chief_when_none_is_live(self):
        self.chief_state(dict(NODE, title='Chiefs'))
        confirmation = self.json_request('/api/confirm-chief?gid=9')
        self.assertIn('No Chief session is live', confirmation['text'])
        self.assertEqual(self.ticket_post(gid='9', op='chief', token=confirmation['token']), {'ok': True})
        [(title, prompt)] = self.actions.start_calls
        self.assertEqual(title, 'Chief')
        self.assertTrue(prompt.startswith('You are Chief. You own Build and Maintain tickets'))
        self.assertIn('Work on this ticket: Fix it', prompt)
        self.assertEqual(self.actions.sent, [])

    def test_send_to_chief_refuses_support_and_lead_rows_and_a_used_token(self):
        self.chief_state()
        for gid in ('11', '12', '404'):
            self.assertFalse(self.json_request(f'/api/confirm-chief?gid={gid}')['ok'])
            self.assertFalse(self.ticket_post(gid=gid, op='chief', token='x')['ok'])
        confirmation = self.json_request('/api/confirm-chief?gid=9')
        self.assertTrue(self.ticket_post(gid='9', op='chief', token=confirmation['token'])['ok'])
        self.assertFalse(self.ticket_post(gid='9', op='chief', token=confirmation['token'])['ok'])
        self.assertEqual(len(self.actions.start_calls), 1)

    def test_promote_and_move_update_pin_and_stage(self):
        self.wait_for_snapshot()
        self.assertEqual(self.json_request('/api/promote', body={
            'node': NODE['id'], 'project': 'Core lint', 'slice': 'Cause', 'stage': 'review'}),
            {'ok': True})
        config = load(self.collector.config_path)
        self.assertEqual((config.assign[NODE['id']], stage_for(NODE['id'], config)),
                         ('Core lint', 'review'))
        self.assertEqual(self.json_request('/api/move', body={
            'node': NODE['id'], 'cluster': 'Commissions'}), {'ok': True})
        config = load(self.collector.config_path)
        self.assertEqual(config.assign[NODE['id']], 'Commissions')
        self.assertIsNone(stage_for(NODE['id'], config))

    def test_stage_edit_preserves_multi_session_slice_after_revisit(self):
        other = dict(NODE, id='local:sid:s2', title='Partner')
        self.collector.value['nodes'] = [dict(NODE, title='Audit'), other]
        self.wait_for_snapshot()
        for node in (NODE, other):
            self.assertTrue(self.json_request('/api/promote', body={
                'node': node['id'], 'project': 'Core', 'slice': 'Root cause',
                'stage': 'design'})['ok'])
        # Revisit via snapshots, then update only stage using the selected node.
        self.json_request('/api/state')
        self.json_request('/api/state')
        before = json.loads(self.collector.config_path.read_text())
        self.assertEqual(self.json_request('/api/stage', body={
            'node': NODE['id'], 'stage': 'review'}), {'ok': True})
        after = json.loads(self.collector.config_path.read_text())
        before['projects'][0]['slices'][0]['stage'] = 'review'
        self.assertEqual(after, before)
        self.assertEqual(stage_for(other['id'], load(self.collector.config_path)), 'review')

    def test_stage_edit_never_creates_missing_membership(self):
        self.wait_for_snapshot()
        self.assertFalse(self.json_request('/api/stage', body={
            'node': NODE['id'], 'stage': 'review'})['ok'])
        self.assertFalse(self.collector.config_path.exists())
        self.assertFalse(self.json_request('/api/stage', body={
            'node': NODE['id'], 'stage': 'invalid'})['ok'])

    def test_promote_move_and_assign_share_one_write_lock(self):
        other = dict(NODE, id='local:sid:s2')
        self.collector.value['nodes'] = [NODE, other]
        self.wait_for_snapshot()
        entered, release, finished = threading.Event(), threading.Event(), threading.Event()
        self.addCleanup(release.set)
        original_replace = os.replace
        results = []
        def delayed_replace(source, destination):
            if not entered.is_set():
                entered.set()
                release.wait(1)
            original_replace(source, destination)
        def promote_request():
            results.append(self.json_request('/api/promote', body={
                'node': NODE['id'], 'project': 'P', 'slice': 'S', 'stage': 'review'}))
        def other_requests():
            results.append(self.json_request('/api/move', body={'node': other['id'], 'cluster': 'Moved'}))
            results.append(self.json_request('/api/assign', body={'node': 'third', 'initiative': 'Pinned'}))
            finished.set()
        with patch.object(clusters.os, 'replace', side_effect=delayed_replace):
            first = threading.Thread(target=promote_request)
            second = threading.Thread(target=other_requests)
            first.start()
            self.assertTrue(entered.wait(1))
            second.start()
            self.assertFalse(finished.wait(0.1))
            release.set()
            first.join(2)
            second.join(2)
        self.assertEqual(results, [{'ok': True}] * 3)
        self.assertEqual(load(self.collector.config_path).assign,
                         {NODE['id']: 'P', other['id']: 'Moved', 'local:sid:third': 'Pinned'})

    def test_broadcast_excludes_terminals_and_subagents_by_default(self):
        nodes = [NODE, dict(NODE, id='terminal', kind='terminal'),
                 dict(NODE, id='child', kind='subagent'), dict(NODE, id='other', cluster='Other')]
        self.collector.value['nodes'] = nodes
        self.wait_for_snapshot()
        for include, expected in [(False, nodes[:1]), (True, nodes[:2])]:
            result = self.json_request('/api/broadcast', body={
                'cluster': 'Review', 'text': 'hello', **({'include_terminals': True} if include else {})})
            self.assertEqual(result, {'ok': True, 'results': [
                {'node': n['id'], 'ok': True, 'error': None} for n in expected]})
        self.assertEqual([call[1]['id'] for call in self.actions.calls],
                         [NODE['id'], NODE['id'], 'terminal'])

    def test_open_plan_resolves_run_from_snapshot(self):
        self.collector.value['runs'] = {'r1': {'run_plan': {
            'worktree': '/work/a tree', 'path': 'docs/plan.md'}}}
        self.wait_for_snapshot()
        self.assertEqual(self.json_request('/api/open-plan', body={'run': 'r1'}), {'ok': True})
        self.assertEqual(self.actions.calls, [('open_plan', '/work/a tree/docs/plan.md')])
        self.assertFalse(self.json_request('/api/open-plan', body={'run': 'missing'})['ok'])

    def test_invalid_new_route_payloads_have_no_side_effects(self):
        self.wait_for_snapshot()
        for route, body in [('promote', {'node': NODE['id'], 'project': 'P', 'slice': 'S', 'stage': 'bad'}),
                            ('move', {'node': NODE['id'], 'cluster': []}),
                            ('broadcast', {'cluster': 'Review', 'text': 2}),
                            ('broadcast', {'cluster': 'Review', 'text': 'x', 'include_terminals': 'yes'}),
                            ('open-plan', {'run': []})]:
            self.assertFalse(self.json_request('/api/' + route, body=body)['ok'])
        self.assertFalse(self.collector.config_path.exists())
        self.assertEqual(self.actions.calls, [])

    def test_blocked_slow_probes_do_not_delay_snapshot_refresh(self):
        self.instance.stop()
        entered, release = threading.Event(), threading.Event()
        self.addCleanup(release.set)
        def slow():
            entered.set()
            release.wait(2)
        self.collector.refresh_slow = slow
        self.start_server(poll_seconds=0.02)
        self.assertTrue(entered.wait(1))
        self.collector.value = dict(self.collector.value, generated_at=456)
        self.wait_for_snapshot(456)
        self.assertFalse(release.is_set())
        release.set()

    def test_local_transcript_publishes_on_cadence_during_twenty_slow_screens(self):
        from fleetmap.providers.directory import DirectoryProvider
        from fleetmap.model import Collector
        from fleetmap.registry import LocalSession
        from tests.test_fleetmap_model import FakeOrca, terminal
        self.instance.stop()
        transcript = self.base / 'live.jsonl'
        transcript.write_text(json.dumps({'type': 'user', 'timestamp': '2026-10-19T10:00:00Z',
                                          'message': {'content': 'Original purpose'}}) + '\n')
        session = LocalSession(123, 's1', 'Live', '/work/project', 'busy', 0, 0,
                               str(transcript), ('tab', 'term_a'), None, None, None, None, [])
        orca = FakeOrca()
        orca.put('terminal list', 'terminals', [terminal()] +
                 [terminal('term_screen_' + str(i)) for i in range(20)])
        entered, finished, blocked_host = threading.Event(), threading.Event(), threading.Event()
        host_entered = threading.Event()
        (self.base / 'config.json').write_text(json.dumps({'hosts': {'laptop2': {}}}))
        self.addCleanup(blocked_host.set)
        reads = []
        original_terminals = orca.terminals
        def terminals(env=None):
            if env == 'laptop2':
                host_entered.set()
                blocked_host.wait(5)
            return original_terminals(env)
        def screen(handle, env=None):
            entered.set()
            time.sleep(0.2)
            reads.append(handle)
            if len(reads) == 20:
                finished.set()
            return 'cached screen'
        orca.screen, orca.terminals = screen, terminals
        self.collector = Collector(orca, config_path=self.base / 'config.json',
                                   sessions=lambda: [session], tmux_sessions=lambda: {},
                                   providers=[DirectoryProvider(self.base / 'progress')])
        self.collector.ladder.rung = lambda *args: None
        self.collector.memory.probe = lambda *args: None
        started = time.monotonic()
        self.start_server()  # Production three-second cadence.
        self.assertTrue(entered.wait(1))
        self.assertTrue(host_entered.wait(1))
        first = self.json_request('/api/state')
        self.assertEqual(first['nodes'][0]['purpose'], 'Original purpose')
        with transcript.open('a') as output:
            output.write(json.dumps({'type': 'assistant', 'timestamp': '2026-10-19T10:01:00Z',
                                     'message': {'content': 'Fresh local facts'}}) + '\n')
        deadline = started + 4.1
        while time.monotonic() < deadline:
            second = self.json_request('/api/state')
            if second['nodes'][0]['last_said'] == 'Fresh local facts':
                break
            time.sleep(0.03)
        self.assertEqual(second['nodes'][0]['last_said'], 'Fresh local facts')
        self.assertGreater(second['generated_at'], first['generated_at'])
        self.assertLess(time.monotonic() - started, 4.1)
        self.assertLess(len(reads), 20, 'Screen work must still be in flight at publication')
        self.assertFalse(blocked_host.is_set())
        self.assertTrue(finished.wait(2))
        blocked_host.set()

    def test_assign_writes_config(self):
        self.collector.config_path.write_text(json.dumps({'future': 42, 'assign': {'other': 'Keep'}}))
        self.assertEqual(self.json_request('/api/assign', body={
            'node': NODE['id'], 'initiative': 'Commissions'}), {'ok': True})
        self.assertEqual(json.loads(self.collector.config_path.read_text()), {
            'future': 42, 'assign': {'other': 'Keep', 'local:sid:s1': 'Commissions'}})

    def test_assign_failure_is_json_and_preserves_config(self):
        self.collector.config_path.write_text('broken json')
        value = self.json_request('/api/assign', body={'node': NODE['id'], 'initiative': 'Pin'})
        self.assertFalse(value['ok'])
        self.assertEqual(self.collector.config_path.read_text(), 'broken json')

    def test_a_restart_keeps_the_address_of_an_open_page(self):
        self.assertEqual(json.loads(self.info.read_text()),
                         {'port': self.port, 'key': self.key, 'pid': os.getpid()})
        self.assertEqual(stat.S_IMODE(self.info.stat().st_mode), 0o600)
        self.assertRegex(self.key, r'^[0-9a-f]{64}$')
        self.instance.stop()
        self.instance.stop()
        with self.assertRaises((URLError, OSError)):
            self.request('/api/state')
        before = (self.port, self.key)
        self.start_server()
        self.assertEqual((self.port, self.key), before)
        self.info.write_text('{"port": "x"}')
        other = server.FleetMapServer(self.collector, self.actions, page_path=self.page)
        self.addCleanup(other.stop)
        self.assertNotEqual(other.start()[1], self.key)

    def test_refresh_failure_and_slow_refresh_keep_previous_snapshot(self):
        self.instance.stop()
        self.start_server(poll_seconds=0.02)
        self.wait_for_snapshot()
        self.collector.error = RuntimeError('temporary failure')
        self.collector.attempted.clear()
        self.assertTrue(self.collector.attempted.wait(1))
        self.assertEqual(self.json_request('/api/state')['generated_at'], 123)
        self.collector.error = None
        self.collector.block.clear()
        self.collector.attempted.clear()
        self.assertTrue(self.collector.attempted.wait(1))
        self.assertEqual(self.json_request('/api/state')['generated_at'], 123)
        self.collector.value = {'nodes': [], 'edges': [], 'generated_at': 456}
        self.collector.block.set()
        self.assertEqual(self.wait_for_snapshot(456)['poll_seconds'], 0.02)

    def kit(self, **extra):
        """A temp help desk with one open ask and a stub tick script that records its argument."""
        folder = self.base / 'help-desk'
        folder.mkdir()
        self.wakes = self.base / 'wakes'
        tick = self.base / 'tick.sh'
        tick.write_text(f'printf "%s\\n" "$1" >> "{self.wakes}"\n')
        env = patch.dict(os.environ, {'HELP_DESK_DIR': str(folder), 'HELP_DESK_LEDGER': '', 'KIT_TICK': str(tick)})
        env.start()
        self.addCleanup(env.stop)
        self.item = dict({'thread_ts': '1.5', 'lead_id': 'lead-1', 'approval_id': 'D1:2.5', 'status': 'awaiting-approval',
                          'ask': 'Move it?', 'at': '2026-01-01T00:00:00+00:00'}, **extra)
        self.ledger(self.item)
        return folder / 'answers.jsonl'

    def ledger(self, item):
        with open(self.base / 'help-desk' / 'ledger.jsonl', 'a') as output:
            output.write(json.dumps(item) + '\n')

    ASK = {'thread_ts': '1.5', 'lead_id': 'lead-1', 'approval_id': 'D1:2.5', 'ask': 'Move it?'}

    def answer(self, answer='yes', token=None, **extra):
        if token is None:
            token = self.json_request('/api/confirm-answer?' + urlencode(self.ASK))['token']
        return self.json_request('/api/answer', body=dict(self.ASK, answer=answer, token=token, **extra))

    def test_answer_appends_one_line_wakes_kit_and_marks_the_row_working(self):
        answers = self.kit()
        self.assertEqual(self.answer(), {'ok': True, 'woke': True})
        line = json.loads(answers.read_text())
        at = line.pop('at')
        self.assertEqual(line, dict(self.ASK, answer='yes', text=''))
        self.assertTrue(at.endswith('+00:00'))
        self.assertEqual(stat.S_IMODE(answers.stat().st_mode), 0o600)
        self.assertEqual(len(self.wakes.read_text().splitlines()), 1)
        self.assertTrue(self.wakes.read_text().startswith(' '))
        self.assertTrue(self.json_request('/api/state')['kit']['mine'][0]['working'])
        self.assertFalse(self.json_request('/api/confirm-answer?' + urlencode(self.ASK))['ok'])
        self.ledger(dict(self.item, at='2999-01-01T00:00:00+00:00'))
        self.assertFalse(self.json_request('/api/state')['kit']['mine'][0]['working'])
        self.assertTrue(self.answer('edit', text=' later ')['ok'])
        self.assertEqual(json.loads(answers.read_text().splitlines()[1])['text'], 'later')

    def test_answer_rejects_unknown_empty_edit_unoffered_override_and_reused_token(self):
        answers = self.kit()
        for body in ({'answer': 'maybe'}, {'answer': 'edit', 'text': '  '}, {'answer': 'edit', 'text': 7},
                     {'answer': 'override'}, {'token': 'unknown'}):
            with self.subTest(body=body):
                self.assertFalse(self.answer(**body)['ok'])
        self.assertFalse(answers.exists())
        token = self.json_request('/api/confirm-answer?' + urlencode(self.ASK))['token']
        self.assertTrue(self.answer(token=token)['ok'])
        self.ledger(dict(self.item, at='2999-01-01T00:00:00+00:00'))
        self.assertFalse(self.answer(token=token)['ok'])
        self.assertEqual(len(answers.read_text().splitlines()), 1)

    def test_answer_rejects_a_stale_ask_and_accepts_an_offered_override(self):
        answers = self.kit(override=True)
        token = self.json_request('/api/confirm-answer?' + urlencode(self.ASK))['token']
        for change in ({'ask': 'Move it today?'}, {'approval_id': 'D1:3.5'}, {'status': 'done'}):
            self.ledger(dict(self.item, **change))
            self.assertFalse(self.answer(token=token)['ok'])
            self.assertFalse(self.json_request('/api/confirm-answer?' + urlencode(self.ASK))['ok'])
            self.ledger(self.item)
        self.assertFalse(answers.exists())
        self.assertTrue(self.answer('override')['ok'])

    def test_a_finished_item_takes_a_follow_up_only(self):
        answers = self.kit()
        self.ledger(dict(self.item, status='done', result='Moved it.'))
        self.assertFalse(self.answer('yes')['ok'])
        self.assertFalse(answers.exists())
        self.assertTrue(self.answer('edit', text='Tell Fiona too?')['ok'])
        self.assertEqual(json.loads(answers.read_text())['text'], 'Tell Fiona too?')
        kit = self.json_request('/api/state')['kit']
        self.assertEqual([(row['result'], row['working']) for row in kit['done']], [('Moved it.', True)])

    def test_a_reply_owed_sends_the_exact_text_from_the_start_day_and_skip_wakes_nothing(self):
        answers = self.kit(type='reply-owed', draft='Hi Ana')
        with patch('fleetmap.tickets.KIT_SEND_FROM', date.max):
            self.assertFalse(self.json_request('/api/state')['kit']['mine'][0]['can_send'])
            self.assertFalse(self.answer('send', text='Hi')['ok'])
        with patch('fleetmap.tickets.KIT_SEND_FROM', date.min):
            for body in ({'answer': 'yes'}, {'answer': 'edit', 'text': 'x'}, {'answer': 'send', 'text': ' '}):
                self.assertFalse(self.answer(**body)['ok'])
            self.assertFalse(answers.exists())
            self.assertTrue(self.answer('send', text='Hi Ana!\nFriday')['woke'])
            self.assertEqual(json.loads(answers.read_text())['text'], 'Hi Ana!\nFriday')
            self.ledger(dict(self.item, draft=None, at='2999-01-01T00:00:00+00:00'))
            self.assertFalse(self.answer('send', text='Hi')['ok'])
        self.assertEqual(self.answer('skip'), {'ok': True, 'woke': False})
        self.assertEqual(self.json_request('/api/state')['kit']['mine'], [])
        self.assertEqual(len(self.wakes.read_text().splitlines()), 1)

    def test_a_failed_wake_keeps_the_answer(self):
        answers = self.kit()
        os.environ['KIT_TICK'] = str(self.base / 'missing.sh')
        self.assertEqual(self.answer(), {'ok': True, 'woke': False})
        self.assertEqual(len(answers.read_text().splitlines()), 1)

    def test_stop_before_serving_returns_without_deadlock(self):
        self.instance.stop()
        instance = server.FleetMapServer(self.collector, self.actions, page_path=self.page)
        instance.start()
        thread = threading.Thread(target=instance.stop, daemon=True)
        thread.start()
        thread.join(1)
        self.assertFalse(thread.is_alive())
        instance.serve_forever()

    def test_main_prints_one_json_line_before_serving(self):
        events = []

        class LaunchServer:
            def __init__(self, collector, actions):
                pass

            def start(self):
                return 12345, 'launch-key'

            def serve_forever(self):
                events.append(output.getvalue())

            def stop(self):
                pass

        output = io.StringIO()
        with patch.object(server, 'FleetMapServer', LaunchServer), contextlib.redirect_stdout(output):
            server.main()
        expected = {'url': 'http://127.0.0.1:12345/?key=launch-key'}
        self.assertEqual(len(output.getvalue().splitlines()), 1)
        self.assertEqual(json.loads(output.getvalue()), expected)
        self.assertEqual(events, [output.getvalue()])


if __name__ == '__main__':
    unittest.main()
