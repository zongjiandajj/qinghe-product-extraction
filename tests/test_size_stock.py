import json

import pytest

from scripts import size_stock as study


@pytest.mark.parametrize(
    "name,blocked,positive,invalid",
    [("rules", 12, 12, 0), ("varied", 12, 12, 0), ("mention", 6, 0, 17)],
)
def test_stock_archive_preserves_clean_controls(name, blocked, positive, invalid):
    result = study.replay(study.ROOT / "docs/results/size-stock", name)
    assert result["archived"] == dict(
        single=12, positive=positive, blocked=blocked, unknown=6, invalid=invalid
    )
    assert result["current"] == dict(
        single=12, positive=positive, blocked=0, unknown=0, invalid=invalid
    )
    assert all(k.endswith(("-blocked", "-unknown")) for k in result["changed"])


@pytest.mark.parametrize("fault", ["duplicate", "missing", "fingerprint", "scheme", "outcome"])
def test_reject_incomplete_stock_archive(tmp_path, fault):
    batch = json.loads((study.ROOT / "docs/results/size-stock/rules.json").read_text())
    if fault == "duplicate":
        batch["predictions"][1] = batch["predictions"][0]
    if fault == "missing":
        batch["predictions"].pop()
    if fault == "fingerprint":
        batch["inputs_sha256"] = "invalid"
    if fault == "scheme":
        batch["adapter"] = "other"
    if fault == "outcome":
        batch["original"]["G01-positive"]["size"] = "XL"
    (tmp_path / "rules.json").write_text(json.dumps(batch))
    with pytest.raises(ValueError):
        study.replay(tmp_path, "rules")
