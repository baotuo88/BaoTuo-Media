# Ubuntu 部署、备份与隔离恢复

本章用于一台**不含业务数据的验收主机**。正常启动会执行 Alembic 升级，不能拿生产库做演练。此前的 SQL 和素材分开复制不是本工具的配对备份；保留原件，不要改名冒充新格式。

下文默认从源码构建。若使用 GitHub 构建的镜像，请先阅读 [镜像部署指南](IMAGE_DEPLOYMENT.md)，并在下文每个 `ops.sh` 命令中、子命令之前加 `--images`。两种方式沿用相同的数据保护和恢复约束，镜像方式不在 Ubuntu 编译应用。

## 首次部署

1. 提供 Ubuntu、Docker Engine、Compose v2（支持 `--wait`）、Python 3、OpenSSL。核对磁盘、宿主机备份卷加密和空闲空间：制作备份时会同时存在明文暂存和密文，演练还需要独立 PostgreSQL 和素材空间。禁用外部程序写素材卷。所有命令从项目根目录运行。
2. 在可信、非共享的终端运行 `umask 077; cp -n deploy/.env.example deploy/.env`，保证文件归运维人员所有、权限 0600。用安全编辑器填写四个**分别生成**的秘密（可由密码管理器生成，或用 `openssl rand -hex 32`）；两个主密钥为 64 位十六进制，两个数据库密码使用 URL-safe 字符。保持 `AI_ALLOWED_BASE_URLS=`。不要将密钥粘贴进命令行、工单或日志。不要直接输出完整 Compose config，也不要把 Docker socket 给不可信用户。
3. `BACKUP_HOST_DIR` 指向专用、加密、绝对路径，例如 `/srv/baotuo-vault`。以下**仅限首次全新目录**，任一步报错就停止；已有备份库必须人工确认所有权、旧备份和离线副本，禁止递归改权限。宿主机 UID/GID 10001 需对应容器服务用户（rootless/userns 映射需另行适配）。

```sh
sudo sh -ec 'umask 077; mkdir -m 0700 /srv/baotuo-vault; touch /srv/baotuo-vault/audit.jsonl; chmod 0600 /srv/baotuo-vault/audit.jsonl; chown 10001:10001 /srv/baotuo-vault/audit.jsonl /srv/baotuo-vault'
sudo sh deploy/ops.sh preflight
sudo sh deploy/ops.sh start
sudo sh deploy/ops.sh status
sudo sh deploy/ops.sh admin
```

`preflight` 用有效 Compose 配置检查引擎、目录、审计文件、密钥和 Mock 白名单，不打印秘密。`start` 构建运维镜像并等待 db → app（upgrade head 后启动）→ web 健康。`status` 读取前端首页、经网关的 API 健康响应、Alembic 当前版本；当前源码预期 `0009_news_http_sources`，部署镜像应与其所含迁移 head 一致。备份校验从随包 Alembic 迁移读取唯一 head，避免新增迁移后继续使用旧版固定值；仍拒绝数据库与应用版本不匹配的备份。`admin` 交互创建首个管理员，没有默认密码。所有 Compose 命令必须沿用同一项目名、环境文件和卷；更改项目名可能看见一个空系统。

仅 Nginx 将 8096 映射到宿主回环。建议通过 SSH 隧道在本机访问 `http://localhost:8096/login`；`PUBLIC_BASE_URL` 必须与浏览器 origin 一致，公网使用受信任 TLS 终止代理。不要记录 Cookie、Authorization 或请求体。`/media/` 不对外提供静态文件。日常服务使用日志轮转（每容器 10 MiB × 3），`audit.jsonl` 另行保留，**不要直接截断或替换**；其文件绑定和成功演练历史均参与运维。升级旧版本前先在隔离环境核对卷读写权限、保护历史导出卷和旧备份，再制定生产升级方案，不要直接使用 `down -v`。

## 人工冒烟

登录 → 素材库上传一张测试图片 → 新建本地 Mock 图片任务并预览 → 采纳并关联到已保存版本 → 建平台稿、裁切一张图、手工审核并在本地登记示例链接。不要访问第三方发布后台或配置供应商。登录后查看 `GET /api/v1/maintenance/status`；匿名应为 401，公共 `GET /api/v1/health` 仍可访问。`sudo sh deploy/ops.sh diagnose` 可通过 SSH 查看作业状态、空间、版本与最近巡检。旧数据卷不可写时应停止并核实备份和 UID 映射，不自动修正整个卷。

## 一次配对备份、一次独立恢复

```sh
sudo sh deploy/ops.sh inspect
sudo sh deploy/ops.sh backup
sudo sh deploy/ops.sh list
# ID 取自本次 verified 结果，不要选 .partial 目录
sudo sh deploy/ops.sh verify "$ID"
sudo sh deploy/ops.sh manifest "$ID"
NAME="bt_restore_$(openssl rand -hex 12)"
sudo sh deploy/ops.sh restore "$ID" --database "$NAME" --media "/data/drills/$NAME"
# 核对显示的演练目标、安全边界和剩余空间后，再主动确认
sudo sh deploy/ops.sh restore "$ID" --database "$NAME" --media "/data/drills/$NAME" --confirm
sudo sh deploy/ops.sh retention
```

演练 profile 的数据库主机为 `drill-db`，不发布宿主端口；`drill_pg` 与 `drill_media` 不等于在线卷。`restore` 无 `--confirm` 时仅校验并显示计划；确认后只允许新建命名合规的数据库和同名媒体子目录。失败报告保留在目标的 `recovery-report.json`；成功报告包括恢复时各表数量（作废会话前）、文件数、哈希检查统计和逻辑关联检查。每次重试使用**新的**名称。成功后才考虑由管理员单独批准切换或清理；本工具不切换流量、不销毁数据库、不自动清理演练卷。

保留策略以 UTC 对已验证备份分日/周/月选取代表，默认 7/4/6 个非空时间桶，可由 `BT_KEEP_DAILY/WEEKLY/MONTHLY` 更改。没有成功演练的有效备份时不删；始终保护最新有效包和一个经恢复验证的有效包。先看 `retention`，再对某个明确候选执行 `retention --delete "$ID"`；执行时重验，不批量删，不动异常或使用中的包。删除写审计日志。定期异机复制**已完成的整包**到加密、版本化、禁止覆盖的位置，复制后校验并实际恢复。不要同步 `.partial`、临时明文或密钥；没有自动异地备份。

## 密钥和故障

- `BT_BACKUP_KEY` 保护 dump、素材归档及 manifest 真实性；`APP_SECRET_KEY` 用于验证恢复出的供应商凭据。两者分别离线托管，记录备份 ID/日期与密钥版本的对应，离线测试能取回。不随备份保存 `.env`。轮换后保留与历史包匹配的旧密钥，切换备份密钥后应按密钥世代分别维护库。部署数据库密码不代替以上任何一把密钥。
- 无备份密钥不能验证和恢复；错误键或损坏的包不能跳过校验。有历史供应商密文时，缺少或错用当时的应用主密钥会使演练失败。重置供应商 Key 不能证明历史密文可恢复；没有历史凭据的演练不能证明应用主密钥正确。
- `inventory_failed`：先执行 `inspect` 看缺图、坏图和引用；没有自动删除或修复。`backup_in_use`：等待现有操作结束，不删除锁文件。`partial_exists`、已存在目标或中断：封存原件、查看审计记录、换新 ID 重试。进程被强杀可能只留下 started 和私有临时明文；不要复制出加密卷或手动提升为成功。诊断完成后才由管理员批准针对性清理。
- 数据库健康异常：检查 db、app 健康状态和迁移退出码。备份锁可能推迟素材写入，请在低峰备份；不包含外部直接写卷、外部 DDL、物理热备、WAL 时间点恢复、主机掉电持久性或生产容量保证。参见 [本地验证记录](PHASE8_VERIFICATION.md)。
