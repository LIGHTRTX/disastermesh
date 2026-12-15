
import pytest

from dmesh_core import constants as C
from dmesh_core.packet import (Packet, ProtocolError, StatusRecord, TelemetryRecord, Unit, crc16_ccitt, crc32,
                               decode_control, decode_nack_list, decode_packet, decode_unit, encode_control,
                               encode_nack_list, payload_size_for_mtu, safe_inflate)


def test_crc_check_values():
    assert crc16_ccitt(b"123456789") == 0x29B1  # CRC-16/CCITT-FALSE check value
    assert crc32(b"123456789") == 0xCBF43926    # CRC-32/ISO-HDLC check value


def test_roundtrip_all_fields():
    p = Packet(type=C.PT_DATA, node_id=1, stream_id=2, layer=3, session_id=4, frame_id=65535, seq=7,
               frag_index=5, frag_count=6, timestamp_ms=0xFFFFFFFF, flags=C.PRIO_CRITICAL | C.FLAG_KEYFRAME,
               payload=b"xyz")
    raw = p.encode()
    assert len(raw) == C.HEADER_SIZE + 3 + C.TRAILER_SIZE
    assert raw[0] == C.MAGIC and raw[1] == 1
    q = decode_packet(raw)
    assert (q.frame_id, q.frag_index, q.frag_count, q.timestamp_ms, q.payload) == (65535, 5, 6, 0xFFFFFFFF, b"xyz")
    assert q.priority == C.PRIO_CRITICAL and q.is_keyframe
    assert q.object_key == (1, 4, 2, 65535, 3)


def test_little_endian_layout():
    raw = Packet(type=C.PT_DATA, frame_id=0x0102, seq=0x0304, frag_count=1, timestamp_ms=0x05060708).encode()
    assert raw[8:10] == b"\x02\x01" and raw[10:12] == b"\x04\x03" and raw[16:20] == b"\x08\x07\x06\x05"


@pytest.mark.parametrize("field,val", [("frame_id", 70000), ("node_id", 256), ("seq", -1), ("timestamp_ms", 2 ** 32)])
def test_field_range_rejected(field, val):
    with pytest.raises(ProtocolError):
        Packet(type=C.PT_DATA, **{field: val}).encode()


def test_payload_limit():
    Packet(type=C.PT_DATA, payload=b"a" * C.MAX_PAYLOAD).encode()
    with pytest.raises(ProtocolError) as e:
        Packet(type=C.PT_DATA, payload=b"a" * (C.MAX_PAYLOAD + 1)).encode()
    assert e.value.code == "PAYLOAD_TOO_LARGE"


def test_every_single_bitflip_detected():
    raw = bytearray(Packet(type=C.PT_DATA, frag_count=1, payload=bytes(range(40))).encode())
    for i in range(len(raw)):
        for b in range(8):
            bad = bytearray(raw)
            bad[i] ^= 1 << b
            with pytest.raises(ProtocolError):
                decode_packet(bytes(bad))


def test_mtu_payload():
    assert payload_size_for_mtu(247) == 220
    assert payload_size_for_mtu(64) == 37
    assert payload_size_for_mtu(517) == C.MAX_PAYLOAD
    with pytest.raises(ProtocolError):
        payload_size_for_mtu(23)


def test_unit_roundtrip_and_crc():
    u = Unit(C.CT_JPEG, b"\xff\xd8abc", ref_frame_id=9, width=320, height=240, param_a=12)
    raw = u.encode()
    v = decode_unit(raw)
    assert (v.content_type, v.body, v.width, v.height, v.param_a) == (C.CT_JPEG, b"\xff\xd8abc", 320, 240, 12)
    bad = bytearray(raw)
    bad[-1] ^= 1
    with pytest.raises(ProtocolError) as e:
        decode_unit(bytes(bad))
    assert e.value.code == "UNIT_BAD_CRC"
    bad = bytearray(raw)
    bad[0] = 0xEE
    with pytest.raises(ProtocolError):
        decode_unit(bytes(bad))


def test_records():
    t = TelemetryRecord(1, 0, 5, 1000, (1, -2, 1000), (-32768, 0, 32767), 2500)
    assert TelemetryRecord.decode(t.encode()) == t
    assert "not a position" in t.to_dict()["note"]
    s = StatusRecord(1, 2, 3, 4, 5, 0x5640, 12, 0, 1000)
    assert StatusRecord.decode(s.encode()) == s and len(s.encode()) == 28
    assert decode_control(encode_control(C.CTRL_HELLO_MTU, 247)) == (C.CTRL_HELLO_MTU, 247)
    assert decode_nack_list(encode_nack_list([5, 1, 1, 3])) == [1, 3, 5]
    assert len(decode_nack_list(encode_nack_list(list(range(500))))) == C.NACK_MAX_ENTRIES


def test_safe_inflate_bounds():
    import zlib
    bomb = zlib.compress(b"\0" * 10_000_000)
    with pytest.raises(ProtocolError):
        safe_inflate(bomb, 1000)
    with pytest.raises(ProtocolError):
        safe_inflate(zlib.compress(b"hello")[:-3], 1000)
    assert safe_inflate(zlib.compress(b"hello"), 10) == b"hello"
