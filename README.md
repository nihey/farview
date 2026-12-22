# farview

See and control your own computers' screens in a window on your Linux desktop: a private alternative
to AnyDesk and TeamViewer, without a company in the middle.

```bash
farview              # list your computers and which ones answer
farview office       # open one in a window
farview office -f    # open it in full screen
```

- Mouse, keyboard and clipboard text in both directions.
- Controls Linux with GNOME (Wayland or X11) and macOS. Nothing to install on them: farview uses the
  screen sharing they already have, RDP on GNOME and VNC on macOS.
- Connects straight to the computer with [Remmina](https://remmina.org), over your local network or
  [Tailscale](https://tailscale.com).

## Setup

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
| `certFingerprint`      | RDP only, optional: if set, Remmina shows the computer's fingerprint to accept |

### 3. Install the command

```bash
sudo apt install remmina remmina-plugin-rdp remmina-plugin-vnc remmina-plugin-secret
ln -s "$PWD/bin/farview" ~/.local/bin/farview
```

It reads `machines.json` from this folder each time it runs, or the file named in `FARVIEW_MACHINES`.
Window settings you change in Remmina are kept.

## Limits

- **After a restart, someone must log in at the Linux computer itself.** GNOME shares the session
  of a logged-in user, not the login screen.
- **A locked GNOME session cannot be controlled**, and locking it ends the connection. Turn off
  automatic locking under Settings > Privacy > Screen Lock if the computer is somewhere safe.

## Security

- `machines.json` holds passwords in plain text. Git ignores it. Remmina keeps its own copy in the
  desktop keyring.
- Copied text is shared automatically with the open computer, in both directions.
- Without a `certFingerprint`, the RDP connection does not check that it reached the right computer.
  Over Tailscale, the network already does.
- The computers' RDP and VNC ports are open to their local network, protected by their passwords.
  Block them there with a firewall if you do not trust that network.

## Development

```bash
python3 -m unittest discover tests
```
