"""Solve the order-3 Mirror Tower with moving-piece and centre distances.

Phase 1 solves the 24 movable markers with a full God's-algorithm table
(11520x324). Phase 2 fixes the fixed centres with a small table of group
elements that leave the movable markers untouched. A joint search can then
shorten the complete solve. Assets are produced by build_mirror_tower_tables.py.
"""
from array import array
from collections import deque
from functools import lru_cache
import json
import zlib
from pathlib import Path
from time import monotonic

from cube.mirror_tower import marker_system
from cube.polyhedral import Move

_TABLE_PATH = Path(__file__).parent / "data" / "mirror_tower_table.bin"
_CENTERS_PATH = Path(__file__).parent / "data" / "mirror_tower_centers.json"


def reach(stickers, perms):
    start = tuple(stickers)
    seen = {start}
    queue = deque([start])
    while queue:
        st = queue.popleft()
        for p in perms:
            nx = tuple(p[v] for v in st)
            if nx not in seen:
                seen.add(nx)
                queue.append(nx)
    return {cfg: i for i, cfg in enumerate(sorted(seen))}


@lru_cache(maxsize=1)
def model():
    points, _, virtual = marker_system()
    order = virtual.spec.turn_order
    moves = tuple(Move(a, l, amt) for a in range(len(virtual.spec.axes))
                  for l in range(len(virtual.layers[a])) for amt in range(1, order))
    perms = tuple(virtual.permutation(m) for m in moves)
    byorb = {}
    for i, (o, p, f) in enumerate(points):
        byorb.setdefault(o, []).append(i)
    o0, o1, o2 = byorb[0], byorb[1], byorb[2]
    rank0 = reach(o0, perms)
    rank1 = reach(o1, perms)
    rank2 = reach(o2, perms)
    return moves, perms, rank0, rank1, rank2


@lru_cache(maxsize=1)
def _tables():
    table = zlib.decompress(_TABLE_PATH.read_bytes())
    centers = json.loads(_CENTERS_PATH.read_text(encoding="utf-8"))
    return table, centers


@lru_cache(maxsize=1)
def _joint_model():
    moves, perms, *ranks = model()
    actions = tuple(tuple(array('H', (rank[tuple(p[v] for v in state)] for state in rank))
                          for rank in ranks) for p in perms)
    goal = tuple(rank[tuple(range(i, i + 12))] for i, rank in zip((0, 12, 24), ranks))
    inverse = tuple(moves.index(move.inverse(3)) for move in moves)

    centres = bytearray([255]) * len(ranks[2])
    centres[goal[2]] = 0
    queue = deque([goal[2]])
    while queue:
        state = queue.popleft()
        for _, _, action in actions:
            child = action[state]
            if centres[child] == 255:
                centres[child] = centres[state] + 1
                queue.append(child)

    finishes = {goal: ()}
    frontier = [goal]
    for _ in range(4):
        following = []
        for state in frontier:
            for i, action in enumerate(actions):
                child = tuple(row[index] for row, index in zip(action, state))
                if child not in finishes:
                    finishes[child] = (inverse[i],) + finishes[state]
                    following.append(child)
        frontier = following
    return actions, centres, finishes, ranks


def _joint_solution(markers, table, best, budget, cancel):
    moves = model()[0]
    actions, centres, finishes, ranks = _joint_model()
    start = tuple(rank[markers[i:i+12]] for i, rank in zip((0, 12, 24), ranks))
    stride = len(ranks[0])
    deadline = monotonic() + budget
    nodes = 0
    path = []

    def distance(state):
        a, b, c = state
        return max(table[b * stride + a], centres[c])

    def search(state, remaining, previous_axis):
        nonlocal nodes
        nodes += 1
        if nodes % 128 == 0:
            if cancel and cancel():
                raise InterruptedError()
            if monotonic() >= deadline:
                raise TimeoutError()
        if remaining <= 4:
            ending = finishes.get(state)
            if ending is not None and len(ending) <= remaining:
                path.extend(ending)
                return True
            return False
        if seen.get(state, -1) >= remaining:
            return False
        seen[state] = remaining
        a, b, c = state
        children = []
        for i, (pa, pb, pc) in enumerate(actions):
            if moves[i].axis == previous_axis:
                continue
            child = pa[a], pb[b], pc[c]
            estimate = distance(child)
            if estimate < remaining:
                children.append((estimate, i, child))
        for _, i, child in sorted(children):
            path.append(i)
            if search(child, remaining - 1, moves[i].axis):
                return True
            path.pop()
        return False

    try:
        for bound in range(distance(start), len(best)):
            if cancel and cancel():
                raise InterruptedError()
            if monotonic() >= deadline:
                break
            seen = {}
            if search(start, bound, -1):
                return tuple(path)
    except TimeoutError:
        pass
    return best


def solve_mirror_tower(cube, cancel=None, progress=None,optimize_budget=.15):
    if cube.is_solved():
        return ()
    moves, perms, rank0, rank1, rank2 = model()
    n0, n1 = len(rank0), len(rank1)
    table, centers = _tables()

    def moving_index(st):
        return rank1[st[12:24]] * n0 + rank0[st[0:12]]

    def center_index(st):
        return rank2[st[24:36]]

    st = tuple(cube.labeled_state())
    initial=st
    word = []
    dist = table[moving_index(st)]
    while dist > 0:
        if cancel and cancel():
            raise InterruptedError()
        for mi, p in enumerate(perms):
            nx = tuple(p[v] for v in st)
            if table[moving_index(nx)] == dist - 1:
                st = nx
                word.append(mi)
                dist -= 1
                break
        else:
            raise ValueError("Mirror tower phase-1 descent failed")
    # Phase 2: fix centres with a movable-marker-preserving word.
    entry = centers.get(str(center_index(st)))
    if entry is None:
        from cube.mirror_tower import solve_mirror_tower as fallback
        return fallback(cube, cancel, progress)
    inverse = {}
    for i, m in enumerate(moves):
        inverse[i] = next(j for j, m2 in enumerate(moves) if m2 == m.inverse(3))
    for mi in reversed(entry):
        word.append(inverse[mi])
    candidates = (tuple(word),)
    if optimize_budget>0:
        deadline=monotonic()+optimize_budget
        visited=set()
        best=tuple(word)
        def descend(state,distance,path):
            nonlocal best
            if cancel and cancel():raise InterruptedError()
            if monotonic()>=deadline or len(visited)>=4096:return
            if state in visited or len(path)+distance>=len(best):return
            visited.add(state)
            if distance==0:
                tail=centers.get(str(center_index(state)))
                if tail is not None:
                    candidate=path+tuple(inverse[i] for i in reversed(tail))
                    if len(candidate)<len(best):best=candidate
                return
            for mi,p in enumerate(perms):
                nxt=tuple(p[v] for v in state)
                if table[moving_index(nxt)]==distance-1:
                    descend(nxt,distance-1,path+(mi,))
        descend(initial,table[moving_index(initial)],())
        candidates = (best,)
        if table[moving_index(initial)] < len(best):
            joint = _joint_solution(initial, table, best, optimize_budget, cancel)
            if joint != best:
                candidates = (joint, best)
    for candidate in candidates:
        solution = tuple(moves[mi] for mi in candidate)
        replay = cube.clone()
        for move in solution:
            if cancel and cancel():
                raise InterruptedError()
            replay.apply_move(move)
        if replay.is_solved():
            return solution
    raise ValueError("Mirror tower solution did not restore its shape")
