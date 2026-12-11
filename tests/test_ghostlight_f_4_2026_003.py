#!/usr/bin/env python3
"""Ghostlight F-4-2026-003: Check tools run through npx are installed with lifecycle scripts enabled. Fails where the install runs the packages' install scripts; passes where it doesn't
(--ignore-scripts on the command, or npm_config_ignore_scripts set for it). Run: python3 -m unittest tests.test_ghostlight_f_4_2026_003"""

import os
import subprocess
import sys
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


class F42026003NpxToolScripts(unittest.TestCase):
    def test_an_npx_tool_is_fetched_with_install_scripts_off(self):
        from callboard import checks
        tool = {"name": "T", "version": "1.0.0", "get": "npx", "package": "cb-npx-tool"}
        here = {"npx": "/bin/npx", "npm": "/bin/npm"}   # (no node: npx, not node, runs it)
        with mock.patch.object(checks, "tools", lambda: {"t": tool}), mock.patch.object(checks.shutil, "which", lambda n, **kw: here.get(n)):
            cmd, why = checks.command("t")
            self.assertTrue(cmd, why)
            self.assertTrue(no_scripts(cmd, {}), f"npx runs the tool's install scripts: {cmd}")
            if hasattr(checks, "fetch_tool"):   # (install-missing's fetch of it, where this version has one)
                ran = []

                def run(c, **kw):
                    ran.append((c, kw))
                    return subprocess.CompletedProcess(c, 0, "", "")
                with mock.patch.object(checks, "fetched", lambda key, t, cache=None: False), mock.patch.object(checks.subprocess, "run", run):
                    checks.fetch_tool("t")
                fetches = [(c, kw) for c, kw in ran if c and c[0] in ("npm", "npx")]
                self.assertTrue(fetches, ran)
                for c, kw in fetches:
                    self.assertTrue(no_scripts(c, kw), f"the fetch runs the tool's install scripts: {c}")


if __name__ == "__main__":
    unittest.main()
