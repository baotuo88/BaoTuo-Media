# 新闻情报中心增量实施计划

最新增量（2026-12-08）：P5/P6/P7 的主要业务代码已补入：真实 Provider 异步分析、分类/标签、事件候选/模型语义分组与人工合并拆分、样本日报、选题编辑/收藏/淘汰及幂等进入既有 Idea/Document/编辑器，详情与验证边界见 [P5_P7_PROGRESS.md](P5_P7_PROGRESS.md)。新增九表迁移为 0010_news_intelligence；upgrade 只新增结构，无生产迁移、来源 seed、生产 Compose 服务或发布。P4 公网/Linux/原生组件门槛仍未完成，后续业务代码不使 P4 自动通过。以下表格是更新前的阶段记录；以本段和最新进度文件为准。

| 阶段 | 2026-12-08 源码状态 | 仍需验收 |
|---|---|---|
| P1 | 十五张 news 表齐备；0010 新增九表与既有迁移链相连 | Ubuntu 上从 0009 升级、备份和恢复 |
| P2 / P3 | 原有真实配置/验证/采集/调度/历史功能保留 | 没有提供真实获准热榜/RSS 接口；九个平台仍未接入 |
| P4 | 私有正文多级提取代码保留 | 授权公网、Linux 资源/出口及原生组件许可证与安全 |
| P5 | 异步摘要、分类/标签、语义分组建议、事件、样本日报、智能选题已实现 | 真实收费 Provider、输出质量/成本和生产可靠性 |
| P6 | 事件、AI、日报、选题和编辑器来源面板已补入，真实数据库总览已扩展 | Ubuntu 部署浏览器验收；实际数据可用性 |
| P7 | 来源链、人工选题与 AI 建议采纳、单事务幂等 Idea/Document/首版本已实现 | 真实新闻/模型与目标部署全链验收 |
| P8 | 隔离数据库、Chrome、备份恢复和部署工具持续回归 | 实际 Ubuntu/Docker、多副本、长时运行、资源与依赖扫描；未发布 |

本次完整回归 436 passed / 0 failed / 0 skipped（738.17 秒），末轮受影响采集/AI 专项 56 passed，AI 并发/配置专项 17 passed；最终构建后的新闻浏览器与 AI 专项 18 passed；构建与部署工具 20 项通过，交付扫描 293 文件 / 0 findings。各测试重叠，最终前端/业务变更与复测顺序见 P5_P7_PROGRESS.md。

下面 2026-12-07 的计数和“P5/P7 未实现”描述属于历史基线，不代表本次最新代码状态。

最新状态（2026-12-07）：已补齐每来源 HTTPS 热榜配置、独立规范协议验证、验证任务日志/中断恢复、来源日志和任务详情、数据库总览，以及新闻/RSS/热榜历史/任务管理前端。P4 已实现逐条正文授权/留存、RSS 内嵌全文优先、独立 Trafilatura → Newspaper4k 中英文备用子进程、robots/逐跳抓取、异步任务/恢复/撤回、尝试审计和正文界面；仍待真实网页/Linux/原生组件验收，详见 P4_PROGRESS.md 与 P4_FALLBACK_PROGRESS.md。当前源码 head 仍为 0009_news_http_sources，本次正文没有结构迁移。P2/P3 仍缺实际公共来源和平台验收；P4 真实网页/Linux 资源与原生组件验收、P5/P7 和事件/AI/选题界面仍待完成；P8 Ubuntu/Docker 验收未完成。当前不满足“完整项目已完成”的门槛。配置流程见 HTTP_SOURCES.md，界面进度见 P6_PROGRESS.md。下列早期阶段记录保留为历史，不覆盖本段状态。

备用增量完整后端/迁移/恢复/Chrome 回归 423 passed，0 failed，0 skipped（642.92 秒）；72 项正文专项、前端构建、依赖哈希安装与 pip check 通过。最终部署/审查工具 20 项通过、交付树 283 文件 / 0 findings。专项与全量重叠，不累计计数；结果见 P4_FALLBACK_PROGRESS.md。以下为此前正文基线，有重叠，不累计计数。正文增量完整回归：403 passed，0 failed，0 skipped（608.32 秒），隔离 PostgreSQL 16.16 + 本机 Chrome，包含七项浏览器测试；末轮分批清理改动及新增边界用例另由 53 项正文/权限/SSRF 专项复测通过（43.24 秒），两次有重叠，不相加计数。前端构建通过，部署工具 17 passed，交付目录扫描 275 文件 / 0 findings。完整范围、最后修改与验证顺序见 P4_PROGRESS.md。此前 377/329 是历史基线；公共来源、平台、真实 AI 与 Ubuntu/Docker 验收没有因此通过。

| 阶段 | 当前可核实状态 | 尚缺门槛 |
|---|---|---|
| P0 / P1 | 已审查；六张基础新闻表、连续迁移、来源/新闻/任务 API 与隔离数据库测试 | 后续表结构按阶段增量补入，不代表十四张目标表均已存在 |
| P2 | 注册/规范 HTTP 契约、状态目录、队列/重试、历史快照与变化已实现 | 九个平台均无实际接入；真实授权接口逐平台验收 |
| P3 | RSS/Atom 解析、订阅管理、验证、调度、过滤与幂等入库已实现 | 没有公共 RSS 源完成验收；标准库 parser 不是完整 feedparser 替代兼容证明 |
| P4 | 授权/留存、RSS 内嵌全文、离线 Trafilatura → Newspaper4k 中英文备用、尝试审计、队列/恢复及界面已实现 | 获准真实页面、原生库安全/分发、Linux 资源和出口验证；动态引擎按需另审 |
| P5 | 未实现 | 复用现有 Provider 的异步摘要/分类/标签、事件聚类、日报、选题 |
| P6 | 总览/新闻/热榜/来源/采集任务与正文页面已实现 | 事件/AI/日报/选题对应页面 |
| P7 | 未实现 | 新闻选题与既有 Idea/Document/编辑器的幂等关联和原始来源链 |
| P8 | Windows 隔离数据库、Chrome、构建和部署工具有实测 | Ubuntu/Docker、迁移升级/恢复、长时调度、真实来源/AI与资源验收；不具备完整发布条件 |

制定日期：2026-12-06。状态：P0/P1 已完成；P1 数据库与 API 已通过本机隔离 PostgreSQL 16.16 验收。P2 框架已实现注册契约、来源证据绑定、基于既有 `background_jobs` 的热榜任务执行/手动重试、快照事务和状态目录；P2 阶段尚未完成：九个平台仍全部未接入，生产没有热榜采集请求或快照，Ubuntu lease/多副本验证和第一个有授权依据的真实平台 adapter 也尚未完成。P3–P8 尚未完成。进度见 docs/news-intelligence/P1_PROGRESS.md 与 P2_PROGRESS.md。每一项“已验证”必须明确测试类别与证据，mock、外部 HTTP、具体平台、真实 Provider、Compose 不能互相替代。

最近进度更新（2026-12-07）：P3 进行中；RSS/Atom 安全解析、管理员主动来源验证、关键词过滤和复用既有队列的 RSS 抓取/幂等入库已实现。本机隔离 PostgreSQL 16.16 的 RSS/共用 worker 集成已运行，覆盖配置变更、租约恢复及重复任务；网络部分使用 mock HTTP。修复备份预期迁移 head 固定值导致的兼容问题，并验证新闻六表备份恢复；全量后端重跑 303 passed, 6 skipped（浏览器未启用）。真实 HTTP、Ubuntu 与新闻前端仍待验收，九个平台仍全部未接入。详情见 P3_PROGRESS.md 和 UBUNTU_VALIDATION.md。

本轮补齐（2026-12-07）：热榜条目现关联统一 news_items 并保留多批次/多榜单快照，增加前期排名/热度变化、平台与新闻分类/时间历史筛选；RSS 增加最终响应 URL 和 xml:base 的相对链接解析。新增带登录的真实 PostgreSQL 历史 API 测试，以及 6 项本机 TCP/TLS 传输测试（全部通过）。本机 socket fixture 直接指定底层 loopback target，不是公网 RSS、九个平台或 Ubuntu 网络验收；生产没有新增适配器、来源或新闻。当前全量回归结果记录在 P3_PROGRESS.md，以上 303/6 是此前基线。

本轮最终回归：329 passed，0 failed，0 skipped（538.30 秒），已配置本机 Chrome，原有六项浏览器用例全部执行；前端构建通过，部署工具 17 passed，交付扫描 252 文件/0 findings。修正图片恢复测试的旧消费者竞态，未改动图片生产代码。上述结果包含真实隔离数据库、本机传输和受控供应商/新闻测试输入；P2/P3 的真实公共来源、平台、Ubuntu 网络与后续 P4–P8 仍待完成。

## 约束与当前架构基线

维持现有 Python 3.12/FastAPI、React/TypeScript/Vite、PostgreSQL 16/SQLAlchemy/Alembic、管理员 session/CSRF、AI Provider、Postgres 后台任务及现有 Compose。当前部署无 Redis，计划复用 background_jobs，不能引入另一套基础设施来补项目描述中的架构出入。项目路由、组件、认证和数据基线见 P0_AUDIT_REPORT.md。详细表和 API 候选见 ARCHITECTURE.md。

上线显示源状态只能是“未验证 / 已验证且可用 / 已停用”并保留验证时间、验证类型和最近成功时间；新建默认停用，不预填成功记录。不用猜测/伪造的内容填生产概览。未经每个平台/来源实际验证不标为已接入。对站点条款、授权、访问频率、robots/拒绝信号、保留期限有疑虑时暂停该源；不自动绕过登录、验证码、付费墙、封锁或权限限制。

## P0：架构/许可审查 — 已完成

产物：P0_AUDIT_REPORT.md、ARCHITECTURE.md、LICENSE_AUDIT.md、本文件。仅静态审查和上游资料核对；未执行数据库、更改业务代码、真实采集、Provider 调用或容器构建。所有提案在 P1 前由用户审阅；本计划不会自行向下一阶段延伸。

## P1：安全基础、来源和持久化

**状态：已完成基础实现与数据库验收（2026-12-06）。** 已新增六张基础表、0008 增量迁移、管理员新闻/任务 API 与新闻来源管理 API；没有启用网络请求、调度器、示例数据或平台适配器。来源创建默认 unverified + disabled；只有来源经过核验及条款审核后才能通过 API 启用。新闻相关三个测试文件在 PostgreSQL 16.16 临时实例合计 56 passed。静态 URL 格式检查不是 SSRF 防护；在可证明的安全 fetcher 和出口隔离完成前禁止任何采集请求。

新增 ORM、schemas、news API/service、Alembic 0008 增量 migration、数据/API 测试。新闻只限当前管理员使用，复用通用 auth/CSRF。复用 Idea/Document 工作流但独立存新闻对象和来源链。

**先实现 URL 安全，再允许任何网络采集。** 集中 safe fetcher 校验 HTTP/HTTPS、禁止 URL userinfo/非标准端口、限制请求/重定向次数/响应 bytes/压缩解码后 bytes/连接与读取时限、重复 DNS 解析并把验证 IP 与连接目标绑定，按 IPv4/IPv6 拒绝环回/私网/链路本地/多播/保留地址及所有云 metadata/集群地址；逐次重定向重新校验 DNS/IP/hostname/端口；默认不转发 cookie/auth、系统代理、环境 proxy 或用户 header。用网关/容器/宿主出站网络规则作为第二层保护。测试恶意 CNAME、DNS 变更/重绑定、数字/IP 混写 IPv4、IPv6/v4-mapped、内网解析、metadata、跨协议重定向、压缩炸弹、巨大 header/body 与取消任务；目标是每个响应最终 peer 也只能落在经验证的公网目标。外网 HTTP 和 fetch error 信息需限制日志字段。

**证据类别：** 单元/Mock SSRF URL 表和 stub DNS/transport；不接公网的 integration test PostgreSQL；真实 HTTP 仅向明确授权/公开测试 feed 测速与响应验证。只有通过前两层，并实际验证安全目标后，才在下一步开生产 source refresh。若安全套接字层在既有 Python async/httpx 约束下无法证明连接 IP 固定，先加网络出站封禁，不开放抓取；不以“仅 DNS 检查已足够”通过验收。

验收：新迁移在全新隔离 PG16 与空白数据库上正向升级、从 0007 有既有数据的数据库升级、ORM 与迁移 catalog 对照、Alembic 重复升级/降级、来源状态、新增/更新/停用、管理员权限、错误边界均有测试；无 DROP/TRUNCATE 或旧表数据变更。初始新闻表无 seed/demo rows。Ubuntu CI 还需在原生 Linux 环境复验进程启停。

## P2：热榜框架与逐平台真实适配

**进度（2026-12-06）：已实现 adapter registry/输出验证契约、`GET /api/v1/news/hotlists/platforms` 状态目录、DNS/IP pinning 安全抓取器、基于既有队列的热榜 worker、基于 `next_crawl_at` 的周期任务发现、人工触发/重试端点、有限重试/租约恢复和快照事务。阶段仍未完成：抓取器目前仅通过本地 scripted transport 测试，尚未完成 Ubuntu 真实 HTTP/peer/SSRF 与 PostgreSQL worker/多副本集成验收；运行目录为空时所有候选平台明确返回 `not_integrated`，没有生产 adapter、真实热榜采集请求或快照。详见 P2_PROGRESS.md。**

建立 Adapter 契约：明确支持的实时请求、排序语义、原始可见链接、平台实际字段映射/采集时间、稳定错误类型和许可信息。每一 Adapter 独立 source config、enable、manual refresh、timeout、backoff、per-host concurrency/rate limit、部分结果规则与 last_verified_at。九个平台先显示“未验证”，不预置启用、排名、热度或原文链接。仅在逐个平台真实授权可访问请求得到合法返回和用户可点开的原文链接，且适用条款通过审查后，保存验收凭据并设 verified。

快照追加，不更新覆盖历史。每次采集用 source + task/run 记录，rank/标题/热度/单位/原文 URL/hash/observed_at 存该次快照；无比较意义的平台热度不作跨平台总分。排名变化只能和同 source 且同榜单 key、时间定义兼容的前一有效快照相比。不把 null/missing heat 填 0。API 可筛平台、上海展示日期、keyword，数据库 UTC timestamptz。限量、偏移分页、索引历史趋势查询。

失败重试使用按错误分类的指数回退/jitter、每日请求预算和停用时取消未来 schedule；manual refresh/retry 是管理员显式操作。来源关闭与正在竞争的 worker 在 claim/commit 两端校验，避免 re-enable 竞态或关闭后入队。必须按 source 验证重复 run idempotency，并让同新闻进入多次 snapshot 而不丢排名历史。

测试分开记：严格 adapter fixture/Mock；站点合法真实 HTTP；9 个具体平台逐一 real-platform evidence（逐项报告，不共享通过结论）；并测停用、超时、history、快照变化和历史查询。不得因 GitHub 支持列表而授予“平台接入”标签。

## P3：RSS/Atom 订阅与新闻去重 — 进行中

最初计划使用 feedparser；2026-12-07 复核发现上游对 6.0.14 及更早版本报告了 HTML sanitizer 安全问题，issue 标注 CVE assignment 尚待处理，修复 PR 当时仍未合并。本阶段暂不安装它，以 Python 标准库实现受限 RSS 2.0/RDF/Atom bytes parser；不声称完整兼容 feedparser。parser 仅接受经 SafeNewsFetcher 获取且受大小限制的 bytes，拒绝 DTD/entity，限制 XML 深度、节点和条目数；只保存标题、有限纯文本摘要、作者、时间与安全 scheme 原文链接，不保存 RSS/Atom full-content，避免未经确认的全文留存。若上游安全修复发布后仍需 feedparser，再重新审核依赖 lock 和兼容性。

来源创建仍默认停用/unverified；管理员确认条款后显式调用来源验证 API，验证真实 HTTP 成功响应可解析为 RSS/Atom，并以 URL/条款快照绑定 verification evidence；验证不会自动启用。启用来源可通过现有 background_jobs worker 调度，也可手动 refresh/retry；RSS 与热榜共用既有任务、并发和租约边界而使用不同 job_type。采集内容只从内存 feed bytes 解析，不把 URL 交给 parser。单源错误不影响其他 source，原新闻源 URL 不写入日志。去重先用 source-scoped native ID，再用 source-scoped canonical URL hash，均不存在时使用稳定 title+published-time fallback ID；不跨来源合并或删除。此阶段不获取新闻原文网页正文。

新库从空数据启用。真实 HTTP 用受控 RSS 测试端点/明确允许的源测，不拿 parser Mock 当外网验收。验收独立多源失败隔离、压缩大小、RSS/Atom variants、重复拉取、停用不 schedule、RSS 自带全文许可/留存策略、历史检索。新增源须人工确认其来源和内容处理权限。本机已找到之前缓存的 PostgreSQL 16.16 并运行隔离 worker/API 集成；受限运行器创建临时目录会报权限错误，使用自动审核通过的本机测试执行权限运行，没有访问生产数据库。真实 HTTP 与 Ubuntu 验收未执行。

## P4：正文提取与安全处理

2026-12-07 实际增量：已经加入经 PyPI/wheel/OSV 审查的 Trafilatura 2.4.0 与最小哈希锁，复用既有 news_contents/background_jobs，无新迁移或生产服务。RSS 全文仅在单独授权任务中按需读取；主引擎真实离线测试通过。后备引擎、公网授权网页、Ubuntu/镜像原生库与资源控制仍待验。以下为完整目标设计，不代表均已实现；具体当前范围与证据见 P4_PROGRESS.md。

同一安全 fetcher 对原文 HTML 请求。分级顺序：有权限的 RSS 内容 → Trafilatura 解析已获准的 HTML bytes → newspaper4k 仅作为补充且完全禁用自行 download/network → 动态页面有业务必要并在额外确认后才启用 Crawl4AI。保存原始新闻标题/摘要/原文 URL 不受 extractor 失败影响；按 engine、version、status、attempted_at、safe failure code、body hash/size 记录抽取。HTML parser 剥弃 script/style/resource；绝不获取/解析网页图片 URL、用户认证 Cookie 或页面里的第二跳资源。拒绝登录墙、付费墙、验证码、403 禁止和需要绕过访问控制的源。

Extractor 是 CPU/内存不可信输入边界：限响应、单任务 timeout、文本最大字符/字节、处理并发、每主机并发、压缩大小、重试次数和租约。Crawl4AI 对 Chromium 的子请求应出站隔离并关闭 localhost/internal/metadata 访问、禁止容器隐含权限、分层并发及资源上限，镜像依赖、SBOM、浏览器版本与许可记录；若没有隔离证据，P4 只上线非浏览器抽取，Crawl4AI 保持未启用。失败可对相同源/同一 item hash 幂等重试，不重新抓热榜/重新创建新闻。

Mock parser tests 和 SSRF 阻断；真实 HTTP test 针对明确允许的正常文章页和测试故障场景。报告真实取得源、extractor/version、是否收到正文并只保留必要证据；不在文档保存受版权保护的新闻全文样本。增加授权公网来源的最小请求实测，不假冒覆盖全网站点。

## P5：异步 AI、事件/日报/选题

分析与 ingest 分 job。复用 AIService 和用户既有 model/provider selection；显式模型、provider、提示词版本、结构 schema hash、源项 hash、run timestamp、可用 usage。结构输出有限长、Pydantic 校验、异常分析不得影响 newsroom source record。耗费量未知不能用 0 冒充。对于可能费用的主动分析要显式确认/每次 operation idempotency 与 unknown status。

第一期事件聚类优先标题 normalization、来源内时间窗候选、摘要可解释相似比对；允许“建议关联”、事件由管理员确认，不能纯凭模型覆盖事件映射。每条来源独立记录，事件 assign/detach/merge/split 追加审计。评分/报告为模型建议且显示供应商/模型/时间，不声称客观热度：各平台原生热度不直接比较。日报按 Asia/Shanghai date/key 和今日有效存档汇总，缺数据标缺失。

选题保存选中新闻/事件引用、选题理由、时效/关注度/内容价值/创作难度各有定义和未知值、人工 edit state/favorite/archive。显式确认后创建/关联现有 Idea；现有文章编辑/平台导出继续工作。加结构被截断/提示注入/错误 schema/Provider 故障/超时、重复及 source deletion 测试。区分隔离 provider contract tests 与用户许可且真实可能计费的 AI Provider acceptance。

## P6：新闻中心 UI

基于现有 Shell 和 CSS 加 /admin/news/path allowlist。Dashboard 首先明确空状态/时间过滤，以数据库统计真实快照和采集状态；Hot、资讯搜索/收藏/分类、来源/RSS、事件、AI 分析/报告、Topics、任务状态等按后端真实就绪能力开放。无数据图表不预置图形。分页、空、error/retry、stale/source-last-updated/zone label、disabled source、不可靠采集时间明确显示；外链标出原站并新窗安全 rel。所有写接口 CSRF，真实收藏/停用 state 一律以 server return 更新。键盘/窄屏可用。

UI Mock 只允许 isolated browser fixture，生产不提供 demo flag。另做运行本地 app 的浏览器 smoke（无虚构 upstream records）和后端整链真实记录验证；每个结论标类别。检查新增路由白名单以及既有各主导航工作流程。

## P7：智能选题到创作集成

测试 news_topic → 审核/编辑 → Idea 原子链接 → /api/v1/writing/documents 新草稿 → 现有 version protected editor → 平台稿仍使用原有手动审核/导出。News references 保留至源项/事件/URL 及选题生成版本。重复点击用请求幂等保证不产生多篇 idea/draft。编辑器拒绝错误 proposal status、已删除 source policy 和过期版本。新闻模块不发布、不授权登录平台、不新造文章表编辑 UX。

## P8：回归、DB/Docker/运维验收

在隔离 PostgreSQL 16/明确编排项目做正向 migration、API、并发采集、多源隔离、中断重启、容量/索引查询、失败重试和 SSRF 测试；构建 frontend、app、web、maintenance 镜像；Compose fresh install、仅备份恢复链路与数据计数对照、不生产重启。明确小实例内存预算，禁止让正文抓取挤占现有写作 worker/PG pool。核对原用户写作、图片、编辑、审核、平台导出、设置、认证与持久化回归。运行商取得各数据源许可/请求配额；部署网络只给 news fetcher 必需出站域策略；监控 jobs、错误频次、source freshness、DB/table/index 增长、全文保留和备份恢复时间。

先验证 backup/restore drill，源正文备份策略/保留和恢复结果经管理员 review；不修改生产数据库不执行破坏性 DDL。真实平台、真实 AI 和 Docker 证据各自分栏。发布仍是现有工作流的正式 review/build/publish，不跳过自动镜像验收。

## 逐阶段计划文件范围

| 次序 | 预期新增/修改（以后变更前再核仓库） | 质量门槛 |
|---|---|---|
| P1 | 新增 models/news.py、api/news.py、schemas/news.py、services/news_sources.py/news_fetch.py、0008 migration 和对应测试；有限修改 models/__init__.py、main.py（router/worker lifespan）、requirements.in+hash lock | 原有数据不变；迁移与 fetcher 安全测试通过；无生产 sources |
| P2/P3 | 新增 news/adapters/、RSS/parser adapter、task services/与测试；有限修改 main.py/worker startup、依赖锁 | adapter 逐一真实验证；snapshot/history/disabled source/partial failure 通过 |
| P4/P5 | 新增 services/news_content.py、news_analysis.py、events.py、schemas/tests | extractor version/SSRF/版权；AI 单独排队、失败不损源新闻；真实运行证据分别记录 |
| P6/P7 | 新增 frontend/src/news/**；有限修改 main.tsx、Shell.tsx、style.css、writing API bridge、openapi contract | 无业务 mock；source status truthful；复用既有 Editor |
| P8 | 修改现有部署构建输入和用户文档、验证报告与依赖 notice/SBOM | 双迁移/Compose 升级/恢复/回归证据、正式审核后再发布 |

增量每个阶段均需用户审阅可审查的代码和测试结果。含外部密钥/费用的真实 AI、公开抓取策略或生产部署，先提交确定方案和预估，再请求专门授权；本计划本身不授权这些外部操作。
