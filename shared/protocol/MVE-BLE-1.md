# MVE-BLE/1 — DisasterMesh visual and telemetry transport over BLE

Status: **normative** for protocol version 1. Constants live in
[`mve_ble_v1.json`](mve_ble_v1.json) (single source of truth). Generated from it:
`shared/c/mve_ble_constants.h`, `shared/python/dmesh_core/constants.py`
(`python tools/protocol_validator/gen_constants.py`; CI fails if they drift).
Reference implementations: `shared/c/mve_ble.c` (firmware) and
`shared/python/dmesh_core/packet.py` (Pi, laptop, simulator). Byte-exactness between
them is enforced by `shared/test_vectors/` (Python generates, C harness verifies).

## 1. Topology and roles

```
ESP32-CAM (GATT server, peripheral)  <--  Raspberry Pi (central)          hop 1
Raspberry Pi (GATT server, peripheral) <-- Windows laptop (central)       hop 2
```
This is **application-level store-and-forward over two point-to-point BLE links**. It is
not Bluetooth Mesh. Reliability is hop-by-hop: each receiver ACKs what it has completely
received and stored; the next hop re-fragments for its own MTU.

## 2. GATT service

| Item | UUID | Properties | Direction |
|---|---|---|---|
| Service | `d15a0001-7e57-4b1e-9a3d-6d76652d626c` | primary | |
| DATA | `d15a0002-7e57-4b1e-9a3d-6d76652d626c` | notify | server → client: DATA, TELEMETRY, STATUS packets |
| CONTROL | `d15a0003-7e57-4b1e-9a3d-6d76652d626c` | write, write-without-response | client → server: ACK, NACK, KEYFRAME_REQUEST, CONTROL |
| STATUS | `d15a0004-7e57-4b1e-9a3d-6d76652d626c` | read | camera: firmware string; gateway: compact JSON health |

Advertising carries the 128-bit service UUID (name in the scan response; the gateway uses
the adapter alias). Camera names start `DMESH-CAM`, gateway `DMESH-GW`.

**MTU.** Preferred ATT MTU 247 (payload 220). Minimum supported MTU is 64; below that the
link must not carry the protocol (the 23-byte default MTU would leave no room). One
packet = one ATT notification/write: `packet_len <= MTU - 3`.
Packet payload for a link: `min(MTU - 3 - 24, 485)`. The laptop reports its negotiated MTU
to the gateway with `CONTROL{HELLO_MTU, mtu}` because a BlueZ GATT server is not reliably told.

## 3. Packet format (all multi-byte fields little-endian)

| Offset | Size | Field | Notes |
|---|---|---|---|
| 0 | 1 | magic | `0xD7` |
| 1 | 1 | version | `1`; anything else → reject `BAD_VERSION` |
| 2 | 1 | type | see §4 |
| 3 | 1 | flags | bits 0-1 priority, bit 2 keyframe, bit 3 retransmission, bit 4 ack-requested |
| 4 | 1 | node_id | originating node (camera 0x10.., telemetry 0x30..) |
| 5 | 1 | stream_id | camera stream; 0xFE = telemetry, 0xFD = forwarded status |
| 6 | 1 | layer | 0 = full/base, 1..n = refinement layer |
| 7 | 1 | session_id | random per sender boot (1..255); separates objects across reboots |
| 8 | 2 | frame_id | object id within (node, session, stream); wraps at 65536 |
| 10 | 2 | seq | per-link packet counter (duplicate detection, gap statistics); wraps |
| 12 | 2 | frag_index | 0..frag_count-1 |
| 14 | 2 | frag_count | ≥ 1 |
| 16 | 4 | timestamp_ms | sender clock at capture (camera `millis()`) |
| 20 | 2 | payload_len | ≤ 485 |
| 22 | n | payload | |
| 22+n | 2 | crc16 | CRC-16/CCITT-FALSE (poly 0x1021, init 0xFFFF) over bytes 0..22+n-1 |

Receivers validate, in order: length ≥ 24, magic, version, payload_len ≤ 485, total length
== 24 + payload_len, CRC, known type, `frag_count ≥ 1 && frag_index < frag_count`, NACK
payload even and ≤ 64 entries. Error codes (same names in C and Python): `TOO_SHORT`,
`BAD_MAGIC`, `BAD_VERSION`, `PAYLOAD_TOO_LARGE`, `LENGTH_MISMATCH`, `BAD_CRC`, `BAD_TYPE`,
`BAD_FRAGMENT`, `BAD_NACK`. Invalid packets are counted and dropped; they never crash a node.

**Object key** = `(node_id, session_id, stream_id, frame_id, layer)`. All fragments of an object
share it. A refinement (layer ≥ 1) has the same frame_id as its base, so keys differ by layer.

## 4. Packet types

| Type | Value | Payload |
|---|---|---|
| DATA | 1 | fragment `frag_index` of a unit (§5) |
| ACK | 2 | empty; header names the object; `frag_count` echoes the object's count |
| NACK | 3 | `u16[]` missing fragment indices (≤ 64 per packet; trimmed to fit the MTU) |
| TELEMETRY | 4 | 24-byte telemetry record (§8); single packet; ACKed |
| STATUS | 5 | 28-byte status record (§8); not ACKed |
| KEYFRAME_REQUEST | 6 | empty; frame_id = last good reference; relayed by the gateway to the camera |
| CONTROL | 7 | `u8 op, u16 value`: 1 SET_JPEG_QUALITY, 2 SET_FRAME_INTERVAL_MS, 3 SET_MODE, 4 HELLO_MTU |

## 5. Units (reassembled objects)

A unit is the concatenation of all fragment payloads, ≤ 262144 bytes:

| Offset | Size | Field |
|---|---|---|
| 0 | 1 | content_type |
| 1 | 1 | unit_flags (bit0 deflate, bit1 keyframe) |
| 2 | 2 | ref_frame_id (own frame id; or reference / base frame id) |
| 4 | 2 | width |
| 6 | 2 | height |
| 8 | 1 | param_a |
| 9 | 1 | param_b |
| 10 | 2 | reserved = 0 |
| 12 | 4 | body_crc32 (CRC-32/ISO-HDLC of body) |
| 16 | … | body |

A unit whose CRC-32 fails is **not ACKed** (the sender retransmits) and is never displayed.

| content_type | Value | param_a / param_b | Body |
|---|---|---|---|
| JPEG | 1 | camera quality / – | JPEG bytes exactly as captured |
| BITPLANE_BASE | 2 | k (MSB bits) / channels | `pack_k(sample >> (8-k))` over HWC samples |
| BITPLANE_REFINE | 3 | k / channels | `u32 crc32(base body)` + `pack_{8-k}(sample & mask)` |
| MVE_LATENT | 4 | block / channels | see `latent.py` (model id, k, scales, deflated int8 latents) |
| TEMPORAL_KEY | 5 | q / channels | deflate(`frame // q`) |
| TEMPORAL_DELTA | 6 | q / channels | `u32 ref_crc, u8 block, u8 search, u8 q, u8 c, u16 nbx, u16 nby` + deflate(modes, mvs, int16 residuals) |
| RAW_GRAY8 | 7 | – | width×height bytes |

**Bit packing.** Values are written MSB-first into a continuous bitstream; the last byte is
zero-padded. `len = ceil(count * nbits / 8)`. (C: `mve_bitpack_*`; Python: `pack_bits`.)

**Refinement association.** A refinement is applied only if all hold: packet frame_id ==
unit ref_frame_id == base frame_id; same (node, session, stream); identical width, height, k,
channels; the leading CRC-32 equals the CRC-32 of the stored base body. Otherwise it is
rejected (`REFINE_*` errors) and the base stays labelled partial.
Exact reconstruction: `pixel = (base << (8-k)) | refinement`.

**Temporal references.** A delta names its reference frame (`ref_frame_id`) and carries the
CRC-32 of the reference *reconstruction*. If the decoder lacks that reference or the CRC
differs, it does not display the frame, invalidates the stream's references and sends
KEYFRAME_REQUEST (rate-limited 1/s). Encoders predict from their own decoder-side
reconstruction (closed loop), so encoder and decoder stay identical; keyframes every GOP.

## 6. Reliability

- **Sender** keeps each object until ACKed, expired (TTL) or evicted; retransmits NACKed
  fragments first (highest priority first); after `ack_timeout` without ACK it re-sends the
  **last fragment as a probe** (receiver re-ACKs a completed object or NACKs what it lacks),
  up to `max_retries`.
- **Receiver** keeps partial objects bounded (max partials, evict lowest priority/oldest),
  NACKs missing fragments after an idle timeout (max rounds), expires partials after
  `expiry_s`, rejects inconsistent `frag_count`, remembers recently completed keys and
  re-ACKs duplicates. A key whose unit failed validation is forgotten so an intact
  retransmission is accepted.
- **Duplicates**: per-link `seq` window (512) drops link-level duplicates; fragment-level
  deduplication handles retransmissions. Windows reset on reconnect.
- **Priority**: CRITICAL 3 > HIGH 2 (JPEG/base) > NORMAL 1 (telemetry, deltas) > LOW 0 (refinement).
- **Overflow**: bounded queues everywhere; a newcomer less important than everything queued is
  rejected; otherwise the lowest-priority **oldest** object is evicted. Every drop is counted.
- **Gateway store**: SQLite-persisted, per-priority TTL (default 60/300/900/3600 s).
- **Adaptation** (camera): NACK ⇒ double inter-packet delay (max 50 ms); clean ACKs ⇒ −250 µs;
  queue ≥ 75 % ⇒ skip capture and raise JPEG quality number (lower quality) up to a limit.

## 7. Security properties (honest)

Implemented: strict length/bounds/CRC validation, decompression-bomb limits, bounded
memory, duplicate/replay suppression within the seq window and completed-key memory,
session ids, device identity fields, safe parsing of all untrusted input.
**Not implemented:** cryptographic authentication or encryption at the application layer;
BLE pairing/bonding is not configured. CRCs detect corruption, not tampering. Any nearby BLE
device could connect and inject well-formed packets. See KNOWN_LIMITATIONS.md.

## 8. Records

Telemetry (24 bytes): `u8 source(1=MPU6050/Arduino), u8 status, u16 seq, u32 sensor_ms,
i16 ax, ay, az (milli-g), i16 gx, gy, gz (centi-°/s), i16 temp (centi-°C), u16 reserved`.
Status bits: 1 SENSOR_NOT_FOUND, 2 I2C_ERROR, 4 NOT_CALIBRATED, 8 SATURATED.

Status (28 bytes): `u32 uptime_s, u32 free_heap, u32 free_psram, u32 tx_bytes_per_s,
u16 queue_objects, u16 sensor_pid, u8 jpeg_quality, u8 mode, u16 frame_interval_ms, u32 reserved`.

## 9. Arduino serial line protocol (DMT/1)

ASCII lines at 115200 baud: `$<SENTENCE>,1,<fields...>*<CRC16 hex>\n`, CRC-16/CCITT-FALSE over
the characters between `$` and `*`. Sentences: `DMB` (fw, who_am_i, status), `DMC` (samples,
6 raw offsets), `DMT` (seq, ms, ax, ay, az [mg], gx, gy, gz [c°/s], temp [c°C], status),
`DME` (code). Lines without `$` are debug text; junk before `$` is skipped (resync).

## 10. Versioning

A receiver rejects any packet whose version ≠ its own. Changes to the header layout or
semantics require version 2; new content types / control ops may be added in version 1 only
if older receivers reject them safely (unknown content type ⇒ unit rejected, not ACKed).
