"""Keeps every photo in the history only once.

The history stores whole vCards. Their photos are cut out and kept in the table `photo`, and the
table `history_photo` says where they belong. So nothing in the text itself is a reference, and
putting them back gives exactly the same text.
"""

import hashlib
import re
import sqlite3

SIDES = ("before", "after")
# A whole line of a vCard, including the lines it is folded into: name and parameters, then the value.
PHOTO = re.compile(
    r"^((?:[\w-]+\.)?PHOTO[^:\r\n]*(?:\r?\n[ \t][^:\r\n]*)*:)([^\r\n]*(?:\r?\n[ \t][^\r\n]*)*)",
    re.MULTILINE | re.IGNORECASE,
)
# Only data, no addresses. Very small ones aren't worth a row of their own.
EMBEDDED = re.compile(r"(?:data:[^,]*,)?[A-Za-z0-9+/=\s]{100,}")


def take_out(text: str) -> tuple[str, list[tuple[int, str]]]:
    """The text without embedded photos, and for each one its position in that text and its data."""
    rest, photos, end = "", [], 0
    for line in PHOTO.finditer(text):
        if EMBEDDED.fullmatch(line[2]):
            rest += text[end : line.start(2)]
            photos.append((len(rest), line[2]))
            end = line.end(2)
    return rest + text[end:], photos


def store_photos(db: sqlite3.Connection, number: int, side: str, text: str | None) -> str | None:
    """Stores the photos of one side of a history entry and returns the text to keep in it."""
    if text is None:
        return None
    rest, photos = take_out(text)
    for position, data in photos:
        key = hashlib.sha256(data.encode()).hexdigest()
        db.execute("INSERT OR IGNORE INTO photo VALUES (?, ?)", (key, data))
        db.execute("INSERT INTO history_photo VALUES (?, ?, ?, ?)", (number, side, position, key))
    return rest


def remove_unused(db: sqlite3.Connection) -> None:
    """After entries have been removed from the history."""
    db.execute("DELETE FROM history_photo WHERE history NOT IN (SELECT id FROM history)")
    db.execute("DELETE FROM photo WHERE hash NOT IN (SELECT hash FROM history_photo)")


def with_photos(db: sqlite3.Connection, rows: list[sqlite3.Row]) -> list[dict]:
    """History entries as they were recorded."""
    data, result = {}, []
    for row in map(dict, rows):
        # From the back, so that the positions before it stay right
        for side, position, key in db.execute(
            "SELECT side, position, hash FROM history_photo WHERE history = ? ORDER BY position DESC",
            (row["id"],),
        ).fetchall():
            if key not in data:
                data[key] = db.execute("SELECT data FROM photo WHERE hash = ?", (key,)).fetchone()[0]
            row[side] = row[side][:position] + data[key] + row[side][position:]
        result.append(row)
    return result
