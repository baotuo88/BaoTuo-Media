# Phase 0 验收记录 · 2026-12-02

起点：根目录原有 14 个文件，未初始化 Git，没有应用源码。已读指定资料以及部署目录五份配置（含隐藏模板）。本阶段仅建立工程底座。

| 检查 | 结果 | 边界 |
|---|---|---|
| Windows，Node 22.17.1、npm 10.9.2；空临时目录 `npm ci`、`npm run build` | 通过；严格 TypeScript 检查和 Vite 7.3.8 生产构建成功 | 仅验证占位页，不包含产品界面 |
| 新 CPython 3.12.16 虚拟环境，pip `--require-hashes` | 20 个包安装成功，`pip check` 无冲突；六个直接依赖均可导入 | Linux x86_64 目标另做锁解析 dry-run，未冒充 Linux 安装测试 |
| Git 与 pre-commit | `main` 初始化，无原有提交；真实 `.env`、虚拟环境、构建目录匹配忽略规则；使用 4.3.0 安装本地钩子 | 未提交、未推送、更未触发远程 CI |
| Ubuntu 配置核对 | 官方独立 Compose v2.39.4 配置解析通过；应用 8096→Nginx 8080→Uvicorn 127.0.0.1:8000；db 仅内部 5432，带就绪检查；媒资/导出、备份路径及可选 PUBLIC_BASE_URL 已对齐 | 本机没有 Docker Engine；没有构建镜像、运行 Ubuntu 整栈、执行数据恢复 |
| 脚本与安全边界 | `bash -n` 检查启动脚本通过；Nginx 媒资为 internal；应用代码无后端路由、模型供应商或发布器 | 不代表对实际运行服务的安全测试 |
| 许可 | 六个裸克隆按 SHA 审计；应用级 SBOM 91 项；不将参考项目纳入应用包 | 不包含未来最终镜像系统包与素材版权，非法律放行 |

## 文件变更清单（相对项目根目录）
- 新增根目录：`.editorconfig`、`.gitattributes`、`.gitignore`、`.dockerignore`、`.pre-commit-config.yaml`、`CHANGELOG.md`、`THIRD_PARTY_NOTICES.md`；新增 CI：`.github/workflows/phase0.yml`。
- 新增前端：`frontend/{index.html,package.json,package-lock.json,tsconfig.json,src/main.tsx}`；新增后端：`backend/{requirements.in,requirements.txt,app/__init__.py}`。
- 新增审计和设计：`docs/{DECISIONS.md,THIRD_PARTY_AUDIT.md,reference-evidence.json,phase0.cdx.json,PHASE0_VERIFICATION.md}`、`tools/{audit_references.py,project_inventory.py}`。
- 修改：`README.md`、`docs/{DEPLOYMENT.md,OPEN_SOURCE_AUDIT.md}`、`deploy/{Dockerfile,docker-compose.yml,nginx.conf}`。其余原文件保留，包括 SQL、OpenAPI、环境模板、启动脚本和分阶段任务。

下一步仅在确认后，按 `DECISIONS.md` 的 Phase 1 门槛在真实 PostgreSQL 16 上实现和验证迁移、基础后端及测试。本阶段不具备业务测试运行对象，不以空测试套件代表验收成功。
