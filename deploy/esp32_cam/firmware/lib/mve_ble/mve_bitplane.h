/* Tightly packed MSB-first bit-plane packing, identical to dmesh_core.bitplane.pack_bits. */
#ifndef MVE_BITPLANE_H
#define MVE_BITPLANE_H

#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/* Bytes needed for count samples of nbits each. */
size_t mve_bitpack_size(size_t count, uint8_t nbits);

/*
 * Streaming packer so large frames can be packed in chunks (e.g. directly into a
 * PSRAM unit buffer). Feed samples with mve_bitpack_push*, then mve_bitpack_finish.
 */
typedef struct {
    uint8_t *out;
    size_t cap;
    size_t pos;
    uint32_t acc;
    uint8_t nacc;
    uint8_t nbits;
    int overflow;
} mve_bitpacker_t;

void mve_bitpack_init(mve_bitpacker_t *bp, uint8_t *out, size_t cap, uint8_t nbits);
/* Push the top `nbits` of each sample (base layer): value = sample >> (8 - nbits). */
void mve_bitpack_push_msb(mve_bitpacker_t *bp, const uint8_t *samples, size_t n);
/* Push the low `nbits` of each sample (refinement layer). */
void mve_bitpack_push_lsb(mve_bitpacker_t *bp, const uint8_t *samples, size_t n);
/* Flush the final partial byte (zero-padded). Returns bytes written, or 0 on overflow. */
size_t mve_bitpack_finish(mve_bitpacker_t *bp);

#ifdef __cplusplus
}
#endif

#endif
