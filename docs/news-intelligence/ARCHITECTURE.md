# 新闻情报中心架构与 schema/API 草案

## 2026-12-08 新闻分析与创作关联实现补充

本节覆盖本文件旧方案中尚未实现的 AI/事件/选题部分。细节见 P5_P7_PROGRESS.md。迁移 head 变为 0010_news_intelligence，九张新增表只扩展数据结构；没有修改既有表或迁移业务数据库。

请求通过既有管理员 session/CSRF → news intelligence API → PostgreSQL background_jobs(news.ai) → 既有 AIService/provider → 严格结构与输入指纹检查 → news_ai_analyses/AIRun。采集任务不依赖模型成功。队列最多三十二、跨副本新闻 AI 并发一、租约二百三十秒、调用总截止一百九十秒、每个任务最多一次执行；结果不明进入 unknown，禁止自动收费重试。

输入仅为标题、有限摘要、来源链接和同源热榜观察；不加载 news_contents。执行前后的短数据库阶段按 source → item 的固定顺序取锁，网络调用不持有事务。提示词版本、JSON schema hash、输入 hash、供应商/模型、引用快照和时间可追溯。选题和事件建议需人工确认采纳，引用不在输入集合则拒绝。

事件三日窗口的字面候选与真实模型语义分组建议分开表达；人工增减/合并/拆分统一锁与版本保护，新增 news_event_changes 保留操作记录。重复采集推进已关联事件的最后观察时间和版本，保持人工标题与摘要。

选题核查 → 入选 → topic_to_draft 同事务复用 Idea、Document 和 DocumentVersion；NewsTopic.document_id/idea_id 为稳定唯一关联，重复点击返回原稿。NewsTopicReference 保留源新闻、标题、URL 与来源快照。既有编辑器增加只读来源面板，正文空白起稿，不自动复制新闻全文，不增加发布器。

日报采用 Asia/Shanghai 首次采集日期，最多二十条最近样本，同时保存总数/样本量；生成由人工触发且需费用和数据发送确认。前端报告显示覆盖限制。无新闻/无可用 Provider 失败，不提供示例回退。

该业务实现不替代 P4 的公网/Linux/原生组件门槛，Crawl4AI 保持未启用。没有新增依赖、Redis、数据库服务或生产 Compose 服务。

## 此前架构记录（历史）

2026-12-07 正文增量：复用 news_contents 和 background_jobs（news.extract），没有新表或迁移。每条新闻单独确认采集/私有留存权限、记录操作者/依据/期限；内嵌 RSS 全文 → robots/逐跳安全 HTML → 独立离线 Trafilatura 子进程。一个全局活动任务，解析时间/输入/输出受限，子进程不继承业务凭据。到期立即隐藏、后台清除；撤回取消在途任务，租约/配置及权限复查阻止晚到正文回写。对应 API 和正文管理界面已加入，后备引擎、真实网页/Linux/镜像验收仍待完成。详见 P4_PROGRESS.md；下文 P0/P1 设计中的后续能力不能视为实现清单。

2026-12-07 增量：0009_news_http_sources 只新增可空的 news_sources.hotlist_api_url 及来源类型 CHECK，旧数据和六表关系保留。来源配置可经安全 HTTP 获取并验证 BaoTuo 自有 baotuo.hotlist.v1 协议，验证结果按接口 URL 摘要绑定并持久化；没有默认接口，没有 daily-hot-api 原始协议适配或平台实测。新闻来源验证以独立 system 任务留痕，证据和任务终态原子提交；90 秒超时、150 秒进程中断恢复、晚到结果保护。采集变更地址后无论旧请求成功或失败都不能写入新配置。完整说明见 HTTP_SOURCES.md。

新增 GET /dashboard 使用现有 PostgreSQL timezone 数据库汇总 Asia/Shanghai 日界线、近七日采集量及来源/任务统计；不依赖 OS 的 Python tzdata，不将分页样本当总数。GET /sources 支持 platform_key；GET /sources/{id}/logs、GET /tasks/{id} 沿用管理员权限及分页边界。前端复用 Shell/React 和既有样式，入口 /admin/news，包含来源编辑/验证、新闻搜索收藏、热榜历史与任务日志；事件、AI 和选题仍未实现。界面边界见 P6_PROGRESS.md，原 P0 草案中的后续表和 API 不是已实现能力。

日期：2026-12-06。本文原为 P0 设计稿；P1 已新增六张新闻基础表和 revision 0008_news_foundation，并在临时 PostgreSQL 16.16 实例运行迁移验收，未触碰生产数据库。P0 阶段确认的基线 head 为 0007_operations。后续结构仍须使用连续的增量 Alembic migration。当前 P2 实施状态见 P2_PROGRESS.md。

## 1. 模块与数据边界

维持 FastAPI → PostgreSQL/SQLAlchemy async → 管理员 React 工作站。增加 /api/v1/news router、ORM/schemas/services、一个在 app lifespan 建立/关闭的 news.* worker。排队复用已有 PostgreSQL background_jobs，不另建 Redis、scheduler 或第二个队列。news_crawl_tasks 表记录来源级一次运行以及与既有 background_jobs 的关联，不应复制一个可运行 job queue。

数据流：经管理员确认的新闻源 → 唯一安全出站 fetch 服务 → RSS/平台 adapter → 持久化新闻项和榜单快照 → commit → 可选正文任务 → commit → 可选异步 AI 分析 → 人工接受选题 → 既有 Idea/Document/Editor/发布准备流程。已经成功保存的新闻不随正文失败或 AI 失败回滚。原始 source item/快照按采集记录保存，不做破坏性跨来源去重。

**URL 安全须在 RSS/榜单/正文任何出站请求之前就具备。** 仅支持受限 HTTP(S) 和明确公开的目标；拒绝 userinfo、非预期端口、loopback/private/link-local/multicast/reserved IPv4/IPv6 和云 metadata/集群地址。每个 DNS 结果均检查，重定向逐跳检查协议、主机、端口和 IP；把目标解析和实际 socket peer 绑定，防 DNS rebinding。设置最大重定向、连接/总时限、压缩前后数据上限、header/entry/body 字节数、每主机/全局并发与频率；不使用环境代理，禁止透传浏览器 Cookie、供应商密钥、Authorization 或用户自定义 HTTP 头。按容器/主机网络出口加第二层禁止连接内网的策略。若无法保证实际 peer 为经验证的公网地址，则暂停可配置 URL 网络功能。HTML/RSS 当作恶意输入，禁止解析资源 URL 后发二次请求。

当前代码已增加 SafeNewsFetcher，使用 httpcore 的自定义网络后端把每次连接固定到已筛选的 IP，并在 socket 建立后比对 peer；HTTPS 证书仍按原 hostname 校验。重定向不会自动跟随，而是逐跳重做 URL/DNS/peer 检查。2026-12-07 已用于管理员 RSS 来源验证和共用新闻 worker。除脚本传输测试外，新增本机真实 TCP/TLS 测试，覆盖固定 peer、证书信任、hostname/SNI、读取超时及下一请求；受控测试直接为底层传输指定 loopback target，不更改生产校验，不等同于完整 SafeNewsFetcher 公网/DNS/重定向验收。生产部署仍须补齐 Linux 真实连接与出站隔离验证。当前只接受无压缩响应，响应体最多 2 MiB。

RSS 解析先经 Expat 解码并拒绝 DTD/实体声明，同时限制节点数与嵌套层级，再将同一不可变 bytes 交给 ElementTree 提取基础字段，避免 UTF-16 绕过字节匹配。XML 嵌套主动标签与摘要 HTML 同样丢弃。关键词按 NFKC/casefold 后对标题和摘要做任一字面匹配，空过滤器接受全部；仅匹配条目入库，items_seen 保留实际观察数。重复条目保留已知作者、时间、摘要及收藏状态。

RSS/Atom 相对原文链接以最终响应 URL 为基准，依次继承 root、channel、entry、link 的 xml:base。Atom 只选择 alternate 原文链接，不把 self/edit/enclosure 当文章；RSS GUID 只有未禁用 permalink 且为绝对 HTTP(S) URL 时才回退为链接。最终仍做规范化和静态安全检查；坏 GUID、私网 base 或链接无效时保留标题/摘要，原文 URL 留空，不因此丢弃其他条目。解析器不会请求任何链接。

RSS 与热榜共用 news_items.upsert_news_item，按 source/native ID 优先、source/canonical URL hash 次之去重。同来源热榜条目按安全 canonical URL 建立稳定身份；无 URL 时使用规范标题哈希（hot:v1，标题变化可能产生新的无链接条目，不猜测平台 ID）。多个榜单、不同采集批次均追加独立快照并关联同一 news_item_id；标题/URL/排名/热度保留采集当时值。新闻摘要、作者、时间的缺失值不清空既有值，原始 canonical 链接、收藏与首次发现时间保留，last_seen/updated 不倒退。

热榜分页结果通过一次追加 SQL 查询，按同 source/list_key 的上一成功且有该榜单观察的运行计算 previous_rank、rank_change、heat_change、comparison_captured_at、is_new。比较基准不受当前分页、日期或关键词影响；不跨来源或榜单，不跳过中间一期去寻找新闻最后出现的排名。rank_change = previous_rank - rank，正数表示上升；热度必须有值且单位相同才相减。不具备身份或前一期时 is_new 为 NULL；有前一期但该新闻不在其中时为 true。当前校验拒绝空热榜，尚不表示某榜单的成功空集；需要该能力时增加显式榜单运行记录。

已实现的历史 API：GET /items 支持 category、seen_after/seen_before（first_seen_at 的闭开区间）、q/source/favorite；GET /hot-snapshots 支持 platform_key、list_key、captured_after/captured_before、q/source。时间必须有时区，开始严格早于结束；平台 key 依标识格式验证，未知但格式合法的 key 返回空历史。平台候选目录的接入状态仍独立由注册表证据决定，不能从历史筛选结果推断已接入。

每次 claim 返回 job ID、attempt、locked_at 与来源配置签名；来源签名包括 updated_at，检测 URL/条款/关键词/分类以及停用后重新启用。采集前和持久化时校验该签名与租约所有权，失败写回同样校验，旧 worker 不得覆盖恢复后新 attempt 的状态。配置变化则丢弃当前结果，稍后按新配置重新调度。同来源不同请求的重叠任务返回 source_busy；相同 request ID 返回原任务。采集器与失败记录期间数据库异常均进入消费者退避，不使周期调度永久停止。

本机隔离 PostgreSQL 16.16 已验证 RSS/共用任务的幂等、来源隔离、停用、配置变化、重试、租约恢复及多副本互斥；网络部分仍为 mock，具体结果见 P3_PROGRESS.md。未新增生产来源、依赖、迁移或容器服务。

运维兼容：备份/恢复的预期数据库版本不再固定为 0007_operations，而是从随包 Alembic 迁移读取唯一 head（当前 0009_news_http_sources）；版本比较和恢复目标隔离继续保留。完整 ORM 表计数包含新闻六表，pg_dump 保留其外键与内容；恢复专项用合成数据验证收藏、快照关联、正文失败状态、来源停用状态。历史版本备份不自动跨版本恢复。Ubuntu 待执行步骤见 UBUNTU_VALIDATION.md。

## 2. 新增表和关系草案

公共约定：UUID PK、timestamptz UTC，server-side created_at。显式列承担过滤/唯一/索引职责；JSONB 仅用在边界清晰的 adapter options、过滤器快照或模型结果。唯一、partial index、CHECK、FK ondelete 具体写 migration 前需审议。目标表包括用户提议的 14 项，并增加有审计意义的 news_event_actions。

| 表 | 草案字段/关系 | 约束/查询索引建议 |
|---|---|---|
| news_sources | source_key、name、kind、platform_key、feed_url、adapter_key、verification_status、enabled、terms_url/reviewed_at、poll_interval_seconds、timezone/category、keywords JSONB、last_attempt_at、last_success_at、next_crawl_at、safe_error_code、retention_days、timestamps | source_key unique；enabled/next_crawl_at、kind/platform_key；默认 unverified+disabled；P1 只接受匿名 RSS URL，拒绝 userinfo/疑似 credential query；凭据源需另加加密存储并始终脱敏 |
| news_crawl_tasks | source_id nullable FK、background_job_id nullable FK、trigger、kind、status、idempotency_key、attempt、started_at/finished_at/next_retry_at、items_seen/created、结果摘要 | source/time、status/time、job ID 索引；idem key unique |
| news_crawl_logs | task/source FK、level、phase、safe code/message、redacted host、http status、elapsed_ms、occurred_at、allowlisted safe metadata JSONB | task/time、source/time、error-only 索引；截断/过滤 secret、正文和 traceback |
| news_items | source_id FK、source_native_id、canonical_url/hash、title、published_at、author、summary、source_name_snapshot、language、content_hash、first_seen/last_seen、category、state、favorite、safe metadata、timestamps | source/native 部分 unique；source/url_hash 部分 unique；first_seen/published DESC、category；跨源不删原始记录 |
| news_contents | news_item_id FK unique、body_text/hash、byte/char count、extraction_status、engine/version、extracted_at、safe_error_code、rights_status、retention_expires_at | status/extracted_at、retention；每 item 仅一当前内容版本，需抽取历史时再建版本表；不存 HTML/图片资源 |
| news_hot_snapshots | source_id FK、crawl_task_id FK、news_item_id FK、list_key、rank、title/url snapshots、heat_value nullable、heat_unit nullable、captured_at UTC、rank_delta/heat_delta nullable | task/rank unique；source/list/time/rank 与 item/time 索引；每次观察追加，不覆盖旧快照；跨语义不兼容热度保持 NULL |
| news_tags | tag_key、display_name、category、created_at | tag_key/category unique |
| news_item_tags | news_item_id FK、tag_id FK、origin（human/AI/import）、confidence nullable、created_at | 两外键组合 PK；tag_id 索引 |
| news_events | title、summary、status、first_seen_at、last_seen_at、confidence nullable、created_by/analyzer、timestamps | status/last_seen DESC |
| news_event_items | id UUID PK、event_id FK、news_item_id FK、relation、confidence、attached_at、detached_at、actor、reason | event/time、item/time；对 detached_at IS NULL 设 news_item_id partial unique，以唯一当前事件归属；surrogate key 允许同一项之后重新归回该事件 |
| news_event_actions（新增） | event_id nullable、action merge/split/attach/detach/rename、actor、before/after JSONB、reason、created_at | event/time；人工纠正完整审计 |
| news_ai_analyses | optional item/event/topic FK、task/job、analysis_type/status、provider/model FK nullable SET NULL、provider/model name snapshots、prompt key/version/hash、input_hash、schema_version、result_json、safe_error、token counts nullable、generated_at | item/type/time、event/time、topic/time；Provider 删除不抹掉结果；每次再生成单独记录；日报通过自身 analysis FK 关联结果 |
| news_daily_reports | local_date、timezone、status、analysis FK、source_coverage JSONB、body_json、provider/model/template snapshots、generated_at/content_hash/revision | local date + zone + revision 唯一；数据覆盖率需反映缺失来源 |
| news_topics | title、summary、reason、4 个 nullable score（时效/关注/价值/难度）、status、favorite、idea_id nullable FK SET NULL、analysis FK、timestamps | status/time、favorite/time；nullable unique idea link；范围约束和 score 语义先定 |
| news_topic_references | id UUID PK、topic FK、item/event/snapshot nullable FKs、reference_role、title/url/hash snapshot、reason、created_at | CHECK 恰有一个 item/event/snapshot FK 非空；各 target 使用 topic/target partial unique；源删除后留最少 provenance |

source/native ID 或 source/canonical URL hash 幂等。canonicalization 需仅去掉明确无内容意义的 query/tracking fragments，禁止无审查地删除可能决定文章身份的 query。无 URL/guid 时用来源范围内 GUID，最后回退规范化标题+发布时间并记录算法版本。跨源同事件用关联/相似匹配表达，不将原始项合并删除。

News hot snapshot 不直接把 heat_value 换成其他平台的可比单位。rank_delta 只对同来源、同榜单 key、兼容时间频率且前一成功快照存在时计算。内容提取时间/引擎/version/状态可历史检索。日志只留下 safe error code、短消息和脱敏 host，不保存 feed query secrets、凭证、响应正文、整个 prompt 或原网页。

全文是否保存由具体来源的授权、条款和 retention 决定。RSS 自带全文不代表允许对外分发。新闻详情默认展示短摘要、来源署名和原站链接，不实现无许可批量全文转载/导出；source 删除保留策略需要单独决定脱敏/删除范围、任务审计/备份过期。不在第一期加入 PG vector/trigram extension、第二 DB 或外部 search stack；以限制长度/范围的 SQL 搜索开始，经 explain 实际数据量后再评估。

时刻存 UTC timestamptz；用户界面按 Asia/Shanghai 解释“今日”边界并呈现时区。每日简报 unique key 要显式 zone/date/revision，不能服务器时区偶然决定结果。

## 3. 管理员 API 草案

Base path 是 /api/v1/news。所有端点 require_admin；写操作同源/CSRF；统一 UUID、Result/Error、有限分页、no-store。绝不返回 provider/API credentials、日志中的 private URL query、raw HTML/full response 或 traceback。日期 filter 按明确的 Asia/Shanghai 日界线解析；数据库 UTC 查询使用闭开时间范围。

| 方法 + 路径 | 职责 | 安全/响应约束 |
|---|---|---|
| GET /dashboard | 日期/zone；真实新闻/热点数、来源覆盖、最新新闻/事件、任务、日报、趋势 | 空历史显示空态；真实 snapshots 才绘图，不跨单位合并热度 |
| GET /sources | 按 kind/platform/enabled/verification/page 查询来源 | 只返回 safe config 与 verify/last-success 时间 |
| POST /sources | 创建 RSS/hotlist/manual source、URL、频率、分类、关键词、terms review | 默认 disabled/unverified；验证 URL/SSRF；201 |
| GET/PUT/DELETE /sources/{id} | 查看/编辑/停用或逻辑删除来源 | 写入 CSRF；保留历史，不 cascade 删除 item |
| POST /sources/{source_id}/crawl | 显式手动触发已验证热榜来源；客户端 request UUID | 202 + task ID；未接入/未启用来源返回 409；queued 不显示成采集成功 |
| POST /tasks/{task_id}/retry | 重试 failed/partial/unknown 的热榜任务；客户端 request UUID | 202 + 新 task ID；只重用经过核验的启用来源，不覆盖历史任务 |
| GET /sources/{id}/logs | 分页脱敏任务日志 | 不返回 raw payload/正文/query/token |
| GET /items | 搜索词/source/platform/category/tag/favorite/date/page | 安全上限、first_seen DESC、时区明确 |
| GET /items/{id}、PATCH /items/{id}/favorite | 新闻详情/收藏 | 保留原始来源与原文链接；收藏 CSRF |
| POST /items/{id}/extract | 正文提取异步任务 | 检查访问权限、source 与安全 fetch，返回 202 |
| GET /hot-snapshots、GET /hotlists/platforms | 热榜历史/平台接入状态目录 | 只返回真实 snapshots；未注册且未核验的候选平台明确标为 not_integrated |
| GET /events、GET /events/{id} | 事件与新闻时间线 | 来源 item 保持独立 |
| POST /events/{id}/merge、POST /events/{id}/split | 带 item IDs/reason/version 的显式编辑 | 锁/事务/CSRF/审计，冲突返回 409 |
| POST /items/{id}/analyses、POST /events/{id}/analyses | 类型/model/request ID/费用确认 | 202；AI job 独立于 ingest；unknown 不盲重试 |
| GET /analyses/{id}、GET /reports?date=、POST /reports | 查询任务和简报/显式生成简报 | 展示 provider/model/template 与来源 coverage |
| GET /topics、GET /topics/{id}、POST /topics/generate | 查看/生成新闻选题提案 | 明确来源选取、数量、模型及费用确认 |
| PATCH /topics/{id}、POST /topics/{id}/accept | 编辑/收藏/淘汰/用户采纳 | 接受操作幂等，复用已有 Idea/Document |
| GET /tasks、GET /tasks/{id}、POST /tasks/{id}/retry | 查询与受限管理员重试 | 校验 source 开关、attempt、rights 与 unknown 状态 |

401 未登录、403 origin/CSRF、404 not found、409 幂等冲突/版本冲突、422 参数/未确认计费、429 频率/容量；其他按脱敏 safe error code 返回。页数设上限。落地后同步 api/openapi.yaml；计划契约不代表真实 API。

## 4. 调度、幂等与恢复

source.next_crawl_at 是数据库 UTC 调度起点。scheduler 只枚举 enabled + verified + due 来源，enqueue 使用 source + interval 幂等键；worker claim 和提交结果前复查 source 未停用。source 关闭必须阻止新调度，能取消的在途 GET 取消，不能取消时 commit 前复查。坏 feed 单独事务/日志，不能阻塞其他 source。RSS GET 可按错误分类、Retry-After、有界指数退避/jitter 重试；新闻 item 写入按唯一键幂等；正文 retry 锁定同一 item/content hash。手动 retry 只对 admin 开放且受频率预算限制。

news_crawl_tasks 负责来源 attempt/audit，background_jobs 负责运行队列。记录 fetch/parse/persist/extract phase、时间和 safe error code，不记正文。AI 分析独立 job；模型可能已执行/扣费而响应未知时标 unknown，核对 Provider 后才能新建人工确认的新任务，绝不沿用抓取 GET 重试策略。分析失败保留 item/task。源停用/删除后历史快照保留，source/item/content/analysis/audit 各自设置 retention，不用 cascade 意外清除。

设置 per-host 与全局并发、每日请求预算、每项重试数、最大响应和解析 bytes/CPU/time、最大队列与 DB connection pool 预算。进程重启/lease 失效后以唯一键恢复可重复写入，不重复收费。各步骤的状态是实测 task/result，不将 job accepted 表示为数据已采集。

## 5. 验收类别与可观测性

1. Mock 单元/集成：使用隔离测试 DB/parser fixture，验证 schema、幂等、失败路径；不得写生产样例。
2. 真实 HTTP：某个合法且获准的测试 RSS/文章，记录脱敏 host、时间、status；不能冒充平台支持。
3. 真实平台采集：每个平台分别记录入口、授权/条款审核、时间、真实链接和字段；不能共享验收结论。
4. 真实 AI Provider：单独批准潜在计费、检查模型/output/usage；不等于事实正确。
5. Docker 集成：隔离 project/database/network，做迁移、任务恢复和备份/恢复，不碰生产卷。

日志只含 request/task/run id、route/phase/error code/status/duration；不记 URL query、credentials、响应正文、cookie、prompt。指标包括 source freshness/last success、queue depth/wait、retry 和失败类、extractor fallback、正文与 DB 用量、AI usage（未知为 NULL）。未观测到的 trend/heat/coverage 不渲染。

最低回归：重复新闻不重复入库；同新闻在多个榜单快照保留；历史查询可复现；停用后不调度；一个 feed 失败不影响其他源；AI 失败不丢新闻；任务中断可恢复且费用请求不重放；SSRF 负测阻止私网/metadata/重定向/DNS rebinding；正文失败仍保留标题/摘要/原链接；merge/split 有审计；topic 转现有 Idea/Document/editor；BaoTuo 原登录、写作、素材、平台稿、审核、设置与运维不退化。

## 6. 仓库接入锚点

Router/lifespan：backend/app/main.py。ORM：backend/app/models/__init__.py、backend/app/db/base.py。DB：backend/app/db/session.py。迁移：backend/alembic/versions。认证：backend/app/api/auth.py。AI：backend/app/services/ai.py、provider_keys.py。任务参考：backend/app/models/entities.py、backend/app/services/writing_jobs.py、platform_ai.py。选题/编辑：backend/app/api/writing.py、backend/app/services/drafts.py。前端：frontend/src/main.tsx、Shell.tsx、writing/Workspace.tsx、writing/shared.tsx、style.css。部署和备份：现有 Compose、deploy/Dockerfile、maintenance。

所有路径只是实施锚点。实现前再次核对共享工作区与近期修改，按增量范围审查；浏览器抓取在上游 license、版本/CVE、隔离 egress、资源和镜像供应链有证据后另行评估。


## P4 备用提取实现增量

实际链为 RSS 内嵌全文 → Trafilatura 2.4.0 → Newspaper4k 0.9.6.1 fulltext；中文使用 Jieba 0.42.1，均读取同一受控 HTML，不发解析器网络请求。任务以 baotuo.extract.v2 固定两种引擎及分词版本，历史 v1 活动任务取消等待重新授权；background_jobs payload 保存有界的逐级尝试，不新增迁移。网络拒绝、超时/取消、协议或访问控制失败不启用备用。正文界面显示实际尝试。

构建工具哈希锁与运行依赖分开；Docker 依赖构建阶段用 --no-build-isolation 和独立安装前缀，runtime 不复制构建工具。Jieba 发布提交的独立 MIT 原文随镜像保留。具体依赖许可证、安全例外与测试范围见 P4_FALLBACK_PROGRESS.md、NEWSPAPER4K_DEPENDENCIES.json；Linux 实际镜像/原生安全和资源出口尚未验证。
