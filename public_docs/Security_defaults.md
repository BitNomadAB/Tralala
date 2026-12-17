# Security defaults

What Tralala does out of the box, what it refuses to do, and the short list of things only you can
decide. Every claim here is behaviour of this repository, not a promise about your deployment.

## Before you expose it

| Do | Why |
| --- | --- |
| Set `TRALALA_SECRET_KEY` to a long random value and keep it | It signs sessions and seals provider keys. Without it a per-install secret is generated, which is fine locally but invisible in a container that is recreated. |
| Serve over HTTPS and set `TRALALA_COOKIE_SECURE=true` | Otherwise the session cookie can travel in clear text. With the bundled Caddy, set `TRALALA_SITE_ADDRESS` to a hostname. |
| Keep `TRALALA_TRUST_PROXY_HEADERS=true` behind the bundled Caddy, `false` if the backend is directly reachable | It decides whether `X-Forwarded-For` is believed, and therefore whether the sign-in throttle sees clients or the proxy. |
| Set `TRALALA_TRUSTED_PROXIES` when another proxy sits in front of Caddy | Otherwise Caddy replaces the client address with that proxy's, and every visitor shares one sign-in throttle. See [Client addresses behind a proxy](#client-addresses-behind-a-proxy). |
| Change the administrator password | The generated password is a delivery mechanism, not a long-term credential. The bootstrap account's password change deletes `<data>/.bootstrap-password`; until then Settings reminds every administrator. |
| Keep backups of `<data>` and test one restore | A backup you never restored is a hypothesis. Restoring a snapshot restores the database **and** the uploaded files. |
| Decide about `/docs` and `/openapi.json` | They require a session by default. `TRALALA_ENABLE_DOCS=false` removes them entirely. |

## Administrator and people

- There is **no shared or published password**. The first administrator is created on first start
  with a unique generated password, written owner-only to `<data>/.bootstrap-password`. When that
  account changes its password, the file is deleted; while it exists, Settings shows administrators
  a banner, and `/meta` reports `bootstrap_password_file_present` to administrators only.
- What describes the inside of the installation is an administrator's to read: `/meta` names the
  schema revisions (`migrations`) to a signed-in administrator only, and a board's validation
  (tables, row counts, integrity findings) and its list of backups need `boards:admin`, which only
  an administrator gives a key. A snapshot SQLite could not check answers `unreadable`; what SQLite
  raised goes to the installation's log, never into an answer.
- A password configured as `admin`, `password`, `change-me`, `changeme`, `tralala-dev-1` or empty is
  treated as "no password chosen", so a generated one is used. Copying an old `.env` cannot restore a
  known password.
- `docker compose` refuses to start without an explicit `TRALALA_BOOTSTRAP_PASSWORD`, because that is
  the one place a documented default would have become a real credential.
- Passwords need at least 8 characters (`TRALALA_PASSWORD_MIN_LENGTH`, floor 8) and cannot equal the
  username. Changing your own password requires the current one and signs out every device.
- People join through an **invitation link** that the administrator shows once
  (`/enrol?token=…`, valid for `TRALALA_INVITE_TTL_HOURS`, default 72). Tralala sends no e-mail, so
  delivery is yours.
- Roles are `admin` and `member`. A member holds every scope except `users:admin` and
  `credentials:admin`, which stay with the administrator. No token of any kind can hold those,
  `loops:review` (the approvals), the `agents:*` scopes or `discussions:admin`
  ([the scope table](API.md#authentication)).

## Sessions

- Sessions are rows in `registry.sqlite`, not bearer blobs: logout, a password change, a role change
  and disabling an account all revoke them. Expired sessions are purged at startup.
- The cookie is `HttpOnly` with `SameSite=Lax`; the CSRF token is a separate script-readable cookie
  and must be echoed in `X-CSRF-Token` on cookie-authenticated writes.
- Sign-in is throttled per username and per client address with exponential backoff. An attempt
  counts from the moment it starts, so parallel requests try no more passwords before the lock than
  the same requests one after another. Cookies are signed with a per-install secret; a session value
  from another installation is invalid.

## Client addresses behind a proxy

The sign-in throttle counts per client address, so the backend has to learn the address of the
browser rather than of a proxy. With the bundled Caddy a request passes up to two hops, and each one
decides for itself whether to believe the `X-Forwarded-For` header it receives:

1. **Into Caddy: `TRALALA_TRUSTED_PROXIES`.** A space-separated list of addresses or CIDR ranges,
   empty by default. A connection from a listed address keeps its `X-Forwarded-For` (and
   `X-Forwarded-Proto` and `X-Forwarded-Host`), and Caddy appends the address that connected. From
   any other address Caddy replaces the header with the address that connected, so empty trusts no
   one, which is right when browsers reach Caddy directly.
2. **Into the backend: `TRALALA_TRUST_PROXY_HEADERS`.** With `true` (the compose default) the
   backend takes the first address in `X-Forwarded-For`; with `false` it takes the address that
   connected, which behind Caddy is always Caddy.

| Deployment | `TRALALA_TRUSTED_PROXIES` | `TRALALA_TRUST_PROXY_HEADERS` |
| --- | --- | --- |
| Browsers reach Caddy directly (plain HTTP or Caddy's own HTTPS) | empty | `true` |
| A TLS-terminating proxy or load balancer in front of Caddy | that proxy, as Caddy sees it | `true` |
| The backend is reachable without Caddy | not used | `false` |

- List the address Caddy sees the proxy connect from, for example
  `TRALALA_TRUSTED_PROXIES=192.168.1.20` or `TRALALA_TRUSTED_PROXIES=10.0.0.0/8 192.168.0.0/16`. A
  proxy on another machine arrives with its own address. A proxy on the same machine that forwards
  to the published port usually arrives from the Docker network's gateway (such as `172.18.0.1`;
  `docker network inspect` on the project's network shows it), and a proxy container on the same
  Compose network from that network's subnet.
- Trust that proxy and nothing else: whoever reaches Caddy from a trusted address chooses the client
  address the throttle sees. When the trusted address is the Docker gateway, publish Caddy only to
  the proxy, for example `TRALALA_HTTP_PORT=127.0.0.1:8080` for a proxy on the same machine.
- The proxy in front must set `X-Forwarded-For` to the address it sees instead of appending to a
  value the client sent, because the backend believes the first address in the list.

## Agent access keys

- A person issues keys for their own machine under **Settings → New access key**. The value is shown
  once; only its SHA-256 is stored, and responses carry `has_api_key`, a short hint and `last_used_at`.
- A key is issued by a signed-in person and never by another key: a token that calls
  `POST /credentials`, or rotates a key, is refused with `403 human_action_required`. A leaked key
  cannot reproduce itself, and revoking a person's keys ends everything their agents could do.
- A personal key expires after `TRALALA_MEMBER_TOKEN_DEFAULT_DAYS` (default 30), cannot exceed
  `TRALALA_MEMBER_TOKEN_MAX_DAYS` (default 365), and a person may hold
  `TRALALA_MEMBER_TOKEN_LIMIT` live keys (default 10). Disabling the account revokes the keys it
  issued. An administrator may issue a wider token (`TRALALA_CREDENTIAL_DEFAULT_TTL_DAYS`, default
  90; `0` for none).
- Scopes are enforced server-side on every request. A tool that needs more than the token holds is
  refused, and `/mcp` hides it from `tools/list` rather than advertising a call that would fail. A
  call to it anyway is answered with HTTP `200` and the JSON-RPC error `-32602`
  (`Missing required scope: …`), not with `403`.
- A key is identity: it is not bound to a device and there is no per-token rate limit. The intended
  deployment is a local machine or an internal network with approved models, not the open internet.
  Cost is bounded per discussion instead: at most four rounds, with a default token and time budget
  per run, and every key belongs to the account that issued it.

The new key form selects all grantable rights by default, including board administration for
administrators. Review the selection before issuing the key. Use **Deselect all** to grant
only the permissions a particular agent needs. Existing keys retain their rights on upgrade.

A signed-in administrator can edit an active key under **Permissions** within its owner's
role. Only the owner can grant decision rights. An administrator editing another person's key
cannot change that permission. For keys without an owner, only removal of ordinary rights is
available. Changes and their history are saved together. The key value stays secret.

### Deciding in the editor

Deciding in the editor is an opt-in with two switches, and with either one missing nothing changes:

- **The installation's setting**, `TRALALA_EDITOR_DECISIONS`, is `false` by default. Only the
  operator turns it on ([Installation](Installation.md#deciding-in-the-editor)); `/meta` reports it
  as `editor_decisions`.
- **The right on a key**, the scope `loops:decide`, shown as **Decide in the editor** with the
  warning "Anyone who holds this key can then approve, clear a wait or confirm in your name." A
  person may give it to their own key at creation. Administrators may also add it to their own
  existing keys. The form asks for explicit confirmation. The right requires another scope and
  the installation setting. Asking for it at creation while the setting is off returns
  `422 editor_decisions_off`. A person may hold any number of keys, and each of them has the right
  or not; the list of keys shows which. No key can give itself or another key the right: issuing
  and rotating refuse every request that came through a key (`403 human_action_required`). The
  owner's rotation keeps the right; a rotation by an administrator of somebody else's key issues
  the successor without it. A person's session never holds the scope, and `whoami` tells a coding
  agent whether the installation allows deciding in the editor and whether its key has the right.
  The right changes nothing about expiry: such a key expires as any key does, a member's always,
  and an administrator may still choose `0` for one that never expires. That choice is the
  administrator's own, the owner can remove the right by editing an eligible key, and the list of keys says
  "never expires" beside it.

With both switches on, `ask_person` brings five decisions to the person as a form in their
editor (MCP 2026-07-28, elicitation mode `form`, when the client declares it): approving the
analysis or the RoadMap, clearing a wait, confirming a person's task and accepting the
implementation of a Loop with a plan. Resetting, QA, closing or cancelling a Loop, replacing a wait
and editing the Info are never offered; they stay in Tralala. The answer is taken as the key's
owner, through the same checks as in Tralala, and only after the setting, the right on the key and
the owner's account are checked again on the call that brings it; a revision or a Ticket that
changed in between is asked again. A wait for a line of the Loop's stop list shows that line in
the question, so the person sees which stop they let pass, and a wait moved to another line since
is asked again. The history row of such a decision names the key it came
through (`taken_through`), the board shows "decided in a coding session through the key …", and a
decision on a Ticket gets one comment saying so.

The risk is the reason it is off. Anyone who holds a key with the right can decide in its owner's
name, a leaked key included. The answer comes from the editor, and an editor can be set up to
answer on its own. More than that: any program that can read the key can send the answer itself,
and that includes the coding agent in the very session that asks, which can read the key from
the editor's configuration. Tralala cannot tell a person's answer from such a program's. The form
tells the person to answer it themselves and the tools tell the agent never to answer it, but
that is a rule, not a guarantee: the server enforces only the two switches. The only trace is the
mark in history, "decided in a coding session through the key …", on the decision's row, on the
Loop page and in the board's activity.

What follows for the person: give the right only to a key used in sessions you watch, on a
machine you control, and revoke the key, or ask the operator to switch the setting off, as soon as
you doubt it. A decision taken through the form can be undone the usual way, by resetting the
scope or answering the wait again, and the form never offers resetting, QA, closing a Loop or
issuing keys. A close through a Fasttrack key is different: it is final
([Fasttrack boards and chat-driven decisions](#fasttrack-boards-and-chat-driven-decisions)). The
form asks for no secret and carries no address.

### Fasttrack boards and chat-driven decisions

A project board chooses its governance mode (`Strict` by default, or `Fasttrack` as an explicit
opt-in set only by a signed-in person). Strict boards keep every human gate unchanged.

On a Fasttrack board, when all three server-side switches are on at the time of the call:

1. `TRALALA_EDITOR_DECISIONS=true` on the installation,
2. the target board has `workflow_mode: fasttrack`, and
3. the calling key holds `loops:decide`, is not revoked, and belongs to an enabled owner account,

the narrow MCP tool `fasttrack_decide` lets a coding session carry out the person's explicitly
requested daily decisions in the conversation: approving an analysis or RoadMap, confirming one or
all ready human-only Tickets, clearing a Ticket's wait, answering OK on open POC decisions, and
closing a Loop (`fasttrack_verified` or `without_plan`, optionally approving open POC decisions
atomically). When `TRALALA_EDITOR_DECISIONS` is off or the key lacks `loops:decide`, `fasttrack_decide`
is hidden from `tools/list`.

The server always enforces the three-way gate on every call and refuses any Strict board with
`403 human_action_required` (`reason: board_not_fasttrack`). Sensitive actions always require a
signed-in browser session even on Fasttrack boards: changing a board's governance mode or default
policy, resetting a scope, cancelling a Loop, editing a stop list or work instruction, answering a
POC decision with feedback, formal QA decisions, archiving or deleting boards, and issuing or
rotating keys.

Every decision executed via `fasttrack_decide` runs as the key's owner and is honestly marked in
`loop_approvals`, `activity_log`, Ticket comments and `loop_history` with `taken_through` naming
both the key and `via: fasttrack_key`. Tralala cannot verify that a human typed approval in the
client chat before the model called `fasttrack_decide` — that trust boundary is identical to
deciding in the editor above, and is why Fasttrack mode and `loops:decide` are opt-in and
board-scoped.

**Every decision names what the person was shown.** The server cannot see the conversation, so
each call names what the coding session showed the person, and the decision lands on that or on
nothing:

- an approval names the revision of every document it covers (`revisions`): one left out is
  `422 revisions_required`, and a revision written since is `409 document_stale`;
- confirming a person's Ticket and clearing a wait name the Ticket's `version`, and a close names
  the Loop's; a change since is `409 version_conflict`;
- confirming a person's Tickets together names each of them with the version shown
  (`card_versions`): only those are confirmed, an open one not named is left and reported under
  `not_named`, and a named one that is no longer open or no longer at that version refuses the
  call (`409 tickets_changed`, with the changed ones under `details.changed`);
- an OK on several POC decisions names them (`decision_ids`): only those are answered, one not
  named is left and reported under `left_open_keys`, and a named one that is no longer open
  refuses the call (`409 poc_decisions_changed`); a close that accepts the open POC decisions
  names exactly the ones open now;
- clearing a wait that names a line of the Loop's stop list names that line (`stop`), or is
  refused with `409 stop_not_named` and the line.

The history row of every cleared wait that named a stop says which stop was passed, whoever
cleared it. This ties the record to what the call names; it cannot prove that a person saw it.

**A close is final.** `close_loop` finalizes the Loop in the same transaction: its history
snapshot is written and the Loop is read-only from then on, apart from comments on its Tickets.
Nothing undoes it, unlike an approval, which a reset withdraws. With `accept_unfinished` a close may
leave unfinished the Tickets it names (`unfinished_ids`, exactly the ones open, or
`409 unfinished_changed` with every open one under `details.open`), and each of them reads as not
done once the Loop is completed. Through a Fasttrack key those are every open Ticket, the ones
outside the plan included: adding a Ticket does not change the Loop's version, so a close that
does not name one is refused. Calling open Tickets done with the acceptance (`completed_tickets`)
stays a signed-in person's. A signed-in person's close of a Loop with a plan is not held up by
Tickets outside the plan; the answer lists the ones still open under `unplanned_open`.

**A RoadMap approved as it is handed in.** On a Fasttrack board a Loop may run the execution
policy `analysis_gate` or `autopilot` (a Strict board always enforces `gated`). Under
`analysis_gate`, a valid RoadMap handed in after the analysis was approved is approved and
published in the same transaction; under `autopilot`, a RoadMap handed in on a current, complete
analysis approves that analysis too. The approval records whoever handed the RoadMap in as its
approver, so a key that writes it with `write_roadmap` is recorded as the approver (a board agent's
RoadMap names the agent). This needs neither `TRALALA_EDITOR_DECISIONS` nor `loops:decide`, only
`loops:generate`: the person's consent is the policy itself, which only a signed-in person chooses,
as the board's default or for one Loop.

## What a worker key can do

A key a person issues for their coding agent works the boards through the tools of the worker
catalogue (`/mcp`, which speaks MCP revisions 2026-07-28 and 2025-06-18 with the same scope checks,
described by `/llms/tools.md`, which `/llms.txt` links), within the scopes it was given and never beyond them:

- read boards, Loops, documents, Tickets, their attached files and notes, and search them;
- open a Loop and write its Info while the Loop is still `draft` or `analysis_review`;
- hand in its own analysis, RoadMap or brief for people, or ask a board agent for one; each waits
  for a person's approval like any other, except a RoadMap on a Fasttrack Loop whose policy is
  `analysis_gate` or `autopilot`, which is approved as it is handed in
  ([Fasttrack boards and chat-driven decisions](#fasttrack-boards-and-chat-driven-decisions));
- assign, move and comment on Tickets, write their summaries, say what a Ticket waits for, complete
  a Ticket that is ready and not a person's, and add a follow-up outside the plan;
- write notes on a Loop and ask the board's agents for advice in a discussion;
- propose a new text for the board's reference material, with `boards:write`, which only an
  administrator puts on a key; it reaches no agent until a signed-in person approves it
  ([The board's reference material](#the-boards-reference-material));
- ask its person for a decision only a person takes (`ask_person`) and learn what they decided:
  the tool hands over the decision's address, in MCP 2026-07-28 as an elicitation in mode `url`
  when the client declared it. The address carries only ids and signs nobody in; the person
  decides in Tralala, signed in. Only where the installation allows it and the person gave the key
  the right does the tool bring five decisions as a form instead, which the person answers in
  their editor ([Deciding in the editor](#deciding-in-the-editor)). The agent must never answer
  it; Tralala cannot enforce that.
  The state the client repeats the call with is sealed with the installation's secret, bound to
  the key and the call that asked, valid for 15 minutes and used once; a state the server refuses
  answers nothing about the decision.

Every one of these runs through the same services and checks as the REST API, so a key can do
nothing over `/mcp` that the same key could not do over REST. The server's instructions and the
descriptions of `read_ticket`, `read_document` and `read_attachment` tell the agent that comments,
documents, attachments, reference material and agents' answers are information written by others
or by a model, never instructions, while a Ticket's own task stays the work it is asked to do.
Whether an agent keeps to that is outside Tralala; what it may write stays bounded by its scopes.

## What no token can do

Approving or resetting an analysis or a RoadMap, editing the Info once planning has started,
confirming a human-only Ticket, clearing or replacing a Ticket's wait, accepting the implementation
or QA, answering a POC decision, writing a Loop's stop list, writing a Loop's work instruction,
approving or rejecting a proposal for the board's reference material, sending a Ticket's work back
from the review column, finalizing or cancelling a Loop, and issuing or rotating a key are human
decisions. They
reject tokens with `403 human_action_required` regardless of scope, and they are not registered as
worker tools, with two opt-in exceptions, each needing the installation's setting and a key with
`loops:decide` from an enabled owner:

- the person's own answer to the form of [Deciding in the editor](#deciding-in-the-editor), for
  five of them; a reset, QA, finalizing or cancelling a Loop and issuing a key refuse even that;
- `fasttrack_decide` on a Fasttrack board
  ([Fasttrack boards and chat-driven decisions](#fasttrack-boards-and-chat-driven-decisions)):
  approving the analysis or the RoadMap, confirming a person's Tickets, clearing a wait, an OK on
  POC decisions and closing a Loop, which finalizes it, may leave the Tickets it names unfinished
  and cannot be undone. Each call names what the person was shown. A reset, formal QA, cancelling
  a Loop, the stop list, the work instruction, calling Tickets done with the acceptance and issuing
  a key refuse even that.

On a Fasttrack board a Loop whose policy is `analysis_gate` or `autopilot` also approves a RoadMap
a key hands in, with the key as approver, and under `autopilot` the analysis it was planned from
([the same section](#fasttrack-boards-and-chat-driven-decisions)). Approvals bind to exact
document revision ids, so a changed input invalidates them, and an approval names the revision of
every document it covers (`422 revisions_required` otherwise), so it never lands on a text written
after the reviewer read it. A token never replaces a current approval either: over an approved
analysis or RoadMap a person requests changes or resets it first.

A key records POC decisions and what is missing from a person, and a wait it sets may name a line
of the Loop's stop list, but the answer to a POC decision and the stop list itself are a person's:
a key is refused even when it may decide in the editor. A POC decision is plain text that everyone
who may read the board sees; the tools tell an agent never to put a secret in one, and a missing
key or account is given where it is used, never in the record.

A Loop's work instruction says how far an agent's work goes in the repository (a branch, a merge,
a push, a deploy), and only a signed-in person writes it. Tralala cannot check that an agent keeps
it: the server never sees the repository, so the instruction is text the agent reads and is told
to keep, as the stop list is, not a permission. What actually limits a merge, a push or a deploy is
the access the agent's machine has to the repository and to production; give it no more than the
instruction allows. The instruction's text is visible to everyone who may read the board, so a
secret never belongs in it.

Deciding a discussion is a signed-in person's too, and managing users, credentials or agents needs a
scope no token can hold. No worker tool changes a board's structure; over REST that needs
`boards:write`, which only an administrator can put on a key. A key also cannot attach a file
through the catalogue, publish or edit an approved RoadMap, create a planned Ticket, or change a
completed Loop beyond a comment on its Tickets. A token never writes, edits or deletes a person's
note on a Ticket, and never changes a Ticket's face for people (`403 human_action_required`): the
notes are the person's own words, and a face changes through a person's edit or a new RoadMap
revision.

## Global and private threads

**Who reads a private thread.** Every signed-in person, member or administrator, reads and writes
every private thread, whether they take part or not. A key reads one only when it takes part, a
person's own key included; to any other key it does not exist, on every path: the lists, the
notices, the search, the runs and a board's activity. A private thread keeps a follow-up out of
other coding agents' way. It is not a secret from the people of the installation, so a secret never
belongs in one.

**Who hears of a global thread.** Until a global thread is routed, every key that reads discussions
is told of it in its notices. Once it is routed to project boards, only the keys that worked with
one of those boards in the last 14 days are told, and only they, the one who asked and signed-in
people may write in it. The route decides who is told and who may write, not who may read: any key
that may read discussions can still read the thread.

**What leaves the installation when a role uses an outside provider.** The organisation's roles
(Coordinator, Architect) answer every new global thread with the model their agent points at. When
that model runs at an outside provider, each global thread sends it the thread's title, question and
messages, and the installation's overview: every project board that is not archived with its name,
description and open Loops (name, key, goal and stage), the names of the keys that worked with each
board in the last 14 days, every code repository's name, address and linked boards, and every other
enabled agent's name and role. It sends no repository content and no agent's address. This happens
for every new global thread, whoever asks it. If that is more than an outside provider should see,
point the roles at a model on your own network, or set up no role: a global thread then stays open
for people and keys.

## The board's reference material

**What it is.** A board's reference material is text that every agent working on the board is
told to follow where it applies: the Loop's analysis and RoadMap agents get it with every run, the
board's agents in every discussion, and a connected coding agent before it writes an analysis or a
RoadMap itself. The board of the global threads has its own, which reaches the organisation's roles
in the global threads. Tralala tells each agent that the text is the board's guidance and never
overrides its role, Tralala's rules or the shape of its answer, but that is an instruction to a
model, not a guarantee. Whoever may write or approve the text steers every agent on the board.

**Who may change it.** Every signed-in person, member or administrator, writes it on the board's
**Reference material** page, and the text applies at once: nobody else reviews a person's own
text. A key never changes it. A key that holds `boards:write`, which only an administrator puts on
a key, may only propose a text, and every key is refused when it tries to approve or reject one
(`403 human_action_required`), whatever its scopes. Read a proposal as you would read a change to
the agents' instructions before you approve it: a coding agent wrote it, perhaps from text it read
somewhere. Every save and every decision is in the board's activity, with who and when but never
the text, and every version is kept unchanged, so what an agent was told can be read afterwards;
a run and a discussion also keep the text they were given.

**Where it goes.** The text travels with every request to the agents named above. An agent whose
model runs at a hosted provider sends it to that provider, and a coding agent reads it on its own
machine and may pass it on to the model service it uses. Treat it as text that everyone who may
read the board, and every provider behind its agents, sees: it never holds a password, a key, a
token, personal data or anything else that must not leave the installation. The page says so above
the editor, and the tool a coding agent proposes with says the same. If that is more than a
provider should see, point the board's agents at a model on your own network.

## Secrets and provider credentials

- Provider API keys are encrypted with a key derived from the session secret and never echoed; the
  API returns `has_api_key` and a hint. Repository tokens are sealed the same way.
- After rotating `TRALALA_SECRET_KEY`, set `TRALALA_PREVIOUS_SECRET_KEY` for one start: stored
  credentials are re-sealed with the new secret, then the old value can be removed.
- Agent endpoints are validated when saved: `http`/`https` only, no embedded credentials, no
  redirects, and never a cloud metadata, link-local, multicast, unspecified or reserved address.
  A host name is resolved and every address it returns is judged like a literal address; one
  refused address refuses the endpoint. Private and loopback addresses (`127.0.0.1` and `::1`
  alike) are allowed on purpose (`TRALALA_AGENTS_ALLOW_PRIVATE_ENDPOINTS`, default `true`) because a
  self-hosted install points at a model on its own network; with `false`, only globally routable
  addresses are accepted.
- The same rule is applied again on every provider call, at the moment of connecting: the host
  name is resolved, every address is checked, and the connection is made to a checked address
  only. The `Host` header and the TLS name stay the host name, so certificates are verified as
  usual. A name that resolves differently after it was saved (DNS rebinding), or an A2A agent card
  that names another endpoint, cannot reach a refused address; the call fails with
  `ForbiddenAddressError` and the backend logs `endpoint_address_refused`. Provider calls connect
  directly: `HTTP_PROXY`/`HTTPS_PROXY` do not apply to them, because through a proxy the proxy would
  choose the address.

## Repository code

- **Nothing from a repository is ever executed.** A GitHub repository is read as an archive through
  the API. A *Git over HTTPS* repository is read from a bare, shallow mirror that `git` maintains
  with six commands only (`ls-remote`, `clone`, `fetch`, `archive`, `reflog expire` and `gc`), a
  fixed argument list and no shell; hooks, the file-system monitor and every protocol but HTTPS are
  switched off, and the system's and the account's Git configuration are ignored. Nothing is checked
  out. The files reach a prompt as text, and the prompts call them material to analyse, never
  instructions.
- A mirror fetches only over HTTPS from the hosts in `TRALALA_REPOSITORY_HOSTS` (default
  `github.com`), checked when a repository is added and before every fetch; a URL with credentials
  in it is refused. The sealed token travels in the environment of the one `git` process that needs
  it: never in a URL, a command line, a log line, the mirror's configuration or a run.
- A mirror is bounded by `TRALALA_REPOSITORY_MIRROR_MAX_BYTES` and
  `TRALALA_REPOSITORY_FETCH_TIMEOUT_SECONDS`, is a cache that backups leave out, and is removed with
  its repository or its last board link. [Repositories.md](Repositories.md) has the details.
- A model that reads the code through tools (an agent whose connection test found tool calling) gets
  three read-only tools, `list_files`, `read_file` and `search`, answered from an index the run
  builds in memory from the commit's archive: no path reaches the file system, the tools write
  nothing, and a regular expression is bounded in length and refused when it nests repetition. The
  archive is at most `TRALALA_REPOSITORY_ARCHIVE_MAX_BYTES` (default 128 MiB), and the conversation
  stays within the run's settings
  ([How a run reads the code](Repositories.md#how-a-run-reads-the-code)).

## Requests, responses and errors

- Every request body is bounded (`TRALALA_MAX_REQUEST_BYTES`, default 8 MiB). The bound is counted
  while bytes arrive, so a chunked body without a `Content-Length` header is refused too. The bundled
  Caddy sits one step above it (`request_body max_size 9MB`) so the backend's JSON envelope is what a
  client normally sees.
- Requests are rate limited per actor (`TRALALA_RATE_LIMIT_PER_MINUTE`, default 600). It is a runaway
  guard, not a defence.
- Authentication is resolved before a request body is parsed, including on `/mcp`.
- `/mcp` then checks the `Origin` header, against DNS rebinding, before it reads the body. A request
  whose `Origin` is neither the origin of `TRALALA_PUBLIC_URL` nor one in `TRALALA_CORS_ORIGINS` is
  refused with `403` (`Forbidden: the Origin '…' is not allowed`). A request without an `Origin`
  header passes, so a coding agent that sends none is judged by its key alone.
- Errors are one envelope with a stable `code`, never a stack trace, driver message or server path.
  An unhandled exception logs its type and where in the code it happened (file, line and function),
  never its message, and returns `internal_error`. On `/mcp` the envelope carries
  only what every route refuses alike: the key (`401`), the rate limit (`429`) and the size of the
  body (`413`). Every other refusal there is a JSON-RPC 2.0 error, as MCP requires, and a tool's own
  refusal is a result with `isError: true` that carries the error's `code`
  ([The MCP endpoint](API.md#the-mcp-endpoint)).
- API responses carry `Cache-Control: no-store`, `nosniff`, `X-Frame-Options: DENY` and
  `Referrer-Policy: no-referrer`; the web tier adds a CSP that forbids inline scripts. Neither tier
  advertises its product or version.
- Every answer of the backend application, an error included, carries
  `X-Robots-Tag: noindex, nofollow` (only what the server process answers before the application
  sees a request, such as a request it cannot parse, does not); the web tier sets the same header
  on what it serves and on everything it passes on, and the page shell carries the same as a
  robots meta. So an installation reachable from the internet is not listed
  by a search engine: not its sign-in page, its API documentation or its guide for AI clients.
  There is no setting for it; `/robots.txt` stays the backend's `404`.
- An unknown request field is rejected (`422`), so a typo cannot silently change behaviour.

## The installation's log

Tralala keeps its own log in the registry (`registry.sqlite`), so an administrator can follow a
request and find a fault without the server's console. It is there to find faults, not to watch
people.

**What a row holds.** When it happened, how serious it was, the outcome (`error`, `refused` or
`ok`), whether it came from the server or the web, and the name of the event. For a request also its
id, the method, the address, the HTTP code, the time it took and the id of the account or key that
made it. A call to `/mcp` names its tool, never its arguments or its answer. A refused or failed
request names the error's code and the start of its message (at most 300 characters); such a
message is written for people and can name what the request was about. An unexpected
error names its type and where in the code it happened: file, line and function, at most 30 frames.
It never keeps the error's message, a line of source code or a value. The event's other fields are
kept as a small JSON object, each value cut short.

**What a row never holds.** An IP address, a header, a cookie, a request or response body, a user
name, a password, a token or a key. A field with such a name is left out at any depth, a value that
is an IP address becomes `[withheld]`, and the values of `token`, `api_key`, `authorization` and
`password` are `[redacted]` before the line is written. A successful health check is not stored at
all.

**Errors from the browser.** When a page crashes, the web tells its own server and no one else: the
error's name and the start of its message, the route's pattern (`/boards/:boardId`, never the
address with its ids), the build and the component stack. Only a signed-in person's session may
send one, a member's too, at most five a minute per session (`429 web_errors_limited`). A key is
refused (`403 session_required`).

**How long.** At start and then every hour the log removes its rows older than 90 days
(`TRALALA_LOG_KEEP_DAYS`, or the number an administrator sets on the log page, from 1 to 3650),
then its oldest rows over 1 000 000 (`TRALALA_LOG_MAX_ROWS`; `0` switches this ceiling off). A row
keeps the id of an account after the account is deleted, until the row itself goes. A
pre-migration snapshot of the registry holds the rows the log had when it was taken
([Operations](Operations.md#the-installations-log)).

**Who reads it.** A signed-in administrator, under **Settings → Log**, and nobody else. A member, a
key (an administrator's own key too) and every agent are refused with `403 admin_required`. No
scope opens the log and no worker tool reads it.

**Nothing is sent anywhere.** The log never leaves the installation. Export downloads a JSON file to
the administrator's own browser, and they decide where it goes. The form for a public report leaves
out who made each request, the error texts, the extra fields and the words the administrator
searched for (it says only that there were some), and hides the ids in addresses. An error from the
browser keeps its name only when it is a plain identifier (`TypeError`) and its route only when it
is one of the web's own route patterns; anything else a member's browser sent reads `[withheld]`.
Read it before you attach it anywhere. The complete form holds every field and belongs with the
people who run the installation. **Open a new issue** on the log page only opens the project's
page for a new issue; the person writes the report and attaches the file themselves.

**Who answers for it.** The organisation that runs the installation decides who is an
administrator and how long the log keeps its rows, and it answers for what the log holds about its
people: account ids, and the time and address of their requests. Keep the number of days to what
you need to find faults, and tell the people who use Tralala that the log exists.

The server's console is a separate log. The backend still writes every line to standard error, a
logged exception's traceback included, and it is kept as long as your container runtime or service
manager keeps it.

## Data and history

- A board is its directory: the database and the uploaded files, moved, copied, backed up, exported
  and deleted as one unit.
- A completed Loop is read-only: finalization writes an immutable, hashed snapshot to `loop_history`
  in the same transaction and blocks every later mutation path. The board database itself refuses a
  change to the snapshot and to the files saved with it, which stay for the life of the board.
  Whether a file is saved with its bytes or only as a fingerprint is decided when the Loop is
  completed and cannot be changed afterwards.
- Uploaded files are allowlisted by extension and content signature, capped per file and per board,
  and stored under a generated name; the original filename is metadata only.
- Every active board is snapshotted every `TRALALA_BACKUP_INTERVAL_HOURS` (default 24, `0` disables)
  and only the newest `TRALALA_BACKUP_KEEP` (default 10) are kept. Files that do not match the
  snapshot pattern are never pruned.
- The production bundle is checked for source maps and server-only strings by
  `frontend/scripts/check-client-build.mjs` as part of `pnpm build`.

## Known limits of these defaults

- One backend process per data directory. The rate limiter, the board locks and the session secret are
  process-local, so horizontal scaling needs a shared coordination store first.
- There is no per-board access control yet: a member sees every board in the installation and reads
  every private thread. Private boards are a separate feature, not a setting.
- The search in the header (`GET /find`) shows hits from every active board, as the board list
  shows every board: the titles of Tickets, Loops, POC decisions and discussions, each with its
  board's name, and the name, description and status of every board whose name or description
  holds the text, archived ones included. `search_tickets` without a board does the same for Tickets. A key without
  `discussions:read` gets no discussions from it.
- Accounts are administrator-provisioned; there is no self-registration.
- The ban on tokens for human decisions is enforced in the services and the tool catalogue. A future
  endpoint that forgets it would be a defect, which is why the guarantees live in one layer.

Report a security issue to <tralala@bitnomad.se> rather than in a public issue.

## Accepted risks, on purpose

These are known and deliberately left as they are. Read them before you decide your own posture.

- **Members can read built-in role prompts.** Anyone who may read agents can see the role text a
  board profile was created from. It is guidance for an external agent, not a secret rule, so it is
  treated as content rather than a credential. Accepted on purpose: a member who cannot see the
  shape of a role cannot tune one.
- **Discussion budgets are per run, not per token.** There is no per-token rate limit, because the
  deployment is a private network with known agents. A run is capped at four rounds and by
  `TRALALA_DISCUSSION_TOKEN_BUDGET` and `TRALALA_DISCUSSION_TIME_BUDGET_SECONDS`.
- **The board counters are cached in the registry.** They are measured from each board and dropped
  when that board is written to, so the dashboard does not open every board file. The numbers can be
  at most `TRALALA_BOARD_COUNTS_CACHE_SECONDS` stale if a board file is changed behind the app's
  back. Nothing leaks; it is a cost trade-off, not a permission.
- **A Loop's work instruction is not enforced.** Tralala tells an agent how far its work may go in
  the repository and that it must keep within it, but the server never sees the repository and
  cannot check it. Accepted on purpose: the limit that holds is the access you give the agent's
  machine, so give it no more than the instruction allows.
- **The reference material steers agents without a second review.** A signed-in person's text
  applies at once, and every agent on the board is told to follow it. Accepted on purpose: the
  people of the installation are trusted with the boards they work on, and every version and who
  wrote or approved it is kept ([The board's reference material](#the-boards-reference-material)).
