#include "mve_ble.h"

#include <string.h>

static void put16(uint8_t *p, uint16_t v) { p[0] = (uint8_t)v; p[1] = (uint8_t)(v >> 8); }
static void put32(uint8_t *p, uint32_t v) {
    p[0] = (uint8_t)v; p[1] = (uint8_t)(v >> 8); p[2] = (uint8_t)(v >> 16); p[3] = (uint8_t)(v >> 24);
}
static uint16_t get16(const uint8_t *p) { return (uint16_t)(p[0] | ((uint16_t)p[1] << 8)); }
static uint32_t get32(const uint8_t *p) {
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}

uint16_t mve_crc16_ccitt(const uint8_t *data, size_t len, uint16_t crc) {
    for (size_t i = 0; i < len; i++) {
        crc ^= (uint16_t)data[i] << 8;
        for (int b = 0; b < 8; b++) {
            crc = (crc & 0x8000) ? (uint16_t)((crc << 1) ^ 0x1021) : (uint16_t)(crc << 1);
        }
    }
    return crc;
}

uint32_t mve_crc32_update(uint32_t crc, const uint8_t *data, size_t len) {
    crc = ~crc;
    for (size_t i = 0; i < len; i++) {
        crc ^= data[i];
        for (int b = 0; b < 8; b++) {
            crc = (crc & 1u) ? (crc >> 1) ^ 0xEDB88320u : (crc >> 1);
        }
    }
    return ~crc;
}

static int type_known(uint8_t t) { return t >= MVE_PT_DATA && t <= MVE_PT_CONTROL; }

int mve_packet_encode(const mve_packet_t *p, uint8_t *out, size_t cap) {
    if (p->payload_len > MVE_MAX_PAYLOAD) return MVE_ERR_PAYLOAD_TOO_LARGE;
    size_t total = (size_t)MVE_HEADER_SIZE + p->payload_len + MVE_TRAILER_SIZE;
    if (cap < total) return MVE_ERR_BUFFER_TOO_SMALL;
    out[0] = MVE_MAGIC;
    out[1] = p->version;
    out[2] = p->type;
    out[3] = p->flags;
    out[4] = p->node_id;
    out[5] = p->stream_id;
    out[6] = p->layer;
    out[7] = p->session_id;
    put16(out + 8, p->frame_id);
    put16(out + 10, p->seq);
    put16(out + 12, p->frag_index);
    put16(out + 14, p->frag_count);
    put32(out + 16, p->timestamp_ms);
    put16(out + 20, p->payload_len);
    if (p->payload_len) memmove(out + MVE_HEADER_SIZE, p->payload, p->payload_len);
    uint16_t crc = mve_crc16_ccitt(out, MVE_HEADER_SIZE + p->payload_len, 0xFFFF);
    put16(out + MVE_HEADER_SIZE + p->payload_len, crc);
    return (int)total;
}

int mve_packet_decode(const uint8_t *buf, size_t len, mve_packet_t *p) {
    if (len < MVE_HEADER_SIZE + MVE_TRAILER_SIZE) return MVE_ERR_TOO_SHORT;
    if (buf[0] != MVE_MAGIC) return MVE_ERR_BAD_MAGIC;
    if (buf[1] != MVE_PROTOCOL_VERSION) return MVE_ERR_BAD_VERSION;
    uint16_t plen = get16(buf + 20);
    if (plen > MVE_MAX_PAYLOAD) return MVE_ERR_PAYLOAD_TOO_LARGE;
    if (len != (size_t)MVE_HEADER_SIZE + plen + MVE_TRAILER_SIZE) return MVE_ERR_LENGTH_MISMATCH;
    if (mve_crc16_ccitt(buf, MVE_HEADER_SIZE + plen, 0xFFFF) != get16(buf + MVE_HEADER_SIZE + plen))
        return MVE_ERR_BAD_CRC;
    if (!type_known(buf[2])) return MVE_ERR_BAD_TYPE;
    p->version = buf[1];
    p->type = buf[2];
    p->flags = buf[3];
    p->node_id = buf[4];
    p->stream_id = buf[5];
    p->layer = buf[6];
    p->session_id = buf[7];
    p->frame_id = get16(buf + 8);
    p->seq = get16(buf + 10);
    p->frag_index = get16(buf + 12);
    p->frag_count = get16(buf + 14);
    p->timestamp_ms = get32(buf + 16);
    p->payload_len = plen;
    p->payload = buf + MVE_HEADER_SIZE;
    if (p->frag_count == 0 || p->frag_index >= p->frag_count) return MVE_ERR_BAD_FRAGMENT;
    if (p->type == MVE_PT_NACK && ((plen & 1u) || plen / 2 > MVE_NACK_MAX_ENTRIES))
        return MVE_ERR_BAD_NACK;
    return MVE_OK;
}

void mve_unit_header_encode(const mve_unit_header_t *h, uint8_t out[MVE_UNIT_HEADER_SIZE]) {
    out[0] = h->content_type;
    out[1] = h->unit_flags;
    put16(out + 2, h->ref_frame_id);
    put16(out + 4, h->width);
    put16(out + 6, h->height);
    out[8] = h->param_a;
    out[9] = h->param_b;
    put16(out + 10, 0);
    put32(out + 12, h->body_crc32);
}

int mve_unit_header_decode(const uint8_t *buf, size_t len, mve_unit_header_t *h) {
    if (len < MVE_UNIT_HEADER_SIZE) return MVE_ERR_TOO_SHORT;
    h->content_type = buf[0];
    h->unit_flags = buf[1];
    h->ref_frame_id = get16(buf + 2);
    h->width = get16(buf + 4);
    h->height = get16(buf + 6);
    h->param_a = buf[8];
    h->param_b = buf[9];
    h->body_crc32 = get32(buf + 12);
    return MVE_OK;
}

int mve_payload_for_mtu(uint16_t mtu) {
    if (mtu < MVE_MIN_MTU) return MVE_ERR_MTU_TOO_SMALL;
    int p = (int)mtu - MVE_ATT_OVERHEAD - MVE_HEADER_SIZE - MVE_TRAILER_SIZE;
    return p > MVE_MAX_PAYLOAD ? MVE_MAX_PAYLOAD : p;
}

uint16_t mve_fragment_count(uint32_t unit_len, uint16_t payload_size) {
    if (payload_size == 0) return 0;
    uint32_t n = (unit_len + payload_size - 1u) / payload_size;
    return n > 0xFFFFu ? 0 : (uint16_t)n;
}

const char *mve_status_str(int s) {
    switch (s) {
        case MVE_OK: return "OK";
        case MVE_ERR_TOO_SHORT: return "TOO_SHORT";
        case MVE_ERR_BAD_MAGIC: return "BAD_MAGIC";
        case MVE_ERR_BAD_VERSION: return "BAD_VERSION";
        case MVE_ERR_PAYLOAD_TOO_LARGE: return "PAYLOAD_TOO_LARGE";
        case MVE_ERR_LENGTH_MISMATCH: return "LENGTH_MISMATCH";
        case MVE_ERR_BAD_CRC: return "BAD_CRC";
        case MVE_ERR_BAD_TYPE: return "BAD_TYPE";
        case MVE_ERR_BAD_FRAGMENT: return "BAD_FRAGMENT";
        case MVE_ERR_BUFFER_TOO_SMALL: return "BUFFER_TOO_SMALL";
        case MVE_ERR_BAD_NACK: return "BAD_NACK";
        case MVE_ERR_MTU_TOO_SMALL: return "MTU_TOO_SMALL";
        default: return "UNKNOWN";
    }
}
