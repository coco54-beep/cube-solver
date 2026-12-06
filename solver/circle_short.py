"""Short state-based reductions for the anchored and fixed-mask circles."""
from functools import lru_cache

from cube.circle_cube import Circle2Cube
from cube.polyhedral import Move, PolyhedralPuzzle
from solver.circle2_group import finish_word, normalize, solve_circle_group, table
from solver.polyhedral import inverse, inverse_word, simplify
from solver.polyhedral_cycle_symmetry import _slot_rotations, _turn_rotations
from solver.polyhedral_reduction import joined_length


@lru_cache(maxsize=2)
def _compiled(kind):
    record = table(kind)
    return tuple((pivot, tuple((int(slot), bytes(entry['permutation']),
                               inverse_word(tuple(Move(*m) for m in entry['word']), 4))
                              for slot, entry in row.items()))
                 for pivot, row in zip(record['base'], record['transversals']))


def _join_words(prefix, suffix):
    """Join two simplified circle words by repairing their touching turns."""
    left, right = len(prefix), 0
    while left and right < len(suffix) and prefix[left - 1].axis == suffix[right].axis:
        left -= 1
        move = suffix[right]
        right += 1
        amount = (prefix[left].amount + move.amount) % 4
        if amount:
            return prefix[:left] + (Move(move.axis, 0, amount),) + suffix[right:]
    return prefix[:left] + suffix[right:]


def _beam_word(cube, cancel, width, penalty):
    goal = bytes(sticker.face for sticker in cube.geometry.stickers)
    frontier = [(bytes(cube.colors), ())]
    for pivot, row in _compiled(cube.puzzle_kind):
        if cancel and cancel():
            raise InterruptedError()
        if len(row) == 1 and not row[0][2]:
            frontier = [(state, word) for state, word in frontier if state[pivot] == goal[pivot]]
            if frontier:
                continue
            return None
        following = {}
        for state, word in frontier:
            for source, gather, undo in row:
                if state[source] != goal[pivot]:
                    continue
                child = bytes(map(state.__getitem__, gather)) if undo else state
                cost = joined_length(word, undo, 4)
                if child not in following or cost < following[child][0]:
                    following[child] = (cost, word, undo)
        if not following:
            return None

        def rank(state):
            cost = following[state][0]
            if penalty:
                cost += penalty * sum(a != b for a, b in zip(state, goal))
            return cost

        frontier = []
        for state in sorted(following, key=rank)[:width]:
            _, prefix, suffix = following[state]
            frontier.append((state, _join_words(prefix, suffix)))
    return min((word for state, word in frontier if state == goal), key=len, default=None)


@lru_cache(maxsize=2)
def _frames(kind, order):
    cube = Circle2Cube() if order == 2 else PolyhedralPuzzle(kind, order)
    goal = tuple(sticker.face for sticker in cube.geometry.stickers)
    certified = {axes for axes, _ in _turn_rotations(kind, order)}
    frames = []
    for axes, _, slots in _slot_rotations(kind, order):
        if axes not in certified or (order == 2 and set(axes[:3]) != {0, 1, 2}):
            continue
        by_colour = {goal[i]: goal[int(j)] for i, j in enumerate(slots)}
        if any(by_colour[goal[i]] != goal[j] for i, j in enumerate(slots)):
            continue
        frames.append((inverse(axes), tuple(slots.tolist()), by_colour))
    return tuple(frames)


def _candidate_words(cube, cancel):
    anchored = cube.n == 2
    work, prefix = normalize(cube, cancel) if anchored else (cube, ())
    orientations = [(work, tuple(range(6)))]
    for back, slots, colours in _frames(cube.puzzle_kind, cube.n):
        entered = work.entered()
        for i, j in enumerate(slots):
            entered.colors[j] = colours[work.colors[i]]
        orientations.append((entered, back))
    words = {}
    for entered, back in orientations:
        for width, penalty in ((12, 0), (18, 4), (22, 13)):
            word = _beam_word(entered, cancel, width, penalty)
            if word is not None:
                candidate = simplify(prefix + tuple(Move(back[m.axis], m.layer, m.amount) for m in word), 4)
                words.setdefault(candidate, None)
    if anchored and (not words or min(map(len, words)) > 45):
        from solver.circle_cube import _atoms

        for move in _atoms(cube):
            if cancel and cancel():
                raise InterruptedError()
            probe = cube.entered()
            probe.apply_move(move)
            entered, preparation = normalize(probe, cancel)
            word = _beam_word(entered, cancel, 14, 4)
            if word is not None:
                words.setdefault(simplify((move,) + preparation + word, 4), None)
    return sorted(words, key=len)[:4]


def _anchor_children(state):
    from solver.circle_cube import _circle2_maps

    colours, anchor = state
    for move, gather, position in _circle2_maps(anchor):
        yield move, (bytes(map(colours.__getitem__, gather)), position)


@lru_cache(maxsize=1)
def _anchor_neighbours():
    target = Circle2Cube()
    goal = (bytes(target.colors), target.anchor)
    paths = {goal: ()}
    frontier = [goal]
    for _ in range(2):
        following = []
        for state in frontier:
            for move, child in _anchor_children(state):
                if child not in paths:
                    paths[child] = (move.inverse(4),) + paths[state]
                    following.append(child)
        frontier = following
    return paths


def _solve_anchor_close(cube, cancel):
    suffixes = _anchor_neighbours()
    start = bytes(cube.colors), cube.anchor
    frontier = {start: ()}
    visited = {start}
    best = suffixes.get(start)
    for depth in range(1, 4):
        if best is not None and len(best) <= depth:
            break
        following = {}
        for state, prefix in frontier.items():
            if cancel and cancel():
                raise InterruptedError()
            for move, child in _anchor_children(state):
                if child in visited:
                    continue
                visited.add(child)
                path = prefix + (move,)
                if depth < 3:
                    following[child] = path
                suffix = suffixes.get(child)
                if suffix is not None and (best is None or depth + len(suffix) < len(best)):
                    best = path + suffix
        frontier = following
    return best


def solve_short_group(cube, cancel, progress):
    from solver.polyhedral_shallow import solve_shallow
    from solver.solution_loops import shorten_polyhedral_word

    anchored = cube.n == 2
    close = _solve_anchor_close(cube, cancel) if anchored else solve_shallow(cube, cancel, seconds=.07)
    if close is not None:
        try:
            word = finish_word(cube, close, cancel)
        except ValueError:
            pass
        else:
            if progress:
                progress(1, 1)
            return word

    best = None
    for candidate in _candidate_words(cube, cancel):
        try:
            word = finish_word(cube, candidate, cancel)
        except ValueError:
            continue
        if not anchored:
            word = shorten_polyhedral_word(cube, word, cancel)
        if best is None or len(word) < len(best):
            best = word
    if best is None or len(best) > (90 if anchored else 650):
        original = solve_circle_group(cube, cancel)
        best = original if best is None else min(best, original, key=len)
    if progress:
        progress(1, 1)
    return best
