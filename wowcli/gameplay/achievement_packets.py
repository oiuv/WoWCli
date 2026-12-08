"""Read the player and account achievement packets used by build 18414."""

from datetime import datetime

from wowcli.packet import PacketGuid


def _time(reader):
    packed = reader.read_u32()
    if not packed:
        return None
    try:
        local = datetime(2000 + (packed >> 24), ((packed >> 20) & 15) + 1,
                         ((packed >> 14) & 63) + 1, (packed >> 6) & 31, packed & 63)
    except ValueError:
        return None
    return local.isoformat(timespec="minutes")


def _end(reader):
    if reader.remaining():
        raise ValueError("unexpected achievement data trailer")


def _checked_count(reader, count, minimum_size):
    if count > reader.remaining() // minimum_size:
        raise ValueError("invalid achievement row count")
    return count


def _character_mask(reader):
    owner, counter = PacketGuid(), PacketGuid()
    counter.masks(reader, (3,))
    owner.masks(reader, (3, 6))
    counter.masks(reader, (0,))
    owner.masks(reader, (7,))
    counter.masks(reader, (1, 5))
    owner.masks(reader, (2, 1))
    counter.masks(reader, (7,))
    owner.masks(reader, (4, 0))
    counter.masks(reader, (2,))
    owner.masks(reader, (5,))
    counter.masks(reader, (4,))
    reader.read_bits(4)
    counter.masks(reader, (6,))
    return owner, counter


def _character_progress(reader, owner, counter):
    counter.seqs(reader, (7,))
    timer = reader.read_u32()
    counter.seqs(reader, (6,))
    owner.seqs(reader, (1,))
    criterion_id = reader.read_u32()
    counter.seqs(reader, (4,))
    owner.seqs(reader, (0, 4, 6))
    counter.seqs(reader, (1, 5))
    owner.seqs(reader, (7, 2))
    counter.seqs(reader, (2, 0))
    owner.seqs(reader, (3,))
    counter.seqs(reader, (3,))
    reader.skip(4)  # Second timer.
    owner.seqs(reader, (5,))
    return {"criterion_id": criterion_id, "count": counter.value(), "updated_at": _time(reader),
            "elapsed_seconds": timer}


def player_snapshot(reader):
    count = _checked_count(reader, reader.read_bits(19), 16)
    character_masks = [_character_mask(reader) for _ in range(count)]
    completed_count = _checked_count(reader, reader.read_bits(20), 16)
    masks = []
    for _ in range(completed_count):
        guid = PacketGuid()
        guid.masks(reader, (0, 7, 1, 5, 2, 4, 6, 3))
        masks.append(guid)
    completed = []
    for guid in masks:
        achievement_id = reader.read_u32()
        reader.skip(4)  # Realm.
        guid.seqs(reader, (5, 7))
        reader.skip(4)  # Native realm.
        completed_at = _time(reader)
        guid.seqs(reader, (0, 4, 1, 6, 2, 3))
        completed.append({"achievement_id": achievement_id, "completed_at": completed_at,
                          "completed_by_guid": str(guid.value()) if guid.value() else None})
    progress = [_character_progress(reader, owner, counter) for owner, counter in character_masks]
    _end(reader)
    return completed, progress


def account_snapshot(reader):
    count = _checked_count(reader, reader.read_bits(19), 16)
    masks = []
    for _ in range(count):
        owner, counter = PacketGuid(), PacketGuid()
        counter.masks(reader, (0,))
        owner.masks(reader, (7,))
        reader.read_bits(4)
        owner.masks(reader, (4,))
        counter.masks(reader, (6,))
        owner.masks(reader, (5, 2, 0, 6))
        counter.masks(reader, (5, 7))
        owner.masks(reader, (1, 3))
        counter.masks(reader, (4, 3, 2, 1))
        masks.append((owner, counter))

    progress = []
    for owner, counter in masks:
        counter.seqs(reader, (2,))
        owner.seqs(reader, (2, 4))
        counter.seqs(reader, (4,))
        owner.seqs(reader, (6, 0))
        timer = reader.read_u32()
        owner.seqs(reader, (1, 7))
        updated_at = _time(reader)
        counter.seqs(reader, (7, 6, 5, 1))
        owner.seqs(reader, (3,))
        reader.skip(4)  # Second timer.
        owner.seqs(reader, (5,))
        counter.seqs(reader, (3, 0))
        progress.append({"criterion_id": reader.read_u32(), "count": counter.value(),
                         "updated_at": updated_at, "elapsed_seconds": timer})
    _end(reader)
    return progress


def character_update(reader):
    owner = PacketGuid()
    owner.masks(reader, (4, 6, 2, 3, 7, 1, 5, 0))
    owner.seqs(reader, (3, 6, 2))
    criterion_id, flags = reader.read_u32(), reader.read_u32()
    owner.seqs(reader, (5, 1))
    updated_at = _time(reader)
    owner.seqs(reader, (4,))
    elapsed = reader.read_u32()
    reader.skip(4)
    owner.seqs(reader, (7, 0))
    count = reader.read_u64()
    _end(reader)
    return owner.value(), {"criterion_id": criterion_id, "count": count, "updated_at": updated_at,
                           "elapsed_seconds": elapsed, "flags": flags}


def account_update(reader):
    owner, counter = PacketGuid(), PacketGuid()
    counter.masks(reader, (4,))
    owner.masks(reader, (2,))
    counter.masks(reader, (2,))
    owner.masks(reader, (4,))
    counter.masks(reader, (0, 5))
    owner.masks(reader, (3,))
    counter.masks(reader, (3,))
    owner.masks(reader, (6,))
    counter.masks(reader, (6,))
    owner.masks(reader, (1, 7))
    counter.masks(reader, (1,))
    reader.read_bits(4)
    owner.masks(reader, (5,))
    counter.masks(reader, (7,))
    owner.masks(reader, (0,))

    owner.seqs(reader, (7,))
    elapsed, criterion_id = reader.read_u32(), reader.read_u32()
    counter.seqs(reader, (7,))
    reader.skip(4)  # Second timer.
    owner.seqs(reader, (4, 3))
    updated_at = _time(reader)
    counter.seqs(reader, (0, 1, 2, 3))
    owner.seqs(reader, (1,))
    counter.seqs(reader, (4, 5))
    owner.seqs(reader, (5, 2))
    counter.seqs(reader, (6,))
    owner.seqs(reader, (0, 6))
    _end(reader)
    return owner.value(), {"criterion_id": criterion_id, "count": counter.value(),
                           "updated_at": updated_at, "elapsed_seconds": elapsed}


def earned(reader):
    owner, source = PacketGuid(), PacketGuid()
    source.masks(reader, (6, 2))
    owner.masks(reader, (4, 5, 0, 3))
    reader.read_bit()
    source.masks(reader, (7,))
    owner.masks(reader, (7, 1))
    source.masks(reader, (3, 0, 4))
    owner.masks(reader, (6,))
    source.masks(reader, (1,))
    owner.masks(reader, (2,))
    source.masks(reader, (5,))

    source.seqs(reader, (5,))
    owner.seqs(reader, (3,))
    source.seqs(reader, (6,))
    owner.seqs(reader, (6,))
    completed_at = _time(reader)
    source.seqs(reader, (1,))
    owner.seqs(reader, (2, 0, 7))
    source.seqs(reader, (3,))
    owner.seqs(reader, (4,))
    source.seqs(reader, (7,))
    achievement_id = reader.read_u32()
    source.seqs(reader, (4,))
    owner.seqs(reader, (1,))
    source.seqs(reader, (0,))
    owner.seqs(reader, (5,))
    reader.skip(4)
    owner.seqs(reader, (5,))
    reader.skip(4)
    source.seqs(reader, (2,))
    _end(reader)
    actor = source.value() or owner.value()
    return actor, {"achievement_id": achievement_id, "completed_at": completed_at,
                   "completed_by_guid": str(actor) if actor else None}
