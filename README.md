# farview

See and control your own computers' screens in a window on your Linux desktop or Mac: a private
alternative to AnyDesk and TeamViewer, without a company in the middle.

![The screen of another computer in a window on a Linux desktop](docs/window.png)

```bash
farview              # list your computers and USB phones, and which ones answer
farview office       # open one in a window
farview office -f    # open it in full screen
farview office -m 2  # open its second monitor
farview office --pair   # show a code that adds it to the phone app
farview --overview   # oversee all computers and USB phones in one live window
farview --stats      # show CPU, RAM, swap, temperature and disk across all machines

farview office click 640 400 type "Good morning" look screen.png    # for agents and scripts
farview --overview all.png                                          # one PNG of all allowed screens
farview --mcp        # the same for agents that speak MCP
```

- Mouse, keyboard and clipboard text in both directions.
- Controls Linux with GNOME (Wayland or X11) and macOS. Nothing to install on them: farview uses the
  screen sharing they already have, RDP on GNOME and VNC on macOS.
- Shows every monitor of a computer with GNOME, each in its own window, with the server in
  [step 1](#1-prepare-each-computer-you-want-to-control).
- Sees phones connected over USB (locally or plugged into another computer over SSH): Android phones
  via `adb` (view and touch/keyboard control) and iPhones via `pymobiledevice3` (view-only, rootless).
- Oversees every configured computer monitor and USB phone together in one live window
  (`farview --overview`) or one labeled PNG (`farview --overview all.png`, and the MCP `overview` tool).
- Connects straight to the computer with [Remmina](https://remmina.org), or [FreeRDP](https://www.freerdp.com)
  on a Mac, over your local network or [Tailscale](https://tailscale.com).
- [Native apps](#phone-apps) for Android and iPhone do the same from a phone.
- [Agents](#agents) such as Claude Code and Codex can use the computers and USB phones you allow, several at once.

| Device to see or control   | Status                                                                 |
| -------------------------- | ---------------------------------------------------------------------- |
| Linux, GNOME 46 or later   | Works. Tested with GNOME 48 on Debian 13 and Remmina 1.4.39            |
| macOS                      | **Not tested yet.** Reports are welcome                                |
| Android phone over USB     | Works (view + touch/keyboard control), local or over SSH via `adb`     |
| iPhone over USB            | Works (view-only, rootless), local or over SSH via `pymobiledevice3`   |
| Other desktops and Windows | Not supported, though any RDP or VNC server may work                   |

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

**Linux with GNOME and more than one monitor.** GNOME's own sharing shows only the main one. To reach
all of them, up to four, use `farview-share` instead of `setup-gnome.sh`. On that computer, in a
folder with this repository:

```bash
sudo apt install build-essential cmake curl pkg-config libpipewire-0.3-dev libei-dev libsystemd-dev
hosts/build-screen-server.sh                       # once; FreeRDP and OpenSSL, takes some minutes
openssl rand -hex 16 > share-password
bin/farview-share --setup farview < share-password    # starts now and at every login
```

It records a monitor only while someone is connected to it, and only devices on your Tailscale
network can connect. To use another network, add for example `--address 192.168.0.5 --from
192.168.0.0/24` to the last command. To turn it off, run
`systemctl --user disable --now farview-share`.

**macOS.** Follow [hosts/macos.md](hosts/macos.md). Update macOS before turning on Screen Sharing.

**Phones connected over USB.** Plug the phone into this computer or into another computer you can
reach over SSH (with key-based login, so `ssh` does not prompt for a password):

- **Android** (`"protocol": "android"`): enable USB debugging on the phone and install `adb` on the
  computer the phone is plugged into (`sudo apt install adb`). Works for live viewing, interactive
  clicking/swiping/typing in a window, and agent control.
  - **Without USB (Wi-Fi / Tailscale):** either enable Wireless debugging on Android 11+ and run
    `adb pair <ip>:<pair-port>` once, or plug in over USB once and run `adb tcpip 5555`. Then put
    `"serial": "<phone-ip>:<port>"` in `machines.json` — `farview` runs `adb connect` automatically.
- **iPhone** (`"protocol": "ios"`): trust the computer, turn on Developer Mode (Settings > Privacy &
  Security > Developer Mode), and have `usbmuxd` plus `pymobiledevice3` (e.g.
  `uv tool install pymobiledevice3` or `pipx install pymobiledevice3`, or `uvx` on PATH) on the
  computer the phone is plugged into. View-only, no root required on iOS 17.4+.

Live phone windows and `farview --overview` use Python's `tkinter` (`sudo apt install python3-tk`)
and `ffmpeg` (optional, recommended for smooth H.264 Android video and fast scaling). Each window
shows live FPS per device and lets you tune target FPS with `-` / `+`, via `--fps`, or per device
with `"fps"` in `machines.json`. Overview tiles default to low overseeing FPS (`0.5` fps), skip
unchanged frames to save CPU, and show live CPU, RAM, swap, temperature and disk usage (colored
amber/red when a machine runs hot or low on memory/disk).

### 2. List them

```bash
cp machines.example.json machines.json
chmod 600 machines.json
```

| Field                  | Meaning                                                                        |
| ---------------------- | ------------------------------------------------------------------------------ |
| `id`                   | Short name to type after `farview`: lowercase letters, digits and dashes       |
| `name`                 | The window title                                                               |
| `protocol`             | `rdp` for GNOME, `vnc` for macOS, `android` or `ios` for a USB phone           |
| `host`, `port`         | Address (for phones, optional SSH host when plugged into another computer)     |
| `username`, `password` | Login for RDP/VNC (for phones, `username` is optional SSH user; no `password`) |
| `serial`               | Optional, for phones: adb serial, Wi-Fi `ip:port` for wireless adb, or iOS UDID |
| `fps`                  | Optional: target frames per second for phone and `--overview` windows (0.1–60)  |
| `keyboard`             | Optional, for the phone app: the computer's layout, such as `us` or `br`       |
| `monitors`             | Optional: how many `farview-share` shows. Each uses the port after the last    |

### 3. Install the command

```bash
# Debian and Ubuntu
sudo apt install remmina remmina-plugin-rdp remmina-plugin-vnc remmina-plugin-secret
# Fedora
sudo dnf install remmina remmina-plugins-rdp remmina-plugins-vnc remmina-plugins-secret

# macOS; it opens Linux computers only
brew install freerdp

mkdir -p ~/.local/bin
ln -s "$PWD/bin/farview" ~/.local/bin/farview
```

It needs Python 3.9 or later at `/usr/bin/python3`, and Remmina from your distribution, not from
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
- "Monitor 2" shows the next monitor of a computer that has more than one.
- "Overview" shows all saved computers and monitors together in one live grid with live FPS and per-screen `-` / `+` FPS controls; tapping any screen opens it.
- Live FPS is shown in the session bar too — tap it to tune target FPS (`-` / `+` / `Auto`), or set a default `Target FPS` when editing a computer (or via `"fps"` in `machines.json` when pairing).
- The keyboard types letters with accents, and has Ctrl, Alt, Super, Tab, Esc and arrows.
- The app opens with the phone's fingerprint, face or passcode, and locks again after a minute away.

## Agents

Agents such as Claude Code and Codex can see and control the same Linux computers, with a command or
over [MCP](https://modelcontextprotocol.io), without opening a window. One agent can use several
computers at the same time, and several agents can work on one computer each.

![Three computers, each with a job that an agent has finished](docs/agents.png)

On the Linux computer where the agents run:

```bash
sudo apt install build-essential cmake curl
hosts/build-library.sh           # once; FreeRDP and OpenSSL, takes some minutes
skills/install.sh                # the skills and the MCP server, for Claude Code and Codex
farview office --agents allow    # for each computer that agents may use
```

Then ask an agent, for example: "Use farview to check whether the backup on the office computer is done."

`--agents allow` shows the fingerprint of the computer's certificate and asks you. Compare it as described
under [Security](#security). Agents are then refused, before the password is sent, if the computer
shows another one. It only works in a terminal, so an agent cannot give itself permission. `--agents deny` takes the permission back at once, also from an agent that is working.

**The command.** Several actions in one command run in order, in one session:

```bash
farview office look screen.png
farview office click 640 400 type "Good morning" key ctrl+s wait 1 look screen.png
farview office -m 2 zoom 900 300 400 200 detail.png
```

`farview --help` lists all actions. Places are in the pixels of the picture that `look` saves. It is
smaller than a big screen, because agents shrink big pictures themselves and then click in the wrong
place.

**MCP.** `skills/install.sh` adds the server for you. For any other agent, the command is
`farview --mcp`, over standard input and output:

```json
{ "mcpServers": { "farview": { "command": "farview", "args": ["--mcp"] } } }
```

Every action answers with a picture of the screen after it. A session stays open between actions and closes
after three minutes without any.

**Skills.** They teach an agent what the tools alone do not:

| Skill           | For                                                                   |
| --------------- | --------------------------------------------------------------------- |
| `farview`       | Using one computer well: look, act, check, and when to stop and ask   |
| `farview-fleet` | Splitting work between several computers, with one agent for each     |
| `farview-setup` | Adding a computer, and finding out why one does not work              |

Before you allow agents on a computer:

- **An agent there can do what you can do there**, with everything that is open and signed in. What a web
  page or a message on that screen says can also mislead it. Choose computers where a mistake is not
  a disaster, or watch: open the same computer in a window while it works.
- The agent never gets the address or the password over MCP. An agent that can run any command on your
  computer can read `machines.json` itself, so this keeps the password out of its conversation, not out
  of its reach.
- You share one pointer and one keyboard with it.

## Limits

- **After a restart, someone must log in at the Linux computer itself.** GNOME shares the session
  of a logged-in user, not the login screen.
- **A locked GNOME session cannot be controlled**, and locking it ends the connection. Turn off
  automatic locking under Settings > Privacy > Screen Lock if the computer is somewhere safe.
- A computer that suspends does not answer. See Settings > Power.

## Security

- `machines.json` holds passwords in plain text. Git ignores it. Remmina keeps its own copy in the
  desktop keyring.
- **The first time you open a Linux computer, the fingerprint of its certificate is shown**, and no
  password is sent until you accept. Compare it with `grdctl status` on that computer or, with
  `farview-share`, with
  `openssl x509 -noout -fingerprint -sha256 -in ~/.config/farview-share/freerdp/shadow/shadow.crt`.
  You are asked once for each monitor, and again only if the certificate changes.
- `farview-share` keeps its password as an NT hash, which is weak, in a file only you can read. Give it
  a long random password that you use nowhere else.
- Copied text is shared automatically with the open computer, in both directions.
- The phone apps keep passwords on the phone only: in the Keychain on iPhone, and on Android encrypted
  with a key that never leaves its secure storage. They warn, before sending the password, when a
  computer's certificate changes. The list of recent apps does not show their picture, except on
  Android 12 or earlier.
- VNC does not encrypt the screen. Use it over Tailscale, which does, or on a network you trust.
- The RDP port of GNOME and the VNC port of macOS are open to their local network, protected by their
  passwords. Block them there with a firewall if you do not trust that network. `farview-share` answers
  only on the Tailscale address, unless you choose another.

## Development

```bash
python3 -m unittest discover tests    # needs a C compiler
black -l 100 bin/farview bin/farview-share farview tests mobile
(cd mobile/android && ./gradlew :logic:test)
swift test --package-path mobile/ios/Logic
```

[AGENTS.md](AGENTS.md) has the layout of the project and how to test the phone library.

Issues and pull requests are welcome. Leave real addresses, user names and passwords out of them.
To report a vulnerability, see [SECURITY.md](SECURITY.md).

## License

[MIT](LICENSE)
