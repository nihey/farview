# farview

Browser-based remote desktop gateway. `README.md` covers setup; this file covers how it is built.

## Stack

One Node 22 + TypeScript (ESM) package, npm. **No NestJS, GraphQL or database on purpose:** the only
data is a hand-written list of machines.

- `src/server`: Express 5 and `ws`. Relative imports end in `.js`.
- `src/web`: Vite, React 19, Tailwind v4, shadcn/ui (`components/ui`), lucide-react. `@/` is
  `src/web`.
- `guacd` 1.6.0 (Docker) speaks RDP and VNC. Older versions cannot connect to GNOME.

## How a connection works

1. `App.tsx` keeps the open machine id in the URL hash. `Viewer.tsx` creates a `RemoteScreen`.
2. `RemoteScreen` opens `WS /api/connect/:id` through `guacamole-common-js`.
3. `app.ts` checks origin, session and id. `tunnel.ts` checks that the host answers, does the guacd
   handshake with settings from `machines.ts`, then relays text both ways.
4. Failures reach the page as a Guacamole status code in the WebSocket close reason;
   `failure.ts` turns codes into sentences.

## Rules

- **Never commit real names, addresses, accounts or credentials**, in tests and docs too. Use
  `192.0.2.x`, `100.64.0.x` and generic names. `machines.json` and `.env*` stay ignored.
- The browser sends a machine id and nothing else about the target. Host, user and password never
  leave the server; `toPublicMachine` is the only public view.
- `guacd` has no authentication: never publish its port.
- The web service is published on loopback only.

## Learned the hard way

- `grdctl rdp set-credentials` crashes when stdin is a pipe, hence `script` in `setup-gnome.sh`.
- Guacamole element lengths count Unicode code points, not bytes or UTF-16 units.
- guacd may send screen data in the same packet as `ready`; dropping it leaves parts of the screen
  blank.
- Browsers combine dead keys only inside a text field, so typing goes through a hidden textarea.
- Accented letters arrive in the wrong place when keys come without a gap, hence `KeyPacer`. It never
  delays a release, because a key held too long repeats.
