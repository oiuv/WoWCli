"""Search a service window without changing the realm's slots or cached offers."""


VENDOR_USAGE = "usage: vendor-list [NPC_ENTRY] [guid=GUID] [item=ID|currency=ID] [name=TEXT] [limit=N] [page=N]"

TRAINER_USAGE = ("usage: trainer-list NPC_ENTRY [guid=GUID] [state=available|known|unavailable] [affordable=0|1] "
                 "[spell=ID] [name=TEXT] [limit=N] [page=N]")
TRAINER_STATES = {0: "known", 1: "available", 2: "unavailable"}


def _number(value, usage):
    if not value.isdecimal() or not 0 < int(value) <= 0xFFFFFFFF:
        raise ValueError(usage)
    return int(value)


def _options(args, usage, allowed):
    options = {}
    in_name = False
    for arg in args:
        key, sep, value = arg.partition("=")
        if not sep and in_name:
            options["name"] += " " + arg
            continue
        if not sep or not value or key in options or (key not in allowed and key not in ("name", "limit", "page")):
            raise ValueError(usage)
        in_name = key == "name"
        if key in ("name", "state", "affordable"):
            options[key] = value
        else:
            options[key] = _number(value, usage)
    if "name" in options:
        text = options["name"].strip('"').strip()
        if not text:
            raise ValueError(usage)
        options["name"] = text
    return options


def vendor_args(args):
    entry = None
    if args and "=" not in args[0]:
        entry = _number(args[0], VENDOR_USAGE)
        args = args[1:]
    options = _options(args, VENDOR_USAGE, ("item", "currency"))
    if "item" in options and "currency" in options:
        raise ValueError(VENDOR_USAGE)
    return entry, options


def trainer_options(args):
    options = _options(args, TRAINER_USAGE, ("spell", "state", "affordable"))
    if "state" in options and options["state"] not in TRAINER_STATES.values():
        raise ValueError(TRAINER_USAGE)
    if "affordable" in options:
        if options["affordable"] not in ("0", "1"):
            raise ValueError(TRAINER_USAGE)
        options["affordable"] = options["affordable"] == "1"
    return options


def window(rows, options, name_of):
    """Resolve names only for a text search. A page alone uses twenty results."""
    unknown = 0
    if "name" in options:
        matched = []
        text = options["name"].casefold()
        for row in rows:
            name = name_of(row)
            if not name:
                unknown += 1
            elif text in name.casefold():
                matched.append(row)
        rows = matched
    limit = options.get("limit", 20 if "page" in options else None)
    page = options.get("page", 1)
    start = (page - 1) * (limit or 0)
    end = start + limit if limit else len(rows)
    summary = {"matched": len(rows), "page": page, "page_size": limit, "unnamed": unknown,
               "next_page": page + 1 if end < len(rows) else None}
    return rows[start:end], summary


def vendor_offers(offers, options, name_of):
    selected = offers
    for key, kind in (("item", 1), ("currency", 2)):
        if key in options:
            selected = [row for row in offers if row["type"] == kind and row["entry"] == options[key]]
    return window(selected, options, name_of)


def trainer_list(menu, options, copper, name_of):
    """Keep the trainer's learning state separate from the character's wallet."""
    matches = []
    for row in menu["spells"]:
        if "spell" in options and row["spell_id"] != options["spell"]:
            continue
        state = TRAINER_STATES.get(row["state"], "unknown")
        if "state" in options and state != options["state"]:
            continue
        affordable = row["cost_copper"] <= copper if copper is not None else None
        if "affordable" in options and affordable != options["affordable"]:
            continue
        matches.append(dict(row, availability=state, affordable=affordable))
    rows, summary = window(matches, options, name_of)
    for row in rows:
        row["name"] = name_of(row)
    return dict(menu, balance_copper=copper, spells=rows, total=len(menu["spells"]), **summary)
