# GitHub 公开仓库准备单

仓库名称 `baotuo-media`，可见性 Public；Description：`Self-hosted AI-powered content creation and media operations workspace.`

Topics：`ai-content-creation`, `fastapi`, `react`, `typescript`, `postgresql`, `self-hosted`, `docker-compose`, `media-workstation`。

1. 项目自有源码保留全部权利，不添加 LICENSE；README 保留适用法律、GitHub 条款和第三方组件的例外。前一阶段尚未选定授权的记录是历史状态。
2. 确认提交作者姓名和邮箱适合公开。普通个人邮箱会进入 Git 对象；可以使用账户设置中提供的真实 GitHub noreply 地址。只设置当前仓库的 `git config --local user.email "<已确认的地址>"`，不修改全局设置。不要猜测地址。
3. 首次本地提交前核对 `git diff --cached --name-status`、`git diff --cached --check`，作者确认后使用 `git commit -m "chore: prepare BaoTuo Media v1.0 initial release"`。提交后再核对 HEAD 与工作区；本单不是推送授权。
4. **下一阶段经批准后才创建远程仓库**：由所有者在 GitHub New repository 选择上述名称和 Public，不自动生成 README、.gitignore 或许可证；设置描述和 Topics。CLI 替代命令为 `gh repo create <已确认的所有者>/baotuo-media --public --description "Self-hosted AI-powered content creation and media operations workspace."`，本次未执行。
5. 将真实空仓库地址交给维护者，并单独授权关联和首次推送；使用给定 URL，不推测所有者，不覆盖现有远程历史，不使用 force。本阶段无远程、无推送、无 Tag、无 Release。

工作流只读仓库内容，锁定依赖安装、前端构建、隔离 PG 测试、Chrome、提交检查和 Compose 检查；现有 CI 还定义构建测试镜像的步骤，不含自动部署。工作流不会注入真实供应商 Key，没有生产 DSN 或真实模型调用步骤。本机只做 workflow 静态核查和 Compose 解析，未构建镜像，未触发 GitHub Actions。
