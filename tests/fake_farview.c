/* Stands in for libfarview.so: a computer with a red and a blue half that writes down, in
 * $LOG.session, all it is asked to do. A click leaves a green square, a key a grey one in the corner. */
#include "../mobile/core/farview.h"

#include <pthread.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

enum { WIDTH = 2000, HEIGHT = 1000, SQUARE = 100, SENDING_MS = 150 };
enum { LETTER_WIDTH = 20, LETTER_HEIGHT = 40, FADE_MS = 30, FADES = 200 };

struct fv_session {
  fv_callbacks call;
  void *user;
  int port;
  char password[64];
  pthread_t thread;
  uint8_t *pixels;
  pthread_t blinker;
  bool control, blinking, closing;
  int keys, letters;
  double busy_until;
  int x, y;
};

static double now(void) {
  struct timespec t;
  clock_gettime(CLOCK_MONOTONIC, &t);
  return t.tv_sec * 1e3 + t.tv_nsec / 1e6;
}

static void note(const char *format, ...) {
  char path[4096], line[4096];
  snprintf(path, sizeof path, "%s.session", getenv("LOG"));
  va_list values;
  va_start(values, format);
  vsnprintf(line, sizeof line, format, values);
  va_end(values);
  FILE *file = fopen(path, "a");
  fprintf(file, "%s\n", line);
  fclose(file);
}

static void fill(fv_session *s, int left, int top, int width, int height, uint32_t colour) {
  for (int y = top; y < top + height && y < HEIGHT; y++)
    for (int x = left; x < left + width && x < WIDTH; x++)
      memcpy(s->pixels + (y * WIDTH + x) * 4, &colour, 4);
}

static void *connect_to_it(void *argument) {
  fv_session *s = argument;
  const char *certificate = getenv("FAKE_CERTIFICATE");
  if (getenv("FAKE_SLOWNESS_MS")) usleep(1000 * atoi(getenv("FAKE_SLOWNESS_MS")));
  if (s->port == 1) return s->call.ended(s->user, FV_UNREACHABLE), NULL;
  if (!s->call.certificate(s->user, certificate ? certificate : "none"))
    return s->call.ended(s->user, FV_CERTIFICATE_REFUSED), NULL;
  if (strcmp(s->password, "wrong") == 0)
    return s->call.ended(s->user, FV_LOGIN_REFUSED), NULL;
  s->call.resized(s->user, WIDTH, HEIGHT);
  s->call.painted(s->user, 0, 0, WIDTH, HEIGHT);
  return NULL;
}

fv_session *fv_open(const fv_config *config, const fv_callbacks *callbacks, void *user) {
  fv_session *s = calloc(1, sizeof *s);
  s->call = *callbacks;
  s->user = user;
  s->port = config->port;
  snprintf(s->password, sizeof s->password, "%s", config->password);
  s->pixels = malloc(WIDTH * HEIGHT * 4);
  fill(s, 0, 0, WIDTH / 2, HEIGHT, 0x000000FF);
  fill(s, WIDTH / 2, 0, WIDTH / 2, HEIGHT, 0x00FF0000);
  note("open %s %d %s %s", config->host, config->port, config->username,
       config->keyboard ? config->keyboard : "-");
  pthread_create(&s->thread, NULL, connect_to_it, s);
  return s;
}

void fv_close(fv_session *s) {
  pthread_join(s->thread, NULL);
  s->closing = true;
  if (s->blinking) pthread_join(s->blinker, NULL);
  note(fv_idle(s) ? "close" : "close too early");
  free(s->pixels);
  free(s);
}

void fv_read(fv_session *s, void *to, int stride, int x, int y, int width, int height) {
  for (int row = 0; row < height; row++)
    memcpy((uint8_t *)to + row * stride, s->pixels + ((y + row) * WIDTH + x) * 4, width * 4);
}

bool fv_idle(fv_session *s) { return now() >= s->busy_until; }

static void sending(fv_session *s) { s->busy_until = now() + SENDING_MS; }

void fv_move(fv_session *s, int x, int y) { sending(s), note("move %d %d", x, y); }

/* A busy computer takes a moment to show what a click did. */
static void *react(void *argument) {
  fv_session *s = argument;
  if (getenv("FAKE_REACTION_MS")) usleep(1000 * atoi(getenv("FAKE_REACTION_MS")));
  int x = s->x, y = s->y;
  fill(s, x, y, SQUARE, SQUARE, 0x0000FF00);
  s->call.painted(s->user, x, y, x + SQUARE > WIDTH ? WIDTH - x : SQUARE,
                  y + SQUARE > HEIGHT ? HEIGHT - y : SQUARE);
  return NULL;
}

void fv_press(fv_session *s, fv_button button, bool down, int x, int y) {
  sending(s);
  note("%s %d %d %d", down ? "press" : "release", button, x, y);
  if (!down) return;
  s->x = x;
  s->y = y;
  pthread_t thread;
  pthread_create(&thread, NULL, react, s);
  pthread_detach(thread);
}

void fv_scroll(fv_session *s, int horizontal, int vertical) {
  sending(s), note("scroll %d %d", horizontal, vertical);
}

/* As a real computer does, sends the whole screen each time that the text cursor fades a bit. */
static void *blink(void *argument) {
  fv_session *s = argument;
  for (int i = 0; i < FADES && !s->closing; i++) {
    fill(s, 0, 0, LETTER_WIDTH, LETTER_HEIGHT, (uint32_t)i);
    s->call.painted(s->user, 0, 0, WIDTH, HEIGHT);
    usleep(1000 * FADE_MS);
  }
  return NULL;
}

static void show_key(fv_session *s) {
  s->keys++;
  fill(s, 0, HEIGHT - SQUARE, SQUARE, SQUARE, s->keys % 2 ? 0x00808080 : 0x00404040);
  s->call.painted(s->user, 0, HEIGHT - SQUARE, SQUARE, SQUARE);
  if (getenv("FAKE_BLINKING") && !s->blinking)
    s->blinking = pthread_create(&s->blinker, NULL, blink, s) == 0;
}

/* Letters of a busy computer: one after the other. */
static void *write_slowly(void *argument) {
  fv_session *s = argument;
  for (int i = 0; i < s->letters; i++) {
    usleep(1000 * atoi(getenv("FAKE_LETTER_MS")));
    fill(s, i * LETTER_WIDTH, 0, LETTER_WIDTH, LETTER_HEIGHT, 0x0000FF00);
    s->call.painted(s->user, 0, 0, WIDTH, HEIGHT);
  }
  return NULL;
}

void fv_key(fv_session *s, int scancode, bool down) {
  sending(s);
  note("key %x %s", scancode, down ? "down" : "up");
  if (!down) show_key(s);
  if (scancode == 0x1D) s->control = down;
}

int fv_type(fv_session *s, const char *text) {
  sending(s);
  note("type %s", text);
  if (getenv("FAKE_LETTER_MS")) {
    pthread_t thread;
    s->letters = (int)strlen(text);
    pthread_create(&thread, NULL, write_slowly, s);
    pthread_detach(thread);
  } else {
    show_key(s);
  }
  if (s->control && strcmp(text, "c") == 0) s->call.clipboard(s->user, "from the computer: é");
  if (strcmp(text, "unplug") == 0) s->call.ended(s->user, FV_LOST);
  return strstr(text, "€") != NULL;
}

void fv_copy(fv_session *s, const char *text) { sending(s), note("copy %s", text); }

void fv_suppress(fv_session *s, bool suppress) {
  if (!suppress) s->call.painted(s->user, 0, 0, WIDTH, HEIGHT);
}

const char *fv_keyboard(int index) { return index == 0 ? "us" : NULL; }
