"""Load opt-in extensions and route plugin actions and observations."""

import re
from copy import deepcopy
from importlib import import_module
from threading import get_ident

from wowcli import session
from wowcli.plugins import API_VERSION, Plugin, PluginCommand, PluginContext


BUNDLED = {"quest-tracker": "wowcli.plugins.quest_tracker", "quest-runner": "wowcli.plugins.quest_runner"}
COMMANDS = {"plugin", "plugins"}
NAME = re.compile(r"[a-z][a-z0-9-]*")


def load(specs):
    plugins = []
    names = set()
    for spec in specs:
        try:
            module = import_module(BUNDLED.get(spec, spec))
            if getattr(module, "PLUGIN_API_VERSION", None) != API_VERSION:
                raise ValueError(f"expected plugin API version {API_VERSION}")
            plugin = module.create_plugin()
            if not isinstance(plugin, Plugin) or not NAME.fullmatch(plugin.name):
                raise ValueError("expected a Plugin with a lower-case name")
            if plugin.name in names:
                raise ValueError(f"duplicate plugin name {plugin.name}")
            for name, command in plugin.commands.items():
                if (not NAME.fullmatch(name) or not isinstance(command, PluginCommand)
                        or not callable(command.handler)):
                    raise ValueError(f"invalid command {name!r}")
            if plugin.events and not callable(plugin.observe):
                raise ValueError("event subscriptions require an observer")
        except (Exception, SystemExit) as exc:
            raise ValueError(f"could not load plugin {spec}: {exc}") from exc
        plugins.append(plugin)
        names.add(plugin.name)
    return PluginHost(plugins) if plugins else None


class PluginHost:
    def __init__(self, plugins):
        self.plugins = {plugin.name: plugin for plugin in plugins}
        self.listeners = {}
        self.observer_errors = {}
        self._capture = None
        for plugin in plugins:
            for event in plugin.events:
                self.listeners.setdefault(event, []).append(plugin)

    def describe(self):
        return [
            {"name": plugin.name, "observer_error": self.observer_errors.get(plugin.name),
             "commands": [command.usage for command in plugin.commands.values()]}
            for plugin in self.plugins.values()
        ]

    def receive(self, world, event, fields):
        observers = self.listeners.get(event, ())
        if self._capture is None and not observers:
            return
        data = session.event_fields(fields)
        if self._capture is not None:
            self._capture.append({"event": event, "fields": deepcopy(data)})
        for plugin in observers:
            if plugin.name in self.observer_errors:
                continue
            try:
                plugin.observe(event, deepcopy(data))
            except (Exception, SystemExit) as exc:
                message = str(exc)
                self.observer_errors[plugin.name] = message
                session.emit_data(world, "plugin_error",
                                  {"plugin": plugin.name, "phase": "observation", "error": message})

    def execute(self, world, args, dispatch):
        if len(args) < 2:
            raise ValueError("usage: plugin NAME COMMAND [ARGS...]")
        name, verb, *rest = args
        plugin = self.plugins.get(name)
        if plugin is None:
            raise ValueError(f"plugin {name!r} is not enabled")
        command = plugin.commands.get(verb)
        if command is None:
            raise ValueError(f"unknown command {verb!r} for plugin {name!r}")
        owner = get_ident()
        active = True
        connection_error = None

        def run_builtin(line):
            nonlocal connection_error
            if connection_error is not None:
                raise connection_error
            if not active or self._capture is not None or get_ident() != owner:
                raise ValueError("built-in actions must run inside a plugin command")
            if not isinstance(line, str) or not line.strip() or "\n" in line or "\r" in line:
                raise ValueError("expected one built-in command line")
            if line.split()[0].lower() in COMMANDS | {"exit"}:
                raise ValueError("choose a built-in gameplay command")
            events = []
            self._capture = events
            try:
                dispatch(line)
            except ConnectionError as exc:
                connection_error = exc
                raise
            finally:
                self._capture = None
            return events

        try:
            result = command.handler(PluginContext(run_builtin), rest)
            active = False
            if connection_error is not None:
                raise connection_error
            if not isinstance(result, dict):
                raise TypeError("plugin commands must return a dictionary")
            session.emit_data(world, "plugin_result", {"plugin": name, "command": verb, "result": result})
        except (Exception, SystemExit) as exc:
            if connection_error is not None:
                raise connection_error
            raise ValueError(f"plugin {name} {verb}: {exc}") from exc
        finally:
            active = False


def execute(world, host, verb, args, dispatch):
    if verb == "plugins":
        if args:
            raise ValueError("usage: plugins")
        session.emit_data(world, "plugin_list", {"api_version": API_VERSION,
                                                 "enabled": host.describe() if host else []})
        return
    if host is None:
        raise ValueError("no plugins enabled. Use --plugin when starting WoWCli")
    host.execute(world, args, dispatch)
