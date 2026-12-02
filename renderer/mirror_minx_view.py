"""Silver, unequal Minx solids and their genuine 72-degree turns."""
import math
from cube.mirror_minx import OFFSET
from cube.polyhedral import rotate,scale,turn_degrees
from renderer.mirror_tower_view import MirrorTowerView
from renderer.polyhedral_view import PolyhedralTwistView
from renderer.tutorial_markers import TutorialMarkersMixin


class MirrorMinxView(TutorialMarkersMixin,MirrorTowerView):
    shell_scale=1.25
    camera_target=scale(OFFSET,shell_scale)

    def _motion(self,points,normal,slot,layer,start,width):
        if self._move is None or start not in self.cube.geometry.layers[self._move.axis][self._move.layer]:
            return points,normal
        spec=self.cube.geometry.spec
        axis=spec.axes[self._move.axis]
        angle=math.radians(turn_degrees(self._move,spec.turn_order))*self._fraction
        return tuple(rotate(p,axis,angle) for p in points),rotate(normal,axis,angle)


class MirrorMinxTwistView(MirrorMinxView,PolyhedralTwistView):pass
