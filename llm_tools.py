"""把本次 Grok 工具调用交给 AstrBot 的前台或后台执行器。"""

from contextlib import aclosing
from contextvars import ContextVar
from copy import copy
from inspect import Parameter, signature

import docstring_parser
from astrbot.api import FunctionTool
from astrbot.core.astr_agent_runtime.context import AgentContextWrapper
from astrbot.core.astr_agent_runtime.tool_executor import FunctionToolExecutor
from astrbot.core.provider.func_tool_manager import PY_TO_JSON_TYPE
from astrbot.core.resource_settings import tool_ref
from astrbot.core.utils.active_event_registry import active_event_registry
from jsonschema import Draft202012Validator

from .tool.fetch_service import is_valid_fetch_url

# 后台重入受保护的搜索工具时，复用该请求在事件结束前提取的内容。
prepared_search_message: ContextVar[tuple[str | None, list[str]] | None] = ContextVar(
    "grok_prepared_search_message", default=None
)


class _CheckedRequest(FunctionTool):
    """只重放本次调用已选中的受保护工具，不向宿主调度器传入业务参数。"""

    def __init__(self, checked, arguments, message):
        super().__init__(
            name=checked.name,
            description=checked.description,
            parameters={"type": "object", "properties": {}},
            handler_module_path=checked.handler_module_path,
            is_background_task=True,
        )
        self._checked = checked
        self._arguments = arguments
        self._message = message

    async def call(self, context: AgentContextWrapper):
        token = prepared_search_message.set(self._message)
        try:
            return await self._checked.call(context, **self._arguments)
        finally:
            prepared_search_message.reset(token)


class GrokTool(FunctionTool):
    """按业务方法的文档注册前台工具，提交后台请求前校验并绑定输入。"""

    def __init__(self, name, method, prepare_search=None):
        doc = docstring_parser.parse(method.__doc__)
        params = signature(method).parameters
        properties = {}
        required = []
        for arg in doc.params:
            prop = {
                "type": PY_TO_JSON_TYPE.get(arg.type_name, arg.type_name),
                "description": arg.description,
            }
            default = params[arg.arg_name].default
            if default is Parameter.empty:
                required.append(arg.arg_name)
            else:
                prop["default"] = default
            properties[arg.arg_name] = prop
        properties["background_task"] = {
            "type": "boolean",
            "default": False,
            "description": "Set true to receive a task ID and wake this conversation with the result. Runs inline if direct user delivery is unavailable. Default false.",
        }
        super().__init__(
            name=name,
            description=doc.description.strip(),
            parameters={
                "type": "object",
                "properties": properties,
                "required": required,
                "additionalProperties": False,
            },
        )
        self._method = method
        self._prepare_search = prepare_search
        # 兼容搜索已接受的图片列表，模型仍看到原有的字符串参数说明。
        if prepare_search is not None:
            properties = properties | {
                "image_urls": {"type": ["string", "array"], "items": {"type": "string"}}
            }
        self._validator = Draft202012Validator(
            self.parameters | {"properties": properties}
        )

    async def call(
        self, run_context: AgentContextWrapper, *, background_task: bool = False, **args
    ):
        if not isinstance(background_task, bool):
            raise ValueError("background_task 必须是布尔值")
        if not self.active:
            raise ValueError(f"{self.name} 已停用")
        if not background_task or not run_context.context.send_to_user:
            return await self._method(run_context.context.event, **args)

        checked = run_context.tools.get_tool(self.name) if run_context.tools else None
        if (
            not checked
            or not checked.active
            or getattr(checked, "resource_ref", None) != tool_ref(self)
        ):
            raise ValueError(f"当前调用没有获准使用 {self.name}")

        snapshot = copy(run_context)
        snapshot.context = copy(run_context.context)
        if isinstance(args.get("image_urls"), (list, tuple)):
            args["image_urls"] = list(args["image_urls"])
        if error := next(self._validator.iter_errors(args), None):
            reason = (
                error.message
                if error.validator != "type"
                else f"{error.json_path} 类型不正确"
            )
            raise ValueError(f"{self.name}: {reason}")
        for name in self.parameters["required"]:
            if not args[name].strip():
                raise ValueError(f"{name} 不能为空")
        event = snapshot.context.event
        if active_event_registry.get_background_stop_signal(event).is_set():
            return None

        message = None
        if self._prepare_search is not None:
            message = await self._prepare_search(event, args.get("image_urls", ""))
        elif not is_valid_fetch_url(args["url"]):
            raise ValueError("请提供完整的 HTTP/HTTPS URL")
        request = _CheckedRequest(checked, args, message)
        async with aclosing(
            FunctionToolExecutor.execute(request, snapshot)
        ) as receipts:
            return await anext(receipts, None)
