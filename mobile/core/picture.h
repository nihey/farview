/* Pictures for programs that look at the screen. The phone apps draw it themselves. */
#ifndef FARVIEW_PICTURE_H
#define FARVIEW_PICTURE_H

#include <stdint.h>

#include "farview.h"

typedef struct {
  int left, top, right, bottom; /* right and bottom are the first ones outside */
} fv_area;

/* Brings a part of "picture", the whole screen, up to date, as fv_read does. Returns 1 and the area
 * that was different, 0 if nothing was, since computers send much that did not change, or -1 when
 * out of memory. */
int fv_update(fv_session *session, uint8_t *picture, int stride, int x, int y, int width, int height,
              fv_area *changed);

/* Shrinks a picture of R, G, B, X bytes to to_width x to_height and writes the rows of a PNG file,
 * not yet compressed: for each row the number of its filter, then R, G and B.
 * "to" holds to_height * (1 + 3 * to_width) bytes. Returns 0, or -1 when out of memory. */
int fv_picture(const uint8_t *from, int stride, int width, int height, uint8_t *to, int to_width,
               int to_height);

#endif
