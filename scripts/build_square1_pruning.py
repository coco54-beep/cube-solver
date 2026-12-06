"""Build a mixed edge/corner pruning table for Square-1's square phase."""
from itertools import permutations
from pathlib import Path
import sys
import zlib

import numpy as np


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from solver.square1 import tables

_REFLECT = np.arange(7, -1, -1)


def alignment_reflection(alignment):
    top, bottom = bool(alignment & 4), bool(alignment & 2)
    return (int(not bottom) << 2) | (int(not top) << 1) | (alignment & 1)


def transitions(alignment):
    top, bottom = bool(alignment & 4), bool(alignment & 2)
    if top == bottom:
        yield alignment ^ 1, 2, 0, 0
    for axis, first in enumerate((top, bottom)):
        flag = not first
        edges, corners = int(flag), int(not flag)
        amount = 1 if flag else 2
        bit = (4, 2)[axis]
        while amount < 12:
            target = (alignment & ~bit) | (bit if flag else 0)
            yield target, axis, edges % 4, corners % 4
            flag = not flag
            if flag:
                edges += 1
                amount += 1
            else:
                corners += 1
                amount += 2


def projection(piece_positions, count, spin_gathers, slice_gather):
    patterns = np.array(list(permutations(range(8), count)), dtype=np.uint16)
    radix = 8 ** np.arange(count - 1, -1, -1)
    lookup = np.full(8 ** count, -1, dtype=np.int16)
    lookup[patterns @ radix] = np.arange(len(patterns))
    direct = lookup[piece_positions[:, :count] @ radix]
    reflected = lookup[_REFLECT[piece_positions[:, _REFLECT[:count]]] @ radix]
    spins = []
    for gather in spin_gathers:
        shifts = []
        rotation = np.arange(8)
        for amount in range(4):
            shifts.append(lookup[np.argsort(rotation)[patterns] @ radix])
            rotation = rotation[gather]
        spins.append(shifts)
    slash = lookup[np.argsort(slice_gather)[patterns] @ radix]
    return direct, reflected, spins, slash, len(patterns)


def build():
    adjacent = tuple(tuple(transitions(i)) for i in range(8))
    # Verify inverse moves and the complementary lookup's symmetry for every
    # alignment before distances are used to rule out any search branch.
    for left, moves in enumerate(adjacent):
        for right, axis, edge, corner in moves:
            assert (left, axis, -edge % 4, -corner % 4) in adjacent[right]
            flipped_axis = 2 if axis == 2 else 1 - axis
            assert (alignment_reflection(right), flipped_axis, -edge % 4, -corner % 4) in (
                adjacent[alignment_reflection(left)])

    permutations_by_rank = np.asarray(list(permutations(range(8))), dtype=np.uint8)
    pt, pb, ps = tables()[5:8]
    top, bottom, slash = (permutations_by_rank[table[0]] for table in (pt, pb, ps))
    assert np.array_equal(_REFLECT[slash], slash[_REFLECT])
    assert np.array_equal(_REFLECT[top], np.argsort(bottom)[_REFLECT])
    assert np.array_equal(_REFLECT[bottom], np.argsort(top)[_REFLECT])
    positions = np.argsort(permutations_by_rank, axis=1)
    edge, edge_reflected, edge_spins, edge_slice, edge_count = projection(positions, 4, (top, bottom), slash)
    corner, corner_reflected, corner_spins, corner_slice, corner_count = projection(positions, 3, (top, bottom), slash)
    size = edge_count * corner_count
    distances = np.zeros((8, size), dtype=np.uint8)
    solved = int(edge[0]) * corner_count + int(corner[0])
    distances[2, solved] = 1
    frontier = [np.empty(0, dtype=np.int32) for _ in range(8)]
    frontier[2] = np.array([solved], dtype=np.int32)
    depth = 1
    while any(len(row) for row in frontier):
        following = [[] for _ in range(8)]
        for alignment, states in enumerate(frontier):
            if not len(states):
                continue
            edges, corners = states // corner_count, states % corner_count
            for target, axis, edge_turn, corner_turn in adjacent[alignment]:
                if axis == 2:
                    e, c = edge_slice[edges], corner_slice[corners]
                else:
                    e = edge_spins[axis][edge_turn][edges]
                    c = corner_spins[axis][corner_turn][corners]
                child = e.astype(np.int32) * corner_count + c
                child = child[distances[target, child] == 0]
                if len(child):
                    distances[target, child] = depth + 1
                    following[target].append(child)
        depth += 1
        frontier = [np.concatenate(parts) if parts else np.empty(0, dtype=np.int32) for parts in following]
    if not np.all(distances):
        raise ValueError('Incomplete Square-1 pruning graph')
    target = ROOT / 'solver' / 'data' / 'square1_pruning.bin'
    ranks = [row.astype('<u2').tobytes() for row in (edge, corner, edge_reflected, corner_reflected)]
    target.write_bytes(zlib.compress(b''.join((b'SQ1PAT01', *ranks, distances.tobytes())), 9))
    print('Square-1 pruning', distances.size, 'states,', target.stat().st_size, 'compressed bytes', flush=True)


if __name__ == '__main__':
    build()
