from __future__ import annotations

"""Ticket row rules: Support kind, Work type tab and the Next action."""
from pathlib import Path
from datetime import datetime, timezone
import os
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kitty'))
from fleetmap.tickets import days_open, next_action, next_rank, start_dir, start_prompt, support_kind, tab_of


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
