# BaoTuo Media 新闻情报中心 · P0 审查报告

**审查日期：** 2026-12-06（Asia/Shanghai）
**范围：** 本轮仅审查现有源码与依赖/上游公开资料，撰写 P0 交付文档；不表示 P1 已开始。

## 结论

现有项目可以承载新闻情报功能，适宜沿用 Python/FastAPI、SQLAlchemy/Alembic、PostgreSQL、现有管理员会话、后台任务、Provider 和内容编辑流程，作为一组隔离的增量 API/页面加入。无需重构、更换技术栈或另建 PostgreSQL、Redis。

有两个必须写清的现状：仓库和全部生产 Compose **没有 Redis**；后台任务存于 PostgreSQL 的 background_jobs，由 app 里的异步 worker 执行。九个拟接入的热榜平台，仓库内都没有真实采集器或验收记录。它们均应从“未验证”开始；未经特定平台的实时访问、稳定性、服务条款/许可审查与样例原文链接验证，不显示为已接入，也不生成演示榜单或统计。建议先做通用安全来源、RSS、真实内容留存，再逐个有证据地开放榜单适配器。

此处的 RSS 解析或 Mock 单元测试不能代替真实 HTTP/平台采集验收。P0 没有连业务数据库、跑 migration、安装候选依赖、调用平台或付费 AI Provider、添加 Docker 服务、发布镜像或部署。**本轮没有创建新闻业务功能或其生产数据。**

## 1. 项目结构与架构

仓库已有单体后端、单页管理工作站、PostgreSQL 和容器化部署，并非空项目。主要路径及用法：

| 路径 | 当前内容 | 新闻模块接入点 |
|---|---|---|
| backend/app/api、schemas、services、models | FastAPI routers、DTO、业务服务与 SQLAlchemy ORM | 同样分层新增新闻功能 |
| backend/alembic/versions | 0001–0007 的连续 Alembic 迁移 | 新增 migration，不修改既有历史版本 |
| backend/tests | PostgreSQL API/服务与浏览器测试 | 加采集器、SSRF、历史/幂等与业务链路验收 |
| frontend/src | React、TypeScript、Vite、现有自有 CSS/布局 | 加 /admin/news 路由、导航和页面 |
| api/openapi.yaml | 已跟踪的运行时 API 文档 | API 实现后同步；planned 文件不代表运行中能力 |
| deploy、docker-compose.yml | 现有源码/镜像 Compose、容器构建及 Nginx | 复用现有服务，按交付流程重新构建既有 app/web 镜像 |
| backend/app/maintenance、docs/DEPLOYMENT.md | PostgreSQL 和素材加密配对备份、恢复演练、保留 | 将新闻正文保留和备份体积一并纳入策略 |

当前运行栈：Python 3.12、FastAPI、Pydantic 2、SQLAlchemy 2 async、asyncpg、PostgreSQL 16；Alembic 是 schema 演进方式。管理端 React 19/TypeScript/Vite 7，路由由 pathname 分发，非新的 SPA router 体系。Compose 里只有现有 PostgreSQL 16；没有 Redis、Celery、RQ 或独立 scheduler。项目介绍与运行仓库不一致之处，以这里核对过的仓库事实为准。

## 2. 数据库、任务、API 和权限

按 Python Base.metadata 导入统计 **24 张模型表**，迁移 head 为 0007_operations，迁移序列为 0001 到 0007。完整 ORM 表清单为 admin_login_window、admin_sessions、ai_models、ai_providers、ai_runs、app_settings、app_users、background_jobs、document_versions、documents、ideas、manual_metrics、media_assets、personas、platform_definitions、platform_derivatives、platform_drafts、platform_images、platform_revisions、publishing_records、prompt_templates、review_events、social_accounts、version_images。数字与清单来自本轮实际导入 metadata，不取自旧版文档。

现有实体分区：app_users/admin_sessions/login_window 管理一个管理员和登录防护；ai_providers/ai_models/ai_runs 管模型、加密凭据与调用审计；app_settings 存非秘密的共享设定；ideas/document/document_versions/prompt_templates 是内容创作和不可覆盖历史版本；media_assets/version_images 管素材和版本引用；platform_definitions/social_accounts/platform_drafts/platform_revisions/platform_images/platform_derivatives/publishing_records 管平台配置、独立稿件、修订、图片和手工发布记录；review_events/manual_metrics 管审核历史和人工指标。模型包括管理员单用户唯一约束、模型类型默认模型唯一索引、Idea/Document/Media 外键、稿件修订复合键、审核到原稿版本的受限 FK 与来源引用保护。详细的 FK/on delete 与索引应在编写 migration 前针对全部实际映射和备份/保留要求再次审查。

background_jobs 含 job_type、JSONB payload、status、attempts/max_attempts、run_after、locked_at、error_message、可空唯一 idempotency_key、创建/更新时间。WritingWorker 通过 job_type 分离任务，使用 PostgreSQL advisory transaction lock 防止同类型重复 claim，以 locked_at lease 找出失效 worker；FastAPI lifespan 分别建立、关闭写作、平台、AI suggestion、图片等 worker。可借用该架构，但应新增新闻类型专用 worker，并明确采集尝试、回退步骤和网络请求状态。不能把现有写作 job 的全部状态处理套到有潜在费用或不确定外部执行结果的新闻 AI 任务上。预计在现有 PG job 队列增加 news.* 任务类型，不是建立第二个 queue service。

ORM/API 已采用增量 migration、SQLAlchemy async session、Pydantic schema、统一 Result/Error 响应和 UUID。现有 auth router 用管理员认证依赖；session 是 HttpOnly、SameSite=Strict cookie，所有写操作校验同源和 CSRF token。前端写请求从 /api/v1/auth/csrf 获取 token。News API 需要同样的 require_admin 保护，不能因只给管理员显示而漏保护后端。

HTTP middleware 不记录请求 URL/query、body、凭据；只记 route template、状态、耗时与 request ID。新闻任务日志应该同样排除含 userinfo 的 feed URL、signed query、Cookie、正文、原始模型 prompt 和完整上游异常，存有限的错误码、脱敏主机和重试时间。

没有运行 DB 连接或 migration。既有迁移的 downgrade 中有回删创建表的代码属于迁移逆向实现；新增迁移仍需遵循该仓库习惯，但绝不能对现有业务表作破坏性操作或在生产试跑。

## 3. AI Provider 与选题流程

Provider 管理现含加密凭据、模型清单/能力、协议 adapter、运行时出站 Base URL allowlist、AI 调用审计。AIService 自持 session，不让 DB transaction 横跨网络请求。平台建议 worker 已展示可复用的模式：显式费用确认、固定模型/provider/source snapshot、idempotency key、异步任务、结构化校验、人工采纳、调用用量留存。这是集成方式；针对新闻来源任意 URL 的出站安全并未因此解决。

新闻采集和 AI 分析必须是独立工作：保存并提交原始 RSS/榜单之后另建分析任务。分析失败留下可重试分析状态，不回滚新闻。保留 provider/model 标识和**名称快照**、模板 key/version/hash、新闻输入哈希、生成时间和可用 token 数（未知是 NULL）。对付费模型设用户明确确认、固定输入/模型与一次提交；超时且上游是否已执行不明时标为 unknown，供管理员核对，不能按 RSS 网络错误盲重试。文章/XML/页面文字均为不可信数据，放在显式 data 区隔 prompt、禁止跟从文章内指令，验证 JSON schema/尺寸，将 AI 输出标为建议并要求人工采纳。

现有 Idea 已有标题、摘要、来源链接与 notes、收藏、优先级、状态和 kind；Document.idea_id 指向 Idea，已有版本保护文章编辑器。建议 news_topics 与现有 Idea 建一对一链接，人工通过后创建/更新既有 Idea，用户再经现有 documents/Editor 流程创作；不做第二篇文章编辑器、发布器或内容库。新闻选题 references 保留源新闻/热榜关系和生成理由。

## 4. 前端导航、页面与交互

frontend/src/main.tsx 做管理员 pathname 白名单以及内容选择；Shell.tsx 提供侧栏、面包屑和小屏响应式导航；writing/Workspace.tsx 展示模块内子导航；writing/shared.tsx 提供 CSRF API 调用、通用错误、分页、空/加载状态。增量方式为新增 frontend/src/news/ 页面模块，加入管理员 path 识别和 view mapping、Shell 导航项；沿用 CSS、lucide 图标、模块化子页与空状态。

现在 writing/shared 的 API 默认前缀是 /api/v1/writing；直接复制调用会错误生成 /api/v1/writing/news。新闻请求要明确使用 general API 的 existing helper 机制或独立薄客户端，仍沿用凭证、no-store、CSRF 与错误格式。无真实采集时页面展示空状态；不要画样例热度趋势、硬编码今日数量或可点击的假平台入口。总览趋势只有足够且已存档的真实快照后才绘图，并说明统计区间及来源覆盖。

## 5. Docker、部署、数据持久化

根 docker-compose.yml 为已发布 GHCR 镜像 quickstart（secrets init、postgres、app、web、可选 maintenance/drill）；deploy/docker-compose.yml 为源码版；deploy/docker-compose.images.yml 为已发布版本版；deploy/Dockerfile 构建前端、网关、PG 工具及 Python runtime/maintenance。现有 app 的网络规则不能自动作为安全任意 URL 抓取器的防护；AI Provider allowlist 也不能套作新闻 feed allowlist。

新的 Python 依赖必须出现在 backend/requirements.in 与 requirements.txt 的精确 hash-lock；生产镜像从此 lock 安装。发布仍更新既有 app/web 镜像并走既有 Compose，不因新闻功能私自加 Redis、RSSHub 或浏览器服务。大正文应受条款/留存约束，优先留 PostgreSQL，明确正文大小、来源删除、用户清理、过期和备份保留。任何媒体附加存储也须进入配对备份/恢复清单，不得绕开数据卷保护。

## 6. 与目标能力的差距

| 能力 | 当前状态 | 差距/建议 |
|---|---|---|
| 今日总览、趋势、重点事件、简报、任务 | 不存在新闻模型、页面或 API | 新增 query/service/report；空历史时如实显示空状态 |
| 微博/抖音/知乎/百度/B 站/头条/小红书/快手/贴吧热榜 | 9 个平台都未在本项目真实验证 | 每个平台独立 Adapter/审核/开关/最近验收状态；先不启用 |
| RSS/Atom、来源管理、去重、历史查询 | 当前无 RSS parser 或新闻源 | 安全 HTTP 获取原始 feed bytes，然后 feedparser parse(bytes)；唯一键和源内 dedupe |
| 正文提取、历史状态与版权 | 未配置 extractor；无全文版权状态 | 多级抽取统一受安全 fetch 限制，失败保存摘要/原因；正文私用、限留存、链接回源 |
| 事件聚类/手动维护 | 无事件数据 | 保留独立原项和可审计 attach/detach/merge/split；第一期可解释候选匹配，不部署向量服务 |
| 异步 AI 与热点选题 | 有 Provider、Idea、Document 工作流，但无新闻业务链 | 另排分析任务，结构化存模型/模板版本；新提案人工采纳，复用 Idea/Editor |
| Redis 与队列 | Redis 无；PG 后台 job 已有 | 复用 PG。没有容量证据不要添加 Redis |

表设计、HTTP API、数据关联及安全边界见 [ARCHITECTURE.md](ARCHITECTURE.md)；逐阶段验收与预估文件见 [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md)；候选项目证据/许可见 [LICENSE_AUDIT.md](LICENSE_AUDIT.md)。

## 7. 验收分类、风险与后续修改范围

验收记录必须分开标为：隔离 mock 单元/集成测试；真实 HTTP 来源测试；具体平台真实采集测试；真实 AI Provider 调用（可能计费）；隔离 Compose 集成测试。前一类绝不能冒充后一类。最低断言包括重复新闻不重入库、一个新闻可跨多条榜单快照、可查历史、已停用来源不调度、单 feed 失败不影响他源、分析失败不丢原项、worker 中断后可安全恢复、SSRF 负向测试通过、既有 BaoTuo 工作流保持通过。

**最高风险：** 来源 URL 可控 SSRF（DNS rebinding、IPv4/IPv6 私网、重定向、非标准 scheme、metadata、浏览器子请求）；恶意/超大 XML 和网页耗光 app/DB；条款或版权不许保存/展全文；平台反爬/变更导致冒报“已接入”；标题错误合并污染新闻事实；AI prompt injection/计费重试；全文导致备份与空间增长；新增依赖、许可证及 CVE。SSRF 的通用安全网络层应该先于 RSS 开放和正文抽取，而非等 P4 才加；每跳 DNS/IP 校验、限协议/端口/跳数/字节/时长、禁止内外网/metadata、DNS 与连接 IP 绑定/网络出口防火墙、响应压缩限幅、绝不带用户 cookie/credentials。Crawl4AI 的浏览器须在另外确认子请求隔离和内存预算后启用。

本轮新增文档只有本目录四项。若获准开始 P1，预计新增 backend/app/api/news.py、schemas/news.py、services/news_sources.py、services/news_fetch.py、models/news.py、相邻迁移 0008_news_intelligence.py、针对性 tests、frontend/src/news/；需有限度地修改现有 models/__init__.py、main.py（router/worker lifespan）、frontend main.tsx、Shell.tsx、CSS tokens、api/openapi.yaml、Python hash lock 和 Dockerfile。文件清单是计划，不是本轮修改。

**审查证据界限：** 阅读了主要 backend ORM/API、auth/provider/AI/queue/job 实现、全部迁移序列、routing/components、依赖声明、三份 Compose/Dockerfile、request logging、运维备份恢复及相关 roadmap/license 文档。没有读取/记录密钥。候选包尚未安装，未解析实际完整依赖树、重建 SBOM 或本地扫描。没有真实新闻平台/AI 请求、Postgres migration 测试、全量回归或 Docker build；报告中对候选项目的公开版本/修复记录见单独 license 文档，使用前需重新核实。没有运行测试，因为没有改业务代码。
