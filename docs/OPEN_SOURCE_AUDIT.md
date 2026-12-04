# 开源项目与许可证核查记录

> 本页保留初筛历史，不能作为复用授权。2026-12-02 固定提交复核及更正见 `THIRD_PARTY_AUDIT.md`：尤其是 md-publisher，仅 README 声称 MIT，未找到许可证全文。

核查范围：公开仓库 README、许可证页面和可见项目说明。此记录不是对所有依赖的完整 SBOM、代码安全审计或法律意见。真正合并代码前，Codex 必须克隆仓库、检查当前分支/提交、LICENSE、NOTICE、依赖许可证和代码来源。

## 1. 候选项目

### A. Multi-Platform Publisher
- Repository: https://github.com/mguozhen/multi-platform-publisher
- 可见许可证：MIT（以仓库当前 LICENSE 文件为准）。
- 可借鉴：平台能力清单、内容适配、人工确认、MCP/Agent 工具边界。
- 注意：仓库说明中混合官方 API、Cookie、浏览器自动化和手动发布；本项目只借鉴适配逻辑和接口设计，不直接启用自动发布代码。
- 评估：优先阅读其平台适配器和错误模型。

### B. PostBot
- Repository: https://github.com/gitcoffee-os/postbot
- 许可证：GitCoffee Open Source License，基于 Apache 2.0 的修改版。
- 额外条件：多租户/多工作区服务需取得书面授权；使用前端时不得删除或修改 Logo、水印、作者和版权信息。
- 评估：个人研究其平台能力和 UI 工作流；不直接复制前端，不移除标识，不把它作为多租户 SaaS 底座。

### C. Postiz
- Repository: https://github.com/gitroomhq/postiz-app
- 许可证：AGPL-3.0。
- 可借鉴：内容日历、账号连接模型、社媒管理 UI。
- 注意：若修改后通过网络向用户提供服务，需评估 AGPL 对完整对应源码公开的要求。V1 个人使用可优先只参考架构，不复制代码；未来商业化前咨询专业法律意见。

### D. doocs/md
- Repository: https://github.com/doocs/md
- 可见项目说明：支持 Markdown、主题、图片、AI 助手和 Docker 部署。
- 本次在线资料未完成 LICENSE 全文及依赖许可核对；合并代码前必须检查仓库 LICENSE 和 package 依赖许可证。
- 评估：优先作为独立排版工具试用；若嵌入组件，需明确其组件边界和许可。

### E. Wenyan
- Repository: https://github.com/caol64/wenyan
- 可见项目说明：Markdown 多平台排版，支持公众号、知乎、头条、掘金、CSDN、Medium 等。
- 本次在线资料未完成 LICENSE 全文及依赖许可核对；合并代码前必须检查。
- 评估：优先研究核心渲染/平台导出机制；不要假设所有平台都支持 API 自动发布。

### F. md-publisher
- Repository: https://github.com/koffuxu/md-publisher
- 可见许可证：MIT。
- 可借鉴：CSDN、掘金、知乎的 Markdown 转换和发布适配器结构。
- 注意：依赖浏览器 Cookie/Browser Bridge 的部分不进入 V1；仅参考格式转换和人工导出思路。

## 2. 本项目的复用策略
1. V1 优先采用“阅读实现思路 + 自己实现干净接口”，不整仓复制。
2. 若复制任何代码，必须记录源仓库、commit SHA、文件路径、许可证、修改内容和版权声明。
3. 对 MIT/Apache 代码保留版权和许可证文本。
4. 对 AGPL 代码默认不复制进 V1 核心，除非明确接受其义务。
5. 对带额外限制的 PostBot 许可证，严格遵守额外条件。
6. 对未确认许可证的仓库，只做研究，不复制代码。
7. 锁定依赖版本并生成 `THIRD_PARTY_NOTICES.md` 与 SBOM。

## 3. Codex 必须完成的本地复核
- `git clone` 后记录仓库 commit SHA、默认分支、最近提交日期。
- 读取 LICENSE、NOTICE、COPYING、package.json、pyproject.toml、requirements 文件。
- 用 license scanner 检查直接/间接依赖。
- 输出 `docs/THIRD_PARTY_AUDIT.md`，标记 `approved / review / rejected`。
- 不得因 README 写着“开源”就推断可无限制商用或可直接嵌入。
