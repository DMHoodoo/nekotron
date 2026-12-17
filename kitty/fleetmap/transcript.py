from __future__ import annotations

"""Read session facts from a transcript without rescanning consumed bytes."""
from dataclasses import dataclass, field, replace
from datetime import datetime
import json
import os
import re

from .asana import BOARDS

TAIL_BYTES = 4 * 1024 * 1024
TICKET_PROJECT = '1211444894509484'
_ASANA_URL = re.compile(r'https://app\.asana\.com/[^\s)"\'<>\]\\]+')
_CROSS_SESSION = re.compile(r'''<cross-session-message\b[^>]*?\sfrom\s*=\s*(["'])(.*?)\1''')


@dataclass
class TranscriptFacts:
    title: str | None = None
    purpose: str | None = None
    doing: str | None = None
    last_said: str | None = None
    you_at: float | None = None
    it_at: float | None = None
    moves: list[tuple[float, str]] = field(default_factory=list)
    outbound: list[tuple[float, str]] = field(default_factory=list)
    inbound: list[tuple[float, str]] = field(default_factory=list)
    ticket_gids: dict[str, float] = field(default_factory=dict)
    offset: int = 0
    # These flags survive tail gaps and polls, including files with no purpose yet.
    _human_prompt_seen: bool = field(default=False, repr=False)
    _has_tool: bool = field(default=False, repr=False)

    @classmethod
    def empty(cls):
        return cls()


def _content(record):
    message = record.get('message')
    return message.get('content') if isinstance(message, dict) else None


def _text(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return '\n'.join(block['text'] for block in content
                         if isinstance(block, dict) and block.get('type') == 'text'
                         and isinstance(block.get('text'), str))
    return ''


def is_hassan_prompt(record: dict) -> bool:
    """Recognize human text, including wrappers but excluding tool results."""
    if (record.get('type') != 'user' or record.get('isMeta')
            or record.get('turnOrigin') not in (None, 'human')):
        return False
    content = _content(record)
    if (isinstance(content, list) and content and isinstance(content[0], dict)
            and content[0].get('type') == 'tool_result'):
        return False
    return bool(_text(content))


def _epoch(record):
    timestamp = record.get('timestamp')
    if not isinstance(timestamp, str):
        return None
    try:
        return datetime.fromisoformat(timestamp.replace('Z', '+00:00')).timestamp()
    except (ValueError, OverflowError, OSError):
        return None


def _move(facts, epoch, label):
    facts.moves.insert(0, (epoch, label))
    facts.moves.sort(key=lambda move: move[0], reverse=True)
    del facts.moves[5:]


def _ticket_gid(url):
    """Task gid from an Asana URL, or None for a project outside Ticket Triage and FDE - Sales or a non-task URL."""
    match = (re.search(r'/0/(\d+)/(\d+)', url)
             or re.search(r'(?:/project/(\d+))?/task/(\d+)', url))
    if match is None or match.group(1) not in (None, *BOARDS):
        return None
    return match.group(2)


_TASK_KEYS = ('task_id', 'task', 'task_gid')


def _tool_gids(inputs):
    """Task gids named in an Asana tool call's input."""
    values = [inputs.get(key) for key in _TASK_KEYS]
    for item in inputs.get('tasks') if isinstance(inputs.get('tasks'), list) else []:
        values += [item.get(key) for key in _TASK_KEYS] if isinstance(item, dict) else [item]
    return [str(value) for value in values if isinstance(value, (str, int)) and str(value).isdigit()]


def _touch(facts, gid, epoch):
    if gid and epoch > facts.ticket_gids.get(gid, 0):
        facts.ticket_gids[gid] = epoch


def _consume(line, facts, treat_dispatch_prompt_as_hassan, tickets_only=False):
    if not line.strip():
        return
    try:
        record = json.loads(line)
    except (ValueError, UnicodeDecodeError):
        return
    if not isinstance(record, dict):
        return
    kind = record.get('type')
    if tickets_only and kind != 'assistant':
        return
    if kind == 'ai-title' and isinstance(record.get('aiTitle'), str):
        facts.title = record['aiTitle']
    content = _content(record)
    text = _text(content)
    epoch = _epoch(record)
    if is_hassan_prompt(record):
        first = not facts._human_prompt_seen
        facts._human_prompt_seen = True
        if facts.purpose is None:
            facts.purpose = text
        if epoch is not None and (treat_dispatch_prompt_as_hassan or not first):
            facts.you_at = max(facts.you_at, epoch) if facts.you_at is not None else epoch
    if epoch is None:
        return
    if kind == 'user':
        for match in _CROSS_SESSION.finditer(text):
            facts.inbound.append((epoch, match.group(2)))
    tool_result = kind == 'user' and isinstance(content, list) and any(
        isinstance(block, dict) and block.get('type') == 'tool_result' for block in content)
    if (kind == 'assistant' or tool_result) and not tickets_only:
        facts.it_at = max(facts.it_at, epoch) if facts.it_at is not None else epoch
    if kind != 'assistant':
        return
    blocks = [{'type': 'text', 'text': content}] if isinstance(content, str) else content
    if not isinstance(blocks, list):
        return
    for block in blocks:
        if not isinstance(block, dict):
            continue
        if block.get('type') == 'text' and isinstance(block.get('text'), str):
            text = block['text']
            if not text:
                continue
            for url in _ASANA_URL.findall(text):
                _touch(facts, _ticket_gid(url), epoch)
            if tickets_only:
                continue
            facts.last_said = text
            if not facts._has_tool:
                facts.doing = text[:60]
            _move(facts, epoch, 'said: ' + text[:60])
        elif block.get('type') == 'tool_use' and isinstance(block.get('name'), str):
            inputs = block.get('input')
            if not isinstance(inputs, dict):
                continue
            argument = next((inputs[key] for key in
                             ('description', 'to', 'file_path', 'command', 'pattern')
                             if key in inputs), '')
            label = block['name'] + ': ' + str(argument)[:60]
            if 'Asana' in block['name']:
                gids = set(_tool_gids(inputs))
                # A bulk call (re-parent, tag) names many tasks and works on none of them.
                for gid in gids if len(gids) <= 3 else ():
                    _touch(facts, gid, epoch)
            if tickets_only:
                continue
            facts.doing = label
            facts._has_tool = True
            _move(facts, epoch, label)
            if block['name'] == 'SendMessage' and isinstance(inputs.get('to'), str):
                facts.outbound.append((epoch, inputs['to']))


def read_transcript(path: str, prev: TranscriptFacts | None = None, *,
                    treat_dispatch_prompt_as_hassan: bool = True) -> TranscriptFacts:
    """Scan through the first purpose, then the tail; later polls read new bytes.

    Only complete newline-terminated records advance the byte offset. Initial
    reads omit the middle of large files after finding purpose, so activity and
    message edges in that gap are intentionally absent. Keep the dispatch policy
    unchanged when passing a previous result. The previous result is not mutated.
    """
    facts = (TranscriptFacts.empty() if prev is None else
             replace(prev, moves=list(prev.moves), outbound=list(prev.outbound),
                     inbound=list(prev.inbound),
                     ticket_gids=dict(prev.ticket_gids)))
    with open(path, 'rb') as fh:
        size = os.fstat(fh.fileno()).st_size
        if prev is None:
            while facts.purpose is None and fh.tell() < size:
                line = fh.readline(size - fh.tell())
                if not line.endswith(b'\n'):
                    return facts
                _consume(line, facts, treat_dispatch_prompt_as_hassan)
                facts.offset = fh.tell()
            start = max(facts.offset, size - TAIL_BYTES)
        else:
            start = facts.offset
        # Read one preceding byte only on an initial tail jump to determine
        # whether its first line is whole. Incremental reads start at the offset.
        skip_fragment = False
        if start > facts.offset:
            fh.seek(start - 1)
            skip_fragment = fh.read(1) != b'\n'
        if start > facts.offset:
            # shortcut: skipped bytes yield tickets only, so other facts stay tail-bound.
            fh.seek(facts.offset)
            while fh.tell() < start:
                line = fh.readline()
                if b'Asana' in line or b'asana.com' in line:
                    _consume(line, facts, treat_dispatch_prompt_as_hassan, tickets_only=True)
        fh.seek(start)
        data = fh.read(max(0, size - start))
        end = data.rfind(b'\n')
        if end < 0:
            return facts
        lines = data[:end].split(b'\n')
        if skip_fragment:
            lines = lines[1:]
        for line in lines:
            _consume(line, facts, treat_dispatch_prompt_as_hassan)
        facts.offset = start + end + 1
    return facts
