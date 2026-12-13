"""Search a service window without changing the realm's slots or cached offers."""


VENDOR_USAGE = "usage: vendor-list [NPC_ENTRY] [item=ID|currency=ID] [name=TEXT] [limit=N] [page=N]"


def _number(value, usage):
    if not value.isdecimal() or not 0 < int(value) <= 0xFFFFFFFF:
        raise ValueError(usage)
    return int(value)


def vendor_args(args):
    entry = None
    if args and "=" not in args[0]:
        entry = _number(args[0], VENDOR_USAGE)
        args = args[1:]
    options = {}
    in_name = False
    for arg in args:
        key, sep, value = arg.partition("=")
        if not sep and in_name:
            options["name"] += " " + arg
        elif not sep or not value or key in options or key not in ("item", "currency", "name", "limit", "page"):
            raise ValueError(VENDOR_USAGE)
        else:
            in_name = key == "name"
            options[key] = value if in_name else _number(value, VENDOR_USAGE)
    if "item" in options and "currency" in options:
        raise ValueError(VENDOR_USAGE)
    if "name" in options:
        text = options["name"].strip('"').strip()
        if not text:
            raise ValueError(VENDOR_USAGE)
        options["name"] = text
    return entry, options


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
