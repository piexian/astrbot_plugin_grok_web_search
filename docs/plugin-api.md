# 插件服务接口

从 v1.7.0 起，本插件在 AstrBot 4.30.4 及以上版本提供原生服务 `grok-web-search`。调用方用 `require()` 代替 `get_service()` 获取句柄；原来用 `wait_ready()` 等待配置的地方，改为用 `await service.get_status()` 检查所需能力。五个服务方法都需要 `await`。

## 获取服务

在事件处理函数中按需获取句柄：

```python
service = await self.context.service.require(
    plugin_id="piexian/astrbot_plugin_grok_web_search",
    service_id="grok-web-search",
    timeout=2,
)
status = await service.get_status()
features = (await service.capabilities())["features"]
```

宿主在提供方的 `initialize()` 成功返回后发布服务。`require()` 只等待注册，不等待业务配置就绪，默认最多等 5 秒；`timeout=0` 表示立即尝试。

等待超时或调用已卸载的旧句柄时，宿主会抛出 `astrbot.api.star.ServiceUnavailableError`。如果在插件生命周期回调中获取尚未注册的服务，宿主会立即抛出同一异常。提供方重载后，需要重新获取句柄。

插件 v1.7.0 正式发布后，如果调用方必须依赖本服务才能加载，可在自己的 `metadata.yaml` 中声明：

```yaml
dependencies:
  piexian/astrbot_plugin_grok_web_search: ">=1.7.0,<2"
```

可降级的功能可以省略 `dependencies`，在获取和调用时处理 `ServiceUnavailableError`。如需类型提示，可将[契约存根](../contract/grok-web-search/__init__.pyi)复制到调用方的类型检查路径，仅在 `TYPE_CHECKING` 下导入 `GrokSearchService`。

## 状态与能力

`get_status()` 在本地读取配置，不联网，不返回密钥、请求头或配置原文：

- `search_ready`：已配置 Grok 端点和密钥；`fetch_ready` 还要求开启 `enable_fetch`。
- `image_search_ready`：至少一家搜图后端有非空字符串密钥。
- 任一能力满足配置条件时，`ready=True`、`state="ready"`、`reason=None`；否则为 `False`、`"unavailable"`、`"not_configured"`。
- `config_errors` 列出解析失败的扩展配置，例如 `invalid_extra_body` 或 `invalid_extra_headers`。

`capabilities()` 始终返回 `{"features": ["web.search", "web.fetch", "image.search"]}`。实际调用请检查所需能力，而不是仅检查总的 `ready`。

## 业务方法

```python
await service.search(
    query,
    images=None,            # 可选 base64 图片列表（多模态搜索）
    search_depth="basic",   # basic / advanced / deep
    max_results=7,          # 目标来源数，规范化为 5-20
    topic="general",        # general / news
    days=0, time_range="", start_date="", end_date="",
    system_prompt=None,     # None 使用配置/内置默认提示词
)
```

搜索沿用配置的 Chat / Responses 协议，服务不增加重试。HTTP 或网络错误直接返回，可重试的 HTTP 200 空响应沿用共享的 `max_retries` 和 `retry_delay`。成功时返回 `ok / content / sources / raw / model / usage / elapsed_ms / retries`，失败时返回 `ok=False` 和 `error`。`system_prompt` 只接受字符串或 `None`。

```python
await service.fetch(url)  # -> API 原有字典：ok / content / model / usage / elapsed_ms
```

抓取开关关闭时，调用会被拒绝，业务错误码为 `feature_disabled`。非空 URL 格式错误或扩展配置无效时，返回 `ok=False`，`error_kind` 分别为 `invalid_url` 或 `invalid_config`。

```python
await service.reverse_image_search(
    images,                 # base64 图片列表
    use_serpapi=False,      # Google Lens（SerpAPI，收费）
    use_saucenao=False,     # SauceNAO（收费）
)
```

返回 `requested / serpapi / saucenao / notes / evidence_text`。两个收费后端默认关闭，只有调用方显式启用且配置了密钥的后端才会收到图片。如果只有一家配置了密钥，另一家被选中时会跳过，并在 `notes` 中说明。

## 业务错误

业务调用被拒绝时抛出 `PluginServiceError`（`RuntimeError` 子类），其 `code` 为 `not_ready`（缺少所需配置）、`feature_disabled`（抓取开关关闭）或 `invalid_request`（参数无效）。调用方可先捕获宿主的 `ServiceUnavailableError`，再按业务异常的 `code` 处理。上游请求失败沿用各方法的结果字典。
