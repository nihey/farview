#include "farview.h"
#include "keymaps.h"

#include <stdlib.h>
#include <string.h>

#include <freerdp/addin.h>
#include <freerdp/channels/channels.h>
#include <freerdp/channels/cliprdr.h>
#include <freerdp/channels/drdynvc.h>
#include <freerdp/channels/rdpgfx.h>
#include <freerdp/client.h>
#include <freerdp/client/channels.h>
#include <freerdp/client/cliprdr.h>
#include <freerdp/client/cmdline.h>
#include <freerdp/crypto/certificate.h>
#include <freerdp/error.h>
#include <freerdp/freerdp.h>
#include <freerdp/gdi/gdi.h>
#include <freerdp/settings.h>
#include <winpr/string.h>
#include <winpr/synch.h>
#include <winpr/sysinfo.h>
#include <winpr/thread.h>
#include <winpr/user.h>
#include <winpr/wlog.h>

#define CONNECT_TIMEOUT_MS 8000
/* GNOME turns away whoever comes right after another connection, even one that only looked whether
 * it answers. */
#define CONNECT_TRIES 4
#define NEXT_TRY_MS 500
#define ENTER_SCANCODE 0x1C
#define TAB_SCANCODE 0x0F
#define SHIFT_SCANCODE 0x2A
#define ALTGR_SCANCODE 0x138
#define EXTENDED_KEY 0x100
/* GNOME gives letters made of two keys to the app at once, but other keys on its next frame. Too
 * close together, an accent overtakes the letters before it. Text without accents can go faster. */
#define TYPING_GAP_MS 20
#define ACCENTED_TEXT_GAP_MS 60
#define ACCENT_GAP_MS 150 /* before an accented letter that follows another key */
enum { GAP_ACCENT = 1, GAP_ACCENTED_TEXT = 2 };

typedef enum { EVENT_POINTER, EVENT_KEY, EVENT_GAP, EVENT_CLIPBOARD, EVENT_SUPPRESS } event_kind;

typedef struct {
  event_kind kind;
  UINT16 flags;
  UINT16 a; /* x, scan code, or for a gap what kind of key follows */
  UINT16 b; /* y */
} event;

static int larger(int a, int b) {
  return a > b ? a : b;
}

static int smaller(int a, int b) {
  return a < b ? a : b;
}

struct fv_session {
  rdpContext *rdp;
  fv_callbacks call;
  void *user;
  HANDLE thread;
  HANDLE stop;
  HANDLE wake;
  bool certificate_seen;
  bool certificate_refused;
  const fv_keymap *keymap;
  UINT64 typed_at; /* when the last key press went, in ms */
  bool typed_accent;
  bool used; /* a key or button was pressed */

  CRITICAL_SECTION lock; /* guards everything below */
  event *events;
  size_t sent; /* how many of the events are done */
  size_t count;
  size_t capacity;
  char *clipboard; /* what the phone offers */
  CliprdrClientContext *channel;
  bool channel_ready;
};

typedef struct {
  rdpClientContext common;
  fv_session *session;
} session_context;

static fv_session *session_of(rdpContext *context) { return ((session_context *)context)->session; }

/* ---- Clipboard: text only ---- */

/* RDP uses CRLF line ends, phones use LF. */
static char *to_crlf(const char *text) {
  size_t extra = 0;
  for (const char *c = text; *c; c++) extra += *c == '\n';
  char *result = malloc(strlen(text) + extra + 1);
  if (!result) return NULL;
  char *out = result;
  for (const char *c = text; *c; c++) {
    if (*c == '\n' && (c == text || c[-1] != '\r')) *out++ = '\r';
    *out++ = *c;
  }
  *out = '\0';
  return result;
}

static void to_lf(char *text) {
  char *out = text;
  for (const char *c = text; *c; c++)
    if (*c != '\r' || c[1] != '\n') *out++ = *c;
  *out = '\0';
}

static UINT offer_clipboard(fv_session *session) {
  EnterCriticalSection(&session->lock);
  CliprdrClientContext *channel = session->channel_ready ? session->channel : NULL;
  bool has_text = session->clipboard != NULL;
  LeaveCriticalSection(&session->lock);
  if (!channel) return CHANNEL_RC_OK;

  CLIPRDR_FORMAT text = {.formatId = CF_UNICODETEXT, .formatName = NULL};
  CLIPRDR_FORMAT_LIST list = {.numFormats = has_text ? 1 : 0, .formats = &text};
  list.common.msgType = CB_FORMAT_LIST;
  return channel->ClientFormatList(channel, &list);
}

static UINT on_clipboard_ready(CliprdrClientContext *channel, const CLIPRDR_MONITOR_READY *ready) {
  (void)ready;
  fv_session *session = channel->custom;
  CLIPRDR_GENERAL_CAPABILITY_SET general = {
      .capabilitySetType = CB_CAPSTYPE_GENERAL,
      .capabilitySetLength = CB_CAPSTYPE_GENERAL_LEN,
      .version = CB_CAPS_VERSION_2,
      .generalFlags = CB_USE_LONG_FORMAT_NAMES,
  };
  CLIPRDR_CAPABILITIES capabilities = {
      .cCapabilitiesSets = 1,
      .capabilitySets = (CLIPRDR_CAPABILITY_SET *)&general,
  };
  UINT error = channel->ClientCapabilities(channel, &capabilities);
  if (error != CHANNEL_RC_OK) return error;

  EnterCriticalSection(&session->lock);
  session->channel_ready = true;
  LeaveCriticalSection(&session->lock);
  return offer_clipboard(session);
}

static UINT on_computer_copied(CliprdrClientContext *channel, const CLIPRDR_FORMAT_LIST *list) {
  CLIPRDR_FORMAT_LIST_RESPONSE response = {0};
  response.common.msgType = CB_FORMAT_LIST_RESPONSE;
  response.common.msgFlags = CB_RESPONSE_OK;
  UINT error = channel->ClientFormatListResponse(channel, &response);

  /* On connecting, this is something copied long before. It must not replace what is copied here. */
  fv_session *session = channel->custom;
  EnterCriticalSection(&session->lock);
  bool used = session->used;
  LeaveCriticalSection(&session->lock);
  if (!used) return error;

  for (UINT32 i = 0; error == CHANNEL_RC_OK && i < list->numFormats; i++) {
    if (list->formats[i].formatId != CF_UNICODETEXT) continue;
    CLIPRDR_FORMAT_DATA_REQUEST request = {.requestedFormatId = CF_UNICODETEXT};
    request.common.msgType = CB_FORMAT_DATA_REQUEST;
    return channel->ClientFormatDataRequest(channel, &request);
  }
  return error;
}

static UINT on_computer_text(CliprdrClientContext *channel,
                             const CLIPRDR_FORMAT_DATA_RESPONSE *response) {
  fv_session *session = channel->custom;
  if (!(response->common.msgFlags & CB_RESPONSE_OK) || !response->requestedFormatData)
    return CHANNEL_RC_OK;
  char *text = ConvertWCharNToUtf8Alloc((const WCHAR *)response->requestedFormatData,
                                        response->common.dataLen / sizeof(WCHAR), NULL);
  if (text) {
    to_lf(text);
    if (*text) session->call.clipboard(session->user, text);
  }
  free(text);
  return CHANNEL_RC_OK;
}

static UINT on_computer_pastes(CliprdrClientContext *channel,
                               const CLIPRDR_FORMAT_DATA_REQUEST *request) {
  fv_session *session = channel->custom;
  WCHAR *wide = NULL;
  size_t length = 0;
  if (request->requestedFormatId == CF_UNICODETEXT) {
    EnterCriticalSection(&session->lock);
    char *text = session->clipboard ? to_crlf(session->clipboard) : NULL;
    LeaveCriticalSection(&session->lock);
    if (text) wide = ConvertUtf8ToWCharAlloc(text, &length);
    free(text);
  }
  CLIPRDR_FORMAT_DATA_RESPONSE response = {0};
  response.common.msgType = CB_FORMAT_DATA_RESPONSE;
  response.common.msgFlags = wide ? CB_RESPONSE_OK : CB_RESPONSE_FAIL;
  response.common.dataLen = wide ? (UINT32)((length + 1) * sizeof(WCHAR)) : 0;
  response.requestedFormatData = (const BYTE *)wide;
  UINT error = channel->ClientFormatDataResponse(channel, &response);
  free(wide);
  return error;
}

static void set_channel(fv_session *session, CliprdrClientContext *channel) {
  EnterCriticalSection(&session->lock);
  session->channel = channel;
  session->channel_ready = false;
  LeaveCriticalSection(&session->lock);
}

static void on_channel_connected(void *context, const ChannelConnectedEventArgs *e) {
  if (strcmp(e->name, CLIPRDR_SVC_CHANNEL_NAME) != 0) {
    freerdp_client_OnChannelConnectedEventHandler(context, e);
    return;
  }
  fv_session *session = session_of(context);
  CliprdrClientContext *channel = e->pInterface;
  channel->custom = session;
  channel->MonitorReady = on_clipboard_ready;
  channel->ServerFormatList = on_computer_copied;
  channel->ServerFormatDataResponse = on_computer_text;
  channel->ServerFormatDataRequest = on_computer_pastes;
  set_channel(session, channel);
}

static void on_channel_disconnected(void *context, const ChannelDisconnectedEventArgs *e) {
  if (strcmp(e->name, CLIPRDR_SVC_CHANNEL_NAME) == 0)
    set_channel(session_of(context), NULL);
  else
    freerdp_client_OnChannelDisconnectedEventHandler(context, e);
}

/* ---- Picture ---- */

static BOOL begin_paint(rdpContext *context) {
  HGDI_WND window = context->gdi->primary->hdc->hwnd;
  window->invalid->null = TRUE;
  window->ninvalid = 0;
  return TRUE;
}

static BOOL end_paint(rdpContext *context) {
  rdpGdi *gdi = context->gdi;
  const GDI_RGN *area = gdi->primary->hdc->hwnd->invalid;
  if (area->null) return TRUE;

  int left = larger(area->x, 0);
  int top = larger(area->y, 0);
  int right = smaller(area->x + area->w, gdi->width);
  int bottom = smaller(area->y + area->h, gdi->height);
  if (right > left && bottom > top) {
    fv_session *session = session_of(context);
    session->call.painted(session->user, left, top, right - left, bottom - top);
  }
  return TRUE;
}

static BOOL desktop_resize(rdpContext *context) {
  UINT32 width = freerdp_settings_get_uint32(context->settings, FreeRDP_DesktopWidth);
  UINT32 height = freerdp_settings_get_uint32(context->settings, FreeRDP_DesktopHeight);
  if (!gdi_resize(context->gdi, width, height)) return FALSE;
  fv_session *session = session_of(context);
  session->call.resized(session->user, (int)width, (int)height);
  return TRUE;
}

void fv_read(fv_session *session, void *to, int stride, int x, int y, int width, int height) {
  const rdpGdi *gdi = session->rdp->gdi;
  if (x < 0 || y < 0 || x + width > gdi->width || y + height > gdi->height) return;
  for (int row = 0; row < height; row++)
    memcpy((BYTE *)to + (size_t)row * stride,
           gdi->primary_buffer + (size_t)(y + row) * gdi->stride + (size_t)x * 4,
           (size_t)width * 4);
}

/* ---- Connection ---- */

static BOOL pre_connect(freerdp *instance) {
  wPubSub *events = instance->context->pubSub;
  /* They stay from an earlier try. */
  (void)PubSub_UnsubscribeChannelConnected(events, on_channel_connected);
  (void)PubSub_UnsubscribeChannelDisconnected(events, on_channel_disconnected);
  return PubSub_SubscribeChannelConnected(events, on_channel_connected) >= 0 &&
         PubSub_SubscribeChannelDisconnected(events, on_channel_disconnected) >= 0;
}

static BOOL post_connect(freerdp *instance) {
  if (!gdi_init(instance, PIXEL_FORMAT_RGBX32)) return FALSE;
  rdpContext *context = instance->context;
  context->update->BeginPaint = begin_paint;
  context->update->EndPaint = end_paint;
  context->update->DesktopResize = desktop_resize;
  fv_session *session = session_of(context);
  session->call.resized(session->user, context->gdi->width, context->gdi->height);
  return TRUE;
}

static void post_disconnect(freerdp *instance) { gdi_free(instance); }

static int verify_certificate(freerdp *instance, const BYTE *pem, size_t length, const char *host,
                              UINT16 port, DWORD flags) {
  (void)length;
  (void)host;
  (void)port;
  (void)flags;
  fv_session *session = session_of(instance->context);
  session->certificate_seen = true;
  rdpCertificate *certificate = freerdp_certificate_new_from_pem((const char *)pem);
  char *fingerprint = certificate ? freerdp_certificate_get_fingerprint(certificate) : NULL;
  bool accepted = fingerprint && session->call.certificate(session->user, fingerprint);
  session->certificate_refused = !accepted;
  free(fingerprint);
  freerdp_certificate_free(certificate);
  return accepted ? 1 : 0;
}

static bool load_channel(rdpContext *context, const char *name) {
  PVIRTUALCHANNELENTRY entry = freerdp_load_channel_addin_entry(
      name, NULL, NULL, FREERDP_ADDIN_CHANNEL_STATIC | FREERDP_ADDIN_CHANNEL_ENTRYEX);
  return entry && freerdp_channels_client_load_ex(
                      context->channels, context->settings,
                      WINPR_FUNC_PTR_CAST(entry, PVIRTUALCHANNELENTRYEX), context->settings) == 0;
}

/* Only the screen and the clipboard. FreeRDP's own list also wants drives and sound. */
static BOOL load_channels(freerdp *instance) {
  rdpContext *context = instance->context;
  const char *screen[] = {RDPGFX_CHANNEL_NAME};
  return freerdp_client_add_dynamic_channel(context->settings, ARRAYSIZE(screen), screen) &&
         load_channel(context, DRDYNVC_SVC_CHANNEL_NAME) &&
         load_channel(context, CLIPRDR_SVC_CHANNEL_NAME);
}

static BOOL client_new(freerdp *instance, rdpContext *context) {
  (void)context;
  instance->LoadChannels = load_channels;
  instance->PreConnect = pre_connect;
  instance->PostConnect = post_connect;
  instance->PostDisconnect = post_disconnect;
  instance->VerifyX509Certificate = verify_certificate;
  return TRUE;
}

static bool configure(rdpSettings *settings, const fv_config *config) {
  static const struct {
    FreeRDP_Settings_Keys_Bool key;
    BOOL value;
  } options[] = {
      /* Only the login that never sends the password itself. */
      {FreeRDP_NlaSecurity, TRUE},
      {FreeRDP_TlsSecurity, FALSE},
      {FreeRDP_RdpSecurity, FALSE},
      {FreeRDP_ExternalCertificateManagement, TRUE},
      {FreeRDP_SoftwareGdi, TRUE},
      {FreeRDP_SupportDynamicChannels, TRUE},
      {FreeRDP_SupportGraphicsPipeline, TRUE},
      {FreeRDP_RemoteFxCodec, TRUE},
      {FreeRDP_GfxProgressive, TRUE},
      {FreeRDP_GfxH264, FALSE},
      {FreeRDP_NetworkAutoDetect, TRUE},
      {FreeRDP_HasHorizontalWheel, TRUE},
      {FreeRDP_RedirectClipboard, TRUE},
      {FreeRDP_DeviceRedirection, FALSE},
      {FreeRDP_AudioPlayback, FALSE},
      {FreeRDP_AutoReconnectionEnabled, FALSE},
  };
  for (size_t i = 0; i < ARRAYSIZE(options); i++)
    if (!freerdp_settings_set_bool(settings, options[i].key, options[i].value)) return false;

  return freerdp_settings_set_string(settings, FreeRDP_ServerHostname, config->host) &&
         freerdp_settings_set_uint32(settings, FreeRDP_ServerPort, config->port) &&
         freerdp_settings_set_string(settings, FreeRDP_Username, config->username) &&
         freerdp_settings_set_string(settings, FreeRDP_Password, config->password) &&
         freerdp_settings_set_uint32(settings, FreeRDP_DesktopWidth, config->width) &&
         freerdp_settings_set_uint32(settings, FreeRDP_DesktopHeight, config->height) &&
         freerdp_settings_set_uint32(settings, FreeRDP_ColorDepth, 32) &&
         freerdp_settings_set_uint32(settings, FreeRDP_TcpConnectTimeout, CONNECT_TIMEOUT_MS);
}

static fv_end reason_for(const fv_session *session, bool was_connected) {
  if (WaitForSingleObject(session->stop, 0) == WAIT_OBJECT_0) return FV_CLOSED;
  if (session->certificate_refused) return FV_CERTIFICATE_REFUSED;
  switch (freerdp_get_last_error(session->rdp)) {
    case FREERDP_ERROR_AUTHENTICATION_FAILED:
    case FREERDP_ERROR_CONNECT_LOGON_FAILURE:
    case FREERDP_ERROR_CONNECT_WRONG_PASSWORD:
    case FREERDP_ERROR_CONNECT_ACCESS_DENIED:
    case FREERDP_ERROR_CONNECT_NO_OR_MISSING_CREDENTIALS:
      return FV_LOGIN_REFUSED;
    case FREERDP_ERROR_DNS_ERROR:
    case FREERDP_ERROR_DNS_NAME_NOT_FOUND:
    case FREERDP_ERROR_CONNECT_FAILED:
      return FV_UNREACHABLE;
    case FREERDP_ERROR_CONNECT_TRANSPORT_FAILED:
      return was_connected ? FV_LOST : FV_UNREACHABLE;
    default:
      return was_connected ? FV_LOST : FV_FAILED;
  }
}

static bool send_event(fv_session *session, const event *e) {
  rdpInput *input = session->rdp->input;
  switch (e->kind) {
    case EVENT_POINTER:
      return freerdp_input_send_mouse_event(input, e->flags, e->a, e->b);
    case EVENT_KEY:
      return freerdp_input_send_keyboard_event(input, e->flags, (UINT8)e->a);
    case EVENT_GAP:
      return true;
    case EVENT_CLIPBOARD:
      return offer_clipboard(session) == CHANNEL_RC_OK;
    case EVENT_SUPPRESS:
      return !session->rdp->gdi || gdi_send_suppress_output(session->rdp->gdi, e->flags != 0);
  }
  return false;
}

/* Takes the next event, unless it is a gap that is not over: then sets how long to wait. */
static bool next_event(fv_session *session, event *next, DWORD *wait) {
  bool found = false;
  *wait = INFINITE;
  EnterCriticalSection(&session->lock);
  if (session->sent < session->count) {
    *next = session->events[session->sent];
    UINT64 now = GetTickCount64();
    UINT64 due = now;
    if (next->kind == EVENT_GAP) {
      bool accent = next->a & GAP_ACCENT;
      due = session->typed_at + (accent && !session->typed_accent ? ACCENT_GAP_MS
                                 : next->a & GAP_ACCENTED_TEXT ? ACCENTED_TEXT_GAP_MS
                                                               : TYPING_GAP_MS);
      if (now >= due) {
        session->typed_at = now;
        session->typed_accent = accent;
      }
    }
    if (now < due) {
      *wait = (DWORD)(due - now);
    } else {
      session->sent++;
      found = true;
    }
  } else {
    session->sent = session->count = 0;
  }
  (void)ResetEvent(session->wake);
  LeaveCriticalSection(&session->lock);
  return found;
}

static void relay(fv_session *session) {
  while (!freerdp_shall_disconnect_context(session->rdp)) {
    event next;
    DWORD wait = INFINITE;
    while (next_event(session, &next, &wait))
      if (!send_event(session, &next)) return;

    HANDLE handles[MAXIMUM_WAIT_OBJECTS] = {session->stop, session->wake};
    DWORD count = freerdp_get_event_handles(session->rdp, handles + 2, ARRAYSIZE(handles) - 2);
    if (count == 0) return;
    if (WaitForMultipleObjects(count + 2, handles, FALSE, wait) == WAIT_FAILED) return;
    if (WaitForSingleObject(session->stop, 0) == WAIT_OBJECT_0) return;
    if (!freerdp_check_event_handles(session->rdp)) return;
  }
}

static bool turned_away(const fv_session *session) {
  if (session->certificate_seen) return false;
  UINT32 error = freerdp_get_last_error(session->rdp);
  return error == FREERDP_ERROR_TLS_CONNECT_FAILED ||
         error == FREERDP_ERROR_CONNECT_TRANSPORT_FAILED;
}

static bool connect_to(fv_session *session) {
  freerdp *instance = session->rdp->instance;
  for (int tries = 1; !freerdp_connect(instance); tries++) {
    if (tries == CONNECT_TRIES || !turned_away(session)) return false;
    if (WaitForSingleObject(session->stop, NEXT_TRY_MS) == WAIT_OBJECT_0) return false;
    freerdp_disconnect(instance);
  }
  return true;
}

static DWORD WINAPI run(LPVOID argument) {
  fv_session *session = argument;
  freerdp *instance = session->rdp->instance;
  bool connected = connect_to(session);
  if (connected) relay(session);
  fv_end reason = reason_for(session, connected);
  /* The computer ends a session without an error, for example when its screen is locked. */
  if (connected && reason == FV_LOST && freerdp_get_last_error(session->rdp) == 0 &&
      freerdp_shall_disconnect_context(session->rdp))
    reason = FV_CLOSED;
  if (connected) freerdp_disconnect(instance);
  session->call.ended(session->user, reason);
  return 0;
}

static void free_session(fv_session *session) {
  if (session->rdp) freerdp_client_context_free(session->rdp);
  if (session->thread) CloseHandle(session->thread);
  if (session->stop) CloseHandle(session->stop);
  if (session->wake) CloseHandle(session->wake);
  DeleteCriticalSection(&session->lock);
  free(session->events);
  free(session->clipboard);
  free(session);
}

static const fv_keymap *keymap_named(const char *name) {
  for (size_t i = 0; name && i < fv_keymap_count; i++)
    if (strcmp(fv_keymaps[i].name, name) == 0) return &fv_keymaps[i];
  return &fv_keymaps[0];
}

fv_session *fv_open(const fv_config *config, const fv_callbacks *callbacks, void *user) {
  fv_session *session = calloc(1, sizeof *session);
  if (!session) return NULL;
  InitializeCriticalSection(&session->lock);
  session->call = *callbacks;
  session->user = user;
  session->keymap = keymap_named(config->keyboard);
  session->stop = CreateEvent(NULL, TRUE, FALSE, NULL);
  session->wake = CreateEvent(NULL, TRUE, FALSE, NULL);
#ifndef FARVIEW_LOG
  (void)WLog_SetLogLevel(WLog_GetRoot(), WLOG_FATAL); /* its messages can name the computer */
#endif

  RDP_CLIENT_ENTRY_POINTS entry = {0};
  entry.Size = sizeof entry;
  entry.Version = RDP_CLIENT_INTERFACE_VERSION;
  entry.ContextSize = sizeof(session_context);
  entry.ClientNew = client_new;
  session->rdp = freerdp_client_context_new(&entry);

  if (session->stop && session->wake && session->rdp &&
      configure(session->rdp->settings, config)) {
    ((session_context *)session->rdp)->session = session;
    session->thread = CreateThread(NULL, 0, run, session, 0, NULL);
  }
  if (session->thread) return session;
  free_session(session);
  return NULL;
}

void fv_close(fv_session *session) {
  (void)SetEvent(session->stop);
  freerdp_abort_connect_context(session->rdp);
  (void)WaitForSingleObject(session->thread, INFINITE);
  free_session(session);
}

/* ---- Input: queued here, sent by the session's thread ---- */

static void push(fv_session *session, const event *events, size_t count) {
  EnterCriticalSection(&session->lock);
  if (session->count + count > session->capacity) {
    size_t capacity = (session->count + count) * 2;
    event *grown = realloc(session->events, capacity * sizeof *grown);
    if (!grown) {
      LeaveCriticalSection(&session->lock);
      return;
    }
    session->events = grown;
    session->capacity = capacity;
  }
  for (size_t i = 0; i < count; i++)
    if (events[i].kind == EVENT_KEY || (events[i].flags & PTR_FLAGS_DOWN)) session->used = true;
  memcpy(session->events + session->count, events, count * sizeof *events);
  session->count += count;
  LeaveCriticalSection(&session->lock);
  (void)SetEvent(session->wake);
}

static UINT16 coordinate(int value) { return (UINT16)smaller(larger(value, 0), UINT16_MAX); }

void fv_move(fv_session *session, int x, int y) {
  event e = {EVENT_POINTER, PTR_FLAGS_MOVE, coordinate(x), coordinate(y)};
  push(session, &e, 1);
}

void fv_press(fv_session *session, fv_button button, bool down, int x, int y) {
  static const UINT16 flags[] = {
      [FV_LEFT] = PTR_FLAGS_BUTTON1,
      [FV_MIDDLE] = PTR_FLAGS_BUTTON3,
      [FV_RIGHT] = PTR_FLAGS_BUTTON2,
  };
  event e = {EVENT_POINTER, flags[button] | (down ? PTR_FLAGS_DOWN : 0), coordinate(x),
             coordinate(y)};
  push(session, &e, 1);
}

static void scroll_axis(fv_session *session, UINT16 axis, int amount) {
  while (amount != 0) {
    /* Nine bits, two's complement, at most 255 at a time. */
    int step = larger(smaller(amount, 0xFF), -0xFF);
    event e = {EVENT_POINTER, (UINT16)(axis | ((UINT16)step & WheelRotationMask)), 0, 0};
    push(session, &e, 1);
    amount -= step;
  }
}

void fv_scroll(fv_session *session, int horizontal, int vertical) {
  scroll_axis(session, PTR_FLAGS_HWHEEL, horizontal);
  scroll_axis(session, PTR_FLAGS_WHEEL, vertical);
}

static event key_event(int scancode, bool down) {
  UINT16 flags = (scancode & EXTENDED_KEY) ? KBD_FLAGS_EXTENDED : 0;
  event e = {EVENT_KEY, flags | (down ? KBD_FLAGS_DOWN : KBD_FLAGS_RELEASE), scancode & 0xFF, 0};
  return e;
}

void fv_key(fv_session *session, int scancode, bool down) {
  event events[] = {{EVENT_GAP, 0, 0, 0}, key_event(scancode, down)};
  /* A release never waits: a key held too long repeats. */
  push(session, down ? events : events + 1, down ? 2 : 1);
}

static void push_stroke(fv_session *session, int scancode, int modifiers, int gap) {
  event events[7] = {{EVENT_GAP, 0, gap, 0}};
  size_t count = 1;
  if (modifiers & FV_SHIFT) events[count++] = key_event(SHIFT_SCANCODE, true);
  if (modifiers & FV_ALTGR) events[count++] = key_event(ALTGR_SCANCODE, true);
  events[count++] = key_event(scancode, true);
  events[count++] = key_event(scancode, false);
  if (modifiers & FV_ALTGR) events[count++] = key_event(ALTGR_SCANCODE, false);
  if (modifiers & FV_SHIFT) events[count++] = key_event(SHIFT_SCANCODE, false);
  push(session, events, count);
}

static int by_character(const void *character, const void *stroke) {
  UINT32 a = *(const UINT32 *)character;
  UINT32 b = ((const fv_stroke *)stroke)->character;
  return a < b ? -1 : a > b;
}

static const fv_stroke *stroke_for(const fv_session *session, UINT32 character) {
  return bsearch(&character, session->keymap->strokes, session->keymap->count, sizeof(fv_stroke),
                 by_character);
}

int fv_type(fv_session *session, const char *text) {
  size_t length = 0;
  WCHAR *wide = ConvertUtf8ToWCharAlloc(text, &length);
  int missing = 0;
  int gap = 0;
  for (size_t i = 0; wide && i < length; i++) {
    const fv_stroke *stroke = stroke_for(session, wide[i]);
    if (stroke && stroke->dead_scancode) gap = GAP_ACCENTED_TEXT;
  }
  for (size_t i = 0; wide && i < length; i++) {
    WCHAR character = wide[i];
    if (character == '\r') continue;
    if (character == '\n' || character == '\t') {
      push_stroke(session, character == '\n' ? ENTER_SCANCODE : TAB_SCANCODE, 0, gap);
      continue;
    }
    if (character >= 0xDC00 && character < 0xE000) continue; /* counted with its first half */
    const fv_stroke *stroke = stroke_for(session, character);
    if (!stroke) {
      missing++;
    } else if (stroke->dead_scancode) {
      push_stroke(session, stroke->dead_scancode, stroke->dead_modifiers, gap | GAP_ACCENT);
      push_stroke(session, stroke->scancode, stroke->modifiers, gap | GAP_ACCENT);
    } else {
      push_stroke(session, stroke->scancode, stroke->modifiers, gap);
    }
  }
  free(wide);
  return missing;
}

const char *fv_keyboard(int index) {
  return index >= 0 && (size_t)index < fv_keymap_count ? fv_keymaps[index].name : NULL;
}

void fv_copy(fv_session *session, const char *text) {
  char *copy = _strdup(text);
  if (!copy) return;
  EnterCriticalSection(&session->lock);
  free(session->clipboard);
  session->clipboard = copy;
  LeaveCriticalSection(&session->lock);
  event e = {EVENT_CLIPBOARD, 0, 0, 0};
  push(session, &e, 1);
}

void fv_suppress(fv_session *session, bool suppress) {
  event e = {EVENT_SUPPRESS, suppress ? 1 : 0, 0, 0};
  push(session, &e, 1);
}

bool fv_idle(fv_session *session) {
  EnterCriticalSection(&session->lock);
  bool idle = session->count == 0; /* only once the last one is out, not while it is sent */
  LeaveCriticalSection(&session->lock);
  return idle;
}
