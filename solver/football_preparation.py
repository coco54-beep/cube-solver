"""Short joint orbit moves for football reduction."""

import numpy as np

from solver.polyhedral import piece_orbits
from solver.polyhedral_optimize import _atoms


_catalogue = None


def _build(cube, cancel):
    from solver.football import edge_orbit

    geometry = cube.geometry
    orbits = piece_orbits(cube.puzzle_kind, cube.n)
    movable = np.zeros(len(geometry.stickers), dtype=np.int32)
    core = edge_orbit(cube)
    for i, orbit in enumerate(orbits):
        if i != core and len(orbit) > 1:
            for piece in orbit:
                movable[list(geometry.pieces[piece])] = 1 << i

    atoms = _atoms(cube)
    actions = np.asarray([geometry.permutation(move) for move in atoms], dtype=np.uint16)
    inverses = np.argsort(actions, axis=1).astype(np.uint16)
    identity = np.arange(len(movable), dtype=np.uint16)
    fixed = movable == 0
    goal = np.asarray([sticker.face for sticker in geometry.stickers], dtype=np.uint8)
    rows = np.arange(len(atoms))[:, None]
    order = geometry.spec.turn_order
    seen = set()
    supports, words = [], []

    def add(batch, formula):
        if cancel and cancel():
            raise InterruptedError()
        legal = np.all(goal[batch[:, fixed]] == goal[fixed], axis=1)
        for j in np.flatnonzero(legal):
            action = batch[j]
            moved = action != identity
            destination = action[moved]
            if not len(destination):
                continue
            source = identity[moved]
            key = source.tobytes() + destination.tobytes()
            if key in seen:
                continue
            seen.add(key)
            supports.append((source, destination))
            words.append(formula(j))

    add(actions, lambda j: (atoms[j],))
    for i, action in enumerate(actions):
        conjugates = inverses[i, actions[:, action]]
        a = atoms[i]
        add(conjugates, lambda j: (a, atoms[j], a.inverse(order)))
    for i, action in enumerate(actions):
        commutators = inverses[rows, inverses[i, actions[:, action]]]
        a = atoms[i]
        add(commutators, lambda j: (a, atoms[j], a.inverse(order), atoms[j].inverse(order)))

    width = max(len(source) for source, _ in supports)
    sources = np.zeros((len(supports), width), dtype=np.uint16)
    destinations = np.zeros_like(sources)
    masks = np.zeros(len(supports), dtype=np.int32)
    colour_masks = np.zeros_like(masks)
    for i, (source, destination) in enumerate(supports):
        sources[i, :len(source)] = source
        destinations[i, :len(source)] = destination
        masks[i] = np.bitwise_or.reduce(movable[destination])
        changes = goal[source] != goal[destination]
        colour_masks[i] = np.bitwise_or.reduce(movable[destination[changes]], initial=0)
    return tuple(words), sources, destinations, movable[destinations], masks, colour_masks, movable, goal


def prepare(cube, protected, target, cancel=None):
    """Find short moves that preserve the colours of every completed orbit."""
    global _catalogue
    catalogue = _catalogue
    if catalogue is None or catalogue[0] is not cube.geometry:
        catalogue = _catalogue = cube.geometry, _build(cube, cancel)
    words, sources, destinations, orbit_bits, masks, colour_masks, movable, goal = catalogue[1]
    indices = np.flatnonzero(((colour_masks & protected) == 0) & ((masks & target) != 0))
    if not len(indices):
        return ()

    state = np.asarray(cube.colors, dtype=np.uint8).copy()
    completed = (movable == 0) | ((movable & protected) != 0)
    if not np.array_equal(state[completed], goal[completed]):
        return ()
    sources, destinations = sources[indices], destinations[indices]
    expected = goal[destinations]
    target_slots = orbit_bits[indices] == target
    costs = np.asarray([len(words[i]) for i in indices])
    word = []
    for _ in range(7):
        if cancel and cancel():
            raise InterruptedError()
        delta = (state[sources] == expected).astype(np.int8) - (state[destinations] == expected)
        gains = delta.sum(axis=1)
        local = (delta * target_slots).sum(axis=1)
        scores = np.where((local >= np.minimum(costs, 2)) & (gains >= 1),
                          (3 * local + gains) / costs, 0)
        choice = int(np.argmax(scores))
        if not scores[choice]:
            break
        word.extend(words[indices[choice]])
        source, destination = sources[choice], destinations[choice]
        moved = source != destination
        state[destination[moved]] = state[source[moved]]
    return tuple(word)
