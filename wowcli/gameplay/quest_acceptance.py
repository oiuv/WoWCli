"""Confirm quest acceptance from an NPC, game object or carried item against the quest log."""

# QuestFailedReason in the build 18414 realm's QuestDef.h. A zero code
# carries no explanation. Several different eligibility checks send it.
REASONS = {
    0: "unspecified", 1: "low_level", 6: "wrong_race", 7: "already_done",
    12: "timed_quest_active", 13: "already_on_quest", 16: "expansion_required",
    18: "already_on_quest", 21: "missing_items", 23: "not_enough_money",
    26: "daily_limit", 27: "tired_time", 29: "already_done_daily",
}

IN_LOG = ("incomplete", "complete")
QUEST_FLAGS_AUTO_ACCEPT = 0x00080000


def rejection(code):
    # The separate QUESTLOG_FULL packet has no wire reason code.
    return {"status": "rejected", "reason": "quest_log_full" if code == -1 else REASONS.get(code, "unknown"),
            "reason_code": None if code == -1 else code}


def matches(record, guid, quest=None):
    return (record is not None and record["giver_guid"] == str(guid)
            and (quest is None or record["quest"] == quest))


def request(play, giver, quest, is_go):
    """Stop at the first definitive reply, including scripted auto-acceptance."""
    world = play.w

    def settled():
        return play.quest_invalid is not None or play.quest_status(quest) in IN_LOG

    def opened():
        return (settled() or matches(play.quest_details, giver.guid)
                or any(menu is not None and menu["guid"] == giver.guid
                       for menu in (world.gossip, world.quest_discovery.menu)))

    for _ in range(3):
        # QUEST_INVALID has no quest ID. Discard any previous conversation's reply.
        play.quest_details = play.quest_invalid = None
        world.gossip = world.quest_discovery.menu = None
        stage = "open"
        if is_go:
            world.gameobject_use(giver.guid)
        else:
            play.face(giver.position())
            play.questgiver_hello(giver.guid)
        play._wait(opened, 3.0)

        if not settled() and not matches(play.quest_details, giver.guid, quest):
            stage = "query"
            play.questgiver_query(giver.guid, quest)
            play._wait(lambda: settled() or matches(play.quest_details, giver.guid, quest), 5.0)
        if not settled():
            stage = "accept"
            world.quest_accept(quest, giver.guid)
            play._wait(settled, 8.0)

        state = play.quest_status(quest)
        if state in IN_LOG:
            return {"quest": quest, "status": "accepted", "quest_status": state}
        if play.quest_invalid is not None:
            return dict(rejection(play.quest_invalid[1]), quest=quest, quest_status=state, stage=stage)
    return {"quest": quest, "status": "unconfirmed", "quest_status": state}
