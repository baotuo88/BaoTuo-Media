# BaoTuo Media V1.0

AI 全平台自媒体创作工作站（个人自用 / Ubuntu 自托管 / 人工发布）

## 快速部署（推荐）

服务器准备好 Git、Docker Engine 和 Compose v2，确保 8096 端口空闲。适用于全新安装；已有旧部署请先阅读[部署说明](docs/QUICKSTART.md)。

```sh
git clone https://github.com/baotuo88/BaoTuo-Media.git
cd BaoTuo-Media
docker compose up -d
```

**只使用根目录的一个 `docker-compose.yml`。** 文件使用 GitHub 检查并发布的 `stable` 镜像，首次启动时自动拉取；不需要 `.env`、`export IMAGE_TAG`、Node、Python 或本地编译。数据库密码和应用密钥在首次启动时自动生成，数据保存在 Docker 持久化卷中。

### 首次登录

在同一目录查看启动状态：

```sh
docker compose ps -a
```

等待 `db`、`app`、`web` 显示健康。`init` 显示 `Exited (0)` 是正常情况。随后在服务器交互终端获取安装码：

```sh
docker compose exec app python -m app.bootstrap install-code
```

本机部署直接打开 `http://localhost:8096`。如果部署在远程服务器，在**自己电脑的终端**执行下面的命令并保持连接，再用浏览器打开同一地址：

```sh
ssh -L 8096:127.0.0.1:8096 用户名@服务器IP
```

填写安装码，创建管理员账号和密码，然后登录。默认端口只绑定服务器回环地址，不能直接用服务器公网 IP 访问。域名和 HTTPS 设置见[单文件部署说明](docs/QUICKSTART.md)。

### 更新与日常操作

如果执行更新后仍是旧界面：以下命令只更新已发布的 stable 镜像。新闻情报等开发分支的源码推送不会自动发布 stable；需要在原部署上构建源码验收版时，使用[源码更新步骤](docs/SOURCE_UPDATE.md)，保留原数据库、密钥和素材卷。

升级前先备份并阅读版本说明，在原部署目录执行：

```sh
docker compose pull
docker compose up -d
```

`pull` 下载新稳定版，`up -d` 应用更新；日常镜像更新不需要 `git pull` 或修改版本号。只有检查和全部镜像构建通过后才更新 `stable`，服务器不会自行升级。若后续版本变更了部署配置，仍需按发布说明同步该配置。不要改动部署目录名、卷名或用 `docker compose down -v` 更新，以免连接到另一套数据或删除数据卷。

已有配置若仍使用 `:sha-…`，第一次需按[旧版本切换步骤](docs/QUICKSTART.md#已有固定版本切换到-stable)将三个应用镜像改成 `:stable`；之后就能一直用上面的两条命令。

也可只下载成功工作流中的 `baotuo-quickstart-sha-…`，解压后用其中的 `docker-compose.yml` 启动。备份、密钥保管、恢复和后台设置详见[部署说明](docs/QUICKSTART.md)。

**文字创作仅使用真实 AI，模拟生成已停用。** 配置供应商、文本模型和服务端出站白名单后即可生成；未配置时不会返回假结果。已接通真实文生图与 AI 平台改写，生成结果需人工采纳；上传素材、人工编辑、审核导出及发布登记可用。历史模拟数据保留待确认，在系统设置查看只读清单。完整流程见[真实文字创作指南](docs/REAL_WRITING.md)。

后续完整实施范围、阶段依赖和验收条件见[真实功能实施计划](docs/PRODUCT_ROADMAP.md)。
真实生图、文章配图规划、图片采纳与文章插图、平台改写建议及离线导出见[图文创作指南](docs/REAL_IMAGES.md)。文章编辑器内可从固定版本规划封面/正文图，逐项修改并单独确认生图费用。实际使用需配置供应商、协议、模型、密钥及出站白名单。
本轮完整回归与验收边界见[真实图文验证记录](docs/REAL_GENERATION_VERIFICATION.md)。参考图编辑、流式体验、官方发布连接及自动运营同步仍按实施计划后续推进。
后续新增配图规划的实现与测试见[配图规划验收记录](docs/ILLUSTRATION_VERIFICATION.md)。源码已开发不代表远程 stable 镜像已经更新。

新增[本地封面文字排版](docs/COVER_TYPOGRAPHY.md)：在素材详情添加标题、副标题，调整字体、颜色、位置及留白，预览后保存独立封面；不覆盖原图、不调用 AI。人工采纳后可用于文章封面及离线导出。[封面验收记录](docs/COVER_VERIFICATION.md)列出已验证范围和部署限制。

文章编辑器支持[版本对照与选择性恢复](docs/WRITING_VERSIONS.md)：对照实际历史稿、按改动块恢复，预览后保存为新版本；未同步副本可下载核对。无模型调用、无模拟文章或虚构结果。该源码增量尚未发布到远程镜像。

新闻情报中心已在源码中加入[来源配置与验证](docs/news-intelligence/HTTP_SOURCES.md)、RSS/新闻搜索收藏、热榜历史、任务日志和[后台页面](docs/news-intelligence/P6_PROGRESS.md)，以及[单独授权的私有正文提取](docs/news-intelligence/P4_PROGRESS.md)，不预装来源或模拟新闻。正文已补[中英文离线后备](docs/news-intelligence/P4_FALLBACK_PROGRESS.md)；[AI 分析、事件、日报、智能选题与既有编辑器关联](docs/news-intelligence/P5_P7_PROGRESS.md)也已补入源码，迁移 head 为 0010_news_intelligence。九个平台/公共 RSS、真实收费模型、授权网页、Linux 原生组件及 Ubuntu/Docker 仍待单独验收，增量未发布到 stable。完整计划与目标部署待验项见[实施计划](docs/news-intelligence/IMPLEMENTATION_PLAN.md)和[Ubuntu 验证清单](docs/news-intelligence/UBUNTU_VALIDATION.md)。下文原项目的部署结果不能替代新增新闻模块验收。

## 产品原则

- 一份素材，多平台适配；不把同一段文字机械复制到所有平台。
- V1 只负责创作、预览、排版、导出、打开平台和发布记录；不自动登录、不抓取 Cookie、不自动群发。
- 平台能力采用 Adapter 插件结构；每个平台分别声明内容类型、字数/媒体限制、导出格式、发布入口和人工检查清单。
- 模型供应商可配置；优先兼容 OpenAI API 格式。密钥只保存在服务端。
- 先做稳定的个人工作流，再考虑多用户和自动发布。

## 技术栈
- Frontend: React + TypeScript + Vite，样式由项目 CSS 提供
- Backend: Python 3.12 + FastAPI + Pydantic
- ORM/Migrations: SQLAlchemy 2 + Alembic
- Database: PostgreSQL 16
- Jobs: PostgreSQL 任务表 + 应用内异步 Worker（V1 不引入 Redis）
- Storage: 本地持久化目录 `/data/media`
- Deployment: Docker Compose + Nginx
- Tests: pytest + pytest-asyncio + Playwright 驱动本机 Chrome（没有独立 Vitest 套件，不登录或发布到第三方平台）

## 当前可运行的部分：Phase 8
Windows 实测范围见 [Phase 9.1 验收报告](docs/PHASE9_1_VERIFICATION.md)。GitHub 的 Ubuntu 环境已通过容器新装、重启持久化、备份与恢复验收；用户自己的服务器仍需现场验证。公开仓库准备情况见[检查单](docs/GITHUB_PUBLIC_RELEASE_CHECKLIST.md)。

运维支持 PostgreSQL 与素材配对备份、隔离恢复、只读巡检和管理员诊断。见 [Ubuntu 操作手册](docs/DEPLOYMENT.md) 和 [Phase 8 验证记录](docs/PHASE8_VERIFICATION.md)；隔离演练不等于生产部署验收。

管理首页 → 审核与发布管理中心。可审核具体修订、登记人工发布结果及多时间点运营指标；工作流和验收边界见 [Phase 7 记录](docs/PHASE7_VERIFICATION.md)。不需要真实 AI Key 或第三方账号。
管理首页 → 多平台内容中心：选择一个已保存的文章版本和目标平台，创建独立稿。编辑、裁切、送审、下载和发布登记均在本地进行；支持真实 AI 改写建议，人工采纳为新修订。数据关系、内部平台规则、接口与实测边界见 [Phase 6 验收记录](docs/PHASE6_VERIFICATION.md)。

### 供应商管理与管理员初始化
管理员可由首页进入 `/admin/providers` 管理连接、凭据、文本/图片模型与默认模型。供应商调用默认关闭出站访问；真实供应商配置说明见 `docs/PROVIDER_GUIDE.md`。真实文字生成需按[真实文字创作指南](docs/REAL_WRITING.md)配置白名单并主动开始生成。供应商管理验收边界见 `docs/PHASE3_VERIFICATION.md`。
已实现单管理员登录、退出、会话检查和登录页面，没有默认管理员或公开注册。推荐镜像部署通过安装码在网页创建管理员，步骤见上方「首次登录」。以下命令仅用于本机源码开发或原部署方式：先配置 PostgreSQL 环境变量，在 `backend/` 执行 `python -m alembic upgrade head`，再在交互终端执行 `python -m app.cli create-admin`，随后启动后端。健康检查公开，Swagger 位于 `/api/docs`。原认证设计见 `docs/PHASE2_VERIFICATION.md`。

- 前端：Node 22.12+（22.x），在 `frontend/` 运行 `npm ci`、`npm run build`；`npm run dev` 后打开 `http://localhost:8096/login`。前端同源转发 `/api` 至后端；`PUBLIC_BASE_URL` 必须与浏览器地址完全一致。
- 后端：在项目根目录用 Python 3.12 创建环境（`python -m venv backend/.venv`），激活后先执行 `python -m pip install --require-hashes -r backend/requirements-build.txt`，再执行 `python -m pip install --no-build-isolation --require-hashes -r backend/requirements.txt` 和 `python -m pip check`。构建工具锁用于中文提取依赖的纯 Python 源码包；不要让隔离构建自动下载未锁定工具。更新锁：`uv pip compile --python-version 3.12 --universal --generate-hashes --no-header --no-annotate backend/requirements.in -o backend/requirements.txt`。
- 提交前：在开发环境安装 `pre-commit==4.3.0`，执行 `pre-commit install`；首次检出后可运行 `pre-commit run --all-files`。
- 检查推荐部署配置：在根目录执行 `docker compose config --quiet`。原源码部署的配置检查见部署手册，不要用模板密钥部署。

## 本机开发（Windows PowerShell）

```mermaid
flowchart LR
  Browser[管理员浏览器] --> Web[React / Vite 或 Nginx]
  Web --> API[FastAPI 与 Session 鉴权]
  API --> DB[(PostgreSQL 16)]
  API --> Worker[真实写作、生图与平台建议任务]
  Worker --> DB
  Worker --> Media[(本地素材卷)]
  DB --> Backup[配对备份 CLI]
  Media --> Backup
```

准备 Python 3.12、Node 22.12+（22.x）和可用的 PostgreSQL 16。在本机新建专用空库及有权创建 `pgcrypto` 的开发角色，不要使用业务库。下列步骤在项目根目录开始；本地服务从进程环境读取配置，不会自动加载 `.env.example`。

```powershell
py -3.12 -m venv backend/.venv
backend/.venv/Scripts/python -m pip install --require-hashes -r backend/requirements-build.txt
backend/.venv/Scripts/python -m pip install --no-build-isolation --require-hashes -r backend/requirements.txt
cd backend
# 在不录屏的终端安全输入开发库 DSN（postgresql+asyncpg 协议，密码特殊字符须编码）。
$env:DATABASE_URL = [Net.NetworkCredential]::new('', (Read-Host '本机独立测试库 DSN' -AsSecureString)).Password
$env:AI_ALLOWED_BASE_URLS = ''
$env:PUBLIC_BASE_URL = 'http://localhost:8096'
.venv/Scripts/python -m alembic upgrade head
.venv/Scripts/python -m app.cli create-admin
.venv/Scripts/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --no-access-log
```

在第二个终端进入 `frontend`，依次运行 `npm ci`、`npm run dev`，访问 `http://localhost:8096`。文字创作需要真实供应商配置；真实生图需声明图片协议及能力，平台改写使用文本模型；所有 AI 结果由人工采纳。备份所需的独立密钥及离线保管方式见部署手册，不要将真实值写入仓库。

## 原源码部署与已有环境

首次安装使用上方「快速部署」即可。以下流程仅供原源码部署和已有环境参考，配置及数据卷与推荐方式不同，不要交叉执行。详见[部署手册](docs/DEPLOYMENT.md)和[原镜像部署指南](docs/IMAGE_DEPLOYMENT.md)。

1. 按 [部署手册](docs/DEPLOYMENT.md) 准备私有备份目录、权限和独立密钥，保留空供应商白名单。
2. 在隔离验收主机执行 `sudo sh deploy/ops.sh start` 和 `sudo sh deploy/ops.sh status`。
3. 在交互终端通过 Compose 创建管理员，命令见 `docs/DEPLOYMENT.md`。
4. 打开与 `PUBLIC_BASE_URL` 一致的浏览器地址（默认 `http://localhost:8096`）。
5. 从管理首页进入「AI 供应商管理」配置协议、密钥和模型。
6. 需要真实生成验收时，管理员按[单次验收指南](docs/PROVIDER_ACCEPTANCE.md)在交互终端执行 `python -m app.cli accept-provider`；网页「测试连接」仍只查询目录。使用[空白记录模板](docs/PROVIDER_ACCEPTANCE_RECORD.md)登记，真实结果不得用模拟测试代替。

## 目录
- Phase 5：管理首页 → 图片与素材中心（`/admin/images`）。支持上传图片、预览并采纳，再到文章编辑器关联。历史 Mock 生图已停用。运行与安全边界见[Phase 5 验收记录](docs/PHASE5_VERIFICATION.md)。
- 文字创作：登录管理首页 → 创作工作台（`/admin/writing`）。按[Phase 4 交付与验收](docs/PHASE4_VERIFICATION.md)操作。该报告记录原 Mock 阶段。当前文字任务仅使用真实 AI，支持主题、大纲、正文、人工采纳、版本保存及 Markdown 导出，参见[使用指南](docs/REAL_WRITING.md)。未配置模型时提示配置，不生成占位结果。
- `docs/PRD.md`：需求与验收标准
- `docs/ARCHITECTURE.md`：架构与模块边界
- `docs/PLATFORM_MATRIX.md`：平台适配矩阵与人工发布策略
- `docs/OPEN_SOURCE_AUDIT.md`：开源项目与许可证核查
- `database/schema.sql`：初始数据库结构
- `api/openapi.yaml`：已实现 API 的契约；`api/openapi.planned.yaml` 保留未实现的设计
- `docker-compose.yml`：单文件部署，使用 GitHub 构建的镜像
- `deploy/docker-compose.yml`：原源码构建配置
- `deploy/.env.example`：环境变量模板
- `codex/PHASED_TASKS.md`：Codex 分阶段执行任务

## V1 非目标
- 不实现第三方平台自动登录、Cookie 注入、模拟点击、自动群发。
- 不承诺每个平台都支持所有内容类型。
- 不做多租户、付费订阅、团队审批。
- 不绕过平台风控、验证码、频率限制或内容审核。

## 重要
第三方平台规则、开放平台权限、内容格式和发布入口可能变化。平台适配器必须把“可导出”与“可通过官方 API 发布”分开标识。V1 默认全部为人工发布。

## 版权与第三方组件

Copyright (c) 2026 BaoTuo Media. All rights reserved.

No license is granted for the BaoTuo Media project source code. Unauthorized use, reproduction, modification, or redistribution is not permitted, except as required by applicable law or permitted by the GitHub Terms of Service.

公开可浏览和按 GitHub 平台条款 Fork，不等于另行授予项目源代码使用许可。本声明仅针对 BaoTuo Media 自有代码，不主张第三方组件的版权，也不替代其许可证。参见[依赖许可审计](docs/THIRD_PARTY_LICENSE_AUDIT.md)和[第三方声明](THIRD_PARTY_NOTICES.md)。
