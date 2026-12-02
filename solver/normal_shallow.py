"""Short colour-state solutions for the ordinary 4×4 and 5×5."""

from functools import lru_cache
from operator import itemgetter
from threading import Lock

from cube.appearance import ROTATIONS, transform_frame
from cube.coordinates import FACE_AXIS_SIGN, FACE_NORMALS, coord_values, layer_values, pos_from_rc
from cube.cube4 import Cube4
from cube.cube5 import Cube5
from cube.ghost import band_token, inverse_move


_DEPTH = 3
_PATH_BITS = 6
_PATH_MASK = (1 << _PATH_BITS) - 1
_INDEX_LOCK = Lock()
_index = None


def _cancel(event):
    if event is not None and event.is_set():
        raise InterruptedError('Shallow solve cancelled')


@lru_cache(maxsize=2)
def _model(n):
    kind = Cube4 if n == 4 else Cube5
    faces = tuple(FACE_NORMALS)
    sites = tuple((pos_from_rc(n, face, row, col), FACE_NORMALS[face])
                  for face in faces for row in range(n) for col in range(n))
    marked = kind.solved()
    palette = {marked.cubies[pos_from_rc(n, face, 0, 0)].stickers[FACE_NORMALS[face]]: i
               for i, face in enumerate(faces)}
    goal = bytes(i for i in range(len(faces)) for _ in range(n * n))
    maximum = max(coord_values(n))
    corner_indices = tuple(i for i, (pos, _) in enumerate(sites) if all(abs(v) == maximum for v in pos))
    corner_index = {i: small for small, i in enumerate(corner_indices)}
    corner_projection = itemgetter(*corner_indices)
    for i, (position, normal) in enumerate(sites):
        marked.cubies[position].stickers[normal] = i

    groups = []
    for face, (axis, sign) in FACE_AXIS_SIGN.items():
        groups.append((axis, tuple(face + suffix for suffix in ('', '2', "'"))))
        groups.append((axis, tuple(face.lower() + suffix for suffix in ('', '2', "'"))))
        layer = layer_values(n, face, layers=2)[1]
        groups.append((axis, tuple(band_token(axis, (layer,), angle) for angle in (-90 * sign, 180, 90 * sign))))
    for axis in range(3):
        if n == 4:
            groups.append((axis, tuple(band_token(axis, coord_values(n)[1:-1], angle)
                                       for angle in (-90, 180, 90))))
        else:
            groups.append((axis, tuple('MES'[axis] + suffix for suffix in ('', '2', "'"))))

    turns, corner_turns = [], []
    for group, (axis, tokens) in enumerate(groups):
        for token in tokens:
            after = marked.clone()
            after.apply_move(token)
            source = tuple(after.cubies[pos].stickers[normal] for pos, normal in sites)
            turns.append((token, group, axis, itemgetter(*source)))
            if token[0] in FACE_AXIS_SIGN:
                # Each wide move has the same corner effect as an outer
                # move, and turning an inner layer leaves all corners fixed.
                projected = itemgetter(*(corner_index[source[i]] for i in corner_indices))
                corner_turns.append((token, group, axis, projected))
    assert len(turns) <= _PATH_MASK

    if n == 4:
        # Every legal ordered corner triple identifies one of the 24 colour
        # orientations. Use it to compare positions up to a whole-cube rotation.
        corner = (maximum,) * 3
        corner_sites = tuple(i for i, (pos, _) in enumerate(sites) if pos == corner)
        corner_colours = itemgetter(*corner_sites)
        colour_in_projection = itemgetter(*(corner_index[i] for i in corner_sites))
        face_at = {normal: i for i, normal in enumerate(FACE_NORMALS.values())}
        translations = {}
        for rotation in ROTATIONS:
            colour_map = [face_at[transform_frame(rotation, normal)] for normal in FACE_NORMALS.values()]
            key = tuple(colour_map[colour] for colour in corner_colours(goal))
            translations[key] = bytes.maketrans(bytes(colour_map), bytes(range(6)))

        def canonical(state):
            return state.translate(translations[corner_colours(state)])

        def canonical_corners(state):
            return state.translate(translations[colour_in_projection(state)])
    else:
        def canonical(state):
            return state
        canonical_corners = canonical

    corner_goal = bytes(corner_projection(goal))
    corner_endpoints = {canonical_corners(state) for depth in range(_DEPTH + 1)
                        for state, _ in _walk(corner_goal, corner_turns, depth, None)}

    def may_be_shallow(state, event):
        entered = bytes(corner_projection(state))
        return any(canonical_corners(position) in corner_endpoints for depth in range(_DEPTH + 1)
                   for position, _ in _walk(entered, corner_turns, depth, event))

    return sites, palette, goal, tuple(turns), canonical, may_be_shallow


def _walk(state, turns, depth, event, path=0, last_axis=-1, last_group=-1):
    if depth == 0:
        yield state, path
        return
    _cancel(event)
    for number, (_, group, axis, pullback) in enumerate(turns, 1):
        # The turns of a single axis commute. Order distinct layer groups
        # and simplify repeated groups to their already available net turn.
        if axis == last_axis and group <= last_group:
            continue
        yield from _walk(bytes(pullback(state)), turns, depth - 1, event,
                         path << _PATH_BITS | number, axis, group)


def _numbers(path):
    while path:
        yield (path & _PATH_MASK) - 1
        path >>= _PATH_BITS


def _state_for(path, start, turns):
    for number in reversed(tuple(_numbers(path))):
        start = bytes(turns[number][3](start))
    return start


def _goal_index(n, goal, turns, canonical, event):
    global _index
    while not _INDEX_LOCK.acquire(timeout=.05):
        _cancel(event)
    try:
        _cancel(event)
        if _index is not None and _index[0] == n:
            return _index[1]
        # Store fingerprints with compact move numbers. Keep actual collisions
        # in a separate bucket and compare exact states before accepting a match.
        _index = None
        entries = {}
        for depth in range(_DEPTH + 1):
            for state, path in _walk(goal, turns, depth, event):
                key = canonical(state)
                fingerprint = hash(key)
                bucket = entries.get(fingerprint)
                if bucket is None:
                    entries[fingerprint] = path
                    continue
                paths = bucket if isinstance(bucket, tuple) else (bucket,)
                if all(canonical(_state_for(saved, goal, turns)) != key for saved in paths):
                    entries[fingerprint] = (*paths, path)
        _cancel(event)
        _index = n, entries
        return entries
    finally:
        _INDEX_LOCK.release()


def solve_shallow(cube, event=None):
    """Return a replayed solution within six supported turns, or None."""
    _cancel(event)
    n = cube.n
    if n not in (4, 5):
        return None
    sites, palette, goal, turns, canonical, may_be_shallow = _model(n)
    try:
        if n == 5:
            maximum = max(coord_values(n))
            palette = {cube.cubies[tuple(maximum * v for v in normal)].stickers[normal]: i
                       for i, normal in enumerate(FACE_NORMALS.values())}
            if len(palette) != 6:
                return None
        entered = bytes(palette[cube.cubies[pos].stickers[normal]] for pos, normal in sites)
        if canonical(entered) == goal:
            return []
        if sorted(entered) != sorted(goal) or not may_be_shallow(entered, event):
            return None
    except KeyError:
        return None

    entries = _goal_index(n, goal, turns, canonical, event)
    best = None
    for depth in range(_DEPTH + 1):
        if best is not None and depth >= len(best):
            break
        for state, path in _walk(entered, turns, depth, event):
            try:
                key = canonical(state)
            except KeyError:
                continue
            bucket = entries.get(hash(key))
            if bucket is None:
                continue
            paths = bucket if isinstance(bucket, tuple) else (bucket,)
            for inverse in paths:
                numbers = tuple(_numbers(inverse))
                if best is not None and depth + len(numbers) >= len(best):
                    continue
                if canonical(_state_for(inverse, goal, turns)) != key:
                    continue
                prefix = [turns[i][0] for i in reversed(tuple(_numbers(path)))]
                moves = prefix + [inverse_move(turns[i][0]) for i in numbers]
                replay = cube.clone()
                replay.apply_moves(moves)
                if replay.is_solved():
                    best = moves
    _cancel(event)
    return best
