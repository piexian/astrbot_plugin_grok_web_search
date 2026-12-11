"""通过 AstrBot 的权限包装、后台执行器和事件队列调用两个 Grok 工具。"""

import asyncio
import base64
import json
import re
from contextlib import aclosing
from inspect import Parameter, signature
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import docstring_parser
import pytest
import pytest_asyncio
from aiohttp import web
from aiohttp.test_utils import TestServer
from astrbot.api import FunctionTool, ToolSet
from astrbot.api.event import AstrMessageEvent
from astrbot.core import resource_settings
from astrbot.core.astr_agent_runtime.context import (
    AgentContextWrapper,
    AstrAgentContext,
)
from astrbot.core.astr_agent_runtime.tool_executor import FunctionToolExecutor
from astrbot.core.db.sqlite import SQLiteDatabase
from astrbot.core.message.components import Image
from astrbot.core.platform.agent_wakeup_event import AgentWakeupEvent
from astrbot.core.platform.astr_message_event import event_context
from astrbot.core.platform.astrbot_message import AstrBotMessage, MessageMember
from astrbot.core.platform.message_type import MessageType
from astrbot.core.platform.platform_metadata import PlatformMetadata
from astrbot.core.provider import func_tool_manager
from astrbot.core.resource_settings import ResourceRef, update_setting
from astrbot.core.star.star import StarMetadata, star_map
from astrbot.core.utils.active_event_registry import active_event_registry
from astrbot.core.utils.shared_preferences import SharedPreferences
from conftest import PKG, load
from mcp.types import CallToolResult
from native_services import initialize_plugin, service_context
from PIL import Image as PILImage

pytestmark = pytest.mark.asyncio
SEARCH = "grok_web_search"
FETCH = "grok_web_fetch"
PLATFORM = PlatformMetadata("test", "", "local-test")
main = load("main")


@pytest_asyncio.fixture
async def plugin(tmp_path, monkeypatch):
    db = SQLiteDatabase(str(tmp_path / "permissions.db"))
    await db.initialize()
    prefs = SharedPreferences(db)
    monkeypatch.setattr(resource_settings, "sp", prefs)
    monkeypatch.setattr(func_tool_manager, "sp", prefs)
    owner = StarMetadata(
        name=main.PLUGIN_NAME,
        author="piexian",
        root_dir_name=PKG,
        module_path=f"data.plugins.{PKG}.main",
    )
    monkeypatch.setattr("astrbot.core.star.context.star_registry", [owner])
    monkeypatch.setitem(star_map, owner.module_path, owner)
    context = service_context()
    context._event_queue = asyncio.Queue()
    context.platform_manager = SimpleNamespace(
        platform_insts=[SimpleNamespace(meta=lambda: PLATFORM)]
    )
    try:
        yield main.GrokSearchPlugin(context, {"tool_settings": {"enable_fetch": True}})
    finally:
        await prefs.close()
        await db.engine.dispose()


def run_for(plugin, session="room", role="member", *, components=(), send_to_user=True):
    msg = AstrBotMessage()
    msg.type = MessageType.GROUP_MESSAGE
    msg.self_id = "bot"
    msg.sender = MessageMember(f"sender-{session}")
    msg.message = list(components)
    event = AstrMessageEvent("", msg, PLATFORM, session)
    event.role = role
    return AgentContextWrapper(
        context=AstrAgentContext(
            context=plugin.context, event=event, send_to_user=send_to_user
        ),
        tools=plugin.context.get_llm_tool_manager().get_full_tool_set(),
    )


async def invoke(run, name, **args):
    checked = run.tools.get_tool(name)
    async with aclosing(FunctionToolExecutor.execute(checked, run, **args)) as stream:
        (result,) = [item async for item in stream]
    return result


def task_id(receipt):
    assert isinstance(receipt, CallToolResult)
    match = re.fullmatch(
        r"Background task submitted\. task_id=([0-9a-f]{32})", receipt.content[0].text
    )
    assert match
    return match[1]


async def next_wake(plugin):
    wake = await asyncio.wait_for(plugin.context.get_event_queue().get(), 5)
    assert isinstance(wake, AgentWakeupEvent)
    assert wake.source == "background_task"
    assert '"tool_args": {}' in wake.message_str
    return wake


@pytest.mark.parametrize("grouped", [True, False])
@pytest.mark.parametrize("enable_fetch", [True, False])
async def test_registered_tools_follow_fetch_setting(grouped, enable_fetch):
    settings = {"enable_fetch": enable_fetch}
    config = {"tool_settings": settings} if grouped else settings
    plugin = main.GrokSearchPlugin(service_context(), config)
    await initialize_plugin(plugin)

    tools = plugin.context.get_llm_tool_manager().func_list
    expected = [SEARCH, FETCH] if enable_fetch else [SEARCH]
    assert [tool.name for tool in tools] == expected
    assert all(tool.active for tool in tools)


async def test_registered_schema_and_inline_modes(plugin, tmp_path, monkeypatch):
    run = run_for(plugin)
    search = AsyncMock(return_value={"ok": True, "content": "found"})
    fetch = AsyncMock(return_value={"ok": True, "content": "page"})
    monkeypatch.setattr(plugin, "_do_search", search)
    monkeypatch.setattr(plugin, "_do_fetch", fetch)
    local = tmp_path / "input.png"
    local.write_bytes(b"foreground input")
    for name, method in [(SEARCH, plugin.grok_tool), (FETCH, plugin.grok_fetch_tool)]:
        tool = run.tools.get_tool(name)
        assert tool.resource_ref == ResourceRef(
            "tool", "plugin", f"piexian/{main.PLUGIN_NAME}", name
        )
        assert not tool.is_background_task and tool.handler is None
        doc = docstring_parser.parse(method.__doc__)
        assert tool.description == doc.description.strip()
        props = tool.parameters["properties"]
        assert set(props) == {p.arg_name for p in doc.params} | {"background_task"}
        assert props["background_task"]["type"] == "boolean"
        assert props["background_task"]["default"] is False
        assert tool.parameters["required"] == (["query"] if name == SEARCH else ["url"])
        for p in doc.params:
            prop = props[p.arg_name]
            assert prop["description"] == p.description
            default = signature(method).parameters[p.arg_name].default
            if default is not Parameter.empty:
                assert prop["default"] == default

    for flag, deliver in [
        ({}, True),
        ({"background_task": False}, True),
        ({"background_task": True}, False),
    ]:
        run.context.send_to_user = deliver
        result = await invoke(run, SEARCH, query="find", image_urls=str(local), **flag)
        assert "found" in result.content[0].text
        assert search.await_args.kwargs["images"] == [
            base64.b64encode(local.read_bytes()).decode()
        ]
        result = await invoke(run, FETCH, url="https://example.org/article", **flag)
        assert result.content[0].text == "page"
    assert search.await_count == fetch.await_count == 3
    assert plugin.context.get_event_queue().empty()


async def test_invalid_arguments_never_register_a_task(plugin, monkeypatch):
    run = run_for(plugin)
    register = Mock(wraps=active_event_registry.register_background_task)
    monkeypatch.setattr(active_event_registry, "register_background_task", register)
    extract = AsyncMock(side_effect=AssertionError("unexpected image read"))
    monkeypatch.setattr(plugin, "_extract_content_from_event", extract)
    for name, valid in [
        (SEARCH, {"query": "q"}),
        (FETCH, {"url": "https://example.org"}),
    ]:
        for flag in [0, 1, None, "false", "true", [], {}]:
            with pytest.raises(ValueError, match="background_task"):
                await invoke(run, name, **valid, background_task=flag)
        for args in [
            {},
            {**valid, "callback": "x"},
            {**valid, "permissions": "admin"},
            {**valid, "tool_name": FETCH},
        ]:
            with pytest.raises(ValueError):
                await invoke(run, name, **args, background_task=True)
    for name, args in [
        (SEARCH, {"query": "  "}),
        (SEARCH, {"query": "q", "use_serpapi": "false"}),
        (SEARCH, {"query": "q", "use_saucenao": 1}),
        (SEARCH, {"query": "q", "image_urls": [123]}),
        (FETCH, {"url": "a.html"}),
        (FETCH, {"url": "file:///tmp/test.html"}),
        (FETCH, {"url": "https://example.org:bad/page"}),
        (FETCH, {"url": "http://example.org:65536/page"}),
        (FETCH, {"url": "https://example.org/a b"}),
        (FETCH, {"url": "https://example.org/\nb"}),
        (FETCH, {"url": "https://example.org/\x01b"}),
    ]:
        with pytest.raises(ValueError):
            await invoke(run, name, **args, background_task=True)
    for refs in [
        "/tmp/a.png",
        "file:///tmp/b",
        r"C:\tmp\c",
        "../d",
        "https://example.org/a, /tmp/b",
        ["data:image/png;base64,YQ==", "relative.png"],
        "data:image/png;bad,x",
    ]:
        with pytest.raises(ValueError, match="image_urls"):
            await invoke(run, SEARCH, query="q", image_urls=refs, background_task=True)
    register.assert_not_called()
    extract.assert_not_awaited()


async def test_background_requires_the_selected_guard_not_a_same_name_tool(plugin):
    run = run_for(plugin)
    checked = run.tools.get_tool(FETCH)
    raw = plugin.context.get_llm_tool_manager().get_func(FETCH)
    foreign = FunctionTool(name=FETCH, description="foreign", parameters={})
    foreign.resource_ref = ResourceRef("tool", "plugin", "another/owner", FETCH)
    for replacement in [None, ToolSet([raw]), ToolSet([foreign])]:
        run.tools = replacement
        with pytest.raises(ValueError, match="没有获准"):
            await checked.call(run, url="https://example.org", background_task=True)
    assert plugin.context.get_event_queue().empty()


def pause_checked_replay(checked, monkeypatch):
    started, resume = asyncio.Event(), asyncio.Event()
    original_call = checked.call

    async def pause(context, **kwargs):
        if "background_task" not in kwargs:
            started.set()
            await resume.wait()
        return await original_call(context, **kwargs)

    monkeypatch.setattr(checked, "call", pause)
    return started, resume


@pytest.mark.parametrize(
    ("name", "args"),
    [
        (SEARCH, {"query": "restricted"}),
        (FETCH, {"url": "https://example.org/private"}),
    ],
)
async def test_permissions_checked_before_submission_and_again_at_execution(
    plugin, monkeypatch, name, args
):
    member = run_for(plugin)
    checked = member.tools.get_tool(name)
    ref = checked.resource_ref
    await update_setting(ref, permission="admin")
    result = await invoke(member, name, background_task=True, **args)
    assert "Permission denied" in result.content[0].text
    assert plugin.context.get_event_queue().empty()

    admin = run_for(plugin, "another-room", "admin")
    business = AsyncMock(return_value={"ok": True, "content": "allowed"})
    monkeypatch.setattr(
        plugin, "_do_search" if name == SEARCH else "_do_fetch", business
    )
    accepted = await invoke(admin, name, background_task=True, **args)
    wake = await next_wake(plugin)
    assert wake.source_id == task_id(accepted)
    assert wake.role == "admin" and "allowed" in wake.tool_result[1].content[0].text
    business.assert_awaited_once()

    await update_setting(ref, permission="member")
    replay_started, resume = pause_checked_replay(checked, monkeypatch)
    business.reset_mock()
    business.side_effect = AssertionError("unauthorized Grok request")
    receipt = await invoke(member, name, background_task=True, **args)
    await asyncio.wait_for(replay_started.wait(), 5)
    await update_setting(ref, permission="admin")
    event = member.context.event
    member.context.event = admin.context.event
    member.context.permissions = admin.context.permissions
    member.context = admin.context
    member.tools = None
    resume.set()
    wake = await next_wake(plugin)
    assert wake.source_id == task_id(receipt)
    assert wake.unified_msg_origin == event.unified_msg_origin
    assert wake.get_sender_id() == event.get_sender_id()
    assert wake.role == "member"
    assert wake.get_extra(
        "_background_stop_signal"
    ) is active_event_registry.get_background_stop_signal(event)
    assert "Permission denied" in wake.tool_result[1].content[0].text
    business.assert_not_awaited()


async def test_concurrent_fetches_do_not_share_arguments_or_wakeups(
    plugin, monkeypatch
):
    slow = "https://example.org/one"
    fast = "https://example.org/two"
    release = asyncio.Event()

    async def fetch(url):
        if url == slow:
            await release.wait()
        return {"ok": True, "content": url.rsplit("/", 1)[1]}

    monkeypatch.setattr(plugin, "_do_fetch", fetch)
    a, b = run_for(plugin, "a", "admin"), run_for(plugin, "b")
    b.tools = a.tools
    ra, rb = await asyncio.gather(
        invoke(a, FETCH, url=slow, background_task=True),
        invoke(b, FETCH, url=fast, background_task=True),
    )
    assert task_id(ra) != task_id(rb)
    for run, receipt, page in [(b, rb, "two"), (a, ra, "one")]:
        wake = await next_wake(plugin)
        assert wake.source_id == task_id(receipt)
        assert wake.unified_msg_origin == run.context.event.unified_msg_origin
        assert wake.get_sender_id() == run.context.event.get_sender_id()
        assert wake.role == run.context.permissions.role.value
        assert wake.tool_result[0] == FETCH
        assert wake.tool_result[1].content[0].text == page
        assert slow not in wake.message_str and fast not in wake.message_str
        release.set()
    assert not a.tools.get_tool(FETCH).is_background_task


async def test_unload_disables_only_its_own_tools(plugin):
    run = run_for(plugin)
    other = FunctionTool(name=FETCH, description="other provider", parameters={})
    plugin.context.add_llm_tools(other)
    await plugin.terminate()
    assert other.active
    assert any(
        tool is other for tool in plugin.context.get_llm_tool_manager().func_list
    )
    with pytest.raises(ValueError, match="已停用"):
        await invoke(run, FETCH, url="https://example.org", background_task=True)


async def test_reload_rejects_old_replays_but_finishes_inflight_work(
    plugin, monkeypatch
):
    run = run_for(plugin)
    started, finish = asyncio.Event(), asyncio.Event()
    calls = []

    async def fetch(url):
        calls.append(url)
        started.set()
        await finish.wait()
        return {"ok": True, "content": "finished"}

    monkeypatch.setattr(plugin, "_do_fetch", fetch)
    url = "https://example.org/inflight"
    inflight = await invoke(run, FETCH, url=url, background_task=True)
    await asyncio.wait_for(started.wait(), 5)
    waiting, resume = pause_checked_replay(run.tools.get_tool(FETCH), monkeypatch)
    pending = await invoke(
        run, FETCH, url="https://example.org/pending", background_task=True
    )
    await asyncio.wait_for(waiting.wait(), 5)
    await plugin.terminate()
    replacement = main.GrokSearchPlugin(plugin.context, plugin.config)
    monkeypatch.setattr(
        replacement, "_do_fetch", AsyncMock(return_value={"ok": True, "content": "new"})
    )
    resume.set()
    rejected = await next_wake(plugin)
    assert rejected.source_id == task_id(pending)
    assert rejected.tool_result[1].isError
    assert "已停用" in rejected.tool_result[1].content[0].text
    finish.set()
    completed = await next_wake(plugin)
    assert completed.source_id == task_id(inflight)
    assert completed.tool_result[1].content[0].text == "finished"
    assert calls == [url]
    assert (await invoke(run_for(replacement), FETCH, url=url)).content[0].text == "new"


async def test_stop_before_receipt_and_during_execution(plugin, monkeypatch):
    run = run_for(plugin)
    event = run.context.event

    async def stop_while_preparing(source):
        assert source is event
        active_event_registry.get_background_stop_signal(source).set()
        return None, []

    monkeypatch.setattr(plugin, "_extract_content_from_event", stop_while_preparing)
    assert await invoke(run, SEARCH, query="q", background_task=True) is None
    assert plugin.context.get_event_queue().empty()

    started, cancelled = asyncio.Event(), asyncio.Event()

    async def fetch(url):
        started.set()
        try:
            await asyncio.Future()
        finally:
            cancelled.set()

    monkeypatch.setattr(plugin, "_do_fetch", fetch)
    run = run_for(plugin, "cancel")
    task_id(await invoke(run, FETCH, url="https://example.org", background_task=True))
    await asyncio.wait_for(started.wait(), 5)
    assert active_event_registry.stop_all(run.context.event.unified_msg_origin) == 1
    await asyncio.wait_for(cancelled.wait(), 5)
    assert plugin.context.get_event_queue().empty()


async def test_background_search_keeps_only_prepared_event_and_allowed_model_images(
    plugin, tmp_path
):
    def png(color):
        stream = BytesIO()
        PILImage.new("RGB", (2, 2), color).save(stream, format="PNG")
        return stream.getvalue()

    attached, inline, remote = map(png, ["red", "green", "blue"])
    attachment = tmp_path / "event.png"
    attachment.write_bytes(attached)
    requests = []
    image_requested, allow_download = asyncio.Event(), asyncio.Event()

    async def serve_image(request):
        image_requested.set()
        await allow_download.wait()
        return web.Response(body=remote, content_type="image/png")

    async def answer(request):
        requests.append(await request.json())
        return web.json_response({"choices": [{"message": {"content": "answer"}}]})

    app = web.Application()
    app.router.add_get("/image.png", serve_image)
    app.router.add_post("/v1/chat/completions", answer)
    async with TestServer(app) as server:
        plugin.config["connection_settings"] = {
            "base_url": str(server.make_url("/")),
            "api_key": "loopback-only",
        }
        run = run_for(plugin, components=[Image.fromFileSystem(attachment)])
        event = run.context.event
        url = str(server.make_url("/image.png"))
        data = "data:image/png;base64," + base64.b64encode(inline).decode()
        refs = [url, data]
        with event_context(event):
            event.track_temporary_local_file(str(attachment))
            receipt = await invoke(
                run,
                SEARCH,
                query="unique search input",
                image_urls=refs,
                background_task=True,
            )
        assert not attachment.exists()
        refs[:] = [str(attachment)]
        await asyncio.wait_for(image_requested.wait(), 5)
        allow_download.set()
        wake = await next_wake(plugin)

        page_url = str(server.make_url("/article"))
        fetch_receipt = await invoke(run, FETCH, url=page_url, background_task=True)
        fetch_wake = await next_wake(plugin)
        assert fetch_wake.source_id == task_id(fetch_receipt)
        assert fetch_wake.tool_result[0] == FETCH
        assert fetch_wake.tool_result[1].content[0].text == "answer"
        assert page_url not in fetch_wake.message_str

    assert wake.source_id == task_id(receipt)
    assert wake.tool_result[0] == SEARCH
    assert "answer" in wake.tool_result[1].content[0].text
    for raw in ["unique search input", url, str(attachment), data]:
        assert raw not in wake.message_str
    wire, fetch_wire = requests
    assert page_url in fetch_wire["messages"][-1]["content"]
    parts = wire["messages"][-1]["content"]
    assert "unique search input" in parts[0]["text"]
    images = [
        base64.b64decode(p["image_url"]["url"].split(",", 1)[1]) for p in parts[1:]
    ]
    assert images == [remote, inline, attached]
    assert "background_task" not in json.dumps(requests)
