# Windows 最终测试记录 · 2026-12-03

本机 Windows x64，25H2，build 26200.9711；Python 3.12.16、Node 22.17.1、npm 10.9.2、Chrome 158.0.8127.37、Playwright 1.65.2、PostgreSQL 客户端/测试集群 16.16、独立 Compose 2.39.4。React/React DOM 19.2.9、TypeScript 5.9.3、Vite 7.3.8；FastAPI 0.165.0、Pydantic 2.14.4、SQLAlchemy 2.1.9、asyncpg 0.32.0、Alembic 1.20.1、cryptography 50.0.2、Pillow 13.0.0、pytest 9.2.0。版本来自已安装工具和包，不是推荐最新版。

## 实际执行

- `npm.cmd ls --depth=0`、`npm.cmd run build`（frontend）：TypeScript 无错误；1943 模块转换成功，生产 JS 458.34 kB（gzip 141.45 kB），CSS 5.05 kB。Chrome 加载的是此次的生产产物。
- `backend\.venv\Scripts\python.exe -m pip check`：No broken requirements found。`python -m alembic heads`（backend 的 venv）只有 `0007_operations`。
- 两次均从项目根运行下述 PowerShell 命令；每次创建全新 `.test-runs/<随机目录>`。PG 使用 initdb 新集群、回环随机端口及随机密码；Chrome 和素材不指向用户配置或业务卷。JUnit、测试数据与缓存不提交。

```powershell
$env:PG16_BIN = "$env:TEMP\baotuo-phase1-pg16.16\pgsql\bin" # 本机已有 PG16 工具；其他机器填实际位置
$env:BT_TEST_CHROME = 'C:\Program Files\Google\Chrome\Application\chrome.exe'
$run = Join-Path (Resolve-Path .) ('.test-runs\'+[guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $run | Out-Null
$env:TEMP = $run
$env:TMP = $run
$env:AI_ALLOWED_BASE_URLS = ''
backend\.venv\Scripts\python.exe -m pytest -q --require-postgres --basetemp "$run\pg-test" --junitxml "$run\summary.xml" --tb=short --show-capture=no backend/tests
```

首轮 **60/60，177.09 秒**。在此基础上新增备份密钥独立性测试、扩展 Chrome 断言，最终 **61/61，177.86 秒**；两轮均 0 失败、0 跳过。两轮不相加。唯一非零审查项是候选文件扫描命中模板用户名和密码占位文本，已改为空后复验。浏览器依赖为独立测试工具，不属于运行时 Python 哈希锁。

| 测试模块 | 最终通过 | 失败 | 跳过 |
|---|---:|---:|---:|
| API/契约 | 8 | 0 | 0 |
| PostgreSQL/迁移 | 8 | 0 | 0 |
| 管理员认证 | 8 | 0 | 0 |
| Provider/单次验收工具（Mock） | 10 | 0 | 0 |
| 内容创作 | 5 | 0 | 0 |
| 图片与素材 | 4 | 0 | 0 |
| 平台稿 | 6 | 0 | 0 |
| 审核、发布与指标 | 6 | 0 | 0 |
| 备份恢复 | 5 | 0 | 0 |
| Chrome 端到端 | 1 | 0 | 0 |
| **合计** | **61** | **0** | **0** |

数据库测试：从空库升级、重复 upgrade head、alembic check、ORM 和实际 catalog 逐项比对、旧数据升级、外键删除策略、回退后重新建库升级。配对恢复验证所有业务表计数和 4 个文件哈希，并检查文章和平台稿历史、审核、发布修订和人工指标。无业务迁移。

Chrome：真实无头浏览器通过本地应用服务操作生产前端，不经容器。包括错误/正确登录、刷新与 CSRF、退出/过期后的 401；标题、选题创文、Mock 正文不采纳不覆盖；手工编辑、自动保存失败与本地恢复、恢复历史正文；生成/解码图片、采纳、封面关联、解除后历史引用拒删；微信公众号从固定图片版本建稿并预览，小红书独立编辑、96×64 裁切和预览、ZIP 导出；退回修改、复审、发布的三项确认、查看登记绑定的正文、人工指标。最后复查源文章未改变。管理员初始化使用服务端初始化函数，交互 CLI 另有隔离测试；没有网页注册入口。前端交互在该 Chrome 测试覆盖，未宣称存在独立组件单测套件。

部署静态检查：使用 `docker-compose-windows-x86_64.exe -p baotuo-rc-test --env-file deploy/.env.example -f deploy/docker-compose.yml --profile ops --profile drill config --format json` 解析有效配置，并用 `config --services` 核对默认三服务。断言唯一本地监听、数据库/后端不映射、命名卷前缀、无固定容器名。没有执行 Docker 构建、容器健康探测、Ubuntu、生产压测或真实供应商调用。
