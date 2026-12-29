import json
from collections import Counter

import pytest

from app.distractions import fingerprint
from app.domain import clean, normalize
from app.spec_pairs import assess, cases, summarize
from scripts.dataset import read


def test_interventions_are_balanced_and_new():
    rows = cases()
    assert len(rows) == len({r["id"] for r in rows}) == len({clean(r["text"]) for r in rows}) == 24
    assert Counter(r["field"] for r in rows) == {"尺码": 8, "功率": 8, "容量": 8}
    seen = {
        clean(r["text"])
        for split in ("train", "validation", "test", "unseen", "challenge", "forms")
        for r in read(split)
    }
    for a, b in zip(rows[::2], rows[1::2], strict=True):
        assert a["id"].split("-")[0] == b["id"].split("-")[0]
        assert not a["target"] and b["text"].startswith(a["text"])
        assert b["target"] in b["text"][len(a["text"]) :]
        assert clean(a["text"]) not in seen and clean(b["text"]) not in seen
        assert normalize(b["field"], b["target"])


def test_correct_omission_requires_a_readable_object():
    a, b = cases()[:2]
    for invalid in ('{"功率":"65W","功率":"45W"}', "[]", "{"):
        assert set(assess(a, invalid).values()) == {"invalid"}
    assert assess(a, '{"功率":"65W"}') == dict(raw="false_fill", review="correct")
    assert set(assess(b, "{}").values()) == {"miss"}
    assert set(assess(b, '{"功率":"45W"}').values()) == {"correct"}


def test_only_an_intact_pair_gets_credit():
    rows = cases()
    predictions = [
        dict(id=r["id"], raw=json.dumps({r["field"]: r["target"]} if r["target"] else {}))
        for r in rows
    ]
    batch = dict(inputs_sha256=fingerprint(rows), predictions=predictions)
    assert summarize(batch)["summary"]["review"]["paired"] == 12
    predictions.reverse()
    predictions[-1]["raw"] = "{"
    assert summarize(batch)["summary"]["raw"]["paired"] == 11
    with pytest.raises(ValueError):
        summarize(dict(batch, inputs_sha256="bad"))
    with pytest.raises(ValueError):
        summarize(dict(batch, predictions=predictions + [predictions[0]]))


def test_archive_replay_and_checkpoints():
    from pathlib import Path

    from app.domain import Item, rules
    from app.spec_pairs import ARMS

    root = Path("docs/results/spec-pairs")
    expected = {"rules": (6, 6, 0), "varied": (2, 3, 13), "mention": (6, 8, 7)}
    for name, adapter in ARMS.items():
        batch = json.loads((root / f"{name}.json").read_text())
        assert (batch["model"], batch["adapter"], batch["device"]) == (
            name,
            adapter,
            "mps" if adapter else "cpu",
        )
        assert all(r["ms"] >= 0 for r in batch["predictions"])
        result = summarize(batch)
        assert result["summary"] == batch["summary"] and result["details"] == batch["details"]
        raw, review = (result["summary"][k] for k in ("raw", "review"))
        assert (raw["paired"], review["paired"], raw["invalid"]) == expected[name]
        if name == "rules":
            for row, prediction in zip(cases(), batch["predictions"], strict=True):
                assert rules(Item(category=row["category"], text=row["text"])) == prediction["raw"]


def test_read_only_spec_api(tmp_path):
    from fastapi.testclient import TestClient

    from app.main import create_app

    with TestClient(create_app(tmp_path / "empty.db", kind="rules")) as client:
        view = client.get("/api/spec-pairs").raise_for_status().json()
        assert len(view["groups"]) == 12
        side = view["arms"]["mention"]["details"]["W02-absent"]
        assert side["raw"] == {"status": "false_fill", "value": "18瓦"}
        assert side["review"] == {"status": "correct", "value": None}
        assert client.get("/api/jobs").json() == []


@pytest.mark.parametrize("key", ["adapter", "model", "device", "summary", "details"])
def test_spec_report_rejects_stale_results(tmp_path, key):
    from pathlib import Path

    from app.spec_pairs import report

    source = Path("docs/results/spec-pairs/rules.json")
    batch = json.loads(source.read_text())
    batch[key] = "modified"
    (tmp_path / "rules.json").write_text(json.dumps(batch))
    with pytest.raises(ValueError):
        report(tmp_path)


def test_contract_diagnosis_matches_frozen_verdict():
    from pathlib import Path

    from app.domain import contract_errors
    from app.spec_pairs import report

    assert contract_errors("杯壶", []) == ["顶层必须是对象"]
    assert len(contract_errors("杯壶", {"容量": "", "价格": 5, "颜色": "x" * 181})) == 3
    arms = report(Path("docs/results/spec-pairs"))["arms"]
    counts = {}
    for name, arm in arms.items():
        reasons = Counter()
        for row in arm["details"].values():
            assert bool(row["problems"]) == (row["raw"]["status"] == "invalid")
            reasons.update(row["problems"])
        counts[name] = dict(reasons)
    assert counts == {
        "rules": {},
        "varied": {
            "含 1 个未定义字段": 13,
            "价格需为 1 至 180 字的非空字符串": 1,
            "功率需为 1 至 180 字的非空字符串": 1,
        },
        "mention": {"含 1 个未定义字段": 5, "容量不属于数码类目": 2},
    }
