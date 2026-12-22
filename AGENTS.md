# farview

A terminal command that opens one of your own computers in a window. `README.md` covers setup.

- `bin/farview`: the whole program. Python 3 standard library only, run by `/usr/bin/python3`, so it
  works from any shell. It writes a Remmina profile and starts Remmina.
- `tests/`: `unittest`, running the real command against a fake Remmina.
- `hosts/`: how to prepare the computers to control.
- `mobile/core/`: the C library under both phone apps: an RDP session over FreeRDP
  behind the small API in `farview.h`. `build-deps.sh` builds FreeRDP and OpenSSL for each system.
- `mobile/android/`: the Android app, Kotlin and Compose. `logic/` is plain Kotlin with tests and knows
  nothing of Android: gestures, zoom, typing, pairing, certificate trust. `app/` has the screens, the
  storage and `cpp/bridge.c`, which joins it to the library.
- `mobile/tools/`: `test-desktop.sh` runs a private GNOME desktop to test against;
  `make-keymaps.py` writes `core/keymaps.c`.

An earlier version was a web page with a gateway (`guacd`). It was removed on 2026-12-22; commit
`1f57742` is the last one with it.

## Rules

- **Never commit real names, addresses, accounts or credentials**, in tests and docs too. Use
  `192.0.2.x`, `100.64.0.x` and generic names. `machines.json` stays ignored.
- Pass a password to Remmina through standard input only: any program can read another's arguments.
- Keep what Remmina saved in a profile. `WINDOW_DEFAULTS` apply only to a new one.
- `python3 -m unittest discover tests` must pass before a commit. Format with `black -l 100`.
- For `mobile/core`, also run its tests against the private desktop, never a real computer:

      mobile/core/build-deps.sh host
      cmake -S mobile/core -B mobile/.build/core -DFARVIEW_DEPS="$PWD/mobile/.build/host"
      cmake --build mobile/.build/core
      mobile/tools/test-desktop.sh mobile/.build/desktop &
      /usr/bin/python3 -m unittest discover mobile/core/tests

- For `mobile/android`, `./gradlew :logic:test`, then try the app in an emulator against the private
  desktop (the emulator reaches it at `10.0.2.2`).

## The pairing code

`farview <id> --pair` shows it and `Pairing.kt` reads it. Change both together, and the tests of both.

    {"farview":1,"name":"Office","hosts":["192.0.2.7","100.64.0.10"],"port":3389,
     "username":"farview","password":"...","keyboard":"br","certificate":"ab:cd:..."}

`port`, `keyboard` and `certificate` (SHA-256) are optional. The app tries every host and uses the
first that answers. Scanning a computer it already has, by host and port, updates it.

## Learned the hard way

- Testing against a real computer types and clicks on its real screen. Ask first if someone may be
  using it.
- `grdctl rdp set-credentials` crashes when stdin is a pipe, hence `script` in `setup-gnome.sh`.
- GNOME drops the Unicode characters RDP can send when the layout lacks a key for them, so the
  library types with the keys of the computer's layout.
- GNOME can put an accented letter before keys sent just earlier, more so on a busy computer. The
  pauses in `farview.c` were measured; they make it rare, not impossible.
- GNOME refuses an RDP connection that comes right after another one, even one that only checked
  whether the port answers. The library and `--pair` try again, but never after the certificate was
  shown, so a login is not repeated.
- On a busy computer, about 1 in 100 sessions is accepted by GNOME 48 but never started. The library
  gives up after some seconds and the app offers to try again. If a test fails that way, repeat it.
- After several hundred sessions in a row GNOME's service can crash; start the test desktop again.
  Only checking whether the port answers did it no harm (690 times in 45 seconds).
- FreeRDP needs a home folder; on Android the app sets `HOME` before the library starts.
- Defining `FARVIEW_LOG` turns on FreeRDP's messages. They can name the computer: never ship it.
