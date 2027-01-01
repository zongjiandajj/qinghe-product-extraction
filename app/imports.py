"""Inspect supplier batches before a JSON decoder can silently overwrite keys."""

import json
from collections import Counter

from fastapi import Request
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.domain import Item, clean

LIMIT = 50


class ImportSource(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source: str = Field(max_length=600000)


class _Duplicate:
    pass


def _object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs) or any(isinstance(x, _Duplicate) for x in result.values()):
        return _Duplicate()
    return result


def _strict(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("JSON 存在重复字段，请核对后提交")
    return result


def _invalid_number(_):
    raise ValueError("JSON 含无效数字")


async def require_unique_keys(request: Request):
    """Read the original request, even if the framework also parsed it as a dict."""
    if request.method == "POST" and (raw := await request.body()):
        try:
            json.loads(raw, object_pairs_hook=_strict, parse_constant=_invalid_number)
        except (UnicodeError, RecursionError, json.JSONDecodeError) as exc:
            raise ValueError("请检查 JSON 格式和编码") from exc


def _read(text):
    return json.loads(text, object_pairs_hook=_object, parse_constant=_invalid_number)


def _describe(errors):
    messages = []
    for error in errors:
        key = error["loc"][0] if error["loc"] else None
        if key == "category":
            messages.append("类目 category 请选择杯壶、服饰或数码")
        elif key == "text":
            messages.append("text 需为 1–2400 字的有效商品资料")
        elif error["type"] == "extra_forbidden":
            messages.append("只接受 category 和 text 两个字段")
        else:
            messages.append("每条资料应为 JSON 对象")
    return "，".join(dict.fromkeys(messages))


def repeated_inputs(items, positions):
    """Identify equal inference inputs without collapsing supplier records."""
    groups = {}
    for index, item in enumerate(items):
        groups.setdefault((item.category, clean(item.text)), []).append(index)
    return [
        dict(
            indices=indices,
            positions=[positions[i] for i in indices],
            identical=len({items[i].text for i in indices}) == 1,
        )
        for indices in groups.values()
        if len(indices) > 1
    ]


def inspect_source(source):
    text = source.removeprefix("\ufeff")
    array = text.lstrip().startswith("[")
    issues = []
    items = []
    positions = []
    result = dict(
        format="JSON" if array else "JSONL",
        total=0,
        items=[],
        issues=issues,
        counts={},
        duplicates=[],
    )
    if array:
        try:
            rows = _read(text)
        except json.JSONDecodeError as exc:
            issues.append(
                dict(at=None, reason=f"请检查第 {exc.lineno} 行第 {exc.colno} 列的 JSON 格式")
            )
            return result
        except (ValueError, RecursionError):
            issues.append(dict(at=None, reason="请检查数组内的数字和嵌套层数"))
            return result
        numbered = enumerate(rows, 1)
        result["total"] = len(rows)
    else:
        lines = [(n, line) for n, line in enumerate(text.split("\n"), 1) if line.strip()]
        numbered = lines
        result["total"] = len(lines)
    if not 1 <= result["total"] <= LIMIT:
        issues.append(dict(at=None, reason=f"每批需要 1–{LIMIT} 条资料"))
        return result
    for at, raw in numbered:
        try:
            row = raw if array else _read(raw)
            if isinstance(row, _Duplicate):
                issues.append(dict(at=at, reason="存在重复字段，请保留唯一的 category 和 text"))
                continue
            item = Item.model_validate(row)
            item.text.encode("utf-8")
            items.append(item)
            positions.append(at)
        except ValidationError as exc:
            issues.append(dict(at=at, reason=_describe(exc.errors(include_input=False))))
        except (ValueError, RecursionError):
            issues.append(dict(at=at, reason="请检查 JSON 格式和字符编码"))
    if not issues:
        result.update(
            items=items,
            counts=Counter(item.category for item in items),
            duplicates=repeated_inputs(items, positions),
        )
    return result
