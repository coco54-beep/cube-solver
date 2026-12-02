"""Rebuild the LanLan Comet edge transversals from certified short cycles."""
import argparse
from heapq import heappop, heappush
import json
from math import comb
from pathlib import Path
import sys
import zlib

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cube.lanlan_comet import LanlanCometCube
from cube.lanlan_comet_aligned import AlignedComet, expand, generators, source_key
from cube.polyhedral import Move
from solver.lanlan_comet import ASSET
from solver.lattice_data import geometry_key
from solver.polyhedral import apply_word


def _edge_seeds(actions, edges, weights):
    """Find legal words that independently cycle three edges."""
    degree = actions.shape[1]
    identity = np.arange(degree)
    corners = np.setdiff1d(identity, edges)
    rows = np.arange(len(actions))[:, None]
    seeds, commutators = {}, {}

    def inspect(permutations, make_word):
        matches = np.flatnonzero(np.all(permutations[:, corners] == corners, axis=1) &
                                 (np.count_nonzero(permutations[:, edges] != edges, axis=1) == 6))
        for index in matches:
            permutation = permutations[index]
            moved = edges[permutation[edges] != edges]
            a = moved[0]
            b, c = permutation[a], permutation[permutation[a]]
            if len({a, b, c}) != 3 or permutation[c] != a:
                continue
            key = tuple(map(int, (a, b, c)))
            word = make_word(int(index))
            cost = sum(weights[axis] for axis in word)
            if key not in seeds or cost < seeds[key][0]:
                seeds[key] = cost, word

    for i, left in enumerate(actions):
        products = actions[:, left]
        comm = products[rows, products]
        for rotations, repeats in ((products, 1), (comm, 2)):
            powered = rotations
            for power in range(1, 13):
                inspect(powered, lambda j: (i, j) * (repeats * power))
                powered = rotations[rows, powered]
        for j, action in enumerate(comm):
            key = action.tobytes()
            word = (i, j, i, j)
            cost = 2 * (weights[i] + weights[j])
            if key not in commutators or cost < commutators[key][0]:
                commutators[key] = cost, word, action

    for _, word, action in commutators.values():
        inverse = np.argsort(action)
        comm = actions[rows, inverse[actions[:, action]]]
        inspect(comm, lambda j: word + (j,) + word[::-1] + (j,))
    return seeds


def _cycle_routes(actions, marks, seeds, weights):
    """Least physical-turn cost over conjugations of oriented edge cycles."""
    size = len(marks)
    size2 = size * size
    mate = np.arange(size) ^ 1
    local = {slot: i for i, slot in enumerate(marks)}
    mapping = np.zeros(actions.shape[1], dtype=np.intp)
    mapping[marks] = np.arange(size)
    moves = mapping[actions[:, marks]]

    def canonical(a, b, c):
        return np.minimum.reduce((a * size2 + b * size + c,
                                  b * size2 + c * size + a,
                                  c * size2 + a * size + b,
                                  mate[a] * size2 + mate[b] * size + mate[c],
                                  mate[b] * size2 + mate[c] * size + mate[a],
                                  mate[c] * size2 + mate[a] * size + mate[b]))

    def decode(code):
        return code // size2, code // size % size, code % size

    distances, parents, queue = {}, {}, []
    for (a, b, c), (cost, word) in seeds.items():
        for cycle, formula in (((a, b, c), word), ((a, c, b), word[::-1])):
            code = int(canonical(*(local[s] for s in cycle)))
            if cost < distances.get(code, float('inf')):
                distances[code] = cost
                parents[code] = None, formula
                heappush(queue, (cost, code))

    while queue:
        cost, code = heappop(queue)
        if cost != distances[code]:
            continue
        a, b, c = decode(code)
        continuation = canonical(moves[:, a], moves[:, b], moves[:, c])
        for axis, (child, weight) in enumerate(zip(continuation.tolist(), weights)):
            estimate = cost + 2 * weight
            if estimate < distances.get(child, float('inf')):
                distances[child] = estimate
                parents[child] = code, axis
                heappush(queue, (estimate, child))

    def route(code):
        setup = []
        while parents[code][0] is not None:
            code, axis = parents[code]
            setup.append(axis)
        return tuple(setup) + parents[code][1] + tuple(reversed(setup))

    return distances, route, decode, canonical


def optimize(data):
    cube = AlignedComet()
    geometry = cube.geometry
    atoms = generators()
    if (data.get('version') != 1 or data.get('source') != source_key()
            or data.get('geometry') != geometry_key(geometry)
            or data.get('macros') != [[[m.axis, m.layer, m.amount] for m in word] for _, word in atoms]):
        raise ValueError('Comet table does not match the physical model')
    edges = np.asarray([s for piece in geometry.pieces if len(piece) == 2 for s in piece])
    weights = tuple(len(word) for _, word in atoms)
    actions = np.asarray([permutation for permutation, _ in atoms], dtype=np.intp)
    seeds = _edge_seeds(actions, edges, weights)
    distances, route, decode, canonical = _cycle_routes(actions, edges, seeds, weights)
    piece_count = len(edges) // 2
    if len(distances) != 8 * comb(piece_count, 3):
        raise ValueError('Short Comet formulas do not cover all oriented three-edge cycles')
    base, rows = data['base'], data['transversals']
    levels = {slot: level for level, slot in enumerate(base)}
    costs = [{beta: len(expand(tuple(Move(*m) for m in entry['word'])))
              for beta, entry in row.items()} for row in rows]
    short = {}

    def offer(changes, formula):
        level = min(levels[slot] for slot in changes)
        beta = str(changes[base[level]])
        if beta not in rows[level]:
            raise ValueError('Edge word reached a target outside its stabilizer')
        word = tuple(Move(axis) for axis in formula)
        cost = len(expand(word))
        if cost < costs[level][beta]:
            expected = list(range(len(base)))
            for source, target in changes.items():
                expected[source] = target
            costs[level][beta] = cost
            short[level, beta] = expected, word

    flips = {}
    for code, distance in distances.items():
        a, b, c = decode(code)
        points = a, b, c, a ^ 1, b ^ 1, c ^ 1
        following = b, c, a, b ^ 1, c ^ 1, a ^ 1
        changes = {int(edges[source]): int(edges[target]) for source, target in zip(points, following)}
        offer(changes, route(code))
        # Two versions of the same position cycle differ by two flips.
        for x, y, variant in ((a, b, (a, b ^ 1, c)), (b, c, (a, b, c ^ 1))):
            other = int(canonical(*variant))
            if other not in distances:
                continue
            pair = tuple(sorted((x & ~1, y & ~1)))
            cost = distance + distances[other]
            previous = flips.get(pair)
            if previous is None or cost < previous[0]:
                flips[pair] = cost, code, other
    if len(flips) != comb(piece_count, 2):
        raise ValueError('Short Comet formulas do not cover all paired edge flips')
    for (a, b), (_, first, second) in flips.items():
        changes = {int(edges[i]): int(edges[i ^ 1]) for i in (a, a ^ 1, b, b ^ 1)}
        offer(changes, route(first) + route(second)[::-1])

    physical = LanlanCometCube()
    for (level, beta), (permutation, word) in short.items():
        action = tuple(permutation)
        replay = physical.clone().apply_moves(expand(word))
        if (apply_word(geometry, word) != action or replay.aligned_permutation() != action
                or any(permutation[s] != s for s in base[:level])
                or permutation[base[level]] != int(beta)):
            raise ValueError('Short Comet formula does not certify its transversal')
        rows[level][beta] = dict(permutation=permutation,
                                 word=[(m.axis, m.layer, m.amount) for m in word])
    return len(short), len(distances), len(flips)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', type=Path, default=ASSET)
    parser.add_argument('--output', type=Path, default=ASSET)
    args = parser.parse_args()
    data = json.loads(zlib.decompress(args.input.read_bytes()))
    changed, cycles, flips = optimize(data)
    args.output.write_bytes(zlib.compress(json.dumps(data, separators=(',', ':')).encode(), 9))
    print(f'{changed} shorter transversals from {cycles} cycles and {flips} flip pairs')


if __name__ == '__main__':
    main()
