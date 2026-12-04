# BaoTuo Media V1.0

AI 全平台自媒体创作工作站（个人自用 / Ubuntu 自托管 / 人工发布）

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
Windows 实测范围见 [Phase 9.1 验收报告](docs/PHASE9_1_VERIFICATION.md)。Ubuntu 实机部署尚未验收，Docker 配置尚未通过真实容器整栈验证。公开仓库准备情况见[检查单](docs/GITHUB_PUBLIC_RELEASE_CHECKLIST.md)。

运维支持 PostgreSQL 与素材配对备份、隔离恢复、只读巡检和管理员诊断。见 [Ubuntu 操作手册](docs/DEPLOYMENT.md) 和 [Phase 8 验证记录](docs/PHASE8_VERIFICATION.md)；隔离演练不等于生产部署验收。

管理首页 → 审核与发布管理中心。可审核具体修订、登记人工发布结果及多时间点运营指标；工作流和验收边界见 [Phase 7 记录](docs/PHASE7_VERIFICATION.md)。不需要真实 AI Key 或第三方账号。
管理首页 → 多平台内容中心：选择一个已保存的文章版本和目标平台，创建独立稿。编辑、裁切、送审、下载和发布登记均在本地进行；不需要真实 API Key。数据关系、内部平台规则、接口与实测边界见 [Phase 6 验收记录](docs/PHASE6_VERIFICATION.md)。

### 供应商管理与管理员初始化
管理员可由首页进入 `/admin/providers` 管理连接、凭据、文本/图片模型与默认模型。供应商调用默认关闭出站访问；真实供应商配置说明见 `docs/PROVIDER_GUIDE.md`。Phase 4–6 的开发流程仅用本地 Mock，不要求开启出站访问。供应商管理验收边界见 `docs/PHASE3_VERIFICATION.md`。
已实现单管理员登录、退出、会话检查和登录页面。没有默认管理员或网页注册入口。先配置 PostgreSQL 环境变量，在 `backend/` 执行 `python -m alembic upgrade head`，再在交互终端执行 `python -m app.cli create-admin`。以 `python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --no-access-log` 启动后端。健康检查仍公开，Swagger 位于 `/api/docs`。范围、风险和验证见 `docs/PHASE2_VERIFICATION.md`。

- 前端：Node 22.12+（22.x），在 `frontend/` 运行 `npm ci`、`npm run build`；`npm run dev` 后打开 `http://localhost:8096/login`。前端同源转发 `/api` 至后端；`PUBLIC_BASE_URL` 必须与浏览器地址完全一致。
- 后端：在项目根目录用 Python 3.12 创建环境（`python -m venv backend/.venv`），激活后执行 `python -m pip install --require-hashes -r backend/requirements.txt` 和 `python -m pip check`。更新锁：`uv pip compile --python-version 3.12 --universal --generate-hashes --no-header --no-annotate backend/requirements.in -o backend/requirements.txt`。
- 提交前：在开发环境安装 `pre-commit==4.3.0`，执行 `pre-commit install`；首次检出后可运行 `pre-commit run --all-files`。
- 仅检查部署配置：`docker compose --env-file deploy/.env.example -f deploy/docker-compose.yml config --quiet`。不要用模板密钥部署。

## 本机开发（Windows PowerShell）

```mermaid
flowchart LR
  Browser[管理员浏览器] --> Web[React / Vite 或 Nginx]
  Web --> API[FastAPI 与 Session 鉴权]
  API --> DB[(PostgreSQL 16)]
  API --> Worker[本地 Mock 任务]
  Worker --> DB
  Worker --> Media[(本地素材卷)]
  DB --> Backup[配对备份 CLI]
  Media --> Backup
```

准备 Python 3.12、Node 22.12+（22.x）和可用的 PostgreSQL 16。在本机新建专用空库及有权创建 `pgcrypto` 的开发角色，不要使用业务库。下列步骤在项目根目录开始；本地服务从进程环境读取配置，不会自动加载 `.env.example`。

```powershell
py -3.12 -m venv backend/.venv
backend/.venv/Scripts/python -m pip install --require-hashes -r backend/requirements.txt
cd backend
# 在不录屏的终端安全输入开发库 DSN（postgresql+asyncpg 协议，密码特殊字符须编码）。
$env:DATABASE_URL = [Net.NetworkCredential]::new('', (Read-Host '本机独立测试库 DSN' -AsSecureString)).Password
$env:AI_ALLOWED_BASE_URLS = ''
$env:PUBLIC_BASE_URL = 'http://localhost:8096'
.venv/Scripts/python -m alembic upgrade head
.venv/Scripts/python -m app.cli create-admin
.venv/Scripts/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --no-access-log
```

在第二个终端进入 `frontend`，依次运行 `npm ci`、`npm run dev`，访问 `http://localhost:8096`。Mock 写作、生成图片和平台适配无需真实供应商账号。备份所需的独立密钥及离线保管方式见部署手册，不要将真实值写入仓库。

## Docker 测试部署（待现场验收）

推荐 [git clone 后镜像部署](docs/QUICKSTART.md)：服务器只使用根目录的一个 `docker-compose.yml`，拉取 GitHub 构建的同版本镜像，无需 `.env` 或本地编译。数据库密码和应用密钥首次启动自动生成。先确认当前提交的 GitHub Actions 已全部成功，再执行：

```sh
git clone https://github.com/baotuo88/BaoTuo-Media.git
cd BaoTuo-Media
export IMAGE_TAG=sha-$(git rev-parse HEAD)
docker compose --profile ops pull && docker compose up -d --wait
docker compose exec app python -m app.bootstrap install-code
```

以后新开终端需重新设置 `IMAGE_TAG`。也可从成功工作流下载 `baotuo-quickstart-sha-…`，其中只有一个写好版本的 `docker-compose.yml`，无需 Git 或环境变量。首次网页初始化与远程访问方法见[部署说明](docs/QUICKSTART.md)。

```sh
docker compose up -d
docker compose exec app python -m app.bootstrap install-code
```

服务健康后打开 `http://localhost:8096`，输入安装码并创建管理员。远程访问方式见[单文件部署说明](docs/QUICKSTART.md)。请使用成功工作流下载的配置，其中所有应用镜像固定为同一次提交；仓库根目录的文件是构建模板，未指定版本时会停止并提示下载。服务器不会自动更新。

以下保留原来的源码部署流程；已有环境继续参考[部署手册](docs/DEPLOYMENT.md)和[原镜像部署指南](docs/IMAGE_DEPLOYMENT.md)。

1. 按 [部署手册](docs/DEPLOYMENT.md) 准备私有备份目录、权限和独立密钥，保留空供应商白名单。
2. 在隔离验收主机执行 `sudo sh deploy/ops.sh start` 和 `sudo sh deploy/ops.sh status`。
3. 在交互终端通过 Compose 创建管理员，命令见 `docs/DEPLOYMENT.md`。
4. 打开与 `PUBLIC_BASE_URL` 一致的浏览器地址（默认 `http://localhost:8096`）。
5. 从管理首页进入「AI 供应商管理」配置协议、密钥和模型。
6. 需要真实生成验收时，管理员按[单次验收指南](docs/PROVIDER_ACCEPTANCE.md)在交互终端执行 `python -m app.cli accept-provider`；网页「测试连接」仍只查询目录。使用[空白记录模板](docs/PROVIDER_ACCEPTANCE_RECORD.md)登记，真实结果不得用模拟测试代替。

## 目录
- Phase 5：管理首页 → 图片与素材中心（`/admin/images`）。图片由本地 Mock 产生；先预览并采纳，再到文章编辑器关联。运行与安全边界见[Phase 5 验收记录](docs/PHASE5_VERIFICATION.md)。
- Phase 4：登录管理首页 → 创作工作台（`/admin/writing`）。按[Phase 4 交付与验收](docs/PHASE4_VERIFICATION.md)操作。创作任务只使用本地 Mock，**不需要配置真实供应商 Key**；前一阶段的真实验收命令保留，但推迟到最终验收，不随创作触发。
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
