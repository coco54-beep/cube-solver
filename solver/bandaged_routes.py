"""Compare short routes using exact compact bandaged-piece placements."""
from functools import lru_cache

from cube.ghost import inverse_move
from solver.bandaged_state import model


@lru_cache(maxsize=6)
def _return_routes(kind):
    grid = model(kind)
    root = grid.encode(grid.base)
    words = {root: ()}
    frontier = [root]
    exact = kind == 'bicube'
    depth = 0
    while frontier and (exact or depth < 5):
        following = []
        for state in frontier:
            for child, index in grid.children(state):
                if child not in words:
                    words[child] = (inverse_move(grid.moves[index]), *words[state])
                    following.append(child)
        if len(words) >= 20000 and not exact:
            break
        frontier = following
        depth += 1
    return words


def short_state_route(cube, cancel):
    """Use the native solution shell before constructing a long full solution."""
    grid = model(cube.puzzle_kind)
    returns = _return_routes(cube.puzzle_kind)
    state = grid.encode(cube)
    direct = returns.get(state)
    if direct is not None or cube.puzzle_kind == 'bicube':
        return direct
    frontier = {state: ()}
    visited = {state}
    for _ in range(3):
        following = {}
        for state, word in frontier.items():
            if cancel and cancel():
                raise InterruptedError()
            for child, index in grid.children(state):
                prefix = (*word, grid.moves[index])
                if child in returns:
                    return prefix + returns[child]
                if child not in visited:
                    following[child] = prefix
                    visited.add(child)
        frontier = following
    return None


def shorten_grid_path(cube, word, cancel):
    """Replace detours by one or two legal turns between the same poses."""
    from cube.notation import parse_move_full
    from solver.cuboid_search import packed_turn

    if len(word) < 12:
        return tuple(word)
    grid = model(cube.puzzle_kind)
    index = {parse_move_full(token): i for i, token in enumerate(grid.moves)}
    try:
        actions = tuple(index[parse_move_full(token)] for token in word)
    except (KeyError, ValueError):
        return tuple(word)
    states = [grid.encode(cube)]
    for atom in actions:
        if not all(grid.masks[p][f] & (1 << atom) for p, f in enumerate(states[-1])):
            return tuple(word)
        states.append(packed_turn(states[-1], grid.actions[atom]))
    if not grid.solved(states[-1]):
        return tuple(word)

    cost_at_next = 0
    successors = [None] * len(word)
    suffixes = {}

    def store(state, cost, end, turns):
        previous = suffixes.get(state)
        if previous is None or cost < previous[0]:
            suffixes[state] = cost, end, turns

    undo = tuple(inverse_move(token) for token in grid.moves)
    for i in range(len(word), -1, -1):
        if cancel and cancel():
            raise InterruptedError()
        state = states[i]
        neighbors = tuple(grid.children(state))
        if i < len(word):
            best = (cost_at_next + 1, i + 1, (word[i],))
            candidate = suffixes.get(state)
            if candidate is not None and candidate[0] < best[0]:
                best = candidate
            for child, action in neighbors:
                candidate = suffixes.get(child)
                if candidate is not None and candidate[0] + 1 < best[0]:
                    cost, end, turns = candidate
                    best = (cost + 1, end, (grid.moves[action], *turns))
            cost_at_next, end, turns = best
            successors[i] = (end, turns)
        store(state, cost_at_next, i, ())
        for child, action in neighbors:
            store(child, cost_at_next + 1, i, (undo[action],))
    result = []
    cursor = 0
    while cursor < len(word):
        cursor, turns = successors[cursor]
        result.extend(turns)
    return tuple(result)
