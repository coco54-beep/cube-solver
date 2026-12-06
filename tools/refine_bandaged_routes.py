"""Compile shorter alternative transversals for the small bandage layout graphs."""
import argparse
from collections import deque
import json
from pathlib import Path
import sys
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sympy.combinatorics import Permutation, PermutationGroup

from solver.bandaged_reduction import assets, geometry, inverse_word
from tools.build_bandaged_reduction import compact
from tools.weighted_group_builder import build


def refine(kind):
    profile = geometry(kind)
    grid = profile.grid
    _, _, data = assets(kind)
    base = data['base']
    root = grid.encode(grid.base)
    root_key = profile.key(root)
    layouts = {root_key: (root, ())}
    queue = deque([root])
    identity = bytes(range(len(profile.atoms)))
    pool = {}
    radius = 8 if kind == 'burr_cube' else None
    while queue:
        state = queue.popleft()
        _, prefix = layouts[profile.key(state)]
        for child, move in grid.children(state):
            key = profile.key(child)
            trial = (*prefix, grid.moves[move])
            if key not in layouts:
                if radius is not None and len(trial) > radius:
                    continue
                layouts[key] = child, trial
                queue.append(child)
            reference, path = layouts[key]
            action = profile.loop(child, reference)
            if action != identity:
                word = compact(trial + inverse_word(path))
                perm = tuple(action)
                if perm not in pool or len(word) < len(pool[perm]):
                    pool[perm] = word
    if radius is None and len(layouts) != data['exhaustive_layouts']:
        raise ValueError('Refinement did not recover the certified layout graph')

    for row in data['transversals']:
        for item in row.values():
            word = tuple(item['word'])
            perm = tuple(item['permutation'])
            if word and (perm not in pool or len(word) < len(pool[perm])):
                pool[perm] = word
    group = PermutationGroup([Permutation(perm) for perm in pool])
    group._schreier_sims(base=base)
    if group.base != base or str(group.order()) != data['order']:
        raise ValueError('Refinement changed the certified colour group')
    candidates = build(pool, base, group.basic_orbits, group.orbits(), compact, inverse_word,
                       preserve_group=True, limit=1250, bucket_limit=900)

    slots = {(home, normal): i for i, (home, normal, _) in enumerate(profile.atoms)}
    identities = {(home, color): i for i, (home, _, color) in enumerate(profile.atoms)}
    alternates = []
    for level, (previous, improved) in enumerate(zip(data['transversals'], candidates)):
        row = {}
        for target, candidate in improved.items():
            if len(candidate['word']) >= len(previous[target]['word']):
                continue
            replay = grid.base.clone()
            replay.apply_moves(candidate['word'])
            action = [None] * len(identity)
            for piece in replay.cubies.values():
                for normal, color in piece.stickers.items():
                    action[identities[piece.home, color]] = slots[piece.pos, normal]
            if (tuple(action) != tuple(candidate['permutation'])
                    or any(action[point] != point for point in base[:level])
                    or action[base[level]] != int(target)
                    or profile.key(grid.encode(replay)) != root_key):
                raise ValueError('Shorter bandage formula failed physical replay')
            row[target] = candidate
        alternates.append(row)
    return {**data, 'alternate_transversals': alternates}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('kind', choices=('ai_cube', 'bandaged_c', 'two_bar_cube', 'burr_cube'))
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    data = refine(args.kind)
    output = args.output or Path(__file__).resolve().parents[1] / 'solver' / 'data' / (
        args.kind.removesuffix('_cube') + '_group.bin')
    output.write_bytes(zlib.compress(json.dumps(data, separators=(',', ':')).encode(), 9))
    print(args.kind, sum(map(len, data['alternate_transversals'])), 'verified shorter formulas')


if __name__ == '__main__':
    main()
