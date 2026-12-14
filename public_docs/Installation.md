# Installing Tralala

Everyone installs Tralala with Docker, on Windows, macOS and Linux alike. Docker runs two
containers on your machine, one backend (FastAPI + SQLite) and one web tier (Caddy serving the
built React app and proxying the API), and you open Tralala in your browser. The commands on this
page are the same on every system unless a line says otherwise.

Running Tralala from its source code is for developing Tralala itself; it is described last, in
[For development](#for-development).

- Once it runs: [Onboarding](Onboarding.md) for the first hour, and
  [Practical commands](practical_commands.md) for start/stop, database checks and updates.
- Something failing: [Troubleshooting](Troubleshooting.md).
- Before you expose it: [Security defaults](Security_defaults.md).

## What you need

Install Docker and Git with their own official guides, because those change more often than this
document:

| System | What to install | Official install guide |
| --- | --- | --- |
| Windows 10 or 11 | Docker Desktop, with the WSL 2 backend it offers when it installs | <https://docs.docker.com/desktop/setup/install/windows-install/> |
| macOS | Docker Desktop | <https://docs.docker.com/desktop/setup/install/mac-install/> |
| Linux | Docker Engine with the Compose plugin (Docker Desktop for Linux works too) | <https://docs.docker.com/engine/install/> and <https://docs.docker.com/compose/install/linux/> |
| Every system | Git, to download Tralala and later its updates | <https://git-scm.com/downloads> |

Without Git you can download the repository as a zip from its page and unpack it; an upgrade then
means downloading it again. Check that Docker is ready with `docker compose version`, which prints
the version of the Compose plugin. On Windows and macOS, Docker Desktop must be running.

Python, Node.js and pnpm are not needed to run Tralala: the images bring what they use. They are
needed only for [development](#for-development).

## Install with Docker

```bash
git clone https://github.com/BitNomadAB/Tralala.git
cd Tralala
cp .env.example .env
```

The same three lines work in PowerShell, in Git Bash and in a macOS or Linux terminal. Edit `.env`
and set at least:

```ini
TRALALA_SECRET_KEY=<a long random value>
TRALALA_BOOTSTRAP_PASSWORD=<your own strong password>
```

A long random value for `TRALALA_SECRET_KEY` (64 hexadecimal characters) comes from one command.
On macOS and Linux:

```bash
openssl rand -hex 32
```

On Windows, in PowerShell (Windows PowerShell 5.1 or PowerShell 7, no extra tool needed):

```powershell
$bytes = New-Object byte[] 32; [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes); -join ($bytes | ForEach-Object { $_.ToString('x2') })
```

`TRALALA_SECRET_KEY` signs sessions and seals provider keys. Keep it stable: changing it invalidates
sessions and requires `TRALALA_PREVIOUS_SECRET_KEY` for one start so stored keys can be re-sealed.
`docker compose` refuses to start without an explicit `TRALALA_BOOTSTRAP_PASSWORD`, because shipping
a documented default is exactly what we removed.

```bash
docker compose up -d --build
docker compose ps          # backend and frontend should both be "healthy"
```

The UI is at <http://localhost:8080>; <http://localhost:8080/api/v1/health> answers
`{"success": true, "data": {"status": "ok"}, ...}` once the backend is up. Two containers run:

| Container | Job |
| --- | --- |
| `backend` | FastAPI, the SQLite databases, the backup scheduler |
| `frontend` | Caddy: serves the built SPA and the licence files, proxies `/api`, `/docs`, `/openapi.json`, `/mcp`, `/llms.txt` and `/llms/*`, and `/.well-known/*`, `/robots.txt`, `/authorize`, `/token` and `/register`, so a probe for OAuth metadata or for `robots.txt` gets a `404`, not the shell |

Volumes, so `docker compose down` keeps your work and `docker compose down -v` removes it:

| Volume | Contents |
| --- | --- |
| `tralala-data` | `registry.sqlite`, every board database, its files, backups |
| `tralala-caddy-data` | TLS certificates and ACME state |
| `tralala-caddy-config` | Caddy's autosaved configuration |

### Building the images

Both images are built with the repository root as their build context, so each can carry the
licence files. `docker-compose.yml` names the context (`.`) and the Dockerfile
(`backend/Dockerfile`, `frontend/Dockerfile`), and `.dockerignore` at the root keeps the context to
what the images use, so `docker compose build` and `docker compose up -d --build` need nothing new.
To build an image by hand, run `docker build` from the repository root and name the Dockerfile:

```bash
docker build -f backend/Dockerfile -t tralala-backend .
docker build -f frontend/Dockerfile -t tralala-web .
```

`docker build ./backend` or `./frontend` no longer works. An override file of your own that sets
`build.context` for a service must set the same context and Dockerfile; one that leaves `build`
alone needs no change.

### The notice and the licences

Every image carries `NOTICE`, `LICENSE` and `LICENSE-FREE-TRIAL` in `/licenses/`. The web tier
serves them as plain text at `/licenses/NOTICE`, `/licenses/LICENSE` and
`/licenses/LICENSE-FREE-TRIAL`, for example <http://localhost:8080/licenses/NOTICE>.

### The build stamp

An image you build yourself says which version it runs only when you stamp it. The stamp is the
commit and its date, `2334d0f1a2b3 2026-12-03`, and names nothing else. It shows on the log page
under **Settings**, at the top of every exported log file and in the backend's `startup` line, so a
fault report says which version it is about. Build with it from the checkout:

```bash
TRALALA_BUILD="$(git log -1 --format='%h %cs')" docker compose up -d --build
```

In PowerShell, set the variable for the session first:

```powershell
$env:TRALALA_BUILD = git log -1 --format='%h %cs'
docker compose up -d --build
```

or, building the backend image by hand:

```bash
docker build --build-arg TRALALA_BUILD="$(git log -1 --format='%h %cs')" \
  -f backend/Dockerfile -t tralala-backend .
```

Without it the build is `unknown`, and Tralala works the same. The stamp is a build argument, read
from the environment variable `TRALALA_BUILD` at start, so set it in the shell for the build rather
than in `.env`, where it would stay behind after the next `git pull`. A stamp that is not a commit
(7 to 40 hexadecimal characters), one space and a date (`YYYY-MM-DD`) never stops the backend: the
build is then `unknown`, and the start logs the warning `build_stamp_refused`. From source, set
`TRALALA_BUILD` the same way before you start the backend, or leave it out.

### TLS

TLS is configuration in the web container, not a second service. `TRALALA_SITE_ADDRESS` decides:

| Value | Behaviour |
| --- | --- |
| `:80` (default) | Plain HTTP. Right behind Tailscale Serve, a load balancer or another TLS terminator. |
| `tralala.example.com` | Automatic HTTPS: a public CA for a public name, Caddy's own local CA for a private one. Publish 443 (`TRALALA_HTTPS_PORT=443`) and leave 80 reachable for the ACME challenge and the redirect. |

Set `TRALALA_COOKIE_SECURE=true` once the site is served over HTTPS, and `TRALALA_PUBLIC_URL` to
the address people open it at, for example `https://tralala.example.com`. Keep
`TRALALA_TRUST_PROXY_HEADERS=true` (the compose default): Caddy is the only caller of the backend, so
trusting its `X-Forwarded-For` is what keeps the sign-in throttle keyed on the real client rather
than on the proxy. When another proxy terminates TLS in front of Caddy, also set
`TRALALA_TRUSTED_PROXIES` to that proxy's address, as
[Security defaults](Security_defaults.md#client-addresses-behind-a-proxy) explains.

`TRALALA_PUBLIC_URL` is what a link to a decision that waits for a person, such as an approval or a
wait to clear, is built on, so the link opens that place directly. Left empty, the link is a path
inside Tralala (`/boards/...`) without the host name. The server never takes the address from a
request's `Host` or `X-Forwarded-*` headers, and it refuses to start with a value that is not an
`http` or `https` address with a host name, or that carries a user name, a password, a query or a
fragment; a trailing slash is dropped.

### Deciding in the editor

`TRALALA_EDITOR_DECISIONS` is off (`false`) unless you turn it on. While it is off, every decision
a coding agent asks its person for (approving an analysis or a RoadMap, clearing a wait,
confirming a Ticket) is taken by that person, signed in to Tralala, and no key can be given the
right to take it in the editor. To turn it on in a Docker installation, set it in `.env`:

```ini
TRALALA_EDITOR_DECISIONS=true
```

and recreate the backend, which reads its environment only when it starts:

```bash
docker compose up -d backend
docker compose exec backend env | grep TRALALA_EDITOR_DECISIONS   # TRALALA_EDITOR_DECISIONS=true
```

From source, set the same line in `backend/.env` and restart the backend. Turning it on changes no
key by itself: it makes **Decide in the editor** available on new keys and when
administrators edit their own keys under **Settings**, and `/meta` reports `editor_decisions: true`. Read
[Security defaults](Security_defaults.md#deciding-in-the-editor) first: anyone who holds a key
with that right can then decide in its owner's name. Setting it back to `false` makes every such
decision a signed-in person's again; the keys that hold the right keep it, and it opens nothing
while the setting is off.

### Behind Tailscale

The simplest private setup keeps plain HTTP inside the tailnet and lets Tailscale terminate TLS:

```bash
docker compose up -d --build
sudo tailscale serve --bg 8080      # https://<host>.<tailnet>.ts.net -> 127.0.0.1:8080
tailscale serve status
```

`sudo` is for Linux and macOS; on Windows, run the same command without it.

Then verify the three surfaces through the tunnel, because they take different paths:

```bash
curl -s -o /dev/null -w "%{http_code}\n" https://<host>.<tailnet>.ts.net/
curl -s https://<host>.<tailnet>.ts.net/llms.txt | head -3     # plain text, not the SPA shell
curl -s -o /dev/null -w "%{http_code}\n" -X POST \
  -H "Content-Type: application/json" -H "Authorization: Bearer <key>" \
  -H "Accept: application/json, text/event-stream" \
  -H "MCP-Protocol-Version: 2026-07-28" -H "Mcp-Method: tools/list" \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/list","params":{"_meta":{"io.modelcontextprotocol/protocolVersion":"2026-07-28","io.modelcontextprotocol/clientCapabilities":{}}}}' \
  https://<host>.<tailnet>.ts.net/mcp
```

The first and the last print `200`. `/mcp` speaks MCP revisions 2026-07-28 and 2025-06-18 on the
same address; this request asks in 2026-07-28, so it carries that version in its `_meta` and in
its headers, and with a wrong key it answers `401`. [Agent usage](Agent_usage.md#2-connect) shows
the same request in 2025-06-18, which coding agents can connect and how.

### Reaching a model that runs on the host

Tralala calls a model from its backend container, and inside that container `127.0.0.1` is the
container itself, not your machine. A model server on `127.0.0.1` therefore answers a connection
test with "Could not reach the endpoint (ConnectError)", and the test adds which address to use
instead. The Compose file maps `host.docker.internal` to the host (`extra_hosts`), and the
**Ollama (local)** and **llama.cpp / vLLM (local)** presets start from it.

| Where the model runs | API base URL in the agent form | What the model server needs |
| --- | --- | --- |
| On the same machine as Tralala | `http://host.docker.internal:11434/v1` (Ollama) or `http://host.docker.internal:8080/v1` (llama.cpp, vLLM) | Listen on all interfaces (`OLLAMA_HOST=0.0.0.0`, `--host 0.0.0.0`), or at least on the Docker bridge; a server bound to `127.0.0.1` only is not reachable from a container. |
| On another machine on your network | `http://192.168.1.20:8080/v1` (that machine's LAN address) | Listen on its LAN address and let the port through its firewall. |
| Behind a gateway that wants a key | The gateway's address, for example `https://llm.example.com/v1` | Untick **This endpoint needs no key** and paste the gateway's key. |

Private addresses are allowed by default (`TRALALA_AGENTS_ALLOW_PRIVATE_ENDPOINTS`). Use `http://`
for a server without TLS: `https://` against a plain HTTP port fails the handshake, and the
connection test says the endpoint speaks plain HTTP. When Tralala runs from source instead of in
Docker, `127.0.0.1` is your machine again and the presets' host name does not resolve: use
`http://127.0.0.1:<port>/v1`.

The connection test leaves sampling, thinking and maximum answer length to the provider,
just as an agent with blank generation settings does. Its brief schema and tool requests each
keep the test's own 30-second timeout. A reasoning model needs room to think before its answer;
a tiny output limit can fail the test even though the model supports schemas and tools.

### How much a generation sends the model

`TRALALA_GENERATION_CONTEXT_CHARS` (default 400 000 characters, about 100 k tokens) is what one
analysis or RoadMap run sends: the Loop's documents first, then the repository snapshot cut to what
remains. With several repositories each gets an even share of what is left, and what one does not use
carries over to the next. When the documents leave less than 20 000 characters, the previous AI drafts
are sent without their content so the code fits; the Info is always sent whole. Raise the value for a
model with a larger context window, lower it for a small one. The run shows what it sent: "based on
`<repository>` @ `<commit>`, N files, M KB".

An agent whose connection test found tool calling gets no snapshot: the model reads the repositories
itself with three read-only tools, as often as it needs, and the whole conversation stays under
`TRALALA_GENERATION_CONTEXT_CHARS` (the oldest tool answers are set aside first; the model can read
them again). Three more settings bound such a run:

| Variable | Default | What it does |
| --- | --- | --- |
| `TRALALA_GENERATION_TOOL_STEPS` | `60` | The tool calls one run answers; then the model is asked for its answer from what it has read |
| `TRALALA_GENERATION_TOOL_RESULT_CHARS` | `60000` | The characters of one tool answer; a longer file comes in parts |
| `TRALALA_REPOSITORY_ARCHIVE_MAX_BYTES` | `134217728` (128 MiB) | The largest repository archive a run downloads from GitHub or a mirror writes, held in memory while the run reads it; it applies to the snapshot too |

Such a run makes several provider calls instead of one, so it takes longer and, on a hosted provider,
costs more. [Repositories.md](Repositories.md#how-a-run-reads-the-code) has the tools, the limits and
the run's steps.

## First sign-in

There is no shared password. On the first start the backend creates the administrator account
`admin` (or the name in `TRALALA_BOOTSTRAP_USERNAME`). With Docker, you sign in with **the password
you wrote in `.env`** as `TRALALA_BOOTSTRAP_PASSWORD` before that start. Docker refuses to start
without one, and no password file is written.

Tralala makes up a password of its own only when the value in `.env` is a well-known placeholder
(`admin`, `password`, `change-me`, `changeme` or `tralala-dev-1`, in any case), so that a published
password never opens an installation. It then writes the generated password to
`/data/.bootstrap-password` inside the backend container, with owner-only permissions. Show it with:

```bash
docker compose exec backend cat /data/.bootstrap-password
```

The password is set only while no account exists, so changing `.env` later changes nothing. Sign in,
then change the password under **Settings → Your password**; that also deletes the generated file
if there is one. A password change revokes every session, including your own. Running from source
works differently: [First sign-in from source](#first-sign-in-from-source).

To bring other people in, create the account under **Settings → Users** and hand over the
**invitation link** (`/enrol?token=…`) once. Tralala sends no e-mail. Details and the rules around
keys: [Security defaults](Security_defaults.md).

## Upgrading

```bash
git pull
TRALALA_BUILD="$(git log -1 --format='%h %cs')" docker compose up -d --build
```

In PowerShell:

```powershell
git pull
$env:TRALALA_BUILD = git log -1 --format='%h %cs'
docker compose up -d --build
```

Setting `TRALALA_BUILD` stamps the new images with their version, as
[The build stamp](#the-build-stamp) explains.

Schema migrations run at startup before requests are served, each board is snapshotted first, and a
board that fails is marked `migration_failed` with an admin retry endpoint. There is no ad-hoc DDL
and no manual migration step; schema changes are Alembic revisions. The workflow itself is in
[Loops.md](Loops.md).

Revision `0008_loops` is a structural redesign: a populated pre-Loop database is refused rather than
converted. [Release notes](Release_notes.md#unreleased) say what that means for an older
installation.

Rolling an upgrade back with the pre-migration snapshots is described in
[Operations.md](Operations.md#rolling-back).

## Where the data lives

With Docker, `<data>` below is `/data` inside the backend container: the volume `tralala-data`, or
the folder on your machine that `TRALALA_DATA_PATH` names. `docker compose exec backend ls /data`
shows it. From source it is `TRALALA_DATA_DIR`.

| Path | Contents |
| --- | --- |
| `<data>/registry.sqlite` | board metadata, board templates, role templates, actors, credentials |
| `<data>/boards/<uuid>/board.sqlite` | one database per board (schema revision in `alembic_version`) |
| `<data>/boards/<uuid>/attachments/` | uploaded files, named by attachment id |
| `<data>/backups/<board>/` | snapshots; each `backup-<UTC>.sqlite` may have a `-attachments.zip` partner |
| `<data>/exports/` | reserved for generated exports |
| `<data>/.session-secret` | generated session secret when `TRALALA_SECRET_KEY` is unset |
| `<data>/.bootstrap-password` | generated first-administrator password; deleted when that account changes its password |
| `<data>/.process.lock` | OS file lock proving one backend process owns this directory |

A board is its directory: deleting a board removes its database and its files together, duplicating
it copies both, and a backup is the database plus its files.

Keeping a server install running (start on boot, the data directory on a disk of your choice,
backups and restoring a board, upgrading and rolling back, disk housekeeping, outbound connections,
trusting a private certificate) is in [Operations.md](Operations.md).

Read [Architecture.md](Architecture.md) for how the pieces fit together, and
[Onboarding.md](Onboarding.md) for what to do in the first hour.

## For development

This section is for working on Tralala's own code: changing it, running its test suites, or
working offline. It runs the backend and the frontend as two processes on your machine, without
Docker. To use Tralala, install it [with Docker](#install-with-docker) instead. The commands below
are the same on Windows, macOS and Linux apart from the shell syntax noted in
[Shell differences](#shell-differences).

### What development needs

Install these with their own official guides, because those change more often than this document:

| Component | Version | Official install guide |
| --- | --- | --- |
| Python | 3.13 (3.13 and 3.14 are tested; 3.13 is the version of record) | <https://www.python.org/downloads/> |
| Node.js | 22 LTS or newer | <https://nodejs.org/en/download> |
| pnpm | the version in `frontend/package.json` (`packageManager`) | <https://pnpm.io/installation> |
| Git | recent | <https://git-scm.com/downloads> |

`backend/pyproject.toml` accepts Python `>=3.13,<3.15`. Use **3.13** unless you have a reason not
to: it is what the container image runs, so the container and a local venv then behave
identically. On Ubuntu 24.04 the system interpreter is older than 3.13, so install one first, for
example with `uv python install 3.13` or the deadsnakes PPA, and create the venv with that
interpreter. The shortest route to the pinned pnpm is `corepack enable`; on Windows that may need
an elevated shell.

The interpreter's SQLite must be 3.37.0 or newer, because new tables are created `STRICT`; check it
with `python -c "import sqlite3; print(sqlite3.sqlite_version)"`. The backend build stops with a
message on an older one. On Linux this is the system library, which Ubuntu 22.04 and newer provide.

```bash
git clone https://github.com/BitNomadAB/Tralala.git
cd Tralala
```

### 1. Backend

```bash
python -m venv .venv
source .venv/bin/activate            # Windows: .\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r backend/requirements-dev.txt
```

Activation is optional: without it, call `.venv/bin/python` (macOS/Linux) or
`.\.venv\Scripts\python.exe` (Windows) explicitly. That is what `AGENTS.md` and the commands in this
documentation assume.

### 2. Frontend

```bash
cd frontend
pnpm install
cd ..
```

### 3. Configure the backend

Create `backend/.env` (gitignored). The values below are the ones that matter for a local install:

```ini
TRALALA_DATA_DIR=../data
TRALALA_BOOTSTRAP_USERNAME=admin
# Leave empty: a generated administrator password lands in <data>/.bootstrap-password
TRALALA_BOOTSTRAP_PASSWORD=
```

- `TRALALA_DATA_DIR` resolves from the working directory (`backend/`), so `../data` keeps the SQLite
  files at the repository root. The default is `backend/data`.
- `TRALALA_SECRET_KEY` is optional locally: without it a per-install secret is generated at
  `<data>/.session-secret`.
- Every setting is listed in [`.env.example`](../.env.example).

### 4. Generate the database rows

The backend's typed database rows are generated from the schema migrations, not stored in the
repository. Generate them once, and again whenever an update brings a new migration:

```bash
cd backend
../.venv/bin/python -m tools.dbgen
cd ..
```

It checks the migrations, writes `backend/app/db/generated/` and checks every SQL statement against
the schema; a second run with nothing changed finishes at once. Without it the backend stops at
start with "The generated database rows are missing: run python -m tools.dbgen". The container
image runs it during `docker compose up --build`.

### 5. Run both processes

```bash
# terminal 1
cd backend
../.venv/bin/python -m uvicorn app.main:create_app --factory --host 127.0.0.1 --port 8000 --reload

# terminal 2
cd frontend
pnpm dev
```

The backend log shows the registry migration, the board migration batch and
`Application startup complete.`. Vite serves <http://localhost:5173> and proxies `/api`, `/docs`,
`/openapi.json`, `/mcp`, `/llms.txt` and `/llms` to the backend, so the browser only needs the one
address.
It also proxies `/.well-known`, `/robots.txt`, `/authorize`, `/token` and `/register`, as Caddy
does, so a probe for OAuth metadata or for `robots.txt` gets the backend's `404`, not the shell.

### First sign-in from source

With `TRALALA_BOOTSTRAP_PASSWORD` left empty in `backend/.env`, the first start makes up the
administrator's password and writes it to `<data>/.bootstrap-password`. With the `backend/.env`
above, read it from the repository root:

```bash
cat data/.bootstrap-password    # Windows: Get-Content data\.bootstrap-password
```

Sign in as `admin` with it and change it under **Settings → Your password**, which deletes the
file.

### Shell differences

| Task | Windows (PowerShell) | macOS / Linux |
| --- | --- | --- |
| Activate the venv | `.\.venv\Scripts\Activate.ps1` | `source .venv/bin/activate` |
| Run the interpreter | `.\.venv\Scripts\python.exe` | `.venv/bin/python` |
| Set a variable for one command | `$env:VITE_API_PROXY = "http://127.0.0.1:8010"` | `VITE_API_PROXY=http://127.0.0.1:8010` |
| Allow local scripts once | `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass` | not applicable |

### Upgrading from source

```bash
git pull
pip install -r backend/requirements-dev.txt    # backend dependencies
(cd backend && ../.venv/bin/python -m tools.dbgen)  # rows for any new migration
cd frontend && pnpm install && cd ..           # frontend dependencies
```

Revision `0008_loops` refuses a populated pre-Loop database rather than converting it. For a
throwaway development install, reset explicitly and deliberately:

```bash
cd backend
../.venv/bin/python -m app.dev_reset            # names the data directory and what it will erase
../.venv/bin/python -m app.dev_reset --confirm  # erases boards, backups and the registry
```

The session secret is kept, and the next start recreates a clean schema.

### Verify the installation

```bash
curl -s http://127.0.0.1:8000/api/v1/health        # {"success": true, "data": {"status": "ok"}}
```

Run what the CI workflow runs. The workflow starts only when a person starts it, never on a push
or a pull request, so this local run is the check before a merge:

```bash
cd backend
../.venv/bin/python -m tools.dbgen                       # migrations, rows, SQL (always first)
../.venv/bin/python -m ruff check app tests migrations tools
../.venv/bin/python -m pyright                           # types
../.venv/bin/python -m pytest                            # unit tests
../.venv/bin/python -m pytest tests/infrastructure       # the small SQLite suite
cd ../frontend
pnpm typecheck
pnpm lint           # Prettier check, then ESLint with zero warnings (`pnpm format` fixes layout)
pnpm test
pnpm build          # also runs typecheck, ESLint and the client build guard
pnpm lint:md        # Markdown lint on the documentation
pnpm test:e2e       # the browser journeys against an isolated stack
```

`pnpm test:e2e` starts its own backend on `:8077` with `frontend/e2e/.data` and Vite on `:5273`, from
an empty data directory every run (`E2E_KEEP_DATA=1` keeps it). It runs the Playwright that
`pnpm install` installed (a development dependency) and only downloads Chromium when no browser
build is present (`PLAYWRIGHT_CLI=<path to cli.js>` overrides).
