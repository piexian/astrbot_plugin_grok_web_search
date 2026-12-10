from __future__ import annotations

from typing import Any, Protocol

from astrbot.api.star import service_contract


@service_contract("grok-web-search")
class GrokSearchService(Protocol):
    """为同一 AstrBot 实例中的插件提供联网搜索、网页抓取和反向搜图。"""

    async def get_status(self) -> dict[str, Any]:
        """返回各能力的本地配置就绪标志和配置错误码，不联网，不返回密钥。"""
        ...

    async def capabilities(self) -> dict[str, Any]:
        """返回 features 列表，列出本服务实现的能力，与当前配置无关。"""
        ...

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
        """搜索 query 和可选的 base64 图片，返回答案、来源或错误。

        服务不额外重试；HTTP 或网络错误直接返回，可重试的空响应沿用共享预算。
        """
        ...

    async def fetch(self, url: str) -> dict[str, Any]:
        """抓取 HTTP(S) URL 并返回正文或错误；关闭抓取时抛出业务异常，错误码为 feature_disabled。"""
        ...

    async def reverse_image_search(
        self,
        images: list[str],
        *,
        use_serpapi: bool = False,
        use_saucenao: bool = False,
    ) -> dict[str, Any]:
        """只向显式启用且已配置的收费后端发送 base64 图片，返回匹配结果与 evidence_text。"""
        ...
