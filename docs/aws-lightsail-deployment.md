# AWS Lightsail pilot deployment

> **Existing live pilot:** this document's generic provisioner is not the
> update path for the running bus instance. It replaces the full public-port
> set and may rewrite live configuration. Read the
> [current handoff state](handoff.md#current-state)
> for the last verified runtime identity, exact rollback/backup, firewall
> baseline, guarded SSH workflow, and observed limitations. Do not run
> the simulator-first provisioning commands below against that instance.
> Use the repository's [guarded dashboard deployment tools](dashboard-deployment.md)
> for a separately approved existing-pilot overlay.
> A docs-only Git update does not require an AWS redeployment.

This guide creates the AWS identity used by the local deployment script and then
deploys the committed `obu-jtt808` source to a one-GB Lightsail instance in
Mumbai. The script creates the VM, a static IPv4 address, restricted firewall
rules, rolling snapshots, the host service, SQLite storage, and local simulator
configuration. It then runs the complete registration, authentication,
heartbeat, and location flow.

The physical OBU and every regulatory/state destination are out of scope. The
script creates only a dedicated simulator identity. Do not modify a bus until
the separate [`pilot-runbook.md`](pilot-runbook.md) prerequisites are complete.

## What remains human-controlled

A browser-use agent can navigate and populate non-secret forms while you
supervise. You must personally control these actions:

- enter the AWS root password, payment information, MFA response, passkey, or
  hardware-key touch;
- copy and store an IAM access-key secret, if the standalone-account path below
  is used;
- approve any paid resource and verify the selected AWS account and Region;
- approve deletion, credential rotation, or changes to physical OBU settings.

Never paste a root password, MFA code, secret access key, recovery code, private
SSH key, OBU authentication secret, or production certificate key into a chat,
browser-agent prompt, screenshot, ticket, or repository.

## 1. Create and secure the AWS account

If an organization already owns the AWS account, stop and ask its cloud
administrator for an IAM Identity Center assignment. Do not create parallel IAM
users or another AWS Organization.

For a new standalone account:

1. Open <https://aws.amazon.com/> and choose **Create an AWS account**.
2. Use a durable organization-controlled email address, not a temporary pilot
   mailbox. Set a unique password and complete the billing/contact verification.
3. Sign in once as **Root user**, open **Security credentials**, and register at
   least one phishing-resistant MFA method. A passkey or hardware security key
   is preferred. Record recovery procedures outside the repository.
4. Open **Account** and add current security, billing, and operations alternate
   contacts.
5. In **Account** -> **IAM user and role access to Billing information**, choose
   **Edit**, activate IAM access, and save. This lets the non-root administrator
   create and inspect the budget.
6. Do not create a root access key.
7. While completing this one-time bootstrap, open **IAM** -> **Users** ->
   **Create user**. Create `obu-admin`, enable console access, require a password
   reset, and attach the AWS-managed `AdministratorAccess` policy.
8. Sign in as `obu-admin`, change its password, register MFA for it, and verify
   the MFA challenge works. Use this identity for the remaining browser setup.
9. Sign out of root. Retain root only for account-recovery and other tasks that
   explicitly require it.

AWS recommends federation/temporary credentials for people, MFA, least
privilege, and avoiding root for routine work:
<https://docs.aws.amazon.com/IAM/latest/UserGuide/best-practices.html>.

## 2. Choose the CLI identity path

### Path A: existing IAM Identity Center (preferred)

Use this when the account already belongs to an AWS Organization with IAM
Identity Center. Ask the administrator to:

1. Create or select a permission set for this pilot.
2. Attach an inline policy allowing `lightsail:*` in `ap-south-1`, or initially
   use the organization's approved `PowerUserAccess` permission set.
3. Assign your user or group to the AWS account with that permission set.
4. Provide the AWS access-portal URL, Identity Center Region, AWS account ID,
   and permission-set name.

Do not enable a second Identity Center instance.

### Path B: new standalone pilot account

As of August 2026, AWS warns that enabling an AWS Organization can immediately
end credits associated with a free-tier account. Check the account's current
free-tier terms before enabling Organizations solely to obtain Identity Center.
For a small standalone pilot, a narrowly scoped programmatic IAM user is the
practical alternative; delete it when the pilot moves to organization-managed
SSO.

While signed in as the MFA-protected `obu-admin` administrator:

1. Open **IAM** -> **Policies** -> **Create policy** -> **JSON**.
2. Enter this policy:

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "ManageLightsailPilotInMumbai",
      "Effect": "Allow",
      "Action": "lightsail:*",
      "Resource": "*",
      "Condition": {
        "StringEquals": {
          "aws:RequestedRegion": "ap-south-1"
        }
      }
    }
  ]
}
```

3. Name it `ObuPilotLightsailProvisioner` and create it.
4. Open **IAM** -> **Users** -> **Create user**.
5. Name the user `obu-pilot-cli`. Do not enable Management Console access.
6. Attach `ObuPilotLightsailProvisioner` directly.
7. Open the new user's **Security credentials** tab and choose **Create access
   key** -> **Command Line Interface (CLI)**.
8. Acknowledge the long-lived credential warning. Copy the access-key ID and
   secret directly into the local `aws configure` prompts below. Do not let the
   browser agent read or retain the secret and do not download it into the
   repository.

This user can create and delete Lightsail resources in Mumbai. It cannot manage
IAM, billing, EC2, or resources in another Region. Rotate or delete the access
key when the pilot ends.

## 3. Create cost controls in the browser

Open <https://console.aws.amazon.com/cost-management/>:

1. Choose **Budgets** -> **Create budget**.
2. Choose **Customize (advanced)** -> **Cost budget**.
3. Name it `obu-pilot-monthly`.
4. Period: **Monthly**; recurring budget: **USD 15**.
5. Use unblended costs and leave the scope as all AWS services.
6. Add an **Actual** alert at 70 percent and a **Forecasted** alert at 100
   percent. Send both to an email address you monitor.
7. Review and create the budget. Confirm any subscription email AWS sends.

Also open **Billing preferences** and enable free-tier and billing alerts if the
account offers them. Cost data and forecasts are delayed; a budget is an alert,
not a hard spending cap.

AWS's current budget procedure is documented at
<https://docs.aws.amazon.com/cost-management/latest/userguide/create-cost-budget.html>.

## 4. Install local prerequisites on Windows

Run PowerShell as your normal user, not Administrator unless the installer
requires elevation:

```powershell
winget install --id Microsoft.PowerShell -e
winget install --id Amazon.AWSCLI -e
```

Open a new **PowerShell 7 (`pwsh`)** window, then verify:

```powershell
$PSVersionTable.PSVersion
aws --version
ssh -V
git --version
python --version
```

The provisioner requires PowerShell 7 or newer and Python 3.11 or newer.
Verify versions in the current environment. If `ssh` is missing, enable the Windows
**OpenSSH Client** optional feature. The provisioner imports a locally generated
RSA public key into Lightsail; the private key never leaves your machine.

## 5. Configure AWS CLI authentication

For Identity Center Path A:

```powershell
aws configure sso --profile obu-pilot
aws sso login --profile obu-pilot
aws sts get-caller-identity --profile obu-pilot
```

Use the access-portal URL, Identity Center Region, account, and permission set
provided by the administrator. AWS documents this flow at
<https://docs.aws.amazon.com/cli/latest/userguide/cli-configure-sso.html>.

For standalone IAM-user Path B:

```powershell
aws configure --profile obu-pilot
```

Enter the access-key ID and secret only at the prompts. Set:

```text
Default region name: ap-south-1
Default output format: json
```

Verify the account before provisioning:

```powershell
aws sts get-caller-identity --profile obu-pilot
```

Compare the returned account ID with the AWS console. Do not proceed if it is
not the intended pilot account.

## 6. Review exactly what the provisioner will do

From the repository root, inspect:

- `deploy/aws/provision.ps1` - local orchestration;
- `deploy/aws/cloud-init.yaml` - non-secret package bootstrap;
- `deploy/aws/remote-install.sh` - root-owned service/config installation.

The script:

1. detects the caller's public IPv4 address;
2. queries active Lightsail Ubuntu blueprints and one-GB bundles instead of
   assuming their identifiers;
3. creates or reuses `obu-jtt808-pilot` in Mumbai;
4. imports a local public SSH key;
5. creates and attaches a static IPv4 address;
6. atomically replaces public firewall rules with SSH and port 6807 restricted
   to the detected `/32` address;
7. enables daily automatic snapshots unless explicitly disabled;
8. deploys committed `HEAD` as a versioned, immutable release;
9. generates the device secret on the VM and never prints it;
10. starts the unprivileged systemd service and checks `/readyz`;
11. writes ignored local simulator configuration under
    `deploy/aws/.state/`; and
12. runs the full client flow from the local machine.

Uncommitted working-tree changes are deliberately not deployed. Commit and
review a change before putting it on the pilot server.

## 7. Provision and run the plain-TCP smoke test

**Simulator-first installations only, after approval of paid resources and the
exact target.** The example name is also the existing live pilot's name; do not
run this example against that instance. A fresh installation needs its own
approved resource names. A documentation cleanup is not permission to create
resources or modify the current pilot.

From the repository root:

```powershell
.\deploy\aws\provision.ps1 `
  -AwsProfile obu-pilot `
  -Region ap-south-1 `
  -InstanceName obu-jtt808-pilot
```

The first run normally takes several minutes while Ubuntu completes cloud-init.
The script can be rerun for an approved simulator installation: it replaces the
firewall source address, deploys committed `HEAD` as another release, preserves
the existing registry/device secret and SQLite database, rewrites service
configuration, restarts the service, and repeats the smoke test. An existing
registry's `source_cidrs` are **not** automatically updated to the caller's new
address. Review both authorization layers; a successful firewall update alone
does not establish that the simulator will be accepted.

If provisioning fails after AWS creates the instance, the script deliberately
leaves the instance and static IP in place for diagnosis instead of performing
an automatic destructive rollback. They continue to incur charges; inspect the
reported error, rerun the idempotent script, or follow the supervised deletion
checklist below.

Successful output ends with the static IP, plain endpoint, deployment-state
path, and a simulator summary whose status is `complete`.

Generated local state is ignored by Git:

```text
deploy/aws/.state/deployment.json
deploy/aws/.state/simulator.aws-plain.json
deploy/aws/.state/known_hosts
```

The private SSH key defaults to:

```text
%USERPROFILE%\.ssh\obu-jtt808-pilot_lightsail_rsa
```

## 8. Optional deployed TLS simulator test

To test the independent TLS listener as well:

```powershell
.\deploy\aws\provision.ps1 `
  -AwsProfile obu-pilot `
  -Region ap-south-1 `
  -InstanceName obu-jtt808-pilot `
  -EnableTestTls
```

This opens port 6808 only to the same source `/32`, creates a disposable 30-day
self-signed test certificate with the static IP in its SAN, downloads only the
public certificate, and runs the verified TLS simulator flow. The private key
stays on the VM.

This certificate is not production PKI. More importantly, a TLS listener does
not make a plaintext OBU support TLS. Use it on a physical OBU only after the
vendor proves that exact firmware can initiate TLS and validate the selected
certificate. Otherwise use plain JT/T 808 inside a private APN/VPN or equivalent
layered network protection.

## 9. Diagnostics

Read the generated deployment state:

```powershell
Get-Content .\deploy\aws\.state\deployment.json
```

Use the `sshKeyPath` and `staticIp` values from that file:

```powershell
ssh -i <SSH_KEY_PATH> ubuntu@<STATIC_IP> `
  "sudo systemctl status obu-jtt808 --no-pager"

ssh -i <SSH_KEY_PATH> ubuntu@<STATIC_IP> `
  "sudo journalctl -u obu-jtt808 -n 100 --no-pager"
```

Tunnel the loopback-only management endpoint:

```powershell
ssh -i <SSH_KEY_PATH> -L 9108:127.0.0.1:9108 ubuntu@<STATIC_IP>
```

In another terminal:

```powershell
Invoke-RestMethod http://127.0.0.1:9108/readyz
Invoke-WebRequest http://127.0.0.1:9108/metrics |
  Select-Object -ExpandProperty Content
```

The optional operator dashboard uses a separate loopback port and is disabled
by default. Before public deployment is approved, extend the administrative
tunnel locally:

```powershell
ssh -i <SSH_KEY_PATH> `
  -L 9108:127.0.0.1:9108 `
  -L 9110:127.0.0.1:9110 `
  ubuntu@<STATIC_IP>
```

Browse <http://127.0.0.1:9110/>. The one-bus pilot operator approved the standard
OpenStreetMap tile service on 29 August 2026; authenticated AWS dashboard
deployments therefore configure its HTTPS tile URL and required attribution. The
complete dashboard security and tile configuration is in
[`server.md`](server.md#operator-dashboard).

For an explicitly approved public deployment, use the pilot static IPv4 address
directly or create a DNS A record such as `dashboard.example.com` pointing to
it. Install a current Caddy CLI on the trusted operator workstation, generate a
bcrypt hash interactively, and save only that hash outside the repository:

```powershell
caddy hash-password | Set-Content C:\secure\obu-dashboard-password.hash
```

Then review the AWS account, Region, instance, HTTPS address, username, and exact
firewall delta with the operator. For a simulator-first installation only, after
approval, the normal provisioner accepts these additional opt-in parameters:

```powershell
pwsh .\deploy\aws\provision.ps1 `
  -EnableDashboard `
  -DashboardUsername operator `
  -DashboardPasswordHashPath C:\secure\obu-dashboard-password.hash
```

Omit `-DashboardDomain` to use the static IP, or supply it for an approved DNS
name. For an IP address, Caddy 2.11.4 or newer requests Let's Encrypt's
`shortlived` ACME profile; these publicly trusted certificates last about six
days and are renewed automatically. The script refuses a hash stored inside the
repository and refuses a supplied DNS name that does not resolve to the pilot
static IP. It opens only TCP 443 globally for
the dashboard; port 80 remains closed, and ports 9110 and 9108 remain bound to
loopback. Existing OBU and SSH allow-list rules remain necessary for their own
traffic. Caddy terminates HTTPS, enforces Basic Auth, removes the Authorization
header upstream, and proxies only to `127.0.0.1:9110`. The script never accepts
or logs the plaintext password. An existing live device registry is preserved;
the simulator-only registry is created only on a new installation. Rerunning
without `-EnableDashboard` removes the
443 firewall rule, disables Caddy, and leaves certificate state in place.

Basic Auth should use a unique, high-entropy password and a secure distribution
channel. Rotate the hash when a user loses access; use an identity-aware proxy
with MFA if the pilot grows beyond a small controlled operator group.

If an approved simulator source address changes, inspect both the full firewall
and existing registry before choosing a bounded update. The provisioner replaces
the firewall, but the remote installer creates `devices.json` only if absent:
[`provision.ps1:380-410`](https://github.com/kwatra/obu-jtt808/blob/5e7fb9f17f959bd3bbe22cff272794b61b51e853/deploy/aws/provision.ps1#L380-L410),
[`remote-install.sh:109-126`](https://github.com/kwatra/obu-jtt808/blob/5e7fb9f17f959bd3bbe22cff272794b61b51e853/deploy/aws/remote-install.sh#L109-L126).
Do not use a generic rerun for a physical-bus source change; follow the separately
approved [rotation runbook](bus-source-ip-rotation.md).

### Existing pilot dashboard maintenance

The reusable code is now tracked in `deploy/aws/dashboard/`, rather than
requiring an agent session directory. Follow
[Dashboard deployment and inspection](dashboard-deployment.md) for private
local settings, fresh baseline capture, packaging, watchdog lifecycle,
activation and recovery. Code is committed; credentials, local target files,
known-host trust material, archives and generated state are not.
The promoted/refactored tools have local/mock coverage; their historical
session predecessors performed the recorded rollouts. Promotion alone is not
evidence of a new AWS execution.

Treat repository verification, runtime activation and fresh physical traffic as
three different claims. Read back the active immutable release, its manifest and
served static hashes before an approved overlay. The inherited `deployed-commit`
marker may describe a base installation rather than current overlaid assets;
do not overwrite it to match Git. Preserve approved ingest configuration,
registry/authentication, Caddy, vendor assets, schema and retained rows.

Require an application-consistent online SQLite backup, inspected/encrypted
protected-file backup and exact previous-release rollback before activation.
A same-VM backup with its key on that VM is not off-host disaster recovery.
Any temporary SSH rule must have an independently guarded restoration deadline
and be removed with complete firewall readback afterward. Do not reuse a stale
source-IP list or controller recipe. Global TCP6807 discovery requires a
separately approved always-on cloud-side watchdog, not the SSH maintenance timer.

After an asset update, reload the browser; API polls cannot replace already
loaded JavaScript. Validate selected/unchecked cards, period-aligned replay,
unchanged empty-period views and shared fitting using synthetic static-asset
tests before considering live inspection. Include the Last active >3bus
default, explicit no-match/none behavior and both ten-minute activity clock
bases. Use [the operator reference](server.md#operator-dashboard)
and [regression guide](dashboard-ui-test-migration.md), not retired screenshot
expectations. Record on-VM accepted/raw growth separately: no arrivals during a
quiet window means ingest continuity is **unverified**, not proven by readiness,
HTTPS or map rendering. No dashboard action establishes regulatory continuity.

## 10. Cost and deletion controls

The provisioner does not delete infrastructure. Before any teardown:

1. stop all OBU/simulator traffic;
2. create and verify an application-consistent SQLite backup;
3. take a manual Lightsail snapshot that will survive instance deletion;
4. record the deployed commit and static IP;
5. delete the instance only with explicit human approval;
6. release an unattached static IPv4 address to avoid charges; and
7. delete or rotate the standalone IAM access key.

Lightsail automatic snapshots are deleted when the source instance is deleted;
manual snapshots are retained and billed until explicitly deleted. Never use an
automated cleanup command from a browser agent without reading back the exact
resource names and obtaining human confirmation.

## 11. Future data storage

This deployment keeps operational state and raw evidence in SQLite. It does not
pretend to archive data to S3. After the one-bus flow is stable, add an exporter
that creates compressed, date/terminal-partitioned raw and parsed objects in a
private Mumbai-region bucket. At that stage, decide whether to attach a
Lightsail object-storage bucket or move the listener to EC2 with an IAM instance
role before adding Athena/Glue processing.
