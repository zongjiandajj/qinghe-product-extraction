# 架构与设计取舍

```mermaid
flowchart TB
    subgraph Client[浏览器]
        UI[导入 / 任务 / 复核 / 导出]
        View[模型对比]
    end
    subgraph Process[单个 FastAPI 进程]
        API[路由与请求模型]
        Store[Store 事务边界]
        Worker[后台线程]
        Engine[规则 / 基座 / LoRA 三选一]
        Domain[Schema · 证据 · 业务规则]
    end
    UI --> API
    API --> Store
    Store <--> DB[(SQLite WAL)]
    Worker -->|原子认领一条| Store
    Worker --> Engine
    Worker --> Domain
    Store -->|批准前复验| Domain
    View --> API
    API --> Reports[评测 JSON]
    Train[监督微调] --> Adapter[本地适配器]
    Adapter --> Engine
    Eval[离线评测] --> Engine
    Eval --> Reports
```

## 从 0.48L 到 480 mL

1. 浏览器 `app/static/app.js` 将单条也包装成 items 数组。`app/main.py` 的 submit 接口交给 `Store.submit`，整批事务落盘后返回 202。相同幂等键与相同请求体重放只返回原任务，不重复排队。键相同、请求体不同返回 409。客户端未提供键时每次创建新批次。
2. lifespan 启动一个线程。`Store.claim` 在短写事务内按 id 认领 queued 商品，转为 running，增加版本号和尝试次数。事务结束后才运行模型。同一数据库使用本机文件锁，重启将中断的 running 转 failed，保留排队数据。
3. `app/domain.py` 的 clean 做 NFKC、去零宽空格、折叠横向空白。原始 text 不改。`app/inference.py` 用聊天模板生成稀疏 JSON。运行时明确选择一种引擎，加载失败直接导致启动失败。不会在评测里悄悄切回规则。
4. `inspect` 拒绝重复键、未知属性、空值及多余包装。字段只接受资料中的连续片段。按键名优先定位，记录规范化原文的左闭右开字符区间，用 Decimal 把 `0.48L` 换成 `480 mL`。证据保留 `0.48L`。原价、定金、明显否定和多值冲突会触发拦截。可选字段缺失留空。
5. `Store.process` 保存模型原文、错误、用时和待复核建议。无效 JSON 可重试，或由人工根据原文摘录。`Store.decide` 在同一个写事务内读取版本、复验全部字段、写 catalog 和 events。入库后不可再次批准。退回需要原因，修改资料以新任务提交，原批次保留。
6. 导出只读取已批准的快照。CSV 加 UTF-8 BOM，并对公式前缀增加单引号。JSON 保留字符串，价格统一按人民币元表示。

## 为什么先做单机

16 GB 统一内存下，单模型队列限制推理并发为一，Web 仍可查询和复核。最多 200 条等待或运行中，超出整批拒绝。SQLite 的唯一键、事务和 WAL 已能覆盖此场景，减少服务依赖。代价是长请求会阻塞后续推理，不支持多机认领、租约续期和跨主机文件锁。扩大规模前先测排队时间，再考虑独立推理进程和外部队列。

## 信任边界

原文匹配证明字符出现过，无法证明语义归属。多 SKU 混写、同名品牌、赠品、隐含否定、换算规则外的单位仍需人工判断。按标记识别部分指令攻击，不能保证覆盖所有变体。要求一条资料对应一个 SKU。原文冲突应退回更正，禁止直接造价。当前没有独立审核人认证、租户隔离、删除策略或真实电商平台发布接口。上架完成在本项目中指通过审核并生成可导入的结构化记录。
