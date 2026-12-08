# 拉取后仍是旧界面：现有单文件部署更新到源码验收版

2026-12-08。适用仓库根目录 docker-compose.yml 的托管密钥部署。使用 deploy/ 下其他 Compose、下载包或自定义部署时，先核对配置，不直接套用本步骤。

## 原因

新闻情报中心代码在 codex/news-intelligence-20261208 分支。根目录 Compose 使用远程 stable 镜像；git pull 只更新所处分支的文件，docker compose pull 只下载配置中指定的镜像。开发分支推送会启动验证，但现有工作流只为 main 或版本标签发布镜像，所以本次源码推送没有更新 stable。即使在开发分支执行普通 pull/up，运行的仍可能是原稳定版。

新增 docker-compose.source.yml 是可选覆盖文件，供本机从源码构建。它仅覆盖 init/app/web/maintenance 的应用镜像、拉取策略及构建参数；沿用原配置的项目名称、服务、数据库、网络、端口、密钥与数据卷。不会部署第二套 PostgreSQL，也不引入 Redis。维护镜像必须一起构建，避免新应用与旧备份工具的数据库版本不一致。

## 先保留原部署与备份

在**原部署目录**操作，保留现有域名、端口、出站白名单和环境设置。如果原先显式使用 -p、COMPOSE_PROJECT_NAME、--env-file 或其他覆盖文件，后续每条命令都必须继续使用相同设置。本说明默认此前直接在该目录执行 docker compose。不要改目录名、指定新项目名、重新生成密钥或删除数据卷。

先用原来运行版本的配置完成备份：

~~~sh
docker compose ps -a
docker compose images
docker compose --profile ops run --rm --no-deps maintenance backup
# 将 BACKUP_ID 替换为上一步返回的备份编号
docker compose --profile ops run --rm --no-deps maintenance verify BACKUP_ID
~~~

保留镜像摘要、配对备份与原部署配置，并按 QUICKSTART.md 离线备份匹配的密钥卷。备份失败时停止升级；不要使用新版本运维容器强行校验旧版本数据库。

## 获取分支并构建

~~~sh
git status --short
git fetch origin
git switch codex/news-intelligence-20261208
git pull --ff-only origin codex/news-intelligence-20261208
git log -1 --oneline
~~~

首次切换时 Git 会跟踪同名远程分支。若本地配置变更导致切换或拉取失败，保留修改并核对冲突，不要 reset --hard 或覆盖配置。下载包没有 .git 时不要在另一个新目录直接启动；需要先把经核对的源码与覆盖文件准备到原部署位置。

确认根目录存在 docker-compose.source.yml，随后定义当前终端的操作函数，避免误用旧镜像配置：

~~~sh
dc() { docker compose -f docker-compose.yml -f docker-compose.source.yml "$@"; }
dc --profile ops config --quiet
dc --profile ops build app web maintenance
~~~

这一步需要服务器能访问基础镜像、系统包、npm 和 Python 包仓库；编译在构建容器里进行，不需要在宿主机安装 Node/Python。构建失败时停止，现有运行容器仍继续服务。不要继续执行 up，也不要以重复 pull stable 代替修复构建。

## 启动前确认迁移，再更新

**下一条 up 会启动新应用；现有启动脚本会自动执行 Alembic upgrade head。** 当前源码新增迁移 0008–0010：0008 创建新闻基础表，0009 为新闻来源增加可空配置字段，0010 创建情报相关表；不会清空现有数据。该操作仍会修改业务数据库结构。只有确认备份已验证、项目/数据卷正确且接受这些增量迁移后，才执行：

~~~sh
dc up -d --no-build --pull never
dc ps -a
dc images
dc exec app python -m app.bootstrap run python -m alembic current
~~~

app/web 应使用本地 :source 镜像，init 与 app 使用相同应用镜像。数据库版本应为 0010_news_intelligence；等待 db、app、web 健康，init 为 Exited (0)。如果失败，保存状态并在服务器本地检查 dc logs --tail=100 app web；公开反馈前移除敏感内容。不要循环重启或直接退回旧应用镜像，换镜像不能撤销数据库迁移。

在浏览器重新加载，进入 /admin/news，应出现新闻情报中心。无已审核来源时列表为空、平台未接入，这是当前真实状态。若导航仍是旧版，先用 dc images 核对是否确实启动新 web，再检查浏览器缓存和域名反向代理是否指向这个部署。

## 后续操作保持同一配置

重新登录终端后重新定义 dc 函数。后续源码更新先备份，再获取同一分支，构建三个镜像并用相同覆盖文件启动；运维也使用 dc --profile ops run --rm --no-deps maintenance ...。不要在源码部署后直接执行普通 docker compose up 或 maintenance，那会重新选用 stable 配置，可能让应用或备份工具与数据库版本不匹配。

普通 stable 镜像部署继续遵循 QUICKSTART.md；将来切换回 stable 前，必须确认其发布版本包含当前数据库迁移，不能仅删除覆盖参数进行降级。

## 验证边界

本文件提供源码部署流程，不能代表用户服务器已部署成功。配置约束由离线测试检查，CI 增加了 Compose 配置与覆盖启动/数据保留检查；CI 结果需按实际运行记录确认。本机没有 Docker，未在本机运行容器。Ubuntu、真实来源、真实收费 Provider 和原生依赖等验收仍按 news-intelligence/UBUNTU_VALIDATION.md 独立完成。
