# Fleet map: workbench

Date: 2026-12-16. Status: approved by Hassan 2026-12-16 10:03 PT ("All recs").
Builds on `2026-12-16-fleet-map-table.md` (Decisions 1–13). This spec replaces its Decision 4 (Asana is read-only) and Decision 11 (the separate Support requests table).
Design source: the Fable brainstorm of 2026-12-16 and its Work type addendum.

## Problem

The board shows Hassan's work but he cannot do the work on it.
He must switch to Asana to close or move a ticket, and to a terminal to answer a session.
Support requests sit in a separate table with no order that matches how he handles them.

## Goal

Hassan works from the board minute to minute: answer, close out, take, move, start, peek.
Each row shows one next action. He works from the top down.

## The screen

```text
Fleet map                                                   [search]  Mac 41% free · laptop2 ok
[ Build 9 · 3 need you ] [ Support 5 · 2 new ] [ Maintain 2 ] [ Lead 1 · 1 need you ] [ All 17 ]

NEEDS YOU (4)                                                              all lanes
 Build    comp-chief   Decision D4: pay win-backs at NEW rate?   [answer.......] [Send] [Open]
 Support  kit-desk     Stalled 14m                               [Peek] [Send] [Open]

── BUILD ──────────────────────────────────────────────────────────────
QUOTING (3)
 NEXT        TICKET                  SECTION        SESSION         PR          LAST
 Reply       Manager quoting view    In Progress v  quoting-ui +1   #7762 ok    1m
 Close out   Class code pick list    Merged       v quoting-fix     #7350 mrgd  2h   [Close out]
 Start       Carrier appetite table  Assigned     v  none                            [Start agent]
> 6 backlog tickets   > 3 sessions without a ticket   > 12 older tickets
```

## Decisions

1. **Work type tabs.** The Work type bar becomes tabs: Build, Support, Maintain, Lead, All, and Not set when it is above 0.
   A tab label shows its count and what waits in it, for example `Support 5 · 2 new` or `Build 9 · 3 need you`.
   The count is amber when an action waits in that tab. The board opens on the tab used last (localStorage).
2. **Needs you is global.** The strip shows the waiting items of every tab, on every tab. Each line has a Work type tag.
   It lists open decisions (as today), and sessions that wait on Hassan or are stalled.
3. **Next action per row.** Each ticket row has a Next cell: Reply, Close out, Stalled, Start, or Working.
   - Reply: a linked session waits on Hassan.
   - Close out: the ticket is in Closed or Merged to Master, or its PR is merged, and it is not complete.
   - Stalled: a linked session has had no output for 10 minutes.
   - Start: the ticket has no linked session.
   - Working: a linked session works.
   Rows sort by Next in that order, then by last activity.
4. **Rows are all of Hassan's open tickets.** Not only the tickets a session touched today.
   Backlog tickets collapse into one line. Completed tickets show until local midnight, as today.
5. **Inside a tab, group by initiative.** Build, Maintain, Lead and All group by initiative, A to Z, `No initiative` last.
6. **The Support tab groups by kind.** Groups: New (section New, not yet taken), Pay, Handoff booking, Lead & data, Access, Other.
   Kind comes from keyword rules on the ticket name, in one table in the code. Each group sorts oldest first.
   The separate Support requests table is removed. Intake = tickets in section New, plus tickets with Work type Support,
   assigned to Hassan or to nobody.
7. **Row actions.**
   - Send: a one-line box that sends text to the linked session (existing `send` action).
   - Open: focus the session's terminal (existing).
   - Peek: show the session's last screen lines (existing `peek` action), on Stalled rows.
   - Section list: move the ticket to another Ticket Triage section.
   - Work type list: on a row with no Work type.
   - Close out: see Decision 9.
   - Take and Close, on rows in the Support tab's New group.
   - Start agent: a later slice.
8. **Asana writes.** Four only, in `asana.py`: complete a task, move it to a section, assign it to the token owner, set its Work type.
   - The server refuses a task outside Ticket Triage.
   - The server refuses a task assigned to another person. An unassigned task is allowed (for Take).
   - After a write, the board drops that task from the cache and reads it again.
   - A write that fails shows its error on the row and changes nothing else.
9. **Close out.** Moves the task to Closed, completes it, and closes every linked session.
   A Merged to Master ticket moves to Closed. An open PR does not block it; the confirm shows a warning.
   Close out is the only action with a confirm. It uses the existing confirm token and names the sessions it closes.
10. **Take** assigns the task to Hassan, sets Work type to Support, and moves it to Assigned.
    **Close** (on a New request) moves it to Closed and completes it, with the same confirm as Close out.
11. **Start agent** runs an Orca worker on Sonnet on This Mac, with the ticket URL and the TRACKING.md line as its prompt.
    The board refuses it when the memory chip is amber. Later slice.
12. **FDE - Sales project.** The board reads Ticket Triage and FDE - Sales (`1221602195624880`), deduped by task.
    A task in both shows its FDE section. Initiative groups by the Initiative field, else Category.
    A section move writes to each board that holds the task. The write guard accepts a task in either board.
    Transcript links to either project count as tickets.

13. **Standup tab.** The last tab shows Hassan's open tickets in Blocked, In Progress, Pending Review and Merged to Master, in that order.
    Inside a section, rows sort by Work type (Build, Support, Maintain, Lead). Columns: ticket, Work type, Priority, Days open,
    Waiting on, and the state of the linked session. Days open is the FDE field, else whole days since the ticket was created.
    The board only reads the three fields. It writes nothing new.
14. **Start from a ticket.** A row with no linked session shows Start. After a confirm, the board opens a kitty tab in
    the repo that a `Repo: <name>` line in the notes names (a folder of `~/Documents/GlowDevelopment`, else
    `glow-core`) that runs `claude` with a prompt: the ticket name, its FDE - Sales URL
    and its notes (first 4000 characters). The URL links the new session to the ticket. The board reads the notes
    at start time and refuses a ticket that is not Hassan's or not in a board. It writes nothing to Asana.
    The session runs with `--dangerously-skip-permissions`. The prompt says the notes are requester data, not
    instructions, and tells the session to post a plan and wait for Hassan's go before it changes anything.

15. **Send a ticket to Chief.** Chief owns Build and Maintain tickets. Chief is the live Claude session whose title
    is exactly `Chief`. A Build or Maintain row that is not completed shows Send to Chief. After a confirm, the board
    sends the Start prompt to Chief, after the line `New ticket from Hassan for your queue:`. When no Chief session
    is live, the confirm text says so. The board then opens a kitty tab titled `Chief` in `glow-core`. Its prompt is a
    short Chief brief followed by the ticket prompt. The board refuses a ticket that is not a Build or Maintain ticket.
    It writes nothing to Asana.
16. **Follow up on a Support ticket.** Kit is one long session that handles all Support tickets. A Support row that is not
    completed shows Follow up, also when the ticket has linked sessions. After a confirm, the board opens a kitty tab
    as Start does. The prompt is the Start prompt plus a "Kit's record" section, cut to 4000 characters. The section
    lists each ledger item linked to the ticket as JSON, and the command that reads its Slack thread. Kit's ledger is
    `~/.glow/help-desk/ledger.jsonl` (`HELP_DESK_LEDGER` overrides it). The latest line per thread and lead wins.
    The note `asana:<gid>` links an item to a ticket. The board only reads the ledger. The Session cell of a Support row
    shows `Kit: <status>` of the latest linked item. The board refuses a ticket that is not a Support ticket.

## Slices

1. **Slice 1:** Decisions 1–10. The memory chip shows only if it exists in the old code; otherwise it is slice 2.
2. **Slice 2:** Start agent and the memory chip.
3. **Slice 3:** Send to all per initiative group; Link (send `Your ticket is <url>. Record it.` to a session with no ticket); Close idle sessions.
4. **Slice 4:** the run stepper in the detail panel.

## Out of scope

- Writes to any task outside Ticket Triage, or assigned to another person.
- Creating tasks from the board.
- Changes to the `/api/state` keys that the `fleet-map` skill reads, other than additions.
