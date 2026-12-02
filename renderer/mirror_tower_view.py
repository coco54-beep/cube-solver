"""Rigid silver shell; piece size and centre orientation survive turns."""
import math
from cube.mirror_tower import piece_faces,SHELL_OFFSET
from cube.mastermorphix import transform
from cube.polyhedral import add,scale,cross,dot,unit,rotate,turn_degrees
from renderer.square1_view import Square1View
from renderer.polyhedral_view import PolyhedralTwistView
from renderer.mirror_material import SILVER, shade_surface
from renderer.entry_style import surface_panel


class MirrorTowerView(Square1View):
    shell_scale=.64
    camera_target=scale(SHELL_OFFSET,.64)
    def _inset(self,points):
        return points
    def set_cube(self,cube):
        super().set_cube(cube)
        self.palette=(SILVER,)*max(4,len(cube.geometry.spec.normals))

    def _surface_shade(self, normal, eye, light, rgba, color, recorded):
        return shade_surface(normal,eye,color>=0,recorded)

    @classmethod
    def _surfaces(cls,cube):
        result=[]
        for pos,piece in cube.pieces.items():
            faces=(cube.piece_faces(piece.home) if hasattr(cube,'piece_faces') else piece_faces(piece.home))
            for vertices,color in faces:
                normal=(0.,0.,0.)
                for a,b in zip(vertices,vertices[1:]+vertices[:1]):
                    normal=add(normal,cross(a,b))
                if dot(normal,normal)<1e-16:
                    continue
                normal=unit(normal)
                def placed(p):
                    return scale(transform(piece.frame,p),cls.shell_scale)
                points=tuple(placed(p) for p in vertices)
                world_normal=transform(piece.frame,normal)
                # Closed housing behind a full face. Seams have screen width.
                result.append((points,world_normal,-1,
                               cube.geometry.pieces[pos][0],0,pos,1))
                if color<0:
                    continue
                panel=surface_panel(vertices,normal)
                if panel:
                    result.append((tuple(placed(p) for p in panel),
                                   world_normal,color,cube.geometry.pieces[pos][0],0,pos,1))
        return tuple(result)

    def _is_recorded(self,slot):
        return self.recorded is None or self.cube.geometry.stickers[slot].piece in self.recorded

    def _motion(self,points,normal,slot,layer,start,width):
        if self._move is None or start not in self.cube.geometry.layers[self._move.axis][self._move.layer]:
            return points,normal
        spec=self.cube.geometry.spec
        axis=spec.axes[self._move.axis]
        angle=math.radians(turn_degrees(self._move,spec.turn_order))*self._fraction
        return tuple(rotate(p,axis,angle) for p in points),rotate(normal,axis,angle)

    def animate_move(self,move,on_done=None,duration=.3):
        # Polyhedral animations use the same clock but their legality comes
        # from the tetrahedral layer permutation, not the SQ1 slice boundary.
        from renderer.polyhedral_view import PolyhedralView
        return PolyhedralView.animate_move(self,move,on_done,duration)


class MirrorTowerTwistView(MirrorTowerView,PolyhedralTwistView):
    pass
