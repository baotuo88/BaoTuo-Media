# 技术架构与模块设计

## 1. 总体架构

```text
Browser
  |
  v
Nginx (8096)
  |-- /       -> React static assets
  |-- /api/*  -> FastAPI
                 |-- Auth / Settings
                 |-- Content & Topic Service
                 |-- AI Gateway
                 |-- Platform Adaptation Engine
                 |-- Export Service
                 |-- Manual Publishing Tracker
                 |-- Media Service
                 |
                 v
             PostgreSQL 16
                 |
             /data/media (persistent volume)
```

V1 不部署 Redis、消息队列或独立对象存储，以适配 7–8 GB 内存级别的个人 Ubuntu 主机。耗时任务通过 `jobs` 表持久化，由后台 worker 轮询；任务需具备重试、超时和幂等键。

## 2. 推荐技术选型
- Frontend: React 18/19 + TypeScript + Vite + Tailwind + TanStack Query + Zustand.
- Editor: TipTap 或 Milkdown（选择一个，不要同时引入）。
- Backend: FastAPI + Pydantic v2 + SQLAlchemy 2 async.
- DB: PostgreSQL 16.
- Migration: Alembic.
- Background: PostgreSQL job table + APScheduler/async worker.
- Export: Markdown/HTML/TXT/JSON + Python zipfile.
- Image: Pillow 处理缩略图和尺寸检查；生成图片通过供应商 API。
- Test: pytest、Vitest、Playwright.
- Reverse proxy: Nginx.

## 3. 后端分层
- `api/v1`: 路由和请求/响应模型，不放业务逻辑。
- `services`: 业务服务（文章、选题、AI、适配、导出、发布记录）。
- `models`: SQLAlchemy ORM。
- `schemas`: Pydantic DTO。
- `repositories`: 数据访问。
- `adapters/llm`: OpenAI-compatible、OpenAI 原生等模型适配器。
- `adapters/image`: 图片生成供应商。
- `adapters/platforms`: 每个平台一个适配器。
- `workers`: AI 生成、图片任务、导出任务。
- `core`: 配置、日志、加密、异常、认证。

## 4. 平台 Adapter 契约
每个适配器实现：
- `platform_key`
- `display_name`
- `supported_content_types`
- `capabilities`：markdown/html/plain_text/image/video/manual_export/official_api
- `constraints`：标题/正文长度提示、图片比例提示、标签数量提示等；注明来源与最后核验日期。
- `adapt(source_document, account_profile, options) -> PlatformDraft`
- `render_preview(platform_draft) -> Preview`
- `export(platform_draft, media_files) -> ExportArtifact[]`
- `get_publish_url()`
- `get_checklist(platform_draft) -> ChecklistItem[]`

V1 适配器只实现 adapt/preview/export/publish_url/checklist。`official_api` 默认 false。不得把浏览器自动化伪装成官方 API。

## 5. AI Gateway
Phase 3 实装路径：管理 UI → 管理 API（沿用 Session + CSRF）→ `ai_providers` / `ai_models`；业务模块 → `AIService` → 协议注册表 → HTTP 适配器。没有按供应商品牌选择 SDK。`openai-compatible` 请求流式用量，`openai-basic` 不发送 stream_options；二者均支持基础 Chat Completions 和同步 Images Generations。另有原生协议时实现 Adapter 再注册，不能仅改名称宣称兼容。

`AIService.text/stream/image` 接收 prompt、可选已配置模型 UUID，省略 ID 则选择该类型启用的默认模型；`capabilities` 读取模型配置；`probe` 只查询供应商模型目录。生成参数取自模型记录。业务层不传主机地址或凭据。每次已选定供应商的调用独立记入 `ai_runs`，包括耗时、可用用量、失败码，不保存提示词或输出。图片结果为带格式的 URL 或 base64 字符串，不自动访问 URL。流消费者提前停止时应显式关闭异步迭代器。后续目标契约（系统消息、多轮对话等）与当前能力分开验收：
统一输入：provider、model、system_prompt、messages、temperature、max_tokens、timeout。
统一输出：text、usage、provider、model、latency_ms、request_id。
- OpenAI-compatible Chat Completions 为首个协议。
- 供应商能力需声明：文本、图像、视觉、流式。
- 重试仅针对网络超时、429、5xx；避免重复扣费的请求要有幂等策略。
- 对提示词模板做版本管理。
- AI 输出视为不可信内容，前端展示前进行 Markdown/HTML 清洗。

## 6. 安全
Phase 4 创作链路：编辑页面 → 受 Session/CSRF 保护的 writing API → 保存模板版本、渲染结果与模型路由快照 → PostgreSQL background_jobs → AIService.writing → 本地 MockWriter。开发期间不做真实出站，不根据密钥是否存在自动改为真实执行。任务完成事务一并写入候选、结果与 ai_runs，绝不写文章正文。只有显式采纳后编辑器才保存草稿。详见 `PHASE4_VERIFICATION.md`。

- 首次启动强制设置管理员密码。
- V1 单用户认证，HttpOnly + Secure（HTTPS 时）+ SameSite Cookie。
- 密码 Argon2id 哈希。
- API Key 使用 Fernet 或 AES-GCM 加密；主密钥来自环境变量，不存数据库。
- 限制上传 MIME、扩展名、大小；生成随机文件名，防路径穿越。
- HTML 导出前使用 allowlist 清洗，禁止脚本和事件属性。
- CSRF 防护、CORS 白名单、登录限速。
- 日志脱敏，不记录 Authorization、Cookie、API Key、完整提示词中的私密内容。
- 只暴露 Nginx 端口；Postgres 不映射公网端口。
- 备份加密并定期验证恢复。

## 7. 存储策略
Phase 5：图片管理 API → 复用 PostgreSQL 作业消费者 → `AIService.mock_image` → 本地测试 PNG → `ImageStorage` → `media_assets`。当前/历史引用均以 `version_images` 指向不可变文章版本；采纳和使用是两个动作。受保护的文件接口检查 SHA-256，文件目录不作为公开静态资源。详见 `PHASE5_VERIFICATION.md`。
- `/data/media/original`: 原始上传。
- `/data/media/generated`: AI 生成。
- `/data/media/exports`: 导出包。
- `/data/backups`: 数据库备份（可挂载到宿主机独立目录）。
- 数据库只保存相对路径和元数据，不存二进制大文件。

## 8. 性能与资源预算
- 默认单个 AI 任务并发 1，最大并发可配置为 2。
- 图片缩略图异步处理。
- 列表接口分页，默认 20 条。
- 大文件下载使用 Nginx X-Accel-Redirect 或流式响应。
- Docker 容器设置合理内存限制；Postgres shared_buffers 建议 128–256 MB 起步。
## Phase 6：独立平台稿

平台稿从指定文章版本单向取快照，后续适配、编辑、图片重排、裁切及恢复均只写平台稿。使用既有 PostgreSQL 队列和 AI 调用记录；平台适配器只有本地 Mock 实现，不加载真实供应商配置。发布登记区别于审核、导出和打开官方入口。迁移、依赖图、接口与回退条件见 [Phase 6 验收记录](PHASE6_VERIFICATION.md)。

## Phase 7：人工审核运营

审核中心、人工发布中心和运营中心共享同一份稿件修订。决定作为只追加事件保存，审核状态仍读平台稿；发布历史使用原发布记录表和修订外键。运营样本与生成任务互不关联，全部由管理员录入。详见 [Phase 7 验收记录](PHASE7_VERIFICATION.md)。

## Phase 8：配对备份与演练

常驻服务为 Nginx 静态前端及网关、FastAPI 和 PostgreSQL 16；运维命令按需启动，不在 HTTP API 提供写备份或恢复操作。素材写锁和 PostgreSQL 导出快照固定同一逻辑点；恢复只建隔离库与素材目录。应用不接收备份加密密钥，仅只读挂载运维审计日志用于管理员诊断。详见 [存储关系与验证](PHASE8_VERIFICATION.md)。
