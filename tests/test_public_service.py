"""通过真实 AstrBot 服务注册表验证插件契约，在 HTTP 或搜图后端边界拦截外部请求。"""

import ast
import asyncio
import base64
import json
import re
from types import SimpleNamespace

import aiohttp
import pytest
from astrbot.api.star import ServiceUnavailableError
from conftest import ROOT, load
from native_services import (
    SERVICE_ID,
    initialize_plugin,
    provider_initialization,
    service_context,
)

pytestmark = pytest.mark.asyncio
PLUGIN_ID = "piexian/astrbot_plugin_grok_web_search"

main_mod = load("main")

public_api = load("public_api")
font_loader = load("tool.font_loader")

PAGE = "# SDK fixture page\n\nReal content from the fake upstream."


# ─── 网络替身 ────────────────────────────────────────────────


class _Response:
    def __init__(self, payload, status=200, content_type="application/json"):
        self.payload = payload
        self.status = status
        self.headers = {"Content-Type": content_type}

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def text(self):
        return self.payload


class _HTTPStub:
    """aiohttp.ClientSession 替身：按 URL 后缀路由响应，记录全部请求。"""

    def __init__(self, monkeypatch):
        self.calls: list[dict] = []
        self.routes: dict[str, object] = {}
        stub = self

        class _Session:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return False

            def _send(self, method, url, **kwargs):
                record = {"method": method, "url": url}
                if method == "POST":
                    record["json"] = kwargs.get("json")
                stub.calls.append(record)
                for suffix, handler in stub.routes.items():
                    if url.endswith(suffix):
                        if isinstance(handler, Exception):
                            raise handler
                        return handler
                raise AssertionError(f"测试未注册该网络请求: {method} {url}")

            def get(self, url, **kwargs):
                return self._send("GET", url, **kwargs)

            def post(self, url, **kwargs):
                return self._send("POST", url, **kwargs)

        monkeypatch.setattr(aiohttp, "ClientSession", _Session)

    def route(self, suffix, handler):
        self.routes[suffix] = handler

    def gets(self):
        return [c for c in self.calls if c["method"] == "GET"]

    def posts(self):
        return [c for c in self.calls if c["method"] == "POST"]


def _chat_reply(content="Answer", sources=None, model="grok-fixture", usage=None):
    payload = {
        "choices": [
            {
                "message": {
                    "content": json.dumps(
                        {"content": content, "sources": sources or []}
                    )
                }
            }
        ],
        "model": model,
        "usage": usage or {"total_tokens": 42},
    }
    return _Response(json.dumps(payload))


def _fetch_reply(content=PAGE, model="srv-model"):
    """抓取响应：正文原样返回，不走搜索 JSON 协议（FETCH_SYSTEM_PROMPT）。"""
    payload = {
        "choices": [{"message": {"content": content}}],
        "model": model,
        "usage": {"total_tokens": 7},
    }
    return _Response(json.dumps(payload))


# ─── 真实 Main 装配（拦截 Skill/网络副作用） ──────────────────


def _base_config(**overrides):
    config = {
        "connection_settings": {
            "base_url": "https://grok.example",
            "api_key": "sdk-fixture-key",
        },
        "provider_settings": {"model": "grok-global"},
        "tool_settings": {"enable_fetch": True},
        "reverse_image_search": {
            "serpapi_api_key": "serp-fixture-key",
            "saucenao_api_key": "",
        },
    }
    config.update(overrides)
    return config


def _make_plugin(monkeypatch, config=None, context=None):
    stub = _HTTPStub(monkeypatch)
    stub.route("/v1/models", _Response("{}", 200))
    monkeypatch.setattr(
        main_mod.GrokSearchPlugin, "_get_skill_manager", lambda self: None
    )
    plugin = main_mod.GrokSearchPlugin(
        context=context if context is not None else service_context(),
        config=_base_config() if config is None else config,
    )
    return plugin, stub


async def _initialized_plugin(monkeypatch, config=None):
    plugin, stub = _make_plugin(monkeypatch, config)
    await initialize_plugin(plugin)
    service = await plugin.context.service.require(PLUGIN_ID, SERVICE_ID, timeout=0)
    return plugin, service, stub


def _png_b64() -> str:
    from io import BytesIO

    from PIL import Image

    buf = BytesIO()
    Image.new("RGB", (2, 2), (200, 30, 30)).save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode()


async def test_service_published_only_after_successful_initialization(monkeypatch):
    plugin, _ = _make_plugin(monkeypatch)
    registry = plugin.context.service
    assert not registry.probe(PLUGIN_ID, SERVICE_ID)
    with provider_initialization(plugin.context) as owner:
        await plugin.initialize()
        assert not registry.probe(PLUGIN_ID, SERVICE_ID)
        with pytest.raises(
            ServiceUnavailableError, match="during a lifecycle callback"
        ):
            await registry.require(PLUGIN_ID, SERVICE_ID)
    assert registry.probe(PLUGIN_ID, SERVICE_ID)
    assert owner.services == [SERVICE_ID]
    service = await registry.require(PLUGIN_ID, SERVICE_ID, timeout=0)
    assert await registry.require(PLUGIN_ID, SERVICE_ID, timeout=0) is service
    for name in ("get_service", "wait_ready", "instance_id", "api_version", "close"):
        assert not hasattr(service, name)
    assert not hasattr(plugin, "get_service")


async def test_failed_initialization_does_not_publish_service(monkeypatch):
    plugin, _ = _make_plugin(monkeypatch)
    with pytest.raises(RuntimeError, match="abort initialization"):
        with provider_initialization(plugin.context):
            await plugin.initialize()
            raise RuntimeError("abort initialization")
    assert not plugin.context.service.probe(PLUGIN_ID, SERVICE_ID)
    with pytest.raises(ServiceUnavailableError):
        await plugin.context.service.require(PLUGIN_ID, SERVICE_ID, timeout=0)


async def test_capabilities_are_static_feature_list(monkeypatch):
    _, service, _ = await _initialized_plugin(monkeypatch, {})
    assert await service.capabilities() == {
        "features": ["web.search", "web.fetch", "image.search"],
    }


async def test_status_after_initialize_is_ready(monkeypatch):
    _, svc, _ = await _initialized_plugin(monkeypatch)
    status = await svc.get_status()
    assert status["state"] == "ready"
    assert status["ready"] is True
    assert status["reason"] is None
    assert status["search_ready"] is True
    assert status["fetch_ready"] is True
    assert status["image_search_ready"] is True  # 仅配置了 SerpAPI Key


async def test_status_ready_with_only_image_search_credentials(monkeypatch):
    config = _base_config(
        connection_settings={"base_url": "", "api_key": ""},
        reverse_image_search={"serpapi_api_key": "serp-only", "saucenao_api_key": ""},
    )
    _, svc, _ = await _initialized_plugin(monkeypatch, config)
    status = await svc.get_status()
    assert status["state"] == "ready"
    assert status["image_search_ready"] is True
    assert status["search_ready"] is False
    assert status["fetch_ready"] is False


async def test_status_fetch_flag_follows_enable_fetch(monkeypatch):
    config = _base_config(tool_settings={"enable_fetch": False})
    _, svc, _ = await _initialized_plugin(monkeypatch, config)
    status = await svc.get_status()
    assert status["search_ready"] is True
    assert status["fetch_ready"] is False
    assert status["state"] == "ready"


async def test_status_unavailable_without_any_configuration(monkeypatch):
    config = _base_config(
        connection_settings={"base_url": "", "api_key": ""},
        reverse_image_search={"serpapi_api_key": "", "saucenao_api_key": ""},
    )
    _, svc, _ = await _initialized_plugin(monkeypatch, config)
    status = await svc.get_status()
    assert status["state"] == "unavailable"
    assert status["ready"] is False
    assert status["reason"] == "not_configured"
    assert not any(
        status[k] for k in ("search_ready", "fetch_ready", "image_search_ready")
    )


async def test_status_ignores_placeholder_credentials(monkeypatch):
    config = _base_config(
        connection_settings={"base_url": "YOUR_BASE_URL", "api_key": "CHANGE_ME"},
        reverse_image_search={"serpapi_api_key": "", "saucenao_api_key": ""},
    )
    _, svc, _ = await _initialized_plugin(monkeypatch, config)
    status = await svc.get_status()
    assert status["search_ready"] is False
    assert status["state"] == "unavailable"


async def test_status_and_capabilities_have_no_side_effects(monkeypatch):
    plugin, svc, _ = await _initialized_plugin(monkeypatch)
    plugin.config["output_settings"] = {"render_as_image": True}

    def _boom(*args, **kwargs):
        raise AssertionError("状态查询不得触发网络/校验/字体/Skill 副作用")

    monkeypatch.setattr(aiohttp, "ClientSession", _boom)
    monkeypatch.setattr(plugin, "_validate_config", _boom)
    monkeypatch.setattr(main_mod.GrokSearchPlugin, "_get_skill_manager", _boom)
    monkeypatch.setattr(font_loader, "begin_job", _boom)

    for _ in range(2):
        status = await svc.get_status()
        assert status["state"] == "ready"
        assert "web.search" in (await svc.capabilities())["features"]


async def test_status_does_not_leak_secrets_or_internal_objects(monkeypatch):
    config = _base_config(
        advanced_settings={"extra_headers": {"X-Private": "fixture-value"}}
    )
    _, svc, _ = await _initialized_plugin(monkeypatch, config)
    status = await svc.get_status()
    caps = await svc.capabilities()
    assert set(status) == {
        "state",
        "ready",
        "reason",
        "search_ready",
        "fetch_ready",
        "image_search_ready",
        "config_errors",
    }
    assert set(caps) == {"features"}
    dump = json.dumps({"status": status, "caps": caps})
    for secret in (
        "sdk-fixture-key",
        "serp-fixture-key",
        "grok.example",
        "X-Private",
        "fixture-value",
    ):
        assert secret not in dump
    assert not hasattr(svc, "config")
    assert not hasattr(svc, "_plugin")


async def test_config_parse_errors_reported_not_silent(monkeypatch):
    config = _base_config(advanced_settings={"extra_body": "{bad json"})
    _, svc, _ = await _initialized_plugin(monkeypatch, config)
    status = await svc.get_status()
    assert status["config_errors"] == ["invalid_extra_body"]
    # 状态仍报告能力可用，但业务调用返回明确失败而非空成功
    result = await svc.search("q")
    assert result["ok"] is False
    assert "extra_body" in result["error"]


@pytest.mark.parametrize("timeout", [0, 0.01])
async def test_missing_service_raises_host_error_at_deadline(timeout):
    registry = service_context().service
    with pytest.raises(ServiceUnavailableError):
        await registry.require(PLUGIN_ID, SERVICE_ID, timeout=timeout)


async def test_require_waits_for_registration_not_configuration(monkeypatch):
    plugin, _ = _make_plugin(monkeypatch, {})
    registry = plugin.context.service
    waiting = asyncio.Event()

    async def consumer():
        waiting.set()
        return await registry.require(PLUGIN_ID, SERVICE_ID, timeout=2)

    task = asyncio.create_task(consumer())
    await waiting.wait()
    assert not task.done()
    await initialize_plugin(plugin)
    service = await task
    assert (await service.get_status())["reason"] == "not_configured"
    with pytest.raises(public_api.PluginServiceError) as error:
        await service.search("q")
    assert error.value.code == "not_ready"


# ─── search：真实共享编排 + 可计数 HTTP 替身 ───────────────────


async def test_search_uses_real_chat_orchestration_and_returns_full_dict(monkeypatch):
    _, svc, stub = await _initialized_plugin(monkeypatch)
    sources = [{"url": "https://example.org/1", "title": "S1", "snippet": "s"}]
    stub.route("/v1/chat/completions", _chat_reply("Answer", sources))
    result = await svc.search("Python 3.12 news")
    assert result["ok"] is True
    assert result["content"] == "Answer"
    assert result["sources"] == sources
    assert result["usage"] == {"total_tokens": 42}
    assert json.loads(json.dumps(result)) == result
    for key in ("elapsed_ms", "retries", "raw", "model"):
        assert key in result
    posts = stub.posts()
    assert len(posts) == 1
    assert posts[0]["url"] == "https://grok.example/v1/chat/completions"
    # 真实共享编排注入了默认 JSON 系统提示词与时间上下文
    body = posts[0]["json"]
    assert body["model"] == "grok-global"


async def test_search_dispatches_to_responses_api_when_configured(monkeypatch):
    config = _base_config(provider_settings={"use_responses_api": True})
    _, svc, stub = await _initialized_plugin(monkeypatch, config)
    payload = {
        "output": [
            {
                "type": "message",
                "content": [
                    {
                        "type": "output_text",
                        "text": json.dumps({"content": "Resp", "sources": []}),
                    }
                ],
            }
        ]
    }
    stub.route("/v1/responses", _Response(json.dumps(payload)))
    result = await svc.search("q")
    assert result["ok"] is True and result["content"] == "Resp"
    assert [c["url"] for c in stub.posts()] == ["https://grok.example/v1/responses"]


async def test_search_passes_options_through_shared_orchestration(monkeypatch):
    config = _base_config(
        provider_settings={
            "model": "grok-global",
            "detailed_model": "grok-detailed",
            "deep_model": "grok-deep",
        }
    )
    _, svc, stub = await _initialized_plugin(monkeypatch, config)
    stub.route("/v1/chat/completions", _chat_reply())

    result = await svc.search(
        "q",
        search_depth="advanced",
        max_results=12,
        topic="news",
        days=3,
        system_prompt="Custom SDK prompt",
    )
    assert result["ok"] is True
    body = stub.posts()[-1]["json"]
    assert body["model"] == "grok-detailed"
    assert body["reasoning_effort"] == "medium"
    assert body["messages"][0]["content"] == "Custom SDK prompt"
    user_text = body["messages"][1]["content"]
    assert "Depth: advanced" in user_text
    assert "up to 12" in user_text
    assert "Topic: news" in user_text

    await svc.search("q", search_depth="deep")
    body = stub.posts()[-1]["json"]
    assert body["model"] == "grok-deep"
    assert body["reasoning_effort"] == "high"
    assert body["reasoning_budget_tokens"] == 32000


async def test_search_with_images_builds_multimodal_content(monkeypatch):
    _, svc, stub = await _initialized_plugin(monkeypatch)
    stub.route("/v1/chat/completions", _chat_reply())
    result = await svc.search("出处", images=[_png_b64()])
    assert result["ok"] is True
    content = stub.posts()[-1]["json"]["messages"][1]["content"]
    assert isinstance(content, list)


@pytest.mark.parametrize("responses", [False, True], ids=["chat", "responses"])
@pytest.mark.parametrize(
    "failure", ["http-500", "network", "empty-body", "empty-output"]
)
async def test_search_uses_shared_retry_policy(monkeypatch, responses, failure):
    config = _base_config(
        provider_settings={"use_responses_api": responses},
        request_settings={
            "max_retries": 2,
            "retry_delay": 0,
            "retryable_status_codes": [500],
        },
    )
    _, svc, stub = await _initialized_plugin(monkeypatch, config)
    if failure == "http-500":
        reply = _Response("upstream boom", 500)
    elif failure == "network":
        reply = aiohttp.ClientConnectionError("offline")
    elif failure == "empty-body":
        reply = _Response("")
    else:
        payload = (
            {"output": []} if responses else {"choices": [{"message": {"content": ""}}]}
        )
        reply = _Response(json.dumps(payload))
    stub.route("/v1/responses" if responses else "/v1/chat/completions", reply)

    result = await svc.search("q")
    assert result["ok"] is False
    if failure in ("http-500", "network"):
        assert len(stub.posts()) == 1
        assert result["retries"] == 0
        expected_error = "500" if failure == "http-500" else "offline"
        assert expected_error in result["error"]
    else:
        assert len(stub.posts()) == 3
        assert result["retries"] == 2 and result["error_kind"] == "empty"


async def test_search_rejects_when_not_configured_or_invalid_params(monkeypatch):
    config = _base_config(
        connection_settings={"base_url": "", "api_key": ""},
        reverse_image_search={"serpapi_api_key": "", "saucenao_api_key": ""},
    )
    _, svc, _ = await _initialized_plugin(monkeypatch, config)
    with pytest.raises(public_api.PluginServiceError) as ei:
        await svc.search("q")
    assert ei.value.code == "not_ready"


async def test_search_param_validation(monkeypatch):
    _, svc, _ = await _initialized_plugin(monkeypatch)
    for bad_query in ("", "   ", None, 123):
        with pytest.raises(public_api.PluginServiceError) as ei:
            await svc.search(bad_query)
        assert ei.value.code == "invalid_request"
    for bad_images in ({"a": 1}, [1, 2], "b64"):
        with pytest.raises(public_api.PluginServiceError) as ei:
            await svc.search("q", images=bad_images)
        assert ei.value.code == "invalid_request"


async def test_business_calls_unavailable_if_plugin_initialize_fails(monkeypatch):
    plugin, stub = _make_plugin(monkeypatch)

    def fail():
        raise RuntimeError("tool setup failed")

    monkeypatch.setattr(plugin, "_uninstall_skill", fail)
    with pytest.raises(RuntimeError, match="tool setup failed"):
        await initialize_plugin(plugin)
    with pytest.raises(ServiceUnavailableError):
        await plugin.context.service.require(PLUGIN_ID, SERVICE_ID, timeout=0)
    assert stub.posts() == []


# ─── fetch：共享结构化入口，Tool 字符串 / SDK 字典 ─────────────


async def test_service_fetch_returns_full_api_dict(monkeypatch):
    _, svc, stub = await _initialized_plugin(monkeypatch)
    stub.route("/v1/chat/completions", _fetch_reply())
    result = await svc.fetch("https://example.org/article")
    assert isinstance(result, dict)
    assert result["ok"] is True
    assert result["content"] == PAGE  # 完整原字典，不截断、不反解析字符串
    assert result["model"] == "srv-model"
    assert result["usage"] == {"total_tokens": 7}
    assert "elapsed_ms" in result
    assert json.loads(json.dumps(result)) == result


async def test_service_fetch_respects_enable_fetch_without_network(monkeypatch):
    config = _base_config(tool_settings={"enable_fetch": False})
    _, svc, stub = await _initialized_plugin(monkeypatch, config)
    with pytest.raises(public_api.PluginServiceError) as ei:
        await svc.fetch("https://example.org/article")
    assert ei.value.code == "feature_disabled"
    assert stub.posts() == []


async def test_service_fetch_invalid_url_returns_structured_error(monkeypatch):
    _, svc, stub = await _initialized_plugin(monkeypatch)
    result = await svc.fetch("not-a-url")
    assert result["ok"] is False
    assert result["error_kind"] == "invalid_url"
    assert stub.posts() == []


async def test_service_fetch_reports_invalid_extension_config(monkeypatch):
    config = _base_config(advanced_settings={"extra_headers": "not-json"})
    _, svc, stub = await _initialized_plugin(monkeypatch, config)
    result = await svc.fetch("https://example.org/article")
    assert result["ok"] is False
    assert result["error_kind"] == "invalid_config"
    assert stub.posts() == []


async def test_tool_and_service_share_fetch_entry_with_matching_semantics(monkeypatch):
    plugin, svc, stub = await _initialized_plugin(monkeypatch)
    stub.route("/v1/chat/completions", _fetch_reply())

    sdk_dict = await svc.fetch("https://example.org/article")
    tool_str = await plugin.grok_fetch_tool(object(), "https://example.org/a")
    assert sdk_dict["ok"] is True and sdk_dict["content"] == PAGE
    assert tool_str == PAGE  # Tool 展示原字符串
    assert len(stub.posts()) == 2  # 各一次真实请求，同一共享入口

    stub.route("/v1/chat/completions", _Response("denied", 401))
    tool_err = await plugin.grok_fetch_tool(object(), "https://example.org/a")
    assert tool_err.startswith("网页抓取失败") and "401" in tool_err
    sdk_err = await svc.fetch("https://example.org/a")
    assert sdk_err["ok"] is False
    assert sdk_err["status"] == 401


async def test_fetch_error_string_matches_legacy_tool_contract(monkeypatch):
    plugin, _, _ = await _initialized_plugin(
        monkeypatch, _base_config(advanced_settings={"extra_body": "{bad"})
    )
    tool_str = await plugin.grok_fetch_tool(object(), "https://example.org/a")
    assert tool_str.startswith("错误：扩展参数配置无效（")
    url_str = await plugin.grok_fetch_tool(object(), "ftp://bad")
    assert url_str == "错误：请提供完整的 HTTP/HTTPS URL"


# ─── reverse_image_search：后端选择与默认关闭 ─────────────────


def _install_fake_backends(monkeypatch, calls):
    async def fake_serpapi(image, *, api_key, timeout, proxy=None):
        calls.append(("serpapi", api_key))
        return {
            "ok": True,
            "payload": {
                "visual_matches": [
                    {
                        "title": "Match",
                        "link": "https://example.org/m",
                        "source": "Lens",
                    }
                ]
            },
            "error": "",
        }

    async def fake_saucenao(image, *, api_key, timeout, proxy=None):
        calls.append(("saucenao", api_key))
        return {
            "ok": True,
            "payload": {
                "results": [
                    {
                        "header": {"similarity": 90.1, "index_name": "Pixiv"},
                        "data": {
                            "title": "Art",
                            "ext_urls": ["https://example.org/art"],
                        },
                    }
                ]
            },
            "error": "",
        }

    monkeypatch.setattr(main_mod, "serpapi_lens_search", fake_serpapi)
    monkeypatch.setattr(main_mod, "saucenao_search", fake_saucenao)


async def test_reverse_image_search_runs_selected_backend_only(monkeypatch):
    _, svc, stub = await _initialized_plugin(monkeypatch)
    calls: list = []
    _install_fake_backends(monkeypatch, calls)
    agg = await svc.reverse_image_search([_png_b64()], use_serpapi=True)
    assert [name for name, _ in calls] == ["serpapi"]
    assert agg["requested"] is True
    assert agg["serpapi"]["ok"] is True
    assert agg["serpapi"]["matches"][0]["url"] == "https://example.org/m"
    assert agg["saucenao"]["ok"] is False
    assert "SerpAPI candidates" in agg["evidence_text"]
    assert json.loads(json.dumps(agg)) == agg
    assert stub.posts() == []  # 搜图不走 Grok API


async def test_reverse_image_search_defaults_do_not_enable_paid_backends(monkeypatch):
    _, svc, _ = await _initialized_plugin(monkeypatch)
    calls: list = []
    _install_fake_backends(monkeypatch, calls)
    agg = await svc.reverse_image_search([_png_b64()])
    assert calls == []
    assert agg["requested"] is False
    assert agg["evidence_text"] == ""


async def test_reverse_image_search_concurrent_backend_selection(monkeypatch):
    config = _base_config(
        reverse_image_search={
            "serpapi_api_key": "serp-fixture-key",
            "saucenao_api_key": "sauce-fixture-key",
        }
    )
    _, svc, _ = await _initialized_plugin(monkeypatch, config)
    calls: list = []
    _install_fake_backends(monkeypatch, calls)
    agg = await svc.reverse_image_search(
        [_png_b64()], use_serpapi=True, use_saucenao=True
    )
    assert sorted(name for name, _ in calls) == ["saucenao", "serpapi"]
    assert agg["serpapi"]["ok"] is True and agg["saucenao"]["ok"] is True


async def test_reverse_image_search_skips_backend_without_key(monkeypatch):
    _, svc, _ = await _initialized_plugin(monkeypatch)  # 仅配置 SerpAPI Key
    calls: list = []
    _install_fake_backends(monkeypatch, calls)
    agg = await svc.reverse_image_search([_png_b64()], use_saucenao=True)
    assert calls == []  # 不擅自开启未配置的收费后端
    assert any("SauceNAO" in note for note in agg["notes"])


@pytest.mark.parametrize("backend", ["serpapi", "saucenao"])
@pytest.mark.parametrize("key", [123, {"bad": "key"}, " \t\n"])
@pytest.mark.parametrize("has_valid_other_key", [False, True])
async def test_reverse_image_search_rejects_invalid_keys_or_skips_backend(
    monkeypatch, backend, key, has_valid_other_key
):
    other = "saucenao" if backend == "serpapi" else "serpapi"
    keys = {"serpapi_api_key": "", "saucenao_api_key": ""}
    keys[f"{backend}_api_key"] = key
    if has_valid_other_key:
        keys[f"{other}_api_key"] = "  valid-fixture-key\n"
    plugin, svc, stub = await _initialized_plugin(
        monkeypatch, _base_config(reverse_image_search=keys)
    )
    calls = []
    _install_fake_backends(monkeypatch, calls)
    assert (await svc.get_status())["image_search_ready"] is has_valid_other_key
    assert isinstance(plugin._help_text(), str)
    request = svc.reverse_image_search(
        [_png_b64()], use_serpapi=True, use_saucenao=True
    )
    if has_valid_other_key:
        agg = await request
        assert calls == [(other, "valid-fixture-key")]
        assert agg[other]["ok"] is True
        assert agg[backend]["ok"] is False
        assert agg["notes"]
    else:
        with pytest.raises(public_api.PluginServiceError) as exc_info:
            await request
        assert exc_info.value.code == "not_ready"
        assert calls == []
    assert stub.posts() == []


async def test_reverse_image_search_requires_configuration_and_valid_params(
    monkeypatch,
):
    config = _base_config(
        connection_settings={"base_url": "", "api_key": ""},
        reverse_image_search={"serpapi_api_key": "", "saucenao_api_key": ""},
    )
    _, svc, _ = await _initialized_plugin(monkeypatch, config)
    with pytest.raises(public_api.PluginServiceError) as ei:
        await svc.reverse_image_search([_png_b64()], use_serpapi=True)
    assert ei.value.code == "not_ready"

    _, svc2, _ = await _initialized_plugin(monkeypatch)
    for kwargs in ({"use_serpapi": "yes"}, {"use_saucenao": 1}):
        with pytest.raises(public_api.PluginServiceError) as ei:
            await svc2.reverse_image_search([], **kwargs)
        assert ei.value.code == "invalid_request"
    with pytest.raises(public_api.PluginServiceError) as ei:
        await svc2.reverse_image_search("b64-string")
    assert ei.value.code == "invalid_request"


async def test_unload_revokes_all_methods_and_reload_requires_fresh_handle(monkeypatch):
    plugin, stub = _make_plugin(monkeypatch)
    registry = plugin.context.service
    owner = await initialize_plugin(plugin)
    old = await registry.require(PLUGIN_ID, SERVICE_ID, timeout=0)
    bound_search = old.search

    registry._remove(owner)
    await plugin.terminate()
    with pytest.raises(ServiceUnavailableError):
        await registry.require(PLUGIN_ID, SERVICE_ID, timeout=0)
    for method, args in (
        (old.get_status, ()),
        (old.capabilities, ()),
        (bound_search, ("q",)),
        (old.fetch, ("https://example.org",)),
        (old.reverse_image_search, ([],)),
    ):
        with pytest.raises(ServiceUnavailableError):
            await method(*args)
    assert stub.posts() == []

    replacement, _ = _make_plugin(monkeypatch, context=plugin.context)
    await initialize_plugin(replacement)
    fresh = await registry.require(PLUGIN_ID, SERVICE_ID, timeout=0)
    assert fresh is not old
    assert (await fresh.get_status())["ready"] is True
    with pytest.raises(ServiceUnavailableError):
        await bound_search("q")


async def test_initialize_runs_connectivity_check_only_once(monkeypatch):
    _, service, stub = await _initialized_plugin(monkeypatch)
    assert (await service.get_status())["state"] == "ready"
    assert [c["url"] for c in stub.gets()] == ["https://grok.example/v1/models"]


@pytest.mark.parametrize("document", ["README.md", "docs/plugin-api.md"])
@pytest.mark.parametrize("state", ["missing", "not_configured", "ready"])
async def test_documented_require_example(monkeypatch, document, state):
    text = (ROOT / document).read_text(encoding="utf-8")
    block = next(
        code
        for code in re.findall(r"```python\n(.*?)```", text, re.S)
        if ".service.require(" in code
    )
    context = service_context()
    namespace = {"self": SimpleNamespace(context=context)}
    example = compile(block, document, "exec", flags=ast.PyCF_ALLOW_TOP_LEVEL_AWAIT)
    if state == "missing":
        with context.service._lifecycle(), pytest.raises(ServiceUnavailableError):
            await eval(example, namespace)
        return

    config = _base_config() if state == "ready" else {}
    plugin, stub = _make_plugin(monkeypatch, config, context)
    stub.route("/v1/chat/completions", _chat_reply())
    await initialize_plugin(plugin)
    await eval(example, namespace)
    assert namespace["status"]["search_ready"] is (state == "ready")
