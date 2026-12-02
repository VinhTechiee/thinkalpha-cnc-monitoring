# ThinkAlpha current state

Baseline prepared on 2026-11-24 from the completed technical audit and a fresh repository and CLI inspection.

## Repository and implementation

- Project directory and Git root are both `C:\Users\Lenovo\Documents\ChatGPT\Thinkalpha`. Before this report, Git had 30 untracked files, an empty index, no commits, no remote, and an unborn `master` branch.
- **Raw ingestion** receives S3 manifest notifications through SQS. The Python worker validates v1 paths, manifest metadata, exact CSV bytes and SHA-256, sample counts, channel units, nanosecond timestamps, and sequence continuity within a block. A DynamoDB lease gates completion. The source queue uses partial batch failures and a dead-letter queue. `COMPLETE` records successful validation. [Raw handler](cloud/raw_processor/handler.py) · [Data contract](contracts/v1/README.md)
- **Telemetry ingestion** validates `telemetry` and `status` topics, deduplicates events in DynamoDB, and conditionally updates the latest status. The canonical machine ID is `cnc-01`. The local handler rejects `CNC_01`. The alerts topic is documented only. [Telemetry handler](cloud/telemetry_processor/handler.py)
- **Infrastructure** uses SAM and Python 3.13. Local builds contain both handlers. The template defines S3/SQS and IoT/Lambda paths, their execution roles and log groups, and three DynamoDB tables. Node.js remains a parallel legacy implementation. The target is `thinkalpha-dev` in `ap-southeast-2`. Live deployment and the ownership and notifications of `thinkalpha-raw-2026-vn01` are unverified. [SAM template](infra/template.yaml)
- **Pilot gaps** include the IPC427E file adapter, real GSV-8DS DAQ profiles, durable buffering and uploads, MQTT reconnect, cross-block gap reconciliation, and monitoring, DSP and alerts. The supplied DAQ profile and two-row CSV are synthetic. [Architecture](docs/architecture.md)
- **Prior verification** passed 15 Python tests, 10 Node.js tests, local template lint, and an offline SAM transform. Those tests were carried forward from the audit. AWS service integration and sustained hardware capture remain unverified.

## Secret and sensor data review

Scanned all 30 pre-existing untracked files for AWS credential formats, credential assignments, private-key blocks, token formats, signed URLs, opaque high-entropy strings, and data-like files outside the known fixtures. The scan flagged **zero candidates**. The only sensor dataset in the staging list is the two-row `synthetic-v1` fixture. Its 209 bytes and SHA-256 match the manifest. This was a local pattern and file-content review. [Fixture](tests/fixtures/block.csv) · [Manifest](tests/fixtures/manifest.json)

`.gitignore` excludes `.env` variants, `.aws/`, `*.pem`, `*.key`, `*.pfx`, `*.p12`, `spool/`, `data/`, build output and caches. Keep credentials, certificate bundles, and actual sensor exports outside the workspace or in designated ignored locations. The explicit list below limits staging to reviewed files. [Ignore rules](.gitignore)

## Initial local commit

Run the following in normal PowerShell. The reported Git setting is `core.autocrlf=true`. The `.gitattributes` rule preserves the checksum-sensitive CSV on checkout. If the file already exists, ensure it contains the rule and review the full file before staging. The expected staged set is 32 files, including the 30 reviewed files, this report, and `.gitattributes`.

```powershell
Set-Location -LiteralPath 'C:\Users\Lenovo\Documents\ChatGPT\Thinkalpha'

if (-not (Test-Path -LiteralPath '.gitattributes')) {
    Set-Content -LiteralPath '.gitattributes' -Value 'tests/fixtures/block.csv -text' -Encoding ascii
}
$csvAttribute = git check-attr text -- tests/fixtures/block.csv
if ($csvAttribute -ne 'tests/fixtures/block.csv: text: unset') { throw 'Review the CSV line-ending rule.' }

$baselineFiles = @(
    '.cursor/rules/aws-agent-toolkit.mdc', '.gitignore', 'AGENTS.md', 'README.md',
    'cloud/.gitkeep', 'cloud/aws.js', 'cloud/package.json', 'cloud/raw-validation.js',
    'cloud/raw.js', 'cloud/raw_processor/__init__.py', 'cloud/raw_processor/aws.py',
    'cloud/raw_processor/handler.py', 'cloud/raw_processor/validation.py',
    'cloud/requirements.txt', 'cloud/telemetry.js',
    'cloud/telemetry_processor/__init__.py', 'cloud/telemetry_processor/aws.py',
    'cloud/telemetry_processor/handler.py', 'cloud/validation.js', 'cloud/validation_v1.py',
    'contracts/v1/README.md', 'dashboard/.gitkeep', 'docs/architecture.md', 'edge/.gitkeep',
    'infra/.gitkeep', 'infra/template.yaml', 'tests/cloud.test.js',
    'tests/fixtures/block.csv', 'tests/fixtures/manifest.json', 'tests/test_cloud.py',
    'THINKALPHA_CURRENT_STATE.md', '.gitattributes'
)

git add -- @baselineFiles
if ($LASTEXITCODE -ne 0) { throw 'Staging failed.' }

$staged = @(git diff --cached --name-only)
if (Compare-Object -ReferenceObject $baselineFiles -DifferenceObject $staged) {
    throw 'The staged files differ from the reviewed list.'
}
$workingCsv = git hash-object --no-filters -- tests/fixtures/block.csv
$stagedCsv = git rev-parse ':tests/fixtures/block.csv'
if (-not $workingCsv -or $workingCsv -ne $stagedCsv) { throw 'The staged CSV bytes differ.' }
git diff --cached --check
if ($LASTEXITCODE -ne 0) { throw 'Review the staged diff checks before committing.' }
git diff --cached --name-status
```

Review the staged list before running the commit commands.

```powershell
git commit -m 'Establish ThinkAlpha repository baseline'
if ($LASTEXITCODE -ne 0) { throw 'Commit failed.' }
git branch -m main
```

## Connect a private GitHub repository

Create an empty repository on GitHub with **Private** visibility and no generated README, license, or ignore file. Verify the Private badge and copy its HTTPS URL. Authenticate through Git Credential Manager or your approved GitHub sign-in. [GitHub import guide](https://docs.github.com/en/migrations/importing-source-code/using-the-command-line-to-import-source-code/adding-locally-hosted-code-to-github)

```powershell
$remoteUrl = 'https://github.com/OWNER/REPOSITORY.git'
$remoteRefs = @(git ls-remote $remoteUrl)
if ($LASTEXITCODE -ne 0 -or $remoteRefs.Count -ne 0) { throw 'Check access and confirm the remote is empty.' }
git remote add origin $remoteUrl
if ($LASTEXITCODE -ne 0) { throw 'Could not add origin.' }
git remote get-url origin
```

When ready to publish the reviewed commit to the verified private repository, run `git push -u origin main` manually.

## Recover the `thinkalpha` AWS CLI profile

AWS CLI **2.39.7** is installed. Local help confirms console-based `aws login`, cross-device `--remote`, and IAM Identity Center SSO support. The audit shell listed no profiles, and the `thinkalpha` lookup returned a missing-profile error. The normal Windows user's AWS config could not be verified from this session.

1. In **AWS Settings → View all projects → ThinkAlpha → Overview → Additional Info**, confirm the selected Region and note the project’s underlying AWS account ID. Continue with the commands below once the selected Region is confirmed as `ap-southeast-2`. [AWS project Regions](https://docs.aws.amazon.com/accounts/latest/reference/project-regions.html)
2. In the normal Windows PowerShell session, run `aws login --profile thinkalpha --region ap-southeast-2`. In the browser, sign in through the existing authorized social provider and select the existing ThinkAlpha project. The CLI manages temporary credentials. If the browser callback is unavailable, add `--remote` and keep the sign-in code private. [AWS CLI sign-in](https://docs.aws.amazon.com/cli/latest/userguide/cli-configure-sign-in.html) · [New AWS experience](https://docs.aws.amazon.com/accounts/latest/reference/sign-in-new.html)
3. Verify the profile and compare the STS result to the project’s account ID in AWS Settings. If the stored Region is blank or wrong, run `aws configure set region ap-southeast-2 --profile thinkalpha` and retry the checks.

   ```powershell
   aws configure get region --profile thinkalpha
   aws sts get-caller-identity --profile thinkalpha --region ap-southeast-2 --query Account --output text --no-cli-pager
   ```

4. After the account ID matches, this optional read-only call verifies stack visibility in Sydney. The STS response verifies account identity and AWS Settings verifies the project’s assigned Region.

   ```powershell
   aws cloudformation describe-stacks --profile thinkalpha --region ap-southeast-2 --stack-name thinkalpha-dev --query 'Stacks[0].{Id:StackId,Status:StackStatus}' --output table --no-cli-pager
   ```

If your administrator has supplied an IAM Identity Center portal and permission set, use `aws configure sso --profile thinkalpha`, select the authorized project and permission set, set the CLI default Region to `ap-southeast-2`, then run `aws sso login --profile thinkalpha` and repeat the verification. [AWS IAM Identity Center CLI setup](https://docs.aws.amazon.com/cli/latest/userguide/cli-configure-sso.html)

## Next code changes

| Defect | Next files and expected change |
|---|---|
| A finite manifest number such as `1e200` passes validation and overflows DynamoDB serialization | Start in [cloud/raw_processor/validation.py](cloud/raw_processor/validation.py#L28). Enforce persistence-safe numeric bounds before claiming a block. Review [cloud/raw_processor/aws.py](cloud/raw_processor/aws.py#L9) for the conversion boundary and add a regression case to [tests/test_cloud.py](tests/test_cloud.py). |
| A far-future heartbeat can hold the current status snapshot | Update [cloud/telemetry_processor/handler.py](cloud/telemetry_processor/handler.py#L82) to bound live heartbeat timestamps against broker receipt time while preserving Last Will and retry behavior. Add future-skew and normal-heartbeat regression cases to the Python tests. |
