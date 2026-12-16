from __future__ import annotations

"""Read Ticket Triage task names from Asana. GET only; never raises."""
import json
from pathlib import Path
import time
import urllib.request

ENV_PATH = Path.home() / '.config' / 'nekotron' / 'asana.env'
INITIATIVE_FIELD = '1218105409667296'
WORK_TYPE_FIELD = '1221597216125504'
PROJECT = '1211444894509484'
NEW_SECTION = '1211444894509485'
SUPPORT_FIELD = '1211264792226770'
FIELDS = ('name,permalink_url,completed,assignee.gid,memberships.project.gid,memberships.section.name,'
          'custom_fields.gid,custom_fields.enum_value.name')
SUPPORT_FIELDS = ('name,permalink_url,created_at,created_by.name,assignee.gid,assignee.name,'
                  'memberships.project.gid,memberships.section.gid,memberships.section.name,'
                  'custom_fields.gid,custom_fields.display_value')
SUPPORT_PAGES = 20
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

    def lookup(self, gid):
        """Task name, initiative, work type, Ticket Triage section and URL, or None on failure.

        `member` is False when the task is not in Ticket Triage; `mine` is False when
        it is assigned to someone else or nobody, and None when the owner is unknown.
        """
        me = self.me()

        def load(token):
            data = self._get(f'https://app.asana.com/api/1.0/tasks/{gid}?opt_fields={FIELDS}',
                             token)['data']
            def enum(gid):
                field = next((f for f in data.get('custom_fields') or [] if f.get('gid') == gid), None) or {}
                return (field.get('enum_value') or {}).get('name')
            membership = next((m for m in data.get('memberships') or []
                               if (m.get('project') or {}).get('gid') == PROJECT), None)
            return {'name': data['name'], 'url': data['permalink_url'],
                    'initiative': enum(INITIATIVE_FIELD), 'work_type': enum(WORK_TYPE_FIELD),
                    'section': ((membership or {}).get('section') or {}).get('name'),
                    'completed': bool(data.get('completed')), 'member': membership is not None,
                    'mine': None if me is None else (data.get('assignee') or {}).get('gid') == me}
        return self._cached(gid, load)

    def support(self):
        """Open support requests assigned to the token owner or to nobody, oldest first, or None on failure."""
        me = self.me()

        def load(token):
            url = (f'https://app.asana.com/api/1.0/projects/{PROJECT}/tasks'
                   f'?completed_since=now&limit=100&opt_fields={SUPPORT_FIELDS}')
            rows = []
            for _ in range(SUPPORT_PAGES):
                page = self._get(url, token)
                for task in page['data']:
                    membership = next((m for m in task.get('memberships') or []
                                       if (m.get('project') or {}).get('gid') == PROJECT), {})
                    section = membership.get('section') or {}
                    flagged = any(f.get('gid') == SUPPORT_FIELD and f.get('display_value')
                                  for f in task.get('custom_fields') or [])
                    assignee = (task.get('assignee') or {}).get('gid')
                    if (section.get('gid') == NEW_SECTION or flagged) and assignee in (None, me):
                        rows.append({'name': task['name'], 'url': task['permalink_url'],
                                     'requester': (task.get('created_by') or {}).get('name'),
                                     'section': section.get('name'),
                                     'assignee': (task.get('assignee') or {}).get('name'),
                                     'created_at': task['created_at']})
                url = (page.get('next_page') or {}).get('uri')
                if not url:
                    break
            return sorted(rows, key=lambda row: row['created_at'])
        return self._cached('support', load)
