# ThinkAlpha Stage A preflight

**2026-12-01 · Project `907813424745` · Sydney `ap-southeast-2` · Stack `thinkalpha-dev`**

**Preparation blocked.** Gate 0 read-only checks passed and the Week 45 archive was verified. The complete Sydney general-purpose bucket inventory returned one bucket, `thinkalpha-raw-2026-vn01`, which is reserved for data. No eligible artifact bucket is available for owner approval. No packages were uploaded and no Stage A Change Set was created. [Accepted deployment plan](PHASE02_DEPLOYMENT_PLAN.md)

## Gate 0

| Check | Result | Live evidence |
| --- | --- | --- |
| Caller and project | Pass | STS returned project `907813424745` and assumed role `AccountFullAccessRole`. The AWS MCP session was used for read-only calls because the local Windows sandbox reported the `thinkalpha` CLI profile unavailable. Regional reads ran in `ap-southeast-2`. |
| Stack and physical resources | Pass | `thinkalpha-dev` is `REVIEW_IN_PROGRESS`. `ListStackResources` returned zero resources. `ListChangeSets` returned only Week 45, `CREATE_COMPLETE` / `AVAILABLE`. |
| Stage A name conflicts | Pass | No matching DynamoDB tables, SQS queues, Lambda log groups, or IoT topic rules. The only existing Lambda is the separate `thinkalpha-raw-processor`. The proposed functions are `thinkalpha-dev-process-block` and `thinkalpha-dev-ingest-mqtt`. |
| Data bucket ownership and Region | Pass | Owner-constrained `HeadBucket` succeeded for expected owner `907813424745`. `HeadBucket` and `GetBucketLocation` both returned `ap-southeast-2`. Ownership is `BucketOwnerEnforced`. |
| Versioning, encryption, and public access | Pass | Versioning `Enabled`, SSE-S3 default `AES256`, SSE-C blocked, all four Public Access Block flags true, and bucket policy status `IsPublic=false`. |
| Relevant object versions and KMS | Pass / KMS not applicable | The owner-constrained version listings and current-object listings for `raw/v1/` and `manifests/v1/` returned zero objects, versions, and delete markers with no continuation. There were no relevant versions to inspect with `HeadObject`. The current default uses SSE-S3. |
| Conditional writes and notifications | Pass | The bucket policy denies insecure transport and object-creation PUTs missing `If-None-Match` on `raw/*` and `manifests/v1/*`. Existing notification configuration was empty and captured. |
| Plan and budget | Pass | Plan `PAID` / `ACTIVE`, AWS-reported credits USD 139.999191. The healthy monthly cost budget `thinkalpha-monthly-cost-10usd` reported USD 0.00 actual against USD 10.00, leaving USD 10.00 at the API snapshot. Budget data was last updated 2026-11-30 18:17 UTC. The separate AWS Settings spend limit remains unverified. |
| Existing IoT identity and upload role | Pass / cutover pending | Thing `cnc-01` has one `ACTIVE` certificate ending `3513fc7e26` with `ThinkAlpha-CNC01-Policy` default version `1`. Alias `thinkalpha-edge-upload` points to `thinkalpha-edge-upload-role` with a 3,600 s credential duration and exact alias/project trust. The attached managed policy allows `s3:PutObject` and `s3:GetObject` on the two `cnc-01` v1 prefixes. |
| Private artifact bucket | **Blocked** | `ListBuckets` filtered to `ap-southeast-2` returned only the data bucket, with no continuation token. No bucket selected or approved. |

The certificate's current policy authorizes uppercase `CNC_01` and its legacy telemetry topic. It lacks lowercase v1 telemetry/status grants and `iot:AssumeRoleWithCertificate` on the alias. The separately approved device cutover remains required before testing device ingest. [Gate 0 and rollout](PHASE02_DEPLOYMENT_PLAN.md#gate-0--repeat-read-only-checks) · [Current plan API](https://docs.aws.amazon.com/aws-cost-management/latest/APIReference/API_freetier_GetAccountPlanState.html) · [S3 bucket inventory API](https://docs.aws.amazon.com/AmazonS3/latest/API/API_ListBuckets.html)

## Week 45 archive

Directory `C:\Users\Lenovo\AppData\Local\Temp\ThinkAlpha-Stage-A-20261201-031717-423`. The archive is outside the checkout in the local Windows profile. Retain it before any local temporary-file cleanup.

| File | SHA-256 |
| --- | --- |
| `week45-describe-change-set.json` | `03a63e83268edf0440f4bfb731a28aac488ca02ad26827fe4ab3b1abebc60b91` |
| `week45-template-original.yaml` | `76c0419cd77fc57f93f23967cc6ec315421538c13ba2ccb80e6f58d149705f6d` |
| `week45-parameters.json` | `32db1ffbc2f3245759cc9b26ead5e97fc63f5bee8ac1ec68f1dddc898923356f` |
| `week45-resource-changes.json` | `bee6de8003e47be5601048e0cb252c3060900f1a0ff773730cde20b1fca3eb42` |
| `week45-get-template-original.json` | `1a4eb4ec6328bcf78945b8da9eaf229f87e85bd90b29c9e44b4cb1f2e788d46d` |
| `bucket-notifications.json` | `ca3d163bab055381827226140568f3bef7eaac187cebd76878e0b63e9e442356` |
| `SHA256SUMS` | `7de3e0ba18487c475a606cc32d56603f2b3f501959f67ef93d0d1d4ced9b5755` |

Historical ARN `arn:aws:cloudformation:ap-southeast-2:907813424745:changeSet/samcli-deploy1794311881/662f89f4-865a-43a9-8271-edd5b65b5c9e`. Verified that unfiltered `DescribeChangeSet` with property values returned all 17 additions and three parameter records. The separate JSON files match their source arrays. The archived YAML matches the exact `TemplateBody` from `GetTemplate(Original)`. All archive checksums were re-read and verified. Never execute the historical Change Set. [DescribeChangeSet](https://docs.aws.amazon.com/cli/latest/reference/cloudformation/describe-change-set.html) · [GetTemplate](https://docs.aws.amazon.com/cli/latest/reference/cloudformation/get-template.html)

## Release and Stage A proposal

| Local release input | SHA-256 |
| --- | --- |
| `infra/template.yaml` | `ac85f11fff61f315eeb14a8bd3eecf914764854bd20e41e7965395c88d8e7938` |
| `.aws-sam/phase02/final-review/build/template.yaml` | `bedb077ede2e8878381e06ec9959ea3adcbf5795e4d09b7768c8fbea4b8fd618` |
| RawFunction, TelemetryFunction, and HealthFunction local build manifests, each | `7533498791210fe4d89bd396966971d09bb2bea8c5f17250312c322d61d00f00` |

The full built template matches the corrected source after accounting for SAM's generated function `CodeUri` and `SamResourceId` fields. Source and local build copies of the handler modules, adapters, and shared validation match byte-for-byte. Each local SAM function tree contains the same 2,277 files and 24,217,121 bytes. Per-file SHA-256 manifests are in the audit directory. Packaged template and uploaded ZIP checksums are pending artifact-bucket approval and packaging.

| Proposal field | Result |
| --- | --- |
| Artifact bucket and owner approval | None. |
| New name, ARN, status, execution status | Pending creation. |
| Processed template, submitted parameters, and actual resource changes | Pending creation. |
| Expected request | `CREATE`, `CAPABILITY_IAM`, `Environment=dev`, `ExistingDataBucketName=thinkalpha-raw-2026-vn01`, `EnableMonitoring=false`, `EnableOperationalAlerts=false`, empty `AlertEmail`. |

The offline transform rechecked the 21 projected adds below. The live Change Set must independently confirm this list, with zero modifications, removals, or replacements. The external bucket, existing IoT resources, and standalone Lambda stay outside the proposal.

| Expected action and type | Logical IDs |
| --- | --- |
| Add `AWS::SQS::Queue` | `BlockQueue`, `DeadLetterQueue`, `IngestFailureQueue` |
| Add `AWS::SQS::QueuePolicy` | `BlockQueuePolicy`, `IngestFailureQueuePolicy` |
| Add `AWS::DynamoDB::Table` | `Blocks`, `Events`, `Metadata` |
| Add `AWS::Lambda::Function` | `RawFunction`, `TelemetryFunction` |
| Add `AWS::Lambda::EventSourceMapping` | `RawFunctionBlocks` |
| Add `AWS::Lambda::EventInvokeConfig` | `TelemetryFunctionEventInvokeConfig` |
| Add `AWS::Logs::LogGroup` | `RawLogGroup`, `TelemetryLogGroup` |
| Add `AWS::IAM::Role` | `RawRole`, `TelemetryRole`, `IotErrorRole` |
| Add `AWS::IoT::TopicRule` | `TelemetryFunctionTelemetry`, `TelemetryFunctionStatus` |
| Add `AWS::Lambda::Permission` | `TelemetryFunctionTelemetryPermission`, `TelemetryFunctionStatusPermission` |

## IAM and remaining risks

- The verified source gives `RawRole` scoped S3 reads, raw queue poller actions, and lease reads/writes on Blocks. `TelemetryRole` can read and put items on Events and Metadata and send to the failure queue. The IoT role trusts only the two named rule ARNs for same-project error delivery. The shared DynamoDB table grants remain table-wide. [IAM audit](PHASE02_DEPLOYMENT_PLAN.md#iam-and-resource-policies)
- The preparation principal will need S3 reads and `s3:PutObject` on the approved artifact destination, plus CloudFormation proposal creation and readback permissions. `CAPABILITY_IAM` acknowledges the three proposed roles. Confirm that the `thinkalpha` CLI profile is available to the package process and resolves to the verified project before any upload. [SAM package reference](https://docs.aws.amazon.com/serverless-application-model/latest/developerguide/sam-cli-command-reference-sam-package.html)
- Any future SSE-KMS data objects require a key-specific IAM and KMS review. The current raw and device roles lack KMS grants. IoT and Lambda failure delivery and end-to-end ingest await separate approved smoke tests. [Gate 0 KMS check](PHASE02_DEPLOYMENT_PLAN.md#verify-the-external-data-bucket)

## Incremental costs

No Stage A deployment or upload charges were incurred. CloudFormation has no additional charge for native resource providers. A retained release below 0.1 GB would cost under USD 0.01 per month at an illustrative USD 0.03/GB-month for S3 Standard, plus a small number of requests. [CloudFormation pricing](https://aws.amazon.com/cloudformation/pricing/) · [S3 pricing](https://aws.amazon.com/s3/pricing/)

After a future rollout, budget **about USD 5.21 per month before credits and tax** for an illustrative single-machine month. This uses rounded planning rates, 63.36 GB held for a full month, 126,720 PUTs and GETs each, 63,360 raw invocations at 1 s, and 70,000 MQTT invocations at 0.1 s. Both functions use 1 GB. The allowance is USD 2.74 for S3, USD 1.43 for Lambda, USD 0.20 for SQS, USD 0.40 for DynamoDB, USD 0.14 for IoT, and USD 0.30 for logs. This assumes 400,000 SQS requests, 350,000 DynamoDB write units, 100,000 read units, 0.1 GB DynamoDB storage, and 0.25 GB log ingestion. Retained raw data, retries, and additional machines raise the estimate. [Baseline volume model](PHASE02_DEPLOYMENT_PLAN.md#cost-and-local-evidence) · [AWS Pricing Calculator](https://calculator.aws/) · [Lambda](https://aws.amazon.com/lambda/pricing/) · [SQS](https://aws.amazon.com/sqs/pricing/) · [DynamoDB](https://aws.amazon.com/dynamodb/pricing/) · [IoT Core](https://aws.amazon.com/iot-core/pricing/) · [CloudWatch](https://aws.amazon.com/cloudwatch/pricing/)

## Owner Console review

1. In **AWS Settings → View all projects → ThinkAlpha → Overview → Additional Info**, confirm project `907813424745` and Sydney. In **Billing**, confirm the separate project spend limit. [AWS Settings](https://settings.aws.com/)
2. In **Amazon S3 → General purpose buckets**, select Sydney and identify a private project-owned artifact bucket separate from the raw-data bucket. If one must be created, explicitly authorize that operation first. Once eligible, approve the exact destination, package upload and creation of a uniquely named `phase02-ingest-*` Change Set.
3. After creation, open **CloudFormation → Stacks → thinkalpha-dev → Change sets** in Sydney. Select the new proposal by its full reported ARN. Confirm `CREATE_COMPLETE` / `AVAILABLE`, compare its **Changes**, **Parameters**, and **Template** to the inventory above, and record independent review. Keep the proposal available for review. [CloudFormation Change Set review](https://docs.aws.amazon.com/AWSCloudFormation/latest/UserGuide/using-cfn-updating-stacks-changesets-view.html)
