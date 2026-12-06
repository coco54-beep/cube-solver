"""Solve all oriented mirror Pyraminx pieces, including single-panel centres."""
from collections import OrderedDict, deque
from functools import lru_cache
from itertools import permutations, product

from cube.mirror_pyraminx import MirrorPyraminxCube, marker_system
from cube.polyhedral import Move
from solver.polyhedral import StabilizerChain, apply_word, inverse_word, simplify

_CHAINS = OrderedDict()


def solve_mirror_pyraminx(cube, cancel=None, progress=None):
    return solve_oriented_mirror(cube, cancel, progress)


@lru_cache(maxsize=1)
def _pyraminx4_centres():
    """Build short twists that fix the complete ordinary Pyraminx state."""
    cube=MirrorPyraminxCube.solved(4)
    points,_,geometry=cube.marker_model()
    slots=tuple(i for i,(_,pos,_) in enumerate(points) if len(cube.geometry.pieces[pos])==1)
    local={slot:i for i,slot in enumerate(slots)}
    outside=tuple(i for i in range(len(points)) if i not in local)
    solved=tuple(range(len(cube.geometry.stickers)))
    actions={}
    for axes in permutations(range(len(cube.geometry.layers)),3):
        for powers in product((1,2),repeat=3):
            block=tuple(Move(axis,len(cube.geometry.layers[axis])-1,power)
                        for axis,power in zip(axes,powers))
            word=block*6
            if apply_word(cube.geometry,word)!=solved:
                continue
            action=apply_word(geometry,word)
            if any(action[i]!=i for i in outside):
                continue
            effect=tuple(local[action[i]] for i in slots)
            actions.setdefault(effect,inverse_word(word,3))
    goal=tuple(range(len(slots)))
    paths={goal:()}
    frontier=deque((goal,))
    while frontier:
        state=frontier.popleft()
        for effect,undo in actions.items():
            child=tuple(effect[i] for i in state)
            if child not in paths:
                paths[child]=undo+paths[state]
                frontier.append(child)
    return slots,local,paths


def solve_oriented_mirror(cube, cancel=None, progress=None):
    if cancel and cancel():
        raise InterruptedError()
    state = cube.labeled_state()
    if cube.is_solved():
        return ()
    # Restore the ordinary mechanism first. Often this restores the complete
    # mirror too; otherwise the marker stage resolves the remaining directions.
    from solver.polyhedral import solve_polyhedral
    prefix = tuple(solve_polyhedral(cube.ordinary_state(), cancel, progress))
    residual = cube.clone()
    for move in prefix:
        if cancel and cancel():
            raise InterruptedError()
        residual.apply_move(move)
    if residual.is_solved():
        return prefix
    state = residual.labeled_state()
    if cube.n==4 and cube.puzzle_kind=='mirror_pyraminx':
        slots,local,paths=_pyraminx4_centres()
        finish=paths.get(tuple(local.get(state[i],-1) for i in slots))
        if finish is not None:
            candidate=simplify(prefix+finish,3)
            replay=cube.clone()
            for move in candidate:
                if cancel and cancel():
                    raise InterruptedError()
                replay.apply_move(move)
            if replay.is_solved():
                return candidate
    _, _, virtual = cube.marker_model() if hasattr(cube,'marker_model') else marker_system(cube.n,cube.mechanism_kind)
    order=virtual.spec.turn_order
    class Markers:
        geometry = virtual
        def moves(self):
            return cube.moves()
    cache_key = (cube.mechanism_kind, cube.n)
    chain = _CHAINS.get(cache_key)
    if chain is None:
        # Retain one order at a time; do not accumulate oriented group tables
        # when the user switches between the two models on Android.
        _CHAINS.clear()
        chain = StabilizerChain(Markers(), cancel, progress)
        chain.cancel = chain.progress = None
        _CHAINS[cache_key] = chain
    chain.cancel, chain.progress = cancel, progress
    try:
        word = chain.solve(state)
        solution = prefix
        chunk = []
        for move in word.flatten(order, cancel):
            chunk.append(move)
            if len(chunk) == 256:
                solution = simplify(solution + tuple(chunk), order)
                chunk.clear()
                if len(solution) > 50000:
                    raise ValueError('Oriented mirror solution exceeds the playback limit')
        solution = simplify(solution + tuple(chunk), order)
        replay = cube.clone()
        for index, move in enumerate(solution):
            if index % 64 == 0 and cancel and cancel():
                raise InterruptedError()
            replay.apply_move(move)
        if not replay.is_solved():
            raise ValueError('Oriented mirror shape replay failed')
        return solution
    finally:
        # Cached chains must not retain a finished screen or cancellation job.
        chain.cancel = chain.progress = None
