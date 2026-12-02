# ThinkAlpha Step 11 · Stage B operational monitoring

**2026-12-01 · `VERIFIED` · Stack `thinkalpha-dev` `UPDATE_COMPLETE` (Change Set `phase02-monitoring-20261201T084609Z-9eea1d06-b3`)**

## Attempts

Every attempt was approved under Gate B, with conditional execution. Evidence is in `data/restricted/stage-b/`.

| # | Template | First actual failure | Fix |
| --- | --- | --- | --- |
| 1 | Previous template (UsePreviousTemplate) | `OperationalAlertTopicPolicy`: *Policy statement action out of service scope* | SNS topic policies reject `sns:*`. The deny now lists the 8 topic-scoped actions. |
| 2 | `template-b2.json` | Same resource: *Every policy statement must have a unique ID* | Added the Sids `DenyInsecureTransport` and `AllowThinkAlphaAlarms`. |
| 3 | `template-b3.json` (`bb1cd2b4…e341`) | none | `UPDATE_COMPLETE` |

Both failures rolled back cleanly to Stage A (22 resources, original failure-queue policy). Each failed attempt left one KMS key in `PendingDeletion` (`6ee02fff…`, plus the attempt 2 key), with deletion 30 days later. AWS does not charge for keys pending deletion. `infra/stage_b_release.py` builds each template from the live `GetTemplate` output and refuses any change outside `OperationalAlertTopicPolicy`. The live template matched `pinned-r3.json` byte-for-byte before patching. The working `infra/template.yaml` carries the same fix.

The AWS-generated Change Set was checked before execution: **15 Add** (HealthFunction, HealthRole, HealthLogGroup, HealthFunctionEventInvokeConfig, HealthSchedule, HealthSchedulePermission, OperationalAlertKey, OperationalAlertTopic, OperationalAlertTopicPolicy, six alarms) and **1 Modify** (`IngestFailureQueuePolicy`, `Replacement=False`). No table, bucket or ingestion function changed. `AlertEmail` is empty and no subscription was created. All other parameters kept their previous values (Raw/Telemetry 512 MB).

## Deployed configuration (verified)

| Item | Value |
| --- | --- |
| `thinkalpha-dev-health-check` | python3.13, 256 MB, 20 s, same pinned artifact as Stage A; `OFFLINE_THRESHOLD_SECONDS=180`, `ALERT_COOLDOWN_SECONDS=60`, `MONITORED_MACHINE_IDS=cnc-01` |
| Schedule | `thinkalpha-dev-health-schedule`, `rate(1 minute)`, `ENABLED`; target DLQ → `ingest-failures`, 2 retries |
| SNS | `thinkalpha-dev-operational-alerts`, SSE-KMS customer key `b4521f50…` (rotation enabled), 0 subscriptions |
| Alarms | `thinkalpha-dev-{raw-errors, telemetry-errors, health-errors, raw-queue-age, raw-dead-letter, ingest-failures}`, one SNS action each |
| Logs | `/aws/lambda/thinkalpha-dev-health-check`, 30 days |

## Behaviour tests (synthetic, bounded)

Runner: `tests/cloud_integration.py monitoring` (experiment `it-20261201130230-2066`), plus readback of the live state.

| Behaviour | Result |
| --- | --- |
| Scheduled invocation | 6 invocations in ~6 min, 0 errors. A cold start took ~6.4 s, including the first SNS/KMS call. |
| Offline / stale detection | The last heartbeat was at 12:36 UTC. After deployment the first evaluation found `HEARTBEAT_STALE` and published alert `c7832fc0…` at 13:01:12. |
| Outage deduplication | Across two further cycles the `alert_id`, `notified=true` and `last_sent_ms` were unchanged and nothing new was published. |
| Recovery | One synthetic online heartbeat cleared the episode at the next cycle (`alert_id=null`, `notified=false`). |
| New outage | After the 180 s threshold, a new `alert_id` `6ba87c40…` was published at 13:08:05. |
| Cooldown (60 s) | Not reproducible in the cloud, because a second outage needs a heartbeat at least 180 s old, which is always longer than the 60 s cooldown. Covered by `tests/test_health_check.py`. |
| Missing heartbeat (no STATUS row) | Covered by unit tests only. The production `STATUS` row was not deleted. |
| CloudWatch alarm → encrypted SNS | `raw-queue-age` went to ALARM at 13:00:23 because of the deliberately invalid test manifest and "Successfully executed action" on the KMS-encrypted topic. It returned to OK at 13:08:23 when that message moved to the DLQ. |
| SNS publishing | `NumberOfMessagesPublished` = 1 at 13:00 (alarm) and 1 at 13:01 (health). Later points are pending CloudWatch metric delay. There are 0 subscriptions, so delivery to a recipient is **not** verified; it requires an approved email subscription. |
| Failure-queue routing | The policy allows `events.amazonaws.com` from the exact schedule rule. No delivery failures occurred, so the queue stayed empty. |

**Finding (low):** `health_check.handler` logs its "Published operational heartbeat alert" line at INFO, but the logger level is not set. The Lambda runtime default suppresses INFO, so the log group shows only START/END/REPORT. Alert state and SNS metrics remain authoritative. Fix: `LOG.setLevel(logging.INFO)` in the next health release, since HealthFunction is not part of the API release.

## Cost (Sydney list prices, AWS Price List API, 2026-12-01)

| Item | Monthly |
| --- | --- |
| KMS customer key | USD 1.00 |
| 6 standard alarms × USD 0.10 | USD 0.60 |
| Health Lambda: 43,200 invocations × 256 MB × ~0.3 s ≈ 3,240 GB-s × USD 0.0000166667 + requests USD 0.20/M | ≈ USD 0.06 before free tier |
| DynamoDB (~86k small reads/writes), logs, SNS publishes | ≈ USD 0.05 |
| **Stage B total** | **≈ USD 1.7/month** before credits. Stage A idle is under USD 0.10. Ingestion usage is as in the [preflight estimate](STAGE_A_PREFLIGHT_REPORT.md#incremental-costs) (~USD 5.2 for a full single-machine month). |

The 512 MB memory cap also lowers the Stage A Lambda estimate by about half compared with the 1 GB plan.
