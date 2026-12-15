"""Check that test-levels.toml has the keys that the level runner uses.

This test uses the standard library only. It does not import runner code.
The hosted workflow runs no test, so `ci_workflow` is not set. If a later
change sets `ci_workflow`, this test compares the workflow commands with the
full level.
"""

import re
import sys
import tomllib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
IDS_FORM = re.compile(r"^(unittest-verbose|pytest-verbose|junit:.+|lines:.+)$")
# Known differences between a workflow command and a full-level command.
KNOWN_DIFFERENCES = {}


def load(text):
    return tomllib.loads(text)


def check_keys(data):
    """Return a list of errors for the keys that the runner uses."""
    errors = []
    if data.get("schema_version") != 1:
        errors.append("schema_version must be 1")
    full = data.get("levels", {}).get("full")
    if not isinstance(full, dict):
        return errors + ["levels.full is required"]
    cmds = full.get("commands")
    if not (isinstance(cmds, list) and cmds and all(isinstance(c, str) and c for c in cmds)):
        errors.append("levels.full.commands must be a non-empty list of strings")
    timeout = full.get("timeout_minutes")
    if not (isinstance(timeout, int) and not isinstance(timeout, bool) and timeout >= 10):
        errors.append("levels.full.timeout_minutes must be an integer of at least 10")
    if "ids" in full and not (isinstance(full["ids"], str) and IDS_FORM.match(full["ids"])):
        errors.append("levels.full.ids has an unknown form")
    if "ci_workflow" in full:
        wf = full["ci_workflow"]
        if not (isinstance(wf, str) and (ROOT / wf).is_file()):
            errors.append("levels.full.ci_workflow must name an existing file")
    return errors


def workflow_diff(data, workflow_text):
    """Return the full-level commands that the workflow text does not contain."""
    full = data["levels"]["full"]
    ci_only = set(full.get("ci_only", []))
    missing = []
    for cmd in full["commands"]:
        if cmd in ci_only or cmd in KNOWN_DIFFERENCES:
            continue
        if cmd not in workflow_text:
            missing.append(cmd)
    return missing


class LevelsParityTest(unittest.TestCase):
    def setUp(self):
        self.text = (ROOT / "test-levels.toml").read_text(encoding="utf-8")
        self.data = load(self.text)

    def test_keys(self):
        self.assertEqual(check_keys(self.data), [])

    def test_only_full_level(self):
        self.assertEqual(set(self.data["levels"]), {"full"})

    def test_changed_copy_is_found(self):
        broken = load(self.text)
        broken["levels"]["full"]["commands"] = []
        self.assertNotEqual(check_keys(broken), [])
        broken = load(self.text)
        broken["levels"]["full"]["timeout_minutes"] = 1
        self.assertNotEqual(check_keys(broken), [])

    def test_workflow_parity(self):
        wf = self.data["levels"]["full"].get("ci_workflow")
        if wf is None:
            self.skipTest("no ci_workflow: the hosted workflow runs no test")
        text = (ROOT / wf).read_text(encoding="utf-8")
        self.assertEqual(workflow_diff(self.data, text), [])

    def test_workflow_diff_detects_change(self):
        data = load(self.text)
        data["levels"]["full"]["commands"] = ["run-the-tests --changed"]
        self.assertEqual(workflow_diff(data, "run: run-the-tests"), ["run-the-tests --changed"])


if __name__ == "__main__":
    result = unittest.main(exit=False, verbosity=1).result
    sys.exit(not result.wasSuccessful())
