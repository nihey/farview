# farview

Remote desktop for your own computers: a web page with a gateway, and a terminal command. `README.md` covers setup; this file covers how it is built.

## Stack

One Node 22 + TypeScript (ESM) package, npm. **No NestJS, GraphQL or database on purpose:** the only
data is a hand-written list of machines.

- `src/server`: Express 5 and `ws`. Relative imports end in `.js`.
- `src/web`: Vite, React 19, Tailwind v4, shadcn/ui (`components/ui`), lucide-react. `@/` is
  `src/web`.
- `bin/farview`: the terminal command. Python 3 standard library only, so it runs from any shell
  without Node. It writes a Remmina profile and starts Remmina; it shares only `machines.json` with the
  web page. Tests are in `src/cli` and use a fake Remmina.
- `guacd` 1.6.0 (Docker) speaks RDP and VNC. Older versions cannot connect to GNOME.

## How a connection works

1. `App.tsx` keeps the open machine id in the URL hash. `Viewer.tsx` creates a `RemoteScreen`.
2. `RemoteScreen` opens `WS /api/connect/:id` through `guacamole-common-js`.
3. `app.ts` checks origin, session and id. `tunnel.ts` checks that the host answers, does the guacd
   handshake with settings from `machines.ts`, then relays text both ways.
4. Failures reach the page as a code in the WebSocket close reason: Guacamole status codes, and 9001
   for a computer that is off. `failure.ts` turns codes into sentences.
5. The heartbeat in `app.ts` ends connections whose browser vanished or whose session ended.

## Rules

- **Never commit real names, addresses, accounts or credentials**, in tests and docs too. Use
  `192.0.2.x`, `100.64.0.x` and generic names. `machines.json` and `.env*` stay ignored.
- The browser sends a machine id and nothing else about the target. Host, user and password never
  leave the server; `toPublicMachine` is the only public view.
- Nothing from the browser reaches guacd before its `ready`; otherwise the browser could answer the
  handshake itself and choose any host.
- The command passes a password to Remmina through standard input only, never as an argument.
- `guacd` has no authentication: never publish its port.
- The web service is published on loopback only.

## Learned the hard way

- Testing against a real computer types and clicks on its real screen. Ask first if someone may be
  using it.
- `grdctl rdp set-credentials` crashes when stdin is a pipe, hence `script` in `setup-gnome.sh`.
- Guacamole element lengths count Unicode code points, not bytes or UTF-16 units.
- guacd may send screen data in the same packet as `ready`; dropping it leaves parts of the screen
  blank.
- GNOME sends the first picture about 2 seconds after connecting, so "connected" is not "visible".
- guacd reports a wrong VNC password as 519, "not found".
- guacamole-common-js touch handlers keep their own pointer position; rescaling the display must
  rescale it too.
- Browsers combine dead keys only inside a text field, so typing goes through a hidden textarea.
- Accented letters arrive in the wrong place when keys come without a gap, hence `KeyPacer`. It never
  delays a release, because a key held too long repeats.
