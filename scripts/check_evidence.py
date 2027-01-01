"""Compare a JSON or CSV export to its evidence without connecting to SQLite."""

import argparse
import csv
import math
import re
from io import StringIO
from pathlib import Path

from app.catalog_csv import columns, safe_cell
from app.domain import Item, clean, parse, review_fields, schema
from app.store import dump


def verify(products, bundle):
    try:
        return _verify(products, bundle)
    except (KeyError, AttributeError, TypeError, IndexError, RecursionError) as exc:
        raise ValueError("文件结构不完整") from exc


def check_edits(row, prefix):
    approved = row["approved"]
    if type(approved) not in (int, float) or not 0 < approved < math.inf:
        raise ValueError(prefix + "的批准时间无效")
    changes = row["changes"]
    if changes is None:  # Earlier approval events did not include a diff.
        return
    if not isinstance(changes, list):
        raise ValueError(prefix + "的复核变更格式无效")
    allowed = schema(row["category"])["properties"]
    seen = set()
    for entry in changes:
        field, before, after = entry["field"], entry["before"], entry["after"]
        final = row["evidence"].get(field, {}).get("quote")
        if (
            field not in allowed
            or field in seen
            or before == after
            or (before is not None and (not before or before not in row["source"]))
            or (clean(after) if after is not None else None) != final
        ):
            raise ValueError(prefix + "的复核变更与原文或入库字段不符")
        seen.add(field)


def _verify(products, bundle):
    if type(bundle["version"]) is not int or bundle["version"] not in (1, 2):
        raise ValueError("不支持的证据版本")
    items = bundle["items"]
    if not (
        isinstance(products, list)
        and isinstance(items, list)
        and 0 < len(products) == len(items) <= 50
    ):
        raise ValueError("商品数量不匹配或超出单批上限")
    with_names = bundle["version"] == 2
    if any("confirmed_name" in row for row in items) != with_names:
        raise ValueError("品牌确认记录与证据版本不符")
    legacy = 0
    direct = all("原条目" not in product for product in products)
    if direct and any(row["revisions"] for row in items):
        raise ValueError("含补交的批次请使用整批导出文件")
    checked = revisions = previous = 0
    seen = set()
    successor_jobs = {bundle["job"]}
    for n, (product, row) in enumerate(zip(products, items, strict=True), 1):
        prefix = f"第 {n} 件"
        if not isinstance(row["revisions"], list) or row["source"] != clean(row["source"]):
            raise ValueError(prefix + "的版本或原文格式不符")
        chain = [*row["revisions"], row]
        ids = [node["id"] for node in chain]
        if (
            not all(type(i) is int and i > 0 for i in ids)
            or ids != sorted(set(ids))
            or seen.intersection(ids)
            or type(row["original"]) is not int
            or row["original"] != ids[0]
            or ids[0] <= previous
            or chain[0]["job"] != bundle["job"]
            or not all(re.fullmatch("[a-f0-9]{32}", node["job"]) for node in chain)
        ):
            raise ValueError(prefix + "的批次、顺序或补交关系不符")
        previous = ids[0]
        seen.update(ids)
        for old, new in zip(chain[:-1], chain[1:], strict=True):
            if (
                not old["reason"].strip()
                or not old["source"]
                or old["source"] != clean(old["source"])
                or old["source"] == new["source"]
                or new["job"] in successor_jobs
            ):
                raise ValueError(prefix + "的退回或补交记录不符")
            successor_jobs.add(new["job"])
        expected = {"原条目": ids[0], "id": row["id"], "类目": row["category"], **row["values"]}
        if direct:
            expected.pop("原条目")
        if dump(product) != dump(expected):
            raise ValueError(prefix + "的商品字段与证据不符")
        try:
            item = Item(category=row["category"], text=row["source"])
            fields = {k: span["quote"] for k, span in row["evidence"].items()}
            result = review_fields(item, dump(fields))
        except ValueError as exc:
            raise ValueError(prefix + "的商品资料或字段不符合当前规范") from exc
        if (
            result["issues"]
            or result["required_missing"]
            or dump(result["evidence"]) != dump(row["evidence"])
            or result["values"] != row["values"]
        ):
            raise ValueError(prefix + "的证据与当前规则复算结果不一致")
        split = result.get("name_boundary")
        if "confirmed_name" in row:
            if not split or row["confirmed_name"] != split:
                raise ValueError(prefix + "的品牌确认与原文不符")
        elif split:
            # A historical record can predate explicit confirmation. Never
            # infer a human decision from the presence of a brand field.
            legacy += 1
        check_edits(row, prefix)
        checked += len(fields)
        revisions += len(chain) - 1
    if legacy:
        raise ValueError(f"{legacy} 件商品缺少品牌与名称分界确认，请人工核实")
    return f"通过 · {len(items)} 件商品，{revisions} 次补交，{checked} 处字段证据"


def verify_csv(source, bundle):
    """Compare exact exported cells. Never unescape or evaluate spreadsheet formulas."""
    try:
        reader = csv.reader(StringIO(source.removeprefix("\ufeff"), newline=""), strict=True)
        header = next(reader, [])
        resolved = header == columns(True)
        if not resolved and header != columns(False):
            raise ValueError("CSV 列名或顺序不符，请使用原始导出文件")
        rows = bundle["items"]
        if not isinstance(rows, list) or not 0 < len(rows) <= 50:
            raise ValueError("商品数量不匹配或超出单批上限")
        products = []
        for index, item in enumerate(rows, 1):
            cells = next(reader, None)
            if cells is None or len(cells) != len(header):
                raise ValueError(f"第 {index} 件缺失或 CSV 列数不符")
            product = {"id": item["id"], "类目": item["category"], **item["values"]}
            if resolved:
                product["原条目"] = item["original"]
            for field, cell in zip(header, cells, strict=True):
                if safe_cell(str(product.get(field, ""))) != cell:
                    raise ValueError(f"第 {index} 件的 {field} 与证据不符")
            products.append(product)
        if next(reader, None) is not None:
            raise ValueError("CSV 存在多余商品或空行")
    except csv.Error as exc:
        raise ValueError("CSV 引号、字段长度或分隔格式不符") from exc
    except (KeyError, AttributeError, TypeError, IndexError, RecursionError) as exc:
        raise ValueError("文件结构不完整") from exc
    # The cell comparison alone cannot validate order, lineage or quotations.
    return verify(products, bundle)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("products", type=Path)
    parser.add_argument("evidence", type=Path)
    args = parser.parse_args()
    try:
        products = args.products.read_text(encoding="utf-8-sig")
        evidence = parse(args.evidence.read_text(encoding="utf-8-sig"))
        if args.products.suffix.lower() == ".csv":
            print(verify_csv(products, evidence))
        else:
            print(verify(parse(products), evidence))
    except (OSError, ValueError) as exc:
        parser.exit(1, f"核对失败 · {exc}\n")


if __name__ == "__main__":
    main()
