/*
 * MVE-BLE/1 C reference implementation (portable C99, no heap allocation).
 * Used by the ESP32-CAM firmware; compiled on the host for cross-language tests.
 * Byte layout is specified in shared/protocol/MVE-BLE-1.md and MUST match
 * shared/python/dmesh_core/packet.py (enforced by shared/test_vectors).
 */
#ifndef MVE_BLE_H
#define MVE_BLE_H

#include <stddef.h>
#include <stdint.h>

#include "mve_ble_constants.h"

#ifdef __cplusplus
extern "C" {
#endif

typedef struct {
    uint8_t version;
    uint8_t type;
    uint8_t flags;
    uint8_t node_id;
    uint8_t stream_id;
    uint8_t layer;
    uint8_t session_id;
    uint16_t frame_id;
    uint16_t seq;
    uint16_t frag_index;
    uint16_t frag_count;
    uint32_t timestamp_ms;
    uint16_t payload_len;
    const uint8_t *payload; /* points into caller's buffer on decode */
} mve_packet_t;

typedef struct {
    uint8_t content_type;
    uint8_t unit_flags;
    uint16_t ref_frame_id;
    uint16_t width;
    uint16_t height;
    uint8_t param_a;
    uint8_t param_b;
    uint32_t body_crc32;
} mve_unit_header_t;

typedef enum {
    MVE_OK = 0,
    MVE_ERR_TOO_SHORT = -1,
    MVE_ERR_BAD_MAGIC = -2,
    MVE_ERR_BAD_VERSION = -3,
    MVE_ERR_PAYLOAD_TOO_LARGE = -4,
    MVE_ERR_LENGTH_MISMATCH = -5,
    MVE_ERR_BAD_CRC = -6,
    MVE_ERR_BAD_TYPE = -7,
    MVE_ERR_BAD_FRAGMENT = -8,
    MVE_ERR_BUFFER_TOO_SMALL = -9,
    MVE_ERR_BAD_NACK = -10,
    MVE_ERR_MTU_TOO_SMALL = -11
} mve_status_t;

uint16_t mve_crc16_ccitt(const uint8_t *data, size_t len, uint16_t crc);
uint32_t mve_crc32_update(uint32_t crc, const uint8_t *data, size_t len); /* start with 0 */

/* Encode packet into out (capacity cap). Returns total length (>0) or negative mve_status_t. */
int mve_packet_encode(const mve_packet_t *p, uint8_t *out, size_t cap);
/* Validate and decode. p->payload points into buf. Returns MVE_OK or negative status. */
int mve_packet_decode(const uint8_t *buf, size_t len, mve_packet_t *p);

/* Encode the 16-byte unit header. */
void mve_unit_header_encode(const mve_unit_header_t *h, uint8_t out[MVE_UNIT_HEADER_SIZE]);
int mve_unit_header_decode(const uint8_t *buf, size_t len, mve_unit_header_t *h);

/* Largest packet payload for a negotiated ATT MTU, or negative status. */
int mve_payload_for_mtu(uint16_t mtu);
/* Number of fragments for a unit of unit_len bytes. */
uint16_t mve_fragment_count(uint32_t unit_len, uint16_t payload_size);

const char *mve_status_str(int status);

#ifdef __cplusplus
}
#endif

#endif /* MVE_BLE_H */
