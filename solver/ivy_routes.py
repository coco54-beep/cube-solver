"""Short, guarded turn sequences for Super Ivy and the Eight-petal Cube."""
from functools import lru_cache

import numpy as np

from cube.polyhedral import PolyhedralPuzzle
from solver.polyhedral import identify, inverse, inverse_word, piece_orbits, simplify
from solver.polyhedral_optimize import _atoms, _verify
from solver.polyhedral_reduction import ordered_cap_turns, projected_orbit_word


_SUPER_IVY_STAGES = ((2, 0, 1, 3), (2, 0, 3, 1))


@lru_cache(maxsize=1)
def _dino_edge_projection():
    """Match the oriented Rex edges and every turn to the existing Dino solver."""
    dino = PolyhedralPuzzle('dino', 2)
    rex = PolyhedralPuzzle('super_ivy', 3)

    def identities(geometry):
        return {(tuple(sorted(geometry.stickers[s].face for s in piece)), geometry.stickers[i].face): i
                for piece in geometry.pieces if len(piece) == 2 for i in piece}

    rex_edges = identities(rex.geometry)
    dino_edges = identities(dino.geometry)
    slots = tuple(rex_edges[key] for key in sorted(dino_edges, key=dino_edges.get))
    mapped = {tuple(rex.geometry.permutation(move)[s] for s in slots): move for move in _atoms(rex)}
    moves = {move: mapped[tuple(slots[s] for s in dino.geometry.permutation(move))] for move in _atoms(dino)}
    return list(slots), moves


def _find_macros(atoms, actions, guard_sets):
    """Join short words that agree on the protected pieces."""
    identity = np.arange(actions.shape[1], dtype=np.uint8)
    frontier = [(identity, ())]
    known = {identity.tobytes()}
    representatives = [{} for _ in guard_sets]
    macros = [{} for _ in guard_sets]
    for depth in range(5):
        following = []
        for action, word in frontier:
            reverse = None
            for guard, seen, found in zip(guard_sets, representatives, macros):
                key = action[guard].tobytes()
                match = seen.get(key)
                if match is None:
                    if reverse is None:
                        reverse = np.argsort(action), inverse_word(word, 3)
                    seen[key] = reverse
                    continue
                undo, tail = match
                combined = simplify(word + tail, 3)
                effect = undo[action]
                for result, recipe in ((effect, combined), (np.argsort(effect), inverse_word(combined, 3))):
                    signature = result.astype(np.uint8, copy=False).tobytes()
                    if signature not in found or len(recipe) < len(found[signature]):
                        found[signature] = recipe
            if depth == 4:
                continue
            for move, pull in zip(atoms, actions):
                if word and move.axis == word[-1].axis:
                    continue
                child = pull[action]
                key = child.tobytes()
                if key not in known:
                    known.add(key)
                    following.append((child, (*word, move)))
        frontier = following
    return macros


@lru_cache(maxsize=2)
def _stages(kind):
    cube = PolyhedralPuzzle(kind, 3)
    geometry = cube.geometry
    orbits = piece_orbits(kind, 3)
    slots = tuple(np.asarray([s for p in orbit for s in geometry.pieces[p]]) for orbit in orbits)
    atoms = tuple(_atoms(cube))
    actions = np.asarray([geometry.permutation(move) for move in atoms], dtype=np.uint8)
    if kind == 'super_ivy':
        keys = {(index, tuple(sorted(order[:stage]))) for order in _SUPER_IVY_STAGES
                for stage, index in enumerate(order) if stage}
    else:
        edge_orbit = next(index for index, orbit in enumerate(orbits) if len(orbit) > 1)
        keys = {(edge_orbit, tuple(index for index in range(len(orbits)) if index != edge_orbit))}
    guards = sorted({guard for _, guard in keys})
    guard_slots = [np.concatenate([slots[i] for i in guard]) for guard in guards]
    macros = dict(zip(guards, _find_macros(atoms, actions, guard_slots)))
    stages = {}
    for index, guard in sorted(keys):
        target = slots[index]
        local = np.zeros(len(geometry.stickers), dtype=np.intp)
        local[target] = np.arange(len(target))
        choices = {}

        def add(pull, word):
            pullback = pull.astype(np.uint8, copy=False).tobytes()
            if pullback not in choices or len(word) < len(choices[pullback]):
                choices[pullback] = word

        for effect, word in macros[guard].items():
            destination = np.frombuffer(effect, dtype=np.uint8)[target]
            if not np.array_equal(destination, target):
                add(np.argsort(local[destination]), word)
        if kind == 'super_ivy' and len(target) == 12:
            # A setup turn followed by its undo preserves every guarded orbit.
            # It places the same short leaf exchanges over more positions.
            seeds = tuple(choices.items())
            setups = tuple(zip(atoms, np.argsort(local[actions[:, target]], axis=1)))
            for move, setup in setups:
                undo = np.argsort(setup)
                for effect, word in seeds:
                    pullback = setup[np.frombuffer(effect, dtype=np.uint8)[undo]]
                    add(pullback, simplify((move,) + word + (move.inverse(3),), 3))
        words = tuple(choices.values())
        pulls = np.frombuffer(b''.join(choices), dtype=np.uint8).reshape(-1, len(target))
        costs = np.asarray([len(word) for word in words], dtype=np.int16)
        stages[index, guard] = target, words, pulls, costs
    return stages


def _stage_word(cube, stages, order, state, goal, prefix, guard, cancel, backup=None):
    solution = prefix
    for index in order:
        slots, words, pulls, costs = stages[index, tuple(sorted(guard))]
        word = projected_orbit_word(state[slots], goal[slots], words, pulls, costs, cancel)
        if word is None and backup is not None:
            word = backup(index, state, solution)
        if word is None:
            return None
        for move in word:
            state = state[list(cube.geometry.inverse_permutation(move))]
        solution = simplify(solution + word, 3)
        guard = (*guard, index)
    return solution if np.array_equal(state, goal) else None


def solve_ivy_routes(cube, cancel=None, progress=None):
    from solver.dino import solve_dino
    from solver.polyhedral_reduction import solve_tetrahedral
    from solver.polyhedral_shallow import solve_shallow
    from solver.solution_loops import shorten_polyhedral_word
    from solver.super_ivy import finish_orbit, prepared_cycles, solve_super_ivy

    if cancel and cancel():
        raise InterruptedError()
    labels = np.asarray(inverse(identify(cube)), dtype=np.uint8)
    if cube.is_solved():
        return ()
    short = solve_shallow(cube, cancel, seconds=.12)
    if short is not None and _verify(cube, short):
        if progress:
            progress(1, 1)
        return short
    kind = cube.puzzle_kind
    stages = _stages(kind)
    best = None
    if kind == 'super_ivy':
        goal = np.asarray([s.face for s in cube.geometry.stickers], dtype=np.uint8)
        slots, dino_moves = _dino_edge_projection()
        pure = prepared_cycles(cube, (0, 1, 3))

        def backup(index, state, prefix):
            work = PolyhedralPuzzle(kind, 3, state.tolist())
            word, base = pure[index]
            return finish_orbit(work, index, word, base, cancel, prefix=prefix)

        state = goal[labels]
        edges = PolyhedralPuzzle('dino', 2, state[slots].tolist())
        prefix = tuple(dino_moves[move] for move in solve_dino(edges, cancel))
        for move in prefix:
            state = state[list(cube.geometry.inverse_permutation(move))]
        for order in _SUPER_IVY_STAGES:
            word = _stage_word(cube, stages, order[1:], state, goal, prefix, order[:1], cancel, backup)
            if word is not None and (best is None or len(word) < len(best)) and _verify(cube, word):
                best = word
    else:
        goal = np.arange(len(labels), dtype=np.uint8)
        (edge, guard), = stages
        for start, reverse in ((labels, False), (np.argsort(labels), True)):
            for state, prefix in ordered_cap_turns(cube, start, goal, cancel):
                word = _stage_word(cube, stages, (edge,), state, goal, prefix, guard, cancel)
                if word is not None:
                    if reverse:
                        word = inverse_word(word, 3)
                    if (best is None or len(word) < len(best)) and _verify(cube, word):
                        best = word
    if best is None:
        fallback = solve_super_ivy if kind == 'super_ivy' else solve_tetrahedral
        best = fallback(cube, cancel, progress)
    best = shorten_polyhedral_word(cube, best, cancel)
    if not _verify(cube, best):
        raise ValueError('Ivy-family solution replay failed')
    if progress:
        progress(1, 1)
    return best
