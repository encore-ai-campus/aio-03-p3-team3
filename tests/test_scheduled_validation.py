import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

temp = tempfile.TemporaryDirectory()
os.environ["NSP_DB_PATH"] = str(Path(temp.name) / "test.db")
from backend import service


class ScheduledValidationTests(unittest.TestCase):
    def setUp(self):
        service.seed(reset=True)

    def test_run_records_each_seller_and_continues_after_failure(self):
        def validate(seller_id):
            if seller_id == "SELLER_002":
                raise ValueError("private details")
            return {"status": "정상 적용"}

        with patch.object(service, "validate", side_effect=validate):
            with self.assertLogs(level="ERROR"):
                run = service.validate_all()
        self.assertEqual(run["status"], "일부 실패")
        self.assertEqual(len(run["results"]), 6)
        self.assertEqual(run["results"][1]["error"], "ValueError")
        self.assertEqual(run["results"][-1]["status"], "정상 적용")
        self.assertEqual(service.get_validation_run(run["id"]), run)

    def test_real_workflow_runs_for_all_sellers(self):
        with patch.object(service.notifications, "send", return_value={"status": "설정 없음"}):
            run = service.validate_all()
        self.assertEqual(run["status"], "완료")
        self.assertEqual({row["seller_id"] for row in run["results"]},
                         {seller[0] for seller in service.DEMO_SELLERS})
        self.assertEqual(run["results"][1]["status"], "복구 완료")
        self.assertEqual(run["results"][2]["status"], "담당자 검토")

