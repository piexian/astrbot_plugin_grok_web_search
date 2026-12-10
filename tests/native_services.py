"""用 AstrBot 的服务注册表和插件身份运行提供方初始化。"""

from contextlib import contextmanager
from types import SimpleNamespace

import yaml
from astrbot.api.star import Context
from astrbot.core.provider.func_tool_manager import FunctionToolManager
from astrbot.core.star.plugin_service import PluginServiceRegistry
from astrbot.core.star.star import StarMetadata
from astrbot.core.utils.plugin_scope import plugin_scope
from conftest import ROOT

SERVICE_ID = "grok-web-search"


def service_context():
    context = object.__new__(Context)
    context.provider_manager = SimpleNamespace(llm_tools=FunctionToolManager())
    context.service = PluginServiceRegistry()
    return context


@contextmanager
def provider_initialization(context):
    metadata = yaml.safe_load((ROOT / "metadata.yaml").read_text(encoding="utf-8"))
    owner = StarMetadata(name=metadata["name"], author=metadata["author"])
    with plugin_scope(owner.plugin_id), context.service._lifecycle(owner):
        yield owner


async def initialize_plugin(plugin):
    with provider_initialization(plugin.context) as owner:
        await plugin.initialize()
    return owner
