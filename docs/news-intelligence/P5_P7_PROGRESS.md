# 新闻 AI、事件、选题与创作关联增量

更新时间：2026-12-08（Asia/Shanghai）。本文件覆盖前述 P5 未实现、P6 部分缺页和 P7 未实现的源码缺口。P4 的授权公网、Linux/原生组件验收仍未关闭；本次并行补齐业务代码，不表示前一阶段已经验收完成。没有发布、推送、生产数据库迁移或新增生产服务。

## 当前实现

- 新增迁移 0010_news_intelligence，接在 0009 后；upgrade 只创建九张表及其约束/索引，不修改既有表或记录，不安装来源/新闻/模型数据。原先十四张目标表加上一张事件操作审计表，共十五张 news 表。downgrade 会删除这次新增表，只在测试临时库验证；不得对真实业务库擅自回退。
- 新增 news_tags、news_item_tags、news_events、news_event_items、news_event_changes、news_ai_analyses、news_daily_reports、news_topics、news_topic_references。
- 新闻分类和标签使用人工确认写入，支持标签精确过滤；采集仍保存独立原始来源记录，模型分析不覆盖新闻摘要。
- 新闻资讯可选择最多二十条新闻，人工建立事件或选题、加入已有事件，或提交真实 Provider 分析。生产没有 mock 入口、示例输出或无 Provider 自动生成。
- 分析复用 AIService、已启用模型、凭据解密和 AI_ALLOWED_BASE_URLS；发送标题、最多 1200 字摘要、原文链接/来源归属和最多三次原生热榜观察，不读取或发送 news_contents 的采集正文。管理员需分别确认数据发送权限与可能费用。
- 三种异步任务：analysis（摘要/分类/关键词/实体/事件/热度/价值/趋势及事件分组）、topics（最多五个选题及四项评分理由）、daily（上海日期当天最多二十条最近首次采集新闻的简报）。单次输入上限二十条、队列三十二、跨副本新闻 AI 并发一；使用现有 background_jobs，无 Redis 或新服务。
- 日报保留当日可用总数、实际样本量、所选来源和日期。它是样本简报，不声称全网覆盖；前端明确展示样本限制，空数据不会调用模型。当前日报由管理员按日期触发，没有自动收费定时任务。
- 模型结果保存供应商名称/标识、模型名、提示词版本、结构 schema hash、输入 hash、引用快照、生成时间及可用 token usage。提示词规则与结构 schema 一并组成版本记录，升级后旧排队任务在发出前拒绝执行。
- 结构输出受长度/字段/数量约束，引用必须来自实际输入。提示词将新闻作为不可信数据，要求忽略来源内指令、不得执行工具/联网、不得造事实；这不能证明消除了模型幻觉或提示注入，必须人工核查。
- 每次收费任务必须携带 request_id；相同编号参数不符返回冲突，相同参数返回原任务。只调用 provider 模式；单任务最多一次执行，超时、断线、执行进程中断返回 unknown，不自动重新收费。调用后的无效结构仍记录实际已返回 usage，未获 usage 保留 null。
- 任务恢复由常驻轻量轮询和 PostgreSQL 租约实现；旧执行结果通过 running 状态和 locked_at 双重检查拦截。开始和提交结果时检查来源归档与输入指纹，避免给变化后的新闻应用旧建议。正文授权/过期与本任务独立，因本任务不读取正文。
- 事件先提供三日窗口、最近三百条候选的标题/摘要字面比对；该结果不宣称语义聚类。真实模型可结合实体和语义提出 event_groups，仍须人工确认，采纳操作幂等并关联原分析编号。
- 事件支持新增、编辑/归档、增减来源、合并、拆分、采集观察时间线和操作审计，使用版本检查与数据库锁，保留每个来源原始新闻。单事件最多一百条来源记录。合并保留被合并事件的历史标识和去向；拆分不删除新闻。
- 已关联新闻被重复采集时，事件的最后观察时间和版本随之推进，人工事件标题/摘要保持原值。AI 输入校验按来源、新闻的固定顺序短暂取锁，与采集器保持一致；不跨网络调用持有这些锁。
- 选题可由人工建立或从模型建议显式保存，支持标题/理由编辑、收藏、入选/淘汰、模型评分和原始新闻引用。评分为编辑建议；没有依据为 null，难度越高越难创作。
- 入选并核查后的选题，在同一事务中创建既有 Idea、Document 和首个 DocumentVersion，并保存稳定关联。重复点击/响应丢失重试返回同一文章，不创建第二个编辑器或发布系统。草稿正文为空，不批量转载新闻；原文引用保存在选题、Idea.source_notes 与编辑器来源面板。
- 新增事件、AI 分析、日报、智能选题页面；新闻总览读取真实事件/日报，新闻标签与相似新闻页可核查来源。沿用登录、CSRF、Shell、基础 CSS 和现有文章编辑器。

## 接口

均位于 /api/v1/news，需要管理员登录；写操作继续使用既有 CSRF。

| 功能 | 方法及相对路径 |
|---|---|
| 分析入队/历史/详情 | POST /analyses；GET /analyses；GET /analyses/{analysis_id} |
| 采纳模型选题或事件分组 | POST /analyses/{analysis_id}/topics；POST /analyses/{analysis_id}/events |
| 日报历史 | GET /reports?report_date=YYYY-MM-DD |
| 新闻标签/相似候选 | GET/PUT /items/{item_id}/labels；GET /items/{item_id}/related；GET /items?tag=... |
| 事件创建、查询和编辑 | POST/GET /events；GET/PUT /events/{event_id} |
| 事件来源和审计 | POST /events/{event_id}/items；GET /events/{event_id}/changes |
| 合并/拆分 | POST /events/{event_id}/merge；POST /events/{event_id}/split |
| 选题建立、查询和编辑 | POST/GET /topics；GET/PUT /topics/{topic_id} |
| 进入既有创作 | POST /topics/{topic_id}/draft |
| 编辑器来源关联 | GET /documents/{document_id}/references |

最新运行时契约同步到 api/openapi.yaml。事件和选题历史接口限页，新增表外键和索引与既有 PostgreSQL 规范一致。新闻 AI 队列、事件审计和选题引用会增加数据库体积，保留策略需运维验收时评估。

## 验证证据与边界

初始数据库/业务专项：22 passed / 0 failed / 0 skipped，79.67 秒。含 Alembic 与 ORM catalog 对照、新库/已有数据升级、迁移循环、AI 结构/幂等/失败隔离、事件合并拆分、日报、选题建稿和任务中断恢复。

浏览器、API、分析与备份恢复专项：26 passed / 0 failed / 0 skipped，68.66 秒。包含真实 Chrome 上从新闻选择、事件、受控模型建议、选题编辑到既有文章编辑器及来源面板；390px 手机宽度无横向溢出。新增九表带记录进入加密备份并实际 pg_restore 校验来源/文章关联。模型响应仍为受控 HTTP，不能写成真实收费供应商验收。

末轮输入取锁顺序与重复观察更新之后，受影响的 AI、采集、历史、正文任务专项 56 passed / 0 failed / 0 skipped，147.21 秒，包含新增事件重复观察用例。另补多 worker 共享单并发、并发请求幂等和来源/模型/提示词变更前置拦截后，AI 专项 17 passed / 0 failed / 0 skipped，58.79 秒；同样属于受控 Provider 测试，不是 Ubuntu 多进程或真实收费验收。上述专项与后续全量测试有重叠，不累计计数；完整回归 436 passed / 0 failed / 0 skipped，738.17 秒（12 分 18 秒），包含八项真实 Chrome 测试。全量运行开始后又补了输入锁顺序、事件重复观察和新增用例，分别由上述 56 项采集/AI 专项及 17 项 AI 专项复测；最终前端又调整评分用语并加入人工标签表单，构建通过，最终构建后再次执行新闻浏览器与全部 AI 专项，共 18 passed / 0 failed / 0 skipped，60.36 秒，包含人工分类/标签保存、真实 Chrome 的事件→选题→原编辑器来源链以及并发/配置/恢复用例。全量与专项相互重叠，不能相加声称更多验收项。最终前端 npm run build 通过（1961 modules），部署工具 unittest 20 项通过；交付树 293 文件 / 0 findings，运行时 OpenAPI 与文件一致，git diff --check 通过。初期迁移测试发现并修正 Alembic 生成文件的 Text 引用和 PostgreSQL 布尔默认值；浏览器定位发现并修正选题状态下拉框的可访问名称，失败记录不算通过。

### 尚不能宣布完整项目验收通过

1. 未获得可用热榜 API 或已审核公共 RSS，九个平台继续显示未接入。没有以测试数据预装生产。
2. 没有真实收费 Provider 调用证据；已有适配器路径只用受控 HTTP 验证，没有调用用户密钥或扣费。
3. 本机没有 Docker 命令和可用 WSL Linux，未构建/运行实际 Ubuntu 容器、并发多实例、ARM64 或目标内存限制。部署仍须构建这份源码，现有 stable 不自动包含本次改动。
4. P4 授权公网抓取、Linux 提取内存/CPU与出口限制、原生 libxml/libxslt 等 SBOM/漏洞/分发审查仍未完成；不能以本次 AI 业务通过覆盖这些门槛。
5. Crawl4AI 没有实际动态页需求与安全隔离证据，保持未启用；没有绕过任何登录、验证码、付费墙或访问控制。
6. 长时间采集稳定性、真实平台、真正模型质量/成本、目标 Ubuntu 备份恢复和容量验收仍须独立记录。

## 本次文件范围

- 新增：models/news_intelligence.py、schemas/news_intelligence.py、services/news_editorial.py、services/news_analysis.py、api/news_intelligence.py、alembic/versions/0010_news_intelligence.py。
- 新增：frontend/src/news/Intelligence.tsx、tests/test_news_intelligence.py、tests/test_news_intelligence_browser.py、本文件。
- 有限集成：models/__init__.py、main.py、news 来源查询/API、NewsCenter/common/news.css、既有 writing/Editor.tsx、OpenAPI、数据库/API/恢复测试和项目文档。
- 无新增依赖，无新的生产 Compose 服务，没有替换既有创作、图片、发布或 Provider 功能。
