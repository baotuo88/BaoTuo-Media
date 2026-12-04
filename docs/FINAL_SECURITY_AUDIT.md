# Windows 发布候选安全审查

范围：本地候选工作树、Git 对象、核心鉴权及存储路径、有针对性的 Mock/隔离数据库测试。非生产渗透测试，未进行联网漏洞库刷新，不能据此承诺不存在漏洞或任意格式的秘密。

最终 `python tools/check_release_tree.py`：159 个候选文件，0 项规则命中。对 `git ls-files --cached --others --exclude-standard` 枚举的文件运行 check-merge-conflict（--assume-in-merge）、check-json、check-yaml、detect-private-key、end-of-file-fixer 和 trailing-whitespace-fixer，六项通过；格式检查在项目内被忽略的临时副本执行，没有改写待发布源文件。

| 面向 | 核查与处理 |
|---|---|
| Git 暴露面 | `git status --short --branch`、`git ls-files --stage`、`git remote`、`git rev-list --all --count`、`git reflog --all`、`git fsck --no-reflogs --unreachable`、`git count-objects -v`：main 未有提交、索引和引用为空，未发现悬空对象。没有可审计的本库历史，不推论外部副本。 |
| 候选文件 | `git check-ignore` 实查根和嵌套环境文件、测试目录、备份、数据卷及私钥规则，两份 `.env.example` 可提交。候选目录未见实际媒体、SQL dump、Cookie 库或部署日志。增加常见密钥/备份扩展名；仅当前候选通过不保证未来新增内容安全。 |
| 凭据扫描 | `python tools/check_release_tree.py` 只列规则类别和路径；首轮唯一命中是环境模板的示例凭据，并非真实泄露，已改为空 DSN。配合私钥钩子和调用点审阅。真实测试管理员和 PG 密码均运行时随机生成；失败用例中的无效输入不是可登录账户。 |
| 单管理员 | Argon2id、数据库唯一管理员、8 小时服务端会话、数据库只存摘要、登录轮换、主动登出与过期；同源写请求需 CSRF；HttpOnly / SameSite=Strict，HTTPS 使用 Secure。无通配 CORS。共享 15 分钟内 5 次失败限速，日志不带请求体和凭据。 |
| 供应商 | AES-256-GCM，随机 nonce，绑定供应商 ID，主密钥来自环境；响应只给固定掩码。出站白名单默认空、不跟随重定向；验收 CLI 保留，未发送真实请求。运行日志不输出 HTTP 头、正文和原始上游错误。 |
| 上传与导出 | 检查大小、实际图片解码、MIME、像素、SHA256；内部资源键不使用用户文件名，不跟随越界路径。ZIP 内名称由位置和 UUID 生成；HTML 转义用户输入并含 CSP。历史文章和平台稿引用阻止误删。 |
| 备份与恢复 | manifest 认证、文件校验、目录与成员白名单、拒绝复用已有恢复目标。除部署预检外，备份 CLI 现在也在写入前拒绝与应用主密钥相同的备份密钥。没有改历史包解密协议。 |
| 外部操作 | 审核和发布记录由服务端验证修订及人工确认；登记是本地数据库写入。官方入口是普通链接；本次未打开第三方发布后台。 |

结论仅限上述检查：未发现待公开的真实密钥。若任何后续暂存、已有 fork 或外部历史出现凭据，应先撤销/轮换、评估访问日志与历史副本，再由所有者授权清理历史；仅删当前文件不算修复。发布前仍须确认许可证，运行与目标镜像对应的依赖审查，限定 Docker 管理权限并验证 TLS、备份密钥托管和恢复机权限。
