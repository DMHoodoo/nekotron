# Plan: fleet map table

Spec: `docs/superpowers/specs/2026-12-16-fleet-map-table.md` (approved 2026-12-16).
Branch: `fleet-map-table`. Worktree: `~/Documents/GlowDevelopment/nekotron-wt-table`.
Tests: `python3 -m pytest tests -q` must pass on Python 3.9 and 3.14, as before.
YAGNI/KISS: build the smallest thing that meets the spec. Reuse the code next to the change. No new options or config beyond `asana.env`.

## Task 1: ticket URL from the transcript

- In `kitty/fleetmap/transcript.py`, add `ticket_gid: str | None` to `TranscriptFacts`.
- In `_consume`, set it once: the first Asana task URL in any message text that belongs to project `1211444894509484`,
  or any `app.asana.com/.../task/<gid>` URL when the project is not in the URL. Never overwrite it after it is set.
- Tests in the existing transcript test file: a URL in a user prompt, in an assistant reply, in a tool result; a second URL does not replace the first; no URL gives `None`.

## Task 2: read-only Asana client

- New `kitty/fleetmap/asana.py`, standard library only (`urllib`).
- Read `ASANA_PAT_TOKEN` from `~/.config/nekotron/asana.env`. No file or no line: every lookup returns `None`.
- `lookup(gid) -> {"name": str, "initiative": str | None, "url": str} | None`. Initiative = the enum name of custom field `1218105409667296`.
- GET only. Cache each gid for 300 seconds, a failure for 60 seconds. Timeout 5 seconds. Never raise into the collector.
- Call it from the slow refresh thread, never on the request path.
- Tests with a fake opener: hit, cache, failure cache, missing token.

## Task 3: model fields

- In `Collector._enrich`, add to each session node: `ticket` (from Task 2, or `{"url": ...}` only when the lookup is `None`), `subagents` (count of child subagent nodes), and `done_at`.
- Subagent nodes keep their data but get `hidden_row: true`, so the table skips them (spec Decision 6).
- `done_at`: the first snapshot time a node is `Done`. The page drops a Done row after local midnight of that day (Decision 7).
- Tests next to the existing model tests.

## Task 4: the table page

- In `kitty/fleetmap/page.html`, the first screen becomes, top to bottom: the header line, Needs you, the Sessions table (spec "The screen").
- Sort: Needs you, Stalled, Working, Done, then last activity, newest first. Idle rows are hidden behind `Show N idle`.
- `No ticket` shows in amber. The Ticket cell links to the Asana task.
- Row click opens the existing detail panel. Memory and swap move into the detail panel and the `?` help.
- Remove from the first screen: the graph, its edges, machine panels, run cards, "Projection" lines, repo boxes. Delete their code when nothing else uses it.
- Update or delete the page tests that assert the removed graph.

## Task 5: verify

- Run the full test suite on both Python versions.
- Start a test server from the worktree, open the board with Playwright at 1440 and 2560 widths, and save screenshots under `~/Documents/GlowDevelopment/nekotron/.superpowers/shots/fleet-map-table/`.
- Restore `~/.config/nekotron/fleet-map.server.json` afterwards: a worktree server overwrites it.
