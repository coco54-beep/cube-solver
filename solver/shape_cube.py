"""Solve virtual cubies, then visible centre orientations, and replay geometry."""
import time

from cube.conversion import cubies_to_facelets
from solver.result import SolveResult,SolveStage

_DIAGONAL_KINDS = {'axis','windmill','fisher'}
_SQUARE_CAP_ENDINGS = tuple((u,0,0,d,0,0) for u in range(4) for d in range(4))


def _combined_result(moves):
    moves = list(moves)
    return SolveResult(True,moves,'',0,len(moves),
                       [SolveStage('shape.body_centres','shape.body_centres',moves)])


def _side_centres(twists,cancelled):
    """Only the four side centres of Windmill/Fisher need orientation.

    Top/bottom square centres can absorb virtual parity and arbitrary quarter
    turns. Choose the shortest existing centre macro for any such endpoint,
    avoiding rejection of a valid input with invisible centre rotations.
    """
    from solver.mastermorphix import center_solution
    if all(twists[i]==0 for i in (1,2,4,5)):
        return []
    best=None
    for top in range(4):
        for bottom in range(4):
            if cancelled():
                raise InterruptedError()
            target=(top,twists[1],twists[2],bottom,twists[4],twists[5])
            if sum(target)%2:
                continue
            moves=center_solution(target)
            if best is None or len(moves)<len(best):
                best=moves
    return best


def solve_shape_cube(cube,cancel_event=None,progress_callback=None,optimize_budget=1.0):
    started=time.perf_counter()
    cancelled=lambda:cancel_event is not None and cancel_event.is_set()
    if cube.puzzle_kind=='dodecahedron_2':
        from cube.cube2 import Cube2
        from solver.solver2 import solve_2x2

        result=solve_2x2(Cube2({p:c.clone() for p,c in cube.cubies.items()}),
                         cancel_event=cancel_event, progress_callback=progress_callback)
        if result.success and _replays_shape(cube,result.moves,cancelled):
            return result
    if cube.n == 4:
        from cube.high_shape import normalize_high_shape_input
        try:
            work=normalize_high_shape_input(cube,cancelled)
        except ValueError as exc:
            return SolveResult(False,[],str(exc),int((time.perf_counter()-started)*1000),0,[])
        result=solve_four_layer_shell(work,cancel_event,progress_callback)
        if result.success:
            if not _replays_shape(cube,result.moves,cancelled):
                return SolveResult(False,[],'shape.error.replay',int((time.perf_counter()-started)*1000),0,[])
        result.elapsed_ms=int((time.perf_counter()-started)*1000)
        return result
    baseline=_solve_shape_cube(cube,cancel_event,progress_callback)
    if not baseline.success or cube.n!=3 or not baseline.moves:
        return baseline
    if cube.puzzle_kind == 'pandora':
        if baseline.move_count > 17 and optimize_budget > 0:
            from solver.solver3 import short_body_words

            facelets = cubies_to_facelets(cube.cubies, 3)
            candidates = short_body_words(facelets, min(.28, optimize_budget), cancelled,
                                           max_length=baseline.move_count - 1)
            for word in sorted(candidates, key=lambda word: (len(word), word)):
                if len(word) < baseline.move_count and _replays_shape(cube, word, cancelled):
                    moves = list(word)
                    baseline.moves = moves
                    baseline.move_count = len(moves)
                    baseline.message = ''
                    baseline.stages = [SolveStage('twophase', 'hkociemba two-phase solver', moves)]
                    break
        baseline.elapsed_ms = int((time.perf_counter() - started) * 1000)
        return baseline
    from solver.solver_n import _compress
    best=baseline
    prepared = cube
    endings = ((0,)*6,)
    diagonal = cube.puzzle_kind in _DIAGONAL_KINDS
    if diagonal and optimize_budget > 0 and best.move_count > 18:
        if cube.puzzle_kind == 'fisher':
            from cube.shape_cube import normalize_fisher
            prepared = normalize_fisher(cube)
        if cube.puzzle_kind != 'axis':
            endings = _SQUARE_CAP_ENDINGS
        best = _direct_diagonal(prepared,cube,endings,best,.68*optimize_budget,cancelled)
        if best.move_count <= 24:
            best.elapsed_ms=int((time.perf_counter()-started)*1000)
            return best
    deadline=time.perf_counter()+max(0,optimize_budget)*(.7 if diagonal else 1.)
    # Distinct body solves expose distinct centre twists. Rank their complete
    # body+centre result, rather than choosing only the shortest cubie solve.
    for prefix in ((),('R',),('U',),('F',),("R'",),("U'",),("F'",)):
        if time.perf_counter()>=deadline:break
        if cancel_event is not None and cancel_event.is_set():raise InterruptedError()
        trial=cube.clone();trial.apply_moves(prefix)
        try:
            candidate=_solve_shape_cube(trial,cancel_event,None,max_length=18,timeout=.15)
        except InterruptedError:
            raise
        except Exception:
            continue
        if not candidate.success:continue
        moves=_compress(list(prefix)+candidate.moves,3)
        if len(moves)>=len(best.moves):continue
        replay=cube.clone();replay.apply_moves(moves)
        if replay.is_solved():
            best=_combined_result(moves)
    if (optimize_budget>0 and (diagonal and best.move_count>=29
            or cube.puzzle_kind in ('dodecahedron_3','rhombic_3') and best.move_count>=32)):
        moves=_shorter_visible_centres(prepared,best.moves,min(.52 if diagonal else .7,optimize_budget),
                                       cancelled,endings=endings,replay_cube=cube,even_centres=diagonal)
        if len(moves)<best.move_count:
            best=_combined_result(moves)
    if cancel_event is not None and cancel_event.is_set():raise InterruptedError()
    best.elapsed_ms=int((time.perf_counter()-started)*1000)
    return best


def _direct_diagonal(work, original, endings, best, seconds, cancelled):
    from solver.shape_centres import centre_body_words

    allowed = tuple(sum(1 << amount for amount in set(values)) for values in zip(*endings))
    trials = [(work, seconds)]
    if work.puzzle_kind == 'fisher':
        from itertools import combinations
        from cube.high_shape import equivalent_pieces
        from cube.mastermorphix import make_piece

        alternatives = []
        for pos,piece in work.cubies.items():
            if len(piece.stickers) != 2 or piece.home[1] != 0:
                continue
            frame = next((f for h,f in equivalent_pieces(work,piece.home,piece.frame,pos)
                          if h == piece.home and f != piece.frame),None)
            if frame is not None:
                alternatives.append((pos,make_piece(piece.home,pos,frame,3)))
        pairs = list(combinations(alternatives,2))
        trials = [(work,.8*seconds)]
        if pairs:
            # A pair of invisible equatorial flips keeps the 3×3 flip sum
            # legal. Compare a second label assignment from the same input.
            solved = type(work).solved(work.palette)
            pair = max(pairs,key=lambda pair:sum(color == solved.cubies[pos].stickers.get(side)
                                                for pos,piece in pair for side,color in piece.stickers.items()))
            alternate = work.clone()
            alternate.cubies.update(pair)
            trials.append((alternate,.35*seconds))
    for trial, budget in trials:
        words = centre_body_words(cubies_to_facelets(trial.cubies,3),trial.center_twists(),
                                  allowed,budget,cancelled,max_length=min(26,best.move_count-1))
        for word in sorted(words,key=len):
            if len(word) < best.move_count and _replays_shape(original,word,cancelled):
                best = _combined_result(word)
                break
        if best.move_count <= 22:
            break
    return best


def _replays_shape(cube, moves, cancelled):
    replay=cube.clone()
    for move in moves:
        if cancelled():
            raise InterruptedError()
        replay.apply_move(move)
    return replay.is_solved()


def solve_four_layer_shell(cube, cancel_event=None, progress_callback=None, *, piece_classes=None):
    """Compare four-layer reductions and retain complete shell reconstruction."""
    from solver.solver_n import solve_nxn

    cancelled=lambda:cancel_event is not None and cancel_event.is_set()
    result=solve_nxn(cube,cancel_event,progress_callback,
                     direct_inner_turns=cube.supports_inner_bands)
    if not cube.supports_inner_bands:
        return result
    if not result.success:
        return result if cancelled() else solve_nxn(cube,cancel_event,progress_callback)
    if result.move_count<=72:
        return result
    from solver.mastermorphix import _shorten_four
    if piece_classes is None:
        from cube.high_shape import shape_groups
        piece_classes,_=shape_groups(cube.puzzle_kind,cube.n)
    try:
        candidate=_shorten_four(cube,result,cancel_event,None,piece_classes=piece_classes,
                                compare_body_centres=cube.puzzle_kind in _DIAGONAL_KINDS)
    except (OSError,ValueError):
        if cancelled():
            raise InterruptedError()
        return result
    if candidate is not result:
        candidate.stages=[SolveStage('shape.body_centres','shape.body_centres',candidate.moves)]
    return candidate


def _shorter_visible_centres(cube, best, seconds, cancelled, *, endings=((0,)*6,),
                             replay_cube=None, even_centres=False):
    """Rank body solutions by the cost of restoring their visible centres."""
    from cube.mastermorphix import AXIS_FACES
    from solver.mastermorphix import _compact_moves, _join_centers, _outer_turn, center_solution
    from solver.solver3 import short_body_words

    def check():
        if cancelled():
            raise InterruptedError()

    start=cube.center_twists()
    replay_cube=cube if replay_cube is None else replay_cube
    facelets=cubies_to_facelets(cube.cubies,3)
    words=set(short_body_words(facelets,.7*seconds if even_centres else seconds,cancelled))
    if even_centres:
        from solver.shape_centres import centre_body_words

        # A body word leaving only half-turns on the visible centres can have
        # a much cheaper finish than one leaving quarter-turn corrections.
        allowed=tuple(15 if len(set(values))==4 else 5 for values in zip(*endings))
        words.update(centre_body_words(facelets,start,allowed,.3*seconds,cancelled,max_length=23))
    ranked=[]
    for word in words:
        check()
        twists=list(start)
        for move in word:
            face,_,amount=_outer_turn(move)
            index=AXIS_FACES.index(face)
            twists[index]=(twists[index]+amount)%4
        prefix=list(word)
        for ending in endings:
            delta=tuple((actual-goal)%4 for actual,goal in zip(twists,ending))
            if sum(delta)%2:
                continue
            moves=_compact_moves(prefix+center_solution(delta))
            ranked.append((len(moves),word,delta,moves))
    for _,word,twists,moves in sorted(ranked)[:12]:
        check()
        shorter,_=_join_centers(word,twists,time.perf_counter()+.012,check)
        proposal=min(moves,list(shorter),key=len)
        if len(proposal)<len(best) and _replays_shape(replay_cube,proposal,cancelled):
            best=proposal
    return best


def _solve_shape_cube(cube,cancel_event=None,progress_callback=None,max_length=20,timeout=3.0):
    from solver.solver3 import solve_3x3
    from solver.mastermorphix import center_solution
    start=time.perf_counter()
    def cancelled():
        return cancel_event is not None and cancel_event.is_set()
    if cancelled():
        raise InterruptedError()
    if len({piece.home for piece in cube.cubies.values()})!=len(cube.positions):
        return SolveResult(False,[],'shape.error.duplicate',0,0,[])
    if cube.puzzle_kind in ('windmill','fisher') and cube.is_solved():
        return SolveResult(True,[],'',int((time.perf_counter()-start)*1000),0,[])
    if cube.puzzle_kind=='fisher':
        from cube.shape_cube import normalize_fisher
        cube=normalize_fisher(cube)
    if cube.n==2:
        from cube.cube3 import Cube3
        from cube.cubie_model import Cubie
        from cube.mastermorphix import placements,transform
        from solver.solver3 import verify_3x3
        work=Cube3.solved()
        for pos,piece in cube.cubies.items():
            work.cubies[pos]=Cubie(piece.home,pos,dict(piece.stickers))
        facelets=cubies_to_facelets(work.cubies,3)
        if not verify_3x3(facelets)[0]:
            # An odd corner permutation is valid on a 2x2. Virtual edges
            # can supply the matching parity without changing its corners.
            a,b=(1,1,0),(1,0,1)
            pa,pb=work.cubies[a],work.cubies[b]
            valid=False
            for fa in placements(pa.home,b):
                for fb in placements(pb.home,a):
                    work.cubies[b]=Cubie(pa.home,b,{transform(fa,n):c for n,c in pa.stickers.items()})
                    work.cubies[a]=Cubie(pb.home,a,{transform(fb,n):c for n,c in pb.stickers.items()})
                    facelets=cubies_to_facelets(work.cubies,3)
                    if verify_3x3(facelets)[0]:
                        valid=True
                        break
                if valid:
                    break
            if not valid:
                return SolveResult(False,[],'shape.error.replay',0,0,[])
        result=solve_3x3(facelets)
    else:
        result=solve_3x3(cubies_to_facelets(cube.cubies,3),max_length=max_length,timeout=timeout)
    if not result.success:
        return result
    if cancelled():
        raise InterruptedError()
    replay=cube.clone()
    replay.apply_moves(result.moves)
    try:
        # Pandora's square, single-colour centres have fourfold symmetry.
        # A quarter-turn of a centre is already visually restored.
        if cube.puzzle_kind in ('windmill','fisher'):
            turns=_side_centres(replay.center_twists(),cancelled)
        else:
            turns=center_solution(replay.center_twists()) if cube.n==3 and cube.puzzle_kind!='pandora' else ()
    except ValueError:
        return SolveResult(False,[],'shape.error.centres',0,0,[])
    replay.apply_moves(turns)
    if not replay.is_solved():
        return SolveResult(False,[],'shape.error.replay',0,0,[])
    moves=list(result.moves)+list(turns)
    stages=list(result.stages)
    if turns:
        stages.append(SolveStage('shape.centres','shape.centres',list(turns)))
    return SolveResult(True,moves,'',int((time.perf_counter()-start)*1000),len(moves),stages)
