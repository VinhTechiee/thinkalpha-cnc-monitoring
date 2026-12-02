# ThinkAlpha Phase 1 AWS parameters

The defaults retain the existing v1 ingest settings and enable operational monitoring. Use the selected Region `ap-southeast-2` and the existing stack name `thinkalpha-dev`. The template does not switch ownership of an existing bucket. [Deployment runbook](DEPLOYMENT_V2.md)

| Parameter | Default | Behavior |
| --- | --- | --- |
| `Environment` | `dev` | Names ThinkAlpha resources. Valid values are `dev` and `prod`. The v1 IoT topic filters are shared, so provision one ingest stack per project unless routing is isolated first. |
| `ExistingDataBucketName` | empty | Empty selects the stack-managed bucket. Use `thinkalpha-raw-2026-vn01` only after verifying it is owned by this project and managed outside this stack. |
| `DaqConfigs` | `synthetic-v1` JSON | Active v1 DAQ map passed to the raw worker. The default uses eight channels at 1,000 Hz, zero interval tolerance, and acoustic V. Keep the complete Lambda environment within the AWS 4 KiB limit. |
| `MaxFutureClockSkewSeconds` | `5` | Rejects status events beyond the permitted future offset from receipt and rejects receipt timestamps too far ahead of the Lambda clock. |
| `RawLambdaMemoryMB` | `1024` | Raw worker memory. |
| `RawLambdaTimeoutSeconds` | `60` | Raw worker timeout and the source of the DynamoDB lease duration. |
| `TelemetryLambdaMemoryMB` | `1024` | Telemetry worker memory. |
| `TelemetryLambdaTimeoutSeconds` | `15` | Telemetry worker timeout. Async delivery is capped at 300 seconds and two function-error retries. |
| `RawQueueBatchSize` | `5` | SQS batch size, 1–10 with no additional batching window. Partial-batch responses remain enabled. |
| `QueueVisibilityTimeoutSeconds` | `360` | Raw source queue visibility. CloudFormation enforces at least six times the raw timeout. |
| `QueueMaxReceiveCount` | `5` | Raw queue redrive limit, 5–10. |
| `LogRetentionDays` | `30` | Retention for raw, telemetry and health Lambda log groups. |
| `EventRetentionDays` | `30` | New telemetry and status history expires relative to the original receipt. TTL is asynchronous. Old rows without `expires_at`, `STATUS`, raw indexes, and S3 objects retain their existing lifetime. |
| `EnableMonitoring` | `true` | Provisions CloudWatch metric alarms. |
| `QueueAgeAlarmSeconds` | `120` | Alarms on the raw queue's oldest approximate age in two consecutive 60-second periods. |
| `EnableOperationalAlerts` | `true` | With monitoring enabled, provisions the encrypted SNS topic, health schedule and function, and SNS actions for CloudWatch alarms. |
| `AlertEmail` | empty | Optional email subscription. The recipient must confirm the SNS invitation. Treat the address as operator contact data. |
| `OfflineThresholdSeconds` | `180` | Age of either device event or receipt that makes an online snapshot stale. Also the grace period from the first observation of an absent snapshot. Explicit offline triggers on the next evaluation. |
| `HealthCheckIntervalMinutes` | `1` | EventBridge evaluation cadence. Detection and notification add scheduler and delivery delay beyond the age threshold. |
| `AlertCooldownSeconds` | `60` | Minimum interval between notifications for a machine across distinct observed outages. A continuous outage is notified once by the application. |
| `MonitoredMachineIds` | `cnc-01` | Comma-separated 1–10 unique v1 machine IDs. The evaluator uses bounded key reads. |

[Template and allowed values](../infra/template.yaml) · [Lambda environment limits](https://docs.aws.amazon.com/lambda/latest/dg/configuration-envvars.html) · [DynamoDB TTL](https://docs.aws.amazon.com/amazondynamodb/latest/developerguide/TTL.html)

The supported raw timeouts are 30, 60, 90 and 120 seconds. The corresponding minimum accepted queue visibility values are 180, 360, 540 and 720 seconds. The worker uses a lease of `timeout + 5 seconds`, skips starting a new S3 record with less than 15 seconds left, and uses two total SDK attempts with 3-second connect and 8-second read timeouts. The remaining-time gate is an admission check. Use the [benchmark](BENCHMARK_PLAN.md) to tune batch size and timeout under slow S3 reads and queue replay. The health worker uses a 20-second timeout and a 25-second DynamoDB lease. It uses one SNS SDK attempt to limit uncertain publish retries. [AWS SQS event-source guidance](https://docs.aws.amazon.com/lambda/latest/dg/services-sqs-configure.html)

Raw failures use the existing raw DLQ. IoT rule delivery failures, terminal async Lambda failures, and EventBridge target delivery failures reach the encrypted `thinkalpha-dev-ingest-failures` queue with four-day retention. Restrict queue read access because failed events can include the original payload. CloudWatch notifies on alarm transitions. Heartbeat deduplication uses a persistent outage ID and lease. SNS Standard can deliver duplicate messages, including after an ambiguous publish, so retain the alert ID for correlation. [SNS encryption](https://docs.aws.amazon.com/sns/latest/dg/sns-server-side-encryption.html)

The queue and topic resource policies require TLS for callers and exclude direct AWS service principals from the network-context deny. Service grants remain constrained by principal and source. [AWS IAM network condition keys](https://docs.aws.amazon.com/IAM/latest/UserGuide/reference_policies_condition-keys.html)

## Development budget

Treat **10 USD/month** as a target to check before enabling an experimental workload. One active monitoring stack uses six standard-resolution alarms and one customer-managed SNS key. As an initial planning figure, six alarms at the published USD 0.10 example rate plus one USD 1/month key is about **USD 1.60/month** before requests, logs, rotations, credits, tax, and any Sydney pricing differences. At one tick per minute, health evaluation runs about 43,200 times per 30 days, with ordinarily two strongly consistent reads per monitored machine each tick. [CloudWatch pricing](https://aws.amazon.com/cloudwatch/pricing/) · [KMS pricing](https://aws.amazon.com/kms/pricing/) · [AWS Pricing Calculator](https://calculator.aws/)

Raw storage and upload volume can dominate. At an illustrative 100 bytes per row, one 1 kHz stream over 8 hours/day for 22 days would generate about 63.4 GB before metadata, replicas, compression or selection. The same assumption at 12 kHz yields about 760 GB. Use measured row widths and run durations, `selected` upload for normal operation, bounded full-upload sessions, and an approved S3 retention policy. Include PUTs for both raw and manifest, MQTT messages, DynamoDB writes, Lambda duration, KMS usage and log ingestion in the Sydney estimate. Check the project plan and spend status in AWS Settings before deployment. [S3 pricing](https://aws.amazon.com/s3/pricing/) · [AWS IoT Core pricing](https://aws.amazon.com/iot-core/pricing/) · [Lambda pricing](https://aws.amazon.com/lambda/pricing/)
