青禾第三个项目，覆盖杯壶、服饰和数码商品的批量导入、模型抽取、证据核验、人工复核和 CSV / JSON 导出。

- Docker 免密钥体验，运行 `docker compose up --build --wait` 后访问 http://127.0.0.1:18765/ 。该入口使用标签规则。
- Apple M1 Pro 实际完成 Qwen2.5-0.5B-Instruct 的 96 步 LoRA。模板留出集原始字段 F1 从 0.6105 到 0.9592，手写压力集从 0.3492 到 0.5000，仍低于压力集规则基线 0.5231。均为小样本虚构资料。
- 包括训练配置、原始预测、逐步训练记录、Chrome 演示截图及回归测试。权重不随源码发布。CUDA QLoRA 未实测。

[快速启动](https://github.com/zongjiandajj/qinghe-product-extraction/tree/v1.0#readme) · [训练复现](https://github.com/zongjiandajj/qinghe-product-extraction/blob/v1.0/docs/training.md) · [评测与失败分析](https://github.com/zongjiandajj/qinghe-product-extraction/blob/v1.0/docs/report.md)
