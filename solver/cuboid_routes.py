"""Compare complete phase reductions in equivalent cuboid orientations."""
from functools import lru_cache

from cube.appearance import ROTATIONS
from cube.cuboid import CuboidCube, FIXED_SHAPE_KINDS, layout, transform
from cube.polyhedral import CUBE, Move
from solver.cuboid_extensions import expand
from solver.cuboid_static import equivalent_labels, mechanism, phase_tables
from solver.polyhedral import compose, inverse, inverse_word, simplify


@lru_cache(maxsize=3)
def frames(kind):
    cube = CuboidCube.solved(kind)
    _, _, entries, lookup, _ = layout(kind)
    if kind == 'cuboid_442':
        points = entries
        index = {entry: i for i, entry in enumerate(entries)}
    else:
        _, panels, representatives, point_at = mechanism(kind)
        if kind in FIXED_SHAPE_KINDS:
            points = tuple(entries[s] for s in representatives)
            index = {entry: point_at[i] for i, entry in enumerate(entries)}
        else:
            points = tuple((entries[lookup[p, f]][0], CUBE[f]) for p, f in panels)
            index = {point: i for i, point in enumerate(points)}
    result = []
    for rotation in ROTATIONS:
        if tuple(map(abs, transform(rotation, cube.dimensions))) != cube.dimensions:
            continue
        slots = tuple(index.get((transform(rotation, p), transform(rotation, n))) for p, n in points)
        if None in slots or len(set(slots)) != len(points):
            continue
        axes = tuple(CUBE.index(transform(rotation, axis)) for axis in CUBE)
        result.append((inverse(axes), slots))
    return tuple(result)


@lru_cache(maxsize=2)
def _phase_plan(kind):
    return tuple((table, {slot: i for i, slot in enumerate(table.points)}) for table in phase_tables(kind))


def phase_word(kind, state, cancel):
    geometry = mechanism(kind)[0].geometry
    word = []
    for table, local in _phase_plan(kind):
        if cancel and cancel():
            raise InterruptedError()
        try:
            projected = bytes(local[state[p]] for p in table.points)
        except KeyError:
            return None
        moves = table.solve(projected)
        if moves is None:
            return None
        word.extend(moves)
        for move in moves:
            state = compose(state, geometry.permutation(move))
    return tuple(word) if kind in FIXED_SHAPE_KINDS else expand(kind, word)


def oriented_words(kind, state, cancel):
    for back, slots in frames(kind):
        oriented = [0] * len(state)
        for home, position in enumerate(state):
            oriented[slots[home]] = slots[position]
        for backwards, permutation in ((False, oriented), (True, inverse(oriented))):
            word = phase_word(kind, permutation, cancel)
            if word is not None:
                word = inverse_word(word, 4) if backwards else word
                yield tuple(Move(back[m.axis], m.layer, m.amount) for m in word)


def fixed_words(cube, state, cancel):
    kind = cube.puzzle_kind
    adapter = mechanism(kind)[0]
    native = tuple(dict.fromkeys(Move(m.axis, m.layer, m.amount * power % 4)
                                 for m in adapter.moves() for power in (1, 2, 3) if m.amount * power % 4))
    preparations = [((), None)] + [((move,), adapter.geometry.permutation(move)) for move in native]
    words = {}
    for labels in equivalent_labels(kind, state):
        for lead, action in preparations:
            current = compose(labels, action) if action is not None else labels
            # Keep competing core routes available for rectangular extensions.
            best = min(oriented_words(kind, current, cancel), key=len, default=None)
            if best is not None:
                words.setdefault(simplify(lead + best, 4), None)
    return sorted(words, key=len)
