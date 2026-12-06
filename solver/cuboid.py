"""State-based cuboid restoration with legal replay on the entered model."""
from collections import Counter
from cube.cuboid import CuboidCube, FIXED_SHAPE_KINDS
from cube.letter_cube import EXTENSIONS
from solver.polyhedral import inverse_word,simplify


def validate_cuboid(cube):
 from solver.messages import tr
 goal=CuboidCube.solved(cube.puzzle_kind)
 # Compare physical panels, rather than the virtual backing-cell counts.
 values=[cube.colors[i] for i in cube.panels()]
 if any(type(c) is not int or not 0<=c<6 for c in values) or Counter(values)!=Counter(goal.colors[i] for i in goal.panels()):
  raise ValueError(tr('cuboid.colours'))
 for slots in cube._panel_groups(cube.geometry).values():
  if len({cube.colors[i] for i in slots})!=1:raise ValueError(tr('cuboid.colours'))
 return True


def solve_cuboid(cube,cancel=None,progress=None):
 from solver.messages import tr
 if cancel and cancel():raise InterruptedError()
 if cube.puzzle_kind=='mirror_camouflage_3':
  cube=cube.entered()
  cube.history=None
 validate_cuboid(cube)
 if cube.puzzle_kind=='floppy_133':
  from solver.floppy import solve_floppy
  return solve_floppy(cube,cancel,progress)
 if cube.puzzle_kind=='cuboid_133':
  from solver.super_floppy import solve_super_floppy
  return solve_super_floppy(cube,cancel,progress)
 if cube.is_solved():return ()
 def replay(word):
  state=cube.clone()
  for move in word:
   if cancel and cancel():raise InterruptedError()
   if not state.can_apply(move):return False
   state.apply_move(move)
  return state.is_solved()
 state_based = (cube.puzzle_kind.startswith('cuboid_') or cube.puzzle_kind == 'camouflage_3'
                or cube.puzzle_kind in EXTENSIONS)
 history = None if state_based else cube.history
 if history is not None:
  word=simplify(inverse_word(history,4),4)
  # Only neighbouring turns on one axis are combined; bonded pieces remain
  # intact throughout replay. A changed painted input cannot use stale history.
  if replay(word):
   if progress:progress(1,1)
   return word
 if cube.puzzle_kind in FIXED_SHAPE_KINDS:
  from solver.cuboid_static import solve_fixed_cuboid
  solve=solve_fixed_cuboid
 elif cube.puzzle_kind=='cuboid_442':
  from solver.cuboid442 import solve_cuboid442
  solve=solve_cuboid442
 elif getattr(cube,'material_only',False):
  from solver.cuboid_search import solve_bandaged_cuboid
  solve=solve_bandaged_cuboid
 elif getattr(cube,'panel_anchored',False):
  from solver.cuboid_extended import solve_extended_cuboid
  solve=solve_extended_cuboid
 else:
  from solver.cuboid_search import solve_bandaged_cuboid
  solve=solve_bandaged_cuboid
 try:
  word=solve(cube,cancel,progress)
  # Merge adjacent turns of the same mechanism layer for every cuboid family.
  short=simplify(word,4)
  if len(short)<len(word) and replay(short):word=short
  from solver.rigid_word import shorten_rigid_word
  word=shorten_rigid_word(cube,word,cancel)
  return word
 except TimeoutError:raise ValueError(tr('cuboid.search_budget')) from None
 except ValueError as error:
  message=str(error)
  if message.startswith('cuboid.'):
   raise ValueError(tr(message)) from None
  raise
