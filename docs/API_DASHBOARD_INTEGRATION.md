# Dashboard integration guide (future work)

Dashboard and WebSocket are out of scope for Step 12. This guide states what a future dashboard must do to use the deployed API safely.

## Endpoint and authentication

- The base URL comes from the CloudFormation stack output `HttpApiUrl` of `thinkalpha-dev` (Sydney). Read it from the stack; do not hard-code it.
- Every request must be SigV4-signed for service `execute-api`, Region `ap-southeast-2`, using **temporary** credentials.
- **Local and desktop tools** (Python, Node.js, Grafana plugins on a workstation): use the AWS SDK default credential chain after `aws login` or IAM Identity Center. Python example: `botocore.auth.SigV4Auth(credentials, "execute-api", "ap-southeast-2")`, as in `tests/api_integration.py`.
- **Browser dashboards:** never embed access keys. The recommended path is a Cognito **Identity Pool** with an authenticated role limited to `execute-api:Invoke` on `arn:aws:execute-api:ap-southeast-2:907813424745:{api-id}/dev/GET/v1/*`. Users sign in through a Cognito User Pool or an approved IdP, and the browser signs with the SDK (`@aws-sdk/signature-v4`). This needs a separate approval (new identity infrastructure). The authenticated role's unique ID must then be added to `ApiReaderGrants` with its machine list.
- **CORS** is deliberately off. When a dashboard origin is approved, configure `CorsConfiguration` on the HTTP API with that exact origin, `GET` only, and the headers `authorization, x-amz-date, x-amz-security-token, x-amz-content-sha256`. Never use `*`.

## Polling pattern (until WebSocket exists)

| View | Call | Interval |
| --- | --- | --- |
| Machine status tile | `GET …/status` | 10–15 s; show `state` and `age_seconds`, and treat `stale`/`unknown` as alerts |
| Live feature value | `GET …/telemetry/latest` | 5 s (telemetry is produced about every 10 s) |
| Trend chart | `GET …/telemetry?from&to&limit=100` and follow `next_cursor` | On load and range change. Data arrives newest first, so reverse it for plotting. |
| Experiment blocks | `GET …/experiments/{id}/blocks?limit=100` | On demand |

Stay under the stage limit of 5 req/s per stage. A single dashboard polling the three tiles above uses about 0.4 req/s. On `429` or `503`, honour `retry-after` and back off exponentially. Treat `next_cursor` as opaque, and restart pagination after `400 INVALID_CURSOR`, because cursors expire after 15 minutes.

## Latency expectations

The project target is a dashboard update in under 2 s. That target is not yet proven end to end. Measured HTTP API latency is in [API_TEST_REPORT.md](API_TEST_REPORT.md). End-to-end freshness = edge publish interval + MQTT/IoT Rule/Lambda ingestion (seconds) + GSI propagation (typically under 1 s) + polling interval + API latency. Measuring sensor-to-dashboard latency needs the real gateway and is part of the [benchmark plan](BENCHMARK_PLAN.md).

## Display rules

- Show `value` with `unit`. If `unit` is null, show the flag `UNIT_UNREGISTERED`; do not guess a unit.
- Show `quality_flags`. Data flagged `SYNTHETIC` must be labelled as synthetic and never presented as a CNC measurement.
- Times are UTC. Convert for display only.
