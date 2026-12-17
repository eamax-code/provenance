# API keys in responses (PM, 18 Dec 2026)

Status: **contract**. Applies to `GET /v1/account` (`keys[]`), `GET /v1/developer/api-keys`
(`data[]`), `DELETE /v1/developer/api-keys/{key_id}`, and `GET`/`PATCH /v1/developer/profile`.

- A key is named by its public `id` (a UUID). The profile carries it as `key_id`. No response carries
  any part of the key's secret, except the one response that creates the key (`POST
  /v1/account/keys`, `POST /v1/developer/api-keys`: `api_key`, shown exactly once).
- **Removed (breaking, pre-1.0, 18 Dec):** `key_prefix` (the key's first 17 characters, 8 of them
  from the secret) from those responses. The site names a key by its label, or by the first 8
  characters of its `id`. The prefix is still stored for the operator (support lookups, the audit
  trail's actor), and is never served.
- Test: `tests/integration/test_key_material.py` (no 6-character run of a created key's secret in
  any of these bodies).
