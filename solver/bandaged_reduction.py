"""Bandage reduction through exhaustive uncoloured rigid-layout graphs."""
from functools import lru_cache
from pathlib import Path
from time import monotonic
import json
import struct
import zlib

from cube.appearance import ROTATIONS,transform_frame
from solver.bandaged_state import model


@lru_cache(maxsize=5)
def geometry(kind='burr_cube'):
    return BandageLayoutGeometry(kind)


class BandageLayoutGeometry:
    def __init__(self,kind):
        self.grid=model(kind)
        shapes=[[tuple(sorted(transform_frame(f,h) for h in unit)) for f in ROTATIONS] for unit in self.grid.units]
        self.shapes=tuple(sorted({shape for row in shapes for shape in row}))
        index={shape:i for i,shape in enumerate(self.shapes)}
        self.positions=tuple(tuple(index[s] for s in row) for row in shapes)
        self.bits=tuple(tuple(1<<i for i in row) for row in self.positions)
        poses={f:i for i,f in enumerate(ROTATIONS)}
        self.inverse=tuple(poses[tuple(zip(*f))] for f in ROTATIONS)
        self.product=tuple(tuple(poses[tuple(transform_frame(a,v) for v in b)] for b in ROTATIONS) for a in ROTATIONS)
        base=self.grid.base
        homes=sorted(base.cubies,key=lambda h:(-len(base.cubies[h].stickers),h))
        self.atoms=tuple((h,n,c) for h in homes for n,c in sorted(base.cubies[h].stickers.items()))
        slots={(h,n):i for i,(h,n,c) in enumerate(self.atoms)}
        self.homes=tuple(tuple(i for i,(h,n,c) in enumerate(self.atoms) if h in unit) for unit in self.grid.units)
        self.images=tuple(tuple(tuple(slots[transform_frame(f,self.atoms[i][0]),transform_frame(f,self.atoms[i][1])]
                                      for i in indices) for f in ROTATIONS) for indices in self.homes)

    def key(self,state):
        result=0
        for u,v in enumerate(state):result|=self.bits[u][v-(u%8)*24]
        return result

    def loop(self,child,representative):
        """Effect of reaching child, then reversing the representative path.

        Both endpoints have identical domino geometry. The inverse rigid
        frame at each occupied domino maps the child back to the root.
        """
        backwards={self.positions[u][v-(u%8)*24]:self.inverse[v-(u%8)*24] for u,v in enumerate(representative)}
        result=[0]*len(self.atoms)
        for u,v in enumerate(child):
            pose=v-(u%8)*24
            dest=self.product[backwards[self.positions[u][pose]]][pose]
            for source,target in zip(self.homes[u],self.images[u][dest]):result[source]=target
        return bytes(result)


def inverse_word(word):
    return tuple(m if m.endswith('2') else m[:-1] if m.endswith("'") else m+"'" for m in reversed(word))


@lru_cache(maxsize=5)
def assets(kind='burr_cube'):
    folder=Path(__file__).parent/'data'
    name=kind.removesuffix('_cube')
    try:
        raw=(folder/(name+'_shapes.bin')).read_bytes()
        size=struct.unpack_from('<I',raw,4)[0];header=json.loads(raw[8:8+size]);blob=zlib.decompress(raw[8+size:])
        group=json.loads(zlib.decompress((folder/(name+'_group.bin')).read_bytes()))
    except (OSError,ValueError,struct.error,zlib.error):raise ValueError('bandage.search_table') from None
    fingerprint=geometry(kind).grid.fingerprint
    if (raw[:4]!=b'BS01' or group.get('version')!=1 or group.get('kind')!=kind
        or header.get('geometry')!=fingerprint or group.get('geometry')!=fingerprint
        or header.get('count',0)*(header.get('key_bytes',14)+5)!=len(blob)):raise ValueError('bandage.search_table')
    return header,blob,group


def locate(key,header,blob):
    width=header.get('key_bytes',14)
    target=key.to_bytes(width,'big');lo=0;hi=header['count']
    while lo<hi:
        mid=(lo+hi)//2;value=blob[mid*width:mid*width+width]
        if value<target:lo=mid+1
        else:hi=mid
    return lo if lo<header['count'] and blob[lo*width:lo*width+width]==target else None


def _layout_return(grid, index, header, blob):
    word = []
    count = header['count']
    width = header.get('key_bytes', 14)
    while True:
        parent = struct.unpack_from('<I', blob, count * width + index * 4)[0]
        if parent == 0xffffffff:
            return tuple(word)
        move = blob[count * (width + 4) + index]
        word.extend(inverse_word((grid.moves[move],)))
        index = parent


@lru_cache(maxsize=9)
def _colour_rows(kind, enriched):
    import numpy as np
    from solver.fixed_slot_routes import RouteRow

    _, _, data = assets(kind)
    table = []
    alternatives = data.get('alternate_transversals') if enriched else None
    if alternatives is None:
        alternatives = ({},) * len(data['base'])
    for point, row, extra in zip(data['base'], data['transversals'], alternatives):
        entries = (*row.items(), *extra.items())
        targets = tuple(int(index) for index, _ in entries)
        actions = np.asarray([entry['permutation'] for _, entry in entries], dtype=np.uint8)
        words = tuple(inverse_word(entry['word']) for _, entry in entries)
        table.append(RouteRow(point, (), actions, np.asarray(targets, dtype=np.intp),
                              np.fromiter(map(len, words), dtype=np.int32), words))
    return tuple(table)


def _other_routes(cube, g, start, header, blob, data, prefix, current, best, cancel):
    import numpy as np
    from cube.notation import parse_move_full
    from solver.cuboid_search import packed_turn
    from solver.fixed_slot_routes import _beam
    from solver.bandaged_cube import _combine_bandaged

    grid = g.grid
    goal = np.fromiter((ord(c) for _, _, c in g.atoms), dtype=np.uint8)
    atom_indices = {parse_move_full(token): i for i, token in enumerate(grid.moves)}
    opens = [(start, ())]
    for state, move in grid.children(start):
        opens.append((state, (grid.moves[move],)))
    for state, lead in tuple(opens[1::2]):
        opens.extend((child, (*lead, grid.moves[m])) for child, m in grid.children(state)
                     if grid.moves[m][0] != lead[-1][0])
    plans = {bytes(map(ord, current)): prefix}
    for state, word in opens[:120]:
        if cancel and cancel():
            raise InterruptedError()
        index = locate(g.key(state), header, blob)
        if index is None:
            continue
        tail = _layout_return(grid, index, header, blob)
        for token in tail:
            state = packed_turn(state, grid.actions[atom_indices[parse_move_full(token)]])
        colours = bytearray(len(goal))
        for unit, encoded in enumerate(state):
            pose = encoded - (unit % 8) * 24
            for home, slot in zip(g.homes[unit], g.images[unit][pose]):
                colours[slot] = int(goal[home])
        key = bytes(colours)
        route = tuple(_combine_bandaged(word + tail))
        if key not in plans or len(route) < len(plans[key]):
            plans[key] = route
    shortlist = sorted(plans.items(), key=lambda item: len(item[1]) +
                       2 * sum(actual != expected for actual, expected in zip(item[0], goal)))[:48]
    variants = [(colors, word, influence) for colors, word in shortlist for influence in (0, 4, 9)]
    states = np.asarray([np.frombuffer(state, dtype=np.uint8) for state, _, _ in variants])
    costs = np.fromiter((len(word) for _, word, _ in variants), dtype=np.int32)
    weights = np.fromiter((influence for _, _, influence in variants), dtype=np.int32)
    # Score old and enriched rows separately so a new formula cannot crowd
    # out routes with more opportunities for physical cancellation.
    families = (False, True) if data.get('alternate_transversals') else (False,)
    finalists = [tuple(best)]
    for enriched in families:
        rows = _colour_rows(cube.puzzle_kind, enriched)
        candidates = []
        for group, choices in _beam(rows, goal, states, costs, weights, 7, cancel):
            word = variants[group][1] + tuple(move for row, choice in zip(rows, choices) for move in row.words[choice])
            candidates.append(tuple(_combine_bandaged(word)))
        finalists.extend(sorted(dict.fromkeys(candidates), key=len)[:3])
    if cube.n == 4:
        from solver.bandaged_routes import shorten_grid_path
        from solver.solver_n import _compress

        expanded = []
        for word in dict.fromkeys(finalists):
            shorter = shorten_grid_path(cube, word, cancel)
            expanded.extend((word, shorter, tuple(_compress(shorter, 4, inner_turns=True))))
        finalists = expanded
    for word in sorted(dict.fromkeys(finalists), key=len):
        if cancel and cancel():
            raise InterruptedError()
        trial = cube.clone()
        try:
            trial.apply_moves(word)
        except ValueError:
            continue
        if trial.is_solved():
            return word
    return best


def solve_bandage_reduction(cube,cancel=None,seconds=None):
    if cancel and cancel():raise InterruptedError()
    if cube.is_solved():return []
    g=geometry(cube.puzzle_kind);header,blob,data=assets(cube.puzzle_kind);grid=g.grid
    work=cube.clone();work.history=[];state=grid.encode(work)
    index=locate(g.key(state),header,blob)
    if index is None:raise ValueError('bandage.state_unreachable')
    prefix=_layout_return(grid,index,header,blob)
    for move in prefix:
        if cancel and cancel():raise InterruptedError()
        work.apply_move(move)
    if g.key(grid.encode(work))!=header['root']:raise ValueError('bandage.search_replay')
    wanted=tuple(c for h,n,c in g.atoms)
    colours=tuple(work.cubies[h].stickers[n] for h,n,c in g.atoms)
    begun=monotonic();nodes=0;seen=set()
    def visit(level,current):
        nonlocal nodes
        if cancel and cancel():raise InterruptedError()
        nodes+=1
        if seconds is not None and monotonic()-begun>seconds:raise ValueError('rigid.search_limit')
        if current==wanted:return ()
        if level==len(data['base']) or (level,current) in seen:return None
        if len(seen)<12000:seen.add((level,current))
        point=data['base'][level];following=[]
        for beta,entry in data['transversals'][level].items():
            if current[int(beta)]!=wanted[point]:continue
            child=tuple(current[i] for i in entry['permutation'])
            following.append((sum(a!=b for a,b in zip(child,wanted)),len(entry['word']),int(beta),child,entry))
        for _,_,beta,child,entry in sorted(following):
            tail=visit(level+1,child)
            if tail is not None:return (entry,)+tail
        return None
    factors=visit(0,colours)
    if factors is None:raise ValueError('bandage.state_unreachable')
    word=list(prefix)+[m for entry in factors for m in inverse_word(entry['word'])]
    if len(word) > 18 and seconds is None:
        word = _other_routes(cube, g, state, header, blob, data, prefix, colours, word, cancel)
    replay=cube.clone()
    for move in word:
        if cancel and cancel():raise InterruptedError()
        replay.apply_move(move)
    if not replay.is_solved():raise ValueError('bandage.search_replay')
    return word
