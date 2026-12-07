# 新闻情报中心 P2 进度

2026-12-07 最新增量：新增 news_sources.hotlist_api_url 的可选 HTTPS 来源配置和持久化验证证据，使用 BaoTuo 自有 baotuo.hotlist.v1 协议；不宣称 daily-hot-api 原始接口兼容。显式验证、失败日志、任务详情与进程恢复已实现，来源验证不会保存新闻。目录可读取来源证据，运行时注册表为空不再是目录的唯一判断条件。没有默认来源、实际公共平台验证或生产数据，九个平台仍未接入。流程见 HTTP_SOURCES.md；下文早期机制记录为历史。

更新时间：2026-12-06

后续更新（2026-12-07）：下述表格保留 P2 当次历史结果。P3 已让 RSS 验证 API 和共享新闻 worker 使用安全抓取器；现已在本机缓存 PostgreSQL 16.16 上运行隔离 worker/API 测试，网络仍为 mock，详见 P3_PROGRESS.md。九个平台未接入，Ubuntu/真实 HTTP 验收仍未执行。

本轮补齐（2026-12-07）：热榜 worker 现将条目写入统一 news_items 并关联追加的 snapshots，支持同新闻跨运行/榜单保留独立观察。历史 API 增加 platform_key 与前期排名/热度变化查询，比较基准不受过滤和分页影响；只比较同来源/榜单的上一成功观察，不混算热度单位。新增真实临时 PostgreSQL 的历史/API 测试和 6 项已通过的本机真实 TCP/TLS 测试。后者直接给底层传输配置 loopback fixture，不放宽生产 SSRF，也不是公共端点或平台实测；当前结果见 P3_PROGRESS.md，原表继续作为历史记录。

## 当前状态

P2 尚未完成。当前有真实 adapter 的注册契约、平台状态目录、输出校验，以及复用现有 `background_jobs` 的热榜任务队列、手动触发/重试和快照事务。**没有任何生产平台被接入，也没有真实平台热榜请求或生产快照数据。**

## 本轮完成

- 新增 `backend/app/services/news_hotlists.py`：定义平台候选目录、适配器证据与异步采集接口、显式注册表及条目校验。
- 新增管理员 API `GET /api/v1/news/hotlists/platforms`：显示规划内九个平台；没有运行时注册的合规适配器时，全部返回 `not_integrated` / `available=false`。不会用预置热榜、假排名或假热度填充。
- 适配器注册要求包括 adapter/platform 标识、真实验证时间与方式、简要验证记录、HTTPS 条款地址和条款复核时间；核验时间必须具备时区并按正确先后排序。
- 适配器输出校验覆盖条目数、榜单 key、排名唯一性、标题长度、URL 协议/凭据/明显本机地址、热度数值范围/精度与单位，拒绝不合法结果，避免其进入快照持久化路径。原文链接检查不授权出站请求；实际请求必须经单独的安全抓取器。
- 新增 `backend/app/services/news_hotlist_jobs.py`：使用现有 PostgreSQL `background_jobs` 入队，不增加队列基础设施；支持请求幂等、来源/适配器/条款证据绑定、跨副本 advisory lock、管理员配置的并发限制、有限重试/退避、worker lease 中断恢复、按 `next_crawl_at` 周期发现已启用来源、采集日志与快照单事务提交。来源在采集中停用或验证变更时不保存结果。
- 新增管理员手动触发 `POST /api/v1/news/sources/{source_id}/crawl` 和任务重试 `POST /api/v1/news/tasks/{task_id}/retry`。只有真实适配器已注册、来源保存的验证/条款证据相符且来源已启用时才入队；当前生产注册表为空，平台触发会明确拒绝，不写入热榜数据。
- 热榜来源创建时，只有运行时已注册 adapter 含完整验证证据，且提交的已审核条款地址与 adapter 一致，才会记录其验证信息；来源创建后仍默认停用。
- 新增 `backend/app/services/news_fetch.py`：匿名 HTTP(S) GET 专用抓取器，逐 DNS 结果拒绝非公网地址，通过 httpcore 网络后端连接已验证的 IP 字面量并核对实际 peer；TLS 仍以原域名校验证书，逐跳手动复核最多 3 次重定向。禁用代理、Cookie、自定义请求头和压缩响应，限制 URL/响应头/正文、总时限、全局与单主机并发。抓取器仅挂入 app lifespan，目前没有来源 API 或 worker 调用它。
- 将 httpcore 作为直接依赖声明；已锁定 requirements.txt 中包含 `httpcore==1.0.9`，未增添额外软件包或 Docker 服务。
- 更新 live OpenAPI 合约、实现计划和架构文档。未增加依赖、迁移、数据库表、生产服务或 seed 数据。

## 验证边界

| 类别 | 结果 | 说明 |
|---|---|---|
| 单元/脚本传输测试 | 81 passed | `tests/test_news.py tests/test_news_fetch.py tests/test_api.py`；抓取 HTTP 响应用本地 scripted backend，不访问公网 |
| OpenAPI 合约 | 1 passed | `api/openapi.yaml` 与 FastAPI 实时 schema 相等，管理员安全声明与路径清单通过 |
| 管理员 API + PostgreSQL | 6 skipped | 本地隔离测试 fixture 未发现 PostgreSQL 16 binaries；本轮不能声称手动采集/重试 API 或快照事务通过真实 PostgreSQL 集成验收。之前 P1 的数据库专项记录见 P1_PROGRESS.md |
| 全量后端测试 | 未完全通过 | 运行器因 Windows 权限拒绝创建/遍历 pytest 临时目录，7 个依赖 `tmp_path` 的用例在 setup/cleanup 报错；不能算作产品断言通过或失败的完整回归。全量复跑需解决测试运行器临时目录权限 |
| 真实 HTTP / 九个平台真实采集 | 未执行 | 无平台被标为已接入；也未伪称已通过验证 |
| Docker / Ubuntu | 未执行 | 未增加或启动服务 |

## 下一步

1. 逐一筛选并验证平台允许访问的真实数据接口及适用条款；需要可复核的真实 HTTP 结果和人工条款审阅，不根据第三方仓库“支持平台”列表直接接入。
2. 在 Ubuntu 原生环境使用受控测试服务器，对 HTTP、TLS 证书/SNI、DNS rebinding、IPv4/IPv6、metadata、慢速/异常 peer 和资源上限补充集成验收；当前传输测试全部是本地 scripted backend，不能视为真实 HTTP 验收。
3. 先为满足验证门槛的平台实现并验收单个平台 adapter；所有其他平台保持 `not_integrated`。
4. 在 Ubuntu 验证 worker 的真实 DB lease 恢复、周期调度、重试和多副本行为；按实际平台接口/条款完成验证后，才加入首个生产 adapter。
5. RSS 采集属于 P3；在安全抓取器完成 Linux 集成验收、RSS 解析/去重与来源验证流程前，不开放任意 RSS URL 的自动抓取。
