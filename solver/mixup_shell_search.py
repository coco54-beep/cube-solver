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


def restore_shell(cube, cancel=None, *, seconds=4.):
    """Try bounded search from both shells, then verify the join by actual turns."""
    deadline = monotonic() + seconds
    model = geometry(cube.puzzle_kind)
    goal = model.describe(model.cube.frames)[1]
    if model.describe(cube.frames)[1] == goal:
        return (), cube
    if cancel and cancel():
        raise InterruptedError()
    homes, shapes, penalties, transitions, moves, keys = _tables(cube.puzzle_kind)
    frontier = [np.array([frames], dtype=np.uint8) for frames in (cube.frames, model.cube.frames)]
    missing = [~np.isin(shapes, shapes[homes, root[0]]) for root in reversed(frontier)]
    visited = [{int(keys[shapes[homes, root[0]]].sum()): ()} for root in frontier]
    paths = [[()], [()]]

    for level in range(10):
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
            if side == 0:
                tilt = penalties[homes, children].sum(axis=1)
                scores += tilt // 100 * 6 + tilt % 100
            for parent, action, child, signature, score in zip(parents, actions, children, signatures, scores):
                signature = int(signature)
                if signature in visited[side]:
                    continue
                path = paths[side][start + parent] + (action,)
                visited[side][signature] = path
                opposite = visited[other].get(signature)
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
                        if model.describe(repaired.frames)[1] == goal:
                            return word, repaired
                candidates.append((score, signature, child, path))
        if not candidates:
            return None
        kept = nsmallest(512, candidates, key=itemgetter(0, 1))
        frontier[side] = np.array([child for _, _, child, _ in kept])
        paths[side] = [path for _, _, _, path in kept]
    return None
