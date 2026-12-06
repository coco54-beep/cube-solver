"""Twenty-colour D5 ball: physical piece reduction and visible centre finish.

The 20 monochrome triangular corners do not expose their axial orientation.
The five patches on each fixed cap *do* expose centre orientation. Both facts
must survive input, rather than treating the ball as a 12-colour Megaminx.
"""
from collections import Counter,deque
from functools import lru_cache
from random import Random
from cube.polyhedral import PolyhedralPuzzle,Move,solved_colors,cross,dot


@lru_cache(maxsize=1)
def _placements():
    """Lift each visible local observation through actual layer actions."""
    ball=PolyhedralPuzzle('megaminx_ball',3);old=PolyhedralPuzzle('megaminx',3)
    g=ball.geometry;h=old.geometry;records={}
    actions=tuple((g.permutation(m),h.permutation(m)) for m in ball.moves())
    for home in range(len(g.pieces)):
        new_slots=g.pieces[home];old_slots=h.pieces[home]
        start=(new_slots,old_slots);pending=deque((start,));seen={start}
        while pending:
            new,previous=pending.popleft();position=g.stickers[new[0]].piece
            visible=tuple(sorted((slot,g.stickers[src].face) for slot,src in zip(new,new_slots)))
            key=(position,tuple(color for _,color in visible))
            assignment=tuple(sorted((slot,h.stickers[src].face) for slot,src in zip(previous,old_slots)))
            variants=records.setdefault(key,[])
            if assignment not in variants:variants.append(assignment)
            for a,b in actions:
                child=(tuple(a[i] for i in new),tuple(b[i] for i in previous))
                if child not in seen:seen.add(child);pending.append(child)
    return records


def lift(cube):
    from cube.megaminx_ball import _validate_minx
    goal=solved_colors(cube);g=cube.geometry
    if any(type(c) is not int or not 0<=c<20 for c in cube.colors):
        raise ValueError('Please enter every sticker')
    if Counter(cube.colors)!=Counter(goal):
        raise ValueError('The color counts do not match this puzzle')
    old=PolyhedralPuzzle('megaminx',3);variants=None
    for position,slots in enumerate(g.pieces):
        choices=_placements().get((position,tuple(cube.colors[i] for i in slots)))
        if not choices:raise ValueError('A piece has a mirrored or impossible orientation')
        for slot,color in choices[0]:old.colors[slot]=color
        if len(slots)==1:variants=choices
    # A monochrome corner has three equivalent visible lifts. Choose one
    # satisfying the ordinary minx twist sum; no hidden label is requested.
    for choice in variants:
        for slot,color in choice:old.colors[slot]=color
        try:_validate_minx(old)
        except ValueError:continue
        return old
    raise ValueError('The entered pieces violate an orientation or permutation constraint')


@lru_cache(maxsize=1)
def _centres():
    g=PolyhedralPuzzle('megaminx_ball',3).geometry
    return tuple(next(g.pieces[p] for p in layer[0] if len(g.pieces[p])==5) for layer in g.layers)


def _phases(colors):
    cube=PolyhedralPuzzle('megaminx_ball',3);g=cube.geometry;goal=cube.colors;phases=[]
    for axis,slots in enumerate(_centres()):
        for amount in range(5):
            inv=g.inverse_permutation(Move(axis,0,amount))
            if all(colors[i]==goal[inv[i]] for i in slots):phases.append(amount);break
        else:raise ValueError('A piece has a mirrored or impossible orientation')
    return tuple(phases)


def _cap_changes(word, phases=(0,) * 12):
    result = list(phases)
    for move in word:
        result[move.axis] += move.amount
    return tuple(amount % 5 for amount in result)


@lru_cache(maxsize=1)
def _centre_turns():
    """Short cap rotations certified on every visible sticker."""
    from solver.megaminx_routes import _routes
    from solver.polyhedral import apply_word,inverse,inverse_word

    ball = PolyhedralPuzzle('megaminx_ball', 3)
    minx = PolyhedralPuzzle('megaminx', 3)
    free = tuple(s for piece in ball.geometry.pieces if len(piece) != 5 for s in piece)
    templates = (
        (((0, 1), (1, 1), (0, 2), (1, 4)), 4),
        (((0, 1), (1, 2), (2, 2), (1, 3), (0, 1), (2, 3)), 3),
        (((0, 1), (1, 2), (5, 3), (1, 2), (0, 4), (1, 2), (5, 3)), 4),
        (((0, 1), (1, 3)), 18),
    )
    bank = {}
    for _, _, axes in _routes(minx.geometry):
        for turns, repeats in templates:
            word = tuple(Move(axes[a], 0, n) for a, n in turns) * repeats
            action = apply_word(ball.geometry, word)
            visible = tuple(ball.colors[i] for i in inverse(action))
            if any(action[s] != s for s in free) or _phases(visible) != _cap_changes(word):
                raise ValueError('D5 centre formula does not match the visible sticker action')
            for variant in (word, inverse_word(word, 5)):
                phase = tuple((axis, amount) for axis, amount in enumerate(_cap_changes(variant)) if amount)
                choices = bank.setdefault(phase, {})
                for offset in range(len(turns)):
                    shifted = variant[offset:] + variant[:offset]
                    boundary = shifted[0], shifted[-1]
                    if boundary not in choices or len(shifted) < len(choices[boundary]):
                        choices[boundary] = shifted
    return {phase: tuple(sorted(words.values(), key=len)) for phase, words in bank.items()}


def _finish(required, prefix):
    from solver.polyhedral import simplify
    turns = _centre_turns()

    @lru_cache(maxsize=None)
    def cost(pending):
        if not pending:
            return 0, ()
        first, *rest = pending
        single = (first,)
        price, steps = cost(tuple(rest))
        best = price + len(turns[single][0]), (single,) + steps
        for i, other in enumerate(rest):
            pair = first, other
            if pair in turns:
                price, steps = cost(tuple(rest[:i] + rest[i+1:]))
                best = min(best, (price + len(turns[pair][0]), (pair,) + steps))
        return best

    pending = tuple((axis, amount) for axis, amount in enumerate(required) if amount)
    _, operations = cost(pending)
    word = tuple(prefix)
    while operations:
        candidates = ((i, simplify(word + tail, 5))
                      for i, phase in enumerate(operations)
                      for tail in turns[phase]
                      if tail is turns[phase][0] or word and tail[0].axis == word[-1].axis)
        index, word = min(candidates, key=lambda item: len(item[1]))
        operations = operations[:index] + operations[index+1:]
    return word


def _hidden_states(entered, state, colors):
    """Vary invisible triangle twists in pairs with a zero total twist."""
    geometry = entered.geometry
    corners = []
    for piece in geometry.pieces:
        if len(piece) != 3:
            continue
        a, b, c = sorted(piece, key=lambda i: geometry.stickers[i].face)
        normals = [geometry.spec.normals[geometry.stickers[i].face] for i in (a, b, c)]
        corners.append((a, b, c) if dot(cross(normals[0], normals[1]), normals[2]) > 0 else (a, c, b))
    yield state
    rng = Random(bytes(colors))
    for index in range(15):
        labels = bytearray(state)
        for i, (a, b, c) in enumerate(rng.sample(corners, (2, 4, 6)[index % 3])):
            if i % 2:
                labels[a], labels[b], labels[c] = labels[b], labels[c], labels[a]
            else:
                labels[a], labels[b], labels[c] = labels[c], labels[a], labels[b]
        yield bytes(labels)


def solve(cube,cancel=None,progress=None):
    from heapq import nsmallest
    from solver.megaminx_routes import _antipodal_map,_byte_chain,_greedy,_orient,_restore_grip,_routes
    from solver.polyhedral import identify,solve_minx
    from solver.polyhedral_shallow import solve_shallow
    from solver.solution_loops import _replay_solved,shorten_polyhedral_word

    if cancel and cancel():raise InterruptedError()
    entered = lift(cube)
    if cube.is_solved():
        return ()
    phases = _phases(cube.colors)
    goal = solved_colors(cube)
    if all(cube.colors[s] == goal[s] for piece in cube.geometry.pieces if len(piece) != 5 for s in piece):
        word = _finish(tuple(-amount % 5 for amount in phases),())
        if _replay_solved(cube,word,cancel):
            if progress:progress(1,1)
            return word
    shallow = solve_shallow(cube,cancel,seconds=.06)
    if shallow is not None and _replay_solved(cube,shallow,cancel):
        if progress:progress(1,1)
        return shallow
    turns = _centre_turns()
    chain = _byte_chain()
    routes = _routes(entered.geometry)
    ranked = {}
    prices = {phase: len(words[0]) for phase, words in turns.items()}

    def consider(word):
        required = tuple(-amount % 5 for amount in _cap_changes(word,phases))
        keys = tuple((a,n) for a,n in enumerate(required) if n)
        estimate = sum(prices[(key,)] for key in keys)
        # A disjoint-pair estimate selects candidates for the exact finish.
        occupied = set()
        pairs = [(prices[(a,)]+prices[(b,)]-prices[a,b],a,b)
                 for i,a in enumerate(keys) for b in keys[i+1:] if (a,b) in prices]
        for gain,a,b in sorted(pairs,reverse=True):
            if gain > 0 and a not in occupied and b not in occupied:
                estimate -= gain
                occupied.update((a,b))
        score = len(word) + estimate
        if required not in ranked or score < ranked[required][0]:
            ranked[required] = score, word

    reflection = _antipodal_map(entered.geometry)
    for index,state in enumerate(_hidden_states(entered,bytes(identify(entered)),cube.colors)):
        if cancel and cancel():raise InterruptedError()
        for frame in routes:
            for reverse in (False,True):
                oriented = _orient(state,frame,reverse)
                consider(_restore_grip(_greedy(oriented,chain),frame,reverse))
        if index < 6 and reflection:
            slots, opposite = reflection
            reflected = bytes(slots[state[s]] for s in slots)
            for frame in routes:
                for reverse in (False,True):
                    oriented = _orient(reflected,frame,reverse)
                    word = _restore_grip(_greedy(oriented,chain),frame,reverse)
                    consider(tuple(Move(opposite[m.axis],0,5-m.amount) for m in word))
    if progress:progress(1,2)
    candidates = [_finish(required,word) for required,(_,word) in
                  nsmallest(24,ranked.items(),key=lambda entry:entry[1][0])]
    for word in sorted(candidates,key=len):
        if _replay_solved(cube,word,cancel):
            if progress:progress(1,1)
            return shorten_polyhedral_word(cube,word,cancel)
    fallback = tuple(solve_minx(entered,cancel,progress,optimize_budget=0))
    required = tuple(-amount % 5 for amount in _cap_changes(fallback,phases))
    word = _finish(required,fallback)
    if not _replay_solved(cube,word,cancel):
        raise ValueError('Megaminx Ball replay failed')
    return word
