# ThinkAlpha v2 Phase 01 project state review

**2026-12-01 · Target `thinkalpha-dev` · Asia Pacific (Sydney), `ap-southeast-2`**

Live AWS inventory completed using the refreshed `thinkalpha` session. `thinkalpha-dev` is a CloudFormation review placeholder with **zero deployed stack resources**. The existing S3 bucket, IoT Thing, certificate and role alias are provisioned outside the stack. A standalone Python 3.14 Lambda has no event mapping and differs from the repository raw worker. The first missing ingestion step is the Sydney ingest foundation and its S3 manifest-to-SQS connection. The device policy also blocks the v1 client identity and role-alias exchange. Phase 02 awaits project-owner review.

## Repository status and Week 47 comparison

- Git reports `No commits yet on master`. There are no refs, remotes or staged entries. The 57 pre-existing repository files are untracked. There is no commit history or Git diff against 2026-11-24. The dated state notes and handoff provide the Week 47 comparison. [State notes](../THINKALPHA_CURRENT_STATE.md#L3) · [Handoff](HANDOFF_V2.md)
- `cloud/` contains the three Python Lambda handlers and legacy Node.js adapters. `infra/template.yaml` defines the ingest and operational stack. `edge/` contains the versioned profiles, nominal TPF helper, synthetic acquisition, CSV replay and SQLite spool. `dashboard/` contains a placeholder. The review read the handoff, deployment runbook, architecture and Data Contract v1. [Template](../infra/template.yaml#L133) · [Architecture](architecture.md) · [Runbook](DEPLOYMENT_V2.md) · [Contract](../contracts/v1/README.md)
- Verified the 31-file Week 45 archive SHA-256 `aae3cd7bee54f7c132312e8224ac9bb8ec39cee60e420c79bd13dd4aff187b21`. Ten of those files differ byte-for-byte from the current checkout. The v1 contract document matches the archive. This archive establishes an earlier file comparison. [Baseline provenance](HANDOFF_V2.md#L20)
- The recorded post-Week-47 implementation adds 11 Python tests for B4.1. It produces nominal 1,000 Hz fixture data, replays closed v1 CSV, and commits raw bytes, manifest bytes and sequence state together. The source and configuration were preserved during this review. [Acquisition](../edge/acquisition.py#L50) · [Spool](../edge/spool.py#L67) · [B4.1 tests](../tests/test_edge_acquisition.py)

## Local verification

| Check | Week 47 reported result | Phase 01 observed result |
| --- | --- | --- |
| Python unittest discovery | 43 passing | **54 passing**, including 11 B4.1 tests. Used Python 3.13.16 from the SAM installation with the repository and `cloud/` on the import path. |
| `node --test tests/cloud.test.js` | 10 passing | **10 passing** on Node.js 22.20.0. |
| `sam validate --lint --template-file infra/template.yaml --region ap-southeast-2` | cfn-lint clean | **Passed** with SAM CLI 1.171.0 and isolated local SAM metadata. |
| Lambda packages | 3 built | **3 existing packages verified** in `.aws-sam/week47-review/offline-build`. Each handler imports, its source and shared validator match the checkout, and boto3 is present. Validation was rerun for this review. Package builds were inspected from the previous run. |
| Alarm definitions | 6 | **6 locally** with monitoring and operational alerts on. The live Sydney alarm inventory returned zero metric and zero composite alarms. |

Template SHA-256 `17a2b5a2a7c752e5def3203059e4aeba3402d7fd524d22b7aaf9da18880fa00e`. The Phase 01 local tests exercise in-process adapters, synthetic v1 fixtures and injected failures. The live follow-up inspected the current AWS configuration and recorded activity. [Baseline test record](HANDOFF_V2.md#L45) · [Test source](../tests/) · [Alarm definitions](../infra/template.yaml#L727)

## AWS authentication and resource inventory

`aws sts get-caller-identity --profile thinkalpha --region ap-southeast-2` succeeded. STS returned project ID **`907813424745`** and assumed role **`AccountFullAccessRole`**. The CLI profile Region and both S3 Region checks returned **`ap-southeast-2`**. The owner-constrained S3 read matched the STS project ID. These results supersede the expired-session result from the initial Phase 01 review. [Previous CLI record](AWS_CONSOLE_STATE.md) · [STS command reference](https://docs.aws.amazon.com/cli/latest/reference/sts/get-caller-identity.html)

| Component | Observed Sydney state and comparison |
| --- | --- |
| CloudFormation | `describe-stacks` returned `REVIEW_IN_PROGRESS` for `thinkalpha-dev`, created `2026-11-10T11:58:03.039Z`, with no deployed parameters or outputs. `list-stack-resources` returned `[]`. The sole change set, `samcli-deploy1794311881`, is `CREATE_COMPLETE` / `AVAILABLE` and proposes 17 additions. It specifies `Environment=dev` and `ExistingDataBucketName=thinkalpha-raw-2026-vn01`. Its plan includes two queues, two Lambdas, two IoT rules and three DynamoDB tables. The current local template also adds operational monitoring, a health function and an ingest-failure queue. [Runbook](DEPLOYMENT_V2.md#L3) · [CloudFormation change-set behavior](https://docs.aws.amazon.com/cli/latest/reference/cloudformation/create-change-set.html) |
| S3 bucket and security | `thinkalpha-raw-2026-vn01` exists in Sydney outside `thinkalpha-dev`. Versioning is `Enabled`, ownership is `BucketOwnerEnforced`, all four public access block settings are `true`, and `IsPublic` is `false`. Its default encryption is SSE-S3 (`AES256`), and SSE-C is blocked. Bucket policy denies insecure transport and object-creation requests missing `If-None-Match` on `raw/*` and `manifests/v1/*`. [Managed-bucket policy for comparison](../infra/template.yaml#L184) · [S3 conditional write enforcement](https://docs.aws.amazon.com/AmazonS3/latest/userguide/conditional-writes-enforce.html) |
| S3 Event Notifications | `get-bucket-notification-configuration` returned no SQS, Lambda, SNS or EventBridge destination. The external bucket still needs the `s3:ObjectCreated:*`, `manifests/v1/`, `.json` route to the block queue after approval. [External-bucket runbook](DEPLOYMENT_V2.md#L54) |
| SQS and redrive | An unfiltered Sydney `list-queues` returned no queues. `thinkalpha-dev-block-events`, `thinkalpha-dev-block-dlq` and `thinkalpha-dev-ingest-failures` are absent. Queue policies and redrive exist only in the local template. [Queue definitions and redrive](../infra/template.yaml#L133) · [Failure queue and policy](../infra/template.yaml#L411) |
| Lambda | Unfiltered `list-functions` returned only `thinkalpha-raw-processor`. It is `Active`, `$LATEST`, `python3.14`, handler `lambda_function.lambda_handler`, timeout 3 s, memory 128 MiB, with zero environment variable keys. `list-event-source-mappings` and `list-function-event-invoke-configs` returned empty. `GetPolicy` returned `ResourceNotFoundException` for its resource policy. Its IAM role's two attached policies grant CloudWatch Logs actions. The SAM `python3.13` functions `thinkalpha-dev-process-block`, `thinkalpha-dev-ingest-mqtt` and `thinkalpha-dev-health-check` are absent. [Raw and telemetry definitions](../infra/template.yaml#L252) · [Health definition](../infra/template.yaml#L666) |
| DynamoDB | Unfiltered `list-tables` returned `[]`. There are no deployed keys, indexes or TTL settings to inspect. SAM defines `thinkalpha-dev-blocks`, `thinkalpha-dev-events` and `thinkalpha-dev-metadata`, each using `pk` plus `sk` with no secondary indexes. `expires_at` TTL is defined for events. [SAM tables](../infra/template.yaml#L304) |
| IoT Thing, certificate and policy | Thing `cnc-01` exists, type `ThinkAlpha-CNC-Gateway`, version 1, with no Thing groups. Its one attached certificate is `ACTIVE` (ID ends `3513fc7e26`). The only attached policy is `ThinkAlpha-CNC01-Policy`, default version 1. It allows `iot:Connect` only as `CNC_01` and `iot:Publish` only to `thinkalpha/CNC_01/telemetry`. It has no v1 lowercase topic or role-alias grant. [Data Contract v1](../contracts/v1/README.md#L13) |
| IoT Role Alias and upload role | `thinkalpha-edge-upload` exists with a 3,600 s credential duration. It points to `thinkalpha-edge-upload-role`. IAM trust is restricted to `credentials.iot.amazonaws.com`, this project ID and the exact alias ARN. `ThinkAlpha-Edge-S3-Upload-Policy` allows `s3:PutObject` and `s3:GetObject` only on the v1 `cnc-01` raw and manifest prefixes. Its policy has no delete or bucket-list grant. The attached IoT certificate policy grants no `iot:AssumeRoleWithCertificate`, so this device cannot use the alias with the observed policy. [IAM design](architecture.md#L49) |
| IoT Rules and destinations | `list-topic-rules` returned `[]`. There is no live telemetry/status or alert routing to Lambda or SQS. The current SAM has two telemetry/status rules with failure queue actions. [SAM IoT rules](../infra/template.yaml#L477) |
| IoT endpoints and Shadow | A signed read through the published Sydney data API listed the named `gateway-config` Shadow for `cnc-01`, with no next page. The classic Shadow returned `ResourceNotFoundException` with `No shadow exists with name: 'cnc-01'`. The project-specific Data-ATS and Credential Provider hostnames remain unverified. `DescribeEndpoint` was excluded because AWS documents first-use provisioning. [AWS CLI endpoint behavior](https://docs.aws.amazon.com/cli/latest/reference/iot/describe-endpoint.html) · [Shadow list API](https://docs.aws.amazon.com/cli/latest/reference/iot-data/list-named-shadows-for-thing.html) |
| EventBridge, SNS and CloudWatch | EventBridge returned only the `default` bus and zero rules. `list-topics` returned zero SNS topics. `describe-alarms` returned zero metric and composite alarms. `describe-log-groups` returned zero log groups. IoT v2 logging is enabled at `ERROR`, with no retained group found. SAM defines the health schedule, encrypted operational SNS topic, six alarms and three Lambda log groups. [Schedule](../infra/template.yaml#L694) · [SNS/KMS](../infra/template.yaml#L541) · [Alarms](../infra/template.yaml#L727) |
| API Gateway | `apigatewayv2 get-apis` returned `[]` for the Sydney HTTP/WebSocket inventory. `apigateway get-rest-apis` returned `[]` for REST. The repository has no API resources. [API architecture](architecture.md#L32) |

## Real AWS integration evidence

The raw, v1 telemetry/status and health alert paths have **no verified end-to-end pass**. S3 `list-object-versions` found only one zero-byte directory marker in each of `raw/`, `manifests/`, `processed/` and `failed/`. The four listings were complete and showed no delete markers. CloudWatch returned no `Invocations` or `Errors` datapoints for `thinkalpha-raw-processor` from `2026-11-10T00:00:00Z` to `2026-12-01T01:04:29Z`, and the Region has no Lambda log group. No SQS mapping, IoT rule, output table or health destination exists to corroborate a pipeline test. [Lambda metric definitions](https://docs.aws.amazon.com/lambda/latest/dg/monitoring-metrics-types.html)

There is positive **broker-level evidence**. CloudWatch `AWS/IoT` daily sums from `2026-11-10T00:00:00Z` to `2026-12-01T01:00:00Z` show the following successful operations. These series are grouped by `Protocol`; they contain no client ID, certificate, topic, request payload or test-run ID. They establish that the project broker handled traffic and the Shadow service handled requests. Attribution to `cnc-01`, the v1 contract, and downstream ingestion remains unverified. [AWS IoT metric definitions](https://docs.aws.amazon.com/iot/latest/developerguide/metrics_dimensions.html)

| CloudWatch metric | Protocol | Nov 10 UTC | Nov 24 UTC | Sum |
| --- | --- | --- | --- | --- |
| `Connect.Success` | MQTT | 1 | 8 | 9 |
| `PublishIn.Success` | MQTT | 1 | 1 | 2 |
| `PublishOut.Success` | MQTT | 1 | 6 | 7 |
| `Subscribe.Success` | MQTT | 1 | 9 | 10 |
| `UpdateThingShadow.Accepted` | HTTP | — | 2 | 2 |
| `GetThingShadow.Accepted` | HTTP | — | 3 | 3 |
| `ListNamedShadowsForThing.Accepted` | HTTP | — | 2 | 2 |

A dash means CloudWatch returned no datapoint for that UTC day. The current signed `ListNamedShadowsForThing` response independently verifies the existence of `cnc-01/gateway-config`. That read used the CLI identity. Device certificate auth, Credential Provider exchange, conditional S3 upload, raw validation with a `COMPLETE` block, v1 `STATUS` persistence and alert delivery still lack pass evidence. [Smoke-test acceptance criteria](DEPLOYMENT_V2.md#L58)

## Architecture completion matrix

**Implemented locally** means source or IaC is present. **Deployed** denotes verified resource existence. **Configured** means the settings were observed. **Integration tested** requires a recorded pass on the intended path. **Blocked** marks a check or path with an identified prerequisite. A dash denotes a local-only component.

| Architecture component | Repository classification | Live classification |
| --- | --- | --- |
| Data Contract v1, profiles and experiment metadata | Implemented locally | — |
| Synthetic acquisition, closed CSV replay and durable spool | Implemented locally | — |
| Real IPC427E adapter, disk policy and spool delivery state | Not implemented | — |
| CloudFormation ingest and operations stack | Implemented locally | Implemented locally only. A review placeholder and an available historical change set exist. |
| Thing, certificate and Device Shadow | External provisioning | Configured. `cnc-01`, its ACTIVE certificate and `gateway-config` exist. The attached IoT policy is incompatible with v1. |
| Role Alias and IAM upload role | External provisioning | Configured. Device exchange is blocked by the attached certificate policy. |
| Project-specific Data-ATS and Credential Provider hostnames | External configuration | Blocked pending existing provisioning evidence or owner authorization. |
| Edge MQTT mTLS, heartbeat/LWT, reconnect and selective S3 uploader | Not implemented | Blocked by device policy and missing edge support. Broker-level MQTT successes are recorded. |
| S3 bucket policy and notification | Implemented locally for managed bucket. External configuration has a runbook. | Configured bucket security. Notification is absent. |
| Raw source queue/DLQ/policy and raw Lambda | Implemented locally | Implemented locally only. The unrelated standalone raw Lambda is Deployed with no trigger. |
| IoT telemetry/status Rules and ingest Lambda | Implemented locally | Implemented locally only. |
| Operational failure queue/policy and async failure destinations | Implemented locally | Implemented locally only. |
| DynamoDB block, event and metadata tables and event TTL | Implemented locally | Implemented locally only. |
| Feature persistence, feature/time index and cross-block gap reconciliation | Not implemented | Not implemented. |
| Health Lambda, EventBridge schedule, CloudWatch and SNS/KMS | Implemented locally | Implemented locally only. |
| Dedicated v1 MQTT alerts routing and processing | Not implemented | Not implemented. |
| Authenticated read API, HTTP/REST routes and WebSocket | Not implemented | Not implemented. Regional AWS inventories are empty. |
| Local and remote dashboards | Not implemented | Unverified outside the reviewed services. |
| Hardware qualification and end-to-end dev/pilot acceptance | Benchmark plan and local fixtures exist. | Blocked by missing AWS ingest connections and hardware evidence. |

## Configuration discrepancies, security and reliability

| Issue | Evidence and impact |
| --- | --- |
| External-bucket wiring is absent | The pending change set uses the observed project-owned external bucket. Empty `ExistingDataBucketName` would instead select the managed-bucket path. The live bucket has no S3 notifications or target queue. Preserve the external path in any later proposal and verify the destination against the approved queue policy. [Parameters](PARAMETERS_V2.md#L3) · [Conditions](../infra/template.yaml#L121) |
| The device certificate policy blocks v1 | The attached policy permits `CNC_01` and its uppercase telemetry topic. Data Contract v1 uses the Thing name `cnc-01` as client ID and in telemetry, status and alerts topics. The Lambda topic validator accepts only lowercase alphanumeric IDs plus hyphens. The certificate policy omits `iot:AssumeRoleWithCertificate` for the existing role alias. [MQTT contract](../contracts/v1/README.md#L13) · [Topic validation](../cloud/telemetry_processor/handler.py#L17) |
| Standalone raw function differs from the SAM worker | The live Python 3.14 function has only logging permissions, no SQS mapping and no raw processor environment keys. The SAM Python 3.13 worker expects SQS partial-batch responses, S3 reads and a DynamoDB block lease. Keep the standalone function distinct when deciding the deployment plan. [SAM raw worker](../infra/template.yaml#L252) · [Raw handler initialization](../cloud/raw_processor/handler.py#L118) |
| Raw immutability depends on the active write path | The live bucket requires a conditional write for object creation and the reviewed edge role has no delete grant. The worker still reads the latest raw version by key. A replacement or delete marker from a different authorized path could affect validation of an older versioned manifest. [Raw object lookup](../cloud/raw_processor/handler.py#L61) · [S3 version behavior](https://docs.aws.amazon.com/AmazonS3/latest/userguide/conditional-writes.html) |
| Local MQTT environment and role trust scope | Both environments use wildcard `thinkalpha/+/telemetry` and `thinkalpha/+/status` filters. Concurrent dev and prod stacks in one project could both receive the same events. The SAM IoT error-action role trusts `rule/*` in the selected project and Region. These are template findings. The live Sydney IoT inventory has no rules. [Role trust](../infra/template.yaml#L450) · [Routing](../infra/template.yaml#L477) |
| Heartbeat status tie | The conditional status write compares timestamps with strict `<`. A live heartbeat and Last Will with equal effective ordering leave the first stored snapshot current. The previous review reproduced this with the DynamoDB adapter and a mocked condition. A deterministic tie policy needs reconnect and Last Will regression cases. [Timestamp calculation](../cloud/telemetry_processor/handler.py#L94) · [Write condition](../cloud/telemetry_processor/aws.py#L56) · [Reproduction record](PROGRESS_TRACKER.md#L29) |
| V1 contract and ingest coverage | Cloud ingress recognizes telemetry and status. Dedicated alert routing, priority delivery at the edge and out-of-order cross-block gap reconciliation remain open. Nominal TPF does not establish a feature dataset or a time-range query model for API Gateway. [MQTT contract](../contracts/v1/README.md#L13) · [Accepted topics](../cloud/telemetry_processor/handler.py#L17) · [Raw worker](../cloud/raw_processor/handler.py#L54) · [Feature plan](../edge/config/README.md#L22) |
| Observability is local only | Default template settings enable monitoring and operational alerts. Live inventory has no alarms, logs, SNS topic or health schedule. After deployment approval, verify alarm actions, encrypted SNS delivery and both failure paths through the smoke-test plan. [Conditions](../infra/template.yaml#L121) · [Parameters](PARAMETERS_V2.md) |

## Dependencies and owner console operations

| Responsibility | Phase 01 activity and prerequisites |
| --- | --- |
| Project owner · AWS Settings | CLI sign-in and STS are verified. In **AWS Settings → View all projects → ThinkAlpha → Overview → Additional Info**, confirm the project and selected Region before authorizing changes. Confirm the plan and spend status in **Billing**. |
| Codex · read-only follow-up | The Sydney inventory is complete for the requested services. Compare any existing endpoint records and device test evidence supplied by the owner without printing credentials or using a first-use endpoint discovery call. Prepare a proposed deployment sequence for review. |
| Project owner · AWS Management Console | Supply existing Data-ATS and Credentials Provider hostname evidence through the approved configuration location. Confirm any device-specific smoke-test IDs and outcomes if available. Review the pending Week 45 change set and the observed external bucket, IoT Thing, certificate, policy, role alias and standalone Lambda. |
| Project owner · approval after review | Approve the external-bucket deployment plan, any replacement change-set preparation and any later execution separately. The device policy update, bucket notifications and synthetic data-plane smoke tests each require authorization. |
| Edge and data owners · inputs for later phases | Provide a closed IPC427E export, counter and clock semantics, approved calibration/units and operating ranges, expected downtime and disk policy. Supply validated DSP definitions and the read API's identity provider, device authorization and required feature/time queries. [Configuration ownership](../edge/config/README.md#L12) · [Benchmark plan](BENCHMARK_PLAN.md) |

## Recommended next implementation phase

After owner review, prepare a separately approved proposal for the current SAM ingest foundation with `ExistingDataBucketName=thinkalpha-raw-2026-vn01`. Use the verified external bucket, keep the existing IoT and IAM resources in place, and preserve the historical change set during review. The first integration gate is the S3 manifest notification to the deployed raw queue, worker and DynamoDB index. In parallel, obtain approval for the least-privilege `cnc-01` certificate policy correction and verify both project endpoint records before testing device credentials and MQTT. Once synthetic raw, v1 telemetry/status and health evidence is recorded, define the read model and implement the authenticated HTTP API, then WebSocket. The live inventory performed only read operations. [External-bucket runbook](DEPLOYMENT_V2.md#L50) · [Cloud architecture](architecture.md#L26)
