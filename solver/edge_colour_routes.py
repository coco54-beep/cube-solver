"""Compare certified closed-shape routes in physical playback moves."""
from functools import lru_cache
from itertools import islice

import numpy as np

from solver.fixed_slot_routes import RouteRow, _beam
from solver.polyhedral import inverse, inverse_word, simplify
from solver.polyhedral_optimize import _atoms


def direct_turns(word):
    return word


@lru_cache(maxsize=8)
def _compiled(base, rows, order, size, expand, diverse=False):
    result = []
    dtype = np.uint8 if size <= 256 else np.uint16
    for point,row in zip(base,rows):
        if diverse and len(row) > 2:
            row = _competing_transversals(row, expand)
        targets,actions,outwards = zip(*row)
        words = tuple(inverse_word(w,order) for w in outwards)
        costs = np.fromiter((len(expand(w)) for w in words),dtype=np.int32)
        result.append(RouteRow(point,(),np.asarray(actions,dtype=dtype),
                               np.asarray(targets,dtype=np.intp),costs,words))
    return tuple(result)


def _competing_transversals(row, expand):
    """Keep alternate ways to place the same pivot in a stabilizer row."""
    canonical = {target: (action, word, len(expand(word))) for target, action, word in row}
    cheaper = sorted((entry for entry in canonical.values() if entry[1]), key=lambda entry: entry[2])[:10]
    alternatives = {target: {} for target in canonical}
    for target, (action, word, cost) in canonical.items():
        if not word:
            continue
        for suffix, turns, suffix_cost in cheaper:
            end = suffix[target]
            if end == target or end not in canonical or cost + suffix_cost > canonical[end][2] + 4:
                continue
            changed = tuple(suffix[i] for i in action)
            if changed == canonical[end][0]:
                continue
            candidate = word + turns
            physical = len(expand(candidate))
            if physical <= canonical[end][2] + 3:
                previous = alternatives[end].get(changed)
                if previous is None or physical < previous[0]:
                    alternatives[end][changed] = physical, candidate
    extras = [(target, action, word) for target, additions in alternatives.items()
              for action, (_, word) in sorted(additions.items(), key=lambda item: item[1][0])[:3]]
    return (*row, *extras)


def _openings(cube, start, goal, expand):
    """A bounded sample of different closed-shape moves from the same input."""
    g = cube.geometry
    words = [((m,),g.inverse_permutation(m)) for m in _atoms(cube)]
    words.sort(key=lambda item:len(expand(item[0])))
    first = {}
    for word,action in words:
        state = start[list(action)]
        if not np.array_equal(start,state):
            first.setdefault(state.tobytes(),(state,word))
    ranked = sorted(first.values(),key=lambda item:np.count_nonzero(item[0]!=goal))
    selected = dict((state.tobytes(),(state,word)) for state,word in
                    (*islice(first.values(),12),*ranked[:8]))
    for state,word in ranked[:4]:
        best = sorted(((state[list(a)],word+w) for w,a in words[:16]
                       if w[0].axis!=word[-1].axis),
                      key=lambda item:np.count_nonzero(item[0]!=goal))
        for child,combo in best[:3]:
            if not np.array_equal(child,start):
                selected.setdefault(child.tobytes(),(child,combo))
    return [(start,()),*selected.values()]


def sift_candidates(cube, base, rows, expand, cancel, *, labelled=None, leaf_weight=0, diverse=False):
    """Yield short legal candidates; the caller completes the leaf stages."""
    order = cube.geometry.spec.turn_order
    size = len(cube.colors)
    dtype = np.uint8 if size <= 256 else np.uint16
    goal = (np.arange(size,dtype=dtype) if labelled is not None else
            np.asarray([s.face for s in cube.geometry.stickers],dtype=dtype))
    entered = np.asarray(cube.colors if labelled is None else labelled,dtype=dtype)
    plans = _openings(cube,entered,goal,expand)
    if not base:
        return tuple(word for state,word in sorted(plans,key=lambda item:
                     len(expand(item[1]))+3*np.count_nonzero(item[0]!=goal))[:6])

    table = _compiled(base,rows,order,size,expand,diverse)
    weights = ((0,2) if diverse else (0,)) if labelled is not None else (0,2,5)
    pending = []

    def sift(start,reverse):
        variants = [(state,lead,weight) for state,lead in start for weight in weights]
        costs = np.fromiter((len(expand(word)) for _,word,_ in variants),dtype=np.int32)
        states = np.asarray([state for state,_,_ in variants])
        penalties = np.asarray([wt for _,_,wt in variants])
        finishes = _beam(table,goal,states,costs,penalties,8,cancel,
                         finish_slots=list(base),finish_weight=leaf_weight)
        for group,path in finishes:
            word = variants[group][1] + tuple(move for row,choice in zip(table,path)
                                              for move in row.words[choice])
            pending.append(simplify(inverse_word(word,order) if reverse else word,order))

    sift(plans,False)
    if labelled is not None:
        reverse = np.asarray(inverse(tuple(entered)),dtype=dtype)
        sift(_openings(cube,reverse,goal,expand),True)
    return tuple(dict.fromkeys(sorted(pending,key=lambda word:len(expand(word)))))


@lru_cache(maxsize=4)
def _rotated_grips(factory):
    from cube.appearance import ROTATIONS, transform_frame
    from cube.polyhedral import mean

    cube = factory()
    geometry = cube.geometry
    goal = np.asarray([s.face for s in geometry.stickers], dtype=np.uint8)
    centers = tuple(mean(s.polygon) for s in geometry.stickers)

    def key(point):
        return tuple(round(x, 8) for x in point)

    indices = {key(point): i for i, point in enumerate(centers)}
    if len(indices) != len(centers):
        return ()
    actions = {move: np.asarray(geometry.permutation(move)) for move in _atoms(cube)}
    by_action = {tuple(action): move for move, action in actions.items()}
    grips = []
    for frame in ROTATIONS[1:]:
        slots = [indices.get(key(transform_frame(frame, point))) for point in centers]
        if None in slots:
            continue
        slots = np.asarray(slots)
        back = np.argsort(slots)
        mapped = {move: by_action.get(tuple(back[action[slots]])) for move, action in actions.items()}
        if None in mapped.values():
            continue
        colors = np.empty(int(goal.max()) + 1, dtype=np.uint8)
        colors[goal] = goal[slots]
        if not np.array_equal(colors[goal], goal[slots]):
            continue
        grips.append((slots, back, colors, mapped))
    return tuple(grips)


def rotated_sift_candidates(cube, base, rows, expand, cancel, *, labelled=None, leaf_weight=0):
    """Use the same certified chain from different orientations of the input."""
    grips = _rotated_grips(type(cube))
    if not grips:
        return ()
    size = len(cube.colors)
    order = cube.geometry.spec.turn_order
    goal = (np.arange(size, dtype=np.uint8) if labelled is not None else
            np.asarray([s.face for s in cube.geometry.stickers], dtype=np.uint8))
    entered = np.asarray(cube.colors if labelled is None else labelled, dtype=np.uint8)
    variants = []
    for slots, back, colors, turns in grips:
        state = (slots if labelled is not None else colors)[entered[back]].astype(np.uint8, copy=False)
        variants.extend((state, turns, weight) for weight in (0,3))
    states = np.asarray([state for state, _, _ in variants])
    penalties = np.asarray([weight for _, _, weight in variants])
    table = _compiled(base, rows, order, size, expand, True)
    found = _beam(table, goal, states, np.zeros(len(states), dtype=np.int32), penalties, 6, cancel,
                  finish_slots=list(base), finish_weight=leaf_weight)
    words = []
    for group, path in found:
        turns = variants[group][1]
        word = tuple(turns[move] for row, choice in zip(table, path) for move in row.words[choice])
        words.append(simplify(word, order))
    return tuple(dict.fromkeys(sorted(words, key=lambda word: len(expand(word)))))


def shorten_edge_bridges(cube, word, expand, cancel=None):
    """Link complete colour states using weighted pairs of closed turns."""
    word = tuple(word)
    if len(word) < 40:
        return word
    g = cube.geometry
    order = g.spec.turn_order
    atoms = tuple(_atoms(cube))
    if (len(word) + 1) * len(atoms) > 100000:
        return word
    actions = np.asarray([g.inverse_permutation(move) for move in atoms], dtype=np.intp)
    prices = [len(expand((move,))) for move in atoms]
    inverse_atoms = [move.inverse(order) for move in atoms]
    back_prices = [len(expand((move,))) for move in inverse_atoms]
    states = [np.asarray(cube.colors, dtype=np.uint8)]
    for move in word:
        states.append(states[-1][list(g.inverse_permutation(move))])

    best_suffix = {}
    successors = [None] * len(word)
    cost_at_next = 0

    def store(state, price, end, back):
        previous = best_suffix.get(state)
        if previous is None or price < previous[0]:
            best_suffix[state] = price, end, back

    for index in range(len(word), -1, -1):
        if index % 16 == 0 and cancel and cancel():
            raise InterruptedError()
        state = states[index]
        keys = tuple(child.tobytes() for child in state[actions])
        key = state.tobytes()
        if index < len(word):
            price = cost_at_next + len(expand((word[index],)))
            next_step = index + 1, (word[index],)
            repeated = best_suffix.get(key)
            if repeated is not None and repeated[0] < price:
                price, end, suffix = repeated
                next_step = end, suffix
            for move, child, move_cost in zip(atoms, keys, prices):
                route = best_suffix.get(child)
                if route is not None and route[0] + move_cost < price:
                    price = route[0] + move_cost
                    next_step = route[1], (move,) + route[2]
            successors[index] = next_step
            cost_at_next = price
        store(key, cost_at_next, index, ())
        for child, reverse, cost in zip(keys, inverse_atoms, back_prices):
            store(child, cost_at_next + cost, index, (reverse,))

    cursor = 0
    result = []
    while cursor < len(word):
        cursor, turns = successors[cursor]
        result.extend(turns)
    result = simplify(result, order)
    if len(expand(result)) >= len(expand(word)):
        return word
    from solver.solution_loops import _replay_solved

    return result if _replay_solved(cube, result, cancel) else word
