# BaoTuo Media 单文件镜像部署

**更新后仍是旧界面？** 本文 pull/up 使用已发布的 stable 镜像；开发分支推送及 git pull 不会替换运行镜像。新闻情报中心源码验收版在 codex/news-intelligence-20261208 分支，原单文件部署的本地构建更新见 [SOURCE_UPDATE.md](SOURCE_UPDATE.md)。

这是**全新、独立个人工作站**的安装方式，不自动迁移已有部署。文字创作仅使用真实 AI，需按[真实文字创作指南](REAL_WRITING.md)配置。未配置时不生成占位内容；真实生图及平台改写需按[图文创作指南](REAL_IMAGES.md)配置，生成结果由人工采纳。不自动发布到第三方平台。

## git clone 后部署（推荐）

服务器需安装 Git、Docker Engine 和 Compose v2，8096 端口空闲。在服务器终端执行：

```sh
git clone https://github.com/baotuo88/BaoTuo-Media.git
cd BaoTuo-Media
docker compose up -d
docker compose ps -a
```

只使用根目录的一个 `docker-compose.yml`，应用、网页、运维镜像使用 `stable` 标签。无需设置镜像环境变量、创建 `.env`、安装 Node 或 Python，也不需要本机编译。Compose 首次启动会自动拉取缺少的镜像。目录名以后不要改动，因为 Compose 用它区分卷和网络。

`main` 的验证、三个镜像发布和固定版本下载包全部完成后，才由单独的串行任务更新 `stable`。过时构建不会覆盖当前主分支版本；更新失败会尝试恢复原来的镜像摘要。镜像已开放匿名读取；若出现 `denied`，先检查 GHCR 网络和本机登录状态。

以后重新登录服务器，进入同一目录，先备份和核对发布说明，再执行：

```sh
docker compose pull
docker compose up -d
docker compose ps -a
```

只有 `pull` 成功后才执行 `up -d`；不需要 `git pull` 或手动修改版本号。`up -d` 返回后用 `ps -a` 确认 db、app、web 健康（init 为 Exited (0)）。普通 `pull` 不包含 ops profile，默认配置中的 maintenance 使用 `pull_policy: always`，运行备份或巡检时会先检查远程镜像。仅镜像更新可沿用现有配置；发布说明若要求调整端口、环境或卷等部署配置，仍需同步相应修改。不要使用 `down -v`。

### 已有固定版本切换到 stable

适用于根目录单文件部署及同格式下载包；原 `deploy/` 部署方式参见对应手册。确认 `stable` 发布任务成功后，在**原部署目录**先完成备份，再执行以下一次性切换。它仅替换三个应用镜像标签，保留你原有的域名、端口、目录和卷设置：

```sh
cp docker-compose.yml "docker-compose.yml.before-stable-$(date +%Y%m%d-%H%M%S).bak"
sed -i -E 's#(ghcr.io/baotuo88/baotuo-media-(app|web|maintenance)):sha-[0-9a-f]{40}#\1:stable#g' docker-compose.yml
```

同时在 `maintenance:` 服务的 `image:` 同级加入（已有则更新）`pull_policy: always`，例如：

```yaml
  maintenance:
    profiles: [ops]
    image: ghcr.io/baotuo88/baotuo-media-maintenance:stable
    pull_policy: always
```

保留该服务其余配置，执行 `docker compose config --quiet` 检查后，再运行上述 `pull` 和 `up -d`。切换只需做一次。

## 也可只下载一个文件

在 GitHub 的成功工作流中下载 baotuo-quickstart-sha-…，解压到一个新的独立目录。下载内容只有一个 `docker-compose.yml`，已经写入该次构建的镜像版本；这种方式不需要 Git。在下载文件所在目录执行：

```sh
docker compose up -d
docker compose ps -a
```

首次启动会下载镜像，生成独立随机秘密，初始化 PostgreSQL，并执行 Alembic。init 服务以 Exited (0) 结束是正常情况；等待 db、app、web 健康后打开浏览器。后续升级仍需主动下载并核对版本，服务器不会自动更新。

两种方式都直接使用 GitHub 镜像，不会在服务器构建。下载包固定在该次构建的 SHA，适合需要明确版本的部署；对固定包执行 `pull` 不会升级到其他提交。仓库根目录跟随 `stable`。工作流不发布 `latest` 标签；旧标签可能仍存在，请勿用于新部署。

多个镜像仓库的标签不能原子切换：发布期间拉取可能短暂得到不同版本，任务中断或回滚失败也需修复。建议在整个发布工作流成功后更新；若需要严格控制版本，使用同次构建的固定版本包，并保存镜像摘要。稳定版首发失败时不能回滚到不存在的旧标签，必须等修复成功后使用。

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

素材保留只影响手动清理预览，引用保护不变。备份保留影响下面的手动 retention 命令，不等于定时备份或自动删除。供应商、模型和默认模型仍在 AI 供应商管理页；真实调用白名单默认关闭。文字创作需配置可信地址和文本模型，点击开始生成才调用模型。真实生图与平台改写通过确认入口调用供应商，模拟生成已停用。系统设置提供历史模拟数据的只读清单，清理须另行确认。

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

### 本地封面排版的字体

新增封面排版的源码构建在应用基础镜像中安装 fonts-noto-cjk，保留字体包版权文件；无需额外模型配置或付费调用。此源码改动尚未构建发布到远程 stable，不保证当前拉取镜像包含该功能。

非容器开发环境需安装可读取的中文字体，或由管理员设置 BT_COVER_FONT_SANS / BT_COVER_FONT_SERIF 为服务端字体文件绝对路径（自定义集合使用第 0 个字体面）。Windows 默认尝试本机微软雅黑和宋体，仅使用、不分发。缺字体会禁用对应选择并说明原因，其他写作、上传和导出功能不受影响。自定义字体应具有所需字形与适用权限。修改字体后重新预览；已保存封面保持原始字节。详见[封面排版指南](COVER_TYPOGRAPHY.md)。

原源码部署和 deploy/docker-compose.images.yml 保持可用，不自动导入此新装模式。旧用户升级镜像后可使用系统设置页，但仍使用原环境密钥和 CLI 管理员初始化。

GitHub 验证会以临时 Compose 项目测试新装、网页初始化 API、模拟生成拒绝、图片上传、重启持久化、配对备份与隔离恢复。真实 Chrome 另外覆盖初始化页面和后台保存；它们不等同于你的 Ubuntu 小主机已经验收。实际部署仍需核对端口、磁盘、权限、浏览器访问和离线备份。
