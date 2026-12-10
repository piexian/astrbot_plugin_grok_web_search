<!-- 更新日志只记录插件用户最终可见的功能变化和插件运行行为变化；仓库整理、开发工具、测试、文档与 CI 等内部改动不记录，未发布版本的中间开发过程和阶段性修复不单独记录，按最终交付的插件用户可见行为归纳。 -->

## [1.7.0] - 未发布

### Changed

- 本版不再兼容 AstrBot 4.30.3 及更早版本。请先将 AstrBot 升级到 4.30.4 或更高版本，再升级插件；暂时不能升级宿主的用户可以继续使用[已发布的 v1.6.7](https://github.com/piexian/astrbot_plugin_grok_web_search/releases/tag/v1.6.7)。
- 插件间调用改用 `await context.service.require("piexian/astrbot_plugin_grok_web_search", "grok-web-search")`，不再提供 SDK v1 的 `get_service()` 或 `wait_ready()`。取得句柄后用 `await service.get_status()` 查询配置；卸载或重载后重新获取句柄。见[迁移说明](docs/plugin-api.md)。

### Added

- `grok_web_search` 和 `grok_web_fetch` 支持按次传入 `background_task: true`。AstrBot 提交后返回任务 ID，完成后用结果唤醒原会话；默认或当前上下文不能直接回复用户时，工具仍在前台返回结果。

### Removed

- 移除独立 `grok-search` Skill。升级时只停用能确认由旧版插件安装的本地副本，保留文件和私有配置；无法确认来源的自定义副本由管理员处理。

## [1.6.7] - 2026-10-05

### Fixed

- HTTP 200 但正文为空时进行有限重试；明确拒答、HTTP 400 和权限错误不重试。
- LLM Tool 图片输入支持本地路径、Data URI、base64 和列表形式，避免图片参数被静默丢弃。
  
## [1.6.6] - 2026-10-05

### Fixed

- 修复 Grok Web 不支持 `x_search` 导致的 400 请求错误。
- 新增 `enable_x_search` 请求设置，默认关闭；开启后才附加 `x_search` 工具。

## [1.6.5] - 2026-10-04

### Changed

- 默认模型改为 `grok-4.20-multi-agent-0309`。
- Chat Completions 请求同步声明 `web_search` 和 `x_search` 工具，适配 grok2api Console 联网搜索。

## [1.6.4] - 2026-10-03

### Added

- **文中引用角标**：AI 在正文中插入的 `[[1]](url)` / `[1](url)` / `[1]` / `【1】` 渲染为上标数字角标，不再原样输出长网址；裸 URL 与网址型链接文字缩短为域名；未传入来源时卡片底部附「文中引用」紧凑列表（编号 + 缩短网址）
- Markdown 渲染增强：`###` 面板内小标题、嵌套 / 有序列表对齐、表格、分隔线、`[链接](url)`、代码块语言标签、引用内粗体 / 行内代码；英文单词整体换行、中文标点避头；剔除字体不支持的 emoji

### Changed

- **图片卡片模板改版**：页眉改为插件 logo + 名称 + 生成时间 + 版本号徽章，替换原 `GROK_DATA_STREAM` / `SYS.STATUS` 装饰；页脚新增插件仓库地址，模型 / 耗时 / token 字号与对比度提升；版本号与仓库地址自动读取 `metadata.yaml`
- 卡片默认 2x 超采样输出，超出像素上限时自动退回 1x；行高、段落间距、引用块背景与暗色对比度优化，去除面板尾部多余空白
- **字体切换为 Sarasa Term Slab SC Unhinted**：外观与 hinted 版一致，光栅化约快 4 倍（实测单张卡片 1.3s → 0.5s），下载包由约 66MB 降至约 48MB；已安装旧版 hinted 字体的用户先继续使用旧字体，后台自动升级成功后再清理旧文件，升级失败保留旧字体不影响出图
- 卡片 PNG 保存去掉 `optimize=True`（每张约省 0.4s，体积仅增约 2%，画质无损）

### Fixed

- 字体分段下载支持断点续传：单个分段遇到断流 / 连接重置 / 5xx 时从已收字节处续传（最多 3 次），不再因一次网络抖动放弃整个下载源；4xx 与 Content-Range 不符等协议错误仍立即换源

## [1.6.3] - 2026-09-30

### Added

- **插件服务接口 SDK v1**：新增 `public_api.py` 门面，其他插件可在同进程通过原生发现 `get_service(api_version=1)` 复用搜索、网页抓取与反向搜图，业务路径与指令 / LLM Tool / Skill 完全一致，不叠加额外网络、重试或费用策略
- 服务契约：`get_status` / `capabilities` / `wait_ready` 为本地无网络副作用的快照，含 `instance_id`、`search_ready` / `fetch_ready` / `image_search_ready` 与 `config_errors`；只接受真正的 `int` 1 版本号，其他值抛 `code=unsupported_version`
- 服务生命周期：插件重载后旧实例永久失效（`code=service_closed`），`terminate` 先停用再关闭；门面不透传原始配置、API Key、`extra_headers` 或内部对象
- SDK 使用文档 `docs/plugin-api.md` 与 README 调用示例

### Changed

- 网页抓取编排抽到 `tool/fetch_service.py`，LLM Tool 与 SDK 门面共用同一入口（本地 URL 校验、扩展参数配置校验、超时归一化、API 分发），两个入口的拦截语义一致；Tool 继续返回面向模型的字符串，SDK 返回完整结构化字典
- 反向搜图凭证不再经 `str()` 强转，统一由 `tool/image_search.normalize_image_search_key` 判定，指令、LLM Tool、Skill 与 SDK 判定一致

### Fixed

- 抓取 URL 校验收紧：拒绝非 http/https、缺主机名、含空白或控制字符、非数字及越界端口（此前仅前缀判断即放行）
- 抓取超时归一化：非法或过小的 `timeout_seconds` 回落默认值，不再把异常值直接透传给 API
- SDK `fetch` 在 `enable_fetch` 关闭时优先返回 `code=feature_disabled`，不再被"缺少 base_url/api_key"掩盖
- SDK `search` 在派发前校验 `query`、`images` 与 `system_prompt`，非法参数返回 `code=invalid_request` 而非进入下游
- 空白或非字符串的 SerpAPI / SauceNAO Key 不再被判为已配置（此前纯空格 Key 会让后端照常发起付费请求），帮助文本与就绪状态同步修正

## [1.6.2] - 2026-09-23

### Changed

- **共享核心统一**：配置映射/默认值与搜索编排抽取到 `tool/config.py`、`tool/search_service.py`，Skill 不再维护第二份 HTTP/SSE/来源解析实现；Chat 与 Responses 协议差异仍留在各自适配器
- **Skill 自包含安装**：安装包内含同一源码生成的 `tool/`、`api/` 代码包（固定清单），脱离仓库路径可运行；同步与打包按清单校验，缺失即失败并保留原可用安装
- **字体下载重构**：下载源扩展为 NJU → 清华 TUNA → astrdark 加速 → GitHub 直连；每个源在同一轮内完成 7z 魔数、长度与 SHA256 校验，坏包立即换源；资产记录优先官方 Release 元数据，不完整时回退内置已核验记录而非放宽校验
- **渲染异步化**：卡片渲染移入线程池并串行化，不再阻塞事件循环；主题配色改为单次渲染上下文，消除全局 THEME 串扰
- **宿主请求头可选注入**：插件入口尝试取 AstrBot 通用头（如 UA）传给共享请求层，覆盖搜索、抓取与 `/v1/models` 连通性检查（含流式/重试）；优先级为宿主默认头 < `extra_headers` < 固定鉴权头，字段名大小写不敏感；接口缺失时静默跳过、不影响请求

### Fixed

- Skill 搜索/抓取请求现在使用插件代理配置（此前仅反向搜图接入）
- Skill 显式 `--model` 优先于 quick/detailed/deep 模型配置（此前被覆盖）
- Skill 正确解析 JSON 文本形态的 extra_body / extra_headers 配置；受保护请求头（Authorization / Content-Type）与插件共用同一构造规则
- Skill `--base-url` / `--api-key` 与 `GROK_BASE_URL` / `GROK_API_KEY` 单次覆盖真正生效（此前仅参与校验，请求仍读配置值）
- Responses API 相同 URL 的重复 citations 合并为单一来源（插件与 Skill 一致）
- Skill 安装失败不再连带卸载原本可用的 LLM Tool；仅安装成功后才切换到 Skill
- Skill 安装/升级保护已安装目录与持久化目录的用户私有配置：安装态修改优先于旧持久化副本，失败回滚到原安装
- 安装态脚本本地配置缺失时回落到插件持久化 skill 私有配置（`plugin_data`），不依赖重新安装
- 损坏字体缓存清理后照常进入多源下载链，不再误入解压缺失路径
- 字体解压/校验/发布改在作业独立 staging 完成，失败或取消回滚旧字体，不遗留半套字体
- 字体发布备份先写临时文件再原子改名：备份写坏不再覆盖完好的原字体；发布临时/备份文件按作业 id 隔离并回收超龄残留
- Skill 快照 symlink 与受管目录链 symlink 不再被跟随写出；清理只作用于快照记录的受管文件
- terminate 改为协作停止 + 有界等待字体线程退出，修复任务遗留；插件卸载/重载互不干扰
- 卡片渲染取消后等线程写完再传播，重复取消不会提前释放串行化信号量；取消期间渲染线程自身失败不再替换取消语义
- 共享网页抓取保留服务端 `model` / `usage`，恢复 Skill 默认诊断 JSON 契约；`--output llm` 仍排除诊断元信息
- `grok_web_fetch` 工具对无效的扩展参数配置返回明确错误，不再静默忽略

### Removed

- 移除 `set_logger` 日志注入链；`tool/font_loader` 直接使用宿主 `astrbot.api.logger`，共享核心与 Skill 包保持宿主无关


## [1.6.1] - 2026-09-23

### Changed

- 统一搜索证据规则与深度引导，明确搜索、网页读取和反向搜图的适用场景
- LLM 工具始终保留可用来源，展示开关和数量上限仅影响指令结果

### Added

- Skill 新增 `--output llm` 精简输出；默认 JSON 输出保持兼容

### Fixed

- Skill 搜索正确使用自定义提示词，Responses 配置下的网页读取使用正确响应解析器
- 网页读取保留正文中的 JSON 示例，并清理首尾终端装饰，避免原始诊断信息进入模型上下文


## [1.6.0] - 2026-09-23

### Added

- **反向搜图**：新增 SerpAPI Google Lens 与 SauceNAO 双后端。图片上传后按原图检索（Lens 首轮不带文字条件，避免主模型猜测的角色名污染检索），候选来源作为证据交给 Grok 核验
- LLM Tool `grok_web_search` 新增 `use_serpapi` / `use_saucenao` 参数
- `/grok` 指令新增 `--serpapi` / `--saucenao` / `--all` / `--depth <级别>` / `--` 参数；`--all` 等价于两家后端全开 + deep 深度
- Skill 脚本同步支持 `--serpapi` / `--saucenao` / `--all`；与 `--fetch-url` 组合时本地报错
- 新增「反向搜图设置」配置组：两家 API Key、单图超时（默认 30 秒）、单次图片上限（默认 3 张）
- 无有效图片时本地拦截反向搜图，不产生任何 API 消耗；单后端失败不影响另一家结果；搜图调用不自动重试，并沿用代理配置
- 新增单元测试（40 项，含 main.py 导入接线静态检查）并接入 CI（pytest）
## [1.5.1] - 2026-08-01

### Fixed
- **卡片渲染正文成“文字墙”**：`/grok` 内置提示词原先一律禁止 Markdown，与图片卡片渲染器（按标题分面板）的格式需求冲突，导致卡片正文渲染成一整块纯文本。现按渲染目标自动选择内置提示词：卡片模式请求结构化 Markdown（`##` 标题 + 列表 + 粗体），文本模式保持纯文本
- **中转端点装饰行泄漏**：新增 `strip_stream_decorations()` 保守清理中转/转发端点可能泄漏进正文的 `GROK DATA STREAM` / `SYS.STATUS` / `MODEL ::` / `耗时 · tokens` 等终端装饰行（仅动首尾，中间正文不改）
- **`grok_web_fetch` 工具返回污染上下文**：移除工具返回中追加的 `---\n耗时: Xms` 后缀，该元信息仅对用户有意义，不应进入主模型上下文
- **卡片降级文本裸 Markdown**：卡片模式（`render_as_image`）下若卡片渲染/发送失败而降级为文本发送，原先会把结构化 Markdown 原样吐到不渲染 Markdown 的渠道。新增 `markdown_to_plain()` 在该降级路径轻量剥离标记，并以 `markdown_plain_fallback` 配置项作为开关（默认 true，若误伤可关闭）；文本模式不剥离，避免误伤纯文本 content

### Changed
- **移除硬编码纯文本返回提示**：删除 `grok_web_search` 工具结果中强制主模型“使用纯文本回复”的追加提示，避免与主模型自身格式策略冲突
- **提示词常量集中**：新增 `CMD_CARD_SYSTEM_PROMPT` / `CMD_TEXT_SYSTEM_PROMPT` 常量，`/grok` 指令不再内联硬编码提示词
- **来源链接统一去重**：在共享出口 `parse_sources_from_message()` 对 `sources` 按 url 保序去重（并跳过空白 url），指令 / 工具 / 卡片 / Skill 四条下游一次到位，消除原先仅 `extract_urls` 回退分支去重、主列表不去重的不一致
- **装饰行识别数据驱动化**：`strip_stream_decorations()` 的装饰行判定改为结构模式（方括号内含 `GROK` 字样 / `SYS.STATUS:` / `MODEL ::` / 计量行），容忍拼写与格式变体（如 `GROK_DATA_STREAM`、拼错的 `STREAN`）；清理激进度经 `max_lines` 参数集中可调，并抽出 `_is_stream_head()` / `_is_stream_tail()` 辅助判定
- **Skill CLI 来源去重对齐**：`skill/scripts/grok_search.py` 的 sources 收集镜像 `parse_sources_from_message()` 的 dict 校验 + url 去重逻辑，CLI 与插件输出行为一致

## [1.5.0] - 2026-05-21

### Added
- **三种搜索模式**：快速(quick)、详细(detailed)、深度(deep)，`search_depth` 参数控制，配置中可为每种模式指定独立模型（`quick_model`/`detailed_model`/`deep_model`）
- **扩展搜索参数**：`grok_web_search` LLM Tool 新增 `search_depth`、`max_results`、`topic`、`days`、`time_range`、`start_date`、`end_date` 参数
- **时间约束自动填充**：`build_search_time_constraints()` 根据参数自动计算时间窗口，`topic=news` 默认最近 7 天
- **SSE 响应格式开关**：`enable_stream` 配置项，启用后请求 Server-Sent Events 响应并聚合解析最终结果
- **共享规范化函数**：`normalize_search_options`、`resolve_mode_model`、`resolve_reasoning_params`、`resolve_search_mode`

### Changed
- **推理参数内部化**：`enable_thinking`/`thinking_budget` 配置移除，改为根据 `search_depth` 自动设置 `reasoning_effort`
- **工具描述更新**：`grok_web_search`/`grok_web_fetch` 文档字符串更新为英文，精简冗余描述

### Removed
- **内置供应商支持**：移除 `use_builtin_provider`、`provider` 配置及 `_do_search_via_builtin_provider` 方法
- **HTTP 会话复用**：移除 `reuse_session` 配置及插件级 `_session` 成员

## [1.4.1] - 2026-05-05

### Added
- **合并转发**：`send_as_forward` 配置项，OneBot v11/aiocqhttp 平台下 `/grok` 结果以合并转发发送，其他平台自动降级
- **配置迁移**：`_migrate_legacy_config()` 自动将旧版平铺配置迁移到新版分组结构

### Changed
- **配置 Schema 重构**：平铺式配置重组为分组结构（`provider_settings` / `connection_settings` / `request_settings` / `output_settings` / `tool_settings` / `advanced_settings`），旧版平铺键保留 `invisible` 以兼容
- **配置读取统一**：`_cfg()` 方法按 `CONFIG_PATHS` 映射分层读取配置，带默认值回退
- **图片 Base64 转换重构**：`_append_image_base64()` 统一处理 Image 组件、base64://、data:image/、http(s)://、本地路径五种来源
- **引用消息解析增强**：优先使用 astrbot 新版 `quoted_message_parser`，失败时回退 `chain_parser`

## [1.4.0] - 2026-05-01

### Added
- **代理支持（字体下载）**：`font_loader` 新增 `set_proxy()` / `_urlopen()` 包装，字体初始化时自动从插件 `proxy` 配置注入代理，在受限网络环境下也能正常下载 Sarasa Gothic 字体
- **`tool/__init__.py` 公开导出**：re-export `tool.tool` 中的 22 个常用符号，`skill/scripts/grok_search.py` 可直接 `from tool import ...` 而无需 ImportError

### Changed
- **代码重构（18 项优化）**：将大量重复逻辑提取为独立辅助函数（`build_user_content`、`safe_number`、`resolve_system_prompt`、`is_safe_url` 等），减少代码重复；`_do_search` 拆分为内置供应商与 HTTP 两个分支
- **`font_loader` 独立模块**：从 `card_render.py` 提取为 `tool/font_loader.py`，自动发现最新版本、多线程分段下载、自动解压；所有 `urlopen` 调用均通过 context manager 管理，避免连接泄漏
- **CI 工作流**：切换为代码质量检查工作流（Lint/Syntax/Metadata），修复 isort/UP037 问题
- **依赖声明**：将运行时依赖从 `metadata.yaml` 迁移到 `requirements.txt`，去除 aiohttp/Pillow 重复声明
- **`terminate()` 行为修正**：不再对 `asyncio.to_thread` 包装的字体初始化任务调用 `cancel()`（无法终止底层线程），改为 detach 让其自行结束

### Fixed
- **冗余 `isinstance` 检查**：`grok_chat.py` 和 `grok_responses.py` 中对 `IMAGE_UNSUPPORTED_ERROR` 的 `isinstance(x, dict) and x is ...` 改为单纯 `is` 同一性比较
- **`subprocess` 安全告警**：`_extract_7z` 改用 `shutil.which()` 解析 7z/7za 绝对路径，消除 PATH 注入风险

## [1.3.1] - 2026-04-12

### Fix
-修复了会误把指令和唤醒词当成消息发给api的问题

## [1.3.0] - 2026-03-17

### Added
- **搜索结果图片卡片渲染**：新增 `card_render.py`，基于 Pillow 纯本地渲染，将搜索结果渲染为面板式深色/浅色卡片图片
  - 支持 Markdown 子集：标题、列表、代码块、引用、**粗体**、`行内代码`
  - 每个标题自动分割为独立面板，圆角矩形 + 科技青竖条装饰
  - 来源链接单独以文本消息发送（可点击/复制）
- **日/夜自动主题**：`card_theme` 配置项支持 `auto`（7:00-18:00 浅色，其余深色）、`dark`、`light`
- **字体自动下载**：首次使用时从清华镜像自动下载 Sarasa Term Slab SC 字体（7z），解压后保留所需 ttf
- **自定义字体**：在字体目录放入自定义 .ttf 文件即可替代默认字体
- **`render_as_image` 配置项**：图片卡片渲染开关（默认关闭）
- **`card_theme` 配置项**：卡片主题选择（auto/dark/light）
- **行内代码渲染**：`` `code` `` 以带背景色的药丸样式渲染

### Changed
- 项目文件重构：API 客户端移入 `api/` 子目录，工具模块移入 `tool/` 子目录
- 字体存储路径为 `data/plugin_data/{plugin_name}/font/`，不再随插件源码

## [1.2.0] - 2026-03-17

### Added
- **Responses API 支持**：新增 `grok_responses.py` 模块，支持 xAI `/v1/responses` 接口（PR #5 by [@Stonesan233](https://github.com/Stonesan233)）
- **`use_responses_api` 配置项**：切换 Chat Completions / Responses API 模式
- **x_search 工具**：同时启用 `web_search` 和 `x_search`，支持 X/Twitter 平台搜索
- **`proxy` 配置项**：支持 HTTP 代理（应用于连通性检查和搜索请求）
- 官方错误码友好提示（400-429）
- **`grok_web_fetch` LLM Tool**：网页内容抓取工具，将 URL 转为结构化 Markdown，利用 Grok 联网能力实现
- **`enable_fetch` 配置项**：网页抓取工具开关（默认关闭），关闭时初始化阶段直接卸载工具
- **时间注入**：搜索时自动注入当前日期、星期、时间、时区上下文，提升时效性查询准确度
- **Retry-After 解析**：429 错误时优先使用服务端 `Retry-After` 头指定的等待时间（支持秒数和 HTTP 日期格式）
- Skill 脚本适配 Responses API，通过读取插件配置 `use_responses_api` 自动切换 API 模式
- Skill 脚本新增 `--fetch-url` 抓取模式，利用 Grok 联网能力将网页转为结构化 Markdown

### Changed
- **架构重构**：提取共享代码到 `tool.py`（常量、工具函数、重试逻辑、响应解析等），`grok_client.py` 重命名为 `grok_chat.py`
  - `grok_chat.py`：Chat Completions API（747→287 行）
  - `grok_responses.py`：Responses API（440→263 行）
  - `tool.py`：共享工具模块（338 行）
- LLM Tool 描述优化，明确多模态和 X 平台搜索能力
- **搜索提示词增强**：广度优先→深度优先搜索策略，优先权威来源，支持中英双语搜索
- `extra_body` / `extra_headers` 配置改为 JSON 编辑器模式，默认为空
- `retry_delay` hint 更新以反映 Retry-After 优先策略
- **工具按需加载**：`enable_skill` / `enable_fetch` 在初始化时直接从全局注册表卸载不需要的 LLM Tool，而非每次请求时移除

### Fixed
- 图片格式自动检测与转换：通过 PIL（优先）或魔数字节识别图片格式（JPEG/PNG/GIF/WebP），不支持的格式自动转换为 PNG/JPEG；无法识别时直接报错并给出友好提示
- 添加 `detail: "high"` 参数以获得更好的图片理解效果

## [1.1.0] - 2026-03-13

### Added
- **图片搜索**：`/grok` 指令、`grok_web_search` LLM Tool、Skill 脚本均支持图片输入
- `/grok` 指令：自动提取用户消息中的图片，支持直接发送图片、回复带图片的消息、QQ 转发消息（嵌套）
- `/grok` 指令：自动提取回复消息和转发消息中的文本内容作为查询上下文
- `grok_web_search` LLM Tool：新增 `image_urls` 参数，支持传入图片 URL 或 base64 链接
- `grok_web_search` LLM Tool：自动提取用户消息中的图片和文本上下文
- Skill 脚本：新增 `--image-files` 参数，支持传入本地图片文件路径
- `grok_chat.py`（原 `grok_client.py`）：`grok_search()` 支持 `images` 参数，构建 OpenAI 接口的`image_url` 消息

### Changed
- CI 工作流改为自动修复模式：`ruff format` + `ruff check --fix`，格式变更自动提交


<details>
<summary>历史版本</summary>

## [1.0.9] - 2026-03-11

### Fixed
- 修复 `/grok` 指令关键词含空格时只取第一个词的问题（如 `/grok 1 2 3` 只搜索 `1`）
- 使用 AstrBot 框架的 `GreedyStr` 类型捕获命令后的完整文本

## [1.0.8] - 2026-03-08

### Changed
- Skill 安装改用 `SkillManager.install_skill_from_zip()` 官方接口，正式注册到 `skills.json` 配置
- Skill 卸载改用 `SkillManager.delete_skill()` 官方接口，同步清理目录和配置
- Skill 首次迁移从移动改为复制，插件源目录始终保留原始副本
- 移除手动路径管理回退逻辑，统一依赖 SkillManager API

## [1.0.7] - 2026-03-04

### Added
- 新增 JSON 响应降级处理：当内置供应商返回非 JSON 格式时，自动提取纯文本和 URL 作为来源，不再直接报错
- 新增 `_try_parse_json_response()` 方法：支持解析多种格式（纯 JSON、Markdown 代码块、混合文本中的嵌套 JSON）
- 新增 `_extract_sources_from_text()` 方法：从非 JSON 文本中提取 URL 作为来源

### Changed
- `/grok` 指令提示词改为英文指令 + JSON 格式 + 中文回复要求（专有名词保留原文）
- LLM Tool 和 Skill 提示词保持英文 + JSON 格式（无语言要求）
- JSON 解析改用 `json.JSONDecoder().raw_decode` 支持嵌套结构，避免正则截断问题

### Fixed
- 修复混合文本中嵌套 JSON 解析失败的问题
- 修复内置供应商返回非 JSON 时用户看到"获取到非 JSON 文本"错误的问题

### Security
- URL 协议白名单校验：仅允许 `http`/`https`，拒绝 `javascript:`、`data:`、`file:` 等协议
- URL 长度限制：最大 2048 字符
- URL 控制字符过滤：拒绝包含 ASCII 控制字符的 URL
- 错误响应检测：识别 rate limit、unauthorized 等错误模式，避免将错误文案误判为成功

## [1.0.6] - 2026-02-21

### Added
- 新增 `astrbot_version` 元数据字段：声明最低 AstrBot 版本要求 (>=4.9.2)
- 新增 `support_platforms` 元数据字段：声明支持的平台（空数组表示全平台支持）

### Changed
- 适配 AstrBot PR #5235 插件元数据规范，支持版本兼容性检查

## [1.0.5] - 2026-02-12

### Added
- 新增 `use_builtin_provider` 配置项：支持使用 AstrBot 自带供应商
- 新增 `provider` 配置项：选择已配置的 LLM 供应商（仅当启用自带供应商时生效）
- 新增 `max_retries` 配置项：最大重试次数（默认: 3，支持滑块调节 0-10）
- 新增 `retry_delay` 配置项：重试间隔时间（默认: 1 秒，支持滑块调节 0.1-5 秒）
- 新增 `retryable_status_codes` 配置项：可重试的 HTTP 状态码列表（默认: 429, 500, 502, 503, 504）
- 新增 `custom_system_prompt` 配置项：自定义系统提示词（支持多行编辑器）
- `/grok` 指令使用独立的中文系统提示词，要求使用中文回复
- `/grok help` 显示当前配置状态（供应商来源、模型、提示词类型）
- 支持延迟初始化：启用自带供应商时，在 AstrBot 加载完成后初始化

### Changed
- 当启用自带供应商时，自动使用供应商默认模型和参数（不覆盖 model/reasoning 等字段）
- 重试功能仅对 `/grok` 指令启用，LLM Tool 不再自动重试（由 AI 自行决定是否重新调用）
- `retryable_status_codes` 仅对自定义 HTTP 客户端生效，内置供应商使用异常重试机制
- 内置供应商重试延迟改为线性退避策略（`retry_delay * attempts`），与外部客户端行为一致
- 配置项描述和提示信息拆分为 `description` + `hint`，提升可读性
- 简化 `max_retries` / `retry_delay` 配置解析逻辑，由 UI 滑块约束输入范围

### Fixed
- 修复 `/grok` 指令发送失败后 LLM 兜底重复调用 `grok_web_search` 的问题
- 修复自定义供应商模式下 `/grok help` 仍显示内置供应商名称的问题


## [1.0.4] - 2026-02-03

### Added
- 兼容 SSE 流式响应：自动检测并解析 `text/event-stream` 格式的响应，合并所有 chunk 内容后返回
- 新增 `enable_thinking` 配置项：是否开启思考模式（默认开启）
- 新增 `thinking_budget` 配置项：思考 token 预算（默认 32000）

### Changed
- 默认模型从 `grok-4-expert` 改为 `grok-4-fast`
- 开启思考模式时自动添加 `reasoning_effort: "high"` 和 `reasoning_budget_tokens` 参数

## [1.0.3] - 2026-02-02

### Added
- 新增 `reuse_session` 配置项：复用 HTTP 会话，高频调用场景可开启以减少连接开销（默认关闭）

### Changed
- `parse_json_config()` 不再直接输出到 stderr，改为返回错误信息由调用方通过 logger 记录
- `grok_search()` 支持传入外部 `aiohttp.ClientSession` 以复用连接
- 所有错误信息改为中文友好提示，包含具体原因和解决建议
- 异常处理细化：捕获具体异常类型，记录详细解析失败原因

### Fixed
- 修复 JSON 配置解析失败时日志绕过 AstrBot logger 的问题

### Security
- `extra_body` 保护关键字段（`model`、`messages`、`stream`）不被覆盖
- `extra_headers` 保护关键请求头（`Authorization`、`Content-Type`）不被覆盖

## [1.0.2] - 2026-02-02

### Changed
- 启用 Skill 时自动禁用 LLM Tool，避免 AI 重复调用

### Added
- 新增 `show_sources` 配置项：控制是否显示来源 URL（默认关闭）
- 新增 `max_sources` 配置项：控制最大返回来源数量

### Changed
- LLM Tool 返回结果改为纯文本格式（无 Markdown）
- Grok 提示词添加禁止返回 Markdown 格式的要求

## [1.0.0] - 2026-02-02

### Added
- `/grok` 指令：直接执行联网搜索
- `grok_web_search` LLM Tool：供 LLM 自动调用
- Skill 脚本支持：可安装到 skills 目录供 LLM 脚本调用
- 配置项支持：
  - `base_url`: Grok API 端点
  - `api_key`: API 密钥
  - `model`: 模型名称
  - `timeout_seconds`: 超时时间
  - `extra_body`: 额外请求体参数
  - `extra_headers`: 额外请求头
  - `enable_skill`: Skill 安装开关
- GitHub Issue 模板（Bug 报告、功能请求）
- GitHub Actions CI 配置（ruff lint + format check）

### Security
- JSON 响应解析异常处理
- API 错误和空响应检测
- Skill 安装 symlink 安全检查
- 占位符 URL/API Key 过滤

</details>
