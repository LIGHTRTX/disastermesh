#include "tx_queue.h"

#include "dm_config.h"

#include <stdlib.h>
#include <string.h>

void TxQueue::begin(uint8_t node_id, uint8_t session_id, uint8_t stream_id, uint32_t max_bytes,
                    uint8_t max_objects) {
    node_ = node_id;
    session_ = session_id;
    stream_ = stream_id;
    max_bytes_ = max_bytes;
    max_objects_ = max_objects > 16 ? 16 : max_objects;
    memset(objs_, 0, sizeof objs_);
}

uint8_t TxQueue::count() const {
    uint8_t n = 0;
    for (const auto &o : objs_) n += o.used;
    return n;
}

uint32_t TxQueue::bytes() const {
    uint32_t n = 0;
    for (const auto &o : objs_)
        if (o.used) n += o.len;
    return n;
}

bool TxQueue::nearly_full() const {
    return count() + 1 >= max_objects_ || bytes() > (max_bytes_ / 4) * 3;
}

TxObject *TxQueue::find(uint16_t frame_id, uint8_t layer) {
    for (auto &o : objs_)
        if (o.used && o.frame_id == frame_id && o.layer == layer) return &o;
    return nullptr;
}

TxObject *TxQueue::lowest() {
    TxObject *v = nullptr;
    for (auto &o : objs_) {
        if (!o.used) continue;
        if (!v || o.priority < v->priority || (o.priority == v->priority && o.created_ms < v->created_ms)) v = &o;
    }
    return v;
}

void TxQueue::drop(TxObject *o) {
    free(o->data);
    memset(o, 0, sizeof *o);
}

bool TxQueue::submit(uint8_t *data, uint32_t len, uint16_t frame_id, uint8_t layer, uint8_t priority,
                     bool keyframe, uint16_t payload_size, uint32_t now_ms) {
    uint16_t frags = mve_fragment_count(len, payload_size);
    if (!data || !len || frags == 0) {
        free(data);
        return false;
    }
    while (count() >= max_objects_ || bytes() + len > max_bytes_) {
        TxObject *v = lowest();
        if (!v || v->priority > priority) {
            stats.rejected_new++;
            free(data);
            return false;
        }
        drop(v);
        stats.dropped_overflow++;
    }
    for (auto &o : objs_) {
        if (o.used) continue;
        o.used = true;
        o.data = data;
        o.len = len;
        o.frame_id = frame_id;
        o.layer = layer;
        o.priority = priority & MVE_FLAG_PRIORITY_MASK;
        o.flags = keyframe ? MVE_FLAG_KEYFRAME : 0;
        o.timestamp_ms = now_ms;
        o.created_ms = now_ms;
        o.payload_size = payload_size;
        o.frag_count = frags;
        return true;
    }
    free(data);
    stats.rejected_new++;
    return false;
}

int TxQueue::build(TxObject *o, uint16_t idx, bool retx, uint8_t *out, size_t cap) {
    mve_packet_t p;
    memset(&p, 0, sizeof p);
    p.version = MVE_PROTOCOL_VERSION;
    p.type = MVE_PT_DATA;
    p.flags = (uint8_t)(o->priority | o->flags | (retx ? MVE_FLAG_RETRANSMISSION : 0));
    p.node_id = node_;
    p.stream_id = stream_;
    p.layer = o->layer;
    p.session_id = session_;
    p.frame_id = o->frame_id;
    p.seq = seq_++;
    p.frag_index = idx;
    p.frag_count = o->frag_count;
    p.timestamp_ms = o->timestamp_ms;
    uint32_t off = (uint32_t)idx * o->payload_size;
    uint32_t n = o->len - off < o->payload_size ? o->len - off : o->payload_size;
    p.payload_len = (uint16_t)n;
    p.payload = o->data + off;
    int r = mve_packet_encode(&p, out, cap);
    if (r > 0) {
        stats.sent_packets++;
        stats.sent_bytes += (uint32_t)r;
    }
    return r;
}

static bool before(const TxObject &a, const TxObject &b) {
    return a.priority > b.priority || (a.priority == b.priority && a.created_ms < b.created_ms);
}

int TxQueue::next_packet(uint8_t *out, size_t cap, uint32_t now_ms) {
    TxObject *best = nullptr;
    for (auto &o : objs_)  // retransmissions first
        if (o.used && o.retx_len && (!best || before(o, *best))) best = &o;
    if (best) {
        uint16_t idx = best->retx[best->retx_head];
        best->retx_head = (uint8_t)((best->retx_head + 1) % TXQ_MAX_RETX);
        best->retx_len--;
        stats.retransmitted++;
        return build(best, idx, true, out, cap);
    }
    for (auto &o : objs_)
        if (o.used && o.next_frag < o.frag_count && (!best || before(o, *best))) best = &o;
    if (!best) return 0;
    int r = build(best, best->next_frag, false, out, cap);
    if (r > 0 && ++best->next_frag == best->frag_count) best->sent_complete_ms = now_ms ? now_ms : 1;
    return r;
}

void TxQueue::on_control(const mve_packet_t &p, uint32_t now_ms) {
    if (p.node_id != node_ || p.session_id != session_) return;
    TxObject *o = find(p.frame_id, p.layer);
    if (!o) return;
    if (p.type == MVE_PT_ACK) {
        drop(o);
        stats.acked++;
    } else if (p.type == MVE_PT_NACK) {
        last_nack_ms = now_ms;
        for (uint16_t i = 0; i + 1 < p.payload_len; i += 2) {
            uint16_t idx = (uint16_t)(p.payload[i] | (p.payload[i + 1] << 8));
            if (idx >= o->frag_count || o->retx_len >= TXQ_MAX_RETX) continue;
            bool dup = false;
            for (uint8_t k = 0; k < o->retx_len; k++)
                if (o->retx[(o->retx_head + k) % TXQ_MAX_RETX] == idx) dup = true;
            if (dup) continue;
            o->retx[(o->retx_head + o->retx_len) % TXQ_MAX_RETX] = idx;
            o->retx_len++;
        }
        o->sent_complete_ms = now_ms ? now_ms : 1;
    }
}

void TxQueue::tick(uint32_t now_ms) {
    for (auto &o : objs_) {
        if (!o.used) continue;
        if (now_ms - o.created_ms > DM_OBJECT_TTL_MS) {
            drop(&o);
            stats.dropped_expired++;
            continue;
        }
        if (o.sent_complete_ms && !o.retx_len && now_ms - o.sent_complete_ms > DM_ACK_TIMEOUT_MS) {
            if (o.retries >= DM_MAX_RETRIES) {
                drop(&o);
                stats.dropped_retries++;
                continue;
            }
            o.retries++;
            o.retx[(o.retx_head + o.retx_len) % TXQ_MAX_RETX] = (uint16_t)(o.frag_count - 1); /* probe */
            o.retx_len++;
            o.sent_complete_ms = now_ms ? now_ms : 1;
        }
    }
}

void TxQueue::reset_link() {
    for (auto &o : objs_) {
        if (!o.used) continue;
        o.next_frag = 0;
        o.retx_len = 0;
        o.retx_head = 0;
        o.sent_complete_ms = 0;
    }
}

void TxQueue::refit(uint16_t payload_size) {
    for (auto &o : objs_) {
        if (!o.used || o.next_frag != 0 || o.retx_len) continue;
        uint16_t f = mve_fragment_count(o.len, payload_size);
        if (f == 0) continue;
        o.payload_size = payload_size;
        o.frag_count = f;
    }
}

void TxQueue::clear() {
    for (auto &o : objs_)
        if (o.used) drop(&o);
}
