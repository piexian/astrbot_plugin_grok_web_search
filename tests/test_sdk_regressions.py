"""原生服务的契约、诊断、抓取和文档回归。"""

import ast
import asyncio
import inspect
import re
from functools import partial
from runpy import run_path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from astrbot.core.star.service_contract import (
    declared_service_id,
    discover_service_names,
)
from conftest import ROOT, load

public_api = load("public_api")
fetch_service = load("tool.fetch_service")


def _service(**overrides):
    config = {
        "base_url": "https://grok.example",
        "api_key": "fixture-key",
        "enable_fetch": True,
    }
    config.update(overrides)
    return public_api.GrokSearchServiceImpl(
        SimpleNamespace(
            _cfg=config.get, _do_fetch=partial(fetch_service.execute_fetch, config.get)
        )
    )


def test_published_stub_matches_native_contract_and_implementation():
    contract = load("service_protocol").GrokSearchService
    assert declared_service_id(contract) == "grok-web-search"
    assert discover_service_names(ROOT) == ["grok-web-search"]
    stub_path = ROOT / "contract" / "grok-web-search" / "__init__.pyi"
    stub = run_path(str(stub_path))[contract.__name__]
    assert stub.__doc__ == contract.__doc__
    methods = {"get_status", "capabilities", "search", "fetch", "reverse_image_search"}
    for cls in (contract, stub):
        assert {name for name in vars(cls) if not name.startswith("_")} == methods
    for name in methods:
        method = getattr(contract, name)
        signature = inspect.signature(method, eval_str=True)
        for cls in (stub, public_api.GrokSearchServiceImpl):
            implementation = getattr(cls, name)
            assert inspect.iscoroutinefunction(implementation)
            assert inspect.signature(implementation, eval_str=True) == signature
        assert method.__doc__ and getattr(stub, name).__doc__ == method.__doc__


@pytest.mark.parametrize("field", ["base_url", "api_key"])
@pytest.mark.parametrize("value", [None, 123, {}])
def test_status_handles_cleared_or_malformed_credentials(field, value):
    service = _service(**{field: value})
    status = asyncio.run(service.get_status())
    assert status["state"] == "unavailable" and status["reason"] == "not_configured"


@pytest.mark.parametrize("document", ["README.md", "docs/plugin-api.md"])
def test_sdk_documentation_python_examples_compile(document):
    text = (ROOT / document).read_text(encoding="utf-8")
    if document == "README.md":
        text = text.split("## 插件服务接口", 1)[1].split("## 项目结构", 1)[0]
    blocks = re.findall(r"```python\n(.*?)```", text, re.S)
    assert blocks
    for block in blocks:
        compile(block, document, "exec", flags=ast.PyCF_ALLOW_TOP_LEVEL_AWAIT)


@pytest.mark.parametrize(
    "url",
    [
        "http-not-a-url",
        "httpx://host",
        "http nonsense",
        "https://",
        "https:///path",
        "https://[broken",
        "https://exa mple.org",
        "https://host:notport",
        "https://host:70000",
    ],
)
def test_sdk_fetch_rejects_malformed_http_urls_without_requests(monkeypatch, url):
    api = AsyncMock(return_value={"ok": True, "content": "fixture"})
    monkeypatch.setattr(fetch_service, "_load_api", lambda: api)
    result = asyncio.run(_service().fetch(url))
    assert result["ok"] is False and result["error_kind"] == "invalid_url"
    api.assert_not_awaited()


@pytest.mark.parametrize(
    "timeout,expected",
    [
        ("not-a-number", 60.0),
        ([], 60.0),
        ({}, 60.0),
        (None, 60.0),
        (0, 60.0),
        (-1, 60.0),
        ("12.5", 12.5),
    ],
)
def test_sdk_fetch_normalizes_timeout_like_search(monkeypatch, timeout, expected):
    api = AsyncMock(return_value={"ok": True, "content": "fixture"})
    monkeypatch.setattr(fetch_service, "_load_api", lambda: api)
    result = asyncio.run(_service(timeout_seconds=timeout).fetch("https://example.org"))
    assert result["ok"] is True
    assert api.await_args.kwargs["timeout"] == expected
    assert api.await_count == 1


@pytest.mark.parametrize(
    "url",
    [
        "https://example.org/docs",
        "http://localhost:8080/p?q=1",
        "HTTPS://Example.org/a",
    ],
)
def test_sdk_fetch_accepts_complete_http_urls(monkeypatch, url):
    api = AsyncMock(return_value={"ok": True, "content": "fixture"})
    monkeypatch.setattr(fetch_service, "_load_api", lambda: api)
    assert asyncio.run(_service().fetch(url))["ok"] is True
    assert api.await_args.kwargs["url"] == url
    assert api.await_count == 1


@pytest.mark.parametrize("enabled", [False, True])
@pytest.mark.parametrize(
    "missing", [{"api_key": ""}, {"base_url": ""}, {"api_key": "", "base_url": ""}]
)
def test_fetch_disable_gate_precedes_missing_credentials(monkeypatch, enabled, missing):
    api = AsyncMock()
    monkeypatch.setattr(fetch_service, "_load_api", lambda: api)
    service = _service(enable_fetch=enabled, **missing)
    with pytest.raises(public_api.PluginServiceError) as error:
        asyncio.run(service.fetch("https://example.org"))
    assert error.value.code == ("not_ready" if enabled else "feature_disabled")
    api.assert_not_awaited()
