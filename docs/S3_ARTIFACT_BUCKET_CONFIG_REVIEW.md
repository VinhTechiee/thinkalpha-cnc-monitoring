# ThinkAlpha S3 deployment artifact bucket configuration review

**Review only · 2026-12-01 · Awaiting owner confirmation**

The proposed configuration is suitable for private SAM deployment artifacts. The bucket name appears unused in the read-only checks, but availability remains provisional. The proposed commands use the exact name supplied by the owner. This review performed AWS reads only.

## Identity and bucket name

| Check | Result |
| --- | --- |
| AWS project | STS confirmed `907813424745` through the connected AWS MCP session. |
| Active execution principal | `arn:aws:sts::907813424745:assumed-role/AccountFullAccessRole/d47864c8-1061-7096-ef72-f8c98f2332d2`. This was the identity for the live reads. |
| Region | Live S3 reads used `ap-southeast-2`. An owner-constrained `GetBucketLocation` confirmed that Region for `thinkalpha-raw-2026-vn01`. |
| Available local CLI profiles | AWS CLI 2.39.7 returned no profiles from `aws configure list-profiles` in the review shell. |
| Local `thinkalpha` profile | Unavailable. The named profile lookup exited `255` with “The config profile (thinkalpha) could not be found.” Local STS identity for that profile remains unverified. |
| `thinkalpha-artifacts-907813424745-ap-southeast-2` | Both the standard and project-owner-constrained `HeadBucket` calls returned HTTP `404` with no bucket Region header. The complete project list of Sydney general-purpose buckets contained only the data bucket. |

This name uses the shared global namespace, where names are unique across accounts and Regions in the commercial AWS partition. A failed `HeadBucket` can be ambiguous, and a `403` is never evidence that a name is free. The two `404` responses and regional inventory establish that the name was absent from these checks. A later `CreateBucket` is the definitive check. Stop on `BucketAlreadyExists`, `BucketAlreadyOwnedByYou`, or any other create error and reconcile it with the owner. [S3 bucket naming rules](https://docs.aws.amazon.com/AmazonS3/latest/userguide/bucketnamingrules.html) · [HeadBucket](https://docs.aws.amazon.com/AmazonS3/latest/API/API_HeadBucket.html) · [CreateBucket](https://docs.aws.amazon.com/AmazonS3/latest/API/API_CreateBucket.html)

Required local sign-in and verification commands for a future authorized session. In **AWS Settings → View all projects → ThinkAlpha → Overview → Additional Info**, confirm the project and selected Region. Verify the named CLI profile's project and principal after sign-in. [AWS Settings](https://settings.aws.com/) · [AWS CLI console sign-in](https://docs.aws.amazon.com/cli/latest/userguide/cli-configure-sign-in.html)

```powershell
aws login --profile thinkalpha --region ap-southeast-2
aws configure get region --profile thinkalpha
aws sts get-caller-identity --profile thinkalpha --region ap-southeast-2 --query '{Project:Account,Principal:Arn}' --output json --no-cli-pager
```

## Proposed security configuration

| Control | Decision | Security review |
| --- | --- | --- |
| Region | `ap-southeast-2` | Use the Sydney CLI endpoint and explicit Sydney location constraint. Verify owner and Region after creation. |
| Object Ownership | `BucketOwnerEnforced` | Verify the new-bucket default. The project owns objects and uses policies for access control. |
| Block Public Access | All four enabled | Verify `BlockPublicAcls`, `IgnorePublicAcls`, `BlockPublicPolicy`, and `RestrictPublicBuckets` are all true. |
| Encryption | SSE-S3 `AES256` | Verify the default. No KMS grants are needed for this workflow. Sydney's new-bucket defaults also block SSE-C. |
| Versioning | Enabled | Explicitly enable and verify. Wait 15 minutes after first enabling it before any separately approved object writes. |
| HTTPS-only policy | Deny `s3:*` when `aws:SecureTransport=false` | Apply to the bucket ARN and all object ARNs. The policy contains just the transport deny. |
| Tags | `Project=ThinkAlpha`, `Environment=dev`, `Purpose=deployment-artifacts`, `ManagedBy=manual` | Apply all four. Use policies to authorize access. |
| Lifecycle expiration | Unconfigured initially | Keep release objects and prior versions available for rollback. |
| Public ACL | Disabled | `BucketOwnerEnforced` disables ACLs. Use no ACL flag on create or package upload. |
| CORS | Unconfigured | SAM uses signed API requests, with no browser cross-origin client in this design. |
| Static website hosting | Disabled | Use authenticated S3 API access for artifacts. |
| Event notifications | Unconfigured | Artifact uploads have no ingest or processing subscribers. |
| Replication | Unconfigured | Keep the release artifacts in Sydney. |
| Object Lock | Disabled | Versioning provides overwrite recovery. Privileged deletion remains possible and should be excluded from routine deployment access. |

Keep AWS defaults for ownership, public-access blocking, and default encryption, and verify all three before using the bucket. This avoids extra configuration permissions and preserves the default SSE-C block. [Object Ownership defaults](https://docs.aws.amazon.com/AmazonS3/latest/userguide/object-ownership-new-bucket.html) · [Block Public Access](https://docs.aws.amazon.com/AmazonS3/latest/userguide/access-control-block-public-access.html) · [Default encryption](https://docs.aws.amazon.com/AmazonS3/latest/userguide/default-encryption-faq.html) · [SSE-C defaults](https://docs.aws.amazon.com/AmazonS3/latest/userguide/default-s3-c-encryption-setting-faq.html) · [TLS policy](https://docs.aws.amazon.com/AmazonS3/latest/userguide/example-bucket-policies.html#example-bucket-policies-use-case-3) · [Versioning](https://docs.aws.amazon.com/AmazonS3/latest/userguide/manage-versioning-examples.html)

## Least-privilege IAM review

Bucket ARN `arn:aws:s3:::thinkalpha-artifacts-907813424745-ap-southeast-2`. Stage A release objects use `arn:aws:s3:::thinkalpha-artifacts-907813424745-ap-southeast-2/thinkalpha-dev/phase02/*`. Narrow the latter to the approved release ID when practical.

| Identity and purpose | Required scope and permissions |
| --- | --- |
| SAM packaging principal | On the release object ARN pattern, `s3:PutObject` for ordinary and multipart upload, `s3:GetObject` for the `HeadObject` deduplication check and artifact verification, and `s3:AbortMultipartUpload` for cleanup if multipart transfer fails. |
| Principal verifying the destination | `s3:ListBucket` on the exact bucket ARN for owner-constrained `HeadBucket`. Add `s3:GetBucketLocation` on that bucket only if using the separate location lookup. A prefix-only list condition does not cover `HeadBucket`. |
| Release reader for a later authorized stack operation | `s3:GetObject` on the approved release objects. If the template pins an explicit version, require `s3:GetObjectVersion` there. Evaluate the stack operation's actual caller or CloudFormation service role. |
| Owner or bucket provisioning principal | For the reviewed sequence, scope `s3:CreateBucket`, `s3:PutBucketPolicy`, `s3:PutBucketVersioning`, and `s3:PutBucketTagging` to the exact bucket ARN. Scope readback to that bucket with `s3:ListBucket`, `s3:GetBucketOwnershipControls`, `s3:GetBucketPublicAccessBlock`, `s3:GetEncryptionConfiguration`, `s3:GetBucketPolicy`, `s3:GetBucketPolicyStatus`, `s3:GetBucketVersioning`, and `s3:GetBucketTagging`. |

Installed SAM CLI 1.171.0 uses `HeadObject` and an S3 transfer manager with `AES256` for the approved unsigned ZIP packaging path. Its artifact-version lookup through `GetObjectTagging` is used when code signing is requested. Ordinary packaging needs no object-tagging, ACL, object-deletion, bucket-administration, or KMS permissions. Keep the deployment identity scoped to artifacts, with CloudFormation proposal creation and readback approved separately under the Stage A runbook. IAM policies were left untouched. [SAM uploader source](https://github.com/aws/aws-sam-cli/blob/v1.171.0/samcli/lib/package/s3_uploader.py) · [SAM ZIP packaging source](https://github.com/aws/aws-sam-cli/blob/v1.171.0/samcli/lib/package/packageable_resources.py) · [S3 IAM action mapping](https://docs.aws.amazon.com/AmazonS3/latest/userguide/using-with-s3-policy-actions.html) · [Stage A proposal scope](PHASE02_DEPLOYMENT_PLAN.md#gate-a--prepare-the-ingest-proposal-after-upload-and-change-set-approval)

## Cost and retention

- **Storage.** S3 Standard charges for stored bytes over time, including old release keys and all noncurrent versions. Each version is stored and billed as a full object. Interrupted multipart uploads can also retain billable parts.
- **Requests.** Packaging can generate PUTs, multipart part requests, and HEAD requests for deduplication. Artifact verification or deployment can generate GET requests. Inventory and review can generate LIST requests.
- **Data transfer.** Standard uploads from the internet and S3-to-AWS transfers within Sydney generally have no S3 data-transfer charge. Internet downloads and chargeable network paths can add transfer costs.
- **Estimate inputs.** Use release frequency, compressed ZIP sizes, number and age of retained releases and object versions, request counts, and outbound transfer volumes against Sydney rates.

Leaving expiration unconfigured initially prevents a lifecycle rule from expiring the current or noncurrent object needed by an earlier template. Retain the packaged template, exact object keys, version IDs, and checksums together. Use a unique release prefix and avoid overwriting approved keys, since an unversioned template reference resolves to the current object. Review retention after identifying the oldest release that must remain recoverable. Versioning without Object Lock still permits permanent deletion by an authorized identity. [S3 pricing](https://aws.amazon.com/s3/pricing/) · [S3 Versioning](https://docs.aws.amazon.com/AmazonS3/latest/userguide/Versioning.html) · [Versioned Lambda code references](https://docs.aws.amazon.com/AWSCloudFormation/latest/TemplateReference/aws-properties-lambda-function-code.html)

## Exact creation commands for owner review

**For a future confirmed bucket-only operation.** The commands assume the named profile is signed in, has the selected Region configured, and its STS principal is approved. This sequence uses new-bucket defaults for ACLs, public access and encryption, then adds the TLS policy, versioning and tags. The create call uses the shared global namespace. If any step fails, stop and review the live configuration before resuming. [AWS CLI create-bucket](https://docs.aws.amazon.com/cli/latest/reference/s3api/create-bucket.html)

```powershell
$profile = 'thinkalpha'
$region = 'ap-southeast-2'
$project = '907813424745'
$bucket = 'thinkalpha-artifacts-907813424745-ap-southeast-2'
$bucketArn = "arn:aws:s3:::$bucket"
$cli = @('--profile', $profile, '--region', $region, '--no-cli-pager')
$target = @('--bucket', $bucket, '--expected-bucket-owner', $project)

function Invoke-ArtifactAws {
    $result = & aws @cli @args
    if ($LASTEXITCODE -ne 0) { throw "AWS CLI failed for $($args[0]) $($args[1])" }
    $result
}

$configuredRegion = aws configure get region --profile $profile
if ($LASTEXITCODE -ne 0 -or $configuredRegion -ne $region) { throw 'Unexpected CLI profile or Region' }
$identity = Invoke-ArtifactAws sts get-caller-identity --output json | Out-String | ConvertFrom-Json
if ($identity.Account -ne $project) { throw 'Unexpected AWS project' }
$identity.Arn

$configDir = Join-Path ([IO.Path]::GetTempPath()) ('thinkalpha-artifact-bucket-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $configDir -ErrorAction Stop | Out-Null
$policyPath = Join-Path $configDir 'tls-only-policy.json'
$tagPath = Join-Path $configDir 'bucket-tags.json'
$utf8 = [System.Text.UTF8Encoding]::new($false)

$tlsPolicy = @{
    Version = '2012-10-17'
    Statement = @(@{
        Sid = 'DenyInsecureTransport'
        Effect = 'Deny'
        Principal = '*'
        Action = 's3:*'
        Resource = @($bucketArn, "$bucketArn/*")
        Condition = @{ Bool = @{ 'aws:SecureTransport' = 'false' } }
    })
}
$tags = @{
    TagSet = @(
        @{ Key = 'Project'; Value = 'ThinkAlpha' }
        @{ Key = 'Environment'; Value = 'dev' }
        @{ Key = 'Purpose'; Value = 'deployment-artifacts' }
        @{ Key = 'ManagedBy'; Value = 'manual' }
    )
}
[IO.File]::WriteAllText($policyPath, (ConvertTo-Json -InputObject $tlsPolicy -Depth 10), $utf8)
[IO.File]::WriteAllText($tagPath, (ConvertTo-Json -InputObject $tags -Depth 10), $utf8)

Invoke-ArtifactAws s3api create-bucket --bucket $bucket --create-bucket-configuration "LocationConstraint=$region"
$actualRegion = Invoke-ArtifactAws s3api head-bucket @target --query BucketRegion --output text
if ($actualRegion -ne $region) { throw 'Unexpected artifact bucket Region' }

$ownership = Invoke-ArtifactAws s3api get-bucket-ownership-controls @target --query 'OwnershipControls.Rules[0].ObjectOwnership' --output text
if ($ownership -ne 'BucketOwnerEnforced') { throw 'Unexpected S3 Object Ownership' }
$block = (Invoke-ArtifactAws s3api get-public-access-block @target --output json | Out-String | ConvertFrom-Json).PublicAccessBlockConfiguration
if ($block.BlockPublicAcls -ne $true -or $block.IgnorePublicAcls -ne $true -or
    $block.BlockPublicPolicy -ne $true -or $block.RestrictPublicBuckets -ne $true) {
    throw 'Unexpected S3 Block Public Access configuration'
}
$algorithm = Invoke-ArtifactAws s3api get-bucket-encryption @target --query 'ServerSideEncryptionConfiguration.Rules[0].ApplyServerSideEncryptionByDefault.SSEAlgorithm' --output text
if ($algorithm -ne 'AES256') { throw 'Unexpected default encryption' }

$policyRead = aws s3api get-bucket-policy @cli @target 2>&1
$policyReadExit = $LASTEXITCODE
if ($policyReadExit -eq 0 -or ($policyRead | Out-String) -notmatch 'NoSuchBucketPolicy') {
    throw 'Could not confirm an empty bucket policy. Review S3 state before applying a policy.'
}
Invoke-ArtifactAws s3api put-bucket-policy @target --policy "file://$policyPath"
Invoke-ArtifactAws s3api put-bucket-versioning @target --versioning-configuration Status=Enabled
Invoke-ArtifactAws s3api put-bucket-tagging @target --tagging "file://$tagPath"

$versioning = Invoke-ArtifactAws s3api get-bucket-versioning @target --query Status --output text
$isPublic = Invoke-ArtifactAws s3api get-bucket-policy-status @target --query 'PolicyStatus.IsPublic' --output text
if ($versioning -ne 'Enabled' -or $isPublic -ne 'False') { throw 'Unexpected versioning or policy status' }
Invoke-ArtifactAws s3api get-bucket-policy @target --query Policy --output text
Invoke-ArtifactAws s3api get-bucket-tagging @target --output json
```

Compare the returned policy and tags with the proposed values and record the readbacks. Leave 15 minutes after enabling versioning before an independently approved release upload. Bucket creation approval covers this configuration only. Package upload and Stage A proposal preparation remain separate owner decisions. [Versioning propagation](https://docs.aws.amazon.com/AmazonS3/latest/userguide/manage-versioning-examples.html) · [Stage A runbook](PHASE02_DEPLOYMENT_PLAN.md)
