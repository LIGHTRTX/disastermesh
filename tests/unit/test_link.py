import pytest

from dmesh_core import constants as C
from dmesh_core.link import (Reassembler, ReassemblerConfig, ReliableSender, SenderConfig, SeqWindow,
                             control_packet, fit_to_mtu, fragment_unit)
from dmesh_core.packet import Packet, ProtocolError, decode_nack_list, decode_packet, encode_nack_list


def frags(data=b"x" * 1000, ps=220, frame=1, prio=2, layer=0):
    return fragment_unit(data, payload_size=ps, node_id=1, session_id=2, stream_id=0, frame_id=frame,
                         layer=layer, priority=prio)


def test_fragment_count_and_content():
    data = bytes(range(256)) * 4
    ps = frags(data)
    assert len(ps) == 5 and b"".join(p.payload for p in ps) == data
    assert all(p.frag_count == 5 for p in ps)
    with pytest.raises(ProtocolError):
        fragment_unit(b"", payload_size=10, node_id=1, session_id=1, stream_id=0, frame_id=0, layer=0, priority=0)


def test_reassembly_any_order_with_duplicates():
    data = bytes(range(200)) * 7
    ps = frags(data, ps=100)
    r = Reassembler()
    order = list(reversed(ps)) + ps[:3]
    kinds = [r.add(p, 0.0).kind for p in order]
    assert kinds.count("complete") == 1
    assert kinds[-3:] == ["duplicate_complete"] * 3


def test_frag_count_mismatch_rejected():
    r = Reassembler()
    a = frags(b"a" * 500, ps=100)
    b = frags(b"b" * 300, ps=100)
    r.add(a[0], 0)
    assert r.add(b[1], 0).reason == "FRAG_COUNT_MISMATCH"


def test_nack_then_expiry():
    r = Reassembler(ReassemblerConfig(nack_timeout_s=0.1, max_nack_rounds=2, expiry_s=5))
    ps = frags(ps=100)
    for p in ps[::2]:
        r.add(p, 0.0)
    nacks, _ = r.tick(0.2)
    assert len(nacks) == 1 and decode_nack_list(nacks[0].payload) == [1, 3, 5, 7, 9]
    r.tick(0.4)
    _, expired = r.tick(1.0)
    assert expired and not r.partials


def test_partial_eviction_lowest_priority():
    r = Reassembler(ReassemblerConfig(max_partials=2))
    r.add(frags(frame=1, prio=0)[0], 0)
    r.add(frags(frame=2, prio=3)[0], 1)
    r.add(frags(frame=3, prio=2)[0], 2)
    assert {k[3] for k in r.partials} == {2, 3}


def test_forget_allows_retransmitted_copy():
    r = Reassembler()
    ps = frags(ps=400)
    for p in ps:
        r.add(p, 0)
    r.forget(ps[0].object_key)
    assert r.add(ps[0], 0).kind == "partial"


def test_sender_priority_ack_nack_probe_ttl():
    s = ReliableSender(SenderConfig(ack_timeout_s=1.0, max_retries=1, default_ttl_s=10))
    s.submit(frags(frame=1, prio=0), priority=0, now=0)
    s.submit(frags(frame=2, prio=3), priority=3, now=0)
    first = decode_packet(s.next_packet(0))
    assert first.frame_id == 2  # higher priority first
    while s.next_packet(0):
        pass
    key2 = (1, 2, 0, 2, 0)
    s.on_control(control_packet(C.PT_NACK, key2, encode_nack_list([2])), 0.5)
    p = decode_packet(s.next_packet(0.5))
    assert p.frame_id == 2 and p.frag_index == 2 and p.flags & C.FLAG_RETRANSMISSION
    s.on_control(control_packet(C.PT_ACK, key2), 0.6)
    assert key2 not in s.objects
    s.tick(2.0)  # frame 1 un-ACKed -> probe of last fragment
    p = decode_packet(s.next_packet(2.0))
    assert p.frame_id == 1 and p.frag_index == p.frag_count - 1
    s.tick(3.5)
    assert not s.objects and s.stats["dropped_retries"] == 1


def test_sender_bounded_overflow():
    s = ReliableSender(SenderConfig(max_objects=2))
    assert s.submit(frags(frame=1, prio=2), priority=2, now=0)
    assert s.submit(frags(frame=2, prio=2), priority=2, now=1)
    assert not s.submit(frags(frame=3, prio=0), priority=0, now=2)  # less important: rejected
    assert s.submit(frags(frame=4, prio=3), priority=3, now=3)      # evicts oldest of lowest prio
    assert {k[3] for k in s.objects} == {2, 4}


def test_seq_window_wrap_and_dup():
    w = SeqWindow(size=8)
    for s in [65534, 65535, 0, 1]:
        assert w.check(s)
    assert not w.check(0)
    assert w.gaps == 0
    w.check(5)
    assert w.gaps == 3


def test_fit_to_mtu_trims_nack():
    raw = control_packet(C.PT_NACK, (1, 1, 0, 1, 0), encode_nack_list(list(range(64)))).encode()
    fitted = fit_to_mtu(raw, 64)
    assert len(fitted) <= 61 and decode_packet(fitted).type == C.PT_NACK
    big = Packet(type=C.PT_DATA, payload=b"x" * 100).encode()
    with pytest.raises(ProtocolError):
        fit_to_mtu(big, 64)
