# api-support-agent

[![CI](https://github.com/hansaleem1/api-support-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/hansaleem1/api-support-agent/actions/workflows/ci.yml)

An API integration support agent for LLM APIs. Paste a failing request (curl or HTTP), an
error message or a code snippet. The agent **reproduces the problem in a sandbox**, tests
its hypothesis, and replies the way a support engineer would: the likely cause, the
evidence, a **fix that has been re-run and shown to work**, and what to escalate, with
which details, when the customer can't fix it.

A **batch mode** turns a folder or CSV of tickets into a *recurring issues* report for
Product: clusters, counts, example tickets and suggested docs and product fixes.

Everything runs offline. A local mock API copies real LLM API failure modes, and a
deterministic stub provider drives the same agent loop, so tests and evals pass in CI
with no API key.

## The problem

Most API support tickets are not novel. They are the same twenty integration mistakes:
a key in single quotes, a missing `/v1`, `max_tokens` on a reasoning model, a streaming
parser that chokes on `data: [DONE]`. They take time because the engineer has to
**reproduce** the issue before they can answer it with confidence. This project automates
that loop: reproduce → hypothesise → fix → verify → reply. It also keeps the data that
tells Product which docs and API changes would stop the tickets coming in.

## Architecture

```mermaid
flowchart LR
    T["Ticket<br/>curl · code · error"] --> A["SupportAgent<br/>tool-calling loop"]
    A <--> P{{"Provider adapter<br/>OpenAI (default) · Mistral · Anthropic · Stub"}}
    A --> TL["Tools"]
    subgraph Sandbox
        TL --> R["replay_http<br/>curl parser + shell quoting"]
        TL --> PY["run_python<br/>subprocess · temp dir · timeout<br/>localhost-only socket guard"]
        TL --> V["verify_fix<br/>broken vs fixed diff"]
        R --> M[("Mock LLM API<br/>FastAPI")]
        PY --> M
        V --> M
    end
    TL --> K["lookup_error_catalog<br/>runbook of known causes"]
    A --> D["Diagnosis"] --> RP["Support reply"]
    D --> H["Harness re-runs the fix<br/>(never trusts the model)"]
    D --> B["Batch: clusters →<br/>recurring issues report"]
    D --> E["Eval: accuracy ·<br/>fix success · escalation"]
```

| Part | What it does |
|---|---|
| [`mock_api/server.py`](src/support_agent/mock_api/server.py) | OpenAI-compatible mock with realistic failures: 401 (no `Bearer`, bad, revoked or unexpanded key, wrong org), 429 rate limit (with `retry-after`) vs `insufficient_quota`, 400 malformed JSON or wrong `Content-Type`, bad params, invalid role, JSON mode without "json", tool messages out of order, empty embedding inputs, 404 model not found and `Invalid URL`, context length exceeded, latency that trips short client timeouts, SSE streaming, 503 overload. Each response has an `x-request-id`. |
| [`sandbox/`](src/support_agent/sandbox) | `replay_http` parses curl with POSIX quoting (so `'$OPENAI_API_KEY'` really stays unexpanded) and replays it against the mock. `run_python` runs snippets in a subprocess with a temp dir, a minimal environment, a wall-clock timeout, rlimits and a socket guard that blocks everything except loopback. Real API hosts are rewritten to the mock and the **path is kept**, so a missing `/v1` still fails. |
| [`agent.py`](src/support_agent/agent.py) | Provider-neutral tool-calling loop: `replay_http`, `run_python`, `list_models`, `lookup_error_catalog`, `verify_fix`, `submit_diagnosis`. After the agent submits, the harness re-runs the proposed fix itself. |
| [`providers/`](src/support_agent/providers) | OpenAI (default) and Mistral through the OpenAI SDK (Mistral's chat API is OpenAI-compatible, tools included), and Anthropic through the Messages API with message and tool translation. `stub` is a deterministic rules engine that drives the same loop offline. |
| [`knowledge.py`](src/support_agent/knowledge.py) | Runbook of 21 causes: signals, fix, whether the customer can fix it, what to escalate with, and suggested docs and product fixes. |
| [`evals.py`](src/support_agent/evals.py), [`batch.py`](src/support_agent/batch.py) | Eval harness and recurring-issues report. |

## Quickstart

```bash
git clone https://github.com/hansaleem1/api-support-agent && cd api-support-agent
python3.11 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
```

```bash
# Offline (no key needed): diagnose a ticket, run the eval, build the batch report
support diagnose tickets/T001-curl-401-single-quotes.yaml -p stub
support eval -p stub
support batch tickets/batch/sample_tickets.csv -p stub -o reports/recurring_issues.md

# Paste anything: curl, code or an error
support diagnose -p stub --text "Error code: 429 - insufficient_quota"
pbpaste | support diagnose -

# With a real model (OpenAI is the default; Mistral and Anthropic work the same way)
cp .env.example .env   # then fill in one key and export it
export OPENAI_API_KEY=...            # or: SUPPORT_AGENT_PROVIDER=mistral MISTRAL_API_KEY=...
support eval -p openai -o eval_results/openai

# Poke the mock directly
support mock --port 8099
curl http://127.0.0.1:8099/v1/models -H "Authorization: Bearer sk-test-valid"
```

When the selected provider has no key, the CLI says so and falls back to the stub. Tests
remove any API keys from the environment before they run.

## Example support reply

`support diagnose tickets/T020-tool-message-order.yaml -p stub` (customer: *"the model
asks for get_weather, we send the result back, and the second call fails with a 400 about
role 'tool'"*):

> **Likely cause**
>
> Tool result sent without the assistant message that requested it.
>
> **Evidence**
>
> - HTTP status 400
> - Last line of traceback: `openai.BadRequestError: Error code: 400 - Invalid parameter: messages with role 'tool' must be a response to a preceeding message with 'tool_calls'.`
> - Sandbox before fix: the same 400
> - Sandbox after fix: success (exit 0)
>
> **Fix**
>
> Append the assistant message that holds `tool_calls` to the history before the
> `role: tool` results, and echo each `tool_call_id`.
>
> Corrected version (verified: this version succeeds in the sandbox):
>
> ```python
> first = client.chat.completions.create(model="gpt-4o-mini", messages=messages, tools=tools)
> messages.append(first.choices[0].message)  # the assistant turn that holds tool_calls
> for call in first.choices[0].message.tool_calls:
>     messages.append({"role": "tool", "tool_call_id": call.id,
>                      "content": json.dumps({"temp_c": 18})})
> ```
>
> _Cause label: `tool_message_without_tool_call` · confidence 90% · 4 agent steps
> (run_python, lookup_error_catalog, verify_fix, submit_diagnosis)_

For platform errors (T023, 503 for 20 minutes) the reply sets `escalate` and asks for what
engineering needs: `x-request-id` values, UTC time window, model and endpoint, error rate,
whether retries succeed, and the org or project ID (never the key).

## Sample recurring-issues report

From [`tickets/batch/sample_tickets.csv`](tickets/batch/sample_tickets.csv) (36 free-text
tickets). Full output: [`reports/recurring_issues.md`](reports/recurring_issues.md).

| # | Cause | Category | Tickets | Share | Fix verified | Escalated |
|---|---|---|---|---|---|---|
| 1 | Model name misspelt, retired or not available to this project | models | 4 | 11% | 2/2 | 0 |
| 2 | Rate limit hit and the client does not retry with backoff | rate_limits | 4 | 11% | 0/0 | 0 |
| 3 | Client timeout shorter than generation time | timeouts | 3 | 8% | 0/0 | 0 |
| 4 | Account or project out of quota / credits | billing | 3 | 8% | 0/0 | 0 |
| 5 | Pre-1.0 SDK code (openai.ChatCompletion) running on SDK >= 1.0 | sdk | 3 | 8% | 1/1 | 0 |
| 6 | Base URL missing or duplicating /v1, or pointing at the wrong host | configuration | 3 | 8% | 1/1 | 0 |
| … | … | … | … | … | … | … |
| 16 | Needs human triage | unknown | 2 | 6% | 0/0 | 0 |

Each cluster lists example tickets plus a suggested fix, for example:

> **Rate limit hit and the client does not retry with backoff — 4 tickets**
> - **Suggested docs fix:** Link the backoff cookbook from the 429 error page and show the SDK's built-in retry setting.
> - **Suggested product fix:** Default SDK retries can be silently turned off; warn when `max_retries=0` is combined with high request rates.

"Fix verified" counts only tickets that came with a runnable curl or code artifact. Tickets
with only an error message are diagnosed but cannot be reproduced.

## Evals

[`tickets/`](tickets) holds 25 synthetic tickets, each labelled with the expected cause,
category, whether the customer can fix it, and whether it should be escalated. `support eval`
scores:

- **Diagnosis accuracy**: exact match on the cause label (21 possible labels plus `unknown`).
- **Fix success rate**: for fixable tickets with a runnable artifact, the harness **re-runs
  the agent's corrected curl or code against the mock**. A fix counts only if the request
  succeeds. The model's own claim is ignored.
- **Escalation accuracy**: did the agent escalate exactly when it should have?
- **Ticket validity**: every runnable ticket must actually fail in the sandbox, so the eval
  can't pass on tickets that were never broken.

Offline baseline (`stub` provider, reproduced in CI on every push;
[`eval_results/latest.md`](eval_results/latest.md)):

| Metric | Score |
|---|---|
| Diagnosis accuracy (exact cause label) | 100% (25/25) |
| Category accuracy | 100% |
| Fix success rate (fix re-run against mock, 22 fixable tickets) | 100% |
| Escalation decision accuracy | 100% |
| Tickets that reproduce in sandbox | 100% |
| Mean agent steps | 4.0 |

**Read these numbers with care.** The stub is a rules engine written alongside these
tickets, so 100% shows that the harness, sandbox and fixers work from end to end. It does
**not** measure how well a model diagnoses. The interesting comparison is
`support eval -p openai|mistral|anthropic` against the same tickets and the same
verification, which needs a key and is not run in CI. T025 has two bugs in one request
(misspelt model, then `max_tokens` on a reasoning model): the agent has to fix one,
re-run, find the second and fix that too.

## Design decisions

- **Reproduce before diagnosing.** The first tool call is always a replay. Evidence in
  replies is what the sandbox saw (status, error body, request ID), not a guess from
  the customer's description.
- **Verification is independent of the model.** `verify_fix` lets the agent check its own
  work, but the harness re-runs the final fix itself. A model that claims success with a
  broken fix scores zero (see `test_harness_reverifies_fix_instead_of_trusting_model`).
- **Mock real failure semantics, not just status codes.** Shell quoting is modelled
  properly, `curl -d` defaults to form encoding, rate limits send `retry-after-ms` that the
  real OpenAI SDK honours, and latency scales with `max_tokens`, so short client timeouts
  trip. The real SDK runs against the mock, so SDK-level bugs such as `APIRemovedInV1`
  reproduce for real.
- **Deterministic by construction.** Mock behaviour depends only on the request and a
  per-key counter that resets before every run. The stub provider is a pure function of
  the conversation. The same input gives the same output in CI.
- **Provider-neutral core.** The conversation is kept in OpenAI chat format. Mistral uses it
  as is, and Anthropic gets a translation layer (`to_anthropic`) that is unit-tested.
- **Separate billing from rate limits.** `insufficient_quota` and `rate_limit_exceeded` are
  both 429s, but the advice is opposite: retrying helps one and never helps the other. The
  catalog, rules and report keep them apart.
- **Escalation is part of the answer.** Non-fixable causes say what the customer should do.
  Platform causes include the exact details engineering needs.

## Limitations

- **The sandbox is best effort, not a security boundary.** A Python-level socket guard,
  rlimits and a timeout stop accidents (a snippet calling the real API) but not a
  determined attacker. Running untrusted customer code for real would need a container or
  microVM (gVisor, Firecracker) with no network namespace.
- **The mock is OpenAI-compatible only.** Mistral-style requests work because the API
  shape matches. Anthropic's Messages API is supported as a *provider* but not as a mock
  target for customer tickets.
- **The tickets are synthetic and few.** 25 labelled tickets cover 20 of the 21 causes in
  the runbook (`invalid_organization` has mock and rule support but no labelled ticket). The
  36-ticket CSV for batch mode has no gold labels. Real ticket data would be messier:
  several issues per ticket, missing artifacts, wrong self-diagnosis.
- **The fixers are pattern-based.** They handle the common shape of each bug (for example
  `max_retries=0`, a canonical SSE loop). Unusual code needs an LLM provider to write the
  fix. The harness still verifies whatever it writes.
- **Clustering is by diagnosed cause label.** It doesn't discover new clusters among
  `unknown` tickets. Embedding-based clustering of the free text would be the next step.
- **No live-model eval numbers yet.** They need an API key. The command is
  `support eval -p openai`.

## Development

```bash
pytest                 # 80 tests, offline, about a minute
ruff check src tests
```

Licence: MIT.
