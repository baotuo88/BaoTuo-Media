# 第三方组件声明 · Phase 0

2026-12-07 正文备用增量（覆盖下段历史未安装状态）：加入 Newspaper4k 0.9.6.1 与 Jieba 0.42.1，均按官方 MIT 许可保留作者声明；Jieba 的独立 LICENSE 从匹配发布提交取得，随仓库及镜像保留在 deploy/licenses/jieba-0.42.1.LICENSE / /usr/local/share/licenses/jieba-0.42.1/LICENSE。备用只调用离线 fulltext，不复制或修改上游实现。新增运行链包及实际文件哈希/许可见 docs/news-intelligence/NEWSPAPER4K_DEPENDENCIES.json：beautifulsoup4、Brotli、filelock、PyYAML、six、soupsieve 为 MIT；feedparser 为 BSD-2-Clause、feedparser-sgmllib 为 PSF-2.0；requests、requests-file、frostwork 为 Apache-2.0；tldextract、w3lib、lxml_html_clean 为 BSD-3-Clause。python-dateutil 调整为 2.9.0.post0，其 LICENSE 区分 Apache-2.0 与既有 BSD 部分，完整原文及 AUTHORS 保留，不能只按单一 BSD 标签概括。feedparser 仅为必选传递依赖，新闻 RSS 不使用它，正文内显式禁用其 parse；已知上游 sanitizer 事项与原生组件/最终镜像待验项见 LICENSE_AUDIT.md。

构建工具另行哈希锁定：setuptools 84.2.1（MIT）、wheel 0.48.0（MIT）、packaging 26.4（Apache-2.0 OR BSD-2-Clause）。setuptools 包内有独立 vendored 组件及各自许可（含 autocommand LGPL-3.0），不能把整个 wheel 简化为 MIT。Docker 构建工具留在依赖构建阶段，仅复制单独前缀下的运行依赖到 runtime；本轮尚未实际构建镜像。开发工具分发时须按其实际 vendored LICENSE/NOTICE 核对。Crawl4AI、RSSHub、daily-hot-api 仍未安装或部署。

2026-12-07 新闻正文增量：新增 Trafilatura 2.4.0（Apache-2.0）及最小运行依赖，版本、来源、哈希、完整包链和许可证声明见 docs/news-intelligence/TRAFILATURA_DEPENDENCIES.json 与 LICENSE_AUDIT.md。courlan/htmldate/tzdata 为 Apache-2.0；urllib3/charset-normalizer/pytz/tzlocal 为 MIT；dateparser/lxml/python-dateutil 为 BSD-3-Clause；regex 为 Apache-2.0 AND CNRI-Python；原有 certifi 为 MPL-2.0。安装和镜像保留各包完整 LICENSE/NOTICE。lxml 的 LICENSES.txt 含额外代码/资源与二进制库许可，包括 iconv LGPL-2.1；最终镜像需按实际原生库另行核对和履行分发义务，不以本条代替这些原文。未复制、修改上游实现；未安装 Newspaper4k、Crawl4AI、RSSHub 或 daily-hot-api。

2026-12-06 封面排版增量：复用 Pillow 绘制文字；容器通过 Debian 的 fonts-noto-cjk 系统包提供字体，不从候选项目复制字体。构建仅清理 apt 索引，不删除该包安装的 /usr/share/doc/fonts-noto-cjk/copyright 等声明文件。发布前应按最终镜像记录实际包版本、字体和完整许可/版权文本，补入 OS/字体 SBOM；本轮未构建或核验最终镜像，不将本说明视为完成字体许可审计。Windows 本地开发仅读取本机已有字体，不复制到仓库或镜像；管理员自配字体须自行确认适用使用与分发权限。

六个候选项目均为研究对象；没有将其代码、提示词、图片、标识、主题或字体纳入本工程。它们不是本项目的已分发组件。参见 `docs/THIRD_PARTY_AUDIT.md`。

Phase 4 增量：Markdown 预览 react-markdown 10.1.0（MIT）、remark-gfm 4.0.1（MIT）；图标 lucide-react 0.552.0（包声明 ISC，分发请保留包中完整 LICENSE 及所含上游声明）。版本和间接依赖见当前 npm 锁；不改写 Phase 0 历史 SBOM。

本项目直接依赖的包（包名：锁定版本 / 发布包声明）：

Phase 5 增量：Pillow 13.0.0 用于解码、缩略图和生成本地测试图；不使用外部图片素材。保留分发包内 LICENSE 和所含编解码组件声明，不改写 Phase 0 审计结论。

| 范围 | 包与许可证 |
|---|---|
| 前端运行时 | react、react-dom 19.2.9：MIT；随包保留上游 LICENSE 及版权声明 |
| 前端构建 | vite 7.3.8：MIT；typescript 5.9.3：Apache-2.0；@types/react 19.3.3、@types/react-dom 19.3.0：MIT |
| 后端 | FastAPI 0.165.0、Pydantic 2.14.4、SQLAlchemy 2.1.9、Alembic 1.20.1：MIT；asyncpg 0.32.0：Apache-2.0；Uvicorn 0.55.0、httpcore 1.0.9：BSD-3-Clause |

组件级初始 SBOM：`docs/phase0.cdx.json`，涵盖 npm 锁中含可选原生包的直接/间接依赖，以及后端哈希锁所列 Python 包。证据来自 `package-lock.json` 和精确版本安装包元数据；不是许可证法律判定，也不代表已审查所有内嵌代码。以锁定环境的 Python 执行 `tools/project_inventory.py` 可重建。

构建时另外使用 Node 22、CPython 3.12；目标服务用 PostgreSQL 16、Nginx、Debian/Alpine。GitHub Actions、pre-commit、审计用 PyYAML 属开发工具，不在应用包清单内。发布前按最终镜像摘要补 OS/工具与静态产物 SBOM，收集分发包内所有适用的 LICENSE/NOTICE、字体/素材授权与版权原文，随镜像和导出物按需交付。此文件不替代这些原文。
