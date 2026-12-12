"""Reduction for Icosamate, Astrominx, Elite and Royal Icosamate."""
from functools import lru_cache
import json
import math
import random
from pathlib import Path
from time import monotonic
from types import SimpleNamespace
import zlib

from cube.polyhedral import Move, PolyhedralPuzzle, rotate, dot, unit
from solver.polyhedral import (apply_word, identify, inverse_word,
                              piece_orbits, simplify)
from solver.polyhedral_reduction import Transports, costed_cycle_word, insertion_cycle_word, orbit_word
from solver.lattice_data import geometry_key
from solver.nxn_orbits import three_cycles


_CORNER_ROUTE_TARGETS = {3: 735, 4: 1040, 5: 1750}


def core_points(cube):
    g=cube.geometry
    return tuple(s for orbit in piece_orbits(cube.puzzle_kind,cube.n)
                 if len(orbit)!=60 for piece in orbit for s in g.pieces[piece])


class PositionModel:
    """Project core moves to whole-piece positions for formula generation."""
    def __init__(self,cube):
        g=cube.geometry
        self.puzzle_kind=cube.puzzle_kind
        self.n=cube.n
        self.originals=tuple(piece for orbit in piece_orbits(cube.puzzle_kind,cube.n)
                             if len(orbit)!=60 for piece in orbit)
        ids={piece:i for i,piece in enumerate(self.originals)}
        self.geometry=SimpleNamespace(spec=g.spec,
                                      pieces=tuple((i,) for i in range(len(ids))),
                                      stickers=tuple(SimpleNamespace(piece=i,face=0) for i in range(len(ids))),
                                      centres=tuple(g.centres[p] for p in self.originals))
        def permutation(move):
            full=g.permutation(move)
            return tuple(ids[g.stickers[full[g.pieces[p][0]]].piece] for p in self.originals)
        self.geometry.permutation=permutation
        self.moves=cube.moves

    def targets(self):
        ids={p:i for i,p in enumerate(self.originals)}
        return {i:tuple(ids[p] for p in orbit) for i,orbit in
                enumerate(piece_orbits(self.puzzle_kind,self.n)) if len(orbit)!=60}


def orientation_units(cube,points):
    """Order each core corner cyclically and each central edge as a pair."""
    g=cube.geometry
    ids={s:i for i,s in enumerate(points)}
    result={5:[],2:[]}
    for orbit in piece_orbits(cube.puzzle_kind,cube.n):
        if len(orbit)==60:
            continue
        for piece in orbit:
            slots=g.pieces[piece]
            if len(slots)==5:
                axis=unit(g.centres[piece])
                current=slots[0]
                cycle=[]
                for _ in range(5):
                    cycle.append(ids[current])
                    direction=rotate(g.spec.normals[g.stickers[current].face],axis,2*math.pi/5)
                    current=max(slots,key=lambda s:dot(direction,g.spec.normals[g.stickers[s].face]))
                if len(set(cycle))!=5 or current!=slots[0]:
                    raise ValueError('Invalid Icosamate corner frame')
                result[5].append(tuple(cycle))
            elif len(slots)==2:
                result[2].append(tuple(ids[s] for s in slots))
    return result


def orientation_vector(permutation,units):
    result={}
    for prime,cycles in units.items():
        values=[]
        for cycle in cycles:
            if permutation[cycle[0]] not in cycle:
                raise ValueError('Position must be restored before adjusting orientation')
            shift=cycle.index(permutation[cycle[0]])
            if any(permutation[s]!=cycle[(i+shift)%prime] for i,s in enumerate(cycle)):
                raise ValueError('Mirrored or impossible core orientation')
            values.append(shift)
        result[prime]=tuple(values)
    return result


def independent_relation(vector,basis,prime):
    row=list(vector)
    for pivot,known in sorted(basis.items()):
        factor=row[pivot]
        if factor:
            row=[(a-factor*b)%prime for a,b in zip(row,known)]
    pivot=next((i for i,v in enumerate(row) if v),None)
    if pivot is None:
        return False
    scale=pow(row[pivot],-1,prime)
    basis[pivot]=tuple(v*scale%prime for v in row)
    return True


def relation_coefficients(target,relations,prime):
    basis={}
    width=len(relations)
    for index,relation in enumerate(relations):
        row=list(relation['vector'])
        coefficients=[int(i==index) for i in range(width)]
        for pivot,(known,combination) in sorted(basis.items()):
            factor=row[pivot]
            row=[(a-factor*b)%prime for a,b in zip(row,known)]
            coefficients=[(a-factor*b)%prime for a,b in zip(coefficients,combination)]
        pivot=next((i for i,v in enumerate(row) if v),None)
        if pivot is not None:
            scale=pow(row[pivot],-1,prime)
            basis[pivot]=(tuple(v*scale%prime for v in row),
                          tuple(v*scale%prime for v in coefficients))
    row=list(target)
    result=[0]*width
    for pivot,(known,combination) in sorted(basis.items()):
        factor=row[pivot]
        row=[(a-factor*b)%prime for a,b in zip(row,known)]
        result=[(a+factor*b)%prime for a,b in zip(result,combination)]
    if any(row):
        raise ValueError('The entered core violates an orientation constraint')
    return result


@lru_cache(maxsize=1)
def _cycles():
    return json.loads((Path(__file__).parent/'data'/'icosahedron_cycles.json').read_text(encoding='utf-8'))


@lru_cache(maxsize=1)
def _cores():
    data=(Path(__file__).parent/'data'/'icosahedron_core.bin').read_bytes()
    records=json.loads(zlib.decompress(data))
    try:
        short=json.loads(zlib.decompress((Path(__file__).parent/'data'/'icosahedron_short_core.bin').read_bytes()))
        for n,record in short.items():
            base=records.get(n)
            if not base or record.get('geometry')!=base.get('geometry'):continue
            for replacement in record.get('replacements',()):
                relations=base['relations'].get(replacement['prime'],())
                index=replacement['index']
                if not isinstance(index,int) or not 0<=index<len(relations):continue
                original=relations[index]
                if original['word']==replacement['original'] and len(replacement['word'])<len(original['word']):
                    original['word']=replacement['word']
    except (OSError,ValueError,KeyError,TypeError,zlib.error):
        pass
    return records


@lru_cache(maxsize=1)
def _edge_data():
    try:
        data=(Path(__file__).parent/'data'/'icosahedron_edges.bin').read_bytes()
        return json.loads(zlib.decompress(data))
    except (OSError,ValueError):
        return {}


@lru_cache(maxsize=2)
def _edge_generators(order):
    """Short conjugate words that span the mod-2 edge-flip kernel.

    Conjugating every stored edge-orientation relation by each legal turn gives
    a heavily overcomplete set of kernel words. The stored basis needs about
    fifteen of its long words for a typical target; because the kernel has
    dimension twenty-nine, this conjugate set has a large null space and a
    target can instead be written as a handful of the conjugates. The set is
    bundled by ``scripts/build_icosahedron_edges.py``; if it is missing, the
    same words are rebuilt from the stored relations.
    """
    cube=PolyhedralPuzzle('icosahedron',order)
    g=cube.geometry
    record=_edge_data().get(str(order))
    if record is not None and record.get('geometry')==geometry_key(g):
        return {int(key):(len(word),tuple(Move(*move) for move in word))
                for key,word in record['generators']}
    points=core_points(cube)
    ids={s:i for i,s in enumerate(points)}
    units=orientation_units(cube,points)
    core=_cores()[str(order)]
    atoms=tuple(Move(m.axis,m.layer,p*g.spec.step(m.axis))
                for m in cube.moves() for p in range(1,g.spec.order(m.axis)))
    generators={}
    for relation in core['relations']['2']:
        base=tuple(Move(*m) for m in relation['word'])
        for atom in (None,)+atoms:
            word=base if atom is None else simplify((atom.inverse(5),)+base+(atom,),5)
            full=apply_word(g,word)
            permutation=tuple(ids[full[s]] for s in points)
            try:
                vector=orientation_vector(permutation,units)[2]
            except ValueError:
                continue
            if not any(vector):
                continue
            key=0
            for i,value in enumerate(vector):
                key|=(value&1)<<i
            current=generators.get(key)
            if current is None or len(word)<current[0]:
                generators[key]=(len(word),word)
    return generators


def _extended_edge_choice(goal, table, masks, lengths, decode, stride, cancel):
    """Clear difficult flip patterns in at most six generator words."""
    def closest(target, count):
        return sorted(range(len(masks)),
                      key=lambda i: ((target ^ masks[i]).bit_count(), lengths[i]))[:count]

    prefixes = {}
    for first in closest(goal, 12):
        rest = goal ^ masks[first]
        prefixes[(first,)] = rest
        for second in closest(rest, 5):
            if first != second:
                prefixes[tuple(sorted((first, second)))] = rest ^ masks[second]

    best = None
    for prefix, remainder in prefixes.items():
        if cancel and cancel():
            raise InterruptedError()
        cost = sum(lengths[i] for i in prefix)
        for extra in (None, *closest(remainder, 28)):
            residual = remainder if extra is None else remainder ^ masks[extra]
            indices = prefix if extra is None else prefix + (extra,)
            remaining = table.get(residual)
            if residual and remaining is None:
                continue
            total = cost + (0 if extra is None else lengths[extra])
            if residual:
                total += remaining // stride
                indices += decode(remaining)
            if best is None or total < best[0]:
                best = total, indices

    if best is None:
        # Try the most promising residuals against the complete four-part table.
        ranked = sorted(prefixes.items(), key=lambda pair: (pair[1].bit_count(), len(pair[0])))
        for prefix, residual in ranked[:6]:
            cost = sum(lengths[i] for i in prefix)
            for index, (key, record) in enumerate(table.items()):
                if index % 2048 == 0 and cancel and cancel():
                    raise InterruptedError()
                other = table.get(residual ^ key)
                if other is not None:
                    total = cost + record // stride + other // stride
                    indices = prefix + decode(record) + decode(other)
                    if best is None or total < best[0]:
                        best = total, indices
            if best is not None:
                break
    if best is None:
        return None
    return tuple(i for i in dict.fromkeys(best[1]) if best[1].count(i) % 2)


def _sparse_edge_orientation(target,order,limit=900,*,extended=False,cancel=None):
    """Express a mod-2 target as a few conjugate words using a meet in middle.

    Pairs of generator words are tabulated, so any target that is a sum of up
    to four generators is found by one lookup plus one scan. Returns None when
    no representation within the tabulated weight exists, in which case the
    caller falls back to the stored basis.
    """
    if not any(target):
        return []
    generators=_edge_generators(order)
    if not generators:
        return None
    items=sorted(generators.items(),key=lambda entry:entry[1][0])
    if len(items)>limit:
        items=items[:limit]
        # Keep every stored basis vector so the retained subset still spans the
        # whole kernel; otherwise some targets could never be represented here.
        present={key for key,_ in items}
        core=_cores().get(str(order))
        for relation in core['relations']['2'] if core else ():
            key=0
            for i,value in enumerate(relation['vector']):
                key|=(value&1)<<i
            if key not in present and key in generators:
                items.append((key,generators[key]))
                present.add(key)
    vecs=[entry[0] for entry in items]
    lengths=[entry[1][0] for entry in items]
    words=[entry[1][1] for entry in items]
    goal=0
    for i,value in enumerate(target):
        goal|=(value&1)<<i
    table={}
    size=len(vecs)
    radix=size+1
    stride=radix*radix
    def decode(record):
        code=record%stride
        if code<radix:
            return (code-1,)
        first,second=divmod(code,radix)
        return (first-1,second-1)
    for i in range(size):
        table.setdefault(vecs[i],lengths[i]*stride+i+1)
    for i in range(size):
        vi=vecs[i]
        li=lengths[i]
        for j in range(i+1,size):
            key=vi^vecs[j]
            cost=li+lengths[j]
            current=table.get(key)
            if current is None or cost<current//stride:
                table[key]=cost*stride+(i+1)*radix+j+1
    goal_hit=table.get(goal)
    best=goal_hit//stride if goal_hit is not None else None
    choice=decode(goal_hit) if goal_hit is not None else None
    for key,record in table.items():
        other=table.get(goal^key)
        if other is None:
            continue
        total=record//stride+other//stride
        if best is not None and total>=best:
            continue
        combination=decode(record)
        other_combination=decode(other)
        if set(combination)&set(other_combination):
            continue
        if best is None or total<best:
            best=total
            choice=combination+other_combination
    if choice is None and extended:
        choice = _extended_edge_choice(goal, table, vecs, lengths, decode, stride, cancel)
    if choice is None:
        return None
    return [words[i] for i in choice]


@lru_cache(maxsize=1)
def _twist_data():
    try:
        data=(Path(__file__).parent/'data'/'icosahedron_twists.bin').read_bytes()
        return json.loads(zlib.decompress(data))
    except (OSError,ValueError):
        return {}


@lru_cache(maxsize=2)
def _twist_generators(order):
    """Short sum-zero conjugates and the long sum-carrying twist relations.

    Eleven stored relations have a coordinate sum of zero and their conjugates
    keep that sum, so together with one sum-carrying relation they still span
    the full twelve-dimensional twist kernel. The families are bundled by
    ``scripts/build_icosahedron_twists.py``.
    """
    record=_twist_data().get(str(order))
    if record is None:
        return [], []
    geometry=PolyhedralPuzzle('icosahedron',order).geometry
    if record.get('geometry')!=geometry_key(geometry):
        return [], []
    short=[(tuple(vector),tuple(Move(*m) for m in word))
           for vector,word in record['short']]
    longer=[(tuple(vector),tuple(Move(*m) for m in word))
            for vector,word in record['long']]
    return short,longer


def _scaled(word,coefficient):
    if coefficient<=2:
        return word*coefficient
    return inverse_word(word,5)*(5-coefficient)


def _sparse_twist_orientation(target,order,limit=150):
    """Write a mod-5 twist target as a long relation plus a few conjugates.

    The sum of the corner rotations is the only twist-kernel invariant that
    conjugating the short relations cannot change, so one long relation fixes
    it and the sum-zero remainder is solved in the short table. Returns None if
    the bundled generators are unavailable, so the caller keeps the basis.
    """
    if not any(target):
        return []
    short,longer=_twist_generators(order)
    if not short:
        return None
    items=short[:limit]
    vecs=[vector for vector,_ in items]
    lengths=[len(word) for _,word in items]
    words=[word for _,word in items]
    size=len(vecs)
    # Each twist coordinate fits in a nibble. Sums are at most eight, so
    # adding three uses the high bit to mark precisely the lanes above four.
    lanes = ((1 << (4 * len(target))) - 1) // 15
    bias, high = 3 * lanes, 8 * lanes

    def pack(vector):
        return sum(int(twist) << (4 * i) for i, twist in enumerate(vector))

    def reduce_lanes(value):
        return value - 5 * (((value + bias) & high) >> 3)

    scaled_vectors = [tuple(pack((coefficient * x) % 5 for x in vector)
                            for coefficient in range(1, 5)) for vector in vecs]
    costs = [(length, 2 * length, 2 * length, length) for length in lengths]
    table={}
    for i in range(size):
        for coefficient, (key, cost) in enumerate(zip(scaled_vectors[i], costs[i]), 1):
            current=table.get(key)
            if current is None or cost<current[0]:
                table[key]=(cost,((i,coefficient),))
    for i in range(size):
        for j in range(i+1,size):
            for ci, (a, base) in enumerate(zip(scaled_vectors[i], costs[i]), 1):
                for cj, (b, extra) in enumerate(zip(scaled_vectors[j], costs[j]), 1):
                    key = reduce_lanes(a + b)
                    cost = base + extra
                    current=table.get(key)
                    if current is None or cost<current[0]:
                        table[key]=(cost,((i,ci),(j,cj)))
    def query(remainder):
        best=None
        choice=None
        packed = pack(remainder)
        hit=table.get(packed)
        if hit is not None:
            best,choice=hit
        # Add five per coordinate before subtracting to avoid a borrow
        # between adjacent lanes.
        offset = packed + 5 * lanes
        for key,(cost,combination) in table.items():
            need = reduce_lanes(offset - key)
            other=table.get(need)
            if other is None:
                continue
            if {i for i,_ in combination}&{i for i,_ in other[1]}:
                continue
            total=cost+other[0]
            if best is None or total<best:
                best=total
                choice=combination+other[1]
        return best,choice
    goal=tuple(target)
    if sum(goal)%5==0:
        _cost,choice=query(goal)
        if choice is None:
            return None
        return [_scaled(words[i],coefficient) for i,coefficient in choice]
    best=None
    best_words=None
    tried=0
    for vector,word in longer:
        if sum(vector)%5==0:
            continue
        inv_sum=pow(sum(vector)%5,-1,5)
        coefficient=(sum(goal)%5*inv_sum)%5
        remainder=tuple((a-coefficient*b)%5 for a,b in zip(goal,vector))
        _cost,choice=query(remainder)
        tried+=1
        if choice is None:
            continue
        total=min(coefficient,5-coefficient)*len(word)+_cost
        if best is None or total<best:
            best=total
            best_words=[_scaled(word,coefficient)]+[_scaled(words[i],c)
                                                    for i,c in choice]
        if tried>=4:
            break
    return best_words


def _basis_orientation(target,prime,core):
    """The stored basis representation, always able to reach every target."""
    relations=core['relations'][str(prime)]
    coefficients=relation_coefficients(target,relations,prime)
    result=[]
    for coefficient,relation in zip(coefficients,relations):
        if coefficient:
            word=tuple(Move(*m) for m in relation['word'])
            if coefficient>prime//2:
                result.append(inverse_word(word,5)*(prime-coefficient))
            else:
                result.append(word*coefficient)
    return result


def _destination(work,g,orbit,labeled=None):
    """Where each piece of an orbit must travel, expressed in orbit indices."""
    if labeled is None:
        labeled=identify(work)
    indexes={p:i for i,p in enumerate(orbit)}
    destination=[None]*len(orbit)
    for home in orbit:
        position=g.stickers[labeled[g.pieces[home][0]]].piece
        destination[indexes[position]]=indexes[home]
    return destination


def _optimized_destination(work,g,orbit,labeled,trials=256):
    """Pick the same-colour labelling that leaves the fewest three-cycles.

    Single-colour orbits let any same-colour piece claim any same-colour home,
    and different choices change the permutation's cycle structure even though
    only its cycle count, not its conjugation, matters. A short random search
    among those labellings often removes a three-cycle or two per orbit; the
    replay cost is about fifteen turns each.
    """
    n=len(orbit)
    indexes={p:i for i,p in enumerate(orbit)}
    def build(labels):
        destination=[None]*n
        for home in orbit:
            position=g.stickers[labels[g.pieces[home][0]]].piece
            destination[indexes[position]]=indexes[home]
        return destination
    base=build(labeled)
    try:
        best=len(three_cycles(base))
        best_destination=base
    except ValueError:
        best=None
        best_destination=None
    # `labeled` maps each home sticker to the sticker where that home's piece
    # currently sits. Reassigning those current locations among homes of the
    # same face keeps every piece on a matching-colour slot while changing the
    # permutation's cycle structure.
    by_face={}
    for piece in orbit:
        sticker=g.pieces[piece][0]
        by_face.setdefault(g.stickers[sticker].face,[]).append(sticker)
    rng=random.Random(20240917)
    for _ in range(trials):
        labels=list(labeled)
        for face,homes in by_face.items():
            values=[labeled[home] for home in homes]
            rng.shuffle(values)
            for home,value in zip(homes,values):
                labels[home]=value
        try:
            candidate=build(labels)
            count=len(three_cycles(candidate))
        except ValueError:
            continue
        if best is None or count<best:
            best=count
            best_destination=candidate
    return best_destination if best_destination is not None else base


@lru_cache(maxsize=1)
def _icosamate_chain():
    geometry = PolyhedralPuzzle('icosahedron', 2).geometry
    data = json.loads(zlib.decompress((Path(__file__).parent / 'data/icosamate_chain.bin').read_bytes()))
    if data['geometry'] != geometry_key(geometry):
        raise ValueError('Icosamate chain does not match this model')
    chains = []
    for encoded in data['chains']:
        rows = []
        for pivot, records in encoded:
            if len(records) == 1:
                continue
            row = {}
            for slot, raw in records.items():
                undo = inverse_word(tuple(Move(*m) for m in raw), 5)
                action = bytes(apply_word(geometry, undo))
                row[int(slot)] = bytes.maketrans(bytes(range(len(action))), action), undo
            rows.append((pivot, row))
        chains.append(rows)
    return chains


@lru_cache(maxsize=1)
def _icosamate_frames():
    from solver.polyhedral_cycle_symmetry import _slot_rotations, _turn_rotations

    geometry = PolyhedralPuzzle('icosahedron', 2).geometry
    axes = tuple(range(len(geometry.spec.axes)))
    identity = tuple(range(len(geometry.stickers)))
    certified = {mapping for mapping, _ in _turn_rotations('icosahedron', 2)}
    rotations = tuple((mapping, tuple(slots.tolist())) for mapping, _, slots in
                      _slot_rotations('icosahedron', 2) if mapping in certified)
    return ((axes, identity),) + rotations


def _sift_icosamate(state, chains, cancel, *, required=None):
    from solver.polyhedral import inverse

    identity = tuple(range(len(state)))
    if state == identity:
        return ()
    solved = bytes(identity)
    best = None
    for mapping, slots in _icosamate_frames():
        if cancel and cancel():
            raise InterruptedError()
        back = inverse(mapping)
        oriented = [0] * len(slots)
        for home, position in enumerate(state):
            oriented[slots[home]] = slots[position]
        for backwards, permutation in ((False, oriented), (True, inverse(oriented))):
            for rows in chains:
                current = bytes(permutation)
                word = []
                for pivot, row in rows:
                    entry = row.get(current[pivot])
                    if entry is None:
                        raise ValueError('Unreachable Icosamate piece placement')
                    action, undo = entry
                    current = current.translate(action)
                    word.extend(undo)
                complete = (current == solved if required is None
                            else all(current[s] == s for s in required))
                if not complete:
                    raise ValueError('Unreachable Icosamate orientation')
                candidate = simplify(word, 5)
                if best is None or len(candidate) < len(best):
                    if backwards:
                        candidate = inverse_word(candidate, 5)
                    best = tuple(Move(back[m.axis], m.layer, m.amount) for m in candidate)
    return best


def _solve_icosamate(cube, cancel):
    from solver.solution_loops import _replay_solved

    best = _sift_icosamate(identify(cube), _icosamate_chain(), cancel)
    if not _replay_solved(cube, best, cancel):
        raise ValueError('Icosamate solution replay failed')
    return best


@lru_cache(maxsize=3)
def _corner_projection(order):
    """Match oriented corners and certify the shallow layer on every axis."""
    reference = PolyhedralPuzzle('icosahedron', 2)
    target = PolyhedralPuzzle('icosahedron', order)

    def corner_signature(geometry, slot):
        sticker = geometry.stickers[slot]
        return sticker.face, tuple(sorted(geometry.stickers[s].face for s in geometry.pieces[sticker.piece]))

    def corner_slots(cube):
        return tuple(s for p in piece_orbits(cube.puzzle_kind, cube.n)[0]
                     for s in cube.geometry.pieces[p])

    by_corner = {corner_signature(target.geometry, s): s for s in corner_slots(target)}
    low_slots = corner_slots(reference)
    mapping = {s: by_corner[corner_signature(reference.geometry, s)] for s in low_slots}
    for move in reference.moves():
        low = reference.geometry.permutation(move)
        high = target.geometry.permutation(move)
        if any(high[j] != mapping[low[i]] for i, j in mapping.items()):
            raise ValueError('Icosamate corner projection does not match the layer action')
    rows = [(pivot, row) for pivot, row in _icosamate_chain()[0] if pivot in mapping]
    return len(reference.colors), mapping, (rows,)


def _projected_corner_word(cube, cancel):
    size, mapping, chains = _corner_projection(cube.n)
    back = {j: i for i, j in mapping.items()}
    labelled = identify(cube, only=(0,))
    state = list(range(size))
    for i, j in mapping.items():
        state[i] = back[labelled[j]]
    return _sift_icosamate(tuple(state), chains, cancel, required=mapping)


def _prepare_native_turns(cube, cancel, width, depth):
    from solver.high_minx_reduction import native_beam
    from solver.polyhedral_optimize import _atoms

    work = cube.entered()
    positions = [p for orbit in piece_orbits(cube.puzzle_kind, cube.n) if len(orbit) > 1 for p in orbit]
    word = native_beam(work, positions, cancel, width=width, max_depth=depth, allowed_moves=_atoms(work))
    return work, tuple(word)


def solve_icosahedron(cube, cancel=None, progress=None, *, refine=None):
    """Select by the complete replay, including orientation and outer pieces."""
    if cube.n == 2:
        if cancel and cancel():
            raise InterruptedError()
        word = _solve_icosamate(cube, cancel)
        if refine is not None:
            word = refine(word)
        if len(word) >= 100:
            prepared, prefix = _prepare_native_turns(cube, cancel, 18, 14)
            if prefix:
                from solver.solution_loops import _replay_solved

                try:
                    candidate = simplify(prefix + _solve_icosamate(prepared, cancel), 5)
                except ValueError:
                    candidate = None
                if candidate is not None:
                    candidate = refine(candidate) if refine else candidate
                    if len(candidate) < len(word) and _replay_solved(cube, candidate, cancel):
                        word = candidate
        if progress:
            progress(1, 1)
        return word
    best = _solve_icosahedron(cube, cancel, progress)
    if refine is not None:
        best = refine(best)
    if len(best) < {4: 900, 5: 1500}.get(cube.n, 64):
        return best

    from solver.solution_loops import _replay_solved

    def consider(candidate):
        nonlocal best
        if refine is not None:
            candidate = refine(candidate)
        if len(candidate) < len(best) and _replay_solved(cube, candidate, cancel):
            best = candidate

    if progress:
        progress(-1, 0)
    try:
        prefix = _projected_corner_word(cube, cancel)
        if prefix:
            prepared = cube.entered()
            for move in prefix:
                prepared.apply_move(move)
            tail = _solve_icosahedron(prepared, cancel, replan_positions=True, extended_edges=True)
            consider(simplify(prefix + tail, 5))
    except ValueError:
        pass
    if len(best) <= _CORNER_ROUTE_TARGETS[cube.n]:
        if progress:
            progress(1, 1)
        return best

    retry_cancel = cancel
    if cube.n >= 4:
        deadline = monotonic() + (2.5 if cube.n == 4 else 3.5)

        def retry_cancel():
            if cancel and cancel():
                raise InterruptedError()
            if monotonic() >= deadline:
                raise TimeoutError('Optional Icosamate route budget reached')
            return False

    try:
        consider(_solve_icosahedron(cube, retry_cancel, replan_positions=True))
    except (TimeoutError, ValueError):
        pass
    if cube.n == 3:
        from solver.polyhedral_cycle_symmetry import _slot_rotations, _turn_rotations

        rotations = _slot_rotations(cube.puzzle_kind, cube.n)
        if rotations:
            certified = {axes for axes, _ in _turn_rotations(cube.puzzle_kind, cube.n)}
            goal = tuple(sticker.face for sticker in cube.geometry.stickers)
            for axes, _, slots in (rotations[0], rotations[2 * len(rotations) // 3]):
                if cancel and cancel():
                    raise InterruptedError()
                if axes not in certified:
                    continue
                colours = {goal[i]: goal[j] for i, j in enumerate(slots)}
                entered = cube.entered()
                for i, j in enumerate(slots):
                    entered.colors[j] = colours[cube.colors[i]]
                try:
                    word = _solve_icosahedron(entered, cancel)
                except ValueError:
                    continue
                axes_back = {new: old for old, new in enumerate(axes)}
                consider(tuple(Move(axes_back[m.axis], m.layer, m.amount) for m in word))
    if progress:
        progress(1, 1)
    return best


def _centre_exchanges(cube, orbits, index, cancel):
    """Use short commutators while the affected outer rings are still free."""
    from solver.polyhedral_cycle_symmetry import cycle_variants

    a, b, future = {
        7: (Move(0), Move(1, 3), (1, 2, 4, 5, 6)),
        4: (Move(0, 1), Move(1, 2), (5, 6)),
    }[index]
    protected = tuple(s for i, orbit in enumerate(orbits) if i != index and i not in future
                      for p in orbit for s in cube.geometry.pieces[p])
    word = a, b, a.inverse(5), b.inverse(5)
    return tuple(cycle_variants(cube, orbits[index], word, protected, cancel)), protected


def _solve_icosahedron(cube,cancel=None,progress=None,*,replan_positions=False,extended_edges=False):
    """Solve core constraints first, then the sixty-piece orbits in order."""
    work=cube.entered()
    g=work.geometry
    identify(work)
    if cancel and cancel():
        raise InterruptedError()
    core=_cores().get(str(cube.n))
    if core is None or core['geometry']!=geometry_key(g):
        raise ValueError('The Icosamate core assets do not match this model')
    solution=[]
    def execute(word):
        for i,move in enumerate(word):
            if i%128==0 and cancel and cancel():
                raise InterruptedError()
            work.apply_move(move)
        solution.extend(word)
    orbits=piece_orbits(cube.puzzle_kind,cube.n)
    for index,orbit in enumerate(orbits):
        if len(orbit)==60:
            continue
        if cancel and cancel():
            raise InterruptedError()
        if progress:
            progress(index,len(orbits)+2)
        destination=_destination(work,g,orbit)
        cycles=three_cycles(destination)
        if not cycles:
            continue
        macro=core['position_cycles'][str(index)]
        primitive=tuple(Move(*move) for move in macro['word'])
        base = tuple(macro['base'])
        roots = None
        if cube.n == 5 and index == 7:
            roots, _ = _centre_exchanges(work, orbits, index, cancel)
        if roots:
            base, primitive = roots[0]
        transports=Transports(work,orbit,base,cancel,both_directions=True,
                              primitive=primitive,cycle_roots=roots or None)
        if len(g.pieces[orbit[0]])==1:
            # Single-colour core centres have no visible identity, so equivalent
            # cycle splits and processing orders are searched for the shortest
            # replay. Multicolour corners and edges keep their fixed split.
            execute(orbit_word(transports,orbit,destination,primitive,solution,
                               alternatives=True))
        elif replan_positions:
            plan = orbit_word(transports, orbit, destination, primitive, solution,
                              alternatives=True, search_budget=.06)
            execute(costed_cycle_word(transports, orbit, destination, primitive, plan, solution, budget=.14))
        else:
            for cycle in cycles:
                execute(transports.conjugate(tuple(orbit[i] for i in cycle),primitive))
    points=core_points(work)
    point_index={s:i for i,s in enumerate(points)}
    full=identify(work)
    state=tuple(point_index[full[s]] for s in points)
    orientations=orientation_vector(state,orientation_units(work,points))
    for prime in (5,2):
        target=tuple(-v%prime for v in orientations[prime])
        if prime==2:
            words=_sparse_edge_orientation(target,cube.n,extended=extended_edges,cancel=cancel)
            if extended_edges and words is not None:
                basis = _basis_orientation(target,prime,core)
                words = min(words, basis, key=lambda option: sum(map(len, option)))
        else:
            words=_sparse_twist_orientation(target,cube.n)
        if words is None:
            words=_basis_orientation(target,prime,core)
        for word in words:
            execute(word)
    targets={i:orbit for i,orbit in enumerate(orbits)
             if len(orbit)==60}
    record=_cycles().get(str(cube.n))
    if record is None or record['geometry']!=geometry_key(g):
        raise ValueError('The Icosamate solver assets do not match this model')
    outer_labeled = identify(work) if cube.n != 5 else None
    for stage,(index,orbit) in enumerate(targets.items()):
        if cancel and cancel():
            raise InterruptedError()
        if progress:
            progress(stage,len(targets))
        # The shorter fifth-order centre exchange can move the next two
        # rings. Read each ring after the preceding stage has run.
        if cube.n == 5:
            outer_labeled = identify(work, only=(index,))
        if len(g.pieces[orbit[0]])==1:
            destination=_optimized_destination(work,g,orbit,outer_labeled)
        else:
            destination=_destination(work,g,orbit,outer_labeled)
        cycles=three_cycles(destination)
        if not cycles:
            continue
        macro=record['cycles'][str(index)]
        primitive=tuple(Move(*move) for move in macro['word'])
        base = tuple(macro['base'])
        roots = None
        protected = None
        if cube.n == 5 and index == 4:
            roots, protected = _centre_exchanges(work, orbits, index, cancel)
            if roots:
                base, primitive = roots[0]
        if cube.n >= 4 and len(primitive) == 8:
            from solver.polyhedral_cycle_symmetry import single_overlap_cycles
            roots = single_overlap_cycles(work, index, cancel)
        transports=Transports(work,orbit,base,cancel,both_directions=True,
                              primitive=primitive,cycle_roots=roots)
        is_centre = len(g.pieces[orbit[0]]) == 1
        word = orbit_word(transports,orbit,destination,primitive,solution,alternatives=is_centre)
        if cube.n == 5:
            word = insertion_cycle_word(work, transports, orbit, destination, primitive, word, solution)
        elif cube.n == 4:
            word = costed_cycle_word(transports, orbit, destination, primitive, word, solution, budget=.14)
        if cube.n == 5 and is_centre:
            from solver.polyhedral_reduction import color_orbit_word
            word = color_orbit_word(work, transports, orbit, primitive, word, solution,
                                    budget=.075, protected=protected)
        execute(word)
    if not work.is_solved():
        raise ValueError('Icosamate reduction replay failed')
    return simplify(solution,5)
