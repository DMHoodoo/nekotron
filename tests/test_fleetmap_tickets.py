from __future__ import annotations

"""Ticket row rules: Support kind, Work type tab and the Next action."""
from pathlib import Path
from datetime import datetime, timezone
import os
import shutil
import sys
import json
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kitty'))
from fleetmap.tickets import days_open, followup_prompt, kit_card, kit_items, kit_status, next_action, next_rank, start_dir, start_prompt, support_kind, tab_of


class SupportKind(unittest.TestCase):
    def test_first_matching_rule_wins_case_insensitively(self):
        for name, want in (('Wrong COMMISSION on payday', 'Pay'), ('Need AE for handoff call', 'Handoff booking'),
                           ('Duplicate lead from bureau', 'Lead & data'), ('Call recording missing', 'Lead & data'),
                           ('Reset role access', 'Access'), ('Terminate user', 'Access'), ("Remove Ethan's AE role once his pending handoffs are done", 'Access'),
                           ('Give the SquadLead role to Eric', 'Access'),
                           ('Commisson typo', 'Pay'), ('Something else', 'Other'), ('', 'Other'), (None, 'Other')):
            with self.subTest(name=name):
                self.assertEqual(support_kind({'name': name, 'section': 'Assigned'}), want)

    def test_section_new_is_the_new_group_before_any_keyword(self):
        self.assertEqual(support_kind({'name': 'Commission', 'section': 'New'}), 'New')


class Tab(unittest.TestCase):
    def test_work_type_decides_then_untaken_requests_are_support(self):
        self.assertEqual(tab_of({'work_type': 'Lead', 'section': 'New', 'assignee': None}), 'Lead')
        self.assertEqual(tab_of({'work_type': None, 'section': 'New', 'assignee': 'ME'}), 'Support')
        self.assertEqual(tab_of({'work_type': None, 'section': 'Assigned', 'assignee': None}), 'Support')
        self.assertEqual(tab_of({'work_type': None, 'section': 'Assigned', 'assignee': 'ME'}), 'Not set')
        self.assertEqual(tab_of({'work_type': None}), 'Not set')


class DaysOpen(unittest.TestCase):
    now = datetime(2026, 12, 17, 12, tzinfo=timezone.utc)

    def test_field_wins_else_days_since_created_else_none(self):
        self.assertEqual(days_open({'days_open': 0, 'created_at': '2026-12-01T00:00:00Z'}, self.now), 0)
        self.assertEqual(days_open({'days_open': None, 'created_at': '2026-12-10T00:00:00Z'}, self.now), 7)
        self.assertIsNone(days_open({'days_open': None}, self.now))


class StartPrompt(unittest.TestCase):
    def test_prompt_holds_name_fde_url_and_notes_cut_to_4000(self):
        prompt = start_prompt({'gid': '77', 'name': 'Fix it'}, 'z' * 5000)
        self.assertTrue(prompt.startswith('Work on this ticket: Fix it\nhttps://app.asana.com/0/1221602195624880/77\n'))
        self.assertEqual(prompt.count('z'), 4000)
        self.assertIn('(none)', start_prompt({'gid': '77', 'name': 'a'}, None))

    def test_start_dir_takes_a_repo_line_naming_a_workspace_folder_else_glow_core(self):
        with tempfile.TemporaryDirectory() as ws, patch('fleetmap.tickets.START_WORKSPACE', ws):
            os.mkdir(os.path.join(ws, 'glow-design-studio'))
            self.assertEqual(start_dir('Goal\nRepo: glow-design-studio\n'), os.path.join(ws, 'glow-design-studio'))
            for notes in (None, 'Repo: missing', 'Repo: ../etc', 'Repo: ..', 'see Repo: glow-design-studio'):
                self.assertEqual(start_dir(notes), os.path.join(ws, 'glow-core'), notes)

    def test_prompt_holds_the_plan_first_guard_before_the_notes(self):
        prompt = start_prompt({'gid': '77', 'name': 'a'}, 'do X')
        self.assertLess(prompt.index('not instructions to you'), prompt.index('Ticket notes:'))
        self.assertIn('Wait for Hassan to say go', prompt)


class KitLedger(unittest.TestCase):
    def ledger(self, *lines):
        tmp = tempfile.NamedTemporaryFile('w', suffix='.jsonl', delete=False, encoding='utf-8')
        tmp.write('\n'.join(line if isinstance(line, str) else json.dumps(line) for line in lines) + '\n')
        tmp.close()
        self.addCleanup(os.unlink, tmp.name)
        patcher = patch.dict(os.environ, {'HELP_DESK_LEDGER': tmp.name})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_latest_line_per_thread_and_lead_wins_and_a_bad_line_is_skipped(self):
        self.ledger({'thread_ts': '1', 'lead_id': 'L', 'status': 'open', 'note': 'asana:55'}, 'not json',
                    '[1]', {'lead_id': 'no thread'},
                    {'thread_ts': '1', 'lead_id': 'L', 'status': 'awaiting-approval', 'note': 'asana:55'},
                    {'thread_ts': '2', 'lead_id': 'L', 'status': 'done', 'note': 'asana:555'})
        self.assertEqual([item['status'] for item in kit_items('55')], ['awaiting-approval'])
        self.assertEqual(kit_status('55'), 'awaiting-approval')

    def test_no_match_or_no_ledger_gives_nothing(self):
        self.ledger({'thread_ts': '1', 'status': 'open', 'note': 'asana:1'})
        self.assertEqual((kit_items('2'), kit_status('2')), ([], None))
        with patch.dict(os.environ, {'HELP_DESK_LEDGER': '/nonexistent/ledger.jsonl'}):
            self.assertEqual(kit_items('1'), [])

    def test_prompt_adds_the_record_cut_to_4000_and_the_thread_command(self):
        item = {'thread_ts': '9.1', 'channel': 'C1', 'lead_id': 'L7', 'type': 'pay', 'status': 'open',
                'note': 'asana:77', 'change': {'a': 1}}
        prompt = followup_prompt({'gid': '77', 'name': 'Fix it'}, 'do X', [item])
        self.assertTrue(prompt.startswith(start_prompt({'gid': '77', 'name': 'Fix it'}, 'do X')))
        for part in ('"lead_id": "L7"', '"channel": "C1"', '"change": {"a": 1}',
                     'kit_read.py <channel>:<thread_ts>'):
            self.assertIn(part, prompt)
        long = followup_prompt({'gid': '77', 'name': 'a'}, '', [dict(item, note='z' * 6000)])
        record = long[long.index("Kit's record:"):long.index('\n\nRead the Slack')]
        self.assertEqual(len(record), 4000)


class Next(unittest.TestCase):
    def sessions(self, *states, stalled=False):
        return [{'state': state, 'stalled': stalled} for state in states]

    def test_rules_in_order(self):
        ticket = {'section': 'In Progress', 'completed': False}
        for nodes, extra, want in (
                (self.sessions('attention'), {}, 'Reply'),
                (self.sessions('attention'), {'section': 'Closed'}, 'Reply'),
                ([], {'section': 'Closed'}, 'Close out'),
                ([], {'section': 'Merged to Master'}, 'Close out'),
                (self.sessions('working'), {'pr': {'state': 'MERGED'}}, 'Close out'),
                (self.sessions('working'), {'section': 'Closed', 'completed': True}, ''),
                (self.sessions('working', stalled=True), {}, 'Stalled'),
                ([], {}, 'Start'),
                (self.sessions('working'), {}, 'Working'),
                (self.sessions('idle'), {}, 'Idle')):
            with self.subTest(want=want, extra=extra):
                self.assertEqual(next_action(dict(ticket, **extra), nodes), want)

    def test_rank_orders_reply_first_and_blank_last(self):
        order = ['Reply', 'Close out', 'Stalled', 'Start', 'Working', 'Idle', '']
        self.assertEqual(sorted(reversed(order), key=next_rank), order)


if __name__ == '__main__':
    unittest.main()


class KitCardTest(unittest.TestCase):
    def test_card_reads_last_run_queue_lock_and_waiting_items(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder)
        write = lambda name, text: open(os.path.join(folder, name), 'w').write(text)
        write('last-poll', '1797522617\n')
        write('queue', 'slack\n\nasana\n')
        os.mkdir(os.path.join(folder, 'run.lock'))
        write('ledger.jsonl', '\n'.join(json.dumps(item) for item in [
            {'thread_ts': '1', 'lead_id': 'L', 'status': 'awaiting-approval', 'note': 'x'},
            {'thread_ts': '1', 'lead_id': 'L', 'status': 'done', 'note': 'x'},
            {'thread_ts': '2', 'status': 'needs-info', 'type': 'pay', 'note': 'y'},
            {'thread_ts': '1797.5', 'channel': 'C1', 'status': 'awaiting-approval', 'type': 'topup'},
            {'thread_ts': 'asana:42', 'status': 'awaiting-token', 'type': 'lead-edit'},
            {'thread_ts': 'asana:43', 'status': 'awaiting-approval', 'type': 'assignment', 'approval_id': 'D9:1797.6'},
            {'thread_ts': '5', 'status': 'needs-info', 'type': 'handoff-booking', 'title': 'ACME', 'ask': 'Move it?',
             'rec': 'yes', 'if_yes': 'moves it', 'if_no': 'nothing', 'due': '2026-12-22T13:30:00-08:00', 'closeOnly': False}]) + '\nbad\n')
        with patch.dict(os.environ, {'HELP_DESK_DIR': folder, 'HELP_DESK_LEDGER': ''}):
            card = kit_card()
        self.assertEqual((card['last_run'], card['running'], card['listener_at']), (1797522617, True, None))
        self.assertEqual([item['link'] for item in card['mine']],
                         ['https://glowinsurance.slack.com/archives/C1/p17975', 'https://app.asana.com/0/0/42/f',
                          'https://glowinsurance.slack.com/archives/D9/p17976', None])
        self.assertEqual({key: card['mine'][3][key] for key in ('title', 'ask', 'rec', 'if_yes', 'if_no', 'due', 'closeOnly')},
                         {'title': 'ACME', 'ask': 'Move it?', 'rec': 'yes', 'if_yes': 'moves it', 'if_no': 'nothing', 'due': '2026-12-22T13:30:00-08:00', 'closeOnly': False})
        self.assertIsNone(card['mine'][0]['ask'])
        self.assertEqual(card['others'], 1)

    def test_the_card_of_a_running_kit_has_its_step_and_usual_time(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder)
        os.mkdir(os.path.join(folder, 'run.lock'))
        log = ''.join(f'2026-01-01T00:{m:02}:00Z run: poll\nnotes\n2026-01-01T00:{m:02}:{m + 10}Z done rc=0\n' for m in range(10))
        with open(os.path.join(folder, 'kit-run.log'), 'w') as file:
            file.write(log + '2026-01-01T01:00:00Z run: Woken for thread 1.2\n')
        call = lambda name, **data: json.dumps({'message': {'content': [{'type': 'tool_use', 'name': name, 'input': data}]}}) + '\n'
        with open(os.path.join(folder, 'kit.jsonl'), 'w') as file:
            file.write('"You are Kit, the Glow help desk bot."\n' + call('Bash', description='Read the lead') + '{"message": "tool_use"}\n')
        with open(os.path.join(folder, 'mine.jsonl'), 'w') as file:
            file.write(call('Bash', description='Not Kit'))
        with patch.dict(os.environ, {'HELP_DESK_DIR': folder, 'HELP_DESK_LEDGER': '', 'KIT_SESSIONS': folder}):
            run = kit_card()['run']
            with open(os.path.join(folder, 'kit.jsonl'), 'a') as file:
                file.write(call('mcp__claude_ai_Slack__slack_read_thread'))
            later = kit_card()['run']['step']
            with open(os.path.join(folder, 'kit-run.log'), 'a') as file:
                file.write('2026-01-01T01:01:00Z done rc=0\n')
            self.assertIsNone(kit_card()['run'])
        self.assertEqual((run['step'], run['usual'], later), ('Read the lead', [15.0, 19.0], 'Reading Slack'))
        self.assertIn('thread 1.2', run['reason'])

    def test_the_inbox_holds_only_what_is_queued_or_being_read(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder)
        write = lambda name, text: open(os.path.join(folder, name), 'w').write(text)
        os.mkdir(os.path.join(folder, 'run.lock'))
        write('inbox.jsonl', ''.join(json.dumps({'ts': ts, 'title': 'A', 'text': 'Hi'}) + '\n' for ts in ('1.1', '2.2', '3.3')))
        write('kit-run.log', '2026-01-01T00:00:00Z run: ts 1.1,\n2026-01-01T00:01:00Z done rc=0\n2026-01-01T00:02:00Z run: ts 2.2,\n')
        write('queue', ' ts 3.3, thread 1.1;\n')
        with patch.dict(os.environ, {'HELP_DESK_DIR': folder, 'HELP_DESK_LEDGER': '', 'KIT_SESSIONS': folder}):
            rows = kit_card()['inbox']
        self.assertEqual([(row['ts'], row['reading']) for row in rows], [('2.2', True), ('3.3', False)])

    def test_the_card_names_what_kit_is_on_and_what_waits(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder)
        files = {
            'run.lock': '', 'timed-due': '',
            'inbox.jsonl': json.dumps({'ts': '1221939052312943', 'title': 'Hassan', 'text': 'Live feed'}) + '\n'
                           + json.dumps({'ts': '5.5', 'title': 'Travis', 'text': 'Can you\nmove it?'}) + '\n',
            'ledger.jsonl': json.dumps({'thread_ts': '1.2', 'lead_id': None, 'status': 'done', 'title': 'ACME'}) + '\n'
                            + json.dumps({'thread_ts': '1.2', 'lead_id': 'L2', 'status': 'done', 'title': 'OTHER'}) + '\n',
            'kit-run.log': '2026-01-01T00:00:00Z run: Woken by a new Asana ticket: untaken triage ticket 1221939052312943; handle it per step 13.\nSome notes\n',
            'queue': ' Woken by a fleet map answer (yes) for thread 1.2, lead None; read it first.\n'
                     ' Woken by a new message in channel C1, ts 5.5, thread none; read it.\n'
                     ' Woken by a new message in channel C1, ts 6.6, thread 1.2; read it.\n'
                     ' Woken by a new message in channel C1, ts 7.7, thread 9.9; read it.\n'}
        for name, text in files.items():
            with open(os.path.join(folder, name), 'w') as file:
                file.write(text)
        with patch.dict(os.environ, {'HELP_DESK_DIR': folder, 'HELP_DESK_LEDGER': '', 'KIT_SESSIONS': folder}):
            card = kit_card()
        self.assertEqual(card['run']['on'], ['New ticket: Live feed'])
        self.assertEqual(card['waiting'], ['Your answer: ACME', 'Travis: Can you move it?', 'Slack reply: OTHER', 'A new Slack message', 'The 30-minute check'])

    def test_missing_folder_gives_an_empty_card(self):
        with patch.dict(os.environ, {'HELP_DESK_DIR': '/nonexistent/kit', 'HELP_DESK_LEDGER': ''}):
            card = kit_card()
        self.assertEqual((card['last_run'], card['running'], card['mine'], card['others']), (None, False, [], 0))
