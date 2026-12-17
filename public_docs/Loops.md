# Loops: planning, delivery and history

A Loop is one feature or coherent change initiative inside a Board. It owns its Kanban, its
columns, its Tickets and its planning documents. A Board is the container; the Board's SQLite
database is the storage boundary.

## Board governance modes: Strict and Fasttrack

Every project board runs in one of two governance modes, chosen when the board is created or edited
by a signed-in person:

- **Strict** (default): every planning gate, POC decision review and formal QA step runs as
  described below. Every Loop uses `execution_policy: gated`.
- **Fasttrack** (opt-in): designed for solo builders and rapid local iteration with minimal context
  switching while keeping full history and traceability:
  - **Merged Analysis and RoadMap gate (`analysis_gate`, default on Fasttrack):** approving the
    Analysis is the sole planning gate; once a validated RoadMap is submitted or generated from
    that approved Analysis, it auto-publishes its planned Tickets to the Kanban without a second
    manual approval click.
  - **Optional `autopilot` policy (per board default or per Loop):** lets a Loop proceed from Info
    through Analysis, RoadMap and Tickets automatically, pausing only when a Ticket hits a line on
    the Loop's stop list.
  - **One-click closing with opt-in QA:** a planned Loop on a Fasttrack board can close in one step
    with `qa_status: fasttrack_verified` (no mandatory external attestation form and no forced QA
    cycle), optionally approving the open POC decisions (`kind: decision`, never `missing`) in the
    same transaction; a close is final. Formal QA remains available as an opt-in choice whenever needed.
  - **Bulk actions:** signed-in people can approve all open POC decisions at once
    (`POST .../poc-decisions/answer-all`) and confirm all ready, unblocked human-only Tickets in one
    call (`POST .../confirm-all`, or only the ones named in `card_ids`, each at the version in
    `versions`). An authorized Fasttrack key does the same through `fasttrack_decide`, naming the
    POC decisions, or the Tickets with their versions, the person was shown; the ones it does not
    name are left and reported.
  - **Chat-driven decisions:** when `TRALALA_EDITOR_DECISIONS=true` and a key holds `loops:decide`,
    `fasttrack_decide` carries out explicitly requested daily decisions on Fasttrack boards with
    full `taken_through` (`via: fasttrack_key`) audit, each call naming what the person was shown ([Security defaults](Security_defaults.md#fasttrack-boards-and-chat-driven-decisions)).

```text
Board
  Loop: Email verification
    Draft -> Analysis review -> Planning -> RoadMap review -> Ready -> In progress
      -> Awaiting QA -> Completed
    Kanban: Backlog | Todo | In progress | Review | Done
    Phases: planning groups that appear in the RoadMap and on Tickets, never as columns
  Loop: Fix a typo (without a plan)
    Draft -> In progress from its first Ticket -> Completed in one decision, no QA
```

## The Loop page

The Loop page shows the Loop's name as its title, its key and stage under it with how many Tickets
are done, and one line on what the Loop waits for ("Waits for you to approve the analysis", "2
Tickets ready to start"). Beside it sits at most one primary button, the person's next decision:
**Approve analysis** or **Approve RoadMap** opens that document on the Plan tab, because an
approval binds to the revisions on screen and the header approves nothing unseen; **Accept work**
and **Finalize Loop** open the completion dialog, and **Close Loop** opens the one that closes a
Loop without a plan ([A Loop without a plan](#a-loop-without-a-plan)). Everything else is in the quiet
**Loop actions** menu: **Edit Loop**, **Loop agents**, **Finalize Loop** (**Close Loop** in a Loop
without a plan; when it is not the primary button),
**Save columns as template**, **Board activity**, **Export board** and **Cancel Loop**. A completed
Loop greys out what would change it ("The Loop is read-only").

Four tabs follow, each kept in the address (`?tab=kanban`, `?tab=plan`, `?tab=notes`, and the
Decisions tab likewise), so a link opens the same view:

- **Kanban**: the Loop's columns and their Tickets. A column's heading is its name with its count;
  **Rename column**, **Archive column** and **Make review column** (**Clear review column** on the
  Loop's review column, which reads *Review column* under its name;
  [Sending work back](#sending-work-back)) sit in its quiet menu, and **Add card** and **Add
  column** are quiet controls at the end.
- **Plan**: **Planning documents** (**Info**, **Analysis**, **RoadMap**; `?doc=` names the one
  shown, by default the one the stage is about). The plan's Tickets are on the **Kanban**; the
  Loop's header names the human Tickets that hold a Phase up, and a Ticket shows what it waits for.
  Under **Info**, **Stops** is the Loop's stop list: the only things that stop its work
  ([POC decisions and the stop list](#poc-decisions-and-the-stop-list)).
- **Decisions**: the POC decisions taken while the work went on and what is missing from a person,
  for you to answer ([POC decisions and the stop list](#poc-decisions-and-the-stop-list)).
- **Notes**: the Loop's log of notes ([Notes](#notes)).

`?card=<card_id>` opens a Ticket over any tab ([The Ticket view](#the-ticket-view)), and
`?dialog=completion` opens the completion dialog ([Links to a decision](#links-to-a-decision)).

A Ticket on the Kanban shows the first line of its face: the title in two lines at most, its plain
summary muted under it, and a bottom row with the key, *Needs input* or *Blocked* only when it
waits (the reason on hover), *No report* while a key (an API token) that took it has not reported
on it since (on hover, the day the key took it and that a comment, a wait or a completion is a
report; it goes away by itself when the report comes), *Sent back* while a person's return of its
work stands (on hover, who sent it back, when and the start of the reason), *Needs a person* for a
person's task,
*Unplanned* for a Ticket outside the plan (never in a Loop without a plan, whose Tickets are its
own work), *QA*, the priority and the due date when set (red when overdue), *done* with a check
once it is completed, and the owner's initials on the right. Labels, checklists and comment counts
are in the Ticket, not on the card.

The page follows its board: what an agent or another person changes shows within five seconds on
the Kanban, in the header and in Notes while the tab is visible, and at once when you come back to
the tab. A change waits while a dialog is open. What you may be deciding on is not replaced under
you: an open Ticket stays as you opened it, and when a planning document on screen is no longer the
current one the Plan tab says "The planning documents have changed since this page read them."
with **Show the latest** (a document handed in while the tab showed none appears by itself).
**Refresh**, the round-arrow button in the top bar of every page, reads everything the page shows
again without loading the page anew, so a draft and an open Ticket stay.

## The five documents

| Slot | Author | Purpose |
| --- | --- | --- |
| `info` | A person, or their worker through `write_info` while the Loop is `draft` or `analysis_review` | Notes, requirements, links, constraints and the desired outcome. Once planning has started only a person edits it, and a new revision makes the approvals built on it stale. |
| `analysis_ai` | Tralala's analysis agent (`run_analysis`), or your worker through the same candidate route (`write_analysis`, `POST …/candidates`) | Structured technical findings with stable ids, evidence sources, assumptions and options. |
| `analysis` | A connected worker, the Loop's analysis agent, or rendered by the server | A decision brief for the person who decides: can it be done, what stands in the way, for and against, what to decide, a recommendation. Written from `analysis_ai`; no ids, paths or code. |
| `roadmap_ai` | Tralala's RoadMap agent (`run_roadmap`), or your worker through the same candidate route (`write_roadmap`) | Validated structured plan: numbered Phases, planned Tickets, dependencies and human gates. |
| `roadmap` | A connected worker, the Loop's RoadMap agent, or rendered by the server | The plan's goal in one line, what is true when it is done; the review shows the Phases and Tickets under it and counts them. Written from `roadmap_ai`. |

Every revision is immutable. The current revision and the approved revision are separate pointers,
and an approval is a recorded human decision bound to exact revision ids and content hashes. A
candidate from a worker is not a second kind of document: it has the same schema, validation,
human view and review as one Tralala's agent writes, and nobody approves it but a person.

The Loop is the plan. Nothing a worker plans or logs is a file in a repository: the intent is the
Info, the plan is the RoadMap and its Tickets, progress is a comment on a Ticket, what belongs to
the Loop as a whole is a note, and work found along the way is a Ticket outside the plan.

A person and a model read differently, so the analysis and the RoadMap each have two views: the
technical one (`analysis_ai`, `roadmap_ai`), complete and unchanged, and a short **brief** for the
person who decides. The analysis brief is a sign, read in the order a decision is made:

| Part | Field | Limit |
| --- | --- | --- |
| In short | `verdict` (`yes`, `yes_with_conditions`, `no` or `unclear`) and `verdict_line` | the line in at most 20 words, on one line |
| Why | `obstacles`: business, technical, security, legal, people and time; only obstacles that exist | at most 3 |
| What you decide | `decisions`: each a question to the person | at most 5, each on one line |
| How big | `size`: `small`, `medium` or `large`, and why | one sentence |
| For and against | `pros` and `cons` | at most 3 each |

Every item holds at most 140 characters. The brief also keeps a sentence why (`verdict_reason`),
the highlights and a recommendation, which the sign does not show. A question reads like "Do we
keep the addresses of people who never confirm, and if so, for how long?". The RoadMap brief is
its goal alone (`goal`): what is true when the plan is done, in one line of at most 20 words. The
review shows the Phases and their Tickets under it and the number of Tickets beside it, so the brief
repeats none of them; a RoadMap brief written before the goal shows only its summary. The brief is
the revision's payload, and its Markdown rendering is the revision's text.

Each item of an analysis brief names the findings it rests on (`finding_ids`); those ids carry the
traceability and are never shown in the text. Every brief is checked before it is stored: together
the items of an analysis brief name every finding of category risk, blocker, legal, security,
question or decision and no id the technical analysis lacks, a RoadMap brief's goal is one line of
at most 20 words, and the text of either holds no finding id (`F01`, `[F01]`), other id, file path
or code. A new analysis brief is held to the sign
first: one that breaks a limit is refused with `422 brief_invalid`, one message per field and rule
("Brief, obstacles: 4 items, at most 3."), and the content problems of the same brief follow them,
so one round fixes everything. A brief that keeps the sign but breaks coverage, an id or the
wording is `422 brief_rejected` with every problem named by its field. A brief stored before the
sign existed is read as it is and never checked again.

Who writes the brief: a connected worker, which may hold its organisation's own sources, policies
and decisions, gives it as `brief` with `write_analysis` or `write_roadmap`, which require it, or
later with `write_brief`; then no board agent is asked. Otherwise (a generation run, or a candidate
a person hands in without one) each new `analysis_ai` or `roadmap_ai` is
first rendered from its structure (provenance `rendered`), and the Loop's analysis or RoadMap agent
writes the brief in a run of its own (purpose `analysis_human` or `roadmap_human`): it gets the Info
and the technical revision, no repository, and answers the brief's JSON schema, which shows the size
and the verdict line as required. An analysis brief's request ends with the ids of the findings its
items must name, so the model checks a list instead of working it out. A brief that breaks
a rule is sent back once with the problems named; if it still breaks one, the run fails with
`brief_invalid` (the sign) or `brief_rejected` and the rendered view stays. A board without an enabled agent keeps the rendered
view. The scope cannot be approved while that run is queued or running
(`409 generation_in_progress`); an approved scope is not rewritten by a token until a person
requests changes or resets it. A person may rewrite a brief at any time, and writing a brief never
approves it: a new brief needs a new review.

On the Plan tab, **Analysis** switches between **For people** (the brief) and **For AI** (the
technical analysis). The brief has its own **For you | Raw text**. For you is the sign, in order:
**In short** (the verdict and its line), **Why** (each obstacle with its level), **What you
decide** (each question, with the findings it rests on as small chips that name them), **How big**
and **For and against**. Raw text holds the findings as they were written and the technical
analysis as JSON. The brief ends with **Approve analysis** and the line naming what it approves
("Approves revision 3 of this analysis, written from technical revision 2."); **Request changes**
sits under it with an optional feedback field.

**RoadMap** is reviewed the way a Ticket is read, so its switch is **For you | Raw text** instead
of For people and For AI. For you is **In short** (the brief's goal and the number of Tickets; the
plan's own summary when nobody wrote a brief) and one section per Phase (*Phase 2 · Sign-in*, its Ticket count and its objective) with
a row per Ticket: the title, its summary, the key, *Needs a person*, where the work is done and
what it waits for. A row opens to the Ticket's face (the steps, **Why it is needed**, **If we skip
it**, **Pro and con**), read only; a Ticket written without a face shows its objective, with its
acceptance criteria behind **More**. Raw text is the technical RoadMap with the plan as JSON. The
decision is **Approve RoadMap · 3 Tickets**, with the count of what it publishes and the line
"Revision 2 of 7 Nov 2026. Approving publishes its 3 Tickets to the Kanban." under it, beside
**Request changes**.

**Regenerate RoadMap**, beside them, writes the RoadMap again from the approved analysis, with the
text in the feedback field as the run's instructions ("One person does the work; there is no legal
team."), also after the RoadMap was approved and its Tickets published. The approved plan stays in
force until the new RoadMap is approved; until then its revision shows *Needs a new review*. When
the new plan is published, every Ticket of the earlier plan that it leaves out and nobody has
touched (never moved or edited, nobody assigned, not completed, and no comment, checklist,
attachment, note or discussion on it) is removed from the Kanban. A Ticket somebody worked on stays,
and the Loop's activity names which were removed and which were kept. Ticket keys are never used
twice, so the new plan's keys go on from the old ones.

A document carries a label: *Written by* its author, or *Rendered from the structure*. A revision
written before briefs existed still shows as Markdown, labelled *Earlier format*. **Rewrite for
people** starts the board agent's run again for
the current technical revision; when it cannot, it says why (*Approved: request changes or reset to
rewrite*, *Writing for people...* while a run is on). While one runs, the tab says so and approval
waits for it.

Once the plan executes (`ready`, `in_progress`, `awaiting_qa`), a person or a worker may still add
a Ticket *outside the plan*: it is keyed `<LoopKey>-UNP-<nnn>`, carries an **Unplanned** badge, is
listed in readiness (`unplanned`), and never blocks
a Phase or the Loop's completion; accepting the implementation names the ones still open, and in
the completed Loop they read **Not done**. A Loop
whose plan is not executing refuses a new Ticket with
`409 plan_change_required`. A Loop without a plan takes one, keyed the same way, and one that has no
analysis or RoadMap either then runs it without a plan ([A Loop without a plan](#a-loop-without-a-plan)).

Changing an input invalidates what depended on it: a new Info revision makes the analysis pair and
both RoadMap views stale, the Loop moves to `replanning`, and execution transitions are rejected
with `409 plan_change_required` until a replacement plan is approved.

Withdrawing an approval is the heavier action: **Reset analysis** and **Reset RoadMap** are the
red buttons beside each review, on the left of its decision. Both are available for a draft as well as for an approved document. A
reset is not a rejection: a rejection keeps the text and asks for changes, while a reset clears it.
Any approval behind the text is superseded and kept as history, the scope's documents are replaced
by an empty draft, and every approval that depended on them is cleared — so a reset analysis has
to be generated again before a RoadMap can be. The RoadMap is the plan, so **Reset RoadMap** also
takes the plan off the Kanban: no plan is in force any more, every Ticket a plan published that
nobody touched is deleted, and the others (started, assigned, completed or with a comment, a
checklist, an attachment, a note or a discussion) are archived, so what was done on them can be
restored. A Ticket added outside the plan stays, and a Ticket key is never used again. A RoadMap
whose text is already empty can still be reset while its plan is on the Kanban. Because the text
is retired rather than edited, a reset asks for confirmation first (**Reset and clear**), and the
RoadMap's confirmation says how many Tickets leave the Kanban.

## A Loop without a plan

A small change needs no Info, analysis or RoadMap: add a Ticket to a new Loop and the Loop runs its
Tickets without a plan. Nothing is chosen when the Loop is created; the first piece of work decides
the path.

- **When it applies.** A Loop with no plan, no analysis and no RoadMap is under way as soon as it
  holds a Ticket that is not archived: its stage is `ready` from its first Ticket and `in_progress`
  once one of them is done (the stage chip reads **In progress** for both). Info does not count, so
  a Loop whose Info is written runs without a plan too. An analysis or a RoadMap written for it,
  handed in or generated, puts it on the planned path instead, and archiving every Ticket it holds
  takes it back to `draft`.
- **How it is marked.** **Without a plan** stands beside the stage in the Loop's header, in its row
  on the board page and in its row under **Waits for you** on the dashboard; the Loop, its Loop
  summary and its history record say `without_plan: true`. The Plan tab opens on the Info, since
  there is no RoadMap to show.
- **Its Tickets.** Every Ticket added to it, by a person (**Add card**) or a worker
  (`create_ticket`), is keyed `<LoopKey>-UNP-<nnn>` and is the Loop's own work: it counts in the
  header's Tickets done, and no card carries the *Unplanned* badge. A worker key may add and work
  them, but from the first Ticket on the Info is a person's to edit (`write_info` answers
  `403 human_action_required`).
- **Closing it.** Once every Ticket is done, the header says "Waits for you to close the Loop" and
  offers **Close Loop**; while Tickets are open, **Close Loop** is in **Loop actions**. The dialog
  **Close** *key* is one decision: "One decision closes a Loop without a plan. No QA is asked for."
  It lists the Tickets that are still open, each with **Done** and **Not done** (and **All done**,
  **All not done** for several), and **Close the Loop** waits until each one has an answer. A
  Ticket marked **Done** is completed by the closing; one marked **Not done** stays as it is and
  reads **Not done** in the closed Loop. The choices hold for the Tickets the dialog showed: when
  another Ticket is open by the time the person closes, or one of them is done, the Loop is not
  closed, the dialog shows the new list and the person chooses again. Only a signed-in person
  closes a Loop; a key is refused (`403 human_action_required`).
- **Its history.** Closing completes the Loop, which is read-only from then on, and Board history
  shows its record with **Closed without a plan** in place of the QA result. The record says
  `qa_status: not_run`, and a Ticket the Loop was closed without is kept with the disposition
  `not_done`.

## Who does the work, and a Ticket's state

Tralala never does the work and never looks as if it does. Its own agents keep the board in order
and write decision support (an analysis, a RoadMap, a discussion); a person always owns a Ticket,
and a coding agent is a tool in that person's session, not a system that picks Tickets and moves
on by itself. So no field, label, count or text names an agent as the one who does a Ticket.

Three questions stay apart, and a fourth answer is computed from them:

- **Where the work is done** (`workplace`): `codebase` (in a repository, so it can be taken in a
  coding session), `outside` (another system or the world outside) or `unknown`, which every
  Ticket created before the field existed reads.
- **What it waits for** (`waiting_for`): `nothing`, `decision`, `information`, `access` (a system,
  key, account, setting or machine) or `third_party` (a supplier, a customer, a lawyer, ...), with
  a short reason and who set it when. Anyone who may edit the Ticket sets a wait; the person who
  answers clears it, and a Ticket that waits is not completed (`409 ticket_waiting`).
- **Its area**: labels. A board created without a template starts with Development, Architecture,
  UX, QA, Security, Operations, Documentation, Data, Product, Business, Economy, Legal, Support,
  Communication and Research (`TRALALA_DEFAULT_LABELS`); existing boards keep theirs.
- **Its state**, never stored or set by hand: `needs_input` when it waits for a decision,
  information or access; `blocked` when an earlier Ticket, Phase or pre-Phase gate is unfinished or
  it waits for a third party; `ready` otherwise. `needs_input` wins over `blocked`, because a person
  can answer now. A completed Ticket has none. A Ticket that was never completed before its Loop
  was completed or cancelled is `not_done` (**Not done** on its card): it stays as it was left, it
  never counts as done, and it waits for nobody.

`human_action_required` stays apart: it says the task itself is a person's, and such a Ticket can
be ready. Two lists follow: work for a coding session (`workplace` codebase, `state` ready, not a
person's task), and what needs a person (`needs_person`: needs input, or ready and a person's task).
The RoadMap gives each planned Ticket its starting workplace, wait and labels; the plan describes,
it never assigns.

In the Ticket view the rail shows the state under the column (*Ready*, *Needs input* or *Blocked*,
with what holds it up), and **Work is done** under Details says where the work is done (*In the
code base*, *Outside the code base*, *Not decided*). **Mark as waiting** in the actions row, or
*Mark as waiting…* in the rail, asks what it waits for (*A decision*, *Information*, *Access*, *A
third party*) and why (required, at most 500 characters). A worker marks one with
`set_ticket_wait` only for a line of the Loop's stop list, which the wait then names
([POC decisions and the stop list](#poc-decisions-and-the-stop-list)). **Clear the wait** is a
person's: a token
can neither clear nor replace a wait (`403 human_action_required`), and **Mark complete** stays off
while one is open ("Clear the wait first"). The Kanban card shows *Needs input* or *Blocked*.

A Ticket the plan blocks lists what holds it up under its state, **Held up by**: every open Ticket
that has to be done first, the ones behind those included, each with a link that opens it and the
button for what it needs now. That is **Confirm** for a person's task, **Complete** for any other,
**Clear wait** while it waits, and **Restore** for an archived one. A Ticket in the list that waits
for earlier work itself keeps its button off, with the reason beside it, below the ones that can be
pressed, so the list is worked from the top. The buttons are the other Ticket's own actions: the
plan's order and every other rule hold as they do in that Ticket's view.

## POC decisions and the stop list

What stands in the way of work is one of three kinds, and only the last stops it.

- **A POC decision** is a choice that can be changed afterwards: two reasonable solutions, a name,
  a default, a layout, an order of work, how to read an unclear requirement. The one who works
  takes the one good practice points to, writes it down and goes on, so you judge it when there is
  a result to look at instead of answering a question before anything exists. Each says what was
  chosen, why, the alternative and how it is changed afterwards, and what other work builds on it.
  The agent that writes a RoadMap on a Strict board is told the same, so such a choice never
  becomes a person's Ticket: a human-only Ticket is for what only a person can do or decide.
- **Something missing from a person** is what only you can provide: an API key, an account,
  access, a file, a fact about your business. The work goes around it and says how, and what is
  done once it is there. A secret never belongs in it; give the key where it is used.
- **A real stop** is only what the Loop's stop list names. Until you write one, a Loop has the
  default list: *Deployment to production*, *Deleting data*, *Money*, *Something sent to people
  outside* and *A new kind of personal data*. A worker never decides that something else is a
  stop. A stop is a wait on a Ticket that names its line, and it stays until you clear it.

Neither a POC decision nor something missing ever blocks anything. Each is keyed
`<LoopKey>-POC-<nnn>` and, when it was taken on a Ticket, names that Ticket. They are written as
plain text for you, at most three sentences a field; the technical detail is behind it for the
AI.

**Decisions** on the Loop page lists them in the order to review them: open ones other work builds
on first, then what is missing, then the other open ones, then the answered ones. One is due for
review once every Ticket of the Loop is done, or, when other work builds on it, once the Phase of
its Ticket is complete. Answer each one with **OK** or with feedback. Feedback becomes a new Ticket
in the Loop's first column, with the decision as its basis, and the worker picks it up like any
other; a decision answered with feedback is answered for good, while one answered OK can still get
feedback later. Only a signed-in person answers: a key is refused (`403 human_action_required`),
even one that may decide in the editor. Once every Ticket is done, the Loop's summary says how many
wait for your review.

**Stops**, under **Info** on the Plan tab, is the Loop's stop list. Write it as one line a stop, at
most 12 lines of at most 140 characters each and no line twice; an empty list means nothing stops
this Loop's work. Writing it is a person's at every stage of a Loop that still takes writes, and
every change is in the Loop's activity.

### The work instruction

The stop list says what stops the work; the Loop's **work instruction** says how far the work goes
in the repository: a branch, a merge, a push, a deploy. Until you choose one, a Loop has the
default: *Work on a branch of this Loop's own: build and commit there as far as you can, and do not
merge it, push it or deploy it. Then go on with the other Loops that have Tickets assigned to you,
each on a branch of its own.* You may instead give the Loop one of your own saved instructions, or
a text for this Loop alone. You keep up to 20 saved instructions, each a name of at most 60
characters on one line and a text of at most 1 000 characters; the text is written for an agent,
so branch names, commands and paths are fine in it. The Loop keeps a copy of the text, so editing
or deleting a saved instruction later changes no Loop, and everyone who reads the Loop reads the
text. Choosing it is a person's at every stage of a Loop that still takes writes, and the Loop's
activity names who chose which kind, never the text.

An agent reads the work instruction with the Loop's overview and is told to keep within it.
Tralala never sees the repository, so it cannot check that an agent does: like the stop list, it
is an instruction. The stop list still stops what it names, whatever the work instruction says.

A Ticket held up only by your confirmation of earlier work, a human-only Ticket before it that you
have not confirmed yet, is ready: it can be worked and completed. It then shows as done, awaiting
your confirmation (*Awaiting confirmation* on its card, and in its status the Ticket it waits for),
until you confirm that earlier Ticket.

## A Ticket's face for people

Every Ticket a RoadMap plans ends with its **face**: what a person reads of it by default. It is a
fixed template, the same for every writer (a RoadMap handed in by a worker, one written by the
Loop's RoadMap agent, a worker's Ticket outside the plan and a person's edit):

| Field | What it says | Limit |
| --- | --- | --- |
| `summary` | what the Ticket means | at most 20 words |
| `why` | why it is needed | at most 3 sentences |
| `if_skipped` | what happens if we skip it | at most 3 sentences |
| `pros` | for | at most 3 points |
| `cons` | against | at most 3 points |
| `steps` | what will be done, concretely | 1 to 5 steps |

Every field is plain text for a person: no code fence, code span, file path, file name, UUID, id or
code symbol (`snake_case`, `camelCase`, `()`, `::`, `->`). A step names what changes for the person,
never where in the code: "Under each open question, put an answer field and a Go on without my
answer button." keeps the template, "Add QuestionList to BriefView.tsx." breaks it. A Ticket that
needs more than five steps is split into another Ticket when the RoadMap is written. Files, tables,
routes and symbols belong in the acceptance criteria and the evidence, which stay text for the AI.

The server holds every writer to the template and counts words and sentences itself; nothing
judges the text with a model. A face that breaks it is refused with `422 face_invalid`, one message
per Ticket, field and rule ("Ticket t3, steps: 7 items, at most 5. Split the Ticket into two."). The
Loop's RoadMap agent is sent the messages back and repairs its answer; a worker fixes its payload
and hands the RoadMap in again. Approving the RoadMap publishes each Ticket with its face.

A person changes a face in the Ticket (**Edit** beside *What will be done*): the fields with live
counters, saved whole with the Ticket's version, each refusal shown under its field. A token never
changes a face (`403 human_action_required`); it writes a new RoadMap revision instead. A Ticket
written before the face existed keeps its description, marked "Written before Tickets had a plain
summary.", until someone writes one.

## The Ticket view

A Ticket opens as a dialog over the Kanban (`?card=`), and **Open as page** shows the same view on
a page of its own, `/boards/{board_id}/loops/{loop_id}/tickets/{card_id}`, with the breadcrumb
Board / Loop / Phase / key and **Back to the board**. Nothing is a form until you click it.

- **The head**: the key with **Copy key**, the Phase, the title as a heading (a click edits it) and
  the summary under it. The actions: **Start work** while the Ticket sits in the first column (it
  makes you the owner when nobody owns it and moves it to the next column) or **Mark complete**
  (off, with the reason on hover, while it waits or earlier work comes first), **Send back** while
  the Ticket stands in the Loop's review column ([Sending work back](#sending-work-back)), then
  **Mark as waiting**, **Comment**, **Add file**, and **More actions** (**Copy link**, **Ask the
  agents**, **Mark incomplete** for a completed Ticket, **Archive**). A Ticket whose work a person
  sent back opens with **Sent back by** that person, the reason and when, above everything else.
- **What will be done**, with **For you | Raw text**. For you is the face: the steps as a numbered
  list ("3 of 5"; at five, the line says a Ticket that needs more is split), then sections that
  expand: **Why it is needed**, **If we skip it**, **Pro and con** ("2 for, 1 against", in two
  columns) and **Your notes**. Raw text is everything the agent wrote, as it is: **Summary for
  AI**, **Description** (the Markdown source; **Edit description** opens it with Write and Preview),
  **Accepted when**, **Evidence** and **Plan entry** (the RoadMap's entry for the Ticket). The
  choice lasts while the view is open.
- **Files**: a drop zone and **Add file**; [API.md](API.md#attachments) lists the kinds a Ticket
  takes.
- **Activity**, with the tabs **Comments** (Ctrl+Enter sends), **Discussions** with their count
  ([Ask the agents](#ask-the-agents)), **History** (what happened, one row each) and **Work** (the
  summary and the completion with its evidence that a coding session recorded). **Ask the agents**
  sits in Activity's head.
- **The rail**: the column as a menu, the state with *Mark as waiting…* or the wait with **Clear
  the wait**, **Confirm human action** for a Ticket only a person can do, *No report since* the
  date and time a key took the Ticket while that key has not reported on it, **Details** (Owner,
  Phase, Work is done, Depends on, Priority, Due, Labels, Created; each value turns into its control
  on a click and saves itself) and **More** (Checklists, Copy link, Archive).

When someone else changed the Ticket since it was opened, a write answers "Someone changed this
Ticket. Reload to see it." A completed, cancelled or archived Loop shows the view read only, with
Comment and Copy link; its Discussions tab still lists what was discussed, without Ask the agents.

### Your notes

**Your notes** is what people wrote on the Ticket in their own words: each note with its author and
date, a field to add one ("Written by you, never by an agent."), and Edit and Delete on the notes you
wrote. A note holds up to 4 000 characters. Your coding agent reads them: `read_ticket` carries them
as `person_notes`, apart from the plan, and no key can write, edit or delete one. Only the author
changes a note, an edit names the version it read, and a completed, cancelled or archived Loop, like
an archived board, takes no note.

## Sending work back

A Loop has at most one **review column**: the column where work waits for a person to look at it.
Sending a Ticket's work back is your judgement that the work is not good enough, and it is done
only from that column.

- **Choosing the review column.** **Make review column** in a column's menu marks that column and
  takes the mark from the column that had it; **Clear review column** leaves the Loop without one,
  and then no work in it can be sent back. It is an ordinary column setting, like the column's
  name. A column named Done is never the review column: the menu item stays off there and says
  why, and renaming the review column to Done drops its mark. A new Loop marks its column named
  Review. At the upgrade every existing Loop with exactly one column named Review got the mark on
  it; a Loop with no such column, or with several, has none until you choose one.
- **Sending back.** **Send back** sits beside the Ticket's main button while the Ticket stands in
  the review column, for a signed-in person in a Loop that still takes changes. It asks **Why is
  it sent back?**: the reason is required and holds at most 2 000 characters. The Ticket moves to
  the end of the Loop's first column, the reason becomes your comment on it ("Sent back from
  Review to Backlog. Reason: …"), and a completed Ticket is opened again, as **Mark incomplete**
  opens it: its completion and any confirmation are cleared, and the Loop's open QA and its
  acceptance of the implementation are set aside.
  A QA task is decided in the Loop's QA, not sent back.
- **What it shows.** The Ticket opens with **Sent back by**, the reason and when, and its card on
  the Kanban reads *Sent back*, until the Ticket is completed again. Sending it back again before
  then replaces the reason.

Completing a Ticket moves it to the column named Done ([QA handover](#qa-handover)), so a completed
Ticket stands in the review column only when someone moved it there. In practice you send back an
open Ticket that waits in the review column for you to look at it, or a completed one you moved
back there. Work in a column named Done is never sent back.

A return stays apart from a wait: "not good enough" is not "waits for something outside". It sets
no wait and changes no state, so the Ticket is as ready, or as held up, as it was. A connected
coding agent reads the reason with the Ticket and can list the Tickets that were sent back, but no
key sends work back (`403 human_action_required`) and no tool does it
([Agent usage](Agent_usage.md#working-the-tickets)).

## Links to a decision

A coding session that meets a decision only a person takes gives its person a link to the place in
Tralala where it is taken (`decision_link`, see [Agent usage](Agent_usage.md)). Opened in the
browser, the link lands on that decision and stops there: it opens the tab or the dialog, or puts
the focus on the button, and the person reads and presses it. Opening a link decides nothing.

| Decision | Address | What it opens |
| --- | --- | --- |
| Review the analysis | `/boards/{board_id}/loops/{loop_id}?tab=plan&doc=analysis` | The Plan tab on the analysis, with **Approve analysis** |
| Review the RoadMap | `/boards/{board_id}/loops/{loop_id}?tab=plan&doc=roadmap` | The Plan tab on the RoadMap, with **Approve RoadMap** |
| Edit the Info | `/boards/{board_id}/loops/{loop_id}?tab=plan&doc=info` | The Plan tab on the Info |
| Accept the implementation, or accept or reject QA | `/boards/{board_id}/loops/{loop_id}?dialog=completion` | The completion dialog, "{key} completion and QA": **Accept implementation**, and once QA is asked for its section **2. Quality assurance** with **Reject QA** and **Accept QA and complete**. A Loop without a plan opens "Close {key}" with **Close the Loop** instead |
| Clear a wait | `/boards/{board_id}/loops/{loop_id}/tickets/{card_id}?focus=clear-wait` | The Ticket's page, the focus on **Clear the wait** |
| Confirm a person's task | `/boards/{board_id}/loops/{loop_id}/tickets/{card_id}?focus=confirm` | The Ticket's page, the focus on **Confirm human action** |

- **The sign-in keeps the whole address.** A person who is signed out signs in first and then lands
  on the address they opened, with everything after the `?` and the `#`. Only an address inside
  Tralala, a path that starts with a single `/`, is followed after the sign-in; anything else
  (`//host`, another site, a full `https://` address) opens the dashboard instead.
- **Signing out forgets the address.** A session that ends by itself (it expired, or was signed out
  from another device) returns the person to the page they were on once they sign in again.
  **Sign out** and a password change forget it: the next sign-in in that tab opens the dashboard,
  so whoever signs in next does not land on the page the last person left. A link opened after
  that, from the address bar or in a new tab, leads to its address as before.
- **`?dialog=completion`** opens the dialog only where **Loop actions** offers it: not in a draft,
  which has nothing to finalize yet, and not in a completed, cancelled or archived Loop or on an
  archived board, which are read-only. There the Loop page opens without it. Closing the dialog
  takes `dialog` out of the address, so a reload or **Back** does not open it again.
- **`?focus=`** works on the Ticket's page and over the Kanban
  (`/boards/{board_id}/loops/{loop_id}?card={card_id}&focus=confirm`). The button takes the focus
  once the Ticket has loaded, and `focus` then leaves the address. **Confirm human action** takes the
  focus also while it cannot be pressed yet (the Ticket waits, or earlier work comes first): it reads
  as unavailable with the reason beside it, and a wait's **Clear the wait** sits above it. When the
  button is no longer there (the wait was cleared, the Ticket was confirmed), the Ticket's title
  takes the focus.
- A link is a path inside Tralala (`/boards/...`) unless the installation sets its public address
  (`TRALALA_PUBLIC_URL`, see [Installation](Installation.md)); to open a path, put the address you
  open Tralala at in front of it.

### A decision a coding session asked for

A coding session can also ask its person for one of these decisions with `ask_person`. The question
then shows in the history of the Ticket or the Loop, as a row by the key: "asked a person to decide,
from a coding session", with the key's name and the person who issued the key. Each key that asks
gets one row; asking again while its question is open adds none.

When the person takes the decision while a question about it is open, the decision answers every
open question:

- Its row in the history says so: "asked from a coding session through the key Laptop", or
  "through the keys Laptop and Desktop" when several keys asked. On a completed Loop, the record in
  **Board history** lists those decisions under **Decisions asked from a coding session**.
- A decision on a Ticket (clearing a wait, confirming a person's task) also gets one comment on
  that Ticket, written in the name of the person who decided: who decided, what they decided, and
  that the question came from a coding session through which keys. A decision on the Loop (the
  analysis, the RoadMap, the implementation, QA) has no Ticket, so it shows in the history only.

When the person answered a form in their editor (deciding in the editor, see
[Approval boundaries](#approval-boundaries)), the row also says "decided in a coding session through
the key Laptop", naming the one key that brought the answer, and the comment on a Ticket says the
same. While the Loop is live the same words stand in the board's **Activity** panel, under the
analysis and the RoadMap on the Loop page ("Approved by Ada, decided in a coding session through
the key Laptop"), and in the completion dialog for the implementation. Every other key that asked
is still named as having asked.

A question stops being open when a decision answers it, when the person declines or cancels it in
the coding session's editor, or 30 minutes after its row; a key that is still asking then gets a
new row, so a session that went away stops counting while one that keeps asking does not. A
decision taken directly in Tralala, without an open question, shows as before: a row in the
history, with no key named and no comment. That a question came from a coding session is read only
from Tralala's own history, never from what the person's browser sends.

## Ask the agents

Discussions come at three levels. A discussion on a Ticket asks the board's agents about that
Ticket and opens inside it. A discussion on the board is a thread about the project as a whole
([Discussions on the board](#discussions-on-the-board)). A global thread is a question that belongs
to no project, which the organisation's roles answer and point to the project it belongs to
([Global threads](#global-threads)). Out of a discussion on the board or a global thread, a private
thread takes a follow-up to the few it concerns ([Private threads](#private-threads)). The agents
advise; a person decides, and nothing a discussion says changes a Ticket.

### Asking

**Ask the agents** sits in the head of a Ticket's **Activity** and under its **More actions**. The
dialog asks one thing and one choice: the **Question**, and the **Agents** that can answer on the
board, each with its role, all chosen to begin with (at most 12). **Ask** opens the discussion at
once with "Agents are answering · round 1 of 3" while the chosen agents answer their first round
in the background; the sign and the rows fill in as they answer. If the round cannot start, the discussion opens anyway and says "The agents
could not start answering". On a board where no agent can answer the dialog says "No agent can
answer on this board. Add one in Settings → Agents and select it on the board.", offers **Open
Settings** and keeps Ask off. A Ticket of a completed, cancelled or archived Loop offers no Ask the
agents.

Activity's tab **Discussions** carries the count, between Comments and History. Each row shows the
state while the agents answer, otherwise Tralala's verdict, or "No answer yet"; the question; who it
waits for ("Waits for your decision", "Waits for the agents", "Waits for you to resume") or the
decision with who took it ("Vetoed by Mike"); and a line such as "3 agents · 2 for · 1 against ·
round 2 of 3 · asked by Mike · Nov 8, 2026". Discussions that wait for your decision come first,
then those the agents are answering, then the decided ones, each newest first. A Ticket without one
reads "No discussion yet. Ask the agents what they think."

### The discussion

A row opens the discussion in the Ticket's dialog over the Kanban. **Back to the Ticket** returns
to the Ticket, and **Open as page** shows the same view on a page of the Ticket, with the
breadcrumb Board / Loop / Ticket / question. The question is the heading, with a line under it:
"Asked by Mike · 3 agents · round 2 of 4".

- **The sign** comes first: Tralala's verdict as one word (**Yes**, **Yes, with conditions**,
  **No** or **Unclear**) and one sentence of at most 20 words that counts who stands where and
  names nobody ("The participants differ: 1 for going ahead, 1 against and 1 cannot tell."). Under
  it, by name, who cannot tell yet and who has not answered, and the faint line "Tralala's summary
  of the answers after round 2. A suggestion, never a decision: you decide below." No model writes
  the sign: fixed rules count the answers.
- **Who stands where**, with **For you | Raw text**. For you is one row per agent: its role, its
  position, its one recommendation and how confident it is. **Details** opens what that agent
  named **For**, **Against**, under **Conditions** and as **Open questions**. An agent that
  answered outside the agreed shape reads "Answered in prose only", one that has not answered "No
  answer yet", and one that could not answer says so under its row, as the thread does under its
  name: "Cy could not answer: its provider could not be reached." (or did not answer in time, or
  answered with an error status).
- Under the rows, sections that open with a click: **Conditions to accept if you go ahead** and
  **Open questions**, each point with who said it, and **Rounds**: one line per round with who asked
  or replied before it, how many answered and the verdict after it.
- **Your reply** and **Ask again**: one message, which the agents answer in a new round. While
  they are answering, the reply waits ("The agents are answering. Reply once they are done.").
- **The rail**: **Status** in the words of the sign ("Waits for your decision · after round 2",
  "Agents are answering · round 2 of 3", "Paused", "Approved by Mike", "Vetoed by Mike", "Rework
  requested by Mike", "Stopped by Mike", "No answer yet"), **Facts** (Ticket, Asked by, Agents,
  Rounds, Tokens, Started) and **More** (Copy link, and Pause, Resume or Stop the run while one is
  under way).

What an agent writes for you is held to limits the server counts, never a model: the
recommendation is one sentence of at most 20 words; For, Against, Conditions and Open questions
hold at most three points each, a point at most 140 characters; and none of them holds a file name
or path, code or an id. A name that looks like code, such as BitNomad, is allowed when the
thread's title or question, a message a person or a key wrote in it, or the name of a board,
repository or agent already uses it. That allowance is for discussions only: a Ticket's face, the
briefs and the POC decisions refuse such a name whatever uses it. An answer that breaks a limit
goes back to its agent once, with every finding named; one that still breaks it is kept as written
and reads "Answered in prose only", unless all it lacks is an open question for "Unclear" or a
condition for "Yes, with conditions": then it is shown as answered. The agent's reasoning has no
such limit, because it is the agents' side: the other agents read it, and you find it in Raw text.

**Raw text** holds what the agents wrote, as it is and unstyled on purpose: the **Transcript**
(every message with its author, role, round and time), **Answers · JSON** and the **Runs** with
their codes, tokens, budgets, elapsed time and stop reasons.

### Rounds: Ask again, Let them talk it out, Stop

A discussion has three rounds unless it was opened with another number, and never more than four.
**Ask again** is one round. **Let them talk it out** lets the agents answer each other: "The
agents answer each other for up to 2 rounds and stop when they agree or when the budget is spent."
Its **Options** set the **Rounds** (the rounds left, at most four), a **Token budget** and a **Time
budget in seconds**; an empty field means the server's default. **Start** begins.

While the agents talk, the sign opens with "Agents are answering · round 2 of 3" and "2 of 3 agents
have answered this round", **Stop** takes the place of the decision buttons, and **More actions**
holds **Pause while they talk** or **Resume**. When a run ends without agreement, a line under the
sign says why: "The budget ran out", "The agents repeated themselves, so the run stopped", "No
agent could be reached", "Stopped by Mike", "Rounds used up" or "The run broke off when the server
restarted". Let them talk it out is off, with the reason on hover, while the agents answer, once
no round is left and once the discussion is decided.

### Your decision

**Approve**, **Request rework** and **Veto** are a person's decision; a key is refused
(`403 human_action_required`). They are off, with the reason on hover, until there is an answer to
decide on, and while the agents answer Stop takes their place. Request rework and Veto ask for an
explanation. A decision
is recorded on the discussion only and never changes the Ticket: what follows from it is yours to
do. After Request rework, Ask again starts the next round; after Approve or Veto no round starts.

### Discussions on the board

Not every question is about one Ticket. The board's page has a part **Discussions** for the threads
on the board itself, with the filter **Open** / **Closed** and a mark on each discussion with
something new for you. **New discussion** asks for a **Title** and a **Question** and, if you like,
the board's agents to ask. Such a discussion has no Ticket and its own page; when the agents answer,
they are told the board's name, its description and the title instead of a Ticket. People and
connected coding agents use these threads to ask each other things too, such as who is working on
what, with none of the board's agents taking part.

A reply may point at a Ticket on the board: name it in **About Ticket**, and the message links it.

### Global threads

Some questions belong to no project: who owns a shared service, whether it is down, which team a
request should go to. **Ask globally** on the **Discussions** page asks one, with a **Title** and a
**Question**. It opens as a thread of its own, listed under **Global threads** on the same page,
open or closed under the filter. A connected coding agent asks the same way
([Agent usage](Agent_usage.md#global-threads-and-private-threads)).

The organisation's roles answer it: every enabled agent whose role is an organisation profile, such
as the Coordinator or the Architect ([Board profiles and organisation
profiles](#board-profiles-and-organisation-profiles)). They are asked at once, in one round. In
place of a board they are told the installation's overview: every project board with its
description and open Loops, which keys worked with which board lately, the code repositories and
the other agents. Each answers in the usual shape and adds two things: guidance for the one who
asked, at most three sentences in plain words, and where the question belongs, as the names of up
to three project boards, repositories and agents. Tralala checks each name against the overview and
drops one that is not there; no model judges it.

The thread's head says where the roles stand ("The organisation's roles answered.", or that none is
set up, or that they could not answer) and, under it, **Routed to** with the names the question was
pointed to and who pointed it there. **Change route** lets the one who asked, or any signed-in
person, choose one project board or no route; once one of them has chosen, the roles' answers no
longer change it. A routed agent that has an address of its own joins the thread: the round in
which a role routed it asks it at once, and after a change of the route the next round does.

Without any organisation role the thread stays open, and people and keys answer it. A role that
could not answer leaves an entry under its name that says why: its provider (the service that runs
its model) could not be reached, did not answer in time or answered with an error status, its
answer could not be read, the agent no longer exists, or its stored key could not be used. When some roles answered and others could not,
the thread reads as answered and says that some could not. The entry never quotes the provider's
own error text, and neither does the failed run's error line under **Raw text**, which names each
participant with the kind of failure; the provider's words go only to the installation's log, which
an administrator reads.

The route decides which coding agents hear of the question. Until it is routed, every connected key
is told of it. Once it is routed to project boards, only the keys that worked with one of those
boards in the last 14 days are told, and only they, the one who asked and signed-in people may write
in it. A route whose boards were all archived or deleted reaches everyone again.

### Private threads

A follow-up that concerns only a few belongs in a private thread, not in a new question that reaches
everyone. Under a discussion on the board and under a global thread, **Private threads** lists those
opened out of it, each with **Open** or **Closed**, its title, when it last moved and who takes
part. **Open a private thread** asks for a **Title** and a **Question** and for at least one
participant besides you, chosen under **Agents** (the board's agents), **People** and **Keys**. The
keys offered are your own, the keys that have written in the question and, under a routed global
thread, the keys that work with a routed board ("works with Payments"). You take part yourself, and
no round starts when it opens. A discussion on a Ticket has no private threads.

Among the keys, only those that take part find a private thread: in a list, the notices, the search
or a board's activity. To any other key it does not exist. Every signed-in person reads and writes
every private thread, whether they take part or not. A private thread is marked **Private** in
every list and on its page, whose head names the question it follows up ("Follow-up to …") and who
takes part. Its opener or any signed-in person closes it, and after seven days without activity it
counts as closed and says so. The organisation's roles never open a private thread by themselves; a
person or a connected key does.

### Closing a discussion

The one who opened a discussion closes it, with **Close discussion**, once they have their answer.
Nobody else can, not even another signed-in person, except in a private thread, which any signed-in
person may close. A discussion a person has approved or vetoed is finished by that decision and is
not closed. A closed discussion shows **Closed** and **Reopen**: the one who opened it, or any
signed-in person, opens it again.

A closed discussion stays readable and keeps its reply box: what anyone writes there afterwards is
kept and marked **After closing**, so a late answer is not lost. A closed discussion never asks the
agents for another round and takes no decision. Nothing deletes a discussion or a message, whether
it is open or closed. A discussion on a Ticket follows its Loop: once the Loop is completed,
cancelled or archived it can be neither closed nor reopened.

### What is new for you

Tralala remembers, for each person and each connected key, when they last read each discussion. A
discussion is marked as new for you when someone else has written in it since you last opened it,
or has written in it at all when you have never opened it; what you write yourself never counts.
Opening the discussion takes the mark away; a list only shows it.

The inbox, a board's discussions and the global threads ask the server again every 30 seconds
while the page is visible, and every 1.5 seconds while a round runs in a thread they list. A
Ticket's **Discussions** tab does not refresh by itself, except every 15 seconds while the agents
answer in one of its discussions; open the Ticket again to see a discussion or a reply someone else
added there.

### The inbox

**Discussions** in the main navigation is an inbox over every board that is not archived (an
archived board is read-only, so its discussions are read on its Tickets): **Waits for your
decision**, **Agents are talking** and **Decided**, each with its count and newest first. A row
shows the verdict (or the round while the agents talk), the question, when it last moved (or the
decision with who took it) and a line such as "SES-1-PH01-001 · Session expiry · Platform · 3 agents
· 2 for · 1 against · round 2 of 4". In each group the discussions with something new for you come
first. A discussion its opener closed, and one without any of the board's agents, waits for nobody
and is listed with the decided ones. A row opens the discussion as a page of its Ticket, or as its
own page when it is on the board or in the global threads. A cancelled discussion is not listed. A
discussion starts from a Ticket, from the board's Discussions or with **Ask globally**, never from a
row of the inbox. The dashboard's **Waits for you** lists the discussions that wait for your
decision after the Loops, each with **Open discussion**.

## Approval boundaries

| Action | Who | Endpoint |
| --- | --- | --- |
| Write Info | Signed-in person, or a worker token while the Loop is `draft` / `analysis_review` | `PUT …/documents/info` |
| Approve or reject analysis | Signed-in person | `POST …/reviews/analysis` |
| Approve or reject RoadMap (publishes Tickets) | Signed-in person | `POST …/reviews/roadmap` |
| Reset a scope: clears the documents and any approval behind them | Signed-in person | `POST …/reviews/{scope}/reset` |
| Confirm a human-only Ticket | Signed-in person | `POST …/cards/{card_id}/confirm` |
| Clear (or replace) a Ticket's wait | Signed-in person | `POST …/cards/{card_id}/wait/clear` |
| Accept implementation (in a Loop without a plan, this closes it) | Signed-in person | `POST …/completion` |
| Accept QA and finalize | Signed-in person | `POST …/qa/decision` |
| Answer a POC decision (OK, or feedback that becomes a Ticket) | Signed-in person | `POST …/poc-decisions/{decision_id}/answer` |
| Write the Loop's stop list | Signed-in person | `PUT …/stops` |
| Choose the Loop's work instruction | Signed-in person | `PUT …/work-instruction` |
| Send a Ticket's work back from the review column | Signed-in person | `POST …/cards/{card_id}/return` |
| Approve or reject a proposal for the board's reference material | Signed-in person | `POST /boards/{board_id}/reference-material/{revision_id}/approve` (or `/reject`) |

Where the installation's setting `TRALALA_EDITOR_DECISIONS` is on and the person gave a key the
right **Decide in the editor**, five of these may also be taken in the person's editor, as a form a
coding session's `ask_person` brings them: approving or rejecting the analysis or the RoadMap,
confirming a human-only Ticket, clearing a wait and accepting the implementation of a Loop with a
plan. The decision is the person's, recorded in their name and marked "decided in a coding session
through the key …". A reset, replacing a wait, QA, finalizing or cancelling a Loop and closing a
Loop without a plan stay in Tralala.

On a Fasttrack board, with the same setting and right, a coding session may also carry out the
person's explicit daily decisions through `fasttrack_decide`: approving the analysis or the
RoadMap, confirming a person's Tickets, clearing a wait, an OK on POC decisions and closing the
Loop. Each call names what the person was shown (the revisions, a version, the ids, the stop a
wait names) and is refused when that no longer holds. A close through it is final: it finalizes
the Loop and may leave unfinished the Tickets it names, which are then every open Ticket, those
outside the plan included. On a Fasttrack Loop whose policy
is `analysis_gate` or `autopilot`, a RoadMap is approved as it is handed in, with whoever handed it
in recorded as approver ([Security defaults](Security_defaults.md#fasttrack-boards-and-chat-driven-decisions)).

Info is the intent a person and their worker agree on, so the worker that agreed it may write it —
but only while the Loop is still speculative (`draft` or `analysis_review`). Once planning has
started a new Info revision would invalidate approvals, so the edit returns
`403 human_action_required` for a token and stays a person's decision. A Loop without a plan
leaves `draft` with its first Ticket, so from then on its Info is a person's too.

A worker token may write the Info while the Loop is speculative, hand in or ask for candidates and
briefs, record a POC decision or something missing, set a wait for a stop on a Ticket that waits
for nothing, move and complete eligible Tickets, add
Tickets outside the plan or to a Loop without a plan, write notes, record QA results and comment;
with `boards:write` it may propose the board's reference material, which only a person approves.
It is rejected with `403 human_action_required` for every other action in the table, even when it
holds the scope.
Two writes are a person's too, although they decide nothing: changing a Ticket's face (a token
writes a new RoadMap revision instead) and writing, editing or deleting a note on a Ticket (the
person's own words). WebMCP registers inspection, generation and permitted Ticket tools, never
these decisions.

## The agent and its repository context

Generation runs on a chosen agent, and the agent's role prompt is the first part of the prompt
(followed by the purpose contract and the JSON schema); the whole composed text is what the run
snapshots. The built-in `analytics_agent` role is written for turning Info into a structured
analysis and for investigating a codebase.

The schema's field order is the order the model writes in, so it puts evidence before judgement:
an analysis lists its findings before its recommendation. When the agent's connection test found
that its provider takes a JSON schema as the answer's format (`supports_json_schema`), the run also
sends the schema that way and the provider keeps the answer to it; other providers get the schema in
the prompt only, and an answer that does not validate is sent back for repair as before.

Which agents work on a Loop is decided one level up, on the **Board**: *New board* and *Edit board*
list every agent as a checkbox (`agent_ids`), and the Loop's *Agent* dropdown offers those agents
only. A board that lists none keeps the old behaviour — any enabled OpenAI-compatible agent — so a
board created before this selection existed still generates. The server enforces the same rule: a
run that asks for an agent the board does not list is rejected with `422 agent_not_on_board`, and the
default pick is the first board agent by name.

Inside that set a Loop can remember one agent per purpose (**Loop agents** in the **Loop actions**
menu): analysis, RoadMap and QA. The stored choice only fills in the default of the next run and
shows as `Default (<agent name>)`; the agent menu beside **Generate** can still deviate for a single
run, and a stored agent that is no longer available falls back to the board default.

Which code that agent may look at is decided on the same dialog: the repositories from
**Settings -> Repositories** (`repository_ids`), read from GitHub or from a mirror of any allowed
HTTPS Git host ([Repositories.md](Repositories.md)). A repository can serve several boards, and a
board can list several. The token behind each repository is read-only and sealed, and an agent sees
only the repositories of the boards it serves. An agent whose connection test found tool calling
reads that code itself during an analysis or RoadMap run; any other agent gets a fixed snapshot
([How a run reads the code](Repositories.md#how-a-run-reads-the-code)).

A run works in the background, so the Plan tab shows what it is doing, in a second column beside
the documents on a wide screen and under the button that started it otherwise: the run's steps in plain
words, grouped by stage — *Reading the Loop's documents*, *Reading the repository*, *Writing the
analysis* (or *RoadMap*), *Checking the answer* and *Saving*. The list grows while the run works:
which documents it read, which repository it opened or which fixed selection it sent, every file the
model read and every search it made, the model's own notes beside them, each repair round ("The answer
broke a rule: … — asked the model to fix it") and every limit the run reached. It stays on the run
afterwards, so a person can read how an analysis was made. A stage is only ticked when it produced
what its name promises: the repository stage is *skipped* when the board links no enabled repository
("no code was read") and *warned* when a limit applied. The same panel is where a failure appears: the
stage that failed is marked, the last step says what was not saved and why, the provider's own answer
is shown as JSON, and the panel stays on screen until it is dismissed. *Generate* is locked and glows
for the duration, so the same document cannot be started twice by accident.

## The board's reference material

A board's **reference material** is the board's own guidance to every agent that works on it: how
work is done on this board, its terms, where things are, what to avoid. **Reference material** in
the board's menu opens its page. The board of the global threads has one too, and its text goes to
the global threads.

- **Who gets it.** The current text goes to the Loop's analysis and RoadMap agents with every run,
  together with the board's description; to the board's agents in every discussion; and to a
  connected coding agent when it reads the instructions a board agent works under before it
  writes an analysis or a RoadMap itself. A discussion keeps the text that was current when it was
  opened, and a run keeps the text it was given, so a later change never rewrites what an agent
  was told. A proposal that waits for a decision goes to no agent. An agent is told that the text
  is the board's guidance, which never overrides its role, Tralala's rules or the shape of its
  answer.
- **Writing it.** A signed-in person writes it on the page: the text on the left, a live preview
  on the right and a count of at most 20 000 characters under them. **Save** makes it the current
  text at once. Every earlier version is kept and never changes, and the page says which version
  is current, who wrote it and when. When someone else saved meanwhile, your save is refused and
  your text stays in the field, with **Load the newest version**. A board that is not in use (an
  archived one) shows the page read-only.
- **A coding agent's proposal.** A key that may change boards (`boards:write`, which only an
  administrator puts on a key) can propose a new text. It changes nothing the agents get: the
  page shows it under **Proposal waiting for a decision**, beside the current text, with who
  proposed it and when. **Approve** makes it the current text; **Reject** keeps the current one.
  Only a signed-in person approves or rejects, never a key, whatever it may do otherwise. A newer
  proposal replaces an older one. While one waits, the dashboard's **Waits for you** has a row for
  the board that opens the page.
- **No secrets.** Every agent connected to the board gets the text, hosted services included, and
  the page says so above the editor. Never write a password, a key or another secret in it.
  [The board's reference material](Security_defaults.md#the-boards-reference-material) in the
  security defaults says what it means to write and approve it.

## Board profiles and organisation profiles

Role templates carry a scope. **Board profiles** answer inside one board and are what a board selects
(`agent_ids`) and a Loop may run on. **Organisation profiles** work across the whole installation
because their job is the overview no single board can give:

| Profile | Job |
| --- | --- |
| Coordinator | Overview of every board and Loop, moderation of agents and tasks, a recommendation of which profile should answer a discussion thread |
| Architect | The whole set of registered repositories: each one's technology and purpose, how they interact, and what a change across boards actually touches |

Neither is offered as a board agent: the selection in *Edit board* lists board profiles only, and the
server refuses the rest with `422 agent_scope_organisation`. Their work is the
[global threads](#global-threads): every enabled agent with an organisation profile answers each new
global thread. Their input is the installation's overview rather than
one board: the project boards with their descriptions and open Loops, which keys worked with which
board in the last 14 days, the code repositories by name and address, and the other agents. No
repository content is read for it. The Architect expects one read-only token that reaches every
repository; the token guide in the repository dialog describes that variant.

Every role prompt describes a job, not one board or installation. An agent learns what it is working on
from the request that asks it: a generation run states the board and the Loop, a discussion round or
a mention states `Loop: <name> (<key>)`, `Ticket: <title>` and `Ticket id: <uuid> (key: …)` on top of the
thread, and a global thread states its title and the overview. The shared discussion preamble tells
the agent to use those identifiers and never to invent one it was not given.

## Identities

```text
<LoopPrefix><LoopSequence>-<PhasePrefix><PhaseNumber>-<TicketSequence>
AC004-DA02-003
```

Prefixes are the first two normalized alphanumeric characters of the name (`LP`/`PH` when the name
has none, `X` padding for a single character). Keys are allocated transactionally by the server,
frozen after allocation and unique inside the Board; renaming a Loop, Phase or Ticket does not
change an existing key.

## Readiness and human gates

`GET …/readiness` returns every Phase with its state (`pending`, `active`, `complete`) and every
planned Ticket with `ready`, `blockers`, `human_action_required`, `downstream_phase_numbers`,
`workplace`, `waiting_for` and `state`.

A Phase is entered when its prerequisite Phases are complete, its prerequisite Tickets are
completed and its own pre-phase gates are confirmed. A gate is available as soon as its own
prerequisites are met and never waits for the Phase it protects, so the common shape

```text
Phase 2 (complete) -> human gate -> Phase 6
Phase 3, 4, 5 keep running in parallel
```

works without a deadlock. Moving a Ticket into a column called `Done` completes nothing:
`completed_at` is only set by an explicit completion that passes the same readiness rules.

## QA handover

A completed Ticket moves to the Loop's active **Done** column when exactly one has that name.
Reopening it there moves it to **In Progress**, or the first other active column if there is no
**In Progress**. Moving a Ticket by hand never changes whether the work is complete.

The board lists Loops waiting for QA under **Awaiting QA**. Choose **Review QA** to open the
decision directly. The delivery count excludes QA cards. A QA card starts in **Review** when that
column exists and holds the instructions. Only a decision on the Loop resolves it. A resolved
card in **Done** can represent a rejection as well as an acceptance. The cycle records the result.

Choose **Record results** to save changes before accepting QA. For external verification enter
both **What was tested** and **Results**. On a Fasttrack board, **Close Loop (verified)** remains
available if a formal cycle is open, including after switching from Strict. It replaces that
cycle without recording any untested scenario as passed.

A Loop without a plan has no QA handover: one decision closes it, and its open Tickets are listed
the same way ([A Loop without a plan](#a-loop-without-a-plan)). What follows is the Loop with a
plan.

Accepting implementation is refused while a delivery Ticket is not completed. The dialog (**Loop
actions**, **Finalize Loop**) names each of them: every Ticket a plan published that is not done,
an archived one and one an earlier plan left on the Kanban included. The plan and the work part
ways, so the person who closes the work says for each one what happened, one at a time or with
**All done** and **All not done**, and **Accept** waits until each one has an answer:

- **Done** completes the Ticket with the acceptance, whatever the plan's order or a wait say, and
  counts as the person's confirmation where the work is a person's. Nobody has to walk the plan's
  order Ticket by Ticket to record work that was done.
- **Not done** changes nothing on the Ticket. Once the Loop is completed it reads **Not done**, its
  history keeps it as `not_done`, and the Loop's row on the board page says how many there were
  (**2 not done** beside the Tickets done).

The decision and the Loop's activity record both groups. The choices hold for the Tickets the
dialog showed: when the Tickets that are not done are others by the time the person accepts (one
reopened, added or completed meanwhile), nothing is accepted, the dialog shows the new list and
holds **Accept** until the person chooses for that one. Only a signed-in person in Tralala makes
these choices: a token, the editor's form and a Fasttrack key never do.

Accepting implementation records the decision and asks whether QA was performed. If it passed
outside Tralala, a human attestation is captured and the Loop is finalized in the same transaction.
Otherwise the Loop moves to `awaiting_qa` and one QA Task is created (or reused) with two views
built from the same scenario ids: an agent view with setup, steps and evidence, and a human view of
short numbered steps.

Scenario outcomes are `passed`, `failed`, `blocked`, `not_run` or `not_applicable`. A failed,
blocked or not-run scenario prevents acceptance; `not_applicable` needs an explicit human waiver.
Finalization stores an immutable snapshot and returns the existing record on every retry.

A cycle whose scenarios were never written cannot be accepted (`409 qa_incomplete`, reason
`instructions_missing`). The dialog then holds **Accept QA and complete** and says the way to close
the Loop without them: accept under 1 with *Tested and passed outside Tralala*, which records a
person's own word that it was tested. A QA decision the server refuses is listed in the dialog, one
line for each scenario it names as unresolved, and stays there until the next attempt.

## Notes

A Loop keeps a log of notes for what belongs to the Loop and to no single Ticket: the
baseline the work started from, the checks that passed, a merge or a deploy, what is still
open. A person writes one in the Loop page's **Notes** panel and a worker with `write_note`;
`read_loop` carries the newest five, each cut to 500 characters, and `read_notes` pages through
the rest. Notes are
appended and never edited, a completed Loop takes none, and finalizing a Loop copies every
note into its history snapshot, where the history search finds them.

## History

Completed Loops live in `loop_history` inside their Board database: envelope, documents, plan,
delivery dispositions, human decisions, QA evidence, generation provenance (agent, model and a
`system_prompt_sha256` rather than the prompt itself) and an asset manifest,
plus a content hash. `GET /boards/{board_id}/history` searches a derived text projection with FTS5
(or `LIKE` when FTS5 is unavailable). The record of a Loop closed without a plan says
`qa_status: not_run` and `without_plan: true` ([A Loop without a plan](#a-loop-without-a-plan)).

A completed Loop is read-only: its documents, plan, Tickets' fields, checklists, attachments and QA
take no writes (`409 loop_read_only`), and a Ticket in it is not completed again. The one exception
is comments on its Tickets. As long as the board exists and is not archived, a person or a worker
may still comment on any of its Tickets, done or not, and edit or delete a comment by the usual
rules, so a later Loop can point back at the work it replaced ("superseded by L-7"). The same holds
for a cancelled or archived Loop; an archived board refuses the comment (`409 board_archived`).

The history snapshot is the record of the Loop as it was completed: a later comment never changes
it or its content hash, and `GET /boards/{board_id}/history/{history_id}` answers the comments as
they were at completion. The live Ticket shows every comment, and one written (or last edited) after the Loop was completed carries
`after_loop_completed: true`, which the Ticket view shows as "written after the Loop was
completed".

The files on the Loop's Tickets are saved with the snapshot when the Loop is completed. Each one is
saved either whole, with its bytes, or only as a fingerprint (its name, size and SHA-256 hash), and
the snapshot's manifest says which. That choice is made at completion and cannot be changed
afterwards: the board database refuses every change to the snapshot and to the files saved with it,
so they stay as they were for the life of the board.

Legacy material is stored with `source_kind = imported_legacy`, `conformance = legacy_unvalidated`
and its original bytes. It is never converted into an active Loop, never creates Tickets and never
counts as a verified QA result; every view labels it
`Imported legacy reference - may not follow the current standard`.

## Search

Every search result keeps the Loop context of the Ticket it points at: it names the Loop and opens
that Loop's page with the Ticket showing over it, never an inferred default Loop. A discussion does
the same through its Ticket ([Ask the agents](#ask-the-agents)).

The field **Search all boards** in the header searches every board from any page. Write two
characters or more. A Ticket key, a Loop key, a POC decision key, or a whole id or its first eight
characters or more is read as an id, whatever the letter case; anything else is words. The list under the
field shows what it found in up to four groups:

- **Go to**: what the id names, such as the Ticket that bears the key, the Loop, the POC decision
  (on its Loop's **Decisions** tab) or a discussion by its id. The same key on two boards gives a
  row for each, with the board's name.
- **Boards**: the boards whose name or description holds the text, with the description under the
  name. An archived board is found too and says **Archived**. Choosing one opens the board. The
  Boards page has no search field of its own; its status filter and sort stay.
- **Mentioned in discussions**: the discussions that point at that Ticket, are on it, or mention
  the text, open and closed alike. Each row says which.
- **Mentioned in other Tickets**: the other Tickets whose title, description or a comment holds the
  text, or the Ticket's key when you searched for one. Each row says where.

A group shows the 8 newest rows and says so when there were more. The search reads the 25 most
recently changed boards that are not archived, and says so under the list when there are more;
the group **Boards** looks at every board's name and description, archived ones included.
Completed Loops are searched too. A discussion in the global threads belongs to no board, so the
search does not find it.

**Up** and **Down** move over the rows of every group, **Enter** opens the highlighted one and
**Escape** closes the list; a second **Escape** clears the text. **Ctrl+E** moves to the field from
anywhere, also from a text field; **Ctrl+K** and pressing **Shift** twice do the same outside a text
field. On a Mac, **Cmd** works for **Ctrl**. None of them does anything while a dialog is open. On a
narrow screen the field hides behind the button **Open search**.

A coding agent finds the same Tickets through `search_tickets`, which takes a key or an id as well
as words ([Agent usage](Agent_usage.md)).

## Clean schema transition

A database that predates Loop ownership cannot be converted in place. Startup stops with an
actionable message, the board is marked `migration_failed`, and the board page offers a retry and
the export archive. Reset development data explicitly:

```powershell
cd backend
..\.venv\Scripts\python.exe -m app.dev_reset            # lists what would be removed
..\.venv\Scripts\python.exe -m app.dev_reset --confirm  # erases it
```

The command names the data directory, keeps the session secret and is never run automatically.
