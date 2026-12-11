"""Grok 搜索插件的原生服务实现。"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from .service_protocol import GrokSearchService
from .tool.config import parse_json_setting
from .tool.image_search import normalize_image_search_key
from .tool.tool import normalize_api_key, normalize_base_url

if TYPE_CHECKING:
    from .main import GrokSearchPlugin


class PluginServiceError(RuntimeError):
    """服务调用的业务错误，code 标明拒绝原因。"""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(message)


class GrokSearchServiceImpl(GrokSearchService):
    """使用插件当前配置和共享的业务方法执行服务调用。"""

    def __init__(self, plugin: GrokSearchPlugin) -> None:
        self._plugin = plugin

    async def get_status(self) -> dict[str, Any]:
        search_ready = self._search_ready()
        image_search_ready = self._image_search_ready()
        ready = search_ready or image_search_ready
        return {
            "state": "ready" if ready else "unavailable",
            "ready": ready,
            "reason": None if ready else "not_configured",
            "search_ready": search_ready,
            "fetch_ready": search_ready
            and bool(self._plugin._cfg("enable_fetch", False)),
            "image_search_ready": image_search_ready,
            "config_errors": self._config_errors(),
        }

    async def capabilities(self) -> dict[str, Any]:
        return {"features": ["web.search", "web.fetch", "image.search"]}

    def _search_ready(self) -> bool:
        base_url = self._plugin._cfg("base_url", "")
        api_key = self._plugin._cfg("api_key", "")
        if not isinstance(base_url, str) or not isinstance(api_key, str):
            return False
        return bool(normalize_base_url(base_url)) and bool(normalize_api_key(api_key))

    def _image_search_ready(self) -> bool:
        cfg = self._plugin._cfg
        return any(
            normalize_image_search_key(cfg(key, ""))
            for key in ("serpapi_api_key", "saucenao_api_key")
        )

    def _config_errors(self) -> list[str]:
        """扩展参数 JSON 解析失败的稳定原因码；不回显配置内容。"""
        errors: list[str] = []
        for key, code in (
            ("extra_body", "invalid_extra_body"),
            ("extra_headers", "invalid_extra_headers"),
        ):
            _, error = parse_json_setting(self._plugin._cfg(key, ""))
            if error:
                errors.append(code)
        return errors

    async def search(
        self,
        query: str,
        *,
        images: list[str] | None = None,
        search_depth: str = "basic",
        max_results: int = 7,
        topic: str = "general",
        days: int = 0,
        time_range: str = "",
        start_date: str = "",
        end_date: str = "",
        system_prompt: str | None = None,
    ) -> dict[str, Any]:
        if not self._search_ready():
            raise PluginServiceError(
                "not_ready", "缺少 base_url/api_key 配置，搜索不可用"
            )
        if not isinstance(query, str) or not query.strip():
            raise PluginServiceError("invalid_request", "query 必须是非空字符串")
        if images is not None and (
            not isinstance(images, (list, tuple))
            or not all(isinstance(item, str) for item in images)
        ):
            raise PluginServiceError(
                "invalid_request", "images 必须是 base64 字符串列表"
            )
        if system_prompt is not None and not isinstance(system_prompt, str):
            raise PluginServiceError(
                "invalid_request", "system_prompt 必须是字符串或 None"
            )
        return await self._plugin._do_search(
            query,
            system_prompt=system_prompt,
            use_retry=False,
            images=list(images) if images else None,
            search_depth=search_depth,
            max_results=max_results,
            topic=topic,
            days=days,
            time_range=time_range,
            start_date=start_date,
            end_date=end_date,
        )

    async def fetch(self, url: str) -> dict[str, Any]:
        if not self._plugin._cfg("enable_fetch", False):
            raise PluginServiceError(
                "feature_disabled", "网页抓取未启用（enable_fetch）"
            )
        if not self._search_ready():
            raise PluginServiceError(
                "not_ready", "缺少 base_url/api_key 配置，抓取不可用"
            )
        if not isinstance(url, str) or not url.strip():
            raise PluginServiceError("invalid_request", "url 必须是非空字符串")
        return await self._plugin._do_fetch(url)

    async def reverse_image_search(
        self,
        images: list[str],
        *,
        use_serpapi: bool = False,
        use_saucenao: bool = False,
    ) -> dict[str, Any]:
        if not self._image_search_ready():
            raise PluginServiceError(
                "not_ready", "缺少 SerpAPI/SauceNAO Key 配置，反向搜图不可用"
            )
        if not isinstance(use_serpapi, bool) or not isinstance(use_saucenao, bool):
            raise PluginServiceError(
                "invalid_request", "use_serpapi/use_saucenao 必须是布尔值"
            )
        if not isinstance(images, list) or not all(
            isinstance(item, str) for item in images
        ):
            raise PluginServiceError(
                "invalid_request", "images 必须是 base64 字符串列表"
            )
        return await self._plugin._run_reverse_image_search(
            list(images), use_serpapi, use_saucenao
        )
