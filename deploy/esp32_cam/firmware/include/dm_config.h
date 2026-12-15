/* Firmware configuration. build.sh generates dm_config_generated.h from config.json;
 * the defaults below apply when it is absent (e.g. CI builds). */
#ifndef DM_CONFIG_H
#define DM_CONFIG_H

#if __has_include("dm_config_generated.h")
#include "dm_config_generated.h"
#endif

#ifndef DM_NODE_ID
#define DM_NODE_ID 0x10
#endif
#ifndef DM_STREAM_ID
#define DM_STREAM_ID 0
#endif
#ifndef DM_DEVICE_NAME
#define DM_DEVICE_NAME "DMESH-CAM-10"
#endif
#ifndef DM_FRAME_SIZE
#define DM_FRAME_SIZE FRAMESIZE_QVGA /* 320x240 */
#endif
#ifndef DM_JPEG_QUALITY
#define DM_JPEG_QUALITY 12 /* esp32-camera scale 0..63, lower = better */
#endif
#ifndef DM_JPEG_QUALITY_WORST
#define DM_JPEG_QUALITY_WORST 40 /* adaptive limit under congestion */
#endif
#ifndef DM_FRAME_INTERVAL_MS
#define DM_FRAME_INTERVAL_MS 1000
#endif
#ifndef DM_MODE
#define DM_MODE 0 /* 0 = JPEG, 1 = BITPLANE (MSB base + LSB refinement) */
#endif
#ifndef DM_BASE_BITS
#define DM_BASE_BITS 4
#endif
#ifndef DM_TX_MAX_OBJECTS
#define DM_TX_MAX_OBJECTS 8
#endif
#ifndef DM_TX_MAX_BYTES
#define DM_TX_MAX_BYTES (1536 * 1024) /* in PSRAM; reduced automatically without PSRAM */
#endif
#ifndef DM_ACK_TIMEOUT_MS
#define DM_ACK_TIMEOUT_MS 1500
#endif
#ifndef DM_MAX_RETRIES
#define DM_MAX_RETRIES 4
#endif
#ifndef DM_OBJECT_TTL_MS
#define DM_OBJECT_TTL_MS 30000
#endif
#ifndef DM_TX_DELAY_MIN_US
#define DM_TX_DELAY_MIN_US 1500
#endif
#ifndef DM_TX_DELAY_MAX_US
#define DM_TX_DELAY_MAX_US 50000
#endif
#ifndef DM_STATUS_INTERVAL_MS
#define DM_STATUS_INTERVAL_MS 2000
#endif

#endif
