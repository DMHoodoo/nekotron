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
10. **Rows are tickets, grouped by initiative.** Hassan's ruling: "By initiative then -> Ticket".
    This decision replaces Decision 3 and the session rows. It makes Decision 9 permanent, so the toggle is removed.
    - A session holds a set of tickets, not one.
      A ticket counts only when the assistant touched it: an Asana URL in assistant text, or a task gid in the input of an Asana tool call that names 3 tasks or fewer. A bulk call names many tasks and works on none of them.
      A URL in a user message, pasted text or a tool result does not count.
    - The table has one row per Ticket Triage task that a session worked on. Subagent work does not add rows.
      Asana decides membership. The board drops a task that is not in Ticket Triage.
    - Columns: Ticket, Section, Session, PR, Machine, Last activity.
      Section is the Ticket Triage section name.
      Session is the most recent session, with `+N` for the others. The PR and the machine come from that session.
      Last activity is the latest time any session touched the ticket.
    - Each group heading reads `Initiative (count)`. Groups sort A to Z. `No initiative` is last. Rows sort by last activity, newest first.
    - The table shows tickets that a session touched since local midnight today. One line, `Show N older tickets`, shows the rest. Search ignores this limit.
    - The board does not show a ticket row until Asana answers. Until then, one muted line reads `Loading N tickets from Asana…`.
      If Asana fails for a ticket, the row shows the task gid as its name.
      The board asks Asana about the newest tickets first.
    - A row whose Asana task is complete, or is in Closed or Merged to Master, shows until local midnight of its last activity.
    - Sessions with no ticket leave the table. A collapsed line `Sessions without a ticket (N)` lists them.
    - The Needs you strip and the search box stay. Search also matches the ticket name, section and initiative.
    Why: Hassan tracks work by ticket. One session often works several tickets, and a pasted link is not work.
11. **A Support requests table** sits below the ticket table. It is read only.
    - It lists incomplete Ticket Triage tasks in the section New, and incomplete tasks in any section where the Support custom field is set.
    - Columns: Ticket (link), Requester (the task creator), Section, Assignee, Age since creation. An empty assignee shows `Unassigned` in amber.
    - Rows sort oldest first.
    - The board caches the result for 5 minutes, like the ticket lookups.
    - When Asana fails, the table shows one muted line, `Support requests unavailable`. The rest of the page does not change.
    Why: support requests wait in the same project. The age shows which one waits longest.

## Out of scope

- Writing to Asana or to a session from the table.
- An initiative view. The Ticket Triage **By Initiative** tab covers it.
- The run-status, gate and stage views of the 2026-10-21 revision. The detail panel keeps them.

12. **Both tables show only Hassan's tickets** (Ruling Hassan 2026-12-16). The ticket table keeps a ticket only when its Asana assignee is the token owner. The support table keeps requests assigned to the token owner or to nobody, so new requests still show for triage.

13. **A Work type bar** sits above the ticket table (Ruling Hassan 2026-12-16).
    - The Asana custom field Work type has the values Build, Support, Maintain and Lead. Only Hassan's tickets have a value.
    - The bar shows one button for each value, in this order: Build, Support, Maintain, Lead. Each button shows its count.
    - A count covers the ticket rows that the table shows now, after the older-ticket limit and the search.
    - A ticket with no value counts as `Not set`. The bar shows that button only when its count is more than 0.
    - A click on a button filters the table to that value. A second click clears the filter. The button of the active filter shows as pressed.
    - The browser remembers the choice.
    - The table keeps its grouping by initiative. It has no Work type column.
    - The Support requests table does not change.
    Why: Hassan asks how much of his work is build, support, maintenance and lead work. One click answers it.
