import unittest

from merge_gate import judge


def run(workflow_id, conclusion, run_number=1, status="completed"):
    return {
        "workflow_id": workflow_id,
        "name": f"w{workflow_id}",
        "run_number": run_number,
        "status": status,
        "conclusion": conclusion,
        "html_url": "url",
    }


class JudgeTest(unittest.TestCase):
    def test_passes_when_everything_that_ran_succeeded(self):
        self.assertEqual(judge([run(1, "success"), run(2, "skipped")], own_workflow_id=9), ([], []))

    def test_reports_every_kind_of_failure(self):
        for conclusion in ("failure", "cancelled", "timed_out", "action_required", "startup_failure"):
            with self.subTest(conclusion):
                self.assertEqual(judge([run(1, conclusion)], 9), ([], [f"w1 ({conclusion}) url"]))

    def test_waits_for_running_workflows(self):
        self.assertEqual(judge([run(1, None, status="in_progress")], 9), (["w1"], []))

    def test_only_the_latest_run_of_a_workflow_counts(self):
        self.assertEqual(judge([run(1, "success", 2), run(1, "cancelled", 1)], 9), ([], []))
        self.assertEqual(judge([run(1, "success", 1), run(1, "failure", 2)], 9), ([], ["w1 (failure) url"]))

    def test_ignores_itself(self):
        self.assertEqual(judge([run(9, None, status="in_progress")], 9), ([], []))


if __name__ == "__main__":
    unittest.main()
