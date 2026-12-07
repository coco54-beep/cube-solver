"""Centre-only moves from gullicube's GPL-licensed fast6 classes."""

from functools import lru_cache
from pathlib import Path
import re

import numpy as np

from cube.appearance import ROTATIONS, transform_frame
from cube.coordinates import FACE_AXIS_SIGN, FACE_NORMALS, coord_values
from solver import nxn_orbits as orbit
from solver.nxn_center_batches import _centre_colours, _checked_preparation


_MOVE = re.compile(r"([23]?)([ULFRBD])([2']?)")
_DATA = Path(__file__).with_name('data') / 'gullicube_fast6.txt'
_AMOUNT = {'': 1, '2': 2, "'": 3}
_REFERENCE_COORDS = tuple(reversed(coord_values(6)))


@lru_cache(maxsize=1)
def _templates():
    positions = tuple(sorted(p for group in orbit.orbits(6, 1) for p in group))
    points = {p: i for i, p in enumerate(positions)}
    face_at = {normal: face for face, normal in FACE_NORMALS.items()}
    frames = tuple((frame, 1) for frame in ROTATIONS) + tuple(
        ((tuple(-value for value in frame[0]), *frame[1:]), -1) for frame in ROTATIONS
    )
    transforms = [({p: points[transform_frame(frame, p)] for p in positions},
                   {face: face_at[transform_frame(frame, normal)] for face, normal in FACE_NORMALS.items()}, hand)
                  for frame, hand in frames]
    distinct = {}
    for row in _DATA.read_text(encoding='ascii').splitlines():
        if not row or row.startswith('#'):
            continue
        length, *tokens, _ = row.split()
        if int(length) != len(tokens):
            raise ValueError('Invalid gullicube centre word')
        word = []
        for token in tokens:
            match = _MOVE.fullmatch(token)
            if match is None:
                raise ValueError('Invalid gullicube slice turn')
            depth, face, suffix = match.groups()
            coordinate = _REFERENCE_COORDS[int(depth or '1') - 1]
            word.append((face, FACE_AXIS_SIGN[face][1] * coordinate, _AMOUNT[suffix]))
        word = tuple(word)
        effect = orbit._effect(6, word)
        if not effect or any(source not in points or dest not in points or count != 1
                             for source, (dest, count) in effect.items()):
            raise ValueError('Gullicube word changes a non-centre piece')
        for point_map, faces, hand in transforms:
            action = [(point_map[dest], point_map[source]) for source, (dest, _) in effect.items()]
            rotated = tuple((faces[face], abs(layer), (hand * amount) % 4) for face, layer, amount in word)
            reverse = tuple((face, layer, 4 - amount) for face, layer, amount in reversed(rotated))
            for mapping, moves in ((action, rotated), ([(source, dest) for dest, source in action], reverse)):
                signature = tuple(sorted(mapping))
                known = distinct.get(signature)
                if known is None or len(moves) < len(known):
                    distinct[signature] = moves
    maximum = max(map(len, distinct))
    destinations = np.zeros((len(distinct), maximum), dtype=np.uint16)
    sources = np.zeros_like(destinations)
    for index, mapping in enumerate(distinct):
        destinations[index, :len(mapping)], sources[index, :len(mapping)] = zip(*mapping)
    words = tuple(distinct.values())
    # Lengths divide 120. Integer scores compare corrected stickers per turn.
    weights = np.asarray([120 // len(word) for word in words], dtype=np.int16)
    return positions, destinations, sources, words, weights


@lru_cache(maxsize=2)
def _layouts(n):
    reference, *_ = _templates()
    positions = tuple(sorted(p for group in orbit.orbits(n, 1) if len(group) == 24 for p in group))
    indexes = {p: index for index, p in enumerate(positions)}
    levels = [x for x in reversed(coord_values(n)) if x > 0]
    layouts = []
    for outer, inner in zip(levels[1:], levels[2:]):
        layer = dict(zip(_REFERENCE_COORDS[:3], (levels[0], outer, inner)))
        coordinates = layer | {-index: -value for index, value in layer.items()}
        mapped = np.asarray([indexes[tuple(coordinates[v] for v in p)] for p in reference], dtype=np.uint16)
        turns = {(face, depth, count): orbit.expand(((face, sign * layer[depth], count),), n, inner_turns=True)[0]
                 for face, (_, sign) in FACE_AXIS_SIGN.items() for depth in layer for count in (1, 2, 3)}
        layouts.append((mapped, turns))
    return positions, tuple(layouts)


def prepare_fast6_centres(cube, cancel, *, endgame_only=False):
    """Choose short words that improve several centre orbits at once."""
    from solver.solver_n import _compress

    cancel()
    if endgame_only:
        solved = orbit._solved(cube.n)
        unmatched = sum(cube.cubies[p].stickers != piece.stickers
                        for p, piece in solved.cubies.items() if len(piece.stickers) == 1)
        if unmatched > 24:
            return [], cube
    positions, layouts = _layouts(cube.n)
    if not layouts:
        return [], cube
    _, destinations, sources, words, weights = _templates()
    palette, goal, state = _centre_colours(cube, positions)
    targets = tuple(goal[mapped][destinations] for mapped, _ in layouts)
    scores = [0] * len(layouts)
    choices = [0] * len(layouts)
    changed = range(len(layouts))
    moves = []
    limit = len(positions) // 2
    for _ in range(limit):
        cancel()
        for index in changed:
            mapped, _ = layouts[index]
            local = state[mapped]
            target = targets[index]
            gain = (np.sum(local[sources] == target, axis=1, dtype=np.int16)
                    - np.sum(local[destinations] == target, axis=1, dtype=np.int16))
            ratings = gain * weights
            best = int(np.argmax(ratings))
            scores[index], choices[index] = ratings[best], best
        index = max(range(len(layouts)), key=scores.__getitem__)
        if scores[index] < 60:
            break
        mapped, turns = layouts[index]
        best = choices[index]
        affected = destinations[best] != sources[best]
        state[mapped[destinations[best, affected]]] = state[mapped[sources[best, affected]]]
        moves.extend(turns[move] for move in words[best])
        # Only neighbouring depth pairs share any centre positions.
        changed = range(max(0, index - 1), min(len(layouts), index + 2))
    return _checked_preparation(cube, _compress(moves, cube.n, inner_turns=True),
                                positions, palette, state, cancel)
