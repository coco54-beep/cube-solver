"""Mixup reduction: restore the real shell, then invoke 3x3/4x4 solving."""
from time import monotonic
from cube.articulated import MIXUP_MODELS,frame_key
from cube.appearance import ROTATIONS,transform_frame
from cube.polyhedral import Move,CUBE,mean
from solver.result import SolveResult,SolveStage

FACES=('U','R','F','D','L','B')


def valid_center_frame(facelets):
    """A 3x3 handoff needs a proper spatial centre arrangement."""
    from cube.colors import DEFAULT_COLORS
    colours={v:i for i,v in enumerate(DEFAULT_COLORS[f] for f in FACES)}
    try:centres=[colours[facelets[f][1][1]] for f in FACES]
    except (KeyError,IndexError):return False
    return any(all(sum(a*b for a,b in zip(transform_frame(rotation,CUBE[colour]),CUBE[face]))>1-1e-7
                   for face,colour in enumerate(centres)) for rotation in ROTATIONS)

def project_cube(cube,verify=True):
    """A single virtual facelet must contain one colour across ALL panels.

    Mixed 334/344 models first join their split inner pieces, then reduce to
    3x3. A genuine 444 model retains its four layers and reduces to 4x4.
    """
    from cube.mixup import _area,skins_cross
    faces=[[] for _ in range(6)]
    for home,pose in enumerate(cube.frames):
        frame=cube.orientations[pose]
        for poly,colour in cube.placed_faces(home):
            if colour<0:continue
            direction=transform_frame(frame,CUBE[colour])
            face=next((f for f,n in enumerate(CUBE) if sum(a*b for a,b in zip(direction,n))>1-1e-7),None)
            if face is None or any(abs(v)>1+1e-7 for p in poly for v in p):raise ValueError('mixup.shape_first')
            faces[face].append((poly,colour))
    for panels in faces:
        if abs(sum(_area(poly) for poly,colour in panels)-4)>1e-6:raise ValueError('mixup.shape_first')
        if any(skins_cross((p,),(q,)) for i,p in enumerate(panels) for q in panels[i+1:]):raise ValueError('mixup.shape_first')
    dimensions,plus=MIXUP_MODELS[cube.puzzle_kind];n=4 if dimensions==(4,4,4) else 3
    from cube.cube3 import Cube3
    from cube.cube4 import Cube4
    from cube.coordinates import coord_values
    from cube.colors import DEFAULT_COLORS
    virtual=Cube4.solved() if n==4 else Cube3.solved();values=coord_values(n)
    depth=(2*2**.5-1)/7 if plus else 2**.5-1
    bounds=(-depth,0.,depth) if n==4 else (-depth,depth);cells={}
    for home,pose in enumerate(cube.frames):
        frame=cube.orientations[pose]
        for polygon,color in cube.placed_faces(home):
            if color<0:continue
            normal=tuple(round(x) for x in transform_frame(frame,CUBE[color]));point=mean(polygon)
            for axis in range(3):
                if normal[axis]:continue
                lo=min(p[axis] for p in polygon);hi=max(p[axis] for p in polygon)
                if any(lo<b-1e-7 and hi>b+1e-7 for b in bounds):raise ValueError('mixup.pair_first')
            pos=tuple(normal[a]*values[-1] if normal[a] else values[sum(point[a]>b+1e-7 for b in bounds)] for a in range(3))
            cells.setdefault((pos,normal),set()).add(DEFAULT_COLORS[FACES[color]])
    for pos,cubie in virtual.cubies.items():
        for normal in cubie.stickers:
            colors=cells.get((pos,normal),())
            if len(colors)!=1:raise ValueError('mixup.pair_first')
            cubie.stickers[normal]=next(iter(colors))
    if n==3 and verify:
        from cube.conversion import cubies_to_facelets
        from solver.solver3 import verify_3x3
        try:
            facelets=cubies_to_facelets(virtual.cubies,3)
            valid=valid_center_frame(facelets) and verify_3x3(facelets)[0]
        except (KeyError,ValueError):valid=False
        if not valid:raise ValueError('mixup.pair_first')
    elif n==4:
        # The 4x4 centre solver uses colour-derived home faces. Merely
        # painting a solved Cube4 leaves incorrect home metadata behind.
        from solver.solver4 import _rebuild_center_homes
        _rebuild_center_homes(virtual.cubies)
    return virtual

def _restore_shape(cube,cancel,progress):
    def ready(state):
        try:return project_cube(state)
        except ValueError:return None
    virtual=ready(cube)
    if virtual is not None:return (),cube.clone(),virtual,None
    from solver.search_resume import stage
    resume_key=('mixup-fast-reduction-v2',cube.puzzle_kind,tuple(cube.frames))
    phase,elapsed,*saved=stage(resume_key) or ('geometry',0.)
    prefix=tuple(saved)
    work=cube.clone()
    for move in prefix:
        if cancel and cancel():raise InterruptedError()
        work.apply_move(move)
    from solver.mixup_reduction import (greedy_geometry,restore_layout,
        restore_composite_layout,restore_plus_layout,ReductionLimit,geometry)
    from solver.mixup_group import load_group,compact
    alternate_shells = []
    dimensions, _ = MIXUP_MODELS[cube.puzzle_kind]
    if len(set(dimensions)) > 1 and phase == 'geometry' and not elapsed and not prefix:
        from solver.mixup_shell_search import restore_shell

        repair = restore_shell(work, cancel)
        if repair is not None and repair[0]:
            prefix, work = repair
            phase = 'pairing'
            stage(resume_key, (phase, 0., *prefix))
    if cube.puzzle_kind == 'mixup_plus_344' and phase == 'geometry' and not elapsed:
        bad = geometry(cube.puzzle_kind).state_features(work.frames).bad
        # Deep deformations benefit from alternate repairs. An isolated strip
        # can go straight to the bidirectional search.
        if bad >= 1600 or bad == 1:
            phase = 'shape344'
    if phase == 'shape344':
        from solver.mixup_344_shape import ShapeTableUnavailable, restore_adaptive
        remaining = 42. - elapsed
        flat = False
        tables_available = True
        if remaining > 0:
            started = monotonic()

            def retain_shape(path, _frames):
                stage(resume_key, ('shape344', elapsed + monotonic() - started, *prefix, *path))

            try:
                original_prefix = prefix
                path, work, flat = restore_adaptive(work, cancel, seconds=remaining,
                                                    checkpoint=retain_shape, alternatives=alternate_shells)
                alternate_shells = [(original_prefix + turns, shell) for turns, shell in alternate_shells]
                prefix += path
            except ShapeTableUnavailable:
                tables_available = False
            elapsed += monotonic() - started
        phase = 'layout' if flat else 'regrip344' if tables_available else 'geometry'
        stage(resume_key, (phase, elapsed, *prefix))
    if phase == 'regrip344':
        from solver.mixup_344_shape import ShapeTableUnavailable, restore_regripped

        started = monotonic()
        phase = 'geometry'
        try:
            reoriented, shell, flat = restore_regripped(cube, cancel)
            if flat:
                prefix, work, phase = reoriented, shell, 'layout'
        except ShapeTableUnavailable:
            pass
        elapsed += monotonic() - started
        stage(resume_key, (phase, elapsed, *prefix))
    if phase=='geometry':
        remaining=120.-elapsed
        if remaining>0:
            started=monotonic()

            def retain(path,_frames):
                stage(resume_key,('geometry',elapsed+monotonic()-started,*prefix,*path))

            try:
                path,work,_=greedy_geometry(work,cancel,seconds=remaining,checkpoint=retain)
            except ReductionLimit as limit:
                path=limit.path
                work=work.clone()
                for move in path:work.apply_move(move)
                if tuple(work.frames)!=limit.frames:raise ValueError('mixup.replay_failed')
            prefix+=tuple(path)
        phase='layout'
        stage(resume_key,(phase,0.,*prefix))
    virtual=ready(work)
    if virtual is not None:return prefix,work,virtual,None
    if progress:progress({'label':'mixup.restoring'})
    try:
        if phase=='layout':
            try:layout,work,_=restore_composite_layout(work,cancel)
            except ValueError:
                if MIXUP_MODELS[cube.puzzle_kind][1]:
                    try:layout,work,_=restore_plus_layout(work,cancel)
                    except ValueError:
                        if cube.puzzle_kind != 'mixup_plus_344':
                            raise
                        from solver.mixup_344_layout import restore_compatible_layout

                        prefix,work=restore_compatible_layout(cube,prefix,work,cancel)
                        layout=()
                else:layout,work,_=restore_layout(work,cancel,seconds=60.)
            prefix=prefix+layout
            stage(resume_key,('pairing',0.,*prefix))
            virtual=ready(work)
            if virtual is not None:return compact(prefix),work,virtual,None
        if MIXUP_MODELS[cube.puzzle_kind][0] != (4,4,4):
            paired,work,virtual,tail=_solve_pairing(work,cancel,progress)
            result = compact(prefix + paired), work, virtual, tail
            if alternate_shells:
                return _compare_344_shells(cube, result, alternate_shells, cancel)
            return result
        paired,work,virtual=load_group(cube.puzzle_kind).restore_colours(
            work,cancel,ready=project_cube,seconds=30.)
    except ValueError as error:
        if str(error) not in ('mixup.shape_limit','rigid.search_limit'):
            stage(resume_key,remove=True);raise
        # Retain only steps already applied to this verified working clone.
        # Recovery must not restart from the original, more deformed state.
        raise ReductionLimit(work.frames,prefix) from None
    return compact(prefix+paired),work,virtual,None


def translate_token(cube,token,order):
    from cube.mixup import MixupSliceMove
    from cube.notation import parse_move_full
    from cube.coordinates import FACE_AXIS_SIGN, coord_values
    if order == 4 and token.startswith('@B'):
        from cube.ghost import custom_move

        _, (axis, coordinates), angle = custom_move(token)
        values = coord_values(order)
        indices = tuple(sorted(values.index(coord) for coord in coordinates))
        amount = int(angle / 45) % 8
        if len(indices) > 1:
            return (MixupSliceMove(axis, indices[0], amount, indices),)
        return (Move(axis, indices[0], amount),)
    label,width,count=parse_move_full(token)
    if label in ('x','y','z'):axis='xyz'.index(label);sign=1;indices=range(len(cube.geometry.layers[axis]))
    else:
        axis,sign=FACE_AXIS_SIGN[label];size=len(cube.geometry.layers[axis])
        if width==order:indices=range(size)
        elif order==3 and width==2:indices=range(1,size) if sign>0 else range(size-1)
        else:indices=range(size-width,size) if sign>0 else range(width)
    indices=tuple(indices);amount=(-2*sign*count)%8
    if len(indices)>1:return (MixupSliceMove(axis,indices[0],amount,indices),)
    return tuple(Move(axis,l,amount) for l in indices)


def align_centres(cube,cancel=None):
    """Restore rectangular centre seams with genuine core-identity words."""
    if cube.is_solved():return ()
    import json,math
    from pathlib import Path
    from cube.articulated import turn_frame,multiply
    table=json.loads((Path(__file__).resolve().parents[1]/'assets/mixup_center_finish.json').read_text(encoding='utf-8'))
    for mask,word in sorted(table['words'].items(),key=lambda item:len(item[1])):
        if cancel and cancel():raise InterruptedError()
        mask=int(mask);frames=list(cube.frames)
        for home,solid in enumerate(cube.solids):
            if solid.role!='centre':continue
            colour=next(c for p,c in solid.faces if c>=0)
            frame=cube.orientations[frames[home]];normal=transform_frame(frame,CUBE[colour])
            face=next((i for i,n in enumerate(CUBE) if sum(a*b for a,b in zip(n,normal))>1-1e-7),None)
            if face is None:raise ValueError('mixup.replay_failed')
            if mask>>face&1:
                frames[home]=cube._pose_index[frame_key(multiply(turn_frame(CUBE[face],math.pi/2),frame))]
        probe=cube.clone();probe.colors=frames
        if not probe.is_solved():continue
        result=[]
        for token in word:
            if cancel and cancel():raise InterruptedError()
            for move in translate_token(cube,token,3):cube.apply_move(move);result.append(move)
        if not cube.is_solved():raise ValueError('mixup.replay_failed')
        return tuple(result)
    raise ValueError('mixup.replay_failed')

def solve_projected(cube,virtual,cancel=None,progress=None):
    """Finish a valid reduction boundary, checking the real physical puzzle.

    Shared by fast reduction and complete recovery. Keeping this separate lets
    recovery stop at a valid 3x3/4x4 handoff instead of searching every colour.
    """
    n=virtual.n
    if cancel and cancel():raise InterruptedError()
    if progress:progress({'label':'mixup.core4' if n==4 else 'mixup.core3'})

    def finish(result):
        if cancel and cancel():
            raise InterruptedError()
        if not result.success:
            raise ValueError(result.message)
        work = cube.clone()
        tail = []
        for text in result.moves:
            for token in text.split():
                if cancel and cancel():
                    raise InterruptedError()
                for move in translate_token(work, token, n):
                    work.apply_move(move)
                    tail.append(move)
        # A valid projection still needs its visible centre seams in place.
        tail.extend(align_centres(work, cancel))
        if not work.is_solved():
            raise ValueError('mixup.replay_failed')
        return tuple(tail)

    if n==3:
        from cube.conversion import cubies_to_facelets
        from solver.solver3 import solve_3x3
        return finish(solve_3x3(cubies_to_facelets(virtual.cubies,3)))

    from solver.solver4 import solve_4x4

    class Cancel:
        def is_set(self):
            return bool(cancel and cancel())

    try:
        return finish(solve_4x4(virtual, cancel_event=Cancel(), progress_callback=progress, inner_turns=True))
    except ValueError:
        return finish(solve_4x4(virtual, cancel_event=Cancel(), progress_callback=progress))


def _solve_pairing(cube,cancel=None,progress=None):
    """Compare legal pairing plans through the end of the 3x3 solve."""
    from cube.mixup import MixupSliceMove
    from solver.mixup_344_pairing import pairing_plans
    from solver.mixup_group import compact,load_group

    group = load_group(cube.puzzle_kind)
    best = None
    best_steps = float('inf')
    failure = None
    try:
        paired, work, virtual = group.restore_colours(cube, cancel, ready=project_cube, seconds=30.)
        tail = solve_projected(work, virtual, cancel, progress)
        best = (paired, work, virtual, tail)
        best_steps = len(compact(paired + tail))
        if len(paired) < 128:
            return best
    except ValueError as error:
        failure = error

    def consider(prefix, reduced, projection):
        nonlocal best, best_steps
        if len(prefix) > best_steps:
            return
        finish = solve_projected(reduced, projection, cancel)
        combined = compact(prefix + finish)
        if len(combined) < best_steps and _replay_solves(cube, combined, cancel):
            best_steps = len(combined)
            best = (prefix, reduced, projection, finish)

    plus_344 = cube.puzzle_kind == 'mixup_plus_344'
    def search_plans(source, setup, seconds):
        for word in pairing_plans(source, cancel, seconds=seconds):
            if len(setup) + len(word) > best_steps:
                continue
            reduced = source.clone()
            try:
                for move in word:
                    if cancel and cancel():
                        raise InterruptedError()
                    reduced.apply_move(move)
                consider(compact(setup + word), reduced, project_cube(reduced))
            except ValueError:
                continue

    if cube.puzzle_kind != 'mixup_333':
        search_plans(cube, (), 2. if plus_344 else None)

    alternatives = [(None, 0), (None, 8 if plus_344 else 1)]
    if plus_344:
        # A whole half-turn changes the pairing order and keeps the seam layout.
        rotations = (MixupSliceMove(axis, 0, 4, tuple(range(len(group.model.cuts[axis]) + 1)))
                     for axis in (0, 1))
        alternatives.extend((move, None) for move in rotations)
    for rotation, weight in alternatives:
        if cancel and cancel():
            raise InterruptedError()
        setup = (rotation,) if rotation is not None else ()
        try:
            source = cube.clone().apply_moves(setup) if setup else cube
            path, reduced, projection = group.restore_colours(
                source, cancel, ready=project_cube, seconds=.25, node_limit=1500,
                mismatch_weight=weight, retry=False)
            consider(compact(setup + path), reduced, projection)
        except ValueError:
            continue
    if plus_344 and best_steps > 250:
        # On 3×4×4 these proper whole turns preserve the unsplit axis and give
        # the pairing search a different order for fixing the same strips.
        for axis, amount in ((0, 6), (1, 4)):
            layers = tuple(range(len(group.model.cuts[axis]) + 1))
            setup = (MixupSliceMove(axis, 0, amount, layers),)
            try:
                source = cube.clone().apply_moves(setup)
            except ValueError:
                continue
            search_plans(source, setup, .4)
    if best is None:
        raise failure
    return best


def _replay_solves(cube, moves, cancel):
    replay = cube.clone()
    try:
        for move in moves:
            if cancel and cancel():
                raise InterruptedError()
            replay.apply_move(move)
    except ValueError:
        return False
    return replay.is_solved()


def _compare_344_shells(cube, best, alternate_shells, cancel):
    from solver.mixup_344_pairing import pairing_plans
    from solver.mixup_group import compact
    from solver.mixup_reduction import geometry

    best_length = len(compact(best[0] + best[3]))
    candidates = []
    for prefix, shell in alternate_shells:
        if len(prefix) >= best_length:
            continue
        for word in pairing_plans(shell, cancel, seconds=.75):
            # Pairing plans describe changes between standard flat partitions.
            # Their full projection and colour finish are checked below.
            moves = compact(prefix + word)
            if len(moves) < best_length:
                candidates.append((len(moves), moves, shell, word))

    checked = set()
    model = geometry(cube.puzzle_kind)
    for _, prefix, shell, word in sorted(candidates, key=lambda candidate: candidate[0])[:6]:
        if prefix in checked or len(prefix) >= best_length:
            continue
        checked.add(prefix)
        reduced = shell.clone()
        try:
            frames = reduced.frames
            features = model.state_features(frames)
            for move in word:
                if cancel and cancel():
                    raise InterruptedError()
                trial = model.apply(frames, features, move)
                if trial is None:
                    raise ValueError('mixup.replay_failed')
                frames, features = trial
            reduced.colors = frames
            projection = project_cube(reduced)
            tail = solve_projected(reduced, projection, cancel)
        except ValueError:
            continue
        combined = compact(prefix + tail)
        if len(combined) < best_length and _replay_solves(cube, combined, cancel):
            best = prefix, reduced, projection, tail
            best_length = len(combined)
    return best


def _complete_result(cube,prefix,cancel,progress,started,resume_key):
    from solver.mixup_complete import solve_complete
    from solver.mixup_group import compact, shorten_shape_word
    from solver.search_resume import stage
    work=cube.clone()
    for move in prefix:
        if cancel and cancel():raise InterruptedError()
        work.apply_move(move)
    try:
        baseline=compact(tuple(prefix)+tuple(solve_complete(work,cancel,progress)))
        moves=shorten_shape_word(cube,baseline,cancel,seconds=1.5)
        if not _replay_solves(cube,moves,cancel):
            if moves==baseline or not _replay_solves(cube,baseline,cancel):
                raise ValueError('mixup.replay_failed')
            moves=baseline
    except (InterruptedError,TimeoutError):raise
    except Exception:
        stage(resume_key,remove=True);raise
    stage(resume_key,remove=True)
    return SolveResult(True,list(moves),'',int((monotonic()-started)*1000),len(moves),
                       [SolveStage('mixup_physical','solver.continuing',list(moves))])


def solve_mixup(cube,cancel=None,progress=None):
    started=monotonic()
    from solver.search_resume import stage
    resume_key=('mixup-reduction-v1',cube.puzzle_kind,tuple(cube.frames))
    reduction_key=('mixup-fast-reduction-v2',cube.puzzle_kind,tuple(cube.frames))
    saved=stage(resume_key)
    if saved is not None:return _complete_result(cube,saved,cancel,progress,started,resume_key)
    if progress:progress({'label':'mixup.restoring'})
    try:prefix,work,virtual,tail=_restore_shape(cube,cancel,progress)
    except ValueError as error:
        if str(error) not in ('mixup.shape_limit','rigid.search_limit'):raise
        from solver.mixup_reduction import ReductionLimit
        prefix=tuple(error.path) if isinstance(error,ReductionLimit) else ()
        work=cube.clone()
        for move in prefix:
            if cancel and cancel():raise InterruptedError()
            work.apply_move(move)
        if isinstance(error,ReductionLimit) and tuple(work.frames)!=error.frames:
            raise ValueError('mixup.replay_failed')
        stage(reduction_key,remove=True)
        if len(prefix)<=20000:stage(resume_key,prefix)
        return _complete_result(cube,prefix,cancel,progress,started,resume_key)
    from solver.mixup_group import erase_coloured_loops
    shorter=erase_coloured_loops(cube,prefix,cancel)
    if len(shorter)<len(prefix):
        reduced=cube.clone()
        try:
            for move in shorter:
                if cancel and cancel():raise InterruptedError()
                reduced.apply_move(move)
            projection=project_cube(reduced)
        except ValueError:pass
        else:
            if reduced.frames!=work.frames:tail=None
            prefix,work,virtual=shorter,reduced,projection
    n=virtual.n
    if tail is None:tail=solve_projected(work,virtual,cancel,progress)
    from solver.mixup_group import compact, shorten_shape_word
    prefix,tail=compact(prefix),compact(tail)
    moves=prefix+tail
    short_prefix=shorten_shape_word(cube,prefix,cancel,seconds=1.)
    short_tail=shorten_shape_word(work,tail,cancel)
    from solver.mixup_shortcuts import pack_parallel_turns, shorten_stages
    short_prefix,short_tail=pack_parallel_turns(cube,(short_prefix,short_tail),cancel)
    candidate=short_prefix+short_tail
    if len(candidate)<len(moves) and _replay_solves(cube,candidate,cancel):
        moves,prefix,tail=candidate,short_prefix,short_tail
    elif not _replay_solves(cube,moves,cancel):
        raise ValueError('mixup.replay_failed')
    if cube.puzzle_kind == 'mixup_plus_344' or len(moves) >= 160:
        seconds = 2. if cube.puzzle_kind == 'mixup_plus_344' else .7
        short_prefix, short_tail = shorten_stages(cube, (prefix, tail), cancel, seconds=seconds)
        candidate = short_prefix + short_tail
        if len(candidate) < len(moves) and _replay_solves(cube, candidate, cancel):
            moves, prefix, tail = candidate, short_prefix, short_tail
    # A repair that restores the shell first can strand a nearly solved
    # rectangle in a long pairing sequence. Compare a full-state join.
    if len(moves) > 10 and len(set(MIXUP_MODELS[cube.puzzle_kind][0])) > 1:
        from solver.mixup_shell_search import solve_close

        direct = solve_close(cube, cancel)
        if direct is not None and len(direct) < len(moves):
            moves, prefix, tail = direct, direct, ()
    stages=[SolveStage('mixup_shape','mixup.restoring',list(prefix)),
            SolveStage('mixup_core'+str(n),'mixup.core'+str(n),list(tail))]
    stage(resume_key,remove=True)
    stage(reduction_key,remove=True)
    return SolveResult(True,list(moves),'',int((monotonic()-started)*1000),len(moves),stages)
