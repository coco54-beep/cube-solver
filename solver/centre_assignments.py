"""Find even centre permutations that restore the same visible colours."""

from collections import defaultdict, deque
from itertools import combinations

from solver.nxn_orbits import parity


def _cycle_count(permutation):
    """Number of three-cycles needed by the usual even-permutation split."""
    seen = set()
    count = 0
    for start in range(len(permutation)):
        length, position = 0, start
        while position not in seen:
            seen.add(position)
            length += 1
            position = permutation[position]
        count += length // 2
    return count


def _exchange_ring(edges, preferred_length):
    colors = sorted({source for source, _ in edges})
    short = []
    for a, b in edges:
        if (b, a) in edges:
            short.append((a, b))
        short.extend((a, b, c) for c in colors if (b, c) in edges and (c, a) in edges)
    if short:
        return min(short, key=lambda ring: (len(ring) != preferred_length, ring))

    # Every colour has as many incoming as outgoing positions, so a search
    # from any remaining colour can return to its start.
    start = colors[0]
    queue = deque([(start,)])
    seen = {start}
    while queue:
        path = queue.popleft()
        last = path[-1]
        if (last, start) in edges:
            return path
        for target in colors:
            if target not in seen and (last, target) in edges:
                seen.add(target)
                queue.append(path + (target,))
    raise ValueError('Centre colours cannot balance their exchange rings')


def _make_even(permutation, by_color, cancel):
    inverse = [0] * len(permutation)
    for source, target in enumerate(permutation):
        inverse[target] = source
    best = None
    for slots in by_color.values():
        if cancel and cancel():
            raise InterruptedError()
        for a, b in combinations(slots, 2):
            x, y = inverse[a], inverse[b]
            permutation[x], permutation[y] = b, a
            score = (_cycle_count(permutation), (x == a) + (y == b))
            if best is None or score < best[0]:
                best = score, x, y
            permutation[x], permutation[y] = a, b
    if best is None:
        return False
    _, x, y = best
    permutation[x], permutation[y] = permutation[y], permutation[x]
    return True


def centre_assignments(goal, labelled, cancel=None):
    """Yield alternative centre labels using short closed exchanges of colours."""
    by_color = defaultdict(list)
    occupied = defaultdict(list)
    for position, (label, wanted) in enumerate(zip(labelled, goal)):
        by_color[wanted].append(position)
        actual = goal[label]
        if actual != wanted:
            occupied[actual, wanted].append(position)
    original = tuple(labelled)
    baseline = _cycle_count(original)
    seen = {original}
    for preferred_length in (2, 3):
        edges = {pair: list(positions) for pair, positions in occupied.items()}
        permutation = list(range(len(goal)))
        while edges:
            if cancel and cancel():
                raise InterruptedError()
            ring = _exchange_ring(edges, preferred_length)
            positions = []
            for pair in zip(ring, ring[1:] + ring[:1]):
                positions.append(edges[pair].pop())
                if not edges[pair]:
                    del edges[pair]
            for source, target in zip(positions, positions[-1:] + positions[:-1]):
                permutation[source] = target

        if parity(permutation) and not _make_even(permutation, by_color, cancel):
            continue
        candidate = tuple(permutation)
        if candidate not in seen and _cycle_count(candidate) <= baseline:
            seen.add(candidate)
            yield candidate
