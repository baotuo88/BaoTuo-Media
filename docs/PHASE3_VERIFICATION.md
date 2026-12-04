# Phase 3 验收：AI 多供应商管理中心

以本轮用户确认的阶段范围为准，原分期表中的内容工作台、文章创作、图片工作流和发布端未实现。当前可从管理首页进入 `/admin/providers`。左侧列出供应商启停状态，详情区提供连接设置、固定掩码、探测结果、密钥删除及模型筛选/编辑；移动视口上下排列。

## 数据库和密钥
- 原 `ai_providers` 继续存名称、协议、连接地址、连接设置和密文，`ai_runs` 继续存调用记录；不向 `app_settings` 复制供应商信息或主密钥。`0003_ai_models` 新增模型 → 供应商外键（级联删除）、名称/类型唯一性、启用/默认检查、每类一个默认的部分唯一索引以及时间戳。新模型的能力/参数保存为受校验的 JSONB。
- 旧 `default_model` 有值时复制为 text/image 记录：旧供应商类型 llm → text，image → image。同类型存在冲突时不自动选默认；旧供应商列、未知协议和密文原样保留，新服务只按 `ai_models` 选模型。降级仅删除新增模型表，因此保留模型目录须先备份。未改写 `0001_initial`、`0002_admin_auth` 和 `database/schema.sql`。
- 使用 cryptography 的 AESGCM：256 位主密钥、每次加密随机 96 位 nonce、供应商 UUID 作为关联数据、`v1.` 格式前缀。读接口没有密文字段或可回显 Key，写入使用 SecretStr。换连接目的地时不能沿用原 Key。轮换、备份与失败恢复见 `PROVIDER_GUIDE.md`。

## 管理接口（前缀 `/api/v1`）
| 方法 | 路径 | 内容 |
|---|---|---|
| GET / POST | `/providers` | 列表 / 新增 |
| PUT / DELETE | `/providers/{provider_id}` | 完整编辑 / 删除供应商及模型 |
| DELETE | `/providers/{provider_id}/key` | 删除凭据 |
| POST | `/providers/{provider_id}/test` | 目录探测，不做生成 |
| POST | `/providers/{provider_id}/models` | 新建模型 |
| GET | `/models` | 列表，可按 model_type、provider_id 筛选 |
| PUT / DELETE | `/models/{model_id}` | 编辑（含默认和启停）/ 删除 |

全部要求管理员 Session；非只读方法另需 `X-CSRF-Token`（登录后从 `/api/v1/auth/csrf` 获取）。OpenAPI 在 `api/openapi.yaml`，原规划未实现部分仍在 `api/openapi.planned.yaml`。业务模块只通过 `AIService` 调用，没有对浏览器暴露通用生成或任意 URL 转发接口。

## 验证记录与边界
- Python 3.12、真实 PostgreSQL 16.16、真实 Chrome：完整 pytest 30 项通过、0 项跳过；扩展管理页操作后单独重跑浏览器用例通过（不另算独立用例）。测试包含首版结构三方比对、旧模型迁移、空库升降级、Phase 2 认证回归、管理 CRUD、切换默认、密钥删除/替换、错误主密钥、轮换、密钥绑定和白名单。
- MockTransport 覆盖两个注册协议，测试了非流式文本、SSE、base64 图片响应、缺失终止标记、上游鉴权失败、读超时、有限重试及生成不重试、Token/耗时和敏感字段不入日志。探测只对超时、连接失败、429、502/503/504 尝试有限退避；生成（含中断的流）不重播、不跨供应商切换。
- 管理页 Chrome 验证了登录、创建无密钥供应商、探测错误展示、默认文本模型创建和按图片类型筛选。TypeScript + Vite 生产构建、`pip check`、Compose 配置解析通过。对本地既有 GitHub 已审核公告快照 `39511c57a2796ebecad38762e31182d497246f9b` 比对 121 个锁定包，命中 0、未解析 0；不代表无漏洞。
- **未做**：真实国内/海外供应商、真实 API Key、实际生成或计费、Ubuntu/Docker 整栈、跨主机备份恢复演练。协议兼容性是接口范围，不是对特定厂商的认证。非兼容鉴权、异步图片作业、编辑/变体、视觉输入等需新增插件或后续扩展。
- 复验：构建 `frontend`，安装 `backend/requirements-test.txt`，按 Phase 2 手册准备 PG16 和可选的 Playwright/Chrome 后运行 `python -m pytest --require-postgres backend/tests`。测试使用自建集群、合成密码和 Key，不需要真实业务账户。

建议下阶段先由管理员批准选定供应商与低额度测试 Key，分别验收目录、具体模型能力、流式结束语义及用量；再确定提示词版本与 AI 作业的验收范围。未启动下一阶段。
