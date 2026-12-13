"""Bounded JSON checkpoints for puzzle state; never deserialize executable code."""
import hashlib
import importlib
import json
import logging
import os
import tempfile
import threading
from pathlib import Path

from app.session_recovery import RestoreProtection

_LOG = logging.getLogger(__name__)


def _removed_checkpoint(record):
    """Check the saved active model before loading its retired assets."""
    from candidate_puzzles import REMOVED_KINDS
    def field(value, name):
        if not isinstance(value, dict) or value.get('@') != 'dict':return None
        return next((row[1] for row in value.get('v', ())
                     if isinstance(row, list) and len(row) == 2 and row[0] == name), None)
    app = field(record, 'app')
    cube = field(app, 'cube')
    return (field(app, 'puzzle_kind') in REMOVED_KINDS | {'lanlan_crazy_comet'} or
            (isinstance(cube, dict) and cube.get('@') in
             ('cube.pisces:PiscesCube', 'cube.master_clover:MasterCloverCube', 'cube.crazy_comet:CometCube')) or
            field(record, 'page') in ('PiscesInputScreen', 'PiscesTwistScreen',
                                     'MasterCloverInputScreen', 'MasterCloverTwistScreen',
                                     'CometInputScreen', 'CometTwistScreen'))

_CUBES = {
    'cube.edge_jumbling:Helicopter14Cube',
    'cube.twins_pcubes:TwinsPCubesState',
    'cube.pentacle:PentacleCube',
    'cube.articulated:ArticulatedCube',
    'cube.mixup:MixupCube',
    'cube.cube2:Cube2', 'cube.cube3:Cube3', 'cube.cube4:Cube4', 'cube.cube5:Cube5',
    'cube.cube_n:CubeN', 'cube.mastermorphix:MastermorphixCube', 'cube.mirror:MirrorCube', 'cube.blanker:BlankerCube',
    'cube.shape_cube:AxisCube', 'cube.shape_cube:PandoraCube', 'cube.shape_cube:WindmillCube',
    'cube.shape_cube:FisherCube', 'cube.shape_cube:FootballCube',
    'cube.polyhedral:PolyhedralPuzzle', 'cube.spherical_jumbling:CloverCube', 'cube.spherical_jumbling:BauhiniaCube', 'cube.edge_jumbling:HelicopterCube', 'cube.edge_jumbling:RuaCube', 'cube.copter_input:CopterCube', 'cube.crazy_comet:CometCube', 'cube.lanlan_comet:LanlanCometCube', 'cube.twins_state:TwinsState', 'cube.suncube:SunCube', 'cube.pisces:PiscesCube', 'cube.hexagram:HexagramCube', 'cube.flower_copter:FlowerCopterCube', 'cube.butterflower:ButterflowerCube', 'cube.master_clover:MasterCloverCube', 'cube.clover_pyraminx:CloverPyraminxCube', 'cube.mirror_tower:MirrorTowerCube', 'cube.square1:Square1Cube',
    'cube.mirror_pyraminx:MirrorPyraminxCube',
    'cube.mirror_skewb:MirrorSkewbCube',
    'cube.fisher_skewb:FisherSkewbCube', 'cube.container:ContainerCube', 'cube.mirror_minx:MirrorMinxCube',
    'cube.bandaged_cube:BandagedCube',
    'cube.cuboid:CuboidCube',
    'cube.circle_cube:Circle2Cube',
    'cube.ghost_pyramid:GhostPyramidCube',
    'cube.ghost:GhostCube',
    'cube.square_family:SquareFamilyCube',
    'cube.mirror_shape:MirrorAxisCube', 'cube.mirror_shape:MirrorFisherCube',
    'cube.mirror_shape:MirrorWindmillCube',
    'cube.mirror_shape:MirrorOffsetWindmillCube', 'cube.mirror_shape:MirrorOffsetFisherCube',
    'cube.mirror_shape:MirrorUnequalWindmillCube', 'cube.mirror_shape:MirrorUnequalFisherCube',
}
_RECORDS = {
    'cube.mixup:MixupSliceMove',
    'cube.cubie_model:Cubie', 'cube.mastermorphix:MorphixPiece', 'cube.mirror_tower:Piece',
    'cube.ghost_pyramid:PyramidAlignment',
    'cube.polyhedral:Move', 'cube.square1:Square1Move', 'cube.square1_entry:EntryBlock',
    'cube.square_family:SquareFamilyMove', 'cube.square_family_entry:SquareFamilyBlock',
    'solver.result:SolveResult', 'solver.result:SolveStage',
}
_CUBES.update('cube.solid_shape_mods:'+name for name in
              ('TrajberCube','MasterTrajberCube','Dodecahedron2Cube','Dodecahedron3Cube',
               'Rhombic3Cube','Rhombic4Cube','RhombicMask4Cube','Caneball4Cube'))
_RECORDED_TURN_CUBES = frozenset((
    'cube.edge_jumbling:HelicopterCube', 'cube.spherical_jumbling:CloverCube',
    'cube.hexagram:HexagramCube',
))
_PLAIN = {
    'cube.square1_entry:Square1Entry': ('slots', 'middle', 'blocks'),
    'cube.square_family_entry:SquareFamilyEntry': ('puzzle_kind', 'slots', 'middle', 'blocks'),
    'renderer.cube_orientation:CubeOrientation': ('n', 'index', 'world'),
    'renderer.polyhedral_orientation:PolyhedralOrientation': ('normals', 'sequence', 'index', 'world'),
    'vision.scan_profiles:SurfaceOrientation': ('index', 'world', '_navigation'),
}


def encode(value):
    if value is None or isinstance(value, (str, bool, int, float)):
        return value
    if isinstance(value, list): return [encode(v) for v in value]
    if isinstance(value, dict): return {'@': 'dict', 'v': [[encode(k), encode(v)] for k, v in value.items()]}
    if isinstance(value, (tuple, set)):
        return {'@': 'set' if isinstance(value, set) else 'tuple', 'v': [encode(v) for v in value]}
    name = type(value).__module__+':'+type(value).__name__
    if name in ('cube.extended_cuboid:ExtendedCuboid', 'cube.mirror_camouflage:MirrorCamouflageCube'):
        name = 'cube.cuboid:CuboidCube'
    if name == 'renderer.mat4:Mat4': return {'@': name, 'v': list(value.m)}
    if name == 'numpy:ndarray': return {'@': 'array', 'v': value.tolist()}
    if name.startswith('numpy:') and hasattr(value,'item'): return encode(value.item())
    if name in _CUBES:
        fields = ('n', 'puzzle_kind', 'appearance_kind', 'cubies', 'palette', 'colors', 'pieces', 'slots', 'middle')
        if name == 'cube.articulated:ArticulatedCube':
            fields=('puzzle_kind','frames','history')
        if name == 'cube.mixup:MixupCube':
            fields=('puzzle_kind','frames','history')
        if name in ('cube.spherical_jumbling:CloverCube', 'cube.spherical_jumbling:BauhiniaCube', 'cube.edge_jumbling:HelicopterCube', 'cube.edge_jumbling:RuaCube', 'cube.copter_input:CopterCube','cube.crazy_comet:CometCube', 'cube.lanlan_comet:LanlanCometCube', 'cube.twins_state:TwinsState', 'cube.suncube:SunCube', 'cube.pisces:PiscesCube', 'cube.hexagram:HexagramCube', 'cube.flower_copter:FlowerCopterCube', 'cube.butterflower:ButterflowerCube', 'cube.master_clover:MasterCloverCube', 'cube.clover_pyraminx:CloverPyraminxCube'):
            fields=('frames','paints')
        if name in ('cube.twins_state:TwinsState','cube.twins_pcubes:TwinsPCubesState'):
            fields=('frames','paints','geometry_fingerprint')
        if name=='cube.edge_jumbling:Helicopter14Cube':fields=('frames','paints')
        if name in _RECORDED_TURN_CUBES:fields=('frames','paints','history')
        if name == 'cube.pentacle:PentacleCube':
            fields=('frames','_paints','history')
        if name == 'cube.polyhedral:PolyhedralPuzzle' and value.puzzle_kind.startswith(('crazy_','circle_2')):
            fields = ('n','puzzle_kind','colors','circle_history')
        if name == 'cube.ghost_pyramid:GhostPyramidCube':
            fields = ('n', 'puzzle_kind', 'pieces', 'phase')
        if name == 'cube.ghost:GhostCube':
            fields = ('n', 'puzzle_kind', 'cubies', 'palette', 'phases')
        if name == 'cube.bandaged_cube:BandagedCube':
            fields = ('n', 'puzzle_kind', 'cubies', 'history')
        if name == 'cube.cuboid:CuboidCube':
            fields = ('puzzle_kind','colors','frames','history')
        if name == 'cube.circle_cube:Circle2Cube':
            fields = ('puzzle_kind','n','colors','anchor','circle_history')
        if name == 'cube.square_family:SquareFamilyCube':
            fields = ('n', 'puzzle_kind', 'slots', 'middle')
        if name in ('cube.mirror_tower:MirrorTowerCube', 'cube.mirror_pyraminx:MirrorPyraminxCube',
                    'cube.mirror_skewb:MirrorSkewbCube', 'cube.fisher_skewb:FisherSkewbCube', 'cube.container:ContainerCube', 'cube.mirror_minx:MirrorMinxCube'):
            # Partial shape input may repeat provisional identities. Save the
            # actual pieces, without asking for a valid labelled permutation.
            fields = ('n', 'puzzle_kind', 'pieces')
    elif name in _RECORDS:
        fields = tuple(value.__dataclass_fields__)
    elif name in _PLAIN:
        fields = _PLAIN[name]
    else:
        raise ValueError('Unsupported checkpoint type: '+name)
    data = {key: encode(getattr(value, key)) for key in fields if hasattr(value, key)}
    if name == 'cube.articulated:ArticulatedCube' and value.puzzle_kind in ('tangram','tangram_extreme'):
        data['layout_version'] = 2
    if name == 'cube.mixup:MixupCube':
        data['layout_version']=2
    if name == 'cube.polyhedral:PolyhedralPuzzle' and value.puzzle_kind == 'super_ivy':
        # The old 21-piece layout also had 54 stickers, with different meanings.
        # Sticker count alone cannot safely restore its input or playback.
        data['layout_version'] = 2
    if name == 'cube.polyhedral:PolyhedralPuzzle' and value.puzzle_kind == 'starminx_i':
        data['layout_version'] = 2
    if name == 'cube.bandaged_cube:BandagedCube' and value.puzzle_kind in ('bicube', 'bandaged_c', 'burr_cube'):
        data['layout_version'] = 3 if value.puzzle_kind=='bicube' else 2
    if name == 'cube.cuboid:CuboidCube' and getattr(value, 'panel_anchored', False):
        data['layout_version'] = 2
    return {'@': name, 'v': data}


def decode(value):
    if isinstance(value, list): return [decode(v) for v in value]
    if not isinstance(value, dict): return value
    name, data = value['@'], value['v']
    if name == 'dict': return {decode(k): decode(v) for k, v in data}
    if name == 'tuple': return tuple(decode(v) for v in data)
    if name == 'set': return set(decode(v) for v in data)
    if name == 'array':
        import numpy as np
        return np.asarray(data, dtype=np.uint8)
    if name == 'renderer.mat4:Mat4':
        from renderer.mat4 import Mat4
        if len(data) != 16: raise ValueError('Bad checkpoint matrix')
        return Mat4(data)
    if name not in _CUBES | _RECORDS | set(_PLAIN): raise ValueError('Unknown checkpoint type')
    module, symbol = name.split(':')
    cls = getattr(importlib.import_module(module), symbol)
    data = {k: decode(v) for k, v in data.items()}
    if name in _CUBES:
        if name=='cube.edge_jumbling:Helicopter14Cube':return cls(data['frames'],data['paints'])
        if name=='cube.twins_pcubes:TwinsPCubesState':
            from cube.twins_pcubes import fingerprint
            if data.get('geometry_fingerprint')!=fingerprint():raise ValueError('twins.legacy_entry')
            return cls(data['frames'],data['paints'])
        if name=='cube.twins_state:TwinsState':
            from cube.twins_cad_material import fingerprint
            if data.get('geometry_fingerprint')!=fingerprint():raise ValueError('twins.legacy_entry')
        if name in _RECORDED_TURN_CUBES:
            return cls(data['frames'],data['paints'],data.get('history'))
        if name in ('cube.spherical_jumbling:CloverCube', 'cube.spherical_jumbling:BauhiniaCube', 'cube.edge_jumbling:HelicopterCube', 'cube.edge_jumbling:RuaCube', 'cube.copter_input:CopterCube','cube.crazy_comet:CometCube', 'cube.lanlan_comet:LanlanCometCube', 'cube.twins_state:TwinsState', 'cube.suncube:SunCube', 'cube.pisces:PiscesCube', 'cube.flower_copter:FlowerCopterCube', 'cube.butterflower:ButterflowerCube', 'cube.master_clover:MasterCloverCube', 'cube.clover_pyraminx:CloverPyraminxCube'):
            return cls(data['frames'],data['paints'])
        if name == 'cube.pentacle:PentacleCube':
            return cls(data['frames'],data['_paints'],data.get('history',()))
        if name == 'cube.articulated:ArticulatedCube':
            if data['puzzle_kind'] in ('tangram','tangram_extreme') and data.get('layout_version')!=2:
                raise ValueError('rigid.invalid')
            return cls(data['puzzle_kind'],data['frames'],data.get('history',()))
        if name == 'cube.mixup:MixupCube':
            ids=data.get('piece_ids')
            if data.get('layout_version')!=2 and ids is not None and ids!=list(range(len(ids))):
                raise ValueError('mixup.legacy_entry')
            cube=cls(data['puzzle_kind'],data['frames'],data.get('history',()))
            return cube
        if name == 'cube.circle_cube:Circle2Cube':
            cube=cls(colors=data['colors'],anchor=data['anchor'])
            history=data.get('circle_history')
            if history is not None and len(history)<=4096:
                replay=cls()
                for move in history:replay.apply_move(move)
                if replay.colors==cube.colors and replay.anchor==cube.anchor:
                    cube.circle_history=list(history)
            return cube
        if name == 'cube.cuboid:CuboidCube':
            if data['puzzle_kind'] in ('cuboid_224','cuboid_234','cuboid_335','cuboid_446') and data.get('layout_version') != 2:
                raise ValueError('Cuboid checkpoint uses the obsolete larger-grid mechanism')
            cube=cls(data['puzzle_kind'],data['colors'],data['frames'])
            cube.geometry
            history=data.get('history')
            if history is not None and len(history)<=4096:
                replay=cls.solved(cube.puzzle_kind)
                replay.apply_moves(history)
                if replay.colors==cube.colors and replay.frames==cube.frames:
                    cube.history=list(history)
            return cube
        if name == 'cube.polyhedral:PolyhedralPuzzle':
            if data['puzzle_kind']=='starminx_i' and data.get('layout_version')!=2:
                raise ValueError('Starminx I checkpoint uses the obsolete corner-turning layout')
            if data['puzzle_kind'] == 'super_ivy' and data.get('layout_version') != 2:
                raise ValueError('Super Ivy checkpoint uses the obsolete layout')
            cube=cls(data['puzzle_kind'], data['n'], data['colors'])
            if cube.puzzle_kind.startswith(('crazy_','circle_2')):
                history=data.get('circle_history')
                if history is not None and len(history)<=4096:
                    replay=cls(cube.puzzle_kind,cube.n)
                    for move in history:replay.apply_move(move)
                    if replay.colors==cube.colors:
                        cube.circle_history=list(history)
            return cube
        if name == 'cube.mirror_tower:MirrorTowerCube': return cls(data['pieces'])
        if name == 'cube.mirror_pyraminx:MirrorPyraminxCube': return cls(data['pieces'], n=data['n'])
        if name == 'cube.mirror_skewb:MirrorSkewbCube': return cls(data['pieces'], n=data['n'])
        if name == 'cube.ghost_pyramid:GhostPyramidCube': return cls(data['pieces'],n=data['n'],phase=data['phase'])
        if name in ('cube.fisher_skewb:FisherSkewbCube','cube.container:ContainerCube', 'cube.mirror_minx:MirrorMinxCube'): return cls(data['pieces'], n=data['n'])
        if name == 'cube.bandaged_cube:BandagedCube':
            if data['puzzle_kind'] == 'camouflage_3':
                raise ValueError('Camouflage checkpoint uses the obsolete 3x3 mechanism')
            if data['puzzle_kind'] in ('bicube', 'bandaged_c', 'burr_cube'):
                expected=3 if data['puzzle_kind']=='bicube' else 2
                if data.get('layout_version')!=expected:
                    raise ValueError('Bandaged checkpoint uses the obsolete bond layout')
            return cls(data['cubies'], data['puzzle_kind'], data.get('history', ()))
        if name == 'cube.ghost:GhostCube': return cls(data['cubies'], n=data['n'], phases=data['phases'])
        if name == 'cube.square1:Square1Cube': return cls(data['slots'], data['middle'])
        if name == 'cube.square_family:SquareFamilyCube': return cls(data['puzzle_kind'],data['slots'],data['middle'])
        if not 2 <= data['n'] <= 17: raise ValueError('Bad checkpoint order')
        if data.get('appearance_kind') in ('camouflage_3','circle_2'):
            raise ValueError('Checkpoint uses an obsolete decorative cube mechanism')
        if 'palette' in data: return cls(data['cubies'], palette=data['palette'], n=data['n'])
        if name == 'cube.cube_n:CubeN': return cls(data['cubies'], data['n'])
        cube = cls(data['cubies'])
        from cube.appearance import with_appearance
        return with_appearance(cube, data.get('appearance_kind'))
    if name in _RECORDS: return cls(**data)
    if set(data) != set(_PLAIN[name]): raise ValueError('Bad checkpoint fields')
    obj = cls.__new__(cls)
    obj.__dict__.update(data)
    return obj


APP_FIELDS = ('n', 'puzzle_kind', 'cube', 'mastermorphix_palette', 'facelets_input', 'facelets_input_key', 'facelets_cache',
              'bandage_entry_cache', 'bandage_six_cache',
              'solve_result', 'polyhedral_solution', 'input_from_camera', 'camera_return_screen', 'camera_recorded', 'camera_observations',
              'morphix_twist_source')
ENTRY_FIELDS = ('_cube', '_data', '_entry', '_recorded', '_position', '_rigid_pose', '_pos', '_group', '_face', '_color',
                '_dial_number',
                '_bandage_step', '_bandage_kind',
                '_bandage_mode', '_bandage_connections',
                '_bandage_rotation',
                '_axis', '_layer', '_ori', '_poly_orientation', '_view_orientation', '_slot', '_field',
                '_six_state', '_six_face', '_six_undo', '_six_applied', '_six_cube_key',
                '_ao_state', '_ao_face', '_ao_undo', '_ao_applied', '_ao_cube_key', '_ao_dirty', '_ao_region',
                '_mx_state', '_mx_selected', '_mx_applied', '_mx_cube_key', '_mx_undo')
PLAY_FIELDS = ('_initial', '_moves', '_work', '_cube', '_index', '_idx', '_playback', '_source', '_recorded', '_face', '_axis', '_layer', '_material_entry_snapshot')
ENTRY_NAMES = ('InputScreen', 'MastermorphixScreen', 'MirrorScreen', 'PolyhedralScreen', 'CopterInputScreen', 'CometInputScreen', 'LanlanCometInputScreen', 'TwinsInputScreen', 'SunCubeInputScreen', 'PiscesInputScreen', 'HexagramInputScreen', 'FlowerCopterInputScreen', 'ButterflowerInputScreen', 'MasterCloverInputScreen', 'CloverPyraminxInputScreen', 'ArticulatedEntryScreen', 'MixupInputScreen', 'PentacleScreen', 'CuboidSixViewScreen', 'BandagedSixViewScreen', 'MirrorTowerScreen',
               'ShapeCubeScreen', 'Square1Screen', 'SquareFamilyScreen', 'MirrorPyraminxScreen',
               'MirrorAxisScreen', 'MirrorFisherScreen', 'MirrorWindmillScreen',
               'MirrorOffsetWindmillScreen', 'MirrorOffsetFisherScreen',
               'MirrorUnequalWindmillScreen', 'MirrorUnequalFisherScreen', 'MirrorSkewbScreen', 'FisherSkewbScreen', 'ContainerScreen', 'MirrorMinxScreen', 'BlankerScreen', 'GhostPyramidScreen', 'GhostScreen')


def migrate_bean_rotors(state):
    """Keep visible input, replacing obsolete shared-rotor/fixed-goal replays."""
    fields=state.get('app',{})
    if (state.get('bean_rotors_version',1)>=2 and state.get('bean_color_goal_version',1)>=2 or
            fields.get('puzzle_kind') not in ('bean_6','bean_10')):
        return state
    screens=dict(state.get('screens',{}));page=state.get('page')
    active=screens.get(page,{})
    cube=active.get('_work') if page=='PolyhedralPlaybackScreen' else active.get('_cube')
    cube=cube if cube is not None else fields.get('cube')
    if cube is None:return state
    fields=dict(fields,cube=cube,polyhedral_solution=None,solve_result=None)
    entry=dict(screens.get('PolyhedralScreen',{}),_cube=cube)
    entry.pop('_axis',None)
    screens.pop('PolyhedralPlaybackScreen',None);screens.pop('PolyhedralTwistScreen',None)
    screens['PolyhedralScreen']=entry
    return dict(state,app=fields,screens=screens,page='PolyhedralScreen',replay_to=None,
                bean_rotors_version=2,bean_color_goal_version=2)


class SessionStore:
    def __init__(self, app):
        self.app = app
        self.path = Path(app.user_data_dir)/'last-session.json'
        self.lock = threading.RLock()
        self.last = None
        self.written = None
        self.restoring = False
        self.recovery = RestoreProtection(self.path)
        self.recovery_reason = None
        self._restore_failed_once = False
        self._restore_events = []
        self._restore_snapshot = None

    def close(self):
        """Release callbacks without declaring an interrupted restore healthy."""
        for event in self._restore_events:
            if event is not None and hasattr(event, 'cancel'): event.cancel()
        self._restore_events.clear()
        self.recovery.unguard()

    def _snapshot_restore(self, names):
        """Keep pre-startup objects, including view identity, for rollback."""
        from copy import deepcopy
        from app.constants import COLOR_INFO
        missing = object()
        memo = {id(self.app.cube): self.app.cube}
        def snapshot(obj, keys):
            values = {}
            for key in keys:
                value = getattr(obj, key, missing)
                # Screen callbacks can mutate containers while changing pages.
                if isinstance(value, (dict, list, set)):
                    value = deepcopy(value, memo)
                values[key] = value
            return obj, values
        fields = ENTRY_FIELDS + PLAY_FIELDS + (
            '_n_for_screen', '_cube_for_screen', '_initialized', '_profile',
            '_manual_cells', '_color_samples', '_parked_quad', '_parked_face',
            '_parked_digest', '_input_baseline')
        objects = [snapshot(self.app, APP_FIELDS)]
        views = []
        sm = self.app.root
        for name in names:
            if not sm.has_screen(name): continue
            screen = sm.get_screen(name)
            objects.append(snapshot(screen, fields))
            view = getattr(screen, 'view', None)
            if view is not None:
                views.append((screen, view, getattr(view, 'cube', missing)))
        self._restore_snapshot = missing, objects, views, dict(COLOR_INFO)

    def _restore_succeeded(self):
        # on_enter, animations and first drawing are deferred by Kivy. Keep the
        # marker and autosave lock through those first frames, not just decode.
        from kivy.clock import Clock
        def stable(_dt):
            if self._restore_failed_once: return
            self.recovery.clear_marker()
            self.recovery.unguard()
            self._restore_snapshot = None
            self._restore_events.clear()
            self.restoring = False
        self._restore_events.append(Clock.schedule_once(stable, 2))

    def _restore_failed(self, error, *, deferred=False):
        if self._restore_failed_once: return
        self._restore_failed_once = True
        self.recovery_reason = f'{type(error).__name__}: {error}'
        _LOG.error('Checkpoint restoration failed: %s', self.recovery_reason,
                   exc_info=(type(error), error, error.__traceback__))
        for event in self._restore_events:
            if event is not None and hasattr(event, 'cancel'): event.cancel()
        self._restore_events.clear()
        self.recovery.quarantine()
        if deferred:
            from kivy.clock import Clock
            Clock.schedule_once(lambda _dt: self._recover_home(), -1)
        else:
            self._recover_home()

    def _recover_home(self):
        """Discard the half-applied state, then expose a usable home screen."""
        try:
            snapshot = self._restore_snapshot
            if snapshot is not None:
                missing, objects, views, colors = snapshot
                for screen, view, cube in views:
                    for target, methods in (
                            (screen, ('reset_interaction',)),
                            (view, ('cancel_touch', 'cancel_animation',
                                    '_cancel_animation', '_cancel_whole_anim'))):
                        for method in methods:
                            callback = getattr(target, method, None)
                            if callable(callback):
                                try: callback()
                                except Exception: _LOG.exception('Restore cleanup failed: %s', method)
                    # Prevent an already scheduled draw from using the failed
                    # model. The next normal page entry will set_cube afresh.
                    if cube is not missing: view.cube = cube
                def rollback():
                    for obj, fields in objects:
                        for key, value in fields.items():
                            if value is missing:
                                if hasattr(obj, key): delattr(obj, key)
                            else: setattr(obj, key, value)
                    from app.constants import COLOR_INFO
                    COLOR_INFO.clear(); COLOR_INFO.update(colors)
                rollback()
            sm = self.app.root
            transition = getattr(sm, 'transition', None)
            if getattr(transition, 'is_active', False): transition.stop()
            if sm.has_screen('HomeScreen'): sm.current = 'HomeScreen'
            # on_pre_leave may write the failed screen's draft to shared fields.
            if snapshot is not None: rollback()
        except Exception:
            _LOG.exception('Could not finish checkpoint recovery')
        finally:
            self._restore_snapshot = None
            self.recovery.unguard()
            self.restoring = False
            self.last = self.written = None
        callback = getattr(self.app, 'notify_session_recovery', None)
        if callable(callback):
            try: callback(self.recovery.backup)
            except Exception: _LOG.exception('Could not show checkpoint recovery notice')

    def capture(self):
        app, sm = self.app, self.app.root
        active = sm.current_screen
        if active is None: return None
        view = getattr(active, 'view', None)
        moving = bool(getattr(active,'_busy',False) or getattr(active,'_pending_move',None) is not None or
                      (view is not None and (getattr(view,'_move',None) is not None or getattr(view,'_anim',None) is not None)))
        replay_to = None
        fields = {key: getattr(app, key) for key in APP_FIELDS if hasattr(app, key)}
        screens = {}
        for name in ENTRY_NAMES:
            if name in getattr(sm, 'pending', ()) or not sm.has_screen(name):
                continue
            screen = sm.get_screen(name)
            cube = getattr(screen, '_cube', None)
            if name != 'InputScreen' and (cube is None or getattr(cube, 'puzzle_kind', 'cube') != app.puzzle_kind):
                continue
            if name == 'InputScreen':
                from cube.appearance import VARIANTS
                if app.puzzle_kind not in VARIANTS|{'cube','pandora'}:continue
            screens[name] = {key: getattr(screen, key) for key in ENTRY_FIELDS if hasattr(screen, key)}
        page = sm.current
        if page == 'SolvingScreen': page = getattr(active, '_source', 'InputScreen')
        if page == 'PiecePaletteScreen': page = getattr(active, '_source', None) or 'HomeScreen'
        if sm.current == 'InputScreen':
            from app.facelet_cache import cache_key
            fields['facelets_input'] = active.collect_facelets()
            fields['facelets_input_key'] = getattr(active,'_draft_cache_key',cache_key(app.puzzle_kind,app.n))
        if sm.current == 'TwistScreen' and active._work is not None:
            from cube.conversion import cubies_to_facelets
            fields['facelets_input'] = cubies_to_facelets(active._work.cubies, app.n)
            from app.facelet_cache import cache_key
            fields['facelets_input_key'] = cache_key(app.puzzle_kind,app.n)
        if sm.current in ('PlaybackScreen', 'PolyhedralPlaybackScreen', 'Square1Screen', 'SquareFamilyScreen', 'MorphixTwistScreen', 'GhostTwistScreen', 'PolyhedralTwistScreen', 'CopterTwistScreen', 'CometTwistScreen', 'LanlanCometTwistScreen', 'TwinsTwistScreen', 'SunCubeTwistScreen', 'PiscesTwistScreen', 'HexagramTwistScreen', 'FlowerCopterTwistScreen', 'ButterflowerTwistScreen', 'MasterCloverTwistScreen', 'CloverPyraminxTwistScreen', 'TwistScreen'):
            screens[sm.current] = dict(screens.get(sm.current, {}), **{k: getattr(active, k) for k in PLAY_FIELDS if hasattr(active, k)})
        if moving and sm.current == 'PlaybackScreen':
            replay_to = max(-1, active._idx-1)
            screens[sm.current]['_idx'] = replay_to
            screens[sm.current]['_work'] = app.cube.clone()
        elif moving and (sm.current == 'PolyhedralPlaybackScreen' or
                         (sm.current in ('Square1Screen','SquareFamilyScreen') and active._playback)):
            replay_to = active._index
            screens[sm.current]['_work'] = active._initial.clone()
        if sm.current == 'CameraScreen':
            active._park_photo()
            screens[sm.current] = {'_data': active._data, '_ori': active._ori, '_manual_cells': active._manual_cells,
                                   '_input_baseline':getattr(active,'_input_baseline',None),
                                   '_color_samples': getattr(active, '_color_samples', {}),
                                   '_parked_quad': active._parked_quad, '_parked_face': active._parked_face, '_parked_digest': active._parked_digest}
        from app.constants import COLOR_INFO
        return encode({'version': 1, 'bean_rotors_version':2, 'bean_color_goal_version':2,
                       'app': fields, 'screens': screens, 'page': page, 'replay_to': replay_to,
                       'color_info': {key: COLOR_INFO[key] for key in getattr(app.cube, 'palette', ()) if key in COLOR_INFO}})

    def save(self, synchronous=False):
        if self.restoring or self.recovery.block_save or self.app.root is None: return
        try:
            state = self.capture()
            if state is None: return
            text = json.dumps(state, ensure_ascii=False, separators=(',', ':'))
            digest = hashlib.sha256(text.encode('utf-8')).digest()
            with self.lock:
                if self.written == digest: return
                if self.last == digest and not synchronous: return
                self.last = digest
            def write():
                with self.lock:
                    if self.last != digest: return
                    temporary = None
                    try:
                        self.path.parent.mkdir(parents=True, exist_ok=True)
                        fd, temporary = tempfile.mkstemp(prefix='.session-', dir=self.path.parent)
                        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
                            stream.write(text); stream.flush(); os.fsync(stream.fileno())
                        os.replace(temporary, self.path)
                        self.written = digest
                    except Exception:
                        self.last = None
                        _LOG.exception('Could not save session')
                    finally:
                        if temporary and os.path.exists(temporary): os.unlink(temporary)
            if synchronous: write()
            else: threading.Thread(target=write, daemon=True, name='session-save').start()
        except Exception:
            _LOG.exception('Could not capture session')

    def restore(self):
        if not self.path.is_file(): return
        self.restoring = True
        self._restore_failed_once = False
        try:
            record = json.loads(self.recovery.begin().decode('utf-8'))
            if _removed_checkpoint(record): raise ValueError('Checkpoint model was removed')
            state = decode(record)
            if state['version'] != 1: raise ValueError('Unsupported checkpoint version')
            state=migrate_bean_rotors(state)
            app, sm = self.app, self.app.root
            page = state['page']
            if not isinstance(page,str):raise ValueError('Bad checkpoint page')
            if not sm.has_screen(page): page = 'HomeScreen'
            saved = state['screens']
            # Validate the whole set before changing the live puzzle. An old
            # or damaged checkpoint must not leave the app half restored.
            if not isinstance(state['app'],dict) or not isinstance(saved,dict):
                raise ValueError('Bad checkpoint state')
            if any(not isinstance(name,str) or not isinstance(fields,dict)
                   for name,fields in saved.items()):
                raise ValueError('Bad checkpoint screen fields')
            if not isinstance(state.get('color_info',{}),dict):
                raise ValueError('Bad checkpoint colour settings')
            def is_cube(value):
                return callable(getattr(value,'clone',None)) and type(getattr(value,'n',None)) is int
            candidate=state['app'].get('cube',app.cube)
            order=state['app'].get('n',getattr(candidate,'n',getattr(app,'n',3)))
            if not is_cube(candidate) or type(order) is not int or order<1 or order!=candidate.n:
                raise ValueError('Bad checkpoint puzzle or order')
            if any(fields.get('_cube') is not None and not is_cube(fields['_cube'])
                   for name,fields in saved.items() if sm.has_screen(name)):
                raise ValueError('Bad checkpoint screen puzzle')
            # Removed/renamed entry screens must not make the whole app
            # unstartable. Keep the rest of the checkpoint and fall back to
            # Home if its page no longer exists.
            saved = {name: fields for name, fields in saved.items() if sm.has_screen(name)}
            from app.facelet_cache import fits
            input_fields=saved.get('InputScreen',{})
            if '_data' in input_fields and not fits(input_fields['_data'],state['app'].get('n',getattr(app,'n',3)),partial=True):
                # Do not re-inject a wrong-sized screen draft after on_enter has
                # already selected a valid per-model cache or initialized a blank.
                saved=dict(saved);saved['InputScreen']={}
            from cube.bandaged_cube import BandagedCube
            if isinstance(candidate,BandagedCube) and page=='TwistScreen' and sm.has_screen('BandagedSixViewScreen'):
                from cube.bandaged_observation import BandagedSixViewDraft,state_key
                work=saved.get('TwistScreen',{}).get('_work')
                if isinstance(work,BandagedCube) and work.puzzle_kind==candidate.puzzle_kind:
                    candidate=work;state['app']['cube']=work
                    draft=BandagedSixViewDraft.from_cube(work)
                    saved=dict(saved)
                    saved['BandagedSixViewScreen']=dict(_cube=work,_six_state=draft.state(),_six_face=2,
                        _six_undo=[],_six_applied=draft.state(),_six_cube_key=state_key(work))
            if isinstance(candidate,BandagedCube) and page=='InputScreen' and sm.has_screen('BandagedSixViewScreen'):
                from cube.bandaged_observation import BandagedSixViewDraft
                legacy=saved.get('InputScreen',{})
                draft=BandagedSixViewDraft.from_facelets(candidate.puzzle_kind,
                    legacy.get('_data',state['app'].get('facelets_input') or {}),
                    legacy.get('_bandage_connections',()))
                page='BandagedSixViewScreen'
                saved=dict(saved)
                saved[page]=dict(_cube=candidate,_six_state=draft.state(),_six_face=2,
                                 _six_undo=[],_six_applied=None,_six_cube_key=None)
            # A playback/twist lifecycle may also replace its entry model even
            # when that entry was absent from the old checkpoint.
            source = saved.get(page, {}).get('_source', page)
            if page in ('PolyhedralTwistScreen','CopterTwistScreen', 'CometTwistScreen', 'LanlanCometTwistScreen', 'TwinsTwistScreen', 'SunCubeTwistScreen', 'PiscesTwistScreen', 'HexagramTwistScreen', 'FlowerCopterTwistScreen', 'ButterflowerTwistScreen', 'MasterCloverTwistScreen', 'CloverPyraminxTwistScreen'):
                from ui.screens.polyhedral_screen import _entry_for
                source = _entry_for(candidate)
            restore_names = set(saved) | {page, 'MixupInputScreen'}
            if isinstance(source, str): restore_names.add(source)
            self._snapshot_restore(restore_names)
            self.recovery.guard(self)
            if 'facelets_input_key' not in state['app']:app.facelets_input_key=None
            for key, value in state['app'].items():
                if key in APP_FIELDS: setattr(app, key, value)
            from app.constants import COLOR_INFO
            COLOR_INFO.update(state.get('color_info', {}))
            if (getattr(app.cube,'puzzle_kind','').startswith('mixup_') and
                    (page=='ArticulatedEntryScreen' or (page=='PolyhedralTwistScreen' and 'MixupInputScreen' not in saved))):
                legacy=saved.get('ArticulatedEntryScreen',{})
                current=(saved.get('PolyhedralTwistScreen',{}).get('_cube',app.cube)
                         if page=='PolyhedralTwistScreen' else legacy.get('_cube',app.cube))
                entry=sm.get_screen('MixupInputScreen');entry.restore_legacy(current,legacy,known=page=='PolyhedralTwistScreen')
                saved['MixupInputScreen']={key:getattr(entry,key) for key in ENTRY_FIELDS if hasattr(entry,key)}
                app.cube=current
                if page=='ArticulatedEntryScreen':page='MixupInputScreen'
            for name, fields in saved.items():
                if name == 'CameraScreen' or (name == page and name in ENTRY_NAMES): continue
                screen = sm.get_screen(name)
                for key, value in fields.items():
                    if key in ENTRY_FIELDS+PLAY_FIELDS: setattr(screen, key, value)
            # Entry screens use object identity to decide whether to create a blank puzzle.
            if page == 'MixupInputScreen': source = page
            if source in ENTRY_NAMES and saved.get(source,{}).get('_cube') is not None:
                app.cube = saved[source]['_cube']
            if page == 'CameraScreen':
                # Its on_enter can arrive after the checkpoint callback on a
                # slow first frame. Establish the new puzzle identity now so
                # that late entry never resets restored photographs/colours.
                camera = sm.get_screen(page)
                camera._reset_for_n(app.n)
                camera._n_for_screen = app.n
                camera._cube_for_screen = app.cube
                camera._initialized = True
            if sm.current==page and page=='InputScreen' and hasattr(sm.get_screen(page),'dispatch'):
                # A live restore onto the same page does not trigger manager
                # lifecycle events, although the model/order may have changed.
                sm.get_screen(page).dispatch('on_pre_enter')
                sm.get_screen(page).dispatch('on_enter')
            else:sm.current = page
            from kivy.clock import Clock
            def finish(_dt):
                if self._restore_failed_once: return
                if sm.current != page:
                    self._restore_succeeded()
                    return
                try:
                    screen = sm.get_screen(page)
                    allowed = ENTRY_FIELDS+PLAY_FIELDS+('_manual_cells','_color_samples','_parked_quad','_parked_face','_parked_digest','_input_baseline')
                    for key, value in saved.get(page, {}).items():
                        if page=='InputScreen' and key=='_data' and hasattr(screen,'set_facelets'):continue
                        if key in allowed: setattr(screen, key, value)
                    replay_to = state.get('replay_to')
                    if replay_to is not None:
                        screen._work.apply_moves(screen._moves[:replay_to+1 if page=='PlaybackScreen' else replay_to])
                    if page == 'CameraScreen':
                        if screen._profile: screen._ori.profile = screen._profile
                        screen._restore_parked_photo()
                        screen._update_face_ui()
                    elif page == 'PlaybackScreen':
                        screen._playing = screen._busy = False
                        screen.view.set_cube(screen._work)
                        screen._update_buttons()
                    elif page == 'PolyhedralPlaybackScreen':
                        screen._playing = False
                        screen.view.set_cube(screen._work)
                        from cube.checkpoints import capture
                        screen._checkpoints = {screen._index:capture(screen._work)}
                        screen._refresh()
                    elif page in ('Square1Screen','SquareFamilyScreen'): screen._build(); screen._refresh()
                    elif page == 'InputScreen':
                        data=saved.get(page,{}).get('_data')
                        if data is not None and hasattr(screen,'set_facelets'):screen.set_facelets(data)
                        else:screen._refresh_view()
                        screen._update_progress()
                    elif page in ('CuboidSixViewScreen','BandagedSixViewScreen'):
                        screen.on_pre_enter()
                    elif page in ('PolyhedralTwistScreen','CopterTwistScreen', 'CometTwistScreen', 'LanlanCometTwistScreen', 'TwinsTwistScreen', 'SunCubeTwistScreen', 'PiscesTwistScreen', 'HexagramTwistScreen', 'FlowerCopterTwistScreen', 'ButterflowerTwistScreen', 'MasterCloverTwistScreen', 'CloverPyraminxTwistScreen'):
                        entry = sm.get_screen(source)
                        entry._cube = app.cube = screen._cube
                        screen.view.set_cube(screen._cube)
                        screen._update_controls()
                        screen.view.refresh()
                    elif page in ('TwistScreen', 'MorphixTwistScreen', 'GhostTwistScreen'):
                        screen.view.set_cube(screen._work)
                        if page in ('MorphixTwistScreen','GhostTwistScreen'): screen.view.recorded = screen._recorded
                    elif hasattr(screen, '_refresh'): screen._refresh()
                except Exception as error:
                    self._restore_failed(error)
                else:
                    self._restore_succeeded()
            self._restore_events.append(Clock.schedule_once(finish, sm.transition.duration+.05))
        except Exception as error:
            self._restore_failed(error)
