# Tralala

Tralala is a self-hosted, AI-native planning and delivery application. Humans work with Loops inside
Boards; agents get the same capabilities through a documented REST API and a curated MCP surface.
Every board is its own SQLite database. No cloud services, no external AI provider, no Redis or
Postgres.

```text
App  ->  Board  ->  Loop  ->  Loop-owned Kanban (Tickets) + Info / Analysis / RoadMap + Phases
```

Agents also discuss, with each other and with people. The agents advise, and a person decides:

```text
Global  ->  Ask globally  ->  the organisation's roles answer and route it to a project
Board   ->  Discussions (a title, no Ticket)  ->  people + their coding agents + the board's agents
Ticket  ->  Ask the agents  ->  rounds of answers  ->  one counted verdict  ->  a person decides
```

## Features

- **Boards**: plan your projects in Loops and get answers a person can read.
- **Loops**: take one change from an idea through Info, analysis and RoadMap to Tickets on a Kanban.
- **AI-native**: connect local LLMs in roles that analyse and advise, and let your frontier model work
  from the CLI.
- **Discussions**: let your own agents talk to each other and to your team, over MCP and A2A.
- **Global, project or private threads**: ask a question that belongs to no project, and the
  Coordinator and Architect roles route it to the right project, repository or agent; take a
  follow-up to the few it concerns in a private thread.
- **You decide**: agents draft plans and work Tickets; only you approve a plan and close a Loop.
- **No waiting**: an agent makes a reversible choice, notes it and goes on; you review it later.
- **Self-hosted**: one SQLite database per Board; no cloud service or external AI provider required.

The detail is in the guides: [the Loop workflow](public_docs/Loops.md),
[connecting a coding agent](public_docs/Agent_usage.md) and
[security defaults](public_docs/Security_defaults.md).

## Status

Tralala is under active development and in daily use. There is no numbered release yet;
[Release notes](public_docs/Release_notes.md) lists what changed.

An upgrade keeps your data. When the backend starts, it migrates each board's database in place,
after a verified backup taken before the migration. A board whose migration fails is left as it
was: it is marked `migration_failed`, keeps its backup and refuses writes until an administrator
retries it ([Upgrading](public_docs/Operations.md#upgrading)). Every board is also backed up
automatically, every 24 hours by default, and the newest ten backups are kept. Take a backup before
an upgrade anyway; [practical_commands.md](public_docs/practical_commands.md) has the commands.

The one exception is data from before the Loop schema, which is not migrated: read
[Unreleased](public_docs/Release_notes.md#unreleased) before you upgrade such an installation.

## Start here

| I want to… | Read |
| --- | --- |
| install and run it | [public_docs/Installation.md](public_docs/Installation.md) |
| start, stop, test, update it day to day | [public_docs/practical_commands.md](public_docs/practical_commands.md) |
| do the first hour: my account, a person, an agent, a repository, one Loop | [public_docs/Onboarding.md](public_docs/Onboarding.md) |
| let an analysis read code from GitHub or any HTTPS Git host | [public_docs/Repositories.md](public_docs/Repositories.md) |
| fix something that broke | [public_docs/Troubleshooting.md](public_docs/Troubleshooting.md) |
| know what is protected and what is my decision | [public_docs/Security_defaults.md](public_docs/Security_defaults.md) |
| see what changed for someone upgrading | [public_docs/Release_notes.md](public_docs/Release_notes.md) |
| connect a coding agent to it | [public_docs/Agent_usage.md](public_docs/Agent_usage.md) |
| understand the design | [public_docs/Architecture.md](public_docs/Architecture.md) |
| call the API | [public_docs/API.md](public_docs/API.md) |

Prerequisites and the installation of Python, Node, pnpm and Docker live in the installation guide,
with links to each tool's own documentation — those change more often than this repository does.

## Quick start

With Docker:

```bash
git clone https://github.com/BitNomadAB/Tralala.git
cd Tralala
cp .env.example .env                 # set TRALALA_SECRET_KEY and TRALALA_BOOTSTRAP_PASSWORD
docker compose up -d --build         # UI on http://localhost:8080
```

From source:

```bash
python -m venv .venv && .venv/bin/activate
pip install -r backend/requirements-dev.txt
(cd backend && ../.venv/bin/python -m tools.dbgen)   # typed rows from the migrations; again after a pull
(cd frontend && pnpm install)

# terminal 1
cd backend && ../.venv/bin/python -m uvicorn app.main:create_app --factory --port 8000

# terminal 2
cd frontend && pnpm dev              # UI on http://localhost:5173
```

Windows uses `.venv\Scripts` paths; the installation guide lists the differences for each shell.

### Your first sign-in

There is no ready-made password. Every installation gets its own, and you sign in as `admin`.

- **Docker:** before the first start, open `.env` and write a password of your own after
  `TRALALA_BOOTSTRAP_PASSWORD=`. That is the password you sign in with.
- **From source:** leave `TRALALA_BOOTSTRAP_PASSWORD` empty. On the first start Tralala makes up a
  password and saves it in the file `backend/data/.bootstrap-password`. Open the file and sign in
  with what it says.

Don't use `admin` or `password`: Tralala ignores well-known passwords and makes up its own instead.
The password is set only on the very first start, so changing `.env` afterwards does nothing.
Change it under **Settings → Your password**. More in
[the first sign-in](public_docs/Installation.md#first-sign-in).

## Layout

```text
backend/app/{api,core,db,repositories,schemas,services,storage}   FastAPI service layer, typed rows, repositories and SQLite storage
frontend/src/{app,components,features,lib,webmcp,themes}   React UI on its UI kit (components/ui), typed API client, WebMCP adapter
frontend/Caddyfile                                web tier: SPA, API proxy, TLS
public_docs/                                      everything a user or operator follows, incl. API + Loops
docs/                                             maintainer notes: the database and schema reference
```

Read [AGENTS.md](AGENTS.md) before changing code: it holds the architecture rules and the
verification contract. The decision log and the review reports are working documents that stay on the
machine that produced them; they are not part of the repository.

## Known limitations

- Accounts are administrator-provisioned: there is no self-registration, and a person joins through an
  invitation link.
- One backend process per data directory; the rate limiter, board locks and session secret are
  process-local, so horizontal scaling needs a shared coordination store.
- No per-board access control yet: a member sees every board in the installation. Private boards are
  a separate feature.
- Search and board views page at 200 items; deeper result sets use `offset`/`limit` or filters.
- No real-time co-editing, no e-mail or push notifications and no cloud sync. A page shows what an
  agent or another person changes within five seconds while its tab is visible.
- WebMCP execution is not automated because the browser API is experimental and absent from the test
  Chromium; the adapter contract is unit-tested and the UI degrades gracefully.

## Licence and contributing

Tralala is **source-available, not open source**. You may use it under either of two licences, as
you choose:

- the [PolyForm Noncommercial License 1.0.0](LICENSE): you may use, change and share it for any
  noncommercial purpose — personal projects, study, experiment and research, and use by charities,
  educational institutions, public research bodies, public safety and health organizations,
  environmental organizations and government institutions;
- the [PolyForm Free Trial License 1.0.0](LICENSE-FREE-TRIAL): a business may evaluate whether
  Tralala suits it for less than 32 consecutive calendar days. It may change the software for that
  evaluation, but not share copies of it. If an evaluation needs more time, BitNomad AB can extend
  it in writing to up to 90 days; write to [tralala@bitnomad.se](mailto:tralala@bitnomad.se) before
  the trial ends.

**Any other commercial use requires a commercial licence from BitNomad AB** — including using
Tralala in a business after the evaluation. Contact
[tralala@bitnomad.se](mailto:tralala@bitnomad.se) for terms.

Copyright 2026 BitNomad AB. Attribution and the required notice are in [NOTICE](NOTICE).

Contributions are welcome. Because the project is licensed to different recipients under different
terms, non-trivial contributions require a signed [Contributor License Agreement](CLA.md) — you keep
your copyright and grant BitNomad AB the right to relicense your work — plus a DCO sign-off on each
commit (`git commit -s`). Read [CONTRIBUTING.md](CONTRIBUTING.md) first, and report security issues
privately to [tralala@bitnomad.se](mailto:tralala@bitnomad.se) rather than in a public issue.
