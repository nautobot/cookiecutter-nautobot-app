"""Tests for the Playwright helpers in the `tasks.py` of a baked commercial app."""

import importlib.util
import shlex
from os import environ
from pathlib import Path

import pytest
from invoke import Config, MockContext, Result
from invoke.exceptions import Exit

PLAYWRIGHT_LOCK = '[[package]]\nname = "playwright"\nversion = "1.62.0"\n'
RUN_MODES = {
    "host": (True, ""),
    "compose-exec": (False, "nautobot\nplaywright\n"),
    "compose-run": (False, "nautobot\n"),
}
SELECTOR_OPTIONS = {"marker": "-m", "pattern": "-k"}
SELECTOR_VALUES = {
    "double-quotes": 'browser_context_args(locale="en-US")',
    "single-quotes": "browser_context_args(locale='en-US')",
    "spaces": "installed and not api",
    "leading-dash": "-slow",
}
NOT_A_PATH = {
    "url": "http://localhost:8080/dcim/devices/",
    "host-without-scheme": "localhost:8080/dcim/devices/",
    "protocol-relative": "//localhost:8080/dcim/devices/",
    "malformed-ipv6-host": "http://[::1:8080/dcim/devices/",
    "ipv4-host-with-port": "127.0.0.1:8080/dcim/devices/",
    "ipv4-host": "127.0.0.1/dcim/devices/",
    "ipv6-host-with-port": "[::1]:8080/dcim/devices/",
    "dotted-host": "nautobot.example.com/dcim/devices/",
}
LOOK_PATHS = {
    "query-with-url": ("/extras/webhooks/?q=https://example.com", "/extras/webhooks/?q=https://example.com"),
    "no-leading-slash": ("dcim/devices/", "/dcim/devices/"),
    "dotted-query": ("dcim/devices/?name=sw1.example.com", "/dcim/devices/?name=sw1.example.com"),
    "ip-after-leading-slash": ("/127.0.0.1:8080/dcim/devices/", "/127.0.0.1:8080/dcim/devices/"),
}


@pytest.fixture(name="baked_tasks")
def fixture_baked_tasks(cookies):
    """Bake the commercial template and return its `tasks.py`, imported as a module."""
    # pylint: disable-next=protected-access
    environ["COOKIECUTTER_CONFIG"] = str(cookies._config_file)
    result = cookies.bake(template="nautobot-app-commercial")
    assert result.exit_code == 0, result.exception
    spec = importlib.util.spec_from_file_location("baked_tasks", result.project_path / "tasks.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def write_lock(tasks_module, content):
    """Write `content` as the `poetry.lock` next to the baked `tasks.py`."""
    (Path(tasks_module.__file__).parent / "poetry.lock").write_text(content, encoding="utf-8")


def task_context(tasks_module, local=False, run=None):
    """Return an invoke context that has the baked app's task configuration.

    `run` is the `Result` that every command returns. Without it, a command that runs raises an error.
    """
    task_configuration = tasks_module.namespace.configuration()
    for app_configuration in task_configuration.values():
        app_configuration["local"] = local
    config = Config()
    config.load_collection(task_configuration)
    if run is None:
        return MockContext(config=config)
    return MockContext(config=config, run=run, repeat=True)


def pytest_arguments(context):
    """Return the arguments that pytest gets from the last command `context` ran.

    The shell splits a host or `compose exec` command, and compose splits the `--entrypoint` value of `compose run`.
    """
    arguments = shlex.split(context.run.call_args.args[0])
    entrypoints = [argument for argument in arguments if argument.startswith("--entrypoint=")]
    if entrypoints:
        return shlex.split(entrypoints[0].partition("=")[2])
    return arguments


def test_locked_version_returns_the_pinned_version(baked_tasks):
    write_lock(baked_tasks, PLAYWRIGHT_LOCK)

    assert baked_tasks._locked_version("playwright") == "1.62.0"  # pylint: disable=protected-access


def test_locked_version_is_empty_without_a_lock_file(baked_tasks):
    assert not (Path(baked_tasks.__file__).parent / "poetry.lock").exists(), "A fresh bake has no poetry.lock"

    assert baked_tasks._locked_version("playwright") == ""  # pylint: disable=protected-access


def test_locked_version_is_empty_for_a_package_that_the_lock_does_not_list(baked_tasks):
    write_lock(baked_tasks, PLAYWRIGHT_LOCK)

    assert baked_tasks._locked_version("pytest-playwright") == ""  # pylint: disable=protected-access


def test_playwright_exits_without_a_lock_file(baked_tasks):
    assert not (Path(baked_tasks.__file__).parent / "poetry.lock").exists(), "A fresh bake has no poetry.lock"

    with pytest.raises(Exit, match="poetry.lock does not list playwright") as exit_info:
        baked_tasks.playwright(task_context(baked_tasks))

    assert exit_info.value.code == 1


@pytest.mark.parametrize("look", NOT_A_PATH.values(), ids=NOT_A_PATH.keys())
def test_playwright_look_exits_for_anything_but_a_path(baked_tasks, look):
    write_lock(baked_tasks, PLAYWRIGHT_LOCK)

    with pytest.raises(Exit, match="--look takes a path") as exit_info:
        baked_tasks.playwright(task_context(baked_tasks), look=look)

    assert exit_info.value.code == 1


@pytest.mark.parametrize(("look", "look_path"), LOOK_PATHS.values(), ids=LOOK_PATHS.keys())
def test_playwright_look_accepts_a_path(baked_tasks, look, look_path):
    write_lock(baked_tasks, PLAYWRIGHT_LOCK)
    context = task_context(baked_tasks, local=True, run=Result())

    baked_tasks.playwright(context, look=look)

    run_env = context.run.call_args.kwargs["env"]  # pylint: disable=no-member
    assert run_env["NAUTOBOT_PLAYWRIGHT_LOOK"] == look_path


@pytest.mark.parametrize("run_mode", RUN_MODES.values(), ids=RUN_MODES.keys())
@pytest.mark.parametrize("value", SELECTOR_VALUES.values(), ids=SELECTOR_VALUES.keys())
@pytest.mark.parametrize("option", SELECTOR_OPTIONS.keys())
def test_playwright_passes_a_selector_to_pytest_as_one_argument(baked_tasks, run_mode, value, option):
    write_lock(baked_tasks, PLAYWRIGHT_LOCK)
    local, running_services = run_mode
    context = task_context(baked_tasks, local=local, run=Result(stdout=running_services))

    baked_tasks.playwright(context, **{option: value})

    assert f"{SELECTOR_OPTIONS[option]}={value}" in pytest_arguments(context)
