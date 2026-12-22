# Preparing a Mac

1. **Update macOS first.** Versions before Tahoe 26.6.1, Sequoia 15.7.9 and Sonoma 14.8.9 have a
   Screen Sharing flaw that lets people in without a password
   ([CVE-2026-65400](https://support.apple.com/148170)), and it is being exploited. Check with
   `sw_vers -productVersion`.
2. Open **System Settings > General > Sharing** and turn on **Screen Sharing**. If **Remote
   Management** is on, turn it off; the two exclude each other.
3. Click the info button next to it and allow access for **Only these users**: your own.
4. Add the Mac to `machines.json` with `"protocol": "vnc"` and your macOS user name and password,
   then run `docker compose restart web` if you use the web page.

Turning Screen Sharing on from the command line is not a substitute for step 2: recent macOS
versions may then only allow watching, not control.

The Mac must be awake. In **System Settings > Battery > Options**, stop it from sleeping
automatically while on the power adapter. After a restart, FileVault keeps the Mac offline until
someone enters the password.
