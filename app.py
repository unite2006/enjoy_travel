# 担当：兒島（Flaskサーバー本体・ルーティング・API処理）

from collections import Counter
import importlib
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from flask import Flask, abort, jsonify, render_template, request, url_for

import models

PREFECTURES: List[Tuple[str, str]] = [
    ("01", "北海道"),
    ("02", "青森県"),
    ("03", "岩手県"),
    ("04", "宮城県"),
    ("05", "秋田県"),
    ("06", "山形県"),
    ("07", "福島県"),
    ("08", "茨城県"),
    ("09", "栃木県"),
    ("10", "群馬県"),
    ("11", "埼玉県"),
    ("12", "千葉県"),
    ("13", "東京都"),
    ("14", "神奈川県"),
    ("15", "新潟県"),
    ("16", "富山県"),
    ("17", "石川県"),
    ("18", "福井県"),
    ("19", "山梨県"),
    ("20", "長野県"),
    ("21", "岐阜県"),
    ("22", "静岡県"),
    ("23", "愛知県"),
    ("24", "三重県"),
    ("25", "滋賀県"),
    ("26", "京都府"),
    ("27", "大阪府"),
    ("28", "兵庫県"),
    ("29", "奈良県"),
    ("30", "和歌山県"),
    ("31", "鳥取県"),
    ("32", "島根県"),
    ("33", "岡山県"),
    ("34", "広島県"),
    ("35", "山口県"),
    ("36", "徳島県"),
    ("37", "香川県"),
    ("38", "愛媛県"),
    ("39", "高知県"),
    ("40", "福岡県"),
    ("41", "佐賀県"),
    ("42", "長崎県"),
    ("43", "熊本県"),
    ("44", "大分県"),
    ("45", "宮崎県"),
    ("46", "鹿児島県"),
    ("47", "沖縄県"),
]

RESERVED_PAYLOAD_KEYS = {"user_id", "nickname", "answers"}


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def aggregate_answers(answer_records: List[Dict[str, Any]]) -> Dict[str, Any]:
    # 質問項目が未定でも対応できるよう，全キーを型ごとに汎用集計する．
    numeric_buckets: Dict[str, List[float]] = {}
    choice_buckets: Dict[str, Counter] = {}
    nested_numeric_buckets: Dict[str, Dict[str, List[float]]] = {}
    raw_values: Dict[str, List[Any]] = {}

    for record in answer_records:
        answers = record.get("answers", {})
        if not isinstance(answers, dict):
            continue
        for key, value in answers.items():
            if value is None or value == "":
                continue
            raw_values.setdefault(key, []).append(value)

            if _is_number(value):
                numeric_buckets.setdefault(key, []).append(float(value))
            elif isinstance(value, list):
                counter = choice_buckets.setdefault(key, Counter())
                for item in value:
                    if item is not None and item != "":
                        counter[str(item)] += 1
            elif isinstance(value, dict):
                sub_bucket = nested_numeric_buckets.setdefault(key, {})
                for sub_key, sub_value in value.items():
                    if _is_number(sub_value):
                        sub_bucket.setdefault(str(sub_key), []).append(float(sub_value))
            else:
                choice_buckets.setdefault(key, Counter())[str(value)] += 1

    summary: Dict[str, Any] = {}
    points: Dict[str, float] = {}

    for key in sorted(raw_values.keys()):
        entry: Dict[str, Any] = {"response_count": len(raw_values[key])}
        if key in numeric_buckets:
            nums = numeric_buckets[key]
            avg = round(sum(nums) / len(nums), 2)
            entry["numeric"] = {
                "average": avg,
                "min": min(nums),
                "max": max(nums),
            }
            points[key] = avg
        if key in choice_buckets:
            counts = dict(choice_buckets[key].most_common())
            entry["counts"] = counts
        if key in nested_numeric_buckets:
            nested_avg = {
                sub_key: round(sum(vals) / len(vals), 2)
                for sub_key, vals in nested_numeric_buckets[key].items()
            }
            entry["nested_average"] = nested_avg
            for sub_key, avg_val in nested_avg.items():
                points[f"{key}.{sub_key}"] = avg_val
        summary[key] = entry

    # 質問項目の詳細仕様が確定したら，項目固有の集計やポイント変換をここに追加する．

    return {
        "answer_count": len(answer_records),
        "summary": summary,
        "points": points,
    }


def _build_fallback_recommendation(answer_count: int) -> Dict[str, Any]:
    prefecture_scores = [
        {"code": code, "name": name, "score": 0.0}
        for code, name in PREFECTURES
    ]
    reason = (
        "推薦ロジック接続前の仮結果です"
        if answer_count > 0
        else "まだ回答が登録されていません"
    )
    ranking = [
        {
            "rank": index,
            "code": item["code"],
            "name": item["name"],
            "score": item["score"],
            "reasons": [reason],
            "highlights": [],
        }
        for index, item in enumerate(prefecture_scores[:5], start=1)
    ]
    return {
        "prefecture_scores": prefecture_scores,
        "ranking": ranking,
        "is_fallback": True,
    }


def evaluate_room(
    answer_records: List[Dict[str, Any]],
    aggregated: Dict[str, Any],
    custom_points: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    try:
        recommender_module = importlib.import_module("logic.recommender")
    except Exception:
        return _build_fallback_recommendation(len(answer_records))

    recommend_fn = getattr(recommender_module, "recommend", None)
    if not callable(recommend_fn):
        return _build_fallback_recommendation(len(answer_records))

    raw_result = recommend_fn(
        answers=answer_records,
        aggregated=aggregated,
        custom_points=custom_points,
    )
    if not isinstance(raw_result, dict):
        return _build_fallback_recommendation(len(answer_records))

    prefecture_scores = raw_result.get("prefecture_scores")
    ranking = raw_result.get("ranking")
    if not isinstance(prefecture_scores, list) or not isinstance(ranking, list):
        return _build_fallback_recommendation(len(answer_records))

    result = dict(raw_result)
    result.setdefault("is_fallback", False)
    return result


def _build_participants(answer_records: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return [
        {
            "user_id": record["user_id"],
            "nickname": record["nickname"],
            "updated_at": record["updated_at"],
        }
        for record in answer_records
    ]


def _get_latest_updated_at(answer_records: List[Dict[str, Any]]) -> Optional[str]:
    if not answer_records:
        return None
    return max(record["updated_at"] for record in answer_records)


def create_app(db_path: Optional[Path] = None) -> Flask:
    app = Flask(__name__)
    if hasattr(app, "json"):
        app.json.ensure_ascii = False
    else:
        app.config["JSON_AS_ASCII"] = False
    app.config["DB_PATH"] = Path(db_path) if db_path is not None else models.DEFAULT_DB_PATH

    models.init_db(app.config["DB_PATH"])

    def _db() -> Path:
        return app.config["DB_PATH"]

    @app.route("/", methods=["GET"])
    def index():
        return render_template("index.html")

    @app.route("/room/<room_id>", methods=["GET"])
    def room_question_page(room_id: str):
        room = models.get_room(room_id, db_path=_db())
        if room is None:
            abort(404)
        return render_template("question.html", room=room)

    @app.route("/room/<room_id>/result", methods=["GET"])
    def room_result_page(room_id: str):
        room = models.get_room(room_id, db_path=_db())
        if room is None:
            abort(404)
        return render_template("result.html", room=room)

    @app.route("/api/health", methods=["GET"])
    def api_health():
        return jsonify({"status": "ok"})

    @app.route("/api/rooms", methods=["POST"])
    def api_create_room():
        payload = request.get_json(silent=True)
        if payload is None:
            payload = {}
        if not isinstance(payload, dict):
            return jsonify({"error": "JSONオブジェクト形式で送信してください"}), 400

        room_name = payload.get("room_name", "")
        if not isinstance(room_name, str):
            return jsonify({"error": "room_nameは文字列で指定してください"}), 400

        room = models.create_room(room_name=room_name, db_path=_db())
        return (
            jsonify(
                {
                    "room_id": room["room_id"],
                    "room_name": room["room_name"],
                    "created_at": room["created_at"],
                    "room_url": url_for("room_question_page", room_id=room["room_id"]),
                    "result_url": url_for("room_result_page", room_id=room["room_id"]),
                }
            ),
            201,
        )

    @app.route("/api/rooms/<room_id>", methods=["GET"])
    def api_get_room(room_id: str):
        room = models.get_room(room_id, db_path=_db())
        if room is None:
            return jsonify({"error": "指定されたルームが見つかりません"}), 404

        answer_records = models.get_answers_by_room(room_id, db_path=_db())
        return jsonify(
            {
                "room_id": room["room_id"],
                "room_name": room["room_name"],
                "created_at": room["created_at"],
                "answer_count": len(answer_records),
                "participants": _build_participants(answer_records),
                "latest_updated_at": _get_latest_updated_at(answer_records),
            }
        )

    @app.route("/api/rooms/<room_id>/answers", methods=["GET"])
    def api_list_answers(room_id: str):
        if not models.room_exists(room_id, db_path=_db()):
            return jsonify({"error": "指定されたルームが見つかりません"}), 404

        answer_records = models.get_answers_by_room(room_id, db_path=_db())
        return jsonify(
            {
                "room_id": room_id,
                "answer_count": len(answer_records),
                "answers": answer_records,
            }
        )

    @app.route("/api/rooms/<room_id>/answers/<user_id>", methods=["GET"])
    def api_get_user_answer(room_id: str, user_id: str):
        if not models.room_exists(room_id, db_path=_db()):
            return jsonify({"error": "指定されたルームが見つかりません"}), 404

        record = models.get_answer_by_user(room_id, user_id, db_path=_db())
        if record is None:
            return jsonify({"error": "指定されたユーザーの回答が見つかりません"}), 404
        return jsonify(record)

    @app.route("/api/rooms/<room_id>/answers", methods=["POST", "PUT"])
    def api_save_answer(room_id: str):
        if not models.room_exists(room_id, db_path=_db()):
            return jsonify({"error": "指定されたルームが見つかりません"}), 404

        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return jsonify({"error": "JSONオブジェクト形式で送信してください"}), 400

        user_id = payload.get("user_id")
        if user_id is not None and not isinstance(user_id, str):
            return jsonify({"error": "user_idは文字列で指定してください"}), 400

        nickname = payload.get("nickname", "")
        if not isinstance(nickname, str):
            return jsonify({"error": "nicknameは文字列で指定してください"}), 400

        if "answers" in payload:
            answers_data = payload["answers"]
        else:
            # answersキーが無い場合は予約キー以外の項目を回答データとして受け取る．
            answers_data = {
                key: value
                for key, value in payload.items()
                if key not in RESERVED_PAYLOAD_KEYS
            }

        if not isinstance(answers_data, dict):
            return jsonify({"error": "answersはJSONオブジェクト形式で指定してください"}), 400

        saved = models.save_answer(
            room_id=room_id,
            answers_data=answers_data,
            user_id=user_id,
            nickname=nickname,
            db_path=_db(),
        )
        return jsonify(saved), 200

    @app.route("/api/rooms/<room_id>/answers/<user_id>", methods=["DELETE"])
    def api_delete_answer(room_id: str, user_id: str):
        if not models.room_exists(room_id, db_path=_db()):
            return jsonify({"error": "指定されたルームが見つかりません"}), 404

        deleted = models.delete_answer(room_id, user_id, db_path=_db())
        if not deleted:
            return jsonify({"error": "指定されたユーザーの回答が見つかりません"}), 404
        return jsonify({"deleted": True, "room_id": room_id, "user_id": user_id})

    @app.route("/api/rooms/<room_id>/result", methods=["GET"])
    def api_get_result(room_id: str):
        room = models.get_room(room_id, db_path=_db())
        if room is None:
            return jsonify({"error": "指定されたルームが見つかりません"}), 404

        answer_records = models.get_answers_by_room(room_id, db_path=_db())
        aggregated = aggregate_answers(answer_records)
        recommendation = evaluate_room(answer_records, aggregated)

        response_data = dict(recommendation)
        response_data.update(
            {
                "room_id": room["room_id"],
                "room_name": room["room_name"],
                "answer_count": len(answer_records),
                "participants": _build_participants(answer_records),
                "latest_updated_at": _get_latest_updated_at(answer_records),
                "aggregated": aggregated,
            }
        )
        return jsonify(response_data)

    @app.route("/api/rooms/<room_id>/recalculate", methods=["POST"])
    def api_recalculate_result(room_id: str):
        room = models.get_room(room_id, db_path=_db())
        if room is None:
            return jsonify({"error": "指定されたルームが見つかりません"}), 404

        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return jsonify({"error": "JSONオブジェクト形式で送信してください"}), 400

        custom_points = payload.get("points")
        if custom_points is not None and not isinstance(custom_points, dict):
            return jsonify({"error": "pointsはJSONオブジェクト形式で指定してください"}), 400

        answer_records = models.get_answers_by_room(room_id, db_path=_db())
        aggregated = aggregate_answers(answer_records)

        if custom_points:
            merged_points = dict(aggregated.get("points", {}))
            for key, value in custom_points.items():
                if _is_number(value):
                    merged_points[str(key)] = float(value)
            aggregated["points"] = merged_points

        # ポイント変更時の追加の補正処理が必要になればここに記載する．

        recommendation = evaluate_room(
            answer_records,
            aggregated,
            custom_points=custom_points,
        )

        response_data = dict(recommendation)
        response_data.update(
            {
                "room_id": room["room_id"],
                "room_name": room["room_name"],
                "answer_count": len(answer_records),
                "participants": _build_participants(answer_records),
                "latest_updated_at": _get_latest_updated_at(answer_records),
                "aggregated": aggregated,
                "custom_points": custom_points or {},
            }
        )
        return jsonify(response_data)

    @app.errorhandler(404)
    def handle_not_found(error):
        if request.path.startswith("/api/"):
            return jsonify({"error": "リソースが見つかりません"}), 404
        return error

    @app.errorhandler(405)
    def handle_method_not_allowed(error):
        if request.path.startswith("/api/"):
            return jsonify({"error": "許可されていないHTTPメソッドです"}), 405
        return error

    @app.errorhandler(500)
    def handle_internal_error(error):
        if request.path.startswith("/api/"):
            return jsonify({"error": "サーバー内部でエラーが発生しました"}), 500
        return error

    return app


app = create_app()


if __name__ == "__main__":
    app.run(debug=True)
