from __future__ import annotations

"""Check the standalone fleet map page's public integration markers."""
import json
import re
import subprocess
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]

def page_functions(*names):
    source = (ROOT / 'kitty/fleetmap/page.html').read_text()
    functions = []
    for name in names:
        start = re.search(r'^function ' + name + r'\(', source, re.MULTILINE).start()
        first_line = source[start:].splitlines()[0]
        if first_line.endswith('}'):
            functions.append(first_line)
        else:
            functions.append(re.search(r'^function .*?^}', source[start:],
                                       re.MULTILINE | re.DOTALL).group())
    return '\n'.join(functions)

def run_js(source):
    result = subprocess.run(['node', '-e', source], capture_output=True, text=True, timeout=10)
    if result.returncode:
        raise AssertionError(result.stderr)
    return json.loads(result.stdout)

DOM = """
class Element {
  constructor(tag = '') {
    this.tagName = tag; this.children = []; this.textContent = '';
    this.style = {}; this.attributes = {}; this.listeners = {}; this.dataset = {};
  }
  append(...items) { this.children.push(...items); }
  replaceChildren(...items) { this.children = items; }
  setAttribute(name, value) { this.attributes[name] = value; }
  addEventListener(name, action) { this.listeners[name] = action; }
  click() { this.listeners.click?.(); }
  focus() { document.activeElement = this; }
  blur() { if (document.activeElement === this) document.activeElement = null; }
}
function applyRail() {}
const elements = new Map();
const $ = id => { if (!elements.has(id)) elements.set(id, new Element()); return elements.get(id); };
const document = {createElement: tag => new Element(tag), createTextNode: text => String(text),
  createDocumentFragment: () => new Element()};
const text = element => typeof element === 'string' ? element : element.textContent + element.children.map(text).join(' ');
const descendants = element => [element, ...(element.children || []).flatMap(descendants)];
const byClass = (element, name) => descendants(element).filter(child => (child.className || child.attributes?.class || '').split(' ').includes(name));
"""

def run_page_js(source, storage="{}"):
    page = (ROOT / 'kitty/fleetmap/page.html').read_text()
    script = re.search(r'<script>(.*?)</script>', page, re.DOTALL).group(1)
    script = script.replace("const $ = id => document.getElementById(id);", "")
    return run_js(DOM + """
document.createElementNS = (_, tag) => new Element(tag);
document.listeners = {};
document.activeElement = null;
document.addEventListener = (name, action) => { (document.listeners[name] = document.listeners[name] || []).push(action); };
document.dispatch = (name, event) => { event.preventDefault = event.preventDefault || (() => {}); (document.listeners[name] || []).forEach(action => action(event)); };
document.visibilityState = 'hidden';
const location = {search: ''};
const ResizeObserver = class { observe() {} };
$('empty').lastElementChild = new Element('p');
const Option = class extends Element {
  constructor(label, value) { super('option'); this.textContent = label; this.value = value; }
};
""" + f"let localStorage = {storage};\n" + script + source)

class FleetMapPage(unittest.TestCase):

    TABLE_FIXTURE = """
const now = Date.now() / 1000;
const mk = (id, state, extra = {}) => Object.assign({id, title: id, state, kind: 'claude', host: 'local',
  cluster: 'Box', it_at: now - 60, you_at: now - 60, ticket: null}, extra);
const load = list => {
  snapshot = {generated_at: now, hosts: [{name: 'local'}, {name: 'laptop2'}], clusters: {}, runs: {},
    edges: [], nodes: list};
  render();
};
const cell = (row, index) => text(row.children[index]);
const body = () => $('sessions-body').children;
"""

    TICKET_FIXTURE = TABLE_FIXTURE + """
document.querySelectorAll = () => [];
const requests = [];
request = async (path, body) => { requests.push([path, body]); return {ok: true, tokens: {a: 't1'}, text: 'Close it text'}; };
const t = (name, extra = {}) => Object.assign({gid: name, name, url: 'https://app.asana.com/0/1/' + name,
  initiative: 'X', work_type: 'Build', tab: 'Build', section: 'In Progress', completed: false, next: 'Working', kind: 'Other',
  host: 'local', last: now - 60, pr: null, created_at: '2026-12-01T00:00:00Z', sessions: [{id: 'a', title: 'Alpha session'}]}, extra);
const col1 = () => body().map(row => row.children[1] ? cell(row, 1) : text(row.children[0]));
const dataRows = () => body().filter(row => row.className.includes('row'));
const links = row => descendants(row).filter(el => el.tagName === 'a').map(el => [text(el), el.attributes.href]);
const buttons = row => descendants(row).filter(el => el.tagName === 'button').map(text);
const bar = () => $('worktype').children.map(b => [text(b), b.attributes['aria-pressed'], b.className || '']);
"""

    def run_async(self, source):
        return run_page_js(self.TICKET_FIXTURE + '(async () => {' + source + '})().catch(error => { console.error(error); process.exit(1); });')

    def test_rows_group_by_initiative_and_show_next_ticket_section_session_pr_last(self):
        output = run_page_js(self.TICKET_FIXTURE + """
load([mk('a', 'working'), mk('b', 'working'), mk('idle', 'idle'), mk('sub', 'working', {kind: 'subagent'})]);
snapshot.tickets = [t('Zed', {initiative: 'Zeta', next: 'Reply'}), t('Old', {initiative: 'Alpha', last: now - 600}),
  t('New', {initiative: 'Alpha', next: 'Close out', section: 'Merged to Master', last: null,
    sessions: [{id: 'b', title: 'Beta'}, {id: 'a', title: 'Alpha session'}, {id: 'c', title: 'Gamma'}],
    pr: {number: 42, state: 'OPEN', checks: 'pass', url: 'https://github.com/TuleInc/nekotron/pull/42'}}),
  t('Bare', {initiative: null, next: 'Start', sessions: [], last: null})];
render();
console.log(JSON.stringify({col1: col1(), cells: [0, 2, 3, 4, 5].map(i => cell(body()[1], i)),
  bare: [0, 3, 5].map(i => cell(body()[6], i)), links: links(body()[1]),
  ticketless: $('no-ticket-list').children.map(text), summary: $('no-ticket-summary').textContent,
  status: text($('status'))}));
""")
        self.assertEqual(output['col1'], ['Alpha (2)', 'Old', 'New', 'Zeta (1)', 'Zed', 'No initiative (1)', 'Bare'])
        self.assertEqual(output['cells'][0], 'Working')
        self.assertEqual(output['bare'], ['Start', '', ''])
        self.assertEqual(output['links'], [['Old', 'https://app.asana.com/0/1/Old']])
        self.assertEqual((output['ticketless'], output['summary']), (['idle'], 'Sessions without a ticket (1)'))
        self.assertTrue(output['status'].startswith('4 tickets · 2 working'))

    def test_tabs_count_rows_amber_when_an_action_waits_and_remember_the_choice(self):
        fixture = self.TICKET_FIXTURE + """
load([mk('a', 'working')]);
snapshot.tickets = [t('b1'), t('b2', {next: 'Reply'}), t('b3', {next: 'Close out'}), t('s1', {tab: 'Support', work_type: 'Support', kind: 'New', next: 'Start'}),
  t('s2', {tab: 'Support', work_type: 'Support', kind: 'Pay'}), t('l1', {tab: 'Lead', work_type: 'Lead'}),
  t('n1', {tab: 'Not set', work_type: null}), t('back', {section: 'Backlog', next: 'Start'})];
render();
"""
        output = run_page_js(fixture + """
const initial = bar();
$('worktype').children[0].click();
const filtered = [bar()[0], col1(), localStorage['fleetmap.worktype']];
$('worktype').children[4].click();
console.log(JSON.stringify({initial, filtered, all: body().length, saved: localStorage['fleetmap.worktype']}));
""")
        self.assertEqual(output['initial'], [
            ['Build 3 · 2 need you', 'false', 'amber'], ['Support 2 · 1 new', 'false', 'amber'],
            ['Maintain 0', 'false', ''], ['Lead 1', 'false', ''], ['All 7 · 2 need you', 'true', 'amber'],
            ['Not set 1', 'false', ''], ['Standup 7 · 2 need you', 'false', 'amber']])
        self.assertEqual(output['filtered'][:2], [['Build 3 · 2 need you', 'true', 'amber'], ['X (3)', 'b1', 'b2', 'b3']])
        self.assertEqual((output['filtered'][2], output['all'], output['saved']), ('Build', 8, ''))
        self.assertEqual(run_page_js(fixture + """
console.log(JSON.stringify([bar()[1][1], bar()[4][1]]));
""", storage="{'fleetmap.worktype': 'Support'}"), ['true', 'false'])

    def test_standup_tab_groups_by_section_sorts_by_work_type_and_shows_fields(self):
        output = run_page_js(self.TICKET_FIXTURE + """
load([mk('a', 'attention')]);
const s = (name, section, work_type, extra = {}) => t(name, Object.assign({section, work_type, priority: 'High', days_open: 3, waiting_on: 'Samad'}, extra));
snapshot.tickets = [s('pr1', 'Pending Review', 'Build'), s('ip-lead', 'In Progress', 'Lead'), s('ip-build', 'In Progress', 'Build', {sessions: []}),
  s('ip-support', 'In Progress', 'Support'), s('bl', 'Blocked', 'Maintain'), s('mm', 'Merged to Master', 'Build'),
  s('done', 'In Progress', 'Build', {completed: true}), s('assigned', 'Assigned', 'Build'), s('empty', 'In Progress', 'Build', {days_open: null, sessions: []})];
workType = 'Standup'; render();
console.log(JSON.stringify({col0: body().map(row => text(row.children[0])), row: dataRows()[1].children.map(text),
  head: $('sessions-head').children.map(text), tab: bar().pop()}));
""")
        self.assertEqual(output['col0'], ['Blocked (1)', 'bl', 'In Progress (4)', 'ip-build', 'empty', 'ip-support', 'ip-lead',
                                          'Pending Review (1)', 'pr1', 'Merged to Master (1)', 'mm'])
        self.assertEqual(output['row'], ['ip-build', 'Build', 'High', '3', 'Samad', 'No session'])
        self.assertEqual(output['head'], ['Ticket', 'Work type', 'Priority', 'Days open', 'Waiting on', 'Session'])
        self.assertEqual(output['tab'], ['Standup 7', 'true', ''])

    def test_support_tab_groups_by_kind_with_new_first_and_oldest_first(self):
        output = run_page_js(self.TICKET_FIXTURE + """
load([mk('a', 'working')]);
const s = (name, kind, created_at) => t(name, {tab: 'Support', work_type: 'Support', kind, created_at, sessions: []});
snapshot.tickets = [s('o1', 'Other', '2026-12-03'), s('p2', 'Pay', '2026-12-05'), s('p1', 'Pay', '2026-12-02'),
  s('n1', 'New', '2026-12-09'), s('a1', 'Access', '2026-12-01'), s('l1', 'Lead & data', '2026-12-01'), s('h1', 'Handoff booking', '2026-12-01'), t('build')];
workType = 'Support'; render();
console.log(JSON.stringify(col1()));
""")
        self.assertEqual(output, ['New (1)', 'n1', 'Pay (2)', 'p1', 'p2', 'Handoff booking (1)', 'h1', 'Lead & data (1)', 'l1',
                                  'Access (1)', 'a1', 'Other (1)', 'o1'])

    def test_backlog_tickets_collapse_into_one_line_and_search_finds_them(self):
        output = run_page_js(self.TICKET_FIXTURE + """
load([mk('a', 'working')]);
snapshot.tickets = [t('today'), t('b1', {section: 'Backlog', next: 'Start'}), t('b2', {section: 'Backlog', next: 'Start'})];
snapshot.tickets_loading = 1;
render();
const before = [col1(), $('backlog-toggle').textContent, $('tickets-loading').hidden, bar()[0][0]];
$('backlog-toggle').click();
const after = [col1(), $('backlog-toggle').textContent];
$('backlog-toggle').click();
$('search').value = 'b2'; $('search').listeners.input({target: $('search')});
console.log(JSON.stringify({before, after, searched: col1()}));
""")
        self.assertEqual(output['before'], [['X (1)', 'today'], '2 backlog tickets', False, 'Build 1'])
        self.assertEqual(output['after'], [['X (3)', 'today', 'b1', 'b2'], 'Hide backlog tickets'])
        self.assertEqual(output['searched'], ['X (1)', 'b2'])

    def test_row_buttons_follow_the_next_action_and_the_group(self):
        output = run_page_js(self.TICKET_FIXTURE + """
load([mk('a', 'working')]);
snapshot.tickets = [t('working'), t('stalled', {next: 'Stalled'}), t('done', {next: 'Close out', section: 'Closed'}),
  t('new', {tab: 'Support', work_type: null, kind: 'New', next: 'Start', sessions: []}),
  t('merged new', {tab: 'Support', kind: 'New', next: 'Close out', sessions: []})];
render();
console.log(JSON.stringify(dataRows().map(row => [cell(row, 1), buttons(row)])));
""")
        self.assertEqual(output, [
            ['working', ['Alpha session', 'Open', 'Send', 'Send to Chief']],
            ['stalled', ['Alpha session', 'Open', 'Send', 'Peek', 'Send to Chief']],
            ['done', ['Alpha session', 'Open', 'Send', 'Send to Chief', 'Close out']], ['new', ['Start', 'Follow up', 'Take', 'Close']],
            ['merged new', ['Follow up', 'Close out', 'Take']]])

    def test_support_row_shows_kits_status_and_follow_up_posts_the_token(self):
        output = self.run_async("""
$('overlay').showModal = () => { $('overlay').open = true; };
$('overlay').close = () => { $('overlay').open = false; };
$('send-text').focus = () => {}; $('cancel-overlay').focus = () => {};
request = async (path, body) => { requests.push([path, body]); return {ok: true, token: 'ft', text: 'Follow text'}; };
load([mk('a', 'working')]);
snapshot.tickets = [t('help', {tab: 'Support', work_type: 'Support', kit: 'awaiting-approval'}), t('build')];
render();
const row = name => dataRows().find(r => cell(r, 1) === name);
const kit = descendants(row('help')).map(text).some(item => item === 'Kit: awaiting-approval');
const has = name => descendants(row(name)).some(el => el.tagName === 'button' && text(el) === 'Follow up');
descendants(row('help')).find(el => el.tagName === 'button' && text(el) === 'Follow up').click();
await new Promise(done => setTimeout(done, 10));
$('confirm-close').click();
await new Promise(done => setTimeout(done, 10));
console.log(JSON.stringify({kit, has: [has('help'), has('build')], requests}));
""")
        self.assertEqual(output['kit'], True)
        self.assertEqual(output['has'], [True, False])
        self.assertEqual(output['requests'], [['/api/confirm-followup?gid=help', None],
                                              ['/api/ticket', {'gid': 'help', 'op': 'followup', 'token': 'ft'}]])

    def test_send_to_chief_shows_on_build_and_maintain_rows_and_posts_the_token(self):
        output = self.run_async("""
$('overlay').showModal = () => { $('overlay').open = true; };
$('overlay').close = () => { $('overlay').open = false; };
$('send-text').focus = () => {}; $('cancel-overlay').focus = () => {};
request = async (path, body) => { requests.push([path, body]); return {ok: true, token: 'ct', text: 'Chief text'}; };
load([mk('a', 'working')]);
snapshot.tickets = [t('build'), t('fix', {tab: 'Maintain'}), t('help', {tab: 'Support'}), t('lead', {tab: 'Lead'}),
  t('shipped', {completed: true})];
render();
const row = name => dataRows().find(r => cell(r, 1) === name);
const has = name => descendants(row(name)).some(el => el.tagName === 'button' && text(el) === 'Send to Chief');
descendants(row('fix')).find(el => el.tagName === 'button' && text(el) === 'Send to Chief').click();
await new Promise(done => setTimeout(done, 10));
$('confirm-close').click();
await new Promise(done => setTimeout(done, 10));
console.log(JSON.stringify({has: ['build', 'fix', 'help', 'lead'].map(has), requests}));
""")
        self.assertEqual(output['has'], [True, True, False, False])
        self.assertEqual(output['requests'], [['/api/confirm-chief?gid=fix', None],
                                              ['/api/ticket', {'gid': 'fix', 'op': 'chief', 'token': 'ct'}]])

    def test_section_and_work_type_lists_post_and_a_failure_shows_on_the_row_only(self):
        output = self.run_async("""
load([mk('a', 'working')]);
snapshot.tickets = [t('one', {work_type: null, tab: 'Not set'}), t('two', {work_type: null, tab: 'Not set'})];
render();
const picks = row => descendants(row).filter(el => el.tagName === 'select');
const first = dataRows().find(row => cell(row, 1) === 'one');
picks(first)[0].value = 'Closed'; picks(first)[0].listeners.change();
picks(first)[1].value = 'Lead'; picks(first)[1].listeners.change();
await new Promise(done => setTimeout(done, 10));
const afterOk = [requests.slice(), cell(dataRows().find(row => cell(row, 1) === 'one'), 6)];
request = async () => { throw new Error('The task is assigned to someone else'); };
const second = dataRows().find(row => cell(row, 1) === 'two');
picks(second)[1].value = 'Support'; picks(second)[1].listeners.change();
await new Promise(done => setTimeout(done, 10));
const rows = dataRows().filter(row => ['one', 'two'].includes(cell(row, 1)));
console.log(JSON.stringify({afterOk, bad: rows.map(row => cell(row, 6)), picks: picks(first).length}));
""")
        self.assertEqual(output['afterOk'][0], [['/api/ticket', {'gid': 'one', 'op': 'section', 'value': 'Closed'}],
                                                ['/api/ticket', {'gid': 'one', 'op': 'worktype', 'value': 'Lead'}]])
        self.assertIn('Saved', output['afterOk'][1])
        self.assertEqual([('assigned to someone else' in cell) for cell in output['bad']], [False, True])

    def test_close_out_asks_to_confirm_then_posts_the_tokens_and_take_posts_at_once(self):
        output = self.run_async("""
$('overlay').showModal = () => { $('overlay').open = true; };
$('overlay').close = () => { $('overlay').open = false; };
$('send-text').focus = () => {}; $('cancel-overlay').focus = () => {};
load([mk('a', 'working')]);
snapshot.tickets = [t('done', {next: 'Close out', section: 'Closed'}), t('new', {tab: 'Support', kind: 'New', next: 'Start', sessions: []})];
render();
const press = (name, label) => descendants(dataRows().find(row => cell(row, 1) === name)).find(el => el.tagName === 'button' && text(el) === label).click();
press('done', 'Close out');
await new Promise(done => setTimeout(done, 10));
const confirm = [requests.slice(), $('overlay-text').textContent, $('confirm-close').hidden, $('overlay-title').textContent];
$('confirm-close').click();
await new Promise(done => setTimeout(done, 10));
press('new', 'Take');
await new Promise(done => setTimeout(done, 10));
console.log(JSON.stringify({confirm, requests, open: $('overlay').open}));
""")
        self.assertEqual(output['confirm'], [[['/api/confirm-ticket?gid=done', None]], 'Close it text', False, 'Close out: done?'])
        self.assertEqual(output['requests'][1:], [['/api/ticket', {'gid': 'done', 'op': 'close', 'tokens': {'a': 't1'}}],
                                                  ['/api/ticket', {'gid': 'new', 'op': 'take'}]])
        self.assertFalse(output['open'])

    def test_needs_you_lists_waiting_and_stalled_sessions_with_a_work_type_tag(self):
        output = self.run_async("""
load([mk('a', 'attention'), mk('b', 'working', {stalled: true, activity_changed_at: now - 840}), mk('c', 'working'), mk('d', 'attention')]);
snapshot.tickets = [t('Pay Ann', {tab: 'Support', sessions: [{id: 'a', title: 'a'}]}), t('Slow', {sessions: [{id: 'b', title: 'b'}]})];
render();
const rows = $('needs').children.slice(1, 4);
const input = descendants(rows[0]).find(el => el.tagName === 'input');
input.value = 'yes'; input.listeners.input();
render();
const send = descendants($('needs').children[1]).find(el => el.tagName === 'button' && text(el) === 'Send');
input.value = 'yes'; send.click();
await new Promise(done => setTimeout(done, 10));
console.log(JSON.stringify({hidden: $('needs').hidden, rows: rows.map(row => row.children.slice(0, 3).map(text)),
  buttons: rows.map(buttons), requests, status: text($('status'))}));
""")
        self.assertFalse(output['hidden'])
        self.assertEqual(output['rows'], [['Support', 'a', 'Pay Ann'], ['Build', 'b', 'Stalled 14m'], ['No ticket', 'd', 'Needs you']])
        self.assertEqual(output['buttons'], [['Send', 'Open'], ['Send', 'Peek', 'Open'], ['Send', 'Open']])
        self.assertEqual(output['requests'], [['/api/action', {'node': 'a', 'action': 'send', 'text': 'yes'}]])
        self.assertIn('3 need you', output['status'])

    def test_needs_you_groups_rows_by_type_with_a_count(self):
        output = run_page_js(self.TICKET_FIXTURE + """
load([mk('a', 'attention')]);
const iso = offset => new Date((now + offset) * 1000).toISOString();
const ask = (type, title, due) => ({type, status: 'awaiting-approval', at: iso(-60), title, ask: 'Ok?', due});
snapshot.kit = {last_run: now, running: false, listener_at: now, every_minutes: 30, others: 0, done: [],
  mine: [ask('reply-owed', 'Travis'), ask('topup', 'Later', iso(7200)), ask('topup', 'Sooner', iso(3600))]};
const shown = () => $('needs').children.filter(el => ['h3', 'div'].includes(el.tagName)).map(el => el.tagName === 'h3' ? text(el) : text(el.children[1]));
render();
const mixed = shown();
snapshot.kit.mine = []; render();
console.log(JSON.stringify([mixed, shown()]));
""")
        self.assertEqual(output, [['Kit asks · 2', 'Sooner', 'Later', 'Slack replies you owe · 1', 'Travis', 'Sessions · 1', 'a'], ['a']])

    def test_a_new_message_shows_first_and_does_not_count_as_yours(self):
        output = run_page_js(self.TICKET_FIXTURE + """
load([mk('a', 'attention')]);
snapshot.kit = {last_run: now, running: false, listener_at: now, every_minutes: 30, others: 0, done: [], mine: [],
  inbox: [{ts: '1.1', title: 'Travis', text: 'Can you move it?', link: 'https://x.slack.com/archives/C1/p11', at: new Date(now * 1000).toISOString(), reading: true}]};
render();
const shown = $('needs').children.map(text).filter(line => !line.startsWith('Kit: ')).slice(0, 3);
descendants($('needs')).find(el => el.tagName === 'button' && text(el) === 'Dismiss').click();
render();
console.log(JSON.stringify([...shown, text($('needs'))]));
""")
        self.assertEqual(output[:2], ['Needs you · 1', 'Just in · 1'])
        for part in ('Travis', 'Can you move it?', 'Open in Slack', 'Kit is checking if this needs you'):
            self.assertIn(part, output[2])
        self.assertNotIn('Can you move it?', output[3])

    def test_search_shows_a_matching_ticket_less_session(self):
        output = run_page_js(self.TABLE_FIXTURE + """
load([mk('quiet one', 'idle'), mk('busy', 'working')]);
$('search').value = 'quiet'; $('search').listeners.input({target: $('search')});
console.log(JSON.stringify($('no-ticket-list').children.map(text)));
""")
        self.assertEqual(output, ['quiet one'])

    def test_header_counts_need_you_from_the_decision_rows(self):
        output = self.run_decision_js("console.log(JSON.stringify(text($('status'))));")
        self.assertIn('1 need you', output)

    def test_needs_you_says_so_when_empty_and_opens_the_decision(self):
        output = self.run_decision_js("""
const shown = [$('needs').hidden, text($('needs'))];
snapshot.decisions = []; render();
console.log(JSON.stringify([shown, text($('needs'))]));
""")
        self.assertFalse(output[0][0])
        for part in ('Needs you · 1', 'Chief', 'Approve the delivery order for slice 2', 'Open'):
            self.assertIn(part, output[0][1])
        self.assertIn('Nothing needs you.', output[1])

    def test_a_question_that_ends_a_finished_turn_waits_until_answered_dismissed_or_two_days_old(self):
        output = run_page_js(self.TICKET_FIXTURE + '''
const ask = 'Done.\\n\\nDo you want me to **close** it?';
load([mk('asks', 'idle', {last_said: ask}), mk('busy', 'working', {last_said: ask}), mk('told', 'idle', {last_said: 'Why?\\n\\nA.\\n\\nB.\\n\\n> Draft: ok?'}), mk('note', 'idle', {last_said: 'Send [it](https://x.co)?\\n\\nNot checked: CI.', it_at: now - 50, you_at: now - 90}),
  mk('url', 'idle', {last_said: 'See https://x.co/?a=1'}), mk('old', 'idle', {last_said: ask, it_at: now - 3 * 86400, you_at: now - 4 * 86400}),
  mk('answered', 'idle', {last_said: ask, you_at: now - 5}), mk('term', 'idle', {kind: 'terminal', last_said: ask})]);
const rows = () => byClass($('needs'), 'need-row').map(row => row.children.slice(1, 3).map(text));
const before = rows();
descendants($('needs')).find(el => el.tagName === 'button' && text(el) === 'Dismiss').click();
const after = rows(), saved = JSON.parse(localStorage['fleetmap.dismissed']);
nodes.get('asks').it_at = now; render();
console.log(JSON.stringify({before, after, saved: Object.keys(saved), again: rows().length}));
''')
        self.assertEqual(output, {'before': [['asks', 'Do you want me to close it?Done.'], ['note', 'Send it?Not checked: CI.']],
                                  'after': [['note', 'Send it?Not checked: CI.']], 'saved': ['asks'], 'again': 2})

    def test_kit_rows_say_the_step_the_time_and_which_ask_is_next(self):
        output = run_page_js(self.TICKET_FIXTURE + self.KIT_FIXTURE + '''
load([]);
snapshot.kit = {running: true, last_run: now, listener_at: now, every_minutes: 30, others: 0, done: [], mine: [ask('one', {working: true}), ask('two', {working: true})],
  run: {started: now - 120, reason: ': Woken by a fleet map answer for thread one', step: 'Read the lead', usual: [65, 160]}};
render(); const first = rows().map(text);
snapshot.kit.run.started = now - 400; render();
console.log(JSON.stringify([...first, text(rows()[0])]));
''')
        self.assertIn('Read the lead\n2m so far · usually 1m to 3m', output[0])
        self.assertIn('Next in line', output[1])
        self.assertIn('longer than usual', output[2])

    def test_the_kit_line_says_what_kit_is_on_and_opens_to_the_queue(self):
        output = run_page_js(self.TICKET_FIXTURE + '''
load([]);
snapshot.kit = {running: true, last_run: now, listener_at: now, every_minutes: 30, others: 0, done: [], mine: [], waiting: ['Your answer: ACME', 'The 30-minute check'],
  run: {started: now - 120, reason: '', on: ['New ticket: Live feed'], step: 'Read the lead', usual: [65, 160]}};
render(); const fold = $('needs').children[1];
console.log(JSON.stringify([text(fold.children[0]), fold.children[1].children.map(text)]));
''')
        self.assertEqual(output, ['Kit: New ticket: Live feed · Read the lead · 2m so far · usually 1m to 3m · 2 next in line',
                                  ['Now: New ticket: Live feed', 'Your answer: ACME', 'The 30-minute check']])

    def test_a_session_row_shows_the_draft_then_the_work_then_the_reply(self):
        output = self.run_async(self.KIT_FIXTURE + '''
const said = 'First.\\n\\nOld part.\\n\\n**Reply:**\\n> Hi Travis\\n\\nEveryone can see it.\\n\\nSend it?';
request = async (path, body) => { posted.push(body); return {ok: true}; };
load([mk('one', 'idle', {last_said: said, it_at: now - 50})]);
const row = () => text(rows()[0]), before = row();
press(rows()[0], 'Details'); const full = row();
const input = descendants($('needs')).find(el => el.tagName === 'input');
input.value = 'what is this?'; input.listeners.input(); press(rows()[0], 'Send'); await tick();
const count = $('view-needs').textContent, sent = row();
load([mk('one', 'idle', {last_said: 'It is the bonus reply.', it_at: now})]);
const reply = row(); press(rows()[0], 'Dismiss');
console.log(JSON.stringify({before, full, posted, count, sent, reply, left: rows().length}));
''')
        for part in ('Send it?', 'Reply:\n> Hi Travis', 'Everyone can see it.'):
            self.assertIn(part, output['before'])
        self.assertNotIn('Old part.', output['before'])
        self.assertIn('Old part.', output['full'])
        self.assertEqual(output['posted'][0]['text'], 'what is this?')
        self.assertEqual(output['count'], 'Needs you 0')
        self.assertIn('The session is working on it', output['sent'])
        for part in ('You: what is this?', 'It is the bonus reply.'):
            self.assertIn(part, output['reply'])
        self.assertEqual(output['left'], 0)

    def test_kit_asks_and_prs_sort_by_due_then_age_and_close_only_asks_fold(self):
        output = run_page_js(self.TICKET_FIXTURE + '''
const iso = seconds => new Date((now + seconds) * 1000).toISOString();
load([]);
snapshot.kit = {last_run: now, running: false, listener_at: now, every_minutes: 30, others: 2, mine: [
  {type: 'data-question', status: 'awaiting-approval', at: iso(-900), due: 'soon', link: 'https://app.asana.com/0/0/1/f'},
  {type: 'handoff-booking', status: 'awaiting-approval', at: iso(-60), title: 'ACME', ask: 'Move it?', rec: 'yes', if_yes: 'moves the meeting', if_no: 'changes nothing', due: iso(3600), link: 'https://glow.slack.com/archives/D1/p1'},
  {type: 'handoff-booking', status: 'needs-info', at: iso(-60), title: 'LATE', ask: 'Move it?', due: iso(-3600), link: null},
  {type: 'topup', status: 'awaiting-approval', at: iso(-60), title: 'Done one', closeOnly: true}]};
snapshot.prs = [{number: 7, title: 'Fix', url: 'https://github.com/o/r/pull/7', repo: 'r', at: iso(-600)}];
render();
const fold = $('needs').children.find(el => el.tagName === 'details');
const rows = $('needs').children.filter(el => el.className === 'need-row');
console.log(JSON.stringify({titles: rows.map(row => text(row.children[1])), first: text(rows[0].children[0]), second: text(rows[1]),
  links: rows.map(row => links(row).map(l => l[0])), fold: text(fold), tab: text($('view-needs'))}));
''')
        self.assertEqual(output['titles'], ['LATE', 'ACME', 'data question', 'r #7'])
        self.assertIn('Expired', output['first'])
        for part in ('Due ', 'Move it?', 'Recommended: yes', 'If yes: moves the meeting', 'If no: changes nothing'):
            self.assertIn(part, output['second'])
        self.assertEqual(output['links'], [[], ['Open in Slack'], ['Open in Asana'], ['Open PR']])
        self.assertIn('1 Kit item only closes a finished ticket', output['fold'])
        self.assertEqual(output['tab'], 'Needs you 4')

    KIT_FIXTURE = """
const ask = (name, extra = {}) => Object.assign({type: 'handoff-booking', status: 'awaiting-approval', thread_ts: name, lead_id: null,
  approval_id: 'D1:' + name, ask: 'Move it?', title: name, at: new Date(now * 1000).toISOString(), link: 'https://glow.slack.com/archives/D1/p1'}, extra);
const posted = [];
request = async (path, body) => { if (body) posted.push([body.thread_ts, body.answer, body.text, body.token]); return body ? {ok: true, woke: body.thread_ts !== 'two'} : {token: 'tok'}; };
const load_kit = (mine, done = []) => { load([]); snapshot.kit = {last_run: now, listener_at: now, every_minutes: 30, others: 0, mine, done}; render(); };
const rows = () => descendants($('needs')).filter(el => el.className === 'need-row');
const press = (row, name) => descendants(row).find(el => el.tagName === 'button' && text(el) === name).click();
const tick = () => new Promise(done => setTimeout(done, 10));
$('needs').querySelectorAll = tag => descendants($('needs')).filter(el => el.tagName === tag);
"""

    def test_kit_row_answers_on_the_map_and_shows_working_then_the_result(self):
        output = self.run_async(self.KIT_FIXTURE + '''
load_kit([ask('one', {override: true, detail: '<b>Full</b> ask', reply: 'You asked: why?\\nKit: no quotes'}), ask('two'), ask('bare', {approval_id: null})]);
const before = rows().map(buttons), reply = text(rows()[0]);
press(rows()[0], 'Details');
const detail = [text(byClass(rows()[0], 'need-detail').at(-1)), links(rows()[0]).map(l => l[0])];
press(rows()[1], 'Ask or change…');
const input = () => descendants($('needs')).find(el => el.tagName === 'input');
input().value = 'Friday'; input().listeners.input(); render();
const kept = input().value;
press(rows()[0], 'Yes'); await tick();
input().listeners.keydown({key: 'Enter'}); await tick();
const after = rows().map(text), count = $('view-needs').textContent;
load_kit([], [{title: 'one', result: 'Done: moved', at: new Date(now * 1000).toISOString()}]);
console.log(JSON.stringify({before, reply, detail, kept, posted, after, count, done: rows().map(text), tab: $('view-needs').textContent,
  buttons: buttons(rows()[0]), left: (press(rows()[0], 'Dismiss'), rows().length), saved: Object.keys(JSON.parse(localStorage['fleetmap.dismissed']))}));
''')
        self.assertEqual(output['before'], [['Yes', 'No', 'Override', 'Ask or change…', 'Details'], ['Yes', 'No', 'Ask or change…'], []])
        self.assertIn('Kit: no quotes', output['reply'])
        self.assertNotIn('Full', output['reply'])
        self.assertIn('<b>Full</b> ask', output['detail'][0])
        self.assertEqual(output['detail'][1], ['Open in Slack'])
        self.assertEqual(output['kept'], 'Friday')
        self.assertEqual(output['posted'], [['one', 'yes', '', 'tok'], ['two', 'edit', 'Friday', 'tok']])
        self.assertIn('Kit is working on it', output['after'][0])
        self.assertIn('Kit did not start', output['after'][1])
        self.assertEqual(output['count'], 'Needs you 1')
        self.assertIn('Done: moved', output['done'][0])
        self.assertEqual(output['buttons'], ['Follow up…', 'Dismiss'])
        self.assertEqual((output['left'], len(output['saved'])), (0, 1))
        self.assertEqual(output['tab'], 'Needs you 0')

    def test_a_reply_row_keeps_the_edited_draft_and_offers_send_copy_skip_and_ask_kit(self):
        output = self.run_async(self.KIT_FIXTURE + '''
load_kit([ask('ana', {type: 'reply-owed', draft: 'Hi Ana'}), ask('off', {type: 'reply-owed', draft: 'Hi'}),
  ask('bare', {type: 'reply-owed', draft: null})]);
const box = () => descendants($('needs')).find(el => el.tagName === 'textarea');
const before = rows().map(buttons), first = box().value;
box().value = 'Hi Ana!'; box().listeners.input(); render();
const kept = box().value;
press(rows()[1], 'Ask Kit first…');
const input = () => descendants($('needs')).find(el => el.tagName === 'input');
const blank = input().value;
input().value = 'Check the rate'; input().listeners.input(); render();
const boxes = descendants(rows()[1]).filter(el => ['textarea', 'input'].includes(el.tagName)).map(el => el.value);
press(rows()[1], 'Send'); await tick();
press(rows()[0], 'Ask Kit first…');
input().value = 'Shorter'; input().listeners.input();
press(rows()[0], 'Send'); await tick();
press(rows()[2], 'Skip'); await tick();
load_kit([ask('ben', {type: 'reply-owed', draft: 'Hi Ben'})]);
press(rows()[0], 'Send as me'); await tick();
console.log(JSON.stringify({before, first, kept, blank, boxes, posted}));
''')
        self.assertEqual(output['before'], [['Send as me', 'Copy', 'Skip', 'Ask Kit first…']] * 2 + [['Skip', 'Ask Kit first…']])
        self.assertEqual((output['first'], output['kept'], output['blank'], output['boxes']), ('Hi Ana', 'Hi Ana!', '', ['Hi', 'Check the rate']))
        self.assertEqual(output['posted'], [
            ['off', 'edit', 'Check the rate', 'tok'], ['ana', 'edit', 'Shorter\n\nMy draft so far: Hi Ana!', 'tok'],
            ['bare', 'skip', '', 'tok'], ['ben', 'send', 'Hi Ben', 'tok']])

    def test_close_both_sends_yes_for_each_close_only_ask(self):
        output = self.run_async(self.KIT_FIXTURE + '''
load_kit([ask('a', {closeOnly: true}), ask('b', {closeOnly: true}), ask('c')]);
const fold = () => $('needs').children.find(el => el.tagName === 'details');
press(fold().children[0], 'Close both'); await tick();
console.log(JSON.stringify({posted, buttons: buttons(fold().children[0])}));
''')
        self.assertEqual(output, {'posted': [['a', 'yes', '', 'tok'], ['b', 'yes', '', 'tok']], 'buttons': []})

    def test_needs_you_is_the_first_view_and_search_opens_tickets(self):
        output = run_page_js(self.TICKET_FIXTURE + '''
load([mk('a', 'idle')]);
const shown = () => ['needs', 'tickets-view', 'all-sessions'].filter(id => !$(id).hidden);
const steps = [shown()];
$('view-sessions').click(); steps.push(shown(), $('all-sessions').children.map(text));
$('view-needs').click(); setSearchQuery('a'); steps.push(shown());
console.log(JSON.stringify(steps));
''')
        self.assertEqual(output[0], ['needs'])
        self.assertEqual(output[1], ['all-sessions'])
        self.assertIn('a', output[2][0])
        self.assertEqual(output[3], ['tickets-view'])

    def test_a_failed_send_shows_on_the_row_and_keeps_the_text(self):
        output = self.run_async('''
request = async () => { throw new Error('terminal is gone'); };
load([mk('a', 'attention')]);
const input = () => descendants($('needs')).find(el => el.tagName === 'input');
input().value = 'yes'; input().listeners.input(); input().listeners.keydown({key: 'Enter'});
await new Promise(done => setTimeout(done, 10));
console.log(JSON.stringify([text($('needs')), input().value]));
''')
        self.assertIn('terminal is gone', output[0])
        self.assertEqual(output[1], 'yes')

    def test_legend_closed_by_default_and_toggle_persists(self):
        page = (ROOT / 'kitty/fleetmap/page.html').read_text()
        self.assertRegex(page, r'<footer\b[^>]*\bhidden\b')
        self.assertRegex(page, r'<header>.*<button\b[^>]*>\?</button>.*</header>')
        output = run_page_js("""
const initial = $('legend').hidden;
toggleLegend();
const opened = {hidden: $('legend').hidden, saved: localStorage['fleetmap.legend'],
  expanded: $('legend-toggle').attributes['aria-expanded']};
$('legend-toggle').click();
console.log(JSON.stringify({initial, opened, closed: $('legend').hidden,
  saved: localStorage['fleetmap.legend']}));
""")
        self.assertEqual(output, {'initial': True, 'opened': {
            'hidden': False, 'saved': '1', 'expanded': 'true'},
            'closed': True, 'saved': '0'})
        self.assertEqual(run_page_js("""
console.log(JSON.stringify($('legend').hidden));
""", storage="{'fleetmap.legend': '1'}"), False)
        self.assertEqual(run_page_js("""
const initial = $('legend').hidden;
toggleLegend(true); toggleLegend(false);
console.log(JSON.stringify([initial, $('legend').hidden]));
""", storage="""new Proxy({}, {
  get() { throw new Error('Storage blocked'); },
  set() { throw new Error('Storage blocked'); }
})"""), [True, True])

    def test_unattributed_rejections_listed_in_rail(self):
        output = run_page_js("""
snapshot = {hosts: [], clusters: {}, runs: {}, nodes: [], edges: [], unattributed_rejections: [
  {path: '/w/a/run-plan.md', reason: 'found 2'}, {path: 'stray.json', reason: 'unreadable'}]};
renderRail();
const shown = [$('rejected-status').hidden, text($('rejected-status'))];
snapshot.unattributed_rejections = []; renderRail();
console.log(JSON.stringify([shown, $('rejected-status').hidden]));
""")
        shown, hidden = output
        self.assertFalse(shown[0])
        self.assertIn('Rejected status files', shown[1])
        self.assertIn('/w/a/run-plan.md', shown[1])
        self.assertIn('unreadable', shown[1])
        self.assertTrue(hidden)

    def test_start_asks_to_confirm_then_posts_the_token_and_only_shows_on_rows_without_a_session(self):
        output = self.run_async("""
$('overlay').showModal = () => { $('overlay').open = true; };
$('overlay').close = () => { $('overlay').open = false; };
$('send-text').focus = () => {}; $('cancel-overlay').focus = () => {};
request = async (path, body) => { requests.push([path, body]); return {ok: true, token: 'st', text: 'Start text'}; };
load([mk('a', 'working')]);
snapshot.tickets = [t('fresh', {next: 'Start', sessions: []}), t('busy')];
render();
const names = name => buttons(dataRows().find(row => cell(row, 1) === name));
const before = [names('fresh').includes('Start'), names('busy').includes('Start')];
descendants(dataRows().find(row => cell(row, 1) === 'fresh')).find(el => el.tagName === 'button' && text(el) === 'Start').click();
await new Promise(done => setTimeout(done, 10));
const asked = [requests.slice(), $('overlay-text').textContent, $('overlay-title').textContent];
$('confirm-close').click();
await new Promise(done => setTimeout(done, 10));
console.log(JSON.stringify({before, asked, requests}));
""")
        self.assertEqual(output['before'], [True, False])
        self.assertEqual(output['asked'], [[['/api/confirm-start?gid=fresh', None]], 'Start text', 'Start: fresh?'])
        self.assertEqual(output['requests'][1], ['/api/ticket', {'gid': 'fresh', 'op': 'start', 'token': 'st'}])

    def test_page_references_every_endpoint_and_encoding(self):
        html = (ROOT / "kitty/fleetmap/page.html").read_text()
        for value in ["/api/state", "/api/action", "/api/assign", "/api/confirm",
                      "/api/promote", "/api/move", "/api/open-plan", "/api/ticket", "/api/confirm-ticket", "/api/confirm-${op}",
                      "Decision", "X-Fleet-Key", "visibilitychange", "Legend", "subagents_shown"]:
            self.assertIn(value, html)
        self.assertNotIn("<script src=", html)

    def test_stage_edits_use_membership_route_without_slice_name(self):
        html = (ROOT / "kitty/fleetmap/page.html").read_text()
        self.assertIn("'/api/stage'", html)
        self.assertIn("const body = {node: selectedId, stage:", html)
        self.assertIn("$('slice-name').disabled = editingStage", html)

    def run_decision_js(self, source, chief=True):
        return run_page_js("""
const requests = []; document.querySelectorAll = () => [];
request = async (path, body) => { requests.push([path, body]); return {ok: true}; };
const run = {run: 'run_test', title: 'Review run', now: 'Checking', rows: [], packages: [],
  proofs: [{id: 'E1', status: 'pass'}], chief_node: 'chief',
  merge_gate: {ready: false, classDOpen: 0, classBUnratified: 0},
  run_plan: {path: 'plan.md', commit: 'abc'}, notes: []};
snapshot = {generated_at: Date.now() / 1000, hosts: [{name: 'local'}], clusters: {}, edges: [],
  runs: {run_test: run}, nodes: %s,
  decisions: [{run: 'run_test', title: 'Review run', id: 'E3', class: 'C',
    text: 'Approve the delivery order for slice 2', packet: 'P-12', applyAt: null}]};
$('send-form').hidden = true; $('send-text').value = 'stale'; $('send-text').focus = () => {};
$('overlay').showModal = () => { $('overlay').open = true; };
$('empty').append(new Element('h2'), new Element('p'));
$('empty').lastElementChild = $('empty').children[1];
render();
const openButton = () => descendants($('needs')).find(el => el.tagName === 'button');
const card = () => byClass($('decision-slot'), 'decision-card')[0];
const buttonNamed = (root, name) => descendants(root).find(el => el.tagName === 'button' && text(el) === name);
""" % ("[{id: 'chief', title: 'Chief', cluster: 'Review run', host: 'local', state: 'idle', kind: 'claude'}]" if chief else "[]") + source)

    def test_long_hex_ids_are_shortened_in_rail_fields(self):
        output = run_page_js("""
const full = 'Doing c5a5627d' + 'a'.repeat(56) + ' now';
setText('doing', full); setText('said', 'plain');
console.log(JSON.stringify({doing: $('doing').textContent, title: $('doing').attributes.title, full,
  said: $('said').textContent, saidTitle: $('said').attributes.title ?? null}));
""")
        self.assertEqual(output['doing'], 'Doing c5a5627d… now')
        self.assertEqual(output['title'], output['full'])
        self.assertEqual(output['said'], 'plain')
        self.assertIsNone(output['saidTitle'])

    def test_clicking_decision_opens_run_and_card(self):
        output = self.run_decision_js("""
openButton().click();
const found = card();
console.log(JSON.stringify({decision: selectedContext?.decision,
  run: selectedContext?.run, card: found ? text(found) : null,
  buttons: found ? descendants(found).filter(el => el.tagName === 'button').map(text) : []}));
""")
        self.assertEqual(output['decision'], 'E3')
        self.assertEqual(output['run'], 'run_test')
        for part in ('Approve the delivery order for slice 2', 'P-12',
                     'Clears when the Chief records it'):
            self.assertIn(part, output['card'])
        self.assertEqual(output['buttons'], ['Reply to Chief', 'Open run plan'])

    def test_reply_to_chief_prefills_send_overlay(self):
        output = self.run_decision_js("""
openButton().click();
buttonNamed(card(), 'Reply to Chief').click();
console.log(JSON.stringify({dialog: $('overlay').open, node: dialogNodeId,
  title: $('overlay-title').textContent, formHidden: $('send-form').hidden,
  value: $('send-text').value}));
""")
        self.assertTrue(output['dialog'])
        self.assertEqual(output['node'], 'chief')
        self.assertIn('Chief', output['title'])
        self.assertFalse(output['formHidden'])
        self.assertEqual(output['value'], 'Decision E3: ')

    def test_decision_card_without_chief_node(self):
        output = self.run_decision_js("""
openButton().click();
const found = card();
console.log(JSON.stringify({card: found ? text(found) : null,
  buttons: found ? descendants(found).filter(el => el.tagName === 'button').map(text) : []}));
""", chief=False)
        self.assertIn('Approve the delivery order for slice 2', output['card'])
        self.assertEqual(output['buttons'], ['Open run plan'])

    def test_decision_card_is_first_in_rail_and_renders_once(self):
        output = self.run_decision_js("""
let renders = 0; const inner = renderRail;
renderRail = function() { renders++; return inner(); };
openButton().click();
console.log(JSON.stringify({first: $('decision-slot').children[0] === card(),
  renders, runCard: text($('context-details')).includes('Merge gate')}));
""")
        self.assertTrue(output['first'])
        self.assertEqual(output['renders'], 1)
        self.assertTrue(output['runCard'])
        html = (ROOT / 'kitty/fleetmap/page.html').read_text()
        rail = html[html.index('<aside id="rail"'):]
        self.assertLess(rail.index('id="decision-slot"'), rail.index('id="action-error"'))

    def test_decision_card_open_run_plan_requests_the_decision_run(self):
        output = self.run_decision_js("""
openButton().click();
buttonNamed(card(), 'Open run plan').click();
await Promise.resolve();
console.log(JSON.stringify(requests));
""".replace('await Promise.resolve();', ''))
        self.assertEqual(output, [['/api/open-plan', {'run': 'run_test'}]])

    FOLD_FIXTURE = """
const hours = h => Date.now() / 1000 - h * 3600;
const mk = (id, state, h, extra = {}) => Object.assign({id, title: id, state, kind: 'claude',
  host: 'local', cluster: 'Box', you_at: hours(h), it_at: hours(h)}, extra);
const load = list => {
  snapshot = {generated_at: Date.now() / 1000, hosts: [{name: 'local'}], clusters: {}, runs: {},
    nodes: list, edges: []};
  render();
};
"""

    SEARCH_FIXTURE = """
const list = [
  {id: 'n1', title: 'Fix PR 6897 flaky test', state: 'working', kind: 'claude', host: 'local', cluster: 'Box'},
  {id: 'n2', title: 'Other', state: 'idle', kind: 'claude', host: 'local', cluster: 'Box', branch: 'main'},
  {id: 'n3', title: 'Third', state: 'working', kind: 'claude', host: 'local', cluster: 'Box', last_said: 'Done'}];
snapshot = {generated_at: Date.now() / 1000, hosts: [{name: 'local'}], clusters: {}, runs: {},
  nodes: list, edges: []};
render();
const statusText = () => text($('status')).replace(/\\s+/g, ' ').trim();
const rows = () => $('no-ticket-list').children.map(text);
const type = value => { $('search').value = value; $('search').listeners.input({target: $('search')}); };
"""

    def test_header_recovers_after_paused_and_error_states(self):
        output = run_page_js(self.SEARCH_FIXTURE + """
const stage = {};
const reply = JSON.parse(JSON.stringify(snapshot));
const ok = async () => JSON.parse(JSON.stringify(reply));
(async () => {
  request = ok;
  document.visibilityState = 'visible';
  await refresh();
  stage.initial = statusText();
  document.visibilityState = 'hidden';
  document.dispatch('visibilitychange', {});
  stage.paused = statusText();
  document.visibilityState = 'visible';
  reply.nodes = reply.nodes.slice(0, 1);
  await refresh();
  stage.afterPause = statusText();
  request = async () => { throw new Error('offline'); };
  await refresh();
  stage.error = statusText();
  request = ok;
  await refresh();
  stage.afterError = statusText();
  console.log(JSON.stringify(stage)); process.exit(0);
})();
""")
        self.assertEqual(output['initial'], '0 tickets · 2 working · 0 need you · 3 without a ticket')
        self.assertEqual(output['paused'], 'Paused while hidden')
        self.assertEqual(output['afterPause'], '0 tickets · 1 working · 0 need you · 1 without a ticket')
        self.assertIn('Connection error', output['error'])
        self.assertEqual(output['afterError'], '0 tickets · 1 working · 0 need you · 1 without a ticket')

    def test_search_matches_the_repository_name_as_well_as_the_worktree_name(self):
        output = run_page_js(self.SEARCH_FIXTURE + """
const node = {title: 'T', repository: 'glow-core', repo: 'lookdown', branch: 'main'};
console.log(JSON.stringify(['glow-core', 'GLOW', 'lookdown', 'nekotron'].map(q => nodeMatches(node, q))));
""")
        self.assertEqual(output, [True, True, True, False])

    def test_slash_focuses_and_escape_clears(self):
        output = run_page_js(self.SEARCH_FIXTURE + """
document.dispatch('keydown', {key: '/'});
const focused = document.activeElement === $('search');
const other = new Element('input'); document.activeElement = other;
let prevented = false;
document.dispatch('keydown', {key: '/', preventDefault: () => { prevented = true; }});
const stolen = document.activeElement !== other;
document.activeElement = null;
type('6897');
const filtered = rows();
document.dispatch('keydown', {key: 'Escape'});
console.log(JSON.stringify({focused, stolen, prevented, query: searchQuery, value: $('search').value,
  filtered, rows: rows()}));
""")
        self.assertTrue(output['focused'])
        self.assertFalse(output['stolen'])
        self.assertFalse(output['prevented'])
        self.assertEqual(output['query'], '')
        self.assertEqual(output['value'], '')
        self.assertEqual(output['filtered'], ['Fix PR 6897 flaky test'])
        self.assertEqual(len(output['rows']), 3)

    def test_rail_repo_row_shows_the_repository_name(self):
        output = run_page_js(self.FOLD_FIXTURE + """
load([mk('a', 'working', 1, {repository: 'glow-core', repo: 'lookdown'}), mk('b', 'working', 1, {repo: 'wt'})]);
selectNode('a');
const first = $('repo').textContent;
selectNode('b');
console.log(JSON.stringify([first, $('repo').textContent]));
""")
        self.assertEqual(output, ['glow-core', 'wt'])

    def test_search_box_sits_next_to_the_help_button(self):
        html = (ROOT / 'kitty/fleetmap/page.html').read_text()
        self.assertIn('header input#search { margin-left: auto', html)
        self.assertNotIn('#legend-toggle { margin-left', html)

    RAIL_FIXTURE = """
const now = Date.now() / 1000;
const worker = {id: 'w', title: 'Worker', state: 'working', kind: 'claude', host: 'local', cluster: 'Box',
  doing: 'Fixing', last_said: 'Hi', you_at: now - 60, it_at: now - 300, purpose: 'First words',
  tmux: 'sess', hosting: 'tmux'};
snapshot = {generated_at: now, hosts: [{name: 'local'}], clusters: {}, runs: {}, nodes: [worker], edges: []};
render();
document.querySelectorAll = () => [];
$('overlay').showModal = () => {}; $('screen').focus = () => {};
const reasonOf = async (node, behavior) => {
  nodes.set(node.id, node); selectedId = node.id;
  request = behavior;
  await $('actions').listeners.click({target: {dataset: {action: 'peek'}}});
  await new Promise(resolve => setTimeout(resolve, 5));
  return {text: $('overlay-text').textContent, screenHidden: $('screen').hidden};
};
"""

    def test_rail_leads_with_state_doing_said_ages(self):
        html = (ROOT / 'kitty/fleetmap/page.html').read_text()
        rail = html[html.index('<aside id="rail"'):html.index('</aside>')]
        order = re.findall(r'<(?:section|h2|p|dd|div|details|form)[^>]* id="([^"]+)"', rail)
        wanted = ['node-title', 'state-line', 'doing', 'said', 'you-age', 'it-age', 'actions',
                  'context-rail', 'first-prompt']
        positions = [order.index(name) for name in wanted]
        self.assertEqual(positions, sorted(positions), order)
        self.assertRegex(rail, r'<details id="first-prompt">\s*<summary>First prompt</summary>')
        output = run_page_js(self.RAIL_FIXTURE + """
const lines = {};
for (const [name, patch] of Object.entries({working: {}, stalled: {stalled: true}, attention: {state: 'attention'},
  idle: {state: 'idle', you_at: now - 5 * 86400, it_at: now - 3 * 86400},
  youNewer: {state: 'idle', you_at: now - 120, it_at: now - 3 * 86400},
  done: {state: 'done', you_at: now - 3 * 86400, it_at: now - 7200},
  doneYouNewer: {state: 'done', you_at: now - 600, it_at: now - 7200},
  quiet: {state: 'idle', you_at: null, it_at: null}}))
  lines[name] = stateLine(Object.assign({}, worker, patch), now);
selectNode('w');
console.log(JSON.stringify({lines, rendered: text($('state-line')), doing: $('doing').textContent, said: $('said').textContent}));
""")
        self.assertEqual(output['lines'], {
            'working': 'working · pulsing 5m', 'stalled': 'stalled', 'attention': 'needs you',
            'idle': 'idle 3d', 'youNewer': 'idle 2m', 'done': 'done 2h', 'doneYouNewer': 'done 10m',
            'quiet': 'idle'})
        self.assertEqual(output['rendered'], 'working · pulsing 5m')
        self.assertEqual((output['doing'], output['said']), ('Fixing', 'Hi'))

    def test_rail_omits_unavailable_actions_and_parent(self):
        output = run_page_js(self.RAIL_FIXTURE + """
const sub = {id: 's', title: 'Sub', state: 'idle', kind: 'subagent', host: 'local', cluster: 'Box', parent: 'gone'};
const bare = {id: 'b', title: 'Bare', state: 'idle', kind: 'claude', host: 'local', cluster: 'Box'};
const kid = {id: 'k', title: 'Kid', state: 'idle', kind: 'subagent', host: 'local', cluster: 'Box', parent: 'w'};
snapshot.nodes.push(sub, bare, kid);
for (const node of snapshot.nodes) nodes.set(node.id, node);
const seen = {};
for (const id of ['w', 's', 'b', 'k']) {
  selectNode(id);
  seen[id] = {actionsHidden: $('actions').hidden, parentHidden: $('parent-row').hidden,
    parent: text($('parent-link')), railText: text($('details'))};
}
console.log(JSON.stringify(seen));
""")
        self.assertFalse(output['w']['actionsHidden'])
        self.assertTrue(output['b']['actionsHidden'])
        self.assertTrue(output['s']['parentHidden'])
        self.assertFalse(output['k']['parentHidden'])
        self.assertEqual(output['k']['parent'], 'Open parent: Worker')
        for view in output.values():
            self.assertNotIn('unavailable', view['railText'] + view['parent'])
        html = (ROOT / 'kitty/fleetmap/page.html').read_text()
        self.assertNotIn("|| 'unavailable'", html)

    def test_rail_button_labels(self):
        html = (ROOT / 'kitty/fleetmap/page.html').read_text()
        rail = html[html.index('<aside id="rail"'):html.index('</aside>')]
        labels = re.findall(r'<button[^>]*>([^<]+)</button>', rail)
        for label in ('Peek', 'Jump', 'Send', 'Close', 'Add to a project', 'Move to another box'):
            self.assertIn(label, labels)
        for old in ('Save slice / stage', 'Move session'):
            self.assertNotIn(old, labels)

    def test_first_prompt_is_collapsed(self):
        html = (ROOT / 'kitty/fleetmap/page.html').read_text()
        tag = re.search(r'<details id="first-prompt"([^>]*)>(.*?)</details>', html, re.DOTALL)
        self.assertNotIn('open', tag.group(1))
        self.assertIn('id="purpose"', tag.group(2))
        output = run_page_js(self.RAIL_FIXTURE + """
selectNode('w');
console.log(JSON.stringify({purpose: $('purpose').textContent}));
""")
        self.assertEqual(output['purpose'], 'First words')

    def test_peek_empty_screen_states_reason(self):
        output = run_page_js(self.RAIL_FIXTURE + """
(async () => {
  const away = {id: 'a', title: 'Away', state: 'idle', kind: 'claude', host: 'laptop2', cluster: 'Box', terminal: 't1', hosting: 'orca'};
  const unbound = {id: 'u', title: 'Unbound', state: 'idle', kind: 'claude', host: 'local', cluster: 'Box'};
  const result = {
    none: await reasonOf(unbound, async () => { throw new Error('should not be called'); }),
    down: await reasonOf(away, async () => { const e = new Error('ssh: connect timed out'); e.reason = 'host_unreachable'; throw e; }),
    empty: await reasonOf(away, async () => ({ok: true, output: ''})),
    shown: await reasonOf(away, async () => ({ok: true, output: 'hello screen'}))};
  result.screen = $('screen').textContent;
  console.log(JSON.stringify(result));
})();
""")
        self.assertEqual(output['none']['text'], 'No terminal is bound to this session')
        self.assertEqual(output['down']['text'], 'laptop2 is unreachable')
        self.assertEqual(output['empty']['text'], 'The terminal returned nothing')
        for name in ('none', 'down', 'empty'):
            self.assertTrue(output[name]['screenHidden'], name)
        self.assertEqual(output['shown']['text'], '')
        self.assertFalse(output['shown']['screenHidden'])
        self.assertEqual(output['screen'], 'hello screen')

    def test_peek_reason_lines_follow_the_response(self):
        output = run_page_js(self.RAIL_FIXTURE + """
(async () => {
  const away = {id: 'a', title: 'Away', state: 'idle', kind: 'claude', host: 'laptop2', cluster: 'Box', terminal: 't1', hosting: 'orca'};
  const fail = (reason, message) => async () => { const e = new Error(message); e.reason = reason; throw e; };
  const result = {
    none: await reasonOf(away, fail('no_terminal', 'pane gone')),
    down: await reasonOf(away, fail('host_unreachable', 'ssh timed out')),
    empty: await reasonOf(away, async () => ({ok: true, output: '', reason: 'empty'})),
    error: await reasonOf(away, fail('error', 'tmux exploded'))};
  result.errorText = $('overlay-error').textContent; result.errorShown = !$('overlay-error').hidden;
  console.log(JSON.stringify(result));
})();
""")
        self.assertEqual(output['none']['text'], 'No terminal is bound to this session')
        self.assertEqual(output['down']['text'], 'laptop2 is unreachable')
        self.assertEqual(output['empty']['text'], 'The terminal returned nothing')
        self.assertEqual(output['errorText'], 'tmux exploded')
        self.assertTrue(output['errorShown'])

    def test_escape_in_dialog_leaves_search_alone(self):
        output = run_page_js(self.SEARCH_FIXTURE + """
type('6897');
$('overlay').open = true;
document.dispatch('keydown', {key: 'Escape'});
console.log(JSON.stringify({query: searchQuery, value: $('search').value}));
""")
        self.assertEqual(output['query'], '6897')
        self.assertEqual(output['value'], '6897')

    ONDEMAND_FIXTURE = """
snapshot = {hosts: [{name: 'local'}], clusters: {}, runs: {}, edges: [], nodes:
  ['a', 'b', 'c'].map(id => ({id, title: id, state: 'idle', kind: 'claude', host: 'local', cluster: 'Traffic'}))};
render();
$('overlay').open = false;
const rail = () => ({hidden: $('rail').hidden, main: $('main').className, backdrop: $('rail-backdrop').hidden});
"""

    def test_rail_hidden_until_selection(self):
        output = run_page_js(self.ONDEMAND_FIXTURE + "console.log(JSON.stringify(rail()));")
        self.assertTrue(output['hidden'])
        self.assertNotIn('rail-open', output['main'])
        self.assertTrue(output['backdrop'])

    def test_selection_opens_rail_and_close_hides_it(self):
        output = run_page_js(self.ONDEMAND_FIXTURE + """
selectNode('a'); const opened = rail();
$('rail-close').click(); const closed = rail();
selectNode('b'); $('overlay').open = true;
document.dispatch('keydown', {key: 'Escape'}); const dialog = rail();
$('overlay').open = false;
$('search').value = 'zz'; searchQuery = 'zz';
document.dispatch('keydown', {key: 'Escape'}); const searchFirst = rail();
document.dispatch('keydown', {key: 'Escape'}); const escaped = rail();
console.log(JSON.stringify({opened, closed, dialog, searchFirst, escaped, selected: selectedId}));
""")
        self.assertFalse(output['opened']['hidden'])
        self.assertIn('rail-open', output['opened']['main'])
        self.assertTrue(output['closed']['hidden'])
        self.assertFalse(output['dialog']['hidden'])
        self.assertFalse(output['searchFirst']['hidden'])
        self.assertTrue(output['escaped']['hidden'])
        self.assertIsNone(output['selected'])

    def test_narrow_width_rail_is_overlay(self):
        output = run_page_js(self.ONDEMAND_FIXTURE + """
var window = {innerWidth: 768};
selectNode('a'); const narrow = rail();
$('rail-backdrop').click(); const closed = rail();
window.innerWidth = 1200; selectNode('a');
console.log(JSON.stringify({narrow, closed, wide: rail()}));
""")
        self.assertIn('rail-overlay', output['narrow']['main'])
        self.assertFalse(output['narrow']['backdrop'])
        self.assertTrue(output['closed']['hidden'])
        self.assertNotIn('rail-overlay', output['wide']['main'])
        self.assertTrue(output['wide']['backdrop'])

    def test_rail_open_gives_map_a_narrower_column_by_css(self):
        page = (ROOT / 'kitty/fleetmap/page.html').read_text()
        self.assertRegex(page, r'main \{[^}]*grid-template-columns: minmax\(0, 1fr\);')
        self.assertRegex(page, r'main\.rail-open \{[^}]*grid-template-columns: minmax\(0, 1fr\) calc\(320px \* var\(--u\)\);')
        self.assertRegex(page, r'main\.rail-open\.rail-overlay \{[^}]*grid-template-columns: minmax\(0, 1fr\);')

    def test_rail_close_button_stays_visible_while_rail_scrolls(self):
        page = (ROOT / 'kitty/fleetmap/page.html').read_text()
        self.assertRegex(page, r'#rail-close \{[^}]*position: sticky')

    def test_escape_in_rail_field_leaves_input_alone(self):
        output = run_page_js(self.ONDEMAND_FIXTURE + """
selectNode('a');
document.activeElement = {tagName: 'INPUT'};
document.dispatch('keydown', {key: 'Escape'}); const inField = rail();
document.activeElement = {tagName: 'TEXTAREA'};
document.dispatch('keydown', {key: 'Escape'}); const inArea = rail();
document.activeElement = null;
document.dispatch('keydown', {key: 'Escape'});
console.log(JSON.stringify({inField, inArea, after: rail()}));
""")
        self.assertFalse(output['inField']['hidden'])
        self.assertFalse(output['inArea']['hidden'])
        self.assertTrue(output['after']['hidden'])

    def test_overlay_rail_moves_focus_in_and_restores_it(self):
        output = run_page_js(self.ONDEMAND_FIXTURE + """
var window = {innerWidth: 768};
const opener = new Element('g'); opener.focus();
selectNode('a'); const inside = document.activeElement === $('rail-close');
$('rail-close').click(); const restored = document.activeElement === opener;
console.log(JSON.stringify({inside, restored}));
""")
        self.assertTrue(output['inside'])
        self.assertTrue(output['restored'])

    BOX_FIXTURE = """
const makeNodes = (cluster, count, prefix = cluster) => Array.from({length: count}, (_, i) =>
  ({id: prefix + i, title: prefix + i, state: 'working', kind: 'claude', host: 'local', cluster}));
const box = name => { const c = [...clusters.values()].find(c => c.name === name);
  return {top: c.geometry.top, height: c.geometry.height, left: c.geometry.left,
    bottom: c.geometry.top + c.geometry.height}; };
"""

    def test_closing_overlay_rail_falls_back_to_search_when_return_target_is_gone(self):
        output = run_page_js(self.ONDEMAND_FIXTURE + """
var window = {innerWidth: 768};
selectNode('a');
const stale = new Element('button'); stale.isConnected = false;
railReturnFocus = stale;
closeRail();
console.log(JSON.stringify({search: document.activeElement === $('search'), stale: document.activeElement === stale}));
""")
        self.assertTrue(output['search'])
        self.assertFalse(output['stale'])

    def test_overlay_rail_traps_focus(self):
        output = run_page_js(self.ONDEMAND_FIXTURE + """
var window = {innerWidth: 768};
selectNode('a');
const first = new Element('button'), last = new Element('button'), outside = new Element('button');
$('rail').querySelectorAll = () => [first, last];
$('rail').contains = el => el === first || el === last;
const press = (active, shiftKey) => { active.focus();
  const event = {key: 'Tab', shiftKey, prevented: false, preventDefault() { this.prevented = true; }};
  document.dispatch('keydown', event); return [document.activeElement === first ? 'first' :
    document.activeElement === last ? 'last' : 'other', event.prevented]; };
console.log(JSON.stringify({
  role: $('rail').attributes.role, modal: $('rail').attributes['aria-modal'],
  forward: press(last, false), backward: press(first, true), escaped: press(outside, false),
  middle: press(first, false)}));
""")
        self.assertEqual(output['role'], 'dialog')
        self.assertEqual(output['modal'], 'true')
        self.assertEqual(output['forward'], ['first', True])
        self.assertEqual(output['backward'], ['last', True])
        self.assertEqual(output['escaped'], ['first', True])
        self.assertEqual(output['middle'][1], False)

    def test_narrow_header_wraps_search_onto_second_line(self):
        page = (ROOT / 'kitty/fleetmap/page.html').read_text()
        header = re.search(r'<header>(.*?)</header>', page, re.DOTALL).group(1)
        first, second = header.split('<div class="header-tools">')
        self.assertIn('<h1>', first)
        self.assertIn('id="status"', first)
        self.assertIn('id="search"', second)
        self.assertIn('id="legend-toggle"', second)
        media = re.search(r'@media \(max-width: 699px\) \{(.*?)\n\}', page, re.DOTALL).group(1)
        self.assertRegex(media, r'\.header-main \{[^}]*flex: 1 1 100%')
        self.assertRegex(media, r'header \{[^}]*flex-wrap: wrap')
        self.assertRegex(page, r'body \{[^}]*grid-template-columns: minmax\(0, 1fr\)')
        self.assertRegex(media, r'\.header-main > \*[^{]*\{[^}]*min-width: 0')
        self.assertRegex(media, r'#status \{[^}]*flex: 1 1 100%')

if __name__ == "__main__":
    unittest.main()
