"""Colour-aware centre planning for ordinary higher order cubes."""
from collections import OrderedDict
from functools import lru_cache
from heapq import heappop, heappush
from itertools import chain, combinations, islice, product
from threading import Lock

from cube.coordinates import get_d_maxc, FACE_NORMALS, FACE_AXIS_SIGN, coord_values
from solver import nxn_orbits as orbit


_ROUTES = OrderedDict()
_ROUTE_TREES = OrderedDict()
_CACHE_LOCK = Lock()


def _cycle_key(triple):
    a, b, c = triple
    return min((a, b, c), (b, c, a), (c, a, b))


def _routes(n, positions, base, start, cancel, *, inner_turns=False):
    """Shortest setup by visible slice cost, using either cycle direction.

    Cyclic rotations of three markers describe the same operation. Weights
    reflect the player moves used to execute each layer turn.
    """
    cancel()
    key = n, positions, tuple(base), start, inner_turns
    with _CACHE_LOCK:
        cached = _ROUTES.get(key)
        if cached is not None:
            _ROUTES.move_to_end(key)
            return cached
    gen = orbit.generators(n, positions)
    maps = orbit._conjug_maps(n, positions)
    _, m = get_d_maxc(n)
    weights = tuple(1 if abs(coordinate) == m or
                    (inner_turns and orbit.can_turn_inner(n, coordinate)) else 2
                    for _, coordinate, _ in gen)
    # Re-label a proven formula along all 24 cube orientations. This changes
    # the formula's axes directly and requires no physical cube rotations.
    indexes = {p: i for i, p in enumerate(positions)}
    faces = {normal: face for face, normal in FACE_NORMALS.items()}
    bases = []
    seeds = {}
    for rot in orbit.rotations():
        rotated = []
        for face, coordinate, count in base:
            axis = FACE_AXIS_SIGN[face][0]
            point = [0, 0, 0]
            point[axis] = coordinate
            new_face = faces[rot(FACE_NORMALS[face])]
            new_axis = FACE_AXIS_SIGN[new_face][0]
            rotated.append((new_face, rot(tuple(point))[new_axis], count))
        triple = tuple(indexes[rot(positions[i])] for i in start)
        for atoms, trip in ((rotated, triple),
                            (orbit.inverse(rotated), (triple[0], triple[2], triple[1]))):
            state = _cycle_key(trip)
            cost = len(orbit.expand(atoms, n, inner_turns=inner_turns))
            if state not in seeds or cost < seeds[state][0]:
                seeds[state] = cost, len(bases)
                bases.append(atoms)
    distances, parents, roots = _route_tree(maps, weights, tuple(seeds.items()), cancel)
    table = gen, distances, parents, roots, bases
    with _CACHE_LOCK:
        _ROUTES[key] = table
        if len(_ROUTES) > 8:
            _ROUTES.popitem(last=False)
    return table


def _route_tree(maps, weights, seeds, cancel):
    """Share completed search trees between identically indexed slice orbits."""
    key = maps, weights, seeds
    with _CACHE_LOCK:
        cached = _ROUTE_TREES.get(key)
        if cached is not None:
            _ROUTE_TREES.move_to_end(key)
            return cached
    distances, parents, roots, queue = {}, {}, {}, []
    for state, (cost, root) in seeds:
        distances[state] = cost
        parents[state] = None
        roots[state] = root
        heappush(queue, (cost, state))
    visits = 0
    while queue:
        cost, state = heappop(queue)
        if cost != distances[state]:
            continue
        visits += 1
        if visits % 128 == 0:
            cancel()
        for i, mapping in enumerate(maps):
            nxt = _cycle_key(tuple(mapping[j] for j in state))
            new_cost = cost + 2*weights[i]
            if new_cost < distances.get(nxt, float('inf')):
                distances[nxt] = new_cost
                parents[nxt] = state, i
                roots[nxt] = roots[state]
                heappush(queue, (new_cost, nxt))
    table = distances, parents, roots
    with _CACHE_LOCK:
        _ROUTE_TREES[key] = table
        if len(_ROUTE_TREES) > 12:
            _ROUTE_TREES.popitem(last=False)
    return table


def _algorithm(table, target):
    gen, _, parents, roots, bases = table
    setup, cur = [], target
    while parents[cur] is not None:
        cur, i = parents[cur]
        setup.append(gen[i])
    setup.reverse()
    primitive = bases[roots[target]]
    return orbit.inverse(setup) + primitive + setup


def wing_atoms(n, positions, base, start, targets, cancel, *, inner_turns=False):
    """Shorten each wing cycle without changing its piece permutation."""
    table = _routes(n, positions, base, start, cancel, inner_turns=inner_turns)
    legacy = orbit.conjugates(n, positions, base, start, targets, cancel)
    from solver.solver_n import _compress
    for target, original in zip(targets, legacy):
        cancel()
        candidate = _algorithm(table, _cycle_key(target))
        def cost(atoms):
            return len(_compress(orbit.expand(atoms, n, inner_turns=inner_turns), n,
                                 inner_turns=inner_turns))
        yield candidate if cost(candidate) < cost(original) else original


@lru_cache(maxsize=4)
def _wing_commutators(n, positions, *, shared_setup=False, conjugate_setups=False):
    """Commutators that move several wings while fixing the entire 3×3 core."""
    maximum = get_d_maxc(n)[1]
    if n > 5:
        # A 24-wing orbit has two outer coordinates and one inner offset.
        # Axis rotations only permute these signed coordinates, so all such
        # orbits share the 5×5 permutation table.
        offset, = {abs(value) for pos in positions for value in pos if 0 < abs(value) < maximum}
        inner, outer = coord_values(5)[-2:]
        template = {-maximum: -outer, -offset: -inner, offset: inner, maximum: outer}
        canonical = tuple(tuple(template[value] for value in point) for point in positions)
        maps, words, costs = _wing_commutators(5, canonical, shared_setup=shared_setup,
                                              conjugate_setups=conjugate_setups)
        layer = {value: original for original, value in template.items()}
        translated = tuple(tuple((face, layer[coord], count) for face, coord, count in word)
                           for word in words)
        return maps, translated, costs
    gen = orbit.generators(n, positions)
    outer = tuple(atom for atom in gen if abs(atom[1]) == maximum)
    inside = tuple(atom for atom in gen if orbit.can_turn_inner(n, atom[1]))
    two_turn_setups = [(a, b) for a, b in product(outer, repeat=2)
                       if FACE_AXIS_SIGN[a[0]][0] != FACE_AXIS_SIGN[b[0]][0]]
    setups = [(a,) for a in outer] + two_turn_setups
    if conjugate_setups:
        setups.extend((a, b, *orbit.inverse((a,))) for a, b in two_turn_setups)
    slices = [(atom,) for atom in inside]
    if shared_setup:
        # Two parallel inner slices use the same outer setup and its undo.
        slices.extend((a, b) for a, b in product(inside, repeat=2) if a[0] == b[0] and a[1] < b[1])
    return _commutator_table(n, positions, product(slices, setups))


def _commutator_table(n, positions, pairs):
    import numpy as np

    gen = orbit.generators(n, positions)
    pulls = {atom: np.argsort(mapping)
             for atom, mapping in zip(gen, orbit._conjug_maps(n, positions))}
    identity = np.arange(len(positions), dtype=np.intp)
    catalogue = {}
    for a, setup in pairs:
        word = (*a, *setup, *orbit.inverse(a), *orbit.inverse(setup))
        perm = identity
        for atom in word:
            perm = perm[pulls[atom]]
        if np.count_nonzero(perm != identity) < 3:
            continue
        key = tuple(perm)
        if key not in catalogue or len(word) < len(catalogue[key]):
            catalogue[key] = word
    maps = np.asarray(list(catalogue), dtype=np.intp)
    moves = tuple(catalogue.values())
    return maps, moves, np.asarray([len(word) for word in moves])


def short_wing_plan(n, positions, base, start, perm, fallback, cancel, *, reverse_ties=False):
    """Use short multi-wing moves, then compare complete three-cycle finishes."""
    try:
        import numpy as np
    except ImportError:
        return fallback
    from solver.solver_n import _compress

    def cost(atoms):
        return len(_compress(orbit.expand(atoms, n, inner_turns=True), n, inner_turns=True))

    cancel()
    maps, macros, weights = _wing_commutators(n, positions)
    table = _routes(n, positions, base, start, cancel, inner_turns=True)
    goal = np.arange(len(positions))
    entered = np.asarray(perm)
    best, best_cost = fallback, cost(fallback)
    for gain_first, penalty in ((False, 0), (True, 0), (False, 1)):
        state = entered
        prefix = []
        while True:
            cancel()
            finish = [atom for cycle in orbit.three_cycles(state.tolist())
                      for atom in _algorithm(table, _cycle_key(cycle))]
            proposal = prefix + finish
            length = cost(proposal)
            if length < best_cost:
                best, best_cost = proposal, length
            states = state[maps]
            gain = np.sum(states == goal, axis=1) - np.count_nonzero(state == goal)
            valid = np.flatnonzero(gain > 0)
            if not len(valid):
                break
            ranks = gain[valid] if gain_first else gain[valid] / (weights[valid] + penalty)
            tie_order = -valid if reverse_ties else valid
            choice = int(valid[np.lexsort((tie_order, weights[valid], -gain[valid], -ranks))[0]])
            prefix.extend(macros[choice])
            state = states[choice]
    return best


def equivalent_wing_permutations(positions, permutation, piece_classes):
    """Assign matching wings to physical destinations with even parity."""
    expected = [piece_classes[position] for position in positions]
    grouped = {}
    for index, label in enumerate(expected):
        grouped.setdefault(label, []).append(index)

    available = {label: [] for label in grouped}
    home_slots = {label: [] for label in grouped}
    template = [None] * len(positions)
    for index, home in enumerate(permutation):
        if expected[index] == expected[home]:
            template[index] = index
        else:
            available[expected[home]].append(index)
            home_slots[expected[index]].append(index)

    def repair_parity(assignment):
        if not orbit.parity(assignment):
            return assignment
        best = None
        for positions_in_class in grouped.values():
            for left, right in combinations(positions_in_class, 2):
                trial = [right if dest == left else left if dest == right else dest for dest in assignment]
                cost = len(orbit.three_cycles(trial)), sum(i != dest for i, dest in enumerate(trial))
                if best is None or cost < best[0]:
                    best = cost, trial
        return best[1] if best is not None else permutation

    seen = {tuple(permutation)}
    for reverse in (False, True):
        assignment = template[:]
        for label, sources in available.items():
            destinations = home_slots[label]
            for source, dest in zip(sources, reversed(destinations) if reverse else destinations):
                assignment[source] = dest
        assignment = repair_parity(assignment)
        key = tuple(assignment)
        if key not in seen:
            seen.add(key)
            yield assignment


def wing_followups5(cube, positions, centres, base, start, perm, known, cancel, *, guide_centres=False):
    """Compare short wing routes and one that also tracks both centre orbits."""
    try:
        import numpy as np
    except ImportError:
        return
    from solver.solver_n import _compress

    table = _routes(5, positions, base, start, cancel, inner_turns=True)
    maps, formulas, costs = _wing_commutators(5, positions, shared_setup=True)
    goal = np.arange(len(positions))
    solved_wings = goal.tolist()
    centre_positions = tuple(chain.from_iterable(centres))
    solved = orbit._solved(5)
    expected_colors = tuple(next(iter(solved.cubies[p].stickers.values())) for p in centre_positions)
    palette = {color: i for i, color in enumerate(dict.fromkeys(expected_colors))}
    expected = np.asarray([palette[color] for color in expected_colors], dtype=np.uint8)
    centre_input = np.asarray([palette[next(iter(cube.cubies[p].stickers.values()))]
                               for p in centre_positions], dtype=np.uint8)
    pulls = {atom: np.argsort(mapping) for atom, mapping in
             zip(orbit.generators(5, centre_positions), orbit._conjug_maps(5, centre_positions))}
    # Rotated formulas may name an inner slice from the opposite face.
    for (face, coordinate, count), pull in tuple(pulls.items()):
        if orbit.can_turn_inner(5, coordinate):
            opposite = 'LDB'[FACE_AXIS_SIGN[face][0]]
            pulls[opposite, coordinate, 4 - count] = pull
    split = len(centres[0])

    def apply_colours(colours, atoms):
        for atom in atoms:
            colours = colours[pulls[atom]]
        return colours

    def search_routes(entered, maps, formulas, costs, *, backwards=False, centre_maps=None, balanced=False):
        words = {}
        beam = [(entered, (), 0, 0, centre_input)]
        initial = entered.tobytes()
        if centre_maps is not None:
            initial += centre_input.tobytes()
        seen = {initial: 0}
        for depth in range(8):
            following = {}
            for state, path, cost, _, colours in beam:
                cancel()
                if depth:
                    suffix = (_algorithm(table, _cycle_key(cycle))
                              for cycle in orbit.three_cycles(state.tolist()))
                    word = [*chain.from_iterable(formulas[i] for i in path), *chain.from_iterable(suffix)]
                    if backwards:
                        word = orbit.inverse(word)
                    words[tuple(word)] = len(word)
                if depth == 7:
                    continue
                children = state[maps]
                scores = 4 * np.count_nonzero(children == goal, axis=1) - costs - cost
                limit = 48 if centre_maps is not None else 16
                if balanced:
                    # Score both centre orbits before pruning wing moves, so a
                    # slower wing step can survive when it reduces the centre work.
                    matches = colours[centre_maps] == expected
                    scores += 2 * matches[:, :split].sum(axis=1) + 3 * matches[:, split:].sum(axis=1)
                shortlist = np.argpartition(-scores, limit)[:limit]
                if centre_maps is not None and not balanced:
                    # Only score the centres of competitive wing moves. A
                    # match on the middle-slice orbit saves costlier formulas.
                    matches = colours[centre_maps[shortlist]] == expected
                    scores[shortlist] += (matches[:, :split].sum(axis=1)
                                          + 2 * matches[:, split:].sum(axis=1))
                for index in shortlist[np.argsort(-scores[shortlist], kind='stable')]:
                    child = children[index]
                    signature = child.tobytes()
                    next_colours = colours
                    if centre_maps is not None:
                        next_colours = colours[centre_maps[index]]
                        signature += next_colours.tobytes()
                    length = cost + int(costs[index])
                    if length >= seen.get(signature, float('inf')):
                        continue
                    seen[signature] = length
                    following[signature] = (child.copy(), path + (int(index),), length,
                                            int(scores[index]), next_colours)
            beam = sorted(following.values(), key=lambda row: -row[3])[:10]
            if not beam:
                break
        return words

    entered = np.asarray(perm)
    def compact(atoms):
        return _compress(orbit.expand(atoms, 5, inner_turns=True), 5, inner_turns=True)

    visited = {tuple(compact(atoms)) for atoms in known}

    def verified(routes, *, limit=40):
        proposals = {}
        for atoms in sorted(routes, key=routes.get)[:limit]:
            cancel()
            moves = compact(atoms)
            key = tuple(moves)
            if key in visited:
                continue
            visited.add(key)
            colours = apply_colours(centre_input, atoms)
            wrong = colours != expected
            estimate = len(moves) + 3 * np.count_nonzero(wrong[:split]) + 4 * np.count_nonzero(wrong[split:])
            signature = colours.tobytes()
            if signature not in proposals or estimate < proposals[signature][0]:
                proposals[signature] = estimate, moves
        for signature, (_, moves) in sorted(proposals.items(), key=lambda row: row[1][0]):
            cancel()
            work = cube.clone()
            work.apply_moves(moves)
            if (orbit.wing_permutation(work, positions) == solved_wings
                    and all(palette[next(iter(work.cubies[p].stickers.values()))] == col
                            for p, col in zip(centre_positions, signature))):
                yield work, moves

    def coupled_routes(maps, formulas, costs, *, balanced=False):
        identity = np.arange(len(centre_positions), dtype=np.uint8)
        centre_maps = np.stack([apply_colours(identity, word) for word in formulas])
        wing_actions = np.concatenate((maps, np.argsort(maps, axis=1))).astype(np.uint8)
        centre_actions = np.concatenate((centre_maps, np.argsort(centre_maps, axis=1))).astype(np.uint8)
        two_way_formulas = formulas + tuple(orbit.inverse(word) for word in formulas)
        return search_routes(entered, wing_actions, two_way_formulas, np.tile(costs, 2),
                             centre_maps=centre_actions, balanced=balanced)

    if guide_centres:
        balanced = coupled_routes(maps, formulas, costs, balanced=True)
        yield from islice(verified(balanced, limit=None), 2)
        extended = _wing_commutators(5, positions, shared_setup=True, conjugate_setups=True)
        yield from islice(verified(search_routes(entered, *extended)), 1)
        yield from islice(verified(coupled_routes(*extended), limit=None), 1)
        return

    inverse_perm = np.argsort(perm)
    routes = search_routes(entered, maps, formulas, costs)
    routes.update(search_routes(inverse_perm, maps, formulas, costs, backwards=True))
    for reverse_ties in (False, True):
        inverse_plan = short_wing_plan(5, positions, base, start, inverse_perm.tolist(),
                                       orbit.inverse(known[0]), cancel, reverse_ties=reverse_ties)
        routes[tuple(orbit.inverse(inverse_plan))] = len(inverse_plan)
    yield from islice(verified(routes), 3)
    yield from islice(verified(coupled_routes(maps, formulas, costs)), 1)


@lru_cache(maxsize=2)
def _centre_commutators(n, positions, *, parallel_slices=False):
    maximum = get_d_maxc(n)[1]
    inside = tuple(atom for atom in orbit.generators(n, positions) if abs(atom[1]) < maximum)
    # Each edge has only one inner coordinate. The two perpendicular slices
    # cannot intersect on an edge, so their commutator only moves centres.
    setups = [(b,) for b in inside]
    if parallel_slices:
        # Two disjoint slices on the same axis can share the other two
        # turns of the commutator, moving centres in both orbits at once.
        setups.extend((b, c) for b, c in product(inside, repeat=2)
                      if b[0] == c[0] and b[1] < c[1])
    pairs = (((a,), setup) for a, setup in product(inside, setups) if a[0] != setup[0][0])
    return _commutator_table(n, positions, pairs)


@lru_cache(maxsize=1)
def _centre_beam_actions(positions):
    """Add outer-turn setups around short, centre-only commutators."""
    import numpy as np

    maps, words, costs = _centre_commutators(5, positions, parallel_slices=True)
    catalogue = {row.tobytes(): word for row, word in zip(maps.astype(np.uint8), words)}
    short_maps = maps[costs == 4]
    short_words = [word for word in words if len(word) == 4]
    maximum = get_d_maxc(5)[1]
    generators = zip(orbit.generators(5, positions), orbit._conjug_maps(5, positions))
    for atom, mapping in generators:
        if abs(atom[1]) != maximum or atom[2] == 2:
            continue
        push = np.asarray(mapping, dtype=np.uint8)
        pull = np.argsort(push)
        undo = orbit.inverse((atom,))[0]
        for row, word in zip(push[short_maps[:, pull]], short_words):
            catalogue.setdefault(row.tobytes(), (undo, *word, atom))
    actions = np.stack([np.frombuffer(key, dtype=np.uint8) for key in catalogue])
    formulas = tuple(catalogue.values())
    return actions, formulas, np.asarray([len(word) for word in formulas])


def _centre_beam_paths(positions, entered, goal, cancel):
    """Retain a few joint centre states for the independent orbit finish."""
    import numpy as np

    maps, words, costs = _centre_beam_actions(positions)
    # The group crossing the middle slice needs longer isolated formulas.
    # Prefer fixing its colours when two preparations cost the same.
    split = len(positions) // 2
    beam = [(entered, (), 0, 0)]
    finalists = {}
    best_score = 0
    for depth in range(19):
        following = {}
        for state, path, cost, _ in beam:
            cancel()
            states = state[maps]
            correct = states == goal
            quality = 3 * correct[:, :split].sum(axis=1) + 4 * correct[:, split:].sum(axis=1)
            scores = quality - costs - cost
            shortlist = np.argpartition(-scores, 15)[:15]
            for i in shortlist[np.argsort(-scores[shortlist], kind='stable')]:
                child = states[i]
                signature = child.tobytes()
                length = cost + int(costs[i])
                prior = following.get(signature)
                if prior is None or length < prior[2]:
                    following[signature] = child.copy(), path + (int(i),), length, int(scores[i])
        beam = sorted(following.values(), key=lambda candidate: -candidate[3])[:12]
        for child, path, cost, score in beam[:3]:
            signature = child.tobytes()
            prior = finalists.get(signature)
            if prior is None or cost < prior[2]:
                finalists[signature] = child, path, cost, score
        score = beam[0][3]
        if depth > 11 and score < best_score - 8:
            break
        best_score = max(best_score, score)
    ranked = sorted(finalists.values(), key=lambda candidate: -candidate[3])
    for state, path, _, _ in ranked[:4]:
        yield state, [atom for i in path for atom in words[i]]


def prepare_centres5(cube, orbits, cancel):
    """Yield several verified centre preparations for complete-route comparison."""
    import numpy as np
    from solver.solver_n import _compress

    positions = tuple(pos for group in orbits for pos in group)
    solved = orbit._solved(cube.n)
    expected = [next(iter(solved.cubies[pos].stickers.values())) for pos in positions]
    colours = {colour: i for i, colour in enumerate(dict.fromkeys(expected))}
    goal = np.asarray([colours[colour] for colour in expected], dtype=np.uint8)
    entered = np.asarray([colours[next(iter(cube.cubies[pos].stickers.values()))]
                          for pos in positions], dtype=np.uint8)
    fixed = cube.cubies.keys() - set(positions)
    seen = {}

    def paths():
        strategies = ((False, 2, True), (True, 2, False), (True, 2, True),
                      (True, 1, False), (False, 1, True))
        for parallel, minimum_gain, prefer_gain in strategies:
            cancel()
            maps, macros, weights = _centre_commutators(cube.n, positions, parallel_slices=parallel)
            state = entered
            atoms = []
            while True:
                cancel()
                candidates = state[maps]
                gains = np.sum(candidates == goal, axis=1) - np.count_nonzero(state == goal)
                ranks = gains if prefer_gain else gains / weights
                choice = int(np.argmax(np.where(gains >= minimum_gain, ranks, -1)))
                if gains[choice] < minimum_gain:
                    break
                atoms.extend(macros[choice])
                state = candidates[choice]
            yield state, atoms
        if np.count_nonzero(entered != goal) >= 12:
            yield from _centre_beam_paths(positions, entered, goal, cancel)

    for state, atoms in paths():
        if not atoms:
            continue

        moves = []
        for face, coordinate, count in atoms:
            if coordinate == 0:
                moves.append(dict(R='M', U='E', F='S')[face] + ('', '', '2', "'")[count])
            else:
                moves.extend(orbit.expand(((face, coordinate, count),), cube.n, inner_turns=True))
        moves = _compress(moves, cube.n, inner_turns=True)
        prepared = cube.clone()
        for move in moves:
            cancel()
            prepared.apply_move(move)
        if any(prepared.cubies[pos] != cube.cubies[pos] for pos in fixed):
            continue
        if any(colours[next(iter(prepared.cubies[pos].stickers.values()))] != color
               for pos, color in zip(positions, state)):
            continue
        key = state.tobytes()
        if key not in seen or len(moves) < len(seen[key][0]):
            seen[key] = moves, prepared
    yield from seen.values()


def center_atoms(cube, positions, cancel, strategies=(0,1,2), return_options=False,
                 *, inner_turns=False, weighted_labels=False, exact_pieces=False, piece_classes=None):
    """Choose short cycles that place more centres in their target slots.

    Ordinary cubes can exchange equivalent colours. Shape puzzles can opt in
    to planning with each piece's exact destination. Compare complete words
    so the cost includes cancellations between adjacent cycles.
    """
    perm = orbit.center_permutation(cube, positions)
    targets = orbit.three_cycles(perm)
    if not targets:
        return ([],[]) if return_options else []
    base, start = orbit.primitive(cube.n, positions, False, cancel)
    table = _routes(cube.n, positions, base, start, cancel, inner_turns=inner_turns)
    if weighted_labels:
        # The shared route table already solves these labelled cycles. Use
        # its fallback on the batched route without building another BFS.
        labelled_words = (_algorithm(table, _cycle_key(target)) for target in targets)
    else:
        labelled_words = orbit.conjugates(cube.n, positions, base, start, targets, cancel)
    legacy = [atom for word in labelled_words for atom in word]
    from solver.solver_n import _compress

    def player_cost(atoms):
        return len(_compress(orbit.expand(atoms, cube.n, inner_turns=inner_turns), cube.n,
                             inner_turns=inner_turns))
    if piece_classes is not None:
        expected = [piece_classes[p] for p in positions]
        actual = [piece_classes[cube.cubies[p].home] for p in positions]
    elif exact_pieces:
        expected, actual = list(range(len(positions))), perm
    else:
        solved = orbit._solved(cube.n)
        expected = [next(iter(solved.cubies[p].stickers.values())) for p in positions]
        actual = [next(iter(cube.cubies[p].stickers.values())) for p in positions]
    candidates = tuple(table[1].items())
    try:
        import numpy as np
    except ImportError:
        np=None
    if np is not None:
        triples=np.asarray([triple for triple,_ in candidates],dtype=np.intp)
        a,b,c=triples.T
        costs=np.asarray([cost for _,cost in candidates],dtype=float)
        colors={value:i for i,value in enumerate(dict.fromkeys(expected+actual))}
        goal=np.asarray([colors[value] for value in expected])
        entered=np.asarray([colors[value] for value in actual])

        def plan(initial, target, strategy):
            state=initial.copy()
            word=[]
            while not np.array_equal(state,target):
                cancel()
                correct=state==target
                aa,bb,cc=state[c]==target[a],state[a]==target[b],state[b]==target[c]
                gain=(aa.astype(int)+bb+cc-correct[a].astype(int)-correct[b]-correct[c])
                disturbed=((correct[a]&~aa).astype(int)+(correct[b]&~bb)+(correct[c]&~cc))
                valid=np.flatnonzero(gain>0)
                if not len(valid):
                    return None
                if strategy==0:
                    ranking=np.lexsort((costs[valid],disturbed[valid],-gain[valid],
                                        -gain[valid]/costs[valid]))
                elif strategy==1:
                    ranking=np.lexsort((disturbed[valid],costs[valid],-gain[valid]))
                else:
                    ranking=np.lexsort((costs[valid],-gain[valid],disturbed[valid],
                                        -gain[valid]/(costs[valid]+1)))
                i=int(valid[ranking[0]])
                triple=tuple(int(x) for x in triples[i])
                word.extend(_algorithm(table,triple))
                x,y,z=triple
                state[x],state[y],state[z]=int(state[z]),int(state[x]),int(state[y])
            return word

        proposals=[]
        for strategy in strategies:
            word=plan(entered,goal,strategy)
            if word is not None:
                proposals.append((strategy,word))
        alternatives=[legacy]+[word for _,word in proposals]
        if inner_turns:
            # Restoring the same colours from the opposite direction can
            # choose different same-colour pieces and shorter cycles.
            for strategy in strategies:
                word=plan(goal,entered,strategy)
                if word is not None:
                    alternatives.append(orbit.inverse(word))
        best=min(alternatives,key=player_cost)
        if not return_options:
            return best
        baseline=min([legacy]+[word for strategy,word in proposals if strategy==0],key=player_cost)
        return baseline,best
    planned = []
    while actual != expected:
        cancel()
        best = None
        best_rank = None
        correct = [a == b for a, b in zip(actual, expected)]
        for (a, b, c), cost in candidates:
            after = (actual[c] == expected[a], actual[a] == expected[b],
                     actual[b] == expected[c])
            gain = sum(after) - (correct[a] + correct[b] + correct[c])
            if gain <= 0:
                continue
            disturbed = sum(was and not now for was, now in
                            zip((correct[a], correct[b], correct[c]), after))
            rank = (gain / cost, gain, -disturbed, -cost)
            if best_rank is None or rank > best_rank:
                best, best_rank = (a, b, c), rank
        if best is None:
            return (legacy,legacy) if return_options else legacy
        planned.extend(_algorithm(table, best))
        a, b, c = best
        actual[a], actual[b], actual[c] = actual[c], actual[a], actual[b]
    best=planned if player_cost(planned) < player_cost(legacy) else legacy
    return (best,best) if return_options else best


def identity_center_atoms(cube,positions,cancel,*,inner_turns=False):
    """Compare weighted setups while keeping the exact centre-piece cycle."""
    targets=orbit.three_cycles(orbit.center_permutation(cube,positions))
    if not targets:
        return []
    base,start=orbit.primitive(cube.n,positions,False,cancel)
    return [atom for word in wing_atoms(cube.n,positions,base,start,targets,cancel,inner_turns=inner_turns)
            for atom in word]
