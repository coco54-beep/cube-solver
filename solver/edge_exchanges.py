"""Short closed exchanges that preserve the already solved material."""
from functools import lru_cache
from itertools import permutations

import numpy as np

from solver.polyhedral import inverse_word
from solver.polyhedral_optimize import _atoms


@lru_cache(maxsize=4)
def prepared_exchanges(factory, expand, slots, *, triplets=False):
    cube = factory()
    atoms = tuple(_atoms(cube))
    order = cube.geometry.spec.turn_order
    degree = len(cube.colors)
    identity = np.arange(degree, dtype=np.uint8)
    actions = np.asarray([cube.geometry.permutation(move) for move in atoms], dtype=np.uint8)
    inverse_actions = np.argsort(actions, axis=1)
    indices = {move: i for i, move in enumerate(atoms)}
    inverses = [indices[m.inverse(order)] for m in atoms]
    costs = [len(expand((m,))) for m in atoms]
    protected = np.setdiff1d(identity, slots)
    roots = {}

    def offer(action, path, maximum=24):
        word = tuple(atoms[i] for i in path)
        cost = len(expand(word))
        if cost > maximum:
            return
        key = action.astype(np.uint8, copy=False).tobytes()
        previous = roots.get(key)
        if previous is None or cost < previous[0]:
            roots[key] = cost, word

    def powers(action, path, maximum):
        power = action
        for repeat in range(1, maximum + 1):
            if np.array_equal(power, identity):
                break
            if np.array_equal(power[protected], protected):
                offer(power, path * repeat)
            power = action[power]

    # A product or commutator can have lower order on the protected slots
    # than it has on the leaves. That power is a legal isolated exchange.
    for i, left in enumerate(actions):
        products = actions[:, left]
        commutators = inverse_actions[np.arange(len(atoms))[:, None], inverse_actions[i, products]]
        for j in range(i + 1, len(atoms)):
            powers(products[j], (i, j), 6)
            powers(commutators[j], (i, j, inverses[i], inverses[j]), 4)
    if triplets:
        cheap = [i for i, cost in enumerate(costs) if cost == 1]
        for i, j, k in permutations(cheap, 3):
            if j > k:
                continue
            action = actions[k, actions[i, actions[j, actions[i]]]]
            powers(action, (i, j, i, k), 5)

    # A short conjugation moves a useful exchange to different slots while
    # keeping its effect inside the same material orbit or orbits.
    setups = [i for i, cost in enumerate(costs) if cost == 1]
    for key, (_, word) in tuple(roots.items()):
        action = np.frombuffer(key, dtype=np.uint8)
        conjugates = np.take_along_axis(actions[setups], action[inverse_actions[setups]], axis=1)
        for i, other in zip(setups, conjugates):
            if np.array_equal(other[protected], protected):
                setup = (atoms[i],)
                formula = inverse_word(setup, order) + word + setup
                cost = len(expand(formula))
                previous = roots.get(other.tobytes())
                if cost <= 26 and (previous is None or cost < previous[0]):
                    roots[other.tobytes()] = cost, formula

    if not roots:
        return None
    # Store only affected columns. Short, isolated exchanges avoid scanning
    # the whole sticker array for every alternative at every search step.
    ordered = sorted(roots.items(), key=lambda item: item[1][0])
    pullbacks = np.argsort(np.asarray([np.frombuffer(key, dtype=np.uint8) for key, _ in ordered]), axis=1)
    width = int(np.count_nonzero(pullbacks != identity, axis=1).max())
    destinations = np.broadcast_to(identity, (len(ordered), degree))
    active = np.argsort(pullbacks == destinations, axis=1, kind='stable')[:, :width]
    pulls = np.take_along_axis(pullbacks, active, axis=1)
    weights = np.fromiter((cost for _, (cost, _) in ordered), dtype=np.float64)
    words = tuple(word for _, (_, word) in ordered)
    return active, pulls, weights, words


def improve_leaves(state, goal, exchanges, guard, priorities, *, minimum=1, rounds=14):
    """Score useful exchanges against the observed stickers, including damage."""
    if exchanges is None:
        return ()
    destinations, pulls, costs, words = exchanges
    state = np.asarray(state).copy()
    expected = np.asarray(goal)[destinations]
    importance = np.asarray(priorities)[destinations]
    safe = np.all((importance > 0) | (destinations == pulls), axis=1)
    if not safe.any():
        return ()
    word = []
    for _ in range(rounds):
        guard()
        gain = np.sum(((state[pulls] == expected).astype(np.int16) -
                       (state[destinations] == expected)) * importance, axis=1)
        index = int(np.argmax(np.where(safe, gain / costs, -np.inf)))
        if gain[index] < minimum:
            break
        word.extend(words[index])
        state[destinations[index]] = state[pulls[index]]
    return tuple(word)
