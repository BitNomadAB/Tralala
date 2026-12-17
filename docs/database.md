# Database design

Two database kinds, both SQLite with `PRAGMA foreign_keys=ON`, WAL journaling, a 5 s busy timeout,
`synchronous=NORMAL` and a 64 MiB `journal_size_limit` (see "Maintenance PRAGMAs"). Each database
tracks its own schema in Alembic's `alembic_version` table; the registry and board schemas are
separate migration chains managed by the Migration Manager.

SQLAlchemy sends every `BEGIN` itself, with Python's `sqlite3` transaction handling switched off
(`isolation_level=None`, SQLAlchemy's documented recipe; `app/core/transactions.py`), so DDL is
transactional and a reader's statements share one snapshot. A transaction that writes is opened
with `write_transaction` (`app/storage/sqlite.py`) and starts with `BEGIN IMMEDIATE`: it takes the
write lock before it reads, so a second writer waits at its `BEGIN` for up to the busy timeout and
then sees what the first committed, instead of failing with `database is locked` halfway. A reader
(`engine.connect()`) starts with a deferred `BEGIN`.

## registry.sqlite

| Table | Purpose |
| --- | --- |
| `boards` | Global board metadata: id, name, description, status (`active`, `archived`, `maintenance`, `error`, `migration_failed`), timestamps, `archived_at`, `schema_version`, `schema_revision`, `is_global` (0/1: the installation's board for global threads, which is not a project board; the partial unique index `ux_boards_global` holds at most one at 1) |
| `board_stats` | Last measured Loop, list and Ticket counters per board, with `measured_at`. A cache of numbers that live in the board database, not their source of truth: a row is dropped whenever the board is written to and re-measured after `TRALALA_BOARD_COUNTS_CACHE_SECONDS` |
| `actors` | Human, agent and service identities (`type`, `name`, `created_at`, `disabled_at`). Unique index `ux_actors_enabled_user_name` on `name` where `type = 'user'` and `disabled_at IS NULL`: one enabled person per user name, compared case-sensitively as sign-in compares it. Revision `0027_unique_enabled_user_names` disabled every enabled account that shared a name with another but one (an administrator before a member, then the oldest), with its sessions and the keys it issued revoked; nothing was deleted |
| `board_work` (STRICT) | Which key has worked with which board: `actor_id` → actors (CASCADE), `board_id` → boards (CASCADE), `worked_at` (PK `actor_id`, `board_id`; index `board_id, worked_at`). Written by a tool call that names a board, at most once a minute per pair and never for the global board; a key counts as working with the board for `TRALALA_BOARD_WORK_WINDOW_DAYS` (14) after its last call |
| `log_entries` (STRICT) | The installation's own log, one row per line the backend logs: `id` (INTEGER PRIMARY KEY), `ts`, `level`, `outcome` (CHECK `error`, `refused`, `ok`), `source` (CHECK `server`, `web`; default `server`), `event`, `logger`, `request_id`, `method`, `path`, `status`, `duration_ms`, `actor_id`, `tool`, `error_code`, `error_message`, `error_type`, `trace_json`, `extra_json` (indexes `ts`; `outcome, ts`; `status, ts`; `request_id`). `request_id` and `actor_id` have no foreign key: a request is no row, and a log row outlives the account it names or names a system actor. `source` `web` is an error a page caught (`services/web_errors.py`). `trace_json` is a list of frames, each exactly `file`, `line` and `function`, at most 30, never an error's message; `extra_json` is the line's other fields, bounded. `services/log_rows.py` builds a row from a line and withholds IP addresses, headers, bodies, cookies and user names; `services/log_store.py` writes the rows in batches on its own thread, and a successful health check is not stored. Nothing in it leaves the installation |
| `log_settings` (STRICT) | At most one row (`id` 1, CHECK): `keep_days` (CHECK at least 1), `updated_at`, `updated_by` → actors (SET NULL, index `updated_by`), the number of days a person set for the log; without the row `TRALALA_LOG_KEEP_DAYS` (90) applies. Rows older than the number of days, then the oldest rows over `TRALALA_LOG_MAX_ROWS` (1 000 000), are removed at start and every hour, at most 2 000 rows per transaction; `TRALALA_LOG_MAX_ROWS=0` switches the ceiling off |
| `user_credentials` | Password hashes (scrypt), role (`admin`, `member`) and the per-account appearance (`theme_mode`, `theme_kit`) |
| `sessions` | Server-side sessions: hash of the session id, actor, expiry, last seen and revocation |
| `api_credentials` | Hashed agent tokens with scopes, expiry, last use and revocation; `owner_actor_id` → actors (RESTRICT, index `owner_actor_id, created_at`), the account that issued the key |
| `user_invites` | One-time invitation links: `id`, `actor_id` → actors (CASCADE), `token_hash` (unique), `created_by_actor_id` → actors (RESTRICT), `created_at`, `expires_at`, `used_at` |
| `idempotency_records` | Replay protection for board-level creation |
| `board_templates` | Reusable board templates: id, name (unique, case-insensitive), description, `lists_json`, `labels_json`, timestamps |
| `work_instructions` (STRICT) | A person's saved work instructions (revision `0024_work_instructions`): `id`, `actor_id` → actors (CASCADE: the list is the person's own and goes with the account), `name` (TEXT COLLATE NOCASE), `text`, `created_at`, `updated_at`; UNIQUE `actor_id, name`, which also serves the foreign key, so a name is a person's once, case-insensitive. At most 20 per person, a name of 1 to 60 characters on one line and a text of 1 to 1 000, held by `services/work_instructions.py`. A Loop copies the text into its own `loops.work_instruction_json` and never refers to a row here |
| `role_templates` | Central AI role definitions: name (unique), description, `system_prompt`, `default_system_prompt` (factory copy), `built_in`, `builtin_key` (unique), timestamps, `scope` (`board` by default, `organisation` for the profiles that answer the global threads) |
| `repositories` | The code repositories boards are about: `id`, `name`, `provider` (CHECK `github`, `git_https`), `url` (unique index `ux_repositories_url`, compared exactly; one repository per URL, and an add or edit that another request beat answers `409 repository_duplicate`), `branch`, the sealed read-only token (`token_ciphertext`, `token_hint`), `enabled`, the last check (`last_checked_at`, `last_check_status`, `last_check_detail`), timestamps and, for a mirror, `default_branch`, `last_sha`, `fetched_at`, `mirror_bytes`, `mirror_error` |
| `board_repositories` | Which repositories a board is about: `board_id` → boards (CASCADE), `repository_id` → repositories (CASCADE), `created_at`, `focus_paths` and `exclude_paths` (JSON lists of globs, `[]` by default) (PK `board_id`, `repository_id`; index `repository_id`) |
| `board_agents` | Which agents work on a board: `board_id` → boards (CASCADE), `agent_id` → agents (CASCADE), `created_at` (PK `board_id`, `agent_id`; index `agent_id`). On the global board only agents whose role has the scope `organisation` |
| `agents` | AI agent identities: name (unique), role reference, optional prompt override, connection type/URL/model, encrypted API key + hint, sampling limits, enabled flag, last test result, `supports_json_schema` (0/1, written by every connection test: the model answered a call that asked for a JSON schema as the answer's format, so generations send one) and `supports_tools` (0/1, written by every connection test: the model answered a call offering one dummy tool with a call to it, so a run may give it tools) |

Templates are global because they are chosen before a board (and therefore a board database)
exists. A template stores column names in order plus optional `{name, color}` labels. Creating a
board with `template_id` stores those column names as the board's Loop defaults
(`board_loop_defaults`) and writes the labels into the board database; it never creates ownerless
columns. Creating a Loop copies the defaults into Loop-owned columns, and template edits affect
future Loops only.

Role templates follow the seed (`backend/app/seeds/role_seeds.json`, where `{{discussion}}` expands
to `discussion_preamble`). At every start `RoleTemplateService.seed_defaults` adds a missing
built-in and, for each built-in whose `system_prompt` still equals its `default_system_prompt` (an
installed, unchanged template), writes the new factory text into both and moves `updated_at`, so a
changed seed reaches the installation on its next start with nothing else to do. A built-in a person
edited keeps its own `system_prompt`; only its `default_system_prompt` moves, so "restore defaults"
gives the new text. `scope` always follows the seed. An agent already in a discussion keeps the
role snapshot it joined with (`discussion_participants.system_prompt`); the new text applies from
its next thread.

Indexes: `boards(status)`, `api_credentials(actor_id)`.

Registry revision `0021_global_board` rebuilds `boards` with `is_global` (INTEGER 0/1, NOT NULL,
named CHECK, every existing board 0) and the partial unique index `ux_boards_global`, so the schema
itself refuses a second global board; the application creates the board at start when it is
missing. `0022_board_work` adds `board_work`, `0023_private_log` adds `log_entries` and
`log_settings`, and `0024_work_instructions` adds `work_instructions`.

Registry revision `0028_unique_repository_urls` adds `ux_repositories_url`. Of the repositories an
installation already held under one URL, one stays as it was (an enabled one before a disabled one,
then the oldest); each other one is disabled and its URL gets `#duplicate-<id>` appended, so it
stays in the list with its name, token and links until an administrator deletes it, and a board
that linked only such a duplicate is linked to the one that stays, with the same paths. The
warning `duplicate_repository_urls_set_aside` names the ids; nothing is deleted.

`board_stats` and `board_work` rows cascade from `boards`, so deleting a board removes its counters
and who worked with it.

## boards/{uuid}/board.sqlite

| Table | Columns |
| --- | --- |
| `board_metadata` | id, description, created_at, updated_at, schema_version |
| `lists` | id, name, position, created_at, updated_at, archived_at, loop_id → loops, is_review (0/1: the Loop's review column; at most one marked active column per Loop, held by a partial unique index) |
| `cards` | id, list_id → lists, title, description, position, priority, due_at, completed_at, created_at, updated_at, archived_at, version, assignee_actor_id, assignee_type, assignee_name, assigned_at, assigned_by_actor_id |
| `attachments` | id, card_id → cards, discussion_id, message_id, original_filename, stored_filename (uuid), content_type, size_bytes, sha256, uploaded_by_actor_id, created_at, deleted_at |
| `labels` | id, name (unique), color |
| `card_labels` | card_id → cards, label_id → labels (PK pair) |
| `checklists` | id, card_id → cards, title, position |
| `checklist_items` | id, checklist_id → checklists, text, completed, position |
| `comments` | id, card_id → cards, actor_id, content, created_at, updated_at |
| `comment_mention_jobs` | id, card_id → cards, comment_id → comments, agent_id, agent_name, status (`queued`, `running`, `completed`, `failed`), attempts, error, response_comment_id → comments, role_snapshot_json, tokens_used, requested_by_*, created_at, started_at, finished_at, model (the model that answered a completed job, NULL otherwise) |
| `card_events` | seq (autoincrement), id, card_id → cards, type, payload_json, actor_*, created_at |
| `activity_log` | id, actor_id, actor_type, action, entity_type, entity_id, request_id, timestamp, changes_json |
| `discussion_threads` | id, card_id → cards, title, goal, mode, status, run_state, round_count, tokens_used, elapsed_ms, created_by_*, max_rounds, origin_comment_id, escalation_depth, created_at, updated_at, last_activity_at, closed_at, closed_by_actor_id (status `closed`: who closed it and when), route_json (a global thread's route: boards, repositories and agents as `{id, name}` lists, `{}` for none), route_source (`role`, `opener`, `person`), route_changed_at, visibility (`open`, `private`), parent_discussion_id → discussion_threads (RESTRICT: the question a private thread came out of), closed_by_type (`person`, `key`, `agent`; NULL while open and for a private thread closed by its silence) |
| `discussion_participants` | id, discussion_id → discussion_threads, participant_id, participant_type (`agent`, `key`, `person`), display_name, role_template_*, role_source, system_prompt, system_prompt_sha256, snapshot_at, joined_at |
| `discussion_messages` | id, discussion_id → discussion_threads, parent_message_id, author_*, content, status, model, round_number, content_sha256, answer_json (the structured answer, `{}` for none), created_at, deleted_at, after_closed (0/1: written after the thread was closed), ref_card_id → cards (SET NULL: the Ticket the message points at), human_content (the text for people, NULL for none), edited_at (the latest edit, NULL while never edited) |
| `discussion_reads` (STRICT) | discussion_id → discussion_threads, actor_id, last_read_at (PK discussion_id, actor_id: when the actor last read the thread), last_read_message_id → discussion_messages (SET NULL: the thread's newest message then; a later one is new for the actor, NULL: every message is) |
| `discussion_votes` | id, discussion_id → discussion_threads, participant_id, position, justification, round_number, created_at |
| `discussion_outcomes` | id, discussion_id → discussion_threads, summary, payload_json, created_at |
| `discussion_runs` | id, discussion_id → discussion_threads, status, autonomy, rounds_requested, rounds_completed, token_budget, tokens_used, time_budget_seconds, elapsed_ms, stop_reason, error, started_by_*, created_at, started_at, finished_at |
| `discussion_rounds` | id, discussion_id, run_id → discussion_runs, round_number, status, answers, failures, repeats, tokens_used, elapsed_ms, synthesis_json (the decision support, `{}` for none), created_at, finished_at |
| `discussion_events` | seq (autoincrement), id, discussion_id → discussion_threads, type, payload_json, actor_*, created_at; an edited message's events hold its current text, a deleted one's hold none (`deleted: true`) |
| `poc_decisions` (STRICT) | id, loop_id → loops (CASCADE), card_id → cards (SET NULL: the Ticket it was taken on), sequence (unique per Loop), key (`<LoopKey>-POC-<nnn>`, unique), kind (`decision`, `missing`), title, chosen, reason, alternative, change_path, missing, builds_on, details, status (`open`, `ok`, `feedback`), feedback, feedback_card_id → cards (SET NULL: the Ticket the feedback became), created_by_actor_id, created_by_type, created_by_name, created_at, answered_by_actor_id, answered_by_name, answered_at (NULL exactly while the status is `open`), answered_through_channel (`editor_form`, `fasttrack_key`), answered_through_key_name (both NULL for an answer given in Tralala, set together for one given through a key) |
| `board_reference_revisions` (STRICT) | id, revision_number (unique), content (at most 20 000 characters), content_hash, status (`current`, `proposed`, `rejected`, `superseded`; at most one `current` and one `proposed`, held by partial unique indexes), author_actor_id, author_type, author_name, decided_by_actor_id, decided_by_name, decided_at (NULL for an open proposal, set for a rejection), created_at, base_revision_id → board_reference_revisions (RESTRICT; on a proposal, the current revision it was written over) |
| `discussion_reference` (STRICT) | discussion_id → discussion_threads (PK, CASCADE), reference_revision_id → board_reference_revisions (RESTRICT), captured_at: the revision that was current when the thread was opened |
| `ticket_returns` (STRICT) | id, card_id → cards (CASCADE), loop_id → loops (CASCADE), from_list_id → lists (SET NULL: the column it was sent back from), reason (1 to 2 000 characters), actor_id, actor_name, created_at, resolved_at (NULL while the return is open; at most one open return per Ticket, held by a partial unique index) |
| `idempotency_records` | actor_id, idempotency_key, request_hash, response_json, created_at, expires_at |
| `cards_fts` | FTS5 external-content index over `cards.title`/`cards.description` (when supported) |

Indexes: `lists(position,id)`, `cards(list_id,position,id)`, `cards(updated_at)`,
`cards(archived_at)`, `cards(priority)`, `cards(due_at)`, `checklists(card_id,position)`,
`checklist_items(checklist_id,position)`, `comments(card_id,created_at)`,
`activity_log(timestamp)`, `activity_log(entity_type,entity_id)`,
`discussion_threads(card_id)`, `discussion_threads(status)`,
`discussion_threads(parent_discussion_id)`,
`discussion_participants(discussion_id)`, `discussion_participants(participant_id,discussion_id)`,
`discussion_messages(discussion_id,created_at)`,
`discussion_messages(ref_card_id)`, `discussion_reads(actor_id)`,
`discussion_votes(discussion_id)`, `discussion_runs(discussion_id,created_at)`,
`discussion_runs(status)`, `discussion_rounds(run_id,round_number)` (unique),
`discussion_events(discussion_id,seq)`, `comment_mention_jobs(card_id,created_at)`,
`comment_mention_jobs(comment_id,agent_id)` (unique), `card_events(card_id,seq)`,
`poc_decisions(loop_id,sequence)` (unique), `poc_decisions(key)` (unique),
`poc_decisions(card_id)`, `poc_decisions(feedback_card_id)`,
`board_reference_revisions(revision_number)` (unique), `board_reference_revisions(status)` (two
partial unique indexes, `status = 'current'` and `status = 'proposed'`),
`board_reference_revisions(author_actor_id)`, `board_reference_revisions(decided_by_actor_id)`,
`board_reference_revisions(base_revision_id)`,
`discussion_reference(reference_revision_id)`, `lists(loop_id)` (partial unique,
`is_review = 1 AND archived_at IS NULL`), `ticket_returns(card_id,created_at)`,
`ticket_returns(card_id)` (partial unique, `resolved_at IS NULL`), `ticket_returns(loop_id)`,
`ticket_returns(from_list_id)`, `ticket_returns(actor_id)`.

Revision `0023_poc_decisions` also adds `loops.stops_json` (TEXT, NULL): the Loop's stop list as a
JSON array of strings, NULL for the default list and `[]` for a list a person emptied (nothing
stops); and `cards.waiting_stop` (TEXT, NULL): the stop-list line a Ticket's wait names, NULL for a
wait that names none and for no wait.

Revision `0024_discussion_route` adds to `discussion_threads` a global thread's route:
`route_json` (TEXT, NOT NULL, `{}` for none: three lists, `boards`, `repositories` and `agents`, of
`{"id", "name"}` as the names were checked against the installation's overview; the ids name
registry rows, which no constraint of a board database can reach), `route_source` (`role`,
`opener` or `person`, NULL while there is none) and `route_changed_at`.

Revision `0025_loop_work_instruction` adds `loops.work_instruction_json` (TEXT, NULL): how far an
agent's work on the Loop goes in the repository. NULL is the default instruction; otherwise a JSON
object, `{"mode": "custom", "name", "text"}` for a copy of one of a person's saved instructions
(registry `work_instructions`) or `{"mode": "temporary", "text"}` for a text written for the Loop
alone. A value of neither shape reads as the default (`services/loop_work_instruction.py`). The
text is a copy, so a later edit of the saved row changes nothing the Loop holds.

Revision `0026_discussion_read_message` adds `discussion_reads.last_read_message_id` (TEXT, NULL,
→ `discussion_messages`, SET NULL, index `ix_discussion_reads_last_read_message`): the thread's
newest message when the marker was set, taken in the transaction that writes it. A message is new
for the reader when its rowid is larger, so a reply in the same second as the marker counts; NULL
means the thread held no message then, and every message is new. The revision gives each existing
marker the newest message written by its `last_read_at`.

Revision `0027_private_threads` rebuilds `discussion_threads` with `visibility` (TEXT, NOT NULL,
`open` by default, CHECK `open` or `private`), `parent_discussion_id` (TEXT, NULL, →
`discussion_threads`, RESTRICT, index `ix_discussion_threads_parent`) and `closed_by_type` (TEXT,
NULL, CHECK `person`, `key` or `agent`), and gives a thread closed before it the kind of its opener
(a user is a `person`, anything else a `key`). It rebuilds `discussion_participants` with the CHECK
`ck_discussion_participants_type` (`agent`, `key` or `person`) and then creates
`ix_discussion_participants_participant` on `(participant_id, discussion_id)`, which answers who
reads a private thread and the private threads an actor takes part in (the notices) without a
scan of the table. A key or a person takes part with
an empty role prompt and `role_source` `none`. A private thread counts as closed seven days after
its `last_activity_at`, computed when it is read; the close is written, with NULL closer and kind,
only by the next message (`services/discussion_privacy.py`).

Revision `0031_board_reference_material` adds the board's reference material: the board's own
guidance to its agents, kept in `board_reference_revisions` as revisions whose text never changes;
only the status moves. A signed-in person's text becomes `current` at once and the previous
current revision `superseded`; a key's text becomes `proposed` and supersedes an older open
proposal; a person approves a proposal (it becomes `current`) or rejects it, and the decision
records who and when (`services/board_reference.py`). `discussion_reference` remembers the revision
a thread was opened with, so every round of the thread gives its agents the same text. The actor
ids name registry rows, which no constraint of a board database can reach.

Revision `0032_review_column_and_returns` adds `lists.is_review` (INTEGER 0/1, NOT NULL, default 0,
CHECK `ck_lists_is_review`): the column where a Loop's finished work is reviewed. The revision marks,
in every Loop, the one active column named `Review` (trimmed, any case), and none in a Loop with no
such column or with several; a new Loop marks its column the same way when it is created. Restoring
an archived marked column next to another marked one drops its own mark. `ticket_returns` records
each time a person sent a Ticket's work back from the review column, with the reason, who and when;
completing the Ticket again sets `resolved_at`. `actor_id` names a registry row, which no
constraint of a board database can reach.

Revision `0033_reference_proposal_base` adds `board_reference_revisions.base_revision_id` (TEXT,
NULL, → `board_reference_revisions`, RESTRICT, index `ix_board_reference_revisions_base`): on a
key's proposal, the revision that was current when it was written, NULL when the board had no
material then; a person's revision names none. A person approves a proposal only while that
revision is still current (`409 reference_changed` otherwise), so a later edit is never replaced
unseen. A proposal stored before this revision keeps NULL, and one with NULL is refused only when a
current revision numbered after it exists.

Revision `0034_poc_answer_through_key` adds `poc_decisions.answered_through_channel` (TEXT, NULL,
CHECK `editor_form` or `fasttrack_key`) and `poc_decisions.answered_through_key_name` (TEXT, NULL,
CHECK that the two are set or NULL together): for an answer a person gave through a key, how the
key carried it and the key's name at the time. Both stay NULL for an answer given in Tralala, an
open record and every answer stored before the revision; `answered_by_name` stays the key's owner.

Revision `0035_discussion_message_edits` adds `discussion_messages.edited_at` (TEXT, NULL until the
message is edited): an edit is marked instead of kept. A message edited before the revision takes the
time of its latest `discussion.message_updated` entry in `activity_log`. The revision also cleans the
`message_created` events in `discussion_events`, which the history and the stream's replay give
every reader of the thread: for a deleted message, `content` and `human_content` leave the payload,
which says `deleted: true` and `deleted_at`; for a live message whose payload holds other text than
the message, the payload takes its current `content`, `human_content` and `edited_at`. The message
rows are not changed: a deleted message keeps its row, text included. From then on
`services/discussion_editing.py` does the same in the transaction of each edit and delete.

Revision `0036_document_source_and_qa_run_keys` gives the last two same-database references their
keys: `loop_documents.source_info_revision_id` → `loop_documents` (SET NULL, index
`ix_loop_documents_source_info`) and `loop_qa_cycles.generation_run_id` → `loop_generation_runs`
(SET NULL, index `ix_loop_qa_cycles_run`); both are provenance, as a revision's other sources and
its run are. An analysis handed in while no Info is current may name only an Info revision of its
own Loop (`409 document_stale` otherwise), and QA instructions handed in without a run store NULL.
The revision first sets to NULL a source Info revision that is no Info revision of the document's
own Loop and a run id that is `''` or names a run that is gone. Rebuilding `loop_documents` also
adds `ck_loop_documents_is_current` and `ck_loop_documents_is_approved` (`IN (0, 1)`), which the
partial unique indexes of one current and one approved revision per kind rely on, and
`ck_loop_documents_author_type` (`user`, `agent`, `service`, `system`: the type of the actor a
request ran as); rebuilding `loop_qa_cycles` adds `ck_loop_qa_cycles_instruction_revision`
(`>= 0`). A row with another value stops the upgrade with its id.

Revision `0037_card_value_checks` rebuilds `cards` with `ck_cards_kind` (`manual`, `ticket`, `qa`),
`ck_cards_required_actor` (`any`, `human`) and `ck_cards_execution_mode` (`normal`,
`pre_phase_gate`), the sets `app/schemas` names and the plan items already hold: a Ticket is a
person's own work only while it says exactly `human`, and the progress counts take a Ticket by its
kind. The rebuild also gives the two older columns it reaches their CHECKs: `ck_cards_assignee_type`
(`user`, `agent`, `service`, or NULL) and `ck_cards_version` (`>= 1`). A Ticket with another value
stops the upgrade with its id. Alembic leaves an unnamed reflected CHECK out of a rebuild, which
the column CHECKs that `0017_ticket_work` appended with `ADD COLUMN` are, so the rebuild passes them
again through `batch_alter_table(table_args=...)` with the same expressions, named
`ck_cards_workplace`, `ck_cards_waiting_for` and `ck_cards_waiting_reason`.

Revision `0039_sealed_loop_history` makes a completed Loop's snapshot immutable in the database
too: the triggers `loop_history_never_updated` and `loop_history_never_deleted` refuse every
UPDATE and DELETE of a `loop_history` row (`RAISE(ABORT, 'loop_history_sealed: ...')`).
Finalization writes the row with its final envelope and hash in one INSERT and its evidence rows
after it, and nothing else changes or deletes a history row; a board is removed, and a backup
restored, as a whole file.

Revision `0041_mention_job_model` adds `comment_mention_jobs.model` (TEXT, NULL): the model that
answered a completed mention job, as the provider named it (else the one the call asked for), so an
agent's comment can be traced to its model after the agent's settings change. It stays NULL for a
job that has not completed and for every job completed before the revision.

Revision `0042_sealed_loop_history_artifacts` seals the files stored with a completed Loop's
snapshot the same way: the triggers `loop_history_artifacts_never_updated` and
`loop_history_artifacts_never_deleted` refuse every UPDATE and DELETE of a `loop_history_artifacts`
row (`RAISE(ABORT, 'loop_history_artifacts_sealed: ...')`). Finalization inserts the rows right
after the history row and the import of an older Loop stores none; nothing changes or deletes one
afterwards. The `ON DELETE CASCADE` from `history_id` never reaches a file, because the trigger of
`0039` refuses the DELETE of the history row first. Whether a file is stored with its bytes
(`inclusion` `included`, `data` set) or only by its name, size and SHA-256 (`excluded`, `data`
NULL) is decided at finalization (`LoopHistoryService._artifacts`): a file of at most 2 MiB whose
bytes still match the hash taken at upload is included while the Loop's included files total less
than 20 MiB. The decision, and every byte included, stays for the life of the board.

### Schema migrations (Alembic)

Two independent Alembic chains live under `backend/migrations`:

| Chain | Database | Version table | Head (current) |
| --- | --- | --- | --- |
| `registry` | `data/registry.sqlite` | `alembic_version` | `0028_unique_repository_urls` |
| `board` | every `data/boards/{uuid}/board.sqlite` | `alembic_version` | `0042_sealed_loop_history_artifacts` |

- A released revision never changes: a database already at it would never run its new text.
  `backend/tools/dbgen/revisions.json` records a SHA-256 of every revision file (line endings
  aside), and every `python -m tools.dbgen` run, `--check` included, stops on a revision that
  differs from the record, one the record lacks and one it names that is gone. Recording is a
  deliberate step: `python -m tools.dbgen --record-revisions` (from `backend/`) writes the record
  from the files as they are, for a new revision and for one changed before its branch was merged,
  and the record's diff shows the reviewer which revision changed. A revision that another branch
  re-parents at a merge is recorded again after the merge.
- The baseline revisions (`0001_registry_initial`, `0001_board_initial`) reproduce the schema that
  shipped before Alembic. A database that predates version tracking (no `alembic_version`) is
  detected by its tables and **stamped** at the baseline, then upgraded.
- Revision `0008_loops` is a structural redesign, not a data migration. A board database that still
  contains lists or cards refuses to upgrade and reports the development reset command; an empty
  database from an earlier revision upgrades normally. There is no preservation path for
  pre-Loop development data (see [Loops.md](../public_docs/Loops.md#clean-schema-transition)).
- New boards are created by upgrading an empty file to the chain head (`runner.create_schema`), so
  they always start at the latest schema.
- Existing boards are migrated **eagerly at startup**, sequentially, before the app accepts
  requests (`MigrationManager.migrate_all_boards`). Each board is handled inside its per-board lock
  with no open connections.
- Before a board's schema changes, a consistent snapshot is written to
  `data/backups/{board}/backup-<UTC>-pre-migration.sqlite` with SQLite's online backup API and
  integrity-checked. The snapshot is kept on success and on failure.
- `registry` revision `0002` rebuilds the `boards` table with `batch_alter_table` to extend the
  status `CHECK` with `migration_failed` and to add `schema_revision` — SQLite cannot alter a
  `CHECK` constraint in place.
- After upgrading, and before the upgrade's transaction commits, the manager runs
  `PRAGMA integrity_check` and `PRAGMA foreign_key_check`; any failure (or any exception) rolls the
  whole upgrade back, so the database keeps its previous revision, schema and data, and marks the
  board `migration_failed`, which blocks mutations (`409 board_migration_failed`) and leaves reads
  unavailable until it is repaired. A failed `foreign_key_check` names the offending rows (table,
  rowid, parent). The retry endpoint is `POST /boards/{id}/migrate`.
- No downgrades exist: every revision's `downgrade()` raises. Rollback means restoring a
  pre-migration backup.
- Orchestration is idempotent: a database already at head is skipped and only its registry row is
  reconciled; a failed migration can be re-run after the cause is fixed; an interrupted run leaves
  the schema at its previous revision and resumes on the next start.
- Writes to schemas are only allowed through revisions. `tests/unit/test_migrations.py` scans the
  application package and fails if DDL appears outside the migration chain (the optional FTS5
  index bootstrap in `storage/schema/fts.py` is the single documented exception).
- The migrations are also the build's source of truth. `python -m tools.dbgen` (run from
  `backend/`, first in every build) refuses a chain with more than one head, a merge or a branch,
  migrates both chains into an in-memory database one revision at a time, applies the schema
  rules in `tools/dbgen/rules_sets.py` (their exception lists are in `tools/dbgen/rules.py`),
  writes one frozen dataclass per table to `app/db/generated/` (git-ignored; Alembic's table and
  the FTS5 tables are excluded by name) and compiles every SQL statement in `app/` against that
  schema with SQLite's `EXPLAIN`. A table name the two chains share (`idempotency_records`) must
  have the same columns in both, because a statement passes when either database accepts it.

Runtime control: `app/storage/schema/runner.py` (programmatic Alembic), orchestration:
`app/storage/migration_manager.py`. Structured events: `migration_completed`,
`migration_adopted_legacy_schema`, `migration_failed`, `board_migration_batch_started/completed`.

### Integrity rules

- Foreign keys are enabled on every connection; deleting a card cascades to labels links,
  checklists, items and comments.
- Every column named `*_id` or `*_by` has a foreign key, unless `tools/dbgen/rules.py` lists it
  with its reason: `CROSS_DATABASE` (board columns that name an actor, agent, role template or
  board in the registry, which no constraint can reach), `NOT_REFERENCES` (polymorphic ids and
  correlation ids) or `UNENFORCED` (same-database references still without a key, each with the
  change in the application it waits for; empty since board revision `0036`). Every foreign key starts an index and declares `ON DELETE`: RESTRICT by default;
  CASCADE or SET NULL only with a comment in the revision. Between two rows a Loop deletes
  together, RESTRICT would make deleting the Loop depend on the order SQLite visits the tables, so
  those keys CASCADE (the row is part of what it names) or SET NULL (an optional link).
  `python -m tools.dbgen` enforces all of this and keeps the lists exact.
- A revision adds a foreign key by rebuilding the table with `batch_alter_table`. The runner
  applies revisions as SQLite's table-rebuild procedure says (`runner.migration_transaction`;
  "Making Other Kinds Of Table Schema Changes" in SQLite's ALTER TABLE documentation):
  `PRAGMA foreign_keys=OFF` on the connection before the transaction starts (the pragma does nothing
  inside one), the revisions, then `PRAGMA foreign_key_check` before the COMMIT, and the pragma back
  on afterwards. With foreign keys off, dropping the old copy of a table fires no `ON DELETE`
  action, so a revision may rebuild a table others reference, or give a table a key to itself, and
  the children and links survive; a row left naming a missing one refuses the upgrade instead. The
  whole upgrade, DDL included, runs in one `BEGIN IMMEDIATE` transaction, so a refused or failed
  revision leaves the schema and the data as they were.
- Before a key is added, a reference whose row is gone is settled by meaning: an optional one
  becomes NULL, a NOT NULL one that the application cannot orphan stops the upgrade and names the
  rows. Nothing a person wrote is deleted.
- A column carries a CHECK that names it when the code reads it as a closed set of values
  (`CLOSED_VALUE_COLUMNS` in `tools/dbgen/rules.py`, each with the reason), when it is named like
  one (`status`, `role`, `scope`, `*_type`) or when it is an INTEGER with default 0 or 1: a flag
  takes `CHECK (<column> IN (0, 1))`, a count a bound such as `CHECK (<column> >= 0)`.
  `python -m tools.dbgen` stops on a column that no CHECK names (it reads every CHECK, table and
  column constraints alike, from the table's `CREATE TABLE` text) unless `UNCHECKED` lists it with
  its reason: the older columns, which get their CHECK when their table is next rebuilt for another
  reason and then leave the list, and the few whose value is open (a MIME type, an HTTP status).
  The list only shrinks, and an entry that has a CHECK now stops the build too.
- A revision never loses a CHECK by accident. Alembic leaves an unnamed reflected CHECK out of a
  `batch_alter_table` rebuild (with a `UserWarning`, and without one once `table_args` holds any
  CHECK), so `python -m tools.dbgen` reads the CHECKs of every table after each revision and stops
  when a revision leaves a table it keeps with fewer CHECKs, or a column it keeps without the CHECK
  it had, unless `CHECKS_DROPPED_BY_DESIGN` in `tools/dbgen/rules.py` names the revision with its
  reason. A rebuild restates an unnamed CHECK, named, in `table_args`; a column or table the
  revision drops takes its CHECKs with it. The same comparison holds the triggers a revision
  created (those of `loop_history` since `0039`, of `loop_history_artifacts` since `0042`): a
  rebuild drops them with the old table, so the revision creates them again, unless
  `TRIGGERS_DROPPED_BY_DESIGN` names it.
- A key whose column is filled in later in the same transaction is `DEFERRABLE INITIALLY DEFERRED`,
  so SQLite checks it at the COMMIT: a plan revision is stored with `''` for its two roadmap
  revisions and linked to them before its transaction ends (`loop_plans.roadmap_ai_revision_id`,
  `roadmap_revision_id`).
- A rebuild copies what SQLAlchemy reflects, and SQLite reflection does not carry a column's
  `COLLATE`: a revision that rebuilds a table with a collated column passes that column through
  `batch_alter_table(..., reflect_args=[...])` (`agents.name` keeps `NOCASE` that way). The rebuild
  also drops the table's triggers and renumbers its rowids, so for `cards` and `loop_history`
  `ensure_fts` recreates the FTS triggers and rebuilds the index once the upgrade is committed.
- Lists require archiving before deletion and must be empty of active cards.
- Boards require archiving and a name confirmation before physical deletion.
- All timestamps are ISO 8601 UTC strings with second precision (`2026-10-30T12:00:00Z`).
- `version` increments on every card mutation and is the optimistic-concurrency token.

### STRICT tables

- Every table a revision creates is `STRICT`: `op.create_table(..., sqlite_strict=True)`.
  SQLAlchemy renders the option itself, so no helper is needed. SQLite then refuses a value that
  does not fit the column's declared type instead of storing it under the looser type affinity, so
  a generated row's checked converter never meets a stray value.
- A STRICT column takes only the type names `INT`, `INTEGER`, `REAL`, `TEXT`, `BLOB` and `ANY`.
  In a revision that means `sa.Text()` for text, ids and timestamps, `sa.Integer()` for integers
  and flags, `sa.REAL()` for floating point and `sa.LargeBinary()` for bytes. `sa.String()`
  (VARCHAR), `sa.Boolean()`, `sa.DateTime()`, `sa.Float()` (FLOAT), `sa.BigInteger()`,
  `sa.Numeric()`, `sa.JSON()` and `sa.Uuid()` render names STRICT refuses, and the build stops at
  that revision with SQLite's message. `ANY` keeps whatever it is given, so it has no single
  Python type and the rows refuse it.
- A flag is `sa.Integer()` with `server_default="0"` or `"1"` and a named
  `CHECK (<column> IN (0, 1))`, as the flags of the older tables are stored (`enabled`,
  `is_current`); its generated field is `int`. A timestamp is `sa.Text()` holding an ISO 8601 UTC
  string, validated at the schema boundary; its field is `str`. A length limit that matters is a
  `CHECK (length(<column>) <= n)`: SQLite never enforced the `n` of `VARCHAR(n)`.
- `python -m tools.dbgen` applies each chain one revision at a time and takes the revision after
  which a table's name first appears as the one that created it; a rename counts as a creation. A
  table that is not STRICT stops the build with its chain, name and revision, unless that revision
  is on `NON_STRICT_REVISIONS` in `tools/dbgen/rules.py`: the revisions up to
  `0015_registry_foreign_keys` and `0011_board_foreign_keys`, from before the rule. The list stays
  exact: an entry with no table left without STRICT stops the build too.
- The older tables stay as they are. A `batch_alter_table` rebuild keeps a table's name and its
  mode (Alembic copies the reflected `STRICT` option, which SQLAlchemy 2.0.53 and later read back),
  so a rebuild neither converts an older table nor loses STRICT on a newer one. Converting an older
  table is not required and would be a revision of its own: every column needs a STRICT type name,
  and copying the rows into the STRICT table fails on any stored value that does not fit (a
  non-STRICT `INTEGER` column can hold text), so the upgrade of a real database would depend on its
  data.
- STRICT tables need SQLite 3.37.0 or newer, and an older SQLite cannot read the schema of a
  database that has one. The build refuses an older SQLite and names the version it migrated with.
  It runs on the interpreter that later runs the application (the container image runs it while it
  is built), so an older runtime never gets as far as a migration.

### FTS5

```sql
CREATE VIRTUAL TABLE cards_fts USING fts5(title, description, content='cards', content_rowid='rowid');
```

Insert/update/delete triggers keep the index in sync; the update trigger of `cards` fires only
when `title` or `description` changes (`AFTER UPDATE OF title, description`), so a move, an
assignment or a version bump leaves the index alone. Revision `0038_card_search_trigger_on_text`
dropped the older trigger, which fired on every update, so `ensure_fts` creates the new one on an
existing board. `ensure_fts` runs after every board
migration: it creates what is missing and rebuilds an index that is new or whose triggers were
missing (a revision that rebuilds `cards` or `loop_history` drops their triggers and renumbers the
rows the index points at). If the runtime lacks FTS5 the migration layer skips the index and search
falls back to `LIKE`; `/search` reports `meta.engine`.

### Backups and restore

Backups use SQLite's online backup API (`sqlite3.Connection.backup`), which copies every committed
page, the ones still in the `-wal` file included, in one read transaction, so no checkpoint is
needed first. Backups live in `data/backups/{board_uuid}/backup-YYYYMMDDTHHMMSSZ.sqlite`, are
integrity-checked on creation, and can be restored by name (the whole name must match
`backup-[0-9]{8}T[0-9]{6}Z(-[a-z0-9-]+)?\.sqlite`).

A restore first checks the snapshot (`storage/sqlite.check_snapshot`): it is opened like an imported
file (read only, `immutable=1`, nothing written beside it), `PRAGMA integrity_check` runs, and on a
file that passes, `PRAGMA foreign_key_check`. The pure `app/core/integrity.snapshot_problem` and
`unreadable_problem` turn the rows, or the error SQLite raised, into a refusal
(`422 board_backup_invalid`, `details.reason` `not_a_database`, `integrity_check_failed` or
`foreign_key_check_failed`) before the board is touched. An accepted snapshot is copied over the
live file under the board's lock (`restore_snapshot`): read through the same kind of connection, so
the pages copied are the pages checked, in one transaction on the target, followed by a `TRUNCATE`
checkpoint. The restored board is checked once more and reported.

### Maintenance PRAGMAs

`app/core/pragmas.py` holds every list as a constant (unit-tested against SQLite's documentation);
`app/storage/sqlite.py` sends them.

| When | PRAGMAs | Why |
| --- | --- | --- |
| Every connection (`create_sqlite_engine`) | `foreign_keys=ON`, `journal_mode=WAL`, `busy_timeout=5000`, `synchronous=NORMAL`, `journal_size_limit=67108864` | Per-connection settings. SQLite reuses a WAL file after a checkpoint instead of shrinking it; the 64 MiB limit is far above the ~4 MiB a WAL reaches between automatic checkpoints, so it only cuts back what an outsized transaction (a table rebuild, a restore) left behind. |
| A board goes out of use: idle sweep, eviction over the cache cap, shutdown (`BoardDatabaseManager._maintain`) | `optimize=0x1fffe`, then `wal_checkpoint(TRUNCATE)` | SQLite's pattern for long-lived handles (a board's cached engine is one). `0x1fffe` is the default mask plus `0x10000`, "check all tables", because the connection that runs it has queried none. Not before every connection closes: before SQLite 3.46.0 a connection that queried an empty indexed table re-runs ANALYZE on it at each close, taking the write lock. The upkeep connection never creates the file and never waits (no busy timeout); a busy or unreadable board is skipped and logged (`board_maintenance_skipped`). `close()` does not maintain: it runs right before a restore, migration or delete changes the file. |
| After a restore wrote a snapshot into the live file | `wal_checkpoint(TRUNCATE)` | The backup API writes the whole snapshot into the board's `-wal` file in one transaction; the checkpoint moves it into the database file at once. |
| Before a backup | none | The backup API reads committed `-wal` pages itself; a checkpoint would not change the copy, and a RESTART or TRUNCATE one would make writers wait. |

Every board connection is short-lived (`NullPool`), and the last connection to close checkpoints the
database and deletes the `-wal` and `-shm` files itself. The explicit checkpoints matter when another
connection still has the file open at that moment (a backup being taken, an export): the `-wal` is
emptied then instead of keeping its size until that connection closes.

### Export format (v2)

ZIP containing:

- `manifest.json` — `format_version: 2`, `exported_at`, board metadata, attachment count and bytes;
- `board.sqlite` — consistent snapshot;
- `attachments/` — the board's uploaded files.

Import validates the manifest version and the member sizes, writes `board.sqlite` into the new
board's directory and has `MigrationManager.check_imported` judge it before a registry row exists:
a read-only, untrusted connection (`mode=ro&immutable=1`, triggers, views and the trusted schema
off, defensive mode, `cell_size_check` on, no memory mapping) runs `PRAGMA integrity_check` first,
then requires the board tables and a board-chain revision (or none: a legacy board is adopted). Only
then is the row added; the board is migrated, `board_metadata.id` is rewritten to the new board UUID
and the board turns `active`. A refusal (`422 board_import_invalid`) or any later failure removes
the directory, the pre-migration snapshot and the row.
