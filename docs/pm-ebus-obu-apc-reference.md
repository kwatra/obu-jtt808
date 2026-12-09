# PM-eBus Sewa Amendment 5: consolidated OBU, APC and cloud reference

This is a deduplicated extraction of the requirements relevant to the onboard
unit (OBU), automatic passenger counting (APC), their integration, and
communication with the central Intelligent Transit Management System (ITMS).
It includes related data-retention and availability obligations. It is not
a new protocol specification, a compliance certificate, or evidence that the
installed equipment implements these requirements.

**Primary source:** CESL Amendment No. 5, dated 17 January 2024,
reference `CESL/06/2023-24/PM-eBusSewa/23241106/Amdt-5`, e-tender 1919:
[original PDF](references/PM-eBus%20Sewa-1_Amendement%205%20-%2017.01.2024.pdf).
The cover describes procurement, supply, operation and maintenance of 3,725
electric buses and allied infrastructure under Gross Cost Contracting.
The [immutable source copy](https://github.com/kwatra/obu-jtt808/blob/462aecdf9a2157af30dcc81c7eb4cac696846f8b/docs/references/PM-eBus%20Sewa-1_Amendement%205%20-%2017.01.2024.pdf)
is 6,657,599 bytes; SHA-256:
`68fcaca766ea52d2bccd7749819d7701aa783c32ff5ac28e3daf4c018f41a105`.

All page references below use **PDF viewer page first, printed page second**:
for example, **PDF 329 / printed 325**. The appendix provides the full source
page map, including continuations of tables and examples.

## 1. Evidence and deduplication rules

Requirements repeated in Schedule P, Volume 3 and the MQTT examples are
consolidated once, with all corresponding pages cited. Repeated identity,
timestamp and position fields are defined once and referenced by packet type.
Repeated JSON examples are represented by their fields and distinctive values,
not copied repeatedly with the same headers and sample identity.

Page furniture, signatures, unrelated bus specifications and generic repeated
explanations of JSON/MQTT are omitted. Diagram-only MQTT tables were inspected
visually as well as extracting the page text. Relevant text on a mixed-content
page is included; inclusion of that page does not mean every unrelated clause
on it is reproduced.

**Source requirement** below means an obligation stated in this amendment,
retaining its scope and qualifications. **Source description/example** means
the annex's explanation or illustrative data, not a fully validated wire
contract. **Engineering interpretation** is explicitly labelled. Conflicting
values and incomplete clauses are preserved as issues rather than silently
corrected. This extraction does not decide which conflicting clause prevails.

## 2. System boundary and responsibilities

### 2.1 Contractual integration and access

| Consolidated source requirement | Source |
|---|---|
| The operator must maintain regular communication with buses during the operation period, using the technology specified by the agreement and clause 19.7. | PDF 118 / printed 114, clause 16.6.2 |
| Each deployed bus must have real-time monitoring and onboard ITS devices meeting Schedule P, enabling the Authority to monitor location and status. The operator must provide the Authority access to the raw ITS feed, use the specified standards/protocols and integrate the feed with central ITMS. Failure under clause 19.7 is an Operator Default. | PDF 132 / printed 128, clause 19.7; PDF 168 / printed 164, item (g) |
| Onboard ITS must send data directly to central ITMS. Central ITMS may additionally obtain data from the OEM server through API integration when needed. The OEM API option does not replace the stated direct-data requirement. | PDF 257 / printed 253, items viii-ix |
| The bidder must provide real-time onboard data/raw-feed access and support integration with the Authority's central ITMS for service and KPI monitoring. | PDF 258 / printed 254, Schedule P Annex 2 |
| ITS equipment must be integrated with one another, the single control unit and vehicle CAN bus; the operator bears the integration cost. APC must be integrated with ITS/SCU at prototype approval, delivery, or another date mutually agreed with the Authority. | PDF 257 / printed 253, items iii-v; PDF 303-304 / printed 299-300, items iii and vi |
| The Authority supplies route/PIS information. The operator updates ITS within seven working days of the supplied changes; PIS information must be dynamic and account for route changes/deviations. | PDF 257 / printed 253, item iv; PDF 304 / printed 300, item v |
| Equipment must be compatible with the Authority's existing ITS; the bidder maintains supplied ITS equipment throughout the contract. Contractor and Authority share interfacing protocols and APIs for integration. | PDF 309 / printed 305, note XVI |
| Device-level interoperability requirements are to be communicated by MoHUA or its nominated agencies. The source refers to a tentative guideline as Annexure 1 of the RfP. | PDF 305 / printed 301, item ix |

OBITS is the source's term for onboard ITS equipment/computing.
SCU means single control unit; PIS means passenger information system;
CAN is the in-vehicle Controller Area Network connecting electronic units.
The document explicitly pairs SCU with OBU in the Schedule P equipment list.
An OBU's Internet uplink and the in-vehicle CAN/sensor links are different
interfaces; the annex does not specify an APC sensor-to-SCU application protocol.

**Broker responsibility remains unassigned.** PDF 314 / printed 310 describes
the MQTT broker's function but does not state that the OEM or Authority must
host, own or operate it. The direct central-ITMS requirement suggests an
Authority-designated receiving endpoint, but that is an **engineering
interpretation**, not an explicit broker procurement/hosting allocation.
Operator integration obligations are not proof that the OEM supplies the broker.
Clause 16.4.7 also refers to ITMS installed by the operator when measuring route
changes (PDF 116 / printed 112); it does not allocate the MQTT broker either.

### 2.2 Standards, power and operational support

Schedule P references UBS II and AIS 140; Volume 3 references AIS 153 and
AIS 140 for ITS-enabled buses. Schedule D requires compliance with the
Volume 3 ITS specifications and applicable bus standards. These are source
references, not a finding of compliance with the external standards.
Sources: PDF 224 / printed 220; PDF 257 / printed 253;
PDF 293 / printed 289; PDF 302 / printed 298.

The bus specification provides ITS power from the traction-battery propulsion
system, describes ancillary 24 V/minimum 100 Ah batteries, and calls for
multiplexed electrical wiring/controls conforming to IP67 and the cited
UBS-II/AIS 153 provisions. These bus-level statements do not specify a direct
traction-voltage connection to an OBU; the APC's separate supply requirements
are in section 4. Sources: PDF 295-296 / printed 291-292.

The maintenance list includes repair/replacement of electronic and ITS items
(PDF 235 / printed 231). Basic operator control-centre hardware/software includes
IT, ITS, communications and displays (PDF 240 / printed 236).
These provisions still do not identify a cloud-broker operator.

## 3. Onboard equipment and vehicle-data integration

### 3.1 Equipment inventory

| Equipment | Schedule P: 12 m / 9 m / 7 m buses | Additional Volume 3 wording |
|---|---|---|
| Passenger display boards | 4 / 4 / 3 | IS 16490; internal, front, side and rear, with three boards for 7 m buses |
| Speakers | 2 | Volume 3 lists 4: a source discrepancy, not reconciled here |
| Amplifier | 1 | 1 |
| SCU/OBU | 1 | Equipment list instead labels an item "Fully ITS compliant", quantity 1, citing IS 16490 amendment 2 or latest |
| Driver display unit (DDU) | 1 | IS 16833 Annexure C amendment 2 or latest |
| CCTV/MDVR or MNVR | 4 / 4 / 3 cameras; at least 15 days backup | IP cameras; 4G/5G eSIM MNVR; 4/8-channel recorder with minimum 2 TB; further details below |
| Panic buttons | Each seat row | AIS 140 |
| Camera APC | 2 / 2 / 1 | At each door; Annexure 1 supplies the detailed APC specification |

Sources: PDF 257 / printed 253; PDF 302-303 / printed 298-299.
MDVR/MNVR are the source's mobile video-recorder terms; CCTV recording is not
the same requirement as APC count retention.

ITS location accuracy is stated as up to 5 m. Volume 3 permits the Authority to
require replacement of an inaccurate/non-performing ITS system without
additional charge. Sources: PDF 257 / printed 253, item ii;
PDF 303 / printed 299, item ii.

Associated CCTV wording includes at least 2-megapixel cameras, SSD storage,
4G/5G and Wi-Fi transfer, DDU real-time feed and central-ITMS API integration.
Volume 3 specifies four CCTV cameras plus a reverse camera for larger buses
and three plus a reverse camera for 7 m buses, day/night operation and
-10 to +60 degrees C operation. The detailed placements cover road/driver/
passenger/door views. Schedule P refers to UBS II/AIS 153/16833:2018;
Volume 3 refers to IS 16833:2018. These are retained source references,
not a resolved standards hierarchy.
Sources: PDF 257 / printed 253, item vi;
PDF 303-305 / printed 299-301, CCTV items.

### 3.2 Required CAN/vehicle-health data

Vehicle health monitoring and diagnostics (VHMD) data must be provided in
addition to vehicle location. Schedule P calls for capability to transmit the
listed data every **30 seconds**, changeable to suit central ITMS requirements.
Volume 3 also specifies 30 seconds.
Sources: PDF 259 / printed 255; PDF 303-304 / printed 299-300.

The consolidated Schedule P/Volume 3 list is:

| Group | Parameters |
|---|---|
| Identity of observation | Timestamp; odometer; vehicle status |
| Motion | Speed; acceleration |
| Battery condition | State of charge (SoC); state of health (SoH); pack/cell voltage; pack/cell current; power; battery/cell temperature |
| Charging | Charger current; charger voltage |
| Temperatures | Ambient; motor; coolant |
| Faults | BMS error; Volume 3 additionally says "charging fault" |

BMS means battery management system. Schedule P specifically says battery
**cell** temperature; Volume 3 uses battery temperature. Both descriptions
remain relevant. The operator must communicate additional parameters required
by central ITMS. This list is not a CAN-ID map or DBC signal definition.
The broader availability table and cloud payload add fields; see sections 5
and 7 rather than treating this shorter list as exhaustive.

## 4. APC sensing, computing and reports

### 4.1 Counting behaviour and sensor installation

| Consolidated source requirement | Source |
|---|---|
| Ceiling-mounted stereovision cameras create a 3D count zone; gate-mounted devices must be vandal resistant and configurable for the vehicle type. | PDF 310 / printed 306, A.1, A.10, A.19 |
| Bidirectional counting uses configurable lines/polygons, adapts to the installation and compensates for swinging/sliding doors. No double counting; exclude partial passages and motion reversals. | PDF 309 / printed 305, note XIV; PDF 310 / printed 306, A.17-A.18 |
| Minimum counting accuracy is **95%**. Start/stop via door contact and no interference with other functions. | PDF 309 / printed 305, note XIV |
| Steps must not affect accuracy; step counting must be supported. Lighting/shadows must not affect accuracy; the source says operation "with the light of up to 30 LUX". | PDF 310 / printed 306, A.3-A.4 |
| Aperture angle greater than 100 degrees; monitored area up to 4 m x 4 m. | PDF 310 / printed 306, A.8-A.9 |
| Sensors connect in serial daisy-chain or parallel wired-star format. Industrial-grade Ethernet connector, such as M12. | PDF 310 / printed 306, A.2, A.5 |
| Sensor supply: **24 V DC**; device power consumption **less than 5 W**. | PDF 310 / printed 306, A.6-A.7 |
| Counting is processed onboard the APC sensor. Control video over Ethernet permits inspection of the entrance area. | PDF 310 / printed 306, A.13, A.15 |

The unusual "up to 30 LUX" wording is not silently converted into a minimum
illumination rating or a proven low-light performance specification.
The document does not supply an accuracy acceptance-test method, conditions
or statistical definition alongside its 95% threshold.

### 4.2 Count durability, video evidence and reporting

| Requirement | Source |
|---|---|
| Retain count data for at least **30 days**, onboard or offboard on external storage/cloud servers. No counting-data loss when power to APC sensors is interrupted. | PDF 310 / printed 306, A.11-A.12 |
| Support storage and offline verification of control video and count results to check accuracy. Real-time streaming or recorded video must be available to the Authority; integration of streaming through OBITS to its backend is the bidder's responsibility. | PDF 309 / printed 305, note XIV; PDF 310 / printed 306, A.13-A.15 |
| Timestamp all count results using a synchronized onboard real-time clock. | PDF 310 / printed 306, A.16 |
| Single-vehicle total-passenger report: daily/weekly/monthly/yearly resolution; selectable date range; default daily; screen table, chart or both; tabular CSV export. | PDF 309 / printed 305, note XV |
| Passenger reports also cover daily/weekly/monthly counts at vehicle, route and fleet levels, with CSV download. | PDF 310 / printed 306, A.16 |

Note XV additionally states **"maximum 90day resolution allowed"**. Its meaning
is unclear: it is not treated here as a definitive retention rule, report-window
limit or override of yearly reporting. The broader 90-day raw operational-data
backup obligation in section 5 is a separate clause.

The APC packet does **not** establish cumulative versus interval counting,
counter resets, occupancy baseline, trip identity or how to reconcile
retransmitted counts. The report requirements must not be used to invent these
missing measurement semantics.

### 4.3 Onboard computer/OBITS integration and hardware

Annexure 1 B requires an additional onboard computer or OBITS to:

1. Provide the APC sensor-network communication interface and access to all sensors.
2. Provide software for monitoring counting-system health.
3. Provide Internet connectivity to replicate the local counting database
   in real time to an Internet destination.

Source: PDF 311 / printed 307, B.1-B.4.
**Engineering interpretation:** an onboard gateway/computer can aggregate the
sensor network and communicate centrally; the source does not require each
camera to establish its own independent broker connection.

| Hardware item | Source wording/value |
|---|---|
| Processor | Minimum ARM 9 or ARM 11 or Intel Atom 1.6 GHz |
| RAM / SSD | Minimum 1 GB / 32 GB |
| Display interface | One VGA port |
| Network | **"10/100 Gbps"**, reproduced as written; likely a unit error, but corrected speed is unverified |
| USB / serial | Four USB ports / one RS232 port |
| Cellular | GSM and GPRS module with antenna; internal mobile-SIM slot |
| Wi-Fi | Not required / optional |
| Power | 24 V DC; the computer's consumption value is unfinished in the source |
| Temperature | 0 to +60 degrees C |
| Mounting | Bus mounting kit with screw/bolt holes |

Source: PDF 311 / printed 307, B.5-B.17.
Do not apply the sensor's less-than-5-W limit to the whole computer by inference.
The older GSM/GPRS computer wording is not automatically reconciled with
4G/5G wording elsewhere for CCTV/MNVR.

The computer's listed certifications are:

| Category | Listed references |
|---|---|
| EMC | FCC Part 15; EN55022; EN55024; EN 50121-3-2; EN 61000-6-2 |
| Radio | FCC Part 22, 24; RSS132,133; EN301 489-1; EN489-3 (-GP Only); EN 301 489-7; EN301 511; AS/ACIF S042.1, S042.3 |
| Shock/vibration | IEC 61373 category 1, class B |
| Safety | UL60950-1; cUL60950-1; IEC60950-1 |

Source: PDF 311 / printed 307, B.18. Names are retained from this amendment,
not updated to later standards. APC sensor item A.20 on PDF 310 says minimum
certifications follow but supplies no readable list before section B starts.
The computer's certification list must not silently be assigned to that
unfinished sensor clause.

## 5. Retention, availability and operational evidence

| Consolidated requirement | Source |
|---|---|
| Back up raw operational data for **at least 90 days**, with proper records of all data collected from monitoring, ITMS and other installed systems, for Authority verification. | PDF 138 / printed 134, clause 20.8.2 |
| Furnish the monthly KPI report within seven days after month-end, including daily per-bus compliance, and provide further relevant information requested by the Authority. | PDF 138 / printed 134, clause 20.8.1 |
| Fleet data availability below **98% in any month** attracts a deduction of **1% of Monthly Fees**, in the uncapped category described there. | PDF 272-273 / printed 268-269, Data Unavailability |
| If ITS equipment is switched off or not operated, payment for that trip is not made. | PDF 275 / printed 271 |
| The Schedule X reporting format includes ITMS availability, operation/maintenance reports and battery SoH. | PDF 286 / printed 282 |

The availability table covers odometer and vehicle status; traction-battery
SoC, voltage, current, temperature, depth of discharge, SoH and regenerative
energy; ambient temperature; vehicle speed, acceleration and braking;
charging status/start/end/power/current/voltage; cell/pack temperature;
motor current/voltage while motoring and braking; BMS/charging faults;
PIS/BMS/ITS/VTS health; door states; cabin temperature; motor speed;
diagnostic trouble codes; charge/discharge cycles; and residual range.
SoC estimation method and the SoH estimation algorithm are to be shared at
lot delivery. Source: PDF 272-273 / printed 268-269.

Printed units include km, percent, volts, amperes, degrees Celsius, km/h,
m/s2, kW and rpm where supplied. The table incorrectly associates
"Motor Current and Voltage" with degrees Celsius; several cells, including
the frequency column, are blank. Do not manufacture scaling, units or cadence
from those omissions. VTS means vehicle tracking system.

These are broader operational/VHMD provisions, **not an explicitly defined
APC-specific broker SLA**. The cited availability text does not define the
calculation denominator, treatment of outages or an MQTT delivery metric.

## 6. Proposed central-server communication

### 6.1 Architecture and transport description

Annexure 2 calls the proposed protocol **MQTT** and message format **JSON**.
It describes a publish/subscribe broker receiving messages from clients and
routing them to subscribers. Its stated motivations include low bandwidth/
power overhead and use with unstable device connectivity.
Source: PDF 313-314 / printed 309-310.

**Engineering interpretation of the combined requirements:**

```text
APC sensor network ----> onboard computer / OBITS / SCU
Vehicle CAN / ITS ----->             |
                                    | Internet uplink; proposed MQTT/JSON
                                    v
                         central ITMS receiving broker
                                    |
                                    v
                         Authority backend / consumers

OEM backend ---------------------> central ITMS
                      additional API access when needed
```

The diagram combines PDF 257, 303-304, 311 and 314; it is not a literal
network topology supplied by the tender. It does not assign broker ownership,
choose a cellular generation, define a database replication protocol, or
authorize replacing a separate regulatory destination.

### 6.2 MQTT framing and connection lifecycle

The source describes a packet as fixed header, packet-specific variable header
and packet-specific payload. The diagram shows one control byte plus a
one-to-four-byte Remaining Length, followed by variable header and payload.
Control type occupies bits 7-4; packet flags occupy bits 3-0.
Remaining Length counts the variable header plus payload, excluding its own
encoding and the initial control byte.
Sources: PDF 315-317 / printed 311-313, text and diagrams.

For PUBLISH, the source identifies DUP at bit 3, QoS at bits 2-1 and RETAIN at
bit 0. Its fixed-flag diagram uses low-nibble `0010` for PUBREL, SUBSCRIBE
and UNSUBSCRIBE, and `0000` for the other listed non-PUBLISH packets.
Reserved flags must match the specified values. These general descriptions
are not a complete encoding specification.
Sources: PDF 316-317 / printed 312-313.

| Control packet | Type value in source diagram | Source role |
|---|---:|---|
| Reserved | 0 | Forbidden |
| CONNECT / CONNACK | 1 / 2 | Client connection request / server acknowledgement |
| PUBLISH / PUBACK | 3 / 4 | Publish / QoS 1 acknowledgement |
| PUBREC / PUBREL / PUBCOMP | 5 / 6 / 7 | QoS 2 receive/release/complete exchange |
| SUBSCRIBE / SUBACK | 8 / 9 | Subscription request / acknowledgement |
| UNSUBSCRIBE / UNSUBACK | 10 / 11 | Unsubscribe request / acknowledgement |
| PINGREQ / PINGRESP | 12 / 13 | Client keepalive request / server response |
| DISCONNECT | 14 | Disconnection notification |
| AUTH | 15 | Authentication exchange |

Source: image-only table, PDF 316 / printed 312. The table includes AUTH and
describes bidirectional DISCONNECT; the annex elsewhere also uses MQTT 3.1.1
examples. Treat this as another indication of mixed protocol-version material,
not proof that every listed operation is supported by a particular deployment.

CONNECT description and examples:

| Item | Consolidated source content |
|---|---|
| Protocol name | `MQTT`; the explanatory text maps protocol level **4 to MQTT 3.1.1** and **5 to MQTT 5.0** |
| Flags | Username/password presence, Will Retain, Will QoS, Will Flag and Clean Session; reserved bit zero |
| Sessions and will | Explains retained session state, broker Last Will on unexpected disconnection and the MQTT 5 "clean start" terminology |
| Keepalive | Maximum client interval between packets; illustrative value **60 seconds**, not a separately stated mandatory setting |
| CONNECT application example | IMEI; vehicle number; firmware version; application `Protocol Version`; GPS fix; date; time; coordinates/directions; speed |
| Important distinction | The example's application string `Protocol Version: V1.0.0` is separate from the numeric MQTT protocol-level byte |

Sources: PDF 318-321 / printed 314-317.
The source describes username/password support but does not provision credentials
or make those descriptive flags a complete authentication policy.

CONNACK is described as having no payload. Its table gives return codes:
0 accepted; 1 unacceptable protocol version; 2 rejected identifier;
3 server unavailable; 4 bad username/password; 5 not authorized;
6-255 reserved. These are the annex's displayed codes, not a resolution of its
mixed MQTT 3.1.1/5 examples.
Sources: PDF 321-322 / printed 317-318.

### 6.3 Publish topics, cadence and acknowledgements

| Message | Topic stated in the packet section | Reporting/acknowledgement details | Source PDF / printed |
|---|---|---|---|
| Vehicle location | `its/vehicle/location` | Configurable period, minimum interval stated as 5 seconds; QoS 1/acknowledgement | 323-325 / 319-321 |
| Vehicle CAN | `its/vehicle/can` | QoS 1/acknowledgement; the 30-second CAN requirement is in Schedule P/Volume 3 | 325-329 / 321-325 |
| Passenger count | `its/vehicle/psgcount` | QoS 1/acknowledgement; no explicit APC publish cadence | 329-331 / 325-327 |
| Route start | `its/vehicle/routestart` | QoS 1/acknowledgement; no detailed trigger/retry policy | 331-333 / 327-329 |
| Route end | `its/vehicle/routeend` | QoS 1/acknowledgement; no detailed trigger/retry policy | 333-335 / 329-331 |
| Equipment health | `its/vehicle/health` | QoS 1/acknowledgement; no explicit period | 335-337 / 331-333 |

PUBLISH first-byte examples are `0x30` for QoS 0, `0x32` for QoS 1 and
`0x34` for QoS 2. The six application-message tables use header decimal 50
(`0x32`). Sources: PDF 323, 326, 329, 331, 333 and 335.

PUBACK is described as `0x40`, with the same message identifier as the QoS 1
PUBLISH and no payload. PINGREQ/PINGRESP are `0xC0`/`0xD0` with no variable
header or payload in the illustrated forms; DISCONNECT is `0xE0` with none
in its illustrated form.
Sources: PDF 338-340 / printed 334-336.

**Engineering qualification:** broker acknowledgement is not proof of durable
storage or successful passenger-report processing in a downstream application.
The annex supplies no end-to-end application commit/receipt contract.

## 7. Deduplicated application-field catalogue

These are the fields shown in the tender, not a validated production schema.
Field labels are normalized for readable indexing below where tables and JSON
examples use different capitalization, spacing or abbreviated labels.
Section 8 records material differences. Units, enums and formats are given
only where the source supplies them.

### 7.1 Shared identity, time and position

The six PUBLISH message types share:

| Field | Source meaning/format |
|---|---|
| `Vendor ID` | Vendor identifier |
| `15 Digit IMEI number` | Device identity; the document uses a 15-digit IMEI, not a JT/T 808 terminal identifier |
| `Vehicle number` | Vehicle where the device is installed |
| `GPS Fix` | 1 = fix; 0 = invalid |
| `Date value` | `DDMMYY` |
| `Time in UTC format` | `HHmmss`/`hhmmss`, explicitly described as UTC |
| `Latitude value`, `Latitude Direction` | Decimal degrees, six/minimum-six decimal-place wording depending on packet; N/S |
| `Longitude value`, `Longitude Direction` | Decimal degrees, six/minimum-six decimal-place wording depending on packet; E/W |

Sources: PDF 323-337 / printed 319-333, each packet table.
The CONNECT example uses similar information but different date/time labels
and conflicting sample formats; it is not silently folded into this schema.

The illustrated outer JSON form is a one-element array with `Fixed Header`,
`Variable Header` and `Payload` objects. Publish examples have topic name,
topic-name length and message identifier in the illustrated variable header.
This shared envelope is recorded once here, not repeated for each payload.
Its use as actual application JSON versus a pedagogical representation of
binary MQTT remains unresolved; see section 8.

### 7.2 Vehicle location fields

Additions to the shared fields:

| Field | Values/meaning stated |
|---|---|
| Firmware version | Device firmware string |
| Packet Type | `NR` normal; `EA` emergency; `TA` tamper; `HP` health; `IN` ignition on; `IF` ignition off |
| Further Packet Type values | `BD` main battery disconnect; `BR` battery reconnect; `BL` internal battery low; `BC` low-battery removed/charged indication; `MB` connection back to main battery; `GO` GPS box opened; `HB` "Harsh Break"; `HA` harsh acceleration; `RT` rash turning |
| Packet Status | `L` live; `H` history |
| Speed | km/h |
| Ignition | 1 on; 0 off |
| Main Power Status | 0 vehicle battery disconnected; 1 vehicle battery power reconnected |
| Emergency Status | 1 on; 0 off |
| GSM Signal Strength | 0-31 |
| Odometer Reading | Field supplied; packet table does not give its unit |

Source: PDF 323-325 / printed 319-321.
The live/history flag indicates that the schema can label history, not a
specified offline queue capacity or replay algorithm.

### 7.3 Vehicle CAN payload

In addition to shared fields, the CAN packet lists all of the following:

| Group | Fields in the table/examples |
|---|---|
| Vehicle | Odometer reading (instrument cluster/CAN); Vehicle Status; Vehicle Speed; Acceleration; Deceleration |
| Battery | Traction Battery Data (AIS 038 revision 2 amendment 3); Battery SoC; Battery Voltage; Battery Current; Battery Temperature; SoH - Battery |
| Charging | Charging Status (may be pushed via BMS); Charging Start Time; Charging End Time; Charging Power; Charging Current; Charging Voltage |
| Temperatures | Ambient temperature; Cell/Pack temperature; Passenger saloon temperature |
| Motor | Motor Current and Voltage; Motor Current and Voltage while traction; Motor Current and Voltage while regeneration; Motor Speed |
| Faults/health | BMS error/charging fault; Health Status of BMS; Health status of PIS; Health Status of ITS; Health Status of VTS; Diagnostic Trouble Codes |
| Doors | Door open/closed status; Driver Side; Passenger Side; Rear Left; Rear Right |
| Usage/range | Charge Discharge Cycle - Count; Distance to empty / residual range |

Sources: PDF 325-329 / printed 321-325. The top of PDF 329 completes the CAN
JSON before the APC section begins. These are semantic field names, not raw
CAN-frame layouts, scaling rules, fault-code dictionaries or signal addresses.
The availability table also includes depth of discharge and regenerative
energy, while the shorter Schedule P list includes coolant temperature;
do not discard those obligations just because this JSON example omits them.

### 7.4 Passenger-count payload

| Exact payload key, beyond shared fields | Illustrated value |
|---|---:|
| `Front Door People IN` | 23 |
| `Front Door People OUT` | 22 |
| `Back Door People IN` | 45 |
| `Back Door People OUT` | 43 |
| `Route No` | `"1"` |
| `Stop Name` | `"CP"` |
| `Source Name` | `"KG Marg"` |
| `Destination Name` | `"ITO"` |

Sources: PDF 329-331 / printed 325-327, section 3.3.3. PDF 331 contains the
closing braces of its JSON example before the route-start section.
Sample values are illustrative, not live vehicle data.

The packet carries door counts plus identity, UTC time, location and route/stop
context. It does not include an explicit occupancy baseline, counter epoch,
count-interval bounds, APC sensor identity, confidence/accuracy result or
explicit reset event. No formula for occupancy or totals is inferred.

### 7.5 Route-start and route-end payloads

| Message | Additional fields beyond shared fields |
|---|---|
| Route start | `Current Route ID`; `Source Name`; `Destination Name`; `Expected Completion Time`, format `HHMM` |
| Route end | `Current Route ID`; `Current Trip no` |

Sources: PDF 331-335 / printed 327-331.
Expected-completion-time timezone/day rollover is not specified in the table.
The passenger packet uses `Route No`, not the same key as `Current Route ID`;
the document does not define how those identifiers relate.

### 7.6 Equipment-health payload

| Group | Additional fields beyond shared fields |
|---|---|
| Configuration | Primary IP Address; Secondary IP Address; Firmware Version; Protocol Version |
| Storage | Storage 1 status; Storage 1 memory status; Storage 2 status; Storage 2 memory status: 0 failure / 1 working |
| Displays | Front, Side, Rear and Internal Display Board status: 0 failure / 1 working |
| Video | Camera 1 through Camera 8 recording status: 0 failure / 1 recording |
| Ignition | 0 off / 1 on |
| Digital I/O | Digital Input 1-4 and Digital Output 1-2: 0 off / 1 on |

Sources: PDF 335-337 / printed 331-333.
These camera fields describe recording status, not explicit APC
counting-sensor health or accuracy. Primary/secondary IP fields do not by
themselves specify broker endpoints, failover or connection order.

## 8. Source conflicts, defects and unassigned details

| Issue | What the source actually contains | Consequence for implementation |
|---|---|---|
| MQTT version mismatch | Protocol-level mapping on PDF 318; CONNECT table level **5** on PDF 320, JSON example level **4** on PDF 321 | Obtain an agreed MQTT version/profile; do not change only the version byte |
| Annex reference mismatch | Schedule P on PDF 256 points to communication guidelines in **Annexure 3** of Volume 3; actual communication heading on PDF 313 says **Annexure 2** | Cite the heading and page numbers, not the annex number alone |
| Other annex reference | PDF 305 calls a tentative interoperability guideline Annexure 1 of the RfP; Volume 3's PDF 310 Annexure 1 is APC specifications | Do not assume all annex-number references designate the same material |
| Location topic mismatch | PDF 323 table: `its/vehicle/location`; PDF 325 example: `its/vehicle/tracking` | Confirm the actual topic; neither spelling is silently substituted |
| MQTT versus JSON envelope | PDF 314 describes binary MQTT and JSON; PDF 320-340 represent control headers/payloads in JSON, including application data in CONNECT | Clarify application JSON versus real binary framing; these examples are not a complete interoperable wire specification |
| Length inconsistencies | CONNECT protocol-name length is 4 in PDF 320, 2 in PDF 321 for `MQTT`; other illustrated lengths are not reliable byte counts | Calculate actual encoded lengths from an approved format; do not copy constants |
| Sequence/identifier ambiguity | Publish tables describe message ID/frame sequence `000001`-`999999`; PUBACK refers to the published ID | Define separate application sequence and MQTT packet identifier semantics; the six-digit example is not a valid general MQTT packet-ID specification |
| Inconsistent acknowledgement examples | PDF 338 describes PUBACK echoing the ID but uses illustrative ID 2 and length 1; route-end table/example also disagree on sample ID | Do not treat illustrative IDs/lengths as a tested exchange |
| CONNECT sample flags/time | PDF 320-321 give connect flag 4 while describing other optional fields; date/time sample forms conflict with table formats | Resolve flags, session/will/auth fields and date/time representation in a real protocol profile |
| APC longitude direction | PDF 330 sample uses **N**, although its field specifies **E/W** | Preserve as a documented error; do not interpret N as east |
| JSON quality | Examples contain whitespace in keys/values/topics, mixed number/string types, trailing commas and spelling/capitalization differences | Agree exact schema, types and validation; reproduced examples are not uniformly valid JSON |
| Equipment quantities | Speakers 2 in Schedule P versus 4 in Volume 3, PDF 257/303 | Requires procurement clarification |
| Hardware/units | PDF 311 says `10/100 Gbps` and leaves computer power consumption unfinished; PDF 272 gives temperature units for motor current/voltage | Do not silently repair or implement ambiguous units |
| Reporting period | PDF 309 offers yearly resolution while also saying "maximum 90day resolution allowed" | Clarify reporting rules rather than assuming a retention cap |
| Sensor certification | PDF 310 A.20 is unfinished; PDF 311 B.18 gives computer certifications | Do not claim a completed APC-sensor certification list |
| Different parameter inventories | Schedule P/Volume 3, availability table and CAN example overlap but differ, PDF 259/272-273/304/326-329 | Preserve the union and flag missing schema mappings; no single example replaces all requirements |

The following are **not established by the relevant extracted clauses and
communication annex**, and require an Authority/operator/vendor agreement:

- Broker procurement, ownership, hosting, operation and support responsibility.
- Broker DNS/IP, listening port, network/APN/VPN profile, TLS/mTLS requirements,
  certificate trust/renewal, credential provisioning and per-device topic access.
- The final MQTT version, exact application schema, field units/scaling/enums,
  schema versioning, maximum message size and timestamp synchronization method.
- Topic namespacing by vendor/device, subscription permissions and whether any
  broker-to-device commands/configuration are required.
- Retry/backoff, reconnect/session settings, offline storage capacity,
  queue ordering, message expiry and failover behaviour.
- APC upload cadence, cumulative/interval semantics, reset epochs, door-to-sensor
  mapping, trip mapping, occupancy baseline and duplicate/replay reconciliation.
- End-to-end acknowledgement after durable application storage, separate from
  MQTT delivery acknowledgement.
- Sensor-network application protocol, acceptance-test procedures for accuracy/
  power loss, and precise availability measurement.

This reference extracts the tender's proposed MQTT interface. It does not
establish that a particular OBU firmware supports MQTT, that a JT/T 808 upload
is automatically compliant with it, or that a translation layer is approved.
For the repository's separately qualified implementation behaviour, see
[APC requirements and local snapshot support](apc-data.md).

## Appendix A. Corresponding source pages

### A.1 Contract, equipment and operational requirements

| PDF viewer page(s) | Printed page(s) | Extracted subject | Consolidated section(s) |
|---|---|---|---|
| 1 | Cover: Page 1 of 1 | Amendment/date/tender identity | Introduction |
| 116 | 112 | Clause 16.4.7, operator-installed ITMS and Authority control centre | 2.1 |
| 118 | 114 | Clause 16.6.2, regular bus communication | 2.1 |
| 132 | 128 | Clause 19.7, real-time feed and central integration | 2.1 |
| 138 | 134 | Clauses 20.8.1-20.8.2, reports and 90-day raw-data backup | 5 |
| 168 | 164 | Clause 19.7 breach in Operator Default list | 2.1 |
| 224 | 220 | Schedule D, Volume 3/ITS standards | 2.2 |
| 235 | 231 | Maintenance item (m), ITS repair/replacement | 2.2 |
| 240 | 236 | Basic operator control-centre equipment | 2.2 |
| 256 | 252 | Schedule P structure and communication cross-reference | 2, 8 |
| 257 | 253 | Annex 1 equipment, integration and direct central feed | 2.1, 3 |
| 258 | 254 | Annex 2 AIS 140/raw-feed/central integration obligations | 2.1 |
| 259 | 255 | Annex 3 vehicle-health data and 30-second capability | 3.2 |
| 272-273 | 268-269 | Data Unavailability table, fields/units and 98% threshold | 5, 7.3, 8 |
| 275 | 271 | ITS switched-off/non-operation payment consequence | 5 |
| 286 | 282 | Schedule X report list, including ITMS availability | 5 |
| 293 | 289 | Volume 3 standards/applicability context | 2.2 |
| 295-296 | 291-292 | ITS power, ancillary battery and multiplexed wiring | 2.2 |
| 302-303 | 298-299 | Item 23, ITS equipment and SCU/CAN integration | 2.2, 3 |
| 304 | 300 | CAN fields, route/PIS updates, APC-SCU and CCTV integration | 2.1, 3 |
| 305 | 301 | CCTV continuation; interoperability guideline reference | 2.1, 3.1, 8 |
| 309 | 305 | Notes XIV-XVI, APC accuracy/reports/integration | 2.1, 4 |
| 310 | 306 | Annexure 1 A, APC sensor/features/retention | 4.1-4.2, 8 |
| 311 | 307 | Annexure 1 B, onboard computing and certifications | 4.3 |

### A.2 Communication annex: complete page-by-page map

| PDF viewer page | Printed page | Extracted subject | Consolidated section(s) |
|---|---|---|---|
| 313 | 309 | Annexure 2 title and contents | 6, 8 |
| 314 | 310 | Proposed MQTT, broker/client architecture and JSON | 2.1, 6.1 |
| 315 | 311 | Packet components and fixed-header diagrams | 6.2 |
| 316 | 312 | Image-only control-type table; DUP/QoS flags | 6.2 |
| 317 | 313 | Image-only fixed-flag table; Remaining Length; CONNECT diagram | 6.2 |
| 318 | 314 | Protocol levels 4/5 and CONNECT flags | 6.2, 8 |
| 319 | 315 | Flags, will/session/keepalive, payload, CONNECT description | 6.2 |
| 320 | 316 | CONNECT field table | 6.2, 8 |
| 321 | 317 | CONNECT JSON; CONNACK description/table begins | 6.2, 8 |
| 322 | 318 | CONNACK JSON and return codes | 6.2 |
| 323 | 319 | PUBLISH and location topic/cadence/table begins | 6.3, 7.2 |
| 324 | 320 | Location packet types and field-table continuation | 7.1-7.2 |
| 325 | 321 | Location JSON; CAN topic/table begins | 6.3, 7.2-7.3, 8 |
| 326 | 322 | CAN table, identity/battery/motion fields | 7.1, 7.3 |
| 327 | 323 | CAN table, charging/health/doors/range fields | 7.3 |
| 328 | 324 | CAN JSON | 7.3, 8 |
| 329 | 325 | CAN JSON continuation; APC topic/table begins | 6.3, 7.3-7.4 |
| 330 | 326 | APC table continuation and JSON | 7.1, 7.4, 8 |
| 331 | 327 | APC JSON closes; route-start topic/table begins | 6.3, 7.4-7.5 |
| 332 | 328 | Route-start destination/completion time | 7.5 |
| 333 | 329 | Route-start JSON; route-end topic/table begins | 6.3, 7.5 |
| 334 | 330 | Route-end table and JSON | 7.1, 7.5, 8 |
| 335 | 331 | Route-end JSON closes; health topic/table begins | 6.3, 7.5-7.6 |
| 336 | 332 | Health configuration/storage/display/camera/I/O fields | 7.6 |
| 337 | 333 | Health JSON | 7.6 |
| 338 | 334 | PUBACK and PINGREQ description/table | 6.3, 8 |
| 339 | 335 | PINGREQ example, PINGRESP and DISCONNECT description | 6.3 |
| 340 | 336 | DISCONNECT example/table | 6.3 |

PDF 312 / printed 308 is a blank separator and adds no requirement.
The CAN/APC/route examples cross page boundaries; the map intentionally retains
their short closing continuations rather than assigning a page to only one topic.

## Appendix B. Reproducing the extraction

The source was read locally with **PyMuPDF 1.28.0**, using one-based PDF page
numbers converted to zero-based indices for `Document[n - 1]`.
Text was inspected using both `page.get_text()` and
`page.get_text(sort=True)`. Pages 310 and 315-318 were also rendered with
`get_pixmap(matrix=pymupdf.Matrix(1.3, 1.3))` and inspected to check the
unfinished APC certification line and image-only protocol diagrams/tables.
No OCR-generated values or uninspected image contents are asserted.

With PyMuPDF available, this PowerShell command verifies the source identity
and prints the pages used for this consolidation. It does not modify the PDF:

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

The command reproduces the source text, not the editorial deduplication.
Images must still be inspected for the diagrams listed above. External
standards and subsequent amendments were not used to repair this source.
