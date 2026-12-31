# HTTP 接口

[本机 Swagger UI](http://127.0.0.1:18764/docs) · [Docker OpenAPI](http://127.0.0.1:18765/openapi.json)

所有写请求使用 application/json。单条放入长度为 1 的列表。输入类目用于选择字段规范，具体“品类”仍需从资料摘录。

| 方法与路径 | 语义 |
|---|---|
| GET /health | 服务线程状态、引擎 |
| GET /api/config | 类目 JSON Schema、必填字段、演示样本 |
| POST /api/import-check | [批量导入预检](#批量导入预检)，保留原始行号和重复字段信息 |
| POST /api/jobs | 1–50 条，每条 1–2400 字。可选 Idempotency-Key 最多 128 字符。202 返回 id |
| GET /api/jobs | 最近 100 批及 pending、review、failed、approved、rejected |
| GET /api/jobs/{job} | total、finished 和逐项结果。finished 包含失败及待复核 |
| GET /api/items/{item}/events | 按写入顺序返回历史，含输出、耗时及复核说明 |
| POST /api/items/{item}/decision | version 与 action 必传，approve 提交 fields，reject 指定 note，retry 仅用于 failed |
| GET /api/jobs/{job}/export?format=csv | 仅批准项，format 可改为 json，默认 json |
| GET /api/wording?checkpoint=best | [措辞实验](wording.md)的五组归档与一组现行标签规则回放。rules 为历史标签规则，current 为同一输入的实时规则抽取。checkpoint 可取 best、96、192。默认按各自验证损失选优，steps 列出两组实际步数。tables 为各分组汇总，movements 统计升降，samples 含逐条金标、响应和错漏。只读取仓库归档 |
| GET /api/target-order | [四组字段顺序实验](target-order.md)逐条原始输出、错误和整体指标 |
| GET /api/benchmarks?split=challenge | 压力集归档，默认 test，未触发在线推理 |

## 可直接运行的一次请求

先启动本地或容器服务。示例使用标准库，依赖本机 Python 3.11。固定键重放时，若已审核会直接读取结果。

```sh
python - <<'PY'
import json, time, urllib.request
root = "http://127.0.0.1:18765/api/"
def call(path, body=None):
    headers = {"Content-Type": "application/json"}
    if path == "jobs":
        headers["Idempotency-Key"] = "example-cup-001"
    req = urllib.request.Request(root + path, None if body is None else json.dumps(body).encode(), headers)
    with urllib.request.urlopen(req, timeout=30) as response:
        return json.load(response)
item = json.load(open("examples/products.json"))[0]
batch = call("jobs", {"items": [item]})
path = "jobs/" + batch["id"]
for _ in range(120):
    row = call(path)["items"][0]
    if row["status"] not in ("queued", "running"):
        break
    time.sleep(0.5)
print(row["status"], row["report"])
if row["status"] == "review":
    # 此处只演示人工核对过的固定样本
    fields = {"商品名称":"山岚轻量保温杯","品类":"保温杯","容量":"0.48L","价格":"129元",
              "品牌":"森屿","型号":"SL-480","材质":"316不锈钢","颜色":"苔绿",
              "保温时长":"8小时","包装":"牛皮纸盒","商品卖点":"单手开盖"}
    call(f"items/{row['id']}/decision", {"version":row["version"],"action":"approve","fields":fields})
print(call(path + "/export"))
PY
```

`fields` 是本次批准的完整摘录，不是局部补丁。每个值都是原文字符串。读取 `report.evidence` 的 quote 用于表单，`report.values` 是标准化预览。`report.missing` 含全部未提取字段，`required_missing` 是其中的必填项。`record` 仅在成功入库后出现。定位偏移以 source 的 Unicode 码点计数，从零开始，end 不包含在内。

| 类目 | 额外字段 | 必填 |
|---|---|---|
| 杯壶 | 容量、保温时长 | 商品名称、品类、价格、容量 |
| 服饰 | 尺码、版型 | 商品名称、品类、价格、尺码 |
| 数码 | 功率、接口 | 商品名称、品类、价格、功率 |

通用字段还包括品牌、规格、型号、材质、颜色、尺寸、商品卖点、包装。缺失省略。一个字段对应一个连续片段。示例必填规则针对当前三组业务样本，拓展至被动配件等商品前需调整功率规则。

404 表示记录不存在。409 包括队列已满、幂等键冲突、版本过期、无可导出记录和不允许的状态转换。422 表示输入或复核校验失败。重试总次数包含首次，最多执行三次。提交失败后请先刷新状态，避免盲目重放审核。

## 售价冲突复核

输入「🎒名称：松叶杯；品类：水杯；容量：400ml；备注：售价99元，现价119元」。即使模型只返回一处价格，服务仍会扫描规范化原文中的售价、现价、价格、到手价和报价。金额按人民币元保留两位小数比较，同一金额的不同写法不会触发冲突。

两个金额不同，`report.conflicts["价格"]` 会按原文顺序保留各处的 `quote`、`start`、`end`。工作台以橙色下划线标出这些片段，价格栏留空。手工填入任一金额再批准都会返回 422。请退回核实，取得明确的资料后从已退回商品发起补交。历史记录可能没有 `conflicts`，读取时按空对象处理。

新生成的校验报告附带 `report.amounts`。每处包含标签 `label`、原文片段 `quote`、规范化原文中的字符区间 `[start, end)`、说明 `reason` 与分类 `kind`。分类包括候选报价 `offer`、排除项 `excluded` 和需澄清的报价 `uncertain`。候选之间仍可能冲突。旧报告缺少该数组时不展示核对入口。

规则只能识别明确的价格表述。复杂的优惠条件、不同规格的独立报价等仍需人工核对。

## 单条推理异常

模型适配器应返回 UTF-8 编码后不超过 64 KiB 的字符串。遇到非文本、无法编码或超长输出，工作线程把该项标为 failed，保留明确的错误说明，原始输出 raw 置空。下一件商品继续处理。可正常存储但 JSON 格式错误的文本仍保留供复核。使用同一条记录的最新 version 重试，次数上限不变。

## 字段误差分析

`GET /api/diagnostics?split=challenge&model=adapter&stage=validated` 只读取仓库内的合成实验记录。参数分别支持 test / challenge、rules / base / adapter、raw / validated。缺省参数为 test、adapter、raw。接口不读取线上商品，不创建任务，也无需下载模型。

返回 `total`、逐字段 `fields` 与按原实验顺序排列的 `samples`。每条样本的 details 列出字段、标注、预测和唯一分类。命中 correct、错值 wrong、漏填 missing 和多填 extra 互斥。issues 记录无法解析或未通过校验的原因。缺少字段和明确输出 null 通过 result 区分。

- 标注数 = 命中 + 错值 + 漏填。预测数 = 命中 + 错值 + 多填。
- 微平均 F1 = 2 × 命中 ÷ (标注数 + 预测数)。分母为零时返回 null。
- raw 使用存档原始输出。validated 使用当前代码回放校验，只计保留的原文摘录。规则变化可能影响校验后结果。无效 JSON 按零预测计算，样本仍在分母内。

## 复核草稿与变更记录

在待复核或失败记录上向 `POST /api/items/{item}/preview` 提交当前版本和完整字段。字段使用原文摘录，与批准接口一致。

```json
{"version":2,"fields":{"商品名称":"山岚轻量保温杯","品类":"保温杯","容量":"0.48L","价格":"129元"}}
```

- `report` 按供货原文重新校验并提供标准化值。未通过业务校验时仍返回 200，查看 `approvable`、`report.issues` 和 `report.required_missing`。未知字段或不符合 Schema 时返回 422，状态或版本已过期时返回 409。
- `changes` 对比模型校验后保留的原文摘录与完整表单。字段缺失表示清空。每项包含 field、before、after。变更不代表值已经通过校验。
- 预览不写审核事件、版本或商品库。批准仍在写事务内重查版本和字段。成功后 approve 事件的 detail.changes 记录修改前后值。旧事件可能没有此字段。
- 草稿按批次、商品和版本暂存在页面内存中，跨商品和站内页面切换保留。刷新、关闭或重试后不保留。其他窗口提交后以服务端版本为准。

## 售价对照与模型别名

`GET /api/price-pairs` 读取三份手写实验归档，按编号对齐，返回各方法 raw、validated、review 三阶段的逐对输出与汇总。[指标定义及复现](prices.md)列出每个分母。任一侧不可比较时 drift 为 null，两个可比较输出无其他字段变化时为 []。

实际任务遇到已知别名时，复核候选仅接受供货资料中可逐字核对的标签和值，并重新校验标准字段。若识别成功，待复核记录的 report.aliases 和复核事件 detail.aliases 保存别名到标准名的映射。原始 raw 不变。预览和批准接口维持严格 Schema，已知别名也不能直接提交。

## 查找历史批次

`GET /api/job-history?state=review&q=衬衫&limit=12` 返回 rows 和 next。旧接口 `GET /api/jobs` 仍只返回最近 100 批。工作台的「任务记录」使用新接口，按创建时间、批次号双降序翻页。

| 参数 | 用法 |
|---|---|
| state | all 为默认值。open 包含待复核和失败，pending 包含排队和运行中。也可指定 review、failed、rejected 或 approved |
| q | 最多 100 字。按原文连续子串或批次号前缀搜索，不解释通配符。原文大小写和全半角须一致 |
| limit | 每次 1 至 100 批，默认 12 |
| after | 传上一页的 next，保持其他条件不变。null 表示已到末页，省略 after 从头开始 |

原文和状态必须由同一件商品同时满足。focus 指向该批第一件符合条件的商品，其余数字统计完整批次。翻页期间新建的批次不会把旧结果向后挤。复核状态变化会影响后续匹配，点「查询」重新从头查找。

「任务记录」页面输入暮野、选择已退回，点击批次后应直接选中衬衫。[窄屏截图](screens/history-mobile.png)来自示例批次中第一件已入库、第二件已退回、第三件待复核的状态。

## 复核小结

`GET /api/jobs/{job}/summary` 对这一批当前落库的候选和批准记录做只读比较。未知批次返回 404。响应不含供货原文、字段取值、自由文本备注和原始模型输出。下载的 JSON 是打开弹窗时的整批快照，筛选仅影响显示。再次打开获取最新状态。

| 字段 | 计数规则 |
|---|---|
| counts.unchanged / edited | 有可比较的候选，入库时保留的证据片段完全相同 / 至少有一处变化 |
| counts.manual | 抽取失败后手工补录入库，不参与修改率 |
| counts.rejected / open | 退回 / 排队、执行中、失败或等待复核 |
| approved / comparable | 全部已入库 / 有候选可比的已入库 |
| edit_rate | edited 除以 comparable，分母为零时为 null |
| fields | 每个字段被改动的商品数，一件可涉及多个字段 |
| rows | 按批内顺序列出商品 ID、位置、类目、状态、执行路径、结果和新增、删除、替换的字段名 |

计数采用最后一次抽取经校验后的有效候选。模型字段别名已映射为标准键，单位格式转换本身不算人工编辑。没有保存的草稿不会进入统计。修改率会随审核标准改变，不能用来计算模型准确率或推断节省的人工时长。

![按商品回查包装字段变更](screens/review-summary.png)

## 功率与容量冲突

「品名：青岚电源；品类：电源；功率：65W；电池能量：88Wh；售价：99元；另一接口输出20W」在核对时会标出 65W 和 20W，清空功率，保留价格。即使模型只摘录一个数，或手工只填一个数，仍需退回确认。核对使用规范化后的原文位置，`report.conflicts` 按字段名返回每个有争议的片段。

0.065 千瓦和 65 W 按同一功率计算。能量、流速和明显的型号片段不算功率或容量。当前目录每件商品只能存一个主规格，双端口、多杯套装也会要求供应商给出唯一规格。规则只覆盖常见中文表达，不能替代完整的商品参数表。

[手机端核对功率](screens/power-mobile.png)

## 退回后补交

原商品已退回时点「补交供应商资料」，把商家确认后的完整描述提交一次。系统沿用类目，建立关联的单件批次，重新抽取后需要再次人工确认。在「供应商补交」中可以查看上次退回原因、展开原文差异或回到上一批次。比较按首尾相同的部分划分变化区间，多处变化之间未改的片段也可能被标亮。

```http
POST /api/items/2/corrections
Content-Type: application/json

{"version":3,"text":"品名：暮野通勤衬衫；品类：衬衫；尺码：M；售价：219元"}
```

- 使用当前条目的 `version`。成功返回 202 和新批次的 `id`。新旧条目分别有 `previous` 和 `following`，从两边都能定位对方。只有新条目批准后，才能在它所在的批次导出。原有批次的复核统计和退回结论不变。
- 一个退回条目只关联一份直接补交。请求中断后按相同版本和完全相同的原文重发，会返回原来创建的批次。不同补交内容竞争、版本过期、尚未退回或队列已满时返回 409。新资料再次退回时，请从新条目继续补交。
- 规范化后内容未改变或资料不合法返回 422。接口只接收版本和原文。单机 SQLite 事务同时写入新任务、关联和两边的事件。旧库启动时新增关联表与事件索引，不重算旧报告。普通「编辑资料并新建任务」仍可用于独立录入。

## 补交核对与整批导出

从有退回记录的原批次打开「复核小结 → 核对补交与整批导出」。点任一商品可直达最后一次补交。例：第 1 件补交两次，第 2 件直接入库，第 3 件先补交成功，下载仍按 1、2、3 排列。重新打开面板可刷新进度。

- `GET /api/jobs/{job}/reconciliation` 从指定批次逐件跟到最后一次提交，返回原序号、原条目、补交次数、最新条目与批次、类目和状态。结果中不含原文、候选或退回备注。
- `GET /api/jobs/{job}/export?scope=resolved&format=csv` 在同一 SQLite 读取事务核对全部末次记录。只要一件待处理、失败、退回或缺入库记录，整批请求就返回 409。齐备后导出最终入库字段，`原条目` 可与 `id` 对照。也支持 JSON。
- 默认 `scope=batch` 保持「导出本批」行为，仅含指定批次直接入库的商品。两种下载都不修改复核记录。应从原批次核对整批，在补交批次请求只会追踪该件。

[窄屏查看核对结果](screens/resolved-mobile.png)

## 批量导入预检

「新建任务 → 批量导入 → 检查格式」会把原始资料交给本机服务。上传文件须为 UTF-8，最多 600,000 字节。JSONL 跳过空行，仍按文件的实际行号标错，点行号能选中原文。JSON 数组按商品序号标错，数组语法错误会给出行列。两者均从 1 开始计数。

![保留第 2 行空行，提示第 3 行重复字段和第 4 行类目错误](screens/import-check.png)

`POST /api/import-check` 接收 `{"source":"原始 JSON 数组或 JSONL 字符串"}`，最多 600,000 字符。不要先把原文解析为字典，解析器可能已经覆盖重复字段。

- 预检不写任务、不跑推理。格式检查通过时返回 `format`、`total`、各类目数量 `counts` 和可提交的 `items`。相同的商品记录按原顺序保留。
- 只要有一条异常，`items` 就为空。查看 `issues` 中的 `at` 和 `reason`。整体格式或数量有误时 `at` 为 null。预检响应为 HTTP 200，调用方须确认 `issues` 为空才能提交。
- 点击「开始抽取」会重新检查当前原文。复核、补交和提交批次等 POST 接口也会检查请求里是否存在同名键。重复键直接返回 422，不修改记录。格式通过只说明可以创建抽取任务，价格冲突和字段证据仍由复核流程检查。


## 规格缺失回放

`GET /api/spec-pairs` 只读本地合成实验归档，返回 `groups` 与 `arms`。每种方案的 `summary` 包含两个阶段的配对成绩，`details` 以样本编号关联原始输出、目标字段值和判定。输入指纹、模型、逐条结果或汇总与归档不符时返回 422。不会读取商品库或调用模型。

## 离线核对入库证据

商品上架时需要确认一件事，导出表里的 109 元是不是来自供应商最后一次确认的资料。所有商品都通过复核之后，在「复核小结」点「下载入库证据 JSON」。有退回记录时，先从**原批次**打开「核对补交与整批导出」。同一页面还可下载整批商品 JSON。

![补交齐备后的整批导出与入库证据，320 像素宽](screens/evidence-320.png)

`GET /api/jobs/{job}/evidence` 在一次 SQLite 读取事务中取出指定批次及其后续版本。全批按最初的条目编号排序。任一件尚未入库，或字段、标注位置和规范化值互相矛盾时，返回 409。已下载的文件只反映导出时的记录。

- 每个条目含原编号 original、最终编号 id、最终批次 job、类目、批准时间、规范化资料 source、入库值 values 和字段依据 evidence。依据使用 Python 字符串的 Unicode 码点偏移，左闭右开，满足 `source[start:end] == quote`。
- revisions 从第一次退回开始列出各次资料及原因。changes 表示最终版本相对于该次候选的人工作业，旧记录缺少变更明细时为 null。下载时服务端将批准表单与入库摘录核对，有变更明细时还会按当时保存的候选重算差异。缺少批准事件或记录不一致会返回 409。
- **限内部复核。** 文件含供应商资料和退回备注，不含模型原始输出、完整事件日志或提交令牌。需要对外交付商品数据时，请使用原商品导出。

将配套的两份 JSON 分别保存为 products.json 与 evidence.json，在项目根目录执行以下命令。

```sh
python -m scripts.check_evidence products.json evidence.json
```

[检查脚本](../scripts/check_evidence.py)不连接数据库，不加载模型。未补交过的批次可使用「导出本批」的 JSON。存在补交时，须使用带“原条目”的整批 JSON。脚本按顺序比较商品字段和编号，检查补交链，并用当前业务规则从最终资料重算字段、金额和证据位置。脚本还校验批准时间格式、补交是否使用独立新批次、相邻两份资料是否真的有变化，并核对变更前的摘录和变更后的入库字段。离线文件不含完整原候选，无法独立发现被省略的编辑历史。核对失败时退出码为 1。规则版本不同也可能造成差异。两个文件内容一致不能证明文件来源，也无法证明供应商写的内容属实。

### 报价顺序

`GET /api/quote-order` 返回 [36 条合成输入](quote-order.md)（`rows`）与四组结果（`arms`）。`rules`、`varied`、`mention` 保留归档时的复核结论，核对输入指纹、模型标识、原始判分并重计汇总。`current` 现场运行标签规则和复核。各组的 `output`、`details` 按输入编号关联，`summary` 分开统计原始和复核结果。此接口不访问商品库或模型。

### 条件价回放

`GET /api/price-terms` 返回 60 条合成输入（`rows`）、按编号关联的分流原因（`routes`）、当前规则替代输出（`overrides`）和三组原始输出（`arms`）。每组都有历史判定 `archive` 与当前复核 `current`。两组 LoRA 额外给出混合分流回放 `hybrid`，只有路由到规则的记录才换输出。每份判定均有 `details` 和 `summary`，`ready` 仅代表不缺必填项且复核无问题。归档缺失、输入指纹不符、模型标识或判分不一致返回 422。接口不加载模型、不创建商品任务。[计分说明](price-terms.md)

## 品牌与商品名连写

在「数码」录入“澜尾小音箱；品类：音箱；功率：12W；售价：156元”，手填商品名称“小音箱”、品牌“澜尾”，点击「校验草稿」。资料中的“澜尾”只出现在连写名称里，无法单靠原文确认它是品牌。复核员可以保留“澜尾小音箱”并清空品牌，或向供应商核实后确认拆分。两种操作都要再点确认入库。修改草稿后需重新校验，之前勾选的确认不会保留。

[桌面确认](screens/brand-1440.png) · [窄屏确认](screens/brand-320.png)

- 预览中的 `approvable` 表示必填项与原文校验是否通过。若 `report.name_boundary` 存在，确认拆分后，批准请求还需把该对象放在 `confirmed_name`。不要自动回填。将完整名称作为品名并删除品牌时，省略此参数。
- 服务端在同一写事务内复算连写关系，确认内容与当前品牌、名称和原文不符则返回 422，不写商品库。成功后可从处理记录的 `detail.confirmed_name` 回查。勾选只能记录复核决定，无法证明供应商身份或商标归属。
- 规则只关注连续拼写且品牌没有在组合外另行出现的情况。资料中另有品牌标签、连写中含分隔符等情况仍由复核员核对。

### 下载后复核品牌分界

批次内任意商品有品牌分界确认时，证据文件的 `version` 为 2，相关条目新增 `confirmed_name`。其余批次仍返回版本 1。导出前会比对审批事件、已入库记录和原文分界。如有冲突，接口返回 409。商品表的字段与格式保持不变。

运行上文的 `scripts.check_evidence` 离线核验，两版文件均可读取。复算发现品牌与名称连写却没有对应确认时，包括采用旧流程入库的情况，检查会提示人工核实，不会自动补写历史确认。文件核验只检查数据一致性，不能证明操作人身份。

## 包装与配送福利对照

`GET /api/packing` 只读[固定实验](packing.md)，返回合成输入及标注、选路依据、两组 LoRA 和规则输出以及两种混合分流回放。每条可查原始输出、复核证据、差异字段和提示。复算不加载权重或读取业务批次。
