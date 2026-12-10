"""Static 18414 archaeology names, digsite boundaries, and research costs."""

from collections import defaultdict


def digsites(sites, points):
    if sites.fields != 5 or points.fields != 4:
        raise ValueError("expected 18414 ResearchSite and QuestPOIPoint tables")
    polygons = defaultdict(list)
    for row in points.records.values():
        polygons[points.number(row, 3)].append((points.signed_number(row, 1), points.signed_number(row, 2)))
    return {site_id: {"id": site_id, "name": sites.text(row, 3), "map_id": sites.number(row, 1),
                      "boundary": polygons.get(sites.number(row, 2), [])}
            for site_id, row in sites.records.items()}


def projects(project_table, branch_table, effects):
    if project_table.fields != 9 or branch_table.fields != 6 or effects.fields <= 27:
        raise ValueError("expected 18414 ResearchProject, ResearchBranch and SpellEffect tables")
    items = defaultdict(set)
    for row in effects.records.values():
        if effects.number(row, 2) in (24, 157) and effects.number(row, 11):
            items[effects.number(row, 27)].add(effects.number(row, 11))
    result = {}
    for project_id, row in project_table.records.items():
        branch_id = project_table.number(row, 4)
        branch = branch_table.records.get(branch_id)
        if branch is None or branch_id == 315:
            continue
        spell_id = project_table.number(row, 5)
        result[project_id] = {
            "id": project_id, "name": project_table.text(row, 1), "rare": bool(project_table.number(row, 3)),
            "branch_id": branch_id, "branch_name": branch_table.text(branch, 1), "spell_id": spell_id,
            "currency_id": branch_table.number(branch, 3), "keystone_item_id": branch_table.number(branch, 5),
            "keystone_slots": project_table.number(row, 6), "required_fragments": project_table.number(row, 8),
            "product_item_ids": sorted(items[spell_id]),
        }
    return result


def inside(boundary, position):
    if len(boundary) < 3:
        return False
    x, y = position[:2]
    result = False
    ax, ay = boundary[-1]
    for bx, by in boundary:
        if ((ay < y <= by or by < y <= ay)
                and ax + (y - ay) / (by - ay) * (bx - ax) < x):
            result = not result
        ax, ay = bx, by
    return result
