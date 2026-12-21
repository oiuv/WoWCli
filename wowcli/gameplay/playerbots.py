"""Recruit and direct PlayerBots through the realm's ordinary player chat."""

import math
import re
import time

from wowcli.session import emit_data


COMMANDS = {"bot-roster", "bot-recruit", "bot-rejoin", "bot-order"}
CLASSES = {"warrior", "paladin", "hunter", "rogue", "priest", "shaman", "mage", "warlock",
           "druid", "dk", "monk"}
ORDERS = {"follow", "stay", "attack", "pull", "who"}
ORDER_REPLY_WAIT = 2.0
ORDER_MAX_REPLY_WAIT = 30.0
# ChatShortcutActions and the realm's ai_playerbot_texts translations.
SHORTCUT_REPLIES = {
    "follow": {"following", "je suis", "te sigo", "следую"},
    "stay": {"staying", "je reste ici", "me quedo aqui", "стою"},
}
REJECTIONS = ("playerbot system is currently disabled", "you cannot control bots yet",
              "there is no such command", "you do not have permission", "add class failed",
              "choose the alliance or horde", "error: invalid class")
COLORS = re.compile(r"\|c[0-9a-fA-F]{8}|\|r")
ROSTER_PREFIX = "Bot roster:"


def _members(world):
    group = world.party.group
    return group["members"] if group else []


def _system(world, text, prefixes, timeout):
    started = time.time()

    def reply():
        for timestamp, kind, raw in getattr(world, "chat_lines", ()):
            if timestamp >= started and kind == "SYSTEM":
                value = COLORS.sub("", raw).strip()
                if value.casefold().startswith(prefixes):
                    return value
        return None

    world.send_chat("say", text)
    world.play._wait(reply, timeout)
    return reply()


def parse_roster(reply):
    if not reply or not reply.startswith(ROSTER_PREFIX):
        return None
    roster = {}
    for segment in reply[len(ROSTER_PREFIX):].split(","):
        label = segment.strip()
        if not label:
            continue
        name, space, player_class = label[1:].partition(" ")
        if label[0] not in "+-" or not name or not space or not player_class:
            return None
        roster[name.casefold()] = {"name": name, "class": player_class, "online": label[0] == "+"}
    return roster


def _roster(world, timeout=3.0):
    raw = _system(world, ".npcbot list", (ROSTER_PREFIX.casefold(),) + REJECTIONS, timeout)
    return parse_roster(raw), raw


def _snapshot(world, roster):
    members = _members(world)
    indexed = {row["name"].casefold(): row for row in members}
    assigned = {role for row in members if row["online"] for role in row["role_names"]}
    return {
        "group_guid": world.party.group["guid"] if world.party.group else None,
        "missing_assigned_roles": [role for role in ("tank", "healer", "dps") if role not in assigned],
        "group": members,
        "bots": [dict(row, in_group=key in indexed,
                      guid=indexed[key]["guid"] if key in indexed else None,
                      group_roles=indexed[key]["role_names"] if key in indexed else [])
                 for key, row in (roster or {}).items()],
    }


def recruit(world, args):
    usage = "usage: bot-recruit CLASS [timeout=SECONDS]"
    if not 1 <= len(args) <= 2 or args[0].casefold() not in CLASSES:
        raise ValueError(usage)
    player_class = args[0].casefold()
    if len(args) == 2 and not args[1].startswith("timeout="):
        raise ValueError(usage)
    timeout = float(args[1][8:]) if len(args) == 2 else 15.0
    if not math.isfinite(timeout) or not 2 <= timeout <= 120:
        raise ValueError("recruit timeout must be 2 to 120 seconds")
    deadline = time.monotonic() + timeout
    before, note = _roster(world, min(3.0, timeout / 3))
    result = {"class": player_class, "bot": None, "realm_reply": note}
    if before is None:
        return dict(result, status="unavailable" if note else "roster_unconfirmed")
    prior_members = {row["guid"] for row in _members(world)}
    accepted = f"add class {player_class}"
    reply = _system(world, f".npcbot addclass {player_class}", (accepted,) + REJECTIONS,
                    min(3.0, max(0.0, deadline - time.monotonic())))
    result["realm_reply"] = reply
    if reply and reply.casefold() != accepted:
        return dict(result, status="rejected")
    available = max(0.0, deadline - time.monotonic() - 1.0)
    world.play._wait(lambda: any(row["guid"] not in prior_members and row["guid"] != str(world.char_guid)
                                 for row in _members(world)), available)
    roster, note = _roster(world, max(0.0, deadline - time.monotonic()))
    snapshot = _snapshot(world, roster)
    expected_class = "deathknight" if player_class == "dk" else player_class
    matches = [row for row in snapshot["bots"] if row["name"].casefold() not in before
               and row["class"].replace(" ", "").casefold() == expected_class]
    joined = [row for row in matches if row["in_group"]]
    if len(joined) == 1:
        return dict(result, status="joined", bot=joined[0], roster=snapshot)
    if len(matches) == 1:
        return dict(result, status="online", bot=matches[0], roster=snapshot)
    return dict(result, status="requested" if reply else "unconfirmed", roster=snapshot, roster_reply=note)


def order(world, args):
    usage = "usage: bot-order follow|stay|attack|pull|who [BOT_NAME|subgroup=1..8] [wait=SECONDS]"
    timeout = ORDER_REPLY_WAIT
    if len(args) >= 2 and args[-1].startswith("wait="):
        timeout = float(args[-1][5:])
        args = args[:-1]
    if (not math.isfinite(timeout) or not 0 <= timeout <= ORDER_MAX_REPLY_WAIT
            or not 1 <= len(args) <= 2 or args[0] not in ORDERS
            or (args[0] in {"pull", "who"} and len(args) != 2)):
        raise ValueError(usage)
    command = args[0]
    recipient = args[1] if len(args) == 2 else None
    subgroup = None
    if recipient and recipient.startswith("subgroup="):
        number = recipient.partition("=")[2]
        if command not in {"follow", "stay", "attack"} or len(number) != 1 or number not in "12345678":
            raise ValueError(usage)
        subgroup = int(number)
    roster, note = _roster(world)
    if roster is None:
        return {"status": "unavailable" if note else "roster_unconfirmed", "realm_reply": note}
    group = world.party.group
    if not group:
        return {"status": "no_group"}
    if subgroup is not None and not group["raid"]:
        return {"status": "not_raid", "subgroup": subgroup}
    targets = [member for member in group["members"] if member["online"]
               and member["name"].casefold() in roster]
    if subgroup is not None:
        targets = [row for row in targets if row["subgroup_number"] == subgroup]
    elif recipient:
        targets = [row for row in targets if row["name"].casefold() == recipient.casefold()]
    if not targets:
        return {"status": "no_matching_bot"}
    guids = {row["guid"] for row in targets}
    start = world.whispers.sequence
    expected = SHORTCUT_REPLIES.get(command)

    def replies():
        return [{"bot": str(guid), "text": text} for number, direction, guid, text in world.whispers.messages
                if number > start and direction == "received" and str(guid) in guids
                and (expected is None or COLORS.sub("", text).strip().casefold() in expected)]

    channel = "whisper" if recipient else ("raid" if group["raid"] else "party")
    if channel == "whisper":
        for row in targets:
            world.send_chat(channel, command, target=row["name"])
    else:
        world.send_chat(channel, command, target=None)
    if timeout:
        world.play._wait(lambda: {row["bot"] for row in replies()} == guids, timeout)
    observed = replies()
    responded = {row["bot"] for row in observed}
    result = {"status": "reply_observed" if observed else "sent", "order": command, "channel": channel,
            "targets": [{"name": row["name"], "guid": row["guid"]} for row in targets], "replies": observed,
            "missing_reply_guids": [row["guid"] for row in targets if row["guid"] not in responded]}
    if subgroup is not None:
        result["subgroup"] = subgroup
    return result


def rejoin(world, args):
    usage = "usage: bot-rejoin BOT_NAME [timeout=SECONDS]"
    if not 1 <= len(args) <= 2 or not args[0].isalpha() or (len(args) == 2 and not args[1].startswith("timeout=")):
        raise ValueError(usage)
    timeout = float(args[1][8:]) if len(args) == 2 else 15.0
    if not math.isfinite(timeout) or not 2 <= timeout <= 120:
        raise ValueError("rejoin timeout must be 2 to 120 seconds")
    group = world.party.group
    if not group:
        return {"status": "not_grouped", "request_sent": False}
    result = {"name": args[0], "request_sent": False}
    if group["lfg"] or group["group_type"] & 1:
        return dict(result, status="managed_group")
    key = args[0].casefold()
    member = next((row for row in group["members"] if row["name"].casefold() == key), None)
    if member is None:
        return dict(result, status="member_not_found")
    result.update(name=member["name"], guid=member["guid"])
    if member["online"]:
        return dict(result, status="already_online")

    def current_member():
        current = world.party.group
        if current and current["guid"] == group["guid"]:
            return next((row for row in current["members"] if row["guid"] == member["guid"]), None)
        return None

    deadline = time.monotonic() + timeout
    prefix = f"add: {key} -"
    reply = _system(world, f'.npcbot add {member["name"]}', (prefix,) + REJECTIONS, min(3.0, timeout / 2))
    result.update(realm_reply=reply, request_sent=True)
    if reply and reply.casefold() != f"{prefix} ok":
        return dict(result, status="rejected")
    world.play._wait(lambda: (current_member() or {}).get("online", True),
                     max(0.0, deadline - time.monotonic() - 1.0))
    roster, note = _roster(world, min(3.0, max(0.0, deadline - time.monotonic())))
    current = current_member()
    if current is None:
        return dict(result, status="group_changed")
    if current["online"] and roster and roster.get(key, {}).get("online"):
        return dict(result, status="rejoined")
    return dict(result, status="unconfirmed", roster_reply=note)


def roster_report(world):
    roster, note = _roster(world)
    return dict(_snapshot(world, roster), status="ok" if roster is not None else
                ("unavailable" if note else "unconfirmed"), realm_reply=note)


def execute(world, verb, args):
    if verb == "bot-roster":
        if args:
            raise ValueError("usage: bot-roster")
        result = roster_report(world)
    elif verb == "bot-recruit":
        result = recruit(world, args)
    elif verb == "bot-rejoin":
        result = rejoin(world, args)
    else:
        result = order(world, args)
    emit_data(world, verb.replace("-", "_"), result)
