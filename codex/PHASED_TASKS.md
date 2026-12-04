# Codex 分阶段可执行任务

## 总规则
- 在项目根目录执行；每阶段先阅读现有代码，不覆盖用户文件。
- 每阶段完成后运行测试、更新 README 和变更记录。
- 不得实现第三方平台 Cookie 抓取、模拟登录、自动点击发布或绕过验证码。
- 所有平台适配器 V1 只做内容适配、预览、导出、打开发布页和人工记录。
- 先生成代码，再运行测试；不要一次性生成整个项目。
- 重要决策写入 `docs/DECISIONS.md`。

## Phase 0：仓库初始化与开源审计
任务：
1. 初始化 monorepo：`frontend/`、`backend/`、`deploy/`、`docs/`、`database/`。
2. 生成 `THIRD_PARTY_NOTICES.md` 和 `docs/THIRD_PARTY_AUDIT.md`。
3. 对候选仓库记录 commit SHA、LICENSE、依赖许可；不复制未经核准的代码。
4. 建立 `.editorconfig`、`.gitignore`、pre-commit、CI。
验收：空白环境可安装依赖；许可证审计报告可复核。

## Phase 1：后端骨架与数据库
任务：
1. FastAPI、SQLAlchemy 2 async、Pydantic v2、Alembic。
2. 实现本包 `database/schema.sql` 对应 ORM 与 migration。
3. 实现 health、错误响应、分页、结构化日志。
4. 写 pytest：模型、迁移、基础 CRUD。
验收：全新 PostgreSQL 可 migrate；测试通过。

## Phase 2：单用户认证与系统设置
任务：
1. 首次 setup、登录、退出、修改密码。
2. Argon2id 密码哈希；HttpOnly Cookie session。
3. 登录限速、CSRF、CORS allowlist。
4. 配置加密模块：APP_SECRET_KEY 环境变量；密钥不返回明文。
验收：未登录不能访问业务 API；密钥响应掩码化。

## Phase 3：前端工作台与内容库
任务：
1. React + TypeScript + Vite + Tailwind。
2. 页面：工作台、灵感库、选题库、文章列表、文章编辑器。
3. CRUD、搜索、分页、自动保存、版本历史。
4. 桌面优先，移动端可查看和简单编辑。
验收：创建选题、生成/编辑文章、版本回滚可用。

## Phase 4：AI Gateway 与提示词管理
任务：
1. OpenAI-compatible Chat Completions Provider。
2. LLM provider CRUD、测试连接、默认模型切换。
3. 统一超时、错误映射、限流、重试、调用日志。
4. 提示词模板版本管理；先实现大纲、初稿、标题、摘要、改写。
5. 对模型输出做清洗和长度保护。
验收：至少两个不同 Base URL 的兼容供应商可切换；无 API Key 时手动编辑仍正常。

## Phase 5：多平台适配引擎
任务：
1. 建立 PlatformAdapter Protocol 和 Platform Registry。
2. 首批适配器：WeChat OA、Xiaohongshu、Zhihu、Toutiao、Weibo、Juejin、CSDN、Bilibili、Douyin、Channels、X、LinkedIn、Medium、Dev.to、Reddit、Substack、WordPress、YouTube、TikTok、Instagram、Facebook。
3. 每个平台实现内容类型、适配提示词、预览、导出格式、发布入口、人工检查清单。
4. 生成多平台版本时任务隔离，单平台失败不影响其他平台。
5. 约束数据未知时不硬编码，界面提示以发布页为准。
验收：一个源稿可批量生成至少 5 个平台草稿；各草稿独立编辑。

## Phase 6：素材库与导出中心
任务：
1. 上传图片、校验 MIME/大小、随机文件名、生成缩略图。
2. 文章图片引用与素材管理。
3. 导出 Markdown、HTML、TXT、JSON、ZIP。
4. ZIP 按平台目录组织：title.txt、body.md/html、tags.txt、cover、images、README。
5. HTML 白名单清洗；禁止 script、iframe、事件属性。
验收：下载 ZIP 可离线打开；容器重启文件仍存在。

## Phase 7：人工发布中心
任务：
1. 待发布列表、平台筛选、账号筛选。
2. 复制标题/正文/标签，下载素材包，打开发布入口。
3. 发布检查清单逐项确认。
4. 用户手动登记 URL、时间、账号、备注、数据。
5. 发布状态和复盘。
验收：完整走通“适配→检查→导出→人工发布→登记”的流程。
重要：任何第三方平台发布动作均由用户本人在官方平台完成。

## Phase 8：Docker、备份、监控与安全
任务：
1. 完善 Dockerfile、Compose、健康检查、持久化卷。
2. `.env.example`、启动脚本、升级脚本、备份/恢复脚本。
3. 日志轮转、上传限制、资源限制、容器非 root（可行时）。
4. Playwright 冒烟测试：登录、创建文章、适配、导出。
5. 编写 Ubuntu 部署手册、故障排查手册。
验收：空白 Ubuntu 按文档部署成功；备份后可恢复。

## Phase 9：V1 发布验收
- 执行全量测试、依赖漏洞扫描、许可证扫描。
- 生成 SBOM 和第三方声明。
- 检查所有页面无死链/假按钮。
- 检查所有 AI 失败状态可恢复。
- 生成 `CHANGELOG.md`、`docs/USER_GUIDE.md`。
- 输出 V1 已实现/未实现/已知限制清单。
