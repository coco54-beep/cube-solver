"""Shorten legal Mixup turns while retaining the stage boundaries."""

from functools import lru_cache
from itertools import groupby
from time import monotonic

from cube.articulated import frame_key, multiply, proper_poses
from cube.mixup import MixupSliceMove
from cube.polyhedral import Move
from solver.mixup_group import compact
from solver.mixup_reduction import geometry


@lru_cache(maxsize=2)
def band_symmetries(kind):
    model = geometry(kind)
    cube = model.cube
    axes = {}
    poses = {}
    for index in sorted(proper_poses('mixup')):
        frame = cube.orientations[index]
        mapped = tuple(next((j, 1 if value > 0 else -1) for j, value in enumerate(column)
                            if abs(value) > 1 - 1e-7) for column in frame)
        for source, (target, sign) in enumerate(mapped):
            cuts = model.cuts[source]
            reflected = cuts if sign > 0 else tuple(-value for value in reversed(cuts))
            target_cuts = model.cuts[target]
            if len(reflected) != len(target_cuts) or any(
                    abs(a - b) > 1e-7 for a, b in zip(reflected, target_cuts)):
                break
        else:
            axes[index] = mapped
            remapped = [cube._pose_index[frame_key(multiply(frame, old))]
                        for old in cube.orientations]
            poses[index] = bytes(remapped + list(range(len(remapped), 256)))

    compose = {(left, right): cube._pose_index[frame_key(multiply(
                  cube.orientations[left], cube.orientations[right]))]
               for left in axes for right in axes}
    return axes, poses, compose


def rotated_move(move, axes, cuts):
    axis, sign = axes[move.axis]
    layers = getattr(move, 'layers', ()) or (move.layer,)
    if sign < 0:
        layers = tuple(len(cuts[axis]) - layer for layer in reversed(layers))
    amount = sign * move.amount % 8
    if len(layers) > 1:
        return MixupSliceMove(axis, layers[0], amount, layers)
    return Move(axis, layers[0], amount)


def pack_parallel_turns(cube, stages, cancel=None):
    """Replace adjacent turns about one axis with fewer legal interval turns."""
    model = geometry(cube.puzzle_kind)
    state = tuple(cube.frames)
    features = model.state_features(state)
    stages_out = []

    def layer_turns(move):
        layers = getattr(move, 'layers', ()) or (move.layer,)
        return tuple(move.amount % 8 if layer in layers else 0
                     for layer in range(len(model.cuts[move.axis]) + 1))

    for stage in stages:
        shortened = []
        for axis, same_axis in groupby(compact(stage), key=lambda move: move.axis):
            if cancel and cancel():
                raise InterruptedError()
            block = tuple(same_axis)
            following = state, features
            for move in block:
                following = model.apply(*following, move)
                if following is None:
                    return stages
            replacement = block
            if len(block) > 1:
                net = tuple(sum(angles) % 8 for angles in zip(*map(layer_turns, block)))
                if not any(net) and following[0] == state:
                    replacement = ()
                else:
                    available = {}
                    for bit, (axis_id, _) in enumerate(model.ranges):
                        if axis_id != axis or not features.available >> bit & 1:
                            continue
                        for _, move in model._moves[bit]:
                            available[layer_turns(move)] = move
                    direct = available.get(net)
                    if direct is not None:
                        trial = model.apply(state, features, direct)
                        if trial is not None and trial[0] == following[0]:
                            replacement = (direct,)
                    if len(replacement) > 2:
                        for angles, first in available.items():
                            rest = tuple((target - current) % 8 for target, current in zip(net, angles))
                            second = available.get(rest)
                            if second is None:
                                continue
                            trial = model.apply(state, features, first)
                            if trial is not None:
                                trial = model.apply(*trial, second)
                                if trial is not None and trial[0] == following[0]:
                                    replacement = (first, second)
                                    break
            shortened.extend(replacement)
            state, features = following
        stages_out.append(compact(shortened))
    return tuple(stages_out)


def shorten_stages(cube, stages, cancel=None, seconds=2.):
    """Replace pose detours with up to two turns, allowing a change of grip.

    Every replacement reaches the recorded pose up to a rotation that
    preserves the cut planes. Keep each stage endpoint and apply the
    accumulated orientation to the turns that follow it.
    """
    word = tuple(move for stage in stages for move in stage)
    if not 32 <= len(word) <= 2400:
        return stages
    deadline = monotonic() + seconds

    def expired():
        if cancel and cancel():
            raise InterruptedError()
        return monotonic() >= deadline

    model = geometry(cube.puzzle_kind)
    axes, rotations, compose = band_symmetries(cube.puzzle_kind)
    state = tuple(cube.frames)
    poses = [bytes(state)]
    for move in word:
        if expired():
            return stages
        after = model.apply(state, model.state_features(state), move)
        if after is None:
            return stages
        state, _ = after
        poses.append(bytes(state))

    # Every legal turn also provides an inverse edge from its target pose.
    neighbors = []
    for state in poses:
        if expired():
            return stages
        neighbors.append({bytes(target): move for target, move in model.children(
            state, model.state_features(state), complete=True)})

    shortened = []
    start = 0
    orientation = 0
    for stage in stages:
        end = start + len(stage)
        costs = [0] * (end - start + 1)
        links = [None] * (end - start)
        suffix = {poses[end].translate(table): (end, rotation)
                  for rotation, table in rotations.items()}

        for index in range(end - 1, start - 1, -1):
            if expired():
                return stages
            stop, turns, rotation = index + 1, (word[index],), 0
            cost = 1 + costs[index + 1 - start]
            state = poses[index]
            repeated = suffix.get(state)
            if repeated is not None and costs[repeated[0] - start] < cost:
                stop, rotation = repeated
                turns, cost = (), costs[stop - start]
            direct = neighbors[index]
            for target, move in direct.items():
                hit = suffix.get(target)
                if hit is not None and 1 + costs[hit[0] - start] < cost:
                    stop, rotation = hit
                    turns, cost = (move,), 1 + costs[stop - start]
            for target in range(index + 3, min(end, index + 24) + 1):
                price = 2 + costs[target - start]
                if price >= cost:
                    continue
                back = neighbors[target]
                if direct.keys() & back.keys():
                    middle = next(pose for pose in direct if pose in back)
                    stop, rotation, cost = target, 0, price
                    turns = (direct[middle], back[middle].inverse(8))
            costs[index - start] = cost
            links[index - start] = stop, turns, rotation
            for rotation, table in rotations.items():
                rotated = state.translate(table)
                previous = suffix.get(rotated)
                if previous is None or cost < costs[previous[0] - start]:
                    suffix[rotated] = index, rotation

        index = start
        result = []
        while index < end:
            index, turns, rotation = links[index - start]
            if orientation:
                result.extend(rotated_move(move, axes[orientation], model.cuts) for move in turns)
            else:
                result.extend(turns)
            orientation = compose[orientation, rotation]
        shortened.append(compact(result))
        start = end
    return tuple(shortened)
