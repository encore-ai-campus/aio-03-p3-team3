import sqlite3
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException
from streamlit.testing.v1 import AppTest

from backend import main, service


def dashboard_app():
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path.cwd() / "frontend"))
    from dashboard import render

    sellers = [{"id": "A", "name": "첫 셀러"}, {"id": "B", "name": "둘째 셀러"}]

    def call(method, path, payload=None, *, missing_ok=False):
        if path == "/sellers":
            return sellers
        if path == "/validation-runs":
            return [{"id": 1, "started_at": "2026-01-01", "status": "완료"}]
        if path == "/validation-runs/1":
            return {"results": [{"seller_id": "A", "status": "정상"},
                                {"seller_id": "B", "status": "오류"}]}
        if path.endswith("/validation-runs"):
            sid = path.split("/")[2]
            if sid == "B":
                return None
            return [{"id": 1, "started_at": "2026-01-01", "finished_at": None,
                     "status": f"{sid} 결과", "error": None}]
        sid = path.split("/")[2]
        return {"seller": {"previous_stow": 0, "mock_mode": "normal"}, "item_benefits": [], "benefits": {},
                "items": [{"vi": sid, "name": f"{sid} 상품", "itr": "2026-01-01", "stow": None}],
                "cases": [], "logs": [{"actor": "자격 검증", "action": "미션 확인",
                                      "created_at": "2026-01-01", "result": sid, "details": "{}"}],
                "notifications": [], "demo_now": "2026-01-01", "promotion_end": "2026-01-31",
                "stowed_count": 0, "remaining": 10, "progress": 0, "d_day": 30}

    render(call)


class SellerHistoryTests(unittest.TestCase):
    def test_scheduled_results_are_filtered_by_seller(self):
        db = sqlite3.connect(":memory:")
        db.row_factory = sqlite3.Row
        with patch.object(service, "connect", return_value=db):
            service.seed()
            with service.connect() as db:
                db.execute("INSERT INTO validation_runs(id,started_at,status) VALUES (1,'2026-01-01','완료')")
                db.executemany("INSERT INTO validation_run_results VALUES (1,?,?,?)",
                               [("SELLER_001", "정상", None), ("SELLER_002", "실패", "ValueError")])
            self.assertEqual([row["status"] for row in main.seller_validation_runs("SELLER_002")], ["실패"])
            self.assertEqual(main.seller_validation_runs("SELLER_003"), [])
            with self.assertRaises(HTTPException) as error:
                main.seller_validation_runs("UNKNOWN")
            self.assertEqual(error.exception.status_code, 404)

    def test_switching_seller_updates_history_and_dashboard_keeps_all_results(self):
        app = AppTest.from_file(str(Path(__file__).resolve())).run()
        self.assertFalse(app.exception)
        self.assertIn("전체 셀러 정기 검증 이력", [item.value for item in app.subheader])
        app.button(key="shortcut_검증 및 복구").click().run()
        self.assertFalse(app.exception)
        self.assertNotIn("전체 셀러 정기 검증 이력", [item.value for item in app.subheader])
        self.assertIn("A 결과", str(app.dataframe[0].value))
        self.assertIn("A 상품", str(app.dataframe[2].value))
        app.selectbox[0].select_index(1).run()
        self.assertFalse(app.exception)
        self.assertIn("오류", str(app.dataframe[0].value))
        self.assertIn("B 상품", str(app.dataframe[2].value))
        self.assertNotIn("A 결과", str(app.dataframe[0].value))
        self.assertNotIn("A 상품", str(app.dataframe[2].value))

    def test_sidebar_search_and_unavailable_page(self):
        app = AppTest.from_file(str(Path(__file__).resolve())).run()
        app.text_input(key="menu_search").set_value("정산").run()
        self.assertFalse(app.exception)
        self.assertIn("▥  정산 관리", [item.label for item in app.expander])
        self.assertNotIn("nav_전체 상품", [button.key for button in app.button])
        app.button(key="nav_정산 현황").click().run()
        self.assertFalse(app.exception)
        self.assertEqual(app.title[0].value, "정산 현황")
        self.assertIn("정산 현황 기능은 준비 중입니다", [item.value for item in app.subheader])
        self.assertIn("아직 기능과 데이터가 연결되지 않았습니다", app.info[0].value)
        app.button(key="unavailable_home").click().run()
        self.assertEqual(app.title[0].value, "통합 대시보드")

    def test_new_data_views_follow_selected_seller(self):
        app = AppTest.from_file(str(Path(__file__).resolve())).run()
        app.button(key="nav_상품 검색").click().run()
        app.text_input(key="product_search").set_value("a").run()
        self.assertIn("A 상품", str(app.dataframe[0].value))
        app.selectbox[0].select_index(1).run()
        self.assertFalse(app.exception)
        self.assertIn("검색 결과가 없습니다", app.info[0].value)
        app.button(key="nav_입고 이력").click().run()
        self.assertIn("B 상품", str(app.dataframe[0].value))
        self.assertNotIn("A 상품", str(app.dataframe[0].value))
        app.button(key="nav_판매자 정보").click().run()
        self.assertIn("B", [metric.value for metric in app.metric])
        self.assertIn("둘째 셀러", [metric.value for metric in app.metric])
        app.button(key="nav_입고 미션").click().run()
        self.assertIn("입고 미션 현황", [item.value for item in app.subheader])
        app.button(key="nav_시연 설정").click().run()
        self.assertIn("시연용 장애 상황 설정", [item.value for item in app.subheader])


if __name__ == "__main__":
    dashboard_app()
