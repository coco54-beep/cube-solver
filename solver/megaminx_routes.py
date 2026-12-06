"""Search alternate Megaminx stage words across grips and solve directions."""
from functools import lru_cache
from heapq import nsmallest
from itertools import cycle
from random import Random
from time import monotonic

from cube.polyhedral import Move, geometry, key, mean
from solver.polyhedral import _body_frames, _transform, identify, inverse, minx_chain, simplify
from solver.polyhedral_optimize import _verify, optimize_solution

TARGET_LENGTH = 88
TURN_FACES = tuple(turn // 5 for turn in range(60))


def _translation(permutation):
    return bytes(permutation) + bytes(range(len(permutation), 256))


@lru_cache(maxsize=1)
def _routes(geometry):
    slots = {key(mean(sticker.polygon)): i for i, sticker in enumerate(geometry.stickers)}
    faces = {key(normal): i for i, normal in enumerate(geometry.spec.axes)}
    positions = tuple(mean(sticker.polygon) for sticker in geometry.stickers)
    routes = []
    for frame in _body_frames('megaminx', 3):
        destinations = tuple(slots[key(_transform(frame, position))] for position in positions)
        face_map = tuple(faces[key(_transform(frame, axis))] for axis in geometry.spec.axes)
        routes.append((inverse(destinations), _translation(destinations), inverse(face_map)))
    return tuple(routes)


@lru_cache(maxsize=1)
def _byte_chain():
    return tuple((base, {bytes(signature): (_translation(permutation), word)
                         for signature, (permutation, word) in table.items()})
                 for base, table in minx_chain())


def _orient(state, frame, reverse):
    pullback, translate, _ = frame
    oriented = bytes(state[i] for i in pullback).translate(translate)
    return bytes(inverse(oriented)) if reverse else oriented


def _restore_grip(word, frame, reverse):
    _, _, undo = frame
    if reverse:
        word = tuple(move.inverse(5) for move in reversed(word))
    return tuple(Move(undo[move.axis], move.layer, move.amount) for move in word)


def _greedy(state, chain):
    word = []
    for base, table in chain:
        action, moves = table[bytes(state[i] for i in base)]
        if moves:
            state = state.translate(action)
            word.extend(moves)
    return simplify(word, 5)


def _shortest(state, routes, chain, deadline, cancel, best=None, *, ranked=None):
    for frame, reverse in routes:
        if cancel and cancel():
            raise InterruptedError()
        if best is not None and monotonic() >= deadline:
            break
        oriented = _orient(state, frame, reverse)
        word = _greedy(oriented, chain)
        if ranked is not None:
            ranked.append((len(word), oriented, frame, reverse))
        if best is None or len(word) < len(best):
            best = _restore_grip(word, frame, reverse)
    return best


def _join_turns(prefix, suffix):
    """Megaminx face turns packed as axis * 5 + amount."""
    result = bytearray(prefix)
    for turn in suffix:
        axis = turn // 5
        if result and result[-1] // 5 == axis:
            amount = (result.pop() + turn) % 5
            if amount:
                result.append(5 * axis + amount)
        else:
            result.append(turn)
    return bytes(result)


@lru_cache(maxsize=1)
def _commuting_faces():
    model = geometry('megaminx', 3)
    supports = [{i for i, target in enumerate(model.permutation(Move(face, 0, 1))) if i != target}
                for face in range(12)]
    return tuple(sum(1 << face for face, other in enumerate(supports) if support.isdisjoint(other))
                 for support in supports)


def _join_commuting(prefix, suffix):
    """Merge equal face turns across disjoint sticker supports."""
    commuting = _commuting_faces()
    result = bytearray(prefix)
    for turn in suffix:
        face = TURN_FACES[turn]
        at = len(result) - 1
        while at >= 0 and commuting[face] & (1 << TURN_FACES[result[at]]):
            at -= 1
        if at >= 0 and TURN_FACES[result[at]] == face:
            amount = (result[at] + turn) % 5
            if amount:
                result[at] = 5 * face + amount
            else:
                del result[at]
        else:
            result.append(turn)
    return bytes(result)


def _encode(moves):
    return bytes(5 * move.axis + move.amount for move in moves)


def _invert_turns(turns):
    return bytes(5 * TURN_FACES[turn] + (-turn) % 5 for turn in reversed(turns))


@lru_cache(maxsize=2)
def _alternative_chain(commuting=False):
    """Compose short representatives that preserve all earlier pieces.

    A product from the current subgroup and one of its next subgroups still
    fixes the earlier pieces. Keep different actions that solve the same
    current piece and can therefore lead to different remaining states.
    """
    chain = _byte_chain()
    sticker_count = len(geometry('megaminx', 3).stickers)
    actions = []
    join = _join_commuting if commuting else _join_turns
    for _, table in chain:
        representatives = {}
        for action, word in table.values():
            turns = _encode(word)
            pullback = bytes(inverse(action))
            variants = ((action, pullback, turns),)
            if commuting:
                variants += ((pullback, action, _invert_turns(turns)),)
            for action, pullback, turns in variants:
                if action not in representatives or len(turns) < len(representatives[action][1]):
                    representatives[action] = pullback, turns
        actions.append([(action, pullback, turns)
                        for action, (pullback, turns) in representatives.items()])
    result = []
    for level, (base, table) in enumerate(chain):
        by_signature = {
            signature: {action: _encode(word)}
            for signature, (action, word) in table.items()
        }
        extra = 3 if commuting else 2
        max_turns = max(len(word) for _, word in table.values()) + extra
        nearby = sorted((item for group in actions[level:level + 3] for item in group if item[2]),
                        key=lambda item: len(item[2]))[:90 if commuting else 70]

        def record(signature, permutation, word):
            paths = by_signature.get(signature)
            if paths is not None:
                previous = paths.get(permutation)
                if previous is None or len(word) < len(previous):
                    paths[permutation] = word

        if commuting:
            for action, pullback, word in actions[level]:
                record(bytes(pullback[i] for i in base), action, word)
        for entry in actions[level]:
            word = entry[2]
            if not word:
                continue
            for partner in nearby:
                if len(word) + len(partner[2]) > max_turns + extra:
                    break
                for first, second in ((entry, partner), (partner, entry)):
                    action, undo_first, prefix = first
                    other, undo_second, suffix = second
                    turns = join(prefix, suffix)
                    if len(turns) > max_turns:
                        continue
                    signature = bytes(undo_first[undo_second[i]] for i in base)
                    record(signature, action.translate(other), turns)
        # Every transversal in this chain is distinguished by the destination
        # of the first sticker of its base. Check that before using it as
        # the lookup key. The entry solver has already sifted the full state.
        lookup = [None] * sticker_count
        for signature, paths in by_signature.items():
            if lookup[signature[0]] is not None:
                raise ValueError('Ambiguous Megaminx stage probe')
            lookup[signature[0]] = tuple(nsmallest(10, paths.items(), key=lambda item: len(item[1])))
        first = tuple(options[0] if options is not None else None for options in lookup)
        result.append((base[0], tuple(lookup), first))
    return tuple(result)


def _beam_sift(state, chain, width, lookahead, deadline, cancel, *, commuting=False,
               preview=False, cost_weight=None):
    join = _join_commuting if commuting else _join_turns
    weight = cost_weight if cost_weight is not None else (2 if commuting else 1)
    # An action changes each tracked destination independently. Keep only
    # the probes used by this chain instead of copying all 132 stickers.
    tracked = bytes(state[pivot] for pivot, _, _ in chain)
    beam = {tracked: b''}
    for level, (_, table, _) in enumerate(chain):
        if cancel and cancel():
            raise InterruptedError()
        if monotonic() >= deadline:
            return None
        candidates = {}
        for current, prefix in beam.items():
            for action, suffix in table[current[level]]:
                child = current.translate(action)
                word = join(prefix, suffix)
                previous = candidates.get(child)
                if previous is None or len(word) < len(previous):
                    candidates[child] = word
        if len(candidates) <= width:
            beam = candidates
            continue

        following = tuple((index, chain[index][2])
                          for index in range(level + 1, min(level + 1 + lookahead, len(chain))))

        def forecast(residual, stages):
            estimate = 0
            for index, future_table in stages:
                action, tail = future_table[residual[index]]
                estimate += len(tail)
                residual = residual.translate(action)
            return estimate

        def rank(item):
            residual, word = item
            return weight * len(word) + forecast(residual, following), len(word)

        if preview and following:
            # Compare several ways of handling the very next piece before
            # discarding a promising candidate on a single greedy estimate.
            next_stage = level + 1
            routes = chain[next_stage][1]
            later = following[1:]

            def preview_rank(item):
                residual, word = item
                ending = word[-6:]
                cost = min(len(join(ending, tail)) - len(ending) + forecast(residual.translate(action), later)
                           for action, tail in routes[residual[next_stage]][:3])
                return weight * len(word) + cost, len(word)

            shortlist = nsmallest(2 * width, candidates.items(), key=rank)
            beam = dict(nsmallest(width, shortlist, key=preview_rank))
        else:
            beam = dict(nsmallest(width, candidates.items(), key=rank))
    return min(beam.values(), key=len)


def _decode_turns(word):
    return tuple(Move(TURN_FACES[turn], 0, turn % 5) for turn in word)


def _native_word(word, frame, reverse):
    return _restore_grip(_decode_turns(word), frame, reverse)


@lru_cache(maxsize=1)
def _turn_actions(model):
    return {5 * face + amount: _translation(model.permutation(Move(face, 0, amount)))
            for face in range(12) for amount in range(1, 5)}


def _short_completions(residual, grips, chain, alternatives, deadline, cancel, width, limit=None):
    routes = [(frame, reverse) for frame in grips for reverse in (False, True)]
    ranked = []
    _shortest(residual, routes, chain, deadline, cancel, ranked=ranked)
    for estimate, oriented, frame, reverse in nsmallest(3, ranked, key=lambda item: item[0]):
        if limit is not None and estimate > limit:
            break
        # The solved leading pieces can stay fixed during this restart.
        level = next((i for i, (pivot, _, _) in enumerate(alternatives)
                      if oriented[pivot] != pivot), len(alternatives))
        suffix = _beam_sift(oriented, alternatives[level:], width, 5, deadline, cancel, commuting=True)
        if suffix is None:
            break
        yield _encode(_native_word(suffix, frame, reverse))


def _shorten_from_ends(cube, state, solution, chain, alternatives, deadline, cancel):
    """Re-solve partial permutations at either end of a verified solution."""
    forward = bytes(state)
    backward = bytes(inverse(forward))
    grips = _routes(cube.geometry)
    actions = _turn_actions(cube.geometry)
    turns = tuple(actions)
    rng = Random(forward)
    best = _encode(solution)
    best_word = solution
    snapshots = None
    attempt = 0
    while len(best) > TARGET_LENGTH and monotonic() < deadline:
        if cancel and cancel():
            raise InterruptedError()
        attempt += 1
        if snapshots is None:
            snapshots = []
            for initial, word in ((forward, best), (backward, _invert_turns(best))):
                states = [initial]
                for move in word:
                    states.append(states[-1].translate(actions[move]))
                snapshots.append((word, states))
        side = attempt % 2
        word, states = snapshots[side]
        cut = rng.randrange(len(word) // 3, len(word) - 5)
        residual = states[cut]
        setup = b''
        if attempt % 4 == 0:
            move = rng.choice(turns)
            setup = bytes((move,))
            residual = residual.translate(actions[move])

        for suffix in _short_completions(residual, rng.sample(grips, 6), chain, alternatives,
                                         deadline, cancel, width=10):
            candidate = _join_commuting(word[:cut], setup + suffix)
            if len(candidate) < len(best):
                if side:
                    candidate = _invert_turns(candidate)
                native = _decode_turns(candidate)
                if _verify(cube, native):
                    best, best_word, snapshots = candidate, native, None
                    break
    return best_word


def _shorten_intervals(cube, solution, chain, alternatives, deadline, cancel):
    """Solve a subword's inverse permutation to replace its exact effect."""
    word = _encode(solution)
    identity = bytes(range(len(cube.colors)))
    actions = _turn_actions(cube.geometry)
    grips = _routes(cube.geometry)
    rng = Random(word)
    best = solution
    while len(word) > TARGET_LENGTH and monotonic() < deadline:
        if cancel and cancel():
            raise InterruptedError()
        span = rng.choice((8, 9, 10, 11, 12, 13, 14, 16, 18, 20, 23, 26, 29, 36))
        start = rng.randrange(len(word) - span)
        end = start + span
        effect = identity
        for turn in word[start:end]:
            effect = effect.translate(actions[turn])
        residual = bytes(inverse(effect))
        for replacement in _short_completions(residual, rng.sample(grips, 5), chain, alternatives,
                                              deadline, cancel, width=8, limit=span + 12):
            candidate = _join_commuting(_join_commuting(word[:start], replacement), word[end:])
            if len(candidate) < len(word):
                native = _decode_turns(candidate)
                if _verify(cube, native):
                    word, best = candidate, native
                    break
    return best


def finish_tail(cube, word, cancel=None, progress=None, *, budget=None):
    """Try a fixed number of full routes only on the remaining long solutions."""
    limit = 102
    if len(word) <= limit:
        return word
    if progress:
        progress(-1, -1)
    deadline = float('inf') if budget is None else monotonic() + max(0., budget)
    state = identify(cube)
    orientations = [(frame, reverse) for frame in _routes(cube.geometry) for reverse in (False, True)]
    ranked = []
    _shortest(state, orientations, _byte_chain(), deadline, cancel, ranked=ranked)
    ranked.sort(key=lambda route: route[0])
    chain = _alternative_chain(True)
    best = word
    # Balance actual prefix length with the estimated finish, then broaden
    # the frontier or try less promising grips if that ranking stalls.
    for width, lookahead, weight, preview, start, end in (
            (32, 9, 1, True, 0, 24),
            (90, 10, 2, False, 0, 24),
            (48, 8, 1, True, 24, 56)):
        for _, oriented, frame, reverse in ranked[start:end]:
            route = _beam_sift(oriented, chain, width, lookahead, deadline, cancel,
                               commuting=True, preview=preview, cost_weight=weight)
            if route is None:
                return best
            if len(route) >= len(best):
                continue
            candidate = _native_word(route, frame, reverse)
            if _verify(cube, candidate):
                best = candidate
                if len(best) <= limit:
                    return best
    return best


@lru_cache(maxsize=1)
def _antipodal_map(model):
    """Match opposite stickers and certify the reflected face-turn actions."""
    positions = [mean(sticker.polygon) for sticker in model.stickers]
    stickers = {key(point): index for index, point in enumerate(positions)}
    axes = {key(axis): index for index, axis in enumerate(model.spec.axes)}
    try:
        slots = tuple(stickers[key(tuple(-v for v in point))] for point in positions)
        opposite = tuple(axes[key(tuple(-v for v in axis))] for axis in model.spec.axes)
    except KeyError:
        return None
    if any(slots[other] != index for index, other in enumerate(slots)):
        return None
    for face, reflected in enumerate(opposite):
        turn = model.permutation(Move(face, 0, 1))
        mirror = model.permutation(Move(reflected, 0, 4))
        if any(slots[target] != mirror[slots[source]] for source, target in enumerate(turn)):
            return None
    return slots, opposite


def finish_reflected(cube, word, cancel=None, progress=None):
    """Try the reflected state in other grips and retain a verified shorter word."""
    if len(word) < 99:
        return word
    symmetry = _antipodal_map(cube.geometry)
    if symmetry is None:
        return word
    if progress:
        progress(-1, -1)
    slots, opposite = symmetry
    entered = identify(cube)
    state = bytes(slots[entered[index]] for index in slots)
    deadline = monotonic() + 1.05
    orientations = [(frame, reverse) for frame in _routes(cube.geometry) for reverse in (False, True)]
    ranked = []
    direct = _shortest(state, orientations, _byte_chain(), deadline, cancel, ranked=ranked)
    best = word

    def consider(moves):
        nonlocal best
        if len(moves) < len(best):
            candidate = tuple(Move(opposite[m.axis], m.layer, 5 - m.amount) for m in moves)
            if _verify(cube, candidate):
                best = candidate

    consider(direct)
    chain = _alternative_chain(True)
    for _, oriented, frame, reverse in nsmallest(30, ranked, key=lambda entry: entry[0]):
        route = _beam_sift(oriented, chain, 27, 8, deadline, cancel, commuting=True, preview=True)
        if route is None:
            break
        consider(_native_word(route, frame, reverse))
    return best


def improve(cube, state, solution, budget, cancel=None, progress=None):
    deadline = monotonic() + budget
    chain = _byte_chain()
    routes = [(frame, reverse) for frame in _routes(cube.geometry) for reverse in (False, True)]
    ranked = []
    best = _shortest(state, routes, chain, deadline, cancel, tuple(solution), ranked=ranked)
    if best != solution and not _verify(cube, best):
        best = tuple(solution)

    if len(best) > TARGET_LENGTH and deadline - monotonic() > .45:
        if progress:
            progress(-1, -1)
        ranked.sort(key=lambda route: route[0])
        search_until = deadline - min(1.2, .2 * max(0., deadline - monotonic()))
        def explore(profiles):
            nonlocal best
            for commuting, width, lookahead, route_count, preview, threshold in profiles:
                if len(best) <= TARGET_LENGTH or search_until - monotonic() <= .25:
                    break
                if len(best) <= threshold:
                    continue
                alternatives = _alternative_chain(commuting)
                for _, oriented, frame, reverse in ranked[:route_count]:
                    if len(best) <= threshold or monotonic() >= search_until:
                        break
                    word = _beam_sift(oriented, alternatives, width, lookahead, search_until,
                                      cancel, commuting=commuting, preview=preview)
                    if word is not None and len(word) < len(best):
                        candidate = _native_word(word, frame, reverse)
                        if _verify(cube, candidate):
                            best = candidate

        explore((
            (True, 16, 6, 24, False, TARGET_LENGTH),
            (True, 24, 7, 32, False, TARGET_LENGTH),
            (True, 36, 8, 24, False, TARGET_LENGTH),
            (False, 36, 8, 24, False, 100),
        ))
        # Reserve time for short restarts when the route is within two turns
        # of the 102-turn goal.
        if len(best) > 104:
            explore((
                (True, 48, 10, 35, False, 100),
                (True, 28, 8, 36, True, 102),
            ))
        alternatives = _alternative_chain(True)
        remaining = max(0., deadline - monotonic())
        interval_time = min(.35, .25 * remaining) if len(best) <= 102 else 0.
        best = _shorten_from_ends(cube, state, best, chain, alternatives,
                                  deadline - interval_time, cancel)
        return _shorten_intervals(cube, best, chain, alternatives, deadline, cancel)
    # Reuse the same bounded suffix search, but vary the face order and the
    # direction for each restart. Cycling the routes keeps the work bounded
    # without needing subprocesses or platform-specific parallelism.
    identity = routes[0]
    Random(bytes(state)).shuffle(routes)
    rotated = cycle(routes)

    def resolve(work):
        choices = [identity] + [next(rotated) for _ in range(40)]
        return _shortest(identify(work), choices, chain, deadline, cancel)

    remaining = deadline - monotonic()
    if remaining > 0:
        best = optimize_solution(cube, best, resolve, budget=remaining, target=TARGET_LENGTH,
                                 cancel=cancel, progress=progress, cache_prefixes=True)
    return best
