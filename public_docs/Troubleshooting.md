# Troubleshooting

The command reference lives in [practical_commands.md](practical_commands.md). Start with the three
facts that explain most surprises:

1. **One backend process per data directory.** A second process refuses to start because a lock file
   is held. That is deliberate: the rate limiter, the per-board locks and the session secret live
   inside that process.
2. **The administrator password is your own or generated, never published.** With Docker it is the
   one in `.env`; only a well-known placeholder there makes Tralala generate one, which
   `docker compose exec backend cat /data/.bootstrap-password` shows until you change it.
3. **A board is a directory.** `<data>/boards/<uuid>/` holds the database and the uploaded files; if
   one is removed without the other, the board is broken. Use the API, never `rm`.

## Installation and tooling

- **`python` is not recognised (Windows)** — activate the virtual environment or call
  `.\.venv\Scripts\python.exe` explicitly.
- **`Activate.ps1 ... execution policy`** — run
  `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass` in that shell.
- **`corepack` signature or download error** — `COREPACK_ENABLE_DOWNLOAD_PROMPT=0 corepack prepare
  pnpm@10.34.10 --activate`, or install pnpm with `npm install -g pnpm@10`. See
  <https://pnpm.io/installation>.
- **`pnpm install` picks the wrong package manager** — this repository is pnpm-only; the version is
  pinned in `frontend/package.json` under `packageManager`.
- **Python is too old** — `backend/pyproject.toml` requires `>=3.13,<3.15`, and 3.13 is the version
  of record. Check with `python --version`; the error appears at install time, not at run time.

## Sign-in and accounts

- **Login fails after a fresh install** — the bootstrap password only applies while no account
  exists, so a password written into `.env` after the first start changes nothing. If it was a
  placeholder, read the generated one with
  `docker compose exec backend cat /data/.bootstrap-password` (from source:
  `<data>/.bootstrap-password`).
- **Set a password in `.env` but it does not work** — `admin`, `password`, `change-me`, `changeme`,
  `tralala-dev-1` and an empty value are all treated as "no password chosen", so a generated one was
  written instead. Read it with the command above.
- **The only administrator forgot the password** — no data has to be erased. Where the backend
  runs, `docker compose exec backend python -m app.reset_admin` lists the enabled administrators
  and names the account it would change, and the same command with `--confirm` gives that account
  a generated password, shown once in that terminal and stored nowhere, and ends its sessions.
  With more than one administrator, name the one with `--username <name>`; outside Docker, point
  at the data directory with `--data-dir <path>` and run it as the user the backend runs as. Sign
  in and change the password under Settings. Keys the account issued keep working: if someone else
  may have used the account, revoke its keys under Settings and check the list of users for
  administrators you did not create. The installation's log records the change. If sign-in
  answers `429` after earlier attempts, wait as it says or restart the backend. Any other account
  is reset by an administrator in Settings → Users.
- **Locked out after repeated attempts** — the sign-in throttle answers `429` with
  `details.retry_after_seconds`. Wait that long. Restarting the backend clears it, which also means a
  restart forgives an attacker; the throttle is a brake, not a lockout policy.
- **`403 csrf_failed` on a write** — a cookie-authenticated request needs the `X-CSRF-Token` header
  equal to the `tralala_csrf` cookie. Bearer-token requests never need it.
- **Everyone is throttled at once** — the backend is seeing one address for all clients. Behind a
  proxy set `TRALALA_TRUST_PROXY_HEADERS=true` (the compose default); the proxy must send
  `X-Forwarded-For`. With another proxy in front of Caddy, also set `TRALALA_TRUSTED_PROXIES` to
  its address, or Caddy replaces the header with that proxy's address.

## The web tier (Caddy)

- **The UI loads but every API call 404s** — the web container is proxying somewhere else. Check
  `TRALALA_BACKEND` (default `backend:8000`), and that Caddy's container can resolve that name.
- **`/llms.txt` or a document under `/llms/` returns HTML** — the SPA fallback caught it. That means the Caddyfile is not the
  bundled one, or the site block is missing the `@worker` matcher. Rebuild the image.
- **HTTPS does not work on a hostname** — Caddy needs ports 80 and 443 reachable for the ACME
  challenge and the certificate. With a non-default mapping (`TRALALA_HTTPS_PORT=8443`) the redirect
  target does not follow; map `443:443` for a real certificate.
- **Certificates are re-issued on every deploy** — the `tralala-caddy-data` volume is missing, so
  Caddy starts with an empty certificate store. Repeated re-issues can hit CA rate limits.
- **`Server` header reappears** — another proxy in front of Caddy is adding it; Caddy itself sends
  none.
- **A large upload fails with an HTML page or a dropped connection** — the body exceeded the proxy
  ceiling (`request_body max_size 9MB`). The backend's own ceiling (`TRALALA_MAX_REQUEST_BYTES`,
  default 8 MiB) is what normally answers, in the JSON envelope. Raise both together.

## Tailscale

- **`tailscale serve` answers 502** — the local port is wrong: `tailscale serve --bg 8080` must match
  `TRALALA_HTTP_PORT`. Check with `docker compose ps` and `tailscale serve status`.
- **Login works but the session drops on every request** — cookies were issued for a different host.
  Use one address consistently, and set `TRALALA_COOKIE_SECURE=true` for the HTTPS name.
- **An agent on a laptop cannot reach `/mcp`** — the tailnet ACL must allow that device to the host,
  and the agent needs the token. Network first, then the key; the token cannot grant reachability.

## Coding agents and `/mcp`

`/mcp` speaks MCP revisions 2026-07-28 and 2025-06-18 on the same address.
[When it does not connect](Agent_usage.md#when-it-does-not-connect) has a request in each revision
that tests the address and the key, and what each answer means. An AI client needs only the
installation's address and the key: `/llms.txt` at that address opens with how to connect.

- **A coding agent cannot connect, and Tralala answers `400` with `-32022`** — the client named an
  MCP version that neither revision is, in `params._meta` or in the `MCP-Protocol-Version` header
  after `initialize`. The message reads "Unsupported protocol version: Tralala speaks MCP
  2026-07-28, and MCP 2025-06-18 after initialize", whatever scopes the key holds (a wrong key is
  answered `401` first), and the client may show it only as a failed connection. An `initialize`
  itself is never refused: Tralala answers it with 2025-06-18, whatever version the client asked
  for. [Which clients can connect](Agent_usage.md#which-clients-can-connect) says how the two
  revisions are told apart.
- **A tool is missing, or a call answers `Missing required scope: …`** — the key lacks a scope that
  tool needs. `tools/list` leaves out every tool the key's scopes do not open, and a call to one is
  answered with HTTP `200` and the JSON-RPC error `-32602`, not with `403`. Create a key with the
  scopes the work needs ([Get a key](Agent_usage.md#1-get-a-key)).
- **`403` with "Forbidden: the Origin '…' is not allowed"** — the request carried an `Origin` header
  that is neither the origin of `TRALALA_PUBLIC_URL` nor one in `TRALALA_CORS_ORIGINS`. A request
  without one passes.

## Connecting a model

**Test connection** in the agent form (**Settings → Agents**) says what went wrong in one line.
The messages below are quoted as the test writes them, so you can search this page for the words
you see. Tralala calls the model from its backend container, and
[Connect your own model](Models.md) has the addresses, the ports and the steps from the least open
network choice to the widest.

- **"Could not reach the endpoint (ConnectError). From the Tralala container, 127.0.0.1 is the
  container itself. …"** — the address is `127.0.0.1` or `localhost`, which inside the container
  is the container, not your machine. Use `http://host.docker.internal:<port>/v1` for a model on
  the same machine (the presets do), or the other machine's address on your network. When the test
  then gives the next message, follow the steps the hint names.
- **"Could not reach the endpoint (ConnectError)"** with nothing after it — nothing answered at
  that address and port. Check, in this order: that the model server runs; that the port in the
  address is the one it listens on (Ollama 11434, llama.cpp 8081 as the guide starts it, vLLM 8000,
  LM Studio 1234); that it listens on an address the container reaches (on Linux with Docker
  Engine a server that listens only on `127.0.0.1` does not answer `host.docker.internal`: let it
  listen on the Docker bridge, step 2 of
  [How open the model server is](Models.md#how-open-the-model-server-is-one-step-at-a-time)); and,
  for another machine, that its firewall lets the port through. "The model call did not reach the
  endpoint (ConnectError)" means the same for the trial completion.
- **"Could not reach the endpoint (ConnectTimeout)"** — the connection was neither answered nor
  refused, which is what a firewall that drops traffic looks like. On Linux, a firewall such as
  `ufw` or `firewalld` may block traffic from Docker's networks to the model server's port: let the
  Docker networks through to that one port. For a model on another machine, check that machine's
  firewall.
- **"The endpoint answered without TLS: it speaks plain HTTP, so use http:// instead of
  https://."** — the address starts with `https://`, but the model server has no certificate. Change
  it to `http://`.
- **"Connected; 0 model(s) reported"**, and then the model call is refused or answers with
  something that is not a chat completion — the address probably reaches Tralala's own web page,
  not a model. That happens with port 8080, where Tralala's web tier is published by default
  (`TRALALA_HTTP_PORT`) and where llama.cpp's server starts unless told otherwise. Start the model
  server on another port (`llama-server --port 8081`, as the **llama.cpp (local)** preset expects)
  and use that port in the address.
- **"Endpoint answered HTTP 404"** — something answered, but not with a model list at that path.
  The API base URL of an OpenAI-compatible server usually ends in `/v1`; check it against the
  server's documentation.
- **"Endpoint rejected the credentials (HTTP 401)"** (or `403`) — the endpoint wants a key. Untick
  **This endpoint needs no key** and paste the key the gateway or the provider gave you.
- **"The model did not answer within 30 s, the connection test's own limit; a generation waits as
  long as the agent's timeout allows"** — the server was reached, but the model took longer than the
  test waits. A large or reasoning model on a small machine can need minutes for its first answer;
  a generation waits for the agent's own **Timeout**. Leave **Maximum answer length (tokens)**
  empty while you test: a tiny limit can fail a reasoning model before it answers.
- **"Private network endpoints are disabled"** — the installation sets
  `TRALALA_AGENTS_ALLOW_PRIVATE_ENDPOINTS=false`, which refuses every private and loopback address,
  `host.docker.internal` included. Set it back to `true` (the default) in `.env` and recreate the
  backend with `docker compose up -d backend`, or use a model at a public address.
- **The model server runs inside WSL 2, not in Windows** — Microsoft documents that Windows reaches
  a server in WSL 2 at `localhost`, so start as for a server in Windows, at step 1 of
  [the steps](Models.md#how-open-the-model-server-is-one-step-at-a-time), and climb them inside WSL
  when the test does not connect.
- **Tralala runs from source, not in Docker** — `127.0.0.1` is your machine again and
  `host.docker.internal` does not resolve there: use `http://127.0.0.1:<port>/v1`.

## Boards, backups and files

- **Board shows `migration_failed`** — read the backend log event `migration_failed`, fix the cause,
  then use the retry button or `POST /api/v1/boards/<id>/migrate`. The pre-migration snapshot is
  kept.
- **`422 board_import_invalid` on an import** — the archive's `board.sqlite` is not a board this
  installation can take; `details.reason` says why and `details.detail` carries SQLite's answer.
  Nothing was created. `unknown_schema_revision` means the archive comes from a newer release: import
  it there, or upgrade this installation first.
- **`503 board_database_unreadable`, or the log event `board_database_unreadable`** — SQLite cannot
  read that board's `board.sqlite` (`details.sqlite_error`: `SQLITE_NOTADB` or `SQLITE_CORRUPT`). The
  board list and startup step past it, and the next start marks it `migration_failed`. Stop the
  backend, copy a snapshot from `data/backups/<board id>/` over `data/boards/<board id>/board.sqlite`
  and start again; or archive the board and delete it.
- **`409 board_files_busy` when deleting a board** — a file in the board directory is held by
  another process (on Windows a scanner or an indexer; elsewhere a permission, a read-only volume or a
  network share). The board was **not** deleted and still has its data; the response names the
  leftover directory in `details.leftover`. Release the file and retry.
- **`TRALALA_PLATFORM_PROFILE`** — `auto` follows the operating system, `windows` expects a held file
  to be retryable, `posix` does not, `network` adds the transient retries an NFS/SMB share needs.
  It changes retry policy only, never the locking mechanism. Do not put a live board on a share:
  SQLite's WAL mode needs shared memory and will answer `disk I/O error`.
- **`422 board_backup_invalid` on a restore** — the snapshot failed SQLite's checks and was not
  restored; the board kept its database. `details.reason` says which check (`not_a_database`,
  `integrity_check_failed`, `foreign_key_check_failed`) and `details.detail` what SQLite found.
  Restore an older snapshot from the same list instead.
- **`board.sqlite-wal` and `board.sqlite-shm` next to `board.sqlite`** — normal. SQLite's WAL mode
  writes changes to the `-wal` file first and coordinates readers through the `-shm` file; both are
  part of the database while it is open, and SQLite removes them when the last connection closes.
  The backend empties the `-wal` file when a board goes idle, is restored or the backend stops, so it
  stays small. Never delete or copy them by hand while the backend runs: committed changes can still
  be in the `-wal` file. To copy a board, use a backup or an export.
- **Restore said `attachments.skipped: true`** — the snapshot predates the file archive. The database
  was restored and the current files were kept; the response carries a `warning` saying so.
- **A restored board misses recent uploads** — expected for a snapshot older than the uploads. Check
  `has_attachments` and `created_at` in `GET /api/v1/boards/<id>/backups` before restoring.

## Repositories and analysis runs

- **The run says "The key cannot see app: give it read access to the repository's contents", then
  "No code was read"** — the host answered as if the repository did not exist. For a private
  repository that is what a token that cannot see it gets, so the host never says which. The run
  goes on from the Loop's documents alone and says so: the repository stage shows a cross, the
  "based on" line reads "no code — written without the repository", and the analysis opens its open
  questions with the same notice. Give the token what the host needs, save it (saving checks it at
  once, reading the code the way a run does), and run the analysis again:
  - a host with fine-grained tokens: choose this repository under the token's repository access
    (a token created without choosing repositories reads public ones only) and allow reading its
    **contents**; for an organisation's repository make the organisation the token's owner, which
    may have to approve it;
  - a host with repository or project access tokens: a token of this repository with read access to
    its code;
  - Git over HTTPS: a read-only token the host accepts over HTTPS, entered as `<user>:<token>` when
    the host checks the user name.
- **The check says the token "can see app but not its files"** (`contents_hidden`) — the token reads
  the repository's description but not its code; give it read access to the contents.
- **The run found no file to read** — "app holds no files at this commit" (an empty branch, or only
  submodules), "app has no file a run reads" (only build output, dependencies, lock files or
  binaries) or "The board's focus and exclude paths for app leave no file" (a folder is `docs/**`,
  not `docs`). The backend log line `repository_snapshot_empty` names the code. Every code, with
  what to do, is in [Repositories.md](Repositories.md#troubleshooting).

## Processes, ports and startup

- **"The generated database rows are missing: run python -m tools.dbgen"** — a backend run from
  source imports typed rows generated from the schema migrations (the unit tests say "... are
  stale" when a migration is newer than the rows). From `backend/`, run the tool with the venv's
  interpreter, `../.venv/bin/python -m tools.dbgen` (Windows: `..\.venv\Scripts\python.exe`), after
  cloning and after every pull that brings a migration. The container image generates them while it
  is built.
- **"This data directory is already in use by another Tralala process"** — a second backend is
  running against the same directory, or a container and a local process share a bind mount. Stop
  one. The lock is an OS file lock and is released when the process exits, so there is no stale lock
  to delete.
- **Port already in use** — start uvicorn elsewhere (`--port 8010`) and point Vite at it:
  `VITE_API_PROXY=http://127.0.0.1:8010 pnpm dev`
  (PowerShell: `$env:VITE_API_PROXY = "http://127.0.0.1:8010"`).
- **`413 payload_too_large` on an upload** — the request body exceeded
  `TRALALA_MAX_REQUEST_BYTES` (default 8 MiB). Attachments cannot exceed it either.
- **`503 generation_unavailable`** — no usable generation agent: configure an OpenAI-compatible or
  A2A agent in **Settings → Agents**, enable it, and make it a member of the board.

## Finding a request in the log

An administrator reads the installation's own log under **Settings → Log**. It holds the backend's
lines and the errors pages caught, a row each, newest first, and nothing in it leaves the
installation ([what it stores](Security_defaults.md#the-installations-log)). A member sees "Only an
administrator reads this installation's log." instead.

- **Everything one request did** — every line written while a request is served carries its id.
  The error box on a page shows it after "Request id:", and every answer carries it in the header
  `X-Request-ID`. Type it in **Search**; for an administrator the error box's link **Find this in
  the log** does that. Search also finds an address, an event, an error code, an error's type or
  text and a tool. Work a request queued (a generation run, a mention job, a discussion run) logs
  under the id of that request; work outside a request (startup, scheduled backups, recovery) has
  no id.
- **Only the failures** — set **Outcome** to **Errors** (`500` and above, and every line logged as
  an error) or **Refused** (`400` to `499`, and a tool on `/mcp` that refused, though the call
  answered `200`), or type one code in **HTTP code**. **From** and **To** narrow it to days.
- **Open a row** — choose its time to see every field of the line. An unexpected error on the server
  shows its type and where in the code it happened (file, line and function); its message is never
  stored. An error from the browser keeps the start of its message and the route it happened on.
- **A request is not there yet** — a row is stored in the background, about two seconds after the
  request. A successful health check is never stored.
- **The row `log_rows_dropped`** — the log lost rows: the queue was full or the registry could not
  be written. The row counts them by reason, and the request itself still succeeded.
- **How long rows stay** — 90 days by default; an administrator changes it on the log page under
  **How long the log keeps its rows** ([Operations](Operations.md#the-installations-log)).

## Reading the server's console

The backend also writes every line to standard error, unchanged, as one JSON object: `ts` (UTC),
`level`, `event` (what happened, such as `http_request` or `backup_failed`), `logger`,
`request_id`, then the event's own fields. A line logged with an exception adds its traceback as
`exc_info` here; the stored row keeps only the error's type and its frames.

- **Everything one request did, without the web** — `docker compose logs backend | grep <id>`.
  Lines from the start before the stored log is attached, such as the migrations of the registry
  and the boards, are only here.
- **More or less detail** — `TRALALA_LOG_LEVEL` (`DEBUG`, `INFO`, `WARNING` or `ERROR`; default
  `INFO`) is the lowest level written, to the console and to the stored log alike. `WARNING` drops
  the per-request lines.
- **`[redacted]` in a line** — the value of a field named `token`, `api_key`, `authorization` or
  `password`, at any depth, is never written.
- **`log_write_failed`** — the registry could not take a batch of the stored log. The request still
  succeeded; the next batch that is written adds the row `log_rows_dropped` with the count. This
  line and the log's cleaning (`log_purged`, `log_purge_failed`) appear only here.
- **`backup_created` has no `name`** — the snapshot's file name is `backup_name`: a log field cannot
  be called `name`.
- **A line that is not JSON** — it is uvicorn's, in uvicorn's format: the startup banner, the access
  log unless it is off (the container runs with `--no-access-log`), and the traceback of an
  exception the backend did not handle, after the backend's own `unhandled_exception` line.

## Tests

- **`pnpm test:e2e` cannot find a browser** — the runner uses the Playwright that `pnpm install`
  installed and only downloads Chromium when none is present. Install it with
  `npx playwright install chromium`, or point at an existing CLI with
  `PLAYWRIGHT_CLI=<path to cli.js>`.
- **A journey fails only on a busy machine** — the suites are serial (`workers: 1`) and some
  journeys wait on timers. Re-run before investigating; a real failure reproduces.
- **The backend suite fails on a fresh clone** — it needs `backend/requirements-dev.txt`, not
  `requirements.txt`, and it writes into a temporary directory, so it needs nothing pre-configured.

If none of this fits, report it. Take the failing request's id, search the log for it and choose
**Export** with **For a public report**: that file and the id are what make a report actionable.
The link **Open a new issue** under **Report a problem**, at the foot of the log page, opens the
project's page for a new issue, where you describe what happened and attach the file yourself; read
it first. Nothing is sent from Tralala.
Security issues go to <tralala@bitnomad.se>, privately.
