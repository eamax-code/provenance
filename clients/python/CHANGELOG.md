# provenance-client changelog

The client's version follows the API version it was released with (`app_version`).

## 0.2.0 (2026-12-06)

- Version aligned with the API's 0.2.0: a typed OpenAPI document (every JSON route's 200 is
  documented, with real examples).
- Every API operation as a typed method named by its operationId (DX-5), generated from that
  document into `provenance_client.generated` (TypedDicts for every response and request
  schema). `Client.request()` makes any call (POST, PATCH and DELETE too); 429 is retried for
  every method, 5xx and network errors for GET only.
- A TypeScript client generated from the same document, in `clients/typescript`.

## 0.1.0 (2026-11-15)

- `Client` with search, companies, filings, facts (with `as_of`), screen, listing events, the
  event feed (`events`, `events(follow=True)`) and the live stream (`stream`) with resume.
- `ProvenanceError` with stable `code`, `status`, `message` and `request_id`; 429 and 5xx are
  retried using `Retry-After`.
- `to_dataframe` for pandas (optional extra).
- Sends `User-Agent: provenance-client/<version>`.
