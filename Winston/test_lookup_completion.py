"""A Lookup request is not complete until the desktop helper opens it."""
import unittest
from unittest.mock import Mock

from winston.jobs.azores import JobError
from winston.jobs import lookuppage


class LookupCompletion(unittest.TestCase):
    def test_failure_to_open_is_not_reported_as_success(self):
        context = Mock()
        context.desktop_request.side_effect = JobError("Desktop action failed")
        with self.assertRaisesRegex(JobError, "Desktop action failed"):
            lookuppage.run("job-1", {"question": "What is WCU?"}, context)

    def test_success_waits_for_the_desktop_request(self):
        context = Mock()
        result = lookuppage.run("job-1", {"question": " What is WCU? "}, context)
        context.desktop_request.assert_called_once_with(
            "lookup:job-1", "lookup_open", {"question": "What is WCU?", "source": "desk"}
        )
        self.assertEqual(result["job_status"], "completed")


if __name__ == "__main__":
    unittest.main()
