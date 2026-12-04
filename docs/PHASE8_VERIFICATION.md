# Phase 8 交付与验证：配对备份和隔离演练

范围：本地 Mock 工作流、真实 PostgreSQL 16 工具和临时磁盘。没有连接业务数据库或真实供应商，没有第三方自动发布。诊断为只读管理员 API；备份、恢复和保留操作只能通过运维 CLI。无新增业务表或 Alembic migration，当前 head 仍为 `0007_operations`。

## 存储审计

```text
documents → document_versions → version_images ─────────────┐
platform_drafts → platform_revisions → platform_images ─────┤
platform_derivatives（衍生素材 ID、原素材 ID、裁切参数） ────┤
                                                       media_assets
                                                    /data/media 下文件
platform_revisions ← review_events
platform_revisions ← publishing_records ← manual_metrics
```

| 对象 | 保管策略 |
|---|---|
| `postgres_data` | 必备。逻辑 dump 包括 24 张业务表及 Alembic 版本；不复制运行中的 PGDATA。演练作废原会话。 |
| `media_data`：`original/`、`generated/`、`thumb/` | 必备。按数据库路径备份所有受管原图、生成图、裁切衍生素材及缩略图；不假定缩略图可重建为相同哈希。 |
| `exports/`、历史独立导出卷 | 应用可重新导出；不冒充已归档产物。若有独一份人工编辑导出文件，需另行保管。 |
| 宿主机备份目录、`audit.jsonl` | 整包加密离线复制，审计记录私有独立保管。应用只读挂载日志单文件；不能读取备份包。 |
| `drill_pg`、`drill_media` | 演练专用，失败保留目标及报告，不是生产副本或唯一备份。 |
| `.env`、主密钥、TLS 配置 | 独立加密托管，不进镜像、manifest、日志或配对包。镜像/静态资源可从对应版本重新构建。 |

原方案风险：独立 dump/复制容易错配；没有认证清单和恢复关系检查；密钥、卷名及旧数据权限需要人工保管。新方案以应用独占素材写入为前提，不允许外部程序直接写卷或在备份期间升级 schema。

## 数据流与格式

```text
同库获取素材写锁 → 开只读 repeatable-read 事务 → 导出 PG snapshot
                     ├→ pg_dump --snapshot（同一时点的逻辑库）
                     └→ 记录计数、引用巡检 → 只归档清单内文件 → 校验成员及哈希
释放写锁 → 检查 dump 目录 → 流式加密 → 校验认证清单/密文 → .partial 改名 → 写成功日志

认证清单与 SHA256 → 打印隔离目标 → 管理员确认 → 新目录中认证解密/安全解包
    → 新库执行 pg_restore → 核对 migration、各表计数、所有文件和历史引用
    → 验证历史凭据可解密 → 作废恢复库会话 → recovery-report.json
```

逻辑时点以前的素材写入必须先提交；之后的写入等待。普通非素材事务无需全站停机。未入库孤立文件只报告、不归档，不负责恢复独立文件系统。旧素材无可验证哈希、缺图或所在关系异常会阻止制作成功包；不会静默补写历史数据。

每包目录为 `bt-<32位hex>`。`database.dump.enc` 是 PG custom dump，`media.tar.enc` 是普通文件 tar，各自 AES-256-GCM；`manifest.json` 含格式/应用/迁移版本、UTC 时间、结果、各表计数、相对资源名、大小、SHA256 和载荷摘要；`manifest.hmac` 验证真实性；`checksums.sha256` 与受认证清单比对。`application-version.txt`、`migration-version.txt` 也参与校验。清单和审计元数据**不是加密的**，不得公开。临时明文只应出现在加密、私有卷。中断重试是新建一包，不从半包续传。

巡检输出为 JSON：`ok` 表示受管内容能否一致备份，孤立项不使其失败；`issues` 列出对应角色、问题码和只读处理建议，`relations` 是历史引用异常计数（无法绑定的遗留发布记录单列），`files`、`bytes` 为已验证文件合计，`read_only` 为真。报告不含文章正文或凭据。发现孤立文件时，运维状态显示 `issues`，不能仅看命令退出码。恢复报告使用同一巡检结构；每个恢复文件都必须与备份库存及数据库哈希相符。

## 操作入口

从 `backend` 执行 `python -m app.maintenance`，或按 [Ubuntu 操作手册](DEPLOYMENT.md) 使用 `sh deploy/ops.sh`。子命令：`backup [--id ID]`、`list`、`verify ID`、`manifest ID`、`inspect`、`restore ID --database NAME --media PATH [--confirm]`、`retention [--delete ID]`、`diagnose`。`verify` 核对包，不等于成功演练。管理员 `GET /api/v1/maintenance/status` 提供连接池、Worker、磁盘、版本、Mock 状态和最近的运维结果，不返回路径或密钥。

## 实测范围

2026-12-03 最终完整回归：**60 passed，0 failed，0 skipped，174.31 秒**。首轮 59 通过、1 失败，原因为新增并发测试样本未填写必填 payload；修正样本后重跑全套，未放宽约束。新增四个测试函数覆盖多项子场景，包括真实锁等待、恢复中断、清理后保留可恢复包。

| 验收项 | 本次结果 |
|---|---|
| Chrome（本机无头真实浏览器） | 登录、文章自动保存、Mock 图片及预览、平台稿编辑、人工审核、ZIP 下载、人工发布登记、指标、退出及会话过期流程通过。不是通过 Nginx 容器测试。 |
| TypeScript / Vite | `tsc --noEmit` 通过，Vite 7.3.8 成功生成生产产物。 |
| Python 依赖 | `pip check`：`No broken requirements found.` |
| 六项提交前检查 | 合并冲突、JSON、YAML、私钥、文件末尾、行尾空白均通过；覆盖包含未跟踪文件的 153 个非忽略文件，格式检查仅在临时副本执行。 |
| 部署准备 | Compose v2.39.4（默认与可选服务配置）解析通过，Bash 运维入口语法检查通过。 |
| Docker 构建 / 整栈 / Ubuntu 实机 | **均未执行**；本机 Docker 引擎管道不存在，WSL 不可用，未连接 Ubuntu 主机。CI 构建步骤已更新，但未将其记为构建通过。 |

Windows 临时集群 PostgreSQL 16.16：真实 dump/restore，非模拟数据库。样本包含文章历史、人工采纳的 Mock 图、裁切派生图、平台稿、审核、绑定修订 2 的人工发布记录及数值为 7 的人工运营指标。恢复逐表核对，并以数据库记录和备份库存复核 **4 个文件**（两份素材、两份缩略图）的 SHA256。使用合成字符串验证供应商历史密文；未访问供应商。

覆盖重复 ID、越界、目录/数据库已存在、密钥缺失或错误、manifest 和密文篡改、损坏/缺失/孤立文件、危险归档名、历史引用、备份排他锁、保留策略和诊断鉴权。POSIX 目录属主与权限检查在代码中执行，Windows 运行不等于验证 Linux 的 UID、权限或文件系统持久性。

部署边界：默认 `db/app/web`，运维和演练分别使用 `ops/drill` profile。仅 `127.0.0.1:8096` 网关发布端口；PG、素材和演练数据使用独立持久卷。常驻服务健康检查、启动依赖、内存上限及日志轮转均写入 Compose。网页/后端/运维进程使用非 root 镜像用户；PG 沿用官方镜像的初始化流程。**本机 Compose 解析不等于镜像构建、整栈运行或 Ubuntu 实机通过。**

正式切换前需在目标 Ubuntu 用独立新卷，验证 UID、空间、容器健康、迁移、管理员登录、素材写入、备份、异机复制和独立恢复。记录备份体积、写入等待时间和恢复耗时，确定可接受的数据丢失窗口与恢复时间。未执行生产规模压测、真实供应商测试、断电模拟或业务库迁移。
