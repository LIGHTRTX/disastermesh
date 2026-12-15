#include "mve_bitplane.h"

size_t mve_bitpack_size(size_t count, uint8_t nbits) { return (count * nbits + 7u) / 8u; }

void mve_bitpack_init(mve_bitpacker_t *bp, uint8_t *out, size_t cap, uint8_t nbits) {
    bp->out = out;
    bp->cap = cap;
    bp->pos = 0;
    bp->acc = 0;
    bp->nacc = 0;
    bp->nbits = nbits;
    bp->overflow = (nbits < 1 || nbits > 8);
}

static void push_value(mve_bitpacker_t *bp, uint8_t v) {
    bp->acc = (bp->acc << bp->nbits) | (uint32_t)(v & ((1u << bp->nbits) - 1u));
    bp->nacc = (uint8_t)(bp->nacc + bp->nbits);
    while (bp->nacc >= 8) {
        bp->nacc = (uint8_t)(bp->nacc - 8);
        if (bp->pos >= bp->cap) {
            bp->overflow = 1;
            return;
        }
        bp->out[bp->pos++] = (uint8_t)(bp->acc >> bp->nacc);
    }
    bp->acc &= (1u << bp->nacc) - 1u;
}

void mve_bitpack_push_msb(mve_bitpacker_t *bp, const uint8_t *s, size_t n) {
    if (bp->overflow) return;
    for (size_t i = 0; i < n; i++) push_value(bp, (uint8_t)(s[i] >> (8 - bp->nbits)));
}

void mve_bitpack_push_lsb(mve_bitpacker_t *bp, const uint8_t *s, size_t n) {
    if (bp->overflow) return;
    for (size_t i = 0; i < n; i++) push_value(bp, s[i]);
}

size_t mve_bitpack_finish(mve_bitpacker_t *bp) {
    if (bp->overflow) return 0;
    if (bp->nacc) {
        if (bp->pos >= bp->cap) {
            bp->overflow = 1;
            return 0;
        }
        bp->out[bp->pos++] = (uint8_t)(bp->acc << (8 - bp->nacc));
        bp->nacc = 0;
        bp->acc = 0;
    }
    return bp->pos;
}
