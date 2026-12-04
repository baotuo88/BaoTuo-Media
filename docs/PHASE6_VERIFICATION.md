# Phase 6：平台适配与独立预览

## 数据审计和迁移

基线已有 platform_definitions、platform_drafts、publishing_records、background_jobs、ai_runs；历史平台稿从 documents 级联删除，且 JSON 素材 ID 不能保护历史引用。0006_platform 增量修改，0001–0005 不变。

```text
documents → document_versions → version_images → media_assets
    │              │
    └─SET NULL─────┴─SET NULL→ platform_drafts ← platform_definitions
                               ├─ source_snapshot（不可编辑，保留原始 ID、标题、正文、SHA-256、源版本、采集时间、源图片用途/顺序/哈希）
                               ├─ platform_revisions(draft_id,number) → platform_images → RESTRICT media_assets
                               └─ publishing_records（人工登记，与导出分开）
media_assets（衍生图）→ platform_derivatives → RESTRICT media_assets（原图）
```

稿件使用现有 title/body/summary/tags/status/adaptation_version/last_exported_at；source_version_id 指向仍存在的源文版本，source_snapshot 即使源文删除也不变。platform_options 存话题、SEO、版式、Mock 标识、源摘要、适配时间与图片建议。每次改动锁定稿件、检查基准版本、追加修订；恢复也产生新修订。创建修订永久持有继承图片的素材外键，后续每一修订保存自身完整的有序引用、用途、说明和图片哈希。封面从当前修订 purpose=cover 读取，不设第二份事实来源。源文内图片位置还原自固定 Markdown 和源版本图片顺序。删除平台稿不删除素材；删除源文章不删除平台稿。人工居中裁切产生新的已采纳 JPEG 与缩略图；衍生表、素材元数据共同保留父子 ID、尺寸、裁切方法及前后哈希，不生成新 AI 图。

旧稿保留内容与发布记录；迁移建立 legacy 修订，关联能匹配的旧素材 ID，不猜测未知源版本、原始文件哈希。历史稿只查阅，不允许伪造适配来源。回退会丢失 Phase 6 专属修订、衍生血缘与快照，请先备份数据库和媒体卷；有已脱离源文的平台稿时回退拒绝执行。平台配置行不会在回退时被擅自删除，重复升级不覆盖定制配置。

## 操作与内部规则

管理首页 → 多平台内容中心。选择源文及其已保存版本和平台，生成独立稿。可按源、平台、状态及 UTC 创建日期筛选，默认按最近编辑排序。稿件页含适配参数、当前/历史任务、编辑和自动保存、素材选择/封面/说明/排序/裁切、源文对照、修订恢复、预览与规则检查、审核、导出和发布登记。变更文本自动保存到平台稿接口；浏览器会话内暂存未同步输入，版本冲突需人工核对。源文和平台稿并排对照，不会回写。图片调整须另行确认。

| 平台 | 内部编辑样式 | 建议图片比 | 优先导出 |
|---|---|---|---|
| 微信公众号 | 导读、分节深度图文、延伸阅读 | 16:9 | HTML |
| 小红书 | 编号体验笔记、收藏清单、图组 | 3:4 | TXT |
| 知乎 | 问题先行、分析、边界 | 16:9 | Markdown |
| 今日头条 | 重点前置的资讯摘要 | 16:9 | HTML |
| 抖音图文 | 第一屏、逐帧分镜、最后一屏 | 9:16 | TXT |
| 微博 | 话题开头、分条速报 | 1:1 | TXT |
| B站专栏 | 本期看点、分节拆解、讨论 | 16:9 | Markdown |
| Medium | Essay、前提与 takeaways | 16:9 | Markdown |
| X | 编号串帖、简短结语 | 16:9 | TXT |
| LinkedIn | 工作背景、Insight 列表、讨论 | 4:3 | TXT |
| Facebook | 社群开头、要点、互动 | 1:1 | TXT |
| WordPress | 博客导读、章节、延伸阅读 | 16:9 | HTML |

以上是产品建议，不是官方发布规格；标题/正文/摘要/标签/图片数量、比例、开头结尾等可在稿件的“平台规则”调整。预览不加载平台网页或远程用户图片，仅展示站内授权引用。尺寸、格式、缺图、空字段等是本地提示，不代表第三方审核。

## 执行与导出

`MockPlatformAdapter.adapt_document` 单向消费源快照、冻结的平台规则和任务参数。返回结构化可编辑文本；不读取供应商 Key、无网络回退、不伪造 Token。background_jobs 队列上限 32，全站同时执行 1 个平台任务，超时 30 秒；任务请求 UUID 幂等，重复 ID 与不同输入冲突。队列在提交及查询时唤醒，沿用前期的失联租约检查。失败、超时、取消在作业和 ai_runs 留痕。平台稿进入 adapting，成功为 adapted，失败为 failed；编辑/恢复回到 draft，提交后 reviewing，人工批准后 approved。导出仅进入 exported；published 仅由已审核版本、有效 HTTP(S) URL、带时区的时间和明确确认产生。

单稿 Markdown/HTML/TXT 引用本站鉴权图片，离线携带素材请用 ZIP。包内含三种文本、相对路径图片和 manifest；HTML 转义正文及说明并使用 CSP。批量最多本页 20 稿，仅允许已审核稿；一个批次返回一个 ZIP，全部成功才更新状态，单包及批量总包上限 32 MiB。文件名来自服务端 UUID；图片下载先检查当前修订关系再校验文件哈希。打开平台入口是普通外链；不发送稿件、不登录、不记录发布成功。

## 实现接口

统一前缀 `/api/v1/platform`，全部要求管理员会话，写操作要求 CSRF；列表按页返回，运行契约见 `api/openapi.yaml`。规划文件不是兼容别名。

| 相对路径 | 方法/用途 |
|---|---|
| `/profiles`、`/profiles/{key}`、`/profiles/{key}/rules` | GET 列表/详情，PUT 内部规则 |
| `/drafts`、`/drafts/{id}` | GET 筛选列表/详情，POST 固定版本创建，PUT 编辑，DELETE 删除 |
| `/drafts/{id}/copy`、`/drafts/{id}/adapt` | POST 独立复制/Mock 入队 |
| `/jobs`、`/jobs/{id}`、`/jobs/{id}/cancel` | GET 列表/详情，POST 取消 |
| `/drafts/{id}/versions`、`/drafts/{id}/versions/{n}/restore` | GET 修订目录，POST 追加恢复 |
| `/drafts/{id}/images`、`/drafts/{id}/images/{asset}/file`、`/drafts/{id}/crop` | PUT 调整引用，GET 当前关联图片，POST 确认裁切 |
| `/drafts/{id}/preview`、`/drafts/{id}/review/{action}` | GET 当前预览及检查，POST submit/approve/return |
| `/drafts/{id}/export/{fmt}`、`/exports` | POST 单稿或批量文件下载，不调用第三方 |
| `/drafts/{id}/publications`、`/drafts/{id}/publications/{record}`、`/publications` | POST 登记，PUT 修改同稿同版记录，GET 分页查询 |

## 验证边界

2026-12-02 最终回归：**50 passed，0 failed，0 skipped，137.01 秒**。保留前序 44 项，增加 6 个平台专项测试函数；一个测试包含多个场景，未将断言个数算成用例数。隔离 PG16 完成空库和含旧稿升级、重复 upgrade head、ORM/catalog 比对、alembic check、降级及再次升级。真实 Chrome（本地服务，不访问第三方）操作小红书稿的版本选择、Mock 适配、自动保存后刷新、添加已采纳图片、预览解码、人工批准、ZIP 下载及未确认不能登记发布，另验证桌面宽度不溢出。12 种配置均做接口/适配测试；没有对 12 个页面逐一做人工视觉验收。首轮浏览器测试未能按精确标签选中源文章；补充明确控件名称后重新跑全套通过。

TypeScript 和 Vite 7.3.8 生产构建通过；`pip check` 无依赖冲突。六个配置的钩子（check-merge-conflict、check-json、check-yaml、detect-private-key、end-of-file-fixer、trailing-whitespace）逐项运行通过。由于仓库无首个提交，显式枚举非忽略的已跟踪及未跟踪文件；格式修复器在临时副本运行以免改写历史文件。未建立 Git 提交。

专项测试在 `backend/tests/test_platform.py`，实际 Chrome 操作在 `backend/tests/test_browser.py`。复验先构建 frontend，设置 `PG16_BIN`、`BT_TEST_CHROME`，运行 `python -m pytest -q --require-postgres backend/tests`。测试仅使用临时自建集群、临时素材及本地 Mock。未部署生产库、未在 Ubuntu/Docker 下执行整栈或断电恢复、未连接真实 AI 或第三方账号；未核实真实平台接受哪些格式，也没有把预览当作官方发布效果。
