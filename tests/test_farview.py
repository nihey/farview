"""Runs the real command against a fake Remmina. Needs only the standard library."""

import hashlib
import json
import os
import re
import socket
import ssl
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path

COMMAND = Path(__file__).resolve().parent.parent / "bin/farview"

# Logs its arguments and, when given a password, its input.
FAKE_REMMINA = """#!/bin/sh
PATH=/usr/bin:/bin
echo "$*" >> "$LOG.args"
case "$*" in *--update-profile*) cat >> "$LOG.stdin" ;; esac
"""
FAKE_FREERDP = """#!/bin/sh
PATH=/usr/bin:/bin
echo "$*" > "$LOG.freerdp-args"
cat > "$LOG.freerdp.new"
mv "$LOG.freerdp.new" "$LOG.freerdp"
"""
FAKE_QRENCODE = """#!/bin/sh
PATH=/usr/bin:/bin
echo "$*" > "$LOG.qr-args"
cat > "$LOG.qr"
echo THE-CODE
"""
SECRET = "machine-secret"


class FarviewCase(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory(prefix="farview-test-")
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name)
        self.host = socket.create_server(("127.0.0.1", 0))
        self.addCleanup(self.host.close)
        self.port = self.host.getsockname()[1]
        self.environment: dict = {}
        self.install("remmina", FAKE_REMMINA)
        self.write_machines(
            self.machine("linux"),
            self.machine("mac", protocol="vnc"),
            self.machine("off", port=1),
        )

    def machine(self, id: str, **extra: object) -> dict:
        return {
            "id": id,
            "name": id.upper(),
            "protocol": "rdp",
            "host": "127.0.0.1",
            "port": self.port,
            "username": "user",
            "password": SECRET,
            **extra,
        }

    def write_machines(self, *machines: dict) -> None:
        (self.dir / "machines.json").write_text(json.dumps(machines))

    def install(self, name: str, script: str) -> None:
        path = self.dir / name
        path.write_text(script)
        path.chmod(0o755)

    def env(self) -> dict:
        return {
            # Not /usr/bin, which may hold the real Remmina.
            "PATH": str(self.dir),
            "HOME": str(self.dir),
            "LOG": str(self.dir / "log"),
            "FARVIEW_MACHINES": str(self.dir / "machines.json"),
            **self.environment,
        }

    def farview(self, *arguments: str, **options: object) -> subprocess.CompletedProcess:
        return subprocess.run(
            [COMMAND, *arguments],
            env=self.env(),
            capture_output=True,
            text=True,
            timeout=20,
            **options,
        )

    def profile(self, id: str) -> Path:
        return self.dir / f".local/share/farview/{id}.remmina"

    def logged(self, kind: str) -> str:
        path = self.dir / f"log.{kind}"
        return path.read_text() if path.exists() else ""

    def opened(self) -> str:
        """Waits for the window, which the command does not wait for."""
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            for line in self.logged("args").splitlines():
                if " -c " in line:
                    return line
            time.sleep(0.01)
        self.fail("Remmina was not asked to connect")

    def assert_refused(self, result: subprocess.CompletedProcess, message: str) -> None:
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, "")
        self.assertRegex(result.stderr, f"^farview: .*{message}")
        self.assertNotIn(SECRET, result.stderr)
        self.assertNotIn(" -c ", self.logged("args"))


class AnsweringCase(FarviewCase):
    """Its computers show a certificate, as real ones do before the login."""

    def setUp(self) -> None:
        super().setUp()
        self.turned_away = 0
        self.certificate = self.answer_like_a_computer()

    def answer_like_a_computer(self) -> bytes:
        """The start of RDP: agree on TLS, then show a certificate."""
        key, certificate = self.dir / "key.pem", self.dir / "certificate.pem"
        subprocess.run(
            [
                "openssl",
                "req",
                "-x509",
                "-newkey",
                "ec",
                "-pkeyopt",
                "ec_paramgen_curve:prime256v1",
                "-nodes",
                "-subj",
                "/CN=test",
            ]
            + ["-keyout", key, "-out", certificate],
            check=True,
            capture_output=True,
        )
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(certificate, key)

        def serve() -> None:
            while True:
                try:
                    client, _ = self.host.accept()
                except OSError:
                    return
                with client:
                    if len(client.recv(64)) < 19:
                        continue
                    if self.turned_away:
                        self.turned_away -= 1
                        continue
                    client.sendall(bytes.fromhex("030000130ed000001234000200080002000000"))
                    try:
                        with context.wrap_socket(client, server_side=True) as secure:
                            secure.recv(1)
                    except OSError:
                        pass

        threading.Thread(target=serve, daemon=True).start()
        return ssl.PEM_cert_to_DER_cert(certificate.read_text())


class FarviewTest(FarviewCase):
    def test_lists_the_computers_and_which_ones_answer(self) -> None:
        result = self.farview()
        self.assertEqual(result.returncode, 0)
        self.assertRegex(result.stdout, re.compile(r"^linux\s+LINUX\s+ready$", re.M))
        self.assertRegex(result.stdout, re.compile(r"^off\s+OFF\s+not answering$", re.M))

    def test_opens_a_window_with_a_private_profile(self) -> None:
        self.assertEqual(self.farview("linux").returncode, 0)
        self.assertIn(f"-c {self.profile('linux')}", self.opened())
        self.assertEqual(self.profile("linux").stat().st_mode & 0o777, 0o600)
        lines = self.profile("linux").read_text().splitlines()
        self.assertIn("protocol=RDP", lines)
        self.assertIn(f"server=127.0.0.1:{self.port}", lines)
        self.assertIn("username=user", lines)

    def test_hands_over_the_password_only_through_standard_input(self) -> None:
        self.farview("mac")
        self.opened()
        self.assertEqual(self.logged("stdin"), f"{SECRET}\n")
        self.assertNotIn(SECRET, self.logged("args"))
        self.assertNotIn(SECRET, self.profile("mac").read_text())
        self.assertIn("protocol=VNC", self.profile("mac").read_text().splitlines())

    def test_keeps_the_window_settings_saved_by_remmina(self) -> None:
        self.farview("linux")
        content = self.profile("linux").read_text()
        content = content.replace("viewmode=1", "viewmode=4").replace("=user", "=old")
        self.profile("linux").write_text(content)
        self.farview("linux")
        lines = self.profile("linux").read_text().splitlines()
        self.assertIn("viewmode=4", lines)
        self.assertIn("username=user", lines)

    def test_opens_in_full_screen_on_request(self) -> None:
        self.farview("linux", "--fullscreen")
        self.assertIn("--enable-fullscreen", self.opened())

    def test_never_skips_the_certificate_check(self) -> None:
        self.farview("linux")
        self.assertIn("cert_ignore=0", self.profile("linux").read_text().splitlines())

    def test_refuses_a_computer_that_is_off_or_unknown(self) -> None:
        self.assert_refused(self.farview("off"), "OFF is not answering")
        self.assert_refused(self.farview("nope"), "nope.*linux, mac, off")

    def test_explains_what_is_wrong_in_machines_json(self) -> None:
        incomplete = self.machine("linux")
        del incomplete["host"]
        self.write_machines(incomplete)
        self.assert_refused(self.farview("linux"), 'linux.* has no "host"')

        self.write_machines(self.machine("linux", protocol="ssh"))
        self.assert_refused(self.farview("linux"), 'linux.*"rdp", "vnc", "android" or "ios"')

        self.write_machines(self.machine("../linux"))
        self.assert_refused(self.farview(), '"id" may only have')

        (self.dir / "machines.json").write_text(json.dumps(self.machine("linux")))
        self.assert_refused(self.farview("linux"), "must hold a list")

        (self.dir / "machines.json").write_text(f'[{{"password": "{SECRET}"')
        self.assert_refused(self.farview("linux"), "not valid JSON")

        (self.dir / "machines.json").unlink()
        self.assert_refused(self.farview("linux"), "does not exist")

    def test_explains_a_missing_or_failing_remmina(self) -> None:
        self.install("remmina", "#!/bin/sh\nexit 3\n")
        self.assert_refused(self.farview("linux"), "could not save the settings for LINUX")

        (self.dir / "remmina").unlink()
        self.assert_refused(self.farview("linux"), "Remmina is not installed")

    def test_opens_another_monitor_on_the_next_port(self) -> None:
        self.write_machines(self.machine("desk", port=self.port - 1, monitors=2))
        self.assertEqual(self.farview("desk", "--monitor", "2").returncode, 0)
        self.assertIn(f"-c {self.profile('desk-monitor-2')}", self.opened())
        lines = self.profile("desk-monitor-2").read_text().splitlines()
        self.assertIn(f"server=127.0.0.1:{self.port}", lines)
        self.assertIn("name=DESK, monitor 2", lines)

    def test_opens_each_monitor_in_its_own_window(self) -> None:
        """Remmina puts the connections of one group in the tabs of one window."""
        self.write_machines(self.machine("desk", port=self.port - 1, monitors=2))
        self.farview("desk", "--monitor", "2")
        content = self.profile("desk-monitor-2").read_text()
        self.assertIn("group=desk-monitor-2", content.splitlines())

        # Also in a profile from before, which Remmina saved without a group.
        self.profile("desk-monitor-2").write_text(content.replace("=desk-monitor-2", "="))
        self.farview("desk", "--monitor", "2")
        content = self.profile("desk-monitor-2").read_text()
        self.assertIn("group=desk-monitor-2", content.splitlines())

        # But not over a group chosen by hand.
        self.profile("desk-monitor-2").write_text(content.replace("=desk-monitor-2", "=Work"))
        self.farview("desk", "--monitor", "2")
        self.assertIn("group=Work", self.profile("desk-monitor-2").read_text().splitlines())

    def test_the_first_monitor_is_the_computer_itself(self) -> None:
        self.write_machines(self.machine("desk", monitors=2))
        self.farview("desk", "--monitor", "1")
        self.assertIn(f"-c {self.profile('desk')}", self.opened())

    def test_refuses_a_monitor_that_is_not_there(self) -> None:
        self.write_machines(self.machine("desk", monitors=2), self.machine("linux"))
        self.assert_refused(self.farview("desk", "--monitor", "3"), "DESK has 2 monitors")
        self.assert_refused(self.farview("desk", "--monitor", "0"), "DESK has 2 monitors")
        self.assert_refused(
            self.farview("linux", "--monitor", "2"), 'LINUX has 1 monitor.*"monitors"'
        )
        self.write_machines(self.machine("desk", monitors="two"))
        self.assert_refused(self.farview("desk"), '"monitors" must be a number from 1 to 4')


class FreeRdpTest(FarviewCase):
    """Without Remmina, as on a Mac."""

    def setUp(self) -> None:
        super().setUp()
        (self.dir / "remmina").unlink()
        self.install("sdl-freerdp", FAKE_FREERDP)

    def given(self) -> list:
        deadline = time.monotonic() + 10
        while not self.logged("freerdp"):
            self.assertLess(time.monotonic(), deadline, "FreeRDP was not started")
            time.sleep(0.01)
        return self.logged("freerdp").splitlines()

    def test_opens_a_window_and_hides_the_password(self) -> None:
        result = self.farview("linux")
        self.assertEqual(result.returncode, 0, result.stderr)
        given = self.given()
        self.assertIn(f"/v:127.0.0.1:{self.port}", given)
        self.assertIn("/u:user", given)
        self.assertIn(f"/p:{SECRET}", given)
        self.assertIn("/t:LINUX", given)
        # The other way around, FreeRDP opens a 4:3 window and squeezes the picture into it.
        self.assertIn("/size:1280x720", given)
        self.assertIn("/smart-sizing", given)
        self.assertNotIn("/f", given)
        self.assertEqual(self.logged("freerdp-args"), "/args-from:stdin\n")

    def test_never_skips_the_certificate_check(self) -> None:
        self.farview("linux")
        self.assertFalse([each for each in self.given() if "cert" in each])

    def test_opens_another_monitor_in_full_screen(self) -> None:
        self.write_machines(self.machine("desk", port=self.port - 1, monitors=2))
        self.farview("desk", "-m", "2", "-f")
        given = self.given()
        self.assertIn(f"/v:127.0.0.1:{self.port}", given)
        self.assertIn("/t:DESK, monitor 2", given)
        self.assertIn("/f", given)

    def test_refuses_a_line_break_that_would_add_options(self) -> None:
        self.write_machines(self.machine("linux", password="a\n/cert:ignore"))
        self.assert_refused(self.farview("linux"), "line break")

    def test_says_when_the_window_does_not_open(self) -> None:
        self.install("sdl-freerdp", "#!/bin/sh\nexit 3\n")
        self.assert_refused(self.farview("linux"), "FreeRDP stopped at once")

    def test_cannot_open_a_mac(self) -> None:
        self.assert_refused(self.farview("mac"), "needs Remmina")


class PairTest(AnsweringCase):
    def setUp(self) -> None:
        super().setUp()
        self.install("qrencode", FAKE_QRENCODE)

    def test_shows_a_code_with_all_the_phone_needs(self) -> None:
        self.write_machines(self.machine("linux", keyboard="br"))
        result = self.farview("--pair", "linux")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("THE-CODE", result.stdout)
        fingerprint = hashlib.sha256(self.certificate).hexdigest()
        self.assertEqual(
            json.loads((self.dir / "log.qr").read_text()),
            {
                "farview": 1,
                "name": "LINUX",
                "hosts": ["127.0.0.1"],
                "port": self.port,
                "username": "user",
                "password": SECRET,
                "keyboard": "br",
                "certificate": re.sub("(..)(?=.)", r"\1:", fingerprint),
            },
        )

    def test_tries_again_when_turned_away(self) -> None:
        """GNOME does that to whoever comes right after another connection."""
        self.turned_away = 2
        result = self.farview("--pair", "linux")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_gives_up_on_a_computer_without_rdp(self) -> None:
        self.turned_away = 99
        self.assert_refused(self.farview("--pair", "linux"), "did not show its certificate")

    def test_leaves_out_an_unknown_keyboard(self) -> None:
        self.farview("--pair", "linux")
        self.assertNotIn("keyboard", json.loads((self.dir / "log.qr").read_text()))

    def test_tells_how_many_monitors_there_are(self) -> None:
        self.write_machines(self.machine("linux", monitors=3))
        self.farview("--pair", "linux")
        self.assertEqual(json.loads((self.dir / "log.qr").read_text())["monitors"], 3)

    def test_includes_optional_fps(self) -> None:
        self.write_machines(self.machine("linux", fps=15))
        self.farview("--pair", "linux")
        self.assertEqual(json.loads((self.dir / "log.qr").read_text())["fps"], 15)

    def test_hides_the_password_from_other_programs(self) -> None:
        result = self.farview("--pair", "linux")
        self.assertNotIn(SECRET, (self.dir / "log.qr-args").read_text())
        self.assertNotIn(SECRET, result.stdout + result.stderr)

    def test_opens_no_window(self) -> None:
        self.farview("--pair", "linux")
        self.assertFalse((self.dir / "log.args").exists())

    def test_pairs_all_rdp_computers_at_once(self) -> None:
        self.write_machines(
            self.machine("linux", keyboard="br", monitors=2),
            self.machine("mac", protocol="vnc"),
            self.machine("off", host="127.0.0.1", port=1),
        )
        result = self.farview("--pair")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("THE-CODE", result.stdout)
        payload = json.loads((self.dir / "log.qr").read_text())
        self.assertEqual(payload["farview"], 1)
        self.assertEqual([c["name"] for c in payload["computers"]], ["LINUX", "OFF"])
        self.assertIn("certificate", payload["computers"][0])
        self.assertNotIn("certificate", payload["computers"][1])
        self.assertEqual(payload["computers"][0]["monitors"], 2)

    def test_explains_what_stops_it(self) -> None:
        for computer, reason in (("mac", "RDP"), ("off", "not answering")):
            with self.subTest(computer=computer):
                result = self.farview("--pair", computer)
                self.assertEqual(result.returncode, 1, result)
                self.assertIn(reason, result.stderr)
                self.assertNotIn("Traceback", result.stderr)
        (self.dir / "qrencode").unlink()
        self.assertIn("qrencode is not installed", self.farview("--pair", "linux").stderr)
        self.write_machines(self.machine("mac", protocol="vnc"))
        result = self.farview("--pair")
        self.assertEqual(result.returncode, 1, result)
        self.assertIn("RDP", result.stderr)


if __name__ == "__main__":
    unittest.main()
