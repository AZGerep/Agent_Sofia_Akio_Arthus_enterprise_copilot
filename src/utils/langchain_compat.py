"""Compatibility boundary for optional LangChain/LangGraph dependencies.

Production images install the real packages from requirements.txt. Lightweight CI
or audit environments may not have them installed; deterministic business tests
must still run. Keep every optional import behind this boundary instead of
sprinkling try/except blocks across the codebase.
"""
from __future__ import annotations

import inspect
from dataclasses import dataclass, field
from typing import Any, Callable

LANGCHAIN_AVAILABLE = True
LANGGRAPH_AVAILABLE = True

try:  # pragma: no cover - exercised only when dependencies are installed
    from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage
except Exception:  # pragma: no cover - fallback is tested in lightweight envs
    LANGCHAIN_AVAILABLE = False

    @dataclass
    class BaseMessage:  # type: ignore[no-redef]
        content: str = ""
        tool_calls: list[Any] = field(default_factory=list)

    class HumanMessage(BaseMessage):  # type: ignore[no-redef]
        pass

    class SystemMessage(BaseMessage):  # type: ignore[no-redef]
        pass

    class AIMessage(BaseMessage):  # type: ignore[no-redef]
        pass

try:  # pragma: no cover
    from langchain_core.tools import tool
except Exception:  # pragma: no cover
    LANGCHAIN_AVAILABLE = False

    def tool(func: Callable | None = None, *args: Any, **kwargs: Any):  # type: ignore[no-redef]
        def decorate(fn: Callable) -> Callable:
            setattr(fn, "name", getattr(fn, "__name__", "tool"))
            setattr(fn, "description", inspect.getdoc(fn) or "")
            return fn
        return decorate(func) if callable(func) else decorate

try:  # pragma: no cover
    from langchain_core.utils.function_calling import convert_to_openai_tool
except Exception:  # pragma: no cover
    LANGCHAIN_AVAILABLE = False

    def convert_to_openai_tool(fn: Callable) -> dict[str, Any]:  # type: ignore[no-redef]
        return {
            "type": "function",
            "function": {
                "name": getattr(fn, "name", getattr(fn, "__name__", "tool")),
                "description": getattr(fn, "description", inspect.getdoc(fn) or ""),
                "parameters": {"type": "object", "properties": {}},
            },
        }

try:  # pragma: no cover
    from langchain_openai import AzureChatOpenAI, AzureOpenAIEmbeddings
except Exception:  # pragma: no cover
    LANGCHAIN_AVAILABLE = False

    class AzureChatOpenAI:  # type: ignore[no-redef]
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            self.args = args
            self.kwargs = kwargs

        def bind_tools(self, tools: list[Any]):
            return self

        async def ainvoke(self, messages: list[BaseMessage]):
            raise RuntimeError("langchain_openai is not installed")

    class AzureOpenAIEmbeddings:  # type: ignore[no-redef]
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            self.args = args
            self.kwargs = kwargs

        async def aembed_query(self, query: str) -> list[float]:
            raise RuntimeError("langchain_openai is not installed")

        def embed_query(self, query: str) -> list[float]:
            raise RuntimeError("langchain_openai is not installed")

try:  # pragma: no cover
    from langgraph.graph import END, StateGraph
    from langgraph.graph.message import add_messages
    from langgraph.checkpoint.memory import MemorySaver
except Exception:  # pragma: no cover
    LANGGRAPH_AVAILABLE = False
    END = "__end__"

    def add_messages(left: list[Any] | None, right: list[Any] | None) -> list[Any]:
        return list(left or []) + list(right or [])

    class MemorySaver:  # type: ignore[no-redef]
        pass

    class _UnsupportedCompiledGraph:
        async def ainvoke(self, state: dict[str, Any], config: dict[str, Any] | None = None) -> dict[str, Any]:
            raise RuntimeError("langgraph is not installed")

    class StateGraph:  # type: ignore[no-redef]
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        def add_node(self, *args: Any, **kwargs: Any) -> None:
            pass

        def set_entry_point(self, *args: Any, **kwargs: Any) -> None:
            pass

        def add_edge(self, *args: Any, **kwargs: Any) -> None:
            pass

        def add_conditional_edges(self, *args: Any, **kwargs: Any) -> None:
            pass

        def compile(self, *args: Any, **kwargs: Any) -> _UnsupportedCompiledGraph:
            return _UnsupportedCompiledGraph()
