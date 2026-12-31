/* One remote desktop session over RDP. Shared by the Android and iOS apps. */
#ifndef FARVIEW_H
#define FARVIEW_H

#include <stdbool.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef struct fv_session fv_session;

typedef enum {
  FV_CLOSED = 0,              /* by fv_close, or by the computer */
  FV_UNREACHABLE = 1,         /* off, asleep or on another network */
  FV_LOGIN_REFUSED = 2,       /* wrong user name or password */
  FV_CERTIFICATE_REFUSED = 3, /* the certificate callback said no */
  FV_LOST = 4,                /* the connection broke */
  FV_FAILED = 5,              /* anything else */
} fv_end;

typedef enum { FV_LEFT = 1, FV_MIDDLE = 2, FV_RIGHT = 3 } fv_button;

typedef struct {
  const char *host;
  uint16_t port;
  const char *username;
  const char *password;
  /* The keyboard layout set on the computer, such as "br". See fv_keyboard. */
  const char *keyboard;
  /* Only a computer without a screen of its own uses these. */
  uint32_t width;
  uint32_t height;
} fv_config;

/* All are called from threads of the session, never from the caller's. */
typedef struct {
  /* The SHA-256 fingerprint, as "ab:cd:...". The password is sent only after "true". */
  bool (*certificate)(void *user, const char *fingerprint);
  /* The picture is ready, or changed size. */
  void (*resized)(void *user, int width, int height);
  /* Part of the picture changed. */
  void (*painted)(void *user, int x, int y, int width, int height);
  /* Text was copied on the computer, since the first key or click of this session. */
  void (*clipboard)(void *user, const char *text);
  /* The last callback. fv_close is still needed. */
  void (*ended)(void *user, fv_end reason);
} fv_callbacks;

/* Starts connecting and returns at once. Copies everything it is given. */
fv_session *fv_open(const fv_config *config, const fv_callbacks *callbacks, void *user);
/* Ends the session, waits for its threads and frees it. Not from inside a callback. */
void fv_close(fv_session *session);

/* Copies pixels as R, G, B, X bytes. Only from inside "resized" or "painted". */
void fv_read(fv_session *session, void *to, int stride, int x, int y, int width, int height);

void fv_move(fv_session *session, int x, int y);
void fv_press(fv_session *session, fv_button button, bool down, int x, int y);
/* In wheel steps of 120. Positive is up and right. */
void fv_scroll(fv_session *session, int horizontal, int vertical);
/* A PC keyboard scan code, plus 0x100 for extended keys. For shortcuts and special keys. */
void fv_key(fv_session *session, int scancode, bool down);
/* Types UTF-8 text with the keys of the computer's layout. Returns how many characters that
 * keyboard does not have; they are left out. */
int fv_type(fv_session *session, const char *text);
/* Offers UTF-8 text to the computer's clipboard. */
void fv_copy(fv_session *session, const char *text);
/* Asks the computer to pause or resume sending screen updates. */
void fv_suppress(fv_session *session, bool suppress);
/* Whether all of the above was sent. fv_close drops what was not. */
bool fv_idle(fv_session *session);

/* The known keyboard layouts, from 0; NULL after the last. */
const char *fv_keyboard(int index);

#ifdef __cplusplus
}
#endif

#endif
