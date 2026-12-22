# Fleet map: Needs you first

Date: 2026-12-22. Status: waiting for Hassan's approval of this document. Hassan picked approach A on 2026-12-22.

## Why

Hassan does not use the board. He asks for status in chat instead: about 100 status questions since 7 December.
On 22 December the board's decision list was empty while several decisions waited in chat and in Kit's DMs.

## Goal

The board opens on one short list of what waits for Hassan. He can answer or open each item from its row.

## The screen

```text
Fleet map                         [ Needs you 5 ] [ Tickets 40 ] [ Sessions 12 ]

NEEDS YOU (5)
 Due 1:30 PM  Kit      ACME CLEANING: move the handoff to 1:30 PM?
                       Recommended: yes, post the reply only          [Open in Slack]
 Due 2:30 PM  Kit      SAMPLE FOODS: move the handoff to 2:30 PM?
                       Recommended: no                                [Open in Slack]
              Session  FDE coordinator: Do you want me to close these four tickets?
                       [answer.........................] [Send] [Open] [Dismiss]
              PR       #7904 Past Lead column: approved, checks pass  [Open PR]
 > 5 Kit items only close a finished ticket
```

## Decisions

1. **First tab.** Needs you is the first tab and the default on each load. Today's ticket table and the session map move
   to the tabs Tickets and Sessions. They do not change.
2. **Session questions.** A row shows when a session's turn is over and one of the last three paragraphs of its last
   message has a question mark. The row shows the last such paragraph. Quoted drafts and URLs do not count. (Changed in
   the build: a check of 1,767 real turns showed that the last paragraph alone misses 25% of the questions.) The board already reads that message, so sessions change nothing.
   A row leaves when Hassan answers in the session or on the board, or selects Dismiss. A session that is quiet for
   2 days leaves the list. Sessions that wait on a permission prompt keep their row, as today.
3. **Kit asks.** An ask for a missing detail (`needs-info` with an `ask`) shows too. Each row shows the lead or subject, the ask, the recommendation and the due time. Kit writes four new ledger
   fields: `title`, `ask`, `rec`, `due`. An old item without them shows its type, as today.
4. **Kit answers stay in Slack.** The row opens the DM thread. A local answer would skip Kit's check that the reply
   is from Hassan.
5. **Close-only Kit asks** fold into one line, so they do not hide real decisions. Kit marks them with `closeOnly`.
6. **PRs.** A row shows for each open PR by Hassan that is approved and has no failed or pending check. It opens the PR.
   The board never merges. One `gh` search every 5 minutes supplies the list.
7. **Order.** Items with a due time first, soonest first. Then the oldest. A Kit item past its due time says "Expired".
8. **Run decisions** from the projections stay in the same list.

## Approaches

- **A. One Needs you list (picked).** It matches how Hassan works: he answers questions.
- **B. The same list in a Slack DM twice a day.** Least habit change, but weak for browsing. It is the next step after A.
- **C. A better layout of the current board.** Several rounds of this did not change his use.

## Not in this change

- The Slack DM (B).
- Today's handoffs. The SDMs own them and get their own ping. A handoff that needs Hassan arrives as a Kit ask.
- New ticket or session features.

## Check after one week

Count Hassan's status questions in chat, and the answers sent from the board. If the questions do not fall from about
8 a working day, stop work on the board and move the list to Slack.

## Builder's calls

- Dismissed rows are kept in the browser's local storage, by session and message time.
- Files: `kitty/fleetmap/tickets.py` (Kit), `model.py` (questions), `server.py` (PR list), `page.html`, their tests, and
  Kit's skill for the new ledger fields.
