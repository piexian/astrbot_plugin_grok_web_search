"""在临时宿主目录与真实资源数据库中验证旧 Skill 的一次性退役。"""

from unittest.mock import Mock

import pytest
import pytest_asyncio
from aiohttp import web
from aiohttp.test_utils import TestServer
from astrbot.core import resource_settings
from astrbot.core.db.sqlite import SQLiteDatabase
from astrbot.core.resource_settings import ResourceRef, update_setting
from astrbot.core.utils.shared_preferences import SharedPreferences
from conftest import load
from native_services import SERVICE_ID, initialize_plugin, service_context

pytestmark = pytest.mark.asyncio
main = load("main")
legacy = load("legacy_skill")
LOCAL = ResourceRef("skill", "local", None, "grok-search")
MARKER = ".managed-files.txt"
FILES = {"SKILL.md": b"# grok-search\n", "scripts/grok_search.py": b"# old entry\n"}
MANIFEST = "SKILL.md\nscripts/grok_search.py\ntool/tool.py\n"


@pytest.fixture
def paths(tmp_path, monkeypatch):
    monkeypatch.setenv("ASTRBOT_ROOT", str(tmp_path))
    data = tmp_path / "data"
    return {
        "persistent": data / "plugin_data" / main.PLUGIN_NAME / "skill",
        "local": data / "skills" / LOCAL.name,
    }


@pytest_asyncio.fixture
async def db(tmp_path, monkeypatch):
    database = SQLiteDatabase(str(tmp_path / "resources.db"))
    await database.initialize()
    prefs = SharedPreferences(database)
    monkeypatch.setattr(resource_settings, "sp", prefs)
    try:
        yield database
    finally:
        await prefs.close()
        await database.engine.dispose()


async def stored(db, ref=LOCAL):
    row = await db.get_preference(resource_settings.SETTINGS_SCOPE, "global", ref.key)
    return row.value["val"] if row else None


def managed_install(paths):
    for directory in paths.values():
        (directory / "scripts").mkdir(parents=True)
        for name, content in FILES.items():
            (directory / name).write_bytes(content)
    marker = paths["persistent"] / MARKER
    marker.write_text(MANIFEST, encoding="utf-8")
    return marker


async def start(config=None):
    plugin = main.GrokSearchPlugin(service_context(), config)
    await initialize_plugin(plugin)
    return plugin


async def test_retire_only_proven_local_once_per_managed_install(
    paths, db, monkeypatch
):
    marker = managed_install(paths)
    private = {
        directory / name: f"{directory.name}: {name}".encode()
        for directory in paths.values()
        for name in ("config.json", "config.local.json")
    }
    for path, content in private.items():
        path.write_bytes(content)
    marker.write_text(MANIFEST + "config.json\n../other/SKILL.md\n", encoding="utf-8")
    read = Mock(wraps=legacy._open_regular)
    monkeypatch.setattr(legacy, "_open_regular", read)
    others = [
        ResourceRef("skill", "plugin", "other/provider", LOCAL.name),
        ResourceRef("skill", "sandbox", None, LOCAL.name),
        ResourceRef("skill", "local", None, "another-skill"),
    ]
    for ref in [LOCAL, *others]:
        await update_setting(ref, enabled=True, label="keep")

    await start({"tool_settings": {"enable_skill": True}})
    assert await stored(db) == {"enabled": False, "label": "keep"}
    for ref in others:
        assert await stored(db, ref) == {"enabled": True, "label": "keep"}
    expected = {directory / name for directory in paths.values() for name in FILES}
    assert {call.args[0] for call in read.call_args_list} == expected | {marker}
    assert not marker.exists()
    for directory in paths.values():
        for name, content in FILES.items():
            assert (directory / name).read_bytes() == content
    for path, content in private.items():
        assert path.read_bytes() == content

    await update_setting(LOCAL, enabled=True)
    await start()
    assert (await stored(db))["enabled"]
    marker.write_text(MANIFEST, encoding="utf-8")
    await start()
    assert not (await stored(db))["enabled"]
    assert not marker.exists()


@pytest.mark.parametrize("grouped", [True, False])
@pytest.mark.parametrize("fetch", [True, False])
async def test_no_marker_ignores_old_switch_and_leaves_skills_alone(
    paths, monkeypatch, grouped, fetch
):
    read = Mock(wraps=legacy._open_regular)
    monkeypatch.setattr(legacy, "_open_regular", read)
    settings = {"enable_skill": True, "enable_fetch": fetch}
    plugin = await start({"tool_settings": settings} if grouped else settings)
    tools = plugin.context.get_llm_tool_manager().func_list
    names = ["grok_web_search", "grok_web_fetch"] if fetch else ["grok_web_search"]
    assert [tool.name for tool in tools] == names
    assert all(tool.active for tool in tools)
    assert settings["enable_skill"] is True
    read.assert_called_once_with(paths["persistent"] / MARKER)
    assert not paths["local"].parent.exists() and not paths["persistent"].exists()


@pytest.mark.parametrize(
    ("side", "name", "replacement"),
    [
        ("persistent", MARKER, None),
        ("persistent", MARKER, b"SKILL.md\n"),
        ("persistent", MARKER, b"scripts/grok_search.py\n"),
        ("persistent", "SKILL.md", None),
        ("local", "scripts/grok_search.py", None),
        ("local", "SKILL.md", b"# my-version\n"),
        ("local", "scripts/grok_search.py", b"# new entry\n"),
    ],
)
async def test_incomplete_or_custom_install_is_untouched(
    paths, db, side, name, replacement
):
    marker = managed_install(paths)
    target = paths[side] / name
    if replacement is None:
        target.unlink()
    else:
        target.write_bytes(replacement)
    await start()
    assert await stored(db) is None
    assert marker.exists() == (target != marker or replacement is not None)
    if replacement is not None:
        assert target.read_bytes() == replacement


@pytest.mark.parametrize(
    ("side", "name"),
    [
        ("persistent", "../.."),
        ("persistent", ".."),
        ("persistent", "."),
        ("persistent", MARKER),
        ("persistent", "SKILL.md"),
        ("persistent", "scripts"),
        ("persistent", "scripts/grok_search.py"),
        ("local", "../.."),
        ("local", ".."),
        ("local", "."),
        ("local", "SKILL.md"),
        ("local", "scripts"),
        ("local", "scripts/grok_search.py"),
    ],
)
async def test_symlinks_to_identical_files_or_directories_are_not_proof(
    paths, tmp_path, db, side, name
):
    marker = managed_install(paths)
    target = (paths[side] / name).resolve()
    outside = target.rename(tmp_path / "outside")
    target.symlink_to(outside, target_is_directory=outside.is_dir())
    await start()
    assert target.is_symlink() and marker.exists()
    assert await stored(db) is None


async def test_failed_write_keeps_marker_and_search_available(paths, db, monkeypatch):
    marker = managed_install(paths)
    warning = Mock(wraps=main.logger.warning)
    monkeypatch.setattr(main.logger, "warning", warning)
    async with db.engine.begin() as connection:
        await connection.exec_driver_sql(
            "CREATE TRIGGER reject_switch BEFORE INSERT ON preferences "
            "BEGIN SELECT RAISE(ABORT, 'switch write failed'); END"
        )

    async def answer(request):
        return web.json_response({"choices": [{"message": {"content": "still works"}}]})

    app = web.Application()
    app.router.add_post("/v1/chat/completions", answer)
    async with TestServer(app) as server:
        plugin = await start({"enable_skill": True})
        plugin.config["connection_settings"] = {
            "base_url": str(server.make_url("/")),
            "api_key": "loopback-only",
        }
        service = await plugin.context.service.require(
            f"piexian/{main.PLUGIN_NAME}", SERVICE_ID
        )
        assert (await service.search("still available?"))["content"] == "still works"
    assert await stored(db) is None and marker.is_file()
    assert plugin.context.get_llm_tool_manager().get_func("grok_web_search").active
    assert any(
        "grok-search" in str(call) and "switch write failed" in str(call)
        for call in warning.call_args_list
    )
    async with db.engine.begin() as connection:
        await connection.exec_driver_sql("DROP TRIGGER reject_switch")
    await start()
    assert await stored(db) == {"enabled": False} and not marker.exists()
