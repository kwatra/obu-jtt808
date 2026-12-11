# Vendor and tender reference documents

## Chemito protocol and APC API

These operator-supplied documents are reference material, not proof that every
described feature is implemented or supported by an installed OBU's firmware.
APC means automatic passenger counting.

| Document | Repository copy |
|---|---|
| Sample summary of Chemito Backend Protocol Document (1) | [Original PDF](Sample%20summary%20of%20Chemito%20Backend%20Protocol%20Document%20%281%29.pdf), 34 pages |
| 808 Protocol for GPS_CAN_APC (2) | [Original PDF](808%20Protocol%20for%20GPS_CAN_APC%20%282%29.pdf), 68 pages |
| APC API Chemito | [Sanitized DOCX](APC%20API%20Chemito%20%28sanitized%29.docx) |

Both PDFs are unchanged copies of the supplied originals. In the DOCX, the
example username, password and authentication key values have been replaced
with explicit `REDACTED_*` placeholders, including the repeated request key.
The unsanitized DOCX is intentionally not stored in Git. Its other document
text is unchanged. No supplied endpoint or credential was tested.

Vendor examples are not production configuration or credentials to reuse.
For implemented server behavior and limitations, see the
[server reference](../server.md) and [APC guide](../apc-data.md).
