"""Pure three-cycle reduction for the movable orbits of high-order minxes."""
from array import array
from collections import OrderedDict, deque
from functools import lru_cache
from math import gcd
import random
from time import monotonic

import numpy as np

from cube.polyhedral import PolyhedralPuzzle, Move, dot, solved_colors
from solver.polyhedral import (compose,inverse,apply_word,inverse_word,simplify,
                              piece_orbits,identify,solve_minx)
from solver.nxn_orbits import three_cycles


# A pure three-cycle commutator is eight moves before cancellations.
_SHORT_PRIMITIVE = 8

# Optional per-orbit trace used by the benchmarks; disabled by default.
_STAGE_TRACE = None


def begin_stage_trace():
    global _STAGE_TRACE
    _STAGE_TRACE = []
    return _STAGE_TRACE


def end_stage_trace():
    global _STAGE_TRACE
    log = _STAGE_TRACE
    _STAGE_TRACE = None
    return log


def _trace_orbit(orbit, word):
    if _STAGE_TRACE is not None:
        _STAGE_TRACE.append({"orbit": len(orbit), "moves": len(word)})


def ordered_cap_turns(cube, start, goal, cancel=None):
    """Order independent fixed corner-cap turns by their effect on the other pieces."""
    geometry = cube.geometry
    spins = []
    for axis, layers in enumerate(geometry.layers):
        cap = next((list(geometry.pieces[i]) for i in layers[0] if len(geometry.pieces[i]) == 3), [])
        if not cap:
            continue
        step = geometry.spec.step(axis)
        for amount in range(0, geometry.spec.turn_order, step):
            move = Move(axis, 0, amount)
            pullback = np.asarray(geometry.inverse_permutation(move), dtype=np.intp)
            if np.array_equal(start[pullback[cap]], goal[cap]):
                if amount:
                    spins.append((move, pullback))
                break
        else:
            raise ValueError('Invalid corner-cap orientation')
    candidates = [(start, (), (1 << len(spins)) - 1)]
    for _ in spins:
        if cancel and cancel():
            raise InterruptedError()
        options = {}
        for state, word, unused in candidates:
            for i, (move, pullback) in enumerate(spins):
                if unused & (1 << i):
                    child = state[pullback]
                    options.setdefault(child.tobytes(), (child, (*word, move), unused ^ (1 << i)))
        candidates = sorted(options.values(), key=lambda row: np.count_nonzero(row[0] != goal))[:10]
    return tuple((state, word) for state, word, _ in candidates[:3])


def projected_orbit_word(start, goal, words, pulls, costs, cancel, *, turn_order=3, width=20, depth=7):
    """Keep a small beam scored by physical turns and the remaining misplaced panels."""
    if np.array_equal(start, goal):
        return ()
    seen = {start.tobytes(): 0}
    states = start[None, :]
    prefixes = [()]
    prices = np.zeros(1, dtype=np.int16)
    best = None
    for _ in range(depth):
        if cancel and cancel():
            raise InterruptedError()
        children = states[:, pulls]
        mismatch = np.count_nonzero(children != goal, axis=2)
        total = prices[:, None] + costs
        for parent, turn in zip(*np.nonzero(mismatch == 0)):
            word = simplify(prefixes[parent] + words[turn], turn_order)
            if best is None or len(word) < len(best):
                best = word
        score = (total + 3 * mismatch).ravel()
        shortlist = min(len(score), width * 16)
        selected = np.argpartition(score, shortlist - 1)[:shortlist]
        following, next_words, next_prices = [], [], []
        for item in sorted(selected, key=lambda i: (score[i], i)):
            parent, turn = divmod(int(item), len(words))
            if not mismatch[parent, turn]:
                continue
            cost = int(total[parent, turn])
            if best is not None and cost >= len(best):
                continue
            child = children[parent, turn]
            key = child.tobytes()
            if cost >= seen.get(key, float('inf')):
                continue
            seen[key] = cost
            following.append(child)
            next_words.append(prefixes[parent] + words[turn])
            next_prices.append(cost)
            if len(following) == width:
                break
        if not following:
            break
        states = np.asarray(following)
        prefixes = next_words
        prices = np.asarray(next_prices, dtype=np.int16)
    return best


def _outside_order(perm,target,cycle_order=3):
    seen=set(target)
    result=1
    for i in range(len(perm)):
        if i in seen:
            continue
        j=i
        length=0
        while j not in seen:
            seen.add(j)
            length+=1
            j=perm[j]
        if length>1:
            result=result*length//gcd(result,length)
            if result%cycle_order==0 or result>60:
                return 0
    return result


def _return_order(perm,must_return,cycle_order=3):
    """Smallest exponent that fixes every sticker in ``must_return``.

    The complement of ``must_return`` may move freely, so unlike
    ``_outside_order`` only the cycles touching guarded stickers contribute.
    Returns zero when no such exponent can yield the requested cycle length.
    """
    seen=set()
    result=1
    for start in must_return:
        if start in seen:
            continue
        j=start
        length=0
        while j not in seen:
            seen.add(j)
            length+=1
            j=perm[j]
        if length>1:
            result=result*length//gcd(result,length)
            if result%cycle_order==0 or result>60:
                return 0
    return result


def primitives(cube,targets,cancel=None,progress=None,anchor_axis=0,use_prepared=True,
               deep=False,protected=None):
    """Find a cycle whose complete sticker support is one target orbit.

    ``deep`` also tries two-move outer commutator words. It is used by the
    offline asset builders where extra search time is free; solving keeps the
    single-move search for responsiveness.

    ``protected`` optionally maps each target index to the stickers that the
    macro must leave fixed. Piece orbits are invariant under every legal turn,
    so a macro that fixes the stickers of already-solved orbits stays valid
    under any conjugate: ``g**-1 P g`` fixes those orbits because ``g`` merely
    permutes them. This lets later stages tolerate macros that disturb the
    still-unsolved orbits, which are much shorter than fully isolated cycles.
    When omitted, a macro must fix every sticker outside its own orbit.
    """
    if cancel and cancel():
        raise InterruptedError()
    if use_prepared:
        if cube.puzzle_kind in ('dino_skewb','dayan_dino_skewb'):
            from solver.dino_skewb import prepared_cycles
            prepared=prepared_cycles(cube,targets)
        elif cube.puzzle_kind in ('mosaic','tins'):
            from solver.mosaic import prepared_cycles
            prepared=prepared_cycles(cube,targets)
        elif cube.puzzle_kind=='super_ivy':
            from solver.super_ivy import prepared_cycles
            prepared=prepared_cycles(cube,targets)
        elif cube.puzzle_kind=='fto':
            from solver.fto import prepared_cycles
            prepared=prepared_cycles(cube,targets)
        else:
            from solver.lattice_data import primitives_for
            prepared=primitives_for(cube,targets)
        if prepared is not None:
            return prepared
    g=cube.geometry
    turn_order=g.spec.turn_order
    identity=tuple(range(len(g.stickers)))
    npices=len(g.pieces)
    pending=set(targets)
    orbit_arrays={i: np.asarray(targets[i],dtype=np.int64) for i in targets}
    first_pieces=np.asarray([g.pieces[i][0] for i in range(npices)],dtype=np.int64)
    sticker_piece=np.asarray([g.stickers[s].piece for s in range(len(g.stickers))],dtype=np.int64)
    _ap_cache={}

    def _atom_piece(m):
        a=_ap_cache.get(m)
        if a is None:
            pn=np.asarray(g.permutation(m),dtype=np.int64)
            a=sticker_piece[pn[first_pieces]]
            _ap_cache[m]=a
        return a

    def _word_piece(word):
        arr=None
        for m in word:
            pa=_atom_piece(m)
            arr=pa if arr is None else pa[arr]
        return arr

    def _inv_np(a):
        inv=np.empty(len(a),dtype=np.int64)
        inv[a]=np.arange(len(a),dtype=np.int64)
        return inv
    found={}
    deferred=[]
    transports={}
    target_stickers={i:{s for p in orbit for s in g.pieces[p]}
                     for i,orbit in targets.items()}
    custom=protected is not None
    if custom:
        fixed={i:set(protected.get(i,())) for i in targets}
    else:
        all_stickers=set(range(len(g.stickers)))
        fixed={i:all_stickers-target_stickers[i] for i in targets}
    atoms=cube.moves()
    perms={m:g.permutation(m) for m in atoms}
    inv_perms={m:inverse(perms[m]) for m in atoms}
    # A native generator that is already a pure three-cycle on a target orbit
    # (e.g. a Dino Cube corner turn acting on its edge orbit) is the shortest
    # possible primitive: one move instead of an eight-move commutator.
    atom_point={m:[g.stickers[perms[m][slots[0]]].piece for slots in g.pieces]
                for m in atoms}
    for index in tuple(pending):
        orbit=targets[index]
        for m in atoms:
            point=atom_point[m]
            moved=[i for i in orbit if point[i]!=i]
            if len(moved)!=3 or any(point[i] not in moved for i in moved):
                continue
            if any(perms[m][s]!=s for s in fixed[index]):
                continue
            origin=moved[0]
            second=point[origin]
            third=point[second]
            if point[third]!=origin:
                continue
            found[index]=((m,),(origin,second,third))
            pending.discard(index)
            break
    if not pending:
        return found
    bp_cache=OrderedDict()
    # A record can hold both forward/inverse piece arrays and full sticker
    # permutations. Thousands of inner words otherwise retain hundreds of MB.
    bp_limit=max(1,min(128,8*1024*1024//max(1,16*(npices+len(g.stickers)))))
    # Two centre families can belong to opposite sets of faces. Searching with
    # one face as the outer commutator turn misses its opposite family, so the
    # antipode of the anchor is included for FTO and for the offline deep scan.
    anchors={anchor_axis}
    if cube.puzzle_kind=='fto' or deep:
        anchors.update(i for i,axis in enumerate(g.spec.axes)
                       if dot(g.spec.axes[anchor_axis],axis)<-.99)
    if cube.puzzle_kind=='football':
        # Pentagon and hexagon turns have different orders. Centre cycles
        # in one family cannot all be discovered with the other's anchor.
        anchors.update((0,12))
    elif cube.puzzle_kind in ('blossom', 'petal_icosahedron', 'petal_icosahedron_nocentre','petal_tetrahedron','petal_tetrahedron_nocentre'):
        # Each edge turn reaches only two of the six ten-petal orbits.
        anchors.update(range(len(g.spec.axes)))
    adjacent={i:{j for j,axis in enumerate(g.spec.axes)
                 if .05<abs(dot(g.spec.axes[i],axis))<.8}
              for i in range(len(g.spec.axes))}
    # Outer commutator words. Length one is the original coverage; length two
    # reaches centre orbits (e.g. War Drum drumsides) whose shortest isolating
    # commutator needs an outer pair on antipodal axes.
    outers=[(a,) for a in atoms if a.axis in anchors]
    if deep:
        outers.extend((a1,a2) for a1 in atoms if a1.axis in anchors for a2 in atoms)
    outer_cache={}
    # Inner commutator words. Length one is the plain commutator [a,b], which
    # isolates some orbits (e.g. a deep centre band) that no conjugated
    # three-move inner word reaches in eight moves. Length two and the
    # conjugated three-move word keep the original coverage.
    def candidates():
        for outer in outers:
            last_axis=outer[-1].axis
            for b in atoms:
                if b.axis not in adjacent[last_axis]:
                    continue
                yield outer,(b,)
                for c in atoms:
                    # Same-axis inner pairs are needed by deep centre bands.
                    yield outer,(b,c)
                    if c.axis==b.axis:
                        continue
                    for power in range(1,g.spec.order(b.axis)):
                        amount=power*g.spec.step(b.axis)
                        yield outer,(Move(b.axis,b.layer,amount),c,
                                     Move(b.axis,b.layer,turn_order-amount))
    candidate_count=sum(1+len(atoms)+sum(c.axis!=b.axis for c in atoms)*(g.spec.order(b.axis)-1)
                        for outer in outers for b in atoms if b.axis in adjacent[outer[-1].axis])
    for step,(outer,bw) in enumerate(candidates()):
        if step%32==0:
            if cancel and cancel():
                raise InterruptedError()
            if progress:
                progress(step,candidate_count)
        orec=outer_cache.get(outer)
        if orec is None:
            opp_np=_word_piece(outer)
            orec=[opp_np,_inv_np(opp_np),None,None]
            outer_cache[outer]=orec
        opp_np,invopp_np,op,invop=orec
        brec=bp_cache.get(bw)
        if brec is None:
            bpp_np=_word_piece(bw)
            brec=[bpp_np,_inv_np(bpp_np),None,None]
            if len(bp_cache)>=bp_limit:
                bp_cache.popitem(last=False)
            bp_cache[bw]=brec
        else:
            bp_cache.move_to_end(bw)
        bpp_np,invbpp_np,bp,invbp=brec
        # Screen with the cheap piece-level commutator first; the full sticker
        # word is only built for candidates that actually cycle a target orbit.
        if pending:
            pp_np=invbpp_np[invopp_np[bpp_np[opp_np]]]
            hit=False
            for index in pending:
                oarr=orbit_arrays[index]
                imgs=pp_np[oarr]
                mask=imgs!=oarr
                cnt=int(mask.sum())
                if cnt not in (3,5):
                    continue
                if np.array_equal(np.sort(imgs[mask]),np.sort(oarr[mask])):
                    hit=True
                    break
            if not hit:
                continue
            point_perm=tuple(int(x) for x in pp_np)
        if orec[2] is None:
            orec[2]=apply_word(g,outer)
            orec[3]=inverse(orec[2])
        op,invop=orec[2],orec[3]
        if brec[2] is None:
            brec[2]=apply_word(g,bw)
            brec[3]=inverse(brec[2])
        bp,invbp=brec[2],brec[3]
        p=compose(compose(compose(op,bp),invop),invbp)
        packed=None
        for index in tuple(pending):
            orbit=targets[index]
            moved=[i for i in orbit if point_perm[i]!=i]
            if len(moved) not in (3,5) or any(point_perm[i] not in moved for i in moved):
                continue
            cycle_order=len(moved)
            order=_return_order(p,fixed[index],cycle_order)
            macro=outer+bw+inverse_word(outer,turn_order)+inverse_word(bw,turn_order)
            if not order:
                if cycle_order==3 and not custom:
                    # Deferred full permutations dominated mobile RAM: each
                    # tuple also kept thousands of boxed inverse indices alive.
                    # A compact array preserves every candidate and its order.
                    if packed is None:
                        packed=array('H' if len(p)<=65536 else 'I',p)
                    deferred.append((index,packed,macro))
                continue
            powered=identity
            for _ in range(order):
                powered=compose(powered,p)
            if any(powered[i]!=i for i in fixed[index]):
                continue
            word=simplify(macro*order,turn_order)
            if cycle_order==5:
                converted=False
                for atom in atoms:
                    q=perms[atom]
                    conjugate=compose(compose(q,powered),inverse(q))
                    comm=compose(compose(compose(powered,conjugate),inverse(powered)),inverse(conjugate))
                    trip=[i for i in orbit if g.stickers[comm[g.pieces[i][0]]].piece!=i]
                    if len(trip)!=3:
                        continue
                    conjugate_word=(atom,)+word+(atom.inverse(turn_order),)
                    word=simplify(word+conjugate_word+inverse_word(word,turn_order)+
                                  inverse_word(conjugate_word,turn_order),turn_order)
                    powered=comm
                    moved=trip
                    converted=True
                    break
                if not converted:
                    continue
            origin=moved[0]
            second=g.stickers[powered[g.pieces[origin][0]]].piece
            third=g.stickers[powered[g.pieces[second][0]]].piece
            if g.stickers[powered[g.pieces[third][0]]].piece!=origin:
                continue
            current=found.get(index)
            if current is None or len(word)<len(current[0]):
                found[index]=(word,(origin,second,third))
                # A pure three-cycle commutator is about eight moves; keep
                # scanning while any orbit still lacks a compact macro. The
                # offline deep scan never stops early so a later, shorter
                # macro (e.g. a four-move commutator) can still be picked up.
                if len(word)<=_SHORT_PRIMITIVE and not deep:
                    pending.discard(index)
        if not pending:
            return found
    # Some centre commutators also cycle a shallower centre orbit. Once that
    # orbit has its own pure cycle, cancel its action to isolate the new one.
    # A deep search can find a direct but longer macro first, so re-check any
    # orbit whose best is still longer than a compact commutator. Runtime
    # solving keeps the original, cheaper pass.
    if deep:
        pending={index for index in targets if index not in found
                 or len(found[index][0])>_SHORT_PRIMITIVE}
    else:
        pending={index for index in targets if index not in found}
    while pending:
        changed=False
        for index,p,word in deferred:
            if index not in pending:
                continue
            power=1
            seen=set()
            bad=False
            for start in range(len(p)):
                if start in seen:
                    continue
                length=0
                j=start
                while j not in seen:
                    seen.add(j)
                    length+=1
                    j=p[j]
                if length>1 and length%3:
                    power=power*length//gcd(power,length)
                elif length>3:
                    bad=True
            if bad or power%3==0 or power>60:
                continue
            powered=identity
            for _ in range(power):
                powered=compose(powered,p)
            affected={i for i,orbit in targets.items() if i!=index and
                      any(powered[s]!=s for home in orbit for s in g.pieces[home])}
            outside={s for s in range(len(p)) if powered[s]!=s and
                     s not in target_stickers[index]}
            if not affected.issubset(found):
                continue
            allowed=set().union(*(target_stickers[i] for i in affected))
            if not outside.issubset(allowed):
                continue
            corrected=list(word*power)
            for other in affected:
                orbit=targets[other]
                indexes={home:i for i,home in enumerate(orbit)}
                destination=[None]*len(orbit)
                for home in orbit:
                    pos=g.stickers[powered[g.pieces[home][0]]].piece
                    destination[indexes[pos]]=indexes[home]
                cycles=three_cycles(destination)
                primitive,base=found[other]
                if other not in transports:
                    # A predecessor tree scales cubically with orbit size.
                    # Keep only two trees while discovering centre macros,
                    # rather than one for every high-order centre orbit.
                    if len(transports)>=2:
                        transports.pop(next(iter(transports)))
                    transports[other]=Transports(cube,orbit,base,cancel)
                for cycle in cycles:
                    path=transports[other].path(tuple(orbit[j] for j in cycle))
                    correction=inverse_word(path,turn_order)+primitive+path
                    powered=compose(powered,apply_word(g,correction))
                    corrected.extend(correction)
            if any(powered[s]!=s for s in fixed[index]):
                continue
            moved=[home for home in targets[index]
                   if g.stickers[powered[g.pieces[home][0]]].piece!=home]
            if len(moved)!=3:
                continue
            a=moved[0]
            b=g.stickers[powered[g.pieces[a][0]]].piece
            c=g.stickers[powered[g.pieces[b][0]]].piece
            candidate=simplify(corrected,turn_order)
            if index not in found or len(candidate)<len(found[index][0]):
                found[index]=(candidate,(a,b,c))
            pending.discard(index)
            changed=True
            if not pending:
                return found
        if not changed:
            break
    missing=[index for index in pending if index not in found]
    if missing:
        raise ValueError('No independent three-cycle found for these orbits: '+str(sorted(missing)))
    return found


class Transports:
    """Compact predecessor tree on rotation classes of ordered orbit triples.

    A three-cycle (a b c) is the same action as its rotations (b c a) and
    (c a b), so every BFS state is folded to the smallest rotation. That folds
    the search space about threefold; the reconstructed word still lands on a
    rotation of the requested cycle, which realises the same permutation.

    Supplying the primitive adds its verified symmetric copies as starting
    states. This makes setup distance the minimum over those copies.
    """
    def __init__(self,cube,orbit,base,cancel=None,both_directions=False,*,primitive=None,
                 cycle_roots=None):
        g=cube.geometry
        index={p:i for i,p in enumerate(orbit)}
        self.size=len(orbit)
        identity=tuple(range(self.size))
        maps=[]
        moves=[]
        seen=set()
        for atom in cube.moves():
            # Every legal power is one playback step, including inverse turns.
            # Searching only positive turns makes e.g. a -72 degree setup
            # take four steps instead of one.
            for power in range(1,g.spec.order(atom.axis)):
                move=Move(atom.axis,atom.layer,power*g.spec.step(atom.axis))
                perm=g.permutation(move)
                orbit_perm=tuple(index[g.stickers[perm[g.pieces[p][0]]].piece] for p in orbit)
                if orbit_perm==identity or orbit_perm in seen:
                    continue
                seen.add(orbit_perm)
                maps.append(orbit_perm)
                moves.append(move)
        self.moves=tuple(moves)
        self.size2=self.size*self.size
        a,b,c=(index[p] for p in base)
        self.centre_goal=None
        self.roots={self._canon(a,b,c):(None,False)}
        if both_directions:
            self.roots[self._canon(a,c,b)]=(None,True)
        if primitive is not None:
            if cycle_roots is None:
                from solver.polyhedral_cycle_symmetry import rotated_cycles
                cycle_roots=rotated_cycles(cube,tuple(base),primitive,cancel)
            for target,word in cycle_roots:
                x,y,z=(index[p] for p in target)
                self.roots.setdefault(self._canon(x,y,z),(word,False))
                if both_directions:
                    self.roots.setdefault(self._canon(x,z,y),(word,True))
            if self.size<=96 and all(len(g.pieces[p])==1 for p in orbit):
                goal=solved_colors(cube)
                self.centre_goal=tuple(goal[g.pieces[p][0]] for p in orbit)
        self.index=index
        self.cancel=cancel
        self.order=g.spec.turn_order
        size=self.size
        total=size*size*size
        self.parents=np.full(total,-1,dtype=np.int32)
        self.via=np.full(total,-1,dtype=np.int16)
        for root in self.roots:
            self.parents[root]=root
        self._maps_np=np.asarray(maps,dtype=np.int64)
        self._frontier=np.asarray(list(self.roots),dtype=np.int64)

    def _expand(self):
        """Expand one BFS layer over rotation-folded triples (vectorised)."""
        frontier=self._frontier
        if frontier.size==0:
            return False
        size=self.size
        size2=self.size2
        parents=self.parents
        via=self.via
        a=frontier//size2
        b=(frontier//size)%size
        c=frontier%size
        chunks=[]
        for j,perm in enumerate(self._maps_np):
            if self.cancel is not None and self.cancel():
                raise InterruptedError()
            pa=perm[a]; pb=perm[b]; pc=perm[c]
            e0=pa*size2+pb*size+pc
            e1=pb*size2+pc*size+pa
            e2=pc*size2+pa*size+pb
            nxt=np.minimum(np.minimum(e0,e1),e2)
            mask=parents[nxt]<0
            if mask.any():
                dst=nxt[mask]
                parents[dst]=frontier[mask]
                via[dst]=j
                chunks.append(dst)
        self._frontier=(np.unique(np.concatenate(chunks)) if chunks
                        else np.empty(0,dtype=np.int64))
        return True

    def _canon(self,a,b,c):
        size=self.size
        size2=self.size2
        e0=a*size2+b*size+c
        e1=b*size2+c*size+a
        e2=c*size2+a*size+b
        return e0 if e0<=e1 and e0<=e2 else (e1 if e1<e2 else e2)

    def _transport(self,target,deadline=None):
        index=self.index
        parents=self.parents
        code=self._canon(*(index[p] for p in target))
        layers=0
        while parents[code]<0:
            if self.cancel is not None and self.cancel():
                raise InterruptedError()
            if not self._expand():
                raise ValueError('The requested three-cycle is not in this orbit')
            layers+=1
            if self.cancel is not None and layers%16==0 and self.cancel():
                raise InterruptedError()
            if deadline is not None and layers%4==0 and monotonic()>=deadline:
                raise TimeoutError('Optional transport search budget reached')
        via=self.via
        moves=self.moves
        word=[]
        append=word.append
        while parents[code]!=code:
            append(moves[via[code]])
            code=parents[code]
        return tuple(reversed(word)),self.roots[code]

    def path(self,target):
        """Forward-only setup, retained for offline formula builders."""
        if len(self.roots)>1:
            raise ValueError('Use conjugate() when both cycle directions are enabled')
        return self._transport(target)[0]

    def conjugate(self,target,primitive,deadline=None,simplify_result=True):
        """Choose a shortest setup to either orientation of the base cycle.

        ``simplify_result`` can be disabled by callers that simplify the whole
        concatenated plan once; the concatenation is equivalent and avoids a
        per-cycle simplify pass.
        """
        path,(rotated,reverse)=self._transport(target,deadline)
        order=self.order
        macro=primitive if rotated is None else rotated
        if reverse:
            macro=inverse_word(macro,order)
        word=inverse_word(path,order)+macro+path
        return simplify(word,order) if simplify_result else word


def joined_length(prefix,suffix,order):
    """Exact simplified join length for two already simplified move words.

    Only the touching axis blocks can change. Fully cancelled blocks expose
    the next boundary; untouched prefixes need no copying or rescanning.
    """
    left=len(prefix)
    right=0
    while left and right<len(suffix) and prefix[left-1].axis==suffix[right].axis:
        axis=prefix[left-1].axis
        layers={}
        while left and prefix[left-1].axis==axis:
            left-=1
            move=prefix[left]
            layers[move.layer]=(layers.get(move.layer,0)+move.amount)%order
        while right<len(suffix) and suffix[right].axis==axis:
            move=suffix[right]
            layers[move.layer]=(layers.get(move.layer,0)+move.amount)%order
            right+=1
        count=sum(bool(amount) for amount in layers.values())
        if count:
            return left+count+len(suffix)-right
    return left+len(suffix)-right


def orbit_word(transports,orbit,destination,primitive,prefix=(),alternatives=True,
               search_budget=0.08):
    """Compare equivalent orbit solutions by their joined playback length."""
    best=_labelled_orbit_word(transports,orbit,destination,primitive,prefix,
                              alternatives,search_budget)
    if not best or not alternatives or transports.centre_goal is None or search_budget<=0:
        return best

    from solver.centre_assignments import centre_assignments
    prefix=simplify(prefix,transports.order)
    physical_cost = getattr(transports, 'physical_cost', None)
    cost_of = physical_cost or (lambda word: joined_length(prefix, word, transports.order))
    best_cost=cost_of(best)
    for candidate in centre_assignments(transports.centre_goal,destination,transports.cancel):
        word=_labelled_orbit_word(transports,orbit,candidate,primitive,prefix,
                                  True,max(.005,search_budget*.35))
        cost=cost_of(word)
        if cost<best_cost:
            best,best_cost=word,cost
    return best


def _labelled_orbit_word(transports,orbit,destination,primitive,prefix,alternatives,
                         search_budget):
    """Compare a few equivalent decompositions, keeping the original as fallback.

    Relabel before splitting into three-cycles, then map back to actual pieces.
    This changes pivots and processing order without changing the requested
    position permutation. Alternative plans are used for single-colour pieces;
    their labels have no additional sticker-orientation constraints.
    """
    size=len(orbit)
    order=transports.order
    cancel=transports.cancel

    def plan(labels,deadline=None,reverse=False):
        ids={old:new for new,old in enumerate(labels)}
        permutation=[ids[destination[old]] for old in labels]
        if reverse:
            permutation=inverse(permutation)
        word=[]
        for cycle in three_cycles(permutation):
            if cancel and cancel():
                raise InterruptedError()
            if deadline is not None and monotonic()>=deadline:
                raise TimeoutError('Optional orbit planning budget reached')
            target=tuple(orbit[labels[i]] for i in cycle)
            word.extend(transports.conjugate(target,primitive,deadline,
                                             simplify_result=False))
        if reverse:
            word=inverse_word(word,order)
        return simplify(word,order)

    labels=tuple(range(size))
    best=plan(labels)
    if not alternatives or not best:
        return best
    prefix=simplify(prefix,order)
    physical_cost = getattr(transports, 'physical_cost', None)
    cost_of = physical_cost or (lambda word: joined_length(prefix, word, order))
    best_cost=cost_of(best)
    deadline=monotonic()+max(0.0,search_budget)
    variants=(tuple(reversed(labels)),labels[size//3:]+labels[:size//3],
              labels[2*size//3:]+labels[:2*size//3])
    seen={labels}
    current=labels
    current_cost=best_cost
    for variant in variants:
        if variant in seen:
            continue
        seen.add(variant)
        try:
            candidate=plan(variant,deadline)
        except TimeoutError:
            break
        cost=cost_of(candidate)
        if cost<best_cost:
            best,best_cost=candidate,cost
        if cost<current_cost:
            current,current_cost=variant,cost

    # Decomposing the inverse permutation and then reversing the whole word
    # gives the same target action with different pivot/setup cancellations.
    # Compare within the existing time budget and keep only an improvement.
    for variant in (labels,current):
        try:
            candidate=plan(variant,deadline,reverse=True)
        except TimeoutError:
            break
        cost=cost_of(candidate)
        if cost<best_cost:
            best,best_cost=candidate,cost

    # A different relabelling changes how the same permutation is split into
    # three-cycles. Search nearby relabellings so adjacent conjugates can
    # cancel or combine after move simplification. This matters most for the
    # high-order Skewb singleton-centre orbits, where each orbit needs several
    # long setup conjugates. The fixed seed keeps proposal order stable;
    # a wall-clock budget can change how many proposals are evaluated.
    seed=0
    for i,value in enumerate(destination):
        seed=(seed*131+int(value)+i*17)&0xffffffff
    rng=random.Random(seed)
    while monotonic()<deadline:
        changed=list(current)
        # Small relabelling moves explore nearby decompositions; occasional
        # full shuffles escape a local minimum.
        if rng.random()<0.12:
            rng.shuffle(changed)
        else:
            for _ in range(1+(rng.random()<0.25)):
                a,b=rng.sample(range(size),2)
                changed[a],changed[b]=changed[b],changed[a]
        variant=tuple(changed)
        if variant in seen:
            continue
        seen.add(variant)
        try:
            candidate=plan(variant,deadline)
        except TimeoutError:
            break
        cost=cost_of(candidate)
        if cost<best_cost:
            best,best_cost=candidate,cost
        # A modest annealing chance prevents the search from stopping at the
        # first local minimum while preserving a strict best-so-far result.
        if cost<=current_cost or rng.random()<0.08:
            current,current_cost=variant,cost
    _trace_orbit(orbit,best)
    return best


@lru_cache(maxsize=4)
def _oriented_triples(size):
    # Two directions per unordered triple, with the smallest index first.
    a, b, c = np.ogrid[:size, :size, :size]
    triples = np.argwhere((a < b) & (a < c) & (b != c))
    triples.setflags(write=False)
    return triples


def _cycle_splits(destination, triples):
    """Find three-cycles that reduce the minimum remaining cycle count by one."""
    size = len(destination)
    cycle = np.full(size, -1, dtype=np.intp)
    index = np.empty(size, dtype=np.intp)
    length = np.empty(size, dtype=np.intp)
    for first in range(size):
        if cycle[first] >= 0:
            continue
        point = first
        members = []
        while cycle[point] < 0:
            cycle[point] = first
            index[point] = len(members)
            members.append(point)
            point = destination[point]
        length[members] = len(members)

    a, b, c = triples.T
    ab, bc, ca = cycle[a] == cycle[b], cycle[b] == cycle[c], cycle[c] == cycle[a]
    da = (index[b] - index[a]) % length[a]
    db = (index[c] - index[b]) % length[b]
    dc = (index[a] - index[c]) % length[c]
    # A split leaves at least two odd fragments. A join sheds an odd
    # fragment from one even cycle and adds the remainder to the other.
    splitting = ab & bc & (da + db + dc == length[a]) & ((da % 2 + db % 2 + dc % 2) >= 2)
    even = (length[a] % 2 == 0) & (length[b] % 2 == 0) & (length[c] % 2 == 0)
    joining = even & ((ab & ~bc & (da % 2 != 0)) |
                      (bc & ~ca & (db % 2 != 0)) |
                      (ca & ~ab & (dc % 2 != 0)))
    return splitting | joining


def costed_cycle_word(transports, orbit, destination, primitive, fallback, prefix, budget=.12):
    """Choose cheaper pivot points while keeping the exact piece permutation."""
    if not fallback or not 5 <= len(orbit) <= 64:
        return fallback
    deadline = monotonic() + budget
    cancel = transports.cancel
    order = transports.order
    triples = _oriented_triples(len(orbit))
    a, b, c = triples.T
    codes = a * transports.size2 + b * transports.size + c
    parents = transports.parents
    seen = parents[codes] >= 0
    ids = np.flatnonzero(seen)
    cursor = codes[ids].copy()
    depth = np.zeros(len(cursor), dtype=np.intp)
    while len(cursor):
        if cancel and cancel():
            raise InterruptedError()
        if monotonic() >= deadline:
            return fallback
        next_cursor = parents[cursor]
        moving = next_cursor != cursor
        if not np.any(moving):
            break
        depth += moving
        cursor = next_cursor
    root_cost = {code: len(word) if word is not None else len(primitive)
                 for code, (word, _) in transports.roots.items()}
    root_lengths = np.zeros(len(parents), dtype=np.intp)
    for code, cost in root_cost.items():
        root_lengths[code] = cost
    estimate = np.zeros(len(triples), dtype=np.intp)
    estimate[ids] = 2 * depth + root_lengths[cursor]

    state = np.asarray(destination, dtype=np.intp).copy()
    goal = np.arange(len(state))
    prefix = simplify(prefix, order)
    word = ()
    while not np.array_equal(state, goal):
        if cancel and cancel():
            raise InterruptedError()
        if monotonic() >= deadline:
            return fallback
        unfinished = state != goal
        ids = ids[unfinished[a[ids]] & unfinished[b[ids]] & unfinished[c[ids]]]
        available = ids[_cycle_splits(state, triples[ids])]
        if not len(available):
            return fallback
        x, y, z = triples[available].T
        placed = ((state[z] == x).astype(int) + (state[x] == y) + (state[y] == z))
        choices = np.lexsort((-placed, estimate[available]))
        joined = simplify(prefix + word, order)
        best = None
        for i in choices[:16]:
            x, y, z = map(int, triples[available[i]])
            macro = transports.conjugate(tuple(orbit[p] for p in (x, y, z)), primitive, deadline)
            rank = joined_length(joined, macro, order), -int(placed[i])
            if best is None or rank < best[0]:
                best = rank, (x, y, z), macro
        _, (x, y, z), macro = best
        state[x], state[y], state[z] = state[z], state[x], state[y]
        word = simplify(word + macro, order)
    return word if joined_length(prefix, word, order) < joined_length(prefix, fallback, order) else fallback


def placing_cycle_word(transports, orbit, destination, primitive, fallback, prefix):
    """Search cycles that place a piece directly, including interchangeable centres."""
    size = len(orbit)
    centres = transports.centre_goal is not None
    goal = np.asarray(transports.centre_goal if centres else range(size))
    state = goal[list(destination)].copy()
    order = transports.order
    word = ()
    prefix = simplify(prefix, order)
    limit = joined_length(prefix, fallback, order)
    while np.any(state != goal):
        if transports.cancel and transports.cancel():
            raise InterruptedError()
        wrong = np.flatnonzero(state != goal)
        # x moves to y and fixes it. Any improving three-cycle has such a link.
        x, y = np.nonzero(state[:, None] == goal[wrong])
        y = wrong[y]
        spare = np.arange(size) if centres else wrong
        a, b, c = np.broadcast_arrays(x[:, None], y[:, None], spare)
        distinct = (a != b) & (a != c) & (b != c)
        a, b, c = a[distinct], b[distinct], c[distinct]
        codes = np.minimum.reduce(((a*size+b)*size+c, (b*size+c)*size+a, (c*size+a)*size+b))
        codes = np.unique(codes)
        a, b, c = codes // (size*size), (codes // size) % size, codes % size
        gain = ((state[c] == goal[a]).astype(int) + (state[a] == goal[b]) + (state[b] == goal[c])
                - (state[a] == goal[a]) - (state[b] == goal[b]) - (state[c] == goal[c]))
        valid = (gain > 0) & (transports.parents[codes] >= 0)
        if not centres:
            valid &= _cycle_splits(state, np.column_stack((a, b, c)))
        candidates = np.flatnonzero(valid)
        if not len(candidates):
            return fallback
        cursor = codes[candidates]
        cost = np.full(len(cursor), len(primitive))
        while True:
            parent = transports.parents[cursor]
            moving = parent != cursor
            if not moving.any():
                break
            cost += 2 * moving
            cursor = parent
        ranked = np.argsort(6 * cost // gain[candidates], kind='stable')
        best = None
        # Only the turns at the join can cancel a short setup. Compare the
        # complete prefix once when deciding whether to accept this route.
        joined = simplify(prefix[-32:] + word[-32:], order) if len(word) < 32 else word[-32:]
        for i in candidates[ranked[:12]]:
            triple = int(a[i]), int(b[i]), int(c[i])
            macro = transports.conjugate(tuple(orbit[p] for p in triple), primitive)
            extra = joined_length(joined, macro, order) - len(joined)
            score = (extra / gain[i], extra, -gain[i])
            if best is None or score < best[0]:
                best = score, triple, macro
        _, (x, y, z), macro = best
        state[x], state[y], state[z] = state[z], state[x], state[y]
        word = simplify(word + macro, order)
    return word if joined_length(prefix, word, order) < limit else fallback


def insertion_cycle_word(cube, transports, orbit, destination, primitive, fallback, prefix):
    """Insert three-cycles at cheap positions within one orbit's solution.

    All roots must have the same cost. Each insertion places at least one
    piece and lowers the exact remaining three-cycle count by one. Moving a
    cycle through a suffix conjugates its three positions by that suffix.
    """
    if not fallback:
        return fallback
    size = len(orbit)
    goal = np.arange(size)
    state = np.array(destination)
    order = transports.order
    word = ()
    g = cube.geometry
    pulls = {}
    parents = transports.parents
    # Each step up the setup tree costs two turns, one on either side.
    # The setup tree may be only partially expanded. Rank unseen triples
    # behind known ones and let conjugate() expand the tree if needed.
    depth = np.full(len(parents), 20, dtype=np.int8)
    ids = np.flatnonzero(parents >= 0)
    cursor = ids
    depth[ids] = 0
    while True:
        parent = parents[cursor]
        if np.array_equal(parent, cursor):
            break
        depth[ids] += parent != cursor
        cursor = parent
    while np.any(state != goal):
        if transports.cancel and transports.cancel():
            raise InterruptedError()
        wrong = np.flatnonzero(state != goal)
        x, z = np.repeat(wrong, len(wrong)), np.tile(wrong, len(wrong))
        y = state[x]
        triples = np.column_stack((x, y, z))
        triples = triples[(x != z) & (y != z)]
        triples = triples[_cycle_splits(state, triples)]
        if not len(triples):
            return fallback
        x, y, z = triples.T
        placed = (state[y] == z).astype(int) + (state[z] == x)
        # back[i, p] is the position before word[i:] that ends up at p.
        back = np.empty((len(word) + 1, size), dtype=np.int32)
        back[-1] = goal
        for pos in range(len(word) - 1, -1, -1):
            move = word[pos]
            if move not in pulls:
                action = g.inverse_permutation(move)
                pulls[move] = np.array([transports.index[g.stickers[action[g.pieces[p][0]]].piece]
                                        for p in orbit])
            back[pos] = pulls[move][back[pos + 1]]
        a, b, c = back[:, x], back[:, y], back[:, z]
        codes = np.minimum(np.minimum((a*size+b)*size+c, (b*size+c)*size+a), (c*size+a)*size+b)
        # Prefer short setups, then more placed pieces. Compare actual joins
        # for a small spread of equally ranked insertion positions.
        score = depth[codes] * 3 - placed
        ids = np.flatnonzero(score == score.min())
        best = None
        for i in ids[::max(1, len(ids) // 12)][:12]:
            pos, j = divmod(int(i), len(triples))
            target = tuple(orbit[k] for k in back[pos, triples[j]])
            macro = transports.conjugate(target, primitive)
            left = word[max(0, pos - 12):pos]
            right = word[pos:pos + 12]
            extra = len(simplify(left + macro + right, order)) - len(left) - len(right)
            if best is None or extra < best[0]:
                best = extra, pos, j, macro
        _, pos, j, macro = best
        word = simplify(word[:pos] + macro + word[pos:], order)
        a, b, c = triples[j]
        state[a], state[b], state[c] = state[c], state[a], state[b]
    prefix = simplify(prefix, order)
    return word if joined_length(prefix, word, order) < joined_length(prefix, fallback, order) else fallback


def color_orbit_word(cube,transports,orbit,primitive,fallback,prefix=(),budget=.3,*,
                     protected=None):
    """Plan singleton cycles by colour, retaining the proven labelled plan.

    A same-colour spare can absorb a two-piece exchange. Each chosen cycle
    increases the number of correct colours. Replay checks the target colours
    and the protected stickers, which default to every outside sticker.
    """
    if len(orbit)>96 or any(len(cube.geometry.pieces[p])!=1 for p in orbit):return fallback
    from cube.polyhedral import solved_colors
    cancel=transports.cancel;deadline=monotonic()+max(0.,budget)
    def check():
        if cancel and cancel():raise InterruptedError()
        return monotonic()<deadline
    if not check():return fallback
    slots=np.asarray([cube.geometry.pieces[p][0] for p in orbit],dtype=np.intp)
    goal=np.asarray(solved_colors(cube),dtype=np.int16)[slots]
    state=np.asarray(cube.colors,dtype=np.int16)[slots].copy()
    triples=_oriented_triples(len(orbit))
    if not len(triples):return fallback
    a,b,c=triples.T;word=[];order=transports.order
    # Reuse the already expanded setup tree from the fallback, without
    # allocating another transport search. Estimate actual setup length for
    # every candidate rather than preferring the first lexicographic triples.
    codes=a*transports.size2+b*transports.size+c
    physical_cost = getattr(transports, 'physical_cost', None)
    if physical_cost is not None:
        estimate = transports.distances[codes]
    else:
        cursor=codes.copy();depth=np.zeros(len(codes),dtype=np.int16)
        active=transports.parents[cursor]>=0;known=active.copy()
        while np.any(active):
            if not check():return fallback
            ids=np.flatnonzero(active);parent=transports.parents[cursor[ids]]
            moving=parent!=cursor[ids]
            cursor[ids[moving]]=parent[moving];depth[ids[moving]]+=1
            active[ids[~moving]]=False
        depth[~known]=max(8,int(depth.max())+1)
        estimate=2*depth+len(primitive)
    priority_stride = 4 * (int(estimate.max()) + 1)
    prefix=simplify(prefix,order);fallback=tuple(fallback)
    while not np.array_equal(state,goal):
        if not check():return fallback
        correct=state==goal
        gain=((state[c]==goal[a]).astype(int)+(state[a]==goal[b])+(state[b]==goal[c])
              -correct[a].astype(int)-correct[b]-correct[c])
        valid=np.flatnonzero((gain > 0) & (estimate > 0))
        if not len(valid):return fallback
        # Compare actual conjugate/join costs only for promising proposals.
        # Gains are 1, 2 or 3, so scaling the ratios by six keeps their
        # ranking exact and allows a single stable integer sort.
        steps, placed = estimate[valid], gain[valid]
        priority = (6 * steps // placed) * priority_stride + 4 * steps - placed
        rank=np.argsort(priority,kind='stable')
        ranked=valid[rank[:24]]
        chosen=None;joined=simplify(prefix+tuple(word),order)
        for i in ranked:
            if not check():return fallback
            triple=tuple(int(v) for v in triples[i])
            try:macro=transports.conjugate(tuple(orbit[v] for v in triple),primitive,deadline)
            except TimeoutError:return fallback
            cost=(physical_cost(macro) if physical_cost is not None else
                  joined_length(joined,macro,order)-len(joined))
            score=(cost/max(1,int(gain[i])),cost,-int(gain[i]))
            if chosen is None or score<chosen[0]:chosen=score,triple,macro
        _,(x,y,z),macro=chosen
        word.extend(macro);state[x],state[y],state[z]=int(state[z]),int(state[x]),int(state[y])
    word=simplify(word,order)
    cost_of = physical_cost or (lambda candidate: joined_length(prefix, candidate, order))
    if cost_of(word) >= cost_of(fallback):return fallback
    return word if _restores_orbit_colours(cube, word, slots, goal, protected, cancel) else fallback


def _restores_orbit_colours(cube, word, slots, goal, protected, cancel):
    expected=list(cube.colors)
    for slot,color in zip(slots,goal):expected[int(slot)]=int(color)
    probe=cube.entered()
    for i,move in enumerate(word):
        if i%64==0 and cancel and cancel():raise InterruptedError()
        probe.apply_move(move)
    return (probe.colors == expected if protected is None else
            all(probe.colors[s] == expected[s] for s in slots) and
            all(probe.colors[s] == expected[s] for s in protected))


def _minx_centre_word(cube, transports, orbit, primitive, fallback, prefix, protected):
    """Choose low-cost visible colour cycles from the expanded setup tree."""
    cancel = transports.cancel
    order = transports.order
    shared = len(primitive) == 4  # These commutators can also move later orbits.
    deadline = monotonic() + (.4 if shared else .13)
    geometry = cube.geometry
    slots = [geometry.pieces[p][0] for p in orbit]
    full_goal = np.asarray(solved_colors(cube), dtype=np.int16)
    full_state = np.asarray(cube.colors, dtype=np.int16)
    goal = full_goal[slots]
    state = full_state[slots]
    a, b, c = _oriented_triples(len(orbit)).T
    codes = a * transports.size2 + b * transports.size + c
    known = transports.parents[codes] >= 0
    a, b, c = a[known], b[known], c[known]
    cursor = codes[known]
    # Only consider known setups. For this set all root formulas have the
    # primitive's length, so the setup depth gives a cheap initial ranking.
    estimate = np.full(len(cursor), len(primitive), dtype=np.int16)
    while len(cursor):
        parent = transports.parents[cursor]
        moving = parent != cursor
        if not np.any(moving):
            break
        estimate += 2 * moving
        cursor = parent

    actions = {}
    word = ()
    correct = state == goal
    while not correct.all():
        if cancel and cancel():
            raise InterruptedError()
        if monotonic() >= deadline:
            return fallback
        gain = ((state[c] == goal[a]).astype(np.int16) + (state[a] == goal[b])
                + (state[b] == goal[c]) - correct[a] - correct[b] - correct[c])
        choices = np.flatnonzero(gain > 0)
        if not len(choices):
            return fallback
        costs, placed = estimate[choices], gain[choices]
        priority = (6 * costs // placed) * 32 + 3 * costs - placed
        count = min(20 if shared else 8, len(choices))
        ranked = choices[np.argpartition(priority, count - 1)[:count]]
        full_correct = np.count_nonzero(full_state == full_goal) if shared else 0
        best = None
        for i in ranked:
            triple = int(a[i]), int(b[i]), int(c[i])
            macro = transports.conjugate(tuple(orbit[p] for p in triple), primitive)
            cost = joined_length(word, macro, order) - len(word)
            after = full_state
            elsewhere = 0
            if shared:
                for move in macro:
                    if move not in actions:
                        actions[move] = np.asarray(geometry.inverse_permutation(move), dtype=np.intp)
                    after = after[actions[move]]
                elsewhere = np.count_nonzero(after == full_goal) - full_correct - gain[i]
            score = (cost - .75 * elsewhere) / gain[i], cost, int(i)
            if best is None or score < best[0]:
                best = score, triple, macro, after
        _, (x, y, z), macro, full_state = best
        word = simplify(word + macro, order)
        state[x], state[y], state[z] = state[z], state[x], state[y]
        correct = state == goal

    prefix = simplify(prefix, order)
    if joined_length(prefix, word, order) < joined_length(prefix, fallback, order):
        if _restores_orbit_colours(cube, word, slots, goal, protected, cancel):
            return word
    return fallback


def _macro_cost(macros):
    """Total move count of a mapping index -> (word, base)."""
    return sum(len(word) for word,_ in macros.values())


def _beam_probe(cube,cancel=None):
    """Run the native-ring beam once and report unsolved stickers vs movable set.

    The beam is cheap (well under a second) and leaves almost nothing behind on
    shallow states, while deep scrambles leave most of the movable pieces
    untouched. That gap makes it a reliable depth probe.
    """
    from solver.high_minx_reduction import native_beam, _BEAM_WIDTH
    work=cube.entered()
    g=work.geometry
    orbits=piece_orbits(cube.puzzle_kind,cube.n)
    positions=[p for o in orbits if len(o)>1 for p in o]
    if not positions:
        return work,(),0,0
    m=len(positions)
    width=_BEAM_WIDTH if m<=900 else max(24,49152//m)
    word=native_beam(work,positions,cancel,None,width=width)
    unsolved=sum(1 for i,s in enumerate(g.stickers) if work.colors[i]!=s.face)
    return work,tuple(word),unsolved,m


def _beam_remaining(cube,cancel=None):
    """Compatibility for benchmark callers that only need depth statistics."""
    _,_,unsolved,movable=_beam_probe(cube,cancel)
    return unsolved,movable


def solve_high_minx(cube,cancel=None,progress=None):
    """Choose the pipeline that suits the state depth.

    The native-ring reduction's beam search is excellent on shallow states
    (a twelve-move scramble of order six becomes 39 moves), while the
    three-cycle pipeline is two to five times faster and shorter on deep
    scrambles. A cheap beam probe distinguishes the two cases without running
    the expensive reduction on every state.
    """
    from solver.high_minx_reduction import solve_reduced
    if cube.n<=8:
        try:
            work,beam_word,unsolved,movable=_beam_probe(cube,cancel)
        except (InterruptedError,MemoryError):
            raise
        except Exception:
            unsolved=None
        if unsolved is not None and unsolved<=max(24,movable//4):
            return solve_reduced(cube,cancel,progress,_beam=(work,beam_word))
        # The deep-state pipeline does not use the probe's working copy.
        work=None
        beam_word=()
    try:
        if cube.n in (6, 8, 9, 10):
            try:
                # A larger set of verified cycle formulas reduces setup moves
                # throughout the finish. Use it after the shallow-state probe.
                return _solve_high_minx_legacy(cube, cancel, progress, expanded_roots=True)
            except ValueError:
                # Preserve the established route if a proposed finish fails replay.
                pass
        return _solve_high_minx_legacy(cube,cancel,progress,try_inner=5<=cube.n<=10)
    except (InterruptedError,MemoryError):
        raise
    except Exception:
        return solve_reduced(cube,cancel,progress)


def _solve_high_minx_legacy(cube,cancel=None,progress=None,*,try_inner=False,expanded_roots=False):
    work=cube.entered()
    g=work.geometry
    if cancel and cancel():
        raise InterruptedError()
    # Validate every orbit before solving the projected core or constructing
    # expensive centre macros. Missing high-order centres are absent from the
    # projection and otherwise would only be noticed after that work finishes.
    identify(work)
    core=PolyhedralPuzzle('megaminx',3 if cube.n%2 else 2)
    core_sets={tuple(sorted(core.geometry.stickers[s].face for s in p)):p
               for p in core.geometry.pieces if len(p)>1}
    orbits=piece_orbits(cube.puzzle_kind,cube.n)
    core_orbits={i for i,o in enumerate(orbits) if len(g.pieces[o[0]])==3 or
                 (len(o)==30 and len(g.pieces[o[0]])==2)}
    for index in core_orbits:
        for p in orbits[index]:
            slots=g.pieces[p]
            colors=tuple(sorted(g.stickers[s].face for s in slots))
            core_slots=core_sets[colors]
            by_face={core.geometry.stickers[s].face:s for s in core_slots}
            for s in slots:
                core.colors[by_face[g.stickers[s].face]]=work.colors[s]
    solution=list(solve_minx(core,cancel,optimize=False))
    for move in solution:
        work.apply_move(move)
    targets={i:o for i,o in enumerate(orbits) if len(o)>1 and i not in core_orbits}
    if not try_inner:
        return _finish_minx_orbits(work,orbits,core_orbits,targets,solution,cancel,progress,
                                   expanded_roots=expanded_roots)

    baseline=_finish_minx_orbits(work.entered(),orbits,core_orbits,targets,
                                 list(solution),cancel,progress)
    if len(baseline)<=500:
        return baseline

    # Some inner rings can correct many centres and wings at once while
    # fixing every sticker of the reduced core. Compare the full cost of this
    # alternative because fewer misplaced stickers alone do not imply a
    # shorter finish. Keep the already solved baseline available.
    from solver.high_minx_reduction import native_beam
    from solver.polyhedral_optimize import _atoms
    core_slots=tuple(s for i in core_orbits for p in orbits[i] for s in g.pieces[p])
    positions=[p for orbit in targets.values() for p in orbit]
    deadline=monotonic()+min(4.,cube.n*.4)

    def check_alternative():
        if cancel and cancel():
            raise InterruptedError()
        if monotonic()>=deadline:
            raise TimeoutError('Optional inner-ring reduction budget reached')
        return False

    try:
        allowed=[]
        for move in _atoms(work):
            check_alternative()
            permutation=g.permutation(move)
            if all(permutation[s]==s for s in core_slots):
                allowed.append(move)
        prefix=native_beam(work,positions,check_alternative,width=24,max_depth=16,
                           allowed_moves=allowed)
        if not prefix:
            return baseline
    except (TimeoutError, ValueError):
        return baseline
    best = baseline
    for compare_cycles in ((True, False) if work.n in (5, 7) else (False,)):
        if work.n in (5, 7):
            deadline = monotonic() + min(3., work.n * .48)
        try:
            candidate = _finish_minx_orbits(work.entered(), orbits, core_orbits, targets,
                                           solution + prefix, check_alternative, None,
                                           compare_cycles=compare_cycles)
            check_alternative()
            if len(candidate) < len(best):
                best = candidate
        except (TimeoutError, ValueError):
            pass
    return best


def _finish_minx_orbits(work,orbits,core_orbits,targets,solution,cancel,progress,*,compare_cycles=False,
                       expanded_roots=False):
    g=work.geometry
    # High-order minx has many large independent piece orbits. Give the
    # equivalent three-cycle planner more time than the generic default, but
    # cap the combined search so 11th/13th-order puzzles stay responsive.
    orbit_search_budget=min(0.45,1.0/max(1,len(targets)))
    use_short_cycles = work.n in (4, 5) or compare_cycles
    from solver.minx_plans import core_orbit_plan
    prepared=core_orbit_plan(work,targets)
    baseline=prepared[0] if prepared is not None else primitives(work,targets,cancel)
    # Odd orders have orbits whose isolating commutator is long. Solving the
    # hardest orbit first and protecting the orbits already solved lets those
    # macros be built with fewer fixed stickers, so they become short. The
    # staged plan is only adopted when it lowers the total macro cost, keeping
    # the cheaper disjoint plan for even orders where every macro is already
    # minimal. ``primitives`` protects exact sticker sets; because piece orbits
    # are invariant under every turn, a macro that fixes a solved orbit stays
    # valid under any setup, so a solved orbit is never disturbed again.
    staged=None
    if prepared is not None and prepared[2]:
        staged=baseline
        order=prepared[1]
    if prepared is None and any(len(baseline[i][0])>_SHORT_PRIMITIVE for i in baseline):
        order=sorted(targets,key=lambda i:-len(baseline[i][0]))
        guarded=set()
        for index in core_orbits:
            guarded.update(s for p in orbits[index] for s in g.pieces[p])
        protected={}
        for index in order:
            protected[index]=set(guarded)
            guarded.update(s for p in targets[index] for s in g.pieces[p])
        try:
            staged=primitives(work,targets,cancel,protected=protected)
        except ValueError:
            staged=None
    if staged is not None and (prepared is not None or _macro_cost(staged)<_macro_cost(baseline)):
        prefer_short_setups = prepared is not None and work.n >= 11
        use_variants = prepared is not None and (work.n >= 11 or compare_cycles or expanded_roots)
        guarded = {s for i in core_orbits for p in orbits[i] for s in g.pieces[p]} if use_variants else None
        for stage,index in enumerate(order):
            if cancel and cancel():
                raise InterruptedError()
            if progress:
                progress(stage,len(order))
            orbit=targets[index]
            primitive,base=staged[index]
            state=identify(work,only=(index,))
            indexes={p:i for i,p in enumerate(orbit)}
            destination=[None]*len(orbit)
            for home in orbit:
                position=g.stickers[state[g.pieces[home][0]]].piece
                destination[indexes[position]]=indexes[home]
            cycle_roots = None
            if use_variants:
                from solver.polyhedral_cycle_symmetry import cycle_variants, single_overlap_cycles
                protected = tuple(sorted(guarded))
                if work.n == 5 and len(primitive) == 8:
                    cycle_roots = single_overlap_cycles(work, index, cancel)
                else:
                    cycle_roots = cycle_variants(work, orbit, primitive, protected, cancel)
                guarded.update(s for p in orbit for s in g.pieces[p])
            if not three_cycles(destination):
                continue
            transports=Transports(work,orbit,base,cancel,both_directions=True,primitive=primitive,
                                  cycle_roots=cycle_roots)
            is_centre = len(g.pieces[orbit[0]]) == 1
            word=orbit_word(transports,orbit,destination,primitive,solution,
                            alternatives=is_centre or prefer_short_setups,
                            search_budget=orbit_search_budget)
            if use_short_cycles:
                word = costed_cycle_word(transports, orbit, destination, primitive,
                                         word, solution, budget=.07)
            if use_variants and is_centre:
                candidate = (_minx_centre_word(work, transports, orbit, primitive, word,
                                               solution, protected)
                             if prefer_short_setups else word)
                if candidate is word:
                    candidate = color_orbit_word(work, transports, orbit, primitive, word,
                                                 solution, budget=.065, protected=protected)
                word = candidate
            for move in word:
                work.apply_move(move)
            solution.extend(word)
        if not work.is_solved():
            raise ValueError('Higher-order reduction replay failed')
        return simplify(solution,5)
    macros=baseline
    state=identify(work)
    plans=[]
    for stage,(index,orbit) in enumerate(targets.items()):
        if cancel and cancel():
            raise InterruptedError()
        if progress:
            progress(stage,len(targets))
        indexes={p:i for i,p in enumerate(orbit)}
        destination=[None]*len(orbit)
        for home in orbit:
            position=g.stickers[state[g.pieces[home][0]]].piece
            destination[indexes[position]]=indexes[home]
        cycles=three_cycles(destination)
        if not cycles:
            continue
        primitive,base=macros[index]
        transports=Transports(work,orbit,base,cancel,both_directions=True,primitive=primitive)
        word=orbit_word(transports,orbit,destination,primitive,solution,
                        alternatives=len(g.pieces[orbit[0]])==1,
                        search_budget=orbit_search_budget)
        if use_short_cycles:
            word = costed_cycle_word(transports, orbit, destination, primitive,
                                     word, solution, budget=.07)
        if work.n == 4 and len(word) >= 36 and len(g.pieces[orbit[0]]) == 1:
            from solver.polyhedral_cycle_symmetry import cycle_variants, single_overlap_cycles

            slots = {g.pieces[p][0] for p in orbit}
            protected = tuple(s for s in range(len(g.stickers)) if s not in slots)
            roots = (single_overlap_cycles(work, index, cancel) if len(primitive) == 8 else
                     cycle_variants(work, orbit, primitive, protected, cancel))
            alternatives = Transports(work, orbit, base, cancel, both_directions=True,
                                      primitive=primitive, cycle_roots=roots)
            proposal = orbit_word(alternatives, orbit, destination, primitive, solution,
                                  search_budget=.06)
            proposal = costed_cycle_word(alternatives, orbit, destination, primitive,
                                         proposal, solution, budget=.065)
            proposal = color_orbit_word(work, alternatives, orbit, primitive, proposal, solution,
                                        budget=.07, protected=protected)
            prefix = simplify(solution, 5)
            if joined_length(prefix, proposal, 5) < joined_length(prefix, word, 5):
                word = proposal
        plans.append((index,word))

    # These macros act on disjoint piece orbits, so their order is free.
    # Greedily choose the next orbit that makes the simplified accumulated
    # sequence shortest; this captures cancellations across orbit boundaries.
    pending=list(plans)
    ordered=[]
    prefix=simplify(solution,5)
    while pending:
        if cancel and cancel():
            raise InterruptedError()
        choice=min(range(len(pending)),
                   key=lambda i:joined_length(prefix,pending[i][1],5))
        _,word=pending.pop(choice)
        ordered.append(word)
        prefix=simplify(prefix+word,5)
    for word in ordered:
        for move in word:
            work.apply_move(move)
        solution.extend(word)
    if not work.is_solved():
        raise ValueError('Higher-order reduction replay failed')
    return simplify(solution,5)


def solve_tetrahedral(cube,cancel=None,progress=None):
    """Solve the small orientation core, then the independent added orbits."""
    if cube.puzzle_kind == 'fto' and cube.n >= 4:
        try:
            return _solve_tetrahedral(cube, cancel, progress, compare_finishes=True)
        except ValueError:
            pass
    if cube.puzzle_kind == 'fto' and cube.n == 5:
        try:
            return _solve_tetrahedral(cube, cancel, progress, use_short_cycles=True)
        except ValueError:
            pass
    return _solve_tetrahedral(cube, cancel, progress)


def solve_high_tetrahedral(cube, cancel=None, progress=None):
    if cube.is_solved():
        return ()
    return _solve_tetrahedral(cube, cancel, progress, compare_finishes=True)


def _solve_tetrahedral(cube,cancel=None,progress=None,*,use_short_cycles=False,compare_finishes=False):
    from solver.polyhedral_search import solve_core
    work=cube.entered()
    g=work.geometry
    identify(work)
    if cube.puzzle_kind == 'pyraminx' and cube.n == 5:
        from solver.pyraminx_high import short_solution
        short = short_solution(work, cancel)
        if short is not None:
            return short
    if cube.puzzle_kind=='skewb' and cube.n in (5,7):
        from solver.skewb import solve_high_order_core
        solution=list(solve_high_order_core(work,cancel,progress))
    elif cube.puzzle_kind=='skewb_ultimate':
        # The oriented four-colour centres make the exact core search time out
        # on almost every scramble. The constructive core is fast and leaves
        # the saved seconds to the improvement search, which shortens the word.
        solution=list(solve_core(work,cancel,progress,exact=False))
    else:
        solution=list(solve_core(work,cancel,progress))
    for move in solution:
        work.apply_move(move)
    if cube.puzzle_kind=='pyraminx' and cube.n>=3:
        for axis,layers in enumerate(g.layers):
            if len(layers[0])!=1:
                continue
            slots=g.pieces[layers[0][0]]
            for amount in range(g.spec.turn_order):
                move=Move(axis,0,amount)
                perm=g.permutation(move)
                if all(work.colors[s]==g.stickers[perm[s]].face for s in slots):
                    if amount:
                        work.apply_move(move)
                        solution.append(move)
                    break
            else:
                raise ValueError('The entered core has an impossible orientation')
    if compare_finishes and work.is_solved():
        return simplify(solution, g.spec.turn_order)
    orbits=piece_orbits(cube.puzzle_kind,cube.n)
    targets={i:o for i,o in enumerate(orbits) if len(o)>6 and len(g.pieces[o[0]])<3}
    if cube.puzzle_kind == 'pyraminx' and cube.n == 5:
        # Fully restored orbits need no primitive discovery or transport BFS.
        targets = {i: orbit for i, orbit in targets.items()
                   if any(work.colors[s] != g.stickers[s].face
                          for piece in orbit for s in g.pieces[piece])}
    if compare_finishes and targets:
        return _compare_tetrahedral_finishes(cube, work, orbits, targets, solution, cancel, progress)
    return _finish_tetrahedral_orbits(work, orbits, targets, solution, cancel, progress, use_short_cycles)


def _core_preserving_exchanges(work, atoms, guarded, cancel):
    from itertools import combinations

    geometry = work.geometry
    turn_order = geometry.spec.turn_order
    actions = {move: geometry.permutation(move) for move in atoms}
    for a, b in combinations(atoms, 2):
        if cancel and cancel():
            raise InterruptedError()
        first, second = actions[a], actions[b]
        if a.axis != b.axis and all(first[second[s]] == second[first[s]] for s in guarded):
            undo_a, undo_b = a.inverse(turn_order), b.inverse(turn_order)
            yield a, b, undo_a, undo_b
            yield b, a, undo_b, undo_a


def _compare_tetrahedral_finishes(cube, work, orbits, targets, solution, cancel, progress):
    from solver.cycle_finishes import shorten_cycle_finish
    from solver.high_minx_reduction import native_beam
    from solver.polyhedral_optimize import _atoms
    from solver.solution_loops import shorten_polyhedral_word

    fto = work.puzzle_kind == 'fto'
    baseline = _finish_tetrahedral_orbits(work.entered(), orbits, targets, list(solution),
                                         cancel, progress, use_short_cycles=fto and work.n == 5)
    if work.puzzle_kind == 'dayan_dino_skewb':
        from solver.polyhedral import _solve_and_optimize

        baseline = _solve_and_optimize(cube, cancel, solution=baseline)
    def refine(word):
        return shorten_polyhedral_word(cube, shorten_cycle_finish(cube, word, cancel), cancel)

    best = refine(baseline)
    trials = [(work.entered(), list(solution))]
    fto_transports = {} if fto and work.n == 5 else None
    if fto_transports is not None:
        from solver.fto import alternate_core_routes

        trials.extend((state, word) for state, word in alternate_core_routes(cube, cancel)
                      if word != solution)
    elif fto or work.n >= 6 or work.puzzle_kind in ('skewb', 'dino', 'dino_skewb', 'dayan_dino_skewb', 'moyu'):
        g = work.geometry
        guarded = {s for i, orbit in enumerate(orbits) if i not in targets
                   for piece in orbit for s in g.pieces[piece]}
        atoms = _atoms(work)
        allowed = [move for move in atoms
                   if all(g.permutation(move)[s] == s for s in guarded)]
        prepared = work.entered()
        positions = [piece for orbit in targets.values() for piece in orbit]
        if not allowed and (fto or work.puzzle_kind == 'dayan_dino_skewb'):
            exchanges = _core_preserving_exchanges(work, atoms, guarded, cancel)
            prefix = native_beam(prepared, positions, cancel, width=24, max_depth=8,
                                 allowed_words=exchanges)
        else:
            prefix = native_beam(prepared, positions, cancel, width=24, max_depth=14,
                                 allowed_moves=allowed)
        if prefix:
            trials.append((prepared, solution + prefix))
    for prepared, prefix in trials:
        try:
            candidate = _finish_tetrahedral_orbits(prepared, orbits, targets, prefix,
                                                  cancel, None, use_short_cycles=True,
                                                  expand_fto=fto, fto_transports=fto_transports)
        except ValueError:
            continue
        candidate = refine(candidate)
        if len(candidate) < len(best):
            best = candidate
    return best


def _finish_tetrahedral_orbits(work, orbits, targets, solution, cancel, progress,
                               use_short_cycles=False, *, expand_fto=False, fto_transports=None):
    g = work.geometry
    kind = work.puzzle_kind
    compare_cycle_variants = expand_fto or (use_short_cycles and kind in (
        'skewb', 'dino', 'dino_skewb', 'dayan_dino_skewb', 'moyu'))
    if targets:
        baseline=primitives(work,targets,cancel)
        macros=baseline
        order=list(targets)
        staged=None
        if kind=='fto':
            from solver.fto import prepared_stages
            plan=prepared_stages(work,targets)
            if plan is not None and _macro_cost(plan[0])<_macro_cost(baseline):
                staged,order=plan
                macros=staged
        # A hard orbit (long isolating commutator) can be built from far fewer
        # fixed stickers once the solved core is protected and the still
        # unsolved orbits may be disturbed. Solve hardest first so each such
        # orbit is guarded by the fewest solved stickers, and adopt the staged
        # plan only when it lowers the total macro cost.
        if staged is None and any(len(baseline[i][0])>_SHORT_PRIMITIVE for i in baseline):
            deep_order=sorted(targets,key=lambda i:-len(baseline[i][0]))
            guarded={s for i,orbit in enumerate(orbits) if i not in targets
                     for p in orbit for s in g.pieces[p]}
            protected={}
            for index in deep_order:
                protected[index]=set(guarded)
                guarded.update(s for p in targets[index] for s in g.pieces[p])
            try:
                candidate=primitives(work,targets,cancel,protected=protected)
            except ValueError:
                candidate=None
            if candidate is not None and _macro_cost(candidate)<_macro_cost(baseline):
                staged=candidate
                macros=candidate
                order=deep_order
        if fto_transports is not None:
            search_budget=.04
        else:
            search_budget=(0.45 if kind=='skewb' and work.n in (5,7) and not use_short_cycles else 0.08)

        def alternatives_for(orbit):
            return len(g.pieces[orbit[0]])==1 or kind=='dino'

        if staged is None:
            # Isolated macros never disturb another orbit, so each orbit's
            # target permutation is fixed. Plan every orbit independently, then
            # order the plans to cancel turns where the orbits join.
            state=identify(work)
            plans=[]
            for index in order:
                if progress:
                    progress(len(plans),len(order))
                orbit=targets[index]
                indexes={p:i for i,p in enumerate(orbit)}
                destination=[None]*len(orbit)
                for home in orbit:
                    pos=g.stickers[state[g.pieces[home][0]]].piece
                    destination[indexes[pos]]=indexes[home]
                if not three_cycles(destination):
                    continue
                primitive,base=macros[index]
                if compare_cycle_variants:
                    from solver.polyhedral_cycle_symmetry import cycle_variants

                    slots = {s for piece in orbit for s in g.pieces[piece]}
                    protected = tuple(s for s in range(len(g.stickers)) if s not in slots)
                    roots = cycle_variants(work, orbit, primitive, protected, cancel)
                    transports = Transports(work, orbit, base, cancel, both_directions=True,
                                            primitive=primitive, cycle_roots=roots)
                else:
                    transports=Transports(work,orbit,base,cancel,both_directions=True)
                word=orbit_word(transports,orbit,destination,primitive,solution,
                                alternatives=alternatives_for(orbit),
                                search_budget=search_budget)
                if compare_cycle_variants:
                    word = costed_cycle_word(transports, orbit, destination, primitive,
                                             word, solution, budget=.08)
                    if len(g.pieces[orbit[0]]) == 1:
                        word = color_orbit_word(work, transports, orbit, primitive, word, solution,
                                                budget=.06, protected=protected)
                plans.append((index,word))
            pending=list(plans)
            prefix=simplify(solution,g.spec.turn_order)
            if len(plans) <= 4:
                from itertools import permutations
                best=None
                best_order=None
                for candidate in permutations(plans):
                    text=prefix
                    for _,word in candidate:
                        text=simplify(text+word,g.spec.turn_order)
                    if best is None or len(text)<len(best):
                        best=text
                        best_order=candidate
                ordered=[word for _,word in best_order]
            else:
                ordered=[]
                while pending:
                    if cancel and cancel():
                        raise InterruptedError()
                    choice=min(range(len(pending)),
                               key=lambda i:joined_length(prefix,pending[i][1],
                                                         g.spec.turn_order))
                    _,word=pending.pop(choice)
                    ordered.append(word)
                    prefix=simplify(prefix+word,g.spec.turn_order)
            for word in ordered:
                for move in word:
                    work.apply_move(move)
                solution.extend(word)
        else:
            if use_short_cycles:
                from solver.polyhedral_cycle_symmetry import cycle_variants

                # Later orbits can move during a staged formula. Preserve the
                # core and each completed orbit when admitting alternative formulas.
                guarded = {s for i, orbit in enumerate(orbits) if i not in targets
                           for piece in orbit for s in g.pieces[piece]}
            for stage,index in enumerate(order):
                if cancel and cancel():
                    raise InterruptedError()
                if progress:
                    progress(stage,len(order))
                orbit=targets[index]
                state=identify(work)
                indexes={p:i for i,p in enumerate(orbit)}
                destination=[None]*len(orbit)
                for home in orbit:
                    pos=g.stickers[state[g.pieces[home][0]]].piece
                    destination[indexes[pos]]=indexes[home]
                primitive,base=macros[index]
                if use_short_cycles:
                    protected = tuple(sorted(guarded))
                    transports = fto_transports.get(index) if fto_transports is not None else None
                    if transports is None:
                        roots = cycle_variants(work, orbit, primitive, protected, cancel)
                        transports = Transports(work, orbit, base, cancel, both_directions=True,
                                                primitive=primitive, cycle_roots=roots)
                        if fto_transports is not None:
                            fto_transports[index]=transports
                    guarded.update(s for piece in orbit for s in g.pieces[piece])
                else:
                    transports=Transports(work,orbit,base,cancel,both_directions=True)
                word=orbit_word(transports,orbit,destination,primitive,solution,
                                alternatives=alternatives_for(orbit),
                                search_budget=search_budget)
                if use_short_cycles:
                    word = costed_cycle_word(transports, orbit, destination, primitive,
                                             word, solution, budget=.08)
                    if compare_cycle_variants and len(g.pieces[orbit[0]]) == 1:
                        word = color_orbit_word(work, transports, orbit, primitive, word, solution,
                                                budget=.06, protected=protected)
                for move in word:
                    work.apply_move(move)
                solution.extend(word)
    if not work.is_solved():
        raise ValueError('Polyhedral reduction replay failed')
    return simplify(solution,g.spec.turn_order)
