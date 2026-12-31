import json
from collections import Counter

import pytest

from app.distractions import fingerprint
from app.domain import clean
from app.price_terms import MODES, aggregate, cases, summarize
from scripts.dataset import read


def test_new_products_and_only_the_offer_condition_changes():
    rows = cases()
    assert len(rows) == len({r["id"] for r in rows}) == len({r["text"] for r in rows}) == 60
    assert Counter(r["category"] for r in rows) == {"服饰": 20, "杯壶": 20, "数码": 20}
    known = [
        clean(row["text"])
        for name in ("train", "validation", "test", "unseen", "forms", "challenge")
        for row in read(name)
    ]
    for i in range(0, len(rows), 4):
        a, b, c, d = rows[i : i + 4]
        assert [x["id"].split("-")[1] for x in (a, b, c, d)] == list(MODES)
        assert a["target"] == c["target"] and b["target"] is d["target"] is None
        assert c["text"] == a["text"] + "；" + b["text"].split("；")[-1]
        assert d["text"].startswith(a["text"] + "；现价：")
        assert d["text"].split("；")[-1] in b["text"]
        name = a["text"].split("；")[0].split("：")[1]
        assert all(name not in t for t in known)


def test_invalid_is_not_abstention_and_pairing_uses_ids():
    rows = cases()
    predictions = [
        dict(id=r["id"], raw=json.dumps({"价格": r["target"]} if r["target"] else {})) for r in rows
    ]
    batch = dict(inputs_sha256=fingerprint(rows), predictions=predictions)
    assert summarize(batch)["summary"]["raw"]["complete"] == 15
    predictions[1]["raw"] = '{"价格":"85元","价格":"85元"}'
    predictions.reverse()
    scores = summarize(batch)["summary"]
    assert scores["raw"]["invalid"] == 1 and scores["raw"]["complete"] == 14
    assert scores["raw"]["limited"] == 14
    assert scores["unsafe"] == []
    predictions.append(predictions[0])
    with pytest.raises(ValueError, match="编号"):
        summarize(batch)


@pytest.mark.parametrize(
    "name,invalid,limited,paired",
    [("rules", 0, 8, 15), ("varied", 25, 0, 1), ("mention", 29, 0, 2)],
)
def test_frozen_price_terms(name, invalid, limited, paired):
    from pathlib import Path

    from app.spec_pairs import ARMS

    batch = json.loads(Path(f"docs/results/price-terms/{name}.json").read_text())
    assert batch["model"] == name
    assert batch["adapter"] == ARMS[name]
    assert batch["device"] == ("cpu" if name == "rules" else "mps")
    result = summarize(batch)
    scores = batch["summary"]
    assert scores == aggregate(batch["details"])
    assert scores["raw"] == result["summary"]["raw"]
    assert batch["details"].keys() == result["details"].keys()
    for key, old in batch["details"].items():
        new = result["details"][key]
        assert old["raw"] == new["raw"]
        if key.endswith(("-plain", "-conflict")):
            assert old == new
    assert result["summary"]["unsafe"] == []
    assert result["summary"]["ready"] == dict(
        plain=15, limited=0, paired={"rules": 15, "varied": 1, "mention": 0}[name], conflict=0
    )
    assert scores["raw"] == dict(
        complete=0, invalid=invalid, plain=15, limited=limited, paired=paired, conflict=0
    )
    assert scores["review"]["complete"] == 0
    unsafe = [] if name == "rules" else [f"T{i:02}-limited" for i in (1, 3, 4, 7, 10, 12, 14)]
    assert scores["unsafe"] == unsafe
    assert scores["ready"] == dict(plain=15, limited=len(unsafe), paired=0, conflict=0)
