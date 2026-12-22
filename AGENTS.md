# farview

A terminal command that opens one of your own computers in a window. `README.md` covers setup.

- `bin/farview`: the whole program. Python 3 standard library only, run by `/usr/bin/python3`, so it
  works from any shell. It writes a Remmina profile and starts Remmina.
- `tests/`: `unittest`, running the real command against a fake Remmina.
- `hosts/`: how to prepare the computers to control.

An earlier version was a web page with a gateway (`guacd`). It was removed on 2026-12-22; commit
`1f57742` is the last one with it.

## Rules

- **Never commit real names, addresses, accounts or credentials**, in tests and docs too. Use
  `192.0.2.x`, `100.64.0.x` and generic names. `machines.json` stays ignored.
- Pass a password to Remmina through standard input only: any program can read another's arguments.
- Keep what Remmina saved in a profile. `WINDOW_DEFAULTS` apply only to a new one.
- `python3 -m unittest discover tests` must pass before a commit. Format with `black -l 100`.

## Learned the hard way

- Testing against a real computer types and clicks on its real screen. Ask first if someone may be
  using it.
- `grdctl rdp set-credentials` crashes when stdin is a pipe, hence `script` in `setup-gnome.sh`.
