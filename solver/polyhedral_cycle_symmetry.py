"""Use rotated copies of certified three-cycles to reduce setup turns."""

from functools import lru_cache
from itertools import product

import numpy as np

from cube.polyhedral import Move, PolyhedralPuzzle, key
from solver.polyhedral import _body_frames, _transform, piece_orbits


@lru_cache(maxsize=3)
def _slot_rotations(kind, n):
    geometry = PolyhedralPuzzle(kind, n).geometry
    axes = {key(axis): i for i, axis in enumerate(geometry.spec.axes)}
    normals = {key(normal): i for i, normal in enumerate(geometry.spec.normals)}
    centres = np.asarray(geometry.centres)
    orbit_ids = np.empty(len(centres), dtype=np.intp)
    for index, pieces in enumerate(piece_orbits(kind, n)):
        # Every move fixes singleton orbits. A body rotation may interchange
        # those fixed pieces without affecting any turn's permutation.
        orbit_ids[list(pieces)] = index if len(pieces) > 1 else -1
    centre_ids = {key(point): i for i, point in enumerate(geometry.centres)}
    if len(centre_ids) != len(centres):
        return ()

    sticker_pieces = np.array([sticker.piece for sticker in geometry.stickers])
    sticker_faces = np.array([sticker.face for sticker in geometry.stickers])
    sticker_ids = np.full((len(centres), len(normals)), -1, dtype=np.intp)
    sticker_ids[sticker_pieces, sticker_faces] = np.arange(len(sticker_faces))
    rotations = []
    for frame in _body_frames(kind, n)[1:]:
        try:
            axis_map = tuple(axes[key(_transform(frame, axis))] for axis in geometry.spec.axes)
            face_map = np.array([normals[key(_transform(frame, normal))]
                                 for normal in geometry.spec.normals])
            # Convert to Python floats before using the geometry's round/key
            # convention, which must match the unrotated centre lookup.
            piece_map = np.array([centre_ids[key(point)]
                                  for point in (centres @ np.asarray(frame)).tolist()])
        except KeyError:
            continue
        if not np.array_equal(orbit_ids[piece_map], orbit_ids):
            continue
        slot_map = sticker_ids[piece_map[sticker_pieces], face_map[sticker_faces]]
        if np.any(slot_map < 0) or len(np.unique(slot_map)) != len(sticker_faces):
            continue
        slot_map.setflags(write=False)
        rotations.append((axis_map, tuple(piece_map.tolist()), slot_map))
    return tuple(rotations)


def rotated_cycles(cube, base, primitive, cancel=None):
    """Yield rotated formulas whose full permutation matches the rotated reference."""
    geometry = cube.geometry
    identity = np.arange(len(geometry.stickers), dtype=np.intp)
    turns = {}

    def action(word):
        permutation = identity
        for move in word:
            if move not in turns:
                turns[move] = np.asarray(geometry.permutation(move), dtype=np.intp)
            permutation = turns[move][permutation]
        return permutation

    original = action(primitive)
    seen = {min(base[i:] + base[:i] for i in range(3))}
    for axes, pieces, slots in _slot_rotations(cube.puzzle_kind, cube.n):
        if cancel and cancel():
            raise InterruptedError()
        target = tuple(pieces[piece] for piece in base)
        signature = min(target[i:] + target[:i] for i in range(3))
        if signature in seen:
            continue
        word = tuple(Move(axes[move.axis], move.layer, move.amount) for move in primitive)
        # Verify conjugacy on all stickers, including solved orbits and edge
        # orientation, before adding the rotated cycle to the setup search.
        try:
            matches = np.array_equal(action(word)[slots], slots[original])
        except (IndexError, ValueError):
            matches = False
        if matches:
            seen.add(signature)
            yield target, word


@lru_cache(maxsize=3)
def _turn_rotations(kind, n):
    """Certify rotation of each generator once, so it applies to any word."""
    cube = PolyhedralPuzzle(kind, n)
    geometry = cube.geometry
    moves = cube.moves()
    permutations = {move: np.asarray(geometry.permutation(move), dtype=np.intp)
                    for move in moves}
    return tuple((axes, pieces) for axes, pieces, slots in _slot_rotations(kind, n)
                 if all(np.array_equal(
                     permutations[Move(axes[move.axis], move.layer, move.amount)][slots],
                     slots[permutations[move]]) for move in moves))


@lru_cache(maxsize=1)
def _single_overlap_cycles(kind, n):
    """Index eight-turn commutators by the three pieces they move.

    Let A be a layer conjugated by one setup turn and B a second layer.
    When their supports meet only at p, A B A' B' cycles p, B'(p), A'(p).
    Count a piece as touched even if a turn only changes its orientation.
    """
    from solver.polyhedral_optimize import _atoms

    cube = PolyhedralPuzzle(kind, n)
    geometry = cube.geometry
    order = geometry.spec.turn_order
    orbit_of = {p: i for i, orbit in enumerate(piece_orbits(kind, n))
                if len(orbit) == 60 for p in orbit}
    permutations = {}
    powers = {}
    supports = {}
    for turn in _atoms(cube):
        action = geometry.permutation(turn)
        permutations[turn] = tuple(geometry.stickers[action[slots[0]]].piece
                                   for slots in geometry.pieces)
        layer = turn.axis, turn.layer
        powers.setdefault(layer, []).append(turn)
        if layer not in supports:
            supports[layer] = tuple(p for p, slots in enumerate(geometry.pieces)
                                    if any(action[s] != s for s in slots))
    masks = {layer: sum(1 << p for p in pieces) for layer, pieces in supports.items()}
    cycles = {}
    for setup, forward in permutations.items():
        backward = permutations[setup.inverse(order)]
        for first, pieces in supports.items():
            moved = sum(1 << forward[p] for p in pieces)
            for second, mask in masks.items():
                overlap = moved & mask
                if overlap.bit_count() != 1:
                    continue
                p = overlap.bit_length() - 1
                if p not in orbit_of:
                    continue
                roots = cycles.setdefault(orbit_of[p], {})
                for a in powers[first]:
                    x = forward[permutations[a][backward[p]]]
                    for b in powers[second]:
                        y = permutations[b][p]
                        if len({p, x, y}) != 3:
                            continue
                        # Transports adds inverse cycles automatically.
                        key = tuple(sorted((p, x, y)))
                        roots.setdefault(key, ((p, y, x), setup, a, b))
    return {index: tuple(roots.values()) for index, roots in cycles.items()}


def single_overlap_cycles(cube, index, cancel):
    """Expand only the current orbit's formulas, using the native turn order."""
    if cancel and cancel():
        raise InterruptedError()
    order = cube.geometry.spec.turn_order
    roots = _single_overlap_cycles(cube.puzzle_kind, cube.n).get(index, ())
    inverses = {}
    for i, (triple, setup, a, b) in enumerate(roots):
        if i % 256 == 0 and cancel and cancel():
            raise InterruptedError()
        for move in (setup, a, b):
            if move not in inverses:
                inverses[move] = move.inverse(order)
        # a and b are the inverse turns in the support calculation.
        undo = inverses[setup]
        yield triple, (undo, inverses[a], setup, inverses[b], undo, a, setup, b)


def cycle_variants(cube, orbit, primitive, protected, cancel=None, *, fixed_layers=()):
    """Find same-length cycle formulas that preserve every protected sticker."""
    geometry = cube.geometry
    order = geometry.spec.turn_order
    identity = np.arange(len(geometry.stickers))
    orbit_slots = np.asarray([s for piece in orbit for s in geometry.pieces[piece]])
    guard = np.asarray(protected, dtype=np.intp)
    layers = tuple(dict.fromkeys((move.axis, move.layer) for move in primitive))
    layer_index = {layer: i for i, layer in enumerate(layers)}
    # Vary at most three powers. Longer setups can keep their original turns.
    if len(set(layers).difference(fixed_layers)) > 3:
        return
    rotations = _turn_rotations(cube.puzzle_kind, cube.n)
    permutations = {}
    seen = set()

    def cycle_key(cycle):
        a, b, c = cycle
        return min(cycle, (b, c, a), (c, a, b))

    powers_by_axis = ((1,) if layer in fixed_layers else range(1, geometry.spec.order(layer[0]))
                      for layer in layers)
    for powers in product(*powers_by_axis):
        if cancel and cancel():
            raise InterruptedError()
        word = tuple(Move(m.axis, m.layer,
                          m.amount * powers[layer_index[m.axis, m.layer]] % order)
                     for m in primitive)
        for move in word:
            if move not in permutations:
                permutations[move] = np.asarray(geometry.permutation(move), dtype=np.intp)
        for offset in range(len(word)):
            shifted = word[offset:] + word[:offset]
            action = identity
            for move in shifted:
                action = permutations[move][action]
            if np.any(action[guard] != guard):
                continue
            moved = orbit_slots[action[orbit_slots] != orbit_slots]
            affected = {geometry.stickers[s].piece for s in moved}
            if len(affected) != 3:
                continue
            a = min(affected)
            b = geometry.stickers[action[geometry.pieces[a][0]]].piece
            c = geometry.stickers[action[geometry.pieces[b][0]]].piece
            if {a, b, c} != affected or geometry.stickers[action[geometry.pieces[c][0]]].piece != a:
                continue
            if np.any(action[action[action[moved]]] != moved):
                continue
            cycle = a, b, c
            signature = cycle_key(cycle)
            if signature in seen:
                continue
            seen.add(signature)
            yield cycle, shifted
            # Body rotations preserve the target orbit and all guarded orbits.
            for axes, pieces in rotations:
                target = tuple(pieces[p] for p in cycle)
                signature = cycle_key(target)
                if signature not in seen:
                    seen.add(signature)
                    yield target, tuple(Move(axes[m.axis], m.layer, m.amount) for m in shifted)
