"""
Outils d'annotation : textes, cotations, lignes de repère, tableaux.
"""
from __future__ import annotations

import math
from typing import Any

import structlog

log = structlog.get_logger(__name__)


def _pt(x: float, y: float, z: float = 0.0):
    import win32com.client as win32
    return win32.VARIANT(win32.pythoncom.VT_ARRAY | win32.pythoncom.VT_R8, [x, y, z])


class AnnotationTools:
    """Outils d'annotation AutoCAD."""

    def __init__(self, conn):
        self.conn = conn

    def add_text(
        self,
        text: str,
        x: float,
        y: float,
        height: float = 2.5,
        rotation: float = 0.0,
        layer: str | None = None,
        style: str = "Standard",
        z: float = 0.0,
    ) -> dict:
        """Ajoute un texte simple (DTEXT)."""
        if self.conn.is_headless:
            return self._headless_text(text, x, y, height, rotation, layer)

        try:
            txt = self.conn.model.AddText(text, _pt(x, y, z), height)
            txt.Rotation = math.radians(rotation)
            txt.StyleName = style
            if layer:
                txt.Layer = layer
            return {
                "type": "text",
                "handle": txt.Handle,
                "text": text,
                "position": [x, y, z],
                "height": height,
                "rotation": rotation,
            }
        except Exception as e:
            raise RuntimeError(f"Erreur texte : {e}") from e

    def add_mtext(
        self,
        text: str,
        x: float,
        y: float,
        width: float = 100.0,
        height: float = 2.5,
        layer: str | None = None,
        z: float = 0.0,
    ) -> dict:
        """Ajoute un texte multiligne (MTEXT)."""
        if self.conn.is_headless:
            return {"type": "mtext", "text": text, "position": [x, y]}

        try:
            mt = self.conn.model.AddMText(_pt(x, y, z), width, text)
            mt.Height = height
            if layer:
                mt.Layer = layer
            return {
                "type": "mtext",
                "handle": mt.Handle,
                "text": text,
                "position": [x, y, z],
                "width": width,
                "height": height,
            }
        except Exception as e:
            raise RuntimeError(f"Erreur MText : {e}") from e

    def add_dimension_linear(
        self,
        x1: float, y1: float,
        x2: float, y2: float,
        dim_line_x: float, dim_line_y: float,
        layer: str | None = None,
        rotation: float = 0.0,
    ) -> dict:
        """Cotation linéaire entre deux points."""
        if self.conn.is_headless:
            dist = math.sqrt((x2 - x1) ** 2 + (y2 - y1) ** 2)
            return {"type": "dim_linear", "distance": dist}

        try:
            dim = self.conn.model.AddDimAligned(
                _pt(x1, y1), _pt(x2, y2), _pt(dim_line_x, dim_line_y)
            )
            if layer:
                dim.Layer = layer
            return {
                "type": "dim_aligned",
                "handle": dim.Handle,
                "p1": [x1, y1],
                "p2": [x2, y2],
                "measurement": dim.Measurement,
            }
        except Exception as e:
            raise RuntimeError(f"Erreur cotation linéaire : {e}") from e

    def add_dimension_radial(
        self,
        cx: float, cy: float,
        px: float, py: float,
        leader_length: float = 10.0,
        layer: str | None = None,
    ) -> dict:
        """Cotation radiale (rayon)."""
        if self.conn.is_headless:
            radius = math.sqrt((px - cx) ** 2 + (py - cy) ** 2)
            return {"type": "dim_radial", "radius": radius}

        try:
            dim = self.conn.model.AddDimRadial(
                _pt(cx, cy), _pt(px, py), leader_length
            )
            if layer:
                dim.Layer = layer
            return {
                "type": "dim_radial",
                "handle": dim.Handle,
                "center": [cx, cy],
                "measurement": dim.Measurement,
            }
        except Exception as e:
            raise RuntimeError(f"Erreur cotation radiale : {e}") from e

    def add_dimension_angular(
        self,
        cx: float, cy: float,
        x1: float, y1: float,
        x2: float, y2: float,
        arc_x: float, arc_y: float,
        layer: str | None = None,
    ) -> dict:
        """Cotation angulaire."""
        if self.conn.is_headless:
            return {"type": "dim_angular"}

        try:
            dim = self.conn.model.AddDimAngular(
                _pt(cx, cy), _pt(x1, y1), _pt(x2, y2), _pt(arc_x, arc_y)
            )
            if layer:
                dim.Layer = layer
            return {
                "type": "dim_angular",
                "handle": dim.Handle,
                "measurement_deg": math.degrees(dim.Measurement),
            }
        except Exception as e:
            raise RuntimeError(f"Erreur cotation angulaire : {e}") from e

    def add_leader(
        self,
        points: list[list[float]],
        annotation: str = "",
        layer: str | None = None,
    ) -> dict:
        """Ajoute une ligne de repère (LEADER)."""
        if self.conn.is_headless:
            return {"type": "leader", "points": points}

        import win32com.client as win32
        flat = []
        for p in points:
            flat.extend([float(p[0]), float(p[1]), float(p[2]) if len(p) > 2 else 0.0])

        pts = win32.VARIANT(win32.pythoncom.VT_ARRAY | win32.pythoncom.VT_R8, flat)
        try:
            leader = self.conn.model.AddLeader(pts, None, 3)  # 3 = ACLEADERMTEXT
            if layer:
                leader.Layer = layer
            if annotation:
                leader.Annotation = self.conn.model.AddMText(
                    _pt(*points[-1][:2]), 50.0, annotation
                )
            return {
                "type": "leader",
                "handle": leader.Handle,
                "points": points,
                "annotation": annotation,
            }
        except Exception as e:
            raise RuntimeError(f"Erreur ligne de repère : {e}") from e

    def add_label(
        self,
        text: str,
        x: float,
        y: float,
        pointer_x: float | None = None,
        pointer_y: float | None = None,
        height: float = 2.5,
        layer: str | None = None,
    ) -> dict:
        """Ajoute une étiquette avec ou sans flèche."""
        if pointer_x is not None and pointer_y is not None:
            return self.add_leader(
                [[pointer_x, pointer_y], [x, y]],
                annotation=text,
                layer=layer,
            )
        return self.add_text(text, x, y, height=height, layer=layer)

    def add_table(
        self,
        x: float,
        y: float,
        rows: int,
        cols: int,
        row_height: float = 10.0,
        col_width: float = 30.0,
        data: list[list[str]] | None = None,
        layer: str | None = None,
    ) -> dict:
        """Crée un tableau AutoCAD."""
        if self.conn.is_headless:
            return {"type": "table", "rows": rows, "cols": cols, "data": data}

        try:
            table = self.conn.model.AddTable(
                _pt(x, y), rows, cols, row_height, col_width
            )
            if layer:
                table.Layer = layer
            if data:
                for r, row in enumerate(data[:rows]):
                    for c, cell in enumerate(row[:cols]):
                        table.SetText(r, c, str(cell))
            return {
                "type": "table",
                "handle": table.Handle,
                "rows": rows,
                "cols": cols,
                "position": [x, y],
            }
        except Exception as e:
            raise RuntimeError(f"Erreur tableau : {e}") from e

    # ------------------------------------------------------------------
    # Headless
    # ------------------------------------------------------------------

    def _headless_text(self, text, x, y, height, rotation, layer):
        if not hasattr(self.conn, "_ezdxf_doc") or self.conn._ezdxf_doc is None:
            import ezdxf
            self.conn._ezdxf_doc = ezdxf.new("R2010")
            self.conn._ezdxf_msp = self.conn._ezdxf_doc.modelspace()

        attribs = {"layer": layer, "height": height} if layer else {"height": height}
        self.conn._ezdxf_msp.add_text(text, dxfattribs=attribs).set_placement(
            (x, y), align=ezdxf.enums.TextEntityAlignment.LEFT
        )
        return {"type": "text", "mode": "headless", "text": text, "position": [x, y]}
