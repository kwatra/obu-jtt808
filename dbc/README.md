# CAN dictionary source archive

DBC files describe CAN identifiers, payload bit layouts, scaling and related
signal metadata. They are versioned interface evidence, not mutable deployment
settings. Preserve each supplied revision unchanged in its own directory.

## Vidya Bus / WangHu V1.0

| Property | Recorded evidence |
|---|---|
| Original file | [Vidya_Bus_DBC.dbc](vidya/wanghu-v1.0/Vidya_Bus_DBC.dbc) |
| File header | `WangHu V1.0` |
| Provenance | Operator-supplied attachment; repository archival authorized 30 September 2026 |
| Size | 104,676 bytes |
| SHA-256 | `fe1395f5d9626d6f2d1ffe9e88880508f2475a2a8c71e16eeed49068facb7dcb` |
| Text encoding used for inspection | GB18030 |
| Supplier identity / release date | Not independently verified; the filename/header alone does not establish either |
| Applicable bus models / firmware | Not yet verified |
| Redistribution terms | Not independently verified; private archival does not establish redistribution rights |

The archive is a byte-for-byte copy, including original line endings, names
and comments. The repository's `.gitattributes` disables Git text conversion
for `dbc/**/*.dbc`. Do not re-encode or silently repair this source. A vendor
revision should get a separate directory, source hash and applicability record.

Verify the original bytes from the repository root:

```powershell
Get-FileHash -Algorithm SHA256 -LiteralPath 'dbc\vidya\wanghu-v1.0\Vidya_Bus_DBC.dbc'
```

For repeatable textual inspection, decode bytes explicitly with
`Path(...).read_bytes().decode("gb18030")`; use `splitlines()` for the 1-based
line references in the [mapping contract](../docs/vidya-can-dictionary.md).
Do not save a decoded/re-encoded version over the original.

## Relationship to production decoding

The deployed decoder uses reviewed definitions in
[`can_signals.py`](../jtt808_server/can_signals.py), pinned to the SHA-256 above.
It does **not** load this DBC at runtime. Adding or replacing an archived file
does not change production decoding or deploy anything.

The supplied file has known duplicate signal names and range inconsistencies;
the [mapping contract](../docs/vidya-can-dictionary.md#evidence-and-supported-measurements)
records their source lines and the selected dashboard coverage. Treat the DBC
as the original mapping evidence, not proof of physical calibration or a
strictly valid whole-file import. Missing uploads, padding semantics and bus
identity cannot be inferred from scaling definitions alone.

For future automation, prefer **build-time generation and validation of
reviewed static mappings** over loading an arbitrary DBC per request or
hot-reloading it in production. Such a generator is not implemented here.
Keep application-specific labels, field validity rules, selected message
coverage and bus-to-dictionary assignments explicit and reviewed. Pin the
source hash and retain independent decoding tests; do not automatically
accept every field merely because a parser can read it.
