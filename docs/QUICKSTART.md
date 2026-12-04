# BaoTuo Media 单文件镜像部署

这是**全新、独立 Mock 测试环境**的安装方式，不自动迁移已有部署。应用仍不调用真实模型，不自动发布到第三方平台。

## git clone 后部署（推荐）

服务器需安装 Git、Docker Engine 和 Compose v2，8096 端口空闲。在服务器终端执行：

```sh
git clone https://github.com/baotuo88/BaoTuo-Media.git
cd BaoTuo-Media
export IMAGE_TAG=sha-$(git rev-parse HEAD)
docker compose --profile ops pull && docker compose up -d
docker compose ps -a
```

只使用根目录的一个 `docker-compose.yml`，无需 `.env`、Node、Python 或本机编译。`IMAGE_TAG` 自动取当前检出的完整提交号，应用、网页、运维镜像使用同一版本。先拉齐镜像，成功后才启动服务；不要在拉取失败时继续启动。目录名以后不要改动，因为 Compose 用它区分卷和网络。

**必须等待当前提交的 GitHub Actions 全部成功。** 如果构建失败或还在运行，该提交的镜像可能不存在；出现 `manifest unknown` 时先核对工作流，不要改用 `latest`。若出现 `denied`，检查 GHCR 包是否允许公开拉取或使用有读取权限的账号登录。

`export` 仅对当前终端有效。以后重新登录服务器，执行 Compose 命令前先进入同一目录，再执行 `export IMAGE_TAG=sha-$(git rev-parse HEAD)`。更新时先备份和核对新版本，再 `git pull --ff-only`、重新设置 `IMAGE_TAG` 并执行上述拉取及启动命令；不要使用 `down -v`。

## 也可只下载一个文件

在 GitHub 的成功工作流中下载 baotuo-quickstart-sha-…，解压到一个新的独立目录。下载内容只有一个 `docker-compose.yml`，已经写入该次构建的镜像版本；这种方式不需要 Git，也不需要设置 `IMAGE_TAG`。在下载文件所在目录执行：

```sh
docker compose --profile ops pull && docker compose up -d
docker compose ps -a
```

首次启动会下载镜像，生成独立随机秘密，初始化 PostgreSQL，并执行 Alembic。init 服务以 Exited (0) 结束是正常情况；等待 db、app、web 健康后打开浏览器。后续升级仍需主动下载并核对版本，服务器不会自动更新。

两种方式都使用 GitHub 构建的镜像，不会在服务器构建。仓库根目录文件未指定 `IMAGE_TAG` 时会停止并提示设置；下载产物已写入版本。工作流不发布滚动 `latest` 标签；旧标签可能仍存在，请勿用于新部署。

## 首次网页初始化

默认地址是 http://localhost:8096，端口只绑定回环地址。Ubuntu 在另一台机器时，可在自己的电脑运行下列隧道命令，再用浏览器打开上述地址。不会修改现有 Nginx 或 Cloudflare 配置。

```sh
ssh -L 8096:127.0.0.1:8096 用户名@服务器
```

在服务器的私有交互终端取得一次性安装码：

```sh
docker compose exec app python -m app.bootstrap install-code
```

把安装码填入网页，设置唯一管理员账号和密码，然后登录。安装码不会自动打印到容器日志，不能通过网页查询。错误安装码累计 5 次后等待 15 分钟自动解锁；成功后安装入口在数据库中永久关闭，无公开注册。安装码文件留在受保护卷中，但不能再次创建账号。原来的 create-admin 交互命令仍可用于运维初始化。

## 后台设置

管理首页 → 系统设置：素材容量、上传上限、容量预警、未采纳 Mock 素材保留天数、每类任务队列并发、日/周/月备份保留数量。保存后对后续请求和任务生效，无需重启；已经运行的任务不被取消。写作、图片、平台适配分别计数，默认各为 1，并非三类任务合计为 1。

素材保留只影响手动清理预览，引用保护不变。备份保留影响下面的手动 retention 命令，不等于定时备份或自动删除。供应商、模型和默认模型仍在 AI 供应商管理页；真实调用白名单保持关闭，配置 Key 不会把 Mock 业务自动切换为真实模型。

宿主端口和域名直接在 `docker-compose.yml` 中修改：`web.ports` 设置监听地址和端口，`app.environment.PUBLIC_BASE_URL` 设置浏览器访问地址。修改对应 `${变量:-默认值}` 中的默认值即可，无需额外配置文件。更换端口须同步访问地址；远程非回环地址要求 HTTPS，不自动信任 Host 头。已有系统不能随意改项目名、卷名。默认端口冲突会报错。

## 秘密与数据保护

初始化容器仅对全新空卷生成数据库密码、应用主密钥、备份主密钥、恢复库密码和安装码。秘密文件权限 0400；应用以 UID/GID 10001 读取自己的只读秘密卷，备份主密钥仅供运维容器读取。密钥不会写入 Compose 文件、数据库或 API 响应。

重复启动只核验已有秘密，不重新生成。已有数据但秘密缺失、秘密卷互不匹配或首次初始化中断时停止并报错，不能直接删卷重试。应先保留现场并恢复匹配的原始卷；部分初始化的全新空系统也须人工核对后处理。

**自动生成不等于自动备份。** app_secrets、db_secrets、ops_secrets、drill_secrets 是本安装的关键资料。请通过主机的加密卷备份工具，离线保存这四个卷及部署配置，维持权限和内容，记录与数据备份的对应关系；不要上传 GitHub 或与备份包混放。Compose 本身不加密宿主磁盘。丢失应用主密钥将无法解密已有供应商凭据，丢失备份主密钥将无法恢复加密备份。普通配对备份有意不包含这些主密钥。

只有首次空卷会设置根目录所有权，不递归修改已有文件。业务数据和素材继续使用独立持久化卷；备份保存在独立 backup_data 卷。不要用 down -v 更新系统。

## 配对备份与隔离恢复

在同一部署目录中执行；不使用旧的 deploy/ops.sh，避免连接到另一套卷：

```sh
docker compose --profile ops run --rm --no-deps maintenance inspect
docker compose --profile ops run --rm --no-deps maintenance backup
docker compose --profile ops run --rm --no-deps maintenance list
# ID 替换为本次返回的完整备份 ID
docker compose --profile ops run --rm --no-deps maintenance verify "$ID"
docker compose --profile ops run --rm --no-deps maintenance retention
```

没有自动异地备份。应另外把已验证的完整备份包从备份卷复制到独立加密存储并演练恢复，勿复制临时明文或 .partial。

```sh
docker compose --profile drill up -d --wait drill-db
NAME="bt_restore_$(openssl rand -hex 12)"
docker compose --profile ops run --rm --no-deps maintenance restore "$ID" --database "$NAME" --media "/data/drills/$NAME"
# 核对目标是独立新库和独立目录后，才加 --confirm
docker compose --profile ops run --rm --no-deps maintenance restore "$ID" --database "$NAME" --media "/data/drills/$NAME" --confirm
```

恢复只写独立演练库和目录，不切换业务流量。升级前先备份、演练，并保留旧镜像摘要；更换镜像不能自动撤销数据库迁移。

## 旧部署与验收边界

原源码部署和 deploy/docker-compose.images.yml 保持可用，不自动导入此新装模式。旧用户升级镜像后可使用系统设置页，但仍使用原环境密钥和 CLI 管理员初始化。

GitHub 验证会以临时 Compose 项目测试新装、网页初始化 API、Mock 图片、重启持久化、配对备份与隔离恢复。真实 Chrome 另外覆盖初始化页面和后台保存；它们不等同于你的 Ubuntu 小主机已经验收。实际部署仍需核对端口、磁盘、权限、浏览器访问和离线备份。
