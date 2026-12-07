# 新闻情报中心 Ubuntu 验证清单

2026-12-08 增量：当前源码迁移 head 为 0010_news_intelligence；新增新闻 AI/事件/日报/选题与既有编辑器关联，范围见 P5_P7_PROGRESS.md。本轮 Windows 完整回归 436 passed / 0 failed / 0 skipped（738.17 秒），末轮改动另有受影响采集/AI 专项 56 passed 和 AI 专项 17 passed，最终构建后的新闻浏览器与 AI 专项 18 passed；具体边界见 P5_P7_PROGRESS.md。以下 0009、423 等为上次基线。新增用例必须纳入目标 Ubuntu 验收：test_news_intelligence.py、test_news_intelligence_browser.py；备份恢复测试现包含新增九表的实际记录及来源/文章关联。Windows 本机测试不能替代本清单。

补充目标环境检查：使用已有 Provider 创建一条管理员确认的最小真实分析，先确认数据发送权限、模型价格与预算，记录模型/供应商/提示词版本/时间/usage 和结果状态，不把密钥或新闻全文写入报告。模拟超时/中断后确认 unknown 不自动重复收费；两个应用实例共同运行时只允许一个 news.ai 任务执行；单个采集异常不影响另一来源与 AI 原始输入保存。依次验证人工标签、事件分组确认、合并拆分、选题编辑/入选和重复建稿只产生一个既有编辑器草稿。

尚未安装或启动 Docker/WSL；不能将下列待执行步骤标记完成，也没有在真实业务库执行本次迁移。

更新时间：2026-12-07（Asia/Shanghai）。当前代码的本机验证记录见 P3_PROGRESS.md。本文是待执行步骤，不代表已经通过 Ubuntu、Docker、真实 HTTP、平台或真实 AI Provider 验收。

正文新增范围与最终验证见 P4_PROGRESS.md；最新备用增量与测试见 P4_FALLBACK_PROGRESS.md；下面 377 项为正文之前的完整基线。当前锁增加 Trafilatura 及其最小依赖，目标 Ubuntu 必须重新按哈希安装并核对实际 lxml/原生库许可证、SBOM 与安全更新；不能把 Windows wheel 的检查等同 Linux 镜像检查。正文仍无公共授权来源；备用已实现 Newspaper4k 中英文离线解析，浏览器未启用。新增源码构建工具锁，先安装 requirements-build.txt，再以 --no-build-isolation --require-hashes 安装运行依赖；Docker 构建工具隔离与原生包验证见 P4_FALLBACK_PROGRESS.md。

当前备用增量完整回归为 423 passed / 0 failed / 0 skipped（642.92 秒），前端构建与依赖哈希安装/pip check 通过；仍仅为 Windows 隔离环境，见 P4_FALLBACK_PROGRESS.md。以下 403/53 为此前主引擎基线，不能相加计数。此前正文增量完整回归为 403 passed / 0 failed / 0 skipped（608.32 秒），末轮分批清理改动后又通过 53 项正文/权限/SSRF 专项（43.24 秒，两次有重叠，含一项新增边界测试）；前端构建通过，部署工具 17 passed，交付扫描 275 文件 / 0 findings。具体验证顺序以 P4_PROGRESS.md 为准。以下 377 项记录保留作历史，不代表 Ubuntu 实测结果。

本机最新基线：前端构建通过；隔离 PG16.16 + 本机 Chrome 全量后端/浏览器回归 377 passed、0 failed、0 skipped（580.27 秒），包含 HTTP 来源配置、新闻总览和新闻管理页以及七项浏览器测试；本机 loopback TCP/TLS 6 项包含其中；部署工具 17 passed，交付目录扫描 266 文件 / 0 findings。此前 329 项为历史基线。上游供应商与新闻为受控测试输入。需要在目标 Ubuntu 环境重新执行下述步骤，不能直接沿用 Windows 结论。

## 环境与隔离

- 沿用仓库既有 Python 3.12、PostgreSQL 16 工具、依赖锁定文件和 Docker Compose。不为新闻模块部署第二套数据库或队列。
- 数据库测试在独立测试主机/CI 上运行，以普通用户执行，避免 initdb 拒绝 root。PG16_BIN 指向测试环境已有的 PostgreSQL 16 bin 目录。
- tests/conftest.py 会自行初始化临时集群，选择本机空闲端口，为各用例创建独立数据库；不把生产 DATABASE_URL 当测试目标。迁移升级/降级和恢复演练仅作用于此临时集群。
- 测试环境需有足够临时磁盘空间；加密备份和恢复产生的文件仍含合成测试数据，不应上传到公开位置。

## 新闻后端与备份回归

在已经按项目说明安装开发及测试依赖的 backend 目录执行：

```sh
PG16_BIN=/usr/lib/postgresql/16/bin .venv/bin/python -m pytest \
  --require-postgres -p no:cacheprovider -q \
  tests/test_news_feed_parser.py tests/test_news_feeds.py \
  tests/test_news_fetch.py tests/test_news_worker.py tests/test_news.py \
  tests/test_news_hot_history.py tests/test_news_history_api.py \
  tests/test_news_http_hotlists.py tests/test_news_dashboard.py \
  tests/test_news_extraction.py tests/test_news_extraction_fallback.py tests/test_news_content_jobs.py \
  tests/test_news_intelligence.py \
  tests/test_database.py tests/test_api.py tests/test_recovery.py
```

这里的 HTTP、平台返回和 AI 内容是测试 fixture/脚本传输；数据库、SQL 约束、Alembic、pg_dump/pg_restore 和加密备份文件实际运行。测试不注册生产平台，不预装新闻，不调用公共新闻源。不得把该命令通过写成真实平台或真实供应商验收。

单独运行真实本机 TCP/TLS 传输测试，无需 PostgreSQL 或外网：

~~~sh
.venv/bin/python -m pytest -p no:cacheprovider -q tests/test_news_socket_http.py
~~~

该文件启动临时 loopback HTTP/TLS 服务，并生成只在临时目录使用的测试 CA/叶证书；检查 peer、匿名请求、hostname/SNI、证书信任、超时后的下一请求，以及生产 fetcher 对 localhost/metadata 的请求前拒绝。传输正向用例直接构造 _Target，不更改生产 URL/DNS 校验。Windows 本机 6 passed；Ubuntu 必须另行记录结果。证书测试不代表公网 DNS、重定向、容器出口或真实 RSS 来源验收。

完整后端回归：

```sh
PG16_BIN=/usr/lib/postgresql/16/bin .venv/bin/python -m pytest \
  --require-postgres -p no:cacheprovider -q
```

浏览器用例需要既有 BT_TEST_CHROME、Playwright 和编译好的 frontend/dist；缺少浏览器时会明确跳过。记录 passed/failed/skipped 和跳过原因。不要用跳过结果替代浏览器验收。

启用已有 Chrome 后可先单独运行浏览器回归（以下在 backend 目录，前端需先完成 npm run build）：

~~~sh
PG16_BIN=/usr/lib/postgresql/16/bin BT_TEST_CHROME=/usr/bin/google-chrome \
  .venv/bin/python -m pytest --require-postgres -p no:cacheprovider -q \
  tests/test_browser.py tests/test_generation_browser.py tests/test_news_browser.py \
  tests/test_news_intelligence_browser.py
~~~

这些用例使用真实浏览器、本机临时应用与数据库，但供应商返回受测试控制，不会进行真实平台发布或收费模型调用。新闻 UI 的独立用例为 tests/test_news_browser.py，必须单独运行或包含在完整回归中；原有创作流程的通过记录不能替代新增新闻 UI 验收。

## 必须另外完成的真实网络验证

现有 tests/test_news_fetch.py 使用可控制的脚本 transport；test_news_socket_http.py 增加真实 loopback 传输测试。下面各项仍无 Ubuntu 完整真实网络验收结果，需要补充可复现的受控网络测试后才关闭相应任务：

1. 允许访问的公网测试端点：检查实际 socket peer、IPv4/IPv6、HTTPS 主机名/SNI/证书与超时；请求必须经过 SafeNewsFetcher。
2. DNS 全结果检查、固定连接 IP、危险重定向、云元数据/内网目标和 DNS rebinding：验证拒绝路径，并验证浏览器/容器/宿主出站限制；不能为方便测试而关闭 SSRF 防护。
3. 响应头/正文上限、无压缩要求、并发和取消、慢速响应、连接断开：监测进程 RSS 内存、CPU、打开的连接和任务延迟。
4. 多个已审核来源长期运行：观察调度频率、单源失败隔离、数据库重启恢复、worker 进程强制中断、来源修改/停用和失败重试。

正文另外验证：用自有且明确允许采集保存的测试文章/订阅；确认授权表单、RSS 内嵌全文优先、robots 禁止/重定向/限频、每一跳原文安全请求、登录/验证码/付费墙拒绝、原新闻不丢失、撤回时中止和晚到结果丢弃、过期即不返回及后台清除。在实际容器中记录一个全局提取进程、90 秒任务/20 秒解析截止、512 MiB 地址空间和 10 秒 CPU 限制是否生效，以及正文/数据库/备份增长和恢复后的期限行为。不要使用真实收费或受保护文章作默认测试输入。

公共 RSS 源需先记录许可/条款审核，管理员显式验证 endpoint，再单独启用。九个平台的生产注册表目前为空；必须逐平台取得真实可用接口和条款依据，不能拿测试 fixture 或第三方仓库支持列表标记为已接入。

## 部署与恢复边界

部署沿用 docs/DEPLOYMENT.md、docs/IMAGE_DEPLOYMENT.md 和既有 Compose。当前源码 head 为 0010_news_intelligence，运维备份从随包 Alembic 迁移读取唯一 head，数据库版本必须匹配。尚未发布的源码不会自动出现在已有 stable 镜像。

迁移到真实业务库之前先确认备份、部署版本和数据卷，按原有审批要求执行；本轮开发没有迁移业务库。旧版本备份的自动跨版本恢复未新增：使用与备份匹配的旧版本在独立恢复目标验证，再审阅后续升级方案。不要通过跳过版本比较、覆盖现有数据库或清空新闻表来完成演练。
