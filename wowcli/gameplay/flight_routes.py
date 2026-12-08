"""Plan ordinary flight-master trips and encode multi-node requests."""

from collections import defaultdict
from heapq import heappop, heappush
import struct


ACTIVATE_EXPRESS = 0x06FB


def cheapest_route(edges, known_nodes, source, destination):
    allowed = set(known_nodes)
    if source == destination or not {source, destination} <= allowed:
        return None
    departures = defaultdict(list)
    for start, end, price in edges:
        if start in allowed and end in allowed:
            departures[start].append((end, price))

    best = {source: (0, 0)}
    parent = {}
    queue = [(0, 0, source)]
    while queue:
        price, legs, node = heappop(queue)
        if (price, legs) != best[node]:
            continue
        if node == destination:
            route = [node]
            while node != source:
                node = parent[node]
                route.append(node)
            return list(reversed(route)), price
        for next_node, fare in departures[node]:
            candidate = price + fare, legs + 1
            if next_node not in best or candidate < best[next_node]:
                best[next_node] = candidate
                parent[next_node] = node
                heappush(queue, (*candidate, next_node))
    return None


def resolve_destination(options, query):
    needle = query.casefold()
    exact = [row for row in options if (row.get("name") or "").casefold() == needle]
    matches = exact or [row for row in options if needle in (row.get("name") or "").casefold()]
    if len(matches) == 1:
        return matches[0]["id"]
    if len(matches) > 1:
        names = ", ".join(f"{row['name']} ({row['id']})" for row in matches)
        raise ValueError(f"ambiguous flight destination: {names}")
    raise ValueError("no known flight destination matches. Use taxi-list for available names and IDs.")


def encode_express(writer, guid, route):
    """Write TaxiHandler.cpp's ActivateTaxiExpress request."""
    guid_bytes = guid.to_bytes(8, "little")
    bits = writer()
    for index in (6, 7):
        bits.bit(guid_bytes[index] != 0)
    bits.bits(len(route), 22)
    for index in (2, 0, 4, 3, 1, 5):
        bits.bit(guid_bytes[index] != 0)
    prefix = bytes(guid_bytes[index] ^ 1 for index in (2, 7, 1) if guid_bytes[index])
    suffix = bytes(guid_bytes[index] ^ 1 for index in (0, 5, 3, 6, 4) if guid_bytes[index])
    return bits.flush() + prefix + struct.pack(f"<{len(route)}I", *route) + suffix
