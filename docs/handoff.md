# Project handoff and resume guide

Last updated: 23 August 2026.

This file is the starting point when resuming the pilot from another machine or
another Codex task. The private repository is:

<https://github.com/kwatra/obu-jtt808>

## Current outcome

The repository contains a runnable pilot-grade JT/T 808 TCP server, an OBU
simulator, tests, container artifacts, operational documentation, and an
idempotent AWS Lightsail deployment workflow.

Implemented server scope:

- ordinary unencrypted JT/T 808 over plain TCP;
- an independent optional TLS 1.2+ transport listener and optional/required
  mTLS;
- observed legacy Chemito JT/T 808-2011/2013-compatible headers plus JT/T
  808-2019 versioned headers for the implemented pilot flow;
- registration `0x0100`/`0x8100`, authentication `0x0102`, terminal common
  response `0x0001`, heartbeat `0x0002`, location `0x0200`, and platform common
  response `0x8001`;
- observed Chemito message/location extensions with lossless preservation of
  unknown extensions;
- incremental bounded TCP framing, escape/checksum/length validation, timeouts,
  connection/rate limits, authentication, structured logs, health/metrics,
  SQLite WAL persistence, graceful shutdown, and replay-safe location
  deduplication; and
- a configurable simulator that completes the real socket flow over plain TCP,
  verified TLS, or mTLS.

The AWS automation was added in functional code commit `cc812ce`. Always trust
the pulled branch and `git log` over this historical reference.

## Deployment status

No AWS resources have been created from this task. The prior machine did not
have AWS CLI installed or AWS credentials configured. Therefore:

- there is no known Lightsail instance, static IP, AWS bill, certificate, or
  cloud-hosted database yet;
- `deploy/aws/provision.ps1` has been syntax-checked but has not been exercised
  against a live AWS account; and
- the first live run must be supervised, with the AWS account ID, Mumbai Region,
  selected one-GB bundle, source CIDR, and estimated cost read back before
  accepting resource creation.

## Verified state

The last local verification used:

```powershell
python -m unittest discover -s tests -v
```

Result: 33 tests passed and one optional test skipped. The skipped test requires
the separately controlled sanitized 807-frame dataset through
`JTT808_REFERENCE_CAPTURE_DIR`.

Additional checks passed:

- PowerShell parser validation for `deploy/aws/provision.ps1`;
- Git Bash `bash -n` validation for `deploy/aws/remote-install.sh`;
- enforced LF endings for Linux shell/YAML assets; and
- `git diff --check`.

## Resume on a new machine

Clone and orient:

```powershell
git clone https://github.com/kwatra/obu-jtt808.git
Set-Location obu-jtt808
git status --short --branch
git log -3 --oneline --decorate
Get-Content -Raw AGENTS.md
Get-Content -Raw docs\aws-lightsail-deployment.md
```

Validate locally:

```powershell
python --version
python -m pip install -r requirements-dev.txt
python -m unittest discover -s tests -v
```

The complete account/IAM/browser-agent procedure is in
[`aws-lightsail-deployment.md`](aws-lightsail-deployment.md). It contains two
identity paths:

- use existing organization-managed IAM Identity Center when available; or
- for a standalone pilot account where creating an AWS Organization would harm
  applicable free-tier credits, use the documented Mumbai-restricted
  `obu-pilot-cli` IAM user temporarily and delete/rotate it after the pilot.

The human supervisor must personally handle payment details, root and IAM MFA,
passwords, access-key secrets, and any destructive approval. Do not expose those
values to a browser agent or Codex task.

## First AWS deployment

After completing account setup and creating the local `obu-pilot` AWS CLI
profile, verify the identity:

```powershell
aws sts get-caller-identity --profile obu-pilot
```

Then deploy plain TCP and run the end-to-end simulator:

```powershell
.\deploy\aws\provision.ps1 `
  -AwsProfile obu-pilot `
  -Region ap-south-1 `
  -InstanceName obu-jtt808-pilot
```

The workflow creates or reuses:

- instance `obu-jtt808-pilot` in Mumbai;
- static IP resource `obu-jtt808-pilot-ip`;
- SSH key-pair name `obu-jtt808-pilot-deploy`, importing only a locally generated
  RSA public key;
- TCP 22 and 6807 firewall rules restricted to the caller's public `/32`;
- a loopback-only metrics listener on 9108;
- daily rolling automatic snapshots; and
- a simulator registry entry `000000000001` whose secret is generated and kept
  on the VM.

It saves non-secret local state under the ignored
`deploy/aws/.state/deployment.json` and runs registration, authentication,
heartbeat, and five location reports.

After plain TCP succeeds, verified TLS simulator testing is optional:

```powershell
.\deploy\aws\provision.ps1 `
  -AwsProfile obu-pilot `
  -Region ap-south-1 `
  -InstanceName obu-jtt808-pilot `
  -EnableTestTls
```

That mode uses a disposable 30-day self-signed test certificate. It is not
production PKI and is not proof that a physical OBU supports TLS.

## Important current limitations

- Application-layer JT/T 808 encryption is unsupported and explicitly rejected.
- Subpackage header fields are parsed, but bounded body reassembly is not
  implemented; subpackaged messages are explicitly rejected.
- The implemented message set is the pilot-critical Chemito flow, not every
  message in every JT/T 808 edition.
- The current durable store is a single-host SQLite database. There is no S3
  exporter, managed PostgreSQL, Athena/Glue pipeline, or multi-instance failover
  yet.
- The large historical sanitized capture is not committed and must remain under
  operator access/retention controls.
- Source-IP restriction works for the local simulator. Mobile-carrier OBU egress
  may change; prefer a private APN/VPN rather than opening plain TCP broadly.
- Automatic Lightsail snapshots are deleted with the source instance. Take and
  verify a manual/application-consistent backup before teardown.

## Recommended next actions

1. Complete the supervised AWS account, MFA, IAM, and USD 15 budget setup.
2. Install PowerShell 7, AWS CLI v2, OpenSSH, Git, and Python 3.11+ on the new
   machine.
3. Authenticate profile `obu-pilot` and verify the returned AWS account ID.
4. Run the plain deployment once and capture the complete output.
5. Verify `/readyz`, metrics through an SSH tunnel, structured logs, and SQLite
   counts.
6. Optionally rerun with `-EnableTestTls` and confirm the verified TLS client
   flow.
7. Observe a simulator soak before preparing a physical bus.
8. For a real bus, follow `pilot-runbook.md` exactly, add only a separate
   approved vendor destination, and prove the regulatory feed remains current.
9. After the one-bus data is stable, implement immutable raw/parsed object export
   before selecting Athena/Glue or managed PostgreSQL processing.

## Documentation map

| File | Purpose |
|---|---|
| `AGENTS.md` | Mandatory agent reading order, safety, invariants, and verification |
| `README.md` | Project overview, protocol scope, layout, local commands, tests |
| `docs/aws-lightsail-deployment.md` | Exact AWS account/IAM/browser/CLI/deployment procedure |
| `docs/server.md` | Protocol, configuration, TLS, persistence, metrics, operations |
| `docs/simulator.md` | Client JSON, plain/TLS/mTLS and replay testing |
| `docs/pilot-runbook.md` | One-bus go/no-go, regulatory continuity, evidence, rollback |
| `deploy/aws/provision.ps1` | Idempotent local AWS orchestration |
| `deploy/aws/cloud-init.yaml` | Non-secret instance prerequisites |
| `deploy/aws/remote-install.sh` | Versioned host install and systemd service |

## Secrets and generated state

The following must remain uncommitted:

- `.env`, `config/devices.json`, and `config/simulator.json`;
- `deploy/aws/.state/`;
- AWS configuration/credential files;
- SSH and TLS private keys;
- `certs/`, `data/`, SQLite files, and raw captures.

If a secret appears in logs, chat, Git history, or a screenshot, stop, revoke or
rotate it, and document the incident before proceeding.
