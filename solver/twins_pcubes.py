"""History-independent solving for the pCubes Twins reference mechanism."""
from time import monotonic

from cube.twins_pcubes import TwinsPCubesState
from cube.twins_pcubes_aligned import AlignedTwinsPCubes,generators,source_key,expand,observed_colors
from solver.rigid_colours import MaterialSolver
from solver.twins_leaf_routes import joined_leaf_route, shorten_physical_twins

_profile=MaterialSolver(TwinsPCubesState,AlignedTwinsPCubes,generators,source_key,expand,observed_colors,
                        'twins_pcubes_colour_group.bin',complete_group=False,
                        physical_leaf_costs=True,short_routes=True)
_profile.deeper_routes = True
_profile.joined_leaf_routes = joined_leaf_route
ASSET=_profile.asset
validate=_profile.validate
prepared=_profile.prepared
solve_colours=_profile.solve_colours


def solve(cube, cancel=None, progress=None, seconds=60.):
    started = monotonic()
    word = _profile.solve(cube, cancel, progress, seconds)
    return shorten_physical_twins(cube, word, cancel, seconds - (monotonic() - started))
