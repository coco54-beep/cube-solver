"""Use the regular Megaminx route search with virtual, stationary centres."""
from functools import lru_cache
from cube.polyhedral import PolyhedralPuzzle
from solver.polyhedral import identify, solve_minx


@lru_cache(maxsize=1)
def _embedding():
    void = PolyhedralPuzzle('void_minx', 3).geometry
    full = PolyhedralPuzzle("megaminx", 3)
    solid = full.geometry
    kept = [i for i, slots in enumerate(solid.pieces) if len(slots) > 1]
    piece_index = {p: i for i, p in enumerate(kept)}
    void_sticker = {(sticker.piece, sticker.face): i
                    for i, sticker in enumerate(void.stickers)}
    return tuple((index, void_sticker[(piece_index[sticker.piece], sticker.face)])
                 for index, sticker in enumerate(solid.stickers)
                 if len(solid.pieces[sticker.piece]) > 1)


def solve_void_minx(cube, cancel=None, progress=None):
    if cancel and cancel():
        raise InterruptedError()
    identify(cube)
    if cube.is_solved():
        return ()
    from solver.polyhedral_shallow import solve_shallow

    short = solve_shallow(cube, cancel, seconds=.15)
    if short is not None:
        return short
    full = PolyhedralPuzzle('megaminx', 3)
    for target, source in _embedding():
        full.colors[target] = cube.colors[source]
    # The outer turns preserve every centre slot. Use the same colour frame
    # that the centreless model checks at the end of playback.
    word = solve_minx(full, cancel, progress, optimize_budget=3.0)
    if len(word) > 102:
        from solver.megaminx_routes import finish_tail

        word = finish_tail(full, word, cancel, progress, budget=.9)
    replay = cube.entered()
    for move in word:
        if cancel and cancel():
            raise InterruptedError()
        replay.apply_move(move)
    if not replay.is_solved():
        raise ValueError('Void Megaminx solution replay failed')
    return word
