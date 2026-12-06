"""Short numbered-ring cycles with the Time Machine's corners fixed."""
from functools import lru_cache
from itertools import product

import numpy as np

from cube.polyhedral import Move, PolyhedralPuzzle
from solver.nxn_orbits import parity
from solver.polyhedral import simplify
from solver.polyhedral_reduction import Transports, costed_cycle_word, orbit_word, placing_cycle_word


@lru_cache(maxsize=1)
def short_cycles():
    """Certify commutators of opposite face turns and dial-conjugated turns."""
    geometry = PolyhedralPuzzle('time_machine', 2).geometry
    slots = np.arange(len(geometry.stickers))
    faces = tuple(Move(axis, 0, amount) for axis in range(6) for amount in (3, 6, 9))
    rings = tuple(Move(axis, 0, amount) for axis in range(6, 12) for amount in range(1, 12))
    panels = np.asarray([geometry.permutation(move) for move in faces])
    dials = np.asarray([geometry.permutation(move) for move in rings])
    undials = np.argsort(dials, axis=1)
    roots = {}
    for i, left in enumerate(faces):
        a = panels[i]
        undo_a = np.argsort(a)
        for j, right in enumerate(faces):
            if right.axis != (left.axis + 3) % 6:
                continue
            b = panels[j]
            conjugates = np.take_along_axis(undials, b[dials], axis=1)
            undo_conjugates = np.argsort(conjugates, axis=1)
            effects = np.take_along_axis(undo_conjugates, undo_a[conjugates[:, a]], axis=1)
            matches = np.flatnonzero((np.count_nonzero(effects != slots, axis=1) == 3)
                                     & np.all(effects[:, :24] == slots[:24], axis=1))
            for k in matches:
                action = effects[k]
                first = int(np.flatnonzero(action != slots)[0])
                second, third = action[first], action[action[first]]
                if len({first, second, third}) != 3 or action[third] != first:
                    continue
                dial = rings[k]
                undo_dial = dial.inverse(12)
                word = (left, dial, right, undo_dial, left.inverse(12), dial, right.inverse(12), undo_dial)
                base = tuple(geometry.stickers[s].piece for s in (first, second, third))
                roots.setdefault(base, word)
    return tuple(roots.items())


def _ring_preparation(cube, cancel):
    """Align as many numbers as possible with single dial turns."""
    work = cube.entered()
    prefix = []

    def gain(turn):
        first = 24 + 12 * (turn.axis - 6)
        action = work.geometry.inverse_permutation(turn)
        return sum((work.colors[action[s]] == s - 24) - (work.colors[s] == s - 24)
                   for s in range(first, first + 12))

    for ring in range(6):
        if cancel and cancel():
            raise InterruptedError()
        move = max((Move(6 + ring, 0, amount) for amount in range(12)), key=gain)
        if move.amount:
            work.apply_move(move)
            prefix.append(move)
    if parity(work.colors[24:]):
        move = max((Move(6 + ring, 0, amount) for ring, amount in product(range(6), range(1, 12, 2))),
                   key=gain)
        work.apply_move(move)
        prefix.append(move)
    return work, tuple(prefix)


def finish_time_machine(cube, prefix, cancel):
    roots = short_cycles()
    if not roots:
        raise ValueError('No short numbered-ring formula matches this model')
    orbit = tuple(range(8, 80))
    base, primitive = roots[0]
    transport = Transports(cube, orbit, base, cancel, both_directions=True,
                           primitive=primitive, cycle_roots=roots[1:])
    prepared, setup = _ring_preparation(cube, cancel)
    best = None
    for work, lead in ((cube, prefix), (prepared, prefix + setup)):
        destination = work.colors[24:]
        tail = orbit_word(transport, orbit, destination, primitive, lead, alternatives=False)
        tail = costed_cycle_word(transport, orbit, destination, primitive, tail, lead, budget=.23)
        tail = placing_cycle_word(transport, orbit, destination, primitive, tail, lead)
        candidate = simplify(lead + tail, 12)
        if best is None or len(candidate) < len(best):
            best = candidate
    return best
