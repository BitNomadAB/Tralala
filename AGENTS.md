# AGENTS.md

Project-wide rules for every coding agent (human or AI) working in this repository.

## What this project is

An AI-native, self-hosted planning and delivery application: a React frontend for humans, a
FastAPI service layer for everyone, and one SQLite database per board. Work is organised as
App -> Boards -> Loops -> a Loop-owned Kanban of Tickets, with revisioned planning documents and
human approvals. There is no cloud dependency, no external AI provider and no Redis/Postgres/
message broker.

## Non-negotiable architecture rules

1. **One service layer.** Every interface (React UI, REST, WebMCP) calls the same functions in
   `backend/app/services/`. Business rules never live in routers, React components or WebMCP tools.
   A service reaches a database only through the repository Protocols and the units of work in
   `backend/app/repositories/` (`repositories/board.py` for a board, `repositories/registry.py` for
   the registry; implemented over SQL in `repositories/sql/`), never through
   `BoardDatabaseManager`, `Registry`, a connection or SQL text of its own. `services/lists.py` and
   `services/auth.py` are the references. `tests/unit/test_service_layer.py` holds the line: a
   service module that imports SQLAlchemy or `app.storage`, or calls `text`/`exec_driver_sql`,
   fails, and only the composition root (`services/__init__.py`) builds storage objects; it holds
   no SQL text either and reads through the units of work. The same test holds `app/api`,
   `app/core`, `app/main.py` and the command-line modules to the line (no SQLAlchemy, `app.storage`
   or `app.repositories`), with a short list of named exceptions.
2. **Board isolation.** A board's data lives only in `data/boards/{uuid}/board.sqlite`. A board id
   is always a UUID resolved through `BoardDatabaseManager`; never build a path from user text.
2b. **A Loop owns its Kanban.** Boards contain Loops; loops contain lists, Tickets, documents,
   Phases and QA. There is no board-level Kanban and no ownerless column. Every list/Ticket path
   carries an explicit `loop_id` and the server rejects a mismatch (`409 loop_mismatch`). Phases
   are planning groups, never columns, and a column named `Done` never completes work.
3. **Registry is authoritative.** Board metadata, board templates, actors and credentials live in
   `data/registry.sqlite`. Board access is authorized through the registry before any board
   database is opened. Templates are registry data because they are chosen before a board (and its
   database) exists; instantiating one writes lists and labels into the new board database only.
4. **No direct SQLite access from the API/client.** Agents and the frontend only use `/api/v1`.
5. **Actor identity comes from authentication**, never from a request body. Audit entries record
   the authenticated actor id and type.
6. **Card mutations are version-checked.** `PATCH` and move require the expected `version`
   and return `409 version_conflict` on mismatch.
7. **Timestamps are ISO 8601.** Validate them at the schema boundary (`core/dates.py`); never
   accept free text for `due_at` or due-date filters.
8. **One backend process per data directory.** Per-board locks, the rate limiter and the session
   secret file are process-local. `storage/process_lock.py` takes an OS file lock at startup, so a
   second process on the same directory refuses to start. Do not scale out without a shared
   coordination store.
9. **Schema changes only through Alembic revisions.** Add a revision under
   `backend/migrations/registry` or `backend/migrations/board`; never edit a released revision and
   never write DDL anywhere else. `backend/tools/dbgen/revisions.json` records a hash of every
   revision file and dbgen stops on one that differs from it; a new revision, or one changed
   before its branch is merged, is recorded with `python -m tools.dbgen --record-revisions`. Use `batch_alter_table` for SQLite table reconstruction; the
   runner applies revisions with foreign keys off and runs `foreign_key_check` before the COMMIT
   (SQLite's table-rebuild procedure), so any table may be rebuilt, and a column's `COLLATE`, which
   reflection drops, goes back through `reflect_args`. The Migration Manager
   (`storage/migration_manager.py`) applies revisions; it takes a verified pre-migration backup,
   validates integrity before the COMMIT and marks a failed board `migration_failed`. The
   migrations are the only description of the schema: `python -m tools.dbgen` validates both
   chains, generates the typed rows in `app/db/generated` from them and compiles every SQL
   statement in `app/` against the result, so nothing hand-written mirrors a table. Every column
   named `*_id` or `*_by` has a foreign key, an index that starts with it and an explicit
   `ON DELETE` (RESTRICT by default, CASCADE or SET NULL with a comment saying why), or an entry
   with its reason in `tools/dbgen/rules.py`; dbgen stops the build otherwise. Every table a new
   revision creates is `STRICT` (`op.create_table(..., sqlite_strict=True)`, with the column types
   `docs/database.md` names); dbgen stops the build on one that is not.
10. **No new infrastructure** without a documented decision in `docs/decisions/` (a local, untracked
    working document) that proves a requirement.
11a. **Planning decisions are human decisions.** Approving analysis or a RoadMap, resetting a scope,
    editing Info, confirming a human-only Ticket, clearing a Ticket's wait, accepting implementation
    or QA, answering a POC decision, writing a Loop's stop list, writing a Loop's work instruction,
    approving or rejecting a board's reference material, returning a Ticket's work, and finalizing
    a Loop reject agent tokens (`403 human_action_required`) regardless of scope, and are never
    registered as WebMCP tools. Approvals bind to exact document revision ids; a changed input
    invalidates them. A reset supersedes the approval and replaces the scope's documents with an
    empty draft, so nothing downstream executes against text nobody stands behind;
    a RoadMap reset also withdraws the plan in force and takes its Tickets off the Kanban.
    A token may set a wait on a Ticket that waits for nothing; the person who answers it clears it.
    A token records a POC decision or something missing from a person and reads the answers; the
    answer (OK, or feedback that becomes a Ticket) is a signed-in person's, and so are the stop list
    and the work instruction.
    Info has one speculative-stage exception: while the Loop is `draft` or `analysis_review`
    (`WORKER_INFO_STAGES` in `services/loop_documents.py`) a token may write it (`write_info`),
    because that is the intent it agreed with its person; from planning on, editing Info is a
    person's and `save_info` refuses a token.
    Deciding in the editor is the one opt-in exception, off by default: with the installation's
    setting `editor_decisions` (`TRALALA_EDITOR_DECISIONS`) on and the right `loops:decide`, which
    only the signed-in owner gives a key of their own, `ask_person` may bring approving the
    analysis or a RoadMap, clearing a wait, confirming a human-only Ticket and accepting the
    implementation of a Loop with a plan to the person as an MCP form in their editor. The answer
    runs as the key's owner (`AuthService.editor_decision_actor`, every switch checked again on the
    answering call) through `ActorContext.require_person_or_editor_decision`, which only those four
    service methods call, and its history names the key (`taken_through`). `require_human` keeps
    refusing every context that came through a key, so a reset, QA, closing or cancelling a Loop,
    calling open Tickets done with the acceptance (`completed_tickets`), replacing a wait, editing
    Info and issuing keys never take it. Tralala cannot tell that a
    person gave the answer; `public_docs/Security_defaults.md` states that risk.
    On a Fasttrack board (`workflow_mode = "fasttrack"`), a second opt-in exception opens
    chat-driven daily decisions through `fasttrack_decide` when all three server-side gates hold:
    `Settings.editor_decisions` (`TRALALA_EDITOR_DECISIONS`) is on, the target board is
    `fasttrack`, and the calling key holds `loops:decide` from an active owner
    (`AuthService.fasttrack_decision_actor`). Only the seven daily actions
    (`LoopDocumentService.review`, `TicketWorkService.clear_wait`,
    `LoopService.confirm_human_ticket`, `LoopService.confirm_all_ready_human_tickets`,
    `PocDecisionService.answer` with `ok`, `PocDecisionService.answer_all_open`, and
    `LoopQaService.accept_implementation` for `fasttrack_verified` or `without_plan` close) accept
    a `fasttrack_key` context, and every decision logs `taken_through` with `via: "fasttrack_key"`.
    Each names what the person was shown, never what is current when the call runs: the revisions
    an approval covers, the version of the Ticket or the Loop, the ids a bulk action or a close
    covers, and the stop-list line a cleared wait names; the service refuses the call when that no
    longer holds (`services/agent_tools_fasttrack.py`). A close through a Fasttrack key finalizes
    the Loop, may leave unfinished the Tickets it names, which must be every open one, those
    outside the plan included, and is final; calling open Tickets done with the acceptance
    (`completed_tickets`) stays a signed-in person's.
    Strict boards and every `require_human` operation (resets, cancels, stop lists, work
    instructions, board mode changes, formal QA, key management) always refuse it.
11b. **Completed Loops are read-only.** Finalization writes an immutable, hashed snapshot to
    `loop_history` (its files to `loop_history_artifacts`) in the same transaction and blocks
    every mutation path afterwards, with one exception: comments on its Tickets (written, edited,
    deleted) while the board is not archived, so a later Loop can point back at the work it
    replaced. The same holds for a cancelled or
    archived Loop. A later comment never changes the snapshot or its hash; the live Ticket marks it
    as written after the Loop was completed (`after_loop_completed`).
11. **Role templates and agents are separate resources.** `role_templates` holds the shared,
    editable role prompt; `agents` holds identity, connection and credentials plus a *reference* to
    a template (or an override). Never join live templates into historical output: any discussion or
    run persists `AgentService.role_snapshot(...)` so later template edits cannot rewrite what an
    agent was told. Factory templates are data, not code: edit
    `backend/app/seeds/role_seeds.json`, validate via `services/role_defaults.py`, and keep the
    `scope` rule — `board` profiles may be selected for a board, `organisation` profiles
    (Coordinator, Architect) may not.
12. **Provider credentials are sealed, never echoed.** API keys are encrypted with
    `core/secrets.py`; responses and logs expose only `has_api_key` and a short hint. Endpoints are
    validated by `services/connections.validate_endpoint` (no metadata/link-local targets, no
    embedded credentials, no redirects; a host name is judged by every address it resolves to), and
    every call to an agent endpoint goes through `connections.endpoint_client`, which checks the
    same rule when it connects and connects only to the checked address. Never open another HTTP
    client to an agent endpoint.
13. **The worker surface is one catalogue.** `services/agent_tools.py` is the only description of
    what an external worker token may call; `/mcp`, `/llms.txt` and the documents it links are
    generated from it and every handler calls a service. Adding a capability is a catalogue entry
    plus a handler — never a new transport with its own rules — and a tool may be narrower than a
    scope, never wider. Its areas
    are the key's identity (`whoami`), reading (boards, Loop overviews and summaries, documents,
    Tickets by filter, attachments, search), work on a Ticket (summaries, a wait, assigning,
    moving, commenting, completing), work outside the plan (`create_ticket`, an unplanned Ticket),
    planning (a Loop, its Info, the instructions a board agent writes to, a worker's own analysis
    and RoadMap as candidates, the briefs for people), what stands in the way of work (recording a
    POC decision, reporting what is missing from a person, listing both with their answers), the
    Loop's notes, proposing the board's reference material (`propose_reference_material`: always a
    proposal, which only a signed-in person approves or rejects), discussions on a
    Ticket or on the board (asking the local agents, opening, listing, replying, closing and
    reopening), asking the key's person for a decision (`ask_person`: in the link mode it
    points at the decision and reports what the person decided in Tralala; in rule 11a's form mode
    it takes the person's own answer as their decision and nothing else), and carrying out
    permitted daily decisions on a Fasttrack board (`fasttrack_decide`, gated by rule 11a's
    three-way switch, each call naming what the person was shown), with
    the `notices` every answer carries while a discussion waits for the key
    (`services/discussion_notices.py`); the handlers live in `services/agent_tools_*.py`.
    `tests/unit/test_worker_catalogue.py`, with the guard files beside it
    (`tests/unit/test_worker_catalogue_*.py`) and the reader they share
    (`tests/unit/worker_surface/`), holds every entry to this: a handler it can read, a
    section in `/llms/tools.md` and an entry in the MCP tool list, declared scopes that the opening
    `actor.require` checks of the handler (or of what it hands the actor to) cover and do not
    exceed, no rule-11a decision outside the two named exceptions (`EDITOR_DECISIONS`: only
    `ask_person`, only the four methods of rule 11a's form mode, each opening with
    `require_person_or_editor_decision`; and `FASTTRACK_DECISIONS`: only `fasttrack_decide`, only
    the seven daily Fasttrack methods, each opening with `require_person_or_editor_decision` or
    `require_person_or_fasttrack_decision` and enforcing the Fasttrack board gate, a check that
    looks at the board; the guard follows the service methods all the way down, and finalizing a
    Loop, which a close reaches, is named in `REACHED_BY_DESIGN` and holds only while it opens with
    its Fasttrack branch), and a unit test that names the tool. The local role agents stay
    readers: a run invokes them, they never authenticate, and they never change a Ticket.

## Repository layout

```text
backend/app/{api,core,db,models,repositories,schemas,services,storage,security,seeds}
backend/app/db/generated   typed rows written by tools/dbgen from the migrations (git-ignored)
backend/app/repositories/sql   the SQL implementations of the repository Protocols
backend/migrations/{registry,board}
backend/tools/dbgen   the first build step: migrations, generated rows, static SQL check
backend/tools/deps    the dependency checks: licence inventory and vulnerability audit
backend/tests/{unit,infrastructure}   unit tests and guards (the default); the minimal SQLite suite
frontend/src/{app,components,features,lib,webmcp,themes,tests}
frontend/e2e/    the Playwright journeys
public_docs/     everything a user or operator follows: installation, onboarding, commands,
                 architecture, troubleshooting, security, agent usage, the API and the Loop workflow
docs/            maintainer notes that stay in the repository: the database and schema reference
scripts/         run-playwright.mjs (isolated Playwright runner) and tralala-ops.sh (portable install, upgrade, backup and rollback template)

# Untracked working documents, ignored by git and never linked from a public document:
#   docs/decisions/   why the code looks the way it does
#   analysis/         the review reports
#   .ralph/           progress.txt (the running log up to 2026-12-02) and the Loop implementation specification
```

`repositories/` holds the repository Protocols, shaped by what the services need, and `db/` the
generated rows and their checked value converters. `models/` and `security/` are reserved for code
that is promoted out of `storage/` and `core/` when it grows; do not duplicate logic into them.

`tests/unit/test_instruction_files.py` holds this file to the tree: the layout block above, the commands
below and every file path it names must exist, every relative link in a shipped document must
resolve, and no shipped document or source may describe the licence as anything but
source-available. Move a directory and its line here in the same change.

## Commands

Backend (run from `backend/`):

```powershell
..\.venv\Scripts\python.exe -m tools.dbgen                            # first: migrations, rows, SQL
..\.venv\Scripts\python.exe -m ruff check app tests migrations tools  # lint, what CI runs
..\.venv\Scripts\python.exe -m pyright                                # types: pyrightconfig.json
..\.venv\Scripts\python.exe -m pytest                                 # unit tests (primary gate)
..\.venv\Scripts\python.exe -m pytest tests/infrastructure            # the minimal SQLite suite
..\.venv\Scripts\python.exe -m tools.deps licences                    # every dependency's licence
..\.venv\Scripts\python.exe -m tools.deps audit                       # pip-audit + pnpm audit
..\.venv\Scripts\python.exe -m uvicorn app.main:create_app --factory --reload
```

Frontend (run from `frontend/`):

```powershell
pnpm test           # vitest unit/component tests
pnpm typecheck      # tsc --noEmit, then the journeys (tsc --noEmit -p e2e)
pnpm lint           # Prettier --check, then ESLint (eslint.config.js), every rule an error
pnpm format         # Prettier rewrites what pnpm lint would reject for formatting
pnpm build          # production build (includes typecheck and ESLint)
pnpm dev            # dev server on :5173, proxies /api to :8000
pnpm test:e2e       # Playwright journeys against an isolated stack (:8077 + :5273)
pnpm lint:md        # markdownlint on README.md, AGENTS.md, docs/ and public_docs/
```

Use pnpm for frontend work. Playwright is a development dependency, so `pnpm test:e2e` runs the
version in the lockfile, and it starts each run from an empty `frontend/e2e/.data` so one run cannot
affect the next (`E2E_KEEP_DATA=1` keeps the directory); see `scripts/run-playwright.mjs`.

## Conventions

- Python: **3.13 is the version of record** — the container image, CI's primary job and your
  virtual environment all run it, so a local run means what CI means. CI also runs 3.14, and
  `requires-python` allows it; anything newer is untested and needs a CI leg before it is claimed.
  Typed, ruff-clean (line length 100), no blocking work in async paths. The Ruff rule set and its
  few ignores live in `backend/pyproject.toml`, each ignore with its reason; an inline `# noqa`
  names its rule and says why. No `print` in `app/`: use a logger under `tralala`, with the event
  name as the message and the fields as `extra` (`logger.info("backup_created", extra={...})`).
  `backend/app/core/logging.py` writes the JSON line, request id included;
  `backend/tests/unit/test_logging.py` refuses a line built by hand. Every line also becomes a row
  of the installation's own log in the registry, which only a signed-in administrator reads:
  `backend/app/services/log_rows.py` decides the columns and withholds IP addresses, headers,
  bodies and user names, and `backend/app/services/log_store.py` writes the rows in the background.
  An error line carries `error_fields(exc)` from `backend/app/core/trace.py` (the type and the
  frames), never the exception's message. Nothing in the log is sent out of the installation.
- Routes and FastAPI dependencies are plain `def`, which FastAPI runs in a worker thread, so a
  slow request never holds up another. `async def` is only for a route that awaits (today the
  three that read a raw request body), and such a route calls `get_context` and every service
  through `run_in_threadpool`; `backend/tests/unit/test_async_routes.py` enforces both. The pool
  size is `THREADPOOL_TOKENS` in `backend/app/main.py`, and event streams wait on a limiter of
  their own. Requests run in parallel, so in-memory state shared between them takes a lock.
- SQL text is literal and values are bind parameters (a list is an expanding parameter,
  `IN :ids`). The only things formatted into a statement are identifiers and fragments taken from
  a module-level tuple of string literals through `app/core/sql.py`; such a line carries
  `# noqa: S608 - from <TUPLE>`.
- A transaction that writes opens with `write_transaction(engine)` from
  `backend/app/storage/sqlite.py` and starts with `BEGIN IMMEDIATE`, so a second writer waits at its
  `BEGIN` instead of failing halfway; `Registry.connect`, `BoardDatabaseManager.session` and the
  migration runner use it. A reader uses `engine.connect()` and starts a deferred `BEGIN`.
  SQLAlchemy sends every `BEGIN` (`backend/app/core/transactions.py`), so DDL is transactional, and
  `backend/tests/unit/test_transactions.py` refuses an `engine.begin()` anywhere else in `app/`.
- Text files are UTF-8 without a byte-order mark and use LF line endings (`.gitattributes`,
  `.editorconfig`). Backend code writes text with `newline=""` or writes bytes, so a file written on
  Windows is byte-identical to one written on Linux; `tests/unit/test_text_files.py` enforces both.
- Database rows are the generated `<Table>Row` dataclasses (`app/db/generated`, never edited by
  hand; rerun `python -m tools.dbgen` after a migration). A repository selects exactly a row's
  columns (`sql.column_list(<TABLE>_COLUMNS)`) and maps each result through the row's checked
  `from_mapping`. A join returns the rows side by side in a small frozen value: each table is
  selected through its alias, every joined one also under a prefix
  (`sql.column_list(ACTORS_COLUMNS, 'a', 'actor__')`), and read back with `values.prefixed`, so two
  tables' `id` never share a result key. A service returns typed values (a row, a `TypedDict` of
  its JSON shape), and a unit test changes a row with `row.__replace__(...)`, which pyright checks,
  not `dataclasses.replace`. A partial update takes a `TypedDict(total=False)` of its columns; the
  literal tuple its SQL formats them from sits beside it in the Protocol module, and
  `tests/unit/test_sql.py` holds the two equal. A write SQLite may refuse for a constraint a request
  can break (a taken unique name) raises `ConstraintViolationError` from the SQL repository, and the
  service answers it, so no service imports a driver error.
- Pyright runs strict on the scope in `backend/pyrightconfig.json`: all of `app/` (`app/api`,
  `app/main.py`, `app/dev_reset.py`, `app/reset_admin.py`, `app/core`, `app/schemas`, the generated
  rows, the repositories, `app/storage` and every service), the unit tests and the build tools. In
  that scope there is no `Any`, no `cast` and no `# type: ignore`, and a new module of `app/` joins
  it with its first line. Untrusted JSON (a provider's answer, a tool's arguments) is typed as
  `JsonValue` and narrowed with `isinstance`. A route is annotated with the envelope it builds,
  `dict[str, object]`, while its `response_model` stays what the OpenAPI document describes.
  `tests/unit/test_strict_scope.py` enforces all of it, so the scope can only grow.
- TypeScript: strict, plus `noUncheckedIndexedAccess`, `exactOptionalPropertyTypes`,
  `noImplicitOverride` and `verbatimModuleSyntax` (`frontend/tsconfig.json`). An index or regex
  result is narrowed, never asserted with `!`; an optional property that may be passed `undefined`
  says so (`?: T | undefined`); type-only imports say `import type`. No `any` unless justified,
  semantic CSS variables from `src/index.css`.
- ESLint (`frontend/eslint.config.js`): typed typescript-eslint, React hooks, jsx-a11y and import
  rules, every one an error. A rule is switched off or configured only in that file, with its reason
  on the line above; there is no inline `eslint-disable`.
- A frontend file holds at most 300 lines of code (ESLint `max-lines`; blank lines and comments do
  not count), tests and the API client included. Split a component by what it shows: each section
  becomes a component with explicit props, and state stays with the component that owned it, carried
  by a hook in a `.ts` file when that keeps the owner small. The REST client and the response types
  are one module per domain, re-exported by `src/lib/api/index.ts` and `src/lib/types/index.ts`, so
  callers keep importing `@/lib/api` and `@/lib/types`.
- Formatting is Prettier's, not a reviewer's: `frontend/.prettierrc.json` (100 columns, double
  quotes, trailing commas everywhere; the rest is Prettier's defaults, which match `.editorconfig`)
  covers the frontend's TypeScript, JavaScript, JSON, CSS and HTML. Run `pnpm format` before a
  commit; `pnpm lint` fails on any file it would change. `eslint-config-prettier` comes last in the
  ESLint config so no lint rule argues about layout. Markdown is markdownlint's alone, so Prettier
  does not touch it. Commits that only reformat are listed in `.git-blame-ignore-revs`; run
  `git config blame.ignoreRevsFile .git-blame-ignore-revs` once so `git blame` skips them.
- API: JSON envelope `{success, data, request_id, meta}`; errors `{success:false, error, request_id}`.
  Unknown request fields are rejected (`extra="forbid"`). Timestamps are ISO 8601 UTC.
- Frontend state: TanStack Query for server state; no global store for board data.
- Signing out has one path, `signOutLocally()` from `useAuth()`
  (`src/features/auth/AuthProvider.tsx`): logout, a password change and every 401
  (`tralala:unauthorized`) end there. It sets `me` to null while AuthProvider observes it, so
  `RequireAuth` redirects to the login page, then removes every other query; once `me` is null it does
  nothing more, so a burst of 401s signs out once. Logout and a password change pass
  `forgetAddress`, so the next sign-in opens the dashboard; a 401 keeps the address the person was
  on, and the sign-in returns there. ESLint's `no-restricted-syntax` forbids clearing the
  query cache anywhere in `src/`: `clear()` drops `me` from under its observer and leaves a dead
  session on screen.
- Every level of the route tree in `src/app/App.tsx` renders inside `RouteErrorBoundary`
  (`src/app/RouteErrorBoundary.tsx`): a page that throws shows a fallback inside the layout, with the
  request id of an `ApiError`, "Try again" and "Reload page". Add a route inside the existing levels,
  never beside them. A query that wants its error on that fallback sets `throwOnError`; "Try again"
  resets it so it fetches again. Only the root's `onCaughtError` (`src/app/errorReporting.ts`)
  writes to the console, once per caught error; ESLint's `no-console` holds the rest of `src/`.
- A page is declared in `src/app/App.tsx` with `lazyPage` (`src/app/chunkLoading.ts`), so it is
  its own chunk; layouts stay eager, so a URL renders one lazy page. A page chunk that cannot be
  loaded (a tab left open across an upgrade) reloads the tab once; a sessionStorage flag set before
  the reload and cleared by the next page that loads makes a reload loop impossible.
- Frontend tests answer the API through MSW (`src/tests/msw/`), never by replacing the client:
  `src/tests/setup.ts` starts one server per test file, a request no handler answers fails, and the
  handlers return the real envelope, so the JSON body, the CSRF header, the envelope check and the
  401 → `tralala:unauthorized` path run in every test that sends a request. ESLint's
  `no-restricted-syntax` forbids `vi.mock` of the API client, `vi.spyOn(api, …)` and stubbing
  `fetch`. The journey `frontend/e2e/accessibility.spec.ts` runs axe-core on the dashboard, a Loop
  page and Settings: a serious or critical violation fails it, moderate and minor ones are
  annotations on the test.
- Card content is untrusted: Markdown is rendered by `src/lib/markdown.tsx`, which never injects HTML.
- Text for people is plain. A Ticket's face (summary, why, if skipped, for and against, steps), the
  analysis brief and a discussion answer's sign (the recommendation, one sentence of at most 20
  words, and for, against, conditions and open questions, at most three items of 140 characters
  each) are what a person reads by default, so the server holds every writer to their limits and
  refuses a file path or file name, a code symbol, a code span or fence, a UUID or another id in
  them (`422 face_invalid`, `422 brief_invalid`, `422 brief_rejected`; a discussion answer is
  repaired once and otherwise kept as prose with the position `unclear`), counted and matched,
  never judged by a model. The face's rules live in `services/ticket_face.py`, the brief's sign in
  `services/loop_documents_human_limits.py`, the discussion answer's sign in
  `services/discussion_answers.py`, and the plain-text rules all three share in
  `services/plain_text.py`; change a limit there, with its unit tests, and nowhere else. A
  thread's title is held to its short form in `services/discussion_titles.py`: at most 80
  characters, one line, no code fence, code span, file path, file name or UUID
  (`422 title_invalid`), and on a Ticket the length alone. Files, routes and symbols belong in the
  text for the AI (acceptance criteria, evidence, findings, a discussion answer's reasoning), which
  the UI shows as it is behind Raw text.
- What stands in the way of work is one of three kinds, and only the last stops it. A choice that
  can be changed afterwards is a POC decision: whoever works takes the one good practice points to,
  records it and goes on. Something only a person can provide (a key, an account, access, a file, a
  fact) is reported as missing while the work goes around it. Neither ever blocks anything; a
  signed-in person answers each one afterwards with OK or with feedback that becomes a Ticket. A
  real stop is only what the Loop's stop list names (a person writes it; a default list until
  then), and it is a wait on a Ticket that names that line. A Ticket held up only by a person's
  confirmation of earlier work is ready, may be completed, and is then done, awaiting
  confirmation. A record's text for people keeps the plain-text rules above (`422
  poc_decision_invalid` names each field and rule). The rules (limits, review order, due, counts)
  live in `services/poc_decision_rules.py`, the service in `services/poc_decisions.py`, the stop
  list and its match in `services/loop_stops.py`, and the worker tools with the words that steer an
  agent (`OBSTACLE_RULE`) in `services/agent_tools_poc_decisions.py`. The server's instructions and
  the tool descriptions are all an agent reads, so they put the POC decision first and the wait
  last. How far work goes in the repository (a branch, a merge, a push, a deploy) is the Loop's
  work instruction, which a person writes and `read_loop` gives: the default, one of the person's
  own saved instructions, or a text for that Loop alone, stored in the Loop as a copy. Tralala
  cannot check that an agent keeps it, and the stop list still stops what it names. Its rules, the
  default text and the words that steer an agent (`WORK_INSTRUCTION_RULE`) live in
  `services/loop_work_instruction.py`, a person's saved list in `services/work_instructions.py`.

## Verification contract

The backend build is a pipeline, run in this order locally before a merge and in the CI workflow
when a person starts it, stopping at the first failure: `python -m tools.dbgen` -> `ruff` ->
`pyright` -> `pytest` (unit) -> `pytest tests/infrastructure`.

The CI workflow (`.github/workflows/ci.yml`) is started by hand only, from the Actions page or with
`gh workflow run`; nothing runs on a push or a pull request, so the local run before a merge is the
gate.

- **`python -m tools.dbgen`** proves the schema side without a test: each Alembic chain is linear
  and migrates from empty to head (in memory), the schema rules hold, the typed rows are generated,
  and every SQL statement in `app/` compiles (SQLite `EXPLAIN`) against that schema. It caches by
  hash, so an unchanged schema and unchanged statements cost almost nothing; `--check` only
  compares.
- **`pyright`** proves the types: a schema change that renames or adds a column breaks every row
  consumer (repository, fake, service) before a test runs.
- **Unit tests** (`tests/unit/`, the default `pytest`) give a function a fixed input and assert what
  comes back, and the same input always gives the same result. A service runs its real code
  against the typed in-memory fakes in `tests/unit/fakes/`, which implement the repository
  Protocols over the generated rows. A unit test never builds the application (`create_app`,
  `TestClient`), never opens SQLite or imports `app.storage`, `app.repositories.sql` or
  `tools.dbgen`, never reaches the network and never sleeps or starts a thread; anything expensive
  and shared is a session-scoped fixture built once, and the suite runs in parallel
  (`pytest -n auto`) as well as in order. `tests/unit/test_unit_only.py` enforces this, and the
  suite refuses to start on rows generated from an older schema. When a rule sits inside a request
  path, extract the pure part and test that, as `csrf_satisfied` in `core/security.py` is.
- **The infrastructure suite** (`tests/infrastructure/`) is the only backend test that opens SQLite,
  and it stays minimal: what protects real data on an upgrade and nothing else. Both chains migrate
  to their head on a real file; a revision that fails rolls back whole, and a rebuilt table keeps its
  children and its keys; each unit of work commits and rolls back, and a second writer waits; only a
  sound snapshot is restored. One real database per session, never per test; no test per table, column, constraint or repository, and no business rule against a real
  database.
- The running stack (HTTP, authentication, the databases together) is exercised by the Playwright
  journeys in `frontend/e2e/`.

A story is complete only when:

- schema changes include an Alembic revision and `python -m tools.dbgen` passes on it (there are no
  migration tests; the Migration Manager's verified backup, integrity check and `migration_failed`
  marking guard an upgrade),
- behavioural changes include unit tests of the functions that carry the behaviour,
- the smallest relevant test command passes,
- `ruff check` and `pyright` (backend), `tsc --noEmit` and `pnpm lint` (frontend) pass,
- the production frontend build succeeds for UI changes,
- user-journey changes extend `frontend/e2e/*.spec.ts`,
- no existing test regressed.

Never mark work complete because code was written. Record what you did and anything still open on
the Tralala board in Tralala itself: on the Ticket (a comment, or the completion with its evidence)
and as a note on the Loop (Mike 2026-12-02). An open item stays open until a test proves it closed.
`.ralph/progress.txt` is the running log up to that date and gets no new entries.

A public document must never link into `docs/decisions/`, `analysis/` or `.ralph/`: those folders are
not shipped, so a link from `public_docs/`, `README.md` or `CONTRIBUTING.md` is broken for everyone
else. State the rule instead of pointing at where it was decided.

## Security invariants

- API tokens and passwords are stored hashed only. Tokens are returned once.
- Every token records the account that issued it (`owner_actor_id`). A member may only grant
  `MEMBER_TOKEN_SCOPES`, and disabling an account revokes the access it issued.
- Cookie-authenticated mutations require the CSRF double-submit header.
- Scopes are enforced server-side on every request; WebMCP only registers tools the actor may use.
- Card text is never interpreted as instructions or executed; only `http(s)` links are rendered.
- Path inputs are validated (UUID board ids, backup filename pattern) before filesystem access.
- A known vulnerability in a dependency fails the audit, which runs with the checks before a merge
  and in the hand-started CI workflow: `python -m tools.deps audit` runs pip-audit over
  both requirements files (any advisory fails) and pnpm audit over the lockfile (high and critical
  fail). Fix it by a bump; only an advisory without a usable fix goes into
  `backend/tools/deps/audit_allowlist.toml`, with a reason and an expiry at most 90 days ahead.
  Dependabot (`.github/dependabot.yml`) proposes the weekly updates.

## Licensing invariants

This project is **source-available, not open source**: it ships under the PolyForm Noncommercial
License 1.0.0, with the PolyForm Free Trial License 1.0.0 beside it for a business's evaluation
(less than 32 days; BitNomad AB may extend it in writing to 90), and BitNomad AB sells commercial
licences alongside both, so every line must be owned by the company, save the shadcn/ui
components named below. The licence analysis and the open legal questions are recorded in the
local decision log (`docs/decisions/0009`, untracked).

- Never describe the project as open source — not in code, docs, UI copy, commit messages or release
  notes.
- Never paste code from another project into this repository. If a snippet is genuinely needed, name
  its source and licence in the pull request, and never import GPL, AGPL, SSPL or
  proprietary-licensed code. The one exception is a shadcn/ui component (MIT), added with shadcn's
  tool into `frontend/src/components/ui`: its first line is the origin line of
  `backend/tools/deps/copied_code.toml`, which lists every such file, `NOTICE` holds shadcn's
  notice, and `tests/unit/test_copied_code.py` holds the list to the tree.
- Do not remove or edit `LICENSE`, `LICENSE-FREE-TRIAL`, `NOTICE`, `CLA.md` or `CONTRIBUTING.md`
  without an explicit request; the licences and the `Required Notice:` line must survive in every
  redistribution.
- A contribution that cannot be covered by a signed CLA must not be merged — under this licence a
  merged pull request can make the code unsellable.
- A dependency under a copyleft licence is a decision, not a detail: record it in the decision log.
  The current set is MIT, ISC, BSD, 0BSD, Apache-2.0, PSF, MIT-0, MPL-2.0, BlueOak-1.0.0 (only
  `minimatch`, `@isaacs/nonrecursive-glob-match`, `graceful-fs` and `lru-cache`, used by the lint,
  build and test tooling) and two data licences: CC-BY-4.0 (only `caniuse-lite`, data with an
  attribution notice and no code) and CC0-1.0 (only `language-subtag-registry`, the IANA language
  list the accessibility linter reads). Nothing copyleft.
- `python -m tools.deps licences` holds every installed dependency to that set, Python and npm,
  runtime and development alike, and runs with the checks before a merge and in the hand-started
  CI workflow. `backend/tools/deps/licences.toml` is the set as
  SPDX ids (change it and the sentence above together; a test compares them), plus an override
  with a reason for a package whose metadata names no readable licence.
- Never publish signed contributor agreements in the repository.
