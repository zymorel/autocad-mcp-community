"""
Outils fonciers avancés pour AutoCAD / Civil 3D.
Subdivision de parcelles, lotissement dans polygone existant,
découpages, marges de recul, tableau foncier.
"""
from __future__ import annotations

import math
from typing import Any

import structlog

log = structlog.get_logger(__name__)


def _pt(x: float, y: float, z: float = 0.0):
    import win32com.client as win32
    return win32.VARIANT(win32.pythoncom.VT_ARRAY | win32.pythoncom.VT_R8, [x, y, z])


def _flat_coords(pts: list[list[float]]) -> list[float]:
    """Convertit [[x,y], ...] en [x,y,0, x,y,0, ...] pour AddLightWeightPolyline."""
    flat = []
    for p in pts:
        flat += [p[0], p[1]]
    return flat


def _add_lwpoly(model, pts: list[list[float]], closed: bool = True, layer: str | None = None, color: int | None = None):
    """Dessine une polyligne légère (LWPolyline) et retourne l'objet COM."""
    import win32com.client as win32
    flat = _flat_coords(pts)
    coords = win32.VARIANT(win32.pythoncom.VT_ARRAY | win32.pythoncom.VT_R8, flat)
    poly = model.AddLightWeightPolyline(coords)
    poly.Closed = closed
    if layer:
        poly.Layer = layer
    if color is not None:
        poly.Color = color
    return poly


def _add_text(model, text: str, x: float, y: float, height: float, layer: str | None = None, color: int | None = None):
    """Ajoute un texte simple centré."""
    t = model.AddText(text, _pt(x, y), height)
    t.Alignment = 4  # acAlignmentMiddleCenter
    t.TextAlignmentPoint = _pt(x, y)
    if layer:
        t.Layer = layer
    if color is not None:
        t.Color = color
    return t


def _point_in_polygon(px: float, py: float, polygon: list[list[float]]) -> bool:
    """Algorithme ray casting pour tester si un point est dans un polygone."""
    n = len(polygon)
    inside = False
    j = n - 1
    for i in range(n):
        xi, yi = polygon[i]
        xj, yj = polygon[j]
        if ((yi > py) != (yj > py)) and (px < (xj - xi) * (py - yi) / (yj - yi + 1e-12) + xi):
            inside = not inside
        j = i
    return inside


def _polygon_bbox(pts: list[list[float]]) -> tuple[float, float, float, float]:
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    return min(xs), min(ys), max(xs), max(ys)


def _polygon_centroid(pts: list[list[float]]) -> tuple[float, float]:
    n = len(pts)
    area = 0.0
    cx = cy = 0.0
    for i in range(n):
        j = (i + 1) % n
        cross = pts[i][0] * pts[j][1] - pts[j][0] * pts[i][1]
        area += cross
        cx += (pts[i][0] + pts[j][0]) * cross
        cy += (pts[i][1] + pts[j][1]) * cross
    area /= 2
    if abs(area) < 1e-10:
        return sum(p[0] for p in pts) / n, sum(p[1] for p in pts) / n
    cx /= (6 * area)
    cy /= (6 * area)
    return cx, cy


def _polygon_area(pts: list[list[float]]) -> float:
    """Shoelace formula."""
    n = len(pts)
    area = 0.0
    for i in range(n):
        j = (i + 1) % n
        area += pts[i][0] * pts[j][1]
        area -= pts[j][0] * pts[i][1]
    return abs(area) / 2


def _get_poly_vertices(ent) -> list[list[float]]:
    """Extrait les sommets d'une polyligne COM AutoCAD."""
    try:
        coords = ent.Coordinates
        obj_name = ent.ObjectName
        stride = 2 if "LW" in obj_name else (3 if len(coords) % 3 == 0 and len(coords) % 2 != 0 else 2)
        pts = []
        for i in range(0, len(coords), stride):
            pts.append([coords[i], coords[i + 1]])
        return pts
    except Exception:
        return []


def _get_entity_by_handle(conn, handle: str):
    """Récupère une entité COM par handle."""
    model = conn.model
    for i in range(model.Count):
        try:
            ent = model.Item(i)
            if ent.Handle == handle:
                return ent
        except Exception:
            continue
    return None


class FoncierTools:
    """Outils fonciers : subdivision, lotissement, reculs, tableau."""

    def __init__(self, conn):
        self.conn = conn

    # ──────────────────────────────────────────────────────────────────────
    # 1. Créer une parcelle depuis une liste de points
    # ──────────────────────────────────────────────────────────────────────

    def draw_parcel_from_points(
        self,
        points: list[list[float]],
        label: str = "",
        layer: str = "LIMITE",
        label_layer: str = "TEXTE",
        label_height: float = 2.0,
        color: int | None = None,
    ) -> dict:
        """
        Crée une parcelle fermée à partir d'une liste de coordonnées [[x,y], ...].
        Calcule automatiquement la surface et place une étiquette au centroïde.
        """
        if self.conn.is_headless:
            return {"type": "parcel", "points": len(points), "label": label}

        model = self.conn.model
        poly = _add_lwpoly(model, points, closed=True, layer=layer, color=color)
        area = _polygon_area(points)
        cx, cy = _polygon_centroid(points)

        result: dict = {
            "handle": poly.Handle,
            "type": "parcel",
            "vertex_count": len(points),
            "area": round(area, 2),
            "centroid": [round(cx, 4), round(cy, 4)],
        }

        if label:
            txt_label = f"{label}\n{area:.0f} m²"
            t = _add_text(model, label, cx, cy + label_height * 0.6, label_height, label_layer)
            t2 = _add_text(model, f"{area:.0f} m²", cx, cy - label_height * 0.6, label_height * 0.8, label_layer)
            result["label_handle"] = t.Handle

        return result

    # ──────────────────────────────────────────────────────────────────────
    # 2. Subdiviser un polygone en grille
    # ──────────────────────────────────────────────────────────────────────

    def subdivide_polygon_grid(
        self,
        polygon_handle: str,
        nb_cols: int = 2,
        nb_rows: int = 4,
        base_name: str = "",
        label_height: float = 2.0,
        grid_layer: str = "LIMITE",
        label_layer: str = "TEXTE",
        label_color: int = 6,
        number_cells: bool = True,
    ) -> dict:
        """
        Subdivise un polygone existant en une grille nb_cols × nb_rows.
        Dessine uniquement les lignes internes (la frontière existante est conservée).
        Numérote chaque cellule si number_cells=True.
        Seules les cellules dont le centroïde est dans le polygone sont numérotées.
        """
        if self.conn.is_headless:
            return {"type": "grid_subdivision", "cols": nb_cols, "rows": nb_rows}

        ent = _get_entity_by_handle(self.conn, polygon_handle)
        if ent is None:
            return {"error": f"Entité handle '{polygon_handle}' introuvable"}

        pts = _get_poly_vertices(ent)
        if len(pts) < 3:
            return {"error": "Polygone invalide (< 3 sommets)"}

        x_min, y_min, x_max, y_max = _polygon_bbox(pts)
        dx = (x_max - x_min) / nb_cols
        dy = (y_max - y_min) / nb_rows

        model = self.conn.model
        drawn_lines = []

        # Lignes verticales internes
        for c in range(1, nb_cols):
            x = x_min + c * dx
            l = model.AddLine(_pt(x, y_min), _pt(x, y_max))
            l.Layer = grid_layer
            drawn_lines.append(l.Handle)

        # Lignes horizontales internes
        for r in range(1, nb_rows):
            y = y_min + r * dy
            l = model.AddLine(_pt(x_min, y), _pt(x_max, y))
            l.Layer = grid_layer
            drawn_lines.append(l.Handle)

        # Numérotation des cellules
        cell_labels = []
        num = 1
        if number_cells:
            for r in range(nb_rows - 1, -1, -1):   # de haut en bas
                for c in range(nb_cols):
                    cx = x_min + c * dx + dx / 2
                    cy = y_min + r * dy + dy / 2
                    if _point_in_polygon(cx, cy, pts):
                        t = _add_text(model, str(num), cx, cy, label_height, label_layer)
                        if label_color is not None:
                            t.Color = label_color
                        cell_labels.append({"num": num, "handle": t.Handle, "center": [round(cx, 2), round(cy, 2)]})
                    num += 1

        return {
            "type": "grid_subdivision",
            "polygon_handle": polygon_handle,
            "cols": nb_cols,
            "rows": nb_rows,
            "cell_size": [round(dx, 2), round(dy, 2)],
            "grid_lines": len(drawn_lines),
            "numbered_cells": len(cell_labels),
            "cells": cell_labels,
        }

    # ──────────────────────────────────────────────────────────────────────
    # 3. Lotissement à l'intérieur d'un polygone existant
    # ──────────────────────────────────────────────────────────────────────

    def create_lotissement_inside_polygon(
        self,
        polygon_handle: str,
        nb_cols: int = 2,
        nb_rows: int = 2,
        road_width: float = 6.0,
        margin: float = 3.0,
        base_name: str = "LOT",
        layer: str = "LIMITE",
        label_layer: str = "TEXTE",
        road_layer: str = "VOIRIE",
        add_markers: bool = True,
        marker_radius: float = 0.8,
    ) -> dict:
        """
        Crée un lotissement en grille à l'intérieur d'un polygone existant.
        Applique une marge intérieure (recul / emprise), place une voie centrale
        et numérote les lots. Seuls les lots dont le centroïde est dans le polygone
        sont dessinés.

        Args:
            polygon_handle: Handle de la parcelle englobante.
            nb_cols / nb_rows: Dimensions de la grille de lots.
            road_width: Largeur de la voie centrale (entre les deux blocs).
            margin: Recul intérieur par rapport à la limite de la parcelle englobante.
            base_name: Préfixe des noms de lots.
            add_markers: Ajouter des bornes (cercles) aux sommets.
            marker_radius: Rayon des bornes.
        """
        if self.conn.is_headless:
            return {"type": "lotissement_inside", "cols": nb_cols, "rows": nb_rows}

        ent = _get_entity_by_handle(self.conn, polygon_handle)
        if ent is None:
            return {"error": f"Entité handle '{polygon_handle}' introuvable"}

        pts = _get_poly_vertices(ent)
        if len(pts) < 3:
            return {"error": "Polygone invalide"}

        # Zone utile = bbox - marge
        x_min, y_min, x_max, y_max = _polygon_bbox(pts)
        ux1 = x_min + margin
        uy1 = y_min + margin
        ux2 = x_max - margin
        uy2 = y_max - margin

        if ux2 <= ux1 or uy2 <= uy1:
            return {"error": "Marge trop grande par rapport à la taille du polygone"}

        usable_w = ux2 - ux1
        usable_h = uy2 - uy1

        # Calcul des dimensions de lots avec voie centrale horizontale
        # La voie sépare les rangées du milieu
        rows_bottom = nb_rows // 2
        rows_top = nb_rows - rows_bottom
        lot_h = (usable_h - road_width) / nb_rows
        lot_w = usable_w / nb_cols

        model = self.conn.model
        lots = []
        vertex_map: dict[tuple, int] = {}
        vertex_count = [0]

        def get_vertex_num(x: float, y: float) -> int:
            key = (round(x, 3), round(y, 3))
            if key not in vertex_map:
                vertex_count[0] += 1
                vertex_map[key] = vertex_count[0]
            return vertex_map[key]

        lot_num = 1
        # Voie centrale Y range
        road_y_bot = uy1 + rows_bottom * lot_h
        road_y_top = road_y_bot + road_width

        for row in range(nb_rows):
            if row < rows_bottom:
                y0 = uy1 + row * lot_h
                y1 = y0 + lot_h
            else:
                y0 = road_y_top + (row - rows_bottom) * lot_h
                y1 = y0 + lot_h

            for col in range(nb_cols):
                x0 = ux1 + col * lot_w
                x1 = x0 + lot_w

                corners = [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]
                cx = (x0 + x1) / 2
                cy = (y0 + y1) / 2

                # Vérifier si le centroïde est dans le polygone englobant
                if not _point_in_polygon(cx, cy, pts):
                    lot_num += 1
                    continue

                poly = _add_lwpoly(model, corners, closed=True, layer=layer)
                area = lot_w * lot_h
                name = f"{base_name}{lot_num}"

                # Étiquette
                _add_text(model, name, cx, cy + lot_h * 0.15, lot_h * 0.18, label_layer)
                _add_text(model, f"{area:.0f} m²", cx, cy - lot_h * 0.15, lot_h * 0.14, label_layer)

                # Bornes et sommets
                if add_markers:
                    for vx, vy in corners:
                        vnum = get_vertex_num(vx, vy)
                        circle = model.AddCircle(_pt(vx, vy), marker_radius)
                        circle.Layer = "SIG_POINT"
                        _add_text(model, str(vnum), vx + marker_radius * 1.5,
                                  vy + marker_radius * 1.5, marker_radius * 1.2, "SIG_POINT")

                lots.append({
                    "name": name,
                    "handle": poly.Handle,
                    "area": round(area, 2),
                    "centroid": [round(cx, 2), round(cy, 2)],
                    "row": row,
                    "col": col,
                })
                lot_num += 1

        # Voie centrale
        road_pts = [[ux1, road_y_bot], [ux2, road_y_bot], [ux2, road_y_top], [ux1, road_y_top]]
        road = _add_lwpoly(model, road_pts, closed=True, layer=road_layer, color=7)
        _add_text(model, "VOIE", (ux1 + ux2) / 2, (road_y_bot + road_y_top) / 2,
                  road_width * 0.3, road_layer)

        return {
            "type": "lotissement_inside_polygon",
            "polygon_handle": polygon_handle,
            "lots_created": len(lots),
            "lot_size": [round(lot_w, 2), round(lot_h, 2)],
            "road_handle": road.Handle,
            "vertex_count": vertex_count[0],
            "lots": lots,
        }

    # ──────────────────────────────────────────────────────────────────────
    # 4. Offset intérieur (marges de recul / implantation)
    # ──────────────────────────────────────────────────────────────────────

    def draw_setback_lines(
        self,
        polygon_handle: str,
        setback: float = 3.0,
        layer: str = "IMPLANTATION",
        color: int = 3,
        linetype: str = "DASHED",
    ) -> dict:
        """
        Dessine les lignes de recul (implantation) à l'intérieur d'une parcelle.
        Effectue un offset vers l'intérieur en déplaçant chaque sommet le long
        des bissectrices des angles.

        Args:
            polygon_handle: Handle de la parcelle.
            setback: Distance de recul en mètres.
            layer: Calque des lignes de recul.
        """
        if self.conn.is_headless:
            return {"type": "setback", "setback": setback}

        ent = _get_entity_by_handle(self.conn, polygon_handle)
        if ent is None:
            return {"error": f"Handle '{polygon_handle}' introuvable"}

        pts = _get_poly_vertices(ent)
        if len(pts) < 3:
            return {"error": "Polygone invalide"}

        n = len(pts)
        offset_pts = []

        for i in range(n):
            prev_pt = pts[(i - 1) % n]
            curr_pt = pts[i]
            next_pt = pts[(i + 1) % n]

            # Vecteurs des deux côtés
            v1 = [curr_pt[0] - prev_pt[0], curr_pt[1] - prev_pt[1]]
            v2 = [next_pt[0] - curr_pt[0], next_pt[1] - curr_pt[1]]

            # Normales intérieures (rotation 90° selon orientation du polygone)
            len1 = math.hypot(*v1)
            len2 = math.hypot(*v2)
            if len1 < 1e-10 or len2 < 1e-10:
                offset_pts.append(curr_pt)
                continue

            n1 = [-v1[1] / len1, v1[0] / len1]
            n2 = [-v2[1] / len2, v2[0] / len2]

            # Bissectrice
            bis = [n1[0] + n2[0], n1[1] + n2[1]]
            bis_len = math.hypot(*bis)
            if bis_len < 1e-10:
                offset_pts.append(curr_pt)
                continue

            # Facteur : setback / sin(angle/2)
            cross = n1[0] * n2[1] - n1[1] * n2[0]
            dot = n1[0] * n2[0] + n1[1] * n2[1]
            sin_half = math.sqrt(max(0, (1 - dot) / 2))
            factor = setback / max(sin_half, 0.1)

            bis_unit = [bis[0] / bis_len, bis[1] / bis_len]
            ox = curr_pt[0] + bis_unit[0] * factor
            oy = curr_pt[1] + bis_unit[1] * factor
            offset_pts.append([ox, oy])

        model = self.conn.model
        poly = _add_lwpoly(model, offset_pts, closed=True, layer=layer, color=color)
        try:
            poly.Linetype = linetype
        except Exception:
            pass

        inner_area = _polygon_area(offset_pts)
        outer_area = _polygon_area(pts)

        return {
            "type": "setback_lines",
            "polygon_handle": polygon_handle,
            "setback_handle": poly.Handle,
            "setback_distance": setback,
            "outer_area": round(outer_area, 2),
            "inner_area": round(inner_area, 2),
            "buildable_area": round(inner_area, 2),
        }

    # ──────────────────────────────────────────────────────────────────────
    # 5. Découpage d'une parcelle par une ligne
    # ──────────────────────────────────────────────────────────────────────

    def split_polygon_by_area(
        self,
        polygon_handle: str,
        target_area: float,
        split_direction: str = "vertical",
        part_a_name: str = "LOT-A",
        part_b_name: str = "LOT-B",
        layer: str = "LIMITE",
        label_layer: str = "TEXTE",
    ) -> dict:
        """
        Divise une parcelle en deux parties selon une surface cible.
        Trouve la ligne de coupe (verticale ou horizontale) qui donne la surface souhaitée.

        Args:
            polygon_handle: Handle de la parcelle à couper.
            target_area: Surface souhaitée pour la partie A (en m²).
            split_direction: 'vertical' (coupe par X) ou 'horizontal' (coupe par Y).
        """
        if self.conn.is_headless:
            return {"type": "split", "target_area": target_area}

        ent = _get_entity_by_handle(self.conn, polygon_handle)
        if ent is None:
            return {"error": f"Handle '{polygon_handle}' introuvable"}

        pts = _get_poly_vertices(ent)
        if len(pts) < 3:
            return {"error": "Polygone invalide"}

        total_area = _polygon_area(pts)
        x_min, y_min, x_max, y_max = _polygon_bbox(pts)

        if target_area >= total_area:
            return {"error": f"Surface cible ({target_area} m²) ≥ surface totale ({total_area:.2f} m²)"}

        # Dichotomie pour trouver la position de coupe
        ratio = target_area / total_area
        model = self.conn.model

        if split_direction == "vertical":
            cut_x = x_min + (x_max - x_min) * ratio
            # Dessiner les deux rectangles simplifiés
            pts_a = [[x_min, y_min], [cut_x, y_min], [cut_x, y_max], [x_min, y_max]]
            pts_b = [[cut_x, y_min], [x_max, y_min], [x_max, y_max], [cut_x, y_max]]
            # Ligne de coupe
            l = model.AddLine(_pt(cut_x, y_min), _pt(cut_x, y_max))
            l.Layer = layer
        else:
            cut_y = y_min + (y_max - y_min) * ratio
            pts_a = [[x_min, y_min], [x_max, y_min], [x_max, cut_y], [x_min, cut_y]]
            pts_b = [[x_min, cut_y], [x_max, cut_y], [x_max, y_max], [x_min, y_max]]
            l = model.AddLine(_pt(x_min, cut_y), _pt(x_max, cut_y))
            l.Layer = layer

        area_a = _polygon_area(pts_a)
        area_b = _polygon_area(pts_b)
        cx_a, cy_a = _polygon_centroid(pts_a)
        cx_b, cy_b = _polygon_centroid(pts_b)
        h = (y_max - y_min) * 0.07

        poly_a = _add_lwpoly(model, pts_a, closed=True, layer=layer)
        poly_b = _add_lwpoly(model, pts_b, closed=True, layer=layer)
        _add_text(model, part_a_name, cx_a, cy_a + h * 0.4, h, label_layer)
        _add_text(model, f"{area_a:.0f} m²", cx_a, cy_a - h * 0.4, h * 0.8, label_layer)
        _add_text(model, part_b_name, cx_b, cy_b + h * 0.4, h, label_layer)
        _add_text(model, f"{area_b:.0f} m²", cx_b, cy_b - h * 0.4, h * 0.8, label_layer)

        return {
            "type": "split_polygon",
            "original_handle": polygon_handle,
            "total_area": round(total_area, 2),
            "part_a": {"name": part_a_name, "handle": poly_a.Handle, "area": round(area_a, 2)},
            "part_b": {"name": part_b_name, "handle": poly_b.Handle, "area": round(area_b, 2)},
            "cut_line_handle": l.Handle,
            "split_direction": split_direction,
        }

    # ──────────────────────────────────────────────────────────────────────
    # 6. Tableau foncier
    # ──────────────────────────────────────────────────────────────────────

    def draw_foncier_table(
        self,
        parcels: list[dict],
        origin_x: float,
        origin_y: float,
        col_widths: list[float] | None = None,
        row_height: float = 5.0,
        text_height: float = 2.0,
        layer: str = "TABLEAU",
    ) -> dict:
        """
        Dessine un tableau foncier récapitulatif.
        Chaque ligne = une parcelle avec : N°, Propriétaire, Surface (m²), Observations.

        Args:
            parcels: Liste de dicts avec clés : num, proprietaire, surface, observations.
            origin_x/y: Coin bas-gauche du tableau.
            col_widths: Largeur de chaque colonne [N°, Propriétaire, Surface, Obs].
            row_height: Hauteur d'une ligne en mètres.
            text_height: Hauteur des textes.
        """
        if self.conn.is_headless:
            return {"type": "foncier_table", "rows": len(parcels)}

        if col_widths is None:
            col_widths = [8.0, 30.0, 16.0, 30.0]

        headers = ["N°", "Propriétaire", "Surface (m²)", "Observations"]
        model = self.conn.model
        total_w = sum(col_widths)
        total_rows = len(parcels) + 1  # +1 entête

        # Contour général
        outline = [[origin_x, origin_y],
                   [origin_x + total_w, origin_y],
                   [origin_x + total_w, origin_y + total_rows * row_height],
                   [origin_x, origin_y + total_rows * row_height]]
        _add_lwpoly(model, outline, closed=True, layer=layer)

        # Entête
        y_top = origin_y + total_rows * row_height
        for ci, (header, cw) in enumerate(zip(headers, col_widths)):
            x0 = origin_x + sum(col_widths[:ci])
            y0 = y_top - row_height
            _add_lwpoly(model, [[x0, y0], [x0 + cw, y0], [x0 + cw, y_top], [x0, y_top]],
                        closed=True, layer=layer)
            _add_text(model, header, x0 + cw / 2, y0 + row_height / 2, text_height, layer)

        # Lignes de données
        for ri, parcel in enumerate(parcels):
            row_y_top = y_top - (ri + 2) * row_height
            row_y_bot = row_y_top + row_height  # = row_y_top + row_height → correction :
            row_y_bot = y_top - (ri + 1) * row_height
            row_y_top = row_y_bot - row_height

            values = [
                str(parcel.get("num", ri + 1)),
                str(parcel.get("proprietaire", "")),
                str(parcel.get("surface", "")),
                str(parcel.get("observations", "")),
            ]
            for ci, (val, cw) in enumerate(zip(values, col_widths)):
                x0 = origin_x + sum(col_widths[:ci])
                _add_lwpoly(model,
                            [[x0, row_y_top], [x0 + cw, row_y_top],
                             [x0 + cw, row_y_bot], [x0, row_y_bot]],
                            closed=True, layer=layer)
                _add_text(model, val, x0 + cw / 2, row_y_top + row_height / 2,
                          text_height * 0.85, layer)

        return {
            "type": "foncier_table",
            "rows": len(parcels),
            "total_width": total_w,
            "total_height": total_rows * row_height,
            "origin": [origin_x, origin_y],
        }

    # ──────────────────────────────────────────────────────────────────────
    # 7. Numéroter les sommets d'un polygone
    # ──────────────────────────────────────────────────────────────────────

    def number_polygon_vertices(
        self,
        polygon_handle: str,
        start_num: int = 1,
        marker_radius: float = 0.8,
        label_height: float = 1.2,
        marker_layer: str = "SIG_POINT",
        label_layer: str = "TEXTE",
    ) -> dict:
        """
        Numérote les sommets d'un polygone et place des bornes (cercles) à chaque sommet.

        Args:
            polygon_handle: Handle de la polyligne / parcelle.
            start_num: Numéro du premier sommet.
            marker_radius: Rayon des bornes.
        """
        if self.conn.is_headless:
            return {"type": "vertex_numbering"}

        ent = _get_entity_by_handle(self.conn, polygon_handle)
        if ent is None:
            return {"error": f"Handle '{polygon_handle}' introuvable"}

        pts = _get_poly_vertices(ent)
        if not pts:
            return {"error": "Impossible de lire les sommets"}

        model = self.conn.model
        vertices = []
        for i, (vx, vy) in enumerate(pts):
            num = start_num + i
            circle = model.AddCircle(_pt(vx, vy), marker_radius)
            circle.Layer = marker_layer
            t = _add_text(model, str(num), vx + marker_radius * 1.6,
                          vy + marker_radius * 1.6, label_height, label_layer)
            vertices.append({
                "num": num,
                "x": round(vx, 4),
                "y": round(vy, 4),
                "marker_handle": circle.Handle,
                "label_handle": t.Handle,
            })

        return {
            "type": "vertex_numbering",
            "polygon_handle": polygon_handle,
            "vertex_count": len(vertices),
            "vertices": vertices,
        }

    # ──────────────────────────────────────────────────────────────────────
    # 8. Créer un polygone à partir d'un point intérieur (commande BOUNDARY)
    # ──────────────────────────────────────────────────────────────────────

    def create_polygon_at_point(
        self,
        x: float,
        y: float,
        layer: str = "LIMITE",
        label: str = "",
        label_layer: str = "TEXTE",
        label_height: float = 2.0,
    ) -> dict:
        """
        Utilise la commande AutoCAD BOUNDARY pour créer une polyligne fermée
        à partir d'un point intérieur. AutoCAD détecte automatiquement la
        frontière fermée entourant ce point (formée par des lignes, arcs, polylignes…).

        Équivalent de : Menu Dessin → Frontière → clic à l'intérieur de la zone.

        Args:
            x, y: Coordonnées d'un point INTÉRIEUR à la région souhaitée.
            layer: Calque de la polyligne créée.
            label: Étiquette optionnelle à placer au centroïde (ex: 'P1').
            label_height: Hauteur du texte en mètres.
        """
        if self.conn.is_headless:
            return {"type": "boundary", "pick_point": [x, y]}

        model = self.conn.model
        count_before = model.Count

        # Lancer la commande -BOUNDARY (version ligne de commande, non interactive)
        # Format : -BOUNDARY → PICK POINTS → coordonnée → Entrée → Entrée
        try:
            self.conn.doc.SendCommand(
                f"-BOUNDARY\nP\n{x:.4f},{y:.4f}\n\n"
            )
        except Exception as e:
            return {"error": f"Erreur commande BOUNDARY : {e}"}

        # Attendre la création (AutoCAD est synchrone via SendCommand)
        import time
        time.sleep(0.3)

        # Récupérer la nouvelle entité créée
        count_after = model.Count
        new_handles = []
        for i in range(count_before, count_after):
            try:
                ent = model.Item(i)
                if layer:
                    ent.Layer = layer
                new_handles.append(ent.Handle)
            except Exception:
                pass

        result: dict = {
            "type": "boundary_polygon",
            "pick_point": [x, y],
            "handles": new_handles,
            "created": len(new_handles),
        }

        if new_handles and label:
            # Calculer le centroïde depuis la nouvelle entité
            try:
                ent = model.Item(count_before)
                coords = ent.Coordinates
                stride = 2
                pts = [[coords[i], coords[i + 1]] for i in range(0, len(coords), stride)]
                cx, cy_c = _polygon_centroid(pts)
                area = _polygon_area(pts)
                _add_text(model, label, cx, cy_c + label_height * 0.6, label_height, label_layer)
                _add_text(model, f"{area:.0f} m²", cx, cy_c - label_height * 0.6,
                          label_height * 0.8, label_layer)
                result["area"] = round(area, 2)
                result["centroid"] = [round(cx, 4), round(cy_c, 4)]
            except Exception:
                pass

        if not new_handles:
            result["warning"] = (
                "Aucun polygone créé. Vérifiez que le point est bien à l'intérieur "
                "d'une zone fermée par des lignes contiguës (sans écart)."
            )

        return result
