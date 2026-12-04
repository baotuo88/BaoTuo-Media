# Phase 2 管理员认证验收 · 2026-12-02

## 设计与运行
本阶段只允许已由本机交互 CLI 创建的唯一管理员登录，不允许注册。不需要业务侧管理员角色字段；新增管理接口必须依赖 `require_admin`（写方法自动校验 CSRF）。公开健康检查、接口文档及登录所需静态资源不返回管理员数据。部署保持仅回环访问，不能将“单账号”当作公网防护。

1. 使用原 PostgreSQL 16 配置与 Python 3.12 环境，安装更新后的带哈希依赖。备份后，从 `backend/` 运行 `python -m alembic upgrade head`。配置 `PUBLIC_BASE_URL` 为浏览器实际看到的 origin；本机默认 `http://localhost:8096`，非回环只允许 HTTPS。
2. 交互运行 `python -m app.cli create-admin`。不接受命令行密码、非终端输入、默认密码或自动初始化。两次隐藏输入，要求 15–128 个字符、至少 6 种不同字符，不能等于账号或有首尾空格；推荐密码管理器生成。使用随机盐的 Argon2id（64 MiB、3 次、2 路）在线程中计算。
3. 打开 `/login`；成功进入最小管理页。刷新重新检查 me，页面恢复可见及每分钟重新验证。CSRF 令牌仅在请求时获取；浏览器不把凭据写进 localStorage/sessionStorage。不能确认退出时会提示重试。

## 会话与限速
- 登录每次生成 32 个随机字节的标识，只通过 `bt_session` Cookie 传递。HttpOnly、SameSite=Strict、无 Domain、Path=/api/v1，HTTPS（包含配置的 HTTPS 代理后端）加 Secure。8 小时绝对有效期，不自动滑动延期。数据库只保留 SHA-256 摘要；单管理员同时只有一个有效会话，重新登录将在同一事务中删除旧会话。退出删除服务端记录和浏览器 Cookie；过期或禁用账号在服务端立即拒绝。`python -m app.cli cleanup-sessions` 清理过期行。
- 登录只接受 JSON 和自定义 `X-BT-Login: 1`，检查 Origin（若存在）及 Fetch Metadata，未启用跨域许可。登录后的写请求额外要求 `X-CSRF-Token`，使用当前高熵会话 ID 生成域分隔的 HMAC 并恒时比较。该 Token 不可用于登录，轮换会话时旧 Token 同步失效。认证响应禁止缓存。安全事件记录创建、成功、失败、限速、拒绝和退出，不输出账号、密码、Cookie、Session ID、CSRF 或请求体；这些事件写到应用日志，不另建审计数据库。
- 全工作站共享一个 15 分钟固定窗口，以第一次失败为起点。不同用户名、来源地址和 worker 合并计数。第 5 次失败仍返回 401；其后包括正确密码在内的登录均返回 429 与 `Retry-After`。窗口结束自动解锁，窗口内成功登录清零；重启不清零。PG 行锁串行化并发尝试。代价是任何可触达登录入口的人都可能暂时锁住管理员，故不能把此配置当作公网发布许可。

## 迁移与 API
`0002_admin_auth` 为 `app_users` 增加常量唯一索引（即使两次 CLI 并发也最多一行），新增 `admin_sessions`（唯一 user_id、级联删除、过期索引）和 `admin_login_window`（唯一计数槽）。原有 15 表业务列未变。若旧库已有多用户，迁移事务失败，不做数据清洗。回退只移除本阶段结构、撤销全部会话，不删除管理员。`0001_initial.py` 原文件 SHA-256 `dbffa5d95507712722e0cf949854ab62e64a4132a63758a6409a2ba9907a4b08`；原 SQL `27fe02fe163dd4b256bc1450356c08644c16ce8244040aefd25e4f15495d627e`。

| 方法与路径（`/api/v1` 下） | 校验与主要响应 |
|---|---|
| POST /auth/login | JSON username/password + X-BT-Login；200 限定管理员信息及 Set-Cookie；401/403/422/429 |
| GET /auth/me | Cookie；200 仅含 id、username；未认证 401 |
| GET /auth/csrf | Cookie；200 返回当前会话 token；未认证 401 |
| POST /auth/logout | Cookie + X-CSRF-Token；204 无正文；未认证 401，CSRF 校验失败 403 |

`api/openapi.yaml` 和运行时契约逐项相等；`api/openapi.planned.yaml` 移除已实现的登录/退出及被 CLI 取代的 setup，其他 15 个规划路径保留。

## 验证与限制
- Python 3.12、真实 PostgreSQL 16.16、Chrome 无界面实例：25 项通过，0 项跳过。覆盖 Phase 1 回归、空库至最新版本和往返迁移、账号并发唯一、Argon2id、共享限速与解锁、旧会话与旧 CSRF 失效、退出、过期清理、日志脱敏、CLI 路径、移动视口的登录/刷新/退出/过期跳转。CLI 测试替换了人工键盘输入；没有实际创建或保存业务管理员。HTTPS Cookie 属性在 HTTPS 测试请求中校验，真实 Chrome 运行于本机 HTTP。
- 复验：安装 `backend/requirements-test.txt`，指定 `PG16_BIN` 后运行 `python -m pytest --require-postgres backend/tests`。真实浏览器项需额外安装 `playwright==1.65.2` 测试工具、先构建前端、设置 `BT_TEST_CHROME` 为 Chrome 路径；未启用时该项显式跳过。临时测试集群不使用业务数据库地址。
- 前端 TypeScript + Vite 生产构建、Python `pip check` 通过。离线比对 GitHub Advisory Database 已审核且未撤回的公告，快照 `39511c57a2796ebecad38762e31182d497246f9b`：前端 71 个与后端生产/测试 49 个锁定包，命中 0，未解析范围 0。可用 `python tools/check_advisories.py <本地公告库Git路径> <npm的semver模块路径>` 重跑。不覆盖未披露/未审核漏洞、浏览器、系统包、镜像；不等于没有漏洞。Phase 0 参考仓库许可结论未改。
- 未执行 Docker/Ubuntu 整栈或外网 HTTPS/TLS 反代验收；未交付密码找回、MFA、多用户、RBAC 或 AI 创作。Phase 3 未开始。

## 文件变更（相对项目根）
- 新增：`backend/alembic/versions/0002_admin_auth.py`、`backend/app/{api/auth.py,cli.py,models/auth.py,services/auth.py}`、`backend/tests/{test_auth.py,test_browser.py}`、`frontend/{vite.config.ts,src/style.css}`、`tools/check_advisories.py`、`docs/PHASE2_VERIFICATION.md`。
- 修改：`backend/{.env.example,requirements.in,requirements.txt,requirements-test.txt}`、`backend/app/{main.py,core/config.py,core/errors.py,core/logging.py,models/__init__.py,models/entities.py}`、`backend/tests/{test_api.py,test_database.py}`、`frontend/src/main.tsx`、`api/{openapi.yaml,openapi.planned.yaml}`、`deploy/{.env.example,nginx.conf}`、`docs/DEPLOYMENT.md`、`README.md`、`CHANGELOG.md`。
