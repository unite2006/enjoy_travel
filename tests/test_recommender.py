# 担当：りくと
# 推薦ロジックのテスト．実行: python -m unittest discover tests

import unittest

from logic.recommender import load_prefectures, recommend


def member(nickname, **answers):
    return {"user_id": nickname, "nickname": nickname, "answers": answers}


class PrefectureDataTest(unittest.TestCase):
    def test_47_prefectures_with_required_fields(self):
        prefs = load_prefectures()
        self.assertEqual([p["code"] for p in prefs], [f"{i:02d}" for i in range(1, 48)])
        for p in prefs:
            self.assertEqual(
                set(p["scores"]), {"nature", "onsen", "gourmet", "history", "city", "sea"}, p["name"]
            )
            for v in p["scores"].values():
                self.assertIn(v, range(1, 6), p["name"])
            self.assertGreater(p["lodging"], 0)
            self.assertTrue(p["spots"] and p["foods"])


class RecommendTest(unittest.TestCase):
    def test_output_shape_matches_app(self):
        result = recommend(answers=[member("a", departure="13", budget=40000, days=2, purposes=["温泉"])])
        self.assertFalse(result["is_fallback"])
        self.assertEqual(len(result["prefecture_scores"]), 47)
        self.assertEqual(len(result["ranking"]), 5)
        for i, item in enumerate(result["ranking"], start=1):
            self.assertEqual(item["rank"], i)
            for key in ("code", "name", "score", "reasons", "highlights"):
                self.assertIn(key, item)
            self.assertTrue(item["reasons"])
        scores = [item["score"] for item in result["ranking"]]
        self.assertEqual(scores, sorted(scores, reverse=True))

    def test_no_answers_still_returns_ranking(self):
        result = recommend(answers=[])
        self.assertEqual(len(result["ranking"]), 5)

    def test_purpose_changes_ranking(self):
        sea = recommend(answers=[member("a", purposes=["sea"])])
        history = recommend(answers=[member("a", purposes=["history"])])
        self.assertEqual(sea["ranking"][0]["name"], "沖縄県")
        self.assertNotEqual(sea["ranking"][0]["code"], history["ranking"][0]["code"])

    def test_small_budget_avoids_far_prefectures(self):
        result = recommend(answers=[member("a", departure="13", budget=20000, days=1, purposes=["sea"])])
        top_codes = [item["code"] for item in result["ranking"]]
        self.assertNotIn("47", top_codes)  # 東京から日帰り2万円で沖縄は出ない

    def test_departure_accepts_code_and_name(self):
        by_code = recommend(answers=[member("a", departure="27", budget=30000, days=2)])
        by_name = recommend(answers=[member("a", departure="大阪", budget=30000, days=2)])
        self.assertEqual(by_code["prefecture_scores"], by_name["prefecture_scores"])

    def test_custom_points_override(self):
        answers = [member("a", departure="13", budget=30000, days=1, purposes=["history"])]
        before = recommend(answers=answers)
        after = recommend(answers=answers, custom_points={"budget": 200000, "days": 5, "purposes.sea": 5})
        self.assertNotEqual(before["ranking"][0]["code"], after["ranking"][0]["code"])

    def test_invalid_values_do_not_crash(self):
        result = recommend(answers=[
            member("a", departure="???", budget="abc", days=-1, purposes=5),
            {"user_id": "b"},
        ])
        self.assertEqual(len(result["ranking"]), 5)


if __name__ == "__main__":
    unittest.main()
