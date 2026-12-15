"""Persistent command input and recovery for an authenticated play session."""

import json
import queue
import threading
import time

from navpath.nav import NavTimeout
from wowcli.command_help import COMMAND_HELP as COMMAND_HELP


class ActionDeadlineExceeded(Exception):
    """The active gameplay action has exhausted its budget."""


class GameplayStopped(SystemExit):
    """Keep step exit code 3 while carrying the reason through interactive dispatch."""

    def __init__(self, verb, reason, map_id, position, quest=None):
        super().__init__(3)
        self.details = {"verb": verb, "reason": str(reason), "exit_code": self.code,
                        "map": map_id, "position": position, "quest": int(quest) if quest else None}


def event_fields(fields):
    data = {key: value for key, value in fields.items() if key != "account"}
    if isinstance(data.get("data"), str):
        try:
            data["data"] = json.loads(data["data"])
        except ValueError:
            pass
    return data


class EventLog:
    """Record the same gameplay events as stdout, with structured fields."""

    def __init__(self, stream):
        self.stream = stream
        self.started = time.monotonic()

    def write(self, event, fields):
        row = {"time_ms": int((time.monotonic() - self.started) * 1000),
               "event": event, "fields": event_fields(fields)}
        print(json.dumps(row, ensure_ascii=True, separators=(",", ":")), file=self.stream, flush=True)


def emit_data(world, event, data, **fields):
    world.emit(event, **fields, data=json.dumps(data, ensure_ascii=True, separators=(",", ":")))


def recent_events(history, verb, args):
    """Select a bounded tail in arrival order without draining the event log."""
    limit = 10
    if args:
        size = args[0].removeprefix("limit=")
        if len(args) != 1 or size == args[0] or not size.isdecimal() or int(size) > history.maxlen:
            raise ValueError(f"usage: {verb} [limit=0..{history.maxlen}]")
        limit = int(size)
    return list(history)[-limit:] if limit else []


def logout_result(world):
    """A request can be refused even when transport and command dispatch succeeded."""
    try:
        confirmed = world.logout()
    except OSError:
        return {"confirmed": False, "status": "unconfirmed"}
    if confirmed:
        return {"confirmed": True, "status": "complete"}
    reason = getattr(world, "logout_refusal", None)
    if reason:
        names = {1: "combat", 2: "duel_or_freeze", 3: "falling"}
        return {"confirmed": False, "status": "refused", "reason_code": reason,
                "reason": names.get(reason, "unknown")}
    return {"confirmed": False, "status": "unconfirmed"}


def finish_interactive(world):
    if world is None or world.s.fileno() == -1:
        return False
    try:
        world.instance_progress.flush_history(world)
        result = logout_result(world)
        emit_data(world, "session_logout", result)
        return result["confirmed"]
    finally:
        world.s.close()


def _command(line, number):
    if not line.startswith("{"):
        return number, line
    payload = json.loads(line)
    if not isinstance(payload, dict):
        raise ValueError("a command request must be an object")
    request_id = payload.get("id", number)
    command = payload.get("command")
    if not isinstance(request_id, (int, str)):
        raise ValueError("command id must be a string or integer")
    if not isinstance(command, str) or not command.strip() or "\n" in command or "\r" in command:
        raise ValueError("command must be a non-empty single line")
    return request_id, command.strip()


def _read_commands(stream, pending, generation):
    number = 0
    try:
        for number, raw in enumerate(stream, 1):
            if number == 1:
                raw = raw.removeprefix("\ufeff")
            line = raw.strip()
            if not line:
                continue
            try:
                line.encode("utf-8")
                request_id, command = _command(line, number)
                # JSON escapes can also produce an unpaired surrogate.
                command.encode("utf-8")
            except UnicodeEncodeError:
                pending.put((number, None, "invalid command encoding, send UTF-8", generation()))
                continue
            except ValueError as exc:
                pending.put((number, None, str(exc), generation()))
                continue
            pending.put((request_id, command, None, generation()))
            if command.lower() == "exit":
                return
    except UnicodeDecodeError as exc:
        pending.put((number + 1, None, str(exc), generation()))
    pending.put(None)


def _recover(world, reconnect, guid, attempts):
    if guid is None:
        return None, "no active character to recover"
    world.s.close()
    for attempt in range(1, attempts + 1):
        delay = 1 << min(attempt - 1, 3)
        emit_data(world, "session_reconnecting", {"attempt": attempt, "limit": attempts, "delay_seconds": delay})
        time.sleep(delay)
        try:
            return reconnect(world, guid), None
        except OSError as exc:
            error = str(exc)
        except (RuntimeError, ValueError) as exc:
            return None, str(exc)
    return None, error


def run_interactive(world, dispatch, stream, *, reconnect=None, attempts=0):
    """Keep stdin open while world connections are replaced."""
    pending = queue.Queue(maxsize=16)
    generation = 0
    paused = False

    def current_generation():
        return generation

    threading.Thread(target=_read_commands, args=(stream, pending, current_generation), daemon=True).start()
    emit_data(world, "session_ready", {"interactive": True})
    active_guid = world.char_guid
    last_dispatched = None
    while True:
        in_flight = None
        try:
            try:
                request = pending.get_nowait()
            except queue.Empty:
                world.pump(0.25)
                continue
            if request is None:
                return 0
            request_id, command, error, received = request
            result = {"id": request_id}
            if error is not None:
                emit_data(world, "command_result", dict(result, status="error", error=error))
                continue
            if command.lower() == "exit":
                emit_data(world, "command_result", dict(result, status="dispatched"))
                return 0
            if received != generation:
                emit_data(world, "command_result", dict(result, status="not_dispatched", error="session changed"))
                continue
            if command.lower() == "resume":
                if not paused:
                    emit_data(world, "command_result", dict(result, status="error", error="session is already active"))
                    continue
                generation += 1
                paused = False
                emit_data(world, "session_resumed", {"character_guid": str(active_guid)})
            elif paused:
                emit_data(world, "command_result", dict(result, status="not_dispatched",
                                                      error="type resume after reconnecting"))
                continue
            else:
                in_flight = result
                try:
                    dispatch(world, command)
                except (SystemExit, ValueError, NavTimeout) as exc:
                    details = exc.details if isinstance(exc, GameplayStopped) else {}
                    emit_data(world, "command_result", dict(result, status="error", error=str(exc), **details))
                    continue
                active_guid = world.char_guid or active_guid
                last_dispatched = request_id
                in_flight = None
            emit_data(world, "command_result", dict(result, status="dispatched"))
            world.pump(0.1)
        except OSError as exc:
            if in_flight is not None:
                emit_data(world, "command_result", dict(in_flight, status="unconfirmed", error=str(exc)))
            error = str(exc)
            if reconnect is not None and attempts and isinstance(exc, ConnectionError):
                emit_data(world, "session_disconnected", {"character_guid": str(active_guid) if active_guid else None,
                                                         "last_dispatched_id": last_dispatched,
                                                         "unconfirmed_id": in_flight["id"] if in_flight else None,
                                                         "error": error})
                replacement, error = _recover(world, reconnect, active_guid, attempts)
                if replacement is not None:
                    world = replacement
                    paused = True
                    generation += 1
                    last_dispatched = None
                    emit_data(world, "session_reconnected", {"character_guid": str(active_guid),
                                                            "character": world.char_name, "map": world.map_id,
                                                            "paused": True, "next_command": "resume"})
                    continue
            emit_data(world, "session_end", {"status": "connection_lost", "error": error})
            return 1
