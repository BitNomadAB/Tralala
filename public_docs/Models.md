# Connect your own model

Tralala's role agents (the analysis, the RoadMap, QA and the discussions) answer through a model
you connect under **Settings → Agents**. This page shows how to connect a model of your own: one
that runs on the machine where Tralala runs, on another machine on your network, or behind a
gateway that wants a key. It starts from how everyone runs Tralala, in Docker
([Installation](Installation.md)), on Windows, macOS or Linux.

The rest of the agent form (the role, the key, the generation settings, which boards the agent
works on) is in [Onboarding](Onboarding.md#3a-a-role-agent-so-loops-can-be-analysed-and-discussed).
When the connection test fails, [Connecting a model](Troubleshooting.md#connecting-a-model) in
Troubleshooting explains each message.

## Where Tralala calls the model from

Tralala calls the model from its backend container, not from your browser. Inside that container,
`127.0.0.1` (or `localhost`) is the container itself, not your machine. So the address you give
the agent is always seen from the container:

| Where the model runs | API base URL in the agent form |
| --- | --- |
| On the same machine as Tralala | `http://host.docker.internal:<port>/v1`: `host.docker.internal` is the name for the machine Docker runs on |
| On another machine on your network | `http://192.168.1.20:<port>/v1`: that machine's address on your network |
| Behind a gateway or at a hosted provider | the gateway's address, for example `https://llm.example.com/v1` |

Docker Desktop provides `host.docker.internal` itself. Docker Engine on Linux does not, so
Tralala's Compose file maps the name (`extra_hosts: host.docker.internal:host-gateway`) and the
same address works on every system. Private addresses are allowed by default
(`TRALALA_AGENTS_ALLOW_PRIVATE_ENDPOINTS`).

Tralala sends at most `TRALALA_AGENTS_ENDPOINT_CONCURRENCY` (default `4`) calls at a time to one
model server, counted by the scheme, host and port of the agent's address, so every agent on one
local server shares its slots. Analyses, RoadMaps, discussions and answers to a mention all count;
a call over the limit waits its turn, and its timeout starts only once it is sent. Set it to the
number of requests your server handles at once (llama.cpp's `--parallel`, Ollama's
`OLLAMA_NUM_PARALLEL`); raise it for a hosted provider, or set `0` for no limit.

## The model servers and their ports

Each common model server has a preset in the agent form (**Provider preset**) that fills in the
address for a model on the same machine and ticks **This endpoint needs no key**:

| Model server | Port | API base URL | Preset |
| --- | --- | --- | --- |
| Ollama | 11434 | `http://host.docker.internal:11434/v1` | **Ollama (local)** |
| llama.cpp (`llama-server`) | 8081, started with `--port 8081` | `http://host.docker.internal:8081/v1` | **llama.cpp (local)** |
| vLLM | 8000 | `http://host.docker.internal:8000/v1` | **vLLM (local)** |
| LM Studio | 1234 | `http://host.docker.internal:1234/v1` | **LM Studio (local)** |
| Any other OpenAI-compatible server | its own | `http://host.docker.internal:<port>/v1` | **Custom / self-hosted (OpenAI-compatible)** |

Tralala itself uses port 8080 on your machine (`TRALALA_HTTP_PORT`), and llama.cpp's server starts
on 8080 too unless it is told otherwise. Start it on 8081, as the preset expects: two programs
cannot listen on one port, and with nothing else on 8080 the address
`http://host.docker.internal:8080/v1` reaches Tralala's own web page instead of a model. A model
on another machine, or behind a preset you change, can use any port that is free there.

How each server is started, here with the least open choice of the steps below (only this
machine):

| Model server | Start it | Choose the address it listens on |
| --- | --- | --- |
| Ollama | `ollama serve`, or the Ollama app | the environment variable `OLLAMA_HOST`, for example `OLLAMA_HOST=127.0.0.1:11434`; for the app, set it where your system keeps environment variables and restart the app |
| llama.cpp | `llama-server -m <model>.gguf --host 127.0.0.1 --port 8081` | `--host` |
| vLLM | `vllm serve <model> --host 127.0.0.1 --port 8000` | `--host` |
| LM Studio | the server on its **Developer** page, on port 1234 | its setting to serve on the local network, which opens it to every network (step 3) |

Each tool's own documentation has the details; the preset's link under the address leads to it.

## How open the model server is: one step at a time

The model server decides on which of the machine's addresses it answers. Start with the least
open choice, press **Test connection** in the agent form, and open one step further only when the
test cannot connect. The connection test is what tells you which step works on your machine.

1. **Only this machine** (`127.0.0.1`, the default of Ollama, llama.cpp and LM Studio). Nothing
   outside the machine reaches the model. With Docker Desktop (Windows, macOS, and Linux with
   Docker Desktop) start here: Docker documents `host.docker.internal` as the way a container
   reaches a service on the machine Docker runs on. If the test connects, you are done.
2. **The Docker bridge** (Linux with Docker Engine). There `host.docker.internal` is the address of
   Docker's bridge network on your machine, usually `172.17.0.1` (`ip -4 addr show docker0` shows
   it), so a server that listens only on `127.0.0.1` does not answer. Let it listen on the bridge
   address instead: `OLLAMA_HOST=172.17.0.1:11434`, or `--host 172.17.0.1` for llama.cpp and vLLM.
   Containers on the machine reach it, the network outside does not. The address exists only while
   Docker runs, so start Docker before the model server. When a firewall runs on the machine
   (`ufw`, `firewalld`), it may have to let traffic from Docker's networks through to that port.
   With Docker Desktop there is no bridge address on your machine to listen on, because Docker runs
   in a virtual machine of its own; the next step there is step 3.
3. **Every network** (`0.0.0.0`): `OLLAMA_HOST=0.0.0.0:11434`, `--host 0.0.0.0`, or LM Studio's
   setting to serve on the local network. **This opens the model to every network the machine is
   on**: your home or office network, and a café's or a hotel's Wi-Fi when the machine is a
   laptop. These model servers ask for no password unless you set one up, so anyone who reaches
   the machine can use the model. Take this step only when the earlier ones do not connect, and
   then let the port through the machine's firewall only from where Tralala runs, or put a gateway
   with a key in front of the model.

### Where to start on your system

| System | Docker | What `host.docker.internal` is, as Docker documents it | Start at |
| --- | --- | --- | --- |
| Windows 10 or 11 | Docker Desktop with the WSL 2 backend | Docker Desktop's name for your machine | step 1 |
| macOS | Docker Desktop | Docker Desktop's name for your machine | step 1 |
| Linux | Docker Engine with the Compose plugin | the host gateway the Compose file maps it to: the address of Docker's default bridge on your machine | step 2 |
| Linux | Docker Desktop for Linux | Docker Desktop's name for your machine | step 1 |

A model server inside WSL 2 rather than in Windows itself: Microsoft documents that Windows reaches
a server running in WSL 2 at `localhost`, so start at step 1 as for a server in Windows, and climb
the same steps inside WSL when the test does not connect.

## A model on another machine on your network

Give the agent that machine's address on your network, for example `http://192.168.1.20:11434/v1`.
The model server there has to listen on that address (its address on the network, or `0.0.0.0`
with the warning of step 3), and that machine's firewall has to let the port through; allow it only
from the machine Tralala runs on where the firewall can.

## A gateway or a hosted provider that wants a key

Give the gateway's address, for example `https://llm.example.com/v1`, untick **This endpoint needs
no key** and paste the gateway's key. The key is sealed and never shown again. The hosted presets
(OpenAI, DeepSeek, OpenRouter) fix the address and require a key.

## `http` or `https`

Use `http://` for a server without TLS, which is what a model server on your own machine or network
usually is: `https://` against a plain HTTP port fails the handshake, and the connection test says
that the endpoint speaks plain HTTP. Use `https://` for a gateway or a provider with a certificate.

## Test the connection

**Test connection** asks the endpoint which models it serves and sends one tiny real completion,
before you save. It leaves sampling, thinking and maximum answer length to the provider, just as an
agent with blank generation settings does. Its brief schema and tool requests each keep the test's
own 30-second timeout. A reasoning model needs room to think before its answer; a tiny output limit
can fail the test even though the model supports schemas and tools. What each message of a failed
test means, and what to do: [Connecting a model](Troubleshooting.md#connecting-a-model).

## Running Tralala from source

When Tralala runs from source for development ([For development](Installation.md#for-development))
instead of in Docker, `127.0.0.1` is your machine again and `host.docker.internal` does not resolve:
use `http://127.0.0.1:<port>/v1`, and the model server can stay on step 1.

## How much a generation sends the model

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
them again). Four more settings bound such a run:

| Variable | Default | What it does |
| --- | --- | --- |
| `TRALALA_GENERATION_TOOL_STEPS` | `60` | The tool calls one run answers; then the model is asked for its answer from what it has read |
| `TRALALA_GENERATION_TOOL_RESULT_CHARS` | `60000` | The characters of one tool answer; a longer file comes in parts |
| `TRALALA_GENERATION_TIME_BUDGET_SECONDS` | `3600` | The wall-clock seconds the reading may take, checked before each call; then the model is asked for its answer from what it has read. Generous for a slow local model; `0` sets no limit |
| `TRALALA_REPOSITORY_ARCHIVE_MAX_BYTES` | `134217728` (128 MiB) | The largest repository archive a run downloads from GitHub or a mirror writes, held in memory while the run reads it; it applies to the snapshot too |

Such a run makes several provider calls instead of one, so it takes longer and, on a hosted provider,
costs more. [Repositories.md](Repositories.md#how-a-run-reads-the-code) has the tools, the limits and
the run's steps. Set these variables in `.env` and recreate the backend with
`docker compose up -d backend`, which reads its environment only when it starts.
