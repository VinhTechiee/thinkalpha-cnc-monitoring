# ThinkAlpha v2 Phase 02 deployment plan

**2026-12-01 · AWS project `907813424745` · Sydney `ap-southeast-2` · `thinkalpha-dev`**

Deploy the ingest foundation with the existing bucket as an external input, verify raw and MQTT ingest, then enable operational monitoring. The standalone Lambda and the existing IoT and IAM resources stay outside the stack. This remediation used local evidence and builds. Live observations below come from the previous inventory and require a fresh Gate 0 check. Change-set preparation itself is an AWS write and requires owner approval. [Phase 01 inventory](PROJECT_STATE_REVIEW.md#L26)

## Resource reconciliation

| Observed resource | Proposed ownership and action |
| --- | --- |
| `thinkalpha-dev` and `samcli-deploy1794311881` | Prior inventory recorded `REVIEW_IN_PROGRESS` with zero physical resources and `CREATE_COMPLETE` / `AVAILABLE` with 17 adds for the Week 45 change set. Archive it at Gate 0 because CloudFormation removes sibling change sets when a proposal executes. Never execute the Week 45 change set. Prepare a distinctly named Phase 02 `CREATE` proposal after authorization. [AWS change-set behavior](https://docs.aws.amazon.com/AWSCloudFormation/latest/UserGuide/using-cfn-updating-stacks-changesets-execute.html) |
| `thinkalpha-raw-2026-vn01` | Retain externally managed ownership, objects, versioning, encryption, public-access block and policy. Pass `ExistingDataBucketName=thinkalpha-raw-2026-vn01`. This disables `DataBucket` and `DataBucketPolicy`. Later Console change adds the exact manifest notification after the queue exists. Import would require switching the bucket-ownership model and a separate reconciliation. [Bucket condition](../infra/template.yaml#L121) |
| `cnc-01`, ACTIVE certificate, `ThinkAlpha-CNC01-Policy`, `cnc-01/gateway-config`, `thinkalpha-edge-upload`, `thinkalpha-edge-upload-role` and IoT logging role | Retain and manage externally. The current SAM does not model their lifecycles. The v1 certificate-policy correction is a separate, reviewed operation against the existing policy and certificate. The device remains attached to the existing Thing and role alias. [Live IoT inventory](PROJECT_STATE_REVIEW.md#L38) |
| `thinkalpha-raw-processor` and its execution role | Retain as a separate deployed function. The new SAM name is `thinkalpha-dev-process-block`. The other fixed names are `thinkalpha-dev-ingest-mqtt` and `thinkalpha-dev-health-check`. Logs use their corresponding `/aws/lambda/` names. Roles have generated physical names. The new IoT rule names are `thinkalpha_dev_telemetry` and `thinkalpha_dev_status`. Recheck fixed queue, function, table, log, topic, rule and alarm names before each proposal. `RuleName` requires replacement on an existing rule, so stop and reconcile if either logical ID is already deployed or either name is taken. [TopicRule schema](https://docs.aws.amazon.com/AWSCloudFormation/latest/TemplateReference/aws-resource-iot-topicrule.html) |
| Ingest and monitoring resources | SQS, DynamoDB, SAM functions, IoT Rules, EventBridge, SNS and CloudWatch alarms were absent in Phase 01. Add the resources listed below. API Gateway HTTP and WebSocket have no definitions in this template and follow validated ingest. [Phase 01 matrix](PROJECT_STATE_REVIEW.md#L63) |

The live standalone `$LATEST` package was read in memory and matched Lambda `CodeSha256` `R6fL2f5y9xHPTo4NojRtY2hz04DlAxWgwXm4xSMnwRQ=`. Its 299-byte ZIP has one source file, `lambda_function.py`. Static inspection found one `lambda_handler`, a `json` import and a `200` response with the default `Hello from Lambda!` greeting. It has no SQS record handling or partial-batch response. Its runtime is Python 3.14, timeout 3 s and memory 128 MiB, with no environment variable keys, trigger mapping or async destination. The separate live role grants logging through two attached policies. The SAM worker has a 60 s timeout, four environment keys and scoped S3/SQS/DynamoDB permissions. Importing the standalone would bind a different implementation and name into the new stack. [Live configuration](PROJECT_STATE_REVIEW.md#L36) · [SAM raw worker](../infra/template.yaml#L252)

## Template and Week 45 comparison

The previous `DescribeChangeSet` returned 17 external-bucket `Add` actions. CloudFormation `GetTemplate(Original)` matched the archived Week 45 resource declarations and their properties, except the two packaged Lambda `CodeUri` values. The current offline SAM transform preserved all 17 logical IDs and types under the external path. It produced 39 resources across all conditions from 36 authored declarations. Dependency checks passed for the proposed stages. The 34,601-byte source has SHA-256 `ac85f11fff61f315eeb14a8bd3eecf914764854bd20e41e7965395c88d8e7938`. [Week 45 archive provenance](HANDOFF_V2.md#L20) · [Current template](../infra/template.yaml)

- v2 parameterizes raw memory, timeout, batch size, redrive and log retention. The Sydney rule and the six-times visibility requirement remain in place. The `SafeRawQueueVisibility` assertion was evaluated over all **28** selectable timeout/visibility pairs. It accepted **22** and rejected **6**, exactly matching `visibility >= 6 × timeout` for every pair. The queue policy covers the DLQ for TLS enforcement. The raw handler adds an invocation budget, timeout-aligned lease and persistence-safe manifest validation. [Parameters and rules](../infra/template.yaml#L103) · [Raw handler](../cloud/raw_processor/handler.py#L54)
- v2 adds event TTL and clock-skew settings, condition-based status repair, IoT rule error actions, exact IoT invoke permission scoping, and a separate failure queue. It adds the health Lambda, schedule, KMS-encrypted SNS and six alarms under the monitoring conditions. [Telemetry and persistence](../infra/template.yaml#L278) · [Error routing](../infra/template.yaml#L411) · [Monitoring](../infra/template.yaml#L546)
- The template has no cross-stack imports or exports. The external S3 bucket and IoT device provisioning are operational dependencies. In the disabled managed-bucket branch, the bucket waits for `BlockQueuePolicy` and both the bucket and block tables use retention where declared. The DLQ uses its source queue's deterministic ARN to avoid a circular reference. Each IoT rule depends on `IotErrorRole` and its Lambda invoke permission reads the rule's `Arn` attribute. The role builds both trusted ARNs from the environment and CloudFormation pseudo parameters, which avoids a dependency back to the rules. The health schedule waits for the failure queue policy, and the health function waits for the log group and topic policy. Verify invoke permissions and policies after stack completion before sending traffic. [Raw dependencies](../infra/template.yaml#L133) · [IoT dependencies](../infra/template.yaml#L450)

### Lambda release settings

All three use `python3.13`, `x86_64` and `cloud/`. The dependency is `boto3>=1.40,<2` in `cloud/requirements.txt`. The offline build resolved boto3 1.44.15 and botocore 1.44.15 from the wheel cache. Verify the same dependency versions in the approved release artifact. Legacy Node.js modules are exercised by local compatibility tests. SAM uses the Python handlers. [Lambda runtimes](https://docs.aws.amazon.com/lambda/latest/dg/lambda-runtimes.html) · [Dependencies](../cloud/requirements.txt) · [Template globals](../infra/template.yaml#L127)

| Logical ID | Handler · timeout · memory | Environment settings under this plan |
| --- | --- | --- |
| `RawFunction` | `raw_processor.handler.lambda_handler` · 60 s · 1,024 MiB | `DATA_BUCKET=thinkalpha-raw-2026-vn01`, `BLOCK_TABLE=thinkalpha-dev-blocks`, `DAQ_CONFIGS` default synthetic-v1 at 1,000 Hz, `RAW_LAMBDA_TIMEOUT_SECONDS=60` |
| `TelemetryFunction` | `telemetry_processor.handler.lambda_handler` · 15 s · 1,024 MiB | `EVENT_TABLE=thinkalpha-dev-events`, `METADATA_TABLE=thinkalpha-dev-metadata`, `MAX_FUTURE_CLOCK_SKEW_SECONDS=5`, `EVENT_RETENTION_DAYS=30` |
| `HealthFunction` | `health_check.handler.lambda_handler` · 20 s · 256 MiB | `METADATA_TABLE=thinkalpha-dev-metadata`, `ALERT_TOPIC_ARN` from the stack, `MONITORED_MACHINE_IDS=cnc-01`, `OFFLINE_THRESHOLD_SECONDS=180`, `ALERT_COOLDOWN_SECONDS=60` |

### Exact proposed CloudFormation actions

The expected actions are an offline projection from the SAM transform with `Environment=dev`, `ExistingDataBucketName=thinkalpha-raw-2026-vn01` and the parameters below. Effective counts are 21 for Stage A, 36 for Stage B and 37 with optional Stage C. Independently compare the actual AWS Change Set's logical IDs, parameter values, policy changes and replacements with this inventory before authorizing execution. Require zero removals, replacements or imports. The previous inventory showed zero deployed stack resources.

| Gate | Adds | Modifies | Retains and exclusions |
| --- | --- | --- | --- |
| A · ingest `CREATE`, both monitoring flags `false`, `AlertEmail` empty | **21**. Queues `BlockQueue`, `DeadLetterQueue`, `IngestFailureQueue`. Policies `BlockQueuePolicy`, `IngestFailureQueuePolicy`. Tables `Blocks`, `Events`, `Metadata`. Lambda resources `RawFunction`, `TelemetryFunction`, `RawFunctionBlocks`, `TelemetryFunctionEventInvokeConfig`. Logs `RawLogGroup`, `TelemetryLogGroup`. Roles `RawRole`, `TelemetryRole`, `IotErrorRole`. Rules and permissions `TelemetryFunctionTelemetry`, `TelemetryFunctionStatus`, `TelemetryFunctionTelemetryPermission`, `TelemetryFunctionStatusPermission`. | **0** | External bucket and policy, IoT and IAM resources, named Shadow and standalone Lambda. No bucket creation, import or removal. |
| A follow-up · separately approved S3 and IoT changes | **0** stack resources | Add one external S3 notification. Update the existing IoT certificate policy through a new reviewed policy version after verifying device cutover. | Keep all other notifications, bucket settings, data, Thing, certificate, role alias, IAM role and Shadow. Keep the former IoT policy version available for rollback. |
| B · monitoring `UPDATE`, both flags `true`, `AlertEmail` empty | **15**. `OperationalAlertKey`, `OperationalAlertTopic`, `OperationalAlertTopicPolicy`, `HealthLogGroup`, `HealthRole`, `HealthFunction`, `HealthFunctionEventInvokeConfig`, `HealthSchedule`, `HealthSchedulePermission`, `RawErrorsAlarm`, `TelemetryErrorsAlarm`, `HealthErrorsAlarm`, `RawQueueAgeAlarm`, `RawDeadLetterAlarm`, `IngestFailureAlarm`. | **1**. Add the exact EventBridge sender grant to `IngestFailureQueuePolicy`. | Raw and telemetry resources, data, and external configuration. No replacement expected. |
| Optional C · email | **1**. `OperationalAlertEmail`, once the owner supplies an approved endpoint. | **0** expected within the stack | The recipient confirms the subscription. Leave `AlertEmail` empty without approval. |

Stage A adds `IngestFailureQueue`, `IngestFailureQueuePolicy`, `IotErrorRole` and `TelemetryFunctionEventInvokeConfig` beyond the 17 historical IDs. After resolving parameters and conditions, nine shared resources have changed properties. These are `BlockQueuePolicy`, `Events`, `RawFunction`, `TelemetryFunction`, `TelemetryRole`, both IoT rules and both invoke permissions. Queue visibility and redrive, raw mapping batch size, and both log retention values still resolve to their Week 45 values. The historical comparison uses a common placeholder artifact URI for both transforms. [Historical comparison context](HANDOFF_V2.md#L45)

## Raw pipeline

```mermaid
flowchart LR
    S["S3 manifests/v1/ and .json"] --> Q["SQS block-events"]
    Q --> L["Raw Lambda"]
    Q --> D["SQS block-dlq after 5 receives"]
    L --> T["DynamoDB Blocks"]
    L -->|"Read manifest and raw bytes"| S3["Existing S3 bucket"]
```

1. Use `s3:ObjectCreated:*`, prefix `manifests/v1/` and suffix `.json`, with `arn:aws:sqs:ap-southeast-2:907813424745:thinkalpha-dev-block-events` from `BlockQueueArn`. The queue policy permits `s3.amazonaws.com` on `SendMessage` only for `arn:aws:s3:::thinkalpha-raw-2026-vn01` and source project `907813424745`. It also denies insecure calls by non-service principals. The external notification is applied only after the target queue and policy are verified. [SQS policy](../infra/template.yaml#L158) · [S3 destination permissions](https://docs.aws.amazon.com/AmazonS3/latest/userguide/grant-destinations-permissions-to-s3.html)
2. Keep SSE-SQS, Standard delivery, 360 s visibility for the 60 s worker, a batch size of five and no additional batching window. Retention is four days on the source and fourteen on the raw DLQ. Redrive after five receives and allow redrive only from `block-events`. `ReportBatchItemFailures` returns the failed message IDs. A 15 s remaining-time gate defers new work. Inspect queue age and concurrency under load before changing the defaults. [SQS configuration](../infra/template.yaml#L133) · [Lambda SQS guidance](https://docs.aws.amazon.com/lambda/latest/dg/services-sqs-configure.html)
3. Write raw first with `If-None-Match: *` and the checksum. Write the manifest only after a successful PUT or verified identical raw object. For an existing key verify length and SHA-256 before reusing it. Preserve the current bucket conditional PUT policy and the edge role's scoped no-delete access. The worker fetches the event's manifest version and the latest raw object, then enforces the v1 key, DAQ profile, manifest size, raw length/hash, CSV sequence and timestamp checks. A changed raw version or delete marker from another authorized principal can still affect validation. [Contract](../contracts/v1/README.md#L3) · [Worker](../cloud/raw_processor/handler.py#L54) · [S3 conditional writes](https://docs.aws.amazon.com/AmazonS3/latest/userguide/conditional-writes.html)
4. Use `pk=machine_id#experiment_id#stream_id`, numeric `sk=block_seq` and the manifest SHA-256 as the immutable identity. A 65 s conditional lease and token guard `COMPLETE` / `REJECTED` updates and stale writers. Identical terminal replays are acknowledged. Conflicting manifests and pre-lease malformed inputs retry toward DLQ. Invalid CSV after a valid lease becomes `REJECTED`. Transient AWS failures are retried. Cross-block gap reconciliation remains outside this rollout. [DynamoDB lease](../cloud/raw_processor/aws.py#L36) · [Raw worker outcomes](../cloud/raw_processor/handler.py#L67)

## Telemetry pipeline

- Use mTLS with client ID `cnc-01` and QoS 1. The same lowercase ID must be in the payload and topic `thinkalpha/cnc-01/telemetry` or `thinkalpha/cnc-01/status`. Validate exact equality against `[a-z0-9-]{1,64}`. The uppercase `CNC_01` grant and telemetry topic on the active policy are incompatible with v1. Scope the later policy version to `iot:Connect` for `client/cnc-01`, `iot:Publish` for `topic/thinkalpha/cnc-01/telemetry` and `topic/thinkalpha/cnc-01/status`, and `iot:AssumeRoleWithCertificate` for `rolealias/thinkalpha-edge-upload`. Use the exact Sydney project IoT ARN prefix `arn:aws:iot:ap-southeast-2:907813424745:`. The `alerts` topic needs future processing. Preserve the current attachment, previous policy version, Thing and named Shadow. Obtain existing Data-ATS and Credential Provider hostnames through approved configuration evidence. [IoT policy observation](PROJECT_STATE_REVIEW.md#L38) · [IoT credential flow](https://docs.aws.amazon.com/iot/latest/developerguide/authorizing-direct-aws.html) · [Data Contract v1](../contracts/v1/README.md#L13)
- Each IoT rule provides its own `topic()` and broker `timestamp()` under reserved attributes and filters out payloads already containing them. The exact rule/account-scoped Lambda permissions authorize invocation. The IoT action failure path publishes to `IngestFailureQueue` with `IotErrorRole`. Telemetry async execution has two retries, a 300 s age limit and the same failure destination after exhaustion. Invalid payloads return a validation result and are logged with an error code. Add only one wildcard ingest stack in this project. [IoT routing and permissions](../infra/template.yaml#L477) · [Telemetry return paths](../cloud/telemetry_processor/handler.py#L113)
- Use `pk=MACHINE#cnc-01` and `sk=EVENT#<event_id>` for 30-day event history. Conditional writes keep one row per event, and conflicting payloads under the same event ID are rejected. Update `Metadata` at `sk=STATUS` using the saved event. Timestamps are parsed as UTC, telemetry window end must exceed start, and status validates broker receipt and effective event time with the 5 s skew. An offline Last Will with null event time uses receipt time. The current strict greater-than status ordering leaves the first item current on a timestamp tie. Keep ties out of the smoke fixture and track deterministic tie behavior before production use. [Normalization](../cloud/telemetry_processor/handler.py#L30) · [Conditional status and dedupe](../cloud/telemetry_processor/aws.py#L38)

## IAM and resource policies

Use the owner's approved deploy principal within the existing project SCP/RCP. CloudFormation requires `CAPABILITY_IAM` for generated role names. Packaging needs write/read on the approved artifact prefix. Scope any deployment-role `iam:PassRole` grants to the intended roles and supported service constraints. Keep the edge credentials limited to device runtime. [IAM PassRole guidance](https://docs.aws.amazon.com/IAM/latest/UserGuide/id_roles_use_passrole.html)

| Principal or policy | Permissions, dependencies and review points |
| --- | --- |
| `RawRole` · S3 | `S3Objects.read()` calls `get_object(**args)` and adds `VersionId` when present. The handler passes the manifest notification's `versionId` and reads the latest raw key. `s3:GetObject` covers both v1 prefixes, including unversioned manifest notifications. `s3:GetObjectVersion` covers only `manifests/v1/*`. `RawRole` has no KMS grant. Encrypted data reads require the Gate 0 review of `kms:Decrypt` and `kms:GenerateDataKey`. [S3 adapter](../cloud/raw_processor/aws.py#L15) · [Manifest GET](../cloud/raw_processor/handler.py#L63) · [Raw GET](../cloud/raw_processor/handler.py#L80) · [S3 GetObject permissions](https://docs.aws.amazon.com/AmazonS3/latest/API/API_GetObject.html) |
| `RawRole` · DynamoDB and SQS | `BlockTable.claim()`, `finish()` and `release()` use `update_item()` with lease or token conditions. On a failed claim condition, `get_item(ConsistentRead=True)` distinguishes a duplicate, conflict or live lease. The role grants `dynamodb:UpdateItem` and `GetItem` on `Blocks`. Lambda's event source mapping requires `sqs:ReceiveMessage`, `DeleteMessage` and `GetQueueAttributes` on `BlockQueue`, all present. The handler returns per-message failures. SSE-SQS requires no KMS access. [Lease adapter](../cloud/raw_processor/aws.py#L44) · [Batch response](../cloud/raw_processor/handler.py#L94) · [RawRole](../infra/template.yaml#L350) · [Lambda poller permissions](https://docs.aws.amazon.com/aws-managed-policy/latest/reference/AWSLambdaSQSQueueExecutionRole.html) |
| `TelemetryRole` · DynamoDB | `EventTables.insert_or_get()` uses conditional `put_item()` and strongly consistent `get_item()` on `Events` for deduplication. `apply_status()` uses conditional `put_item()` on `Metadata`, with `get_item()` and a second conditional `put_item()` for legacy snapshot repair. `dynamodb:GetItem` and `PutItem` are granted separately on both tables. The snapshot change is a `PutItem` operation. [Event deduplication](../cloud/telemetry_processor/aws.py#L38) · [Status writes and repair](../cloud/telemetry_processor/aws.py#L50) · [TelemetryRole](../infra/template.yaml#L381) |
| `HealthRole` · DynamoDB and SNS | `DynamoHealthStore.status()` and `alert_state()` use strongly consistent `get_item()` on the `STATUS` and `OPERATIONAL_HEALTH` rows. `save()` conditionally calls `put_item()` for outage lease and revision changes. `SnsAlerts.publish()` calls `publish()` on the configured topic. The role grants the two DynamoDB actions on `Metadata`, `sns:Publish` on that topic and SNS publisher KMS permissions on its key through Sydney SNS. [Health adapter](../cloud/health_check/aws.py#L20) · [Lease and publish flow](../cloud/health_check/handler.py#L115) · [SNS adapter](../cloud/health_check/aws.py#L48) · [HealthRole](../infra/template.yaml#L634) · [SNS publisher KMS permissions](https://docs.aws.amazon.com/sns/latest/dg/sns-key-management.html) |
| IoT invoke and error action | Both Lambda permissions use the corresponding rule's `Arn` attribute and `SourceAccount`. The `IotErrorRole` trust allows `iot.amazonaws.com` with exactly those two source ARNs and the same source project. Its `sqs:SendMessage` grants access only to `IngestFailureQueue`. Both `ErrorAction.Sqs` entries use that role and queue URL. [IoT role, actions and invoke permissions](../infra/template.yaml#L450) · [IoT SQS action requirements](https://docs.aws.amazon.com/iot/latest/developerguide/sqs-rule-action.html) |
| Lambda async failure destinations | `TelemetryFunction` and `HealthFunction` both use a standard SSE-SQS `IngestFailureQueue` destination. The service delivers via each function's execution role, which grants `sqs:SendMessage` to that queue. Each Lambda role also grants `logs:CreateLogStream` and `logs:PutLogEvents` on its own pre-created log group. [Telemetry destination](../infra/template.yaml#L299) · [Health destination](../infra/template.yaml#L693) · [Lambda async destination permissions](https://docs.aws.amazon.com/lambda/latest/dg/invocation-async-retain-records.html) |
| EventBridge invoke and DLQ | `HealthSchedulePermission` allows `events.amazonaws.com` to invoke the health function from the exact rule ARN and source project. The Stage B `IngestFailureQueuePolicy` grants that service `sqs:SendMessage` from the matching schedule ARN and project. Delivery failures use this resource policy. Execution failures use `HealthRole` as described above. [Schedule and invoke permission](../infra/template.yaml#L700) · [Queue policy](../infra/template.yaml#L421) · [EventBridge DLQ permissions](https://docs.aws.amazon.com/eventbridge/latest/userguide/eb-rule-dlq.html) |
| SQS and S3 resource policies | Raw queue S3 sender scope and TLS denials are as above. `IngestFailureQueuePolicy` requires TLS for non-service calls and adds only the exact health schedule ARN/project sender in Stage B. The external bucket keeps its verified TLS, conditional-write and public-access settings. The disabled managed branch policy has a TLS deny and a v1 conditional PUT deny. [Raw policy](../infra/template.yaml#L158) · [Managed policy](../infra/template.yaml#L210) · [Failure policy](../infra/template.yaml#L421) |
| KMS and SNS policies | The CMK delegates administration to the project principal. CloudWatch encryption and SNS publish grants are scoped to the ThinkAlpha alarm ARN prefix and project. The SNS policy denies insecure non-service calls. Verify actual encrypted deliveries from both health Lambda and CloudWatch. [KMS and topic policies](../infra/template.yaml#L541) |
| Existing device upload role | Trusts Credentials Provider scoped to the exact alias and project. `s3:PutObject` and `s3:GetObject` apply only to `raw/v1/cnc-01/*` and `manifests/v1/cnc-01/*`. Device credentials stay separate from the Lambda execution roles. [Live role policy evidence](PROJECT_STATE_REVIEW.md#L39) |

The source audit found no missing action for the three handlers with SSE-S3 data objects and the current SSE-SQS queues. The IoT wildcard trust was excessive and is now exact. The application roles still have broader resource access than their individual calls. `RawRole` can read any machine's v1 keys and update any row in `Blocks`, matching the multi-machine input design. `TelemetryRole` can read or put any `Events` item, including keys outside the application's `MACHINE#…` and `EVENT#…` key scheme. `TelemetryRole` and `HealthRole` can read or put any item in shared `Metadata`, including each other's rows. Health access also extends beyond the configured machine list. The adapters enforce `STATUS` and `OPERATIONAL_HEALTH` in code. DynamoDB's `LeadingKeys` condition can bound partition keys, and these rows share a partition key. These residual permissions are documented for owner review. [Raw key and identity validation](../cloud/raw_processor/handler.py#L54) · [Telemetry event keys](../cloud/telemetry_processor/handler.py#L60) · [Telemetry status key](../cloud/telemetry_processor/aws.py#L50) · [Health keys](../cloud/health_check/aws.py#L9) · [DynamoDB IAM conditions](https://docs.aws.amazon.com/amazondynamodb/latest/developerguide/specifying-conditions.html)

## Operational monitoring

Enable Stage B after a current, valid `STATUS` has been written. The EventBridge rule runs every minute. The health worker uses a 180 s age threshold, 60 s notification cooldown, 25 s conditional lease and outage ID. Explicit offline is evaluated at the next tick. A missing snapshot has a grace period, and replayed stale device timestamps do not make a machine healthy. EventBridge delivery retries twice within 120 s and sends exhausted delivery to the failure queue. The health Lambda has a separate one-retry, 120 s async execution failure path. Queue retention is four days. [Health logic](../cloud/health_check/handler.py#L37) · [Schedule and failures](../infra/template.yaml#L666)

The six alarms cover raw, telemetry and health Lambda Errors, raw queue age of at least 120 s for two 60 s periods, and visible messages in each failure queue. The latter two count the raw DLQ and the ingest-failure queue independently. The alarms use `notBreaching` for missing data, so quiet alarms alone cannot certify ingestion. Verify alarm actions only after the topic and topic policy exist. The SNS topic uses a rotating CMK. Treat delivery as at-least-once and correlate operational alerts by their outage ID. [Alarm definitions](../infra/template.yaml#L727) · [CloudWatch notifications](https://docs.aws.amazon.com/AmazonCloudWatch/latest/monitoring/Notify_Users_Alarm_Changes.html)

## Owner approval and execution runbook

### Gate 0 · repeat read-only checks

In **AWS Settings → View all projects → ThinkAlpha → Overview → Additional Info**, confirm project `907813424745` and selected Region `ap-southeast-2`. In **Billing**, confirm plan and spend status. Recheck names against Phase 01 and use existing endpoint provisioning evidence. `DescribeEndpoint` can provision on first use. Use a restricted local audit directory outside the checkout for the read-only evidence. [Existing inventory](PROJECT_STATE_REVIEW.md#L26) · [IoT endpoint behavior](https://docs.aws.amazon.com/cli/latest/reference/iot/describe-endpoint.html)

```powershell
$profile = 'thinkalpha'
$region = 'ap-southeast-2'
$projectId = '907813424745'
$stack = 'thinkalpha-dev'
$dataBucket = 'thinkalpha-raw-2026-vn01'
$awsArgs = @('--profile', $profile, '--region', $region, '--no-cli-pager')
$identity = aws sts get-caller-identity @awsArgs --query Account --output text
if ($LASTEXITCODE -ne 0 -or $identity -ne $projectId) { throw 'Unexpected STS project' }
aws freetier get-account-plan-state @awsArgs
aws cloudformation describe-stacks @awsArgs --stack-name $stack --query 'Stacks[0].StackStatus'
aws cloudformation list-stack-resources @awsArgs --stack-name $stack
aws cloudformation list-change-sets @awsArgs --stack-name $stack
$auditRoot = (Resolve-Path -LiteralPath (Read-Host 'Approved restricted local audit directory') -ErrorAction Stop).Path
$auditDir = (New-Item -ItemType Directory -Path (Join-Path $auditRoot ('thinkalpha-phase02-' + [DateTime]::UtcNow.ToString('yyyyMMdd-HHmmss-fff'))) -ErrorAction Stop).FullName
$auditEncoding = [System.Text.UTF8Encoding]::new($false)

function Save-Phase02AuditJson([string] $file, [scriptblock] $read) {
    $json = & $read
    if ($LASTEXITCODE -ne 0 -or -not $json) { throw "Unable to capture $file" }
    $body = $json -join "`n"
    $parsed = ConvertFrom-Json -InputObject $body -ErrorAction Stop
    [IO.File]::WriteAllText((Join-Path $auditDir $file), $body, $auditEncoding)
    return $parsed
}
```

#### Verify the external data bucket

Require a successful `HeadBucket` with expected owner `907813424745` and a returned `BucketRegion` of `ap-southeast-2`. Capture all existing notifications, including empty configuration, and inspect for overlap with `manifests/v1/` and `.json`. Record the default `SSEAlgorithm`, any KMS key identifier and `BucketKeyEnabled`. Inspect all four bucket-level Public Access Block flags and reconcile any difference from the prior all-`true` baseline with the owner before proceeding. Stop on a failed owner, Region or configuration read. Keep this check read-only. [HeadBucket](https://docs.aws.amazon.com/cli/latest/reference/s3api/head-bucket.html) · [Prior bucket configuration](PROJECT_STATE_REVIEW.md#L33)

```powershell
$bucketArgs = @('--bucket', $dataBucket, '--expected-bucket-owner', $projectId)
$bucketHead = Save-Phase02AuditJson 'bucket-head.json' { aws s3api head-bucket @awsArgs @bucketArgs --output json }
if ($bucketHead.BucketRegion -ne 'ap-southeast-2') { throw 'Unexpected data bucket Region' }
$notifications = Save-Phase02AuditJson 'bucket-notifications.json' { aws s3api get-bucket-notification-configuration @awsArgs @bucketArgs --output json }
$encryption = Save-Phase02AuditJson 'bucket-encryption.json' { aws s3api get-bucket-encryption @awsArgs @bucketArgs --output json }
$publicAccess = Save-Phase02AuditJson 'bucket-public-access-block.json' { aws s3api get-public-access-block @awsArgs @bucketArgs --output json }
$encryption.ServerSideEncryptionConfiguration.Rules | ConvertTo-Json -Depth 10
$publicAccess.PublicAccessBlockConfiguration | ConvertTo-Json
```

If the default or relevant existing object versions use `aws:kms` or `aws:kms:dsse`, identify the exact Sydney key ARNs. Bucket defaults alone do not establish how earlier versions or uploads with encryption overrides are encrypted. Inspect approved raw keys and manifest versions with read-only `head-object` where needed. Record the effective algorithms and keys. Review role policies, key policies and applicable grants with `kms describe-key`, `kms get-key-policy` and `kms list-grants`. For `RawRole`, check `kms:Decrypt` for raw and versioned manifest reads. The S3 encryption guide lists `Decrypt` for downloads, and the `GetObject` API reference also lists `kms:GenerateDataKey`. Check both against the exact key and resolve the applicable grant before approval. For `thinkalpha-edge-upload-role`, check `kms:GenerateDataKey` for PUT and also `kms:Decrypt` for verification GET or multipart upload if used. If authorization depends on the S3 encryption context, account for the bucket ARN when S3 Bucket Keys are used and the object ARN otherwise. The current template and previously observed upload policy lack KMS grants. Hold Stage A for any applicable gap and review it separately. [S3 KMS permissions and encryption context](https://docs.aws.amazon.com/AmazonS3/latest/userguide/UsingKMSEncryption.html) · [GetObject API permissions](https://docs.aws.amazon.com/AmazonS3/latest/API/API_GetObject.html) · [Upload role evidence](PROJECT_STATE_REVIEW.md#L39)

#### Preserve the Week 45 change set

Capture this read-only archive at Gate 0 and verify it is complete before executing any new proposal. CloudFormation deletes sibling change sets when a proposal executes. Keep the full unfiltered and paginated `DescribeChangeSet` JSON with property values, the original submitted template, and separate parameter and resource change JSON. A successful archive must identify the historical change set and contain its template and change details. If the change set is unavailable, reconcile the missing evidence with the owner before execution. Never execute the historical change set. [DescribeChangeSet](https://docs.aws.amazon.com/cli/latest/reference/cloudformation/describe-change-set.html) · [GetTemplate](https://docs.aws.amazon.com/cli/latest/reference/cloudformation/get-template.html) · [Sibling change-set deletion](https://docs.aws.amazon.com/AWSCloudFormation/latest/UserGuide/using-cfn-updating-stacks-changesets-execute.html)

```powershell
$week45 = 'samcli-deploy1794311881'
$historical = Save-Phase02AuditJson 'week45-describe-change-set.json' {
    aws cloudformation describe-change-set @awsArgs --stack-name $stack --change-set-name $week45 --include-property-values --output json
}
$week45ArnPattern = "^arn:aws:cloudformation:${region}:${projectId}:changeSet/$week45/[^/]+$"
if ($historical.ChangeSetId -notmatch $week45ArnPattern -or $historical.StackName -ne $stack -or
    $historical.ChangeSetName -ne $week45 -or $historical.NextToken -or -not $historical.Changes) {
    throw 'Week 45 change-set evidence is incomplete or unexpected'
}
$original = Save-Phase02AuditJson 'week45-get-template-original.json' {
    aws cloudformation get-template @awsArgs --stack-name $stack --change-set-name $historical.ChangeSetId --template-stage Original --output json
}
if ($original.TemplateBody -isnot [string] -or -not $original.TemplateBody.Trim()) { throw 'Missing Week 45 template body' }
[IO.File]::WriteAllText((Join-Path $auditDir 'week45-template-original.yaml'), $original.TemplateBody, $auditEncoding)
ConvertTo-Json -InputObject @($historical.Parameters) -Depth 100 | Set-Content -LiteralPath (Join-Path $auditDir 'week45-parameters.json') -Encoding UTF8 -ErrorAction Stop
ConvertTo-Json -InputObject @($historical.Changes) -Depth 100 | Set-Content -LiteralPath (Join-Path $auditDir 'week45-resource-changes.json') -Encoding UTF8 -ErrorAction Stop
```

### Gate A · prepare the ingest proposal after upload and change-set approval

Run from the repository root after the Gate 0 bucket checks pass and the stack inventory confirms zero deployed resources. Obtain owner approval for an existing private Sydney artifact bucket separate from the data bucket, packaging and proposal creation. The owner separately approves execution. [Packaging runbook](DEPLOYMENT_V2.md#L19) · [CloudFormation change set CLI](https://docs.aws.amazon.com/cli/latest/reference/cloudformation/create-change-set.html)

```powershell
$status = aws cloudformation describe-stacks @awsArgs --stack-name $stack --query 'Stacks[0].StackStatus' --output text
if ($LASTEXITCODE -ne 0 -or $status -ne 'REVIEW_IN_PROGRESS') { throw 'Reconcile the current stack first' }
$resourceCount = aws cloudformation list-stack-resources @awsArgs --stack-name $stack --query 'length(StackResourceSummaries)' --output text
if ($LASTEXITCODE -ne 0 -or $resourceCount -ne '0') { throw 'Expected zero deployed stack resources' }
$artifactBucket = Read-Host 'Approved existing private Sydney artifact bucket'
if (-not $artifactBucket -or $artifactBucket -eq $dataBucket) { throw 'Select the approved artifact bucket' }
$artifactRegion = aws s3api head-bucket @awsArgs --bucket $artifactBucket --expected-bucket-owner $projectId --query BucketRegion --output text
if ($LASTEXITCODE -ne 0 -or $artifactRegion -ne $region) { throw 'Artifact bucket ownership or Region check failed' }
$release = [DateTime]::UtcNow.ToString('yyyyMMdd-HHmmss-fff')
$packaged = ".aws-sam/phase02/packaged-$release.yaml"
sam package --template-file .aws-sam/phase02/final-review/build/template.yaml --s3-bucket $artifactBucket --s3-prefix "$stack/phase02/$release" --output-template-file $packaged --profile $profile --region $region
if ($LASTEXITCODE -ne 0) { throw 'Package upload failed' }
if ((Get-Item -LiteralPath $packaged).Length -gt 51200) { throw 'Review an approved private Sydney TemplateURL before continuing' }
$phaseA = "phase02-ingest-$release"
$phaseAId = aws cloudformation create-change-set @awsArgs --stack-name $stack --change-set-name $phaseA --change-set-type CREATE --on-stack-failure ROLLBACK --template-body "file://$packaged" --capabilities CAPABILITY_IAM --parameters 'ParameterKey=Environment,ParameterValue=dev' "ParameterKey=ExistingDataBucketName,ParameterValue=$dataBucket" 'ParameterKey=EnableMonitoring,ParameterValue=false' 'ParameterKey=EnableOperationalAlerts,ParameterValue=false' --query Id --output text
if ($LASTEXITCODE -ne 0) { throw 'Change-set creation failed' }
aws cloudformation wait change-set-create-complete @awsArgs --stack-name $stack --change-set-name $phaseAId
aws cloudformation describe-change-set @awsArgs --stack-name $stack --change-set-name $phaseAId --query '{Id:ChangeSetId,Status:Status,Execution:ExecutionStatus,Reason:StatusReason,Changes:Changes[].ResourceChange.[Action,LogicalResourceId,ResourceType,Replacement]}'
```

1. **CloudFormation → Stacks → thinkalpha-dev → Change sets.** Match the full new `$phaseAId` and name, `CREATE_COMPLETE` / `AVAILABLE`, the 21 expected logical IDs and `Add` actions, and approved parameters. Examine IAM, resource ownership and all reported changes. Verify the Week 45 archive is complete. After separate execution approval, execute only the reviewed `phase02-ingest-*` proposal and wait for `CREATE_COMPLETE`. Review stack Events and Outputs. Verify the raw mapping, queue policy, three tables and TTL, both named IoT rules and their invoke grants before allowing test traffic. During approved smoke testing, verify the IoT error action reaches `IngestFailureQueue`.
2. **S3 → thinkalpha-raw-2026-vn01 → Properties → Event notifications.** Capture the current configuration, check for overlapping destinations, and after separate approval add `thinkalpha-dev-manifests-v1`. Select **All object create events**, prefix `manifests/v1/`, suffix `.json`, and destination SQS `BlockQueueArn` from the completed stack. Preserve other notifications. Verify the saved configuration with Gate 0. S3 validates destinations and emits a test notification that the raw worker already recognizes. A CLI PUT replaces the whole configuration, so preserve every unrelated notification in any approved CLI update. [S3 notification API](https://docs.aws.amazon.com/AmazonS3/latest/API/API_PutBucketNotificationConfiguration.html)
3. **IoT Core → Things → cnc-01 → Certificates, then Security → Policies → ThinkAlpha-CNC01-Policy.** Confirm the current attachment and active device configuration. After separate policy approval, create and review the least-privilege policy version described above and coordinate selection of its default version with the client's `cnc-01` cutover. Keep the prior version available. Verify the existing `thinkalpha-edge-upload` alias and both endpoint records. Use an approved device session for MQTT and the credential exchange. Complete the Stage A acceptance checks before enabling monitoring.

### Gate B · prepare the monitoring proposal after Stage A acceptance

Use the same approved packaged file retained from Gate A and the same `$awsArgs` and `$stack`. Reconfirm the stack before preparing this separately approved `UPDATE`. The previous values are preserved for all parameters except the two flags. For optional email, prepare a later reviewed update in the Console after Stage B with the intended recipient and the other parameter values preserved.

```powershell
$status = aws cloudformation describe-stacks @awsArgs --stack-name $stack --query 'Stacks[0].StackStatus' --output text
if ($LASTEXITCODE -ne 0 -or $status -notin @('CREATE_COMPLETE', 'UPDATE_COMPLETE')) { throw 'Stage A is not stable' }
$parameterKeysJson = aws cloudformation describe-stacks @awsArgs --stack-name $stack --query 'Stacks[0].Parameters[].ParameterKey' --output json
if ($LASTEXITCODE -ne 0) { throw 'Unable to read existing parameter keys' }
$parameterKeys = ($parameterKeysJson -join [Environment]::NewLine) | ConvertFrom-Json
$phaseBParameters = foreach ($key in $parameterKeys) {
    if ($key -in @('EnableMonitoring', 'EnableOperationalAlerts')) {
        @{ ParameterKey = $key; ParameterValue = 'true' }
    } else {
        @{ ParameterKey = $key; UsePreviousValue = $true }
    }
}
$phaseBName = 'phase02-monitoring-' + [DateTime]::UtcNow.ToString('yyyyMMdd-HHmmss-fff')
$phaseBFile = ".aws-sam/phase02/$phaseBName.json"
ConvertTo-Json -InputObject @($phaseBParameters) | Set-Content -LiteralPath $phaseBFile -Encoding Ascii
$phaseBId = aws cloudformation create-change-set @awsArgs --stack-name $stack --change-set-name $phaseBName --change-set-type UPDATE --template-body "file://$packaged" --capabilities CAPABILITY_IAM --parameters "file://$phaseBFile" --query Id --output text
if ($LASTEXITCODE -ne 0) { throw 'Monitoring change-set creation failed' }
aws cloudformation wait change-set-create-complete @awsArgs --stack-name $stack --change-set-name $phaseBId
aws cloudformation describe-change-set @awsArgs --stack-name $stack --change-set-name $phaseBId --query '{Id:ChangeSetId,Status:Status,Execution:ExecutionStatus,Reason:StatusReason,Changes:Changes[].ResourceChange.[Action,LogicalResourceId,ResourceType,Replacement]}'
```

Open **CloudFormation → Stacks → thinkalpha-dev → Change sets** and verify the exact `$phaseBId`, 15 expected added logical IDs, and only the `IngestFailureQueuePolicy` modification with `Replacement=False`. After separate approval, execute the approved Stage B proposal, wait for `UPDATE_COMPLETE`, then inspect **EventBridge → Rules**, **SNS → Topics** and **CloudWatch → Alarms**. Confirm the KMS key, six alarm actions and health failure destination before testing alert delivery. Apply the same independent review to optional Stage C and require only `Add OperationalAlertEmail`.

## Rollback and acceptance

- Keep producers paused through the initial stack creation. On a failed create, inspect the first failed CloudFormation event and rollback state. The three tables have `DeletionPolicy` and `UpdateReplacePolicy` `Retain` and may require orphan reconciliation. Queues and log groups lack retention attributes on stack removal. Avoid blanket stack deletion, queue purges and automatic re-creation after `ROLLBACK_COMPLETE`. Reconcile exact physical resources with the owner. The bucket is outside the stack. [Retention attribute](https://docs.aws.amazon.com/AWSCloudFormation/latest/TemplateReference/aws-attribute-deletionpolicy.html) · [Table declarations](../infra/template.yaml#L304)
- If traffic must stop after deployment, pause device publishers and new writes, then use separately approved containment. Remove only the newly added notification or restore its reviewed prior configuration while preserving other routes. Roll back the IoT default policy version with the device configuration in sync. Preserve S3 data, queued messages and table records. If Stage B fails, return to the Stage A configuration through CloudFormation rollback or a reviewed update. Disabling the monitoring conditions removes conditional resources, including the KMS key subject to the configured pending-deletion period. Review those removals before using this rollback. [KMS configuration](../infra/template.yaml#L541)

| Gate | Pass evidence |
| --- | --- |
| A · configuration | `CREATE_COMPLETE`, the 21 expected resources, both stack queue outputs, SQS policy conditions for this bucket/account, visibility 360, receive limit five, enabled raw mapping with `ReportBatchItemFailures`, three active DynamoDB tables, events TTL enabled and both enabled IoT Rules invoking the correct function. Verify the external S3 filter and target ARN after the Console change. |
| A · raw | Separately approve a unique experiment under `cnc-01`. Use matching v1 CSV and manifest fixtures with the experiment, raw key and checksum verified. With the authorized writer, PUT raw first and manifest second. Observe SQS delivery and a `COMPLETE` Blocks row with matching identity and hash. A repeat key fails the conditional write. If authorized to test duplicate delivery, replay the same event through the approved test route and verify one terminal record. Use a separate malformed fixture for `REJECTED` or a pre-lease poison manifest for DLQ. Record expected retry behavior, log error codes and queue outcome. Observe existing queue attributes without consuming or purging messages. [Fixtures](../tests/fixtures/) |
| A · device and telemetry | Using the actual existing device certificate, verify bounded credential exchange with the role alias, permitted scoped S3 access and denied out-of-scope access. Keep credential responses private. Verify publish and Last Will with `cnc-01`, stable event IDs, one Events record per identical event, preserved first receipt/TTL and an accepted `STATUS` update. Verify a conflicting duplicate, older status and future status do not advance `STATUS`. Capture broker-to-database evidence with event IDs. A Console test-client publish can exercise cloud routing separately from device authentication. |
| B · operations | Observe scheduled invocation and healthy status. With an approved synthetic outage, verify one stable outage ID per continuous episode, encrypted SNS delivery, recovery, and the two failure paths. Record actual alarm state transitions and actions for the six configured alarms using a controlled dev run. Verify subscription confirmation and receipt if the optional email stage is enabled. Idle alarms alone do not pass. [Benchmark and evidence criteria](BENCHMARK_PLAN.md) |

## Cost and local evidence

Use the Sydney rates and current plan in AWS Pricing Calculator against the development target of USD 10 per month. Stage A cost drivers are S3 storage, retained versions and requests, SQS requests, Lambda execution and logs, IoT messages, and DynamoDB on-demand reads/writes. At an illustrative 100 bytes/row, 1,000 Hz for 8 h/day and 22 days produces 63.36 GB raw. With 10 s blocks, that is 63,360 blocks and at least 126,720 raw/manifest PUTs before retries. Use selected uploads and a bounded smoke fixture. Stage B adds six alarms, one CMK, SNS requests and about 43,200 scheduled invocations per 30 days. A healthy single machine uses roughly two strongly consistent reads per poll. Confirm credits, request rates, retention and lifecycle decisions with the owner before widening capture. The estimate is an input model based on assumptions about row width and duty cycle. [Parameter budget](PARAMETERS_V2.md#development-budget) · [AWS Pricing Calculator](https://calculator.aws/) · [CloudWatch pricing](https://aws.amazon.com/cloudwatch/pricing/) · [KMS pricing](https://aws.amazon.com/kms/pricing/)

Run the local regression commands from the repository root. The verifier and build outputs are in the ignored `.aws-sam/phase02/final-review/` directory. The verifier invokes the installed SAM translator with a placeholder S3 URI, evaluates the template conditions and rules, and checks effective properties and dependencies. The build uses the existing local wheel cache.

```powershell
$samPython = 'C:/Program Files/Amazon/AWSSAMCLI/runtime/python.exe'
& $samPython -B -c "import runpy, sys; sys.path[:0] = ['.', 'cloud']; sys.argv = ['unittest', 'discover', '-s', 'tests', '-v']; runpy.run_module('unittest', run_name='__main__')"
node --test tests/cloud.test.js

$reviewDir = '.aws-sam/phase02/final-review/validate-cli'
New-Item -ItemType Directory -Force $reviewDir | Out-Null
$env:__SAM_CLI_APP_DIR = (Resolve-Path $reviewDir).Path
$env:SAM_CLI_TELEMETRY = '0'
$env:AWS_EC2_METADATA_DISABLED = 'true'
sam validate --lint --template-file infra/template.yaml --region ap-southeast-2

$env:__SAM_CLI_APP_DIR = (Resolve-Path '.aws-sam/phase02/final-review').Path
$env:PIP_NO_INDEX = '1'
$env:PIP_FIND_LINKS = (Resolve-Path '.aws-sam/week47-review/wheels').Path
$env:Path = 'C:\Program Files\Amazon\AWSSAMCLI\runtime;' + $env:Path
sam build --template-file infra/template.yaml --build-dir .aws-sam/phase02/final-review/build
& $samPython -B .aws-sam/phase02/final-review/verify.py .aws-sam/phase02/final-review/build
```

| Phase 02 check | Exit code | Result |
| --- | --- | --- |
| Python 3.13.16 unittest discovery | `0` | **54 passed**, including the raw fixtures, deduplication and outage lease paths. |
| Node.js 22.20.0 compatibility suite | `0` | **10 passed**. |
| SAM CLI 1.171.0 `validate --lint` | `0` | Valid SAM template, zero lint findings. |
| SAM CLI 1.171.0 offline `build` | `0` | Three packages built. The un-packaged build template is 40,410 bytes. |
| Offline SAM transform, dependency and build verification | `0` | SAM translator 1.115.0. Stage A adds 21. Stage B adds 15 and changes `IngestFailureQueuePolicy`. Optional Stage C adds only `OperationalAlertEmail`. No dependency cycles. Both IoT invoke grants and all failure routes match. Three local packages verified. **28 visibility pairs tested, 22 valid, 6 rejected**. |

The rejected timeout/visibility pairs in seconds were `(60, 180)`, `(90, 180)`, `(90, 360)`, `(120, 180)`, `(120, 360)` and `(120, 540)`. The first Python invocation using `-B -m unittest discover -s tests -v` exited `1` because the embedded interpreter ignored `PYTHONPATH`. The first SAM lint and build commands each exited `1` after reporting successful work because the sandbox blocked access to SAM's global metadata directory. The isolated settings above resolved the CLI exits. The offline verifier was rerun after adding the placeholder artifact URI and handling the historical template's `Fn::Sub` variable map.

Stage A is ready for owner review. Gate 0, including the historical archive and bucket and KMS checks, remains pending. Any execution requires a separate review of the actual AWS Change Set and owner approval. The live integration tests follow deployment approval.
