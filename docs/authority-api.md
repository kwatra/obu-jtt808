# Authority pull API (`/authority/v1`)

This is a read-only HTTPS REST API. The transport Authority uses it to pull data
that this server has already received from the buses.

It replaces the tender's MQTT push design for this pilot. On 9 December 2026
the operator reported that the Authority team had said:

- they will not use MQTT;
- we host the data and they pull it; and
- we define the API.

That decision is **operator-reported only**. There is no written Authority
confirmation in this repository yet. Treat this document as our proposed
contract until the Authority accepts it in writing.

Implementation: [`jtt808_server/authority_api.py`](../jtt808_server/authority_api.py).
Tests: [`tests/test_authority_api.py`](../tests/test_authority_api.py).

## Summary

| Property | Value |
|---|---|
| Base path | `https://<server>/authority/v1/` |
| Methods | `GET` and `HEAD` only. Everything else returns `405`. |
| Format | JSON (`application/json; charset=utf-8`), `Cache-Control: no-store` |
| Authentication | Bearer API key, one per client |
| Network control | Per-client source-IP allowlist (CIDR), required |
| Access control | Per-client dataset list and terminal scope (all, or a list) |
| Rate limit | 60 requests per minute per client by default |
| Data window | Last 90 days by receive time, by default |
| Stored data | Never deleted by this API. The window limits what is served, not what is kept. |
| Paging | Forward-only cursor on `record_id` (`after`, `limit`) |

## Endpoints

| Path | Dataset name | Paged | Contents |
|---|---|---|---|
| `/authority/v1` | — | No | Index: the caller's client ID, permitted datasets and limits |
| `/authority/v1/vehicles` | `vehicles` | No | Known terminals, optional registration number, first and last receive time |
| `/authority/v1/device-status` | `device_status` | No | Last receive time, online flag and latest location per terminal |
| `/authority/v1/locations` | `locations` | Yes | GPS location reports (JT/T 808 message `0x0200`) |
| `/authority/v1/can` | `can` | Yes, max 200 | CAN upload frames (`0x0705`) and decoded readings where configured |
| `/authority/v1/apc` | `apc` | Yes | Automatic passenger counter reports (Chemito `0x0B19`) |
| `/authority/v1/route-events` | `route_events` | — | Reserved. Returns `501 dataset_not_available`. |

URL paths use hyphens. Dataset names in the client file use underscores.

### Query parameters

| Parameter | Applies to | Meaning |
|---|---|---|
| `terminal_id` | All datasets | Restrict to one or more terminals. Repeat it or use commas. Must be inside the client's scope, or the request returns `403`. |
| `after` | Paged datasets | Return records with `record_id` greater than this. Default `0`. |
| `limit` | Paged datasets | Page size. Default `min(500, maximum)`. Maximum `1000`, or `200` for `can`. |

Any other parameter returns `400 invalid_query`. This catches typing mistakes
instead of silently ignoring a filter.

## Response envelope

Paged datasets return:

```json
{
  "api_version": "1",
  "dataset": "locations",
  "generated_at": "2026-12-09T08:00:00.000Z",
  "retention_days": 90,
  "window_start": "2026-09-10T08:00:00.000Z",
  "data": [ { "record_id": 1234, "...": "..." } ],
  "next_after": 1234,
  "has_more": true
}
```

All times are UTC ISO 8601 with milliseconds and a `Z` suffix.

### How to pull everything, and keep up

1. Start with `after=0`.
2. Store `next_after` from every response.
3. While `has_more` is `true`, request again immediately with `after=<next_after>`.
4. When `has_more` is `false`, wait (for example 60 seconds) and request again
   with the same `after`. New records appear with larger `record_id`s.

`next_after` equals the input `after` when a page is empty. The cursor never
moves backwards and never skips a committed record.

**Assumption behind that guarantee:** the server writes through a single SQLite
connection, so record IDs are committed in increasing order. If the storage
design ever changes to parallel writers, this guarantee must be re-checked.

Records older than the window drop out of the API even if the client has not
read them. A client that stops pulling for more than 90 days loses API access to
the gap. The data itself remains stored on the server.

## Record fields

Every record carries these identity fields:

| Field | Meaning |
|---|---|
| `terminal_id` | Bus identity used by this server. For an OBU that reports the all-zero terminal ID, this is `000000000000@<source IP>`; see [source-scoped identities](server.md#provisional-source-scoped-all-zero-identities). |
| `wire_terminal_id` | Terminal ID exactly as sent in the JT/T 808 header |
| `identity_basis` | `terminal`, or `source_ip_and_terminal` for the all-zero case |
| `registration_number` | From the operator's vehicle file, or `null` if not mapped |

### `locations`

| Field | Meaning |
|---|---|
| `record_id` | Server record ID; the paging cursor |
| `gps_time` | Time in the report body, converted to UTC |
| `gps_time_basis` | How `gps_time` was converted. `device clock assumed UTC (unverified)` unless a per-terminal offset is configured. |
| `received_at` | When this server first received the report |
| `latitude`, `longitude` | Degrees, signed |
| `altitude_m`, `speed_kph`, `direction_degrees` | As reported |
| `positioned` | GPS fix flag from the status word |
| `acc_on` | Ignition (ACC) flag from the status word |
| `alarm_flags`, `status_flags` | Raw 32-bit JT/T 808 alarm and status words |

Duplicate location reports are already removed by the server's location
identity (terminal, body timestamp and full-body digest). Each location event is
therefore served once.

### `can`

Each record is one stored `0x0705` frame.

| Field | Meaning |
|---|---|
| `record_id`, `received_at`, `message_serial`, `protocol_edition` | Frame metadata |
| `content_sha256` | SHA-256 of the message body |
| `repeat_of_record_id` | If an identical body arrived from the same terminal in the previous 24 hours, the earliest such record. Otherwise `null`. |
| `device_clock_raw_hex`, `device_clock_status` | The device's receive time field, raw, with its parse status |
| `items` | CAN frames: `index`, `can_id_hex`, `channel`, `frame_format`, `collection_method`, `data_hex`, `warnings` |
| `decoder`, `readings`, `readings_basis` | Decoded values, only when the vehicle file names a decoder (`j1939` or `vidya-v1`). Otherwise `null` with a note. |
| `decode_error` | `null`, or the parser's error kind if the stored frame could not be decoded |

Repeats are **flagged, not removed**. The repository rule is never to
deduplicate on message serial or arrival time, and a CAN body can legitimately
repeat. The Authority decides whether to discard flagged repeats.

The decoded readings come from a reviewed static dictionary. They have **not**
been validated against vehicle instruments. See [CAN data](can-data.md).

### `apc`

Each record is one stored `0x0B19` frame. It has the same frame metadata,
`content_sha256`, `repeat_of_record_id` and `decode_error` fields as `can`, plus:

| Field | Meaning |
|---|---|
| `door` | Door position code, as received |
| `passengers_on`, `passengers_off`, `current_passengers` | Counts, as received |
| `count_semantics` | Always `as_received_unverified` |
| `count_semantics_note` | Warns not to sum counts until their meaning is agreed |
| `upload_type`, `reissued` | Report type and re-send flag, as received |
| `start_time_device`, `end_time_device` | Device-clock text, unconverted |
| `device_timezone` | Always `null`: not documented by the vendor |
| `line_number`, `station_number`, `station_type` | As received |
| `latitude_magnitude_degrees`, `longitude_magnitude_degrees` | Unsigned magnitudes |
| `coordinate_hemisphere` | Always `null`: not documented by the vendor |
| `speed_kph` | As received |

Whether the counts are cumulative, per interval or reset per trip is **not
known**. See [APC data](apc-data.md).

### `device-status`

| Field | Meaning |
|---|---|
| `last_received_at`, `seconds_since_last_received` | Last accepted frame of any type from that terminal |
| `online` | `true` if `seconds_since_last_received` is at most `online_after_seconds` (default 300) |
| `latest_location` | Most recent location record, in the `locations` format, or `null` |

`online` means "this server heard from the OBU recently". It does not mean the
bus is running or in service.

`vehicles` and `device-status` return at most 1000 terminals and set
`"truncated": true` if there are more.

## Errors

Errors use one shape: `{"error": "<code>", "detail": "<text>"}`.

| Status | `error` | When |
|---|---|---|
| 400 | `invalid_query` | Unknown parameter, bad number or limit, bad terminal ID |
| 401 | `unauthorized` | Missing or wrong bearer token. Includes `WWW-Authenticate`. |
| 403 | `source_not_permitted` | Source IP not in this client's allowlist |
| 403 | `dataset_not_permitted` | Dataset not granted to this client |
| 403 | `terminal_not_permitted` | Requested terminal outside this client's scope |
| 404 | `not_found` | Unknown path or dataset |
| 405 | `method_not_allowed` | Not `GET` or `HEAD`. Includes `Allow`. |
| 429 | `rate_limited` | Client over its request rate. Includes `Retry-After` (seconds). |
| 429 | `too_many_failed_authentications` | More than 20 failed tokens from one source IP in a minute |
| 501 | `dataset_not_available` | `route-events` |
| 503 | `data_unavailable` | Database busy or the 5-second query limit hit. Includes `Retry-After: 5`. |

## Security design

### Order of checks

1. Method and path. Unknown paths get `404` before authentication.
2. Failed-authentication limit for the source IP.
3. Bearer token.
4. Source-IP allowlist for that client.
5. Client rate limit.
6. Dataset and terminal permissions.

A correct token from the wrong network still fails (step 4). A leaked token is
not enough on its own.

### Tokens

- Tokens look like `jtt808a_<43 random URL-safe characters>` (256 bits).
- The server stores only the SHA-256 hash. It compares hashes in constant time
  across every client.
- Issue a token with:

  ```powershell
  python -m jtt808_server.authority_api new-token
  ```

  It prints the token once and the hash to put in the client file. Send the
  token to the Authority over an agreed secure channel. Do not store it.
- To rotate: add a second client entry with the new hash, let the Authority
  switch, then disable the old entry. To revoke: set `"enabled": false` or
  remove the entry, then reload.

### Source IP and the reverse proxy

The API listens on loopback only (`127.0.0.1:9112` by default). The existing
Caddy HTTPS front end on port 443 forwards `/authority/v1/*` to it.

Caddy appends the real client address to `X-Forwarded-For`. When
`JTT808_AUTHORITY_API_TRUST_PROXY=true` (the default) **and** the TCP peer is a
loopback address, the API uses the **last** entry of that header. Entries
written by the client itself come earlier and are ignored. A non-loopback peer
can never set its source address through the header.

Keep `TRUST_PROXY` on behind Caddy. If it were off, every request would appear
to come from `127.0.0.1`. Allowlists would then be meaningless, and one bad
client could trigger the failed-authentication lockout for everyone.

### Proposed Caddy route (not deployed)

This repository has **not** changed the live Caddy configuration. When the
deployment is authorised, the route would be added inside the existing site
block, **before** the dashboard's Basic Auth handler:

```caddyfile
handle /authority/v1* {
	reverse_proxy 127.0.0.1:9112
}
```

The API does its own authentication, so Caddy must not apply dashboard Basic
Auth to this path. Caddy should keep its default `X-Forwarded-For` handling and
must not trust forwarded headers from the public internet.

### Audit log and metrics

Every request writes one `authority_api_request` log line with the client ID,
route, status, record count and source IP. Tokens are never logged.

The `authority_api_requests_total{client,status}` counter is added to the
existing loopback-only metrics endpoint.

## Retention

The agreed retention is 90 days (`JTT808_AUTHORITY_API_RETENTION_DAYS`).

- It is applied as a **serving window**: records received more than 90 days
  ago are not returned.
- This API never deletes stored data. Raw frames, including rejected and
  duplicate arrivals, remain stored as evidence.
- Any purge policy for the database is a separate decision and is not part of
  this change.

## Configuration

Disabled unless `JTT808_AUTHORITY_API_ENABLED=true`.

| Variable | Default | Meaning |
|---|---|---|
| `JTT808_AUTHORITY_API_ENABLED` | `false` | Start the listener |
| `JTT808_AUTHORITY_API_HOST` | `127.0.0.1` | Must be a loopback IP; startup fails otherwise |
| `JTT808_AUTHORITY_API_PORT` | `9112` | Loopback port Caddy forwards to |
| `JTT808_AUTHORITY_API_CLIENTS` | `config/authority-clients.json` | Client file (hashes, scopes, allowlists) |
| `JTT808_AUTHORITY_API_VEHICLES` | unset | Optional terminal-to-vehicle file |
| `JTT808_AUTHORITY_API_RETENTION_DAYS` | `90` | Serving window, 1 to 3650 |
| `JTT808_AUTHORITY_API_RATE_PER_MINUTE` | `60` | Per-client requests per minute, 1 to 6000. Short bursts up to this number are allowed. |
| `JTT808_AUTHORITY_API_MAX_PAGE` | `1000` | Largest `limit`, 1 to 1000 (CAN is capped at 200) |
| `JTT808_AUTHORITY_API_ONLINE_AFTER` | `300` | Seconds for the `online` flag |
| `JTT808_AUTHORITY_API_TRUST_PROXY` | `true` | Use the last `X-Forwarded-For` entry from a loopback peer |

`JTT808_DASHBOARD_GPS_UTC_OFFSETS` also applies to `gps_time` in this API.

The client file and vehicle file are re-read on the server's reload signal. A
file that fails validation makes startup or reload fail; it is never half
applied.

### Client file

Template: [`config/authority-clients.example.json`](../config/authority-clients.example.json).
The real `config/authority-clients.json` is ignored by Git.

| Key | Required | Meaning |
|---|---|---|
| `token_sha256` | Yes | Lowercase hex SHA-256 from `new-token` |
| `datasets` | Yes | Non-empty list from `vehicles`, `device_status`, `locations`, `can`, `apc`, `route_events` |
| `terminals` | Yes | `"*"` for the whole fleet, or a non-empty list of terminal IDs |
| `source_cidrs` | Yes | Non-empty list of allowed source networks |
| `enabled` | No | Default `true` |
| `description` | No | Free text |

Unknown keys, a shared token hash or an empty allowlist are rejected.

### Vehicle file

Template: [`config/vehicles.example.json`](../config/vehicles.example.json).
The real `config/vehicles.json` is ignored by Git. Each entry maps a terminal ID
to an optional `registration_number` and an optional `can_decoder`.

## Known limits and open questions

These need an answer from the Authority, ideally in writing:

1. **Written acceptance** of this pull model and contract, replacing the tender's
   MQTT design.
2. **APC count meaning**: cumulative, per interval or per trip? Also the device
   timezone and coordinate hemisphere for APC reports.
3. **Route start/end events**: the tender asks for them, but no OBU message in
   this system carries them yet. `route-events` stays `501` until a source is
   agreed.
4. **Polling interval and freshness** expected by the Authority.
5. **Source IP addresses** the Authority will call from.
6. **Whether 90 days** is a serving window only (as built) or also a deletion
   requirement.

Engineering limits:

- The `repeat_of_record_id` check looks back 24 hours only.
- Queries stop after 5 seconds and return `503`; the client should retry the
  same cursor.
- Rate-limit state is in memory and resets when the server restarts.
