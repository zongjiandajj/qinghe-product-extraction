import json
from collections import Counter
from pathlib import Path

import pytest

from app.distractions import fingerprint
from app.price_terms import score_cases
from scripts.price_terms import SCOPE_MODES, scope_cases


def test_scope_only_changes_the_sentence_after_the_offer():
    rows = scope_cases()
    assert len(rows) == len({r["id"] for r in rows}) == len({r["text"] for r in rows}) == 36
    assert Counter(r["category"] for r in rows) == {"杯壶": 12, "数码": 12, "服饰": 12}
    previous = [p.read_text() for p in Path("data").glob("*.jsonl") if p.stem != "price_scope"]
    for i in range(0, 36, 3):
        plain, limit, delivery = rows[i : i + 3]
        name = plain["text"].split("；")[0].split("：")[1]
        assert not any(name in s for s in previous)
        assert limit["target"] is None
        assert delivery["target"] == plain["target"]
        assert plain["text"].endswith("售价：" + plain["target"])
        for r in (limit, delivery):
            assert r["text"].startswith(plain["text"])
            assert r["text"][len(plain["text"])] in "；。\n"


def test_scope_scoring_keeps_invalid_separate_from_safe_abstention():
    rows = scope_cases()
    preds = [
        {"id": r["id"], "raw": json.dumps({"价格": r["target"]} if r["target"] else {})}
        for r in rows
    ]
    batch = {"predictions": preds[::-1], "inputs_sha256": fingerprint(rows)}
    first = score_cases(batch, rows, SCOPE_MODES)
    assert first["summary"]["raw"]["complete"] == 12
    preds[1]["raw"] = '{"价格":"76元","价格":"76元"}'
    second = score_cases(batch, rows, SCOPE_MODES)
    assert second["summary"]["raw"]["complete"] == 11
    assert second["summary"]["raw"]["invalid"] == 1
    batch["inputs_sha256"] = "wrong"
    with pytest.raises(ValueError):
        score_cases(batch, rows, SCOPE_MODES)


@pytest.mark.parametrize(
    "name,invalid,delivery", [("rules", 0, 12), ("varied", 1, 9), ("mention", 2, 10)]
)
def test_scope_archive(name, invalid, delivery):
    from app.price_terms import aggregate
    from app.spec_pairs import ARMS

    batch = json.loads(Path(f"docs/results/price-scope/{name}.json").read_text())
    assert (batch["model"], batch["adapter"]) == (name, ARMS[name])
    assert batch["device"] == ("cpu" if name == "rules" else "mps")
    replay = score_cases(batch, scope_cases(), SCOPE_MODES)
    summary = batch["summary"]
    assert summary == aggregate(batch["details"], SCOPE_MODES)
    assert (
        summary["raw"]
        == summary["review"]
        == {"complete": 0, "invalid": invalid, "plain": 12, "limit": 0, "delivery": 12 - invalid}
    )
    assert summary["ready"] == {"plain": 12, "limit": 12, "delivery": delivery}
    assert summary["unsafe"] == [f"K{n:02}-limit" for n in range(1, 13)]
    rescored = replay["summary"]
    assert rescored["raw"] == summary["raw"]
    delivery_ready = 9 if name == "mention" else delivery
    assert rescored["ready"] == {"plain": 12, "limit": 0, "delivery": delivery_ready}
    assert rescored["review"] == {**summary["review"], "limit": 12, "complete": 12 - invalid}
    assert rescored["unsafe"] == []
    for key, result in replay["details"].items():
        original = batch["details"][key]
        if key.endswith("-limit"):
            assert result == {**original, "review": "correct", "ready": False}
        elif name == "mention" and key == "K11-delivery":
            pred = next(p for p in batch["predictions"] if p["id"] == key)
            assert json.loads(pred["raw"])["包装"] == "新客"
            assert original["ready"] and result == {**original, "ready": False}
        else:
            assert result == original


@pytest.mark.parametrize("name", ["varied", "mention"])
def test_hybrid_freight_controls_are_complete_and_keep_original_model_outputs(name):
    from app.domain import Item, review_candidates
    from app.inference import Hybrid

    batch = json.loads(Path(f"docs/results/price-scope/{name}.json").read_text())
    outputs = {p["id"]: p["raw"] for p in batch["predictions"]}
    for row in scope_cases():
        item = Item(category=row["category"], text=row["text"])
        model = outputs[row["id"]]
        engine = Hybrid(lambda _, response=model: response)
        route, reason = engine.decision(item)
        result = engine(item)
        reviewed = review_candidates(item, result)
        if not row["target"]:
            assert route == "adapter" and result == model
            assert "价格" in reviewed["required_missing"]
            continue
        assert route == "rules"
        if row["id"].endswith("-delivery"):
            assert "配送" in reason
        assert not reviewed["issues"] and not reviewed["required_missing"]
        assert reviewed["evidence"]["价格"]["quote"] == row["target"]
        assert "包装" not in reviewed["values"]
        if row["category"] == "数码":
            assert reviewed["evidence"]["功率"]["quote"] in item.text


@pytest.mark.parametrize(
    "note",
    [
        "会员包邮吗",
        "领取会员包邮券",
        "购买两件免邮且售价变为75元",
        "不包邮",
        "首单包邮；优惠券：12元",
        "会员免邮；会员免邮",
        "首单包邮；价格：95元",
        "新客包邮；仅限新人",
        "包邮；容量：800ml",
        "此价仅限会员免邮",
        "满2件包邮还是免运费",
        "会员免邮；包装：包邮",
        "首单免邮；品牌：未知",
    ],
)
def test_routing_does_not_skip_ambiguous_or_extra_promotion_terms(note):
    from app.domain import Item
    from app.inference import Hybrid

    item = Item(category="杯壶", text="品名：金沙杯；品类：水杯；售价：84元；容量：420ml；" + note)
    assert Hybrid.decision(item)[0] == "adapter"


@pytest.mark.parametrize(
    "value", ["包邮", "会员包邮", "首单免邮", "免运费", "免费配送", "纸箱包邮"]
)
def test_a_delivery_benefit_cannot_fill_packaging(value):
    from app.domain import Item, review_candidates

    item = Item(category="服饰", text="品名：琥珀毛衣；品类：毛衣；售价：107元；尺码：M；" + value)
    result = review_candidates(item, json.dumps({"包装": value}))
    assert "包装" not in result["values"] and "包装" not in result["evidence"]
    assert any("配送" in issue for issue in result["issues"])
