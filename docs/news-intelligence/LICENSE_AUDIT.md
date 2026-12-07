# 新闻采集候选项目 · 许可证与安全审查

2026-12-08 增量说明：新闻 AI/事件/选题与创作关联代码没有新增第三方包或复制上游实现。继续复用当前依赖锁、既有 Provider adapter、React 和 PostgreSQL。此前记录的原生 libxml/libxslt、最终镜像 SBOM/漏洞及分发核验门槛并未因此关闭。最新开发/测试范围见 P5_P7_PROGRESS.md。

最新增量说明（2026-12-07）：HTTP 配置/新闻管理页完成后，官方 PyPI 与 OSV 网络只读查询恢复可用，现已核对并安装开发环境中的 Trafilatura 2.4.0 最小依赖链；精确版本、wheel 哈希、许可证文件和 OSV 返回存于 TRAFILATURA_DEPENDENCIES.json，本轮结论见文末「正文主引擎增量」。以下原 P0/P3 台账中其他项目的版本、Commit、CVE 和修复状态**未在本轮重新核验**，不能视为当前完整依赖或漏洞扫描结果。没有因此认定任何新闻源或平台已可用。

审查时点：2026-12-07（Asia/Shanghai）。这是 P0/P3 对候选上游的台账，不是集成批准、律师意见、pip/npm 完整依赖 SBOM 或漏洞扫描证明。未将候选库安装/复制到 BaoTuo、未调用项目源、未使用其演示数据。版本是审查当时可查的候选，不可未经二次复核直接落到生产 lock。

本次最新备用增量：Newspaper4k/Jieba 已完成官方精确版本/依赖文件审查并在 Windows 项目虚拟环境安装；覆盖下表和历史增量中相应“未安装”状态。feedparser 作为必选传递依赖被安装，但 RSS 采集不使用它，正文子进程明确禁用 parse；上游 PR #620 本次仍 open，不能宣称其修复。详情见文末“正文备用增量”及 P4_FALLBACK_PROGRESS.md。

## 候选台账

| 项目与仓库 | 本次核对版本/commit | 上游许可证 | 依赖/供应链核验 | 安全信息/风险 | 修改与本地验证 |
|---|---|---|---|---|---|
| [feedparser](https://github.com/kurtmckee/feedparser)；[PyPI 6.0.14](https://pypi.org/project/feedparser/6.0.14/) | 6.0.14；官方 signed release commit 短 hash 14425f6；2026-07-30 | BSD-2-Clause（PyPI + pyproject） | 声明 runtime feedparser-sgmllib >=2,<3（PSF-2.0）及 requests >=2.20；必须单独审实际 hash lock 与 requests 子依赖许可证/CVE。该版 PyPI 文件显示无 provenance；保留 PyPI SHA256/verified tag 供 pin。 | **本轮不采用。** 上游 issue [#619](https://github.com/kurtmckee/feedparser/issues/619) 报告 feedparser ≤6.0.14 的 HTML sanitizer SVG URI 绕过，并注明 CVE assignment 尚待处理；修复 PR [#620](https://github.com/kurtmckee/feedparser/pull/620) 在 2026-12-07 复核时仍为 open。服务器若把输出直接作为 HTML 呈现风险最高；本项目只保存纯文本，但在上游修复发布、完整依赖 lock 与安全复核前仍不增加这项不必要依赖。另有上游 sanitizer ReDoS 讨论 [#610](https://github.com/kurtmckee/feedparser/issues/610)。传 URL 给 parser 可能触发内置网络 I/O/SSRF，因此无论是否将来采用都只传已安全获取的受限 bytes。 | 未安装/运行；未复制上游代码。P3 当前用 Python 标准库实现限深/限节点 RSS 2.0、RDF、Atom bytes parser，拒绝 DTD/entity、只保留短纯文本摘要；有本地 fixture 测试，**不等于完整 feedparser 兼容或真实 HTTP 验收**。上游修复稳定发布后重新评估。 |
| [Trafilatura](https://github.com/adbar/trafilatura)；[PyPI 2.4.0](https://pypi.org/project/trafilatura/2.4.0/) | 2.4.0；PyPI latest at audit; 2026-11-23。2.4.0 的 PyPI 发布源/tag commit 必须在选用前进一步核对 | Apache-2.0 | 2.4.0 direct runtime requires certifi、charset_normalizer、courlan、htmldate、lxml、urllib3。可选 all/eval/docs/dev 会引入更多组件，第一版不加 extras。PyPI 2.4.0 发布文件显示无 provenance；经 Python 全 lock + license/SBOM 扫描审实际 transitive/license before release。 | 不要用库自身 fetch_url/URL downloader 绕过 safe-fetch policy；限制进程内存、并发、输入和解析时间。未完成完整 advisory/CVE 依赖扫描。 | 候选仅从抓取到的 HTML bytes 调用 extract；不调用网络接口，不提取/下载 img target。未安装、未对真实新闻网页测试、无安全/CVE 扫描、无复制/修改。 |
| [newspaper4k](https://github.com/AndyTheFactory/newspaper4k)；[PyPI 0.9.6.1](https://pypi.org/project/newspaper4k/0.9.6.1/)；[security patch](https://github.com/AndyTheFactory/newspaper4k/commit/eec5fab21897c14667c98f5ba1831ebd3a692dd4) | 0.9.6.1；2026-11-01 | MIT（PyPI 上游元信息） | Runtime: beautifulsoup4、brotli、feedparser、lxml、pillow、python-dateutil、PyYAML、requests、tldextract、typing-extensions、w3lib；源码/解析每个 transitive license/security 前不得锁定。不要启用 cloudflare/cloudscraper extra（会试图处理被 Cloudflare 保护的站点，与本项目不得绕过访问控制的要求冲突）。 | [CVE-2026-120416 record](https://nvd.nist.gov/vuln/detail/CVE-2026-120416)：0.9.6 及更早版本解析时会按页面 img/og:image 发请求，可能 SSRF 至 localhost/private/metadata。0.9.6.1 的 patch 修复请求/图片 URL 与逐跳 redirect 校验，加入 allow_private_hosts=False 默认选项。上游也指出 DNS rebinding 需要网络出口防护。项目仍统一 safe-fetch，不启用 private-host 放行，并验证配置 fetch_images=False 确实禁止解析器进行 image 请求。 | 未安装或发出请求；无本地测试。无代码复制/修改。仅作 Trafilatura 失败时的可选 extractor；传入预获取 HTML 并禁用所有库内 download/二次请求，review 调用链后再启用。 |
| [Crawl4AI](https://github.com/unclecode/crawl4ai)；[v0.9.6 release](https://github.com/unclecode/crawl4ai/releases/tag/v0.9.6)；[CHANGELOG](https://github.com/unclecode/crawl4ai/blob/main/CHANGELOG.md)；[LICENSE](https://github.com/unclecode/crawl4ai/blob/main/LICENSE) | v0.9.6；release commit 短 hash 7fc14a5；GitHub release date 2026-11-20 | GitHub LICENSE 为 Apache-2.0，**另带额外 Attribution Requirement**：公开使用/分发/产品发布要突出署名。须法律/产品审查如何在本产品页面/README/镜像 NOTICE 满足。不能只当标准 Apache-2.0 而忽略该附加条款。 | 浏览器/Chromium 与 JavaScript/CSS browser stack 增加运行镜像、系统库、安全补丁、Playwright/driver、SBOM 和高内存控制；逐版本完整 runtime/dev/browser image 依赖 license，审 final pinned image digest 与上游 NOTICE。尚未解析 PyPI wheel 与 Docker image 是否完全对应。 | v0.9.6 changelog 列出 11 项协调披露修复，**其中 9 项针对自带 Docker server，只在部署该 server 时适用，另 2 项针对库**。涉及 Docker server 未逐跳受控 SSRF、共享 browser context/cookies、ReDoS/请求大小/内存耗尽；库还修复 sitemap 深度/压缩炸弹，以及高危 CVE-2026-111497（Brotli/Playwright/Node dependency floors）。0.9.6 提高 brotli/playwright/patchright 最低版本。更早 0.9.4/0.9.5 也修补 browser-server SSRF/IPv6/DNS/request-input 相关问题。将部署形态对应的 affected range、实际解析版本和更新后的 advisory 对齐；此版本不代替 P0 自有 egress/peer-ip controls。Chromium、页面 JS、robots、PDF 的子请求仍是安全边界。 | 不装、不启镜像、不打任何动态网站；未测容器内存、隔离、real HTTP 或 advisory scan。建议仅遇到确实需 JavaScript 且有授权页面时另案讨论；默认 P4 不启用，不加生产服务。 |
| [daily-hot-api](https://github.com/HelTi/daily-hot-api)；[v0.4.0 release](https://github.com/HelTi/daily-hot-api/releases/tag/v0.4.0)；[LICENSE](https://github.com/HelTi/daily-hot-api/blob/main/LICENSE) | v0.4.0，commit 短 hash c426b0a，verified signature；2026-12-01 | MIT（仓库 LICENSE；版权 longqian） | Node 服务/npx/npm 组件和自带管理端不是 BaoTuo 的 Python 库。其多功能版本的运行配置与 CI 明确涉及 MongoDB，并有 Redis 配置路径；完整依赖树、npm lock/license/SBOM/CVE 及公开 API auth contract 仍须自供的 pinned artifact 审核。使用 HTTP endpoint 而非拉包并不代表 endpoint 数据/运营免费或许可开放。 | 第三方 provider 页面列出/实现采集，不证明 9 个平台今天可用、数据公开授权、长期稳定或允许二次分发；source change/rate limit/地区/反自动访问措施需逐平台核实。上游发布的 53 suites/549 unit 与 13 e2e 是上游自测，不是 BaoTuo 实测。 | 未安装/部署/访问服务，不采其榜单、不复制任何 source/parser/schema/UI。若后续采用只考虑指向**外部独立维护的 HTTPS API**之可选 adapter；固定 URL allowlist、TLS、超时/限额、安全认证、data terms。因本项目无 MongoDB/Redis，P0 建议不把该完整项目塞入 Compose；优先自行实现经实际核验的最小 adapter/authorized APIs。 |
| [RSSHub](https://github.com/DIYgod/RSSHub)；[LICENSE](https://github.com/DIYgod/RSSHub/blob/master/LICENSE)；[npm release](https://www.npmjs.com/package/rsshub)；[security advisories](https://github.com/DIYgod/RSSHub/security/advisories) | 当前可查 npm 版本 v2026.12.5-8821.g9eb89b9（2026-12-06 查询）；release version 中的短 commit 是 g9eb89b9。确切 full SHA/镜像 digest 尚未固定 | AGPL-3.0 | Node service/routes/lock/SBOM/完整 final image 均未审，因而不能宣告完整依赖合规。若单独运营对用户提供服务，也应先请法务确认条款和分发/源码义务；“独立服务”本身不免除责任。 | 官方列出 7 个历史 advisories：[CVE-2023-22493 SSRF](https://github.com/DIYgod/RSSHub/security/advisories/GHSA-64wp-jh9p-5cg2)（fixed a66cbcf）、[CVE-2024-27927 路由 SSRF](https://github.com/DIYgod/RSSHub/security/advisories/GHSA-3p3p-cgj7-vgw3)（affected &lt;1.0.0-master.a429472）、[CVE-2024-27926 media-proxy XSS](https://github.com/DIYgod/RSSHub/security/advisories/GHSA-2wqw-hr4f-xrhh)（fixed 4d3e5d7）、[CVE-2024-47179 CI artifact poisoning](https://github.com/DIYgod/RSSHub/security/advisories/GHSA-9mqc-fm24-h8cw)（fixed 64e00e7）、URL parameter XSS GHSA-32gr-4cq6-5w5q、DoS GHSA-jvxx-v45p-v5vf、code injection GHSA-pgjj-866w-fc5c. Current published build date is newer than historical fixes, but full commit ancestry and transitive dependency results were not verified. Pin/inspect exact source SHA and final image before adoption. | 不复制、不集成、不构建/测试、不增加 Compose service。只有已确定 route 权限、审好 AGPL、核准 pinned release 后才另行提议；当前优先使用直接获准 RSS 源。 |

### P2 复核增量（2026-12-06）

重新查看 [HelTi/daily-hot-api 主分支 package.json](https://github.com/HelTi/daily-hot-api/blob/main/package.json) 与仓库 [LICENSE](https://github.com/HelTi/daily-hot-api/blob/main/LICENSE)：package manifest 将包标为 private/UNLICENSED，而仓库另有 MIT LICENSE 文件，二者对包/服务的授权范围存在需要上游澄清的差异。当前没有锁定/部署该代码，没有 npm 依赖树、镜像 SBOM/CVE 扫描或本地 HTTP 服务验证；不能把 README 的支持平台清单视为 BaoTuo 的真实接入证据。P2 暂不复制/打包该实现，也不增加 Node/MongoDB/Redis 服务；仅把“由独立服务提供的 HTTPS API”保留为待评估的可选边界，需先明确许可与服务数据条款、固定接口及安全出口策略。

注：上述 version/release 信息是审查时查询得到的公开台账；GitHub 短 commit 标识用于说明当时所看发布点，不等于项目 lock。release/tag、项目安全页、PyPI 状态都会变化；真正引入前重新核当前日期的最新稳定版、verified tag 完整 SHA、PyPI file hash/provenance、软件及 OS/SBOM 依赖树、许可证/CVE 并在应提供的 THIRD_PARTY_NOTICES 中保存证据。

## 来源版权、条款与适用边界

软件许可证解决上游软件使用条件，不授予新浪、抖音、知乎、百度、B 站、头条、小红书、快手、贴吧或 RSS 出版商的访问/内容复制权。通过公网可见不等于准许自动抓取、全文保存、热度分发或公开转载。项目必须单独记录来源官方 API/RSS/网页条款、授权路径、使用限制/频率和处理/留存允许范围；遇登录/验证码/付费墙/明确禁止即停止访问，不模拟身份或绕过访问限制。新闻默认存展示所需的标题/日期/作者/摘要/热榜观察、出处链接及限定期限的私有采集正文，不能提供未获授权的全文公共分发。具体法规和目标平台使用权问题在引入每个平台时另行核对并必要时寻求法律意见。

## 依赖树/SBOM 与漏洞复核闸门

P0 未安装这些库，所以**没有**实际依赖锁/许可证或漏洞审计结果。已有 backend/requirements.txt 是精确 hash lock；任何新 Python 直接依赖必须以小范围引入、完整 transitive pins/hash 更新，并检查仓库现有 pip advisory/licence/SBOM release scan。若加 Node/浏览器项目，同样核完整 npm lock 和 Linux 最终 image SBOM，不把直接 MIT/Apache 声明误当全依赖许可。

合并前列出包 name/version/source ref/SHA-256/provenance/runtime & dev 分离/SPDX for transitive licenses/upstream SECURITY advisories/漏洞修复最低版本/Linux native/browser resources/NOTICE。扫描时间和数据库日期、例外及 mitigations 逐项归档。安全 advisory 查询和标准 CVE 扫描不是同一事；无告警不等于无漏洞。依赖版本固定为可 review 的 tag/commit/hash，no latest/tag drift。增加第三方 notice 和 release license manifest；新镜像 CI 重扫。

## 当下结论

P3 暂不加入 feedparser：上游安全修复未发布且本项目只需受限的 RSS 2.0/RDF/Atom 字段。Trafilatura 和受约束的 newspaper4k 仍为 P4 候选，须先锁依赖与安全测试。newspaper4k ≤0.9.6 必须拒绝。Crawl4AI 当前维护较新的安全版本但系统范围和附加署名显著，默认延迟，不在 P1 使用。daily-hot-api 可继续试做外部 HTTP adapter 设计，不采用它的完整 npm/Mongo/Redis runtime；真实平台尚需逐项证据。RSSHub AGPL-3.0 不复制/部署，除非另有明确的法律 review 和产品决议。

本轮未修改 THIRD_PARTY_NOTICES.md、requirements files、Dockerfile 或 Compose；没有产生 P0 候选组件部署或用户功能。该文档只授权报告当前判断，不授权 P1 安装包/更改依赖。

## 正文主引擎增量（2026-12-07，覆盖上文相应历史状态）

实际采用 trafilatura==2.4.0，通过官方 PyPI JSON 读取版本/许可证/依赖，下载官方 wheel 在内存核对报告 SHA-256，读取其 core.py 确认字节提取调用配置；没有复制或修改上游实现。新依赖均追加精确版本与官方发布文件哈希，现有依赖版本保持原样。未增加 extras、浏览器或生产服务。开发环境 pip install --require-hashes 和 pip check 已实际通过。

精确包链：trafilatura 2.4.0、urllib3 2.8.0、charset-normalizer 3.5.3、courlan 1.5.0、htmldate 1.11.0、dateparser 1.5.1、lxml 6.2.1、python-dateutil 4.0.0、pytz 2026.6、regex 2026.12.6、tzlocal 5.4.5、tzdata 2026.6，以及已锁定的 certifi 2026.11.20。各自官方项目地址、requires_dist、发布 SHA-256、wheel license 文件列表与声明摘录见 TRAFILATURA_DEPENDENCIES.json；实际交付许可仍以 wheel 内的完整 LICENSE/NOTICE 为准。版本级 OSV querybatch 的 13 项均返回空结果，不是完整供应链或无漏洞证明。

许可证：trafilatura/courlan/htmldate/tzdata Apache-2.0；urllib3/charset-normalizer/pytz/tzlocal MIT；dateparser/lxml/python-dateutil BSD-3-Clause；regex Apache-2.0 AND CNRI-Python；certifi MPL-2.0。安装包的许可证文件保留在 dist-info 中，不在镜像中删除。

lxml 的 LICENSES.txt 另列 ElementTree/CPython PSF 代码、测试工具及 isoschematron 资源等许可例外，二进制 wheel 还列出 zlib、iconv、libxml2、libxslt/libexslt 的各自许可（含 iconv LGPL-2.1）。不把它们仅归为 BSD，也不声称所有平台 wheel 的原生打包内容相同。最终 Ubuntu/AMD64/ARM64 镜像需按实际 wheel/共享库生成 SBOM、核对原生库版本/安全更新、保存完整许可证并落实适用分发/源码义务；这项发行门槛尚未完成。本轮只验证 Windows 开发 wheel，不构建/发布镜像。

Windows 实际加载的 lxml 报告 LIBXML_COMPILED_VERSION=(2,11,9)、LIBXSLT_COMPILED_VERSION=(1,1,45)。这些原生库未包含在本轮 13 项 PyPI OSV 匹配结果中，不能据其空结果标为安全已验收；必须另查实际原生库漏洞/补丁及各平台 wheel 的打包差异后才允许发行。正文子进程限制只是纵深防护，不能代替修复有影响的底层漏洞。

真实离线引擎在只接收字节的子进程中运行，禁用下载/子资源，进程不接收业务凭据；提取文本从不被当 HTML 渲染。上游网站数据、条款和版权并未因软件许可证而获得授权。正文主引擎实际测试与剩余后备引擎/公网/Linux 资源验收见 P4_PROGRESS.md。


## 正文备用增量（覆盖相应历史状态）

精确来源为官方 PyPI newspaper4k 0.9.6.1 wheel，SHA-256 c0ee6d39a2579ec5d9f48110ff30f43e9f4ef59b1aa369abf742ba0ba85a3457；MIT。已在内存读取并审查 api.fulltext、Article.parse、配置、图片/订阅/域名解析调用点，不复制或修改上游实现。项目只使用 fulltext(bytes/str, language)，避开 Article/Source 和其图片/元数据下载。离线入口定位记录见 NEWSPAPER4K_REVIEW.json；此文件只记录路径/审查范围，不保留上游实现代码。

实际新/调整的 17 项运行包文件哈希、元数据、依赖和 LICENSE/NOTICE 摘录见 NEWSPAPER4K_DEPENDENCIES.json。Newspaper4k/Jieba/beautifulsoup4/Brotli/filelock/PyYAML/six/soupsieve 为 MIT；feedparser BSD-2-Clause，feedparser-sgmllib PSF-2.0；requests/requests-file/frostwork Apache-2.0；tldextract/w3lib/lxml_html_clean BSD-3-Clause。python-dateutil 从 4.0.0 调整为 2.9.0.post0 以满足 Newspaper4k <3 要求，包中 LICENSE 同时说明 Apache-2.0 贡献和既有 BSD 部分，保留原文/AUTHORS，不简化为单一标签。全部运行依赖在后端哈希锁中固定，未启用 cloudflare/all/nlp 等额外能力。

Jieba 官方最新包在本次查询仍为 0.42.1，仅源码包（SHA-256 055ca12f62674fafed09427f176506079bc135638a14e23e25be909131928db2）。已读取 setup.py，未发现扩展模块或额外运行依赖；实际用固定 setuptools 84.2.1、wheel 0.48.0、packaging 26.4，在关闭构建隔离的 Windows 开发环境构建安装并通过 pip check。构建工具的官方 wheel 哈希和内部许可证文件列表也已记录。setuptools 为 MIT，但内嵌组件包括 Apache/BSD/MIT 及 autocommand 的 LGPL-3.0；Docker 通过独立构建阶段/运行安装前缀避免将工具包带入 runtime。Dockerfile 的预期边界尚待真实镜像检查，不能当作已完成 SBOM/许可证验收。

Jieba PyPI 源码包和本地 wheel 缺少独立 LICENSE 文件，故另从官方 v0.42.1 / commit 1e20c89b66f56c9301b0feed211733ffaa1bd72a 取得 MIT 原文，验证 Git blob 9d7e66b431461c785329a1b52199d4207daefacc 与 SHA-256；文件为 deploy/licenses/jieba-0.42.1.LICENSE，Docker 显式保留至 /usr/local/share/licenses/jieba-0.42.1/LICENSE。下载并保留许可证不等于复制第三方实现。

32 个精确运行版本（含此前主引擎链）及 3 个构建工具的 OSV 查询本次无匹配漏洞；查询不覆盖所有 vendored/原生代码，也不代替上游未编号问题。feedparser 的 PR #620 本次 GitHub 返回 state=open。该包作为 Newspaper4k 必选依赖安装，但 BaoTuo 的 RSS 采集继续使用自有受限 parser；提取子进程在导入 Newspaper4k 前将 feedparser.parse 改为拒绝，并由审计钩子阻止网络请求。不会把它的 sanitizer 输出作为 HTML 呈现，不允许其他业务顺便启用它。升级和调用链改变需重新审查，不能宣告该已知问题已解决。

上次 lxml 内嵌 libxml/libxslt 安全/分发、Linux/ARM64 wheel 差异门槛仍未关闭；本次额外增加的 Brotli/frostwork 与中文词典资源同样需纳入最终镜像 SBOM/内存/CPU/出口验收。没有真实来源或公共全文分发验收。完整功能、安全边界与回归结果见 P4_FALLBACK_PROGRESS.md。
