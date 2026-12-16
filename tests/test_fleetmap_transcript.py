from __future__ import annotations

"""Transcript facts from bounded initial reads and complete appended lines."""
import builtins
from datetime import datetime
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kitty'))
from fleetmap.transcript import TranscriptFacts, is_hassan_prompt, read_transcript

FIX = ROOT / 'tests/fixtures/fleetmap/session.jsonl'


def iso(value):
    return datetime.fromisoformat(value.replace('Z', '+00:00')).timestamp()


def record(kind, content, timestamp='2026-10-19T10:09:00Z', **extra):
    return dict(type=kind, timestamp=timestamp,
                message={'role': kind, 'content': content}, **extra)


def assistant_tool_use(name, inputs, timestamp='2026-10-19T10:09:00Z'):
    return record('assistant', [{'type': 'tool_use', 'name': name, 'input': inputs}], timestamp)


def append_line(path, value):
    with open(path, 'a', encoding='utf-8') as fh:
        fh.write(json.dumps(value, ensure_ascii=False) + '\n')


class ObservedFile:
    """Observe byte ranges read at the filesystem boundary."""
    def __init__(self, fh, reads):
        self.fh = fh
        self.reads = reads

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.fh.close()

    def __getattr__(self, name):
        return getattr(self.fh, name)

    def read(self, *args):
        start = self.fh.tell()
        data = self.fh.read(*args)
        self.reads.append((start, len(data)))
        return data

    def readline(self, *args):
        start = self.fh.tell()
        data = self.fh.readline(*args)
        self.reads.append((start, len(data)))
        return data


class TranscriptReader(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='fleetmap-transcript-')
        self.addCleanup(self.tmp.cleanup)
        self.copy = Path(self.tmp.name) / 'session.jsonl'
        shutil.copyfile(FIX, self.copy)

    def tickets(self, *records):
        path = Path(self.tmp.name) / 'ticket.jsonl'
        path.write_text(''.join(json.dumps(r) + '\n' for r in records), encoding='utf-8')
        return read_transcript(path).ticket_gids

    def test_tickets_count_assistant_urls_only(self):
        url = 'https://app.asana.com/0/1211444894509484/111'
        said = record('assistant', [{'type': 'text', 'text': 'Ticket ' + url}])
        self.assertEqual(self.tickets(said), {'111': iso('2026-10-19T10:09:00Z')})
        self.assertEqual(self.tickets(record('user', 'Work on ' + url)), {})
        self.assertEqual(self.tickets(record('user', [{'type': 'tool_result', 'content': [
            {'type': 'text', 'text': url}]}])), {})

    def test_a_bulk_asana_call_over_three_tasks_touches_none(self):
        self.assertEqual(set(self.tickets(
            assistant_tool_use('mcp__claude_ai_Asana__update_tasks', {'tasks': [{'task': str(n)} for n in range(1, 5)]}),
            assistant_tool_use('mcp__claude_ai_Asana__update_tasks', {'tasks': [{'task': '7'}, {'task': '8'}, {'task': '9'}]}))),
            {'7', '8', '9'})

    def test_tickets_collect_every_task_with_its_last_touch(self):
        first, second = 'https://app.asana.com/0/1211444894509484/111', 'https://app.asana.com/1/9/project/1211444894509484/task/222'
        self.assertEqual(self.tickets(
            record('assistant', [{'type': 'text', 'text': first + ' ' + second}], '2026-10-19T10:00:00Z'),
            record('assistant', [{'type': 'text', 'text': first}], '2026-10-19T11:00:00Z')),
            {'111': iso('2026-10-19T11:00:00Z'), '222': iso('2026-10-19T10:00:00Z')})

    def test_tickets_skip_other_projects(self):
        self.assertEqual(self.tickets(record('assistant', [{'type': 'text', 'text':
            'https://app.asana.com/0/555/444 https://app.asana.com/1/9/task/666'}])),
            {'666': iso('2026-10-19T10:09:00Z')})

    def test_tickets_come_from_asana_tool_inputs_only(self):
        self.assertEqual(set(self.tickets(
            assistant_tool_use('mcp__claude_ai_Asana__get_task', {'task_id': '1'}),
            assistant_tool_use('mcp__claude_ai_Asana__update_tasks', {'tasks': [{'task': '2'}, '3']}),
            assistant_tool_use('mcp__claude_ai_Asana__add_comment', {'task_gid': 4}),
            assistant_tool_use('Bash', {'task_id': '5'}),
            assistant_tool_use('mcp__claude_ai_Asana__get_task', {'task_id': 'abc'}))),
            {'1', '2', '3', '4'})

    def test_tickets_before_the_tail_are_found_but_other_facts_stay_tail_bound(self):
        path = Path(self.tmp.name) / 'long.jsonl'
        lines = [record('user', 'Purpose'),
                 assistant_tool_use('mcp__claude_ai_Asana__add_comment', {'task_id': '9'}, '2026-10-19T10:01:00Z'),
                 record('assistant', [{'type': 'text', 'text': 'early words'}], '2026-10-19T10:02:00Z')]
        lines += [record('assistant', [{'type': 'text', 'text': 'x' * 200}], '2026-10-19T10:03:00Z')] * 20
        path.write_text(''.join(json.dumps(r) + '\n' for r in lines), encoding='utf-8')
        with patch('fleetmap.transcript.TAIL_BYTES', 1000):
            facts = read_transcript(path)
        self.assertEqual(facts.ticket_gids, {'9': iso('2026-10-19T10:01:00Z')})
        self.assertEqual(facts.last_said, 'x' * 200)
        self.assertNotIn('early words', [m[1] for m in facts.moves])

    def test_first_read_extracts_all_fields(self):
        f = read_transcript(FIX)
        self.assertEqual(f.title, 'Handoff scheduling run')
        self.assertEqual(f.purpose, 'Review PR 6869 under run 20261007')
        self.assertEqual(f.doing, 'SendMessage: PR Review')
        self.assertEqual(f.last_said, 'Review complete. The checks passed.')
        self.assertEqual(f.you_at, iso('2026-10-19T10:00:00Z'))
        self.assertEqual(f.it_at, iso('2026-10-19T10:08:00Z'))
        self.assertEqual(f.outbound, [(iso('2026-10-19T10:06:00Z'), 'PR Review')])
        self.assertEqual(f.inbound, [(iso('2026-10-19T10:07:00Z'), 'uds:/tmp/cc-socks/19452.sock')])
        self.assertEqual(len(f.moves), 4)
        self.assertEqual([label for _, label in f.moves], [
            'said: Review complete. The checks passed.', 'SendMessage: PR Review',
            'Bash: Run gate:ratchet', 'said: I will review the PR and run its checks.'])
        self.assertEqual(f.offset, FIX.stat().st_size)

    def test_meta_peer_record_is_not_hassan(self):
        self.assertFalse(is_hassan_prompt(record('user', 'x', isMeta=True, turnOrigin='peer')))

    def test_tool_result_updates_activity_but_human_text_does_not(self):
        first = read_transcript(self.copy)
        append_line(self.copy, record('user', [
            {'type': 'tool_result', 'content': 'Completed'},
        ], '2026-10-19T10:10:00Z'))
        append_line(self.copy, record('user', 'Follow up', '2026-10-19T10:11:00Z'))
        for prev in (None, first):
            with self.subTest(incremental=prev is not None):
                facts = read_transcript(self.copy, prev)
                self.assertEqual(facts.it_at, iso('2026-10-19T10:10:00Z'))
                self.assertEqual(facts.you_at, iso('2026-10-19T10:11:00Z'))
                self.assertEqual(facts.moves, first.moves)
                self.assertEqual(facts.doing, first.doing)
                self.assertEqual(facts.last_said, first.last_said)
        self.assertEqual(first.it_at, iso('2026-10-19T10:08:00Z'))

    def test_hassan_prompt_rules(self):
        for origin in (None, 'human'):
            with self.subTest(origin=origin):
                self.assertTrue(is_hassan_prompt(record('user', 'x', turnOrigin=origin)))
                self.assertTrue(is_hassan_prompt(record('user', [{'type': 'text', 'text': 'x'}], turnOrigin=origin)))
        for value in (record('assistant', 'x'), record('user', 'x', isMeta=True),
                      record('user', 'x', turnOrigin='peer'),
                      record('user', 'x', turnOrigin='task_notification'),
                      record('user', 'x', turnOrigin='scheduled'),
                      record('user', [{'type': 'tool_result', 'content': 'x'}, {'type': 'text', 'text': 'x'}]),
                      record('user', [{'type': 'thinking', 'thinking': 'x'}]), {}):
            with self.subTest(value=value):
                self.assertFalse(is_hassan_prompt(value))

    def test_incremental_read_only_parses_appended_bytes(self):
        first = read_transcript(self.copy)
        append_line(self.copy, assistant_tool_use('Read', {'file_path': '/a'}))
        real_open = builtins.open
        reads = []
        with patch('builtins.open', side_effect=lambda *a, **kw: ObservedFile(real_open(*a, **kw), reads)):
            second = read_transcript(self.copy, first)
        self.assertTrue(reads)
        self.assertTrue(all(offset >= first.offset for offset, _ in reads))
        self.assertEqual(sum(size for _, size in reads), self.copy.stat().st_size - first.offset)
        self.assertEqual(second.doing, 'Read: /a')
        self.assertEqual(second.purpose, first.purpose)
        self.assertEqual(second.title, first.title)
        self.assertGreater(second.offset, first.offset)
        self.assertEqual(first.offset, FIX.stat().st_size)
        self.assertEqual(first.outbound, second.outbound)
        self.assertEqual(first.inbound, second.inbound)

    def test_partial_trailing_line_keeps_offset_at_last_newline(self):
        first = read_transcript(self.copy)
        with open(self.copy, 'ab') as fh:
            fh.write(b'{"type":"assistant","mess')
        second = read_transcript(self.copy, first)
        self.assertEqual(second.offset, first.offset)
        self.assertEqual(second.doing, first.doing)
        with open(self.copy, 'ab') as fh:
            fh.write(b'age":{"content":"Completed later"},"timestamp":"2026-10-19T10:10:00Z"}\n')
        third = read_transcript(self.copy, second)
        self.assertEqual(third.last_said, 'Completed later')
        self.assertEqual(third.offset, self.copy.stat().st_size)
        self.assertEqual(sum(label == 'said: Completed later' for _, label in third.moves), 1)

    def test_large_first_open_still_finds_purpose(self):
        self.copy.write_bytes(b'')
        append_line(self.copy, {'type': 'ai-title', 'aiTitle': 'Handoff scheduling run'})
        append_line(self.copy, record('user', 'Review PR 6869 under run 20261007', '2026-10-19T10:00:00Z'))
        append_line(self.copy, record('user', [{'type': 'tool_result', 'content': 'x' * (6 * 1024 * 1024)}]))
        append_line(self.copy, assistant_tool_use('Read', {'file_path': '/tail'}))
        f = read_transcript(self.copy, treat_dispatch_prompt_as_hassan=False)
        self.assertEqual(f.purpose, 'Review PR 6869 under run 20261007')
        self.assertEqual(f.title, 'Handoff scheduling run')
        self.assertEqual(f.doing, 'Read: /tail')
        self.assertEqual(f.moves, [(iso('2026-10-19T10:09:00Z'), 'Read: /tail')])
        self.assertIsNone(f.you_at)
        self.assertEqual(f.offset, self.copy.stat().st_size)

    def test_initial_tail_preserves_a_line_exactly_at_its_boundary(self):
        self.copy.write_bytes(b'')
        append_line(self.copy, record('user', 'Purpose'))
        with open(self.copy, 'ab') as fh:
            fh.write(b'x' * (5 * 1024 * 1024) + b'\n')
            line = json.dumps(assistant_tool_use('Read', {'file_path': '/boundary'})).encode() + b'\n'
            fh.write(line + b'\n' * (4 * 1024 * 1024 - len(line)))
        f = read_transcript(self.copy)
        self.assertEqual(f.doing, 'Read: /boundary')
        self.assertEqual(f.offset, self.copy.stat().st_size)

    def test_initial_read_does_not_consume_a_partial_prompt(self):
        line = json.dumps(record('user', 'Pending purpose')).encode()
        self.copy.write_bytes(line)
        first = read_transcript(self.copy, treat_dispatch_prompt_as_hassan=False)
        self.assertIsNone(first.purpose)
        self.assertEqual(first.offset, 0)
        with open(self.copy, 'ab') as fh:
            fh.write(b'\n')
        second = read_transcript(self.copy, first, treat_dispatch_prompt_as_hassan=False)
        self.assertEqual(second.purpose, 'Pending purpose')
        self.assertIsNone(second.you_at)

    def test_dispatch_prompt_is_ignored_only_for_you_age(self):
        first = read_transcript(self.copy, treat_dispatch_prompt_as_hassan=False)
        self.assertIsNone(first.you_at)
        self.assertEqual(first.purpose, 'Review PR 6869 under run 20261007')
        append_line(self.copy, record('user', 'Follow up', '2026-10-19T10:10:00Z'))
        second = read_transcript(self.copy, first, treat_dispatch_prompt_as_hassan=False)
        self.assertEqual(second.you_at, iso('2026-10-19T10:10:00Z'))
        self.assertEqual(second.purpose, first.purpose)
        self.assertIsNone(first.you_at)

    def test_human_prompt_beginning_with_angle_bracket_is_purpose(self):
        self.copy.write_bytes(b'')
        prompt = '<request>Review this PR</request>'
        append_line(self.copy, record('user', prompt))
        first = read_transcript(self.copy)
        self.assertEqual(first.purpose, prompt)
        self.assertEqual(first.you_at, iso('2026-10-19T10:09:00Z'))
        first_worker = read_transcript(self.copy, treat_dispatch_prompt_as_hassan=False)
        self.assertEqual(first_worker.purpose, prompt)
        self.assertIsNone(first_worker.you_at)
        append_line(self.copy, record('user', 'Follow up', '2026-10-19T10:10:00Z'))
        second = read_transcript(self.copy, first_worker, treat_dispatch_prompt_as_hassan=False)
        self.assertEqual(second.purpose, prompt)
        self.assertEqual(second.you_at, iso('2026-10-19T10:10:00Z'))

    def test_empty_transcript_can_be_followed_with_dispatch_policy(self):
        self.copy.write_bytes(b'')
        first = read_transcript(self.copy, treat_dispatch_prompt_as_hassan=False)
        self.assertEqual(first, TranscriptFacts())
        append_line(self.copy, record('user', 'Dispatch'))
        second = read_transcript(self.copy, first, treat_dispatch_prompt_as_hassan=False)
        self.assertEqual(second.purpose, 'Dispatch')
        self.assertIsNone(second.you_at)

    def test_malformed_records_do_not_hide_later_valid_records(self):
        with open(self.copy, 'ab') as fh:
            fh.write(b'not json\n[]\nnull\n\xff\n')
        for value in ({'type': 'assistant', 'message': None},
                      record('assistant', [None, {'type': 'tool_use', 'input': None}]),
                      record('assistant', 'Bad time', 'invalid')):
            append_line(self.copy, value)
        append_line(self.copy, assistant_tool_use('Read', {'file_path': '/valid'}))
        f = read_transcript(self.copy)
        self.assertEqual(f.doing, 'Read: /valid')
        self.assertEqual(f.offset, self.copy.stat().st_size)

    def test_tool_argument_priority_and_truncation(self):
        for inputs, expected in (({'description': 'Explain', 'to': 'target'}, 'Explain'),
                                 ({'to': 'target', 'file_path': '/a'}, 'target'),
                                 ({'file_path': '/a', 'command': 'pwd'}, '/a'),
                                 ({'command': 'pwd', 'pattern': 'x'}, 'pwd'),
                                 ({'pattern': 'x' * 80}, 'x' * 60),
                                 ({'description': '', 'command': 'pwd'}, '')):
            with self.subTest(inputs=inputs):
                self.copy.write_bytes(b'')
                append_line(self.copy, assistant_tool_use('Tool', inputs))
                self.assertEqual(read_transcript(self.copy).doing, 'Tool: ' + expected)

    def test_text_only_session_and_recent_moves(self):
        self.copy.write_bytes(b'')
        for minute in range(7):
            append_line(self.copy, record('assistant', str(minute) * 80, f'2026-10-19T10:0{minute}:00Z'))
        f = read_transcript(self.copy)
        self.assertEqual(f.doing, '6' * 60)
        self.assertEqual(f.last_said, '6' * 80)
        self.assertEqual([label for _, label in f.moves], ['said: ' + str(n) * 60 for n in (6, 5, 4, 3, 2)])

    def test_multibyte_partial_line_and_noop_reads(self):
        first = read_transcript(self.copy)
        line = json.dumps(record('assistant', 'Café ☕'), ensure_ascii=False).encode('utf-8')
        split = line.index('☕'.encode('utf-8')) + 1
        with open(self.copy, 'ab') as fh:
            fh.write(line[:split])
        partial = read_transcript(self.copy, first)
        self.assertEqual(partial.offset, first.offset)
        with open(self.copy, 'ab') as fh:
            fh.write(line[split:] + b'\n')
        complete = read_transcript(self.copy, partial)
        self.assertEqual(complete.last_said, 'Café ☕')
        self.assertEqual(complete.offset, self.copy.stat().st_size)
        self.assertEqual(read_transcript(self.copy, complete), complete)


if __name__ == '__main__':
    unittest.main()
