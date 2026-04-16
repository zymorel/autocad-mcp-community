"""
Lecture et analyse de la sélection active dans AutoCAD.
Permet de récupérer les entités sélectionnées par l'utilisateur et d'en
extraire des informations : handles, types, couches, coordonnées, sommets.
"""
from __future__ import annotations

import math
from typing import Any

import structlog

log = structlog.get_logger(__name__)


def _entity_info(ent) -> dict:
    """Extrait les informations de base d'une entité COM AutoCAD."""
    info: dict = {}
    try:
        info["handle"] = ent.Handle
    except Exception:
        pass
    try:
        info["type"] = ent.ObjectName
    except Exception:
        pass
    try:
        info["layer"] = ent.Layer
    except Exception:
        pass
    try:
        info["color"] = ent.Color
    except Exception:
        pass
    try:
        bb_min, bb_max = ent.GetBoundingBox()
        info["bbox"] = {
            "min": [round(bb_min[0], 4), round(bb_min[1], 4)],
            "max": [round(bb_max[0], 4), round(bb_max[1], 4)],
        }
    except Exception:
        pass
    return info


def _extract_vertices(ent) -> list[dict]:
    """Extrait les sommets d'une entité (polyligne, ligne, cercle, spline…)."""
    obj_name = ""
    try:
        obj_name = ent.ObjectName
    except Exception:
        pass

    vertices = []

    # ── Polyligne 2D (AcDb2dPolyline / AcDbPolyline) ──────────────────────
    if "Polyline" in obj_name or "LWPolyline" in obj_name:
        try:
            coords = ent.Coordinates
            # coords = [x0,y0, x1,y1, ...] pour LWPolyline
            # ou [x0,y0,z0, x1,y1,z1, ...] pour 2dPolyline
            stride = 2 if "LW" in obj_name or len(coords) % 2 == 0 else 3
            for i in range(0, len(coords), stride):
                pt = {"x": round(coords[i], 4), "y": round(coords[i + 1], 4)}
                if stride == 3:
                    pt["z"] = round(coords[i + 2], 4)
                pt["index"] = i // stride
                vertices.append(pt)
        except Exception:
            # Fallback : itérer les sommets via Vertex
            try:
                for v in ent:
                    pt_coords = v.Coordinates
                    vertices.append({
                        "x": round(pt_coords[0], 4),
                        "y": round(pt_coords[1], 4),
                        "index": len(vertices),
                    })
            except Exception:
                pass

    # ── Polyligne 3D (AcDb3dPolyline) ─────────────────────────────────────
    elif "3dPolyline" in obj_name:
        try:
            coords = ent.Coordinates
            for i in range(0, len(coords), 3):
                vertices.append({
                    "x": round(coords[i], 4),
                    "y": round(coords[i + 1], 4),
                    "z": round(coords[i + 2], 4),
                    "index": i // 3,
                })
        except Exception:
            pass

    # ── Ligne simple (AcDbLine) ───────────────────────────────────────────
    elif obj_name == "AcDbLine":
        try:
            sp = ent.StartPoint
            ep = ent.EndPoint
            vertices = [
                {"x": round(sp[0], 4), "y": round(sp[1], 4), "z": round(sp[2], 4), "index": 0},
                {"x": round(ep[0], 4), "y": round(ep[1], 4), "z": round(ep[2], 4), "index": 1},
            ]
        except Exception:
            pass

    # ── Cercle (AcDbCircle) ───────────────────────────────────────────────
    elif obj_name == "AcDbCircle":
        try:
            c = ent.Center
            r = ent.Radius
            vertices = [{"x": round(c[0], 4), "y": round(c[1], 4), "z": round(c[2], 4),
                         "type": "center", "radius": round(r, 4)}]
        except Exception:
            pass

    # ── Arc (AcDbArc) ─────────────────────────────────────────────────────
    elif obj_name == "AcDbArc":
        try:
            c = ent.Center
            r = ent.Radius
            start_a = math.degrees(ent.StartAngle)
            end_a = math.degrees(ent.EndAngle)
            sp = ent.StartPoint
            ep = ent.EndPoint
            vertices = [
                {"x": round(sp[0], 4), "y": round(sp[1], 4), "type": "start", "angle": round(start_a, 2)},
                {"x": round(ep[0], 4), "y": round(ep[1], 4), "type": "end",   "angle": round(end_a, 2)},
            ]
        except Exception:
            pass

    # ── Spline (AcDbSpline) ───────────────────────────────────────────────
    elif obj_name == "AcDbSpline":
        try:
            cps = ent.ControlPoints
            for i in range(0, len(cps), 3):
                vertices.append({
                    "x": round(cps[i], 4),
                    "y": round(cps[i + 1], 4),
                    "z": round(cps[i + 2], 4),
                    "index": i // 3,
                    "type": "control_point",
                })
        except Exception:
            pass

    # ── Point (AcDbPoint) ─────────────────────────────────────────────────
    elif obj_name == "AcDbPoint":
        try:
            c = ent.Coordinates
            vertices = [{"x": round(c[0], 4), "y": round(c[1], 4), "z": round(c[2], 4)}]
        except Exception:
            pass

    return vertices


class SelectionTools:
    """Outils pour lire et analyser la sélection active dans AutoCAD."""

    def __init__(self, conn):
        self.conn = conn

    # ------------------------------------------------------------------
    # Lecture de la sélection
    # ------------------------------------------------------------------

    def get_selected_entities(self) -> dict:
        """
        Lit la sélection active dans AutoCAD (objet SelectionSet « MCPSEL »).
        Utilise (ssget "I") pour récupérer la sélection implicite (objets en surbrillance).

        Retourne la liste des entités sélectionnées avec leurs informations de base.
        """
        if self.conn.is_headless:
            return {"selected": [], "count": 0, "mode": "headless"}

        entities = self._read_selection()
        return {
            "count": len(entities),
            "selected": entities,
            "tip": (
                "Sélectionnez des entités dans AutoCAD avant d'appeler cet outil. "
                "Utilisez extract_selection_vertices pour récupérer les coordonnées."
            ) if not entities else None,
        }

    def extract_selection_vertices(self, entity_types: list[str] | None = None) -> dict:
        """
        Extrait les coordonnées des sommets de toutes les entités sélectionnées.
        Fonctionne sur : polylignes 2D/3D, lignes, cercles, arcs, splines, points.

        Args:
            entity_types: Filtrer par type (ex: ['AcDbPolyline', 'AcDb2dPolyline']).
                          Si None, traite tous les types.
        """
        if self.conn.is_headless:
            return {"entities": [], "total_vertices": 0, "mode": "headless"}

        entities = self._read_selection()
        if not entities:
            return {
                "entities": [],
                "total_vertices": 0,
                "message": "Aucune entité sélectionnée. Sélectionnez d'abord des objets dans AutoCAD.",
            }

        results = []
        total_verts = 0

        for ent_info in entities:
            ent_type = ent_info.get("type", "")
            if entity_types and ent_type not in entity_types:
                continue

            handle = ent_info.get("handle")
            ent = self._get_entity_by_handle(handle)
            if ent is None:
                continue

            verts = _extract_vertices(ent)
            total_verts += len(verts)
            results.append({
                "handle": handle,
                "type": ent_type,
                "layer": ent_info.get("layer"),
                "vertex_count": len(verts),
                "vertices": verts,
            })

        return {
            "entity_count": len(results),
            "total_vertices": total_verts,
            "entities": results,
        }

    def get_selection_stats(self) -> dict:
        """
        Retourne des statistiques sur la sélection active :
        nombre d'entités, types présents, calques impliqués, emprise globale.
        """
        if self.conn.is_headless:
            return {"count": 0, "mode": "headless"}

        entities = self._read_selection()
        if not entities:
            return {"count": 0, "message": "Aucune entité sélectionnée."}

        types: dict[str, int] = {}
        layers: dict[str, int] = {}
        all_x, all_y = [], []

        for e in entities:
            t = e.get("type", "inconnu")
            types[t] = types.get(t, 0) + 1
            l = e.get("layer", "inconnu")
            layers[l] = layers.get(l, 0) + 1
            bb = e.get("bbox")
            if bb:
                all_x += [bb["min"][0], bb["max"][0]]
                all_y += [bb["min"][1], bb["max"][1]]

        result: dict = {
            "count": len(entities),
            "entity_types": types,
            "layers": layers,
        }
        if all_x:
            result["global_bbox"] = {
                "min": [round(min(all_x), 4), round(min(all_y), 4)],
                "max": [round(max(all_x), 4), round(max(all_y), 4)],
                "width": round(max(all_x) - min(all_x), 4),
                "height": round(max(all_y) - min(all_y), 4),
            }
        return result

    def move_selection_to_layer(self, layer_name: str) -> dict:
        """Déplace toutes les entités sélectionnées vers le calque spécifié."""
        if self.conn.is_headless:
            return {"moved": 0, "mode": "headless"}

        entities = self._read_selection()
        if not entities:
            return {"moved": 0, "message": "Aucune entité sélectionnée."}

        moved = 0
        errors = []
        for e in entities:
            ent = self._get_entity_by_handle(e["handle"])
            if ent:
                try:
                    ent.Layer = layer_name
                    moved += 1
                except Exception as ex:
                    errors.append({"handle": e["handle"], "error": str(ex)})

        return {"moved": moved, "target_layer": layer_name, "errors": errors}

    def get_selection_area(self) -> dict:
        """
        Calcule la surface totale des entités fermées sélectionnées
        (polylignes fermées, cercles, hachures).
        """
        if self.conn.is_headless:
            return {"total_area": 0, "mode": "headless"}

        entities = self._read_selection()
        if not entities:
            return {"total_area": 0, "message": "Aucune entité sélectionnée."}

        areas = []
        for e in entities:
            ent = self._get_entity_by_handle(e["handle"])
            if ent is None:
                continue
            try:
                area = ent.Area
                areas.append({"handle": e["handle"], "type": e.get("type"), "area": round(area, 4)})
            except Exception:
                pass  # L'entité n'a pas de surface (ligne, point…)

        total = sum(a["area"] for a in areas)
        return {
            "total_area": round(total, 4),
            "entity_count": len(areas),
            "details": areas,
        }

    # ------------------------------------------------------------------
    # Méthodes internes
    # ------------------------------------------------------------------

    def _read_selection(self) -> list[dict]:
        """
        Lit la sélection implicite AutoCAD via (ssget "I").
        Retourne une liste de dicts avec les infos de base de chaque entité.
        """
        entities = []

        # Méthode 1 : (ssget "I") — sélection implicite (objets surlignés)
        try:
            lisp = """
(let* ((ss (ssget "I"))
       (n  (if ss (sslength ss) 0))
       (res (list)))
  (repeat n
    (let* ((ent  (ssname ss (- n 1)))
           (data (entget ent))
           (typ  (cdr (assoc 0 data)))
           (lay  (cdr (assoc 8 data)))
           (hdl  (cdr (assoc 5 data))))
      (setq res (cons (list hdl typ lay) res))
      (setq n (- n 1))))
  res)
"""
            raw = self.conn.send_lisp(lisp.strip())
            if raw and isinstance(raw, (list, tuple)):
                for item in raw:
                    if isinstance(item, (list, tuple)) and len(item) >= 2:
                        entities.append({
                            "handle": str(item[0]) if item[0] else None,
                            "type": str(item[1]) if item[1] else None,
                            "layer": str(item[2]) if len(item) > 2 and item[2] else None,
                        })
                if entities:
                    return entities
        except Exception:
            pass

        # Méthode 2 : ActiveSelectionSet via COM
        try:
            ss = self.conn.doc.ActiveSelectionSet
            if ss and ss.Count > 0:
                for i in range(ss.Count):
                    try:
                        ent = ss.Item(i)
                        entities.append(_entity_info(ent))
                    except Exception:
                        continue
        except Exception:
            pass

        # Méthode 3 : SelectionSets nommés
        if not entities:
            try:
                for ss in self.conn.doc.SelectionSets:
                    if ss.Count > 0:
                        for i in range(ss.Count):
                            try:
                                ent = ss.Item(i)
                                entities.append(_entity_info(ent))
                            except Exception:
                                continue
                        break
            except Exception:
                pass

        return entities

    def _get_entity_by_handle(self, handle: str) -> Any | None:
        """Récupère une entité COM par son handle hexadécimal."""
        if not handle:
            return None
        try:
            model = self.conn.model
            for i in range(model.Count):
                try:
                    ent = model.Item(i)
                    if ent.Handle == handle:
                        return ent
                except Exception:
                    continue
        except Exception:
            pass
        return None
