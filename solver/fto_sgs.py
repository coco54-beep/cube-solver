"""Fixed-frame FTO candidates from the cubing.js stabilizer chain."""

from functools import lru_cache
from pathlib import Path

from cube.polyhedral import Move, geometry
from solver.polyhedral import apply_word, identify, inverse, inverse_word, simplify
from solver.polyhedral_cycle_symmetry import _slot_rotations
from solver.polyhedral_optimize import _verify
from solver.solution_loops import shorten_polyhedral_word


_FACE_AXES = {'F': 0, 'BR': 1, 'U': 2, 'BL': 3, 'B': 4, 'L': 5, 'D': 6, 'R': 7}


def _translation(permutation):
    return bytes(permutation) + bytes(range(len(permutation), 256))


@lru_cache(maxsize=1)
def _chain():
    model = geometry('fto', 3)
    path = Path(__file__).with_name('data') / 'cubing_fto.sgs.txt'
    with path.open(encoding='ascii') as source:
        label, *counts = source.readline().split()
        sizes = tuple(map(int, counts))
        if label != 'SubgroupSizes' or any(size < 1 for size in sizes):
            raise ValueError('Invalid FTO formula groups')
        words = []
        for line in source:
            label, *tokens = line.split()
            if label != 'Alg':
                raise ValueError('Invalid FTO formula')
            words.append(tuple(Move(_FACE_AXES[token.rstrip("'")], 0,
                                    2 if token.endswith("'") else 1) for token in tokens))
    if sum(size - 1 for size in sizes) != len(words):
        raise ValueError('Incomplete FTO formula data')
    end = len(words)
    covered = set()
    result = []
    for size in reversed(sizes):
        start = end - size + 1
        stage = [(apply_word(model, word), word) for word in [(), *words[start:end]]]
        moved = {i for perm, _ in stage for i, dest in enumerate(perm) if i != dest}
        base = tuple(sorted(moved - covered))
        entries = {bytes(perm[i] for i in base): (_translation(inverse(perm)), inverse_word(word, 3))
                   for perm, word in stage}
        if len(entries) != size:
            raise ValueError('FTO formula data failed the native geometry check')
        result.append((base, entries))
        covered.update(moved)
        end = start
    return tuple(reversed(result))


@lru_cache(maxsize=1)
def _frames():
    identity = tuple(range(len(geometry('fto', 3).stickers)))
    frames = [(tuple(range(8)), identity)]
    frames.extend((axes, tuple(slots)) for axes, _, slots in _slot_rotations('fto', 3))
    return tuple((_translation(slots), inverse(slots), inverse(axes)) for axes, slots in frames)


def solve_candidate(cube, cancel=None):
    try:
        chain = _chain()
    except (OSError, ValueError, KeyError):
        return None
    state = bytes(identify(cube))
    identity = bytes(range(len(state)))
    candidates = set()
    for translate, pullback, axes in _frames():
        if cancel and cancel():
            raise InterruptedError()
        oriented = bytes(state[i] for i in pullback).translate(translate)
        for reverse, residual in enumerate((oriented, bytes(inverse(oriented)))):
            word = []
            for base, entries in chain:
                row = entries.get(bytes(residual[i] for i in base))
                if row is None:
                    break
                step, moves = row
                residual = residual.translate(step)
                word.extend(moves)
            else:
                if residual == identity:
                    native = tuple(Move(axes[m.axis], 0, m.amount) for m in word)
                    candidates.add(simplify(inverse_word(native, 3) if reverse else native, 3))
    best = None
    for word in sorted(candidates, key=lambda w: (len(w), tuple((m.axis, m.amount) for m in w)))[:3]:
        word = shorten_polyhedral_word(cube, word, cancel)
        if (best is None or len(word) < len(best)) and _verify(cube, word):
            best = word
    return best
