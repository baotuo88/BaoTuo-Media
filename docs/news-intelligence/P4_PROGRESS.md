# 新闻正文提取进度

更新时间：2026-12-07，Asia/Shanghai。P4 为部分实现，不能据此宣称新闻中心完整或 Ubuntu 部署已通过。

最新备用引擎增量见 P4_FALLBACK_PROGRESS.md：已加入真实离线 Newspaper4k 中英文后备、版本围栏和逐级尝试记录，使用哈希锁定构建工具处理中文分词源码。下文的主引擎实现/403 与 53 项结果为此前基线；“未安装/未实现后备”是该基线的历史状态，不覆盖最新增量。P4 仍缺真实来源、原生组件与 Linux 验收。

## 实现范围

复用已有 news_contents 和 background_jobs；没有新增表、迁移、数据库服务或 Docker 服务。源码 Alembic head 仍为 0009_news_http_sources。新增操作仅对已登录管理员开放，所有写操作继续检查 Origin 和 CSRF。

新闻资讯页的「正文与提取」打开该新闻的正文状态、授权表单及最近任务。管理员须逐项确认内部采集和保存权限，填写公开 HTTPS 授权依据、说明和 1–30 天保存期限。创建来源时的条款审核不自动授权新闻全文保存。授权只记录管理员的确认，不代表系统核实了法律权利；没有授权时保留标题、摘要和原文链接。

任务按 request_id 幂等入库到既有 PostgreSQL 队列，不阻塞 RSS/热榜采集；同条新闻不能重复排队，全队列最多 16 项、跨应用副本至多一个提取任务运行。源码没有预置获准来源、新闻示例或自动创建全文任务。

1. 已获权限的任务重新取得 RSS/Atom，按来源内 native ID 或规范 URL 找到相应条目，只读取 content:encoded / 内嵌 Atom content 的纯文本。常规 RSS 采集默认不读取全文；Atom content src 不触发第二次下载。
2. 没有内嵌全文时，先经 SafeNewsFetcher 检查该原文地址的 robots.txt，再抓取 HTML。每一跳原文重定向都重新检查目标站规则和 DNS/IP/peer，禁止自动跟随至未审查目标。
3. Trafilatura 2.4.0 在单独的 Python 子进程解析已获取字节，不调用其下载接口、不执行脚本、不请求图片或其他子资源。不自动启用 Newspaper4k 或浏览器后备引擎；未实现的引擎不伪装成功。
4. 成功保存纯文本、SHA-256、字数/字节数、实际引擎/版本、提取时间与到期时间。失败只记录安全代码，保留原新闻、收藏和来源关联；已有未到期正文不因重提取失败被删除。

后台任务保存确认人 ID、授权时间/依据/说明、pipeline 和 Trafilatura 版本、最近尝试时间、次数和错误代码。版本或来源配置改变后旧任务取消。运行中每秒复查任务所有权、授权期限和来源配置，撤回或变更时取消正在进行的请求/解析；数据库锁、attempt/locked_at 租约令牌与落库复查阻止旧消费者覆盖新结果。可安全重试的 GET 故障最多三次；重新手动提取必须再次明确确认授权。

## 安全与留存

- 共用既有 SafeNewsFetcher：逐跳 DNS/IP 固定、TLS/SNI、实际 peer 校验、匿名请求、禁环境代理/凭据、标准端口、最多 2 MiB、连接/读取超时及压缩拒绝。新增 follow_redirects=False 不放宽任何目标校验。
- robots 明确禁止、拒绝访问、无法确认规则、超出支持范围的站点频率策略时停止正文请求；robots 不存在（404/410）仍须有管理员记录的采集保存权限。robots 重定向保守拒绝，原文最多三跳。
- 密码表单、常见验证码/登录墙/付费墙标记和 JSON-LD isAccessibleForFree=false 会拒绝解析。覆盖 UTF-16/32 BOM；检测是保守启发式，不保证识别所有站点访问墙，不授予绕过权限。站点限制仍需来源审核。
- HTML 最多 50,000 起始元素、正文 80–100,000 字且最多 400,000 UTF-8 字节。单个解析子进程最多 20 秒，整个任务 90 秒。取消和超时会终止并回收子进程，不留下无法停止的解析线程。
- 子进程不继承数据库、AI Key、Cookie 或代理环境；Python 审计钩子拒绝 socket connect/DNS/bind/sendto。Linux 另设置 512 MiB 地址空间和 10 秒 CPU 上限。审计钩子不是 OS 出站隔离，Linux 限制尚未实机验证；最终容器/宿主仍应验证网络出口与资源预算。
- 正文只由管理员私有接口返回，Cache-Control: no-store，不提供公开全文分发接口。到期后读接口立即隐藏正文；运行中的后台最多每 30 秒检查，直接在数据库分批清除正文、哈希及字数，每批最多 100 条，不把积压全文加载到 API 进程。任务闲置/DB 失联期间实际清理会延后，但读接口不返回到期文本。
- 「清除正文并撤回授权」取消该新闻活动提取任务并清除已存文本；迟到请求不能写回。该操作不删除原新闻或成功/失败任务历史。历史加密备份按既有保留策略处理，不能把当前库清除声称为所有备份全文已删除。

## 已实现 API

均在 /api/v1/news 下，完整契约见 api/openapi.yaml。

| API | 行为 |
|---|---|
| GET /items/{item_id}/content | 正文状态与未到期的私有正文；无记录时明确 not_requested |
| POST /items/{item_id}/extract | 显式授权参数和 request_id，返回 202 和真实队列状态 |
| DELETE /items/{item_id}/content | 撤销活动任务并清除正文，204；保留原新闻 |
| GET /content-jobs?item_id=&page=&page_size= | 分页提取任务、授权/版本/尝试时间与安全错误 |
| GET /content-jobs/{job_id} | 单项提取任务；不暴露其他 job_type |

## 依赖审查

官方 PyPI 精确版本元数据和 Windows wheel 已下载核 SHA-256；13 个包（含原已存在的 certifi）的精确版本 OSV querybatch 实际返回 13 个空结果。表示该查询时点数据库未报告匹配漏洞，不能解释为无漏洞。记录见 TRAFILATURA_DEPENDENCIES.json，完整运行依赖已追加到 backend/requirements.txt 的哈希锁；既有锁定版本没有升级。pip --require-hashes 安装与 pip check 已通过。

Trafilatura Apache-2.0；urllib3/charset-normalizer/pytz/tzlocal MIT；courlan/htmldate/tzdata Apache-2.0；dateparser/lxml/python-dateutil BSD-3-Clause；regex Apache-2.0 AND CNRI-Python；既有 certifi MPL-2.0。保留安装包中的完整 LICENSE/NOTICE。lxml wheel 内嵌的原生库和许可例外不能只按 Python 包 BSD 标签概括，详见 LICENSE_AUDIT.md 的本轮增量。没有复制或修改上游代码。

未安装 Newspaper4k、Crawl4AI、RSSHub 或 daily-hot-api。后备引擎仍需完成实际依赖/网络调用链审核后再加入；不得因为主引擎测试通过而声称已实现完整多引擎链。

## 测试记录与剩余门槛

新增 test_news_extraction.py 和 test_news_content_jobs.py。真实离线 Trafilatura 子进程与隔离 PostgreSQL 的首轮为 4 failed / 92 passed（同时含相关既有测试）：当前版本拒绝旧 max_tree_size 参数，导致实际提取失败。改为官方 config 方式后，两个新增文件复测 23 passed（26.98 秒）。后续 API 检查发现授权地址缺少公共地址校验、手动重定向响应未透出 Location，均已修复；最终结果以文末完整回归为准。

新闻浏览器用例扩展为授权表单 → 排队 → RSS 内嵌全文落库 → 实际显示 → 窄屏 → 撤回清除。运行真实 Chrome、临时应用和 PostgreSQL；输入的 RSS/网页/授权明确是隔离测试 fixture，不能写成真实公共来源验收。

API/SSRF/Chrome 定向复测 29 passed（22.66 秒），覆盖授权依据公共地址检查、写接口 CSRF、手动逐跳响应、正文任务查询和窄屏正文/撤回流程；390px 正文截图已实际查看。该次结果还不是后续运行中权限监听变更后的完整回归，最终以以下最终记录为准。

仍待：真实获准文章/RSS HTTP 验收、Newspaper4k 补充引擎审查/集成、按需动态页面出口隔离、Linux 资源上限和实际部署验证。P5 AI/事件/日报/选题及 P7 创作关联仍未实现。没有生产全文采集或任何平台接入。

## 最终验证记录（2026-12-07）

| 类别 | 实际结果 | 证据边界 |
|---|---|---|
| 完整后端/迁移/恢复/浏览器回归 | 403 passed，0 failed，0 skipped，608.32 秒，exit 0 | 隔离 PostgreSQL 16.16、本机 Chrome，含七项浏览器测试；正文实际运行 Trafilatura 子进程，新闻/上游/Provider 输入受控，不是公网或收费调用 |
| 最后正文/权限/SSRF 专项复测 | 53 passed，0 failed，0 skipped，43.24 秒，exit 0 | test_news_content_jobs.py、test_news_extraction.py、test_news_fetch.py；包含运行中撤回及新加入的 101 条过期正文分批清理，等待清理的正文立即不可读 |
| 前端构建 | 通过 | TypeScript + Vite，含正文界面；390px 截图已查看，实际 Chrome 授权/提取/阅读/清除通过 |
| 依赖安装 | 通过 | 开发环境 pip install --require-hashes --only-binary=:all:；pip check 无不一致；仅证明当前 Windows 环境 |
| 官方 PyPI / OSV | 13 个精确版本的元数据/wheel 哈希/许可记录；13 个版本查询均无匹配结果 | TRAFILATURA_DEPENDENCIES.json；不包含 lxml 内嵌原生库完整漏洞检查，也不是最终 Linux 镜像 SBOM |
| 部署工具 | 17 passed | 既有离线配置/打包测试，没有启动 Compose |
| 交付目录 | 275 candidate files，0 findings；git diff --check 通过 | 当前工作树规则检查，不是 Git 历史或完整漏洞审计 |
| OpenAPI | 与运行时实现一致 | 认证/CSRF及新增正文接口契约检查通过 |

完整回归开始后，末轮补入了「在 PostgreSQL 内每批最多 100 条清理、不加载积压全文」以及一个边界用例；该最终修改由上述 53 项专项复测覆盖，新增边界用例不包含在先前采集的 403 项中。两次运行有重叠，不相加冒充独立用例总数；最终修改后没有重复运行全套。

本轮没有生产数据库操作、生产服务部署、外部新闻源采集、收费 Provider 调用、提交或推送。没有用户提供或预置的获准来源；各平台仍按未接入显示。下一阶段需先关闭上述 P4 真实来源/后备引擎/原生依赖与 Linux 验收门槛，再按计划补 P5/P7 与对应界面。
