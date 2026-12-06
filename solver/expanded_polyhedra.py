"""Colour-constrained finite-group solving for the new fixed-slot mechanisms.

The chain is built from actual layer actions, with no scramble witness. This
is a general correctness path; large groups may take substantial time. It is
cancellable during construction, colour matching and word expansion.
"""
from collections import Counter, OrderedDict
from functools import lru_cache
from pathlib import Path
from types import SimpleNamespace
import json
import zlib
from cube.polyhedral import solved_colors

_CHAINS=OrderedDict()
_CHAIN_TRIALS = ((12, 4), (16, 12), (24, 24), (20, 45))
_PROFESSOR_TRIALS = ((32, 4), (48, 12), (72, 24), (80, 45), (96, 80), (96, 0))
_PROFESSOR_FALLBACK_NODES = 50000
_CHAIN_TARGETS = {
    'pyraminx_crystal': 220, 'pentultimate': 160, 'master_pentultimate': 500, 'rediminx': 120,
    'dogic_i': 120, 'dogic_20': 120,
}


@lru_cache(maxsize=6)
def _visible_piece_placements(kind,n):
    """Local colour orientations reached by real turns, including origins.

    Parallel cap axes do not generate all body orientations, and Siamese
    axes have different origins. Use actual panel actions to check input.
    """
    from collections import deque
    from cube.polyhedral import PolyhedralPuzzle
    cube=PolyhedralPuzzle(kind,n);g=cube.geometry;goal=solved_colors(cube)
    actions=tuple(g.permutation(m) for m in cube.moves())
    allowed={tuple((i,goal[i]) for i in sorted(piece)) for piece in g.pieces}
    queue=deque(allowed)
    while queue:
        state=queue.popleft()
        for action in actions:
            nxt=tuple(sorted((action[i],color) for i,color in state))
            if nxt not in allowed:allowed.add(nxt);queue.append(nxt)
    return frozenset(allowed)


def validate_expanded(cube):
    """Check visible pieces; the solver checks complete reachability."""
    from solver.polyhedral import piece_orbits
    goal=tuple(solved_colors(cube));start=tuple(cube.colors);g=cube.geometry
    if any(type(c) is not int or not 0<=c<cube.color_count for c in start):
        raise ValueError('Please enter every sticker')
    if Counter(start)!=Counter(goal):raise ValueError('The color counts do not match this puzzle')
    for orbit in piece_orbits(cube.puzzle_kind,cube.n):
        expected=Counter(tuple(sorted(goal[i] for i in g.pieces[p])) for p in orbit)
        entered=Counter(tuple(sorted(start[i] for i in g.pieces[p])) for p in orbit)
        if expected!=entered:raise ValueError('A piece has an impossible color combination or position')
    allowed=_visible_piece_placements(cube.puzzle_kind,cube.n)
    if any(tuple((i,start[i]) for i in sorted(piece)) not in allowed for piece in g.pieces):
        raise ValueError('A piece has a mirrored or impossible orientation')


def prepared_chain(cube):
    from solver.polyhedral import Word
    from solver.lattice_data import geometry_key
    data_kind=cube.puzzle_kind
    path=Path(__file__).parent/'data'/(data_kind+'_expanded_group.bin')
    if not path.exists():return None
    data=json.loads(zlib.decompress(path.read_bytes()))
    base=data.get('base',())
    if (data.get('version')!=1 or data.get('kind')!=data_kind or data.get('n')!=cube.n
            or data.get('geometry')!=geometry_key(cube.geometry) or sorted(base)!=list(range(len(cube.colors)))):
        raise ValueError('Expanded solver data does not match this mechanism')
    from cube.polyhedral import Move
    trans=[None]*len(base)
    for k,records in zip(base,data['transversals']):
        row={}
        for beta,record in records.items():
            word=Word()
            for atom in record['word']:word=word.then(Word(move=Move(*atom)))
            row[int(beta)]=(tuple(record['permutation']),word)
        trans[k]=row
    if any(row is None for row in trans):raise ValueError('Incomplete expanded solver data')
    return SimpleNamespace(trans=trans,base=tuple(base))


def _shorter_chain_word(chain, base, start, goal, order, fallback, cancel, *, trials=_CHAIN_TRIALS):
    """Compare bounded colour assignments by the complete move word."""
    from solver.polyhedral import simplify

    best = fallback
    def consider(factors):
        nonlocal best
        candidate = simplify((move for factor in factors
                              for move in factor.inverse().flatten(order, cancel)), order)
        if best is None or len(candidate) < len(best):
            best = candidate

    for width, penalty in trials:
        states = [(0, start, ())]
        for slot in base:
            if cancel and cancel():
                raise InterruptedError()
            children = {}
            for cost, state, factors in states:
                if state == goal:
                    consider(factors)
                    continue
                for beta, (permutation, word) in chain.trans[slot].items():
                    if state[beta] != goal[slot]:
                        continue
                    child = tuple(state[i] for i in permutation)
                    length = cost + word.length
                    if child not in children or length < children[child][0]:
                        children[child] = length, child, factors + (word,)
            if not children:
                states = []
                break
            states = sorted(children.values(), key=lambda row: (
                row[0] + penalty * sum(a != b for a, b in zip(row[1], goal))))[:width]
        for _, state, factors in states:
            if state == goal:
                consider(factors)
    return best


def _rotated_chain_words(cube, chain, start, goal, best, cancel):
    """Sift independent colour matches in all certified body orientations."""
    import numpy as np
    from cube.polyhedral import Move
    from solver.polyhedral import inverse, simplify
    from solver.polyhedral_cycle_symmetry import _slot_rotations, _turn_rotations

    kind, n = cube.puzzle_kind, cube.n
    # The deep master model has many colour-equivalent assignments per grip.
    # Preserve more partial matches with different length/mismatch priorities.
    master = kind == 'master_pentultimate'
    priorities = (0, 2, 4, 8, 16, 28, 48) if master else (4, 16)
    width, finish_count = (24, 72) if master else (12, 12)
    certified = {axes for axes, _ in _turn_rotations(kind, n)}
    wanted = np.asarray(goal, dtype=np.uint8)
    entered = np.asarray(start, dtype=np.uint8)
    states, mappings, penalties = [], [], []
    for axes, _, slots in _slot_rotations(kind, n):
        if axes not in certified:
            continue
        colours = np.empty(cube.color_count, dtype=np.uint8)
        colours[wanted] = wanted[slots]
        if not np.array_equal(colours[wanted], wanted[slots]):
            continue
        oriented = np.empty_like(entered)
        oriented[slots] = colours[entered]
        for weight in priorities:
            states.append(oriented)
            mappings.append(inverse(axes))
            penalties.append(weight)
    if not states:
        return best
    states = np.asarray(states)
    weights = np.asarray(penalties)
    routes = np.arange(len(states))
    lengths_so_far = np.zeros(len(routes), dtype=np.int32)
    levels = []
    fixed = []
    for slot in chain.base:
        if len(chain.trans[slot]) > 1:
            levels.append(slot)
            fixed.append([])
        elif fixed:
            fixed[-1].append(slot)
    choices = np.empty((len(routes), len(levels)), dtype=np.intp)
    for level, slot in enumerate(levels):
        if cancel and cancel():
            raise InterruptedError()
        row = chain.trans[slot]
        targets = np.fromiter(row, dtype=np.intp)
        source, column = np.nonzero(states[:, targets] == goal[slot])
        if not len(source):
            return best
        actions = np.asarray([p for p, _ in row.values()], dtype=np.uint8)
        lengths = np.fromiter((w.length for _, w in row.values()), dtype=np.int32)
        children = states[source[:, None], actions[column]]
        if fixed[level]:
            valid = np.all(children[:, fixed[level]] == wanted[fixed[level]], axis=1)
            children, column, source = children[valid], column[valid], source[valid]
            if not len(source):
                return best
        distances = lengths_so_far[source] + lengths[column]
        group = routes[source]
        cost = distances + weights[group] * np.count_nonzero(children != wanted, axis=1)
        ranked = np.lexsort((cost, group))
        positions = np.arange(len(ranked))
        starts = np.r_[True, np.diff(group[ranked]) != 0]
        within_group = positions - np.maximum.accumulate(np.where(starts, positions, 0))
        kept = ranked[within_group < width]
        routes = group[kept]
        states = children[kept]
        lengths_so_far = distances[kept]
        choices = choices[source[kept]]
        choices[:, level] = targets[column[kept]]
    order = cube.geometry.spec.turn_order
    completed = np.flatnonzero(np.all(states == wanted, axis=1))
    for index in completed[np.argsort(lengths_so_far[completed])[:finish_count]]:
        if cancel and cancel():
            raise InterruptedError()
        factors = (chain.trans[slot][target][1] for slot, target in zip(levels, choices[index]))
        word = simplify((m for factor in factors for m in factor.inverse().flatten(order, cancel)), order)
        if len(word) < len(best):
            back = mappings[routes[index]]
            best = tuple(Move(back[m.axis], m.layer, m.amount) for m in word)
    return best


def solve_expanded(cube,cancel=None,progress=None):
    from solver.polyhedral import StabilizerChain, simplify
    if cancel and cancel():raise InterruptedError()
    validate_expanded(cube)
    goal=tuple(solved_colors(cube));start=tuple(cube.colors)
    if start==goal:return ()
    cache_key=(cube.puzzle_kind,cube.n)
    chain=_CHAINS.get(cache_key)
    if chain is None:
        if progress:progress(-1,0)
        chain=prepared_chain(cube)
        if chain is None:
            chain=StabilizerChain(cube,cancel,lambda *_:progress(-1,0) if progress else None)
        _CHAINS[cache_key]=chain
        while len(_CHAINS)>2:_CHAINS.popitem(last=False)
    else:_CHAINS.move_to_end(cache_key)
    # A transversal at k fixes all points above k. Solving those points in
    # descending order is an exhaustive coset search even for repeated colours.
    base=getattr(chain,'base',tuple(reversed(range(len(start)))))
    order=cube.geometry.spec.turn_order

    def replay_solved(word):
        replay = cube.entered()
        for move in word:
            if cancel and cancel():
                raise InterruptedError()
            replay.apply_move(move)
        return replay.is_solved()

    professor = cube.puzzle_kind == 'professor_pentagonal'
    if professor:
        from solver.professor_pentagonal import labelled_solution

        exact = labelled_solution(cube, chain, base, cancel)
        fast = _shorter_chain_word(chain, base, start, goal, order, None, cancel,
                                   trials=_PROFESSOR_TRIALS)
        candidates = sorted((word for word in (fast, exact) if word is not None), key=len)
        for word in candidates:
            if replay_solved(word):
                if progress:
                    progress(1, 1)
                return word

    seen=set();factors=[]
    def choices(level,current):
        if current==goal:return iter((None,))
        if level>=len(base) or (level,current) in seen:return iter(())
        if len(seen)<12000:seen.add((level,current))
        k=base[level]
        items=[]
        for beta,(perm,word) in chain.trans[k].items():
            if current[beta]!=goal[k]:continue
            child=tuple(current[i] for i in perm)
            items.append((sum(a!=b for a,b in zip(child,goal)),word.length,beta,child,word))
        items.sort(key=lambda x:x[:3])
        return iter(items)
    stack=[(0,start,choices(0,start))]
    found=None;nodes=0
    while stack:
        if cancel and cancel():raise InterruptedError()
        level,current,items=stack[-1]
        item=next(items,False)
        if item is None:
            found=tuple(factors);break
        if item is False:
            stack.pop()
            if factors:factors.pop()
            continue
        _,_,_,child,word=item
        nodes+=1
        if professor and nodes >= _PROFESSOR_FALLBACK_NODES:
            raise TimeoutError('Professor Pentagonal fallback search exhausted its node budget')
        if progress and nodes%256==0:progress(-1,0)
        factors.append(word)
        stack.append((level+1,child,choices(level+1,child)))
    if found is None:raise ValueError('The entered puzzle is not a legal state')
    result=simplify(tuple(move for word in found for move in word.inverse().flatten(order,cancel)),order)
    candidate = result
    if cube.puzzle_kind == 'rua':
        from solver.edge_colour_routes import sift_candidates, direct_turns

        rows = tuple(tuple((target, action, tuple(word.flatten(order,cancel)))
                           for target,(action,word) in chain.trans[slot].items()) for slot in base)
        alternatives = sift_candidates(cube,tuple(base),rows,direct_turns,cancel)
        candidate = min((result,*alternatives),key=len)
    chain_limit = _CHAIN_TARGETS.get(cube.puzzle_kind)
    if chain_limit is not None and (cube.puzzle_kind == 'master_pentultimate'
                                   or len(result) >= chain_limit):
        candidate = _shorter_chain_word(chain, base, start, goal, order, result, cancel)
        if len(candidate) >= chain_limit and len(goal) <= 256 and getattr(chain, 'base', None):
            candidate = _rotated_chain_words(cube, chain, start, goal, candidate, cancel)
    options = (result,) if candidate is result else (candidate,result)
    for word in options:
        if replay_solved(word):
            if progress:progress(1,1)
            return word
    raise ValueError('Expanded puzzle solution replay failed')
