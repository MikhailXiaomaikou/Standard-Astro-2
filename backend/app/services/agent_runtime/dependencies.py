"""Explicit collaborators supplied by the caller of an agent loop."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass


@dataclass(frozen=True)
class RuntimeDependencies:
    llm_messages_create: Callable[..., Awaitable[dict]]
    execute_tool_calls: Callable[..., Awaitable[list[dict]]]
    filter_tools: Callable[[list[dict]], list[dict]]
    research_focus: str
