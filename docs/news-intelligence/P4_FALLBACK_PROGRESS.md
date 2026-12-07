# 正文备用引擎与可复核构建

本增量继续 P4，不代表新闻中心已完整，也不关闭真实来源、原生库安全或 Ubuntu/Docker 门槛。阶段总状态仍见 IMPLEMENTATION_PLAN.md。

## 本次实现

沿用原有 FastAPI、news_contents、background_jobs、管理员认证/CSRF、来源验证、正文授权/到期/撤回和 SafeNewsFetcher。不新增迁移、生产来源、新闻数据或 Docker 服务，Alembic head 仍为 0009_news_http_sources。

正文顺序现为：明确获准的 RSS 内嵌全文 → Trafilatura 2.4.0 → Newspaper4k 0.9.6.1。后两级使用相同的已安全取得、受大小与访问墙筛查的 HTML；备用引擎不重新请求网页。每级独立 Python 子进程，整条解析链共享 20 秒预算，取消/超时后终止并回收子进程。单个正文任务仍限 90 秒，跨副本全局提取并发仍为 1。

Newspaper4k 只调用经官方 wheel 审查的 fulltext，不使用 Article.parse/download、Source、图片/元数据/订阅下载或 NLP。英文直接解析；中文按 HTML lang 或可见汉字比例识别后调用官方中文模式与 Jieba 0.42.1。分词只在子进程执行，字典缓存使用该子进程独立临时目录；不把文章正文写入缓存。没有安装 cloudflare/all/nlp extras，未运行 NLTK、Crawl4AI 或浏览器。

主引擎正常返回时不启动备用。没有有效正文或普通解析失败才切换；超时、取消、网络/订阅接口拒绝、协议错误、robots/访问墙或安全抓取失败均停止。两级均失败仍保留原新闻、收藏、摘要、原文链接及此前未到期正文。

## 任务、版本与展示

任务升级为 baotuo.extract.v2，固定两种引擎和中文分词库版本。排队、执行期间及提交前复查；旧 v1 或版本不匹配的未完成任务会明确取消为 news_extractor_changed，需要管理员重新确认授权后创建任务，不静默改变旧任务的执行语义。历史成功任务与已有未到期正文仍可读取。

每次实际尝试保留 engine/version/UTC attempted_at/status/safe_error_code/job_attempt，最多 3 次任务、每次 2 级，故历史上限为 6 条。成功和失败记录都随对应任务事务保存；迟到消费者不能追加或覆盖结果。不记录原始 HTML、解析器 traceback 或额外凭据。

既有 content-jobs API 增加 pipeline_version、newspaper4k_version、extraction_attempts；旧任务通过可空/空数组兼容。正文面板展示实际尝试，不把排队显示为已取得正文。OpenAPI 随实现更新，无新编辑器或发布流程。

## 安全边界与已知限制

1. 原文下载仍全部经过 SafeNewsFetcher 的 DNS/IP/peer/TLS、逐跳 robots、访问墙筛查和限额；备用只读取 bytes。Python 审计钩子拒绝 DNS、connect、sendto/sendmsg、bind 和启动后续进程。连接/DNS/子进程等尝试即使被库捕获，也使本次解析失败，禁止切换掩盖安全拒绝。
2. urllib3 导入会探测 IPv6 本地绑定。该 bind 仍被拒绝，但已处理的能力探测不会被误认作成功联网或使正常导入失败。
3. Newspaper4k 的必选传递依赖含 feedparser 6.0.14；官方 sanitizer PR #620 在本次查询时仍 open。项目 RSS 采集继续使用自有受限 bytes parser，不使用该依赖。正文子进程在导入 Newspaper4k 前将 feedparser.parse 替换为明确拒绝，并禁止其联网；不将 feedparser 版本级 OSV 空结果解释为该已知问题修复。禁止在其他业务中启用此解析器，任何将来调用路径变化须重新审查。
4. 审计钩子不是原生代码的 OS 网络隔离。原有 Linux 512 MiB 地址空间/10 秒 CPU 限制保留，但未在 Ubuntu 或 ARM64 实机验证。lxml、Brotli、frostwork 等原生组件与最终镜像须另查实际 SBOM、补丁和许可义务。
5. 未执行真实公共文章、平台采集或收费 AI；没有可用来源就保持空态和未接入。没有把本地合成输入称为真实新闻验收。

## 依赖与构建

官方 PyPI 元数据、逐项下载文件 SHA-256、LICENSE/NOTICE 列表、许可证摘录及 OSV 结果见 NEWSPAPER4K_DEPENDENCIES.json；主包离线入口审查和 wheel 哈希见 NEWSPAPER4K_REVIEW.json。没有复制或修改上游实现。

Newspaper4k 要求 python-dateutil <3；原先正文链锁为 4.0.0。本次经实际依赖解析，调整为 2.9.0.post0，满足 htmldate/dateparser；其他既有包版本未升级。该变更按完整回归验证，不能假设主要版本调整无风险。

新增运行包及锁见 backend/requirements.txt。Jieba 官方仅发布源码包，已下载并检查 setup.py，为纯 Python 构建、没有扩展编译或额外 runtime requirements。源码包 SHA-256 055ca12f62674fafed09427f176506079bc135638a14e23e25be909131928db2，固定构建工具 setuptools 84.2.1、wheel 0.48.0、packaging 26.4，同样有官方 wheel 哈希/许可与版本级 OSV 查询。Windows 开发虚拟环境实际以哈希校验、关闭构建隔离完成安装，pip check 通过。

源码开发先安装 backend/requirements-build.txt，再以 --no-build-isolation --require-hashes 安装 backend/requirements.txt。Dockerfile 新增的只是构建阶段 python-dependencies，不是 Compose 服务；runtime 只复制 /opt/baotuo-python 前缀下的运行依赖，构建工具及其 vendored 组件不复制到应用镜像。CI 同步安装顺序。该 Docker 方案尚未实际运行，不能列作 Docker 通过。

Jieba 源码包/本机构建 wheel 缺少独立 LICENSE，已从 v0.42.1 对应提交 1e20c89b66f56c9301b0feed211733ffaa1bd72a 读取 MIT 原文，验证 Git blob/SHA-256，保存在 deploy/licenses/jieba-0.42.1.LICENSE；镜像明确复制到 /usr/local/share/licenses/jieba-0.42.1/LICENSE。其他完整许可保留在安装包中。详见 LICENSE_AUDIT.md。

## 验证

专项实测：72 passed，0 failed，0 skipped，58.74 秒；文件为 test_news_extraction.py、test_news_extraction_fallback.py、test_news_content_jobs.py、test_news_fetch.py。真实运行两个提取子进程与隔离 PostgreSQL 16.16；输入和 HTTP 返回为受控 fixture。覆盖中英文、主备切换、两级均失败、拒绝额外连接/DNS/子进程、取消回收、共享超时、队列版本变化、尝试落库和保留此前正文。主引擎失败切换用例显式注入受控失败，再实际运行 Newspaper4k；这不是某个公网网页触发降级的验收证据。

前端 TypeScript/Vite 构建通过；最终部署/审查工具 20 项通过（含新增的三项依赖锁覆盖测试）。完整后端/Chrome 回归已通过：423 passed，0 failed，0 skipped，642.92 秒。包含实际隔离 PostgreSQL 16.16、迁移/备份恢复和七项浏览器测试；受控来源/Provider 输入，未调用公网新闻或收费模型。72 项专项与全量有重叠，不相加计为独立用例。

尚待：获准真实页面/来源、Linux 镜像构建与原生组件安全/许可、中文分词资源预算、OS 出口隔离、长期任务恢复；动态网页按需另审。P5 AI/事件/日报/选题及 P7 创作关联仍未实现，P8 部署验收没有完成。


## 发布工具的审查覆盖修正

发现原 check_advisories.py 只读取 requirements-test.txt，会漏掉本次仅在运行锁中的正文依赖。现改为合并 requirements.txt、requirements-test.txt、requirements-build.txt，规范化包名；版本冲突或缺锁立即报错，不把漏扫当成无漏洞。新增离线覆盖/冲突/缺锁测试。这里只验证扫描输入覆盖；没有本地 advisory-database 快照的整库扫描结果，官方 OSV 结果与原生/内嵌组件的未覆盖边界仍分别记录。


最终收尾：交付工作树扫描 283 candidate files / 0 findings，git diff --check 通过（只有既有 CRLF 提示）；运行时 OpenAPI 与文件一致，独立 Jieba LICENSE 哈希及 32+3 项 OSV 记录一致性通过。完整回归后仅调整 Docker 构建边界、依赖审查工具及文档；后端/前端业务代码未再变动。新增依赖下载位于 Git 忽略的 tmp，Docker context 也显式排除 tmp/temp。没有 Docker 引擎实测、生产迁移、外部新闻源、付费 Provider 调用、提交或推送。
