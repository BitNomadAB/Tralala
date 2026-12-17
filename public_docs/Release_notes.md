# Release notes

What changed for someone running Tralala, newest first. Architecture and API detail lives in
[Architecture.md](Architecture.md) and [API.md](API.md); this page is the short version a person needs
before upgrading.

## Unreleased

First release on the Loop schema. Read these three lines before importing anything from an older
installation.

- **Data from before the Loop schema is not migrated.** A board database that still holds the old
  lists and cards refuses to upgrade and names the development reset command instead. There is no
  preservation path and none is planned. Export what you need from the old installation before you
  upgrade.
- **Board archives are format 2 only.** An archive exported by a pre-Loop build is rejected with
  `422 validation_failed` ("Unsupported board archive format") rather than half-imported.
- **One Python version.** 3.13 is the version of record — container image, CI's primary job and the
  documented setup. 3.14 is tested too; newer interpreters are refused by `install` rather than
  silently accepted.

Read this one before upgrading an installation that a script reads:

- **Validating a board and listing its backups need board administration.** `GET
  /boards/{id}/validate` and `GET /boards/{id}/backups` answered any key with `boards:read`; they
  now need `boards:admin`, and `/meta` names the schema revisions (`migrations`) to a signed-in
  administrator only. An operator script that validated boards or listed backups with a member's
  key now needs a key with board administration, which an administrator issues; taking a snapshot
  still needs `boards:write`. A snapshot SQLite could not check reports `unreadable` instead of
  SQLite's error text, which goes to the installation's log.
- **Emptying a field of an AI agent clears it.** An agent's model, temperature, longest answer or
  role template emptied in the agent form stayed stored, while the form showed the field empty
  after **Save**. `PATCH /agents/{id}` now clears each of these four when it is sent as `null`, and
  leaves a field that is not sent as it is. Clearing the role template is refused when the agent
  then has no role. The role prompt override and the provider key are never in an answer, so
  `null` leaves them as they are: a new text replaces the override, and `clear_api_key` removes
  the key. A script that sends `null` for one of the four fields to mean "unchanged" now clears
  it; leave the field out instead.

Read this one before upgrading an installation that a coding agent connects to:

- **A search across every board answers at most 200 Tickets and says when more matched.** `GET
  /search` and `search_tickets` without a board read the open Loops of the 25 most recently changed
  boards; they now stop at 200 hits in all, and `meta.has_more` (`truncated` for `search_tickets`,
  whose `next_step` then says so first) is true when more Tickets matched. A board whose database
  cannot be read is skipped there and in the search field, as the inbox already skips it, instead
  of failing the whole search.
- **The log's public export holds nothing a person typed.** The file says whether the administrator
  searched for text, not the text, and an error from the browser keeps its name only when it is a
  plain identifier and its route only when it is one of the web's route patterns; anything else
  reads `[withheld]`. The full export is unchanged.
- **A failed mention of an agent says why in plain words, never in the provider's.** A mention
  job's `error`, its `comment.agent_failed` activity entry and the Ticket's `agent_failed` event
  carry the class of the failure (`error_status`, `timed_out`, ...), and the job has a new field,
  `error_reason`, with the plain sentence the Ticket shows. The provider's own words go to the
  installation's log. Jobs, entries and events stored earlier, a discussion's `agent_failed`
  events included, are answered with the class as well.
- **A Loop's Ticket list reads its filters as `list_tickets` does.** `GET .../cards` takes
  `assignee` `me` in any letter case as the caller and `none` or `unassigned` in any letter case as
  nobody, as `list_tickets` now does too; anything else is still an id. An unknown `priority` or
  `sort` answers `422 validation_failed` naming the allowed values, where it used to find nothing
  or fall back to the board order.
- **History search reads its dates as moments.** `date_from` and `date_to` of `GET
  /boards/{id}/history` are ISO 8601 dates or timestamps, both included; a date alone as
  `date_to` now reaches the end of that day, where it left out the records of that day. Anything
  else answers `422 validation_failed` naming the parameter, where it was compared as text.
- **The people a key may assign no longer carry a role.** `read_board` and `GET
  /boards/{id}/actors` answer each person with an id, a name and a type; the role, which named the
  installation's administrators to every key that reads a board, is gone. Assigning works as
  before.

- **A coding agent keeps its connection at the upgrade, and `/mcp` also speaks MCP 2026-07-28.**
  `/mcp` spoke MCP revision 2025-06-18, which opens with an `initialize` handshake, and it still
  does, on the same address. Beside it, it now speaks revision 2026-07-28, which has none: every
  request states its version in `_meta` and in headers, and `server/discover` says what the
  server offers. Tralala tells the two apart by how each request opens, so nothing is set on
  either side, and both see the same tools. A version neither revision speaks answers `400` with
  `-32022` and the two that are spoken. On 2026-11-26 Claude Code (the VS Code extension) and
  Codex each connected to a Tralala that spoke revision 2025-06-18 only, and called tools; no
  client has been tried against the 2026-07-28 path. A client of 2025-06-18 has no way to be
  asked a question without a stream; `ask_person` gives such a client the link to a decision as
  text. [Connect](Agent_usage.md#2-connect) shows how to connect Claude Code and Codex and check
  the connection, and **How do I connect my computer?** in Settings gives the command for Claude
  Code instead of a configuration block for VS Code.
- **A coding agent goes on instead of waiting: POC decisions and what is missing.** What stands
  in the way of work is now one of three kinds, and only the last stops it. A choice that can be
  changed afterwards is a POC decision: the agent takes the one good practice points to, records
  it (`record_poc_decision`) and goes on, and you review it in the Loop's new **Decisions** tab
  with **OK** or with feedback, which becomes a new Ticket. Something only you can provide, such
  as an API key or an account, is reported (`report_missing`) while the work goes around it. A real
  stop is only what the Loop's stop list names, which you write under **Info** in **Stops**; until
  then a Loop has a default list (deployment to production, deleting data, money, something sent
  to people outside, a new kind of personal data). A wait may name its stop, and one that names
  something else is refused (`422 not_a_stop`). The server's instructions to a coding agent say
  this, so expect fewer waits and more decisions to review. Answering a POC decision and writing
  the stop list are a person's, never a key's. Every existing tool and argument is unchanged; a
  wait without a stop works as before.
- **Every Loop has a work instruction: how far a coding agent's work goes in the repository.**
  `read_loop` now gives it under `work_instruction`, and the server's instructions tell an agent to
  keep within it. Until a person chooses another, a Loop has the default: work on a branch of the
  Loop's own, build and commit there, and do not merge, push or deploy it. A person may give a Loop
  one of their own saved instructions or a text for that Loop alone; no key writes it. Tralala
  cannot check that an agent keeps it, so the access you give the agent's machine is still what
  limits a push or a deploy. Expect agents that used to merge or push on their own to stop at a
  commit on a branch until you choose otherwise.
- **A Ticket that only waits for your confirmation of earlier work can be done.** It is ready, may
  be completed, and then shows as done, awaiting confirmation, until you confirm the earlier
  Ticket.
- **A coding agent can ask its person for a decision: `ask_person`.** It names an analysis or a
  RoadMap to approve, a wait to clear, a person's task to confirm, or the implementation or QA to
  accept. A client of MCP 2026-07-28 that declared the elicitation mode `url` shows its person the
  question with the decision's address, once the installation sets `TRALALA_PUBLIC_URL`; any other
  client gets the address as text. The person decides in Tralala, signed in, as before, and the
  agent's next call says what they decided, who decided and when.
- **A person may decide in their editor, as an opt-in.** It is off by default:
  `TRALALA_EDITOR_DECISIONS=true` turns it on for the installation, and a person then gives a key
  of their own the right **Decide in the editor** when they create it under Settings, with a
  warning. Only with both does `ask_person` bring the analysis, the RoadMap, a wait, a person's
  task and the implementation of a Loop with a plan as a form the person answers in their editor.
  The decision is recorded in their name and marked "decided in a coding session through the key
  …". Resets, QA and closing a Loop stay in Tralala. Tralala cannot see whether a person or a
  program answered the form; read [Deciding in the editor](Security_defaults.md#deciding-in-the-editor)
  before you turn it on.
- **Questions that belong to no project: global threads.** **Ask globally** on the Discussions
  page, or `ask_globally` from a coding agent, asks a question that belongs to no project, such as
  who owns a shared service or whether it is down; **Global threads** on the same page lists them.
  Every enabled agent whose role is an organisation profile (the Coordinator, the Architect) answers
  at once, with guidance for the one who asked and the project boards, repositories and agents the
  question belongs to. **Routed to** in the thread shows where it was pointed; the one who asked or
  any signed-in person changes it with **Change route** (`route_discussion` for the key that asked).
  Without such a role the thread stays open for people and keys. The board that holds the global
  threads is made at the first start after the upgrade and is never listed among the boards. A role
  whose model runs at an outside provider is sent an overview of the installation with every
  question: read [Global and private threads](Security_defaults.md#global-and-private-threads)
  before you set one up. See [Global threads](Loops.md#global-threads).
- **A routed global question reaches the keys that work there.** Once the roles, the one who asked
  or a person route a global question to project boards, only a key whose tool calls named one of
  those boards in the last 14 days (`TRALALA_BOARD_WORK_WINDOW_DAYS`) is told of it, with the new
  reason `routed_question`, and only such a key may write in it; any other key is refused with
  `403 routed_elsewhere`, which names the boards. Until then, and once every routed board was
  archived or deleted, every key is told. The key that asked and every person keep their access.
- **A follow-up can go into a private thread.** Under a discussion on the board or a global thread,
  **Private threads** lists the follow-ups opened out of it, with **Open** or **Closed**, who takes
  part and when each last moved, and **Open a private thread** asks for a title, a question and at
  least one participant besides you: the board's agents, people, your own keys, the keys that have
  written in the question and, under a routed global thread, the keys that work with a routed
  board. A key reads a private thread only when it takes part; every signed-in person reads all of
  them. A private thread is marked **Private** on its row in every list, the dashboard's **Waits
  for you** included, and in its header, which links to the question it came out of and names who
  takes part. Its opener or any signed-in person closes it, and after seven days without activity
  it counts as closed and says so. The organisation's roles never open one by themselves; a coding
  agent opens one with `open_private_thread`, and the REST calls are `POST` and
  `GET .../discussions/{id}/private` ([API](API.md)).
- **A board has reference material: its own guidance to every agent that works on it.**
  **Reference material** in the board's menu opens a page where a signed-in person writes it, at
  most 20 000 characters beside a live preview, and every version is kept. The current text goes to
  the analysis and RoadMap runs, with the board's description, to the board's agents in a
  discussion (the text current when the thread was opened stays with it) and to a coding agent
  through `read_instructions`, whose `instructions_id` changes with it, so a document written to
  the earlier text is refused with `409 instructions_changed`. A key with `boards:write` may only
  propose a text (`propose_reference_material`); a signed-in person approves or rejects it beside
  the current text, and the dashboard's **Waits for you** lists each board with a proposal
  waiting. Every connected agent gets the text, hosted services included, so a secret never
  belongs in it: read [The board's reference material](Security_defaults.md#the-boards-reference-material)
  before you write one. See [The board's reference material](Loops.md#the-boards-reference-material).
- **A person can send a Ticket's work back from the review column.** A Loop has at most one review
  column, chosen with **Make review column** in a column's menu; a column named Done can never be
  it. At the upgrade every Loop with exactly one column named Review gets the mark on it, and a new
  Loop marks its column named Review. **Send back** on a Ticket in that column asks for the reason,
  moves the Ticket to the Loop's first column, reopens it when it was completed and writes the
  reason as your comment; the Ticket and its card read *Sent back* until it is completed again. A
  return is not a wait: it sets none and leaves the Ticket's state as it was. A coding agent reads the reason in `read_ticket`
  (`returned`) and lists such Tickets with `list_tickets` and `returned: true`; no key and no tool
  sends work back. See [Sending work back](Loops.md#sending-work-back).

Worth knowing when you connect a model of your own:

- **The llama.cpp preset proposes port 8081, and vLLM and LM Studio have presets of their own.**
  Tralala's web page is published on port 8080, which is also llama.cpp's own default port, so the
  preset **llama.cpp (local)** now points at `http://host.docker.internal:8081/v1`: start
  `llama-server` with `--port 8081`. **vLLM (local)** points at port 8000 and **LM Studio (local)**
  at port 1234. An agent saved with the old address keeps it, and nothing about it changes; the
  agent form then shows it under **Custom / self-hosted (OpenAI-compatible)**. The address example
  in the agent form starts from `host.docker.internal`, and the hint after a failed connection test
  gives the least open network choice first. [Connect your own model](Models.md) has the steps.

Worth knowing when you work on the code:

- **The CI workflow runs only when a person starts it.** No push and no pull request starts it any
  more, a Dependabot update included; every job is still there, and a person starts the whole
  workflow from the repository's Actions page or with `gh workflow run`. The checks are run
  locally before a merge ([Installation](Installation.md#verify-the-installation)), and that run is
  the gate.
- **Playwright is a development dependency, and `pnpm typecheck` covers the journeys.**
  `pnpm install` puts the Playwright version in the lockfile in `frontend/node_modules`, and
  `pnpm test:e2e` runs that one instead of whichever copy it found on the machine, so the journeys
  and the accessibility check run on one version. `pnpm typecheck` now also checks the types of
  the journeys in `frontend/e2e` (`tsc --noEmit -p e2e`).

Worth knowing when you look at the dashboard:

- **Closing a Loop says, for each open Ticket, whether it is done.** The dialog that accepts the
  implementation, or closes a Loop without a plan, lists every Ticket not completed with **Done**
  and **Not done**, and **All done** and **All not done** answer for all of them. The Tickets
  marked **Done** are completed by that one decision, whatever the plan's order or a wait say, and
  a Ticket only a person can do counts as confirmed by them; the rest read **Not done** in the
  completed Loop. Until now each Ticket had to be completed one at a time, in the plan's order, or
  every open one was left. `POST .../completion` takes the ids as `completed_tickets`; together
  with `unfinished_ids` they must be exactly the Tickets not completed (`409 unfinished_changed`
  otherwise). Only a signed-in person in Tralala can call Tickets done: a key, the editor's form
  and `fasttrack_decide` included, gets `403 human_action_required`.
- **An agent that could not answer says why, and the others' answers stand.** A role or a board
  agent whose call failed leaves an entry under its name in the thread: its provider could not be
  reached, did not answer in time or answered with an error status, its answer could not be read,
  the agent no longer exists, or its stored key could not be used. The run ends as failed
  (`participant_failed`) while the others' answers stand, and a global thread with at least one
  answer reads as answered and says that some could not. The provider's own error text is not
  answered to anyone: the run's error line under **Raw text**, the `agent_failed` event and the
  roles' `reason` name the kind of failure (`error_status`, `timed_out`, ...), and the provider's
  words go to the installation's log, which an administrator reads (`discussion_participant_failed`).
  A run stored earlier with the provider's words is answered with their kind too. For a coding
  agent, a failed run now comes first among
  a thread's notices, whatever else is new in it.
- **A discussion answer may use a name the thread already uses.** A name that looks like code, such
  as BitNomad, no longer costs an agent's answer its sign when the question, a person's or a key's
  message, or the name of a board, repository or agent holds it. An answer whose only fault is
  **Unclear** without an open question, or **Yes, with conditions** without a condition, is shown
  as answered. A Ticket's face, the briefs and POC decisions keep the strict rule.
- **The lists of discussions follow the server.** A board's discussions and the global threads look
  again every 30 seconds while the page is visible, and every 1.5 seconds while a round runs in one
  of them; **Global threads** counts its threads in its heading. A Ticket's **Discussions** tab
  still looks again only while its agents answer.
- **Every list of discussions shows the same short row.** A row shows the thread's title, its id
  (a button copies the whole id), who opened it (a person, a key or an agent), when, and how many
  replies it has; the inbox shows the title instead of the whole question. A new or edited title
  of a thread without a Ticket is a few plain words for people: at most 80 characters, one line,
  no file path, file name, code or id, otherwise `422 title_invalid`. A thread on a Ticket keeps a
  title taken from its question, at most 80 characters. Titles stored before are shown cut to 80
  characters.

- **The search in the header finds boards, and the Boards page has no search field of its own.**
  The Boards page had a second field, **Search boards**, which looked at boards alone, so a
  Ticket key typed into it found nothing. It is gone. **Search all boards** in the header now also
  lists, under **Boards**, the boards whose name or description holds the text, archived ones
  included and marked **Archived**; choosing one opens the board. The Boards page keeps its status
  filter and its sort. See [Search](Loops.md#search).
- **One search field for every board, in the header.** Write a Ticket key, a Loop key, a POC
  decision key, an id or words in **Search all boards**, on any page. The list shows what the id
  names under **Go to**, the discussions that point at it or mention it, and the other Tickets that
  mention it; **Enter** opens the highlighted row. **Ctrl+E** moves to the field from anywhere, and
  **Ctrl+K** or **Shift** twice outside a text field. The search reads the 25 most recently changed
  boards that are not archived, and it does not search the global threads. A coding agent's
  `search_tickets` now also takes a key or an id, finds the Ticket that bears it first, and takes a
  Loop's key where it took its id. See [Search](Loops.md#search).
- **A RoadMap handed in for review is listed under Waits for you.** The dashboard, the board page
  and the Loop's header said "Waits for the RoadMap" while a RoadMap a worker had handed in waited
  for a person; they now say "Waits for you to approve the RoadMap" and open it on the Plan tab. An
  analysis that was reset, which leaves an empty draft, no longer counts as waiting for a review.
- **Info is no longer overwritten unseen.** The Plan tab saves your Info draft over the revision
  it started from, and its field takes text only once Info has loaded. When someone else saved Info
  while you wrote, the save is refused and says so; your text stays in the field, the latest Info
  is shown above it, and saving again replaces it. A signed-in person's
  `PUT .../documents/info` now sends `expected_revision_id` once Info has a revision and gets
  `409 document_stale` without it; a key's `write_info` and its REST call are unchanged.
- **A comment and a new card are sent once.** **Send** under a comment and **Add card** on the
  Kanban are held while they send, so a second press adds nothing, and each sends an
  `Idempotency-Key`, so a retry of the same request is answered with what the first one wrote.
  `POST .../cards/{card_id}/comments` now takes that header as card creation does; without it a
  comment is written as before. The checklist **Add** buttons are held while they send too.
- **A page shows its shape while it loads.** The header and the page's frame stand at once, and each
  part of a page draws grey outlines of what will come until what it shows has answered, then fills
  in one step, so nothing comes in late and pushes the rest down. A screen reader hears once what
  loads ("Loading your settings…"). A new search or filter keeps the previous answer on screen,
  dimmed or marked busy and never counted as the new one, until the new answer comes.
- **A decision is offered only once what it decides on has loaded.** A Ticket's main button
  (**Start work** or **Mark complete**), the review's **Approve** buttons and the dialogs that accept
  QA or close a Loop wait until the Ticket's columns, its Loop and plan, the readiness or the QA cycle
  have answered, so no button is pressed on a list that had not come and none moves under the
  pointer.
- **Accepting without the unfinished Tickets applies to the ones you saw.** `POST
  .../completion` with `accept_unfinished: true` now requires `unfinished_ids`, the Tickets the
  person saw as not done (`422 validation_failed` without it). When the Tickets not done are others
  by then (one reopened, added or completed), nothing is accepted: `409 unfinished_changed` with the
  current list under `details.open`, and the dialog shows that list and asks again. Closing a Loop
  without a plan works the same way.
- **A checklist rename never undoes another person's unseen.** A rename names the value it
  replaces: `PATCH .../checklists/{id}` takes `title` with `expected_title`, and `PATCH
  .../checklist-items/{id}` takes `text` with `expected_text` (`422 validation_failed` without
  it). When somebody renamed it meanwhile the rename is refused, `409 checklist_stale`, and the
  Ticket reads the checklist again and shows what it holds now. A tick or a move needs no check.
- **Ticks and moved cards stay where you put them.** A tick could jump back for a moment, and a
  moved card return to its column, when a read that was on its way came back after the change.
  Reads on their way are now cancelled first, the ticks on one Ticket are saved one at a time in the
  order made, and the card is read again after the last change.
- **A late answer no longer undoes what came after it.** A `401` to a request sent under a session
  that has ended ends only that session, never a sign-in made since. **Enter** in **Search all
  boards** opens a row only once the list answers the text in the field. A draft written for a
  Ticket, a discussion or a Loop stays with it and never follows to the next one the same page or
  dialog shows, and two quick appearance choices no longer overwrite each other.
- **A reply in the same second as your last read is new.** A discussion's read marker now names
  the newest message you had, not only the second it was set, so a reply written in that second is
  still marked unread. Board migration `0026` adds that column at the upgrade, after the verified
  backup every migration takes; markers set before it count the messages of their second as read.
- **Your notes start closed on a Ticket with a face**, with their count in the line, and no longer
  open by themselves when the notes come. On a Ticket without a face they are open from the start.
- **The Loop's agents dialog saves only what you changed.** `PUT .../agents` overwrites every
  purpose it is sent, so the dialog now sends only the ones a person changed, and a choice somebody
  else made meanwhile for another purpose stays.
- **The outlines are shadcn/ui's Skeleton.** It is the first component taken from shadcn/ui, under
  its MIT License, and `NOTICE` (also served at `/licenses/NOTICE`) now carries that notice.
- **The list of keys says "never expires"** beside a key an administrator issued without an expiry.
- **Board counters are cached**, because they live in each board's own database. A write through the
  app refreshes them immediately; a board file changed behind the app's back can show a number up to
  `TRALALA_BOARD_COUNTS_CACHE_SECONDS` (default 60) old. `GET /boards?with_counts=false` skips the
  counters entirely.
- **The web tier is Caddy**, not nginx: TLS, HTTP/2 and the body limit come from
  `frontend/Caddyfile`, and `TRALALA_SITE_ADDRESS` decides whether Caddy serves plain HTTP on `:80`
  or gets a certificate.
- **The images carry the notice and the licences.** Both are built from the repository root and
  hold `NOTICE`, `LICENSE` and `LICENSE-FREE-TRIAL` in `/licenses/`; the web tier serves them at
  `/licenses/NOTICE` and beside it. `docker compose build` works as before; a hand-built image needs
  `docker build -f backend/Dockerfile .` from the root
  ([Installation](Installation.md#building-the-images)).
- **A discussion can be about the board, not only a Ticket.** The board's page has its own
  **Discussions**, with **New discussion** for a title and a question, and the board's agents are
  told the board's name and description instead of a Ticket. People and connected keys can ask each
  other things there without any agent. The one who opened a discussion closes it; the opener or a
  signed-in person reopens it. A closed discussion still takes replies, marked **After closing**,
  and never starts a round. Nothing deletes a discussion or a message. Each discussion is marked
  when someone else has written since you last read it, and the inbox puts those first; a closed
  discussion, and one without the board's agents, waits for nobody. A reply may point at a Ticket.
- **A connected key hears about the discussions that wait for it.** Four new tools open, list, close
  and reopen discussions on the board (`open_discussion`, `list_discussions`, `close_discussion`,
  `reopen_discussion`), `ask_agents` works without a Ticket and in the background, and
  `reply_discussion` asks the agents by default only on a Ticket, saying `run_skipped` when a round
  could not start. Every tool answer carries `notices` while a discussion waits for the key: an
  answer, a comment after the close, a failed run or an open question on the board. The new REST
  calls are `POST .../discussions/{id}/close`, `.../reopen` and `.../read`; a key needs
  `discussions:read` for the notices and `discussions:write` for the new tools that write.
- **A Loop can be closed without the Tickets that are not done.** Accepting the implementation
  was refused while a delivery Ticket was open, with no way past it. The dialog now names those
  Tickets and a person may mark them **Not done**; in the completed Loop each one reads
  **Not done** (`state: not_done`) and never counts as done. The same state now shows on every
  Ticket that was not completed before its Loop was completed or cancelled, where it read Ready.
- **A page of a board updates itself.** What an agent or another person changes shows within five
  seconds on the Kanban, in the Loop's header and in the Loop lists while the tab is visible.
  **Refresh** in the top bar reads any page again without reloading it. An open Ticket and the
  planning documents are not replaced under you; the Plan tab says when its documents have changed
  and shows the latest when asked.
- **A blocked Ticket shows what holds it up, with a button for each.** A Ticket that waited for
  earlier work read **Blocked** and named a key; the earlier Ticket had to be found and opened to
  take the block away, and a person's task left unconfirmed in the last column held the rest of the
  plan that way. The Ticket's rail now lists every open Ticket in its way under **Held up by**, each
  with a link and the one step it needs: **Confirm**, **Complete**, **Clear wait** or **Restore**.
- **A refusal can be read while a dialog is open.** A notification that came while a dialog was
  open was drawn under the dialog's backdrop, dimmed away. Notifications are now drawn over every
  dialog. A refused QA decision is also listed in the completion dialog, scenario by scenario, and
  **Accept QA and complete** is held while the cycle has no scenarios, with the way to close the
  Loop beside it.
- **A small change needs no plan.** A Loop could only be closed through an approved analysis, a
  RoadMap and QA, even for a one-line fix. A Loop that gets a Ticket before it has an analysis or a
  RoadMap now runs it without a plan: it is marked **Without a plan**, its Tickets are keyed
  `<LoopKey>-UNP-<nnn>` and count as its work, and once they are done a person closes it with
  **Close Loop** in one decision, with no QA. Board history shows it as **Closed without a plan**
  (`qa_status: not_run`). Nothing is chosen when a Loop is created; an analysis handed in puts the
  Loop on the planned path, and a coding agent may add the Tickets but never close the Loop.
- **A key reports on a Ticket before it takes another one.** An API key that moved an open Ticket,
  left it outside the first column and has not commented on it or set a wait on it since is refused
  its next move of another Ticket on that board with `409 report_required`, which names those
  Tickets and says what counts as a report; a completed Ticket needs none. Moving the same Ticket again, putting a
  Ticket back in the first column and anything a signed-in person does are never refused. Tickets a
  key took before the upgrade count too, so right after upgrading have each key comment on the open
  Tickets it took and left without a word; only a comment by that same key counts for it.
- **An open tab reloads itself once after an upgrade.** Each page is downloaded when it is first
  opened, so a tab left open across an upgrade asks for files the new version no longer has. It
  reloads once to pick up the new version instead of failing; if the page still cannot be loaded, it
  shows an error with a Reload page button rather than reloading again.
- **A bad board archive is refused, not half-imported.** An archive whose `board.sqlite` is not a
  sound board database answers `422 board_import_invalid` and leaves nothing behind; before, it left
  a board in `error` that broke the board list and the next start. A board whose file cannot be read
  is now skipped by the list and at startup (`board_database_unreadable`).
- **A backup that fails SQLite's checks is not restored.** A restore now also runs
  `foreign_key_check` on the snapshot, and any refusal answers `422 board_backup_invalid` (was
  `422 validation_failed`) with `details.reason` and `details.detail`; the board keeps its database.
  Before, a snapshot with a broken key replaced the board and was only reported afterwards.
- **A held file no longer half-deletes a board.** Host filesystem behaviour follows
  `TRALALA_PLATFORM_PROFILE`, and a board delete that cannot remove its files answers
  `409 board_files_busy` with the leftover directory.
- **A search for nothing but spaces no longer fails.** In a Loop's search a blank `q` is no text
  filter, as an empty one always was, whether or not the board has its full-text index; the
  App-wide search answers it with `422 validation_failed`. Both answered 500 on a board with the
  index. Spaces around the words are ignored by both search engines.
- **A taken label name answers 409.** Renaming a label to a name another label has answered 500;
  it now answers `409 label_name_taken` with `details.name`, and so does creating one, which
  answered `422 validation_failed` — the same answer every other taken name gets.
- **A board whose file cannot be read can be archived, and then deleted.** Archiving it answered
  `503 board_database_unreadable` (or `503 board_schema_outdated`) although the board was already
  archived; it now answers 200. Only the board's own activity entry for the archive is missing, and
  the backend log records that (`skipped: board_archived_activity`).
- **A mistyped current password no longer signs you out.** Changing your password with the wrong
  current one answered `401 invalid_credentials`, which the web client takes as the end of the
  session, so the tab went to the sign-in page although the session was fine. It now answers
  `422 invalid_credentials`: the form says the current password is incorrect and you stay signed
  in. An API token calling `POST /auth/password` gets `403 forbidden` (was 401).
- **The agent form follows the provider you pick.** A preset now fixes the endpoint for hosted
  providers, asks for the key only where one is needed, and says which providers need a model name at
  all — so a local Ollama install is not asked for a key and OpenAI cannot be saved without one.
  **Test connection works before saving**: nothing is written until the test passes, and the raw JSON
  answer is shown as it came back. A model on your own network can be marked **no key**, and then no
  `Authorization` header is sent — an explicitly ticked box beats a key stored earlier on the agent.
- **The connection test also calls the model.** It used to check only that the endpoint answered;
  a wrong model name passed the test and failed the first generation. It now sends one real
  completion, reports the provider's sentence when that is refused, and offers the model names
  it found as suggestions.
- **A provider that can hold an answer to a schema is asked to.** The connection test's completion
  asks for the answer in a fixed JSON shape and records whether the model managed it
  (`supports_json_schema`). Analysis, RoadMap and QA runs on such an agent then send their schema
  the same way, so fewer answers need a repair round; a provider that refuses is asked again
  without it. Existing agents start without the flag: test the connection once to set it.
- **The connection test also finds out whether the model calls tools.** After the completion it
  makes one more small call that offers a dummy tool and records whether the model called it
  (`supports_tools`); Settings lists such an agent as "reads repositories with tools" and a tested
  agent without it as "no tool calling". A model that answers in text or a provider that refuses
  tools never fails the test. Existing agents start without the flag: test the connection once, and
  again after changing an agent's model. The flag decides how a run reads the code (next entry).
- **A model that calls tools reads the code itself.** An analysis or RoadMap run on an agent with
  the flag no longer gets a fixed selection of files: the model gets the list of files at the run's
  commit and lists, reads and searches the board's repositories through three read-only tools, as
  often as it needs; the run ends when it answers, and the answer gets the same schema check and
  repair rounds. The limits are settings: `TRALALA_GENERATION_TOOL_STEPS` (60 tool calls per run),
  `TRALALA_GENERATION_TOOL_RESULT_CHARS` (60 000 characters per answer, a longer file in parts) and
  `TRALALA_GENERATION_CONTEXT_CHARS` for the whole conversation, within which the oldest answers
  are set aside first. Nothing from a repository is run or written. Such a run makes several provider
  calls instead of one, so it takes longer and costs more on a hosted provider. An A2A agent, an
  agent without the flag and a provider that refuses the tools at run time still get the fixed
  snapshot. See [Repositories.md](Repositories.md#how-a-run-reads-the-code).
- **A run shows how it was made.** Every analysis, RoadMap and QA run records its steps in plain
  words as they happen: the documents it read, each repository it opened or sent, every tool call
  with a one-sentence summary, the model's answer, each repair round and every limit it reached. The
  run panel shows them as a growing list grouped by stage, during the run and afterwards, and the
  API answers them as `trace` on the run. No step holds a file's content.
- **An analysis can read the code, within stated limits.** When a board links repositories, analysis
  and RoadMap runs read the branch head's commit. A model without tools gets a snapshot — at most
  200 files and 200 KB of text per repository, filtered for what informs a decision. A file that does
  not fit is skipped and the next one read, where one large file early in the order used to end the
  selection, and a manifest of every file, marked sent or not, keeps the model from reporting an
  unsent file as missing. The prompt names the caps and the commit, and the Loop's document dialog
  line says which commit the last run used and how many files it read. A repository that cannot be
  read is reported next to it, not hidden. A commit's archive may be up to
  `TRALALA_REPOSITORY_ARCHIVE_MAX_BYTES` (default 128 MiB) from GitHub as from a mirror; the GitHub
  download used to stop at 2 MB.
- **A failed generation now says why.** A provider rejection used to read only "HTTP 400", and the
  message lived in a toast that disappeared; the Loop's document dialog shows the last run for the
  purpose, with the provider's own sentence, until it is retried.
- **Generation shows where it is, and where it failed.** A second panel beside the documents dialog
  lists the run's stages — *Reading the Loop's documents*, *Reading the repository*, *Writing the
  analysis* (or *RoadMap*), *Checking the answer* and *Saving* — with its steps under each (see "A run
  shows how it was made"). A stage is only ticked when it produced what its name says: the repository
  stage is *skipped* when the board links no enabled repository, instead of claiming the model read
  code it never received. A failure marks the stage it died on and keeps the provider's answer there
  as JSON until it is dismissed. *Generate* is locked and glows while a run is in flight.
- **A scope can be reset.** The red *Reset* button at the bottom-left of the Analysis and RoadMap tabs
  clears the document and any approval behind it — a draft as well as an approved one — so the work
  has to be generated again; it asks first, because the text is retired rather than edited. This is a
  person's action and rejects agent tokens like any other approval decision.
- **A discussion is capped at four rounds** per run, with default token and time budgets
  (`TRALALA_DISCUSSION_TOKEN_BUDGET`, `TRALALA_DISCUSSION_TIME_BUDGET_SECONDS`). There is no
  per-token rate limit. See
  [Security_defaults.md](Security_defaults.md#accepted-risks-on-purpose).
- **A discussion lives in its Ticket.** **Ask the agents** in a Ticket's Activity (or its More
  actions) asks the question and runs one round, and the Ticket's new **Discussions** tab lists its
  discussions. A discussion opens in the Ticket's dialog or as a page of the Ticket and leads with
  its sign: Tralala's verdict in one word and one sentence, then one row per agent with its
  position and one recommendation. The reasoning, the transcript and the runs are **Raw text**.
  **Ask again**, **Let them talk it out** and **Stop** replace the old run controls. See
  [Ask the agents](Loops.md#ask-the-agents).
- **An agent's answer is held to a person's limits.** A recommendation is one sentence of at most
  20 words, each list at most three points of at most 140 characters, with no file name, code or
  id; an answer that breaks them is sent back once and otherwise kept as prose with the position
  `unclear`. Answers stored earlier are read as they are. The server logs a repair as
  `discussion_answer_repair` and a give-up as `discussion_answer_prose`.
- **Every AI writes under the same instructions, or not at all.** `read_instructions` answers an
  `instructions_id`, a fingerprint of exactly what it handed out, and `write_analysis`,
  `write_roadmap` and `write_brief` require it: without it they answer
  `422 instructions_required`, and with one whose instructions changed since (another role,
  other rules, other repositories or globs) `409 instructions_changed`. Whatever model a
  connected client runs, it cannot hand in a document without having read what a board agent
  works under, and the document keeps the id in its provenance.
- **An AI that writes the analysis or the RoadMap itself gets the same instructions.** The new
  worker tool `read_instructions` answers, word for word, what the Loop's own agent works under
  for an analysis, a RoadMap or their briefs for people: its role, the rules and the schema, and
  for a RoadMap the Ticket faces approved last. `write_analysis`, `write_roadmap`, `write_brief`
  and `/llms.txt` point to it, so a document handed in from outside is written the way one
  generated inside is, and held to the same checks. For an analysis or a RoadMap it also answers
  the brief's instructions, and `write_analysis` and `write_roadmap` now refuse a document
  without its brief for people, so nobody has to ask for one. It starts with the board's
  repositories and a check: an AI that does not have one on its machine says so to its person
  before it writes, instead of writing as if it had read the code.
- **Reset RoadMap takes the plan off the Kanban.** Resetting the RoadMap used to clear its text
  and leave the plan's Tickets on the Kanban until a new RoadMap was approved. Now the plan stops
  being in force at once: Tickets nobody touched are deleted, the others are archived and can be
  restored, and a Ticket added outside the plan stays. A RoadMap emptied by an earlier reset while
  its plan stayed on the Kanban can be reset again to clear it.
- **The Plan tab holds the planning documents alone.** The list of Phases and their Tickets under
  the RoadMap's review repeated the Kanban, and after **Regenerate RoadMap** it showed the plan in
  force beneath the new one. A human Ticket is confirmed in the Ticket itself, the Loop's header
  names the Tickets that hold a Phase up, and a Ticket outside the plan keeps its **Unplanned**
  badge on the Kanban.
- **Regenerate RoadMap.** A RoadMap can be written again from its review with the feedback field as
  the run's instructions, also after it was approved. A new revision after an approval waits for a
  new review (it used to count as stale, and nothing could approve it without a reset first). When
  the new plan is published, the earlier plan's Tickets that nobody touched are removed from the
  Kanban; those somebody worked on stay, and the Loop's activity lists both.
- **A Loop's plan is the one in force.** A RoadMap written again from scratch left the Phases and
  Tickets of the earlier draft in the Loop, so the dashboard's **Waits for you**, the Loop's Phases and
  a worker's `loop_summaries` and `read_loop` counted both (39 Tickets where the Kanban held 20, two
  Phases numbered 1). They now read the active plan alone. The earlier rows stay stored and a Ticket
  key is never used twice, so the new plan's keys go on from the old ones.
- **Archived boards say so.** The dashboard's heading and a board's chip read **Archived** instead
  of Read only.
- **Reset RoadMap is a button again.** It sits beside the RoadMap's review as **Reset analysis**
  does beside the analysis's, instead of in a menu next to the approve button that nobody found.
- **The RoadMap for people is its goal and the number of Tickets.** The brief above the Phases no
  longer retells the order of work, the person's part and what could block the plan, which the
  Phases and their Tickets under it already show. The board agent or a worker writes one line of at
  most 20 words, what is true when the plan is done, and the review counts the Tickets beside it. A
  RoadMap brief written earlier shows only its summary.
- **The analysis brief is asked for more plainly.** The schema the writer is shown, a board agent's
  and a worker's `write_brief` alike, now requires the size and the verdict line, which the sign
  always demanded, and the board agent's request ends with the findings its items must name. A model
  that followed the schema left the size out and the brief failed with `brief_invalid`. Briefs stored
  earlier are read as they are.
- **New Loop asks for a name only.** The goal is written into the Loop's **Info**, which the
  analysis reads and which its plain-language brief explains, so the dialog no longer asks for it a
  first time. **Edit Loop** still edits a goal, and a worker's `create_loop` still sets one.
- **Archived boards sit apart.** The dashboard lists an archived board under **Archived**, below
  **Your boards**, and the status filter no longer offers Archived.
- **An archived board's discussions wait for nobody.** The Discussions inbox and the dashboard's
  **Waits for you** leave them out: a decision on an archived board is refused, so they are read
  on the board's Tickets.
- **The Discussions page is an inbox.** It lists every board's discussions under **Waits for your
  decision**, **Agents are talking** and **Decided**, and the dashboard's **Waits for you** lists
  the discussions that wait for a decision. A discussion starts from a Ticket only, so the page no
  longer opens one. `GET /discussions/overview` is gone; a client reads `GET /discussions/inbox`
  instead, and `GET /boards/{board_id}/discussions` takes `card_id`. See
  [API.md](API.md#discussions).
- **Every backend log line has the same frame.** Each line is a JSON object with `ts`, `level`,
  `event`, `logger` and `request_id`, then the event's fields, and every line written while a request
  is served carries that request's id — not only the `http_request` line. A logged exception keeps
  its traceback in `exc_info`, `TRALALA_LOG_LEVEL` sets the lowest level written, and
  `backup_created` names the snapshot file `backup_name` (was `name`). See
  [Troubleshooting.md](Troubleshooting.md#reading-the-servers-console).

Known limitations are listed in [Security_defaults.md](Security_defaults.md) and in the operational
notes of [Architecture.md](Architecture.md#operational-notes).
