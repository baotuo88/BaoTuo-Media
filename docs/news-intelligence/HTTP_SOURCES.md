# 新闻 HTTP 来源配置与验证

更新：2026-12-07，Asia/Shanghai。没有预装热榜 API、RSS 来源或新闻数据。用户确认目前没有可供使用的接口；所有九个平台仍无公网接入验收记录。

## 已实现范围

复用现有管理员会话、CSRF、PostgreSQL、background_jobs、SafeNewsFetcher 和 Compose。管理员可为每个热榜来源保存一个匿名公开 HTTPS 地址，来源配置和验证记录持久化，重启不需重新注册运行时 adapter。没有新增第三方运行服务、第二套数据库或队列。

新增可空字段 news_sources.hotlist_api_url，由 Alembic revision 0009_news_http_sources 添加，仅允许 hotlist 来源使用；旧来源保留且该字段为 NULL。新配置不携带任何接入证据，也不会在启动或保存时发请求。

该功能实现 BaoTuo 自己的规范 JSON 交换协议，并不代表已实现 daily-hot-api 原始字段适配。上游具体协议、真实平台数据、数据服务条款、访问权限和长期稳定性必须另行验证；不能直接把任意第三方热榜地址填入后宣称兼容。

## 协议 baotuo.hotlist.v1

以下仅为协议说明，不是内置数据，不会写入生产数据库：

~~~json
{
  "schema_version": "baotuo.hotlist.v1",
  "platform_key": "weibo",
  "items": [
    {
      "list_key": "daily",
      "rank": 1,
      "title": "由获准的数据接口返回的标题",
      "url": "https://publisher.example.org/story/1",
      "heat_value": "123.456",
      "heat_unit": "接口原生热度单位"
    }
  ]
}
~~~

请求为无凭据 GET；成功状态必须为 200。响应不得暗中重定向到未经配置的地址。响应体上限 2 MiB，1–1000 个条目，不接受空榜单、重复 JSON 属性、未知属性或同一榜单的重复排名；platform_key 必须匹配来源且为九个候选平台之一。rank 是 1–100000 的 JSON 整数，不接受布尔值或字符串。list_key 为最多 100 字符的稳定标识，title 为 1–1000 字符。原文链接必须为合法匿名公开域名 HTTP(S) 链接，验证时不会自动遍历全部原文链接。

heat_value 和 heat_unit 可以为空，不会补成 0。数值按 Decimal 处理，非负、有限、最多 18 位整数和 6 位小数；不允许 NaN/Infinity。热度原生单位保留，单位不兼容时不计算热度差。排名和热度比较只针对同一来源、同一榜单的上一成功观察，历史查询不能改变比较基准。

URL 配置必须是公开域名、标准 HTTPS 端口，无 userinfo、fragment 或疑似凭据 query。运行时仍逐次执行 DNS/IP/peer/重定向安全检查；配置格式通过不表示可安全访问。不支持 Cookie、API Key URL 参数、登录态或付费墙绕过。需认证的数据服务应后续通过已有凭据管理单独设计，不要把密钥放到此字段。

## 管理员流程

1. 在后台“新闻情报中心 → 来源管理”添加 RSS/Atom 或热榜接口；记录条款地址、处理范围和审核确认。没有接口时不创建示例来源。
2. 新来源为 unverified、停用。验证前审阅出版商、接口服务和平台的数据条款；软件开源许可证不等于平台新闻授权。
3. 点击“验证接口”，或调用 POST /api/v1/news/sources/{source_id}/verify。系统保存一项 system 验证任务及安全日志，执行一次受限网络请求，检查 RSS/Atom 或上述 JSON 协议。
4. 成功后保存验证类型、时间、说明及接口绑定标识，并保持停用；不会保存验证响应中的新闻或快照。管理员明确“启用”后才允许周期或手动采集。
5. 点击“立即采集”使用 POST /sources/{source_id}/crawl 和客户端 request_id；相同请求重试不会重复入队。新闻和快照在队列中事务保存，不以请求排队成功冒充采集成功。
6. 采集失败在来源/任务日志展示安全错误码、状态和时间。普通采集任务可有限自动重试或显式人工重试；验证任务必须重新验证，不会转成新闻采集任务。

修改接口或 RSS 地址、条款或撤销审核会清除验证并停用来源。需要重新审核、验证及启用。验证失败会在配置未变化时撤销旧证据并停用；配置已经变化时不会让旧请求的结果覆盖新来源状态。归档来源保留原有新闻和历史。

## 验证任务恢复

验证最多 90 秒，任务与采集通过同一数据库锁互斥；同一来源已有排队或运行任务时返回 source_busy。验证成功的来源证据和终态日志同一事务提交。

进程崩溃遗留的 system/running、无 background_job 的验证记录超过 150 秒后，由队列发现或下一次来源操作标为 unknown/worker_interrupted。不会自动发送验证请求，不会自动导入新闻。晚到的请求会检查任务所有权和到期时间，不能把已恢复任务改成成功。

## 管理 API

| 方法和相对路径（/api/v1/news） | 用途 |
|---|---|
| GET /dashboard?local_date=2026-12-07 | 数据库汇总上海日期新闻数、热榜观察数、来源数、任务状态、近七日采集量及最新记录 |
| GET /hotlists/platforms | 持久化证据与运行时注册表的状态目录，不发出网络请求 |
| GET/POST /sources | 分页、kind/platform_key/enabled/verification_status 筛选与创建 |
| GET/PATCH/DELETE /sources/{id} | 配置查看、增量编辑和逻辑归档 |
| POST /sources/{id}/verify | 互斥、留痕来源验证，不导入新闻 |
| POST /sources/{id}/crawl | 显式入队采集，request_id 幂等 |
| GET /sources/{id}/logs | 来源范围内分页日志，支持 level |
| GET /tasks/{id} | 任务详情，不存在返回 404 |
| GET /tasks/{id}/logs | 任务范围分页日志 |
| POST /tasks/{id}/retry | 对普通失败采集任务创建重试，不接受验证任务 |

完整字段以 api/openapi.yaml 为准。所有 API 限管理员，写操作复用 CSRF，不回传上游响应正文、凭据或调用栈。

## 当前验收边界

- 单元协议和安全配置测试、隔离 PostgreSQL 的验证/队列/去重/竞态/恢复/API 测试已经实现，HTTP 响应明确为 Mock。
- 页面使用真实本机 Chrome 和临时 PostgreSQL 验收，但新闻字节仍为受控测试输入；不是公网采集或真实平台验收。
- 既有 loopback TCP/TLS 测试是实际本机传输，不是公网新闻来源验收。
- 未验证任何生产热榜端点、公共 RSS、真实新闻 AI Provider 调用、Ubuntu 运行环境或 Docker 部署。
- 本轮官方上游文档查询与公开 GitHub 请求未取得可核验内容；没有据此安装候选采集库、复制第三方代码或新增“已接入”平台。原许可审查表是历史台账，不作为本轮最新漏洞扫描证明。
