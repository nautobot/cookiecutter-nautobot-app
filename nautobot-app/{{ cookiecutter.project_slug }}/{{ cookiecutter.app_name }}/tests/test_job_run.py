"""Run Nautobot core's Job run tests on the Jobs of this app."""

try:
    from nautobot.apps.testing import JobTestCases
except ImportError:
    JobTestCases = None

# Pylint 4.0 and 4.1 report `too-few-public-methods` on the class when Nautobot does not have `JobTestCases`.
if JobTestCases is not None:

    class JobRunTestCase(JobTestCases.JobRunTestCase):  # pylint: disable=too-few-public-methods
        """Run Nautobot core's Job run tests on each Job in `{{ cookiecutter.app_name }}`."""

        job_module_prefix = "{{ cookiecutter.app_name }}"
