#include "picture.h"

#include <stdlib.h>
#include <string.h>

enum { PIXEL = 4 };
enum { CHANNELS = 3, NO_FILTER = 0, LEFT_FILTER = 1, ABOVE_FILTER = 2 };

/* Adds one row of the picture to "sums", each pixel split between the columns it falls on. */
static void add_row(const uint8_t *row, int width, float *sums, int to_width, float weight) {
  float scale = (float)to_width / (float)width;
  for (int x = 0; x < width; x++) {
    float left = (float)x * scale, right = (float)(x + 1) * scale;
    int column = (int)left;
    if (column >= to_width) column = to_width - 1;
    float border = (float)(column + 1);
    float here = (right > border ? border : right) - left;
    float next = right > border && column + 1 < to_width ? right - border : 0;
    for (int c = 0; c < CHANNELS; c++) {
      float value = (float)row[x * 4 + c] * weight;
      sums[column * CHANNELS + c] += value * here;
      if (next > 0) sums[(column + 1) * CHANNELS + c] += value * next;
    }
  }
}

static uint8_t rounded(float value) {
  return value >= 254.5F ? 255 : (uint8_t)(value + 0.5F);
}

/* Writes the row as differences, which compress better, in the way that makes them smallest. */
static void write_row(const uint8_t *row, const uint8_t *above, int length, uint8_t *to) {
  long left_sum = 0, above_sum = 0;
  for (int i = 0; i < length; i++) {
    uint8_t left = i >= CHANNELS ? row[i - CHANNELS] : 0;
    left_sum += abs((int8_t)(row[i] - left));
    above_sum += abs((int8_t)(row[i] - above[i]));
  }
  int filter = above_sum <= left_sum ? ABOVE_FILTER : LEFT_FILTER;
  *to++ = (uint8_t)filter;
  for (int i = 0; i < length; i++) {
    uint8_t left = i >= CHANNELS ? row[i - CHANNELS] : 0;
    to[i] = (uint8_t)(row[i] - (filter == ABOVE_FILTER ? above[i] : left));
  }
}

int fv_picture(const uint8_t *from, int stride, int width, int height, uint8_t *to, int to_width,
               int to_height) {
  int length = to_width * CHANNELS;
  float *sums = calloc((size_t)length * 2, sizeof(float));
  uint8_t *rows = calloc((size_t)length * 2, 1);
  if (!sums || !rows) {
    free(sums);
    free(rows);
    return -1;
  }
  float *current = sums, *next = sums + length;
  uint8_t *row = rows, *above = rows + length;
  float scale = (float)to_height / (float)height;
  int done = 0;
  for (int y = 0; y < height && done < to_height; y++) {
    float top = (float)y * scale, bottom = (float)(y + 1) * scale;
    float border = (float)(done + 1);
    const uint8_t *pixels = from + (size_t)y * (size_t)stride;
    float here = (bottom > border ? border : bottom) - top;
    if (here > 0) add_row(pixels, width, current, to_width, here);
    if (bottom > border && done + 1 < to_height)
      add_row(pixels, width, next, to_width, bottom - border);
    if (bottom < border && y + 1 < height) continue;

    for (int i = 0; i < length; i++) row[i] = rounded(current[i]);
    write_row(row, above, length, to + (size_t)done * (size_t)(length + 1));
    done++;
    uint8_t *old_row = above;
    above = row;
    row = old_row;
    float *old_sums = current;
    current = next;
    next = old_sums;
    memset(next, 0, (size_t)length * sizeof(float));
  }
  free(sums);
  free(rows);
  return 0;
}

int fv_update(fv_session *session, uint8_t *picture, int stride, int x, int y, int width, int height,
              fv_area *changed) {
  size_t length = (size_t)width * PIXEL;
  uint8_t *now = malloc(length);
  if (!now) return -1;
  fv_area area = {x + width, y + height, x, y};
  for (int row = y; row < y + height; row++) {
    uint8_t *before = picture + (size_t)row * (size_t)stride + (size_t)x * PIXEL;
    fv_read(session, now, (int)length, x, row, width, 1);
    if (memcmp(before, now, length) == 0) continue;

    int first = 0, last = width - 1;
    while (memcmp(before + (size_t)first * PIXEL, now + (size_t)first * PIXEL, PIXEL) == 0) first++;
    while (memcmp(before + (size_t)last * PIXEL, now + (size_t)last * PIXEL, PIXEL) == 0) last--;
    if (x + first < area.left) area.left = x + first;
    if (x + last + 1 > area.right) area.right = x + last + 1;
    if (row < area.top) area.top = row;
    area.bottom = row + 1;
    memcpy(before, now, length);
  }
  free(now);
  *changed = area;
  return area.right > area.left;
}
