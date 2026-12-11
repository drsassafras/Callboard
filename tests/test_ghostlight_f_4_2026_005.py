#!/usr/bin/env python3
"""Ghostlight F-4-2026-005: Dependencies' npm moves install with lifecycle scripts enabled. Fails where the install runs the packages' install scripts; passes where it doesn't
(--ignore-scripts on the command, or npm_config_ignore_scripts set for it). Run: python3 -m unittest tests.test_ghostlight_f_4_2026_005"""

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


class F42026005UpkeepNpmScripts(unittest.TestCase):
    def test_dependencies_npm_moves_run_no_install_scripts(self):
        from callboard import upkeep
        ran = []

        def run(c, **kw):
            ran.append((c, kw))
            return subprocess.CompletedProcess(c, 0, "", "")
        with mock.patch.object(upkeep.subprocess, "run", run):
            upkeep.npm_install(tempfile.mkdtemp(), {"left-pad": "1.3.0"})
        installs = [(c, kw) for c, kw in ran if c[:2] == ["npm", "install"]]
        self.assertTrue(installs, ran)
        for c, kw in installs:
            self.assertTrue(no_scripts(c, kw), f"the dependencies' move runs install scripts: {c}")


if __name__ == "__main__":
    unittest.main()
