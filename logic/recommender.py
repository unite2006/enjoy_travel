# 担当：りくと
# 回答データを受け取っておすすめ都道府県TOP5を計算して返す処理
#
# 計算の流れ（詳細は logic/README.md）
#   1. メンバーごとに 47都道府県 × 「目的の一致度」「予算」「日数」を 0〜1 で採点
#   2. メンバーごとの点数を 0〜100 にまとめる
#   3. グループの点数 = 平均 × 0.7 ＋ 最低点 × 0.3（誰か一人だけ不満な県を避ける）
#   4. 上位5件におすすめ理由と観光地・名物を付けて返す

import json
import math
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

DATA_PATH = Path(__file__).resolve().parent / "data" / "prefectures.json"

# ---- 調整用パラメータ（班で相談して変えてOK） ----
# メンバー1人分の点数の内訳の重み
WEIGHT_PURPOSE = 0.60
WEIGHT_BUDGET = 0.25
WEIGHT_DAYS = 0.15
# グループ集計：平均と最低点の比率
GROUP_MEAN_RATIO = 0.7
GROUP_MIN_RATIO = 0.3
# 費用の概算
DAILY_EXPENSE = 6000          # 1人1日あたりの食費・観光費（円）
RAIL_YEN_PER_KM = 25          # 鉄道・バスの運賃（円/km）
AIR_BASE_YEN = 12000          # 飛行機の基本料金（片道・円）
AIR_YEN_PER_KM = 12           # 飛行機の距離加算（円/km）
ROUTE_FACTOR = 1.3            # 直線距離 → 実際の移動距離の補正
AIR_MIN_DISTANCE_KM = 300     # これ未満は飛行機を使わない
ACTIVE_HOURS_PER_DAY = 12     # 1日のうち行動できる時間
HOME_PENALTY = 0.85           # 出発地と同じ県は「旅行先」として少し下げる
# 回答が無い項目のデフォルト
DEFAULT_DAYS = 2

CATEGORY_LABELS: Dict[str, str] = {
    "nature": "自然・絶景",
    "onsen": "温泉",
    "gourmet": "グルメ",
    "history": "歴史・寺社",
    "city": "都市・テーマパーク",
    "sea": "海・水辺",
}
# フロントから日本語で送られてきても受け取れるようにする
_LABEL_TO_KEY: Dict[str, str] = {}
for _key, _label in CATEGORY_LABELS.items():
    _LABEL_TO_KEY[_key] = _key
    _LABEL_TO_KEY[_label] = _key
    for _part in _label.split("・"):
        _LABEL_TO_KEY[_part] = _key


# ---------------------------------------------------------------------------
# データ読み込み
# ---------------------------------------------------------------------------

@lru_cache(maxsize=None)
def load_prefectures(path: Path = DATA_PATH) -> List[Dict[str, Any]]:
    with open(path, encoding="utf-8") as f:
        return json.load(f)["prefectures"]


def _find_prefecture(value: Any, prefectures: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """出発地を "13" / 13 / "東京都" / "東京" のどれでも受け付ける．"""
    if value is None or value == "":
        return None
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    text = str(value).strip()
    if text.isdigit():
        text = text.zfill(2)
    for pref in prefectures:
        if text in (pref["code"], pref["name"]):
            return pref
        name = pref["name"]
        short = name[:-1] if name[-1] in "都府県" else name  # 「東京」「京都」「大阪」など
        if text == short:
            return pref
    return None


# ---------------------------------------------------------------------------
# 回答の読み取り
# ---------------------------------------------------------------------------

def _to_number(value: Any) -> Optional[float]:
    if isinstance(value, str):
        value = value.replace(",", "").strip()
    elif isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        num = float(value)
    except (ValueError, OverflowError):
        return None
    return num if math.isfinite(num) else None  # 無限大や NaN は未回答として扱う


def _parse_purposes(value: Any) -> Dict[str, float]:
    """目的を {カテゴリ: 重み} にそろえる．
    ["onsen", "gourmet"] → 重み1ずつ／{"onsen": 5, "sea": 2} → そのまま重みとして使う
    """
    weights: Dict[str, float] = {}
    if isinstance(value, str):
        value = [value]
    if isinstance(value, list):
        for item in value:
            key = _LABEL_TO_KEY.get(str(item).strip())
            if key:
                weights[key] = 1.0
    elif isinstance(value, dict):
        for item, w in value.items():
            key = _LABEL_TO_KEY.get(str(item).strip())
            num = _to_number(w)
            if key and num is not None and num > 0:
                weights[key] = num
    return weights


def _parse_member(record: Dict[str, Any], prefectures: List[Dict[str, Any]]) -> Dict[str, Any]:
    answers = record.get("answers") if isinstance(record.get("answers"), dict) else {}
    budget = _to_number(answers.get("budget"))
    days = _to_number(answers.get("days"))
    return {
        "nickname": record.get("nickname") or "",
        "departure": _find_prefecture(answers.get("departure"), prefectures),
        "budget": budget if budget and budget > 0 else None,
        "days": max(1, int(days)) if days and days > 0 else None,
        "purposes": _parse_purposes(answers.get("purposes")),
    }


def _apply_custom_points(member: Dict[str, Any], custom_points: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """結果画面で条件を変えたとき（/recalculate）の上書き．全員に同じ条件を適用する．
    キー例: "budget": 50000, "days": 3, "purposes.onsen": 5（または "onsen": 5）
    """
    if not custom_points:
        return member
    member = dict(member)
    purposes = dict(member["purposes"])
    for raw_key, raw_value in custom_points.items():
        num = _to_number(raw_value)
        if num is None:
            continue
        key = str(raw_key)
        if key == "budget":
            member["budget"] = num if num > 0 else None
        elif key == "days":
            member["days"] = max(1, int(num)) if num > 0 else None
        else:
            cat = _LABEL_TO_KEY.get(key.split(".", 1)[1] if key.startswith("purposes.") else key)
            if cat:
                if num > 0:
                    purposes[cat] = num
                else:
                    purposes.pop(cat, None)
    member["purposes"] = purposes
    return member


# ---------------------------------------------------------------------------
# 移動・費用の概算
# ---------------------------------------------------------------------------

def _distance_km(a: Dict[str, Any], b: Dict[str, Any]) -> float:
    lat1, lon1, lat2, lon2 = map(math.radians, (a["lat"], a["lon"], b["lat"], b["lon"]))
    h = (math.sin((lat2 - lat1) / 2) ** 2
         + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2)
    return 2 * 6371 * math.asin(math.sqrt(h))


def estimate_trip(origin: Dict[str, Any], dest: Dict[str, Any]) -> Dict[str, Any]:
    """片道の移動時間（時間）と運賃（円）．速い方の手段を選ぶ．"""
    straight = _distance_km(origin, dest)
    route = max(straight * ROUTE_FACTOR, 20.0)  # 県内旅行でも多少は移動する
    best = {"mode": "鉄道・バス", "hours": 0.5 + route / 200, "yen": route * RAIL_YEN_PER_KM}
    if straight >= AIR_MIN_DISTANCE_KM:
        air = {"mode": "飛行機", "hours": 2.5 + straight / 650,
               "yen": AIR_BASE_YEN + straight * AIR_YEN_PER_KM}
        if air["hours"] < best["hours"]:
            best = air
    best["distance_km"] = straight
    return best


def estimate_cost(trip: Dict[str, Any], dest: Dict[str, Any], days: int) -> float:
    nights = max(days - 1, 0)
    return trip["yen"] * 2 + dest["lodging"] * nights + DAILY_EXPENSE * days


# ---------------------------------------------------------------------------
# 採点
# ---------------------------------------------------------------------------

def _purpose_score(pref: Dict[str, Any], weights: Dict[str, float]) -> float:
    scores = pref["scores"]
    if not weights:  # 目的の指定なし → 全カテゴリの平均
        weights = {key: 1.0 for key in CATEGORY_LABELS}
    total = sum(weights.values())
    return sum((scores.get(k, 1) - 1) / 4 * w for k, w in weights.items()) / total


def _budget_score(cost: float, budget: Optional[float]) -> float:
    if budget is None:
        return 1.0
    ratio = cost / budget
    if ratio <= 1.0:
        return 1.0
    return max(0.0, 1.0 - (ratio - 1.0) * 1.5)  # 予算の約1.67倍で0点


def _days_score(one_way_hours: float, days: int) -> float:
    share = one_way_hours * 2 / (days * ACTIVE_HOURS_PER_DAY)
    if share <= 0.25:
        return 1.0
    return max(0.0, 1.0 - (share - 0.25) * 2)  # 移動が行動時間の75%で0点


def score_member(member: Dict[str, Any], pref: Dict[str, Any]) -> Dict[str, Any]:
    purpose = _purpose_score(pref, member["purposes"])
    days = member["days"] or DEFAULT_DAYS
    origin = member["departure"]
    if origin is None:
        # 出発地が分からない場合は距離を考えず，予算は宿泊費と滞在費だけで判定
        trip = None
        cost = pref["lodging"] * max(days - 1, 0) + DAILY_EXPENSE * days
        days_s = 1.0
    else:
        trip = estimate_trip(origin, pref)
        cost = estimate_cost(trip, pref, days)
        days_s = _days_score(trip["hours"], days)
    budget_s = _budget_score(cost, member["budget"])
    total = 100 * (WEIGHT_PURPOSE * purpose + WEIGHT_BUDGET * budget_s + WEIGHT_DAYS * days_s)
    if origin is not None and origin["code"] == pref["code"]:
        total *= HOME_PENALTY
    return {
        "score": total,
        "purpose": purpose,
        "budget": budget_s,
        "days": days_s,
        "cost": cost,
        "trip": trip,
        "within_budget": member["budget"] is None or cost <= member["budget"],
    }


# ---------------------------------------------------------------------------
# おすすめ理由
# ---------------------------------------------------------------------------

def _group_purpose_weights(members: List[Dict[str, Any]]) -> Dict[str, float]:
    total: Dict[str, float] = {}
    for m in members:
        w_sum = sum(m["purposes"].values())
        for k, w in m["purposes"].items():
            total[k] = total.get(k, 0.0) + w / w_sum  # 1人あたりの影響を均等にする
    return total


def _build_reasons(
    pref: Dict[str, Any],
    members: List[Dict[str, Any]],
    results: List[Dict[str, Any]],
    group_weights: Dict[str, float],
) -> List[str]:
    reasons: List[str] = []

    # 1. 目的：グループの希望が多く，かつこの県の点数が高いカテゴリ
    matched = sorted(
        (k for k in group_weights if pref["scores"].get(k, 0) >= 4),
        key=lambda k: (group_weights[k] * pref["scores"][k], pref["scores"][k]),
        reverse=True,
    )[:2]
    if matched:
        labels = "」「".join(CATEGORY_LABELS[k] for k in matched)
        reasons.append(f"みんなの希望の「{labels}」が楽しめます")
    else:
        best = max(CATEGORY_LABELS, key=lambda k: pref["scores"].get(k, 0))
        if pref["scores"].get(best, 0) >= 4:
            reasons.append(f"「{CATEGORY_LABELS[best]}」が魅力の県です")

    # 2. 予算
    with_budget = [r for m, r in zip(members, results) if m["budget"] is not None]
    if with_budget:
        avg_cost = sum(r["cost"] for r in with_budget) / len(with_budget)
        man = f"約{avg_cost / 10000:.1f}万円"
        if all(r["within_budget"] for r in with_budget):
            reasons.append(f"全員の予算内で行けます（1人あたり目安 {man}）")
        else:
            over = sum(1 for r in with_budget if not r["within_budget"])
            reasons.append(f"予算を超えそうな人が{over}人います（1人あたり目安 {man}）")

    # 3. 移動時間
    trips = [r["trip"] for r in results if r["trip"] is not None]
    if trips:
        avg_hours = sum(t["hours"] for t in trips) / len(trips)
        if avg_hours <= 2.0:
            reasons.append(f"移動が短く（片道 平均約{avg_hours:.1f}時間），日程に余裕があります")
        elif all(r["days"] >= 0.8 for r in results):
            reasons.append(f"片道 平均約{avg_hours:.1f}時間で，日程内で無理なく行けます")

    # 4. 満足度のバランス
    if len(results) >= 2 and min(r["score"] for r in results) >= 70:
        reasons.append("全員の満足度がバランスよく高い候補です")

    return reasons or ["条件に比較的よく合っています"]


# ---------------------------------------------------------------------------
# メイン：app.py から呼ばれる
# ---------------------------------------------------------------------------

def recommend(
    answers: List[Dict[str, Any]],
    aggregated: Optional[Dict[str, Any]] = None,
    custom_points: Optional[Dict[str, Any]] = None,
    top_n: int = 5,
    **_: Any,
) -> Dict[str, Any]:
    """
    answers: models.get_answers_by_room() の結果（1人1要素，各要素の "answers" に回答）
    aggregated: app.py の集計結果（今は未使用．将来使う場合に備えて受け取る）
    custom_points: 結果画面で条件を変えたときの上書き値
    """
    prefectures = load_prefectures()
    members = [_parse_member(r, prefectures) for r in (answers or [])]
    members = [_apply_custom_points(m, custom_points) for m in members]
    no_answer = not members
    if no_answer:
        members = [_apply_custom_points(_parse_member({}, prefectures), custom_points)]

    group_weights = _group_purpose_weights(members)

    evaluated: List[Tuple[Dict[str, Any], float, List[Dict[str, Any]]]] = []
    for pref in prefectures:
        results = [score_member(m, pref) for m in members]
        scores = [r["score"] for r in results]
        group = GROUP_MEAN_RATIO * (sum(scores) / len(scores)) + GROUP_MIN_RATIO * min(scores)
        evaluated.append((pref, group, results))

    prefecture_scores = [
        {"code": pref["code"], "name": pref["name"], "score": round(score, 1)}
        for pref, score, _ in evaluated
    ]

    ordered = sorted(evaluated, key=lambda e: (-e[1], e[0]["code"]))
    ranking = []
    for rank, (pref, score, results) in enumerate(ordered[:top_n], start=1):
        reasons = _build_reasons(pref, members, results, group_weights)
        if no_answer:
            reasons = ["まだ回答がないため，標準的な条件で計算しています"]
        trips = [r["trip"] for r in results if r["trip"] is not None]
        ranking.append({
            "rank": rank,
            "code": pref["code"],
            "name": pref["name"],
            "score": round(score, 1),
            "reasons": reasons,
            "highlights": list(pref["spots"]),
            "foods": list(pref["foods"]),
            "estimated_cost": round(sum(r["cost"] for r in results) / len(results), -2),
            "travel_hours": round(sum(t["hours"] for t in trips) / len(trips), 1) if trips else None,
            "member_scores": [
                {"nickname": m["nickname"], "score": round(r["score"], 1)}
                for m, r in zip(members, results)
            ] if not no_answer else [],
        })

    return {
        "prefecture_scores": prefecture_scores,
        "ranking": ranking,
        "is_fallback": False,
    }
