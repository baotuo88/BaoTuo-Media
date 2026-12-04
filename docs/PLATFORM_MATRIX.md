# 平台矩阵与人工发布策略（V1）

> 平台规则和规格会变化。表中是产品支持策略，不是对第三方当前 API 权限的保证。每个平台上线前应在官方创作后台核验格式和发布入口。

## 国内平台

| 平台 | V1 内容类型 | V1 输出 | 发布方式 |
|---|---|---|---|
| 微信公众号 | 长文/图文 | HTML、Markdown、图片包 | 手动粘贴/上传；可选官方草稿接口需单独授权 |
| 小红书 | 图文笔记 | 标题、正文、标签、图片顺序、封面 | 手动发布 |
| 知乎 | 文章/回答 | Markdown、纯文本、图片包 | 手动发布 |
| 今日头条 | 图文 | HTML/Markdown/TXT | 手动发布 |
| 微博 | 短文/长文 | 纯文本、话题、图片 | 手动发布 |
| 百家号 | 图文 | HTML/TXT、图片包 | 手动发布 |
| B站 | 动态/专栏/视频描述 | Markdown/纯文本、封面 | 手动发布 |
| 抖音 | 视频描述/图文素材 | 标题、描述、话题、素材包 | 手动发布 |
| 视频号 | 视频描述/图文素材 | 标题、描述、封面、素材包 | 手动发布 |
| 掘金 | 技术文章 | Markdown | 手动发布 |
| CSDN | 技术文章 | Markdown/HTML | 手动发布 |
| 快手 | 视频描述/图文素材 | 标题、描述、话题、素材包 | 手动发布 |

## 海外平台

| 平台 | V1 内容类型 | V1 输出 | 发布方式 |
|---|---|---|---|
| X | 短帖/线程 | 纯文本、线程拆分、图片 | 手动发布 |
| LinkedIn | 专业动态/长文草稿 | 纯文本/Markdown、图片 | 手动发布 |
| Medium | 长文 | Markdown/HTML | 手动发布 |
| Dev.to | 技术文章 | Markdown + front matter | 手动发布 |
| Reddit | 帖子/讨论 | 标题、正文、subreddit 提示 | 手动发布 |
| Substack | Newsletter | Markdown/HTML | 手动发布 |
| WordPress | 博客文章 | Markdown/HTML/图片包 | 手动发布；后续可评估官方 REST API |
| YouTube | 视频标题/描述/标签 | TXT/JSON/封面包 | 手动上传 |
| TikTok | 视频标题/描述/话题 | TXT/素材包 | 手动发布 |
| Instagram | 图文 caption/素材 | 纯文本/图片包 | 手动发布 |
| Facebook | 帖子/图片说明 | 纯文本/图片包 | 手动发布 |

## 平台能力分级
- `manual_export`: 生成可复制/下载的内容包。
- `official_api_draft`: 仅在平台官方 API 权限明确后实现草稿上传。
- `official_api_publish`: 仅在官方 API 权限明确且用户显式启用后实现发布。
- `browser_automation`: V1 不实现。不得默认读取用户浏览器 Cookie 或自动模拟操作。

## 平台约束元数据
每个平台的限制必须存为可更新配置：
- `title_max_length`
- `body_max_length`
- `tag_max_count`
- `image_aspect_ratios`
- `image_max_count`
- `supported_media`
- `notes`
- `source_url`
- `verified_at`

不确定的限制字段留空，不得凭印象硬编码。UI 应显示“以平台发布页提示为准”。

## 人工发布清单示例
- 标题是否符合平台规范？
- 图片是否清晰且拥有使用权？
- 正文是否包含不适合该平台的外链/敏感内容？
- 话题/标签是否正确？
- 是否检查 AI 生成事实、引用、版权和个人信息？
- 是否在平台后台预览？
- 是否由用户本人点击最终发布？
