# 第三方组件声明 · Phase 0

六个候选项目均为研究对象；没有将其代码、提示词、图片、标识、主题或字体纳入本工程。它们不是本项目的已分发组件。参见 `docs/THIRD_PARTY_AUDIT.md`。

Phase 4 增量：Markdown 预览 react-markdown 10.1.0（MIT）、remark-gfm 4.0.1（MIT）；图标 lucide-react 0.552.0（包声明 ISC，分发请保留包中完整 LICENSE 及所含上游声明）。版本和间接依赖见当前 npm 锁；不改写 Phase 0 历史 SBOM。

本项目直接依赖的包（包名：锁定版本 / 发布包声明）：

Phase 5 增量：Pillow 13.0.0 用于解码、缩略图和生成本地测试图；不使用外部图片素材。保留分发包内 LICENSE 和所含编解码组件声明，不改写 Phase 0 审计结论。

| 范围 | 包与许可证 |
|---|---|
| 前端运行时 | react、react-dom 19.2.9：MIT；随包保留上游 LICENSE 及版权声明 |
| 前端构建 | vite 7.3.8：MIT；typescript 5.9.3：Apache-2.0；@types/react 19.3.3、@types/react-dom 19.3.0：MIT |
| 后端 | FastAPI 0.165.0、Pydantic 2.14.4、SQLAlchemy 2.1.9、Alembic 1.20.1：MIT；asyncpg 0.32.0：Apache-2.0；Uvicorn 0.55.0：BSD-3-Clause |

组件级初始 SBOM：`docs/phase0.cdx.json`，涵盖 npm 锁中含可选原生包的直接/间接依赖，以及后端哈希锁所列 Python 包。证据来自 `package-lock.json` 和精确版本安装包元数据；不是许可证法律判定，也不代表已审查所有内嵌代码。以锁定环境的 Python 执行 `tools/project_inventory.py` 可重建。

构建时另外使用 Node 22、CPython 3.12；目标服务用 PostgreSQL 16、Nginx、Debian/Alpine。GitHub Actions、pre-commit、审计用 PyYAML 属开发工具，不在应用包清单内。发布前按最终镜像摘要补 OS/工具与静态产物 SBOM，收集分发包内所有适用的 LICENSE/NOTICE、字体/素材授权与版权原文，随镜像和导出物按需交付。此文件不替代这些原文。
