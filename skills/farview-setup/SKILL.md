---
name: farview-setup
description: Use when adding a computer to farview, installing farview for agents, or when farview fails with "not answering", "may not use", "another certificate", "refused the user name or the password", "ended the session", "not built yet" or "requires approval".
---

# farview setup

`farview` prints one line per computer: `ready` or `not answering`. The project is the folder that
`readlink -f "$(command -v farview)"` points into; its `README.md` has every command.

## When something fails

| Message                                | Meaning and next step                                                       |
| -------------------------------------- | --------------------------------------------------------------------------- |
| not answering                          | Off, asleep, on another network, or not sharing. Check `tailscale status`, then the sharing on that computer |
| Agents may not use X                   | The user has to allow it, in a terminal: `farview X --agents allow`         |
| another certificate                    | Stop. See below                                                             |
| refused the user name or the password  | `machines.json` needs the sharing login, not the login of the computer. The user corrects it |
| ended the session                      | Its screen may be locked. Someone has to unlock it there                    |
| only control computers over RDP        | It is a Mac. Only a person can open it, with `farview X`                    |
| requires approval, but approval policy is never | Codex refuses the clicks itself. The user adds `default_tools_approval_mode = "approve"` under `[mcp_servers.farview]` in `~/.codex/config.toml`, or allows them when asked |
| the part that agents need is not built | Run `hosts/build-library.sh` on the computer where the agent runs           |

**Another certificate.** The password was not sent. Either sharing was set up again on that computer, or
something else answers at its address. Only comparing tells which. Ask the user to do this:

1. On that computer, at its own keyboard, print the fingerprint: `grdctl status`, or with `farview-share`
   `openssl x509 -noout -fingerprint -sha256 -in ~/.config/farview-share/freerdp/shadow/shadow.crt`
2. Here, in a terminal: `farview X --agents allow`. It shows the fingerprint and asks. Say yes only if both
   are the same.

Do not get around this check, not even to "just look": the password would go to whoever answers. Do not edit
`agents.json` or read the password from `machines.json` either.

## Adding a computer

1. On it: Linux with GNOME runs `hosts/setup-gnome.sh`, or with more than one monitor
   `bin/farview-share --setup`. For a Mac, follow `hosts/macos.md`.
2. Here: add it to `machines.json`, like `machines.example.json`. Let the user type the password into the
   file. It must not go through this conversation or a command line.
3. `farview` must now say `ready`. The user opens it once with `farview X`.
4. For agents: the user runs `farview X --agents allow`.

`skills/install.sh` gives Claude Code and Codex these skills and the MCP server. Start them again afterwards.
