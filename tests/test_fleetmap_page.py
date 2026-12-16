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

    def test_rows_group_by_initiative_then_ticket_and_show_the_ticket_cells(self):
        output = run_page_js(self.TABLE_FIXTURE + """
const t = (name, initiative, extra = {}) => Object.assign({gid: name, name, url: 'https://app.asana.com/0/1/' + name,
  initiative, section: 'Doing', completed: false, host: 'local', last: now - 60, pr: null,
  sessions: [{id: 'a', title: 'Alpha session'}]}, extra);
load([mk('a', 'working'), mk('b', 'working'), mk('idle', 'idle'), mk('sub', 'working', {kind: 'subagent'})]);
snapshot.tickets = [t('Zed', 'Zeta'), t('Old', 'Alpha', {last: now - 600}), t('New', 'Alpha', {host: 'laptop2',
  sessions: [{id: 'b', title: 'Beta'}, {id: 'a', title: 'Alpha session'}, {id: 'c', title: 'Gamma'}],
  pr: {number: 42, state: 'OPEN', checks: 'pass', url: 'https://github.com/TuleInc/nekotron/pull/42'}}),
  t('Bare', null, {name: null, sessions: [{id: 'a', title: 'Alpha session'}]})];
render();
const links = row => descendants(row).filter(el => el.tagName === 'a').map(el => [text(el), el.attributes.href]);
console.log(JSON.stringify({col0: body().map(row => cell(row, 0)),
  cells: [1, 2, 3, 4, 5].map(i => cell(body()[1], i)), links: links(body()[1]),
  ticketless: $('no-ticket-list').children.map(text), summary: $('no-ticket-summary').textContent,
  status: text($('status'))}));
""")
        self.assertEqual(output['col0'], ['Alpha (2)', 'New', 'Old', 'Zeta (1)', 'Zed', 'No initiative (1)', 'Bare'])
        self.assertEqual(output['cells'], ['Doing', 'Beta  +2', '#42 · pass', 'laptop2', '1m ago'])
        self.assertEqual(output['links'], [['New', 'https://app.asana.com/0/1/New'],
                                           ['#42 · pass', 'https://github.com/TuleInc/nekotron/pull/42']])
        self.assertEqual((output['ticketless'], output['summary']), (['idle'], 'Sessions without a ticket (1)'))
        self.assertEqual(output['status'], '4 tickets · 2 working · 0 need you · 1 without a ticket')

    def test_work_type_bar_counts_shown_rows_filters_on_click_and_remembers_the_choice(self):
        fixture = self.TABLE_FIXTURE + """
const t = (name, work_type, last = now - 60) => ({name, gid: name, url: 'https://app.asana.com/0/1/' + name, initiative: 'X',
  section: 'Doing', completed: false, host: 'local', last, work_type, sessions: [{id: 'a', title: 'A'}]});
load([mk('a', 'working')]);
snapshot.tickets = [t('b1', 'Build'), t('b2', 'Build'), t('s1', 'Support'), t('l1', 'Lead'), t('n1', null),
  t('old', 'Maintain', now - 5 * 86400)];
render();
const bar = () => $('worktype').children.map(b => [text(b), b.attributes['aria-pressed']]);
"""
        output = run_page_js(fixture + """
const initial = bar();
$('worktype').children[0].click();
const filtered = [bar()[0], body().map(row => cell(row, 0)), localStorage['fleetmap.worktype']];
$('worktype').children[0].click();
console.log(JSON.stringify({initial, filtered, cleared: body().map(row => cell(row, 0)), saved: localStorage['fleetmap.worktype']}));
""")
        self.assertEqual(output['initial'], [['Build 2', 'false'], ['Support 1', 'false'], ['Maintain 0', 'false'],
                                             ['Lead 1', 'false'], ['Not set 1', 'false']])
        self.assertEqual(output['filtered'], [['Build 2', 'true'], ['X (2)', 'b1', 'b2'], 'Build'])
        self.assertEqual((output['cleared'], output['saved']), (['X (5)', 'b1', 'b2', 's1', 'l1', 'n1'], ''))
        self.assertEqual(run_page_js(fixture + """
console.log(JSON.stringify([bar()[1], body().map(row => cell(row, 0))]));
""", storage="{'fleetmap.worktype': 'Support'}"), [['Support 1', 'true'], ['X (1)', 's1']])

    def test_closed_ticket_shows_until_local_midnight_of_its_last_activity(self):
        output = run_page_js(self.TABLE_FIXTURE + """
const t = (name, extra) => Object.assign({name, url: 'https://app.asana.com/0/1/' + name, initiative: 'X',
  section: 'Doing', completed: false, host: 'local', last: now - 60, sessions: [{id: 'a', title: 'A'}]}, extra);
load([mk('a', 'working')]);
snapshot.tickets = [t('open old', {last: now - 5 * 86400}), t('closed today', {section: 'Closed'}),
  t('merged today', {section: 'Merged to Master'}), t('completed today', {completed: true}),
  t('closed old', {completed: true, last: now - 3 * 86400})];
render();
const shown = body().map(row => cell(row, 0));
$('search').value = 'closed old'; $('search').listeners.input({target: $('search')});
console.log(JSON.stringify([shown, body().map(row => cell(row, 0))]));
""")
        self.assertEqual(output[0], ['X (3)', 'closed today', 'merged today', 'completed today'])
        self.assertEqual(output[1], ['X (1)', 'closed old'])

    def test_older_open_tickets_hide_behind_a_toggle_and_pending_lookups_show_one_line(self):
        output = run_page_js(self.TABLE_FIXTURE + """
const t = (name, last) => ({name, gid: name, url: 'https://app.asana.com/0/1/' + name, initiative: 'X',
  section: 'Doing', completed: false, host: 'local', last, sessions: [{id: 'a', title: 'A'}]});
load([mk('a', 'working')]);
snapshot.tickets = [t('today', now - 60), t('old', now - 5 * 86400)];
snapshot.tickets_loading = 3;
render();
const before = [body().map(row => cell(row, 0)), $('older-toggle').textContent, $('tickets-loading').textContent, $('tickets-loading').hidden];
$('older-toggle').click();
const after = [body().map(row => cell(row, 0)), $('older-toggle').textContent];
snapshot.tickets_loading = 0; render();
console.log(JSON.stringify({before, after, hidden: $('tickets-loading').hidden, status: text($('status'))}));
""")
        self.assertEqual(output['before'], [['X (1)', 'today'], 'Show 1 older tickets', 'Loading 3 tickets from Asana…', False])
        self.assertEqual(output['after'], [['X (2)', 'today', 'old'], 'Hide older tickets'])
        self.assertTrue(output['hidden'])
        self.assertTrue(output['status'].startswith('2 tickets'))

    def test_support_table_lists_requests_or_one_muted_line_when_unavailable(self):
        output = run_page_js(self.TABLE_FIXTURE + """
load([]);
const down = [$('support-unavailable').hidden, $('support').hidden];
snapshot.support = [{name: 'Fix login', url: 'https://app.asana.com/0/1/5', requester: 'Rep One', section: 'New',
    assignee: null, created_at: new Date((now - 3 * 3600) * 1000).toISOString()},
  {name: 'Reset', url: 'https://app.asana.com/0/1/6', requester: 'Rep Two', section: 'Doing',
    assignee: 'Ann', created_at: new Date((now - 2 * 86400) * 1000).toISOString()}];
render();
console.log(JSON.stringify({down, text: text($('support-unavailable')), up: [$('support-unavailable').hidden, $('support').hidden],
  rows: $('support-body').children.map(row => row.children.map(text)),
  amber: byClass($('support-body').children[0], 'amber').map(text)}));
""")
        self.assertEqual(output['down'], [False, True])
        self.assertEqual(output['up'], [True, False])
        self.assertEqual(output['rows'][0], ['Fix login', 'Rep One', 'New', 'Unassigned', '3h'])
        self.assertEqual(output['rows'][1][3:], ['Ann', '2d'])
        self.assertEqual(output['amber'], ['Unassigned'])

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

    def test_needs_you_section_hides_when_empty_and_opens_the_decision(self):
        output = self.run_decision_js("""
const shown = [$('needs').hidden, text($('needs'))];
snapshot.decisions = []; render();
console.log(JSON.stringify([shown, $('needs').hidden]));
""")
        self.assertFalse(output[0][0])
        for part in ('Needs you · 1', 'Chief', 'Approve the delivery order for slice 2', 'Open'):
            self.assertIn(part, output[0][1])
        self.assertTrue(output[1])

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

    def test_page_references_every_endpoint_and_encoding(self):
        html = (ROOT / "kitty/fleetmap/page.html").read_text()
        for value in ["/api/state", "/api/action", "/api/assign", "/api/confirm",
                      "/api/promote", "/api/move", "/api/open-plan",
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
