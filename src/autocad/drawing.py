"""
Outils de dessin de base : lignes, polylignes, cercles, arcs, rectangles,
splines, points, hachures — AutoCAD / Civil 3D / Map 3D.
"""
from __future__ import annotations

import math
from typing import Any

import structlog

log = structlog.get_logger(__name__)


def _pt(x: float, y: float, z: float = 0.0):
    """Crée un point COM AutoCAD."""
    import win32com.client as win32
    pt = win32.VARIANT(win32.pythoncom.VT_ARRAY | win32.pythoncom.VT_R8, [x, y, z])
    return pt


class DrawingTools:
    """Outils de dessin de base pour AutoCAD."""

    def __init__(self, conn):
        self.conn = conn

    # ------------------------------------------------------------------
    # Primitives de base
    # ------------------------------------------------------------------

    def draw_line(
        self,
        x1: float,
        y1: float,
        x2: float,
        y2: float,
        z1: float = 0.0,
        z2: float = 0.0,
        layer: str | None = None,
        color: int | None = None,
    ) -> dict:
        """Trace une ligne entre deux points."""
        if self.conn.is_headless:
            return self._headless_line(x1, y1, x2, y2, z1, z2, layer)

        model = self.conn.model
        try:
            line = model.AddLine(_pt(x1, y1, z1), _pt(x2, y2, z2))
            if layer:
                line.Layer = layer
            if color is not None:
                line.color = color
            return {
                "type": "line",
                "handle": line.Handle,
                "start": [x1, y1, z1],
                "end": [x2, y2, z2],
                "length": line.Length,
            }
        except Exception as e:
            raise RuntimeError(f"Erreur dessin ligne : {e}") from e

    def draw_polyline(
        self,
        points: list[list[float]],
        closed: bool = False,
        layer: str | None = None,
        color: int | None = None,
    ) -> dict:
        """Trace une polyligne 2D à partir d'une liste de points [[x,y], ...]."""
        if self.conn.is_headless:
            return self._headless_polyline(points, closed, layer)

        import win32com.client as win32
        flat = []
        for p in points:
            flat.extend([float(p[0]), float(p[1])])

        pts = win32.VARIANT(
            win32.pythoncom.VT_ARRAY | win32.pythoncom.VT_R8, flat
        )
        try:
            pline = self.conn.model.AddLightWeightPolyline(pts)
            pline.Closed = closed
            if layer:
                pline.Layer = layer
            if color is not None:
                pline.color = color
            return {
                "type": "polyline",
                "handle": pline.Handle,
                "points": points,
                "closed": closed,
                "length": pline.Length,
            }
        except Exception as e:
            raise RuntimeError(f"Erreur dessin polyligne : {e}") from e

    def draw_circle(
        self,
        cx: float,
        cy: float,
        radius: float,
        cz: float = 0.0,
        layer: str | None = None,
        color: int | None = None,
    ) -> dict:
        """Dessine un cercle."""
        if self.conn.is_headless:
            return self._headless_circle(cx, cy, radius, cz, layer)

        try:
            circle = self.conn.model.AddCircle(_pt(cx, cy, cz), radius)
            if layer:
                circle.Layer = layer
            if color is not None:
                circle.color = color
            return {
                "type": "circle",
                "handle": circle.Handle,
                "center": [cx, cy, cz],
                "radius": radius,
                "area": math.pi * radius ** 2,
                "circumference": 2 * math.pi * radius,
            }
        except Exception as e:
            raise RuntimeError(f"Erreur dessin cercle : {e}") from e

    def draw_arc(
        self,
        cx: float,
        cy: float,
        radius: float,
        start_angle: float,
        end_angle: float,
        cz: float = 0.0,
        layer: str | None = None,
    ) -> dict:
        """Dessine un arc (angles en degrés)."""
        if self.conn.is_headless:
            return self._headless_arc(cx, cy, radius, start_angle, end_angle, cz, layer)

        try:
            arc = self.conn.model.AddArc(
                _pt(cx, cy, cz),
                radius,
                math.radians(start_angle),
                math.radians(end_angle),
            )
            if layer:
                arc.Layer = layer
            return {
                "type": "arc",
                "handle": arc.Handle,
                "center": [cx, cy, cz],
                "radius": radius,
                "start_angle": start_angle,
                "end_angle": end_angle,
            }
        except Exception as e:
            raise RuntimeError(f"Erreur dessin arc : {e}") from e

    def draw_rectangle(
        self,
        x1: float,
        y1: float,
        x2: float,
        y2: float,
        layer: str | None = None,
        color: int | None = None,
    ) -> dict:
        """Dessine un rectangle (polyligne fermée)."""
        points = [[x1, y1], [x2, y1], [x2, y2], [x1, y2]]
        result = self.draw_polyline(points, closed=True, layer=layer, color=color)
        result["type"] = "rectangle"
        result["width"] = abs(x2 - x1)
        result["height"] = abs(y2 - y1)
        result["area"] = result["width"] * result["height"]
        return result

    def draw_ellipse(
        self,
        cx: float,
        cy: float,
        semi_major: float,
        ratio: float = 0.5,
        rotation: float = 0.0,
        cz: float = 0.0,
        layer: str | None = None,
    ) -> dict:
        """Dessine une ellipse."""
        if self.conn.is_headless:
            return {"type": "ellipse", "center": [cx, cy], "semi_major": semi_major}

        import win32com.client as win32
        angle_rad = math.radians(rotation)
        ax = semi_major * math.cos(angle_rad)
        ay = semi_major * math.sin(angle_rad)
        major_axis = win32.VARIANT(
            win32.pythoncom.VT_ARRAY | win32.pythoncom.VT_R8, [ax, ay, 0.0]
        )
        try:
            ell = self.conn.model.AddEllipse(
                _pt(cx, cy, cz), major_axis, ratio
            )
            if layer:
                ell.Layer = layer
            return {
                "type": "ellipse",
                "handle": ell.Handle,
                "center": [cx, cy, cz],
                "semi_major": semi_major,
                "ratio": ratio,
                "rotation": rotation,
            }
        except Exception as e:
            raise RuntimeError(f"Erreur dessin ellipse : {e}") from e

    def draw_point(
        self,
        x: float,
        y: float,
        z: float = 0.0,
        layer: str | None = None,
    ) -> dict:
        """Insère un point."""
        if self.conn.is_headless:
            return {"type": "point", "coords": [x, y, z]}

        try:
            pt = self.conn.model.AddPoint(_pt(x, y, z))
            if layer:
                pt.Layer = layer
            return {"type": "point", "handle": pt.Handle, "coords": [x, y, z]}
        except Exception as e:
            raise RuntimeError(f"Erreur dessin point : {e}") from e

    def draw_spline(
        self,
        points: list[list[float]],
        layer: str | None = None,
    ) -> dict:
        """Dessine une spline interpolée par les points."""
        if self.conn.is_headless:
            return {"type": "spline", "points": points}

        import win32com.client as win32
        flat = []
        for p in points:
            flat.extend([float(p[0]), float(p[1]), float(p[2]) if len(p) > 2 else 0.0])

        pts = win32.VARIANT(
            win32.pythoncom.VT_ARRAY | win32.pythoncom.VT_R8, flat
        )
        st = win32.VARIANT(
            win32.pythoncom.VT_ARRAY | win32.pythoncom.VT_R8, [0.0, 0.0, 0.0]
        )
        try:
            spline = self.conn.model.AddSpline(pts, st, st)
            if layer:
                spline.Layer = layer
            return {
                "type": "spline",
                "handle": spline.Handle,
                "points": points,
                "degree": spline.Degree,
            }
        except Exception as e:
            raise RuntimeError(f"Erreur dessin spline : {e}") from e

    def draw_hatch(
        self,
        boundary_handles: list[str],
        pattern: str = "SOLID",
        scale: float = 1.0,
        angle: float = 0.0,
        layer: str | None = None,
    ) -> dict:
        """Ajoute une hachure à l'intérieur d'un contour (handles des entités frontière)."""
        if self.conn.is_headless:
            return {"type": "hatch", "pattern": pattern}

        import win32com.client as win32
        model = self.conn.model
        try:
            outer_loop = win32.VARIANT(win32.pythoncom.VT_ARRAY | win32.pythoncom.VT_DISPATCH, [
                model.Item(self._handle_to_index(h)) for h in boundary_handles
            ])
            hatch = model.AddHatch(0, pattern, True)
            hatch.AppendOuterLoop(outer_loop)
            hatch.PatternScale = scale
            hatch.PatternAngle = math.radians(angle)
            if layer:
                hatch.Layer = layer
            hatch.Evaluate()
            return {
                "type": "hatch",
                "handle": hatch.Handle,
                "pattern": pattern,
                "scale": scale,
                "angle": angle,
            }
        except Exception as e:
            raise RuntimeError(f"Erreur hachure : {e}") from e

    def get_entities(
        self,
        layer_filter: str | None = None,
        type_filter: str | None = None,
        limit: int = 200,
    ) -> list[dict]:
        """
        Liste les entités du dessin.
        Utilise (ssget) LISP pour filtrer par calque côté AutoCAD (rapide),
        puis itère uniquement les entités correspondantes.
        """
        if self.conn.is_headless:
            return []

        model = self.conn.model
        results = []

        # ── Méthode rapide : ssget avec filtre calque via LISP ─────────────
        if layer_filter:
            try:
                lisp = f"""
(let* ((flt (list (cons 8 "{layer_filter}")))
       (ss  (ssget "X" flt))
       (n   (if ss (sslength ss) 0))
       (res (list)))
  (setq i 0)
  (while (< i n)
    (let* ((ent  (ssname ss i))
           (data (entget ent))
           (typ  (cdr (assoc 0 data)))
           (hdl  (cdr (assoc 5 data)))
           (lay  (cdr (assoc 8 data))))
      (setq res (cons (list hdl typ lay) res))
      (setq i (1+ i))))
  res)
"""
                raw = self.conn.send_lisp(lisp.strip())
                if raw and isinstance(raw, (list, tuple)):
                    for item in raw:
                        if not isinstance(item, (list, tuple)) or len(item) < 2:
                            continue
                        obj_type = str(item[1]) if item[1] else ""
                        if type_filter and type_filter.lower() not in obj_type.lower():
                            continue
                        results.append({
                            "handle": str(item[0]) if item[0] else None,
                            "type": obj_type,
                            "layer": str(item[2]) if len(item) > 2 and item[2] else layer_filter,
                        })
                        if len(results) >= limit:
                            break
                    if results:
                        total = len(raw) if isinstance(raw, (list, tuple)) else 0
                        return results[:limit] + (
                            [{"__truncated": True, "total": total, "shown": limit}]
                            if total > limit else []
                        )
            except Exception:
                pass  # Fallback ci-dessous si LISP échoue

        # ── Fallback : itération COM (sans filtre ou si LISP indisponible) ─
        total = model.Count
        for i in range(total):
            try:
                ent = model.Item(i)
                if layer_filter and ent.Layer != layer_filter:
                    continue
                obj_type = ent.ObjectName.replace("AcDb", "").lower()
                if type_filter and type_filter.lower() not in obj_type:
                    continue
                results.append({
                    "handle": ent.Handle,
                    "type": ent.ObjectName,
                    "layer": ent.Layer,
                    "color": ent.color,
                })
                if len(results) >= limit:
                    results.append({"__truncated": True, "total": total, "shown": limit})
                    break
            except Exception:
                continue
        return results

    def delete_entity(self, handle: str) -> dict:
        """Supprime une entité par son handle."""
        if self.conn.is_headless:
            return {"deleted": handle}
        model = self.conn.model
        for i in range(model.Count):
            try:
                ent = model.Item(i)
                if ent.Handle == handle:
                    ent.Delete()
                    return {"deleted": handle, "success": True}
            except Exception:
                continue
        return {"deleted": handle, "success": False, "error": "Handle introuvable"}

    def zoom_extents(self) -> dict:
        """Zoom sur l'étendue du dessin."""
        if not self.conn.is_headless:
            self.conn.send_command("ZOOM E")
        return {"action": "zoom_extents"}

    def zoom_to_entity(self, handle: str, padding: float = 1.2) -> dict:
        """
        Zoom centré sur une entité identifiée par son handle AutoCAD.
        Récupère l'emprise de l'entité (GetBoundingBox) et applique un ZOOM W
        avec une marge proportionnelle (padding).

        Args:
            handle: Handle hexadécimal de l'entité (ex: '2A3F').
            padding: Facteur d'agrandissement autour de l'emprise (1.2 = 20% de marge).
        """
        if self.conn.is_headless:
            return {"action": "zoom_to_entity", "handle": handle, "headless": True}

        model = self.conn.model
        target = None
        for i in range(model.Count):
            try:
                ent = model.Item(i)
                if ent.Handle == handle:
                    target = ent
                    break
            except Exception:
                continue

        if target is None:
            return {"success": False, "error": f"Handle '{handle}' introuvable"}

        try:
            min_pt, max_pt = target.GetBoundingBox()
            cx = (min_pt[0] + max_pt[0]) / 2
            cy = (min_pt[1] + max_pt[1]) / 2
            dx = (max_pt[0] - min_pt[0]) * padding / 2
            dy = (max_pt[1] - min_pt[1]) * padding / 2
            # Au minimum une fenêtre de 1 m pour les entités ponctuelles
            dx = max(dx, 0.5)
            dy = max(dy, 0.5)
            x1, y1 = cx - dx, cy - dy
            x2, y2 = cx + dx, cy + dy
            self.conn.send_command(f"ZOOM W {x1},{y1} {x2},{y2}")
            return {
                "action": "zoom_to_entity",
                "handle": handle,
                "center": [cx, cy],
                "window": [[x1, y1], [x2, y2]],
            }
        except Exception as e:
            return {"success": False, "error": str(e)}

    def undo(self) -> dict:
        """Annule la dernière opération."""
        if not self.conn.is_headless:
            self.conn.send_command("U")
        return {"action": "undo"}

    # ------------------------------------------------------------------
    # Fallbacks headless (ezdxf)
    # ------------------------------------------------------------------

    def _get_headless_doc(self):
        """Accède ou crée le document ezdxf en mémoire."""
        if not hasattr(self.conn, "_ezdxf_doc") or self.conn._ezdxf_doc is None:
            import ezdxf
            self.conn._ezdxf_doc = ezdxf.new("R2010")
            self.conn._ezdxf_msp = self.conn._ezdxf_doc.modelspace()
        return self.conn._ezdxf_doc, self.conn._ezdxf_msp

    def _headless_line(self, x1, y1, x2, y2, z1, z2, layer):
        doc, msp = self._get_headless_doc()
        attribs = {"layer": layer} if layer else {}
        msp.add_line((x1, y1, z1), (x2, y2, z2), dxfattribs=attribs)
        length = math.sqrt((x2 - x1) ** 2 + (y2 - y1) ** 2 + (z2 - z1) ** 2)
        return {"type": "line", "mode": "headless", "start": [x1, y1, z1], "end": [x2, y2, z2], "length": length}

    def _headless_polyline(self, points, closed, layer):
        doc, msp = self._get_headless_doc()
        attribs = {"layer": layer} if layer else {}
        pts2d = [(p[0], p[1]) for p in points]
        pline = msp.add_lwpolyline(pts2d, dxfattribs=attribs)
        pline.closed = closed
        return {"type": "polyline", "mode": "headless", "points": points, "closed": closed}

    def _headless_circle(self, cx, cy, radius, cz, layer):
        doc, msp = self._get_headless_doc()
        attribs = {"layer": layer} if layer else {}
        msp.add_circle((cx, cy, cz), radius, dxfattribs=attribs)
        return {"type": "circle", "mode": "headless", "center": [cx, cy, cz], "radius": radius}

    def _headless_arc(self, cx, cy, radius, start_angle, end_angle, cz, layer):
        doc, msp = self._get_headless_doc()
        attribs = {"layer": layer} if layer else {}
        msp.add_arc((cx, cy, cz), radius, start_angle, end_angle, dxfattribs=attribs)
        return {"type": "arc", "mode": "headless", "center": [cx, cy, cz], "radius": radius}

    def _handle_to_index(self, handle: str) -> int:
        model = self.conn.model
        for i in range(model.Count):
            try:
                if model.Item(i).Handle == handle:
                    return i
            except Exception:
                continue
        raise ValueError(f"Handle introuvable : {handle}")
