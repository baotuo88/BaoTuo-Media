# 管理员操作手册：供应商与模型

## 连接与模型
1. 核实供应商官方文档、数据处理条款、可用区域和实际授权。准备最低权限的测试 Key。Base URL 填 **API 根路径**（例如 `https://provider.example/v1`），不含 `chat/completions`、查询参数或凭据。管理员自行维护可信 DNS 与出站网络；白名单不是网络隔离的替代品。
2. 在服务端设置 `APP_SECRET_KEY`（安全生成的 32 字节密钥，用 64 个十六进制字符表示；Ubuntu 可用 `openssl rand -hex 32`），把可信的完整 Base URL 加入 `AI_ALLOWED_BASE_URLS`。只改真实的本地环境或 secret store，不写入 Git、前端或数据库。沿用既有主密钥时不要重新生成覆盖。更改部署环境后重启/重建 app。
3. 登录管理首页 → AI 供应商管理 → 新增供应商。填写名称、协议、地址、Key、超时和探测重试次数。`OpenAI 兼容` 发送流式用量选项；服务商不接受该选项时试 `基础 SSE 兼容`。保存后 Key 仅显示固定掩码，不显示任何原字符。编辑时 Key 留空表示保留；更换地址或协议会清除旧 Key，除非在同次编辑中提供替代 Key。删除密钥不会删除模型。
4. **测试连接**使用该供应商配置执行 `GET <base>/models`，验证认证及 `data` 数组，显示条目数和延迟。不生成文本或图片，不证明某个模型可用、获授权或有余额；不支持此目录接口的服务商不能用该探测验收。
5. 在供应商详情新增模型，名称须与上游的模型 ID 一致。文本可配置温度、最大输出和流式能力；图片可配置尺寸、图片协议、支持质量、输出格式及数量上限。仅填写供应商实际支持的值。参数留空不会发送。可按类型筛选、编辑、启停、删除。文本与图片各自最多一个全局默认值；选新默认会撤销同类型旧默认，停用供应商会清除其默认标记，重新启用不会自动恢复。允许没有默认模型，不会静默切换供应商。
6. 删除供应商需二次确认，同时删除其模型；既有调用统计保留，但断开供应商外键。文字创作已提供显式「真实 AI 生成」操作，见[真实文字创作指南](REAL_WRITING.md)；真实文生图及平台改写使用显式确认入口，详见[图文创作指南](REAL_IMAGES.md)。

文字创作可直接在界面完成完整响应生成和用量检查；需要单独验证流式结束等供应商能力时，可使用[Phase 3.1 单次验收入口](PROVIDER_ACCEPTANCE.md)。仅查看配置、打开页面或启动服务不会触发生成。

## 凭据轮换与恢复
- 换上游 API Key：编辑连接、输入新 Key、保存并测试目录；成功后从供应商控制台撤销旧 Key。上游撤销与删除本地密文是两件事。
- 换加密主密钥：安排停机，停止所有 app、worker 和配置写入，备份数据库，同时在独立受控位置保存**与该备份匹配的旧主密钥**。保持 PostgreSQL 在线，用现有 `APP_SECRET_KEY` 和单独注入的 `NEXT_APP_SECRET_KEY` 运行 `python -m app.cli rotate-provider-keys`（工作目录 `backend/`）。整个转换是单一事务；任何密文无法认证都会回滚，不跳过、不输出明文。
- Compose 可在项目根执行 `docker compose --env-file deploy/.env -f deploy/docker-compose.yml run --rm --no-deps -e NEXT_APP_SECRET_KEY -w /app/backend --entrypoint python app -m app.cli rotate-provider-keys`；`NEXT_APP_SECRET_KEY` 从安全环境注入，不把值放在命令行。成功后将部署 `APP_SECRET_KEY` 切换为新值，再启动 app；移除临时注入，确认测试连接后重新备份。**不要在活跃实例上边轮换边调用。**
- 恢复时还原同一时间点的数据库、对应主密钥及可信地址配置。新快照需新密钥，旧快照需旧密钥。主密钥丢失无法从数据库找回；在供应商控制台撤销原 Key、生成替代 Key，再逐个重新配置。旧版不明格式的密文不会被当成明文使用。

## 排错
| 错误 | 处理 |
|---|---|
| master_key_missing / key_missing / key_decryption_failed | 分别检查服务端主密钥、供应商凭据及备份密钥配对。 |
| endpoint_not_allowed | 核对完整 HTTPS 前缀及端口、路径；重建 app 以加载新的环境配置。 |
| upstream_auth / upstream_limit | 核对权限、额度及限流，错误正文不会透传到界面。 |
| upstream_timeout / upstream_network | 检查出站网络、TLS、超时。不要对可能已经计费的请求盲目重发。 |
| invalid_upstream_response / unknown_protocol | 核对协议、返回结构；不同原生协议需单独实现适配器。 |
