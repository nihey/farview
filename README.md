# farview

See and control your own computers' screens, in a window on a Linux desktop or in any browser: a
private alternative to AnyDesk and TeamViewer, without a company in the middle.

- Mouse, keyboard with accents, clipboard text in both directions, full screen.
- In the browser, works on a phone: trackpad or direct touch, zoom that follows the pointer, on-screen keyboard.
- Linux with GNOME (Wayland or X11) and macOS. Nothing to install on them: farview uses the screen
  sharing they already have.

```
farview command ──────────────────────────────┬─RDP──> Linux (GNOME)
                                              └─VNC──> macOS

browser ──HTTPS/WebSocket──> farview ──> guacd ──RDP──> Linux (GNOME)
          (tailnet only)                       └─VNC──> macOS
```

## Setup

The `farview` command needs only step 1, a `machines.json` and
[Remmina](#open-a-window-from-the-terminal). The rest is for the web page.

For the web page you need one always-on machine with Docker and [Tailscale](https://tailscale.com), called the
gateway below. Every device involved must be on the same tailnet.

### 1. Prepare each computer

**Linux with GNOME 46 or later.** Copy `hosts/setup-gnome.sh` to it and run it there as the desktop
user, while logged in at its screen:

```bash
openssl rand -base64 24 > rdp-password
./setup-gnome.sh farview < rdp-password
```

Copy the password into `machines.json` in step 2, then delete the `rdp-password` file.

**macOS.** Follow [hosts/macos.md](hosts/macos.md). Update macOS before turning on Screen Sharing.

### 2. Configure the gateway

```bash
cp .env.example .env                          # set FARVIEW_PASSWORD
cp machines.example.json machines.json        # list your computers
chmod 600 .env machines.json
```

| Field in `machines.json` | Meaning                                                                                                   |
| ------------------------ | --------------------------------------------------------------------------------------------------------- |
| `id`                     | Short name for the address bar: lowercase letters, digits and dashes                                      |
| `name`                   | What the page shows                                                                                       |
| `protocol`               | `rdp` for GNOME, `vnc` for macOS                                                                          |
| `host`, `port`           | Tailscale address; the port defaults to 3389 or 5900                                                      |
| `username`, `password`   | The RDP login chosen above, or the macOS user                                                             |
| `keyboardLayout`         | RDP only: the layout set on the computer, such as `pt-br-qwerty`                                          |
| `certFingerprint`        | RDP only, optional: `sha256:` plus the fingerprint from `grdctl status`; any other certificate is refused |

A wrong `keyboardLayout` loses accents and moves symbols around. The accepted values are listed in
`src/server/machines.ts`.

The container runs as user 1000. If your own user id differs, give that user read access to
`machines.json`.

### 3. Start it

```bash
docker compose up -d --build
tailscale serve --bg 8470
```

The first time, `tailscale serve` prints a link: the owner of the tailnet must open it once to allow
Serve. `tailscale serve status` then shows the address to open.

After changing `machines.json`, run `docker compose restart web`. After changing `.env`, run
`docker compose up -d`. If the page does not open, `docker compose logs web` says why.

## Open a window from the terminal

On a Linux desktop, this connects straight to the computer: no browser, no Docker, no gateway.

```bash
sudo apt install remmina remmina-plugin-rdp remmina-plugin-vnc remmina-plugin-secret
ln -s "$PWD/bin/farview" ~/.local/bin/farview
```

```bash
farview              # list your computers and which ones answer
farview office       # open one in a window
farview office -f    # open it in full screen
```

It reads `machines.json` from this folder, or from the path in `FARVIEW_MACHINES`, each time it runs.
Window settings you change in Remmina are kept. Remmina stores the password in the desktop keyring.

`keyboardLayout` is not used here. With a `certFingerprint`, Remmina shows the computer's fingerprint
and asks you to accept it; without one, it connects without checking.

## Limits

- **After a restart, someone must log in at the Linux computer itself.** GNOME shares the session
  of a logged-in user, not the login screen.
- **A locked GNOME session cannot be controlled**, and locking it ends the connection. Turn off
  automatic locking under Settings > Privacy > Screen Lock if the computer is somewhere safe.
- No file transfer and no sound.

## Security

- farview listens on loopback only. `tailscale serve` adds HTTPS and limits it to your tailnet.
  Do not use `tailscale funnel` with it: that publishes it to the internet.
- A password is needed on top of that. Five wrong attempts lock the login for a minute.
- Signing out, or 12 hours after signing in, open screens close within 15 seconds.
- **Copied text is shared automatically.** Returning to the farview window sends this device's
  clipboard to the open computer, and text copied there comes back.
- `machines.json` holds passwords in plain text. It is ignored by Git and never sent to the
  browser, which only ever names a machine by its `id`.
- The computers' own RDP and VNC ports are open to their local network too, protected by their
  passwords. Block them there with a firewall if you do not trust that network.

## Development

```bash
npm ci
docker run --rm -d --name guacd -p 127.0.0.1:4822:4822 guacamole/guacd:1.6.0
npm run dev:server    # in one terminal
npm run dev:web       # in another
```

`npm test`, `npm run typecheck`, `npm run lint` and `npm run format:check` must pass before a commit.
