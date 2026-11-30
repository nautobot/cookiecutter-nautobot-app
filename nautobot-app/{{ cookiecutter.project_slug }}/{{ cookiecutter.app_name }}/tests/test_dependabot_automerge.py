"""Drift-guard tests for the Dependabot auto-merge workflow."""

import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest import TestCase

import yaml

try:
    import tomllib
except ModuleNotFoundError:  # Python < 3.11
    import tomli as tomllib

# These files are not part of the built image; the test needs the repository bind-mounted (e.g. `../:/source`).
REPO_ROOT = Path(__file__).resolve().parents[2]
PYPROJECT = REPO_ROOT / "pyproject.toml"
WORKFLOW = REPO_ROOT / ".github" / "workflows" / "dependabot_automerge.yml"


def _optional_groups():
    """Return the names of the optional Poetry dependency groups in pyproject.toml."""
    with PYPROJECT.open("rb") as handle:
        groups = tomllib.load(handle)["tool"]["poetry"].get("group", {})
    return {name for name, config in groups.items() if config.get("optional") is True}


def _normalize(name):
    """Normalize a group name the way Poetry does (`packaging.utils.canonicalize_name`)."""
    return re.sub(r"[-_.]+", "-", name).lower()


def _declared_groups():
    """Return the normalized names of all dependency groups in pyproject.toml.

    Includes PEP 735 `[dependency-groups]` and Poetry's `[tool.poetry.group.<name>]` tables.
    """
    with PYPROJECT.open("rb") as handle:
        pyproject = tomllib.load(handle)
    names = set(pyproject.get("dependency-groups", {}))
    names.update(pyproject.get("tool", {}).get("poetry", {}).get("group", {}))
    return {_normalize(name) for name in names}


def _workflow_with_groups():
    """Return the groups passed via `--with` to `poetry show --top-level` in the workflow."""
    with WORKFLOW.open(encoding="utf-8") as handle:
        workflow = yaml.safe_load(handle)
    found = set()
    for job in workflow["jobs"].values():
        for step in job.get("steps", []):
            run = step.get("run", "")
            if "poetry show --top-level" in run:
                for match in re.finditer(r"--with[ =](\S+)", run):
                    found.update(match.group(1).split(","))
    return found


def _workflow_title_pattern():
    """Return the bash regex the workflow assigns to `title_pattern`."""
    with WORKFLOW.open(encoding="utf-8") as handle:
        workflow = yaml.safe_load(handle)
    for job in workflow["jobs"].values():
        for step in job.get("steps", []):
            match = re.search(r"^\s*title_pattern='([^']*)'$", step.get("run", ""), re.MULTILINE)
            if match:
                return match.group(1)
    raise AssertionError(f"No `title_pattern='...'` assignment found in {WORKFLOW.name}")


def _pull_request_workflows():
    """Return the names and the file names of the workflows that run on `pull_request` events."""
    names, files = set(), set()
    for path in WORKFLOW.parent.glob("*.yml"):
        with path.open(encoding="utf-8") as handle:
            workflow = yaml.safe_load(handle)
        if "pull_request" in workflow.get(True, workflow.get("on", {})):
            names.add(workflow["name"])
            files.add(path.name)
    return names, files


def _awaited_workflows():
    """Return the workflow names that trigger the auto-merge workflow and the workflow files whose runs it checks."""
    with WORKFLOW.open(encoding="utf-8") as handle:
        workflow = yaml.safe_load(handle)
    names = set(workflow.get(True, workflow.get("on", {}))["workflow_run"]["workflows"])
    files = set()
    for job in workflow["jobs"].values():
        for step in job.get("steps", []):
            match = re.search(r"^\s*for workflow in (.+); do$", step.get("run", ""), re.MULTILINE)
            if match:
                files.update(match.group(1).split())
    return names, files


BASE_SHA = "base"
HEAD_SHA = "head"
BASE_LOCK = """\
[[package]]
name = "multidict"
version = "6.7.1"
description = "multidict implementation"
optional = false
python-versions = ">=3.9"
groups = ["main"]
files = [
    {file = "multidict-6.7.1.tar.gz", hash = "sha256:0001"},
]

[[package]]
name = "yarl"
version = "1.22.0"
description = "Yet another URL library"
optional = false
python-versions = ">=3.9"
groups = ["main"]
files = [
    {file = "yarl-1.22.0.tar.gz", hash = "sha256:0002"},
]

[package.dependencies]
multidict = ">=4.0"

[metadata]
lock-version = "2.1"
python-versions = ">=3.11,<3.15"
content-hash = "0003"
"""
BUMPED_LOCK = BASE_LOCK.replace('version = "6.7.1"', 'version = "6.9.1"').replace(
    '{file = "multidict-6.7.1.tar.gz", hash = "sha256:0001"}', '{file = "multidict-6.9.1.tar.gz", hash = "sha256:0004"}'
)
DEPENDABOT_SHA = "dependabot"
HEAD_REF = "dependabot/pip/multidict-6.9.1"
DEFAULTS = {
    "title": "Bump multidict from 6.7.1 to 6.9.1",
    "base_ref": "develop",
    "files": "poetry.lock",
    "top_level": "nautobot",
    "total": None,
    "commits": ((HEAD_SHA, "1", "dependabot[bot]", "web-flow", "true"),),
    "pushes": ((HEAD_SHA, "dependabot[bot]"),),
    "head_files": "",
    "base_lock": BASE_LOCK,
    "head_lock": BUMPED_LOCK,
}
WITH_FRAGMENT = {
    "files": "changes/7.dependencies,poetry.lock",
    "commits": (
        (DEPENDABOT_SHA, "1", "dependabot[bot]", "web-flow", "true"),
        (HEAD_SHA, "1", "github-actions[bot]", "github-actions[bot]", "false"),
    ),
    "pushes": ((HEAD_SHA, "nautobot-bot"), (DEPENDABOT_SHA, "dependabot[bot]")),
    "head_files": "changes/7.dependencies",
}
GH_STUB = """\
import json
import os
import sys

if sys.argv[1] != "api":
    with open(os.environ["GH_STUB_CALLS"], "a", encoding="utf-8") as handle:
        handle.write(" ".join(sys.argv[1:]) + "\\n")
    sys.exit(0)
endpoint, fields, arguments = "", [], iter(sys.argv[2:])
for argument in arguments:
    if argument in ("-f", "-F"):
        fields.append(next(arguments))
    elif argument in ("-H", "-X", "--jq"):
        next(arguments)
    elif argument.startswith("repos/"):
        endpoint = argument
if fields:
    endpoint += "?" + "&".join(sorted(fields))
with open(os.environ["GH_STUB_RESPONSES"], encoding="utf-8") as handle:
    responses = json.load(handle)
if endpoint not in responses:
    sys.exit(f"gh: Not Found (HTTP 404) for {endpoint}")
print(responses[endpoint])
"""
POETRY_STUB = """\
import os

print(os.environ["POETRY_STUB_TOP_LEVEL"])
"""


def _step(job, name):
    """Return the `run` script of the step named `name` in the job `job` of the workflow."""
    with WORKFLOW.open(encoding="utf-8") as handle:
        workflow = yaml.safe_load(handle)
    return next(step for step in workflow["jobs"][job]["steps"] if step["name"] == name)["run"]


def _bump_responses(case):
    """Return what the stub `gh api` prints for each endpoint that the `bump` step reads."""
    total = len(case["commits"]) if case["total"] is None else case["total"]
    return {
        "repos/o/r/pulls/7/files": case["files"],
        f"repos/o/r/compare/{case['base_ref']}...{HEAD_SHA}": "\n".join(
            [BASE_SHA, str(total), *map(" ".join, case["commits"])]
        ),
        f"repos/o/r/activity?per_page=100&ref=refs/heads/{HEAD_REF}": "\n".join(map(" ".join, case["pushes"])),
        f"repos/o/r/commits/{HEAD_SHA}": case["head_files"],
        f"repos/o/r/contents/poetry.lock?ref={BASE_SHA}": case["base_lock"],
        f"repos/o/r/contents/poetry.lock?ref={HEAD_SHA}": case["head_lock"],
    }


def _run_step(script, responses, variables):
    """Run `script` as a workflow step with stub `gh` and `poetry` commands; return the result, outputs and `gh` calls."""
    with tempfile.TemporaryDirectory() as name:
        directory = Path(name)
        for command, body in (("gh", GH_STUB), ("poetry", POETRY_STUB)):
            stub = directory / command
            stub.write_text(f"#!{sys.executable}\n{body}", encoding="utf-8")
            stub.chmod(0o755)
        (directory / "responses.json").write_text(json.dumps(responses), encoding="utf-8")
        (directory / "step.sh").write_text(script, encoding="utf-8")
        for file in ("output", "calls"):
            (directory / file).touch()
        environment = {
            **os.environ,
            **variables,
            "PATH": f"{directory}{os.pathsep}{os.environ['PATH']}",
            "GH_STUB_RESPONSES": str(directory / "responses.json"),
            "GH_STUB_CALLS": str(directory / "calls"),
            "GITHUB_OUTPUT": str(directory / "output"),
            "GITHUB_REPOSITORY": "o/r",
            "RUNNER_TEMP": str(directory),
        }
        result = subprocess.run(
            ["bash", "-e", str(directory / "step.sh")], env=environment, capture_output=True, text=True, check=False
        )
        outputs = dict(line.split("=", 1) for line in (directory / "output").read_text(encoding="utf-8").splitlines())
        return result, outputs, (directory / "calls").read_text(encoding="utf-8")


def _bash_match(title, pattern):
    """Match `title` against `pattern` with bash `=~`, as the workflow does; return the groups or None."""
    result = subprocess.run(
        ["bash", "-c", '[[ "$1" =~ $2 ]] && printf "%s\\n" "${BASH_REMATCH[@]:1}"', "_", title, pattern],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        return None
    return tuple(result.stdout.splitlines())


class DependabotAutomergeTest(TestCase):
    """Verify the auto-merge workflow stays in sync with the repository."""

    def test_optional_groups_are_checked_by_workflow(self):
        """Every optional Poetry group must be included when the workflow lists top-level dependencies."""
        optional = _optional_groups()
        with_groups = _workflow_with_groups()
        self.assertLessEqual(
            optional,
            with_groups,
            f"Optional groups missing from `--with` in {WORKFLOW.name}: {sorted(optional - with_groups)}",
        )

    def test_workflow_groups_exist(self):
        """Every group passed via `--with` must be declared in pyproject.toml, or `poetry show` fails."""
        unknown = {_normalize(name) for name in _workflow_with_groups()} - _declared_groups()
        self.assertFalse(unknown, f"`--with` groups in {WORKFLOW.name} not found in pyproject.toml: {sorted(unknown)}")

    def test_title_pattern(self):
        """The workflow's title pattern matches single-dependency bumps and rejects grouped updates."""
        pattern = _workflow_title_pattern()
        self.assertEqual(_bash_match("Bump oauthlib from 3.3.1 to 4.0.0", pattern), ("oauthlib", "3.3.1", "4.0.0"))
        self.assertIsNone(_bash_match("Bump the pip group with 3 updates", pattern))

    def test_waits_for_every_pull_request_workflow(self):
        """The workflow merges only after every workflow that runs on pull requests passed on the final head."""
        names, files = _pull_request_workflows()
        awaited_names, awaited_files = _awaited_workflows()
        self.assertEqual(awaited_names, names, f"`workflow_run.workflows` in {WORKFLOW.name}")
        self.assertEqual(awaited_files, files, f"`for workflow in ...` in {WORKFLOW.name}")


class DependabotBumpStepTest(TestCase):
    """Run the `bump` step with stub `gh` and `poetry` commands, which return the given pull request and lock files."""

    def _run(self, **overrides):
        case = {**DEFAULTS, **overrides}
        result, outputs, _ = _run_step(
            _step("changelog-fragment", "Check that the pull request bumps one transitive dependency"),
            _bump_responses(case),
            {
                "POETRY_STUB_TOP_LEVEL": case["top_level"],
                "PR_NUMBER": "7",
                "PR_TITLE": case["title"],
                "BASE_REF": case["base_ref"],
                "DEFAULT_BRANCH": "develop",
                "HEAD_REF": HEAD_REF,
                "HEAD_SHA": HEAD_SHA,
            },
        )
        self.assertEqual(result.returncode, 0, f"The step failed instead of deciding: {result.stdout}{result.stderr}")
        return outputs, result.stdout

    def test_accepts_one_bump_of_a_transitive_dependency(self):
        for case, overrides, has_fragment in (
            ("poetry.lock only", {}, "false"),
            ("with the fragment", WITH_FRAGMENT, "true"),
        ):
            with self.subTest(case):
                outputs, _ = self._run(**overrides)
                self.assertEqual(
                    outputs,
                    {"single": "true", "name": "multidict", "new_version": "6.9.1", "has_fragment": has_fragment},
                )

    def test_refuses_a_lock_that_changes_more_than_the_named_bump(self):
        cases = (
            ("two bumps", BASE_LOCK, BUMPED_LOCK.replace('version = "1.22.0"', 'version = "1.23.0"')),
            ("a downgrade where the title names an upgrade", BUMPED_LOCK, BASE_LOCK),
            (
                "a version other than the title's",
                BASE_LOCK,
                BUMPED_LOCK.replace('version = "6.9.1"', 'version = "6.8.0"'),
            ),
            ("another entry's hashes", BASE_LOCK, BUMPED_LOCK.replace("sha256:0002", "sha256:0005")),
            (
                "another entry's dependencies",
                BASE_LOCK,
                BUMPED_LOCK.replace('multidict = ">=4.0"', 'multidict = ">=4.5"'),
            ),
            (
                "another entry's source",
                BASE_LOCK,
                BUMPED_LOCK.replace(
                    'multidict = ">=4.0"\n',
                    'multidict = ">=4.0"\n\n[package.source]\ntype = "legacy"\nurl = "https://example.com/simple"\nreference = "mirror"\n',
                ),
            ),
            (
                "the bumped entry's python-versions",
                BASE_LOCK,
                BUMPED_LOCK.replace('python-versions = ">=3.9"', 'python-versions = ">=3.10"', 1),
            ),
            ("the metadata", BASE_LOCK, BUMPED_LOCK.replace('content-hash = "0003"', 'content-hash = "0006"')),
        )
        for case, base_lock, head_lock in cases:
            with self.subTest(case):
                outputs, stdout = self._run(base_lock=base_lock, head_lock=head_lock)
                self.assertEqual(outputs, {"single": "false"})
                self.assertIn("poetry.lock changes more than multidict from 6.7.1 to 6.9.1", stdout)

    def test_refuses_a_pull_request_that_it_cannot_merge(self):
        other = ("other", "1", "dependabot[bot]", "web-flow", "true")
        cases = (
            ("another base branch", {"base_ref": "main"}, "targets main, not the default branch develop"),
            ("a grouped update", {"title": "Bump the pip group with 2 updates"}, "the title does not match"),
            ("another changed file", {"files": "poetry.lock,pyproject.toml"}, "changes files other than poetry.lock"),
            ("a declared package", {"top_level": "nautobot\nMultiDict"}, "multidict is declared in pyproject.toml"),
            (
                "a declared package with another spelling in the title",
                {"title": "Bump MultiDict from 6.7.1 to 6.9.1", "top_level": "nautobot\nmultidict"},
                "MultiDict is declared in pyproject.toml",
            ),
            ("a second commit", {"commits": (other, *DEFAULTS["commits"])}, "has 2 commits instead of 1"),
            (
                "more commits than the compare API lists",
                {**WITH_FRAGMENT, "total": 300},
                "has 300 commits instead of 2",
            ),
            (
                "a merge commit",
                {"commits": ((HEAD_SHA, "2", "dependabot[bot]", "web-flow", "true"),)},
                f"commit {HEAD_SHA} has 2 parents",
            ),
            (
                "a commit by someone else",
                {"commits": ((HEAD_SHA, "1", "someone", "web-flow", "true"),)},
                f"commit {HEAD_SHA} was not made and signed by Dependabot",
            ),
            (
                "an unsigned commit",
                {"commits": ((HEAD_SHA, "1", "dependabot[bot]", "web-flow", "false"),)},
                f"commit {HEAD_SHA} was not made and signed by Dependabot",
            ),
            (
                "a commit that GitHub did not commit",
                {"commits": ((HEAD_SHA, "1", "dependabot[bot]", "someone", "true"),)},
                f"commit {HEAD_SHA} was not made and signed by Dependabot",
            ),
            (
                "a commit by someone else under the fragment commit",
                {
                    **WITH_FRAGMENT,
                    "commits": (("other", "1", "someone", "web-flow", "true"), WITH_FRAGMENT["commits"][1]),
                },
                "commit other was not made and signed by Dependabot",
            ),
            (
                "a commit that someone else pushed",
                {"pushes": ((HEAD_SHA, "someone"),)},
                f"Dependabot did not push commit {HEAD_SHA} to {HEAD_REF}",
            ),
            (
                "a Dependabot commit under the fragment commit that someone else pushed",
                {**WITH_FRAGMENT, "pushes": ((HEAD_SHA, "nautobot-bot"), (DEPENDABOT_SHA, "someone"))},
                f"Dependabot did not push commit {DEPENDABOT_SHA} to {HEAD_REF}",
            ),
            (
                "a fragment commit that also changes poetry.lock",
                {**WITH_FRAGMENT, "head_files": "changes/7.dependencies,poetry.lock"},
                "the head commit changes more than changes/7.dependencies",
            ),
        )
        for case, overrides, reason in cases:
            with self.subTest(case):
                outputs, stdout = self._run(**overrides)
                self.assertEqual(outputs, {"single": "false"})
                self.assertIn(reason, stdout)


class DependabotMergeStepTest(TestCase):
    """Run the merge step with a stub `gh` command that returns the given base branch of the pull request."""

    def test_merges_only_into_the_default_branch(self):
        for base_ref, merged in (("develop", True), ("main", False)):
            with self.subTest(base_ref):
                result, _, calls = _run_step(
                    _step("merge", "Merge pull request"),
                    {"repos/o/r/pulls/7": base_ref},
                    {"PR_NUMBER": "7", "HEAD_SHA": HEAD_SHA, "DEFAULT_BRANCH": "develop"},
                )
                self.assertEqual(result.returncode, 0 if merged else 1, result.stdout + result.stderr)
                self.assertEqual(
                    calls,
                    f"pr merge 7 --repo o/r --squash --delete-branch --match-head-commit {HEAD_SHA}\n"
                    if merged
                    else "",
                )
