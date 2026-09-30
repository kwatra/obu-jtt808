# Vidya CAN dictionary

The CAN page defaults to **Vidya Bus / WangHu V1.0**. This is an operator-selected
interpretation, not automatic identification of a bus model or firmware. It
decodes exact 29-bit identifiers, including priority, destination and source,
from structurally valid retained uploads. It does not send commands or change
CAN acquisition, authentication, acknowledgements, the registry or stored rows.
Previously rejected uploads retain their original outcome.

## Evidence and supported measurements

Source: operator-supplied `Vidya_Bus_DBC.dbc`, header `WangHu V1.0`, 104,676 bytes,
SHA-256 `fe1395f5d9626d6f2d1ffe9e88880508f2475a2a8c71e16eeed49068facb7dcb`.
The original file remains private and unchanged. Chinese comments and temperature
units decode as GB18030. The runtime contains only the selected factual mappings,
uses the Python standard library, and returns source filename, line, symbol,
message and hash with each reading.

With operator authorization on 30 September 2026, a byte-preserved copy is
archived at [`dbc\vidya\wanghu-v1.0\Vidya_Bus_DBC.dbc`](../dbc/vidya/wanghu-v1.0/Vidya_Bus_DBC.dbc).
The [source archive notes](../dbc/README.md) record provenance, encoding,
hash verification and the distinction between archived source and runtime
mappings. This archival step does not change the deployed decoder.

| Exact CAN ID | DBC message / lines | Implemented measurements |
|---|---|---|
| `18FF41F0` | `MCU_STS1`, 57-59 | Motor speed, torque, controller bus current |
| `18FF51F0` | `MCU_STS2`, 64-68 | Motor/controller temperature, controller voltage, drive/regenerative torque limits |
| `1884EFF3` | `B2V_ST2`, 470-473 | SOC, SOH, pack current, inside voltage |
| `1886EFF3` | `B2V_ST4`, 486-488 | Maximum/minimum/average cell temperature |
| `1887EFF3` | `B2V_ST5`, 495-497 | Maximum/minimum/average cell voltage |
| `18EF4AEF` | `VCU_TBox0`, 186-188 | Brake/accelerator position, vehicle speed |
| `18FEF217` | `IP_MileageInfo`, 244-245 | Odometer and trip distance, **not fuel** |
| `1889EFF3` | `B2V_ST7`, 506-509 | Charge connectors A/B DC+/DC- temperatures |
| `18C1EFF3` | `B2V_Ucell`, 357-360; comments 771-774 | Starting 1-based cell index and three voltages |
| `18C2EFF3` | `B2V_Temp`, 363-369; comments 775-781 | Starting 1-based sensor index and six temperatures |

There are **27 scalar measurements/limits and nine indexed field slots across
ten messages**. Cell/sensor indices, buses and CAN channels remain separate;
different payload slots for the same sensor share its stable metric identity.
No missing cell is filled from a neighbor. Invalid starting indices produce
null readings, not guessed cell numbers.

SOC/SOH scale by 0.4 percent per bit. Motor speed has an offset of -6000 rpm,
not the generic engine-speed interpretation. Pack current scales by 0.1 A with
offset -1000 A; comment 865 explicitly states charging negative, discharging
positive. Torque limits are limits, not measured torque. They are labelled
separately. Measurement categories are implemented in
[`can_signals.py`](../jtt808_server/can_signals.py).

Field-specific padding is honored: `FFFF` for indexed cell-voltage slots,
`FF` for indexed temperatures and absent charging-connector sensors. There is
**no blanket J1939 sentinel policy**. For example, summary temperatures explicitly
declare an upper bound of 215 degrees C, and summary cell voltages 65.535 V.
Those encodings remain numeric under the supplied dictionary, not certified
plausible physical readings. Out-of-declared-range values become null; they
do not retain an older good value.

The file has 38 real messages and 402 signals, not all implemented as dashboard
measurements. Command/status/diagnostic fields, unnamed reserved fields and
other auxiliary messages remain raw. Duplicate names in `VCU_PDU` (169-170)
and `B2V_ST3` (481-482) prevent a strict whole-file import; their distinct bit
positions are not proof of overlapping physical bits. Several other declared
ranges disagree with representable bit widths. No corrected names, ranges,
fault meanings or command semantics are invented.

## History and compatibility

The source UI names `Vidya_Bus_DBC.dbc` and `WangHu V1.0` directly beneath
the Vehicle signals controls. The notice identifies reviewed static mappings,
not runtime file loading, and distinguishes the separate legacy J1939
definitions. Publication of this wording alone is not an AWS deployment.

`/api/can?signals=1&history=1&series=1&decoder=vidya-v1&scope=all`
selects the new dictionary explicitly. Omitting `decoder` preserves the
existing generic `j1939` API contract. The page defaults to Vidya; its
**CAN dictionary** selector retains the legacy diagnostic view. Changing
dictionary clears previous cards/history/plots so interpretations cannot mix.
Proprietary signals have stable `signal_id` values and `spn: null`; no standard
SPN numbers are fabricated.

Vidya history pages contain at most 100 uploads, versus 500 for legacy mode.
With 84 records per upload and at most six readings per record, a Vidya page
has at most 50,400 points. The existing 50,000-point retained browser cap,
ten-page automatic scan and explicit partial-history notices still apply.
Use a narrower period/bus or scan older pages for coverage. A last-reading
timestamp may be old: chart time is **server receipt time**, not individual
CAN sampling time. Nominal cycle times in the DBC do not establish OBU upload
cadence. Missing frames cannot be recovered by adding mappings.

The ordinary terminal and source-scoped all-zero identity behavior is unchanged.
The decoder does not prove that each selected bus uses this dictionary. Confirm
bus model/firmware and compare simultaneous SOC, pack voltage/current and
motor speed against the bus instruments before relying on calibrated values.

## Reproduction and deployment

```powershell
python -m unittest tests.test_vidya_signals tests.test_vidya_deployment -v
python -m unittest discover -s tests -v
node tools\check_doc_links.js
```

The new synthetic tests cover scaling, byte/nibble extraction, exact IDs,
field-specific sentinels, indexed cells, rejected history, nulls, paging, shared
charts, dictionary switching and old-row preservation. Existing browser
regressions explicitly select the legacy dictionary; their assertions remain
unchanged. Local source comparison with already-installed cantools 42.0.3
strictly checks each selected message, matches all 36 definitions to the
supplied file and compares 3,600 seeded field decodes. This is dictionary
conformance, not physical-bus validation.

The separate [`vidya_deploy.py`](../deploy/aws/dashboard/vidya_deploy.py)
selects `vidya-dbc-v1`: exactly `can_signals.py`, `dashboard.py`, `can.html`
and `can.js` may change. No additions, schema/storage/ingest/configuration,
location UI or vendor changes are admitted. The predecessor must be the
source-identity profile, with its entire chart/numeric/initial-CAN chain
reconstructed from committed provenance. Pass that predecessor as
`--previous-can-spec`, its newest-to-oldest ancestors as repeated
`--ancestor-can-spec`, and the original initial-CAN spec as `--initial-can-spec`.

Use the [dashboard guard procedure](dashboard-deployment.md), fresh private
settings and a new inspected target/firewall window. The controller retains
the 720-second independent SSH guard, 480-second VM rollback, encrypted
verified backups, protected/runtime/old-row comparisons, all source-identity
checks and four lightweight observations. Every preflight-active known
terminal must resume its prior message classes. Zero-ID enrollment stays
revoked. All eight CAN integration browser suites plus inherited-map checks
must run against frozen and downloaded served assets. Finalization performs
the full source-identity audit and independently compares historical motor
speed, SOC and odometer scalars to retained body bytes on the VM, requiring
at least one core comparison and actual numeric readings. Raw vehicle bytes
are not exported. Restore the exact firewall and retire the guard on every
outcome. Local tests or publication alone do not establish deployment; see
the [current handoff](handoff.md#current-state).

### HTML-only maintenance over an existing Vidya release

`vidya_deploy.py` also admits exactly `can.html` when the immediate predecessor
is already a verified `vidya-dbc-v1` release. The original identity-to-Vidya
transition still requires all four original runtime files. A follow-up may
not change the decoder, API, JavaScript, CSS or any other runtime file.
The entire predecessor chain is reconstructed, and remote staging additionally
requires a Vidya manifest. Full identity/DBC audits, backup, rollback,
observations and all eight browser suites remain mandatory. A source-notice
follow-up also checks the named-file notice against the prepared/served HTML.

Use the active Vidya spec as `--previous-can-spec`, followed by its identity,
chart and numeric ancestors newest first. Set `--base` to the actual active
Vidya source, not a later documentation commit; the last pre-notice commit
can be `--feature-base` only if its runtime is unchanged from that base.
Fresh target, firewall, runtime and registry readbacks remain required.

If encrypted backup/staging cannot leave the required 540 seconds on the
720-second SSH guard, use `--stage-only` to stage without activation and
restore the firewall. After confirming that guard retired, capture and arm
a new guarded window and pass `--staged-work` with the exact emitted work
directory and the same committed source, settings and predecessor chain.
Do not combine these switches or use a historical work directory blindly.
The read-only staged check and activation both require staged state,
unchanged previous/candidate trees and protected files, matching manifest
and a backup younger than 900 seconds; resume also requires the unchanged
application PID and exact prepared spec. A stale candidate needs a new
reviewed staging attempt, not a relaxed deadline. Activation retains its
540-second remaining-guard requirement and 480-second rollback timer.

### Bounded fleet inventory

The first September 30 attempt rolled back during the retained-source audit.
Fresh recovery inspection confirmed the old release had the same CAN fleet
HTTP 503: its query reached the existing two-second SQLite progress deadline.
The location endpoint completed the comparable full inventory in about 4.35
seconds. This was not evidence of a bad DBC field.

CAN inventory now batches last contacts and latest-location lookups instead of
repeatedly scanning projected histories for each bus. It ranks narrow identifiers
and timestamps first, then fetches only the latest rows' parsed location details;
large JSON records are not carried through every ranking operation. The location
endpoint/UI is unchanged. Latest invalid fixes, rejected contacts, receive-time
tie-breaking, prior GPS time and source-separated identities preserve the
existing output contract.

[`test_can_inventory_scale.py`](../tests/test_can_inventory_scale.py) compares
the batched output to the previous helper and exercises 28 identities, 54,000
additional synthetic arrivals and 27,000 additional locations. Both full
inventory and the actual active-period/history CAN request must complete
within the **unchanged two-second deadline**. No timeout, assertion, source
inventory or full finalization audit was relaxed.
