# Eval results (stub:rules-v1)

| Metric | Score |
|---|---|
| Diagnosis accuracy (exact cause label) | 100% |
| Category accuracy | 100% |
| Fix success rate (fix re-run against mock, 22 fixable tickets) | 100% |
| Escalation decision accuracy | 100% |
| Tickets that reproduce in sandbox | 100% |
| Mean agent steps | 4.0 |
| Tickets | 25 |

| Ticket | Expected | Predicted | Cause | Fix verified | Escalation |
|---|---|---|---|---|---|
| T001 | `auth_env_var_not_expanded` | `auth_env_var_not_expanded` | ✅ | ✅ | ✅ |
| T002 | `auth_missing_bearer_prefix` | `auth_missing_bearer_prefix` | ✅ | ✅ | ✅ |
| T003 | `rate_limit_no_backoff` | `rate_limit_no_backoff` | ✅ | ✅ | ✅ |
| T004 | `rate_limit_no_backoff` | `rate_limit_no_backoff` | ✅ | ✅ | ✅ |
| T005 | `insufficient_quota` | `insufficient_quota` | ✅ | – | ✅ |
| T006 | `malformed_json_body` | `malformed_json_body` | ✅ | ✅ | ✅ |
| T007 | `malformed_json_body` | `malformed_json_body` | ✅ | ✅ | ✅ |
| T008 | `missing_content_type` | `missing_content_type` | ✅ | ✅ | ✅ |
| T009 | `model_not_found` | `model_not_found` | ✅ | ✅ | ✅ |
| T010 | `model_not_found` | `model_not_found` | ✅ | ✅ | ✅ |
| T011 | `unsupported_parameter` | `unsupported_parameter` | ✅ | ✅ | ✅ |
| T012 | `invalid_parameter_value` | `invalid_parameter_value` | ✅ | ✅ | ✅ |
| T013 | `context_length_exceeded` | `context_length_exceeded` | ✅ | ✅ | ✅ |
| T014 | `client_timeout_too_low` | `client_timeout_too_low` | ✅ | ✅ | ✅ |
| T015 | `stream_parsing_error` | `stream_parsing_error` | ✅ | ✅ | ✅ |
| T016 | `wrong_base_url` | `wrong_base_url` | ✅ | ✅ | ✅ |
| T017 | `wrong_base_url` | `wrong_base_url` | ✅ | ✅ | ✅ |
| T018 | `sdk_version_mismatch` | `sdk_version_mismatch` | ✅ | ✅ | ✅ |
| T019 | `json_mode_missing_json_word` | `json_mode_missing_json_word` | ✅ | ✅ | ✅ |
| T020 | `tool_message_without_tool_call` | `tool_message_without_tool_call` | ✅ | ✅ | ✅ |
| T021 | `embeddings_empty_input` | `embeddings_empty_input` | ✅ | ✅ | ✅ |
| T022 | `invalid_message_role` | `invalid_message_role` | ✅ | ✅ | ✅ |
| T023 | `server_overloaded` | `server_overloaded` | ✅ | – | ✅ |
| T024 | `auth_invalid_or_revoked_key` | `auth_invalid_or_revoked_key` | ✅ | – | ✅ |
| T025 | `model_not_found` | `model_not_found` | ✅ | ✅ | ✅ |
