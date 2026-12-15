// Host unit test for the firmware TxQueue (no Arduino needed). Built and run by
// tests/cross_language/test_vectors.py::test_firmware_txqueue_host (g++ with -Wall -Wextra -Werror + sanitizers).
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <vector>

#include "dm_config.h"
#include "tx_queue.h"

static int fails = 0;
#define CHECK(c) do { if (!(c)) { std::printf("FAIL line %d: %s\n", __LINE__, #c); fails++; } } while (0)

static uint8_t *unit(uint32_t n, uint8_t seed) {
    uint8_t *p = (uint8_t *)std::malloc(n);
    for (uint32_t i = 0; i < n; i++) p[i] = (uint8_t)(i * 7 + seed);
    return p;
}

int main() {
    TxQueue q;
    q.begin(0x10, 5, 0, 100000, 4);
    uint8_t buf[600];
    // fragmentation + reassembly
    CHECK(q.submit(unit(1000, 1), 1000, 1, 0, MVE_PRIO_HIGH, true, 220, 10));
    std::vector<uint8_t> re;
    int n, frags = 0;
    while ((n = q.next_packet(buf, sizeof buf, 20)) > 0) {
        mve_packet_t p;
        CHECK(mve_packet_decode(buf, (size_t)n, &p) == MVE_OK);
        CHECK(p.frag_index == frags && p.frag_count == 5 && p.frame_id == 1 && p.session_id == 5);
        CHECK((p.flags & MVE_FLAG_KEYFRAME) && (p.flags & MVE_FLAG_PRIORITY_MASK) == MVE_PRIO_HIGH);
        re.insert(re.end(), p.payload, p.payload + p.payload_len);
        frags++;
    }
    CHECK(frags == 5 && re.size() == 1000);
    uint8_t *ref = unit(1000, 1);
    CHECK(std::memcmp(re.data(), ref, 1000) == 0);
    std::free(ref);
    // NACK -> retransmission of exactly the listed fragments
    mve_packet_t nack = {};
    uint8_t list[4] = {1, 0, 3, 0};
    nack.type = MVE_PT_NACK; nack.node_id = 0x10; nack.session_id = 5; nack.frame_id = 1;
    nack.payload = list; nack.payload_len = 4; nack.frag_count = 5;
    q.on_control(nack, 30);
    int idx[2] = {-1, -1};
    for (int i = 0; i < 2; i++) {
        n = q.next_packet(buf, sizeof buf, 31);
        mve_packet_t p; mve_packet_decode(buf, (size_t)n, &p);
        idx[i] = p.frag_index;
        CHECK(p.flags & MVE_FLAG_RETRANSMISSION);
    }
    CHECK(idx[0] == 1 && idx[1] == 3);
    CHECK(q.next_packet(buf, sizeof buf, 32) == 0);
    // NACK for a different session is ignored
    nack.session_id = 6; q.on_control(nack, 33); CHECK(q.next_packet(buf, sizeof buf, 33) == 0);
    // ACK timeout -> probe last fragment
    q.tick(33 + DM_ACK_TIMEOUT_MS + 1);
    n = q.next_packet(buf, sizeof buf, 40);
    { mve_packet_t p; mve_packet_decode(buf, (size_t)n, &p); CHECK(p.frag_index == 4); }
    // ACK frees the object
    mve_packet_t ack = {}; ack.type = MVE_PT_ACK; ack.node_id = 0x10; ack.session_id = 5; ack.frame_id = 1;
    q.on_control(ack, 50);
    CHECK(q.count() == 0 && q.stats.acked == 1);
    // overflow: low-priority newcomer rejected when full of high priority; high evicts low
    for (int i = 0; i < 4; i++) CHECK(q.submit(unit(100, 2), 100, (uint16_t)(10 + i), 0, MVE_PRIO_HIGH, false, 220, 60));
    CHECK(!q.submit(unit(100, 3), 100, 20, 1, MVE_PRIO_LOW, false, 220, 61));
    CHECK(q.stats.rejected_new == 1 && q.count() == 4);
    CHECK(q.submit(unit(100, 4), 100, 21, 0, MVE_PRIO_CRITICAL, false, 220, 62));
    CHECK(q.count() == 4 && q.stats.dropped_overflow == 1);
    // TTL expiry
    q.tick(62 + DM_OBJECT_TTL_MS + 1);
    CHECK(q.count() == 0 && q.stats.dropped_expired == 4);
    // refit after MTU change
    CHECK(q.submit(unit(1000, 5), 1000, 30, 0, MVE_PRIO_HIGH, false, 37, 70));
    q.refit(220);
    n = q.next_packet(buf, sizeof buf, 71);
    { mve_packet_t p; mve_packet_decode(buf, (size_t)n, &p); CHECK(p.frag_count == 5); }
    q.clear();
    CHECK(q.count() == 0);
    std::printf("firmware TxQueue host test: %s\n", fails ? "FAILED" : "all checks passed");
    return fails ? 1 : 0;
}
