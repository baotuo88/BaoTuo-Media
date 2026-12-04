# GitHub 发布检查单（未发布）

候选标签建议：`v1.0.0-rc.1`。截至本阶段：`main`，无 HEAD、无暂存内容、无远程仓库。本地有完整工作树，但不是已提交的可复现发布。未运行 push、tag、release 或创建远程仓库。

## 发布说明草案

BaoTuo Media V1.0 候选版面向个人管理员，提供 Mock 文图创作、素材库、版本化平台稿、人工审核、ZIP 导出、手工发布和指标登记，以及 PostgreSQL/素材配对备份与隔离恢复。没有外部自动发布；真实供应商须另行验收。Windows 验证结果见 [实测报告](FINAL_TEST_REPORT.md)。

## 发布门槛

- **阻断公开分发：项目没有根 LICENSE。** [既有决策](DECISIONS.md) 未指定授权；请权利人决定公开许可、专有条款或保持私有。不要把第三方声明当作项目许可，不要未经确认直接套用 MIT。
- 核对 `THIRD_PARTY_NOTICES.md`、锁文件、实际分发内容及其版权声明；Phase 0 SBOM 是历史快照，不是最终镜像 SBOM。镜像构建后另记 digest 和系统包清单。
- 核心交付物已具备：README、CHANGELOG、前端 npm 锁、Python 哈希锁、7 版迁移、实际与规划 OpenAPI、Dockerfile、Compose、两个环境模板、部署和恢复手册。
- 只审查候选源文件；不要提交部署 `.env`、SSH 配置、真实凭据、PG 数据、媒体、恢复目标、日志或 `.test-runs/`。CI 也须在实际仓库执行；本地不能代替 GitHub Actions 结果。

## 经所有者批准后的建议命令（本次未执行）

本地已初始化，不需要再次 `git init`。先确定仓库可见性与项目授权，再执行：

```sh
git status --short --branch
python tools/check_release_tree.py
git add --dry-run .
# 审阅文件后按路径暂存，不使用强制添加。再核对暂存内容：
git diff --cached --name-status
git diff --cached --check
# 完成审阅和授权后才创建首个提交与关联已批准的仓库：
git commit -m "Prepare BaoTuo Media V1.0 release candidate"
git remote add origin <approved-repository-url>
git remote -v
```

推送、打标签和发布 Release 需单独明确确认；不应覆盖已有远程历史。
