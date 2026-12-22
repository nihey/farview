"""Runs the real command against a fake Remmina. Needs only the standard library."""

import json
import os
import re
import socket
import subprocess
import tempfile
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
SECRET = "machine-secret"


class FarviewTest(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory(prefix="farview-test-")
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name)
        self.host = socket.create_server(("127.0.0.1", 0))
        self.addCleanup(self.host.close)
        self.port = self.host.getsockname()[1]
        self.install_remmina(FAKE_REMMINA)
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

    def install_remmina(self, script: str) -> None:
        path = self.dir / "remmina"
        path.write_text(script)
        path.chmod(0o755)

    def farview(self, *arguments: str) -> subprocess.CompletedProcess:
        env = {
            # Not /usr/bin, which may hold the real Remmina.
            "PATH": str(self.dir),
            "HOME": str(self.dir),
            "LOG": str(self.dir / "log"),
            "FARVIEW_MACHINES": str(self.dir / "machines.json"),
        }
        return subprocess.run(
            [COMMAND, *arguments], env=env, capture_output=True, text=True, timeout=20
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
        self.assert_refused(self.farview("linux"), 'linux.*"rdp" or "vnc"')

        self.write_machines(self.machine("../linux"))
        self.assert_refused(self.farview(), '"id" may only have')

        (self.dir / "machines.json").write_text(json.dumps(self.machine("linux")))
        self.assert_refused(self.farview("linux"), "must hold a list")

        (self.dir / "machines.json").write_text(f'[{{"password": "{SECRET}"')
        self.assert_refused(self.farview("linux"), "not valid JSON")

        (self.dir / "machines.json").unlink()
        self.assert_refused(self.farview("linux"), "does not exist")

    def test_explains_a_missing_or_failing_remmina(self) -> None:
        self.install_remmina("#!/bin/sh\nexit 3\n")
        self.assert_refused(self.farview("linux"), "could not save the settings for LINUX")

        (self.dir / "remmina").unlink()
        self.assert_refused(self.farview("linux"), "Remmina is not installed")


if __name__ == "__main__":
    unittest.main()
