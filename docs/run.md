# 运行与部署

## 无模型演示

在仓库根目录运行 `docker compose up --build --wait`，访问 http://127.0.0.1:18765/ 。`docker compose ps` 应显示 healthy。`docker compose logs -f web` 查看日志。端口被占用时先 `export PRODUCT_PORT=18766`。停止用 `docker compose down`。普通用户运行容器，SQLite 数据存放于项目专用 catalog 卷。此镜像只打包 Web 依赖和评测结果，不挂载宿主机 .env、数据库或模型。

也可在 macOS 或 Linux 上直接使用 Python 3.11。Windows 请在 WSL2 或 Docker 下运行，进程互斥使用 fcntl。

```sh
python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
ENGINE=rules ./scripts/start.sh
```

访问 http://127.0.0.1:18764/ 。启动脚本优先使用当前项目的 .venv。终端按 Ctrl+C 停止，或在仓库中运行 `./scripts/stop.sh`。后者要求 lsof、工作目录和命令行同时匹配。使用自定义 PORT 启停时传入同一个值。当前生成结束后退出。

## 配置

本地可参考 [.env.example](../.env.example) 创建未跟踪的 .env。进程环境变量优先，重启后生效。首次打开只显示空任务，不自动写入案例。

| 名称 | 默认值 | 用途 |
|---|---|---|
| ENGINE | rules | rules、base、adapter |
| BASE_MODEL | Qwen/Qwen2.5-0.5B-Instruct | 指定该模型 ID 时固定 revision，或填写本地目录 |
| DEVICE | cpu | cpu、mps、cuda |
| ADAPTER | 空 | adapter 模式填 runs/mps/best 等目录 |
| DB_PATH | .local/catalog.sqlite | 单进程独占，不要放网络盘 |
| PORT | 18764 | 宿主机启动脚本使用，从 shell 传入 |
| PRODUCT_PORT | 18765 | Compose 映射到 127.0.0.1 |

真实推理按[训练手册](training.md)安装额外依赖。若使用 CPU，建议先只跑单条。`curl -fsS http://127.0.0.1:18764/health` 查看引擎和工作线程。健康检查不执行生成。设备或权重不可用时检查启动终端。已加载模型推理报错后可修正环境、以同一数据库重启并点击重试。

遇到重复键、代码围栏、非法字段名，先展开“抽取原始输出”。贪心解码在同一输入下重复失败的可能性高。此时按原文手动摘录，或退回后重新导入。禁止把缺失售价猜成原价。排队任务在重启后按新配置执行，历史事件保留执行时引擎类别。

## 本地验收

```sh
python -m pip install -r requirements-dev.txt
ruff check app scripts tests
ruff format --check app scripts tests
python -m pytest -q
node --check app/static/app.js
docker compose config -q
```

浏览器验收另需安装 Google Chrome 及 `python -m pip install playwright==1.66.1`。运行 `python -m scripts.browser_test --port 18765` 在 Docker 演示上创建虚构批次。使用本项目训练的适配器时可执行 `python -m scripts.browser_test --port 18764 --shots runs/screens`。脚本会对示例执行真实入库和退回，使用测试库，避免混入业务数据。基座未经微调时不保证通过该界面断言。

测试服务只监听回环地址。单用户数据保存在本机明文 SQLite，停服后再备份数据库及同目录关联文件。不要提交或输入敏感资料。

### 拦截区间价

新建杯壶任务，粘贴「品名：青谷水壶；品类：水壶；容量：480毫升；备注：🎒活动售价９９元至１２９元。」。聚焦价格可看到整段区间。尝试录入 129元 并校验，系统仍要求核实唯一售价。可填写退回原因后结束处理。[查看窄屏实测](screens/price-range.png)
