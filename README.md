# KORO

**English** · [Español](README.es.md)

[![CI](https://github.com/HCHAPS404/KORO/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/HCHAPS404/KORO/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![Python 3.12](https://img.shields.io/badge/python-3.12-blue.svg)

**Knowledge Orchestrator for Routed Operators.** A team of AI voice specialists that answers a
call, hands it from one to another with full context, and finishes the job: it creates the work
order, calls the technician and sends the SMS. KORO only says “done” once it has checked that it
happened.

Built on Twilio Conversation Relay for the Twilio Voice AI Hackathon, Track 1 (The Voice AI Agent).

> [!NOTE]
> **Work in progress.** Today the repository contains the contracts between components, the first
> industry pack, their tests and continuous integration; it does not answer calls yet. What follows describes the design, and
> [Status](#status) says what already exists. Targets are goals, not measured results.

## Contents

- [The problem](#the-problem)
- [An example call](#an-example-call)
- [What makes it different](#what-makes-it-different)
- [Architecture](#architecture)
- [Specialists](#specialists)
- [Industries](#industries)
- [Languages](#languages)
- [Safety and privacy](#safety-and-privacy)
- [Targets](#targets)
- [Status](#status)
- [Getting started](#getting-started)
- [Contracts](#contracts)
- [Repository layout](#repository-layout)
- [Testing and evaluation](#testing-and-evaluation)
- [Technology](#technology)
- [Roadmap](#roadmap)
- [Contributing](#contributing)
- [Limits](#limits)

## The problem

Taking a message does not fix a water leak at two in the morning. Someone has to understand what is
happening, know who is calling, find a technician who accepts the job, and say when they will
arrive.

A voice assistant that only talks leaves that work undone, and one that says “all set” without
checking is worse. KORO starts from the opposite idea: the call ends when the work is done and
verified, or when a person takes over with the case already summarized.

## An example call

María calls at night because water is coming through her apartment ceiling.

1. **Sol, from Reception,** answers, says she is a virtual assistant and detects the language.
   While María is still talking, KORO has already placed the case as a water leak.
2. María enters her PIN on the keypad and is verified.
3. Sol requests a handoff, the server approves it, and **Marco, from Dispatch,** continues in a
   different voice. He already knows the case, so he does not ask about it again.
4. Marco creates the work order and KORO calls the on-call technician, who accepts and gives a time.
5. KORO checks the order, the acceptance and the SMS delivery. Only then does it say “done”.

If María mentions a gas smell, fire or injuries at any point, a fixed protocol interrupts the
conversation and passes her to a person.

## What makes it different

- **Verified work.** Each type of case declares which actions must be confirmed. Without them, the
  case file cannot be closed as resolved.
- **The model proposes, the server decides.** The model does not choose where a call is handed off
  and does not run tools. The server sets the permissions and keys.
- **One engine, ten industries.** Each industry is a configuration pack: situation tree, manuals,
  safety rules, voices and test scenarios. The code is the same.
- **Voices with a reason.** Every voice and every voice change has a visible reason, and callers can
  ask for another voice or for KORO to slow down.
- **Measured parity.** Results are compared across voice profiles and languages, and the table is
  published.
- **Gated learning.** KORO can propose improvements to its manuals and examples. They only go in if
  they win on the test bench, do not worsen safety or parity, and a person approves them.

## Architecture

Twilio talks to a single Python server, where the seven layers of the engine run. Heavy work stays
outside the call.

```mermaid
flowchart TB
    caller([Caller]) <--> twilio["Twilio<br/>Conversation Relay"]
    twilio <-->|WebSocket| koro
    claude["Claude API"] <--> koro
    mocks["Simulated dispatch,<br/>scheduling and reports"] <-->|MCP| koro

    subgraph render [Render]
        koro["KORO server<br/>seven layers"]
        redis[("Redis<br/>call state")]
        pg[("Postgres<br/>history")]
        panel["Live dashboard"]
    end

    koro <--> redis
    koro -->|on close| pg
    koro -->|SSE| panel
    koro -->|traces| langfuse["Langfuse"]
    modal["Modal<br/>text bench, evaluator<br/>and learning"] -.->|outside the call| koro
```

### The seven layers

| Layer | What it does |
| --- | --- |
| Perception | Normalizes partial and final transcripts, language, keypad input and interruptions |
| Fast understanding | Places the call in the situation tree with a calibrated confidence |
| Director | Decides who speaks, with which voice and model, and approves or rejects handoffs |
| Specialists | Respond in streaming with a fixed format, following their industry's manual |
| Quality guard | Reviews each sentence before it is spoken and blocks facts that did not come from a tool |
| Memory | Keeps the case file, the caller's history and the examples |
| Observability | Records every decision with its timing and pack version |

Safety rules run separately, in parallel with understanding, on every partial transcript.

### One turn, step by step

```mermaid
sequenceDiagram
    participant T as Twilio
    participant P as Perception
    participant S as Safety and understanding
    participant D as Director
    participant E as Specialist
    participant G as Guard
    participant H as Tool gateway

    T->>P: Partial and final text
    P->>S: Normalized text
    Note over S: In parallel, on every partial
    S->>D: Branch, confidence and risk
    D->>E: Turn contract
    E->>D: Proposed handoff or action
    opt An action is approved
        D->>H: Request with permissions and key
        H-->>D: Verified result
    end
    E->>G: Response, sentence by sentence
    G->>T: Approved sentences
```

There are no blocking calls or Postgres queries inside a turn: state lives in Redis, and history is
written when the call closes.

## Specialists

| Specialist | What it does | What it requires before acting |
| --- | --- | --- |
| Reception | Greets, detects the language, identifies and classifies | Nothing |
| Dispatch | Handles urgent cases, creates the order, calls the technician and confirms by SMS | PIN |
| Scheduling | Books visits and appointments, and checks their status | PIN |
| Registry | Takes a report or claim and gives its number | Confirmed location; for insurance, a verified policy |
| Safety protocol | Says approved phrases and passes the call to a person | Nothing |
| Technician outbound | Calls the technician, explains the case and asks for a time | Number taken from the tool |

Each one has its own list of allowed tools. The safety protocol is not a free-form model: it uses
fixed phrases.

## Industries

| Pack | Tier | Action that is verified | Scenarios |
| --- | --- | --- | --- |
| Rental buildings, after hours | Deep | Order created, technician accepted, SMS delivered | 25 |
| Roadside assistance | Standard | Service created, location received, arrival time confirmed | 15 |
| Non-emergency city line | Standard | Report created and number sent by SMS | 15 |
| Utilities: water, power and gas | Standard | Crew assigned or numbered report | 15 |
| Home insurance: claim notice | Standard | Claim registered and emergency technician sent | 15 |
| Home internet and TV | Light | Visit booked and SMS | 8 |
| Hotel, night desk | Light | Order to on-duty staff and SMS to the guest | 8 |
| Auto repair shop | Light | Appointment booked or status checked | 8 |
| Clinic: non-urgent appointments | Light | Appointment booked and SMS | 8 |
| Parcels: deliveries | Light | Delivery rescheduled and SMS | 8 |

That is 125 planned scenarios, not counting repeats per voice profile. The tier says how much
testing an industry gets, not a different engine.

## Languages

| How it is selected | Languages |
| --- | --- |
| Detected automatically from the first sentence | Spanish, English, French, German, Japanese, Russian |
| Declared by keypad, by voice or from history | Korean, Polish, Norwegian, Mandarin Chinese |

This is the plan: each language is announced as available only after it passes the test bench.

## Safety and privacy

- **Emergencies.** Gas, fire, injuries or danger go to a fixed protocol and to a person. When
  “urgent” and “not urgent” have similar confidence, urgent wins.
- **Transparency.** KORO says up front that it is a virtual assistant and never claims to be a
  person.
- **No profiling.** It does not infer a caller's gender, age or origin. Language and accent do not
  affect urgency.
- **Personal data.** No audio is stored. Phone numbers, names and addresses are masked in traces and
  on the public dashboard.
- **Verification.** Without the correct PIN, no order is created and no case detail is revealed.
- **Caps.** Up to 6 minutes per call and 5 calls per number per day, with a kill switch.

## Targets

| Metric | Target | Measured |
| --- | --- | --- |
| Latency per turn, median | 1.1 s or less | Pending |
| Latency per turn, p95 | 1.65 s or less | Pending |
| Model's first token | 650 ms or less | Pending |
| KORO's own code per turn, p95 | 50 ms or less, with 20 simultaneous calls | Pending |
| Emergencies sent to the protocol | 100% | Pending |
| Language accuracy | 98% or more | Pending |
| Gap between profiles and languages | 4 points or less | Pending |

The first measurement is planned for January 18, 2027. The parity table, the listening test and the
cost per call will be published here once they exist.

## Status

| Piece | Status |
| --- | --- |
| Five contracts in Pydantic v2 and their JSON schemas | Draft; frozen on December 28, 2026 |
| Contract tests, static analysis and secret scanning in CI | Working |
| Local Conversation Relay simulator | Working, by text |
| Server and director | Working in the simulator; a real Twilio call is pending |
| Dashboard | Working with simulated calls; a real Twilio call is pending. [Design](specs/dashboard.md), in Spanish |
| Rental buildings pack: tree, manuals, safety rules and 25 scenarios | Draft; listening test pending |
| Roadside assistance pack: tree, manuals, safety rules and 15 scenarios | Draft; listening test and expert review of the safety phrases pending |
| Municipal line pack: tree, manuals, safety rules and 15 scenarios | Draft; listening test and expert review of the safety phrases pending |
| Utilities pack (water, power and gas): tree, manuals, safety rules and 15 scenarios | Draft; listening test and expert review of the safety phrases pending |
| Understanding: local classifier and a second reading with Claude | Tested on sentences written by models; real calls still missing |
| Specialists with Claude | Tested with real Claude on 79 situations; connected to the director |
| Quality guard | Connected to the director and working with tests, in Spanish and English; other languages only partly checked |
| Call and caller memory | Working with tests; not yet connected to the engine |
| Tool gateway and simulated servers | Working with tests; connected to the director; Twilio still missing |
| Text bench | 39 simulated building calls: 26 with no fault at all and 11 of 11 emergencies. 30 roadside calls: 21 and 8 of 8. 30 municipal calls: 26 and 8 of 8. 30 utility calls: 21 and 8 of 8. [Results](specs/bench.md) |
| Other seven packs | Pending |
| Everything missing or improvable | [Register](specs/pending.md), in Spanish |
| One-command local setup | Pending |
| Phone number to try KORO | Pending |

## Getting started

You need [Git](https://git-scm.com/) 2.42 or later and [uv](https://docs.astral.sh/uv/), which
installs Python 3.12 if it is missing. No accounts or keys are required.

```sh
git clone https://github.com/HCHAPS404/KORO.git
cd KORO
uv sync
uv run pytest
```

> [!IMPORTANT]
> This repository uses Git with SHA-256. An old version of Git may fail to clone it, and it cannot
> be mixed with SHA-1 repositories as a submodule or remote.

The same checks that continuous integration runs:

```sh
uv run ruff check .
uv run ruff format --check .
uv run mypy
uv run pytest
uv run python -m koro.contracts.export --check
```

To watch a full call by text, with no account or key:

```sh
uv run python -m koro.relay_sim --demo
```

The replies in that call are scripted; [`specs/runtime.md`](specs/runtime.md) explains how to talk to
Claude.

## Contracts

Components communicate only through these five contracts, so each side can move without waiting for
the other.

| Contract | What it defines | Code |
| --- | --- | --- |
| C1 · Case file | What is known about the case and which layer may write each field | [`case.py`](src/koro/contracts/case.py) |
| C2 · Turn | What a specialist receives and what it may return | [`turn.py`](src/koro/contracts/turn.py) |
| C3 · Events | What each layer emits for the dashboard and traces | [`events.py`](src/koro/contracts/events.py) |
| C4 · Pack | A whole industry as configuration | [`pack.py`](src/koro/contracts/pack.py) |
| C5 · Tools | Request, result and completion notice of an operation | [`tools.py`](src/koro/contracts/tools.py) |

What a specialist proposes in a turn is validated like this:

```python
from koro.contracts import TurnOutput

turn = TurnOutput.model_validate(
    {
        "confidence": 0.93,
        "handoff_request": "dispatch",
        "action": None,
        "say": "I'm handing you to Marco, from Dispatch. He knows about the ceiling leak.",
        "fields_filled": [{"name": "leak_source", "value": "ceiling", "confirmed": True}],
        "next_step": "dispatch_handoff",
    }
)
```

`handoff_request` is only a request. The director approves it only if it is in the pack's handoff
table.

The schemas in [`contracts/schema/`](contracts/schema) are generated with
`uv run python -m koro.contracts.export` and are never edited by hand. Proposed changes and open
questions are in [`specs/contracts.md`](specs/contracts.md) (in Spanish).

## Repository layout

```text
.github/workflows/    continuous integration
apps/dashboard/       live dashboard
bench/text/           danger phrases and specialist situations
contracts/schema/     contracts as JSON Schema, generated
packs/buildings/      rental buildings pack
packs/roadside/       roadside assistance pack
packs/municipal/      non-emergency municipal line pack
packs/utilities/      water, power and gas pack
specs/                design per component, and owners
src/koro/contracts/   the five contracts
src/koro/director/    who speaks and what runs
src/koro/guard/       quality guard
src/koro/memory/      call and caller memory
src/koro/mcp_mocks/   simulated MCP servers
src/koro/packs.py     pack loader and safety phrase matching
src/koro/relay_sim/   call simulator
src/koro/runtime/     server for Twilio
src/koro/specialists/ specialists with Claude
src/koro/telephony/   Conversation Relay protocol
src/koro/tools/       tool gateway
tests/                tests
CLAUDE.md             repository rules
```

The other folders are created when each component starts. The full map, with the owner of each one,
is in [`specs/README.md`](specs/README.md). Internal documents and code comments are in Spanish, the
team's language.

## Testing and evaluation

| Level | What it covers | When | Status |
| --- | --- | --- | --- |
| Contracts | Messages and packs against their schema | Every PR | Working |
| Unit | Validators, classifier, director, tools | Every PR | Pending |
| End to end | Full calls through the simulator | Every PR | Pending |
| Text bench | Every scenario, at 5 difficulty levels | Every night | Runs by hand, buildings, roadside, municipal and utilities |
| Voice bench | Real calls: recognition, interruptions, latency | Weeknights, January 12 to 23 | Pending |
| Listening test | Which voice conveys the most calm, trust and clarity | Week of January 5 | Pending |
| Production check | One call to the public number, with an alert | Daily, January 20 to February 16 | Pending |

## Technology

| Area | Choice |
| --- | --- |
| Telephony and voice | Twilio Conversation Relay, with Deepgram for recognition and ElevenLabs for speech |
| Server | Python 3.12, FastAPI, asyncio, Pydantic v2 |
| Models | Claude API, with a fast model by default and a more capable one for hard cases |
| Classification | Multilingual embeddings in ONNX and scikit-learn, on CPU |
| Data | Redis during the call; Postgres with pgvector for history |
| Dashboard | Next.js, exported as a static site |
| Hosting | Render for what serves the call; Modal for work outside it |
| Observability | Langfuse and Twilio Voice Insights |
| Quality | pytest, ruff, strict mypy, gitleaks, GitHub Actions |

From this list, the repository uses Python, Pydantic and the quality tools today.

## Roadmap

| Date | Milestone |
| --- | --- |
| December 28, 2026 | Contracts frozen |
| January 4, 2027 | First full call in the simulator |
| January 18 | First measured figures for latency, bench and parity |
| January 20 | Feature freeze |
| January 24 | Submission |
| February 4 to 16 | Judges call KORO |

## Contributing

Two engineers work in parallel: one owns real time and voice; the other, intelligence and data.

1. Read [`CLAUDE.md`](CLAUDE.md), which holds the repository rules (in Spanish).
2. Work on a branch and open a PR that cites at least one spec requirement (RF, RNF or CA).
3. The other engineer reviews it. No PR is merged with a failing check.
4. After December 28, changing a contract bumps its version and needs both engineers' approval.
5. If you change this README, update the [Spanish version](README.es.md) too.

The repository is public: never commit real keys, phone numbers, names or addresses.

## Limits

- KORO does not replace an emergency line. It refers callers to 911 and to a person.
- It does not give medical advice.
- It does not learn on its own: no change reaches production without tests and human approval.
- The dispatch, scheduling and reporting systems are simulated in this version.
- Parity across profiles is measured and published; we do not claim KORO is free of bias.

## License

[MIT](LICENSE)
