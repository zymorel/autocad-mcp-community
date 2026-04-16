"""
Import / Export de Shapefiles (SHP) et autres formats SIG.
Utilise ezdxf pour l'écriture DXF et shapely/pyproj pour la géométrie.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import structlog

log = structlog.get_logger(__name__)


class ShapefileTools:
    """Import/Export Shapefile <-> AutoCAD."""

    def __init__(self, conn, config: dict):
        self.conn = conn
        self.gis_config = config.get("gis", {})

    def import_shapefile(
        self,
        shp_path: str,
        layer_name: str | None = None,
        from_crs: str | None = None,
        to_crs: str = "EPSG:2154",
        color: int = 3,
        simplify_tolerance: float = 0.0,
    ) -> dict:
        """
        Importe un shapefile dans AutoCAD.
        Supporte les types : Point, LineString, Polygon, MultiPolygon.
        """
        try:
            import fiona
            HAS_FIONA = True
        except ImportError:
            HAS_FIONA = False

        try:
            import geopandas as gpd
            HAS_GPD = True
        except ImportError:
            HAS_GPD = False

        shp = Path(shp_path)
        if not shp.exists():
            raise FileNotFoundError(f"Shapefile introuvable : {shp_path}")

        if HAS_GPD:
            return self._import_with_geopandas(
                shp, layer_name, from_crs, to_crs, color, simplify_tolerance
            )
        else:
            return self._import_geojson_fallback(
                shp, layer_name, to_crs, color
            )

    def _import_with_geopandas(
        self, shp: Path, layer_name, from_crs, to_crs, color, simplify_tolerance
    ) -> dict:
        import geopandas as gpd
        from .coordinates import _resolve_crs, CoordinateTools

        gdf = gpd.read_file(shp)
        layer = layer_name or shp.stem

        # Reprojection
        target_crs = _resolve_crs(to_crs)
        if from_crs:
            gdf = gdf.set_crs(_resolve_crs(from_crs), allow_override=True)
        if gdf.crs and str(gdf.crs) != target_crs:
            gdf = gdf.to_crs(target_crs)

        if simplify_tolerance > 0:
            gdf.geometry = gdf.geometry.simplify(simplify_tolerance)

        geom_type = gdf.geometry.geom_type.iloc[0] if len(gdf) > 0 else "Unknown"
        count = self._draw_geodataframe(gdf, layer, color)

        return {
            "source": str(shp),
            "layer": layer,
            "count": count,
            "geom_type": geom_type,
            "crs": target_crs,
            "features": len(gdf),
        }

    def _draw_geodataframe(self, gdf, layer: str, color: int) -> int:
        """Dessine un GeoDataFrame dans AutoCAD."""
        from ..autocad.drawing import DrawingTools
        from ..autocad.layers import LayerTools

        drawing = DrawingTools(self.conn)
        layers = LayerTools(self.conn, {"layers": {"standards": {}}})
        layers.create_layer(layer, color=color)

        count = 0
        for _, row in gdf.iterrows():
            geom = row.geometry
            if geom is None or geom.is_empty:
                continue
            try:
                self._draw_geometry(geom, layer, drawing)
                count += 1
            except Exception as e:
                log.warning("Géométrie ignorée", error=str(e))
        return count

    def _draw_geometry(self, geom, layer: str, drawing):
        """Dessine une géométrie shapely dans AutoCAD."""
        from shapely.geometry import (
            Point, LineString, Polygon,
            MultiPoint, MultiLineString, MultiPolygon
        )

        if geom.geom_type == "Point":
            drawing.draw_point(geom.x, geom.y, layer=layer)
        elif geom.geom_type == "LineString":
            pts = list(geom.coords)
            drawing.draw_polyline(pts, layer=layer)
        elif geom.geom_type == "Polygon":
            pts = list(geom.exterior.coords)
            drawing.draw_polyline(pts, closed=True, layer=layer)
        elif geom.geom_type in ("MultiPoint", "MultiLineString", "MultiPolygon"):
            for g in geom.geoms:
                self._draw_geometry(g, layer, drawing)

    def _import_geojson_fallback(self, shp: Path, layer_name, to_crs, color) -> dict:
        """Fallback minimal : importe un GeoJSON converti."""
        return {
            "error": "geopandas non installé",
            "hint": "pip install geopandas fiona",
            "file": str(shp),
        }

    def export_to_dxf(
        self,
        output_path: str,
        layer_filter: str | None = None,
        include_attributes: bool = True,
    ) -> dict:
        """Exporte le dessin ou une sélection en DXF."""
        if self.conn.is_headless:
            if hasattr(self.conn, "_ezdxf_doc") and self.conn._ezdxf_doc:
                self.conn._ezdxf_doc.saveas(output_path)
                return {"exported": output_path, "mode": "headless"}
            return {"error": "Aucun document headless ouvert"}

        try:
            self.conn.doc.SaveAs(output_path, 12)  # 12 = acR2010
            return {"exported": output_path, "format": "DXF R2010"}
        except Exception as e:
            raise RuntimeError(f"Erreur export DXF : {e}") from e

    def export_to_geojson(
        self,
        output_path: str,
        layer_filter: str | None = None,
        crs: str = "EPSG:2154",
        to_crs: str = "EPSG:4326",
    ) -> dict:
        """Exporte les entités du dessin en GeoJSON."""
        from .coordinates import CoordinateTools

        coord = CoordinateTools()
        features = []
        model = self.conn.model if not self.conn.is_headless else None

        if model:
            for i in range(model.Count):
                try:
                    ent = model.Item(i)
                    if layer_filter and ent.Layer != layer_filter:
                        continue
                    feature = self._entity_to_geojson(ent, coord, crs, to_crs)
                    if feature:
                        features.append(feature)
                except Exception:
                    continue

        geojson = {
            "type": "FeatureCollection",
            "crs": {
                "type": "name",
                "properties": {"name": "urn:ogc:def:crs:OGC:1.3:CRS84"},
            },
            "features": features,
        }

        Path(output_path).write_text(json.dumps(geojson, ensure_ascii=False, indent=2))
        return {
            "exported": output_path,
            "features": len(features),
            "crs": to_crs,
        }

    def _entity_to_geojson(self, ent, coord, from_crs, to_crs) -> dict | None:
        """Convertit une entité AutoCAD en feature GeoJSON."""
        try:
            obj_type = ent.ObjectName
            props = {"layer": ent.Layer, "handle": ent.Handle}

            if obj_type == "AcDbLine":
                sp = list(ent.StartPoint)
                ep = list(ent.EndPoint)
                pts = coord.transform_points([sp[:2], ep[:2]], from_crs, to_crs)["points"]
                geometry = {"type": "LineString", "coordinates": [[p[0], p[1]] for p in pts]}

            elif obj_type == "AcDbPolyline":
                coords = []
                for i in range(ent.NumberOfVertices):
                    vx, vy = ent.GetPoint(i)
                    pt = coord.transform_point(vx, vy, 0, from_crs, to_crs)
                    coords.append([pt["output"]["x"], pt["output"]["y"]])
                if ent.Closed and coords:
                    coords.append(coords[0])
                geometry = {"type": "Polygon" if ent.Closed else "LineString", "coordinates": [coords] if ent.Closed else coords}

            elif obj_type == "AcDbPoint":
                cx, cy, cz = list(ent.Coordinates)
                pt = coord.transform_point(cx, cy, cz, from_crs, to_crs)
                geometry = {"type": "Point", "coordinates": [pt["output"]["x"], pt["output"]["y"]]}

            elif obj_type == "AcDbCircle":
                cx, cy, cz = list(ent.Center)
                pt = coord.transform_point(cx, cy, 0, from_crs, to_crs)
                geometry = {"type": "Point", "coordinates": [pt["output"]["x"], pt["output"]["y"]]}
                props["radius"] = ent.Radius

            else:
                return None

            return {"type": "Feature", "geometry": geometry, "properties": props}
        except Exception:
            return None

    def import_geojson(
        self,
        geojson_path: str,
        layer_name: str | None = None,
        from_crs: str = "EPSG:4326",
        to_crs: str = "EPSG:2154",
        color: int = 3,
    ) -> dict:
        """Importe un fichier GeoJSON dans AutoCAD."""
        from .coordinates import CoordinateTools
        from ..autocad.drawing import DrawingTools
        from ..autocad.layers import LayerTools

        geojson_data = json.loads(Path(geojson_path).read_text(encoding="utf-8"))
        coord = CoordinateTools()
        drawing = DrawingTools(self.conn)
        layers = LayerTools(self.conn, {"layers": {"standards": {}}})

        layer = layer_name or Path(geojson_path).stem
        layers.create_layer(layer, color=color)

        count = 0
        features = geojson_data.get("features", [])
        for feature in features:
            geom = feature.get("geometry", {})
            if not geom:
                continue
            try:
                self._import_geojson_geometry(geom, layer, drawing, coord, from_crs, to_crs)
                count += 1
            except Exception as e:
                log.warning("Feature GeoJSON ignorée", error=str(e))

        return {
            "source": geojson_path,
            "layer": layer,
            "imported": count,
            "total": len(features),
        }

    def _import_geojson_geometry(self, geom: dict, layer: str, drawing, coord, from_crs, to_crs):
        gtype = geom.get("type")
        coords = geom.get("coordinates", [])

        if gtype == "Point":
            pt = coord.transform_point(coords[0], coords[1], 0, from_crs, to_crs)
            drawing.draw_point(pt["output"]["x"], pt["output"]["y"], layer=layer)

        elif gtype == "LineString":
            transformed = coord.transform_points(
                [[c[0], c[1]] for c in coords], from_crs, to_crs
            )["points"]
            drawing.draw_polyline([[p[0], p[1]] for p in transformed], layer=layer)

        elif gtype == "Polygon":
            for ring in coords:
                transformed = coord.transform_points(
                    [[c[0], c[1]] for c in ring], from_crs, to_crs
                )["points"]
                drawing.draw_polyline([[p[0], p[1]] for p in transformed], closed=True, layer=layer)

        elif gtype in ("MultiPoint", "MultiLineString", "MultiPolygon"):
            sub_type = gtype.replace("Multi", "")
            for part in coords:
                sub_geom = {"type": sub_type, "coordinates": part}
                self._import_geojson_geometry(sub_geom, layer, drawing, coord, from_crs, to_crs)
