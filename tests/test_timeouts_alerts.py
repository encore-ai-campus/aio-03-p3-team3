import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

temp = tempfile.TemporaryDirectory()
os.environ["NSP_DB_PATH"] = str(Path(temp.name) / "test.db")
os.environ["MOCK_TIMEOUT_SECONDS"] = "0.02"
from backend import service, notifications, report

class TimeoutAndAlertsTests(unittest.TestCase):
    def setUp(self):
        service.seed(reset=True)

    def mode(self, sid, value):
        with service.connect() as db:
            db.execute("UPDATE sellers SET mock_mode=? WHERE id=?", (value,sid))

    @patch("backend.service.notifications.send", return_value={"status":"API 접수"})
    def test_unresolved_notified_once(self, send):
        first = service.validate("SELLER_003")
        second = service.validate("SELLER_003")
        self.assertEqual(first["status"],"담당자 검토")
        self.assertEqual(second["status"],"담당자 검토")
        self.assertEqual(send.call_count,1)
        self.assertEqual(first["dashboard"]["notifications"][0]["status"],"API 접수")

    @patch("backend.service.notifications.send", return_value={"status":"API 접수"})
    def test_lookup_timeout_stops_recovery(self, send):
        self.mode("SELLER_002","lookup_timeout")
        data = service.validate("SELLER_002")
        self.assertEqual(data["status"],"담당자 검토")
        self.assertNotIn("logistics", data["dashboard"]["benefits"])
        self.assertTrue(any(x["action"]=="입고 조회" and x["result"]=="시간 초과" for x in data["dashboard"]["logs"]))
        self.assertEqual(send.call_count, 1)

    def test_apply_timeout_but_written_rechecks_once(self):
        self.mode("SELLER_002","apply_timeout_after_write")
        data = service.validate("SELLER_002")
        self.assertEqual(data["status"], "복구 완료")
        self.assertIn("logistics",data["dashboard"]["benefits"])
        logs = data["dashboard"]["logs"]
        self.assertEqual(sum(x["action"]=="혜택 재적용" for x in logs),1)
        self.assertEqual(sum(x["action"]=="재검증 조회" for x in logs),1)

    def test_apply_and_recheck_timeout_is_unresolved(self):
        self.mode("SELLER_002","apply_and_recheck_timeout")
        data = service.validate("SELLER_002")
        self.assertEqual(data["status"],"담당자 검토")
        self.assertEqual(sum(x["result"]=="시간 초과" for x in data["dashboard"]["logs"]),2)
        self.assertEqual(data["dashboard"]["notifications"][0]["status"],"설정 안 됨")

    def test_partial_product_coverage_is_unresolved(self):
        with service.connect() as db:
            db.execute("DELETE FROM item_benefits WHERE seller_id=? AND type=? AND vi IN (?,?)", ("SELLER_001","logistics","VI_011","VI_012"))
        result = service.validate("SELLER_001")
        self.assertEqual(result["status"],"담당자 검토")
        self.assertEqual(len([x for x in result["dashboard"]["item_benefits"] if x["type"]=="logistics"]),10)
        self.assertEqual(result["dashboard"]["notifications"][0]["status"],"설정 안 됨")

    @patch.dict(os.environ, {"OPENAI_API_KEY":"test"})
    @patch("backend.report._request", side_effect=TimeoutError)
    def test_ai_timeout_falls_back(self, _):
        data = report.build_report("SELLER_003",[])
        self.assertEqual(data["source"],"기본 문구")
        self.assertTrue(data["call"]["timed_out"])

    @patch.dict(os.environ, {"EMAIL_API_URL":"https://mail.example/api","EMAIL_API_KEY":"test",
                              "PROMOTION_EMAIL_TO":"test@example.com","PROMOTION_EMAIL_FROM":"from@example.com"})
    @patch("backend.notifications._post", side_effect=TimeoutError)
    def test_mail_timeout_is_unknown(self, _):
        data = notifications.send("ERR-1","문제","http://localhost")
        self.assertEqual(data["status"],"확인 불가")

if __name__ == "__main__":
    unittest.main()
