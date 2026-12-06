"""Erase repeated complete visible states; accept only a solved full replay."""
from solver.polyhedral import inverse,simplify
from collections import OrderedDict
from time import monotonic

from cube.polyhedral import Move

_RULES=OrderedDict()
_REWRITE_KINDS={'fto','skewb','pyraminx','moyu','dino','war_drum','blossom','clover','eight_petals'}


def _short_actions(cube,cancel):
    key=(cube.puzzle_kind,cube.n)
    if key in _RULES:
        _RULES.move_to_end(key);return _RULES[key]
    from solver.polyhedral_optimize import _atoms
    g=cube.geometry;identity=bytes(range(len(g.stickers)))
    atoms={bytes(g.permutation(m)):m for m in _atoms(cube)}
    atoms.pop(identity,None)
    rules={identity:()};frontier=[identity]
    for _ in range(3):
        following=[]
        for i,state in enumerate(frontier):
            if i%64==0 and cancel and cancel():raise InterruptedError()
            for action,move in atoms.items():
                nxt=bytes(map(action.__getitem__,state))
                if nxt not in rules:
                    rules[nxt]=rules[state]+(move,);following.append(nxt)
                    if len(rules)>=60000:break
            if len(rules)>=60000:break
        frontier=following
        if len(rules)>=60000:break
    _RULES[key]=rules
    if len(_RULES)>2:_RULES.popitem(last=False)
    return rules


def _commute_reduce(cube, word, cancel=None, budget=1.0):
    """Merge a turn with the nearest matching layer it can legally cross to.

    Merge immediately while crossing commuting turns. Moving them first and
    merging only adjacent turns can leave inverse pairs interleaved.
    """
    geometry = cube.geometry
    order = geometry.spec.turn_order
    supports = {}
    commutes = {}

    def support(move):
        if move not in supports:
            perm = geometry.permutation(move)
            supports[move] = perm, frozenset(i for i, p in enumerate(perm) if p != i)
        return supports[move]

    def can_cross(left, right):
        pair = frozenset((left, right))
        if pair not in commutes:
            a, moving_a = support(left)
            b, moving_b = support(right)
            commutes[pair] = moving_a.isdisjoint(moving_b) or (
                all(a[b[i]] == b[a[i]] for i in moving_a)
                and all(a[b[i]] == b[a[i]] for i in moving_b))
        return commutes[pair]

    deadline = monotonic() + max(0., budget)
    result = []
    for index, move in enumerate(word):
        if index % 64 == 0 and cancel and cancel():
            raise InterruptedError()
        if monotonic() > deadline:
            result.extend(word[index:])
            break
        for position in range(len(result)-1, -1, -1):
            previous = result[position]
            if previous.axis == move.axis and previous.layer == move.layer:
                amount = (previous.amount + move.amount) % order
                if amount:
                    result[position] = Move(move.axis, move.layer, amount)
                else:
                    del result[position]
                break
            if not can_cross(previous, move):
                result.insert(position+1, move)
                break
        else:
            result.insert(0, move)
    return simplify(result, order)



def _replay_solved(cube,word,cancel=None):
    """Check a candidate word with a vectorised replay when numpy is present."""
    try:
        import numpy as np
    except ImportError:
        np=None
    if np is None:
        replay=cube.entered()
        for i,move in enumerate(word):
            if i%64==0 and cancel and cancel():raise InterruptedError()
            replay.apply_move(move)
        return replay.is_solved()
    from cube.polyhedral import solved_colors
    faces=np.fromiter(solved_colors(cube),dtype=np.int16,count=len(cube.colors))
    colors=np.asarray(cube.colors,dtype=np.int16)
    actions={}
    for i,move in enumerate(word):
        if i%256==0 and cancel and cancel():raise InterruptedError()
        action=actions.get(move)
        if action is None:
            action=np.asarray(cube.geometry.inverse_permutation(move),dtype=np.intp)
            actions[move]=action
        colors=colors[action]
    return bool(np.array_equal(colors,faces))


def shorten_polyhedral_word(cube,word,cancel=None):
    from cube.pentagonal_prism import KINDS as PENTAGONAL_PRISMS

    original=tuple(word)
    candidate=original
    two_turn_bridges = cube.puzzle_kind in PENTAGONAL_PRISMS or cube.puzzle_kind == 'masterball'
    rewrite = cube.puzzle_kind in _REWRITE_KINDS or (cube.puzzle_kind == 'megaminx' and cube.n == 3)
    if rewrite and len(cube.colors)<=256 and len(original)>32:
        from solver.pentahedron_high import _rewrite
        candidate=_rewrite(cube,original,_short_actions(cube,cancel),cancel)
    if len(candidate)>32:
        candidate=_commute_reduce(cube,candidate,cancel,
                                  budget=min(1.5,0.15+len(candidate)/6000.0))
    candidate=shorten_visible_loops(cube,candidate,cancel)
    if len(candidate) > (24 if two_turn_bridges else 64):
        candidate=_state_bridges(cube,candidate,cancel,two_turns=two_turn_bridges)
    if len(candidate)>=len(original):return original
    return tuple(candidate) if _replay_solved(cube,candidate,cancel) else original


def _state_bridges(cube, word, cancel=None, budget=.75, *, two_turns=False):
    """Choose the cheapest route through recorded states and short bridges."""
    from solver.polyhedral_optimize import _atoms
    try:
        import numpy as np
    except ImportError:
        return tuple(word)

    deadline = monotonic() + max(0., budget)

    def check():
        if cancel and cancel():
            raise InterruptedError()
        return monotonic() < deadline

    if not check():
        return tuple(word)
    state = bytes(cube.colors)
    states = [state]
    actions = OrderedDict()
    limit = min(4096, max(1, 8*1024*1024 // max(1, len(state))))
    dtype = np.uint16 if len(state) <= 65536 else np.uint32
    action_limit = max(1, 4*1024*1024 // max(1, len(state)*np.dtype(dtype).itemsize))

    def action(move):
        found = actions.get(move)
        if found is None:
            found = np.asarray(cube.geometry.inverse_permutation(move), dtype=dtype)
            actions[move] = found
            if len(actions) > action_limit:
                actions.popitem(last=False)
        else:
            actions.move_to_end(move)
        return found

    for index, move in enumerate(word[:limit]):
        if index % 64 == 0 and not check():
            return tuple(word)
        state = np.frombuffer(state, dtype=np.uint8)[action(move)].tobytes()
        states.append(state)

    atoms = _atoms(cube)[:action_limit]
    if not atoms:
        return tuple(word)
    if two_turns and (len(states) * len(atoms) * (len(state) + 100)) > 8 * 1024 * 1024:
        two_turns = False
    indices = np.empty((len(atoms), len(state)), dtype=dtype)
    for index, move in enumerate(atoms):
        if not check():
            return tuple(word)
        indices[index] = action(move)
    actions.clear()
    returns = tuple(m.inverse(cube.geometry.spec.turn_order) for m in atoms)

    def neighbors(state):
        source = np.frombuffer(state, dtype=np.uint8)
        return tuple(row.tobytes() for row in source[indices])

    # Scan backwards so the cost of following any shortcut is already known.
    # Repeated full-colour states can be reached for free. Store their cheapest
    # suffix, which need not belong to their last occurrence.
    last_index = len(states)-1
    successors = [None] * last_index
    best_suffix = {states[-1]: (0, last_index, ())}
    if two_turns:
        for state, back in zip(neighbors(states[-1]), returns):
            best_suffix.setdefault(state, (1, last_index, (back,)))
    first_searched = last_index
    next_cost = 0
    for index in range(last_index-1, -1, -1):
        if not check():
            break
        state = states[index]
        cost = next_cost + 1
        end, turns = index+1, (word[index],)
        repeated = best_suffix.get(state)
        if repeated is not None and repeated[0] < cost:
            cost, end, turns = repeated
        targets = neighbors(state)
        for move, target in zip(atoms, targets):
            shorter = best_suffix.get(target)
            if shorter is not None and shorter[0] + 1 < cost:
                cost, end = shorter[0] + 1, shorter[1]
                turns = (move,) + shorter[2]
        successors[index] = end, turns
        best_suffix[state] = cost, index, ()
        if two_turns:
            for target, back in zip(targets, returns):
                previous = best_suffix.get(target)
                if previous is None or cost + 1 < previous[0]:
                    best_suffix[target] = cost + 1, index, (back,)
        first_searched, next_cost = index, cost

    result = list(word[:first_searched])
    index = first_searched
    while index < last_index:
        index, turns = successors[index]
        result.extend(turns)
    result.extend(word[last_index:])
    return simplify(result, cube.geometry.spec.turn_order)



def shorten_visible_loops(cube,word,cancel=None):
    original=tuple(word)
    if len(original)<32 or cube.puzzle_kind=='mirror_tower':
        return original
    def check():
        if cancel and cancel():raise InterruptedError()
    check()
    try:
        import numpy as np
    except ImportError:
        np=None
    state=bytes(cube.colors)
    signatures=[state];seen={state:0};result=[];actions={}
    # Retain at most 16 MiB of sticker states, including high-order minxes.
    limit=max(64,16*1024*1024//max(1,len(state)))
    offset=0
    for i,move in enumerate(original):
        if i%64==0:check()
        if move not in actions:
            action=inverse(cube.geometry.permutation(move))
            actions[move]=(np.asarray(action,dtype=np.uint16 if len(state)<=65536 else np.uint32)
                           if np is not None else action)
        action=actions[move]
        state=(np.frombuffer(state,dtype=np.uint8)[action].tobytes() if np is not None
               else bytes(map(state.__getitem__,action)))
        end=seen.get(state)
        if end is not None:
            for signature in signatures[end-offset+1:]:del seen[signature]
            del signatures[end-offset+1:]
            del result[end:]
        else:
            result.append(move);signatures.append(state);seen[state]=len(result)
        if len(signatures)>limit:
            offset=len(result);signatures=[state];seen={state:offset}
    candidate=simplify(result,cube.geometry.spec.turn_order)
    if len(candidate)>=len(original):return original
    return tuple(candidate) if _replay_solved(cube,candidate,cancel) else original
