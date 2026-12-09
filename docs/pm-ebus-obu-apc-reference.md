# PM-eBus Sewa Amendment 5: OBU, APC and cloud reference

## 1. System and responsibilities

### 1.1 Data access and integration

| Area | Requirement |
|---|---|
| Bus communication | The operator must maintain regular communication with buses during the operation period, as required by the agreement and clause 19.7.[^communication] |
| Monitoring and raw data | Each bus must have real-time monitoring and ITS devices that meet Schedule P. The operator must give the Authority access to raw location/status feeds and connect them to central ITMS using the specified standards and protocols. Breach of clause 19.7 is an Operator Default.[^access] |
| Direct connection | Onboard ITS must send data directly to central ITMS. ITMS may also obtain data from the OEM server through APIs when needed. This is additional to the direct connection, not a stated replacement for it.[^direct] |
| Central integration | The bidder must provide real-time onboard data/raw-feed access and help the Authority integrate it for service and KPI monitoring.[^central] |
| Onboard integration | ITS equipment must connect to each other, the SCU and the vehicle CAN bus. The operator pays for integration. APC must connect to ITS/SCU by prototype approval, bus delivery, or another date agreed with the Authority.[^integration] |
| Route information | The Authority supplies route and passenger information system (PIS) data. The operator must update ITS within seven working days of receiving changes. PIS must reflect route changes and deviations, rather than show only static information.[^routes] |
| Compatibility and maintenance | Equipment must work with the Authority's existing ITS. The bidder maintains its ITS equipment throughout the contract. Contractor and Authority must share interface protocols and APIs.[^compatibility] |
| Device interoperability | MoHUA or its nominated agencies will communicate the requirements. The tender refers to a tentative guideline as Annexure 1 of the RfP.[^interoperability] |

The CAN/sensor links inside the bus are separate from the OBU's Internet
connection. The tender does not define the APC sensor-to-SCU application
protocol.[^integration][^computer]

**Broker ownership is not assigned.** The MQTT annex explains what a broker
does, but does not say whether the OEM or Authority must supply, host or
operate it. An Authority-designated endpoint is a reasonable **engineering
interpretation** of the direct-ITMS requirement, not an explicit hosting
obligation. Operator integration duties do not prove that the OEM supplies
the broker. Another clause mentions ITMS installed by the operator for
measuring route changes, but does not assign the broker either.[^broker]

### 1.2 Standards, power and maintenance

Schedule P cites UBS II and AIS 140. Volume 3 cites AIS 153 and AIS 140.
Schedule D requires the Volume 3 ITS specifications and applicable bus
standards. These references do not establish that any equipment is
certified or compliant.[^standards]

The bus specification supplies ITS power from the traction-battery system.
It also describes ancillary 24 V/minimum 100 Ah batteries and multiplexed
wiring/controls meeting IP67 and the cited UBS-II/AIS 153 requirements.
This does **not** mean an OBU connects directly to traction voltage.
The APC supply requirements are listed separately in section 3.[^power]

Maintenance includes repair/replacement of electronic and ITS items.
Basic operator control-centre equipment includes IT, ITS, communications
and display hardware/software. Neither provision assigns cloud-broker
operation.[^maintenance]

## 2. Onboard equipment and vehicle data

### 2.1 Equipment

The two equipment lists overlap, but are not identical:[^equipment]

| Equipment | Schedule P: 12 m / 9 m / 7 m buses | Volume 3 details or differences |
|---|---|---|
| Passenger display boards | 4 / 4 / 3 | IS 16490; internal, front, side and rear; three boards for 7 m buses |
| Speakers | 2 | Lists **4**, not 2 |
| Amplifier | 1 | 1 |
| SCU/OBU | 1 | Instead lists one item labelled "Fully ITS compliant", citing IS 16490 amendment 2 or latest |
| Driver display unit (DDU) | 1 | IS 16833 Annexure C amendment 2 or latest |
| CCTV/MDVR or MNVR | 4 / 4 / 3 cameras; at least 15 days backup | IP cameras; 4G/5G eSIM MNVR; 4/8-channel recorder with minimum 2 TB |
| Panic buttons | Each seat row | AIS 140 |
| Camera APC | 2 / 2 / 1 | At each door; detailed requirements in Annexure 1 |

MDVR/MNVR are the tender's mobile video-recorder terms. CCTV recording
retention is separate from APC count retention.

ITS location accuracy is stated as up to **5 m**. The Authority may require
replacement of an inaccurate or non-performing ITS system at no additional
charge.[^accuracy]

CCTV requirements include at least 2-megapixel cameras, SSD storage,
4G/5G and Wi-Fi transfer, real-time DDU feed and central-ITMS API integration.
Volume 3 specifies four CCTV cameras plus a reverse camera for larger buses,
and three plus a reverse camera for 7 m buses. It requires day/night operation
and -10 to +60 degrees C operation, with road, driver, passenger and door views.
Schedule P cites UBS II/AIS 153/16833:2018; Volume 3 cites IS 16833:2018.
The tender does not resolve which reference takes precedence.[^cctv]

### 2.2 CAN and vehicle-health data

Vehicle health monitoring and diagnostics (VHMD) data is required in addition
to location. The system must be capable of sending the listed CAN data every
**30 seconds**. Schedule P allows central ITMS to change this interval.[^can]

| Group | Required parameters |
|---|---|
| Observation | Timestamp; odometer; vehicle status |
| Motion | Speed; acceleration |
| Battery | State of charge (SoC); state of health (SoH); pack/cell voltage; pack/cell current; power; battery/cell temperature |
| Charging | Charger current; charger voltage |
| Temperatures | Ambient; motor; coolant |
| Faults | BMS error; Volume 3 also says "charging fault" |

BMS means battery management system. Schedule P says battery **cell**
temperature; Volume 3 says battery temperature. The operator must also send
additional parameters required by central ITMS.[^can]

This is not a CAN-ID map or DBC signal definition. Sections 4 and 6 include
additional fields from the availability table and cloud-message examples;
this shorter list does not replace them.

## 3. APC sensors, computer and reports

### 3.1 Counting and installation

| Area | Requirement |
|---|---|
| Camera and mounting | Ceiling-mounted stereovision cameras create a 3D count zone. Gate-mounted devices must resist vandalism and be configurable for the vehicle type.[^sensor] |
| Counting | Count both directions using adjustable lines/polygons. Adapt to the installation and compensate for swinging/sliding doors. Avoid double counting, partial passages and motion reversals.[^counting] |
| Accuracy and control | Minimum **95%** counting accuracy. Start/stop through door contact without interfering with other functions.[^counting] |
| Steps and lighting | Support step counting without loss of accuracy. Lighting/shadows must not affect accuracy; the tender says "with the light of up to 30 LUX".[^lighting] |
| Field of view | Aperture angle greater than 100 degrees; monitored area up to 4 m x 4 m.[^view] |
| Connections | Serial daisy-chain or parallel wired-star sensor layout. Industrial-grade Ethernet connector, such as M12.[^sensor-links] |
| Power | **24 V DC** supply; device consumption **less than 5 W**.[^sensor-power] |
| Processing and video | Count processing happens on the sensor. Control video over Ethernet allows inspection of the entrance area.[^sensor-video] |

"Up to 30 LUX" is the tender's wording, not a corrected minimum-light rating.
The cited clauses do not define the test method or conditions for proving
95% accuracy.[^lighting][^counting]

### 3.2 Storage, video and reports

| Area | Requirement |
|---|---|
| Count storage | Keep count data for at least **30 days**, onboard or on external/cloud storage. Do not lose count data when sensor power is interrupted.[^count-storage] |
| Video evidence | Store and support offline checks of control video and count results. Make real-time video or recordings available to the Authority. The bidder must integrate streaming through OBITS to its backend.[^video-evidence] |
| Clock | Timestamp counts using a synchronized onboard real-time clock.[^count-reports] |
| Single-vehicle reports | Daily, weekly, monthly or yearly resolution; selectable date range; daily by default. Display a table, chart or both; export tabular data as CSV.[^single-report] |
| Wider reports | Daily, weekly and monthly passenger counts at vehicle, route and fleet levels, with CSV download.[^count-reports] |

The reporting clause also says **"maximum 90day resolution allowed"**.
Its meaning is unclear, especially alongside yearly reporting. It is not
treated here as a retention limit or a confirmed report-window limit.
The 90-day raw-data backup duty in section 4 is separate.[^single-report]

The passenger packet does not define whether counts are cumulative or per
interval, when counters reset, the starting occupancy, trip identity, or
how to handle repeated counts. Reporting requirements do not supply those
missing rules.[^apc-packet]

### 3.3 Onboard computer/OBITS

The computer must connect to the APC sensor network, access every sensor,
provide counting-system health monitoring software, and provide Internet
access for real-time replication of the local counting database.[^computer]

**Engineering interpretation:** the onboard computer can collect sensor data
and send it centrally. The tender does not require each camera to make its
own broker connection.[^computer]

| Item | Requirement as written |
|---|---|
| Processor | Minimum ARM 9 or ARM 11 or Intel Atom 1.6 GHz |
| RAM / SSD | Minimum 1 GB / 32 GB |
| Display | One VGA port |
| Network | **"10/100 Gbps"**; likely a unit error, but the intended speed is unverified |
| USB / serial | Four USB ports / one RS232 port |
| Cellular | GSM and GPRS module with antenna; internal mobile-SIM slot |
| Wi-Fi | Not required / optional |
| Power | 24 V DC; the consumption value is unfinished |
| Temperature | 0 to +60 degrees C |
| Mounting | Bus mounting kit with screw/bolt holes |

These are the computer requirements, not the sensor requirements. Do not
apply the sensor's less-than-5-W limit to the whole computer. The GSM/GPRS
wording also differs from the CCTV/MNVR's 4G/5G wording.[^computer-hardware]

The computer certification list is reproduced without updating the named
standards:[^certifications]

| Category | Listed references |
|---|---|
| EMC | FCC Part 15; EN55022; EN55024; EN 50121-3-2; EN 61000-6-2 |
| Radio | FCC Part 22, 24; RSS132,133; EN301 489-1; EN489-3 (-GP Only); EN 301 489-7; EN301 511; AS/ACIF S042.1, S042.3 |
| Shock/vibration | IEC 61373 category 1, class B |
| Safety | UL60950-1; cUL60950-1; IEC60950-1 |

The sensor clause says certifications follow, but gives no readable list
before the computer section starts. The computer's certifications must not
be assumed to fill that gap.[^sensor-certification]

## 4. Retention and data availability

| Area | Requirement |
|---|---|
| Raw-data backup | Keep at least **90 days** of raw operational data and proper records from monitoring, ITMS and other installed systems for Authority verification.[^backup] |
| Monthly report | Submit within seven days after month-end, showing daily per-bus KPI compliance. Supply further relevant information requested by the Authority.[^monthly] |
| Availability | Fleet data availability below **98% in any month** attracts a deduction of **1% of Monthly Fees**, in the uncapped category stated there.[^availability] |
| Switched-off ITS | No payment for a trip if ITS equipment is switched off or not operated.[^its-off] |
| Report list | Schedule X includes ITMS availability, operation/maintenance reports and battery SoH.[^report-list] |

The availability table covers:[^availability]

| Group | Data |
|---|---|
| Vehicle | Odometer; vehicle status; speed; acceleration; braking |
| Battery | SoC; voltage; current; temperature; depth of discharge; SoH; regenerative energy |
| Charging | Status; start/end time; power; current; voltage |
| Temperature | Ambient; cell/pack; cabin |
| Motor | Current/voltage while motoring and braking; motor speed |
| Faults and health | BMS/charging faults; PIS/BMS/ITS/VTS health; diagnostic trouble codes |
| Other | Door states; charge/discharge cycles; residual range |

The operator must share the SoC estimation method and SoH estimation
algorithm at lot delivery. VTS means vehicle tracking system.[^availability]

Units include km, percent, volts, amperes, degrees Celsius, km/h, m/s2, kW
and rpm where supplied. The table wrongly gives degrees Celsius for
"Motor Current and Voltage". Several cells, including the frequency column,
are blank; they do not establish scaling, units or timing.[^availability]

These are wider operational/VHMD duties, **not an APC-specific broker SLA**.
The availability clause does not define its calculation denominator, outage
treatment or an MQTT delivery metric.[^availability]

## 5. Central-server communication

### 5.1 Connection path

Annexure 2 proposes **MQTT** with **JSON** messages. A broker receives client
messages and forwards them to subscribers. The annex describes MQTT as
suited to low-bandwidth, low-power and unstable connections.[^mqtt]

**Engineering interpretation of the combined requirements:**[^path]

```text
APC sensors ----------> onboard computer / OBITS / SCU
Vehicle CAN / ITS ---->             |
                                   | Internet; proposed MQTT/JSON
                                   v
                         central ITMS broker
                                   |
                                   v
                         Authority backend

OEM backend --------------------> central ITMS
                      additional API access
```

This is not a network drawing from the tender. It does not assign broker
ownership, select cellular technology, define database replication, or
authorize replacing a separate regulatory destination.

### 5.2 MQTT packets and connection setup

A packet has a fixed header, a packet-specific variable header and a
packet-specific payload. The fixed header contains one control byte and
a one-to-four-byte Remaining Length. Bits 7-4 hold the control type;
bits 3-0 hold flags. Remaining Length counts the variable header and payload,
not the control byte or its own encoding.[^framing]

For PUBLISH, DUP is bit 3, QoS is bits 2-1 and RETAIN is bit 0.
The flag diagram uses `0010` for PUBREL, SUBSCRIBE and UNSUBSCRIBE, and
`0000` for other listed non-PUBLISH packets. Reserved flags must match the
specified values. This overview is not a complete encoding specification.[^flags]

The control-type table lists:[^control-types]

| Packet | Type value | Purpose |
|---|---:|---|
| Reserved | 0 | Forbidden |
| CONNECT / CONNACK | 1 / 2 | Connection request / acknowledgement |
| PUBLISH / PUBACK | 3 / 4 | Publish / QoS 1 acknowledgement |
| PUBREC / PUBREL / PUBCOMP | 5 / 6 / 7 | QoS 2 receive/release/complete exchange |
| SUBSCRIBE / SUBACK | 8 / 9 | Subscription request / acknowledgement |
| UNSUBSCRIBE / UNSUBACK | 10 / 11 | Unsubscribe request / acknowledgement |
| PINGREQ / PINGRESP | 12 / 13 | Keepalive request / response |
| DISCONNECT | 14 | Disconnection notification |
| AUTH | 15 | Authentication exchange |

The diagram includes AUTH and bidirectional DISCONNECT, while other examples
use MQTT 3.1.1. This is mixed-version material, not proof that a deployed
device supports every listed operation.[^control-types]

CONNECT is described as follows:[^connect]

| Item | Details |
|---|---|
| Protocol name | `MQTT`; level **4 = MQTT 3.1.1**, level **5 = MQTT 5.0** |
| Flags | Username/password presence; Will Retain; Will QoS; Will Flag; Clean Session; reserved bit zero |
| Session and will | Session retention; broker Last Will after an unexpected disconnect; MQTT 5 "clean start" terminology |
| Keepalive | Maximum client interval between packets; **60 seconds** is an example, not a stated mandatory setting |
| Example application fields | IMEI; vehicle number; firmware; application `Protocol Version`; GPS fix; date/time; position; speed |
| Version distinction | Application string `Protocol Version: V1.0.0` is separate from the MQTT protocol-level byte |

Username/password support is described, but credential provisioning and a
complete authentication policy are not.[^connect]

CONNACK has no payload in the illustrated format. The listed return codes
are 0 accepted; 1 unacceptable protocol version; 2 rejected identifier;
3 server unavailable; 4 bad username/password; 5 not authorized; 6-255
reserved. These are the annex's codes; they do not resolve its MQTT-version
conflict.[^connack]

### 5.3 Topics, timing and acknowledgements

| Message | Topic | Timing and acknowledgement |
|---|---|---|
| Location | `its/vehicle/location` | Configurable interval, minimum stated as 5 seconds; QoS 1 and acknowledgement.[^location] |
| CAN | `its/vehicle/can` | QoS 1 and acknowledgement; the 30-second requirement comes from Schedule P/Volume 3.[^can-packet][^can] |
| Passenger count | `its/vehicle/psgcount` | QoS 1 and acknowledgement; no explicit APC reporting interval.[^apc-packet] |
| Route start | `its/vehicle/routestart` | QoS 1 and acknowledgement; detailed trigger/retry rules are not given.[^route-start] |
| Route end | `its/vehicle/routeend` | QoS 1 and acknowledgement; detailed trigger/retry rules are not given.[^route-end] |
| Health | `its/vehicle/health` | QoS 1 and acknowledgement; no explicit reporting interval.[^health] |

PUBLISH first-byte examples are `0x30` for QoS 0, `0x32` for QoS 1 and
`0x34` for QoS 2. All six application-message tables use decimal 50
(`0x32`).[^publish]

PUBACK is shown as `0x40`, with the PUBLISH message identifier and no payload.
PINGREQ/PINGRESP use `0xC0`/`0xD0`; DISCONNECT uses `0xE0`. Their illustrated
forms have no variable header or payload.[^ack]

**Engineering qualification:** a broker acknowledgement does not prove that
the Authority's application stored or processed a passenger record. The annex
does not define an end-to-end application receipt.

### 5.4 Later Authority decision: HTTPS pull instead of MQTT

This section is **not from the tender**. It records a later decision reported
by the operator after a meeting with the Authority on 9 December 2026:[^pull-decision]

- The Authority does **not** plan to use MQTT.
- We host the data on our server, and the Authority **pulls** it.
- We define the API.

There is no written Authority confirmation yet. Until there is, sections
5.1-5.3 remain the tender's stated design, and this section is the proposed
replacement.

**Resulting data path:**

```text
APC sensors ----------> OBU (JT/T 808 over TCP) ----> our JT/T 808 server
Vehicle CAN / ITS ---->                                     |
                                                            | stored in SQLite
                                                            v
                     Authority ---- HTTPS GET -----> /authority/v1 API
```

The OBU-to-server link is unchanged. Only the server-to-Authority link changes:
the Authority requests data instead of a broker receiving it.

**Tender messages and the API endpoints that replace them:**[^pull-api]

| Tender MQTT message (section 5.3) | API endpoint | Status |
|---|---|---|
| Location | `/authority/v1/locations` | Implemented |
| CAN | `/authority/v1/can` | Implemented. Raw CAN frames always; decoded values only where a decoder is configured for the vehicle. |
| Passenger count | `/authority/v1/apc` | Implemented. Counts are published as received and marked unverified. |
| Route start / Route end | `/authority/v1/route-events` | Reserved; returns "not available". No OBU message carries these events yet. |
| Health | `/authority/v1/device-status` | Partial. Reports when the server last heard from each OBU, not the annex's equipment-health fields. |
| (none) | `/authority/v1/vehicles` | Added: list of buses with optional registration numbers. |

**Controls agreed by the operator for the API:**[^pull-api]

| Control | Value |
|---|---|
| Transport | HTTPS on the existing port 443, through the existing reverse proxy |
| Authentication | One secret API key per client |
| Network restriction | Each client may call only from its listed IP addresses |
| Access control | Each client sees only its permitted datasets and buses |
| Rate limit | 60 requests per minute per client |
| Retention | The API serves the last 90 days. Older data stays stored, so the 90-day backup duty in section 4 is still met. |

**Effect on the open points in section 7:**

| Open point | Effect of the pull decision |
|---|---|
| Broker ownership, address, TLS and credentials | No longer needed. Replaced by our HTTPS endpoint, API keys and IP allowlist. |
| MQTT version, packet framing, lengths, topics, QoS and PUBACK | No longer needed. |
| Retry, reconnect and offline queueing toward the Authority | Replaced by cursor paging: the Authority resumes from the last record it read. |
| Acknowledgement after durable storage | Resolved on our side: a record is only served after it is stored. Whether the Authority stored it is still not reported back. |
| Exact field list, units and schema | Now defined by us in the API specification. The Authority still needs to accept it. |
| APC count meaning, reporting interval, timezone and longitude direction | **Still open.** The API labels these as unverified. |
| Route start and end events | **Still open.** No data source. |
| Equipment-health fields | **Still open.** Only connection status is provided. |

**Not yet done:** the API is built and tested in this repository but is
switched off and **not deployed**. The proxy route, the Authority's API key and
its IP addresses still need to be set up. The full specification is
[Authority pull API](authority-api.md).

## 6. Message fields

These are the tender's fields, not a validated production schema. Labels
below use consistent spacing/capitalization where the tables and examples
differ. Section 7 keeps the important conflicts explicit.

### 6.1 Shared identity, time and position

All six PUBLISH message types include:[^shared]

| Field | Meaning or format |
|---|---|
| `Vendor ID` | Vendor identifier |
| `15 Digit IMEI number` | Device identity, not a JT/T 808 terminal identifier |
| `Vehicle number` | Vehicle where the device is installed |
| `GPS Fix` | 1 = fix; 0 = invalid |
| `Date value` | `DDMMYY` |
| `Time in UTC format` | `HHmmss`/`hhmmss`; explicitly UTC |
| `Latitude value`, `Latitude Direction` | Decimal degrees; six/minimum-six decimal places depending on packet; N/S |
| `Longitude value`, `Longitude Direction` | Decimal degrees; six/minimum-six decimal places depending on packet; E/W |

CONNECT uses similar fields but has different date/time labels and conflicting
examples; it is not treated as this same schema.[^connect]

The JSON examples use a one-element array containing `Fixed Header`,
`Variable Header` and `Payload`. Publish variable headers show topic name,
topic-name length and message identifier. It is unclear whether this is
intended application JSON or a teaching representation of binary MQTT.[^shared]

### 6.2 Location

Additional fields are:[^location]

| Field | Meaning or values |
|---|---|
| Firmware version | Device firmware string |
| Packet Type | `NR` normal; `EA` emergency; `TA` tamper; `HP` health; `IN` ignition on; `IF` ignition off |
| Other Packet Type values | `BD` main battery disconnect; `BR` battery reconnect; `BL` internal battery low; `BC` low-battery removed/charged indication; `MB` back on main battery; `GO` GPS box opened; `HB` "Harsh Break"; `HA` harsh acceleration; `RT` rash turning |
| Packet Status | `L` live; `H` history |
| Speed | km/h |
| Ignition | 1 on; 0 off |
| Main Power Status | 0 vehicle battery disconnected; 1 vehicle battery power reconnected |
| Emergency Status | 1 on; 0 off |
| GSM Signal Strength | 0-31 |
| Odometer Reading | No unit given in the packet table |

The history flag can label old data, but does not define an offline queue
size or replay algorithm.

### 6.3 CAN

Additional fields are:[^can-packet]

| Group | Fields |
|---|---|
| Vehicle | Odometer reading (instrument cluster/CAN); Vehicle Status; Vehicle Speed; Acceleration; Deceleration |
| Battery | Traction Battery Data (AIS 038 revision 2 amendment 3); Battery SoC; Battery Voltage; Battery Current; Battery Temperature; SoH - Battery |
| Charging | Charging Status (may come from BMS); Charging Start Time; Charging End Time; Charging Power; Charging Current; Charging Voltage |
| Temperatures | Ambient temperature; Cell/Pack temperature; Passenger saloon temperature |
| Motor | Motor Current and Voltage; Motor Current and Voltage while traction; Motor Current and Voltage while regeneration; Motor Speed |
| Faults/health | BMS error/charging fault; Health Status of BMS; Health status of PIS; Health Status of ITS; Health Status of VTS; Diagnostic Trouble Codes |
| Doors | Door open/closed status; Driver Side; Passenger Side; Rear Left; Rear Right |
| Usage/range | Charge Discharge Cycle - Count; Distance to empty / residual range |

These names do not define CAN-frame layouts, scaling, signal addresses or
fault-code dictionaries. Other requirement lists also include depth of
discharge, regenerative energy and coolant temperature. Their absence from
this example does not remove those requirements.[^availability][^can]

### 6.4 Passenger count

Additional fields and sample values are:[^apc-packet]

| Exact payload key | Example |
|---|---:|
| `Front Door People IN` | 23 |
| `Front Door People OUT` | 22 |
| `Back Door People IN` | 45 |
| `Back Door People OUT` | 43 |
| `Route No` | `"1"` |
| `Stop Name` | `"CP"` |
| `Source Name` | `"KG Marg"` |
| `Destination Name` | `"ITO"` |

These are examples, not live vehicle data. The packet supplies door counts,
identity, UTC time, location and route/stop context. It has no explicit
starting occupancy, counter epoch, interval bounds, APC sensor identity,
accuracy result or reset event. No occupancy or passenger-total formula
can be established from it alone.

### 6.5 Route start and end

| Message | Additional fields |
|---|---|
| Route start | `Current Route ID`; `Source Name`; `Destination Name`; `Expected Completion Time` in `HHMM`.[^route-start] |
| Route end | `Current Route ID`; `Current Trip no`.[^route-end] |

The expected-completion-time timezone and day rollover are not defined.
The APC packet uses `Route No`, not `Current Route ID`; the relationship
between them is not specified.[^route-start][^apc-packet]

### 6.6 Equipment health

Additional fields are:[^health]

| Group | Fields |
|---|---|
| Configuration | Primary IP Address; Secondary IP Address; Firmware Version; Protocol Version |
| Storage | Storage 1 status; Storage 1 memory status; Storage 2 status; Storage 2 memory status: 0 failure / 1 working |
| Displays | Front, Side, Rear and Internal Display Board status: 0 failure / 1 working |
| Video | Camera 1-8 recording status: 0 failure / 1 recording |
| Ignition | 0 off / 1 on |
| Digital I/O | Digital Input 1-4 and Digital Output 1-2: 0 off / 1 on |

Camera recording status is not an explicit APC counting-health or accuracy
field. Primary/secondary IP fields do not define broker endpoints, failover
or connection order.

## 7. Conflicts and missing details

| Issue | What needs clarification |
|---|---|
| MQTT version | CONNECT table uses level **5**; JSON example uses **4**. Agree the version/profile; changing only the version byte is not enough.[^version-conflict] |
| Communication annex number | Schedule P points to **Annexure 3** of Volume 3; the actual heading says **Annexure 2**.[^annex-conflict] |
| Other annex reference | The interoperability clause refers to Annexure 1 of the RfP, while Volume 3 Annexure 1 contains APC specifications. Do not assume these are the same reference.[^other-annex] |
| Location topic | Table says `its/vehicle/location`; example says `its/vehicle/tracking`. Confirm which to use.[^location] |
| MQTT/JSON boundary | Examples put MQTT control headers and CONNECT application data inside JSON. Confirm what belongs in the JSON payload and what is real binary MQTT framing.[^envelope-conflict] |
| Lengths | CONNECT gives the length of `MQTT` as 4 in the table and 2 in JSON. Other example lengths are also unreliable. Compute encoded lengths from the agreed format.[^version-conflict] |
| Sequence numbers | Publish tables describe `000001`-`999999` as message ID/frame sequence. This is not a valid general MQTT packet-ID specification; separate application sequences from MQTT identifiers.[^sequence] |
| Acknowledgement examples | PUBACK describes echoing the ID but gives sample ID 2 and length 1; route-end table/JSON also disagree on sample ID. These are not verified packet exchanges.[^ack-conflict] |
| CONNECT flags/time | Samples use connect flag 4 and conflicting date/time forms. Agree flags, session/will/authentication fields and date/time encoding.[^version-conflict] |
| APC longitude | Example uses **N**, although longitude direction is defined as **E/W**. Do not silently interpret N as east.[^apc-packet] |
| JSON formatting | Examples have whitespace in keys/values/topics, mixed strings/numbers, trailing commas and inconsistent spelling/case. Agree exact keys, types and validation.[^shared] |
| Speaker quantity | Schedule P says 2; Volume 3 says 4.[^equipment] |
| Hardware/units | `10/100 Gbps`, missing computer power consumption, and temperature units for motor current/voltage need correction by the responsible party.[^computer-hardware][^availability] |
| Reporting period | Yearly resolution appears alongside "maximum 90day resolution allowed". Do not assume a retention cap.[^single-report] |
| Sensor certification | Sensor list is unfinished; the following computer certification list must not be substituted for it.[^sensor-certification] |
| Different data lists | Schedule P, Volume 3, the availability table and CAN example differ. Keep their combined requirements and identify missing field mappings.[^can][^availability][^can-packet] |

The relevant clauses and communication annex leave these points unresolved:

- Who supplies, owns, hosts, operates and supports the broker.
- Broker address/port, APN/VPN/network settings, TLS/mTLS, certificate renewal,
  credentials and per-device topic permissions.
- Final MQTT version, exact schema, units/scaling/enums, schema versioning,
  maximum message size and clock synchronization.
- Vendor/device topic naming, subscriptions and any server-to-device commands.
- Retry/backoff, reconnect/session settings, offline storage, queue order,
  message expiry and failover.
- APC reporting interval, cumulative/per-interval counts, resets, door/sensor
  mapping, trip mapping, starting occupancy and duplicate/replay handling.
- Acknowledgement after durable application storage, beyond MQTT delivery.
- Sensor-network protocol, accuracy/power-loss tests and availability calculation.

The proposed interface does not prove that any particular OBU supports MQTT,
that JT/T 808 uploads meet this specification, or that a translation layer is
approved. Repository behaviour is documented separately in
[APC requirements and local snapshot support](apc-data.md).

## Appendix A. Source pages

**PDF** means the viewer's one-based page number. **Printed** means the
number shown on the page. The source is the
[checked-in Amendment 5 PDF](references/PM-eBus%20Sewa-1_Amendement%205%20-%2017.01.2024.pdf).

### A.1 Contract, equipment and operations

| PDF | Printed | Subject | Section here |
|---|---|---|---|
| 1 | Cover: Page 1 of 1 | Amendment/date/tender identity | Appendix B |
| 116 | 112 | Clause 16.4.7, operator-installed ITMS and Authority control centre | 1.1 |
| 118 | 114 | Clause 16.6.2, regular bus communication | 1.1 |
| 132 | 128 | Clause 19.7, real-time feed and central integration | 1.1 |
| 138 | 134 | Clauses 20.8.1-20.8.2, reports and 90-day raw-data backup | 4 |
| 168 | 164 | Clause 19.7 breach in Operator Default list | 1.1 |
| 224 | 220 | Schedule D, Volume 3/ITS standards | 1.2 |
| 235 | 231 | Maintenance item (m), ITS repair/replacement | 1.2 |
| 240 | 236 | Basic operator control-centre equipment | 1.2 |
| 256 | 252 | Schedule P structure and communication cross-reference | 7 |
| 257 | 253 | Annex 1 equipment, integration and direct central feed | 1.1, 2 |
| 258 | 254 | Annex 2 AIS 140/raw-feed/central integration | 1.1 |
| 259 | 255 | Annex 3 vehicle-health data and 30-second capability | 2.2 |
| 272-273 | 268-269 | Availability fields/units and 98% threshold | 4, 6.3, 7 |
| 275 | 271 | ITS switched-off/non-operation payment consequence | 4 |
| 286 | 282 | Schedule X reports, including ITMS availability | 4 |
| 293 | 289 | Volume 3 standards context | 1.2 |
| 295-296 | 291-292 | ITS power, ancillary battery and multiplexed wiring | 1.2 |
| 302-303 | 298-299 | Item 23, ITS equipment and SCU/CAN integration | 1.2, 2 |
| 304 | 300 | CAN fields, route/PIS updates, APC-SCU and CCTV | 1.1, 2 |
| 305 | 301 | CCTV continuation; interoperability reference | 1.1, 2.1, 7 |
| 309 | 305 | Notes XIV-XVI, APC accuracy/reports/integration | 1.1, 3 |
| 310 | 306 | Annexure 1 A, APC sensors/features/retention | 3.1-3.2, 7 |
| 311 | 307 | Annexure 1 B, computer and certifications | 3.3 |

### A.2 Communication annex

| PDF | Printed | Subject | Section here |
|---|---|---|---|
| 313 | 309 | Annexure 2 title and contents | 5, 7 |
| 314 | 310 | MQTT, broker/client architecture and JSON | 1.1, 5.1 |
| 315 | 311 | Packet components and fixed-header diagrams | 5.2 |
| 316 | 312 | Image-only control-type table; DUP/QoS flags | 5.2 |
| 317 | 313 | Image-only flag table; Remaining Length; CONNECT diagram | 5.2 |
| 318 | 314 | Protocol levels 4/5 and CONNECT flags | 5.2, 7 |
| 319 | 315 | Will/session/keepalive, payload, CONNECT description | 5.2 |
| 320 | 316 | CONNECT table | 5.2, 7 |
| 321 | 317 | CONNECT JSON; CONNACK begins | 5.2, 7 |
| 322 | 318 | CONNACK JSON and return codes | 5.2 |
| 323 | 319 | PUBLISH and location topic/interval/table | 5.3, 6.2 |
| 324 | 320 | Location packet types and fields | 6.1-6.2 |
| 325 | 321 | Location JSON; CAN topic/table begins | 5.3, 6.2-6.3, 7 |
| 326 | 322 | CAN identity/battery/motion fields | 6.1, 6.3 |
| 327 | 323 | CAN charging/health/doors/range fields | 6.3 |
| 328 | 324 | CAN JSON | 6.3, 7 |
| 329 | 325 | CAN JSON continuation; APC topic/table begins | 5.3, 6.3-6.4 |
| 330 | 326 | APC table continuation and JSON | 6.1, 6.4, 7 |
| 331 | 327 | APC JSON closes; route-start topic/table begins | 5.3, 6.4-6.5 |
| 332 | 328 | Route-start destination/completion time | 6.5 |
| 333 | 329 | Route-start JSON; route-end topic/table begins | 5.3, 6.5 |
| 334 | 330 | Route-end table and JSON | 6.1, 6.5, 7 |
| 335 | 331 | Route-end JSON closes; health topic/table begins | 5.3, 6.5-6.6 |
| 336 | 332 | Health configuration/storage/display/camera/I/O | 6.6 |
| 337 | 333 | Health JSON | 6.6 |
| 338 | 334 | PUBACK and PINGREQ | 5.3, 7 |
| 339 | 335 | PINGREQ example, PINGRESP and DISCONNECT | 5.3 |
| 340 | 336 | DISCONNECT example/table | 5.3 |

PDF 312 / printed 308 is a blank separator. Some pages finish one message
example before starting the next; both uses are listed.

## Appendix B. Repeat the extraction

The original is CESL Amendment 5, dated 17 January 2024,
reference `CESL/06/2023-24/PM-eBusSewa/23241106/Amdt-5`, e-tender 1919.
The cover describes 3,725 electric buses and related infrastructure.

Extraction used **PyMuPDF 1.28.0**, with both `page.get_text()` and
`page.get_text(sort=True)`. Pages 310 and 315-318 were also rendered using
`get_pixmap(matrix=pymupdf.Matrix(1.3, 1.3))` and inspected for the unfinished
sensor-certification clause and image-only MQTT tables/diagrams. No OCR
values were used.

With PyMuPDF installed, run this from the repository root to verify the PDF
hash and print all 55 source pages. It reads but does not change the PDF:

```powershell
$env:PYTHONIOENCODING = 'utf-8'
@'
from pathlib import Path
import hashlib
import pymupdf

path = Path(r"docs\references\PM-eBus Sewa-1_Amendement 5 - 17.01.2024.pdf")
expected = "68fcaca766ea52d2bccd7749819d7701aa783c32ff5ac28e3daf4c018f41a105"
assert hashlib.sha256(path.read_bytes()).hexdigest() == expected
pages = sorted({
    1, 116, 118, 132, 138, 168, 224, 235, 240,
    *range(256, 260), 272, 273, 275, 286, 293, 295, 296,
    *range(302, 306), *range(309, 312), *range(313, 341),
})
with pymupdf.open(path) as pdf:
    assert len(pdf) == 340
    for number in pages:
        print(f"\n=== PDF PAGE {number} ===")
        print(pdf[number - 1].get_text(sort=True))
'@ | python -
```

This prints source text, not the edited document. Inspect the listed diagrams
separately. External standards and later amendments were not used to correct
the tender's errors.

## Appendix C. Glossary

| Term | Meaning |
|---|---|
| OBU | Onboard unit |
| APC | Automatic passenger counting |
| ITS | Onboard intelligent transport system |
| ITMS | Intelligent Transit Management System used to monitor the buses |
| SCU | Single control unit; paired with OBU in the tender.[^equipment] |
| OBITS | The tender's term for onboard ITS equipment or computing.[^equipment] |
| CAN | Controller Area Network, the in-vehicle network connecting electronic units |

## Source footnotes

Footnotes refer to the PDF linked in Appendix A. Page numbers are
**PDF / printed**.

[^equipment]: 257 / 253, Schedule P Annex 1; 302-303 / 298-299, Volume 3 item 23.
[^communication]: 118 / 114, clause 16.6.2.
[^access]: 132 / 128, clause 19.7; 168 / 164, item (g).
[^direct]: 257 / 253, items viii-ix.
[^central]: 258 / 254, Schedule P Annex 2.
[^integration]: 257 / 253, items iii-v; 303-304 / 299-300, items iii and vi.
[^routes]: 257 / 253, item iv; 304 / 300, item v.
[^compatibility]: 309 / 305, note XVI.
[^interoperability]: 305 / 301, item ix.
[^computer]: 311 / 307, Annexure 1 B.1-B.4.
[^broker]: 314 / 310, broker description; 257 / 253, items viii-ix; 116 / 112, clause 16.4.7.
[^standards]: 224 / 220, Schedule D; 257 / 253, Schedule P; 293 / 289 and 302 / 298, Volume 3.
[^power]: 295-296 / 291-292, bus power, ancillary battery and wiring requirements.
[^maintenance]: 235 / 231, maintenance item (m); 240 / 236, control-centre equipment.
[^accuracy]: 257 / 253, item ii; 303 / 299, item ii.
[^cctv]: 257 / 253, item vi; 303-305 / 299-301, CCTV items.
[^can]: 259 / 255, Schedule P Annex 3; 303-304 / 299-300, Volume 3 CAN requirements.
[^sensor]: 310 / 306, A.1, A.10 and A.19.
[^counting]: 309 / 305, note XIV; 310 / 306, A.17-A.18.
[^lighting]: 310 / 306, A.3-A.4.
[^view]: 310 / 306, A.8-A.9.
[^sensor-links]: 310 / 306, A.2 and A.5.
[^sensor-power]: 310 / 306, A.6-A.7.
[^sensor-video]: 310 / 306, A.13 and A.15.
[^count-storage]: 310 / 306, A.11-A.12.
[^video-evidence]: 309 / 305, note XIV; 310 / 306, A.13-A.15.
[^count-reports]: 310 / 306, A.16.
[^single-report]: 309 / 305, note XV.
[^computer-hardware]: 311 / 307, B.5-B.17.
[^certifications]: 311 / 307, B.18.
[^sensor-certification]: 310 / 306, unfinished A.20; 311 / 307, B.18.
[^backup]: 138 / 134, clause 20.8.2.
[^monthly]: 138 / 134, clause 20.8.1.
[^availability]: 272-273 / 268-269, Data Unavailability table and deduction.
[^its-off]: 275 / 271, final ITS-operation condition.
[^report-list]: 286 / 282, Schedule X.
[^mqtt]: 313-314 / 309-310, Annexure 2 heading and introduction.
[^path]: 257 / 253, direct feed/OEM API; 303-304 / 299-300, SCU/CAN/APC integration; 311 / 307, APC computer; 314 / 310, MQTT.
[^framing]: 315-317 / 311-313, packet text and diagrams.
[^flags]: 316-317 / 312-313, flags text and image-only table.
[^control-types]: 316 / 312, image-only control-type table.
[^connect]: 318-321 / 314-317, CONNECT description, table and JSON.
[^connack]: 321-322 / 317-318, CONNACK description, JSON and codes.
[^location]: 323-325 / 319-321, section 3.3.1.
[^can-packet]: 325-329 / 321-325, section 3.3.2, including its closing continuation.
[^apc-packet]: 329-331 / 325-327, section 3.3.3, including its closing continuation.
[^route-start]: 331-333 / 327-329, section 3.3.4.
[^route-end]: 333-335 / 329-331, section 3.3.5.
[^health]: 335-337 / 331-333, section 3.3.6.
[^publish]: PDF 323, 326, 329, 331, 333 and 335 / printed 319, 322, 325, 327, 329 and 331, PUBLISH/header tables.
[^ack]: 338-340 / 334-336, sections 3.3.7-3.3.10.
[^shared]: 323-337 / 319-333, six PUBLISH tables and JSON examples.
[^version-conflict]: 318 / 314, level mapping; 320-321 / 316-317, conflicting CONNECT table/JSON.
[^annex-conflict]: 256 / 252, communication cross-reference; 313 / 309, actual annex heading.
[^other-annex]: 305 / 301, interoperability reference; 310 / 306, APC annex heading.
[^envelope-conflict]: 314 / 310, binary MQTT/JSON description; 320-340 / 316-336, control-packet examples.
[^sequence]: 323 / 319, 326 / 322 and 329 / 325, sequence descriptions; 338 / 334, PUBACK.
[^ack-conflict]: 338 / 334, PUBACK; 334 / 330, route-end table/JSON.
[^pull-decision]: Not in the tender. Operator report of the Authority meeting on 9 December 2026; no written Authority confirmation yet.
[^pull-api]: Not in the tender. [Authority pull API](authority-api.md), implemented in commit `90d69f0`; controls chosen by the operator on 9 December 2026.
