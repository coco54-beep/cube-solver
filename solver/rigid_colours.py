"""Colour-constrained solving on separately certified whole-material actions."""
from collections import Counter
from functools import lru_cache
from pathlib import Path
import json,time,zlib
from cube.rigid_placements import placements
from cube.polyhedral import Move
from solver.lattice_data import geometry_key
from solver.polyhedral import simplify,inverse_word


class MaterialSolver:
    leaf_preparation = None
    leaf_improvement = None
    joined_leaf_routes = None
    extra_leaf_roots = None
    deeper_routes = False

    def __init__(self,factory,aligned,generators,source_key,expand,observed_colors,asset,complete_group=True,
                 *, physical_leaf_costs=False, short_routes=False):
        self.factory=factory;self.aligned=aligned;self.generators=generators
        self.source_key=source_key;self.expand=expand;self.observed_colors=observed_colors
        self.asset=Path(__file__).resolve().parent/'data'/asset
        self.complete_group=complete_group
        self.physical_leaf_costs=physical_leaf_costs
        self.short_routes=short_routes

    @lru_cache(maxsize=8)
    def data(self):
        data=json.loads(zlib.decompress(self.asset.read_bytes()));cube=self.aligned();n=len(cube.colors)
        macros=[[[m.axis,m.layer,m.amount] for m in w] for a,w in self.generators()]
        if (data.get('version') not in (1,2) or data.get('geometry')!=geometry_key(cube.geometry)
                or data.get('source')!=self.source_key() or data.get('macros')!=macros
                or len(data.get('transversals',()))!=len(data.get('base',()))):
            raise ValueError('Material solver data do not match the guarded mechanism')
        core=data.get('core_points',list(range(n)))
        if sorted(data.get('base',()))!=sorted(core):raise ValueError('Invalid material quotient base')
        covered=list(core)
        from solver.polyhedral import apply_word
        allowed={s for row in data.get('leaf_stages',()) for s in row['slots']}
        for row in data.get('leaf_stages',()):
            slots=tuple(row['slots']);covered.extend(slots)
            if len(set(slots))!=len(slots) or any(len(cube.geometry.pieces[cube.geometry.stickers[s].piece])!=1 for s in slots):
                raise ValueError('Invalid singleton stage')
            counts=Counter(cube.geometry.stickers[s].face for s in slots)
            if min(counts.values())<2:raise ValueError('Singleton stage has no same-colour parity spare')
            for formula in (row, *row.get('alternates', ())):
                word=tuple(Move(*m) for m in formula['word'])
                action=apply_word(cube.geometry,word);trip=tuple(formula['base'])
                if (len(set(trip))!=3 or not set(trip)<=set(slots)
                        or {s for s in slots if action[s]!=s}!=set(trip)
                        or any(action[s]!=s for s in range(n) if s not in allowed)
                        or any(action[a]!=b for a,b in zip(trip,trip[1:]+trip[:1]))):
                    raise ValueError('Material stage does not preserve completed orbits')
            if row.get('coverage')!=len(slots)*(len(slots)-1)*(len(slots)-2)//3:
                raise ValueError('Material stage has no complete triple certificate')
            if any(set(action[s] for s in slots)!=set(slots) for action,w in self.generators()):
                raise ValueError('Material singleton stage is not an invariant orbit')
            allowed-=set(slots)
        if sorted(covered)!=list(range(n)):raise ValueError('Incomplete material stages')
        return data

    @lru_cache(maxsize=8)
    def prepared(self):
        data=self.data()
        return tuple(data['base']),tuple(tuple((int(beta),tuple(r['permutation']),tuple(Move(*m) for m in r['word']))
                                              for beta,r in row.items()) for row in data['transversals'])


    @lru_cache(maxsize=8)
    def local_patterns(self):
        c=self.factory();result=[set() for _ in c.solids];g=self.aligned().geometry
        for home in range(len(c.solids)):
            for destination,frame,mapping in placements(self.factory,home):
                paint={target:c.panels[source][1] for source,target in mapping}
                result[destination].add(tuple(paint[i] for i in g.pieces[destination]))
        return tuple(frozenset(row) for row in result)


    def validate(self,colors,*,check_piece_orientation=True):
        cube=self.aligned(colors);g=cube.geometry;goal=tuple(s.face for s in g.stickers)
        if any(type(c) is not int or c not in range(cube.color_count) for c in colors):raise ValueError('Please enter every sticker')
        if Counter(colors)!=Counter(goal):raise ValueError('The color counts do not match this puzzle')
        if check_piece_orientation:
            patterns=self.local_patterns()
            for home,slots in enumerate(g.pieces):
                if tuple(colors[i] for i in slots) not in patterns[home]:
                    error=ValueError('A piece has a mirrored or impossible orientation')
                    error.locations=[dict(sticker=i) for i in slots];raise error
        owner={s:h for h,slots in enumerate(g.pieces) for s in slots};parent=list(range(len(g.pieces)))
        def root(h):
            while parent[h]!=h:parent[h]=parent[parent[h]];h=parent[h]
            return h
        for action,w in self.generators():
            for slots in g.pieces:
                if slots:parent[root(owner[slots[0]])]=root(owner[action[slots[0]]])
        groups={}
        for home,slots in enumerate(g.pieces):
            if slots:groups.setdefault(root(home),[]).append(slots)
        for pieces in groups.values():
            if Counter(tuple(sorted(colors[i] for i in slots)) for slots in pieces)!=Counter(
                    tuple(sorted(goal[i] for i in slots)) for slots in pieces):
                error=ValueError('A piece has an impossible color combination or position' if self.complete_group else 'tilted.group_unresolved')
                error.locations=[dict(sticker=i) for slots in pieces for i in slots];raise error
        return cube


    def solve_colours(self,colors,cancel=None,progress=None,seconds=30.,*,check_piece_orientation=True):
        started=time.monotonic()
        def guard():
            if cancel and cancel():raise InterruptedError()
            if time.monotonic()-started>=seconds:raise TimeoutError('comet.timeout')
        guard()
        cube=self.validate(tuple(colors), check_piece_orientation=check_piece_orientation)
        start=tuple(cube.colors);goal=tuple(s.face for s in cube.geometry.stickers)
        if start==goal:return ()
        base,rows=self.prepared();seen=set();nodes=0
        def choices(level,current):
            guard()
            if all(current[k]==goal[k] for k in base):return iter((None,))
            if level==len(base) or (level,current) in seen:return iter(())
            if len(seen)<20000:seen.add((level,current))
            k=base[level];options=[]
            for beta,p,w in rows[level]:
                if current[beta]!=goal[k]:continue
                child=tuple(current[i] for i in p)
                options.append((sum(a!=b for a,b in zip(child,goal)),len(w),beta,child,w))
            options.sort(key=lambda r:r[:3]);return iter(options)
        factors=[];stack=[(0,start,choices(0,start))];found=None
        while stack:
            guard();level,current,options=stack[-1];item=next(options,False)
            if item is None:found=tuple(factors);break
            if item is False:
                stack.pop()
                if factors:factors.pop()
                continue
            _,_,_,child,w=item;factors.append(w);nodes+=1
            stack.append((level+1,child,choices(level+1,child)))
            if progress and nodes%128==0:progress(-1,0)
        if found is None:
            raise ValueError('The entered puzzle is not a legal state' if self.complete_group else 'tilted.group_unresolved')
        order=cube.geometry.spec.turn_order
        direct=simplify(tuple(m for w in found for m in inverse_word(w,order)),order)
        leaf_stages=self.data().get('leaf_stages')
        transports={}
        candidates=[direct]
        if self.short_routes:
            from solver.edge_colour_routes import rotated_sift_candidates, sift_candidates
            from solver.polyhedral import apply_word, inverse

            plans=sift_candidates(cube,base,rows,self.expand,cancel,
                                  leaf_weight=8 if leaf_stages else 0)
            if leaf_stages:
                def rank(word):
                    guard()
                    effect=inverse(apply_word(cube.geometry,word))
                    wrong=sum(start[s]!=goal[i] for i,s in enumerate(effect))
                    return len(self.expand(word))+8*wrong
                candidates.extend(sorted((w for w in plans if w!=direct),key=rank)[:2])
                if self.deeper_routes:
                    diverse = sift_candidates(cube, base, rows, self.expand, cancel,
                                              leaf_weight=8, diverse=True)
                    rotated = rotated_sift_candidates(cube, base, rows, self.expand, cancel,
                                                      leaf_weight=8)
                    diverse = (*diverse, *rotated)
                    alternate = min((word for word in diverse if word not in candidates),
                                    key=rank, default=None)
                    if alternate is not None:
                        candidates.append(alternate)
                    if self.joined_leaf_routes:
                        extras = [word for word in dict.fromkeys((*plans, *diverse)) if word not in candidates]
                        shortest = min(extras, key=lambda word: len(self.expand(word)), default=None)
                        if shortest is not None:
                            candidates.append(shortest)
            else:
                candidates.extend(plans[:1])
        result=None
        best_cost=float('inf')
        completed=[]
        routes=[(prefix,bool(self.leaf_preparation)) for prefix in candidates]
        if self.leaf_preparation:
            routes.insert(0,(direct,False))
        routes=[(prefix,prepare,False) for prefix,prepare in routes]
        if self.leaf_improvement:
            routes.extend((prefix,False,True) for prefix in (candidates[0], candidates[-1]))
        if self.joined_leaf_routes:
            joined = dict.fromkeys(candidates[1:2] + candidates[-2:])
            routes.extend((prefix,False,True) for prefix in joined)
        for prefix,prepare,improve in routes:
            replay=cube.clone()
            try:
                for move in prefix:guard();replay.apply_move(move)
                word=prefix
                if leaf_stages:
                    word=self.finish_leaves(replay,prefix,guard,cancel,transports=transports,
                                            prepare=prepare,improve=improve)
            except ValueError:
                if result is None:
                    raise
                continue
            except TimeoutError:
                if result is None:
                    raise
                break
            if replay.is_solved():
                cost=len(self.expand(word))
                if self.deeper_routes:
                    completed.append((cost,word))
                if cost<best_cost:
                    result,best_cost=word,cost
        if result is None:raise ValueError('Material colour replay failed')
        from solver.solution_loops import shorten_polyhedral_word
        if self.deeper_routes:
            from solver.edge_colour_routes import shorten_edge_bridges

            finalists = tuple(dict.fromkeys(word for _,word in sorted(completed,key=lambda row:row[0])))[:3]
            shorter = [shorten_polyhedral_word(cube, word, cancel) for word in finalists]
            shortest = min((*finalists,*shorter),key=lambda word:len(self.expand(word)))
            shortest = shorten_edge_bridges(cube, shortest, self.expand, cancel)
            return shortest
        shorter=shorten_polyhedral_word(cube,result,cancel)
        return min((shorter,result),key=lambda word:len(self.expand(word))) if self.short_routes else shorter

    def finish_leaves(self,cube,prefix,guard,cancel,*,transports=None,prepare=False,improve=False):
        from solver.polyhedral import _parity
        from solver.polyhedral_reduction import Transports,orbit_word,color_orbit_word
        g=cube.geometry;order=g.spec.turn_order;result=list(prefix)
        allowed={s for row in self.data()['leaf_stages'] for s in row['slots']}
        if improve and self.leaf_improvement:
            preparation = self.leaf_improvement(cube, guard)
            for move in preparation:
                guard();cube.apply_move(move)
            result.extend(preparation)
        for row in self.data()['leaf_stages']:
            guard()
            slots=tuple(row['slots'])
            if prepare:
                preparation=self.leaf_preparation(cube,slots,guard)
                for move in preparation:
                    guard();cube.apply_move(move)
                result.extend(preparation)
            actual=[cube.colors[s] for s in slots]
            goal=[g.stickers[s].face for s in slots];homes={c:[i for i,x in enumerate(goal) if x==c] for c in set(goal)}
            destination=[None]*len(slots)
            for i,color in enumerate(actual):
                if i in homes[color]:homes[color].remove(i);destination[i]=i
            for i,color in enumerate(actual):
                if destination[i] is None:destination[i]=homes[color].pop()
            if _parity(destination):
                a,b=next((a,b) for a in range(len(slots)) for b in range(a+1,len(slots)) if actual[a]==actual[b])
                destination[a],destination[b]=destination[b],destination[a]
            if destination==list(range(len(slots))):allowed-=set(slots);continue
            orbit=tuple(g.stickers[s].piece for s in slots);base=tuple(g.stickers[s].piece for s in row['base'])
            primitive=tuple(Move(*m) for m in row['word'])
            def stop():guard();return False
            transport=None if transports is None else transports.get(slots)
            if transport is None and self.physical_leaf_costs:
                from solver.weighted_cycle_transport import WeightedCycleTransport
                roots = [(tuple(g.stickers[s].piece for s in option['base']),
                          tuple(Move(*m) for m in option['word']))
                         for option in row.get('alternates', ())]
                if self.extra_leaf_roots:
                    roots.extend(self.extra_leaf_roots(slots, guard))
                transport=WeightedCycleTransport(cube,orbit,base,primitive,
                                                 lambda word:len(self.expand(word)),stop,roots=roots)
            elif transport is None:
                transport=Transports(cube,orbit,base,stop,both_directions=True)
            if transports is not None:
                transports[slots]=transport
            word=orbit_word(transport,orbit,destination,primitive,result,search_budget=.02)
            protected = tuple(s for s in range(len(cube.colors)) if s not in allowed)
            word=color_orbit_word(cube,transport,orbit,primitive,word,result,budget=.03,
                                  protected=protected if self.physical_leaf_costs else None)
            if improve and self.joined_leaf_routes:
                alternate = self.joined_leaf_routes(cube, orbit, transport, primitive, tuple(result),
                                                    allowed, self.expand, guard)
                if alternate is not None:
                    word = alternate
            before=tuple(cube.colors)
            for move in word:guard();cube.apply_move(move)
            if (any(cube.colors[s]!=g.stickers[s].face for s in slots)
                    or any(cube.colors[s]!=c for s,c in enumerate(before) if s not in allowed)):
                raise ValueError('Material singleton stage replay failed')
            result.extend(word)
            allowed-=set(slots)
        return simplify(result,order)


    def solve(self,cube,cancel=None,progress=None,seconds=60.,*,aligned_first=False):
        from solver.rigid_shape import normalize
        started=time.monotonic()
        if cancel and cancel():raise InterruptedError()
        if any(c<0 for c in cube.paints):raise ValueError('Please enter every sticker')
        # Physical face IDs need not be colour IDs: the fourteen-face
        # Helicopter has eight different cap faces with the same gold paint.
        factory_paints = self.factory().paints
        if Counter(cube.paints)!=Counter(factory_paints):raise ValueError('The color counts do not match this puzzle')
        if hasattr(cube,'validate_pose'):cube.validate_pose()
        colors = None
        if aligned_first:
            try:
                colors = self.observed_colors(cube)
            except ValueError:
                pass
        check_piece_orientation = True
        if colors is None:
            work, prefix = normalize(cube, cancel, seconds)
            colors = self.observed_colors(work)
        else:
            work, prefix = cube.clone(), ()
            # The aligned observation checks complete solid placements. With
            # factory paints it already certifies each piece's colour order.
            check_piece_orientation = cube.paints != factory_paints
        remaining = max(.001, seconds - (time.monotonic() - started))
        tail = self.expand(self.solve_colours(colors, cancel, progress, remaining,
                                             check_piece_orientation=check_piece_orientation))
        def guard():
            if cancel and cancel():raise InterruptedError()
            if time.monotonic()-started>=seconds:raise TimeoutError('comet.timeout')
        for move in tail:work.apply_move(move,guard)
        if not work.is_solved():raise ValueError('Material guarded replay failed')
        return prefix+tail
