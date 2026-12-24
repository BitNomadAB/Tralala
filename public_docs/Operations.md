# Running Tralala

The operator's checklist for a Docker install on your own machine or a private server: starting on
boot, where the data lives, backups and restoring a board, the installation's own log, upgrading,
rolling back, keeping the disk in check, which connections leave the machine, and trusting the
certificate of a private name.
[Installation.md](Installation.md) gets you to a running stack; this page keeps it running.

Commands below run from the directory that holds `docker-compose.yml`. API calls use a token with the
scope named in [API.md](API.md), created under **Settings → New access key**:

```bash
export TRALALA=https://tralala.example.com/api/v1
export TOKEN=<an API token>
```

## Start on boot

Both containers are `restart: unless-stopped`, so they come back whenever Docker does. Make sure
Docker itself starts with the machine:

- Linux: `sudo systemctl enable --now docker`
- Windows and macOS: Docker Desktop → Settings → General → **Start Docker Desktop when you sign in**

A container you stopped with `docker compose stop` stays stopped until you start it again.

## Where the data lives

Everything Tralala stores is in one directory, `/data` inside the backend container: the registry,
one database per board with its files, the backups, and the repository cache. By default that is the
named volume `tralala-data`. To keep it on a disk of your choice, set `TRALALA_DATA_PATH` in `.env`
to a directory on the host, which then becomes a bind mount:

```ini
TRALALA_DATA_PATH=/srv/tralala/data
```

The backend runs as the unprivileged user with uid 10001, so that user must own the directory:

```bash
sudo mkdir -p /srv/tralala/data
sudo chown -R 10001:10001 /srv/tralala/data
docker compose up -d
```

To move an existing install from the named volume to that directory, stop the stack, copy the volume
out and start again:

```bash
docker compose down
docker run --rm -v tralala-data:/from -v /srv/tralala/data:/to alpine sh -c "cp -a /from/. /to/"
sudo chown -R 10001:10001 /srv/tralala/data
docker compose up -d            # with TRALALA_DATA_PATH set in .env
```

The layout inside the directory is in [Installation.md](Installation.md#where-the-data-lives).

## Backups

The backend snapshots every board on a schedule with SQLite's online backup API, so a snapshot is a
complete, consistent database even while people work:

| Setting | Default | Meaning |
| --- | --- | --- |
| `TRALALA_BACKUP_INTERVAL_HOURS` | `24` | Hours between scheduled snapshots of each board |
| `TRALALA_BACKUP_KEEP` | `10` | Snapshots kept per board; the oldest go first |

Snapshots live in `<data>/backups/<board id>/` as `backup-<UTC time>.sqlite`, with a
`-attachments.zip` partner holding the board's files. A migration adds
`backup-<UTC time>-pre-migration.sqlite` before it changes a board's schema, and the registry gets the
same under `<data>/backups/registry/`.

Take a snapshot of one board now (`boards:write`), and list what exists (`boards:admin`, an
administrator's key):

```bash
curl -s -X POST -H "Authorization: Bearer $TOKEN" "$TRALALA/boards/<board id>/backups"
curl -s -H "Authorization: Bearer $TOKEN" "$TRALALA/boards/<board id>/backups"
```

To keep copies off the machine, copy `<data>/backups/` (each file is complete when it appears under
its name; one still being written ends in `.partial` and is ignored, so leave it out) and the
registry snapshots in it. Do not copy the live `*.sqlite` files of a running stack: a copy taken
mid-write may not open.

## Restoring a board from a backup

An administrator token (`boards:admin`) restores one board without touching any other:

```bash
curl -s -X POST -H "Authorization: Bearer $TOKEN" \
  "$TRALALA/boards/<board id>/backups/<backup name>/restore"
```

The snapshot is checked before anything changes (read only, integrity, schema), then the database and
its files are replaced and checked once more; the answer reports what was restored. Work done on the
board after the snapshot was taken is gone, so take a fresh snapshot first if you may want it back.

## The installation's log

The backend keeps its own log in the registry, a row for each line it logs, and a signed-in
administrator reads it under **Settings → Log**. What a row holds and never holds, and who answers
for it, is in [Security defaults](Security_defaults.md#the-installations-log). The log cleans itself
at start and then every hour:

| Setting | Default | Meaning |
| --- | --- | --- |
| `TRALALA_LOG_KEEP_DAYS` | `90` | Days a row is kept, until an administrator sets another number on the log page (1 to 3650); that number then applies |
| `TRALALA_LOG_MAX_ROWS` | `1000000` | The most rows kept; the oldest go first. `0` switches this ceiling off |
| `TRALALA_BUILD` | `unknown` | The build stamp, `<commit> <YYYY-MM-DD>`, set when the image is built ([Installation](Installation.md#the-build-stamp)); the log page, every exported file and every AI output name it |

A small installation writes about ten thousand rows a day, so the ceiling is roughly three months of
them. The rows live in `registry.sqlite`, so a pre-migration snapshot of the registry holds the rows
it had when it was taken; delete old snapshots when you no longer need them. Nothing in the log is
sent anywhere: an export is a file the administrator downloads.

## Upgrading

```bash
git pull                         # or unpack the new release in place of the old one
TRALALA_BUILD="$(git log -1 --format='%h %cs')" docker compose up -d --build
docker compose ps                # backend and frontend "healthy"
```

### Scripted upgrades and full snapshots

For unattended or repeatable upgrades on Linux, macOS or Windows (Git Bash), use
`scripts/tralala-ops.sh` with a local configuration file copied from
`scripts/tralala-ops.env.example` (kept outside Git, never containing secrets):

```bash
TRALALA_OPS_CONFIG=/path/to/tralala-ops.env bash scripts/tralala-ops.sh deploy
TRALALA_OPS_CONFIG=/path/to/tralala-ops.env bash scripts/tralala-ops.sh backup
TRALALA_OPS_CONFIG=/path/to/tralala-ops.env bash scripts/tralala-ops.sh restore-verify
TRALALA_OPS_CONFIG=/path/to/tralala-ops.env bash scripts/tralala-ops.sh check
```

- `deploy` takes an exclusive lock, validates `.env` and free disk space, takes a verified online
  SQLite snapshot of `registry.sqlite` and every board database before touching running containers,
  stages `:next` images with `TRALALA_BUILD`, watches for crash loops and runs smoke checks. On a
  same-schema failure it rolls back automatically and still exits non-zero; when Alembic has
  already advanced the schema it refuses automatic rollback and names the pre-deploy snapshot.
- `backup` snapshots `registry.sqlite` and every board database atomically (`.partial` verified
  with `PRAGMA integrity_check` and `PRAGMA foreign_key_check` before rename) and prunes older
  snapshots beyond `TRALALA_BACKUP_KEEP` (default `3`), protecting any snapshot named in the
  rollback ledger. Run it on a daily schedule (cron, systemd timer or Task Scheduler) alongside
  Tralala's built-in board backup scheduler so `registry.sqlite` is backed up daily too.
- `restore-verify` checks the newest (or named) snapshot read-only without touching live data.
- `rollback [tag]` restores a previous image tag when the schema fingerprint still matches.

`TRALALA_BUILD` stamps the images with the commit and its date, which the log page and every
exported log file then name; without a Git checkout leave it out and the build is `unknown`
([Installation](Installation.md#the-build-stamp)).

The images build from the repository root, which `docker-compose.yml` names; an image built by hand
needs `docker build -f backend/Dockerfile .` (or `frontend/Dockerfile`) from the root
([Installation](Installation.md#building-the-images)).

The data directory is not touched by the upgrade itself. When the backend starts, it applies any new
schema revision to the registry and to every board, each one after a verified pre-migration snapshot.
A board whose migration fails is marked `migration_failed`, keeps its snapshot and refuses writes;
`POST /boards/<board id>/migrate` (`boards:admin`) retries it once the cause is fixed.

## Rolling back

To go back to the previous version after an upgrade that migrated the schema:

1. Stop the stack: `docker compose down`.
2. For the registry and every migrated board, put the pre-migration snapshot in place of the live
   file, keeping the newer file aside:

   ```bash
   cd /srv/tralala/data             # your data directory
   mv registry.sqlite registry.sqlite.after-upgrade
   cp backups/registry/backup-<UTC time>-pre-migration.sqlite registry.sqlite
   mv boards/<board id>/board.sqlite boards/<board id>/board.sqlite.after-upgrade
   cp backups/<board id>/backup-<UTC time>-pre-migration.sqlite boards/<board id>/board.sqlite
   sudo chown -R 10001:10001 .
   ```

   With the named volume, run the same commands inside a helper container:
   `docker run --rm -it -v tralala-data:/data alpine sh`, then `cd /data`.
3. Check out or unpack the previous version and start it: `docker compose up -d --build`.

Anything written between the upgrade and the rollback is in the `*.after-upgrade` files only.

## Disk housekeeping

| What | Where | What to do |
| --- | --- | --- |
| Board snapshots | `<data>/backups/<board id>/` | Kept to `TRALALA_BACKUP_KEEP`; lower it, or delete old pre-migration snapshots once an upgrade has proved itself |
| Repository cache | `<data>/repos/` | Mirrors of the *Git over HTTPS* repositories; a cache only, left out of backups. A mirror goes with its repository or its last board link, and at startup when its repository is gone; *Rebuild mirror* removes one at once. Safe to delete while the stack is stopped: the next run fetches again. See [Repositories.md](Repositories.md) |
| Old images | Docker | `docker image prune` after an upgrade |
| The installation's log | `<data>/registry.sqlite` | Kept to `TRALALA_LOG_KEEP_DAYS` (or the number set on the log page) and `TRALALA_LOG_MAX_ROWS`; lower either to keep less |
| Container logs | Docker | Bound them with Docker's `json-file` options `max-size` and `max-file` in the daemon configuration |

## Outbound connections

Tralala needs none. With a model on your own network and no linked repository it works with no
connection leaving the machine. The backend connects only to:

- the agent endpoints you configure (a model server, a gateway, an A2A agent);
- the hosts of linked repositories: `api.github.com` and `codeload.github.com` for a GitHub
  repository, and the hosts in `TRALALA_REPOSITORY_HOSTS` for a repository read through the mirror.

The web tier reaches out only for a certificate when `TRALALA_SITE_ADDRESS` is a public name (ACME).
There is no telemetry, no update check and no content delivery network: the browser loads everything
from your server. The installation's log and the errors a page reports stay on your server too.

## Trusting the certificate of a private name

For a name that no public certificate authority can check (`tralala.internal`, a name on a closed
network), Caddy issues the certificate from its own local authority, and browsers warn until that
authority is trusted. Copy its root certificate out of the web container:

```bash
docker compose cp frontend:/data/caddy/pki/authorities/local/root.crt ./tralala-root.crt
```

Then trust it on each machine that opens Tralala:

| System | Command |
| --- | --- |
| Windows (as administrator) | `certutil -addstore -f ROOT tralala-root.crt` |
| macOS | `sudo security add-trusted-cert -d -r trustRoot -k /Library/Keychains/System.keychain tralala-root.crt` |
| Debian, Ubuntu | `sudo cp tralala-root.crt /usr/local/share/ca-certificates/ && sudo update-ca-certificates` |
| Firefox | Settings → Privacy & Security → Certificates → View Certificates → Authorities → Import |

The root stays valid for years and survives restarts, because it lives in the `tralala-caddy-data`
volume. Removing that volume creates a new authority, and every machine must trust the new root.
