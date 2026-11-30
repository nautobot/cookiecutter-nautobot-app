"""Test that the Dependabot eligibility step in the `changelog` job of `ci.yml` still matches `dependabot_automerge.yml`."""

import re
from pathlib import Path
from unittest import TestCase

import yaml

WORKFLOWS = Path(__file__).resolve().parents[2] / ".github" / "workflows"
NORMALIZE = "tr 'A-Z' 'a-z' | sed -E 's/[-_.]+/-/g'"


def _scripts(name, job=None):
    """Return the `run` scripts of every step in the workflow file `name`.

    When `job` is given, return only the scripts of that job's steps.
    """
    with (WORKFLOWS / name).open(encoding="utf-8") as handle:
        jobs = yaml.safe_load(handle)["jobs"]
    selected = [jobs[job]] if job else jobs.values()
    return [step.get("run", "") for selected_job in selected for step in selected_job.get("steps", [])]


def _title_pattern(scripts):
    """Return the bash regex assigned to `title_pattern` in `scripts`."""
    for run in scripts:
        match = re.search(r"^\s*title_pattern='([^']*)'$", run, re.MULTILINE)
        if match:
            return match.group(1)
    raise AssertionError("No `title_pattern='...'` assignment found")


def _with_groups(scripts):
    """Return the groups passed via `--with` to `poetry show --top-level` in `scripts`."""
    commands = [run for run in scripts if "poetry show --top-level" in run]
    if not commands:
        raise AssertionError("No `poetry show --top-level` command found")
    found = set()
    for run in commands:
        for match in re.finditer(r"--with[ =](\S+)", run):
            found.update(match.group(1).split(","))
    return found


class DependabotChangelogTest(TestCase):
    """`ci.yml` skips the fragment check only for the pull requests that the auto-merge workflow can merge."""

    def setUp(self):
        self.changelog = _scripts("ci.yml", job="changelog")
        self.automerge = _scripts("dependabot_automerge.yml")

    def test_title_pattern_matches_the_auto_merge_workflow(self):
        self.assertEqual(_title_pattern(self.changelog), _title_pattern(self.automerge))

    def test_declared_packages_come_from_the_same_groups(self):
        self.assertEqual(_with_groups(self.changelog), _with_groups(self.automerge))

    def test_package_names_are_normalized_the_same_way(self):
        self.assertTrue(any(NORMALIZE in run for run in self.changelog), "ci.yml changelog job")
        self.assertTrue(any(NORMALIZE in run for run in self.automerge), "dependabot_automerge.yml")

    def test_a_failed_command_fails_the_step(self):
        step = next(run for run in self.changelog if "title_pattern=" in run)
        self.assertEqual(
            step.splitlines()[0],
            "set -euo pipefail",
            "Without pipefail, a failed `poetry show` leaves no declared packages and skips `towncrier check`",
        )
