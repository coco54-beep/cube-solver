"""Short routes for the extension layers after the three-layer core is solved."""
from dataclasses import dataclass
from functools import lru_cache
import json
from pathlib import Path
import zlib

from cube.polyhedral import Move
from solver.cuboid_extensions import expand, extension_mechanism
from solver.nxn_orbits import parity
from solver.polyhedral import compose, inverse, inverse_word, simplify


def cycle_key(a, b, c):
    if a < b and a < c:
        return a, b, c
    if b < c:
        return b, c, a
    return c, a, b


@dataclass(frozen=True)
class Orbit:
    representatives: tuple
    panel_owners: tuple
    turns: dict

    def project(self, state):
        return tuple(self.panel_owners[state[p]] for p in self.representatives)


@lru_cache(maxsize=2)
def _routes(kind):
    adapter, panels, _, _ = extension_mechanism(kind)
    path = Path(__file__).with_name('data') / f'{kind}_extension_cycles.bin'
    try:
        payload = path.read_bytes()
        if payload[:4] != b'LC01':
            return ()
        data = json.loads(zlib.decompress(payload[4:]))
    except (FileNotFoundError, ValueError, zlib.error):
        return ()
    if data.get('fingerprint') != adapter.fingerprint:
        return ()
    orbits = []
    for phase, records in zip(adapter.phase_points, data['cycles'], strict=True):
        first = {}
        for panel in phase:
            first.setdefault(panels[panel][0], panel)
        pieces = {piece: i for i, piece in enumerate(first)}
        owners = tuple(pieces.get(piece, -1) for piece, _ in panels)
        turns = {(a, b, c): tuple(Move(*move) for move in word) for a, b, c, word in records}
        orbits.append(Orbit(tuple(first.values()), owners, turns))
    return tuple(orbits)


def _productive_turns(perm):
    """Every returned turn removes one from the remaining three-cycle count."""
    pending = {i for i, v in enumerate(perm) if i != v}
    even = []
    while pending:
        start = min(pending)
        cycle = [start]
        p = perm[start]
        while p != start:
            cycle.append(p)
            p = perm[p]
        pending.difference_update(cycle)
        if len(cycle) >= 3:
            for a in cycle:
                yield cycle_key(a, perm[a], perm[perm[a]])
        if len(cycle) % 2 == 0:
            for other in even:
                for a in cycle:
                    for b in other:
                        yield cycle_key(a, perm[a], b)
                        yield cycle_key(b, perm[b], a)
            even.append(cycle)


def _route(orbit, state, cancel):
    target = tuple(range(len(state)))
    beam = {inverse(state): (0, ())}
    while target not in beam:
        if cancel and cancel():
            raise InterruptedError()
        following = {}
        for remaining, (cost, path) in beam.items():
            for turn in set(_productive_turns(remaining)):
                a, b, c = turn
                next_perm = list(remaining)
                next_perm[a], next_perm[b], next_perm[c] = remaining[c], remaining[a], remaining[b]
                next_perm = tuple(next_perm)
                total = cost + len(orbit.turns[turn])
                if next_perm not in following or total < following[next_perm][0]:
                    following[next_perm] = total, path + (turn,)
        if not following:
            raise ValueError('cuboid.identity_unreachable')
        beam = dict(sorted(following.items(), key=lambda option: option[1])[:4])
    return tuple(move for turn in beam[target][1] for move in orbit.turns[turn])


@lru_cache(maxsize=2)
def _preparatory_turns(kind):
    adapter = extension_mechanism(kind)[0]
    orbits = _routes(kind)
    shortest = {}
    for action in adapter.moves():
        for amount in range(1, adapter.orders[action.axis]):
            move = Move(action.axis, 0, amount)
            word = simplify(expand(kind, (move,)), 4)
            if len(word) > 19:
                continue
            perm = adapter.geometry.permutation(move)
            effect = tuple(orbit.project(perm) for orbit in orbits)
            if effect not in shortest or len(word) < len(shortest[effect]):
                shortest[effect] = word
    return tuple(shortest.items())


def _three_cycle_count(perm):
    # A three-cycle can increase the number of odd-length cycles by at most two.
    seen = set()
    odd_cycles = 0
    for i in range(len(perm)):
        length = 0
        while i not in seen:
            seen.add(i)
            i = perm[i]
            length += 1
        odd_cycles += length % 2
    return (len(perm) - odd_cycles) // 2


def _preparations(kind, state, orbits, cancel):
    """Use short joint turns to reduce both orbits before separating them."""
    weights = tuple(min(map(len, orbit.turns.values())) for orbit in orbits)
    bank = _preparatory_turns(kind)

    @lru_cache(maxsize=4096)
    def score(perm):
        return _three_cycle_count(perm)

    def rank(perms):
        return sum(weight * score(perm) for weight, perm in zip(weights, perms))

    def displaced(perms):
        return sum(i != p for perm in perms for i, p in enumerate(perm))

    start = rank(state)
    beam = [(start, displaced(state), (), state)]
    found = {}
    seen = {state: 0}
    for _ in range(6):
        if cancel and cancel():
            raise InterruptedError()
        following = {}
        for estimate, _, prefix, perms in beam:
            for effect, word in bank:
                altered = tuple(compose(perm, action) for perm, action in zip(perms, effect))
                cost = len(prefix) + len(word)
                if cost >= seen.get(altered, float('inf')):
                    continue
                predicted = rank(altered) + cost
                if predicted >= estimate:
                    continue
                seen[altered] = cost
                next_prefix = prefix + word
                candidate = predicted, displaced(altered), next_prefix, altered
                following[altered] = candidate
                if not parity(altered[0]):
                    found[altered] = candidate
        if not following:
            break
        beam = sorted(following.values(), key=lambda item: item[:2])[:4]
    return [(prefix, perms) for _, _, prefix, perms in
            sorted(found.values(), key=lambda item: item[:2])[:3]]


def extension_words(kind, state, cancel):
    orbits = _routes(kind)
    if not orbits:
        return
    adapter = extension_mechanism(kind)[0]

    def projected(state):
        return tuple(orbit.project(state) for orbit in orbits)

    start = projected(state)
    signs = tuple(map(parity, start))
    if all(signs):
        preparations = []
        for action, word in zip(adapter.moves(), adapter.words):
            if len(word) != 1:
                continue
            for amount in (1, adapter.orders[action.axis] - 1):
                turn = Move(action.axis, 0, amount)
                altered = projected(compose(state, adapter.geometry.permutation(turn)))
                if not any(map(parity, altered)):
                    fixed = sum(i == j for perm in altered for i, j in enumerate(perm))
                    prefix = word if amount == 1 else inverse_word(word, 4)
                    preparations.append((-fixed, prefix, altered))
        preparations.sort(key=lambda item: item[0])
    elif any(signs):
        return
    else:
        preparations = [(0, (), start)]
    for index, (_, prefix, perms) in enumerate(preparations[:4]):
        words = tuple(_route(orbit, perm, cancel) for orbit, perm in zip(orbits, perms))
        yield simplify(prefix + words[0] + words[1], 4)
        yield simplify(prefix + words[1] + words[0], 4)
        if index == 0:
            # Solving the inverse residual gives another independent route.
            backwards = tuple(_route(orbit, inverse(perm), cancel)
                              for orbit, perm in zip(orbits, perms))
            yield simplify(prefix + inverse_word(backwards[1] + backwards[0], 4), 4)
    if sum(map(_three_cycle_count, start)) >= 2:
        for prefix, perms in _preparations(kind, start, orbits, cancel):
            words = tuple(_route(orbit, perm, cancel) for orbit, perm in zip(orbits, perms))
            yield simplify(prefix + words[0] + words[1], 4)
            yield simplify(prefix + words[1] + words[0], 4)
