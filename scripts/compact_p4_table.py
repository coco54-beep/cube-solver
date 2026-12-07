"""Write a packed four-bit 4×4 center table from an existing byte table."""

import argparse
import os
from pathlib import Path
import sys
from tempfile import NamedTemporaryFile

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from solver.reduction.side_table import (
    DENSE_MAGIC, HEADER, JOINT_MAGIC, LEGACY_MAGIC, PACKED_MAGIC, STATE_BITS, STATE_COUNT, STATE_MASK,
    rank_tables, require_packed_table, table_layout,
)
from solver.reduction.center_solver import JOINT_STATE_COUNT


def legacy_parents(source):

    records = np.memmap(source, mode='r', offset=HEADER.size,
                        dtype=[('key', '<u4'), ('parent', 'u1')], shape=(STATE_COUNT,))
    first, second, third, fourth = (np.asarray(rows, dtype=np.int64) for rows in rank_tables())
    for start in range(0, STATE_COUNT, 500_000):
        block = records[start:start + 500_000]
        keys = block['key']
        transition = first[0, keys >> 24]
        rank = transition >> STATE_BITS
        for table, shift in ((second, 16), (third, 8), (fourth, 0)):
            transition = table[transition & STATE_MASK, (keys >> shift) & 255]
            if np.any(transition < 0):
                raise ValueError(f'Invalid legacy key in block at {start}')
            rank += transition >> STATE_BITS
        if not np.array_equal(rank, np.arange(start, start + len(block))):
            raise ValueError(f'Out-of-order legacy key in block at {start}')
        yield block['parent']


def byte_blocks(source, count, offset):
    values = np.memmap(source, mode='r', offset=offset, dtype='u1', shape=(count,))
    for start in range(0, count, 500_000):
        yield values[start:start + 500_000]


def convert(source, target, joint=False):
    if source.resolve() == target.resolve():
        raise ValueError('Source and destination must be different files')
    size = source.stat().st_size
    if joint:
        if size != JOINT_STATE_COUNT:
            raise ValueError(f'Expected a complete byte-per-state 4×4 joint table: {source}')
        magic, count = JOINT_MAGIC, JOINT_STATE_COUNT
        blocks = byte_blocks(source, count, 0)
    else:
        with source.open('rb') as stream:
            layout = table_layout(stream.read(HEADER.size), size)
        if layout == (LEGACY_MAGIC, STATE_COUNT):
            blocks = legacy_parents(source)
        elif layout == (DENSE_MAGIC, STATE_COUNT):
            blocks = byte_blocks(source, STATE_COUNT, HEADER.size)
        else:
            raise ValueError(f'Expected a complete legacy or byte-per-state 4×4 side table: {source}')
        magic, count = PACKED_MAGIC, STATE_COUNT

    out = NamedTemporaryFile(dir=target.parent, prefix=f'{target.name}.', suffix='.tmp', delete=False)
    staged = Path(out.name)
    try:
        with out:
            out.write(HEADER.pack(magic, count))
            for values in blocks:
                if np.any(values >= (16 if joint else 12)):
                    raise ValueError('Source contains values outside the packed table range')
                low, high = values[::2], values[1::2]
                packed = low.copy()
                packed[:len(high)] |= high << 4
                if not np.array_equal(packed & 15, low) or not np.array_equal(packed[:len(high)] >> 4, high):
                    raise ValueError('Packed table failed its round-trip check')
                out.write(packed.tobytes())
        require_packed_table(staged, magic, count)
        os.replace(staged, target)
    finally:
        staged.unlink(missing_ok=True)
    print(f'Packed and verified {count:,} values in {target.stat().st_size:,} bytes at {target}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('target', type=Path)
    parser.add_argument('--joint', action='store_true', help='Convert Phase A joint distances')
    args = parser.parse_args()
    convert(args.source, args.target, args.joint)
