# 新闻情报中心 P1 实施进度

更新时间：2026-12-06
状态：P1 基础实现与本地隔离 PostgreSQL 16 验收已完成；未实现热榜/RSS 网络采集，进入 P2 前仍需按平台逐一核验来源与使用条款。

## 本轮已实现

- 新增 SQLAlchemy 模型和 Alembic revision 0008：news_sources、news_crawl_tasks、news_crawl_logs、news_items、news_contents、news_hot_snapshots。
- 新增仅限管理员访问的来源创建、列表、详情、编辑、软删除，以及新闻/任务列表查询 API；同步更新实时 OpenAPI 合约。
- 增加热榜历史快照分页/关键词/来源/榜单/时间筛选和采集任务安全日志分页查询 API；来源 URL 仅 RSS 类型可配置，避免不匹配的来源类型触发数据库约束错误。
- 历史时间窗口要求带时区且起始时间早于结束时间，避免客户端用本地不明时区查询时产生 500 或歧义。
- 来源新建时一律为 unverified、disabled，并预留验证方式/时间/说明字段；不存在验证接口、调度器或采集请求。即使直接修改数据库，约束也禁止未验证或未完成条款审核的来源启用。
- 加强数据库来源验证约束：被标记为 verified 的来源必须带有条款地址、条款审核时间、验证类型和验证时间。
- RSS 地址做格式、用户信息、非标准端口、常见本机地址及常见凭据查询参数校验。该校验仅用于配置输入，不能替代 DNS/连接目标绑定、重定向逐跳检查、出站网络隔离等 SSRF 防护。
- 没有预置新闻、来源、热榜、统计、趋势或演示数据；没有新增第三方依赖、生产服务或 Docker 服务；没有对任何平台、RSS 源、AI Provider 发起真实请求。
- 新闻源“删除”为软删除，已有任务和新闻历史不会因该操作被级联移除。
- 修复 PATCH 显式传入 null 时可能把非空字段写成 null、导致数据库错误的问题；terms_url 仍允许显式清空。
- 本轮补齐 PATCH 对 terms_reviewed、enabled 显式 null 的校验，避免把无效值当作成功的空操作；相关参数化用例通过。
- 修复已验证来源无法通过 API 启用的问题；启用请求会检查来源最终配置，不能在同一 PATCH 中替换订阅地址/条款后绕过重新验证。
- 扩展 RSS 配置 URL 凭据参数名拦截，覆盖 camelCase、连字符、下划线和签名/凭据别名；普通 monkey 查询参数不误拦。
- 增加复合外键约束，保证采集日志、热榜快照、任务和新闻记录的来源归属一致；删除新闻时只清空快照的可空新闻关联，历史快照仍保留。
- 让受限 Windows 测试运行器直接启动仅绑定本机的临时 PostgreSQL 子进程；默认 Unix/CI 路径不变。增加仅测试使用的 BT_TEST_KEEP_DATABASES=1 选项，供不能执行数据库清理信号的受限环境在整个临时集群销毁前保留独立数据库。
- 增加并实际运行 PostgreSQL 集成测试，覆盖“未验证来源不可启用”、同源新闻去重、一个新闻关联多次热榜快照及跨来源关联拒绝；在 PostgreSQL 16.16 隔离实例通过。
- 增加新闻收藏状态管理：管理员可通过 PATCH /api/v1/news/items/{item_id} 设置 favorite，并沿用现有认证、CSRF、新闻列表筛选和 DTO 校验；变更记录更新时间，缺失新闻返回 404。
- 新增收藏更新 service/schema 单测，以及数据库 API 集成测试（启用/取消收藏、按收藏状态筛选、缺失记录与 null 输入）；PostgreSQL 集成通过。
- 扩展并运行 PostgreSQL 验收：从 0007_operations 升级前写入既有 Idea，再升级到 head 并校验旧记录未变、新闻来源表为空；测试通过。

## 验证记录

| 类别 | 结果 | 范围 |
|---|---|---|
| Python 编译 | 通过 | 新闻模型、API、schema、来源服务、测试与 revision 0008 |
| 单元/API 合约 | 通过 | 当前代码的 tests/test_api.py + tests/test_news.py + tests/test_database.py 共 56 passed，零跳过；包含真实 PostgreSQL API/约束/迁移测试 |
| PostgreSQL 16 集成 | 通过（本机隔离实例） | PostgreSQL 16.16；空库升级、重复升级、降级、0007 有存量 Idea 升级、ORM 与迁移 catalog 比对、新闻 API CRUD/CSRF、唯一约束、来源启用保护、跨来源复合外键、快照保留、收藏等测试全部纳入 56 passed。受限 Windows 运行器不能发送 checkpoint/数据库删除信号，因此本次只在临时集群内保留每个独立测试库，并在测试结束后终止临时集群；该覆盖不验证 Ubuntu/Linux 进程控制行为，Ubuntu CI 仍需执行 |
| 全后端回归 | 未验收 | 本轮未运行完整全仓测试；请勿将新闻模块专项 56 项测试解释为全项目回归通过 |
| 0008 离线 DDL 生成 | 通过 | 六个模型表和 13 个模型索引均生成；升级语句无 DROP/TRUNCATE |
| 全链 Alembic 离线生成 | 受阻但由实际集成迁移覆盖 | 现有 0006 migration 的 JSONB 插入数据无法被离线 literal renderer 编译；P1 已改在隔离 PostgreSQL 16 实际运行完整 Alembic 迁移链进行验证 |
| 真实 HTTP / 真实平台 / 真实 AI / Docker | 未执行 | 本轮没有发生外部采集、AI 调用或容器部署 |

## 未完成与进入下一步前的门槛

1. P1 验收已在 PostgreSQL 16.16 隔离实例完成；不得据此对生产库执行迁移。仍应在 Ubuntu CI 的原生 Linux 临时 PG16 实例上复验，尤其是迁移和进程启停路径。
2. 当前没有任何 fetch/refresh API 或网络采集实现；这是刻意保持的 fail-closed 状态。进入 P4 正文抓取前，必须完成 DNS 结果与实际连接目标绑定、重定向逐跳复核、响应及解压大小上限、超时、并发限制、不使用环境代理，并通过 DNS rebinding、IPv4/IPv6、metadata、重定向和压缩炸弹测试。
3. 当前数据库没有任何预置来源，且没有真实平台验收。来源只能在后续建立真实验证记录及条款审核后启用，不得预设九个平台已接入。
4. P2 当前已经建立 adapter registry/状态目录契约（见 P2_PROGRESS.md），但没有真实 adapter 或采集任务入口。下一步先逐个平台核验合法数据接口与条款，再为通过审核的平台实现安全 HTTP adapter；不得复制未经许可确认的第三方实现，也不得显示未验证平台已接入。

## 本轮增量文件

- 新增：backend/app/models/news.py、backend/app/api/news.py、backend/app/schemas/news.py、backend/app/services/news_sources.py。
- 新增：backend/alembic/versions/0008_news_foundation.py、backend/tests/test_news.py。
- 修改：backend/app/models/__init__.py、backend/app/main.py、backend/app/api/news.py、backend/app/schemas/news.py、backend/app/services/news_sources.py、backend/tests/test_api.py、backend/tests/test_database.py、api/openapi.yaml。
- 本轮增量修改：backend/app/services/news_sources.py、backend/app/models/news.py、backend/alembic/versions/0008_news_foundation.py、backend/tests/test_news.py、backend/tests/test_database.py、backend/tests/conftest.py 及本进度文档；其余工作区变更为先前累积，未在本次调整。

工作区原本包含其他未提交变更；本轮未清理或覆盖它们。报告不代表那些其他改动已验收。
