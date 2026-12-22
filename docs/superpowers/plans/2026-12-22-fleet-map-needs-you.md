# Fleet map Needs you: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** The board opens on one list of what waits for Hassan.

**Architecture:** The page builds the list from `/api/state`. Session questions come from `last_said`, which the state already holds.
The server adds two things: more fields on each Kit item, and `prs`.

**Tech Stack:** Python 3.9 standard library, one `page.html`, `gh`.

**Spec:** `docs/superpowers/specs/2026-12-22-fleet-map-needs-you-design.md`

## Global constraints

- `/api/state` only gains keys. The `fleet-map` skill reads the others.
- The board never merges a PR and never answers Kit.
- Tests: `python3 -m unittest discover -s tests -p 'test_fleetmap_*.py'`. No test calls the real `gh`.

## Review focus

- A question mark only inside a URL: no row.
- A redraw while Hassan types: the text and the focus stay.
- A failed Send: the error shows on the row and the text stays.
- `gh` fails: the last good PR list stays.
- A Kit item without the new fields, or with a bad `due`: the row shows its type and no due time.

## Task 1: Kit fields and PRs in the state

Files: `kitty/fleetmap/tickets.py`, `signals.py`, `model.py`; tests `test_fleetmap_tickets.py`, `test_fleetmap_signals.py`, `test_fleetmap_model.py`.

- [ ] `kit_card()['mine']` items gain `title`, `ask`, `rec`, `due`, `closeOnly`. A `needs-info` item with an `ask` counts as Hassan's.
- [ ] `ReadyPrs(gh='gh', ttl=300.0).prs() -> list[dict]` with `number`, `title`, `url`, `repo`, `at`. It keeps the last good list on failure.
- [ ] `Collector(..., prs=None)` reads it in `refresh_slow`. The snapshot has `prs`.

## Task 2: The page

Files: `kitty/fleetmap/page.html`; test `test_fleetmap_page.py`.

- [ ] Tabs in `#views`: Needs you (default on each load), Tickets, Sessions. A search from Needs you opens Tickets.
- [ ] `sessionQuestion(node, now)` returns the last paragraph or null. It applies the 2-day limit and the dismissed list.
- [ ] `needItems()` returns decisions, sessions, Kit asks and PRs: due first, then oldest. Close-only Kit asks fold into one line.
- [ ] Rows: answer, Send, Open and Dismiss for a session; Open in Slack for Kit; Open PR for a PR.

## Task 3: Kit writes the fields

Files: `~/.claude/skills/glow-help-desk/scripts/ledger.py` (carry the fields forward) and `SKILL.md`.

## Task 4: Check the live page, then merge to master and restart the server
