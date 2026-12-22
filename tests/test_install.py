"""Runs skills/install.sh with a home folder and agents of its own."""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent
SKILLS = sorted(each.parent for each in PROJECT.glob("skills/*/SKILL.md"))

# Knows the server after it was added, and logs what it is asked to do.
FAKE_AGENT = """#!/bin/sh
echo "$(basename "$0") $*" >> "$HOME/log"
case "$2" in
  get) [ -e "$HOME/$(basename "$0")-has-it" ] ;;
  add) touch "$HOME/$(basename "$0")-has-it" ;;
esac
"""


class InstallTest(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory(prefix="farview-install-")
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        (self.home / "bin").mkdir()
        for agent in ("claude", "codex"):
            self.add_agent(agent)

    def add_agent(self, name: str) -> None:
        path = self.home / "bin" / name
        path.write_text(FAKE_AGENT)
        path.chmod(0o755)

    def install(self, *agents: str) -> subprocess.CompletedProcess:
        env = {"HOME": str(self.home), "PATH": f"{self.home / 'bin'}:/usr/bin:/bin"}
        return subprocess.run(
            [PROJECT / "skills/install.sh", *agents], env=env, capture_output=True, text=True
        )

    def added(self) -> list:
        log = self.home / "log"
        lines = log.read_text().splitlines() if log.exists() else []
        return [line for line in lines if " mcp add " in line]

    def test_gives_both_agents_the_skills_and_the_server(self) -> None:
        self.assertTrue(SKILLS)
        for _ in range(2):  # again changes nothing
            result = self.install()
            self.assertEqual(result.returncode, 0, result.stderr)
        for agent in (".claude", ".codex"):
            for skill in SKILLS:
                link = self.home / agent / "skills" / skill.name
                self.assertEqual(link.resolve(), skill)
        command = f"{PROJECT}/bin/farview --mcp"
        self.assertEqual(
            self.added(),
            [f"claude mcp add --scope user farview -- {command}"]
            + [f"codex mcp add farview -- {command}"],
        )

    def test_leaves_out_an_agent_that_is_not_there(self) -> None:
        (self.home / "bin/codex").unlink()
        result = self.install()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((self.home / ".codex").exists())
        self.assertEqual(len(self.added()), 1)

    def test_installs_for_one_agent_on_request(self) -> None:
        self.assertEqual(self.install("codex").returncode, 0)
        self.assertFalse((self.home / ".claude").exists())
        self.assertNotEqual(self.install("nobody").returncode, 0)

    def test_never_replaces_a_skill_that_is_not_its_own(self) -> None:
        other = self.home / ".claude/skills" / SKILLS[0].name
        other.mkdir(parents=True)
        (other / "SKILL.md").write_text("mine")
        result = self.install("claude")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(str(other), result.stderr)
        self.assertEqual((other / "SKILL.md").read_text(), "mine")
        self.assertEqual(os.listdir(other), ["SKILL.md"])


if __name__ == "__main__":
    unittest.main()
