#!/usr/bin/env python3
"""Ghostlight F-4-2026-004: Moving a project's own npm pin installs with lifecycle scripts enabled. Fails where the install runs the packages' install scripts; passes where it doesn't
(--ignore-scripts on the command, or npm_config_ignore_scripts set for it). Run: python3 -m unittest tests.test_ghostlight_f_4_2026_004"""

import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("CALLBOARD_HOME", ROOT)


def no_scripts(cmd, kw) -> bool:
    """Whether an npm/npx command runs with install scripts off."""
    words = [str(w) for w in cmd]
    env = kw.get("env") or {}
    return any(w in ("--ignore-scripts", "--ignore-scripts=true") or w == "npm_config_ignore_scripts=true" for w in words) \
        or str(env.get("npm_config_ignore_scripts", "")).lower() in ("true", "1")


class F42026004PinMoveScripts(unittest.TestCase):
    def test_moving_a_projects_npm_pin_runs_no_install_scripts(self):
        from callboard import pins
        ran = []

        def run(c, **kw):
            ran.append((c, kw))
            return subprocess.CompletedProcess(c, 0, "", "")
        root = tempfile.mkdtemp()
        with mock.patch.object(pins.shutil, "which", lambda n, **kw: "/bin/" + n):
            pins._npm_move(root, {"own": "web", "package": "eslint"}, "10.0.0", run)
        installs = [(c, kw) for c, kw in ran if c[:2] == ["npm", "install"]]
        self.assertTrue(installs, ran)
        for c, kw in installs:
            self.assertTrue(no_scripts(c, kw), f"the pin's move runs install scripts: {c}")


if __name__ == "__main__":
    unittest.main()
