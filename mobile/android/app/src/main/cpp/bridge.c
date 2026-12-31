/* Connects RemoteSession.kt to the C library. Text crosses as UTF-8 bytes, because the strings of
 * JNI use another encoding for emojis. */
#include <android/bitmap.h>
#include <jni.h>
#include <pthread.h>
#include <stdlib.h>
#include <string.h>

#include "farview.h"

typedef struct {
  pthread_mutex_t opening; /* held until "session" is set */
  fv_session *session;
  jobject owner;
  jobject bitmap; /* the picture, or NULL before the first */
} bridge;

static JavaVM *machine;
static pthread_key_t attached;
static jmethodID on_certificate, on_resized, on_painted, on_copied, on_ended;

static void detach(void *unused) {
  (void)unused;
  (*machine)->DetachCurrentThread(machine);
}

/* The library's threads are unknown to Java until they call for the first time. */
static JNIEnv *java(void) {
  JNIEnv *env = NULL;
  if ((*machine)->GetEnv(machine, (void **)&env, JNI_VERSION_1_6) == JNI_OK) return env;
  if ((*machine)->AttachCurrentThread(machine, &env, NULL) != JNI_OK) abort();
  pthread_setspecific(attached, env);
  return env;
}

static jbyteArray to_bytes(JNIEnv *env, const char *text) {
  jsize length = (jsize)strlen(text);
  jbyteArray bytes = (*env)->NewByteArray(env, length);
  if (bytes) (*env)->SetByteArrayRegion(env, bytes, 0, length, (const jbyte *)text);
  return bytes;
}

static char *from_bytes(JNIEnv *env, jbyteArray bytes) {
  jsize length = (*env)->GetArrayLength(env, bytes);
  char *text = malloc((size_t)length + 1);
  if (!text) abort();
  (*env)->GetByteArrayRegion(env, bytes, 0, length, (jbyte *)text);
  text[length] = '\0';
  return text;
}

static void copy_picture(JNIEnv *env, bridge *b, int x, int y, int width, int height) {
  AndroidBitmapInfo info;
  void *pixels = NULL;
  if (!b->bitmap || AndroidBitmap_getInfo(env, b->bitmap, &info) != 0) return;
  if (AndroidBitmap_lockPixels(env, b->bitmap, &pixels) != 0) return;
  char *to = (char *)pixels + (size_t)y * info.stride + (size_t)x * 4;
  fv_read(b->session, to, (int)info.stride, x, y, width, height);
  AndroidBitmap_unlockPixels(env, b->bitmap);
}

static bool certificate(void *user, const char *fingerprint) {
  bridge *b = user;
  JNIEnv *env = java();
  jbyteArray text = to_bytes(env, fingerprint);
  bool accepted = (*env)->CallBooleanMethod(env, b->owner, on_certificate, text);
  (*env)->DeleteLocalRef(env, text);
  return accepted;
}

static void resized(void *user, int width, int height) {
  bridge *b = user;
  JNIEnv *env = java();
  pthread_mutex_lock(&b->opening);
  pthread_mutex_unlock(&b->opening);
  jobject bitmap = (*env)->CallObjectMethod(env, b->owner, on_resized, width, height);
  if (b->bitmap) (*env)->DeleteGlobalRef(env, b->bitmap);
  b->bitmap = (*env)->NewGlobalRef(env, bitmap);
  (*env)->DeleteLocalRef(env, bitmap);
  copy_picture(env, b, 0, 0, width, height);
  (*env)->CallVoidMethod(env, b->owner, on_painted);
}

static void painted(void *user, int x, int y, int width, int height) {
  bridge *b = user;
  JNIEnv *env = java();
  copy_picture(env, b, x, y, width, height);
  (*env)->CallVoidMethod(env, b->owner, on_painted);
}

static void copied(void *user, const char *text) {
  bridge *b = user;
  JNIEnv *env = java();
  jbyteArray bytes = to_bytes(env, text);
  (*env)->CallVoidMethod(env, b->owner, on_copied, bytes);
  (*env)->DeleteLocalRef(env, bytes);
}

static void ended(void *user, fv_end reason) {
  bridge *b = user;
  JNIEnv *env = java();
  (*env)->CallVoidMethod(env, b->owner, on_ended, (jint)reason);
}

JNIEXPORT jint JNI_OnLoad(JavaVM *vm, void *reserved) {
  (void)reserved;
  JNIEnv *env = NULL;
  machine = vm;
  if ((*vm)->GetEnv(vm, (void **)&env, JNI_VERSION_1_6) != JNI_OK) return JNI_ERR;
  if (pthread_key_create(&attached, detach) != 0) return JNI_ERR;
  jclass owner = (*env)->FindClass(env, "org/nihey/farview/RemoteSession");
  if (!owner) return JNI_ERR;
  on_certificate = (*env)->GetMethodID(env, owner, "onCertificate", "([B)Z");
  on_resized = (*env)->GetMethodID(env, owner, "onResized", "(II)Landroid/graphics/Bitmap;");
  on_painted = (*env)->GetMethodID(env, owner, "onPainted", "()V");
  on_copied = (*env)->GetMethodID(env, owner, "onCopied", "([B)V");
  on_ended = (*env)->GetMethodID(env, owner, "onEnded", "(I)V");
  return on_certificate && on_resized && on_painted && on_copied && on_ended ? JNI_VERSION_1_6
                                                                             : JNI_ERR;
}

JNIEXPORT jlong JNICALL Java_org_nihey_farview_RemoteSession_nativeOpen(
    JNIEnv *env, jobject owner, jbyteArray host, jint port, jbyteArray username,
    jbyteArray password, jbyteArray keyboard, jint width, jint height) {
  bridge *b = calloc(1, sizeof *b);
  if (!b) abort();
  b->owner = (*env)->NewGlobalRef(env, owner);

  char *texts[] = {from_bytes(env, host), from_bytes(env, username), from_bytes(env, password),
                   from_bytes(env, keyboard)};
  fv_config config = {texts[0], (uint16_t)port,  texts[1],        texts[2],
                      texts[3], (uint32_t)width, (uint32_t)height};
  fv_callbacks callbacks = {certificate, resized, painted, copied, ended};
  pthread_mutex_init(&b->opening, NULL);
  pthread_mutex_lock(&b->opening);
  b->session = fv_open(&config, &callbacks, b);
  pthread_mutex_unlock(&b->opening);
  memset(texts[2], 0, strlen(texts[2]));
  for (size_t i = 0; i < sizeof texts / sizeof *texts; i++) free(texts[i]);
  if (b->session) return (jlong)(intptr_t)b;
  (*env)->DeleteGlobalRef(env, b->owner);
  pthread_mutex_destroy(&b->opening);
  free(b);
  return 0;
}

static fv_session *session_of(jlong handle) {
  return ((bridge *)(intptr_t)handle)->session;
}

JNIEXPORT void JNICALL Java_org_nihey_farview_RemoteSession_nativeClose(JNIEnv *env, jobject owner,
                                                                       jlong handle) {
  (void)owner;
  bridge *b = (bridge *)(intptr_t)handle;
  fv_close(b->session);
  if (b->bitmap) (*env)->DeleteGlobalRef(env, b->bitmap);
  (*env)->DeleteGlobalRef(env, b->owner);
  pthread_mutex_destroy(&b->opening);
  free(b);
}

JNIEXPORT void JNICALL Java_org_nihey_farview_RemoteSession_nativeMove(JNIEnv *env, jobject owner,
                                                                      jlong handle, jint x,
                                                                      jint y) {
  (void)env, (void)owner;
  fv_move(session_of(handle), x, y);
}

JNIEXPORT void JNICALL Java_org_nihey_farview_RemoteSession_nativePress(
    JNIEnv *env, jobject owner, jlong handle, jint button, jboolean down, jint x, jint y) {
  (void)env, (void)owner;
  fv_press(session_of(handle), (fv_button)button, down, x, y);
}

JNIEXPORT void JNICALL Java_org_nihey_farview_RemoteSession_nativeScroll(
    JNIEnv *env, jobject owner, jlong handle, jint horizontal, jint vertical) {
  (void)env, (void)owner;
  fv_scroll(session_of(handle), horizontal, vertical);
}

JNIEXPORT void JNICALL Java_org_nihey_farview_RemoteSession_nativeKey(JNIEnv *env, jobject owner,
                                                                     jlong handle, jint scancode,
                                                                     jboolean down) {
  (void)env, (void)owner;
  fv_key(session_of(handle), scancode, down);
}

JNIEXPORT jint JNICALL Java_org_nihey_farview_RemoteSession_nativeType(JNIEnv *env, jobject owner,
                                                                      jlong handle,
                                                                      jbyteArray bytes) {
  (void)owner;
  char *text = from_bytes(env, bytes);
  int missing = fv_type(session_of(handle), text);
  free(text);
  return missing;
}

JNIEXPORT void JNICALL Java_org_nihey_farview_RemoteSession_nativeCopy(JNIEnv *env, jobject owner,
                                                                      jlong handle,
                                                                      jbyteArray bytes) {
  (void)owner;
  char *text = from_bytes(env, bytes);
  fv_copy(session_of(handle), text);
  free(text);
}

JNIEXPORT void JNICALL Java_org_nihey_farview_RemoteSession_nativeSuppress(JNIEnv *env,
                                                                          jobject owner,
                                                                          jlong handle,
                                                                          jboolean suppress) {
  (void)env, (void)owner;
  fv_suppress(session_of(handle), suppress);
}
