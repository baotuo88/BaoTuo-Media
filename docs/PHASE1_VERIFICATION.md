# Phase 1 交付与复验（2026-12-02）

## 运行与边界
从项目根目录激活 Phase 0 的 Python 3.12 环境，先执行 `python -m pip install --require-hashes -r backend/requirements-build.txt`，再执行 `python -m pip install --no-build-isolation --require-hashes -r backend/requirements.txt` 和 `python -m pip check`。构建工具锁用于新增中文提取依赖的纯 Python 源码包，避免构建时自动下载未锁工具。进入 `backend/`，参照 `.env.example` 在当前进程环境设置 `DATABASE_URL`（必须 `postgresql+asyncpg`），可选 `DB_HEALTH_TIMEOUT`（秒，默认 3）。不自动搜索其他目录的 .env。数据库使用空 PG16；迁移角色需有建表、索引和启用 pgcrypto 的权限。

```sh
python -m alembic upgrade head
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --no-access-log
```

本机 `GET /api/v1/health` 运行 `SELECT 1`；正常返回 200 和 `{"data":{"status":"ok","database":"up"}}`。不可连接或超时返回 503，错误码 `database_unavailable`。这不是业务数据或迁移版本检查。OpenAPI、Swagger、ReDoc 分别位于 `/api/openapi.json`、`/api/docs`、`/api/redoc`。分页 `page` 从 1 起，默认每页 20、上限 100；没有为了展示分页而开放业务 API。

## 数据库核对
`database/schema.sql` 是唯一设计来源，保持不变；迁移冻结 DDL，不读取当前 ORM 或运行时 SQL 文件。`upgrade head` 在 PostgreSQL 事务中安装 pgcrypto、创建 15 张表和 7 个显式索引。不会用 IF NOT EXISTS 偷跳既有业务表。`downgrade base` 按外键依赖逆序删除应用表，保留可能共享的 pgcrypto；只在可丢弃的测试库中演练。升级已由 Alembic 版本表管理。

| ORM | 表 | 外键 ON DELETE（列名 → 行为） |
|---|---|---|
| AppUser | app_users | 无 |
| AppSetting | app_settings | 无；主键是 key |
| AIProvider | ai_providers | 无 |
| Persona | personas | 无 |
| PlatformDefinition | platform_definitions | 无 |
| SocialAccount | social_accounts | platform_id → NO ACTION，persona_id → SET NULL |
| Idea | ideas | 无 |
| Document | documents | idea_id、persona_id → SET NULL |
| DocumentVersion | document_versions | document_id → CASCADE |
| MediaAsset | media_assets | 无 |
| PlatformDraft | platform_drafts | document_id → CASCADE，platform_id → NO ACTION，social_account_id → SET NULL |
| PublishingRecord | publishing_records | platform_draft_id → CASCADE，social_account_id → SET NULL |
| PromptTemplate | prompt_templates | 无 |
| AIRun | ai_runs | provider_id、document_id、platform_draft_id → SET NULL |
| BackgroundJob | background_jobs | 无 |

| 显式索引 | 对象与列顺序 |
|---|---|
| idx_ideas_status_updated | ideas(status, updated_at DESC) |
| idx_documents_status_updated | documents(status, updated_at DESC) |
| idx_platform_drafts_status | platform_drafts(status, updated_at DESC) |
| idx_publishing_records_published_at | publishing_records(published_at DESC) |
| idx_ai_runs_created_at | ai_runs(created_at DESC) |
| idx_jobs_queue | background_jobs(status, run_after) |
| idx_media_created_at | media_assets(created_at DESC) |

三个独立测试库分别从原 SQL、冻结的迁移和 ORM 编译 DDL 建表，逐项比较 PG 目录中的列顺序、原生类型、长度与精度、非空、默认值、主键、唯一约束、CHECK、外键及索引定义（包含唯一约束产生的索引）。没有发现设计冲突。`updated_at` 保留插入默认值，不加触发器；更新由写入层设置。JSONB 中的媒资 ID 仍为 JSONB，没有擅自改成关联表。

## 契约处理
`api/openapi.yaml` 与实际 FastAPI schema 做完整相等断言；唯一产品路由为 health。`api/openapi.planned.yaml` 保留其余 18 个路径、原方法、摘要及人工发布语义，标为 planned。路径参数集中到路径层；可空字段使用 3.1 联合类型；列表统一分页；新增或校正 JSON、上传、作业响应与错误结构；204 无响应体。规划中尚未定型的业务对象保留开放结构；后续逐接口收紧 DTO，不能将规划稿当作运行契约。

## 验证与复验
从项目根执行：
```sh
python -m pip install --require-hashes -r backend/requirements-test.txt
# 设置 PG16_BIN 为本机 PostgreSQL 16 的 bin 目录（含 initdb、pg_ctl、createdb、dropdb）
python -m pytest -q --require-postgres backend/tests
```
测试不读取业务 `DATABASE_URL` 来建库/删库。它用随机密码、临时数据目录、回环地址和随机端口自建 PG16；只删除本次成功创建的随机名测试库。没有 PG16 时默认显式跳过数据库项；带 `--require-postgres`（CI 同样使用）则失败。无需连接已部署服务或启动系统数据库。

- Windows，Python 3.12.16、PostgreSQL 16.16：**16 passed，0 skipped**。含健康 200/503、启动、错误、分页、两份契约、目录三方比对、CRUD、唯一/外键/CHECK，以及 SET NULL/CASCADE/NO ACTION 行为。
- 空库升至 `0001_initial`，重复升级、`alembic check` 无差异、回退至 base；同名库删除、重建后再完整验证。测试实例已关闭，未触碰业务库。
- `pip check` 通过；Compose v2.39.4 `config --quiet` 通过。未运行 Docker 镜像、Ubuntu 整栈或远程 CI，未验证 Nginx 反代下的 HTTP 实流量与备份恢复。

## 文件清单
新增（相对项目根目录）：
- `backend/{.env.example,alembic.ini,pytest.ini,requirements-test.in,requirements-test.txt}`
- `backend/alembic/{env.py,script.py.mako,versions/0001_initial.py}`
- `backend/app/{main.py,core/config.py,core/errors.py,core/logging.py,db/base.py,db/session.py}`
- `backend/app/{models/__init__.py,models/entities.py,schemas/common.py,api/health.py,services/health.py,repositories/ideas.py}`
- `backend/tests/{conftest.py,test_api.py,test_database.py}`、`api/openapi.planned.yaml`、`docs/PHASE1_VERIFICATION.md`

修改：`backend/app/__init__.py`、`api/openapi.yaml`、`.github/workflows/phase0.yml`、`.gitignore`、`deploy/{.env.example,docker-compose.yml,start.sh}`、`README.md`、`CHANGELOG.md`、`docs/DEPLOYMENT.md`。生产依赖、原始 SQL、前端及 Phase 0 许可审计未改动。

Phase 2 建议：先决定会话的存储、失效与轮换方式；如需增加表，新增第二个迁移而非修改首版。随后验证一次性管理员初始化的并发保护、密码哈希、登录限速、Cookie/CSRF、退出和修改密码后的会话失效，最后增加设置密钥加密和脱敏测试。
