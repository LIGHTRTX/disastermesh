#include "dm_telemetry.h"

#include <stdio.h>
#include <string.h>

uint16_t dm_crc16(const char *s, size_t n) {
    uint16_t crc = 0xFFFF;
    for (size_t i = 0; i < n; i++) {
        crc ^= (uint16_t)((uint8_t)s[i]) << 8;
        for (uint8_t b = 0; b < 8; b++) {
            crc = (crc & 0x8000) ? (uint16_t)((crc << 1) ^ 0x1021) : (uint16_t)(crc << 1);
        }
    }
    return crc;
}

/* body is written at out+1; we prepend '$' and append "*XXXX\n". */
static size_t finish(char *out, size_t cap, int body_len) {
    if (body_len <= 0 || (size_t)body_len + 8 > cap) return 0; /* $ + body + *XXXX\n + NUL */
    uint16_t crc = dm_crc16(out + 1, (size_t)body_len);
    out[0] = '$';
    int n = snprintf(out + 1 + body_len, cap - 1 - (size_t)body_len, "*%04X\n", (unsigned int)crc);
    if (n != 6) return 0;
    return (size_t)body_len + 7;
}

size_t dm_format_sample(char *out, size_t cap, uint16_t seq, uint32_t ms, const int16_t a[3],
                        const int16_t g[3], int16_t t, uint8_t status) {
    if (cap < 8) return 0;
    int n = snprintf(out + 1, cap - 1, "DMT,1,%lu,%lu,%ld,%ld,%ld,%ld,%ld,%ld,%ld,%u",
                     (unsigned long)seq, (unsigned long)ms, (long)a[0], (long)a[1], (long)a[2],
                     (long)g[0], (long)g[1], (long)g[2], (long)t, (unsigned int)status);
    if (n < 0 || (size_t)n >= cap - 1) return 0;
    return finish(out, cap, n);
}

size_t dm_format_boot(char *out, size_t cap, uint16_t fw, uint8_t who, uint8_t status) {
    if (cap < 8) return 0;
    int n = snprintf(out + 1, cap - 1, "DMB,1,%lu,%u,%u", (unsigned long)fw, (unsigned int)who,
                     (unsigned int)status);
    if (n < 0 || (size_t)n >= cap - 1) return 0;
    return finish(out, cap, n);
}

size_t dm_format_calibration(char *out, size_t cap, uint16_t samples, const int16_t a[3],
                             const int16_t g[3]) {
    if (cap < 8) return 0;
    int n = snprintf(out + 1, cap - 1, "DMC,1,%lu,%ld,%ld,%ld,%ld,%ld,%ld", (unsigned long)samples,
                     (long)a[0], (long)a[1], (long)a[2], (long)g[0], (long)g[1], (long)g[2]);
    if (n < 0 || (size_t)n >= cap - 1) return 0;
    return finish(out, cap, n);
}

size_t dm_format_error(char *out, size_t cap, uint8_t code) {
    if (cap < 8) return 0;
    int n = snprintf(out + 1, cap - 1, "DME,1,%u", (unsigned int)code);
    if (n < 0 || (size_t)n >= cap - 1) return 0;
    return finish(out, cap, n);
}
