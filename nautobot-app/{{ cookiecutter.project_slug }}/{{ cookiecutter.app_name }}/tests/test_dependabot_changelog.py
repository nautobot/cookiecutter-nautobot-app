"""Test that the Dependabot eligibility step in the `changelog` job of `ci.yml` still matches `dependabot_automerge.yml`."""

from pathlib import Path
from unittest import TestCase

import yaml

WORKFLOWS = Path(__file__).resolve().parents[2] / ".github" / "workflows"


def _step(name, job, step_id):
    """Return the step with the id `step_id` in the job `job` of the workflow file `name`."""
    with (WORKFLOWS / name).open(encoding="utf-8") as handle:
        steps = yaml.safe_load(handle)["jobs"][job]["steps"]
    return next(step for step in steps if step.get("id") == step_id)


class DependabotChangelogTest(TestCase):
    """`ci.yml` skips the fragment check only for the pull requests that the auto-merge workflow can merge."""

    def setUp(self):
        self.changelog = _step("ci.yml", "changelog", "bump")
        self.automerge = _step("dependabot_automerge.yml", "changelog-fragment", "bump")

    def test_both_workflows_run_the_same_eligibility_script(self):
        self.assertEqual(self.changelog["run"], self.automerge["run"])

    def test_a_failed_command_fails_the_step(self):
        self.assertEqual(
            self.changelog["run"].splitlines()[0],
            "set -euo pipefail",
            "Without pipefail, a failed `poetry show` leaves no declared packages and skips `towncrier check`",
        )
