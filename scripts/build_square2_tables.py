"""Build short, certified transversals for the complete Square-2 action."""
import json
import math
from pathlib import Path
import sys
import zlib

from sympy.combinatorics import Permutation, PermutationGroup

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from solver.square2_short import actions, compact, inverse_word
from tools.weighted_group_builder import build


def main():
    moves = actions()
    pool = {action: (move,) for move, action in moves.items()}
    group = PermutationGroup([Permutation(action) for action in pool])
    if group.order() != 2 * math.factorial(24):
        raise ValueError('Incomplete Square-2 sticker and middle-layer action')
    bases = (range(24), [s for pair in zip(range(12), range(12, 24)) for s in pair],
             [*range(6), *range(12, 18), *range(6, 12), *range(18, 24)])
    records = []
    for ordering in bases:
        group._schreier_sims(base=[24, *ordering])
        rows = build(pool, group.base, group.basic_orbits, [], compact, inverse_word,
                     limit=160, preserve_group=True, bucket_limit=120)
        encoded = []
        for level, (pivot, row) in enumerate(zip(group.base, rows)):
            if len(row) <= 1:
                continue
            by_slot = {}
            for target, record in row.items():
                word = record['word']
                action = tuple(range(26))
                for move in word:
                    action = tuple(moves[move][p] for p in action)
                if (action != record['permutation'] or action[pivot] != int(target)
                        or any(action[s] != s for s in group.base[:level])):
                    raise ValueError('Invalid Square-2 stabilizer transversal')
                by_slot[target] = word
            encoded.append((pivot, by_slot))
        records.append(encoded)
        print('Certified Square-2 chains', len(records), flush=True)
    encoded = json.dumps({'version': 1, 'chains': records}, separators=(',', ':')).encode()
    target = ROOT / 'solver' / 'data' / 'square2_chains.bin'
    target.write_bytes(zlib.compress(encoded, 9))


if __name__ == '__main__':
    main()
