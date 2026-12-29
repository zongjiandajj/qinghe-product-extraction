import json
from pathlib import Path

import pytest

from app.inference import answer
from scripts.dataset import read
from scripts.key_order import by_mention
from scripts.train import training_rows


def test_only_training_target_order_changes():
    baseline = json.loads(Path("configs/varied.json").read_text())
    trial = json.loads(Path("configs/mention.json").read_text())
    assert trial == dict(baseline, target_order="mention")
    left, right = training_rows(baseline), training_rows(trial)
    assert left == right
    assert len(left) == len(right) == trial["steps"] == 192
    # Dict equality ignores key order. Verify the actual serialized targets too.
    changed = sum(answer(a["gold"]) != answer(b["gold"]) for a, b in zip(left, right, strict=True))
    assert changed == 187
    assert training_rows({"target_order": "canonical"}) == read("train")
    with pytest.raises(ValueError):
        training_rows({"target_order": "unknown"})


def test_longer_name_reserves_its_own_category_and_short_values():
    row = dict(
        id="train-0",
        text="名称：L系列衬衫；价格：85元；品类：衬衫；尺码：L",
        gold={"尺码": "L", "品类": "衬衫", "商品名称": "L系列衬衫", "价格": "85元"},
    )
    ordered = by_mention(row)
    assert list(ordered["gold"]) == ["商品名称", "价格", "品类", "尺码"]
    assert list(row["gold"])[0] == "尺码"
    with pytest.raises(ValueError):
        by_mention(dict(row, text="名称：L系列衬衫；价格：85元；尺码：L"))
    for split in ("test", "validation", "unseen", "forms", "challenge"):
        with pytest.raises(ValueError):
            by_mention(read(split)[0])


def test_trial_archive_matches_frozen_inputs_and_metrics(tmp_path):
    from fastapi.testclient import TestClient

    from app.main import create_app
    from app.target_order import SIZES, report
    from scripts.evaluate import score

    folder = Path("docs/results")
    trial = folder / "wording/mention"
    results = report(folder)
    with TestClient(create_app(tmp_path / "test.db", kind="rules")) as client:
        assert client.get("/api/target-order").raise_for_status().json() == results
        assert client.get("/api/jobs").json() == []
    assert results["step"] == 192 and results["trainable"] == 1081344
    assert json.loads((trial / "run.json").read_text())["config"] == json.loads(
        Path("configs/mention.json").read_text()
    )
    history = [json.loads(line) for line in (trial / "history.jsonl").read_text().splitlines()]
    assert [r["step"] for r in history] == list(range(1, 193))
    checkpoints = [r for r in history if "val_loss" in r]
    assert len(checkpoints) == 6
    assert (
        int((trial / "best_step.txt").read_text())
        == min(checkpoints, key=lambda r: r["val_loss"])["step"]
    )
    for split, n in SIZES.items():
        group = results["groups"][split]
        assert sum(group["movements"].values()) == n
        batch = json.loads((trial / f"{split}.json").read_text())
        assert score(batch["rows"]) == batch["metrics"]
        assert [
            {k: v for k, v in r.items() if k not in ("ms", "raw")} for r in batch["rows"]
        ] == read(split)
        for arm in ["before", "after"]:
            total = group[arm]
            assert total["gold"] == total["missing"] + total["wrong"] + total["correct"]
            samples = group["samples"]
            assert sum(r[arm]["exact"] for r in samples) == total["exact"]
            assert sum(r[arm]["correct"] for r in samples) == total["correct"]


def test_trial_pairs_by_id_and_rejects_drift():
    from app.target_order import paired

    source = Path("docs/results/wording")
    left, right = [
        json.loads((source / name / "test.json").read_text()) for name in ("varied", "mention")
    ]
    expected = paired("test", left, right)
    right["rows"].reverse()
    assert paired("test", left, right) == expected
    right["rows"][0]["text"] += "改"
    with pytest.raises(ValueError, match="输入或标注"):
        paired("test", left, right)
    right["rows"][0] = right["rows"][1]
    with pytest.raises(ValueError, match="编号重复"):
        paired("test", left, right)
