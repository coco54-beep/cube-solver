"""Prepared state solvers for the War Drum and triangular prism families."""
from functools import lru_cache
import json
from pathlib import Path
from random import Random
from time import monotonic
import zlib

from cube.polyhedral import Move
from solver.lattice_data import geometry_key
from solver.polyhedral import compose, identify, inverse, piece_orbits, simplify
from solver.polyhedral_reduction import joined_length


def core_points(cube):
    g = cube.geometry
    if cube.puzzle_kind == 'pentahedron':
        return tuple(reversed(range(len(g.stickers))))
    points = tuple(s for orbit in piece_orbits(cube.puzzle_kind, cube.n)
                   if len(orbit) <= 6 or len(g.pieces[orbit[0]]) >= 3
                   for p in orbit for s in g.pieces[p])
    # The stabilizer walks from the end of its base. Place hexagon/core edge
    # constraints there first; the other order produces very long relations.
    return tuple(sorted(points, key=lambda s: (g.stickers[s].face,
                                               g.stickers[s].piece), reverse=True))


@lru_cache(maxsize=1)
def _assets():
    path = Path(__file__).parent / 'data' / 'drum_prism.bin'
    return json.loads(zlib.decompress(path.read_bytes()))


def _record(cube):
    record = _assets().get(f'{cube.puzzle_kind}:{cube.n}')
    if (not record or record['geometry'] != geometry_key(cube.geometry)
            or tuple(record['points']) != core_points(cube)):
        raise ValueError('Puzzle solver data does not match the model')
    return record


@lru_cache(maxsize=4)
def _labeled_rows(kind, size, order):
    """Prepare the inverse transversals once for repeated state searches."""
    rows = _assets()[f'{kind}:{size}']['rows']
    inverse_moves = {}
    compiled = []
    for row in rows:
        entries = {}
        for slot, (permutation, word) in row.items():
            moves = []
            for move in reversed(word):
                key = tuple(move)
                if key not in inverse_moves:
                    inverse_moves[key] = Move(*move).inverse(order)
                moves.append(inverse_moves[key])
            entries[int(slot)] = (inverse(permutation), tuple(moves))
        compiled.append(entries)
    return tuple(compiled)


def _labeled_core(cube, record, cancel, progress, *, full=None):
    points = record['points']
    index = {s: i for i, s in enumerate(points)}
    if full is None:
        full = identify(cube)
    state = tuple(index[full[s]] for s in points)
    solution = []
    order = cube.geometry.spec.turn_order
    rows = _labeled_rows(cube.puzzle_kind, cube.n, order)
    for k in range(len(points)-1, -1, -1):
        if cancel and cancel():
            raise InterruptedError()
        if state[k] != k:
            entry = rows[k].get(state[k])
            if entry is None:
                return None
            permutation, word = entry
            state = compose(state, permutation)
            solution.extend(word)
        if progress:
            progress(len(points)-k, len(points))
    return simplify(solution, order)


def _colored_core(cube, record, cancel, progress):
    """Resolve indistinguishable centres without inventing an orbit parity.

    Each transversal fixes all later base points. Search only entries that
    put the required colour at the current point, then recurse on the prefix.
    This is a finite coset search in the full generated move group, including
    the coupling between prism half turns and triangle turns.
    """
    points = record['points']
    if cancel and cancel():
        raise InterruptedError()
    goal = tuple(cube.geometry.stickers[s].face for s in points)
    initial = tuple(cube.colors[s] for s in points)
    rows = record['rows']
    failed = set()
    frames = []
    state = initial
    k = len(points)-1
    calls = 0
    while True:
        calls += 1
        if calls % 64 == 0 and cancel and cancel():
            raise InterruptedError()
        if k < 0:
            return simplify((Move(*m).inverse(cube.geometry.spec.turn_order)
                             for _, _, _, entry in frames
                             for m in reversed(entry[1])), cube.geometry.spec.turn_order)
        signature = (k, state[:k+1])
        choices = []
        if signature not in failed:
            for permutation, word in rows[k].values():
                if state[permutation[k]] == goal[k]:
                    nxt = tuple(state[p] for p in permutation)
                    score = sum(a != b for a, b in zip(nxt[:k], goal[:k]))
                    choices.append((score, len(word), nxt, (permutation, word)))
            choices.sort(key=lambda item: item[:2])
        if choices:
            _, _, nxt, entry = choices.pop(0)
            frames.append((k, state, choices, entry))
            state = nxt
            k -= 1
            if progress and calls % 64 == 0:
                progress(len(points)-k, len(points))
            continue
        failed.add(signature)
        while frames:
            parent_k, parent_state, choices, _ = frames.pop()
            if choices:
                _, _, nxt, entry = choices.pop(0)
                frames.append((parent_k, parent_state, choices, entry))
                state, k = nxt, parent_k-1
                break
            failed.add((parent_k, parent_state[:parent_k+1]))
        else:
            raise ValueError('The entered puzzle is not a legal state')


@lru_cache(maxsize=4)
def _colour_rows(kind, n, order):
    forward = _assets()[f'{kind}:{n}']['rows']
    backward = _labeled_rows(kind, n, order)
    return tuple(tuple((permutation[pivot], bytes(permutation), backward[pivot][int(slot)][1])
                       for slot, (permutation, _) in row.items())
                 for pivot, row in enumerate(forward))


def colour_route(cube, cancel=None, *, width, penalty):
    """Keep short competing assignments for interchangeable coloured pieces."""
    points = _record(cube)['points']
    order = cube.geometry.spec.turn_order
    rows = _colour_rows(cube.puzzle_kind, cube.n, order)
    goal = bytes(cube.geometry.stickers[s].face for s in points)
    frontier = [(bytes(cube.colors[s] for s in points), ())]
    for pivot in range(len(points) - 1, -1, -1):
        if cancel and cancel():
            raise InterruptedError()
        row = rows[pivot]
        if len(row) == 1 and not row[0][2]:
            frontier = [(colours, word) for colours, word in frontier if colours[pivot] == goal[pivot]]
            if frontier:
                continue
            return None
        children = {}
        for state, word in frontier:
            for source, action, suffix in row:
                if state[source] != goal[pivot]:
                    continue
                child = bytes(map(state.__getitem__, action)) if suffix else state
                cost = joined_length(word, suffix, order)
                previous = children.get(child)
                if previous is None or cost < previous[0]:
                    children[child] = cost, word, suffix
        if not children:
            return None

        def rank(state):
            return children[state][0] + penalty * sum(a != b for a, b in zip(state[:pivot], goal))

        frontier = []
        for state in sorted(children, key=rank)[:width]:
            _, prefix, suffix = children[state]
            frontier.append((state, simplify(prefix + suffix, order)))
    return min((word for _, word in frontier), key=len)


def _core_atoms(cube):
    """Every non-identity power of every legal layer turn."""
    from solver.polyhedral_optimize import _atoms
    return _atoms(cube)


def _core_word(cube, record):
    word = _labeled_core(cube, record, None, None)
    if word is None:
        word = _colored_core(cube, record, None, None)
    return list(word)


def _core_solved(cube, word, points):
    work = cube.entered()
    for move in word:
        work.apply_move(move)
    g = work.geometry
    return all(work.colors[s] == g.stickers[s].face for s in points)


#: Wall-clock budget for the core improvement search. The stabiliser expansion
#: is greedy and highly redundant, so re-expanding slightly perturbed states
#: cancels most of the transversals. Core re-expansion is milliseconds, so many
#: iterations fit in this budget.
_CORE_OPTIMIZE_BUDGET = 0.5
_CORE_OPTIMIZE_MIN = 20


def _optimize_core(cube, record, cancel=None, budget=_CORE_OPTIMIZE_BUDGET):
    """Re-expand the stabiliser core from perturbed states, keeping the best.

    Every accepted word is replayed and checked against the core stickers, so a
    caller can always fall back to the direct expansion.
    """
    order = cube.geometry.spec.turn_order
    points = record['points']
    best = _core_word(cube, record)
    if budget <= 0 or len(best) <= _CORE_OPTIMIZE_MIN:
        return best
    atoms = _core_atoms(cube)
    if not atoms:
        return best
    seed = 0
    for move in best:
        seed = (seed * 131 + move.axis * 7 + move.layer * 3 + move.amount) & 0xffffffff
    rng = Random(seed)
    deadline = monotonic() + budget
    while monotonic() < deadline:
        if cancel is not None and cancel():
            raise InterruptedError()
        cut = rng.randrange(0, len(best))
        prefix = list(best[:cut]) + [rng.choice(atoms)
                                     for _ in range(rng.choice((1, 2, 2, 3, 3, 4)))]
        probe = cube.entered()
        for move in prefix:
            probe.apply_move(move)
        try:
            word = _core_word(probe, record)
        except (ValueError, InterruptedError):
            continue
        candidate = simplify(tuple(prefix) + tuple(word), order)
        if len(candidate) < len(best) and _core_solved(cube, candidate, points):
            best = list(candidate)
    return best


def _replay(cube, word, cancel):
    work = cube.entered()
    for i, move in enumerate(word):
        if i % 64 == 0 and cancel and cancel():
            raise InterruptedError()
        work.apply_move(move)
    return work


def finish_drum(cube, prefix, record, cancel, progress, *, transports_cache=None):
    from itertools import chain
    from solver.polyhedral_cycle_symmetry import cycle_variants, rotated_cycles
    from solver.polyhedral_reduction import Transports, color_orbit_word, costed_cycle_word, orbit_word

    work = _replay(cube, prefix, cancel)
    geometry = work.geometry
    solution = list(prefix)
    prior = set(record['points'])
    orbits = piece_orbits(cube.puzzle_kind, cube.n)
    for stage, (orbit_id, data) in enumerate(record['cycles'].items()):
        if cancel and cancel():
            raise InterruptedError()
        index = int(orbit_id)
        orbit = orbits[index]
        slots = tuple(s for piece in orbit for s in geometry.pieces[piece])
        if all(work.colors[s] == geometry.stickers[s].face for s in slots):
            prior.update(slots)
            continue
        state = identify(work, only=(index,))
        indexes = {p: i for i, p in enumerate(orbit)}
        destination = [None] * len(orbit)
        for home in orbit:
            position = geometry.stickers[state[geometry.pieces[home][0]]].piece
            destination[indexes[position]] = indexes[home]
        primitive = tuple(Move(*m) for m in data['word'])
        base = tuple(data['base'])
        if transports_cache is None:
            transports = Transports(work, orbit, base, cancel, both_directions=True,
                                    primitive=primitive if cube.n >= 4 else None)
        else:
            transports = transports_cache.get(index)
            if transports is None:
                protected = tuple(sorted(prior))
                roots = chain(rotated_cycles(work, base, primitive, cancel),
                              cycle_variants(work, orbit, primitive, protected, cancel))
                transports = Transports(work, orbit, base, cancel, both_directions=True,
                                        primitive=primitive, cycle_roots=roots)
                transports_cache[index] = transports
        centres = len(geometry.pieces[orbit[0]]) == 1
        moves = orbit_word(transports, orbit, destination, primitive, solution, alternatives=centres)
        if cube.n >= 4:
            moves = costed_cycle_word(transports, orbit, destination, primitive, moves, solution, budget=.08)
        if centres and transports_cache is not None:
            moves = color_orbit_word(work, transports, orbit, primitive, moves, solution,
                                     budget=.015, protected=tuple(sorted(prior)))
        for move in moves:
            work.apply_move(move)
        solution.extend(moves)
        prior.update(slots)
        if progress:
            progress(stage + 1, len(record['cycles']))
    if not work.is_solved():
        raise ValueError('Puzzle solution replay failed')
    return simplify(solution, geometry.spec.turn_order)


def solve_drum_prism(cube, cancel=None, progress=None, verify=True):
    record = _record(cube)
    full = identify(cube)  # Colour counts, physical piece combinations and handedness.
    if cube.puzzle_kind == 'war_drum':
        word = _optimize_core(cube, record, cancel)
        return finish_drum(cube, word, record, cancel, progress)
    word = _labeled_core(cube, record, cancel, progress, full=full)
    if word is None:
        word = _colored_core(cube, record, cancel, progress)
    if verify and not _replay(cube, word, cancel).is_solved():
        raise ValueError('Puzzle solution replay failed')
    return word
