"""Pack generic Mixup 344 repair macros exported from geometry-only walks.

Each bank has a catalogue of geometric signatures and rules referencing it.
The bank directories are development inputs. Production loads the compact
tables with NumPy and checks the model fingerprint before using them.
"""
import argparse
import json
from pathlib import Path
import random
import sys
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from solver.mixup_344_shape import KIND, TABLE_VERSION
from solver.mixup_group import GeometryGroup, geometry_fingerprint
from solver.mixup_reduction import ReductionGeometry


def freeze(value):
    return tuple(map(freeze, value)) if isinstance(value, list) else value


def build(folder, output):
    model = ReductionGeometry(KIND)
    for home in range(len(model.cube.solids)):
        for pose in range(len(model.cube.orientations)):
            model.feature(home, pose)
    moves = [move for cut in model._moves for _, move in cut]
    indices = {move: index for index, move in enumerate(moves)}

    def read(name):
        bank = json.loads(name.read_text(encoding='utf-8'))
        shapes = [model.ids[freeze(shape)] for shape in bank['shapes']]
        for motif, word, gain, _ in bank['rules']:
            yield [shapes[i] for i in motif], tuple(map(GeometryGroup.move, word)), gain

    def encode(word):
        return [indices[move] for move in word]

    coarse = list(read(folder / 'bank-compact.json'))
    inner = list(read(folder / 'bank-inner.json'))
    order = lambda word: (len(word), str(word))
    inverse = lambda word: tuple(move.inverse(8) for move in reversed(word))
    pool = sorted({word for _, word, _ in inner}, key=order)
    transport = set(random.Random(2405).sample(pool, 400))
    transport.update(map(inverse, tuple(transport)))
    exits = {word for path in folder.glob('bank-single-*.json') for _, word, _ in read(path)}
    payload = dict(
        version=TABLE_VERSION,
        geometry=geometry_fingerprint(KIND),
        coarse_count=len(coarse),
        rules=[[motif, encode(word), gain] for motif, word, gain in coarse + inner],
        exits=[encode(word) for word in sorted(exits, key=order)],
        transport=[encode(word) for word in sorted(transport, key=order)],
    )
    output.write_bytes(zlib.compress(json.dumps(payload, separators=(',', ':')).encode(), 9))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('banks', type=Path)
    parser.add_argument('--output', type=Path, default=Path('solver/data/mixup_plus_344_shape.bin'))
    args = parser.parse_args()
    build(args.banks, args.output)
