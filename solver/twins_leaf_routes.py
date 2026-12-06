"""Plan adjacent Twins leaf exchanges with shared setups and side effects."""
from copy import copy
from functools import lru_cache
from time import monotonic

import numpy as np

from cube.polyhedral import Move
from solver.polyhedral import inverse_word, simplify
from solver.polyhedral_reduction import _oriented_triples


@lru_cache(maxsize=5)
def _stage_exchanges(slots, free_slots):
    from cube.twins_pcubes_aligned import AlignedTwinsPCubes, expand
    from solver.edge_exchanges import prepared_exchanges

    geometry = AlignedTwinsPCubes().geometry
    leaves = tuple(sorted(piece[0] for piece in geometry.pieces if len(piece) == 1))
    dst, src, costs, words = prepared_exchanges(AlignedTwinsPCubes, expand, leaves)
    relevant = np.isin(dst, slots)
    active = dst != src
    eligible = np.any(relevant & active, axis=1) & np.all(np.isin(dst, free_slots) | ~active, axis=1)
    indices = np.flatnonzero(eligible)
    return dst[indices], src[indices], costs[indices], tuple(words[i] for i in indices), relevant[indices]


def joined_leaf_route(cube, orbit, transport, primitive, lead, free_slots, expand, guard):
    """Place the current leaves while favouring progress on later orbits."""
    geometry = cube.geometry
    slots = np.asarray([geometry.pieces[p][0] for p in orbit], dtype=np.intp)
    expected = np.asarray([s.face for s in geometry.stickers], dtype=np.uint8)
    state = np.asarray(cube.colors, dtype=np.uint8)
    goal = expected[slots]
    other = np.asarray(sorted(set(free_slots) - set(slots)), dtype=np.intp)
    local = {slot: i for i, slot in enumerate(slots)}
    triples = _oriented_triples(len(slots))
    a, b, c = triples.T
    prices = transport.distances[a * transport.size2 + b * transport.size + c]
    known = prices > 0
    pullbacks = {}
    paths = {}
    order = geometry.spec.turn_order
    dst, src, bulk_cost, bulk_words, in_orbit = _stage_exchanges(tuple(slots), tuple(sorted(free_slots)))
    bulk_goal = expected[dst]

    def pullback(move):
        if move not in pullbacks:
            pullbacks[move] = np.asarray(geometry.inverse_permutation(move), dtype=np.intp)
        return pullbacks[move]

    @lru_cache(maxsize=256)
    def action(word):
        permutation = np.arange(len(state), dtype=np.intp)
        for move in word:
            permutation = permutation[pullback(move)]
        return permutation

    def formula(points):
        if points not in paths:
            targets = tuple(orbit[i] for i in points)
            paths[points] = transport.conjugate(targets, primitive)
        return paths[points]

    suffix = ()
    while not np.array_equal(state[slots], goal):
        guard()
        leaves = state[slots]
        correct = leaves == goal
        gain = ((leaves[c] == goal[a]).astype(np.int8) + (leaves[a] == goal[b])
                + (leaves[b] == goal[c]) - correct[a] - correct[b] - correct[c])
        valid = np.flatnonzero((gain > 0) & known)
        if not len(valid):
            return None
        rank = prices[valid] / gain[valid]
        preferred = valid[np.argsort(rank, kind='stable')[:20]]
        tail = (lead[-6:] + suffix[-6:])[-6:]
        tail_cost = len(expand(tail))
        setups = []
        for length in range(1, min(3, len(tail)) + 1):
            setup = tail[-length:]
            inv = action(setup)
            places = tuple(local[inv[s]] for s in slots)
            setups.append((places, inverse_word(setup, order), setup))
        previous = np.count_nonzero(state[other] == expected[other])
        correct_count = np.count_nonzero(correct)
        best = None

        def offer(word):
            nonlocal best
            child = state[action(word)]
            placed = np.count_nonzero(child[slots] == goal) - correct_count
            if placed <= 0:
                return
            gain_later = np.count_nonzero(child[other] == expected[other]) - previous
            cost = len(expand(tail + word)) - tail_cost
            score = ((cost - 3.5 * gain_later) / placed, cost, -gain_later)
            if best is None or score < best[0]:
                best = score, word, child

        for index in preferred:
            points = tuple(int(i) for i in triples[index])
            options = [formula(points)]
            for places, undo, setup in setups:
                rotated = tuple(places[i] for i in points)
                options.append(simplify(undo + formula(rotated) + setup, order))
            for word in dict.fromkeys(options):
                offer(word)
        changed = (state[src] == bulk_goal).astype(np.int8) - (state[dst] == bulk_goal)
        bulk_gain = np.sum(changed * in_orbit, axis=1)
        next_gain = np.sum(changed, axis=1) - bulk_gain
        bulk_valid = np.flatnonzero(bulk_gain > 0)
        scores = (bulk_cost[bulk_valid] - 3.5 * next_gain[bulk_valid]) / bulk_gain[bulk_valid]
        for index in bulk_valid[np.argsort(scores, kind='stable')[:8]]:
            offer(bulk_words[index])
        if best is None:
            return None
        _, word, state = best
        suffix = simplify(suffix + word, order)
    return suffix


def shorten_physical_twins(cube, word, cancel, seconds):
    """Merge physical turns across pieces they leave untouched."""
    if seconds <= 0 or len(word) < 16:
        return word
    started = monotonic()
    deadline = started + min(seconds, 2.5)
    hard_deadline = started + seconds
    replay = copy(cube)

    def guard():
        if cancel and cancel():
            raise InterruptedError()
        if monotonic() >= deadline:
            raise TimeoutError('Twins playback shortening budget reached')

    def trace(start, turns):
        replay.frames = start
        frames = [start]
        masks = []
        for move in turns:
            replay.apply_move(move, guard)
            masks.append(sum(1 << i for i, (a, b) in enumerate(zip(frames[-1], replay.frames)) if a is not b))
            frames.append(replay.frames)
        return frames, masks

    def same_pose(left, right):
        return all(a is b or all(abs(x - y) < 1e-8 for row_a, row_b in zip(a, b)
                                for x, y in zip(row_a, row_b)) for a, b in zip(left, right))

    moves = list(word)
    try:
        frames, masks = trace(cube.frames, moves)
        index = 0
        while index < len(moves) - 1:
            guard()
            first = moves[index]
            affected = masks[index]
            merged = False
            for end in range(index + 1, min(len(moves), index + 10)):
                last = moves[end]
                if last.axis != first.axis or masks[end] != affected:
                    if masks[end] & affected:
                        break
                    continue
                amount = (first.amount + last.amount + 180.) % 360. - 180.
                if not cube.allowed_amount(first.axis, amount):
                    break
                merge = (Move(first.axis, 0, amount),) if abs(amount) > 1e-7 else ()
                middle = tuple(moves[index + 1:end])
                for proposal in dict.fromkeys((merge + middle, middle + merge)):
                    try:
                        states, changed = trace(frames[index], proposal)
                    except ValueError:
                        continue
                    if same_pose(states[-1], frames[end + 1]):
                        moves[index:end+1] = proposal
                        masks[index:end+1] = changed
                        frames[index+1:end+2] = states[1:]
                        merged = True
                        break
                break
            index = max(0, index - 9) if merged else index + 1
    except TimeoutError:
        pass
    if len(moves) >= len(word):
        return word
    replay = copy(cube)

    def check_cancel():
        if cancel and cancel():
            raise InterruptedError()
        if monotonic() >= hard_deadline:
            raise TimeoutError('Twins playback verification budget reached')

    try:
        for move in moves:
            replay.apply_move(move, check_cancel)
    except (TimeoutError, ValueError):
        return word
    return tuple(moves) if replay.is_solved() else word
