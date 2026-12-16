"""Prepare character creation appearance IDs from build 18414 client data."""

import struct


FIELDS = {
    "skin": "skin",
    "face": "face",
    "hair-style": "hair_style",
    "hair-color": "hair_color",
    "facial-hair": "facial_hair",
}
DEFAULT = dict.fromkeys(FIELDS.values(), 0)


class AppearanceDataUnavailable(ValueError):
    pass


def parse(tokens):
    choices = {}
    for token in tokens:
        key, _, value = token.partition("=")
        field = FIELDS.get(key)
        if field is None:
            raise ValueError(f"unknown appearance field {key!r}. Choose from {', '.join(FIELDS)}")
        if field in choices:
            raise ValueError(f"appearance field {key} was specified twice")
        if len(value) > 3 or not value.isdecimal() or int(value) > 255:
            raise ValueError(f"{key} needs an appearance ID from 0 to 255")
        choices[field] = int(value)
    return choices


def options(catalog, race, gender, klass):
    try:
        return catalog.creation_appearance(race, gender, klass)
    except (OSError, ValueError, struct.error) as exc:
        raise AppearanceDataUnavailable(
            "appearance options unavailable. Check build 18414 CharSections.dbc "
            "and CharacterFacialHairStyles.dbc in the client data directory"
        ) from exc


def _pair(available, first, second, requested, label):
    match = next(((a, b) for a, values in available.items() if requested.get(first, a) == a
                  for b in values if requested.get(second, b) == b), None)
    if match is None:
        raise ValueError(f"no matching {label} for the requested appearance. Check character-options")
    return match


def resolve(catalog, race, gender, klass, requested):
    available = options(catalog, race, gender, klass)
    skin, face = _pair(available["faces_by_skin"], "skin", "face", requested, "skin and face")
    hair_style, hair_color = _pair(available["colors_by_hair_style"], "hair_style", "hair_color",
                                   requested, "hair style and color")
    facial_hair = requested.get("facial_hair", available["facial_hair"][0])
    if facial_hair not in available["facial_hair"]:
        raise ValueError("facial-hair is unavailable for the selected race and gender. Check character-options")
    return dict(skin=skin, face=face, hair_style=hair_style, hair_color=hair_color, facial_hair=facial_hair)
