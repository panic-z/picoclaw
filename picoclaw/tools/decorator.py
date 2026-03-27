import inspect
from typing import Callable, get_type_hints

from pydantic import TypeAdapter

_deferred_registrations: list = []


def tool(
    safety: "SafetyLevel" = None,
    name: str | None = None,
):
    """Decorator to create a tool from a function."""
    from .base import FunctionTool, SafetyLevel

    if safety is None:
        safety = SafetyLevel.MODERATE

    def decorator(fn: Callable) -> FunctionTool:
        tool_name = name or fn.__name__
        description = (fn.__doc__ or "").split("\n")[0].strip()

        hints = get_type_hints(fn)
        sig = inspect.signature(fn)

        properties = {}
        required = []

        for param_name, param in sig.parameters.items():
            if param_name == "return":
                continue

            param_type = hints.get(param_name, str)

            try:
                schema = TypeAdapter(param_type).json_schema()
                schema.pop("title", None)
            except Exception:
                schema = {"type": "string"}

            properties[param_name] = schema

            if param.default == inspect.Parameter.empty:
                required.append(param_name)

        parameters = {
            "type": "object",
            "properties": properties,
            "required": required,
        }

        wrapped = FunctionTool(
            fn=fn,
            name=tool_name,
            description=description,
            parameters=parameters,
            safety_level=safety,
        )

        _deferred_registrations.append(wrapped)
        return wrapped

    return decorator


def _flush_registrations():
    """Register all deferred tools."""
    from .registry import register

    for t in _deferred_registrations:
        register(t)
    _deferred_registrations.clear()
