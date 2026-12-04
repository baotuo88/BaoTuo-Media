# Phase 9.1.1：首次公开提交准备

## Git 状态

Windows，Git 2.45.1.windows.1。已有 `.git`，`main` 尚无 HEAD，无远程。初审索引为空，Git 对象计数为零，fsck 未发现历史对象。本次不重新初始化、不修改全局或本仓库身份、不连接外部主机。提交姓名及邮箱已配置，但当前邮箱为普通个人邮箱，不是 GitHub 隐私地址。**在所有者确认该邮箱可公开或提供替代地址前，不创建首次提交；无提交号，工作区不是干净的已提交快照。**

## 安全审查

- `git ls-files -z --cached --others --exclude-standard` 枚举候选；检查文件内容、扩展名、文件头、体积、环境模板、Git 配置键、Git 钩子、索引和历史。检查会话、常见 provider/GitHub token、数据库凭据、私钥标记、个人目录、JWT 状字符串及加密主密钥，不输出秘密。没有把匹配数解释为真实泄露数。
- 首轮全目录逐块只读扫描共 16,140 个文件，读取失败 0：原始候选 159、本地 Git 19、测试产物 5,328、依赖 10,550、构建产物 3、其他忽略文件 81。候选和 dist 首轮内容规则命中均为 0。Git 钩子 1、测试文件 4、依赖 1,751、其他忽略文件 72 有模式命中（含机器路径）；这些内容均不放入索引，不逐一认定其为真密钥，不删除原文件。测试产物有 4,211 个含 NUL 文件，依赖 1,767 个，其他忽略文件 76 个；超过 5 MiB 的测试/依赖文件分别为 4/9，原候选无二进制或超限文件。
- 本地 Git 配置未见凭据或远程 URL，钩子内本机路径不属于版本化文件。先前及本阶段均无已提交历史，未发现历史泄露；不涵盖其他副本。未来若秘密进入历史，应先撤销/轮换，再经许可清理历史与外部副本。
- 强化数据、测试、缓存、备份和编辑器忽略规则；`git check-ignore` 确认应忽略文件被排除，而 SQL 基线、7 个迁移、示例环境、共享配置、源码和测试仍可提交。未发现需要删去的真实业务数据或素材，未修改用户备份。公开作者邮箱为独立的待确认项，不在文件扫描数内。

## 权利、发布范围与验证边界

无项目 LICENSE。README 按所有者指定文字声明版权，补充 Windows 开发、架构图和验证状态。[依赖审计](THIRD_PARTY_LICENSE_AUDIT.md) 包含锁条目明细、分别统计、图标和镜像分发边界；[GitHub 交接单](GITHUB_PUBLIC_RELEASE_CHECKLIST.md) 记录仓库元数据和后续人工步骤。未发现拟提交的第三方字体、图片或无法解释来源的二进制素材。镜像标记不能证明镜像内所有组件授权，未来分发产物时另审。

本次只审查配置、公开文件和 Git 状态，未改业务实现，未重新运行上一阶段的 61 项测试，不重复计数。CI 仅静态审核，Docker/Ubuntu、GitHub 运行及真实供应商未验证。未创建远程、推送、标签或 Release。完整候选清单如下（相对于仓库根目录，含本文）。

最终候选 162 个；清单按 Git 路径枚举：

```text
.dockerignore
.editorconfig
.gitattributes
.github/workflows/phase0.yml
.gitignore
.pre-commit-config.yaml
CHANGELOG.md
README.md
THIRD_PARTY_NOTICES.md
api/openapi.planned.yaml
api/openapi.yaml
backend/.env.example
backend/alembic.ini
backend/alembic/env.py
backend/alembic/script.py.mako
backend/alembic/versions/0001_initial.py
backend/alembic/versions/0002_admin_auth.py
backend/alembic/versions/0003_ai_models.py
backend/alembic/versions/0004_writing.py
backend/alembic/versions/0005_media.py
backend/alembic/versions/0006_platform.py
backend/alembic/versions/0007_operations.py
backend/app/__init__.py
backend/app/adapters/mock_image.py
backend/app/adapters/mock_platform.py
backend/app/adapters/mock_writer.py
backend/app/adapters/openai_compatible.py
backend/app/api/auth.py
backend/app/api/health.py
backend/app/api/media.py
backend/app/api/operations.py
backend/app/api/platform.py
backend/app/api/providers.py
backend/app/api/writing.py
backend/app/cli.py
backend/app/core/config.py
backend/app/core/errors.py
backend/app/core/logging.py
backend/app/db/base.py
backend/app/db/session.py
backend/app/main.py
backend/app/maintenance/__init__.py
backend/app/maintenance/__main__.py
backend/app/maintenance/audit.py
backend/app/maintenance/diagnostics.py
backend/app/maintenance/recovery.py
backend/app/maintenance/retention.py
backend/app/maintenance/vault.py
backend/app/models/__init__.py
backend/app/models/ai.py
backend/app/models/auth.py
backend/app/models/entities.py
backend/app/models/media.py
backend/app/models/operations.py
backend/app/models/platform.py
backend/app/repositories/ideas.py
backend/app/schemas/ai.py
backend/app/schemas/common.py
backend/app/schemas/media.py
backend/app/schemas/operations.py
backend/app/schemas/platform.py
backend/app/schemas/writing.py
backend/app/services/acceptance.py
backend/app/services/ai.py
backend/app/services/auth.py
backend/app/services/drafts.py
backend/app/services/health.py
backend/app/services/image_jobs.py
backend/app/services/image_store.py
backend/app/services/platform_crop.py
backend/app/services/platform_drafts.py
backend/app/services/platform_export.py
backend/app/services/platform_jobs.py
backend/app/services/provider_keys.py
backend/app/services/publications.py
backend/app/services/review.py
backend/app/services/writing_jobs.py
backend/app/services/writing_text.py
backend/pytest.ini
backend/requirements-test.in
backend/requirements-test.txt
backend/requirements.in
backend/requirements.txt
backend/tests/conftest.py
backend/tests/test_acceptance.py
backend/tests/test_api.py
backend/tests/test_auth.py
backend/tests/test_browser.py
backend/tests/test_database.py
backend/tests/test_images.py
backend/tests/test_operations.py
backend/tests/test_platform.py
backend/tests/test_providers.py
backend/tests/test_recovery.py
backend/tests/test_writing.py
codex/PHASED_TASKS.md
database/schema.sql
deploy/.env.example
deploy/Dockerfile
deploy/docker-compose.yml
deploy/nginx.conf
deploy/ops.sh
deploy/preflight.py
deploy/start.sh
docs/ARCHITECTURE.md
docs/DECISIONS.md
docs/DEPLOYMENT.md
docs/FINAL_SECURITY_AUDIT.md
docs/FINAL_TEST_REPORT.md
docs/GITHUB_PUBLIC_RELEASE_CHECKLIST.md
docs/GITHUB_RELEASE_CHECKLIST.md
docs/OPEN_SOURCE_AUDIT.md
docs/PHASE0_VERIFICATION.md
docs/PHASE1_VERIFICATION.md
docs/PHASE2_VERIFICATION.md
docs/PHASE3_VERIFICATION.md
docs/PHASE4_VERIFICATION.md
docs/PHASE5_VERIFICATION.md
docs/PHASE6_VERIFICATION.md
docs/PHASE7_VERIFICATION.md
docs/PHASE8_VERIFICATION.md
docs/PHASE9_1_1_VERIFICATION.md
docs/PHASE9_1_VERIFICATION.md
docs/PLATFORM_MATRIX.md
docs/PRD.md
docs/PROVIDER_ACCEPTANCE.md
docs/PROVIDER_ACCEPTANCE_RECORD.md
docs/PROVIDER_GUIDE.md
docs/THIRD_PARTY_AUDIT.md
docs/THIRD_PARTY_LICENSE_AUDIT.md
docs/UBUNTU_DEPLOYMENT_HANDOFF.md
docs/phase0.cdx.json
docs/reference-evidence.json
frontend/index.html
frontend/package-lock.json
frontend/package.json
frontend/src/Providers.tsx
frontend/src/images/Images.tsx
frontend/src/images/Library.tsx
frontend/src/images/Picker.tsx
frontend/src/images/Studio.tsx
frontend/src/images/common.tsx
frontend/src/main.tsx
frontend/src/operations/Desk.tsx
frontend/src/operations/Review.tsx
frontend/src/operations/Tracking.tsx
frontend/src/operations/shared.tsx
frontend/src/platform/Center.tsx
frontend/src/platform/Editor.tsx
frontend/src/platform/common.ts
frontend/src/style.css
frontend/src/writing/Editor.tsx
frontend/src/writing/Generator.tsx
frontend/src/writing/Templates.tsx
frontend/src/writing/Workspace.tsx
frontend/src/writing/shared.tsx
frontend/tsconfig.json
frontend/vite.config.ts
tools/audit_references.py
tools/check_advisories.py
tools/check_release_tree.py
tools/project_inventory.py
```
