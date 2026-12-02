# ThinkAlpha HTTP API v1 contract notes

The normative contract is [contracts/http/v1/openapi.json](../contracts/http/v1/openapi.json): OpenAPI 3.0.3, SigV4 security, every route, response schema and status, with synthetic examples. This page summarises the rules a client needs.

**Versioning.** The HTTP API version (`api_version: "v1"`, path `/v1/…`) is independent of the ThinkAlpha **wire Data Contract v1** (`wire_schema_version: 1` inside telemetry, status and block objects). Either can change without the other.

## Routes

| Route | Returns | Notes |
| --- | --- | --- |
| `GET /v1/health` | `{"status":"ok"}` | IAM-signed; no infrastructure details |
| `GET /v1/machines` | Machines the caller is granted | From the deployment grant, not a table scan |
| `GET /v1/machines/{machine_id}/status` | `state` = `online` \| `offline` \| `stale` \| `unknown`, heartbeat fields, `age_seconds`, `quality_flags` | `stale` when the heartbeat is ≥ 180 s old; `unknown` with `HEARTBEAT_MISSING` when no status was ever accepted; LWT gives `offline` with `event_time_utc: null` |
| `GET /v1/machines/{machine_id}/telemetry/latest` | Newest unexpired telemetry | `404 TELEMETRY_MISSING` when none is retained |
| `GET /v1/machines/{machine_id}/telemetry?from=&to=&limit=&cursor=` | Page of telemetry, **newest first**, stable tie-break by event ID | `from`/`to` are required, UTC ISO 8601 ending in `Z` with up to 9 fractional digits; `0 < to−from ≤ 31 days` |
| `GET /v1/machines/{machine_id}/experiments/{experiment_id}/blocks?limit=&cursor=` | COMPLETE raw blocks, ordered by stream then `block_seq` | Rejected and in-progress blocks are excluded; `raw_key` and table keys are not exposed |

The routes `/experiments` (list) and `/alerts` are deferred because no persisted source exists. They return `404 ROUTE_NOT_FOUND`.

## Representation

- Envelope: `{"api_version":"v1","request_id":…,"data":…}` or `{"api_version":"v1","request_id":…,"error":{"code","message"}}`. The `x-request-id` header carries the same ID.
- Timestamps: UTC, nanosecond precision, `YYYY-MM-DDTHH:MM:SS.fffffffffZ`. `received_at_utc` is the broker receipt time; `event_time_utc` is the device time.
- Measurements: `{"value": "<decimal string>", "unit": "<unit>|null"}`. Decimal strings preserve the stored precision exactly. Telemetry feature units come from the feature configuration (`baseline-v1`: `Fx_rms` = `N`). An unregistered feature has `unit: null` and the flag `UNIT_UNREGISTERED`. Block fields carry `Hz`, `rpm`, `mm/min` and `mm`; channel units come from the manifest `channel_units`.
- Freshness and quality: `age_seconds` relative to the server clock, `quality_flags` as recorded by the edge (for example `SYNTHETIC`) plus API flags (`HEARTBEAT_STALE`, `HEARTBEAT_MISSING`, `UNIT_UNREGISTERED`).
- Retention: telemetry is retained for 30 days from first receipt. Rows whose `expires_at` has passed are filtered out even before DynamoDB TTL deletes them.

## Pagination

`limit` defaults to 25, with a maximum of 100 (deployment `ApiMaxPageSize`). `next_cursor` is an opaque token that is valid for 15 minutes. It is bound to the caller's signing session, the route, the machine, the experiment or time range, and the limit. A missing `next_cursor` (`null`) means the last page. An altered, expired or foreign cursor returns `400 INVALID_CURSOR`. A page can contain fewer items than `limit`, or none, while `next_cursor` is still present, because expired rows are filtered after the read.

## Errors

| Status | Codes |
| --- | --- |
| 400 | `INVALID_QUERY` (unknown or repeated parameter), `INVALID_TIMESTAMP`, `INVALID_RANGE`, `INVALID_LIMIT`, `INVALID_CURSOR`, `INVALID_MACHINE`, `INVALID_EXPERIMENT` |
| 401 | `UNAUTHENTICATED`: no IAM identity reached the function (defence in depth) |
| 403 | API Gateway `{"message":"Forbidden"}` for unsigned or invalid signatures; `FORBIDDEN` for an unapproved principal or a machine not granted |
| 404 | `ROUTE_NOT_FOUND`, `MACHINE_NOT_FOUND`, `TELEMETRY_MISSING` |
| 429 | API Gateway throttling (stage limit 5 req/s, burst 10) |
| 500 | `INTERNAL_ERROR`, generic with no detail |
| 503 | `SERVICE_UNAVAILABLE` (DynamoDB throttling or timeout) and `READ_LIMIT_REACHED`, both with `retry-after: 1` |

Empty history or block results return `200` with `items: []`. Responses are never cached (`cache-control: no-store`).
