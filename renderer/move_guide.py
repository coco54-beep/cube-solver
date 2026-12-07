"""Teaching overlay derived from the actual animation's axis and selected band."""
import math
from kivy.uix.widget import Widget
from kivy.clock import Clock
from kivy.graphics import Color,Line
from cube.polyhedral import dot,cross,unit,add,scale,turn_degrees
from renderer.turn import MoveStep


def describe(cube,move):
    if cube is None or move is None:return None
    if isinstance(move,str):
        if getattr(cube,'standard_notation',False):
            from demo.formula_notation import animation_steps
            steps=animation_steps(move,cube)
        else:
            from renderer.turn import decompose_move
            steps=decompose_move(move,cube.n)
        return describe(cube,steps[0]) if steps else None
    if isinstance(move, MoveStep):
        if move.axis in range(3, 8) and getattr(cube, 'puzzle_kind', None) == 'ghost' and cube.n == 1:
            from cube.ghost_floppy import AXES, EDGES, moving_positions
            side = move.axis - 3
            return AXES[side], math.radians(move.angle), set(moving_positions(side)), (0., 0., 0.), 1.2, EDGES[side]
        axis=tuple(1. if i==move.axis else 0. for i in range(3))
        selected={p for p in cube.cubies if p[move.axis] in move.layers}
        centre=scale(axis,sum(move.layers)/len(move.layers))
        radius=max(abs(v) for p in cube.cubies for v in p)*.8
        return axis,math.radians(move.angle),selected,centre,radius
    geometry=getattr(cube,'geometry',None)
    if geometry is None or not hasattr(move,'axis'):return None
    layers=getattr(move,'layers',()) or (move.layer,)
    selected=set().union(*(geometry.layers[move.axis][i] for i in layers))
    angle = move.angle if hasattr(move, 'angle') else turn_degrees(move, geometry.spec.turn_order)
    centre=(0.,0.,0.)
    if getattr(cube,'puzzle_kind',None) in ('siamese_a','siamese_b'):
        from cube.siamese import move_origin
        centre=move_origin(cube.puzzle_kind,move)
    elif getattr(cube,'puzzle_kind',None) in ('time_machine','bean_6','bean_10'):
        from cube.dial_beans import move_origin
        centre=move_origin(cube.puzzle_kind,move)
    axis=unit(geometry.spec.axes[move.axis])
    # An edge/corner turn carries a whole band of pieces.  Outline the band
    # faintly and the piece at the axis brightly, so the face is not covered
    # by a solid-looking outline.
    focus=None
    if max(dot(axis,normal) for normal in geometry.spec.normals) < .999:
        radial = ((piece, geometry.centres[piece]) for piece in selected)
        _, focus = max(((dot(unit(p), axis), piece) for piece, p in radial if dot(p, p) > 1e-16),
                       default=(0., None))
    return axis,math.radians(angle),selected,centre,.85,focus


def _hull(points):
    """Convex hull of the projected sticker triangles (monotone chain)."""
    pts = sorted(set(points))
    if len(pts) < 3:
        return pts

    def cross(o, a, b):
        return ((a[0] - o[0]) * (b[1] - o[1])
                - (a[1] - o[1]) * (b[0] - o[0]))

    lower = []
    for p in pts:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(p)
    upper = []
    for p in reversed(pts):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(p)
    return lower[:-1] + upper[:-1]


class MoveGuide(Widget):
    def __init__(self,view,**kwargs):
        super().__init__(size_hint=(None,None),**kwargs)
        self.view=view;self.spec=None;self.event=None;self._drawn=None
        view.bind(pos=self.sync,size=self.sync)
        view.add_widget(self);self.sync()

    def sync(self,*_):self.pos=self.view.pos;self.size=self.view.size;self.draw()

    def set_move(self,cube,move):
        self.spec=describe(cube,move);self.draw()

    def start(self):
        if self.event is None:self.event=Clock.schedule_interval(self.draw,1/30)

    def stop(self):
        if self.event:self.event.cancel();self.event=None
        self.canvas.clear();self._drawn=None

    def dispose(self):
        self.stop();self.view.unbind(pos=self.sync,size=self.sync)
        if self.parent:self.parent.remove_widget(self)

    def draw(self,*_):
        surfaces=getattr(self.view,'_last_quads',getattr(self.view,'_polygons',None))
        stamp=(self.spec,tuple(self.pos),tuple(self.size))
        if self._drawn is not None and self._drawn[0] is surfaces and self._drawn[1]==stamp:return
        self._drawn=surfaces,stamp
        self.canvas.clear()
        if self.spec is None:return
        axis,angle,selected,centre,radius=self.spec[:5];v=self.view
        focus=self.spec[5] if len(self.spec)>5 else None

        def draw_quads(pieces,width):
            for quad,pos,face in v._last_quads:
                if pos in pieces:
                    Line(points=[q[k] for q in quad for k in ('x','y')],close=True,width=width)

        def draw_polys(pieces,width):
            groups={}
            if getattr(v, '_mm_proj', None) is not None:
                for poly,pos,_ in v._polygons:
                    if pos in pieces:
                        groups.setdefault(pos,[]).extend((x,y) for x,y,*_ in poly)
            else:
                geometry = getattr(v.cube, 'geometry', None)
                if geometry is None:
                    return
                stickers = geometry.stickers
                for poly,slot in getattr(v,'_polygons',()):
                    if slot is not None and 0<=slot<len(stickers) and stickers[slot].piece in pieces:
                        groups.setdefault(slot,[]).extend((p[0]+v.x,p[1]+v.y) for p in poly)
            for pts in groups.values():
                outline=_hull(pts)
                if len(outline)>=3:
                    Line(points=[value for p in outline for value in p],
                         close=True,width=width)

        rest=selected if focus is None else selected-{focus}
        if focus is None:
            with self.canvas:
                Color(1.,.77,.12,.95)
                if hasattr(v,'_last_quads'):
                    draw_quads(rest,1.4)
                elif getattr(v,'cube',None) is not None:
                    draw_polys(rest,1.4)
        else:
            # An edge/corner turn: outline only the piece at the axis.  The
            # carried petals are described in the text; outlining all of them
            # makes the moving band look like one solid highlighted face.
            with self.canvas:
                Color(.2,1.,.35,.98)
                if hasattr(v,'_last_quads'):
                    draw_quads({focus},2.4)
                elif getattr(v,'cube',None) is not None:
                    draw_polys({focus},2.4)
        def project(p):
            if getattr(v, '_mm_proj', None) is not None:
                right,up,_,factor,cx,cy = v._mm_proj
                world = getattr(v, '_whole_world', None)
                if world is not None:
                    p = world.transform(*p)
                return cx+dot(p,right)*factor,cy+dot(p,up)*factor
            if getattr(v,'_last_proj',None):
                proj=v._last_proj;eye,right,up,forward=proj['basis']
                world=getattr(v,'_whole_world',None)
                if world is not None:p=world.transform(*p)
                rel=add(p,scale(eye,-1));z=dot(rel,forward)
                if z<=1e-8:return None
                return (proj['widget_center_x']+(dot(rel,right)/z-proj['center_x'])*proj['pixel_scale'],
                        proj['widget_center_y']+(dot(rel,up)/z-proj['center_y'])*proj['pixel_scale'])
            if getattr(v,'_proj',None):
                eye,right,up,factor,cx,cy=v._proj
                p=add(v.observation_world().transform(*p),scale(getattr(v,'_projection_offset',(0.,0.,0.)),-1))
                return v.x+cx+dot(p,right)*factor,v.y+cy+dot(p,up)*factor
        def arrow(points):
            if any(p is None for p in points):return
            with self.canvas:
                Line(points=[x for p in points for x in p],width=1.6)
                a,b=points[-2:];dx,dy=b[0]-a[0],b[1]-a[1];length=math.hypot(dx,dy)
                if length>1:
                    dx,dy=dx/length,dy/length
                    Line(points=(b[0]-9*dx+4*dy,b[1]-9*dy-4*dx,*b,
                                 b[0]-9*dx-4*dy,b[1]-9*dy+4*dx),width=1.6)
        with self.canvas:Color(.04,.85,1.,.95)
        arrow([project(add(centre,scale(axis,s*radius))) for s in (-1.3,1.3)])
        u=unit(cross(axis,(0.,1.,0.) if abs(axis[1])<.8 else (1.,0.,0.)));w=cross(axis,u)
        arrow([project(add(centre,add(scale(u,radius*math.cos(angle*i/24)),scale(w,radius*math.sin(angle*i/24))))) for i in range(25)])
