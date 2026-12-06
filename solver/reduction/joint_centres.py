"""Plan short 4×4 centre descents that also prepare wing pairs."""

from functools import lru_cache
from heapq import nsmallest
from operator import itemgetter

from cube.cube4 import Cube4
from solver.reduction import center_solver as centres
from solver.reduction.edge_pairing import SLOTS, WINGS


_WING_INDEX = {pos: index for index, pos in enumerate(WINGS)}
_PAIR_SLOTS = tuple((_WING_INDEX[a], _WING_INDEX[b]) for a, b in SLOTS.values())
_FIRST_WINGS, _SECOND_WINGS = (itemgetter(*indices) for indices in zip(*_PAIR_SLOTS))
_ENTRANCES = 18
_WING_BEAM = 68
_CENTRE_BEAM = 24
_CENTRE_SLACK = 4


@lru_cache(maxsize=1)
def _wing_turns():
    turns = []
    for move, side_permutation in zip(centres.SIDE_MOVE_LABELS, centres.SIDE_MOVES):
        work = Cube4.solved()
        work.apply_move(move)
        pull = itemgetter(*(_WING_INDEX[work.cubies[pos].home] for pos in WINGS))
        # The side table uses quarter turns only. A wide turn flips wing parity.
        turns.append((move, side_permutation, pull, move[0].islower()))
    return tuple(turns)


def _wing_cost(wings):
    """Price unpaired slots and the swaps needed to split their pairing cycles."""
    parents = list(range(len(_PAIR_SLOTS)))
    unpaired, merges = 0, 0
    for first, second in zip(_FIRST_WINGS(wings), _SECOND_WINGS(wings)):
        if first == second:
            continue
        unpaired += 1
        while parents[first] != first:
            first = parents[first]
        while parents[second] != second:
            second = parents[second]
        if first != second:
            parents[second] = first
            merges += 1
    return 2 * unpaired + 3 * merges


def centre_words(cube, wing_parity, cancel_event, *, limit=15):
    """Keep centre descents with promising wings, even a few turns longer."""
    def cancel():
        if cancel_event is not None and cancel_event.is_set():
            raise InterruptedError("Joint centre search cancelled")

    cancel()
    solver = centres.CenterSolver4()
    distances = {centres.IDENT_CODE: 0}

    def distance(code):
        return solver._side_distance(code, distances)

    try:
        solver._ensure_table()
        opening = centres.extract_joint(cube)
        entrances = {tuple(solver._descend_joint_seeded(opening, seed, cancel_event))
                     for seed in range(_ENTRANCES)}
        wing_colours = {tuple(sorted(cube.cubies[pos].stickers.values())) for pos in WINGS}
        if len(wing_colours) != len(_PAIR_SLOTS):
            return []
        identifiers = {colour: index for index, colour in enumerate(sorted(wing_colours))}
        frontier = {}
        for word in sorted(entrances):
            entered = cube.clone()
            entered.apply_moves(word)
            side = centres.extract_side_code(entered)
            if distance(side) is None:
                continue
            wings = tuple(identifiers[tuple(sorted(entered.cubies[pos].stickers.values()))]
                          for pos in WINGS)
            parity = sum(move[0].islower() for move in word) % 2
            frontier.setdefault((side, wings, parity), word)
        if not frontier:
            return []

        horizon = min(len(word) + distance(state[0]) for state, word in frontier.items()) + _CENTRE_SLACK
        finished = {}
        turns = _wing_turns()
        for _ in range(horizon - min(map(len, frontier.values())) + 1):
            cancel()
            children = {}
            for (side, wings, parity), word in frontier.items():
                if side == centres.IDENT_CODE:
                    if parity == wing_parity:
                        finished.setdefault(wings, word)
                    continue
                for move, permutation, pull, flip in turns:
                    next_side = centres._apply_side(side, permutation)
                    remaining = distance(next_side)
                    if remaining is None or len(word) + 1 + remaining > horizon:
                        continue
                    state = next_side, pull(wings), parity ^ flip
                    children.setdefault(state, word + (move,))
            if not children:
                break
            wing_costs = {state: _wing_cost(state[1]) for state in children}
            ranked = nsmallest(_WING_BEAM, children, key=lambda state: (
                len(children[state]) + distance(state[0]) + wing_costs[state], distance(state[0])))
            # Retain some routes close to the centre goal to avoid stalling
            # behind promising but unfinished wing arrangements.
            ranked.extend(nsmallest(_CENTRE_BEAM, children,
                                    key=lambda state: (distance(state[0]), wing_costs[state])))
            frontier = {state: children[state] for state in ranked}
        good = nsmallest(limit, finished, key=lambda wings: len(finished[wings]) + _wing_cost(wings))
        return [finished[wings] for wings in good]
    except centres.CenterSolveError:
        cancel()
        return []
    finally:
        solver.close()
