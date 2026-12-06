# Provenance TypeScript client

A typed client for the Provenance API. `src/index.ts` is generated from the OpenAPI document by
`scripts/gen_sdks.py` (DX-5). Don't edit it by hand: run the script after an API change. The
suite fails when the file is stale.

- One method per API operation, named by its operationId in camelCase. For example, `companies_statement` is `companiesStatement`.
- An interface for every response and request schema.
- No dependencies: it uses the platform `fetch` (Node 22.6+, Deno, Bun, browsers). Node runs the `.ts` source directly by stripping types.

```ts
import { ProvenanceClient, ProvenanceError } from "provenance-client";

const client = new ProvenanceClient({ apiKey: process.env.PROVENANCE_API_KEY, baseUrl: "https://…" });
const income = await client.companiesStatement("320193", "income", { period: "annual" });
const hits = await client.companiesSearch({ q: "tesco", view: "compact", scope: "all" });
try {
  await client.companiesProfile("9999999999");
} catch (e) {
  if (e instanceof ProvenanceError) console.log(e.status, e.code, e.requestId);
}
```

- **API key:** it always goes in the `X-API-Key` header, never in a URL. Without one the client uses the demo key.
- **Retries:** 429 is retried (and 5xx on GET), honouring `Retry-After`. Set `maxRetries` to change this.
- **Text responses:** the CSV exports and the iCalendar feed come back as strings.
- **Not covered:** the live event stream (`/v1/events/stream`, SSE) is not in this client; read it with an `EventSource` that sends the key in the header. Paging helpers are not included either; use `limit`, `offset` and `meta.has_more`.

The package is marked private and is not published to npm yet.
