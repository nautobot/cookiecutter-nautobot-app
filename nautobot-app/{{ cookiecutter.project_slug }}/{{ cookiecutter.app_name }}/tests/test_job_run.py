"""Run Nautobot core's Job run tests on the Jobs of this app."""

try:
    from nautobot.apps.testing import JobTestCases
except ImportError:
    JobTestCases = None

if JobTestCases is not None:

    class JobRunTestCase(JobTestCases.JobRunTestCase):
        """Run Nautobot core's Job run tests on each Job in `{{ cookiecutter.app_name }}`."""

        job_module_prefix = "{{ cookiecutter.app_name }}"
