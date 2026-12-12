"""Find short, legal repairs to a Mixup puzzle's cubic shell."""

from functools import lru_cache
from heapq import nsmallest
from operator import itemgetter
from time import monotonic

import numpy as np

from solver.mixup_group import compact
from solver.mixup_reduction import geometry


_INVALID = 255


@lru_cache(maxsize=2)
def _tables(kind):
    model = geometry(kind)
    pose_count = len(model.cube.orientations)
    homes = np.arange(len(model.cube.solids))
    features = np.asarray([
        [model.feature(home, pose) for pose in range(pose_count)] for home in homes
    ], dtype=np.int64)
    shapes, penalties, allowed, selected = features.transpose(2, 0, 1)
    choices = [(cut, move) for cut, group in enumerate(model._moves) for _, move in group]
    moves = tuple(move for _, move in choices)
    transitions = np.empty((len(homes), pose_count, len(moves)), dtype=np.uint8)
    poses = np.arange(pose_count, dtype=np.uint8)
    for action, (cut, move) in enumerate(choices):
        ordinary, corners = model.turn_tables(move.axis, move.amount)
        targets = np.asarray([list(corners if corner else ordinary) for corner in model._corners],
                             dtype=np.uint8)
        flag = 1 << cut
        transitions[:, :, action] = np.where(
            allowed & flag, np.where(selected & flag, targets, poses), _INVALID,
        )
    keys = np.random.default_rng(62).bit_generator.random_raw(int(shapes.max()) + 1)
    return homes, shapes, penalties, transitions, moves, keys


@lru_cache(maxsize=2)
def _coloured_pieces(kind):
    """Distinguish edge flips while allowing identical split pieces to swap."""
    model = geometry(kind)
    _, shapes, _, _, _, _ = _tables(kind)
    labels = np.empty_like(shapes)
    identities = {}
    for home, solid in enumerate(model.cube.solids):
        colours = tuple(c for _, c in solid.faces if c >= 0)
        for pose, shape in enumerate(shapes[home]):
            # Two different face normals determine the entire piece frame.
            # Single-colour panels need only the outline and anchor in shape.
            key = shape, colours, pose if len(colours) > 1 else None
            labels[home, pose] = identities.setdefault(key, len(identities))
    return labels, np.random.default_rng(63).bit_generator.random_raw(len(identities))


def restore_shell(cube, cancel=None, *, seconds=4.):
    """Try bounded search from both shells, then verify the join by actual turns."""
    deadline = monotonic() + seconds
    model = geometry(cube.puzzle_kind)
    goal = model.describe(model.cube.frames)[1]
    if model.describe(cube.frames)[1] == goal:
        return (), cube
    if cancel and cancel():
        raise InterruptedError()
    return _meet(cube, cancel, deadline, goal)


def solve_close(cube, cancel=None, *, seconds=1.4):
    """Search for a verified shortcut which restores both shape and colours."""
    if cancel and cancel():
        raise InterruptedError()
    if cube.is_solved():
        return ()
    result = _meet(cube, cancel, monotonic() + seconds, shell_goal=None)
    return result[0] if result is not None else None


def _piece_distances(missing, transitions):
    """Rank poses by turns to a compatible target, ignoring other pieces."""
    homes, poses = missing.shape
    # A forbidden turn cannot improve the distance. Treat it as a self-loop.
    targets = np.where(transitions == _INVALID,
                       np.arange(poses, dtype=np.uint8)[None, :, None], transitions)
    rows = np.arange(homes)[:, None, None]
    distances = np.where(missing, 8, 0).astype(np.uint8)
    for depth in range(1, 8):
        reached = (distances[rows, targets] == depth - 1).any(axis=2)
        changed = reached & (distances == 8)
        if not changed.any():
            break
        distances[changed] = depth
    return distances


def _meet(cube, cancel, deadline, shell_goal):
    model = geometry(cube.puzzle_kind)
    homes, shapes, penalties, transitions, moves, keys = _tables(cube.puzzle_kind)
    coloured = shell_goal is None
    if coloured:
        shapes, keys = _coloured_pieces(cube.puzzle_kind)
    frontier = [np.array([frames], dtype=np.uint8) for frames in (cube.frames, model.cube.frames)]
    missing = [~np.isin(shapes, shapes[homes, root[0]]) for root in reversed(frontier)]
    if coloured:
        missing = [_piece_distances(mask, transitions) for mask in missing]
    visited = [{int(keys[shapes[homes, root[0]]].sum()): b''} for root in frontier]
    paths = [[b''], [b'']]
    steps = [bytes([index]) for index in range(len(moves))]
    levels = 10
    width = 2400 if coloured else 512

    for level in range(levels):
        side = level % 2
        other = 1 - side
        candidates = []
        for start in range(0, len(frontier[side]), 24):
            if cancel and cancel():
                raise InterruptedError()
            if monotonic() >= deadline:
                return None
            states = frontier[side][start:start + 24]
            images = transitions[homes, states]
            parents, actions = np.nonzero(np.all(images != _INVALID, axis=1))
            children = images[parents, :, actions]
            signatures = keys[shapes[homes, children]].sum(axis=1)
            scores = missing[side][homes, children].sum(axis=1)
            if side == 0 and not coloured:
                tilt = penalties[homes, children].sum(axis=1)
                scores += tilt // 100 * 6 + tilt % 100
            for parent, action, child, signature, score in zip(
                    parents.tolist(), actions.tolist(), children, signatures.tolist(), scores.tolist()):
                if signature in visited[side]:
                    continue
                opposite = visited[other].get(signature)
                if level == levels - 1 and opposite is None:
                    continue
                path = paths[side][start + parent] + steps[action]
                visited[side][signature] = path
                if opposite is not None:
                    forward, backward = (opposite, path) if side else (path, opposite)
                    word = tuple(moves[i] for i in forward)
                    word += tuple(moves[i].inverse(8) for i in reversed(backward))
                    word = compact(word)
                    try:
                        repaired = cube.clone().apply_moves(word)
                    except ValueError:
                        pass
                    else:
                        matched = (repaired.is_solved() if coloured else
                                   model.describe(repaired.frames)[1] == shell_goal)
                        if matched:
                            return word, repaired
                candidates.append((score, signature, child, path))
            if len(candidates) > 4 * width:
                candidates = nsmallest(width, candidates, key=itemgetter(0, 1))
        if not candidates:
            return None
        kept = nsmallest(width, candidates, key=itemgetter(0, 1))
        frontier[side] = np.array([child for _, _, child, _ in kept])
        paths[side] = [path for _, _, _, path in kept]
    return None
