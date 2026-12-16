# Fleet map: one table

Date: 2026-12-16. Status: approved by Hassan 2026-12-16 07:09 PT.
Replaces the graph screen of `2026-10-19-fleet-map-design.md`. The server, the session discovery and the "Needs you" data stay.

## Problem

The map shows 33 sessions, 29 of them idle, as nodes, boxes and lines.
Hassan cannot answer the two questions he opens it for:

1. Which sessions need me now?
2. What is each working session doing, and for which ticket?

Run IDs, "Projection v1, Chief must re-render", repeated "Coordinated from" cards and edges that cross the panels hide the answer.

## The screen

From top to bottom:

1. **Header.** One line: `4 working · 2 need you · 29 idle (hidden)`. A search box.
2. **Needs you.** One row per open decision, the same data as today. Each row: session, the ask in one sentence, and an **Open** button. This section is hidden when it is empty.
3. **Sessions.** One table, one row per session that is not idle:

| Column | Content | Source |
|---|---|---|
| Session | Session title, one line | Existing session name |
| Ticket | Ticket Triage task name, linked | See Decision 3 |
| Initiative | The ticket's Category value | Asana, same read |
| Status | `Working`, `Needs you`, `Stalled`, `Done` | Existing state |
| PR | PR number, linked, with its check state | Existing branch and PR data |
| Machine | `This Mac` or `laptop2` | Existing host |
| Last activity | `4m ago` | Existing |

Click a row to open the existing detail panel.

## Decisions

1. **A table, not a graph.** Rows sort by status (Needs you, Stalled, Working, Done), then by last activity.
   Why: a sorted table answers "what needs me" in one look. The graph needs reading.
2. **Idle sessions are hidden.** A `Show 29 idle` link at the bottom of the table shows them.
   Why: 29 of 33 rows are idle today. They are noise for both questions.
3. **The ticket comes from the session.** The ticket is the first Ticket Triage task URL in the session's transcript.
   TRACKING.md rule 2 makes each agent find or make its ticket before it starts work, so the URL is there.
   A session with no URL shows `No ticket` in amber.
   Why: no new file for agents to write. The amber cell also shows which sessions skip the tracking rule.
4. **Asana is read only.** The board reads the task name and the Category value with `ASANA_PAT_TOKEN` from `~/.config/nekotron/asana.env` (mode 600). It caches each task for 5 minutes. It never writes to Asana.
   Why: Ticket Triage stays the one record of status. The board only shows it.
5. **Remove from the first screen:** the node graph and its edges, the machine panels, run IDs, "Projection" lines, "Coordinated from" cards, repo boxes, and the memory and swap line.
   Why: none of them answers either question. Memory and swap move to the detail panel and the `?` help.
6. **One subagent is not one row.** A subagent shows as a count in its parent's Session cell (`+2 subagents`), not as its own row.
   Why: subagents made most of the clutter in the screenshot.
7. **`Done` rows stay until local midnight**, then leave the table.
   Ruling (Hassan, 2026-12-16).
8. **No token, no names.** When `asana.env` is missing, the Ticket cell shows the bare task URL and the Initiative cell is empty.
9. **A `Group by initiative` toggle** sits next to the search box. It is off by default and the browser remembers it.
   When on, the table shows one heading row per initiative with its row count. Sessions with no initiative go in a last group, `No initiative`.
   The sort inside each group, the idle rule, search and the Done rule do not change.

## Out of scope

- Writing to Asana or to a session from the table.
- An initiative view. The Ticket Triage **By Initiative** tab covers it.
- The run-status, gate and stage views of the 2026-10-21 revision. The detail panel keeps them.
