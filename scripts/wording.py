"""Rephrase only training inputs. Keep item order, categories and every target fixed."""

ALTERNATES = {
    "商品名称": "品名",
    "品类": "类别",
    "材质": "面料",
    "颜色": "色号",
    "价格": "售价",
    "容量": "净容量",
    "功率": "额定功率",
    "商品卖点": "卖点",
}


def rephrase(row):
    if not row["id"].startswith("train-"):
        raise ValueError("仅改写训练输入")
    n = int(row["id"].split("-")[-1])
    g = row["gold"]
    if n in (0, 3):
        return row.copy()
    if n in (1, 4, 7):
        aliases = ALTERNATES | ({"商品名称": "名称", "价格": "现价"} if n == 4 else {})
        pairs = list(g.items())
        # Vary the position of the price and title independently of the target order.
        pairs = pairs[n:] + pairs[:n]
        text = ("；" if n != 7 else " | ").join(f"{aliases.get(k, k)}：{v}" for k, v in pairs)
        if "价格" not in g:
            text += "；运费：5元"
    else:
        title, kind = g["商品名称"], g["品类"]
        brand = g.get("品牌", "")
        intro = {
            2: f"{brand}这款{kind}叫{title}",
            5: f"新品{title}，归类到{kind}" + (f"，{brand}出品" if brand else ""),
            6: f"{brand}的{title}是{kind}" if brand else f"这件{kind}名为{title}",
        }[n]
        fragments = {
            "材质": "采用{}",
            "颜色": "配色是{}",
            "包装": "{}包装",
            "型号": "型号{}",
            "容量": "能装{}",
            "尺码": "{}码",
            "功率": "功率{}",
            "版型": "版型{}",
            "尺寸": "尺寸{}",
            "规格": "{}发货",
            "接口": "接{}",
            "保温时长": "保温{}",
            "商品卖点": "卖点是{}",
        }
        attrs = [fragments[k].format(v) for k, v in g.items() if k in fragments]
        price = {2: "售价", 5: "现价", 6: "价格"}[n] + g["价格"]
        text = "，".join([intro, *attrs, price]) + "。"
    return dict(row, text=text)
