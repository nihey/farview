# farview

See and control your own computers' screens in a window on your Linux desktop: a private alternative
to AnyDesk and TeamViewer, without a company in the middle.

```bash
farview              # list your computers and which ones answer
farview office       # open one in a window
farview office -f    # open it in full screen
farview office --pair   # show a code that adds it to the phone app
```

- Mouse, keyboard and clipboard text in both directions.
- Controls Linux with GNOME (Wayland or X11) and macOS. Nothing to install on them: farview uses the
  screen sharing they already have, RDP on GNOME and VNC on macOS.
- Connects straight to the computer with [Remmina](https://remmina.org), over your local network or
  [Tailscale](https://tailscale.com).
- [Native apps](#phone-apps) for Android and iPhone do the same from a phone.

| Computer to control        | Status                                                           |
| -------------------------- | ---------------------------------------------------------------- |
| Linux, GNOME 46 or later   | Works. Tested with GNOME 48 on Debian 13 and Remmina 1.4.39      |
| macOS                      | **Not tested yet.** Reports are welcome                          |
| Other desktops and Windows | Not supported, though any RDP or VNC server may work             |

## Setup

```bash
git clone https://github.com/nihey/farview.git
cd farview
```

### 1. Prepare each computer you want to control

**Linux with GNOME 46 or later.** Copy `hosts/setup-gnome.sh` to it and run it there as the desktop
user, while logged in at its screen:

```bash
openssl rand -base64 24 > rdp-password
./setup-gnome.sh farview < rdp-password
```

Copy the password into `machines.json` in step 2, then delete the `rdp-password` file.

**macOS.** Follow [hosts/macos.md](hosts/macos.md). Update macOS before turning on Screen Sharing.

### 2. List them

```bash
cp machines.example.json machines.json
chmod 600 machines.json
```

| Field                  | Meaning                                                                        |
| ---------------------- | ------------------------------------------------------------------------------ |
| `id`                   | Short name to type after `farview`: lowercase letters, digits and dashes       |
| `name`                 | The window title                                                               |
| `protocol`             | `rdp` for GNOME, `vnc` for macOS                                               |
| `host`, `port`         | Address, such as the Tailscale one; the port defaults to 3389 or 5900          |
| `username`, `password` | The RDP login chosen above, or the macOS user                                  |
| `keyboard`             | Optional, for the phone app: the computer's layout, such as `us` or `br`       |

### 3. Install the command

```bash
# Debian and Ubuntu
sudo apt install remmina remmina-plugin-rdp remmina-plugin-vnc remmina-plugin-secret
# Fedora
sudo dnf install remmina remmina-plugins-rdp remmina-plugins-vnc remmina-plugins-secret

mkdir -p ~/.local/bin
ln -s "$PWD/bin/farview" ~/.local/bin/farview
```

It needs Python 3.10 or later at `/usr/bin/python3`, and Remmina from your distribution, not from
Flatpak or Snap. It reads `machines.json` from this folder each time it runs, or the file named in `FARVIEW_MACHINES`.
Window settings you change in Remmina are kept.

## Phone apps

Native apps for Android 8.0 and iOS 16, or later, that control the Linux computers. They connect
straight to them, so the phone must be on the same network or on the same Tailscale network. macOS is
not supported in them yet.

There is no download yet. To build the **Android** app you need the Android SDK, NDK 27.1.12297006
and JDK 21:

```bash
export ANDROID_HOME=~/Android/Sdk ANDROID_NDK_HOME=~/Android/Sdk/ndk/27.1.12297006
mobile/core/build-deps.sh android-arm64    # once; FreeRDP and OpenSSL, takes some minutes
cd mobile/android
./gradlew :app:assembleRelease
adb install app/build/outputs/apk/release/app-release.apk
```

To build the **iPhone** app you need a Mac with Xcode 16 or later, CMake and an Apple Developer team:

```bash
mobile/core/build-deps.sh ios              # once
echo "DEVELOPMENT_TEAM = ABCDE12345" > mobile/ios/Local.xcconfig    # your team
open mobile/ios/Farview.xcodeproj          # choose your iPhone and press Run
```

Then install `qrencode` (`sudo apt install qrencode`), run `farview <computer> --pair`, and scan the
code in the app. **The code holds the password of the computer**, so show it to nobody else. You can
also type the details in.

- One finger moves the pointer like a trackpad, or touches the screen directly: the "Touch" button
  changes it. Tap to click, two fingers to scroll or zoom, long press for a right click, or long
  press and move to drag.
- The keyboard types letters with accents, and has Ctrl, Alt, Super, Tab, Esc and arrows.
- The app opens with the phone's fingerprint, face or passcode, and locks again after a minute away.

## Limits

- **After a restart, someone must log in at the Linux computer itself.** GNOME shares the session
  of a logged-in user, not the login screen.
- **A locked GNOME session cannot be controlled**, and locking it ends the connection. Turn off
  automatic locking under Settings > Privacy > Screen Lock if the computer is somewhere safe.

## Security

- `machines.json` holds passwords in plain text. Git ignores it. Remmina keeps its own copy in the
  desktop keyring.
- **The first time you open a Linux computer, Remmina shows the fingerprint of its certificate** and
  sends no password until you accept. Compare it with `grdctl status` on that computer. It asks again
  only if the certificate changes.
- Copied text is shared automatically with the open computer, in both directions.
- The phone apps keep passwords on the phone only: in the Keychain on iPhone, and on Android encrypted
  with a key that never leaves its secure storage. They warn, before sending the password, when a
  computer's certificate changes. The list of recent apps does not show their picture, except on
  Android 12 or earlier.
- VNC does not encrypt the screen. Use it over Tailscale, which does, or on a network you trust.
- The computers' RDP and VNC ports are open to their local network, protected by their passwords.
  Block them there with a firewall if you do not trust that network.

## Development

```bash
python3 -m unittest discover tests
black -l 100 bin/farview tests
(cd mobile/android && ./gradlew :logic:test)
swift test --package-path mobile/ios/Logic
```

[AGENTS.md](AGENTS.md) has the layout of the project and how to test the phone library.

Issues and pull requests are welcome. Leave real addresses, user names and passwords out of them.
To report a vulnerability, see [SECURITY.md](SECURITY.md).

## License

[MIT](LICENSE)
