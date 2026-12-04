# 参考项目许可复核 · 2026-12-02

结论针对**是否将候选代码纳入 BaoTuo V1**，不评价项目本身。`approved` 表示特定文件、版本和用途已有完整放行依据；`review` 表示只能研究、复制前需复审；`rejected` 表示当前集成方案拒绝。**零个 approved，零个候选依赖或素材进入产品。** 原候选说明不能替代固定版本的授权。

## 上游取证
对下列 GitHub 仓库在项目外做只读浅克隆，均为默认分支 `main`。链接指向不可变树；日期为该提交的提交者日期，版本指根包自报值（不是发布标签）。扫描整个已跟踪树的 LICENSE/LICENCE、COPYING、NOTICE 文件名；六棵树均未发现单列的 NOTICE/COPYING。没有单列文件不等于无版权声明、无附带义务。未递归拉取子模块，未执行候选脚本。

| 仓库 / 固定 SHA | 版本；提交日期 | 仓库授权与依赖证据 | 决策 |
|---|---|---|---|
| [mguozhen/multi-platform-publisher](https://github.com/mguozhen/multi-platform-publisher/tree/2b2b676764fa19732dfd599c8714740297ba0747) | 以 SHA 为准；2026-09-24 | 根 MIT（mguozhen）；嵌套 `skills/self-media-ops/lieflat/LICENSE` 为另一作者 shiujan 的 MIT。requirements 只给下限：requests 2.28.0 声明 Apache，tweepy 4.14.0 声明 MIT，Pillow 9.0.0 声明 HPND；不是实装版本。 | review：不引入自动化发布路径，须按来源保留声明。 |
| [gitcoffee-os/postbot](https://github.com/gitcoffee-os/postbot/tree/e14c576c43fb456e8bbc421a6fc63c70fa06b07b) | 1.4.2；2026-11-26 | LICENSE 末尾 GitCoffee 附加条件，不是标准 Apache-2.0：多租户/工作区需另获授权，前端标识不得移除/修改；另有交互外观权利声明。锁中 vue 3.4.19 MIT、entities 4.5.0 BSD-2-Clause；根 manifest 有 `@gitcoffee-os/api` 等依赖未出现在锁中。 | rejected：不复用代码、界面或视觉资产。 |
| [gitroomhq/postiz-app](https://github.com/gitroomhq/postiz-app/tree/12e34e52bc0dde0bbdcc0f352c06ed6bee49f137) | 根包 1.0.0；2026-12-01 | 根 AGPL v3；不得从依赖的 MIT/Apache 反推整仓许可。react 19.2.4、scheduler 0.27.0 为 MIT；@ai-sdk/openai 2.0.98 为 Apache-2.0。 | rejected：本项目未接受相应源码提供义务，仅参考工作流。 |
| [doocs/md](https://github.com/doocs/md/tree/dcd3b0b12269c3c3a2657193940dc4e2893f1326) | 2.1.0；2026-12-01 | 根和 `apps/vscode/LICENSE` 均为 WTFPL v2。按多文档 pnpm 锁解析；vue 3.5.46、crelt 1.0.7 为 MIT。主题、编辑器、字体与素材仍需逐项确认。 | review：不将整包或主题视为统一授权。 |
| [caol64/wenyan](https://github.com/caol64/wenyan/tree/13e4f915890015496fb5f353668c37f6aef1bf1f) | 4.0.2；2026-10-08 | 根 Apache-2.0；@wenyan-md/core 3.0.9 声明 Apache-2.0，@codemirror/view 6.39.14 声明 MIT。`wenyan-ui` 是 gitlink `d5426c55a31c04633d6b101acc503436e110431d`，根许可不能代替该子模块授权。 | review：UI 子模块与分发声明未放行。 |
| [koffuxu/md-publisher](https://github.com/koffuxu/md-publisher/tree/d1849c09e1647bcae080fb67c5b1ac67409775de) | 以 SHA 为准；2026-04-19 | README 仅写 MIT；未发现独立许可证全文。三个 requirements 文件均为范围；下限 browser-cookie3 0.19.0 元数据仅写 `lgpl`（版本不明），playwright 1.40.0 声明 Apache。 | rejected：仓库授权证据不足，Cookie/Bridge 路径也不属于 V1。 |

## 可复核证据与限制
| npm 锁扫描 | 锁条目 | 已按版本查询 | 未声明许可（含于查询数） |
|---|---:|---:|---:|
| PostBot | 691 | 691 | 0 |
| Postiz | 3293 | 3293 | 16 |
| doocs/md | 1419 | 1419 | 5 |
| Wenyan | 343 | 342 | 1 |

合计 5746 个锁条目（按仓库计数，不跨仓去重），5745 次版本元数据匹配、22 项 NOASSERTION。两个 Python 仓库还按下限查了 8 项；未锁定的传递依赖均不放行。部分锁包含 LGPL 的 sharp-libvips 二进制包，发布二进制时需专项复核，不能仅依据顶层许可。

- `reference-evidence.json` 为机器清单，含完整 SHA、许可证路径、manifest 路径、精确版本的注册表链接与返回的 license。npm 的 `lock_entries` 包括所有 `packages` 段去重键；非标准版本、file/git 等不会被冒充为已核准的注册表包。Python 查询只用 requirements 的**下限样本**，不能重建历史传递树。
- 注册表值属于发布者声明，不等于逐个下载分发包核验 LICENSE/NOTICE。包元数据缺失、SEE LICENSE、复合/自定义许可、清单/锁不匹配、子模块、内嵌代码及媒体一律待复审。npm 询证不区分生产/开发/可选包，不代表这些包全部随产品交付。
- 重跑：在独立目录执行 `git clone --bare https://github.com/<owner>/<repo>.git <refs>/<owner>/<repo>`，确认上述 SHA 可由 `git show <sha>:LICENSE`（有该文件时）及 `git ls-tree -r <sha>` 访问。安装审计工具依赖 `PyYAML==6.0.3` 后，在本项目根运行 `python tools/audit_references.py <refs> docs/reference-evidence.json --all`。注册表随时间可变，应保留本次快照。
- 将来如要复制：先指定 commit、上游文件/作者、使用方式、修改项、实装依赖及相应许可；审阅嵌套 LICENSE/NOTICE 和具体分发物，留存全文与版权声明；再单独改变状态。否则仅研究公开行为、独立实现。本项目自身的包清单见根目录 `THIRD_PARTY_NOTICES.md`，与候选审计分开。
