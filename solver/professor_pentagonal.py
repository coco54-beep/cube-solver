"""Exact colour labelling for the Professor Pentagonal's coupled orbits."""
from collections import defaultdict, deque
from functools import lru_cache
from math import factorial, prod

from cube.polyhedral import PolyhedralPuzzle, solved_colors
from solver.lattice_data import geometry_key
from solver.polyhedral import _parity, compose, inverse, piece_orbits, simplify


def _check(cancel):
    if cancel and cancel():
        raise InterruptedError()


def _placements(geometry, orbit, actions, goal):
    """For each destination, locate the interchangeable homes by colour."""
    placements = {p: defaultdict(dict) for p in orbit}
    for home in orbit:
        source = geometry.pieces[home]
        reached = {home: source}
        pending = deque([source])
        while pending:
            slots = pending.popleft()
            for action in actions:
                target = tuple(action[s] for s in slots)
                piece = geometry.stickers[target[0]].piece
                if piece not in reached:
                    reached[piece] = target
                    pending.append(target)
                elif reached[piece] != target:
                    # The parity certificate assumes a unique orientation for
                    # this home at each position in the large orbit.
                    return None
        if reached.keys() != placements.keys():
            return None
        for piece, target in reached.items():
            painted = {s: goal[h] for h, s in zip(source, target)}
            signature = tuple(painted[s] for s in geometry.pieces[piece])
            placements[piece][signature][home] = target
    return placements


@lru_cache(maxsize=1)
def _model_tables():
    cube = PolyhedralPuzzle('professor_pentagonal', 5)
    geometry = cube.geometry
    goal = tuple(solved_colors(cube))
    actions = tuple(geometry.permutation(move) for move in cube.moves())
    orbits = piece_orbits(cube.puzzle_kind, cube.n)
    large = tuple(orbit for orbit in orbits if len(orbit) == 10)
    placements = tuple(_placements(geometry, orbit, actions, goal) for orbit in large)
    if any(table is None for table in placements):
        return None

    core = tuple(s for orbit in orbits if len(orbit) != 10
                 for piece in orbit for s in geometry.pieces[piece])
    core_index = {s: i for i, s in enumerate(core)}
    indices = tuple({p: i for i, p in enumerate(orbit)} for orbit in large)
    atoms = set()
    tail = bytes(range(len(core), 256))
    for action in actions:
        parity = 0
        for bit, (orbit, index) in enumerate(zip(large, indices)):
            permutation = [index[geometry.stickers[action[geometry.pieces[p][0]]].piece] for p in orbit]
            parity |= _parity(permutation) << bit
        core_action = bytes(core_index[action[s]] for s in core)
        atoms.add((core_action + tail, parity))

    initial = (bytes(range(len(core))), 0)
    pending = deque([initial])
    seen = {initial}
    visible = defaultdict(list)
    atoms = sorted(atoms)
    while pending:
        permutation, parity = pending.popleft()
        signature = tuple(goal[core[i]] for i in inverse(permutation))
        visible[signature].append((permutation, parity))
        for action, mask in atoms:
            reached = permutation.translate(action), parity ^ mask
            if reached not in seen:
                seen.add(reached)
                pending.append(reached)
        if len(seen) > 24000:
            return None

    # The kernel of the projection can act only by even permutations in each
    # large orbit. Equality with the full chain's order proves every such
    # choice is available independently for each projected core and parity.
    order_bound = len(seen) * prod(factorial(len(orbit)) // 2 for orbit in large)
    return geometry, large, placements, core, visible, order_bound


def _assign_orbit(geometry, colors, orbit, placements, labels):
    assigned = {}
    classes = {}
    swap = ()
    for position in orbit:
        signature = tuple(colors[s] for s in geometry.pieces[position])
        options = placements[position].get(signature, {})
        home = next((p for p in options if p not in assigned), None)
        if home is None:
            raise ValueError('The entered puzzle is not a legal state')
        assigned[home] = position
        for source, target in zip(geometry.pieces[home], options[home]):
            labels[source] = target
        equivalent = tuple(options)
        if equivalent in classes and not swap:
            other, other_options = classes[equivalent]
            swap = tuple(zip(geometry.pieces[other], options[other])) + tuple(
                zip(geometry.pieces[home], other_options[home]))
        classes[equivalent] = home, options
    index = {p: i for i, p in enumerate(orbit)}
    return _parity([index[assigned[p]] for p in orbit]), swap


def labelled_solution(cube, chain, base, cancel=None):
    """Sift a reachable labelling, or defer if the chain cannot be certified."""
    _check(cancel)
    tables = _model_tables()
    _check(cancel)
    if tables is None:
        return None
    geometry, large, placements, core, visible, order_bound = tables
    if cube.geometry is not geometry and geometry_key(cube.geometry) != geometry_key(geometry):
        return None
    if prod(len(chain.trans[s]) for s in base) != order_bound:
        return None

    colors = tuple(cube.colors)
    core_candidates = visible.get(tuple(colors[s] for s in core), ())
    labels = list(range(len(colors)))
    parity = 0
    adjustable = 0
    swaps = []
    for bit, (orbit, table) in enumerate(zip(large, placements)):
        _check(cancel)
        sign, swap = _assign_orbit(geometry, colors, orbit, table, labels)
        parity |= sign << bit
        adjustable |= bool(swap) << bit
        swaps.append(swap)

    best = None
    order = geometry.spec.turn_order
    identity = tuple(range(len(colors)))
    for action, required in core_candidates:
        _check(cancel)
        changes = required ^ parity
        if changes & ~adjustable:
            continue
        labelled = labels.copy()
        for source, target in enumerate(action):
            labelled[core[source]] = core[target]
        for bit, swap in enumerate(swaps):
            if (changes >> bit) & 1:
                for source, target in swap:
                    labelled[source] = target
        state = tuple(labelled)
        word = []
        for slot in base:
            if state[slot] == slot:
                continue
            entry = chain.trans[slot].get(state[slot])
            if entry is None:
                return None
            permutation, factor = entry
            state = compose(state, inverse(permutation))
            word.extend(factor.inverse().flatten(order, cancel))
        if state != identity:
            return None
        candidate = simplify(word, order)
        if best is None or len(candidate) < len(best):
            best = candidate
    if best is None:
        raise ValueError('The entered puzzle is not a legal state')
    return best
