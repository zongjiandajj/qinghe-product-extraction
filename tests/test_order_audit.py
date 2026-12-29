from pathlib import Path

import pytest

from scripts.order_audit import audit, clusters, delta, sensitivity, totals


def test_paired_micro_counts_include_failed_rows():
    bad = dict(correct=0, predicted=0)
    good = dict(correct=1, predicted=1)
    rows = [
        dict(before=bad, after=good, gold={"品牌": "甲"}),
        dict(before=good, after=good, gold={"品牌": "乙", "颜色": "蓝"}),
    ]
    assert totals(rows) == (2, 4, 4, 5)
    assert delta([totals(rows)]) == pytest.approx(30)
    groups = {"a": rows[:1], "b": rows[1:]}
    stats = sensitivity(groups, 200)
    assert stats == sensitivity(dict(reversed(list(groups.items()))), 200)
    assert stats["omit_one_pp"] == {"a": 0, "b": 100}
    assert stats["interval_pp"] == [0, 100]
    same = [dict(r, after=r["before"]) for r in rows]
    assert sensitivity({"a": same[:1], "b": same[1:]}, 100)["interval_pp"] == [0, 0]


def test_pairing_rejects_damaged_groups():
    rows = [
        dict(id="F01-" + key, category="杯壶", gold={"容量": "1L"})
        for key in ("standard", "copy", "alias")
    ]
    assert list(clusters("forms", rows)) == ["F01"]
    for damaged in [rows[:2], rows + [rows[0]], rows[:2] + [dict(rows[2], gold={})]]:
        with pytest.raises(ValueError):
            clusters("forms", damaged)


def test_replay_uses_raw_f1_and_separate_review_counts():
    result = audit(Path("docs/results"), 500)
    assert result["forms"]["sensitivity"]["units"] == 12
    case = result["unseen"]
    assert case["sensitivity"]["delta_pp"] == 1.8018
    assert case["sensitivity"]["omit_one_pp"]["U17"] < 0
    assert "U17" not in case["before"]["ready"]
    assert case["before"]["required_errors"] == ["U05", "U28"]
    assert case["after"]["missing"] == {"U06": ["材质"]}
    assert case["after"]["incorrect"] == {}


def test_fit_is_no_longer_an_approvable_size_in_template_replay():
    result = audit(Path("docs/results"), 50)["test"]
    assert "test-1-10-1" not in result["before"]["ready"]
    assert len(result["before"]["ready"]) == 5
    assert not result["before"]["required_errors"]
    assert len(result["after"]["ready"]) == 6
