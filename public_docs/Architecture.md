# Architecture

How Tralala is put together: one service layer, one database per board, one worker surface. Read this
after [Installation](Installation.md) and [Onboarding](Onboarding.md); the product rules themselves
live in [Loops.md](Loops.md) and the endpoint reference in [API.md](API.md).

| Question | Where |
| --- | --- |
| what a Loop is and in which order work happens | [Loops.md](Loops.md) |
| the exact request/response contract | [API.md](API.md) |
| tables, revisions and integrity rules | the *Storage model* section below |
| why something is built the way it is | the reasoning paragraph in the section that describes it |
| what an external agent may call | [Agent_usage.md](Agent_usage.md), `GET /llms.txt` and the documents it links |

## Overview

```text
browser ── Caddy ──┬── React UI (built SPA)
                   │      │
                   │      ├── WebMCP adapter (in-page tools)
                   │      └── REST  /api/v1
                   │
external agent ────┴── /mcp (JSON-RPC)  ──┬── FastAPI ── Services ── storage
                                          │                  │
                  /llms.txt, /llms/* ─────┘                  ├── registry.sqlite
                                                             └── boards/{uuid}/board.sqlite
                                                                 + attachments/
```

One modular Python monolith. Every interface (React UI, WebMCP adapter, external workers over REST
or MCP) reaches the same service functions; no business rule is duplicated in the frontend, in the
WebMCP tool definitions or in the MCP catalogue. Caddy in front is a web tier, not a second brain: it
serves the built bundle, proxies the API and terminates TLS.

The worker surface has one source: `backend/app/services/agent_tools.py` describes the tools an
external agent may call (name, description, JSON Schema, required scopes, handler). `/mcp` serves it
and `/llms/tools.md`, one of the documents `/llms.txt` links, describes it; both end in the same
service calls the REST routes use. The browser
WebMCP adapter stays a separate, UI-contextual surface for a person's own session.

### Authoritative hierarchy

```text
App (Tralala shell, Board overview)
  Board (a project, application or defined part of one)
    Loop (one feature or coherent change initiative)
      Loop page: the next decision and the Loop actions menu, then the tabs Kanban, Plan, Notes
      Kanban: Loop-owned columns containing Tickets, each opening the Ticket view
      Plan: Info, Analysis and RoadMap with their reviews
      Numbered delivery Phases, shown in the RoadMap and on Tickets
```

A Board contains Loops; a Loop owns its Kanban, columns, Tickets and planning documents. Two Loops
in one Board never share columns or ordering. The Board stays the storage boundary: `registry.sqlite`
holds global metadata, `boards/{uuid}/board.sqlite` holds every Loop of that board. Phases are
planning groups, not Kanban columns.

### Backend layers

| Layer | Location | Responsibility |
| --- | --- | --- |
| API | `backend/app/api` | HTTP routing, authentication dependency, envelopes, status codes |
| Services | `backend/app/services` | Business rules, transactions, activity logging, ordering |
| Repositories | `backend/app/repositories` | Typed interfaces a service reads and writes through, the units of work that open a reader or writer on a board or on the registry, a board's files (its database and attachments) as boards are created, copied, exported, imported and deleted and uploads are stored, and whether a board has its FTS5 card index; `repositories/sql` implements them over SQL |
| Rows | `backend/app/db` | One typed row class per table, generated from the migrations by `python -m tools.dbgen` |
| Storage | `backend/app/storage` | SQLite engines, migrations, registry and per-board databases |
| Schemas | `backend/app/schemas` | Pydantic v2 request/response validation |
| Core | `backend/app/core` | Settings, errors, security primitives, actor context, rate limiting, host filesystem profile |
| Seeds | `backend/app/seeds` | Factory data seeded into a new registry, currently the role templates |
| Worker tools | `backend/app/services/agent_tools.py` | The curated catalogue an external worker may call, served by `/mcp` and described by `/llms/tools.md` |

### Frontend layers

| Layer | Location | Responsibility |
| --- | --- | --- |
| App shell | `frontend/src/app` | Router, providers, layout |
| Features | `frontend/src/features` | The dashboard and boards, the Loop page (Kanban, Plan, Notes), the Ticket view as dialog and page, history, discussions, settings, auth |
| UI kit | `frontend/src/components/ui` | The primitives every feature draws with (tabs, segmented control, expander, chip, avatar, menus, section, empty state, drop zone, facts), built on the platform and the tokens of `src/index.css`; a feature never draws its own |
| API client | `frontend/src/lib/api` | Typed REST client, one module per domain composed into `api`; `client.ts` unwraps the envelope and sends the CSRF header |
| WebMCP | `frontend/src/webmcp` | Capability detection, registry adapter, contextual tools |
| Theme | `frontend/src/themes` | Theme kits (`data-theme-kit`) x dark/light/system over semantic CSS variables |
| Web tier | `frontend/Caddyfile` | Static SPA, one security header policy, reverse proxy, TLS |

## Storage model

- `data/registry.sqlite` holds boards, board templates, role templates, agents, actors, sessions,
  credentials, the repositories a board is about (with their sealed read-only tokens), the
  `board_repositories` and `board_agents` links between a board and what works on it, which key
  worked with which project board lately (`board_work`) and registry-level idempotency records.
  Secrets live here rather than in a board database, so a board export never carries one.
- The installation's own log lives in the registry too (`log_entries`, and the days it keeps in
  `log_settings`): every line the backend logs becomes a row, written in the background by
  `services/log_store.py` so logging never waits on it, with the columns `services/log_rows.py`
  decides, which never hold an IP address, a header, a body or a user name. Only a signed-in
  administrator reads it, and nothing in it is sent out of the installation.
- `data/boards/{uuid}/board.sqlite` holds Loops, their documents, approvals, plans, QA cycles,
  history, Loop-owned lists, Tickets (cards), labels, checklists, comments, discussions, the per-Loop
  agent preference per purpose and activity.
- One board is not a project: the global board (`boards.is_global`), the home of the global threads.
  It is a board database like any other, created when the application first starts
  (`BoardService.ensure_global_board`). Every list of boards as projects leaves it out, and what
  would make it a project or remove it is refused (`409 global_board_reserved`).
- `data/boards/{uuid}/attachments/{attachment_id}.bin` holds the uploaded files of that board. The
  directory and the database are one unit: deleting a board removes both, duplicating it copies both,
  and an export carries both.
- `data/backups/{uuid}/backup-YYYYMMDDTHHMMSSZ.sqlite` holds consistent snapshots, each with an
  optional `backup-YYYYMMDDTHHMMSSZ-attachments.zip` partner that carries the board's files at that
  moment. Restoring and pruning treat the pair as one. A snapshot or archive being written carries
  the suffix `.partial` and is moved onto its name only when complete, the archive before the
  snapshot; listing, restoring and pruning ignore such a file, and the board's next backup removes
  one a stopped run left behind.
- `data/exports/` is reserved for generated exports; the export endpoint streams the archive instead.
- `data/.session-secret` holds the generated per-install session secret when `TRALALA_SECRET_KEY` is
  unset (owner-only permissions); `data/.bootstrap-password` holds a generated first-administrator
  password until that account changes its password, which deletes it; `data/.process.lock` proves
  that one backend process owns the directory.

Board ids are UUIDs validated before any path is constructed, so user input never reaches the
filesystem. Each board engine is created with `NullPool`, `foreign_keys=ON`, WAL journaling, a
5 s busy timeout and a 64 MiB journal size limit; engines idle longer than
`TRALALA_BOARD_IDLE_CLOSE_SECONDS` are disposed, and the cache is capped so a host with many boards
cannot exhaust file handles. A board that goes out of use that way, or at shutdown, gets SQLite's
`PRAGMA optimize` and a checkpoint that empties its `-wal` file.

## Request lifecycle

1. Caddy serves the shell or forwards `/api`, `/docs`, `/openapi.json`, `/mcp`, `/llms.txt` and
   `/llms/*`, with
   a streaming body ceiling one step above the backend's own. It also forwards `/.well-known/*`,
   `/robots.txt`, `/authorize`, `/token` and `/register`, which the backend answers with a `404` in
   the JSON envelope, so a client that probes for OAuth metadata or for `robots.txt` learns that
   there is none instead of getting the shell with a `200`.
2. Middleware assigns `X-Request-ID`, rejects a declared body over the limit and adds security
   headers; the endpoints that read raw bytes (`/mcp`, attachment upload, board import) count the
   bytes as they arrive, so a chunked body without a `Content-Length` header is bounded too.
3. `get_context` resolves the actor from a bearer token or a signed session cookie (validated
   against the `sessions` row), enforces CSRF for cookie-authenticated mutations, and applies the
   per-actor rate limiter. Session scopes come from the account role: `admin` has every scope,
   `member` every scope except `users:admin` and `credentials:admin`. Authentication happens before
   `/mcp` parses a body.
4. The router validates the payload with a strict Pydantic model and calls a service.
5. The service authorizes the scope, opens exactly one board transaction, mutates state, writes an
   activity entry and returns a plain dict.
6. The response is wrapped as `{success, data, request_id, meta}` and validated by the response
   model.

Board access is guarded by a re-entrant per-board lock shared by `open`, `session`, `reader` and
`restore`, so a restore is exclusive inside the process.

Routes and their dependencies are plain functions, so FastAPI runs each request in a worker thread
and the event loop keeps to connections, middleware, request bodies and event streams: a slow
request does not hold up the others. The three endpoints that read raw bytes stay asynchronous and
hand authentication and the service call to the same pool. It runs 40 requests at once
(`THREADPOOL_TOKENS` in `app/main.py`); requests to one board still queue on that board's lock, and
SQLite takes one writer per database. A transaction that writes starts with `BEGIN IMMEDIATE`, so
it holds the write lock before it reads: a second writer waits up to the 5 s busy timeout at its
start instead of failing halfway, and then reads what the first committed. A reader starts with a
deferred `BEGIN` and blocks nobody. Alembic keeps the migration it is running in module globals,
so the process runs one migration at a time: boards created, imported or migrated at once get
their schema one after the other (`app/storage/schema/runner.py`). An open event stream waits for
its next event on a limiter of its own (100 streams), so open streams cannot use up the threads
that requests run in.

## Consistency across databases

SQLite has no cross-file transactions, so:

- A request mutates at most one board database.
- Board creation inserts a `maintenance` registry row, creates the database at the board chain
  head through Alembic, then flips the row to `active`. Failures set `error`;
  `BoardService.recover()` repairs rows left in `maintenance` during startup.
- Board import writes the archive's database into the new board's directory and has the Migration
  Manager judge it (read only, untrusted, `integrity_check` first) before a registry row exists, then
  adds the row, migrates, and activates. A refusal or any later failure removes the files, the
  pre-migration snapshot and the row, so a bad archive never becomes a board.
- Schema upgrades are owned by `MigrationManager`: the registry chain runs first, then every board
  is migrated eagerly and sequentially before requests are served, with a verified pre-migration
  snapshot and post-migration integrity checks. A failed board is marked `migration_failed` and
  blocks mutations until `POST /boards/{id}/migrate` succeeds.
- Deleting a board removes the board directory and its backups **before** the registry row, so an
  interrupted delete leaves a board that can be deleted again rather than a row pointing at nothing.
- Card transfer between Loops or Boards is not supported: it would bypass the approved plan. The
  endpoint is removed and the service answers `409 plan_change_required` so a caller gets an
  actionable error instead of a silent shortcut.
- Board templates are registry rows because they are selected before a board exists. Creating a
  board with `template_id` stores the template's column names as the board's Loop defaults and its
  labels in the new board database; it never creates ownerless columns. Creating a Loop copies
  those defaults into Loop-owned columns.
- AI roles are split in two on purpose: `role_templates` (shared, editable) and `agents` (identity,
  connection, sealed credential, template reference or override). Discussions, mentions and
  generation runs persist `AgentService.role_snapshot(...)`, so later template edits cannot rewrite
  what an agent was told. A generation run's snapshot also names the temperature and output limit
  the agent was set to when the run was queued, `null` for one nobody chose (then none is sent).
- Every AI output names the words it was given and the build that gave them. A generation run
  keeps its whole system prompt and names the build (`build`, the stamp `TRALALA_BUILD`) in its
  snapshot. A discussion answer's `answer_json` and a completed mention job's role snapshot name
  the version of the instructions the agent was told how to answer in (`instructions_version`) and
  the build that ran the call. A change to those instructions raises their version
  (`ROUND_INSTRUCTIONS_VERSION` in `services/discussion_answers.py`,
  `MENTION_INSTRUCTIONS_VERSION` in `services/mentions_prompt.py`); a unit test holds each text to
  the digest recorded for its version.

## Loop workflow

The Loop workflow is the only place where planning rules live, and every interface reaches it
through `services/loops.py`, `loop_documents.py`, `loop_plans.py`, `loop_generation.py`,
`loop_qa.py` and `loop_history.py`.

- **Documents.** Five slots per Loop: `info` (human intent), `analysis_ai`/`analysis` and
  `roadmap_ai`/`roadmap`. Revisions are immutable, current and approved pointers are separate, and
  the human views are rendered by the server from the validated structure, so a model cannot
  invent or omit work only in the summary.
- **Approvals.** `loop_approvals` stores human decisions bound to exact revision ids and source
  hashes. Any change to an input revision makes the dependent approvals stale; the Loop stage
  becomes `replanning` and execution transitions are frozen until a replacement plan is approved.
- **Plans.** The structured RoadMap revision is authoritative. Phases and planned Tickets carry
  stable UUIDs and keys; the relational rows are a validated projection. Validation rejects
  unknown references, self-dependencies and cycles, including the implicit normal-Ticket-to-Phase
  edge. RoadMap approval publishes every Ticket in one transaction and is idempotent.
- **Readiness.** Phase completion is derived from Ticket dispositions; a Phase is entered when its
  prerequisite Phases, prerequisite Tickets and its own pre-phase gates are satisfied. A gate
  never depends on its own Phase, so it cannot deadlock. `GET /readiness` and every completion
  transition use the same evaluation.
- **QA.** Accepting implementation and accepting QA are separate human decisions. One QA Task
  carries an agent view and a human view built from the same scenario ids. Agent-submitted results
  are recorded, never accepted on the agent's behalf.
- **History.** Completion writes an immutable, hashed snapshot into `loop_history` (plus
  `loop_history_artifacts` for bounded evidence bytes) inside the same transaction, and marks the
  Loop read-only. Repeated finalization returns the existing record. The FTS index is compared with
  the table at startup and rebuilt when a restore or copy left it behind.
- **Reading a board's Loops.** `GET /boards/{id}/loops` serializes every Loop with a constant number
  of statements (documents, approvals, plans, QA cycles and progress are loaded per board rather
  than per Loop); keep it that way, because one query set per Loop is what makes the overview slow.
  Legacy imports use the same envelope with `source_kind = imported_legacy` and never create
  Tickets or approvals.

The human-facing order of a Loop is in [Onboarding](Onboarding.md#the-order-of-work-inside-a-loop).

## Ordering strategy

Lists and cards use integer `position` values spaced by 1024. Inserts target the midpoint between
neighbours; when no integer gap remains the scope is normalized to `1024, 2048, …`. This keeps
reorders O(1) writes in the common case and bounds normalization to rare, list-scoped rewrites.

## Cost of listing boards

Board counters (`loop_count`, `list_count`, `card_count`) live in each board's own database, so a
naive list would open one file per row. The registry keeps the last measurement in `board_stats`,
drops it when that board is written to, and re-measures after `TRALALA_BOARD_COUNTS_CACHE_SECONDS`:
the numbers still come from the board, but the dashboard pays for one registry read. `GET /boards`
accepts `with_counts=false` for a caller that only needs names. Measured with 100 boards: 1337 ms
with no cache, 15 ms once the counters are known, 13 ms with the flag.

## Concurrency and idempotency

- Cards carry an integer `version`. Update and move require the expected version and return
  `409 version_conflict` with the current version otherwise.
- `Idempotency-Key` on board/card creation stores a SHA-256 fingerprint plus the response. A replay
  with the same payload returns the stored response; a different payload returns `409
  idempotency_key_reused`. Two board creations with one key at the same time take turns on the
  registry's write lock: the second answers `409 creation_in_progress` while the first is still
  creating the board, and a retry afterwards replays its response. The worker tools reuse the same
  idea per tool (identical content within five minutes is a retry, not a second write).

## Changes made elsewhere

A page of a board follows the board for what an agent, another person or another tab changed. Every
write adds a row to the board's activity log and none is removed, so the number of rows and the
newest row's id are a change marker; a count is needed because timestamps have second precision, so
two writes in one second can leave the newest row the same. The frontend asks
`GET /boards/{id}/activity?limit=1` for the marker every five seconds while the tab is visible, and
at once when the tab is shown again. A marker that differs invalidates the board's listings (the
board and its Loops, a Loop's columns, cards, readiness and notes, the activity and the discussion
lists), which refetch the authoritative state. A change waits while a dialog is open or a change of
the person's own is on its way, and a later answer takes it up.

What a draft or a decision is checked against is not followed: a Ticket's own view carries the
version its changes send, and the planning documents the revisions an approval binds to. The Plan
tab compares the revisions on screen with the Loop's summary instead: a document handed in while the
page showed none is read at once, and a text on screen that is no longer the current one gets a
line that says so, with **Show the latest**. **Refresh** in the header reads everything a page
shows again, on any page, without loading the page anew.

## Discussion runs

A discussion is steered through *runs*. `RunService` writes a `discussion_runs` row, then either
executes one round inline (a single interactive round) or hands the loop to an in-process
`ThreadPoolExecutor` (multiple rounds or autonomous mode). The executor holds no state of its own:
the run row is the control channel, so `pause`, `resume` and `stop` are plain updates that the loop
observes between participant calls and between rounds. Nothing is queued in a broker, which keeps
the "one backend process per data directory" rule intact.

- Each round is one pass over the participants and is recorded in `discussion_rounds` with answers,
  failures, repeats, tokens and wall time. `discussion_threads.round_count` is the monotonic round
  counter for the whole thread; `discussion_runs.rounds_completed` counts rounds inside one run.
  A thread's `max_rounds` defaults to 3 and is capped at 4 — the point where a discussion either
  converged or started repeating itself — and the cap also applies to a value stored before it
  existed.
- Participants answer one after another inside a round, and each prompt carries the answers already
  given in that round. A `roundtable` thread only reaches consensus once an earlier round produced
  answers, because whoever opens a thread has read nobody.
- Every answer follows one standard (`services/discussion_answers.py`): a position (`yes`,
  `yes_with_conditions`, `no`, `unclear`), a one-sentence recommendation, reasons for and against,
  conditions, open questions and a confidence, stored in `discussion_messages.answer_json` beside the
  prose in `content`.
- The recommendation and the four lists are the answer's sign, what a person reads by default, so
  they get the Ticket face's discipline: the recommendation is one sentence of at most 20 words
  (`RECOMMENDATION_WORDS`, with a 200-character schema cap), each list holds at most 3 items
  (`ITEMS`) of at most 140 characters (`ITEM_CHARS`), and every one of them passes the plain-text
  rules of `services/plain_text.py` (`plain_rules`: no file path or file name, code span or fence,
  code symbol, UUID or other id). A word that equals a known name passes the code-symbol check:
  the thread's title and question, the messages people and keys wrote (a role agent's message,
  an agent's message by one of the thread's participants, counts for nothing), and the names of
  the project boards, repositories and agents (`services/discussion_names.py`). The reasoning is
  the agents' side: up to 8 000 characters, with no rule on its content. The limits are counted
  and matched, never judged by a model, and
  `answer_instructions()` tells the agent who reads which part. `read_object` collects every
  finding as one line that names the field, the rule and the text
  (`conditions[1]: looks like a file path (Banner.tsx)`, a list item by its 0-based index).
- `services/discussion_ask.py` asks with the schema (`answer_schema()`, carrying `maxItems` and
  `maxLength`) where the provider takes one, and repairs a broken answer once (`MAX_REPAIRS`): the
  repair message quotes every finding, one per line, and repeats the limits. Each repair logs
  `discussion_answer_repair` on `tralala.discussions` with the discussion, the participant, the
  round and the findings as field and rule (never the text); an answer that still breaks the
  standard logs `discussion_answer_prose`, keeps its first prose (cut at `PROSE_CHARS`, 20 000
  characters, with a note that says so) and the position `unclear`, with the findings as its
  `problem`. When the only findings left are `unclear` without an open
  question or `yes_with_conditions` without a condition, the structured answer is kept instead
  (`kept_answer`, logged as `discussion_answer_kept`), with those findings as its `problem`. An
  answer stored under the older, looser limits is read as it is.
- After every round `services/discussion_synthesis.py` computes the decision support from each
  participant's latest answer and stores it in `discussion_rounds.synthesis_json`: who is for going
  ahead, who is against and who cannot tell, the conditions, the open questions and a suggested
  verdict by fixed rules. Its reason (`suggest`) is one sentence of at most 20 words that counts
  each side and names nobody; the view names who cannot tell and who is missing from `unclear` and
  `missing`. No model writes it, and it is never a decision.
- Budgets are enforced before each participant is asked (accumulated time, the first round
  included) and after every answer (tokens), so a runaway loop stops instead of spending the whole
  budget in one round. A run always has both: when
  the caller sends none, it takes `TRALALA_DISCUSSION_TOKEN_BUDGET` (default 200 000) and
  `TRALALA_DISCUSSION_TIME_BUDGET_SECONDS` (default 900), and an operator sets either to `0` to
  disable that default. The round cap bounds how many calls a question makes; the budgets bound how
  large each call may be, which is what protects the bill.
- Duplicate guard: each agent message stores `content_sha256`. When an agent repeats its previous
  answer the message and vote are not inserted again; a round with only repeats ends the run as
  `no_progress` and is never read as agreement.
- Termination is explicit: `completed` (rounds used up), `completed` with `stop_reason=consensus`,
  `stopped` (at a caller's request, or with `stop_reason=access_ended` when the one who
  started or resumed the run may no longer write in its thread, which is checked before every
  round: a key routed out, revoked, expired or without the right, a participant who left a
  private thread, an account disabled or a board archived; a person's session is not asked
  again), `failed` (every participant errored, `all_participants_failed`, or one did while the
  others answered, `participant_failed`), `budget_exhausted` or `no_progress`. A participant whose
  call failed leaves an entry under its own name (`status` `failed`, no answer and no vote) that
  says it could not answer and the class of the reason (could not connect, timed out, an error
  status, an answer that could not be read, a stored key that could not be used), never the error
  itself. A run whose round was interrupted by pause/stop still records that partial round, which
  is why `rounds_completed` can advance once after a pause.
- Only one run per thread can be active; review decisions are rejected while a run is running or
  paused.
- A human message is answered automatically in `roundtable`/`autonomous` threads (one background
  round per message). A `manual` thread requires an explicit `@agents` (or participant name)
  mention or an explicit run. The message insert publishes first and the run is requested after it
  commits; a running or closed thread simply keeps the message.
- Startup reconciliation: runs left
  `running`/`paused` fail with `process_restart`, their thread `run_state` returns to `idle`,
  interrupted mention jobs fail as retryable and queued ones resume. A crash therefore never leaves
  a thread that refuses new runs, review or retry.

### Event stream

Every state change also appends a `discussion_events` row with an autoincrementing `seq` in the same
transaction, and only then fans out to in-process subscriber queues (one per open SSE connection).
Because the log is written first, a client that reconnects with `Last-Event-ID` replays what it
missed instead of trusting the socket; the endpoint subscribes *before* it replays and drops
already-seen sequence numbers, which closes the race between the two steps. Subscriber queues are
bounded and drop their oldest entry rather than blocking a worker, so a slow reader cannot stall a
run. Events are hints for the frontend: they invalidate the discussion queries, which refetch the
authoritative state, and polling remains as a fallback when `EventSource` is unavailable.

The same machinery serves ticket comments through a second scope (`card_events`, streamed by
`GET /boards/{id}/cards/{card_id}/events`). `EventService` derives the scope from the event row, so
one publish path covers both streams.

## Global threads and private threads

- A global thread is a discussion on the global board. Opening one adds every enabled agent whose
  role template has the scope `organisation` as a participant (`services/global_roles.py`) and
  starts one round in the background; a start that is refused never fails the question. Where the
  roles stand (`roles`) is read from the thread's newest run and its answers, so no column records
  it.
- In place of the board briefing, a role's prompt opens with the installation's overview
  (`services/organisation_overview.py`): the project boards with their descriptions, open Loops and
  the keys that worked with each within the window, the repositories by name, address and linked
  boards, and the other enabled agents, cut to 16 000 characters. No repository content is read for
  it.
- A role answers the standard with `guidance` and `route` beside it (`services/role_answers.py`).
  `services/discussion_routes.py` matches every name against the overview, strikes one it cannot
  place, and stores the route on the thread (`route_json`) with who set it (`route_source`); a
  role's answer sets it only while no opener or person has. A routed agent with an address of its
  own joins the thread as a participant.
- `services/board_work.py` records, at most once a minute per key and board, that a key's tool call
  named a project board (`board_work` in the registry; the minute is kept in memory, per process).
  `services/discussion_route_access.py` decides from it, as pure functions, which keys a routed
  thread reaches: only those get its notice (`routed_question`) and may write in it
  (`403 routed_elsewhere`). A person, the opener and a thread without a valid route are never
  narrowed.
- A private thread is a thread with `visibility` `private` and `parent_discussion_id` naming its
  question. Its participants are rows of `discussion_participants` of three kinds (`agent`, `key`,
  `person`); a key or a person takes part with an empty role prompt, so a round asks only the local
  agents. `services/discussion_privacy.py` is the one rule of who reads it: every statement that
  lists threads filters by the reader (`thread_reader`), and every path that names one thread asks
  `readable`, so a key outside it gets the answer for a thread that does not exist.
  `services/discussion_private_threads.py` decides who may open one. Seven days of silence close it
  as it is read (`effective`), with no scheduled job; the next message writes that close.

## Discussion navigation

A thread belongs to one Ticket, and through it to one Loop, or to the board itself. A thread on a
Ticket records `loop_id`, `loop_key`, `loop_name` and `ticket_key` and is reached through its
Ticket. A thread on the board has none of them: it is reached at
`/boards/:boardId/discussions/:discussionId`, from the board page's Discussions
(`features/discussions/BoardDiscussions.tsx`, where **New discussion** starts one) and from the
inbox. Nothing infers a default Loop from a board.

- **The Ticket's Discussions tab** (`features/cards/TicketDiscussions.tsx`) reads
  `GET /boards/{board_id}/discussions?card_id=` as the Ticket opens, so its count is right at once.
  The list carries no synthesis, so while the tab shows it also reads each thread's detail, and
  looks again every 15 s while the agents answer in one of them. **Ask the agents**
  (`AskAgentsDialog.tsx`) reads the board's askable agents from `GET /boards/{board_id}/actors`,
  creates a `roundtable` thread with the chosen `participant_ids` and the default round cap, starts
  one round (`POST .../start` with `rounds: 1` and `background: true`, so the route answers at
  once and the round runs in the back; without the flag a single round runs inline, which is what
  a worker's `ask_agents` relies on) and opens the new discussion while the agents answer.
- **In the Ticket's dialog**: on the Loop page `?discussion=<id>` beside `?card=<id>` shows the
  discussion in the Ticket's dialog over the Kanban (`useTicketDialog.ts`). Back to the Ticket
  drops `discussion` and keeps `card`; closing drops both. A row of the tab opens there.
- **As a page of the Ticket**: the lazy route
  `/boards/{board_id}/loops/{loop_id}/tickets/{card_id}/discussions/{discussion_id}` shows the same
  view (`DiscussionView`, host `page`) with the breadcrumb Board / Loop / Ticket / question. Open as
  page, Copy link, the inbox's rows and the tab on the Ticket's page lead there. The rail's Ticket
  fact links `/boards/{board_id}/loops/{loop_id}?card={card_id}`.
- **The inbox**: the Discussions page (`GET /discussions/inbox`, `DiscussionService.inbox`) reads
  the threads that are not cancelled on every registry board that is not archived (a decision
  there is refused, so nothing on it waits for anyone), one statement per board database
  (`DiscussionThreadRepository.inbox`: the thread with its Ticket, Loop, newest round and newest
  decision), and the pure rules of `services/discussion_inbox.py` group them by who they wait for
  (`your_decision`, `agents`, `nobody`), newest activity first in each group, at most 200 rows. A
  board whose database cannot be opened is left out. The dashboard's "Waits for you" lists the
  `your_decision` rows after the Loops. Both refresh every 30 s while visible, and a discussion's
  events invalidate them. The inbox opens nothing new: a discussion starts from a Ticket, from a
  board's Discussions or with Ask globally.
- **The global threads**: the Discussions page reads the global board (`GET /boards/global`) and
  lists its threads under Global threads (`features/discussions/GlobalThreads.tsx`), open or closed,
  each opening at `/boards/:boardId/discussions/:discussionId` like a thread on any board; **Ask
  globally** starts one there. A question lists its private threads under itself
  (`PrivateThreads.tsx`), and a private thread opens at the same kind of address. The board's and
  the global lists ask again every 30 s, every 1.5 s while one of their threads has a round running
  (`src/lib/refresh.ts`); a Ticket's Discussions tab looks again only while its agents answer.

## Ticket mentions

An `@` mention in a ticket comment starts an asynchronous agent reply. `CommentService` saves the
comment first, `MentionService` resolves the mentioned names against the *enabled* registry agents
(`@[Agent Name]` is the unambiguous form the composer inserts; a bare `@Name` matches an enabled
name exactly), and queues one `comment_mention_jobs` row per agent. The job row is the status
channel (`queued` → `running` → `completed`/`failed`) and work runs on an in-process
`ThreadPoolExecutor`; no broker is introduced, exactly like discussion runs.

- The job stores a role snapshot at enqueue time, so later role-template edits cannot rewrite what
  the agent was asked.
- Context is assembled from the ticket (title, description, list, priority, due date, labels), its
  checklists and items, attachment metadata, the most recent comments and a bounded excerpt of up to
  three text-like attachments (2 000 characters each, 200 KB maximum). Binary formats stay
  metadata-only: extracting them would need a parser per format.
- A successful answer is written as a normal agent-authored comment in the same thread, and the job
  records `response_comment_id`. `uq_comment_mentions_once` (one job per comment and agent) plus the
  guarded answer insert make retry idempotent: a retry can only run a job that failed and never
  produced an answer, and a completed job refuses a retry with `409`.
- Each step publishes `agent_started`, `agent_completed` or `agent_failed` on the ticket's event
  stream; the Ticket view refreshes comments and jobs from those hints. Payloads carry ids and
  counters only, so no comment text is duplicated in the event log.
- The mention autocomplete reads `GET /agents/directory`, which returns enabled agents with id,
  name and role only — connection details stay in the Settings view that needs them.

## Search

`cards_fts` (FTS5, external content over `cards`) is created when the runtime supports it; the
migration layer degrades gracefully and search falls back to `LIKE`. The search response reports
which engine answered so agents can reason about result quality. A board whose index could not be
set up writes one `fts_unavailable` line to the log; when the setup only timed out waiting for the
database's write lock, the board's next search tries again, and any other failure keeps `LIKE` for
that board until the backend restarts.

The search field in the header asks `GET /find`, which one service answers for the web and for
`search_tickets` alike. It reads the text as an id first (a Ticket, Loop or POC decision key, or an
id or the start of one), else as words, and then reads each active project board in turn, the most
recently updated first and at most 25, with a handful of exact statements per board: the thing the
id names, the discussions that point at that Ticket, are on it or mention the text, and the other
Tickets whose title, description or a comment holds it. Those two groups are matched with `LIKE`,
not the FTS5 index, so a key with its hyphens matches as written; each keeps its 8 newest rows over
all boards. No readiness is computed and no index is kept for it. The boards whose name or
description holds the text come from the registry alone, as the board list's `q` finds them,
archived ones included and at most 8, so no board database is opened for them. The global threads
live outside the project boards, so the search does not read them.

## WebMCP and the worker surface

`getModelContext()` feature-detects `document.modelContext` / `navigator.modelContext`. Each UI
context registers only its tools through `createRegistry`, which uses an `AbortController` and
`unregisterTool` (when available) for cleanup. Tools are filtered by the authenticated actor's
scopes before registration, and every tool calls the typed REST client — never the database.

An agent outside the browser cannot see WebMCP at all, so the same capability idea has a second
transport: `POST /mcp` speaks MCP revisions 2026-07-28 and 2025-06-18 on the same address, with a
bearer token, and `GET /llms.txt` is the public plain-text entry that says how to connect and
links the documents under `/llms/` that explain the Loop lifecycle, the rules and the tools. Each POST is one JSON-RPC 2.0 request and gets one JSON answer, with
no session and no stream in either revision. In 2026-07-28 a request carries its version and its
client's capabilities in `_meta`, with the version and the method mirrored into headers; in
2025-06-18 a client opens with `initialize` and names the negotiated version in a header after
that. The server tells them apart by how each request opens, so a client of either keeps its
connection. The rules of each revision are pure functions, 2026-07-28 in
`backend/app/api/mcp_protocol.py` and 2025-06-18 in `backend/app/api/mcp_legacy.py`, and the route
in `backend/app/api/mcp.py` only resolves the key, reads the body, chooses the revision, applies
its rules and runs the tool through `run_tool`. Both surfaces come from `services/agent_tools.py`, which is the one
description of what a worker token may call: the key's identity (`whoami`); reading boards, Loops,
documents, Tickets and their attached files; working a Ticket (summaries, a wait, assigning, moving,
commenting, completing) and adding a follow-up outside the plan; planning a Loop (creating it,
writing Info, handing in or asking for the analysis, the RoadMap and their briefs); the Loop's
notes; and discussions on a Ticket, on the board, in the global threads and in private threads,
with the `notices` every answer carries while one waits for the key. No tool
takes a planning decision. The local role agents are not part of that surface: a run invokes them, they never
authenticate, and they never change a Ticket. [Agent_usage.md](Agent_usage.md) lists what each
tool may do.

## Operational notes

- Connecting an agent writes two JSON log events per attempt: `agent_probe_started`, then
  `agent_probe_finished` (info) or `agent_probe_failed` (warning) with the endpoint, model, status,
  latency, how many models the endpoint reported and the provider's reason. The key and the request
  body never appear.

- Structured JSON logs: one formatter (`backend/app/core/logging.py`) writes every line as `ts`,
  `level`, `event`, `logger`, the `request_id` of the request being served, then the event's own
  fields (the `http_request` line: method, path, status, duration, actor, replay flag). A call names
  its event and passes its fields as `extra`; a guard test refuses a line built by hand.
- `GET /api/v1/boards/{id}/validate` (`boards:admin`) runs `PRAGMA integrity_check` and
  `foreign_key_check` and reports the board's `alembic_version` revision. Like the backup list and
  `/meta`'s `migrations`, it describes the inside of the installation, so only board
  administration reads it.
- `POST /api/v1/boards/{id}/migrate` retries a failed board migration (admin only) and returns
  the structured migration report.
- Backups use SQLite's online-backup API; restore snapshots the backup into the live database file,
  puts the file sidecar back under the same board lock and re-validates. A snapshot without a
  sidecar restores the database and keeps the current files, and says so in the response.
- `BackupScheduler` snapshots every active board whose newest snapshot is older than
  `TRALALA_BACKUP_INTERVAL_HOURS` (default 24, `0` disables it) and keeps the newest
  `TRALALA_BACKUP_KEEP` (default 10) per board. It runs inside the backend process and logs
  `backup_created` / `backup_failed`; files outside the snapshot pattern are never deleted.
- Docker Compose mounts a single data volume; the web container (Caddy) serves the built SPA and the
  licence files under `/licenses/`, and proxies `/api`, `/docs`, `/openapi.json`, `/mcp`,
  `/llms.txt` and `/llms/*` to the backend, as well as `/.well-known/*`, `/robots.txt`, `/authorize`, `/token` and
  `/register` (so a probe for OAuth metadata or for `robots.txt` gets a `404`, not the shell),
  adding one security header policy for the whole origin. TLS is
  configuration there rather than a second service: `TRALALA_SITE_ADDRESS` selects plain HTTP or
  automatic HTTPS, and certificates live in their own volume so a redeploy does not re-issue them.
  Both images are built from the repository root and carry `NOTICE` and the two licences in
  `/licenses/`.
- Run exactly one backend process per data directory. SQLite writes, the in-memory rate limiter and
  the per-board locks assume a single writer; horizontal scaling needs a shared coordination store.
  Startup takes an operating-system file lock on `data/.process.lock`, so an overlapping restart or
  a second container fails with an actionable message instead of racing a schema rebuild. The kernel
  releases the lock when the process exits, so no stale lock is left behind.
- Host differences live in one place: `core/platform.py` plus `TRALALA_PLATFORM_PROFILE`
  (`auto` | `windows` | `posix` | `network`). The profile decides *retry policy* — which file errors
  can clear on their own — while the mechanism that talks to the host (the lock primitive, `chmod`)
  always follows the real operating system. Windows refuses to delete a file another process holds
  open, so a board deletion or an attachment replace is retried briefly there; POSIX removes the name
  and leaves an open file alive, so it is not. Nothing outside `core/platform.py` inspects the
  operating system for file behaviour.
- A board database must stay on local disk, or on a share that implements POSIX byte-range locking.
  SQLite's WAL mode keeps a `-shm` file that assumes shared memory between processes, so a board
  directory on NFS/SMB can answer `disk I/O error` even with `TRALALA_PLATFORM_PROFILE=network`.
  That profile fixes transient removals, not WAL: a network share is for exports and backups, not for
  a live board.
- Uploads are written to a staging name and moved into place before the row that names them is
  inserted, so a crash can leave an unreferenced file but never a row whose bytes are missing.
- End-to-end tests (`frontend/e2e`) run through `scripts/run-playwright.mjs`, which runs the
  Playwright in the lockfile (a development dependency) and boots an isolated stack (backend
  `:8077`, Vite `:5273`). The commands are in
  [practical_commands.md](practical_commands.md). One journey runs axe-core on the dashboard, a Loop
  page and Settings and fails on a serious or critical accessibility violation.
- Frontend unit and component tests (`frontend/src/tests`) never replace the API client: MSW answers
  its requests with the same envelope the backend writes, so the request body, the CSRF header and
  the handling of a 401 are part of every test that sends a request.
