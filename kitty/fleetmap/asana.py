from __future__ import annotations

"""Ticket Triage reads (never raise) and the four guarded writes."""
from datetime import datetime, timezone
import json
from pathlib import Path
import time
import urllib.request
from urllib.parse import quote

ENV_PATH = Path.home() / '.config' / 'nekotron' / 'asana.env'
INITIATIVE_FIELD = '1218105409667296'
WORK_TYPE_FIELD = '1221597216125504'
PROJECT = '1211444894509484'
SECTIONS = {'Backlog': '1214463235639574', 'New': '1211444894509485',
            'Blocked': '1214652258598662', 'Assigned': '1211445016375683',
            'In Progress': '1214087278398943', 'Pending Review': '1214652258598663',
            'Merged to Master': '1218203108147171', 'Closed': '1211445015690773'}
WORK_TYPES = {'Build': '1221597216125505', 'Support': '1221597216125506',
              'Maintain': '1221597123919809', 'Lead': '1221597123919810'}
FIELDS = ('name,permalink_url,created_at,completed,assignee.gid,memberships.project.gid,'
          'memberships.section.name,custom_fields.gid,custom_fields.enum_value.name')
PAGES = 30
HIT_TTL, MISS_TTL, TIMEOUT = 300, 60, 5


def _token(path):
    try:
        for line in Path(path).read_text().splitlines():
            name, _, value = line.partition('=')
            if name.strip() == 'ASANA_PAT_TOKEN' and value.strip():
                return value.strip().strip('"\'')
    except OSError:
        pass
    return None


class AsanaError(RuntimeError):
    """A write was refused or failed."""


class AsanaClient:
    def __init__(self, env_path=ENV_PATH, opener=None, clock=time.monotonic):
        self.env_path = env_path
        self.opener = opener or urllib.request.build_opener()
        self.clock = clock
        self._cache = {}

    def _get(self, url, token):
        request = urllib.request.Request(url, headers={
            'Authorization': f'Bearer {token}', 'Accept': 'application/json'})
        with self.opener.open(request, timeout=TIMEOUT) as response:
            return json.load(response)

    def _cached(self, key, load):
        """Run load(token) once per TTL; None without a token or on failure."""
        now = self.clock()
        cached = self._cache.get(key)
        if cached and cached[0] > now:
            return cached[1]
        value = None
        token = _token(self.env_path)
        if token:
            try:
                value = load(token)
            except Exception:
                value = None
        self._cache[key] = (now + (HIT_TTL if value is not None else MISS_TTL), value)
        return value

    def me(self):
        """The token owner's user gid, or None on failure."""
        return self._cached('me', lambda token: self._get(
            'https://app.asana.com/api/1.0/users/me?opt_fields=gid', token)['data']['gid'])

    def tickets(self):
        """Hassan's open tickets, plus those completed today, and unassigned New or Support ones; None on failure.

        One paged project list. Each task has `member` True (the list holds only Ticket Triage tasks).
        """
        me = self.me()
        today = datetime.now().astimezone().replace(hour=0, minute=0, second=0, microsecond=0)
        since = quote(today.astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'))

        def enum(task, field):
            found = next((f for f in task.get('custom_fields') or [] if f.get('gid') == field), None) or {}
            return (found.get('enum_value') or {}).get('name')

        def load(token):
            if me is None:
                raise AsanaError('unknown token owner')
            url = (f'https://app.asana.com/api/1.0/projects/{PROJECT}/tasks'
                   f'?completed_since={since}&limit=100&opt_fields={FIELDS}')
            rows = []
            for _ in range(PAGES):
                page = self._get(url, token)
                for task in page['data']:
                    membership = next((m for m in task.get('memberships') or []
                                       if (m.get('project') or {}).get('gid') == PROJECT), {})
                    section = (membership.get('section') or {}).get('name')
                    work_type = enum(task, WORK_TYPE_FIELD)
                    assignee = (task.get('assignee') or {}).get('gid')
                    if assignee == me or (assignee is None and (section == 'New' or work_type == 'Support')):
                        rows.append({'gid': task['gid'], 'name': task['name'], 'url': task['permalink_url'],
                                     'initiative': enum(task, INITIATIVE_FIELD), 'work_type': work_type,
                                     'section': section, 'completed': bool(task.get('completed')),
                                     'assignee': assignee, 'created_at': task.get('created_at')})
                url = (page.get('next_page') or {}).get('uri')
                if not url:
                    break
            return rows
        return self._cached('tickets', load)

    def forget(self, gid):
        """Drop a task from the cache so the next read asks Asana again."""
        self._cache.pop('tickets', None)
        self._cache.pop(gid, None)

    def _send(self, method, path, body, token):
        request = urllib.request.Request(
            f'https://app.asana.com/api/1.0{path}', data=json.dumps({'data': body}).encode(), method=method,
            headers={'Authorization': f'Bearer {token}', 'Accept': 'application/json',
                     'Content-Type': 'application/json'})
        with self.opener.open(request, timeout=TIMEOUT) as response:
            return json.load(response)

    def _write(self, gid, method, path, body, unassigned_ok):
        """Refuse a task outside Ticket Triage or assigned to someone else, then write."""
        token, me = _token(self.env_path), self.me()
        if not token or me is None:
            raise AsanaError('No Asana token')
        if not str(gid).isdigit():
            raise AsanaError('Bad task id')
        task = self._get(f'https://app.asana.com/api/1.0/tasks/{gid}'
                         '?opt_fields=assignee.gid,memberships.project.gid', token)['data']
        if not any((m.get('project') or {}).get('gid') == PROJECT for m in task.get('memberships') or []):
            raise AsanaError('The task is not in Ticket Triage')
        assignee = (task.get('assignee') or {}).get('gid')
        if assignee != me and not (assignee is None and unassigned_ok):
            raise AsanaError('The task is assigned to someone else' if assignee else 'The task has no assignee')
        try:
            self._send(method, path, body, token)
        except OSError as error:
            raise AsanaError(f'Asana write failed: {error}') from error
        finally:
            self.forget(gid)

    def complete(self, gid, unassigned_ok=False):
        self._write(gid, 'PUT', f'/tasks/{gid}', {'completed': True}, unassigned_ok)

    def move(self, gid, section, unassigned_ok=False):
        if section not in SECTIONS:
            raise AsanaError(f'Unknown section: {section}')
        self._write(gid, 'POST', f'/sections/{SECTIONS[section]}/addTask', {'task': str(gid)}, unassigned_ok)

    def assign(self, gid, unassigned_ok=False):
        self._write(gid, 'PUT', f'/tasks/{gid}', {'assignee': self.me()}, unassigned_ok)

    def set_work_type(self, gid, name, unassigned_ok=False):
        if name not in WORK_TYPES:
            raise AsanaError(f'Unknown work type: {name}')
        self._write(gid, 'PUT', f'/tasks/{gid}',
                    {'custom_fields': {WORK_TYPE_FIELD: WORK_TYPES[name]}}, unassigned_ok)
