"""
Outils Civil 3D — Parcelles (Parcels / Lotissement).
Création, étiquetage et gestion des parcelles Civil 3D.
"""
from __future__ import annotations

import math
from typing import Any

import structlog

log = structlog.get_logger(__name__)


class ParcelTools:
    """Gestion des parcelles Civil 3D."""

    def __init__(self, conn):
        self.conn = conn

    # ------------------------------------------------------------------
    # Création de lotissement — méthode principale
    # ------------------------------------------------------------------

    def create_lotissement(
        self,
        origin_x: float,
        origin_y: float,
        parcel_width: float = 25.0,
        parcel_depth: float = 30.0,
        nb_parcels: int = 5,
        road_width: float = 6.0,
        orientation: str = "horizontal",
        base_name: str = "L",
        site_name: str = "Lotissement",
        layer: str = "LIMITE",
        label_layer: str = "TEXTE",
    ) -> dict:
        """
        Crée un lotissement complet avec N parcelles rectangulaires contiguës
        et une voie centrale.

        Args:
            origin_x, origin_y: Point de départ du lotissement.
            parcel_width: Largeur de chaque parcelle (m).
            parcel_depth: Profondeur de chaque parcelle (m).
            nb_parcels: Nombre de parcelles.
            road_width: Largeur de la voie centrale (m).
            orientation: 'horizontal' (parcelles côte à côte) ou 'vertical'.
            base_name: Préfixe du nom des parcelles (ex: 'L' → L1, L2...).
            site_name: Nom du site Civil 3D.
            layer: Calque pour les contours.
            label_layer: Calque pour les étiquettes.
        """
        from ..autocad.drawing import DrawingTools
        from ..autocad.annotation import AnnotationTools
        from ..autocad.layers import LayerTools

        drawing = DrawingTools(self.conn)
        annot = AnnotationTools(self.conn)
        layers = LayerTools(self.conn, {"layers": {"standards": {}}})

        # Créer les calques nécessaires
        layers.create_layer(layer, color=1, linetype="Continuous")
        layers.create_layer(label_layer, color=7)

        parcels_created = []
        road_handle = None

        if orientation == "horizontal":
            # Parcelles disposées horizontalement, voie au centre
            mid = nb_parcels // 2

            for i in range(nb_parcels):
                name = f"{base_name}{i + 1}"

                # Position X tenant compte de la voie centrale
                if i < mid:
                    x1 = origin_x + i * parcel_width
                    x2 = x1 + parcel_width
                else:
                    # Après la voie : décalage de road_width
                    x1 = origin_x + i * parcel_width + road_width
                    x2 = x1 + parcel_width

                y1 = origin_y
                y2 = origin_y + parcel_depth

                # Dessiner le contour
                rect = drawing.draw_rectangle(x1, y1, x2, y2, layer=layer, color=1)

                # Étiquette centrée
                cx = (x1 + x2) / 2
                cy = (y1 + y2) / 2
                annot.add_text(name, cx - 3, cy + 2, height=1.5, layer=label_layer)

                # Surface en m²
                surf = parcel_width * parcel_depth
                annot.add_text(f"S={surf:.0f}m²", cx - 5, cy - 2, height=1.2, layer=label_layer)

                parcels_created.append({
                    "name": name,
                    "handle": rect.get("handle"),
                    "x1": x1, "y1": y1, "x2": x2, "y2": y2,
                    "area_m2": surf,
                    "center": [cx, cy],
                })

            # Voie centrale
            road_x1 = origin_x + mid * parcel_width
            road_x2 = road_x1 + road_width
            road_rect = drawing.draw_rectangle(
                road_x1, origin_y,
                road_x2, origin_y + parcel_depth,
                layer="VOIRIE", color=8,
            )
            road_handle = road_rect.get("handle")

            # Axe de la voie (ligne centrale pointillée)
            road_cx = (road_x1 + road_x2) / 2
            drawing.draw_line(
                road_cx, origin_y,
                road_cx, origin_y + parcel_depth,
                layer="CIVIL_ALIGN", color=1,
            )

        else:
            # Orientation verticale : parcelles empilées, voie horizontale au milieu
            mid = nb_parcels // 2

            for i in range(nb_parcels):
                name = f"{base_name}{i + 1}"

                x1 = origin_x
                x2 = origin_x + parcel_width

                if i < mid:
                    y1 = origin_y + i * parcel_depth
                    y2 = y1 + parcel_depth
                else:
                    y1 = origin_y + i * parcel_depth + road_width
                    y2 = y1 + parcel_depth

                rect = drawing.draw_rectangle(x1, y1, x2, y2, layer=layer, color=1)

                cx = (x1 + x2) / 2
                cy = (y1 + y2) / 2
                annot.add_text(name, cx - 3, cy + 2, height=1.5, layer=label_layer)

                surf = parcel_width * parcel_depth
                annot.add_text(f"S={surf:.0f}m²", cx - 5, cy - 2, height=1.2, layer=label_layer)

                parcels_created.append({
                    "name": name,
                    "handle": rect.get("handle"),
                    "x1": x1, "y1": y1, "x2": x2, "y2": y2,
                    "area_m2": surf,
                    "center": [cx, cy],
                })

            road_y1 = origin_y + mid * parcel_depth
            road_rect = drawing.draw_rectangle(
                origin_x, road_y1,
                origin_x + parcel_width, road_y1 + road_width,
                layer="VOIRIE", color=8,
            )
            road_handle = road_rect.get("handle")

        # Tenter de créer les parcelles Civil 3D formelles
        civil_parcels = self._create_civil3d_parcels(parcels_created, site_name)

        total_area = sum(p["area_m2"] for p in parcels_created)
        road_area = road_width * (parcel_depth if orientation == "horizontal" else parcel_width)

        return {
            "created": len(parcels_created),
            "parcels": parcels_created,
            "road_handle": road_handle,
            "road_width": road_width,
            "road_area_m2": road_area,
            "total_area_m2": total_area + road_area,
            "parcel_size": {"width": parcel_width, "depth": parcel_depth},
            "site": site_name,
            "civil3d_parcels": civil_parcels,
        }

    def _create_civil3d_parcels(self, parcels: list[dict], site_name: str) -> list[dict]:
        """Crée les objets Parcel Civil 3D formels à partir des handles de polylignes."""
        if self.conn.is_headless or not self.conn.is_civil3d:
            return []

        results = []
        for p in parcels:
            handle = p.get("handle")
            if not handle:
                continue
            lisp = f"""
            (defun make-parcel (/ doc sites site pline parcels parcel)
              (setq doc (vla-get-activedocument (vlax-get-acad-object)))
              (setq sites (vlax-get doc 'Sites))
              (setq site nil)
              (vlax-for s sites
                (if (= (vlax-get s 'Name) "{site_name}")
                  (setq site s)
                )
              )
              (if (null site)
                (setq site (vlax-invoke sites 'Add "{site_name}"))
              )
              (setq pline (handent "{handle}"))
              (if (and site pline)
                (progn
                  (setq parcels (vlax-get site 'Parcels))
                  (vlax-invoke parcels 'CreateFromEntities
                    (vlax-make-variant (vlax-safearray-fill
                      (vlax-make-safearray vlax-vbObject (0 . 0))
                      (list pline)
                    ))
                    "{p['name']}" "Standard" "Standard"
                  )
                  (list (cons "parcel" "{p['name']}") (cons "success" 1))
                )
                (list (cons "success" 0))
              )
            )
            (make-parcel)
            """
            try:
                result = self.conn.send_lisp(lisp.strip())
                results.append({"name": p["name"], "result": result})
            except Exception as e:
                results.append({"name": p["name"], "error": str(e)})

        return results

    # ------------------------------------------------------------------
    # Quadrillage + bornes numérotées
    # ------------------------------------------------------------------

    def create_lotissement_grid(
        self,
        origin_x: float,
        origin_y: float,
        parcel_width: float = 20.0,
        parcel_depth: float = 25.0,
        nb_cols: int = 2,
        nb_rows: int = 2,
        road_width: float = 6.0,
        base_name: str = "LOT",
        site_name: str = "Lotissement",
        layer: str = "LIMITE",
        label_layer: str = "TEXTE",
        add_markers: bool = True,
        marker_radius: float = 1.0,
        marker_layer: str = "SIG_POINT",
    ) -> dict:
        """
        Crée un lotissement en QUADRILLAGE (nb_cols × nb_rows parcelles).
        Ajoute automatiquement :
        - les contours de chaque parcelle
        - les étiquettes (nom + surface) centrées
        - une voie centrale horizontale entre les rangées
        - les sommets numérotés (1, 2, 3…) à chaque angle
        - des bornes (cercles) sur chaque sommet

        Args:
            origin_x, origin_y: Point de départ bas-gauche.
            parcel_width: Largeur d'une parcelle (m).
            parcel_depth: Profondeur d'une parcelle (m).
            nb_cols: Nombre de colonnes.
            nb_rows: Nombre de rangées.
            road_width: Largeur de la voie entre les rangées (m).
            base_name: Préfixe des noms (ex: 'LOT' → LOT1, LOT2…).
            marker_radius: Rayon des bornes (cercles).
            add_markers: Ajouter bornes + numéros de sommets.
        """
        from ..autocad.drawing import DrawingTools
        from ..autocad.annotation import AnnotationTools
        from ..autocad.layers import LayerTools

        drawing = DrawingTools(self.conn)
        annot = AnnotationTools(self.conn)
        layers = LayerTools(self.conn, {"layers": {"standards": {}}})

        # Calques
        layers.create_layer(layer, color=1, linetype="Continuous")
        layers.create_layer(label_layer, color=7)
        layers.create_layer("VOIRIE", color=8)
        if add_markers:
            layers.create_layer(marker_layer, color=2)
            layers.create_layer("BORNE_NUM", color=6)

        parcels_created = []
        # Sommets uniques : dict (x,y) → numéro
        vertex_map: dict[tuple, int] = {}
        vertex_counter = [1]

        def get_vertex_num(x: float, y: float) -> int:
            key = (round(x, 3), round(y, 3))
            if key not in vertex_map:
                vertex_map[key] = vertex_counter[0]
                vertex_counter[0] += 1
            return vertex_map[key]

        lot_number = 1
        road_handles = []

        # mi-rangée : voie entre rangée mid-1 et mid
        mid_row = nb_rows // 2

        for row in range(nb_rows):
            # Décalage Y pour tenir compte de la voie centrale entre rangées
            road_offset = road_width if row >= mid_row else 0.0
            y1 = origin_y + row * parcel_depth + road_offset
            y2 = y1 + parcel_depth

            for col in range(nb_cols):
                x1 = origin_x + col * parcel_width
                x2 = x1 + parcel_width
                name = f"{base_name}{lot_number}"

                rect = drawing.draw_rectangle(x1, y1, x2, y2, layer=layer, color=1)

                cx = (x1 + x2) / 2
                cy = (y1 + y2) / 2
                surf = parcel_width * parcel_depth
                annot.add_text(name, cx - len(name) * 0.7, cy + 2, height=1.5, layer=label_layer)
                annot.add_text(f"S={surf:.0f}m²", cx - 5, cy - 2, height=1.2, layer=label_layer)

                parcels_created.append({
                    "name": name,
                    "handle": rect.get("handle"),
                    "x1": x1, "y1": y1, "x2": x2, "y2": y2,
                    "area_m2": surf,
                    "center": [cx, cy],
                    "row": row, "col": col,
                })

                # Enregistrer les 4 sommets
                for vx, vy in [(x1, y1), (x2, y1), (x2, y2), (x1, y2)]:
                    get_vertex_num(vx, vy)

                lot_number += 1

        # Voie centrale (entre rangées mid_row-1 et mid_row)
        road_y1 = origin_y + mid_row * parcel_depth
        road_y2 = road_y1 + road_width
        road_x1 = origin_x
        road_x2 = origin_x + nb_cols * parcel_width

        road_rect = drawing.draw_rectangle(
            road_x1, road_y1, road_x2, road_y2,
            layer="VOIRIE", color=8,
        )
        road_handles.append(road_rect.get("handle"))

        # Axe de voie
        road_cy = (road_y1 + road_y2) / 2
        drawing.draw_line(road_x1, road_cy, road_x2, road_cy, layer="CIVIL_ALIGN", color=1)

        # Bornes + numéros de sommets
        markers = []
        if add_markers:
            for (vx, vy), num in sorted(vertex_map.items(), key=lambda kv: kv[1]):
                # Cercle (borne)
                drawing.draw_circle(vx, vy, marker_radius, layer=marker_layer, color=2)
                # Numéro à côté de la borne
                annot.add_text(
                    str(num),
                    vx + marker_radius * 1.5,
                    vy + marker_radius * 0.5,
                    height=1.2,
                    layer="BORNE_NUM",
                )
                markers.append({"num": num, "x": vx, "y": vy})

        # Parcelles Civil 3D formelles (si disponible)
        civil_parcels = self._create_civil3d_parcels(parcels_created, site_name)

        total_parcel_area = nb_cols * nb_rows * parcel_width * parcel_depth
        road_area = nb_cols * parcel_width * road_width

        return {
            "grid": f"{nb_cols}×{nb_rows}",
            "created": len(parcels_created),
            "parcels": parcels_created,
            "road_handles": road_handles,
            "road_width": road_width,
            "road_area_m2": road_area,
            "total_area_m2": total_parcel_area + road_area,
            "parcel_size": {"width": parcel_width, "depth": parcel_depth},
            "vertices": len(vertex_map),
            "markers": markers,
            "site": site_name,
            "civil3d_parcels": civil_parcels,
            "extent": {
                "x_min": origin_x,
                "y_min": origin_y,
                "x_max": origin_x + nb_cols * parcel_width,
                "y_max": origin_y + nb_rows * parcel_depth + road_width,
            },
        }

    # ------------------------------------------------------------------
    # Lecture / listage
    # ------------------------------------------------------------------

    def list_parcels(self, site_name: str | None = None) -> list[dict]:
        """Liste les parcelles Civil 3D (d'un site ou tous)."""
        if self.conn.is_headless:
            return []

        site_filter = f'(= (vlax-get site \'Name) "{site_name}")' if site_name else "T"
        lisp = f"""
        (defun list-parcels (/ doc sites result site parcels p)
          (setq doc (vla-get-activedocument (vlax-get-acad-object)))
          (setq sites (vlax-get doc 'Sites))
          (setq result '())
          (vlax-for site sites
            (if {site_filter}
              (progn
                (setq parcels (vlax-get site 'Parcels))
                (vlax-for p parcels
                  (setq result (cons
                    (list
                      (cons "name" (vlax-get p 'Name))
                      (cons "site" (vlax-get site 'Name))
                      (cons "area" (vlax-get p 'Area))
                      (cons "perimeter" (vlax-get p 'Perimeter))
                    )
                    result
                  ))
                )
              )
            )
          )
          result
        )
        (list-parcels)
        """
        try:
            return self.conn.send_lisp(lisp.strip()) or []
        except Exception as e:
            log.warning("Impossible de lister les parcelles", error=str(e))
            return []

    def get_parcel_info(self, parcel_name: str, site_name: str = "") -> dict:
        """Retourne les informations détaillées d'une parcelle."""
        if self.conn.is_headless:
            return {"name": parcel_name, "mode": "headless"}

        site_filter = f'(= (vlax-get site \'Name) "{site_name}")' if site_name else "T"
        lisp = f"""
        (defun parcel-info (/ doc sites site parcels p found)
          (setq doc (vla-get-activedocument (vlax-get-acad-object)))
          (setq sites (vlax-get doc 'Sites))
          (setq found nil)
          (vlax-for site sites
            (if {site_filter}
              (progn
                (setq parcels (vlax-get site 'Parcels))
                (vlax-for p parcels
                  (if (= (vlax-get p 'Name) "{parcel_name}")
                    (setq found (list
                      (cons "name" (vlax-get p 'Name))
                      (cons "site" (vlax-get site 'Name))
                      (cons "area_m2" (vlax-get p 'Area))
                      (cons "perimeter_m" (vlax-get p 'Perimeter))
                      (cons "number" (vlax-get p 'Number))
                    ))
                  )
                )
              )
            )
          )
          (if found found (list (cons "error" "Parcelle introuvable")))
        )
        (parcel-info)
        """
        try:
            return self.conn.send_lisp(lisp.strip()) or {}
        except Exception as e:
            return {"name": parcel_name, "error": str(e)}

    def add_parcel_labels(
        self,
        site_name: str,
        label_style: str = "Standard",
        area_label: bool = True,
    ) -> dict:
        """Ajoute des étiquettes de surface à toutes les parcelles d'un site."""
        if self.conn.is_headless:
            return {"mode": "headless"}

        lisp = f"""
        (defun label-parcels (/ doc sites site parcels p count centroid)
          (setq doc (vla-get-activedocument (vlax-get-acad-object)))
          (setq sites (vlax-get doc 'Sites))
          (setq count 0)
          (vlax-for site sites
            (if (= (vlax-get site 'Name) "{site_name}")
              (progn
                (setq parcels (vlax-get site 'Parcels))
                (vlax-for p parcels
                  (vlax-invoke p 'AddAreaLabel "{label_style}")
                  (setq count (1+ count))
                )
              )
            )
          )
          (list (cons "labeled" count))
        )
        (label-parcels)
        """
        try:
            result = self.conn.send_lisp(lisp.strip())
            return {"site": site_name, "result": result}
        except Exception as e:
            return {"site": site_name, "error": str(e)}
