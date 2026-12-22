/* Which keys type each character. The tables are made by tools/make-keymaps.py. */
#ifndef FARVIEW_KEYMAPS_H
#define FARVIEW_KEYMAPS_H

#include <stddef.h>
#include <stdint.h>

enum { FV_SHIFT = 1, FV_ALTGR = 2 };

typedef struct {
  uint32_t character;
  uint8_t scancode;
  uint8_t modifiers;
  uint8_t dead_scancode; /* an accent key to press before, or 0 */
  uint8_t dead_modifiers;
} fv_stroke;

typedef struct {
  const char *name;
  const fv_stroke *strokes; /* sorted by character */
  size_t count;
} fv_keymap;

extern const fv_keymap fv_keymaps[]; /* the first is the default */
extern const size_t fv_keymap_count;

#endif
