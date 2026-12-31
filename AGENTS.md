# farview

A terminal command that opens one of your own computers in a window. `README.md` covers setup.

- `bin/farview`: the command. Python 3 standard library only, run by `/usr/bin/python3`, so it
  works from any shell; 3.9 on a Mac. It writes a Remmina profile and starts Remmina or, without
  Remmina, gives the options to FreeRDP's `sdl-freerdp`.
- `farview/`: the Python package behind it. `machines.py` reads `machines.json`. The rest is for
  agents, USB phones and overview windows: `session.py` calls the C library with `ctypes`,
  `screen.py` has what can be done with a computer screen, `phones.py` handles USB-connected
  Android (`adb`) and iPhone (`usbmuxd` + `pymobiledevice3`) locally or over SSH, `imaging.py`
  decodes/scales PNGs and composes overview grids, `overview.py` fetches all screens in parallel,
  `viewer.py` shows live `tkinter` windows for phones and the all-screens overview, `agents.py`
  holds permissions and CLI actions, and `mcp.py` runs the MCP server. An action goes in
  `screen.py` (and `phones.py`) and then in both `ACTIONS` and `TOOLS`.
- `skills/`: what agents should know to use farview, as skills. `install.sh` links them for Claude Code
  and Codex and adds the MCP server.
- `bin/farview-share`: shares every monitor of a GNOME computer, for which GNOME's own sharing is
  not enough. Also standard library only. It listens on one port per monitor, starts FreeRDP's shadow
  server on a private socket when a visitor speaks RDP, and passes the bytes on.
- `tests/`: `unittest`, running the real commands against a fake Remmina, FreeRDP and screen server.
- `hosts/`: how to prepare the computers to control. `build-screen-server.sh` builds the shadow server
  with FreeRDP's Mutter support, which distributions leave out. `build-library.sh` builds the library of
  `mobile/core` for the agents of this computer.
- `mobile/core/`: the C library under both phone apps: an RDP session over FreeRDP
  behind the small API in `farview.h`. `build-deps.sh` builds FreeRDP and OpenSSL for each system.
  `picture.c`, which makes pictures for agents, is left out of the apps.
- `mobile/android/`: the Android app, Kotlin and Compose. `logic/` is plain Kotlin with tests and knows
  nothing of Android: gestures, zoom, typing, pairing, certificate trust. `app/` has the screens, the
  storage and `cpp/bridge.c`, which joins it to the library.
- `mobile/ios/`: the iPhone app, Swift and SwiftUI. `Logic/` is the same logic as in Android, as a
  package so that `swift test` runs it on any system; the app compiles its sources itself. `App/` has
  the screens, the storage and `RemoteSession.swift`, which calls the library. Settings are in the
  `.xcconfig` files, not in the project.
- `mobile/tools/`: `test-desktop.sh` runs a private GNOME desktop to test against;
  `make-keymaps.py` writes `core/keymaps.c`.

An earlier version was a web page with a gateway (`guacd`). It was removed on 2026-12-22; commit
`1f57742` is the last one with it.

## Rules

- **Never commit real names, addresses, accounts or credentials**, in tests and docs too. Use
  `192.0.2.x`, `100.64.0.x` and generic names. `machines.json` stays ignored.
- Pass a password to another program through standard input only: any program can read another's
  arguments.
- Keep what Remmina saved in a profile. `WINDOW_DEFAULTS` apply only to a new one.
- `python3 -m unittest discover tests` must pass before a commit. Format with `black -l 100`.
  `test_agents.py` compiles `fake_farview.c`, a computer made up in C, in place of the real library.
- An agent never gets an address, a user name or a password, in an answer or an error.
- Agents may only use a computer after `--agents allow`, and that is for the user to run. Every connection
  checks the certificate saved then.
- Change a skill only after watching an agent fail without the change, on private desktops.
- For `mobile/core`, also run its tests against the private desktop, never a real computer:

      mobile/core/build-deps.sh host
      cmake -S mobile/core -B mobile/.build/core -DFARVIEW_DEPS="$PWD/mobile/.build/host"
      cmake --build mobile/.build/core
      mobile/tools/test-desktop.sh mobile/.build/desktop &
      /usr/bin/python3 -m unittest discover mobile/core/tests

- For `mobile/android`, `./gradlew :logic:test`, then try the app in an emulator against the private
  desktop (the emulator reaches it at `10.0.2.2`).

- For `mobile/ios`, `swift test --package-path mobile/ios/Logic`. Format with
  `xcrun swift format -i -r mobile/ios`. The UI test needs the private desktop at port 3389 of the Mac
  (`ssh -R 3389:127.0.0.1:3390 <mac>`) and a simulator with a face, which must match while it runs:

      xcrun simctl spawn booted notifyutil -s com.apple.BiometricKit.enrollmentChanged 1 \
        -p com.apple.BiometricKit.enrollmentChanged
      xcrun simctl spawn booted notifyutil -p com.apple.BiometricKit_Sim.pearl.match
      TEST_RUNNER_FARVIEW_PASSWORD=... xcodebuild -project mobile/ios/Farview.xcodeproj \
        -scheme Farview -destination 'platform=iOS Simulator,name=iPhone 17' test

- The two apps should behave the same. A change to the logic or the texts of one goes to the other.

## The pairing code

`farview <id> --pair` shows a single computer's code, and `farview --pair` shows a bundle with all
RDP computers in `machines.json` (`{"farview":1,"computers":[...]}`) so the phone can be set up in
one scan. `Pairing.kt` and `Pairing.swift` read both. Change them together, and their tests.

    {"farview":1,"name":"Office","hosts":["192.0.2.7","100.64.0.10"],"port":3389,
     "username":"farview","password":"...","keyboard":"br","monitors":2,"fps":15,"certificate":"ab:cd:..."}

`port`, `keyboard`, `monitors`, `fps` and `certificate` (SHA-256) are optional. Monitor N is at
`port + N - 1`. The app tries every host and uses the first that answers. Scanning a computer it
already has, by host and port, updates it.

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
- The shadow server records from its start, not from the first visitor, and exits at once when its
  monitor does not exist. That is why `farview-share` starts it late and stops it early.
- It takes any connection for a visitor, and the phone apps knock on the port just to see whether the
  computer is on. `farview-share` starts nothing before the first byte of RDP.
- On X11, GNOME records black where a full-screen window is on top of all others, because it shows that
  window straight on the screen. `farview-share` keeps a pixel above it while someone watches. When you
  test sharing, look at the picture, not only at its size.
- On X11 the pointer is not in the picture either, and the shadow server hides the visitor's own, so
  `hosts/screen-server-pointer.patch` makes the visitor draw it. The phone apps always draw theirs: only
  a window on a computer shows this.
- While the visitors' pictures are encoded, GNOME drops what it paints once every buffer is taken. If the
  screen is still after that, visitors kept an old picture: half a typed word, a progress bar at 90%.
  `hosts/screen-server-last-picture.patch` asks for the picture again. To force the loss, fill a terminal
  quickly, `kill -STOP` the screen server meanwhile and `-CONT` it when the terminal is still; hide the cursor,
  because its blinking repaints the screen. Then compare with a screenshot made on the computer itself.
- GNOME replaces its virtual keyboard when the keymap changes, and drops the keys on their way to the old one.
  X11 changes the keymap at the first key after one of another keyboard, so remote typing lost its first letters
  after someone used the computer's own. `hosts/screen-server-lost-keys.patch` keeps each key until GNOME confirms
  it. To force the loss, type a long text while `setxkbmap` switches an option on and off.
- Agents shrink big pictures before they look at them, and then click where they saw something in the
  small one. `screen.py` therefore shrinks them itself and maps the places back.
- `fv_close` drops the keys and clicks not sent yet; wait for `fv_idle` first.
- A fading text cursor makes a computer send its whole screen 40 times a second, with nothing or only the cursor
  changed. Agents waited three seconds after every action for a screen that was never still. `fv_update` now
  tells what really changed, and `Session._is_blinking` leaves out small changes where there were some before.
- A test desktop that ran at a load of 49 stopped answering after clients left while still connecting: GNOME's
  service kept the port, busy, and ignored `kill`. Ten clients killed while connecting did not repeat it.
  If a desktop on the same port then answers with a wrong login, look for the old one.
- FreeRDP needs a home folder; on Android the app sets `HOME` before the library starts.
- Defining `FARVIEW_LOG` turns on FreeRDP's messages. They can name the computer: never ship it.
- iOS offers to save any password typed in a form, and would sync it. `EditScreen` empties the field
  before it closes, which prevents that; `textContentType` did not.
- OpenSSL keeps the folder it was built in inside the app. Build what you publish in a folder whose
  path names nobody.
