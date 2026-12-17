import os
import tempfile
import unittest
from pathlib import Path

tmp = tempfile.TemporaryDirectory()
os.environ["NSP_DB_PATH"] = str(Path(tmp.name) / "test.db")
from backend import service

class TestPromotion(unittest.TestCase):
    def setUp(self):
        service.seed(reset=True)

    def test_normal_no_write(self):
        result = service.validate("SELLER_001")
        self.assertEqual(result["status"], "정상 적용")
        self.assertEqual(len(result["dashboard"]["benefits"]), 2)
        self.assertEqual(result["dashboard"]["cases"], [])

    def test_missing_recovers_and_does_not_duplicate(self):
        first = service.validate("SELLER_002")
        self.assertEqual(first["status"], "복구 완료")
        benefit = first["dashboard"]["benefits"]["logistics"]
        self.assertEqual((benefit["starts"], benefit["ends"]), ("2026-08-25", "2026-09-23"))
        self.assertEqual(benefit["scope"], "ALL")
        second = service.validate("SELLER_002")
        self.assertEqual(second["status"], "정상 적용")
        self.assertEqual(len(second["dashboard"]["benefits"]), 2)

    def test_reset_one_seller_allows_repeated_recovery(self):
        service.validate("SELLER_001")
        with service.connect() as db:
            other_before = service.dashboard(db, "SELLER_001")
        self.assertEqual(service.validate("SELLER_002")["status"], "복구 완료")
        with service.connect() as db:
            db.execute("UPDATE sellers SET mock_mode='fail' WHERE id='SELLER_002'")
        service.reset_seller("SELLER_002")
        with service.connect() as db:
            reset = service.dashboard(db, "SELLER_002")
            self.assertEqual(service.dashboard(db, "SELLER_001"), other_before)
        self.assertEqual(reset["seller"]["mock_mode"], "normal")
        self.assertEqual(set(reset["benefits"]), {"saver"})
        self.assertEqual({item["type"] for item in reset["item_benefits"]}, {"saver"})
        self.assertEqual((reset["cases"], reset["logs"], reset["notifications"]), ([], [], []))
        self.assertEqual(service.validate("SELLER_002")["status"], "복구 완료")
        with self.assertRaises(KeyError):
            service.reset_seller("UNKNOWN")

    def test_failure_only_one_attempt(self):
        self.assertEqual(service.validate("SELLER_003")["status"], "담당자 검토")
        second = service.validate("SELLER_003")
        self.assertEqual(second["status"], "담당자 검토")
        self.assertEqual(second["dashboard"]["cases"][0]["attempts"], 1)
        self.assertNotIn("logistics", second["dashboard"]["benefits"])

    def test_manual_review_records_decision_and_reopens_if_still_missing(self):
        service.validate("SELLER_003")
        with self.assertRaises(ValueError):
            service.review_case("SELLER_003", "logistics", "승인", " ", "확인")
        case = service.review_case("SELLER_003", "logistics", "승인", "담당자", "별도 확인")
        self.assertEqual(case["status"], "담당자 승인")
        with self.assertRaises(RuntimeError):
            service.review_case("SELLER_003", "logistics", "거절", "담당자", "중복")
        with service.connect() as db:
            data = service.dashboard(db, "SELLER_003")
        self.assertNotIn("logistics", data["benefits"])
        self.assertTrue(any('별도 확인' in row["details"] for row in data["logs"]))
        result = service.validate("SELLER_003")
        self.assertEqual(result["status"], "담당자 검토")
        self.assertEqual(result["dashboard"]["cases"][0]["attempts"], 1)

    def test_manual_review_rejection_and_missing_case(self):
        service.validate("SELLER_003")
        case = service.review_case("SELLER_003", "logistics", "거절", "담당자", "추가 확인 필요")
        self.assertEqual(case["status"], "담당자 거절")
        with self.assertRaises(KeyError):
            service.review_case("SELLER_003", "unknown", "승인", "담당자", "확인")

    def test_ineligible_and_all_missing(self):
        for sid in ("SELLER_004", "SELLER_005"):
            self.assertEqual(service.validate(sid)["status"], "미션 미충족 또는 참여 대상 제외")
        self.assertEqual(len(service.validate("SELLER_006")["dashboard"]["benefits"]), 2)

    def test_date_mismatch_does_not_recover(self):
        with service.connect() as db:
            db.execute("UPDATE benefits SET ends='2026-09-01' WHERE seller_id='SELLER_001' AND type='logistics'")
        result = service.validate("SELLER_001")
        self.assertEqual(result["status"], "담당자 검토")
        self.assertEqual(result["dashboard"]["benefits"]["logistics"]["ends"], "2026-09-01")

    def test_late_stow_not_counted(self):
        with service.connect() as db:
            db.execute("UPDATE items SET stow='2026-09-01T10:00:00' WHERE seller_id='SELLER_002' AND vi='VI_010'")
        result = service.validate("SELLER_002")
        self.assertEqual(result["dashboard"]["stowed_count"], 9)
        self.assertNotIn("logistics", result["dashboard"]["benefits"])

if __name__ == "__main__":
    unittest.main()
