# Recurring issues report

Source: `tickets/batch/sample_tickets.csv` · 36 tickets · 15 distinct causes

## Summary

| # | Cause | Category | Tickets | Share | Fix verified | Escalated |
|---|---|---|---|---|---|---|
| 1 | Model name misspelt, retired or not available to this project | models | 4 | 11% | 2/2 | 0 |
| 2 | Rate limit hit and the client does not retry with backoff | rate_limits | 4 | 11% | 0/0 | 0 |
| 3 | Client timeout shorter than generation time | timeouts | 3 | 8% | 0/0 | 0 |
| 4 | Account or project out of quota / credits | billing | 3 | 8% | 0/0 | 0 |
| 5 | Pre-1.0 SDK code (openai.ChatCompletion) running on SDK >= 1.0 | sdk | 3 | 8% | 1/1 | 0 |
| 6 | Base URL missing or duplicating /v1, or pointing at the wrong host | configuration | 3 | 8% | 1/1 | 0 |
| 7 | API key env var sent literally (single-quoted in the shell) | authentication | 2 | 6% | 2/2 | 0 |
| 8 | Key is wrong, revoked or from another project | authentication | 2 | 6% | 0/0 | 0 |
| 9 | Prompt plus requested output is larger than the context window | limits | 2 | 6% | 0/0 | 0 |
| 10 | Request body is not valid JSON | request_format | 2 | 6% | 1/1 | 0 |
| 11 | Provider-side 5xx / overload | platform | 2 | 6% | 0/0 | 2 |
| 12 | Empty string in an embeddings batch | request_format | 1 | 3% | 0/0 | 0 |
| 13 | Client parses SSE lines as JSON without the 'data: ' prefix or [DONE] | streaming | 1 | 3% | 0/0 | 0 |
| 14 | Tool result sent without the assistant message that requested it | tool_calling | 1 | 3% | 0/0 | 0 |
| 15 | Parameter not supported by this model (e.g. max_tokens on reasoning models) | parameters | 1 | 3% | 0/0 | 0 |
| 16 | Needs human triage | unknown | 2 | 6% | 0/0 | 0 |

## By category

| Category | Tickets |
|---|---|
| models | 4 |
| rate_limits | 4 |
| authentication | 4 |
| timeouts | 3 |
| billing | 3 |
| sdk | 3 |
| configuration | 3 |
| request_format | 3 |
| limits | 2 |
| platform | 2 |
| unknown | 2 |
| streaming | 1 |
| tool_calling | 1 |
| parameters | 1 |

## Clusters

### Model name misspelt, retired or not available to this project — 4 tickets

Label `model_not_found` · category `models`

Examples:

- **B012** Model not found: gpt-4-turbo-preview: “Error code: 404 - {'error': {'message': 'The model `gpt-4-turbo-preview` does not exist or you do not have ac…”
- **B013** Model does not exist: “```python from openai import OpenAI client = OpenAI() print(client.chat.completions.create(model="gpt-4o-mni"…”
- **B014** Mistral: invalid model: “Calling the Mistral endpoint: curl https://api.mistral.ai/v1/chat/completions \ -H "Content-Type: application…”

- **Suggested docs fix:** Show model IDs in a copyable table with aliases and retirement dates.
- **Suggested product fix:** Suggest the closest valid model ID in the 404 message.

### Rate limit hit and the client does not retry with backoff — 4 tickets

Label `rate_limit_no_backoff` · category `rate_limits`

Examples:

- **B001** 429 Too Many Requests in our worker pool: “We run 40 workers and they all get this at peak: openai.RateLimitError: Error code: 429 - {'error': {'message…”
- **B002** Rate limit errors during backfill: “Backfilling 2M rows. After a minute we see 'Rate limit reached ... tokens per min (TPM)'. Error code: 429. Ho…”
- **B003** Getting 429 from a single script: “Error code: 429 - rate_limit_exceeded. We're only one developer testing locally in a tight loop.”

- **Suggested docs fix:** Link the backoff cookbook from the 429 error page and show the SDK's built-in retry setting.
- **Suggested product fix:** Default SDK retries can be silently turned off; warn when max_retries=0 is combined with high request rates.

### Client timeout shorter than generation time — 3 tickets

Label `client_timeout_too_low` · category `timeouts`

Examples:

- **B019** Timeouts on long generations: “openai.APITimeoutError: Request timed out. Happens only for long outputs (2k+ tokens).”
- **B020** ReadTimeout with httpx: “httpx.ReadTimeout: The read operation timed out, when generating long contracts.”
- **B021** Request timed out in Lambda: “Our AWS Lambda has a 10s timeout and calls fail with 'Request timed out' on longer prompts.”

- **Suggested docs fix:** Document expected latency per output size and recommend streaming.
- **Suggested product fix:** Send keep-alive bytes or headers early on long non-streaming requests.

### Account or project out of quota / credits — 3 tickets

Label `insufficient_quota` · category `billing`

Examples:

- **B005** RateLimitError despite low traffic?: “openai.RateLimitError: Error code: 429 - {'error': {'message': 'You exceeded your current quota, please check…”
- **B006** Quota error on a brand-new project: “New project, created a key, first call says 'You exceeded your current quota'. Error code: 429, insufficient_…”
- **B007** Billing: quota exceeded but we have credits: “We topped up $50 yesterday and still get insufficient_quota (429).”

- **Suggested docs fix:** Split the 429 docs into 'rate limited' and 'out of quota' with a decision table.
- **Suggested product fix:** Use a status code other than 429 (e.g. 402) for quota, so retry logic does not hammer it.

### Pre-1.0 SDK code (openai.ChatCompletion) running on SDK >= 1.0 — 3 tickets

Label `sdk_version_mismatch` · category `sdk`

Examples:

- **B022** ChatCompletion removed?: “After pip install -U openai: APIRemovedInV1: You tried to access openai.ChatCompletion, but this is no longer…”
- **B023** Old tutorial code fails: “```python import openai resp = openai.ChatCompletion.create(model="gpt-4o-mini", messages=[{"role": "user", "…”
- **B024** Embedding.create no longer supported: “You tried to access openai.Embedding, but this is no longer supported in openai>=1.0.0”

- **Suggested docs fix:** Keep the migration guide linked from old tutorials that still rank in search.
- **Suggested product fix:** `openai migrate` already exists; surface it in the exception.

### Base URL missing or duplicating /v1, or pointing at the wrong host — 3 tickets

Label `wrong_base_url` · category `configuration`

Examples:

- **B016** Invalid URL errors after SDK config change: “We get: Error code: 404 - {'error': {'message': 'Invalid URL (POST /chat/completions)', 'type': 'invalid_requ…”
- **B017** 404 Invalid URL from proxy: “```python from openai import OpenAI client = OpenAI(base_url="https://api.openai.com/v1/chat/completions") r …”
- **B018** Invalid URL (POST /v1/v1/embeddings): “Error code: 404 Invalid URL (POST /v1/v1/embeddings). Our gateway adds /v1.”

- **Suggested docs fix:** One canonical base URL line in every SDK quickstart, and the same for OpenAI-compatible providers.
- **Suggested product fix:** Redirect or explain requests that miss /v1.

### API key env var sent literally (single-quoted in the shell) — 2 tickets

Label `auth_env_var_not_expanded` · category `authentication`

Examples:

- **B008** curl returns 401: “Following the docs: curl https://api.openai.com/v1/chat/completions \ -H "Content-Type: application/json" \ -…”
- **B009** 401 from shell script: “Our deploy script does this and gets 401 every time: curl https://api.openai.com/v1/chat/completions \ -H "Co…”

- **Suggested docs fix:** Show the curl quickstart with double quotes and a callout that single quotes stop $VAR expansion.
- **Suggested product fix:** Detect keys that start with '$' and return a specific hint in the 401 message.

### Key is wrong, revoked or from another project — 2 tickets

Label `auth_invalid_or_revoked_key` · category `authentication`

Examples:

- **B010** Invalid API key after rotation: “We rotated keys on Monday. Since then: openai.AuthenticationError: Error code: 401 - {'error': {'message': 'I…”
- **B011** Key stopped working: “Error code: 401 - Incorrect API key provided. It was working last week and nobody changed it (we think).”

- **Suggested docs fix:** Explain key scoping (project keys vs user keys) next to the 401 error reference.
- **Suggested product fix:** Return which project or state (revoked, expired) the key is in when it is safe to do so.

### Prompt plus requested output is larger than the context window — 2 tickets

Label `context_length_exceeded` · category `limits`

Examples:

- **B025** Context length exceeded on chat history: “Error code: 400 - This model's maximum context length is 128000 tokens. However, you requested 131204 tokens.…”
- **B026** Long transcripts fail: “We summarise meeting transcripts; long ones fail with context_length_exceeded (400).”

- **Suggested docs fix:** Token counting guide with a worked chunking example.
- **Suggested product fix:** Optional server-side truncation strategy ('auto').

### Request body is not valid JSON — 2 tickets

Label `malformed_json_body` · category `request_format`

Examples:

- **B027** Can't parse JSON body: “Sending from PHP. Error: 400 We could not parse the JSON body of your request.”
- **B028** JSON body error from curl: “curl https://api.openai.com/v1/chat/completions \ -H "Content-Type: application/json" \ -H "Authorization: Be…”

- **Suggested docs fix:** Add a 'common JSON mistakes' box to the API reference.
- **Suggested product fix:** Include the parser position (line/column) in the 400 message.

### Provider-side 5xx / overload — 2 tickets

Label `server_overloaded` · category `platform`

Examples:

- **B030** 503 errors this morning: “From 08:10 to 08:35 UTC roughly 30% of calls returned 503 'The server is overloaded or not ready yet'. Reques…”
- **B031** Intermittent 500s: “We see HTTP 500 server_error on ~2% of requests to gpt-4o since yesterday.”

- **Suggested docs fix:** Status page link and retry guidance on the 5xx error page.
- **Suggested product fix:** Return a retry-after header on 503.

### Empty string in an embeddings batch — 1 ticket

Label `embeddings_empty_input` · category `request_format`

Examples:

- **B036** Empty embedding input: “Error code: 400 - '$.input[3]' is invalid: the input must not be an empty string.”

- **Suggested docs fix:** Mention empty-string rejection in the embeddings reference.
- **Suggested product fix:** Return a zero vector or skip empty items with a warning.

### Client parses SSE lines as JSON without the 'data: ' prefix or [DONE] — 1 ticket

Label `stream_parsing_error` · category `streaming`

Examples:

- **B029** Streaming JSONDecodeError: “json.decoder.JSONDecodeError: Expecting value: line 1 column 1 (char 0) while reading the stream=True respons…”

- **Suggested docs fix:** Raw SSE example with prefix handling and the [DONE] sentinel.
- **Suggested product fix:** Ship a tiny SSE helper for users who cannot use the SDK.

### Tool result sent without the assistant message that requested it — 1 ticket

Label `tool_message_without_tool_call` · category `tool_calling`

Examples:

- **B035** Tool call 400: “Error code: 400 - Invalid parameter: messages with role 'tool' must be a response to a preceeding message wit…”

- **Suggested docs fix:** Function-calling guide: show the full message list after one round.
- **Suggested product fix:** Name the missing tool_call_id and the expected message order.

### Parameter not supported by this model (e.g. max_tokens on reasoning models) — 1 ticket

Label `unsupported_parameter` · category `parameters`

Examples:

- **B032** o3-mini max_tokens unsupported: “Error code: 400 - Unsupported parameter: 'max_tokens' is not supported with this model. Use 'max_completion_t…”

- **Suggested docs fix:** Per-model parameter support matrix.
- **Suggested product fix:** Accept max_tokens as an alias on reasoning models.

### Needs human triage — 2 tickets

Label `unknown` · category `unknown`

Examples:

- **B033** Answers are worse than last month: “The model's answers for our classification prompt feel less accurate than in November. Nothing errors.”
- **B034** How do I get an invoice?: “Where can I download invoices for our company's account?”

- These tickets lack a reproducible artifact or match no known cause. Ask for the request, error body and x-request-id, then re-run.
