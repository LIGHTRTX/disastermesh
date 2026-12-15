/*
 * DMT/1 serial line formatter shared by the Arduino Uno firmware and host tests.
 * Format: see shared/python/dmesh_core/telemetry.py and shared/protocol/MVE-BLE-1.md §9.
 * AVR-safe: no floats, explicit long casts (int is 16-bit on AVR).
 */
#ifndef DM_TELEMETRY_H
#define DM_TELEMETRY_H

#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define DM_LINE_MAX 160

uint16_t dm_crc16(const char *s, size_t n);

/* Each returns the line length (including trailing '\n') or 0 if it did not fit. */
size_t dm_format_sample(char *out, size_t cap, uint16_t seq, uint32_t ms, const int16_t accel_mg[3],
                        const int16_t gyro_cdps[3], int16_t temp_c100, uint8_t status);
size_t dm_format_boot(char *out, size_t cap, uint16_t fw_version, uint8_t who_am_i, uint8_t status);
size_t dm_format_calibration(char *out, size_t cap, uint16_t samples, const int16_t accel_off[3],
                             const int16_t gyro_off[3]);
size_t dm_format_error(char *out, size_t cap, uint8_t code);

#ifdef __cplusplus
}
#endif

#endif
