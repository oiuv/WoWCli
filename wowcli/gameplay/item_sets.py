"""Link realm item-set membership to optional build 18414 bonus definitions."""

import struct

from wowcli.gameplay import location


def definition(catalog, set_id):
    if not set_id:
        return None
    try:
        row = catalog.lookup("item-set", set_id)
    except (OSError, ValueError, struct.error):
        return {"id": set_id, "status": "data_unavailable"}
    if not row:
        return {"id": set_id, "status": "not_found"}
    bonuses = [dict(bonus, name=location.entry_name(catalog, "spell", bonus["spell_id"]))
               for bonus in row["bonuses"]]
    return dict(row, status="known", bonuses=bonuses,
                required_skill_name=location.entry_name(catalog, "skill", row["required_skill_id"]))
