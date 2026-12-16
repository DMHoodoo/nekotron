from __future__ import annotations

"""Read Ticket Triage task names from Asana. GET only; never raises."""
import json
from pathlib import Path
import time
import urllib.request

ENV_PATH = Path.home() / '.config' / 'nekotron' / 'asana.env'
INITIATIVE_FIELD = '1218105409667296'
FIELDS = 'name,permalink_url,custom_fields.gid,custom_fields.enum_value.name'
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

    def lookup(self, gid):
        """Task name, initiative and URL, or None without a token or on failure."""
        now = self.clock()
        cached = self._cache.get(gid)
        if cached and cached[0] > now:
            return cached[1]
        value = None
        token = _token(self.env_path)
        if token:
            try:
                request = urllib.request.Request(
                    f'https://app.asana.com/api/1.0/tasks/{gid}?opt_fields={FIELDS}',
                    headers={'Authorization': f'Bearer {token}', 'Accept': 'application/json'})
                with self.opener.open(request, timeout=TIMEOUT) as response:
                    data = json.load(response)['data']
                field = next((f for f in data.get('custom_fields') or []
                              if f.get('gid') == INITIATIVE_FIELD), None) or {}
                value = {'name': data['name'], 'url': data['permalink_url'],
                         'initiative': (field.get('enum_value') or {}).get('name')}
            except Exception:
                value = None
        self._cache[gid] = (now + (HIT_TTL if value else MISS_TTL), value)
        return value
