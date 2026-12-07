# GitHub 镜像构建与 Ubuntu 拉取部署

本方式用于独立 Mock 验收环境。GitHub 构建应用，Ubuntu 下载镜像；不配置供应商 Key、不自动升级服务器、不连接真实平台。源码构建仍使用原来的 `sh deploy/ops.sh start`。

## 发布流程

`.github/workflows/phase0.yml` 在 push、pull request 和手动触发时运行验证。只有本仓库的 `main` 或 `v` 开头标签，在全部验证通过后，才获得 `packages: write` 权限发布：

| 镜像 | Dockerfile target | 用途 |
|---|---|---|
| `ghcr.io/baotuo88/baotuo-media-app` | runtime | FastAPI、任务与迁移 |
| `ghcr.io/baotuo88/baotuo-media-web` | gateway | 前端静态文件与 Nginx |
| `ghcr.io/baotuo88/baotuo-media-maintenance` | maintenance | 配对备份、巡检和隔离恢复 |

三个镜像均构建 `linux/amd64` 和 `linux/arm64`，Docker 按主机架构选择。ARM64 构建经 QEMU；构建成功不等于 ARM64 实机验收。PostgreSQL 沿用官方 `postgres:16-alpine`。

标签使用 `sha-<完整40位提交编号>`；推送 `v` 开头的 Git 标签时同时发布该标签，不发布 `latest`。使用 GitHub 自动注入的 `GITHUB_TOKEN` 登录 GHCR，无需另外提交凭据。镜像附带源码标识、构建来源证明和 SBOM。

每个发布任务摘要记录镜像 digest。标签可被重跑覆盖（基础镜像更新也可能改变 digest），并非不可变凭证；需要严格复现时，将三个 `image:` 分别固定为本次摘要的 `镜像名@sha256:...` 并保存配置副本。不要覆盖或移动已发布的版本标签。

根目录单文件配置默认使用 `stable`，更新方式为 `docker compose pull`、`docker compose up -d`。主分支的三个镜像和下载包全部完成后，`promote-stable` 串行任务才把该次构建的镜像摘要复制到 `stable`；它检查主分支提交，跳过过时构建。失败时尝试恢复原来的标签，并验证结果；标签发布不支持跨镜像原子事务，中途拉取仍可能遇到不同版本。固定 SHA 下载包继续保留。详见[单文件部署](QUICKSTART.md)。

等待**整个工作流成功，包括三个发布任务、deployment-bundle 和主分支的 promote-stable**后再更新；部分镜像上传成功不代表这一版本完整可用。构建缓存只用于加速，不参与数据备份。

## 首次 GitHub 设置

1. 在仓库 Actions 中确认工作流已启用，查看 `Verify and publish images`。若组织策略限制 Packages 写入，由仓库管理员调整策略；不要把个人令牌写进 YAML。
2. 首次发布后，检查三个 GHCR Packages 的可见性。公开源码仓库不代表包自动公开；如需 Ubuntu 匿名拉取，将这三个包分别设为 Public。该设置由管理员决定，流程不会自动修改包的可见性。
3. 若保持 Private，在 Ubuntu 运维账户下交互执行 `docker login ghcr.io`，使用具备读取包权限的凭据。使用 `sudo` 操作 Docker 时须在同一身份下登录；不要把凭据写入 `.env`、命令行参数或文档。
4. 从成功运行的 Artifacts 下载 `baotuo-deploy-sha-<提交编号>`。部署包保留 90 天，应自行归档；过期后可从同一提交检出部署文件。

官方说明：
- https://docs.github.com/en/actions/use-cases-and-examples/publishing-packages/publishing-docker-images
- https://docs.github.com/en/packages/working-with-a-github-packages-registry/working-with-the-container-registry
- https://docs.docker.com/build/ci/github-actions/multi-platform/

## 全新 Ubuntu 测试环境

需要 Docker Engine、Compose v2（支持 `--wait`）、Python 3；不需要在服务器安装 Node、应用 Python 依赖或编译应用。不必上传完整源码，部署包已包含所需配置和脚本。

1. 先核对现有容器、卷、空闲端口和空间。选全新目录，例如 `/mnt/projects/baotuo-media-test`，解压部署包后应有 `deploy/` 和 `docs/` 两个目录。不要覆盖正在运行的部署。
2. 在部署包根目录执行 `sha256sum -c deploy/SHA256SUMS`。校验通过后在私有终端执行 `umask 077; cp -n deploy/.env.example deploy/.env`。
3. 用安全编辑器填写 `.env`，解除以下项的注释：
   - `COMPOSE_PROJECT_NAME=baotuo-media-test`：必须唯一；首次启动后保持不变，它决定容器、网络和命名卷的归属。
   - `IMAGE_NAMESPACE=ghcr.io/baotuo88`。
   - `IMAGE_TAG`：填写 `deploy/image-version.txt` 中的完整值，三个镜像必须来自同一次成功运行。
4. 按 [部署与备份手册](DEPLOYMENT.md) 填写四个独立秘密，建立仅 UID/GID 10001 可写的专用备份目录和 `audit.jsonl`，将 `BACKUP_HOST_DIR` 设为其绝对路径。保持 `AI_ALLOWED_BASE_URLS=`。
5. `APP_PORT` 选择审计确认空闲的端口，`PUBLIC_BASE_URL` 与浏览器访问地址一致。仅 Nginx 监听宿主机回环地址；数据库和后端不映射端口。远程浏览器通过 SSH 隧道访问，不需要改动现有 Nginx 或 Cloudflare。

从部署包根目录执行：

```sh
sudo sh deploy/ops.sh --images preflight
# 可先只下载，不启动也不迁移数据库
sudo sh deploy/ops.sh --images pull
# 再次检查/拉取完整镜像集，全部成功后才启动
sudo sh deploy/ops.sh --images start
sudo sh deploy/ops.sh --images status
sudo sh deploy/ops.sh --images admin
```

`start` 执行 `up --no-build --pull never --wait`，不会现场编译。应用启动仍会运行 `alembic upgrade head`，因此只能指向已授权的独立测试卷。当前源码预期迁移头为 `0009_news_http_sources`；实际镜像应与其包含的迁移一致，不能假定尚未发布的源码已经进入 stable 镜像。管理员初始化是交互命令，没有网页注册或默认账号。

镜像配置沿用全部健康检查、资源上限、日志轮转和备份恢复隔离设置，新增测试会比较两份 Compose 的运行配置以防漂移。数据库和素材仍位于项目专属卷，备份仍位于私有目录。

## 日常操作和升级

镜像部署的所有运维命令都必须加 `--images`，不能混用源码部署命令：

```sh
sudo sh deploy/ops.sh --images diagnose
sudo sh deploy/ops.sh --images inspect
sudo sh deploy/ops.sh --images backup
sudo sh deploy/ops.sh --images list
```

备份验证、保留策略和恢复命令的参数不变，参见 [DEPLOYMENT.md](DEPLOYMENT.md)，只需在命令名之前加 `--images`。恢复仍使用独立 `drill-db` 与 `drill_media`，不会覆盖在线数据库。

升级前先完成配对备份并记录当前 tag/digest、Compose 项目名和迁移头；在另一隔离环境验证新版本及恢复。随后再按授权更新 `.env` 中 `IMAGE_TAG` 并执行 `--images start`。切换镜像标签不会自动回退数据库迁移，不应直接用旧镜像连接已升级且不兼容的数据库；需要时按配对恢复方案恢复到独立目标。禁止用 `down -v` 更新或回滚。

## 验收边界

本地配置检查、Docker 构建、镜像上传、Ubuntu 启动与业务验收是不同步骤。请分别记录工作流运行编号、三个 digest、主机架构、健康状态、迁移头、浏览器登录、Mock 创作、重启持久化及隔离恢复结果。不能用 Actions 绿色结果替代 Ubuntu 整栈验收。
