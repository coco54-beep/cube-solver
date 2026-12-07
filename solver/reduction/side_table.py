"""Index four colours appearing four times each in a 16-slot side code."""

from functools import lru_cache
from math import factorial
from pathlib import Path
from struct import Struct


HEADER = Struct('<4sI')
DENSE_MAGIC = b'C4PD'
LEGACY_MAGIC = b'C4PT'
PACKED_MAGIC = b'C4PN'
JOINT_MAGIC = b'C4JN'
STATE_COUNT = 63_063_000
DENSE_SIZE = HEADER.size + STATE_COUNT
STATE_BITS = 7
STATE_MASK = (1 << STATE_BITS) - 1


def packed_size(count):
    return HEADER.size + (count + 1) // 2


def nibble_at(table, index):
    value = table[HEADER.size + (index >> 1)]
    return (value >> ((index & 1) * 4)) & 15


class PackedDistances:
    """Random access to the Phase A distances without an unpacked copy."""

    def __init__(self, table):
        self._table = table

    def __getitem__(self, index):
        return nibble_at(self._table, index)


def table_layout(header, size):
    """Return the format and count for a complete file header, or None."""
    if len(header) != HEADER.size:
        return None
    magic, count = HEADER.unpack(header)
    if magic == PACKED_MAGIC and count == STATE_COUNT and size == packed_size(count):
        return magic, count
    if magic == DENSE_MAGIC and count == STATE_COUNT and size == DENSE_SIZE:
        return magic, count
    if magic == LEGACY_MAGIC and count > 0 and size == HEADER.size + 5 * count:
        return magic, count
    return None


def require_packed_table(path, magic, count):
    path = Path(path)
    with path.open('rb') as stream:
        if stream.read(HEADER.size) != HEADER.pack(magic, count) or path.stat().st_size != packed_size(count):
            raise ValueError(f'Expected a complete packed 4×4 table: {path}')


@lru_cache(maxsize=1)
def rank_tables():
    """Rank four slots at a time in the legacy table's numeric key order."""

    @lru_cache(maxsize=None)
    def completions(counts):
        a, b, c, d = counts
        return factorial(a + b + c + d) // (factorial(a) * factorial(b) * factorial(c) * factorial(d))

    states = [(4, 4, 4, 4)]
    tables = []
    for _ in range(4):
        following = {}
        rows = []
        for counts in states:
            row = []
            for byte in range(256):
                remaining = list(counts)
                rank = 0
                for shift in (6, 4, 2, 0):
                    colour = (byte >> shift) & 3
                    if not remaining[colour]:
                        row.append(-1)
                        break
                    for earlier in range(colour):
                        if remaining[earlier]:
                            remaining[earlier] -= 1
                            rank += completions(tuple(remaining))
                            remaining[earlier] += 1
                    remaining[colour] -= 1
                else:
                    state = following.setdefault(tuple(remaining), len(following))
                    row.append((rank << STATE_BITS) | state)
            rows.append(tuple(row))
        tables.append(tuple(rows))
        states = list(following)
    return tuple(tables)


def side_rank(code):
    """Return the numeric-order rank of a legal code, or None."""
    if not 0 <= code <= 0xFFFFFFFF:
        return None
    first, second, third, fourth = rank_tables()
    a = first[0][code >> 24]
    b = second[a & STATE_MASK][(code >> 16) & 255]
    if b < 0:
        return None
    c = third[b & STATE_MASK][(code >> 8) & 255]
    if c < 0:
        return None
    d = fourth[c & STATE_MASK][code & 255]
    if d < 0:
        return None
    return (a >> STATE_BITS) + (b >> STATE_BITS) + (c >> STATE_BITS) + (d >> STATE_BITS)
