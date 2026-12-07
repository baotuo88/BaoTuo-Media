# 新闻情报中心 P3 进度

更新时间：2026-12-07（Asia/Shanghai）

## 状态

P3 正在进行，RSS/Atom 字节解析、来源显式验证、管理员手动采集与基于既有后台任务表的 RSS 入库基础已实现。现已新增真实 API 的前端来源/订阅管理页、新闻搜索收藏、热榜历史、任务日志和数据库总览，见 P6_PROGRESS.md。还没有任何公共 RSS 来源被验证/启用，没有 Ubuntu 验收。新增本机真实 TCP/TLS 与浏览器测试独立列出，不替代公共 RSS 或平台验收。本进度不表示新闻中心已完成。

## 本轮 HTTP 配置与页面增量（2026-12-07）

用户确认没有可提供的热榜 API/RSS。实现来源范围的可选匿名 HTTPS 配置及 baotuo.hotlist.v1 规范协议，不假定 daily-hot-api 兼容；0009_news_http_sources 追加可空字段和 CHECK，不创建来源或修改既有数据。验证不保存新闻且保持停用；来源变更清除旧验证。验证任务日志、取消、租约过期及进程恢复有审计；失败不泄露上游正文。普通采集在换源后无论成功或失败都丢弃旧请求结果，不安排旧请求重试或写回错误。

新增来源日志和任务详情 API、来源 platform_key 筛选、真实数据库总览；前端新增后台导航与来源/新闻/热榜历史/任务页面。统计为上海日期完整数据库汇总，近七日只列采集量，不虚构跨平台热度。正文主引擎与授权/留存流程已在后续增量加入，见 P4_PROGRESS.md；AI 分析/事件/选题与创作关联仍未实现。HTTP 流程和协议见 HTTP_SOURCES.md。

增量测试：HTTP 协议/真实隔离 PostgreSQL 与既有 RSS 单项初步复测 41 passed（21.07 秒）；既有新闻/worker/历史/API/SSRF/socket 回归 115 passed（75.43 秒）；数据库总览与新闻真实 Chrome 流程 4 passed（22.98 秒）。这些不相加冒充唯一用例数，也不代替最终全量回归。数据库实际运行，公共新闻响应为 Mock，浏览器截图为隔离测试数据。后续新增换源失败保护与取消测试包含在最终全量回归中。

## 本轮实现

- 新增 backend/app/services/news_feed_parser.py：只接收内存 bytes，不接收 URL、不发网络请求；支持受限 RSS 2.0、RDF/RSS 与 Atom 基础字段；拒绝 DTD/entity，限制输入字节数、XML 深度/节点数和单次条目数。只提取标题、作者、时间、最多 1200 字摘要及合规 HTTP(S) 原文链接；过滤主动 HTML 内容，不保存 RSS content:encoded 或 Atom content 全文。
- 复核 feedparser 6.0.14：软件许可证本身可接受，但 2026-12-07 查到其 sanitizer 安全问题仍有未合并修复 PR。因此本阶段暂不增加 feedparser 或其 requests 等依赖；记录见 LICENSE_AUDIT.md。当前标准库 parser 是受控字段解析，不声称具备 feedparser 完整格式兼容。
- 新增 backend/app/services/news_feeds.py：管理员显式验证 RSS endpoint，只有成功取得并解析 RSS/Atom 内容且已记录 terms URL / review 时间后才记录 rss_live 验证证据。验证不会启用来源。请求期间如 feed URL/terms 配置被修改，拒绝写入旧验证状态。
- RSS 与热榜任务共享既有 background_jobs 消费器、租约、并发配置和重试框架，使用独立 news.rss job type。管理员手动 refresh / retry 和周期发现只针对已启用且实时验证的 RSS 来源。
- 通过 source-native ID 优先、source-scoped canonical URL hash 次之、规范标题+时间回退 ID 实现幂等。重复条目只更新既有新闻的 last-seen / 显示字段，不跨来源合并。所有入库沿用现有 news_items，没有新增迁移或生产数据库变更。
- API 新增管理员 POST /api/v1/news/sources/{source_id}/verify，现有 /crawl 与 /tasks/{task_id}/retry 可用于 RSS 和已注册热榜来源。同步更新 live OpenAPI。

## 可靠性与安全补齐（2026-12-07）

- XML 通过 Expat 解码后的声明回调拒绝 DTD/实体，覆盖 UTF-8、UTF-16 BOM、UTF-16 LE/BE，避免仅匹配 ASCII 字节的绕过；预检节点数/深度后再提取 ElementTree 字段。嵌套 XML 摘要保留文本顺序并丢弃 script/svg 等主动内容；异常日期不会丢弃整个 feed。
- 不把 GUID/Atom ID 当 HTML，也不直接截断长 ID；超长 ID 采用完整值 SHA-256，防止相同前缀的不同新闻误合并。
- 增加来源关键词过滤：对标题和摘要做 NFKC/casefold 后的任一关键词字面匹配；空列表不过滤。items_seen 仍统计观察到的全部条目。重复条目中缺失的作者、发布时间和摘要不会清空既有值，收藏和首次发现时间保留。
- 每次 claim 带 attempt/locked_at 租约令牌及来源配置签名，执行前、提交及错误写回均验证所有权。来源停用后重新启用、URL 换源重新验证、关键词等变更都不能让旧结果写入新配置；过期旧执行进程既不能保存结果，也不能把恢复后新 attempt 标为失败。
- 相同 request ID 继续返回原任务；同来源不同请求的重叠采集返回 source_busy。调度查询先排除已有活动任务的来源，不合格来源延后到下次间隔；消费者发现周期最长等待 30 秒。采集/失败落库期间数据库异常也会进入退避，不使周期循环永久退出。
- 新增 tests/test_news_worker.py，使用临时 PostgreSQL 16.16 数据库及明确标注的 mock HTTP；API 手动采集测试改为显式驱动 claim/execute，避免周期任务与手动刷新竞争。
- 全量回归发现 maintenance/audit.py 固定使用 0007_operations 导致新版本备份失败。改为读取随包 Alembic 的唯一 head，继续严格比较数据库版本；备份计数原本即来自完整 ORM catalog，未改变加密、恢复目标隔离或版本匹配边界。恢复测试增加六张新闻表的合成 fixture，验证收藏、快照关联、正文失败状态与停用状态可完整恢复。没有执行生产备份、恢复或迁移。

## 验证证据与限制

### 本轮历史查询与网络补齐（2026-12-07）

- 新增 services/news_items.py，RSS/热榜共用来源范围内的幂等写入。热榜采集关联 news_item_id；同新闻的多次/多榜单观察仍各存一条快照，保留当时标题/URL/排名/热度，不影响收藏与首次发现时间。
- 新增 services/news_hot_persistence.py、news_snapshot_changes.py。历史分页支持 platform_key；按上一成功且有该榜单观察的运行返回 previous_rank、rank_change、heat_change、comparison_captured_at、is_new，分页/日期/关键词不能改变比较基准；新闻消失后回榜不会拿更早的排名冒充前一期。不同单位热度不相减，无基准不填 0。当前适配器契约拒绝空热榜，多榜单的成功空集尚无独立运行记录。
- GET /items 增加 category、seen_after/seen_before（按 first_seen_at 闭开区间）；两类历史查询均拒绝无时区、反向或相等时间边界。格式合法但未知的 platform_key 返回空历史，不等于接入该平台。
- RSS/Atom 支持以最终响应 URL 为基准的相对原文链接，以及逐层 xml:base；Atom self/edit/enclosure 不作为文章链接。RSS GUID 只在允许 permalink 且为绝对 HTTP(S) 时作为后备链接。畸形 GUID URL、私网 base 保留标题并丢弃 URL，不中断其他条目，不发起额外网络请求。
- 新增 tests/test_news_hot_history.py（真实临时 PostgreSQL + 合成 adapter 输出）、test_news_history_api.py（登录/CSRF/ASGI + 真实临时 PostgreSQL）和 test_news_socket_http.py（真实本机 TCP/TLS）。只使用既有依赖，没有新增生产来源、迁移或 Docker 服务。
- 本机读取超时测试曾卡在测试服务器退出：先等待 server.wait_closed，再取消故意挂起的 handler 会一直等待活动连接。调整 fixture 关闭顺序并给清理加时限后，6 项独立 socket 测试全部通过；生产 SSRF 校验未改动。

### 本轮验证结果

| 类别 | 结果 | 证据与边界 |
|---|---|---|
| 本机真实 TCP/TLS | 6 passed，1.14 秒 | test_news_socket_http.py；真实 loopback 连接/临时证书，正向传输直接指定 target，不是公网端点或平台验收 |
| 新闻/历史 API/worker/备份专项初测 | 159 passed，1 failed，96.26 秒 | 唯一失败为新测试把格式合法的未知 platform_key 误断言为 422；实现按格式验证且无数据时返回空历史。改为分别验证未知合法 key 与非法格式，未改动生产过滤规则 |
| 全量后端初测（未启用 Chrome） | 322 passed，1 failed，6 skipped，391.11 秒 | 新闻用例通过；原图片恢复测试在旧消费者尚未退出时准备下一任务，出现竞态。修正为停止旧消费者后模拟中断，保留恢复成功和仅一次供应商请求断言；只修改测试，不修改图片生产业务 |
| 恢复/历史 API 定向复测 | 15 passed，44.72 秒 | test_live_images.py、test_news_history_api.py，隔离 PG16.16；图片供应商仍为 MockTransport，不是真实收费调用 |
| 前端构建 | 通过 | npm run build（tsc --noEmit + Vite）；受限执行首次因 spawn EPERM 失败，使用自动审核通过的本机执行权限重跑成功，没有部署服务 |
| **最终全量回归（含 Chrome）** | **329 passed，0 failed，0 skipped；538.30 秒；exit 0** | PG16_BIN 指向隔离 PostgreSQL 16.16、BT_TEST_CHROME 指向本机 Chrome；pytest -p no:cacheprovider -q --require-postgres。真实数据库/迁移/备份恢复、本机 TCP/TLS、原有六项浏览器流程均执行；上游新闻/平台/AI 返回仍为明确测试输入，不代表真实公共来源、平台、新闻前端或 Docker/Ubuntu 验收 |
| 部署工具测试 | 17 passed | python -m unittest discover -s tools/tests -q；离线打包/配置验证，不启动 Compose |
| 交付目录扫描 | 252 candidate files，0 findings | tools/check_release_tree.py；当前工作区规则扫描，不是 Git 历史或完整漏洞审计 |

本轮未创建、启用或采集生产来源，未加入平台 adapter、依赖、迁移或 Docker 服务。九个平台依旧全部 not_integrated。完整新闻中心仍未完成，不能作为 P8 发布/Ubuntu 部署完成凭据。

### 此前基线记录

| 类别 | 本轮结果 | 边界 |
|---|---:|---|
| Parser / 来源 / 安全抓取 / 消费循环定向测试 | 60 passed, 13 skipped | 命令：pytest -p no:cacheprovider tests/test_news_feed_parser.py tests/test_news_feeds.py tests/test_news_fetch.py tests/test_news_worker.py -q；未配置 PG16_BIN 的这次运行跳过 13 个数据库用例；其独立数据库实测见下一行 |
| PostgreSQL worker / API / 去重集成及新闻单元测试 | 67 passed | 命令：pytest -p no:cacheprovider tests/test_news_worker.py tests/test_news.py -q --require-postgres；PG16_BIN 指向此前缓存的 16.16；13 个 worker 数据库用例全部实际运行；HTTP 全部 mock。此后新增的消费循环单元用例在上一行单独通过 |
| 新闻与运维最终专项回归 | 140 passed，0 skipped | tests/test_news.py、test_news_worker.py、test_news_feed_parser.py、test_news_feeds.py、test_news_fetch.py、test_api.py、test_recovery.py；使用 --require-postgres。包含更新后的来源 API 流程、长 ID 去重及新闻六表真实加密备份恢复；网络仍为 mock |
| 部署工具测试 | 17 passed | python -m unittest discover -s tools/tests -q；Windows 临时目录权限受限时先失败，使用经自动审核的执行权限重跑通过；不是 Docker 实际部署 |
| 交付目录扫描 | 246 个 candidate files，0 findings | tools/check_release_tree.py；按脚本的秘密/非源码文件规则扫描当前工作区，不是历史仓库审计或完整安全审计 |
| 全量后端初测 | 298 passed, 2 failed, 6 skipped | 两项恢复用例因旧版固定迁移 head 失败；修复后已在专项和下一行完整重跑中通过 |
| 全量后端最终重跑 | 303 passed, 6 skipped；384.78 秒；exit 0 | 命令：pytest -p no:cacheprovider -q --require-postgres，PG16_BIN 指向隔离 PostgreSQL 16.16 工具。6 项为未配置 BT_TEST_CHROME 的浏览器用例（管理员 UI 两项、创作流程四项），不是数据库测试跳过。其余原有创作、素材、平台、迁移、备份恢复和新闻测试通过；不代表真实 Provider、平台采集、Docker 或 Ubuntu 验收 |
| 真实 HTTP / RSS 来源验收 | 未执行 | 未访问公共 feed，没有来源被标为已接入 |
| AI / 正文提取 / Docker / Ubuntu | 未执行 | 后续阶段 |

## HTTP 配置与新闻页面完整回归（2026-12-07）

本轮补齐规范 HTTPS 热榜端点、持久化验证、验证日志/中断恢复、数据库总览和新闻/来源/任务管理页面。用户确认尚无可用热榜 API 或获准来源；未新增生产来源，也未标记任何平台已接入。HTTP 协议和界面范围见 HTTP_SOURCES.md、P6_PROGRESS.md。

最终完整回归：**377 passed，0 failed，0 skipped，580.27 秒，exit 0**。使用隔离 PostgreSQL 16.16 和本机 Chrome，原有六项浏览器用例与新增新闻浏览器用例均执行。前端构建通过；部署工具 17 passed；交付目录扫描 266 candidate files / 0 findings。新闻、平台和 Provider 返回均为明确标注的受控测试输入；真实本机 TCP/TLS 用例也不等于公网新闻来源或 Ubuntu/Docker 验收。

## 下一步

1. 在 Ubuntu 重跑既有隔离 PostgreSQL 测试，补充长时间调度、实际进程中断和资源占用测试。本机 mock HTTP + 真实数据库结果不能替代 Linux 实际网络/进程验收。
2. 在 Ubuntu 先重跑新增本机 socket TLS/peer/超时用例，再对完整 SafeNewsFetcher 与受控测试 RSS endpoint 补 DNS/redirect/响应限制/并发验收；直接指定 loopback target 的传输测试不能替代完整公网请求或 DNS rebinding 验收。
3. 由管理员选定明确允许使用的公开 RSS 源并审阅来源条款后，单独执行一次真实 endpoint 验证；不默认带入示例源、不自动填充新闻。
4. RSS 管理/新闻列表 UI 已加入，正文主引擎、单独授权和留存已有部分实现，见 P4_PROGRESS.md。后续补充后备引擎和真实来源验收，再推进 AI/事件/选题与原创作关联。

Ubuntu 环境重跑命令、真实网络待验项与版本/恢复边界见 UBUNTU_VALIDATION.md。
