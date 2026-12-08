"""Public API for explicitly enabled WoWCli plugins."""

from dataclasses import dataclass
from typing import Callable, Mapping


API_VERSION = 1


@dataclass(frozen=True)
class PluginContext:
    """Run a built-in command and read the events observed during it."""

    run: Callable[[str], list[dict]]


@dataclass(frozen=True)
class PluginCommand:
    usage: str
    handler: Callable[[PluginContext, list[str]], dict]


@dataclass(frozen=True)
class Plugin:
    name: str
    commands: Mapping[str, PluginCommand]
    events: frozenset[str] = frozenset()
    observe: Callable[[str, dict], None] | None = None
