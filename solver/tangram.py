"""History-independent Tangram algorithms with physical solution replay."""
def _verify(cube, word, cancel, progress=None):
    """Replay the frame transition instead of rebuilding every physical solid.

    ``TangramGeometry.apply`` performs the same cut/collision legality checks
    used by the table generator, but avoids repeatedly materialising faces for
    each of the long solution's turns.
    """
    from solver.tangram_geometry import geometry
    model = geometry(cube.puzzle_kind)
    frames = tuple(cube.frames)
    for index, move in enumerate(word):
        if cancel and cancel():
            raise InterruptedError()
        if progress and index % 10 == 0:
            progress(index, len(word))
        frames = model.apply(frames, move)
        if frames is None:
            return False
    if progress:
        progress(len(word), len(word))
    work = cube.clone()
    work.colors = frames
    return work.is_solved()


def solve_tangram(cube, cancel=None, progress=None):
    if cancel and cancel():
        raise InterruptedError()
    if cube.is_solved():
        return ()
    from solver.tangram_geometry import geometry
    from solver.tangram_table import compact, load_table
    from solver.tangram_routes import omit_regrips, routes, shorten_replay

    model = geometry(cube.puzzle_kind)
    prefix = ()
    work = cube.clone()
    if model.shape(work.frames) != model.shape(model.cube.frames):
        prefix = model.restore_shape(work.frames, cancel, progress)
        frames = tuple(work.frames)
        for move in prefix:
            if cancel and cancel():
                raise InterruptedError()
            frames = model.apply(frames, move)
            if frames is None:
                raise ValueError('rigid.invalid')
        work.colors = frames

    table = load_table(cube.puzzle_kind)
    element = table.element(work.frames)
    if element is not None:
        candidates = {}
        for suffix in routes(cube.puzzle_kind).candidates(element, cancel)[:4]:
            word = compact(prefix + suffix)
            shorter = shorten_replay(model, cube.frames, omit_regrips(model, word), cancel)
            candidates.setdefault(word, None)
            candidates.setdefault(shorter, None)
        for word in sorted(candidates, key=len):
            if _verify(cube, word, cancel, progress):
                return word

    # Manual matching may choose a sticker labelling outside the root group.
    # The complete colour-based table search can still recognise that state.
    suffix = table.solve(work, cancel)
    word = compact(prefix + suffix)
    if _verify(cube, word, cancel, progress):
        return word
    raise ValueError('rigid.invalid')
