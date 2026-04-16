"""
Transformations de coordonnées et géoréférencement.
Utilise pyproj pour les projections cartographiques.
"""
from __future__ import annotations

import math
from typing import Any

import structlog

log = structlog.get_logger(__name__)

# CRS courants disponibles sans saisie EPSG
CRS_ALIASES = {
    "wgs84": "EPSG:4326",
    "lambert93": "EPSG:2154",
    "rgf93": "EPSG:2154",
    "cc42": "EPSG:3942",
    "cc43": "EPSG:3943",
    "cc44": "EPSG:3944",
    "cc45": "EPSG:3945",
    "cc46": "EPSG:3946",
    "cc47": "EPSG:3947",
    "cc48": "EPSG:3948",
    "cc49": "EPSG:3949",
    "cc50": "EPSG:3950",
    "lambert2e": "EPSG:27572",
    "ntf": "EPSG:27572",
    "utm31n": "EPSG:32631",
    "utm32n": "EPSG:32632",
    "web_mercator": "EPSG:3857",
    "mercator": "EPSG:3857",
    "nad83": "EPSG:4269",
    "nad27": "EPSG:4267",
}


def _resolve_crs(crs: str) -> str:
    """Résout un alias ou retourne le CRS tel quel."""
    return CRS_ALIASES.get(crs.lower().replace(" ", "_"), crs)


class CoordinateTools:
    """Outils de transformation de coordonnées."""

    def transform_point(
        self,
        x: float,
        y: float,
        z: float = 0.0,
        from_crs: str = "EPSG:4326",
        to_crs: str = "EPSG:2154",
    ) -> dict:
        """Transforme un point d'un système de référence à un autre."""
        from pyproj import Transformer

        from_crs = _resolve_crs(from_crs)
        to_crs = _resolve_crs(to_crs)

        try:
            transformer = Transformer.from_crs(from_crs, to_crs, always_xy=True)
            tx, ty, tz = transformer.transform(x, y, z)
            return {
                "input": {"x": x, "y": y, "z": z, "crs": from_crs},
                "output": {"x": tx, "y": ty, "z": tz, "crs": to_crs},
                "success": True,
            }
        except Exception as e:
            raise RuntimeError(f"Erreur transformation : {e}") from e

    def transform_points(
        self,
        points: list[list[float]],
        from_crs: str = "EPSG:4326",
        to_crs: str = "EPSG:2154",
    ) -> dict:
        """Transforme une liste de points."""
        from pyproj import Transformer

        from_crs = _resolve_crs(from_crs)
        to_crs = _resolve_crs(to_crs)

        try:
            transformer = Transformer.from_crs(from_crs, to_crs, always_xy=True)
            xs = [p[0] for p in points]
            ys = [p[1] for p in points]
            zs = [p[2] if len(p) > 2 else 0.0 for p in points]
            txs, tys, tzs = transformer.transform(xs, ys, zs)
            transformed = [[txs[i], tys[i], tzs[i]] for i in range(len(xs))]
            return {
                "from_crs": from_crs,
                "to_crs": to_crs,
                "count": len(points),
                "points": transformed,
            }
        except Exception as e:
            raise RuntimeError(f"Erreur transformation : {e}") from e

    def dd_to_dms(self, degrees: float, is_latitude: bool = True) -> dict:
        """Convertit des degrés décimaux en Degrés Minutes Secondes."""
        direction = ""
        if is_latitude:
            direction = "N" if degrees >= 0 else "S"
        else:
            direction = "E" if degrees >= 0 else "W"

        abs_deg = abs(degrees)
        d = int(abs_deg)
        m = int((abs_deg - d) * 60)
        s = (abs_deg - d - m / 60) * 3600

        return {
            "decimal": degrees,
            "degrees": d,
            "minutes": m,
            "seconds": round(s, 4),
            "direction": direction,
            "formatted": f"{d}°{m}'{s:.4f}\"{direction}",
        }

    def dms_to_dd(
        self, degrees: int, minutes: int, seconds: float, direction: str = "N"
    ) -> dict:
        """Convertit des DMS en degrés décimaux."""
        dd = degrees + minutes / 60 + seconds / 3600
        if direction.upper() in ("S", "W"):
            dd = -dd
        return {"dms": f"{degrees}°{minutes}'{seconds}\"{direction}", "decimal": dd}

    def calculate_distance(
        self,
        x1: float, y1: float,
        x2: float, y2: float,
        crs: str = "EPSG:2154",
        geodesic: bool = False,
    ) -> dict:
        """Calcule la distance entre deux points."""
        crs = _resolve_crs(crs)

        if geodesic:
            from pyproj import Geod
            geod = Geod(ellps="WGS84")
            az12, az21, dist = geod.inv(x1, y1, x2, y2)
            return {
                "distance_m": dist,
                "distance_km": dist / 1000,
                "azimuth_12": az12,
                "azimuth_21": az21,
                "method": "geodesic",
            }
        else:
            dist = math.sqrt((x2 - x1) ** 2 + (y2 - y1) ** 2)
            azimuth = math.degrees(math.atan2(x2 - x1, y2 - y1)) % 360
            return {
                "distance_m": dist,
                "distance_km": dist / 1000,
                "azimuth": azimuth,
                "method": "euclidean",
                "crs": crs,
            }

    def calculate_area(
        self,
        points: list[list[float]],
        crs: str = "EPSG:2154",
    ) -> dict:
        """Calcule l'aire d'un polygone (formule de Shoelace)."""
        n = len(points)
        if n < 3:
            raise ValueError("Un polygone nécessite au moins 3 points")

        area = 0.0
        for i in range(n):
            j = (i + 1) % n
            area += points[i][0] * points[j][1]
            area -= points[j][0] * points[i][1]
        area = abs(area) / 2.0

        return {
            "area_m2": area,
            "area_ha": area / 10000,
            "area_km2": area / 1_000_000,
            "perimeter_points": n,
            "crs": _resolve_crs(crs),
        }

    def bbox(
        self,
        points: list[list[float]],
        crs: str = "EPSG:2154",
    ) -> dict:
        """Calcule la boîte englobante d'un ensemble de points."""
        xs = [p[0] for p in points]
        ys = [p[1] for p in points]
        return {
            "min_x": min(xs), "max_x": max(xs),
            "min_y": min(ys), "max_y": max(ys),
            "center_x": (min(xs) + max(xs)) / 2,
            "center_y": (min(ys) + max(ys)) / 2,
            "width": max(xs) - min(xs),
            "height": max(ys) - min(ys),
            "crs": _resolve_crs(crs),
        }

    def get_crs_info(self, crs: str) -> dict:
        """Retourne les informations sur un système de référence."""
        from pyproj import CRS

        crs_str = _resolve_crs(crs)
        try:
            c = CRS(crs_str)
            return {
                "input": crs,
                "epsg": crs_str,
                "name": c.name,
                "type": c.type_name,
                "units": str(c.axis_info[0].unit_name) if c.axis_info else "unknown",
                "is_geographic": c.is_geographic,
                "is_projected": c.is_projected,
                "datum": c.datum.name if c.datum else None,
                "ellipsoid": c.ellipsoid.name if c.ellipsoid else None,
            }
        except Exception as e:
            raise RuntimeError(f"CRS inconnu '{crs}' : {e}") from e

    def list_common_crs(self) -> list[dict]:
        """Liste les CRS courants disponibles."""
        return [
            {"alias": k, "epsg": v}
            for k, v in CRS_ALIASES.items()
        ]

    def transform_to_multiple_crs(
        self,
        x: float,
        y: float,
        source_crs: str = "EPSG:2154",
        target_systems: list[str] | None = None,
    ) -> dict:
        """
        Convertit un point vers plusieurs systèmes de coordonnées en une seule opération.
        Utilise pyproj pour toutes les transformations.

        Args:
            x, y: Coordonnées du point source.
            source_crs: Système de coordonnées source (EPSG ou alias).
                        Exemples : 'EPSG:3944', 'cc44', 'lambert93', 'EPSG:2154'.
            target_systems: Liste de CRS cibles (EPSG ou alias).
                            Si None, utilise les systèmes courants : WGS84, Lambert 93,
                            CC44/49, UTM 31N, Web Mercator.

        Returns:
            Un dict avec les coordonnées transformées dans chaque système cible,
            plus les informations WGS84 (lat/lon) pour géolocalisation.
        """
        from pyproj import Transformer, CRS as ProjCRS

        src = _resolve_crs(source_crs)

        if target_systems is None:
            # Ensemble par défaut : les plus utiles en France
            target_systems = [
                "EPSG:4326",   # WGS84 géographique (lat/lon GPS)
                "EPSG:2154",   # Lambert 93 — national
                "EPSG:3942", "EPSG:3943", "EPSG:3944", "EPSG:3945",
                "EPSG:3946", "EPSG:3947", "EPSG:3948", "EPSG:3949", "EPSG:3950",
                "EPSG:32630", "EPSG:32631", "EPSG:32632",  # UTM 30/31/32N
                "EPSG:3857",   # Web Mercator (Google Maps)
            ]

        results = []
        errors = []

        for target in target_systems:
            tgt = _resolve_crs(target)
            if tgt == src:
                results.append({
                    "crs": tgt,
                    "x": round(x, 4),
                    "y": round(y, 4),
                    "note": "source",
                })
                continue
            try:
                transformer = Transformer.from_crs(src, tgt, always_xy=True)
                tx, ty = transformer.transform(x, y)

                # Nom lisible du CRS cible
                try:
                    crs_obj = ProjCRS(tgt)
                    crs_name = crs_obj.name
                    is_geo = crs_obj.is_geographic
                except Exception:
                    crs_name = tgt
                    is_geo = False

                entry: dict = {
                    "crs": tgt,
                    "name": crs_name,
                }
                if is_geo:
                    # Géographique → lon/lat
                    entry["longitude"] = round(tx, 8)
                    entry["latitude"] = round(ty, 8)
                    entry["formatted"] = f"{ty:.6f}°N, {tx:.6f}°E"
                else:
                    entry["x"] = round(tx, 3)
                    entry["y"] = round(ty, 3)

                results.append(entry)
            except Exception as e:
                errors.append({"crs": tgt, "error": str(e)})

        # Extraire WGS84 pour affichage GPS prioritaire
        wgs84 = next((r for r in results if r.get("crs") == "EPSG:4326"), None)

        return {
            "source": {"crs": src, "x": x, "y": y},
            "wgs84": wgs84,
            "transformations": results,
            "errors": errors if errors else None,
            "count": len(results),
        }

    def get_coordinates_in_all_crs(
        self,
        x: float,
        y: float,
        source_crs: str = "EPSG:2154",
        groups: list[str] | None = None,
    ) -> dict:
        """
        Retourne les coordonnées d'un point dans TOUS les systèmes de référence courants,
        regroupés par famille (RGF93, NTF historique, UTM, Géographique).

        Args:
            x, y: Coordonnées du point source.
            source_crs: Système source (EPSG ou alias comme 'cc44', 'lambert93').
            groups: Familles à inclure : 'rgf93', 'ntf', 'utm', 'geographic', 'web'.
                    Si None, retourne tous les groupes.
        """
        from pyproj import Transformer, CRS as ProjCRS

        src = _resolve_crs(source_crs)

        all_systems = {
            "geographic": [
                ("WGS84 (GPS)", "EPSG:4326"),
            ],
            "rgf93": [
                ("Lambert 93",  "EPSG:2154"),
                ("CC42",        "EPSG:3942"),
                ("CC43",        "EPSG:3943"),
                ("CC44",        "EPSG:3944"),
                ("CC45",        "EPSG:3945"),
                ("CC46",        "EPSG:3946"),
                ("CC47",        "EPSG:3947"),
                ("CC48",        "EPSG:3948"),
                ("CC49",        "EPSG:3949"),
                ("CC50",        "EPSG:3950"),
            ],
            "ntf": [
                ("Lambert I",          "EPSG:27571"),
                ("Lambert II",         "EPSG:27572"),
                ("Lambert II étendu",  "EPSG:27572"),
                ("Lambert III",        "EPSG:27573"),
            ],
            "utm": [
                ("UTM 28N", "EPSG:32628"),
                ("UTM 29N", "EPSG:32629"),
                ("UTM 30N", "EPSG:32630"),
                ("UTM 31N", "EPSG:32631"),
                ("UTM 32N", "EPSG:32632"),
                ("UTM 33N", "EPSG:32633"),
            ],
            "web": [
                ("Web Mercator (Google/OSM)", "EPSG:3857"),
            ],
        }

        active_groups = groups or list(all_systems.keys())
        output: dict = {"source": {"crs": src, "x": x, "y": y}, "groups": {}}

        for group_name, systems in all_systems.items():
            if group_name not in active_groups:
                continue
            group_results = []
            for label, epsg in systems:
                tgt = _resolve_crs(epsg)
                if tgt == src:
                    group_results.append({"name": label, "crs": tgt, "x": x, "y": y, "note": "source"})
                    continue
                try:
                    transformer = Transformer.from_crs(src, tgt, always_xy=True)
                    tx, ty = transformer.transform(x, y)
                    try:
                        is_geo = ProjCRS(tgt).is_geographic
                    except Exception:
                        is_geo = False
                    if is_geo:
                        group_results.append({
                            "name": label,
                            "crs": tgt,
                            "longitude": round(tx, 8),
                            "latitude": round(ty, 8),
                            "formatted": f"{ty:.6f}°N, {tx:.6f}°E",
                        })
                    else:
                        group_results.append({
                            "name": label,
                            "crs": tgt,
                            "x": round(tx, 3),
                            "y": round(ty, 3),
                        })
                except Exception as e:
                    group_results.append({"name": label, "crs": tgt, "error": str(e)})
            output["groups"][group_name] = group_results

        return output
