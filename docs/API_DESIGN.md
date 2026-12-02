# ThinkAlpha HTTP API design (Step 12)

**Status:** implemented and tested locally; deployment requires Gate API. Contract: [contracts/http/v1/openapi.json](../contracts/http/v1/openapi.json) · [API contract notes](API_CONTRACT.md) · [Deployment](API_DEPLOYMENT.md) · [Tests](API_TEST_REPORT.md) · [Dashboard guide](API_DASHBOARD_INTEGRATION.md)

## Architecture

DynamoDB (`thinkalpha-dev-{metadata,events,blocks}`) → `thinkalpha-dev-api` Lambda (Python 3.13, 256 MB, 15 s, read-only role) → API Gateway **HTTP API** (payload format 2.0, stage `dev`, IAM/SigV4 on every route) → authorised dashboard client.

The ingestion Lambdas are not used as API handlers. Source: `cloud/api/` (`handler.py` routing, validation and errors; `store.py` DynamoDB reads; `serializers.py` public projection and units; `cursor.py` signed pagination tokens), plus `cloud/api_index.py`, which holds the sort keys shared with the writers.

## Actual data model (inspected in the deployed tables)

| Table | Keys | Content relevant to the API |
| --- | --- | --- |
| `metadata` | `pk=MACHINE#{id}`, `sk=STATUS` / `OPERATIONAL_HEALTH` | Latest accepted status snapshot (conditional on `ordering`, so the newest event time wins) and health-check outage state |
| `events` | `pk=MACHINE#{id}`, `sk=EVENT#{event_id}` | Telemetry and status history, deduplicated by event ID, TTL `expires_at` = first receipt + 30 days |
| `blocks` | `pk={machine}#{experiment}#{stream}`, `sk=block_seq` (N) | Raw block lease/state (`PROCESSING`, `COMPLETE`, `REJECTED`) and the stored manifest |

Event IDs are opaque and not chronological, so ordering `EVENT#…` gives no time order. Block partitions include the stream, so a machine plus experiment query cannot target one partition.

## Read model (minimum-cost additions)

| Access pattern | Design | Cost note |
| --- | --- | --- |
| Latest status | `GetItem` on `STATUS` (strongly consistent) | 1 RRU |
| Historical telemetry, time range, newest first | Sparse GSI `TelemetryByTime` on `events`: hash `pk`, range `telemetry_order` = `{event_ns + 10^21 (22 digits)}#{event_id}`. Projection INCLUDE `payload`, `received_at_utc`, `expires_at`. Only telemetry rows carry the attribute, so status rows stay out of the index. | One extra index write per telemetry message (~1 WCU) |
| Latest telemetry | Same GSI, `ScanIndexForward=false`, filter `expires_at > now`, up to 4 bounded pages | ≤ 4 small queries |
| Blocks by machine and experiment | Sparse GSI `BlocksByExperiment` on `blocks`: hash `experiment_pk={machine}#{experiment}`, range `experiment_order={stream}#{seq:016d}`, projection INCLUDE `manifest`. It is written only when a block becomes `COMPLETE`, so leases and rejected blocks never appear. | Index write on COMPLETE only |

There are no scans and no changes to primary keys or tables. The writer changes are additive: Raw `finish()` sets the two index attributes on COMPLETE, and Telemetry sets `telemetry_order`. Neither attribute is part of `payload`, so dedup and conflict detection are unchanged, and wire Data Contract v1 is untouched. GSIs are eventually consistent: a record can appear in history up to about a second after `GetItem` would show it.

**Backfill:** none. Rows written before the API release lack the attributes; at release time these are only synthetic integration-test rows (`it-*`). API integration tests ingest fresh synthetic data after the writer update. If real data ever predates the release, a bounded one-off backfill (`UpdateItem` per key from a `Query` on the base table) is required.

**Deferred endpoints:** `GET …/experiments` and `GET …/alerts` are not implemented. No experiment registry is persisted (experiments appear only inside block manifests), and machining-process alerts are neither produced nor persisted. The `alerts` topic is authorised in IoT but has no rule or table. Operational health state exists, but it is infrastructure state, not a process alert. No fabricated responses are returned; both routes return `404 ROUTE_NOT_FOUND`.

## Authentication and authorisation

| Option | Assessment |
| --- | --- |
| **IAM (SigV4) — selected for dev** | No new identity infrastructure and no added cost. Every route requires a signed request and API Gateway rejects unsigned calls. The Lambda additionally enforces same-project principals and a per-principal machine grant (`ApiReaderGrants`: IAM unique ID → machine IDs). |
| JWT with an existing IdP | No approved IdP exists in this project. |
| Cognito User Pool + JWT authorizer | Best fit for a future multi-user browser dashboard, but it is new identity infrastructure and needs separate approval. |

Browser path (future): Cognito **Identity Pool** (or IAM Identity Center for staff) issues short-lived credentials, and the dashboard signs requests with SigV4. Long-lived access keys must never be embedded in browser code. CORS is not configured: browser access is denied until an exact origin is approved.

`/v1/health` is also IAM-protected and returns only `{"status":"ok"}`. It is not made public.

Cursors are HMAC-SHA256 tokens that expire after 15 minutes. They are signed with a 32-byte deployment key (NoEcho parameter) and scoped to the caller (account, principal, ARN, access key ID), the route, the machine, the experiment or time range, and the page size. A token replayed by another caller or for another query returns `400 INVALID_CURSOR`. The key is visible to principals that can read the Lambda configuration; moving it to Secrets Manager (USD 0.40/month) is the production option.

## Operational limits

- Throttling is set to 5 req/s rate and burst 10 at the stage default route.
- Page size defaults to 25 and is capped by `ApiMaxPageSize` (≤ 100). The time range is at most 31 days.
- Access logs record request ID, route key, status, bytes and latencies, but no identities, query strings or path values. The Lambda logs request ID, route and status only.
- Responses carry `cache-control: no-store` and `x-content-type-options: nosniff`. DynamoDB throttling or timeouts return `503` with `retry-after`; unexpected errors return a generic `500` with no stack trace.
- The API role has `GetItem` on `metadata` and `Query` on the two index ARNs only. It has no base-table query, scan or write access.
