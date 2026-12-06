"""Use visible-equivalent core wing identities to shorten the extension solve."""
from cube.cuboid import IDENTITY, layout, multiply, transform, turn_frame
from solver.cuboid_routes import phase_word
from solver.polyhedral import simplify


def _equivalent_wings(cube):
    cells, _, _, _, geometry = layout(cube.puzzle_kind)
    by_point = {group[0]: i for i, group in enumerate(cells[:cube.core_count])}
    visible = [[] for _ in range(cube.core_count)]
    for sticker in geometry.stickers:
        if sticker.piece < cube.core_count:
            visible[sticker.piece].append(sticker.face)
    for first, faces in enumerate(visible):
        point = cells[first][0]
        if len(faces) != 1 or sum(abs(v) == d - 1 for v, d in zip(point, cube.core_dimensions)) != 2:
            continue
        turn = turn_frame(faces[0], 2)
        second = by_point.get(transform(turn, point))
        if second is not None and first < second and visible[second] == faces:
            yield first, second, turn


def _swap_frames(poses, pair):
    first, second, rotation = pair
    poses[first], poses[second] = multiply(poses[second], rotation), multiply(poses[first], rotation)


def _extension_target(cube, poses, cells):
    """Undo each free extension's current core attachment frame."""
    from solver.cuboid_extended import _extension_state

    attachment = {transform(frame, group[0]): tuple(zip(*frame))
                  for group, frame in zip(cells[:cube.core_count], poses)}
    root = [IDENTITY] * cube.core_count
    for group, frame in zip(cells[cube.core_count:], poses[cube.core_count:]):
        position = transform(frame, group[0])
        anchor = tuple(max(1 - size, min(size - 1, coordinate))
                       for coordinate, size in zip(position, cube.core_dimensions))
        root.append(multiply(attachment[anchor], frame))
    projected = cube.clone()
    projected.frames = tuple(root)
    projected._geometry_cache = None
    return _extension_state(projected)


def select_wing_frames(cube, cancel):
    cells = layout(cube.puzzle_kind)[0]
    initial = _extension_target(cube, cube.frames, cells)
    options = []
    touched = set()
    for pair in _equivalent_wings(cube):
        if cancel and cancel():
            raise InterruptedError()
        changed = list(cube.frames)
        _swap_frames(changed, pair)
        target = _extension_target(cube, changed, cells)
        delta = tuple((i, b) for i, (a, b) in enumerate(zip(initial, target)) if a != b)
        if not delta:
            continue
        support = {i for i, _ in delta}
        if touched & support:
            return cube.frames
        touched.update(support)
        options.append((pair, delta))
    best = None
    for mask in range(1 << len(options)):
        if cancel and cancel():
            raise InterruptedError()
        target = list(initial)
        for bit, (_, delta) in enumerate(options):
            if mask & (1 << bit):
                for position, value in delta:
                    target[position] = value
        word = phase_word(cube.puzzle_kind, tuple(target), cancel)
        if word is None:
            continue
        key = len(simplify(word, 4)), mask.bit_count(), mask
        if best is None or key < best:
            best = key
    selected = list(cube.frames)
    if best is not None:
        for bit, (pair, _) in enumerate(options):
            if best[2] & (1 << bit):
                _swap_frames(selected, pair)
    return tuple(selected)
