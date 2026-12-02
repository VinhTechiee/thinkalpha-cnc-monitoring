# ThinkAlpha Phase 1 deployment runbook

Target `thinkalpha-dev` in `ap-southeast-2`. The project reports `REVIEW_IN_PROGRESS` with a Week 45 change set. Prepare a distinctly named Phase 1 change set after authorization. Preserve the Week 45 change set for review. Commands in this runbook are for manual operation.

## Read-only preflight

1. Verify the ThinkAlpha project ID and selected Region at **AWS Settings → View all projects → ThinkAlpha → Overview → Additional Info**. Verify the plan and spend status in **AWS Settings → Billing**. Restore the named CLI session if needed. [CLI recovery](../THINKALPHA_CURRENT_STATE.md#recover-the-thinkalpha-aws-cli-profile)
2. Compare the account returned by STS to the project ID. Confirm the stack status and whether it has physical resources. Review existing change-set names and IDs so the operator can identify Week 45. Use the console to disambiguate a CLI permission error. [CloudFormation change sets](https://docs.aws.amazon.com/AWSCloudFormation/latest/UserGuide/using-cfn-updating-stacks-changesets.html)

   ```powershell
   aws sts get-caller-identity --profile thinkalpha --region ap-southeast-2 --query Account --output text
   aws cloudformation describe-stacks --profile thinkalpha --region ap-southeast-2 --stack-name thinkalpha-dev --query 'Stacks[0].StackStatus' --output text
   aws cloudformation list-stack-resources --profile thinkalpha --region ap-southeast-2 --stack-name thinkalpha-dev
   aws cloudformation list-change-sets --profile thinkalpha --region ap-southeast-2 --stack-name thinkalpha-dev
   ```

3. In the S3 console, verify that `thinkalpha-raw-2026-vn01` is in the same project and Region, and review stack ownership, public-access block, default encryption, versioning, HTTPS and conditional-write policy, and current event notifications. Select the external-bucket path only if that is how the bucket is managed. A stack-managed bucket requires comparing its existing template and preserving ownership. Confirm that artifact uploads use an approved private Sydney bucket or prefix with suitable access for CloudFormation. The upload commands below use a separate approved artifact bucket.

## Build and prepare a fresh change set

Run local checks first. From a Windows shell with Python 3.13 and SAM available:

```powershell
sam validate --lint --template-file infra/template.yaml --region ap-southeast-2
sam build --template-file infra/template.yaml --build-dir .aws-sam/v2/build
```

After approval for artifact upload and change-set preparation, run the following for the confirmed external-bucket path. It uses `CREATE` only for an unprovisioned `REVIEW_IN_PROGRESS` stack. For a verified deployed stack in stable `CREATE_COMPLETE` or `UPDATE_COMPLETE`, use `UPDATE` and review all existing parameter values instead of assuming the defaults.

```powershell
$region = 'ap-southeast-2'
$profile = 'thinkalpha'
$stack = 'thinkalpha-dev'
$artifactBucket = Read-Host 'Approved private Sydney artifact bucket name'
if (-not $artifactBucket) { throw 'An approved artifact bucket is required.' }
$status = aws cloudformation describe-stacks --stack-name $stack --profile $profile --region $region --query 'Stacks[0].StackStatus' --output text
if ($LASTEXITCODE -ne 0 -or $status -ne 'REVIEW_IN_PROGRESS') { throw 'Confirm the deployment case before preparing a CREATE change set.' }

sam package --template-file .aws-sam/v2/build/template.yaml --s3-bucket $artifactBucket --s3-prefix thinkalpha-dev/v2 --output-template-file .aws-sam/v2/packaged.yaml --profile $profile --region $region
if ($LASTEXITCODE -ne 0) { throw 'SAM packaging failed.' }
$changeSet = 'phase1-v2-' + (Get-Date -Format 'yyyyMMdd-HHmmss')
aws cloudformation create-change-set --stack-name $stack --change-set-name $changeSet --change-set-type CREATE --template-body file://.aws-sam/v2/packaged.yaml --capabilities CAPABILITY_IAM --parameters ParameterKey=Environment,ParameterValue=dev ParameterKey=ExistingDataBucketName,ParameterValue=thinkalpha-raw-2026-vn01 --profile $profile --region $region
if ($LASTEXITCODE -ne 0) { throw 'Change-set creation failed.' }
aws cloudformation wait change-set-create-complete --stack-name $stack --change-set-name $changeSet --profile $profile --region $region
aws cloudformation describe-change-set --stack-name $stack --change-set-name $changeSet --profile $profile --region $region --query '{Id:ChangeSetId,Status:Status,Reason:StatusReason,Execution:ExecutionStatus,Changes:Changes[].ResourceChange.[Action,LogicalResourceId,ResourceType,Replacement]}' --output json
```

The example leaves `AlertEmail` empty. Provide the optional address through the approved deployment workflow. The packaged template must fit the CloudFormation `TemplateBody` limit of 51,200 bytes. If it exceeds that limit, use a private, approved `TemplateURL` in the same Region. Artifact packaging and change-set preparation are AWS writes. Change-set preparation ends at review. [AWS change-set creation](https://docs.aws.amazon.com/AWSCloudFormation/latest/UserGuide/using-cfn-updating-stacks-changesets-create.html)

## Manual console deployment and verification

1. Open **CloudFormation → Stacks → thinkalpha-dev → Change sets** in **Asia Pacific (Sydney)**. Open only the new `phase1-v2-*` entry. Match its name and full ID to the preparation output. Check `CREATE_COMPLETE` and `AVAILABLE`, and inspect IAM, KMS, alarm actions, the existing bucket parameter and resource changes. Stop review on unexpected replacement, deletion, bucket-ownership changes or permission expansion.
2. After separate execution approval, execute only the reviewed Phase 1 change set using **Execute change set** and monitor **Events** until the stack reaches its expected completion state. CloudFormation invalidates other pending change sets after successful execution. [AWS execution behavior](https://docs.aws.amazon.com/AWSCloudFormation/latest/UserGuide/using-cfn-updating-stacks-changesets-execute.html)
3. In **S3 → thinkalpha-raw-2026-vn01 → Properties → Event notifications**, verify or, after approval, add the destination from the `BlockQueueArn` output for `s3:ObjectCreated:*`, prefix `manifests/v1/`, suffix `.json`. Preserve other notifications. Recheck public-access block, encryption, versioning and policy. Keep the manifest write behind the raw write.
4. In **AWS IoT Core → Message routing → Rules**, verify telemetry and status topic filters, the intended Lambda, and the SQS error action. In **Manage → All devices → Things**, check `cnc-01` and its certificate/policy association. Verify the client ID and publish namespace against the v1 contract before a device connects. Keep one wildcard ingest stack per project until topics are isolated.
5. In **Lambda**, confirm runtime Python 3.13, raw SQS mapping and partial failures, async failure destinations for telemetry and health, and the scheduled health trigger. In **DynamoDB**, confirm `expires_at` TTL on the events table and retention of the existing block/status tables. Existing history without `expires_at` remains available.
6. In **SNS**, confirm the encrypted operational topic and have the intended recipient confirm any email subscription. In **CloudWatch → Alarms**, verify the six default alarms, their dimensions and the SNS action. Inspect both failure queues and expected log groups. The SNS/KMS and SQS service integrations need a live smoke test after approval.
7. For an approved dev smoke test, send a uniquely named synthetic raw block and manifest and publish valid `cnc-01` status. Confirm `COMPLETE` and `STATUS`, repeat to check deduplication, then observe a scheduled stale or explicit offline alert and recovery. Record the event IDs, queue age, notification outcome and resource settings. Use the benchmark plan for any experimental performance claims. [Benchmark plan](BENCHMARK_PLAN.md)
