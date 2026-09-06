# Instructions for Codex and other coding agents

This repository is the standalone JT/T 808 pilot server and simulator. It is
independent of the former parent OBU repository and its canonical private remote
is `https://github.com/kwatra/obu-jtt808`.

## Required reading order

Before changing or deploying anything, read these files completely:

1. `docs/handoff.md` - current state, verified results, and next actions;
2. `README.md` - supported protocol scope and project layout;
3. `docs/aws-lightsail-deployment.md` - AWS identity and deployment procedure;
4. `docs/server.md` - protocol, storage, TLS, configuration, and operations;
5. `docs/simulator.md` - client configuration and end-to-end testing; and
6. `docs/pilot-runbook.md` - one-bus safety, evidence, rollback, and regulatory
   continuity.

Inspect the implementation and tests relevant to a task rather than relying
only on the documentation.

## Non-negotiable safety boundaries

- Server and simulator work only. Never modify, redirect, proxy, intercept, or
  replace an AIS 140/state/regulatory destination.
- A real-bus test may add only an approved separate vendor/operational
  destination slot, after recording the original configuration and rollback.
- TLS is an optional TCP transport wrapper, not part of the JT/T 808 application
  protocol. Do not claim a physical OBU supports it without evidence for that
  exact firmware. If unsupported, use the plain listener inside a private
  APN/VPN or equivalent layered network protection.
- Never commit AWS credentials, IAM access keys, SSH private keys, OBU
  authentication secrets, production certificates, raw vehicle captures, live
  device registries, `.env` files, SQLite databases, or generated deployment
  state.
- Do not create paid AWS resources, change IAM, delete infrastructure, commit,
  push, or touch a physical OBU unless the user authorizes that action.
- Before any destructive cloud action, read back the AWS account, Region, and
  exact resource names and obtain explicit human approval.

## Implementation invariants

- Preserve support for the observed legacy Chemito JT/T 808-2011/2013-compatible
  header and the implemented JT/T 808-2019 versioned header flow.
- Preserve raw frames, including rejected and duplicate arrivals.
- Never deduplicate on socket, arrival time, or message serial. The current
  location identity uses terminal, body timestamp, and complete-body digest.
- Reject or explicitly mark non-zero application-layer encryption and
  subpackaging as unsupported until bounded implementations exist.
- Corrupt checksums are never acknowledged as successful. Commit persistence
  before sending success acknowledgements.
- Keep metrics on loopback or a management network. Do not publicly expose port
  9108.
- Keep the plain and TLS listeners independently configurable.

## Development and verification

Python 3.11 or newer is required. Runtime code uses only the standard library.
Run before handing off protocol/server changes:

```powershell
python -m pip install -r requirements-dev.txt
python -m unittest discover -s tests -v
```

The optional historical capture test requires an operator-supplied sanitized
dataset and is expected to skip when `JTT808_REFERENCE_CAPTURE_DIR` is unset.

For AWS automation changes, also validate:

```powershell
$errors = $null
[System.Management.Automation.Language.Parser]::ParseFile(
  (Resolve-Path 'deploy/aws/provision.ps1'),
  [ref]$null,
  [ref]$errors
) | Out-Null
$errors

& 'C:\Program Files\Git\bin\bash.exe' -n deploy/aws/remote-install.sh
git diff --check
```

`deploy/aws/provision.ps1` deploys committed `HEAD`, deliberately excluding
uncommitted application changes. Review and commit intended changes before
running it. The generated `deploy/aws/.state/` directory is ignored and must
remain uncommitted.

## Working-tree and Git discipline

Preserve unrelated user changes. Use the existing `main` branch unless the user
requests another workflow. Do not rewrite published history. Report exact test
commands/results and distinguish local validation from a real AWS deployment.

## Repository-owned deployment and documentation tools

For existing-pilot dashboard maintenance, also read
`docs/dashboard-deployment.md`. Reusable overlay, SSH-guard, inspection,
packaging and main-readback code belongs in `deploy/aws/dashboard/`; use the
tracked tools rather than reconstructing a workflow from an agent session.
The generic `deploy/aws/provision.ps1` remains simulator-first, not a live-pilot
update command. Tool availability is not authorization to run a cloud mutation.

Keep operator credentials, SSH trust files, local deployment settings and
generated state out of Git. Read back the current target/release/firewall;
never reuse an old source pin or a historical restore payload blindly.
Local/mock validation of a promoted tool is not evidence it ran on AWS.

For documentation changes, run `node tools\check_doc_links.js`. It checks
inline local file/heading links, including new non-ignored Markdown files,
without fetching external URLs. Keep dated handoff evidence in its historical
archive and update the current entry instead of adding competing latest defaults.

## Local dashboard preview map tiles

Always render basemap tiles when presenting a local synthetic dashboard for UI
review, unless the user explicitly requests an offline/no-external-request view.
Start the preview with:

```powershell
python -m tools.preview_dashboard --port 9111 --map-tiles
```

Keep the synthetic-data banner and OpenStreetMap attribution visible. Confirm
that tiles actually load in the browser, not merely that the API reports them
enabled. If the provider is unavailable, report the missing basemap rather than
presenting the grid-only view as a completed map preview.

The operator approved this preference for local synthetic previews on
5 September 2026. Tile requests disclose the browser IP and displayed map area
to OpenStreetMap. This instruction does not authorize external disclosure of
live/production locations, change the server's privacy-safe defaults, or permit
cloud, deployment, or physical-OBU changes.
