# farview: design

Status: approved 2026-12-22

## Intent

See and control the screens of personal computers from any device with a
browser, like a private AnyDesk/TeamViewer, without a third-party relay.

## Goals

- A page that lists the machines, shows which are reachable, and opens one.
- Full mouse and keyboard control, clipboard text, fullscreen, touch support.
- Linux (GNOME on Wayland) and macOS hosts.
- Works at home and away through Tailscale.

## Non-goals (first version)

File transfer, sound, wake-on-LAN, multiple users, control of a locked GNOME
session, connecting to a Linux host that nobody has logged into since boot.

## Must not happen

- Real addresses, usernames, passwords or certificates in the repository.
- The gateway being reachable from the internet or from the plain LAN.
- A browser being able to choose an arbitrary host to connect to.

## Approaches

1. **Browser gateway on Apache Guacamole's `guacd` (chosen).** Uses the screen
   sharing already built into GNOME (RDP) and macOS (VNC). Works on phones.
   Depends on guacd being compatible with both servers.
2. **Native client with saved profiles (Remmina).** Least work, but only on
   desktops, and not a project of its own.
3. **Own capture agent with WebRTC.** Best latency potential, but means writing
   capture, encoding and input injection for each system.

## Design

- `guacd` 1.6.0 in Docker: speaks RDP/VNC to the hosts.
- One Node 22 + TypeScript service: login, machine list with reachability,
  and a WebSocket that joins the browser to `guacd`. Serves the web page.
- The browser sends only a machine id. The server looks up host and credentials,
  which never leave the server.
- Machines live in a git-ignored `machines.json`; secrets in `.env`.
  The repository has `machines.example.json` and `.env.example`.
- Published only on the tailnet, over HTTPS, with `tailscale serve`; the service
  itself listens on loopback. A password is required on top of that.
- No database: there is nothing to store.

## Risks, tested first

- guacd 1.6.0 against GNOME 48's RDP server: 1.6.0 added the graphics pipeline
  GNOME requires, but the upstream GNOME bug report is still open.
- guacd against macOS 26 Screen Sharing: no published confirmation.
- macOS before 26.6.1 has a Screen Sharing login bypass (CVE-2026-65400).
  Do not enable Screen Sharing on an older version.
