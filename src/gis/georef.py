"""
Géoréférencement dans AutoCAD / Civil 3D / Map 3D.
Gestion du système de coordonnées du dessin (GEOGRAPHICMARKER, MAPCSASSIGN, etc.)
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import structlog

log = structlog.get_logger(__name__)


class GeoreferencingTools:
    """Outils de géoréférencement pour AutoCAD/Civil 3D/Map 3D."""

    def __init__(self, conn, config: dict):
        self.conn = conn
        self.gis_config = config.get("gis", {})

    # ------------------------------------------------------------------
    # Système de coordonnées du dessin
    # ------------------------------------------------------------------

    def assign_coordinate_system(
        self,
        crs: str = "EPSG:2154",
        method: str = "auto",
    ) -> dict:
        """
        Assigne un système de coordonnées au dessin.
        Méthodes : 'map3d' (MAPCSASSIGN), 'civil3d' (via l'API C3D), 'geovariable' (variable DWGCODEPAGE).
        """
        from .coordinates import _resolve_crs

        epsg = _resolve_crs(crs)

        if self.conn.is_headless:
            return {"assigned": epsg, "mode": "headless"}

        if method == "map3d" or (method == "auto" and self.conn.is_connected):
            return self._assign_map3d(epsg)
        elif method == "civil3d" and self.conn.is_civil3d:
            return self._assign_civil3d(epsg)
        else:
            return self._assign_generic(epsg)

    def _assign_map3d(self, epsg: str) -> dict:
        """Assigne via la commande Map 3D MAPCSASSIGN."""
        # Convertir EPSG en nom Autodesk si possible
        autodesk_name = self._epsg_to_autodesk(epsg)
        if autodesk_name:
            self.conn.send_command(f"MAPCSASSIGN {autodesk_name}")
        else:
            # Fallback via SetVariable
            self.conn.doc.SetVariable("INSUNITS", 6)  # 6 = metres
        return {"assigned": epsg, "autodesk_name": autodesk_name, "method": "map3d"}

    def _assign_civil3d(self, epsg: str) -> dict:
        """Assigne via l'API Civil 3D."""
        try:
            civil_doc = self.conn.app.ActiveDocument
            drawing = civil_doc.Drawing
            settings = drawing.Settings
            settings.DrawingSettings.UnitZoneSettings.SetZoneByEPSGCode(
                int(epsg.split(":")[-1])
            )
            return {"assigned": epsg, "method": "civil3d_api"}
        except Exception as e:
            log.warning("Civil 3D API échouée, fallback Map3D", error=str(e))
            return self._assign_map3d(epsg)

    def _assign_generic(self, epsg: str) -> dict:
        """Assigne via variable système."""
        try:
            self.conn.doc.SetVariable("INSUNITS", 6)
            return {"assigned": epsg, "method": "variable", "note": "Unités mètres définies"}
        except Exception as e:
            return {"assigned": epsg, "error": str(e)}

    def _epsg_to_autodesk(self, epsg: str) -> str | None:
        """Convertit un code EPSG en nom de projection Autodesk."""
        mapping = {
            "EPSG:2154": "RGF93.Lambert-93",
            "EPSG:3942": "RGF93-CC.CC42",
            "EPSG:3943": "RGF93-CC.CC43",
            "EPSG:3944": "RGF93-CC.CC44",
            "EPSG:3945": "RGF93-CC.CC45",
            "EPSG:3946": "RGF93-CC.CC46",
            "EPSG:3947": "RGF93-CC.CC47",
            "EPSG:3948": "RGF93-CC.CC48",
            "EPSG:3949": "RGF93-CC.CC49",
            "EPSG:3950": "RGF93-CC.CC50",
            "EPSG:27572": "NTF/Lambert2E",
            "EPSG:32631": "UTM-31N",
            "EPSG:32632": "UTM-32N",
            "EPSG:4326": "LL84",
            "EPSG:3857": "EPSG3857",
        }
        return mapping.get(epsg)

    def _read_assigned_crs(self) -> str | None:
        """
        Lit le CRS assigné au dessin via plusieurs méthodes (COM, variables, LISP).
        Retourne le nom du CRS ou None si non assigné / illisible.
        """
        # ── Méthode 1 : variable système Map 3D MAPCRSNAME ─────────────────
        for varname in ("MAPCRSNAME", "MAPCRS", "MAPCOORDINATESYSTEM"):
            try:
                val = self.conn.doc.GetVariable(varname)
                if val and str(val).strip() not in ("", "nil", "None"):
                    return str(val).strip()
            except Exception:
                pass

        # ── Méthode 2 : API Civil 3D DrawingSettings ──────────────────────
        try:
            civil_doc = self.conn.app.ActiveDocument
            settings = civil_doc.Drawing.Settings
            zone = settings.DrawingSettings.UnitZoneSettings
            crs = zone.ZoneName
            if crs and str(crs).strip() not in ("", "nil", "None"):
                return str(crs).strip()
        except Exception:
            pass

        # ── Méthode 3 : SendCommand + LISP natif Map 3D ────────────────────
        # Note : (mapcsname) n'existe pas — on utilise (mapcsgetcurrent) ou (getvar)
        for expr in (
            '(getvar "MAPCRSNAME")',
            "(mapcsgetcurrent)",
            "(mapget (vla-get-activedocument (vlax-get-acad-object)) \"COORDINATESYSTEM\")",
        ):
            try:
                val = self.conn.send_lisp(expr)
                if val and str(val).strip() not in ("", "nil", "None"):
                    return str(val).strip()
            except Exception:
                pass

        return None

    def get_drawing_coordinate_system(self) -> dict:
        """
        Retourne le système de coordonnées du dessin.
        Si aucun CRS n'est formellement assigné dans Map 3D, effectue automatiquement
        une détection par analyse des coordonnées (EXTMIN/EXTMAX).
        """
        if self.conn.is_headless:
            return {"crs": "unknown", "mode": "headless"}

        # ── 1. CRS assigné dans Map 3D ? ──────────────────────────────────
        crs = self._read_assigned_crs()
        if crs:
            return {"crs_name": crs, "crs_assigned": True, "source": "map3d"}

        # ── 2. Fallback : détection automatique par coordonnées ────────────
        detection = self.detect_coordinate_system()
        if detection.get("georeferenced"):
            return detection

        # ── 3. Aucune détection possible ───────────────────────────────────
        try:
            units = self.conn.doc.GetVariable("INSUNITS")
        except Exception:
            units = None
        return {
            "crs_assigned": False,
            "georeferenced": False,
            "insunits": units,
            "message": "Aucun système de coordonnées détecté. Le dessin n'est peut-être pas géoréférencé.",
        }

    # Table de référence CRS — générée depuis crs_reference.csv
    # (nom, epsg, x_false, y_false, x_min, x_max, y_min, y_max, autodesk_name, datum, remarks)
    _CRS_TABLE = [
        # ── France métropolitaine — RGF93 ──────────────────────────────────
        ("RGF93 / Lambert 93",        2154, 700_000,    6_600_000,       0, 1_300_000, 6_000_000, 7_200_000, "RGF93.Lambert-93",  "RGF93", "Projection nationale recommandée"),
        ("RGF93 / CC42",              3942, 1_700_000,  1_200_000, 1_200_000, 2_200_000, 1_000_000, 1_400_000, "RGF93-CC.CC42",   "RGF93", "Extrême sud + Corse"),
        ("RGF93 / CC43",              3943, 1_700_000,  2_200_000, 1_200_000, 2_200_000, 2_000_000, 2_400_000, "RGF93-CC.CC43",   "RGF93", "Sud"),
        ("RGF93 / CC44",              3944, 1_700_000,  3_200_000, 1_200_000, 2_200_000, 3_000_000, 3_400_000, "RGF93-CC.CC44",   "RGF93", "Sud-Centre"),
        ("RGF93 / CC45",              3945, 1_700_000,  4_200_000, 1_200_000, 2_200_000, 4_000_000, 4_400_000, "RGF93-CC.CC45",   "RGF93", "Centre-Sud"),
        ("RGF93 / CC46",              3946, 1_700_000,  5_200_000, 1_200_000, 2_200_000, 5_000_000, 5_400_000, "RGF93-CC.CC46",   "RGF93", "Centre"),
        ("RGF93 / CC47",              3947, 1_700_000,  6_200_000, 1_200_000, 2_200_000, 6_000_000, 6_400_000, "RGF93-CC.CC47",   "RGF93", "Centre-Nord"),
        ("RGF93 / CC48",              3948, 1_700_000,  7_200_000, 1_200_000, 2_200_000, 7_000_000, 7_400_000, "RGF93-CC.CC48",   "RGF93", "Nord-Centre"),
        ("RGF93 / CC49",              3949, 1_700_000,  8_200_000, 1_200_000, 2_200_000, 8_000_000, 8_400_000, "RGF93-CC.CC49",   "RGF93", "Nord (très utilisé)"),
        ("RGF93 / CC50",              3950, 1_700_000,  9_200_000, 1_200_000, 2_200_000, 9_000_000, 9_400_000, "RGF93-CC.CC50",   "RGF93", "Extrême Nord"),
        # ── France — NTF historique ────────────────────────────────────────
        ("NTF / Lambert I",           27571,  600_000,    200_000,       0, 1_200_000,  -700_000,   400_000, None,               "NTF",   "Nord France"),
        ("NTF / Lambert II",          27572,  600_000,    200_000,       0, 1_200_000,  -400_000,   700_000, "NTF/Lambert2E",    "NTF",   "Centre France (legacy)"),
        ("NTF / Lambert II étendu",   27572,  600_000,  2_200_000,       0, 1_200_000, 1_600_000, 2_700_000, "NTF/Lambert2E",    "NTF",   "Toute la France (legacy)"),
        ("NTF / Lambert III",         27573,  600_000,    200_000,       0, 1_200_000,  -100_000, 1_000_000, None,               "NTF",   "Sud France"),
        ("NTF / Lambert IV (Corse)",  27564,  234_358,    185_861, -600_000,   600_000,   100_000, 1_200_000, None,               "NTF",   "Corse uniquement"),
        # ── UTM Nord ──────────────────────────────────────────────────────
        ("WGS84 / UTM 28N",           32628,  500_000,          0,  166_000,   834_000, 3_900_000, 9_400_000, None,               "WGS84", "Açores / Afrique O"),
        ("WGS84 / UTM 29N",           32629,  500_000,          0,  166_000,   834_000, 3_900_000, 9_400_000, None,               "WGS84", "Portugal / Espagne O"),
        ("WGS84 / UTM 30N",           32630,  500_000,          0,  166_000,   834_000, 3_900_000, 9_400_000, "UTM-30N",          "WGS84", "Ouest France (Bretagne)"),
        ("WGS84 / UTM 31N",           32631,  500_000,          0,  166_000,   834_000, 3_900_000, 9_400_000, "UTM-31N",          "WGS84", "Centre France (Île-de-France)"),
        ("WGS84 / UTM 32N",           32632,  500_000,          0,  166_000,   834_000, 3_900_000, 9_400_000, "UTM-32N",          "WGS84", "Est France / Allemagne"),
        ("WGS84 / UTM 33N",           32633,  500_000,          0,  166_000,   834_000, 3_900_000, 9_400_000, None,               "WGS84", "Allemagne / Autriche / Italie"),
        ("WGS84 / UTM 34N",           32634,  500_000,          0,  166_000,   834_000, 3_900_000, 9_400_000, None,               "WGS84", "Europe de l'Est / Scandinavie E"),
        ("WGS84 / UTM 35N",           32635,  500_000,          0,  166_000,   834_000, 3_900_000, 9_400_000, None,               "WGS84", "Finlande / pays Baltes"),
        ("WGS84 / UTM 36N",           32636,  500_000,          0,  166_000,   834_000, 3_900_000, 9_400_000, None,               "WGS84", "Scandinavie E / Russie O"),
        ("WGS84 / UTM 37N",           32637,  500_000,          0,  166_000,   834_000, 3_900_000, 9_400_000, None,               "WGS84", "Turquie / Moyen-Orient"),
        # ── UTM Sud ───────────────────────────────────────────────────────
        ("WGS84 / UTM 28S",           32728,  500_000, 10_000_000,  166_000,   834_000,      -100, 9_400_000, None,               "WGS84", "Atlantique S"),
        ("WGS84 / UTM 29S",           32729,  500_000, 10_000_000,  166_000,   834_000,      -100, 9_400_000, None,               "WGS84", "Atlantique S / Afrique O"),
        ("WGS84 / UTM 30S",           32730,  500_000, 10_000_000,  166_000,   834_000,      -100, 9_400_000, None,               "WGS84", "Afrique O"),
        ("WGS84 / UTM 31S",           32731,  500_000, 10_000_000,  166_000,   834_000,      -100, 9_400_000, None,               "WGS84", "Afrique Centrale"),
        ("WGS84 / UTM 32S",           32732,  500_000, 10_000_000,  166_000,   834_000,      -100, 9_400_000, None,               "WGS84", "Afrique Centrale"),
        ("WGS84 / UTM 33S",           32733,  500_000, 10_000_000,  166_000,   834_000,      -100, 9_400_000, None,               "WGS84", "Afrique S"),
        ("WGS84 / UTM 34S",           32734,  500_000, 10_000_000,  166_000,   834_000,      -100, 9_400_000, None,               "WGS84", "Afrique S"),
        ("WGS84 / UTM 35S",           32735,  500_000, 10_000_000,  166_000,   834_000,      -100, 9_400_000, None,               "WGS84", "Afrique S / Madagascar"),
        ("WGS84 / UTM 36S",           32736,  500_000, 10_000_000,  166_000,   834_000,      -100, 9_400_000, None,               "WGS84", "Afrique SE"),
    ]

    def detect_coordinate_system(self) -> dict:
        """
        Détecte le système de coordonnées du dessin par analyse des coordonnées du centre
        de l'étendue (extents) du dessin.

        Logique :
        1. Lit le CRS assigné via Map 3D/Civil 3D (MAPCSNAME).
        2. Lit les extents du dessin et calcule le centre (cx, cy).
        3. Compare (cx, cy) aux plages de la table des CRS français.
        4. Retourne le CRS détecté, l'EPSG, et si le dessin est géoréférencé.
        5. Si coordonnées reconnues mais CRS non assigné → recommande MAPCSASSIGN.
        """
        result: dict = {}

        # ── 1. CRS déjà assigné ? ──────────────────────────────────────────
        assigned_crs = None
        if not self.conn.is_headless:
            assigned_crs = self._read_assigned_crs()

        result["crs_assigned"] = bool(assigned_crs)
        if result["crs_assigned"]:
            result["crs_name"] = assigned_crs

        # ── 2. Lire les coordonnées du dessin ─────────────────────────────
        # Plusieurs méthodes dans l'ordre de fiabilité.
        cx = cy = None
        read_method = None

        if not self.conn.is_headless:
            # Méthode A : EXTMIN / EXTMAX (variables système réelles)
            try:
                mn = self.conn.doc.GetVariable("EXTMIN")
                mx = self.conn.doc.GetVariable("EXTMAX")
                # Valide seulement si non nul (AutoCAD retourne (1e30,1e30) quand vide)
                if mn and mx and abs(mn[0]) < 1e15 and abs(mn[1]) < 1e15:
                    # Rejeter si trop proche de (0,0) — coordonnées locales non sig.
                    mid_x = (mn[0] + mx[0]) / 2
                    mid_y = (mn[1] + mx[1]) / 2
                    if abs(mid_x) > 1000 or abs(mid_y) > 1000:
                        cx, cy = mid_x, mid_y
                        read_method = "EXTMIN/EXTMAX"
            except Exception:
                pass

            # Méthode B : Limits du dessin (si EXTMIN invalide)
            if cx is None:
                try:
                    lim_min = self.conn.doc.Limits[0]
                    lim_max = self.conn.doc.Limits[1]
                    mid_x = (lim_min[0] + lim_max[0]) / 2
                    mid_y = (lim_min[1] + lim_max[1]) / 2
                    if abs(mid_x) > 1000 or abs(mid_y) > 1000:
                        cx, cy = mid_x, mid_y
                        read_method = "Limits"
                except Exception:
                    pass

            # Méthode C : scanner les premières entités du model space
            if cx is None:
                try:
                    model = self.conn.doc.ModelSpace
                    xs, ys = [], []
                    for i in range(min(model.Count, 50)):
                        try:
                            ent = model.Item(i)
                            bb_min, bb_max = ent.GetBoundingBox()
                            if abs(bb_min[0]) > 1000:
                                xs += [bb_min[0], bb_max[0]]
                                ys += [bb_min[1], bb_max[1]]
                        except Exception:
                            continue
                    if xs:
                        cx = (min(xs) + max(xs)) / 2
                        cy = (min(ys) + max(ys)) / 2
                        read_method = "entity_scan"
                except Exception:
                    pass

        if cx is None or cy is None:
            result["detection"] = "impossible"
            result["reason"] = (
                "Impossible de lire les coordonnées du dessin. "
                "Vérifiez qu'il y a des entités dans le model space et faites un ZOOM E avant."
            )
            return result

        result["center"] = {"x": round(cx, 2), "y": round(cy, 2), "method": read_method}

        # ── 3. Comparer aux plages connues ─────────────────────────────────
        matches = []
        for (name, epsg, x_false, y_false, x_min, x_max, y_min, y_max, autodesk, datum, remarks) in self._CRS_TABLE:
            if x_min <= cx <= x_max and y_min <= cy <= y_max:
                matches.append({
                    "name": name,
                    "epsg": epsg,
                    "epsg_code": f"EPSG:{epsg}",
                    "autodesk_name": autodesk,
                    "datum": datum,
                    "remarks": remarks,
                })

        # ── 4. Construire la réponse ───────────────────────────────────────
        if matches:
            best = matches[0]
            result["georeferenced"] = True
            result["detected_crs"] = best["name"]
            result["epsg"] = best["epsg_code"]
            result["autodesk_name"] = best["autodesk_name"]
            if len(matches) > 1:
                result["other_candidates"] = [m["name"] for m in matches[1:]]

            # La détection par coordonnées est suffisante pour confirmer le géoréférencement.
            # La vérification MAPCSASSIGN est indicative seulement (API Map 3D non fiable).
            if result.get("crs_assigned"):
                result["status"] = "ok"
                result["message"] = (
                    f"Dessin géoréférencé et CRS assigné : {best['name']} "
                    f"(EPSG:{best['epsg']})."
                )
            else:
                # CRS non lu via API, mais coordonnées confirmées → géoréférencé de facto
                result["status"] = "georeferenced_coordinates_confirmed"
                autodesk_name = best["autodesk_name"] or f"EPSG:{best['epsg']}"
                result["message"] = (
                    f"Dessin géoréférencé : {best['name']} (EPSG:{best['epsg']}) — "
                    f"détecté par analyse des coordonnées."
                )
                result["mapcsassign_tip"] = (
                    f"Si le CRS n'est pas encore assigné dans Map 3D : "
                    f"tapez MAPCSASSIGN et choisissez « {autodesk_name} »."
                )
        else:
            result["georeferenced"] = False
            result["status"] = "not_georeferenced"
            result["message"] = (
                f"Les coordonnées du centre ({cx:.0f}, {cy:.0f}) "
                "ne correspondent à aucun système de projection français connu. "
                "Le dessin n'est probablement pas géoréférencé ou utilise un CRS non standard."
            )

        return result

    def set_geographic_marker(
        self,
        longitude: float,
        latitude: float,
        north_direction: float = 0.0,
    ) -> dict:
        """
        Définit le marqueur géographique (GEOGRAPHICLOCATION) d'AutoCAD.
        Lie l'origine du dessin aux coordonnées géographiques.
        """
        if self.conn.is_headless:
            return {"longitude": longitude, "latitude": latitude, "mode": "headless"}

        lisp = f"""
        (vl-load-com)
        (let* ((doc (vla-get-activedocument (vlax-get-acad-object)))
               (geo (vla-get-geographiclocation doc)))
          (vla-put-longitude geo {longitude})
          (vla-put-latitude geo {latitude})
          (vla-put-northdirection geo {math_radians(north_direction)})
          "OK")
        """
        try:
            self.conn.send_lisp(lisp.strip())
            return {
                "longitude": longitude,
                "latitude": latitude,
                "north_direction": north_direction,
                "success": True,
            }
        except Exception as e:
            # Fallback : utiliser la commande GEOGRAPHICLOCATION
            return {
                "longitude": longitude,
                "latitude": latitude,
                "success": False,
                "note": "Utiliser la commande GEOGRAPHICLOCATION manuellement",
                "error": str(e),
            }

    def import_points_georeferenced(
        self,
        points: list[dict],
        from_crs: str = "EPSG:4326",
        to_crs: str = "EPSG:2154",
        layer: str = "SIG_POINT",
        draw_points: bool = True,
        draw_labels: bool = True,
        label_field: str = "name",
    ) -> dict:
        """
        Importe des points géoréférencés dans AutoCAD après transformation de coordonnées.

        points = [{"x": lon, "y": lat, "z": alt, "name": "P1", ...}, ...]
        """
        from .coordinates import CoordinateTools

        coord_tools = CoordinateTools()
        raw_pts = [[p.get("x", 0), p.get("y", 0), p.get("z", 0)] for p in points]
        transformed = coord_tools.transform_points(raw_pts, from_crs, to_crs)["points"]

        if self.conn.is_headless:
            return {
                "imported": len(points),
                "from_crs": from_crs,
                "to_crs": to_crs,
                "points": transformed,
                "mode": "headless",
            }

        from ..autocad.drawing import DrawingTools
        from ..autocad.annotation import AnnotationTools
        from ..autocad.layers import LayerTools

        drawing = DrawingTools(self.conn)
        annot = AnnotationTools(self.conn)
        layers = LayerTools(self.conn, {"layers": {"standards": {}}})

        # Créer le calque si nécessaire
        layers.create_layer(layer, color=2)

        inserted = []
        for i, (pt_in, pt_out) in enumerate(zip(points, transformed)):
            tx, ty, tz = pt_out
            if draw_points:
                drawing.draw_point(tx, ty, tz, layer=layer)
            if draw_labels:
                label = str(pt_in.get(label_field, f"P{i+1}"))
                annot.add_text(label, tx + 1, ty + 1, height=1.0, layer=layer)
            inserted.append({"index": i, "x": tx, "y": ty, "z": tz})

        return {
            "imported": len(inserted),
            "from_crs": from_crs,
            "to_crs": to_crs,
            "layer": layer,
            "points": inserted,
        }


def math_radians(degrees: float) -> float:
    import math
    return math.radians(degrees)
