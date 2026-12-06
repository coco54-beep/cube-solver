"""Short labelled routes and guarded orbit finishes for the War Drum."""
from functools import lru_cache

from cube.polyhedral import Move, PolyhedralPuzzle
from solver.drum_prism import _record, finish_drum, solve_drum_prism
from solver.polyhedral import apply_word, identify, inverse, inverse_word, piece_orbits, simplify
from solver.polyhedral_cycle_symmetry import _slot_rotations, _turn_rotations
from solver.solution_loops import _replay_solved, shorten_polyhedral_word


_TARGETS = {2: 90, 3: 115, 4: 300, 5: 350}


@lru_cache(maxsize=2)
def _labelled_rows(n):
    cube = PolyhedralPuzzle('war_drum', n)
    geometry = cube.geometry
    order = geometry.spec.turn_order
    identity = bytes(range(len(geometry.stickers)))
    chains = []
    for records in _record(cube).get('full_chains', ()):
        rows = []
        for pivot, entries in records:
            row = {}
            for target, raw in entries.items():
                word = inverse_word(tuple(Move(*move) for move in raw), order)
                action = bytes(apply_word(geometry, word))
                row[int(target)] = bytes.maketrans(identity, action), word
            rows.append((pivot, row))
        chains.append(rows)
    return tuple(chains)


@lru_cache(maxsize=2)
def _frames(n):
    cube = PolyhedralPuzzle('war_drum', n)
    identity = tuple(range(len(cube.colors)))
    axes = tuple(range(len(cube.geometry.spec.axes)))
    certified = {axes for axes, _ in _turn_rotations('war_drum', n)}
    rotations = tuple((inverse(axes), tuple(slots.tolist()))
                      for axes, _, slots in _slot_rotations('war_drum', n) if axes in certified)
    return ((axes, identity),) + rotations


def _labelled_routes(cube, cancel):
    if cancel and cancel():
        raise InterruptedError()
    state = identify(cube)
    solved = bytes(range(len(state)))
    order = cube.geometry.spec.turn_order
    chains = _labelled_rows(cube.n)
    if not chains:
        return ()
    words = {}
    for back, slots in _frames(cube.n):
        if cancel and cancel():
            raise InterruptedError()
        oriented = list(solved)
        for home, position in enumerate(state):
            oriented[slots[home]] = slots[position]
        for backwards, permutation in ((False, oriented), (True, inverse(oriented))):
            for rows in chains:
                current = bytes(permutation)
                word = []
                for pivot, row in rows:
                    step = row.get(current[pivot])
                    if step is None:
                        break
                    action, suffix = step
                    current = current.translate(action)
                    word.extend(suffix)
                if current != solved:
                    continue
                candidate = simplify(word, order)
                if backwards:
                    candidate = inverse_word(candidate, order)
                candidate = tuple(Move(back[m.axis], m.layer, m.amount) for m in candidate)
                words.setdefault(candidate, None)
    return tuple(sorted(words, key=len)[:8])


@lru_cache(maxsize=2)
def _projection(n):
    """Certify that the outer turns act on these high-order pieces as on a lower drum."""
    low = PolyhedralPuzzle('war_drum', n - 2)
    high = PolyhedralPuzzle('war_drum', n)
    low_orbits = piece_orbits('war_drum', low.n)
    high_orbits = piece_orbits('war_drum', n)
    # The lower drum covers every core orbit and the expensive 12-piece
    # edge orbit. The high-order schedule begins with a separate inner cut.
    shared_orbits = (2, 8) if n == 4 else (2, 8, 10)

    def signature(geometry, slot):
        sticker = geometry.stickers[slot]
        colours = tuple(sorted(geometry.stickers[s].face for s in geometry.pieces[sticker.piece]))
        return sticker.face, colours

    high_slots = [s for i in shared_orbits for p in high_orbits[i] for s in high.geometry.pieces[p]]
    by_signature = {signature(high.geometry, s): s for s in high_slots}
    mapping = {s: by_signature.get(signature(low.geometry, s))
               for orbit in low_orbits if len(orbit) > 1 for p in orbit for s in low.geometry.pieces[p]}
    if set(mapping.values()) != set(high_slots) or len(mapping) != len(high_slots):
        raise ValueError('War Drum core pieces do not match across orders')
    for move in low.moves():
        low_action = low.geometry.permutation(move)
        high_action = high.geometry.permutation(move)
        if any(high_action[t] != mapping[low_action[s]] for s, t in mapping.items()):
            raise ValueError('War Drum core layer actions do not match across orders')
    return tuple(mapping.items())


def solve(cube, cancel=None, progress=None):
    if cancel and cancel():
        raise InterruptedError()
    if cube.is_solved():
        return ()
    best = None
    n = cube.n
    target = _TARGETS[n]
    if progress:
        progress(-1, 0)
    try:
        lower = cube
        if n >= 4:
            identify(cube)
            lower = PolyhedralPuzzle('war_drum', n - 2)
            for home, slot in _projection(n):
                lower.colors[home] = cube.colors[slot]
        record = _record(cube)
        transports = {}
        for index, prefix in enumerate(_labelled_routes(lower, cancel)):
            try:
                route = (prefix if n <= 3 else finish_drum(
                    cube, prefix, record, cancel, None, transports_cache=transports))
            except ValueError:
                continue
            route = shorten_polyhedral_word(cube, route, cancel)
            if (best is None or len(route) < len(best)) and _replay_solved(cube, route, cancel):
                best = route
            if n >= 4 and index >= 2 and best is not None and len(best) <= target:
                break
    except ValueError:
        # Retain the complete legacy reduction if an optional projection is unavailable.
        pass
    if best is None or len(best) > target:
        from solver.polyhedral_optimize import optimize_solution

        original = solve_drum_prism(cube, cancel)
        fallback = optimize_solution(cube, original, lambda work: solve_drum_prism(work, cancel),
                                     budget=1.5, cancel=cancel, cache_prefixes=True)
        fallback = shorten_polyhedral_word(cube, fallback, cancel)
        best = fallback if best is None else min(best, fallback, key=len)
    if progress:
        progress(1, 1)
    return best
