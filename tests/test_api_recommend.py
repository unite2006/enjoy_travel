# 担当：りくと
# API（app.py）から推薦ロジックまでを通したテスト．Flask が無い環境ではスキップする

import tempfile
import unittest
from pathlib import Path

try:
    import flask  # noqa: F401
except ImportError:
    flask = None


@unittest.skipIf(flask is None, "Flask が未インストール（pip install -r requirements.txt）")
class ApiRecommendTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        db_path = Path(tmp.name) / "test.db"
        import models
        # app.py は import 時に既定のDBを作るので，本番用のDBに触れないよう差し替える
        original = models.DEFAULT_DB_PATH
        models.DEFAULT_DB_PATH = db_path
        self.addCleanup(setattr, models, "DEFAULT_DB_PATH", original)
        from app import create_app
        self.client = create_app(db_path).test_client()
        self.room = self.client.post("/api/rooms", json={"room_name": "班旅行"}).get_json()["room_id"]

    def answer(self, nickname, **answers):
        res = self.client.post(
            f"/api/rooms/{self.room}/answers", json={"nickname": nickname, "answers": answers}
        )
        self.assertEqual(res.status_code, 200)

    def result(self):
        res = self.client.get(f"/api/rooms/{self.room}/result")
        self.assertEqual(res.status_code, 200)
        return res.get_json()

    def test_result_for_group(self):
        self.answer("A", departure="13", budget=50000, days=2, purposes=["温泉", "グルメ"])
        self.answer("B", departure="大阪", budget=60000, days=2, purposes={"history": 5})
        data = self.result()
        self.assertFalse(data["is_fallback"])
        self.assertEqual(data["answer_count"], 2)
        self.assertEqual(len(data["prefecture_scores"]), 47)
        self.assertEqual(len(data["ranking"]), 5)
        self.assertEqual([m["nickname"] for m in data["ranking"][0]["member_scores"]], ["A", "B"])

    def test_room_without_answers(self):
        data = self.result()
        self.assertFalse(data["is_fallback"])
        self.assertEqual(len(data["ranking"]), 5)

    def test_recalculate_changes_scores_without_saving(self):
        self.answer("A", departure="13", budget=30000, days=1, purposes=["history"])
        before = self.result()
        res = self.client.post(
            f"/api/rooms/{self.room}/recalculate",
            json={"points": {"budget": 200000, "days": 5, "purposes.sea": 5}},
        )
        self.assertEqual(res.status_code, 200)
        self.assertNotEqual(res.get_json()["ranking"], before["ranking"])
        self.assertEqual(self.result()["ranking"], before["ranking"])

    def test_infinite_values_do_not_break_room(self):
        self.answer("A", departure="13", budget=30000, days="1e999", purposes={"sea": "inf"})
        self.answer("B", departure=float("inf"), budget="inf", days=2)
        self.assertEqual(len(self.result()["ranking"]), 5)


if __name__ == "__main__":
    unittest.main()
