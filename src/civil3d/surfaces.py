"""
Outils Civil 3D — Surfaces TIN, MNT, contours.
Utilise l'API COM Civil 3D (AeccXUiLand).
"""
from __future__ import annotations

import structlog

log = structlog.get_logger(__name__)


class SurfaceTools:
    """Gestion des surfaces Civil 3D (TIN, Grid, MNT)."""

    def __init__(self, conn):
        self.conn = conn

    def _get_civil_doc(self):
        """Retourne le document Civil 3D actif."""
        if not self.conn.is_civil3d:
            raise RuntimeError(
                "Civil 3D requis. Application détectée : " + self.conn.app_type.value
            )
        return self.conn.app.ActiveDocument

    def list_surfaces(self) -> list[dict]:
        """Liste toutes les surfaces du dessin Civil 3D."""
        if self.conn.is_headless:
            return []

        lisp = """
        (defun list-surfaces (/ doc surfaces result srf)
          (setq doc (vla-get-activedocument (vlax-get-acad-object)))
          (setq surfaces (vla-get-surfaces doc))
          (setq result '())
          (vlax-for srf surfaces
            (setq result (cons
              (list
                (cons "name" (vlax-get srf 'Name))
                (cons "type" (vlax-get srf 'SurfaceType))
                (cons "description" (vlax-get srf 'Description))
              )
              result
            ))
          )
          result
        )
        (list-surfaces)
        """
        try:
            return self.conn.send_lisp(lisp.strip()) or []
        except Exception:
            return self._list_surfaces_com()

    def _list_surfaces_com(self) -> list[dict]:
        """Fallback COM pour lister les surfaces."""
        try:
            doc = self._get_civil_doc()
            surfaces = doc.GetSurfaces()
            result = []
            for srf in surfaces:
                result.append({
                    "name": srf.Name,
                    "type": str(srf.SurfaceType),
                    "description": srf.Description,
                })
            return result
        except Exception as e:
            log.warning("Impossible de lister les surfaces", error=str(e))
            return []

    def create_tin_surface(
        self,
        name: str,
        description: str = "",
        layer: str = "CIVIL_SURFACE",
        style_name: str = "Standard",
    ) -> dict:
        """Crée une surface TIN vide."""
        if self.conn.is_headless:
            return {"name": name, "type": "TIN", "mode": "headless"}

        lisp = f"""
        (defun create-tin (/ doc surfaces srf)
          (setq doc (vla-get-activedocument (vlax-get-acad-object)))
          (setq surfaces (vlax-get doc 'Surfaces))
          (setq srf (vlax-invoke surfaces 'AddTinSurface "{name}" "{description}" "{style_name}"))
          (if srf
            (list (cons "name" "{name}") (cons "success" 1))
            (list (cons "success" 0))
          )
        )
        (create-tin)
        """
        try:
            result = self.conn.send_lisp(lisp.strip())
            return {"name": name, "type": "TIN", "created": True, "result": result}
        except Exception as e:
            return {"name": name, "error": str(e)}

    def add_breaklines_from_polylines(
        self,
        surface_name: str,
        layer: str,
        breakline_type: str = "Standard",
    ) -> dict:
        """
        Ajoute des lignes de rupture à une surface à partir des polylignes d'un calque.
        """
        if self.conn.is_headless:
            return {"surface": surface_name, "mode": "headless"}

        lisp = f"""
        (defun add-breaklines (/ doc surfaces srf bl-col objs count)
          (setq doc (vla-get-activedocument (vlax-get-acad-object)))
          (setq surfaces (vlax-get doc 'Surfaces))
          (setq srf (null))
          (vlax-for s surfaces
            (if (= (vlax-get s 'Name) "{surface_name}")
              (setq srf s)
            )
          )
          (if (null srf)
            (list (cons "error" "Surface introuvable"))
            (progn
              (setq bl-col (vlax-get srf 'Breaklines))
              (setq count 0)
              (vlax-for ent (vla-get-modelspace doc)
                (if (= (vlax-get ent 'Layer) "{layer}")
                  (progn
                    (vlax-invoke bl-col 'AddStandardBreaklineByEntities (list ent) "{surface_name}-BL")
                    (setq count (1+ count))
                  )
                )
              )
              (list (cons "added" count))
            )
          )
        )
        (add-breaklines)
        """
        try:
            result = self.conn.send_lisp(lisp.strip())
            return {"surface": surface_name, "layer": layer, "result": result}
        except Exception as e:
            return {"surface": surface_name, "error": str(e)}

    def get_surface_elevation(
        self,
        surface_name: str,
        x: float,
        y: float,
    ) -> dict:
        """Retourne l'altitude d'un point sur une surface."""
        if self.conn.is_headless:
            return {"surface": surface_name, "x": x, "y": y, "elevation": None}

        lisp = f"""
        (defun get-elevation (/ doc surfaces srf elev)
          (setq doc (vla-get-activedocument (vlax-get-acad-object)))
          (setq surfaces (vlax-get doc 'Surfaces))
          (setq srf nil)
          (vlax-for s surfaces
            (if (= (vlax-get s 'Name) "{surface_name}")
              (setq srf s)
            )
          )
          (if srf
            (vlax-invoke srf 'FindElevationAtXY {x} {y})
            nil
          )
        )
        (get-elevation)
        """
        try:
            elev = self.conn.send_lisp(lisp.strip())
            return {"surface": surface_name, "x": x, "y": y, "elevation": elev}
        except Exception as e:
            return {"surface": surface_name, "x": x, "y": y, "error": str(e)}

    def get_surface_stats(self, surface_name: str) -> dict:
        """Retourne les statistiques d'une surface (min, max, moyenne)."""
        if self.conn.is_headless:
            return {"surface": surface_name, "mode": "headless"}

        lisp = f"""
        (defun surface-stats (/ doc surfaces srf stats)
          (setq doc (vla-get-activedocument (vlax-get-acad-object)))
          (setq surfaces (vlax-get doc 'Surfaces))
          (setq srf nil)
          (vlax-for s surfaces
            (if (= (vlax-get s 'Name) "{surface_name}")
              (setq srf s)
            )
          )
          (if srf
            (list
              (cons "min_elev" (vlax-get srf 'MinimumElevation))
              (cons "max_elev" (vlax-get srf 'MaximumElevation))
              (cons "mean_elev" (vlax-get srf 'MeanElevation))
              (cons "area_2d" (vlax-get srf 'Area2D))
              (cons "area_3d" (vlax-get srf 'Area3D))
              (cons "points_count" (vlax-get srf 'NumberOfPoints))
            )
            (list (cons "error" "Surface introuvable"))
          )
        )
        (surface-stats)
        """
        try:
            return self.conn.send_lisp(lisp.strip()) or {}
        except Exception as e:
            return {"surface": surface_name, "error": str(e)}

    def add_points_to_surface(
        self,
        surface_name: str,
        points: list[dict],
    ) -> dict:
        """
        Ajoute des points altimètriques à une surface TIN Civil 3D.
        points = [{"x": 1702500, "y": 9203500, "z": 104.5}, ...]
        """
        if self.conn.is_headless:
            return {"surface": surface_name, "added": len(points), "mode": "headless"}

        # Construire la liste LISP des points
        lisp_pts = " ".join([
            f"(list {p['x']} {p['y']} {p['z']})"
            for p in points
        ])
        count = len(points)

        lisp = f"""
        (defun add-pts (/ doc surfaces srf pt-col pts-list)
          (setq doc (vla-get-activedocument (vlax-get-acad-object)))
          (setq surfaces (vlax-get doc 'Surfaces))
          (setq srf nil)
          (vlax-for s surfaces
            (if (= (vlax-get s 'Name) "{surface_name}")
              (setq srf s)
            )
          )
          (if (null srf)
            (list (cons "error" "Surface introuvable"))
            (progn
              (setq pt-col (vlax-get srf 'PointGroups))
              (setq pts-list (list {lisp_pts}))
              (foreach pt pts-list
                (vlax-invoke srf 'AddPoint (car pt) (cadr pt) (caddr pt))
              )
              (vlax-invoke srf 'Rebuild)
              (list (cons "added" {count}) (cons "surface" "{surface_name}") (cons "success" 1))
            )
          )
        )
        (add-pts)
        """
        try:
            result = self.conn.send_lisp(lisp.strip())
            return {
                "surface": surface_name,
                "added": count,
                "points": points,
                "result": result,
            }
        except Exception as e:
            return {"surface": surface_name, "added": 0, "error": str(e)}

    def create_volume_surface(
        self,
        name: str,
        base_surface: str,
        comparison_surface: str,
        description: str = "",
        layer: str = "CIVIL_SURFACE",
    ) -> dict:
        """
        Crée une surface de volume (différence entre deux surfaces) pour calcul déblai/remblai.
        base_surface = surface de référence (ex: MNT terrain naturel)
        comparison_surface = surface comparée (ex: plateforme projetée)
        """
        if self.conn.is_headless:
            return {"name": name, "type": "TinVolume", "mode": "headless"}

        lisp = f"""
        (defun create-vol-srf (/ doc surfaces vol-srf)
          (setq doc (vla-get-activedocument (vlax-get-acad-object)))
          (setq surfaces (vlax-get doc 'Surfaces))
          (setq vol-srf (vlax-invoke surfaces 'AddTinVolumeSurface
            "{name}" "{base_surface}" "{comparison_surface}" "{description}" "Standard" "{layer}"
          ))
          (if vol-srf
            (list
              (cons "name" "{name}")
              (cons "base" "{base_surface}")
              (cons "comparison" "{comparison_surface}")
              (cons "success" 1)
            )
            (list (cons "success" 0) (cons "error" "Création surface volume échouée"))
          )
        )
        (create-vol-srf)
        """
        try:
            result = self.conn.send_lisp(lisp.strip())
            return {
                "name": name,
                "type": "TinVolume",
                "base_surface": base_surface,
                "comparison_surface": comparison_surface,
                "result": result,
            }
        except Exception as e:
            return {"name": name, "error": str(e)}

    def create_grading_surface(
        self,
        name: str,
        origin_x: float,
        origin_y: float,
        width: float,
        height: float,
        elevation: float,
        layer: str = "CIVIL_SURFACE",
    ) -> dict:
        """
        Crée une surface de plateforme horizontale (terrassement).
        Dessine un rectangle et crée une surface TIN plate à l'altitude donnée.
        """
        if self.conn.is_headless:
            return {"name": name, "elevation": elevation, "mode": "headless"}

        # Points du rectangle à l'altitude donnée
        points = [
            {"x": origin_x,          "y": origin_y,           "z": elevation},
            {"x": origin_x + width,  "y": origin_y,           "z": elevation},
            {"x": origin_x + width,  "y": origin_y + height,  "z": elevation},
            {"x": origin_x,          "y": origin_y + height,  "z": elevation},
            # Points intérieurs pour triangulation stable
            {"x": origin_x + width / 2, "y": origin_y + height / 2, "z": elevation},
        ]

        # 1. Créer la surface TIN
        create_result = self.create_tin_surface(name, f"Plateforme à Z={elevation}m", layer)

        # 2. Ajouter les points
        add_result = self.add_points_to_surface(name, points)

        # 3. Dessiner le rectangle de délimitation
        from ..autocad.drawing import DrawingTools
        drawing = DrawingTools(self.conn)
        rect = drawing.draw_rectangle(
            origin_x, origin_y,
            origin_x + width, origin_y + height,
            layer=layer, color=4,
        )

        return {
            "name": name,
            "type": "grading_surface",
            "elevation": elevation,
            "origin": [origin_x, origin_y],
            "size": [width, height],
            "points_added": len(points),
            "boundary_handle": rect.get("handle"),
        }

    def create_contours(
        self,
        surface_name: str,
        minor_interval: float = 1.0,
        major_interval: float = 5.0,
        layer: str = "CIVIL_SURFACE",
    ) -> dict:
        """
        Génère les courbes de niveau d'une surface.
        (Utilise la commande AutoCAD DRAWORDER après génération)
        """
        if self.conn.is_headless:
            return {"surface": surface_name, "mode": "headless"}

        try:
            # Commande native Civil 3D pour courbes de niveau
            self.conn.send_command(
                f'_AECC_SURFACE_EXTRACT_CONTOURS "{surface_name}" {minor_interval} {major_interval}'
            )
            return {
                "surface": surface_name,
                "minor_interval": minor_interval,
                "major_interval": major_interval,
                "success": True,
            }
        except Exception as e:
            return {"surface": surface_name, "error": str(e)}
