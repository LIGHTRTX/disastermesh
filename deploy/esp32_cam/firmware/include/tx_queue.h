/* Reliable, priority-ordered transmit queue (mirrors dmesh_core.link.ReliableSender). */
#ifndef TX_QUEUE_H
#define TX_QUEUE_H

#include <stddef.h>
#include <stdint.h>

#include "mve_ble.h"

#define TXQ_MAX_RETX 64

struct TxObject {
    bool used;
    uint8_t *data;      /* encoded unit (header + body), heap/PSRAM */
    uint32_t len;
    uint16_t frame_id;
    uint8_t layer;
    uint8_t priority;
    uint8_t flags;      /* keyframe etc. */
    uint32_t timestamp_ms;
    uint32_t created_ms;
    uint16_t payload_size; /* fixed at submit time (MTU at that moment) */
    uint16_t frag_count;
    uint16_t next_frag;
    uint32_t sent_complete_ms; /* 0 = not fully sent */
    uint8_t retries;
    uint16_t retx[TXQ_MAX_RETX];
    uint8_t retx_head, retx_len;
};

struct TxStats {
    uint32_t sent_packets, sent_bytes, retransmitted, acked, dropped_overflow, dropped_expired,
        dropped_retries, rejected_new;
};

class TxQueue {
public:
    void begin(uint8_t node_id, uint8_t session_id, uint8_t stream_id, uint32_t max_bytes, uint8_t max_objects);
    /* Takes ownership of data (freed with free()). Returns false if rejected (data freed). */
    bool submit(uint8_t *data, uint32_t len, uint16_t frame_id, uint8_t layer, uint8_t priority, bool keyframe,
                uint16_t payload_size, uint32_t now_ms);
    /* Writes the next packet into out; returns length or 0 if nothing to send. */
    int next_packet(uint8_t *out, size_t cap, uint32_t now_ms);
    void on_control(const mve_packet_t &p, uint32_t now_ms);
    void tick(uint32_t now_ms);
    void reset_link(); /* peer disconnected: resend un-ACKed objects from the start */
    /* MTU changed: re-fragment objects that have not started transmitting. */
    void refit(uint16_t payload_size);
    void clear(); /* free every object */
    uint8_t count() const;
    uint32_t bytes() const;
    bool nearly_full() const;
    uint16_t next_seq() { return seq_++; }
    TxStats stats{};
    uint32_t last_nack_ms = 0;

private:
    TxObject objs_[16];
    uint8_t max_objects_ = 8;
    uint32_t max_bytes_ = 0;
    uint8_t node_ = 0, session_ = 0, stream_ = 0;
    uint16_t seq_ = 0;
    TxObject *find(uint16_t frame_id, uint8_t layer);
    TxObject *lowest();
    void drop(TxObject *o);
    int build(TxObject *o, uint16_t idx, bool retx, uint8_t *out, size_t cap);
};

#endif
