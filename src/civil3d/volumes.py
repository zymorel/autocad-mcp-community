"""
Outils Civil 3D — Calcul de volumes déblai / remblai.
Méthodes : surface de volume TIN, section transversale (Average End Area).
"""
from __future__ import annotations

import math
from typing import Any

import structlog

log = structlog.get_logger(__name__)


class VolumeTools:
    """Calcul de volumes de terrassement Civil 3D."""

    def __init__(self, conn):
        self.conn = conn

    # ------------------------------------------------------------------
    # Volume par surface de différence (TIN Volume Surface)
    # ------------------------------------------------------------------

    def calculate_volumes_from_surfaces(
        self,
        base_surface: str,
        comparison_surface: str,
        volume_surface_name: str | None = None,
    ) -> dict:
        """
        Calcule les volumes de déblai/remblai entre deux surfaces TIN.

        base_surface       = surface terrain naturel (TN)
        comparison_surface = surface projet (plateforme, profil en long, etc.)

        Retourne :
        - volume_cut_m3   : volume de déblai (Terrain > Projet)
        - volume_fill_m3  : volume de remblai (Terrain < Projet)
        - net_volume_m3   : volume net (déblai - remblai)
        - area_2d_m2      : emprise au sol
        """
        if self.conn.is_headless:
            return {
                "base": base_surface,
                "comparison": comparison_surface,
                "volume_cut_m3": 0,
                "volume_fill_m3": 0,
                "net_volume_m3": 0,
                "mode": "headless",
            }

        vol_name = volume_surface_name or f"VOL_{base_surface}_{comparison_surface}"

        lisp = f"""
        (defun calc-volumes (/ doc surfaces base comp vol-srf cut fill net area2d)
          (setq doc (vla-get-activedocument (vlax-get-acad-object)))
          (setq surfaces (vlax-get doc 'Surfaces))

          ;; Vérifier les surfaces
          (setq base nil comp nil)
          (vlax-for s surfaces
            (if (= (vlax-get s 'Name) "{base_surface}") (setq base s))
            (if (= (vlax-get s 'Name) "{comparison_surface}") (setq comp s))
          )

          (cond
            ((null base) (list (cons "error" "Surface de base introuvable: {base_surface}")))
            ((null comp) (list (cons "error" "Surface de comparaison introuvable: {comparison_surface}")))
            (T
              ;; Créer la surface de volume
              (setq vol-srf (vlax-invoke surfaces 'AddTinVolumeSurface
                "{vol_name}" "{base_surface}" "{comparison_surface}"
                "" "Standard" "CIVIL_SURFACE"
              ))
              (if vol-srf
                (progn
                  (setq cut  (vlax-get vol-srf 'NetCutVolume))
                  (setq fill (vlax-get vol-srf 'NetFillVolume))
                  (setq net  (- cut fill))
                  (setq area2d (vlax-get vol-srf 'Area2D))
                  (list
                    (cons "volume_surface" "{vol_name}")
                    (cons "base_surface" "{base_surface}")
                    (cons "comparison_surface" "{comparison_surface}")
                    (cons "volume_cut_m3" cut)
                    (cons "volume_fill_m3" fill)
                    (cons "net_volume_m3" net)
                    (cons "area_2d_m2" area2d)
                    (cons "cut_area_m2" (vlax-get vol-srf 'CutArea))
                    (cons "fill_area_m2" (vlax-get vol-srf 'FillArea))
                  )
                )
                (list (cons "error" "Création surface de volume échouée"))
              )
            )
          )
        )
        (calc-volumes)
        """
        try:
            result = self.conn.send_lisp(lisp.strip())
            if isinstance(result, list):
                result = dict(result)

            # Formater le résumé lisible
            if result and "volume_cut_m3" in result:
                cut = float(result.get("volume_cut_m3", 0))
                fill = float(result.get("volume_fill_m3", 0))
                net = cut - fill
                result["summary"] = (
                    f"Déblai : {cut:.1f} m³  |  Remblai : {fill:.1f} m³  |  "
                    f"Net : {'+' if net >= 0 else ''}{net:.1f} m³"
                )
                result["bilan"] = "excédent_déblai" if net > 0 else (
                    "excédent_remblai" if net < 0 else "équilibre"
                )

            return result or {"error": "Aucun résultat retourné"}

        except Exception as e:
            return {
                "base": base_surface,
                "comparison": comparison_surface,
                "error": str(e),
            }

    # ------------------------------------------------------------------
    # Volume par méthode Average End Area (sections)
    # ------------------------------------------------------------------

    def calculate_volumes_by_sections(
        self,
        alignment_name: str,
        tn_profile_name: str,
        project_profile_name: str,
        step: float = 10.0,
    ) -> dict:
        """
        Calcule les volumes par la méthode des sections droites moyennes
        (Average End Area) le long d'un alignement.

        Retourne :
        - volumes par station
        - totaux déblai/remblai
        - tableau résumé
        """
        if self.conn.is_headless:
            return {"alignment": alignment_name, "mode": "headless"}

        lisp = f"""
        (defun vol-by-sections (/ doc aligns a profiles tn-p prj-p
                                   sta-start sta-end sta
                                   tn-elev prj-elev diff-prev diff-curr
                                   cut fill dist result-rows total-cut total-fill)
          (setq doc (vla-get-activedocument (vlax-get-acad-object)))
          (setq aligns (vlax-get doc 'Alignments))
          (setq a nil)
          (vlax-for al aligns
            (if (= (vlax-get al 'Name) "{alignment_name}") (setq a al))
          )
          (if (null a)
            (list (cons "error" "Alignement introuvable"))
            (progn
              (setq profiles (vlax-get a 'Profiles))
              (setq tn-p nil prj-p nil)
              (vlax-for p profiles
                (if (= (vlax-get p 'Name) "{tn_profile_name}")  (setq tn-p p))
                (if (= (vlax-get p 'Name) "{project_profile_name}") (setq prj-p p))
              )
              (cond
                ((null tn-p)  (list (cons "error" "Profil TN introuvable: {tn_profile_name}")))
                ((null prj-p) (list (cons "error" "Profil projet introuvable: {project_profile_name}")))
                (T
                  (setq sta-start (vlax-get a 'StartingStation))
                  (setq sta-end   (vlax-get a 'EndingStation))
                  (setq total-cut 0.0 total-fill 0.0)
                  (setq result-rows '())
                  (setq diff-prev nil)
                  (setq sta sta-start)
                  (while (<= sta sta-end)
                    (setq tn-elev  (vlax-invoke tn-p  'ElevationAt sta))
                    (setq prj-elev (vlax-invoke prj-p 'ElevationAt sta))
                    (setq diff-curr (- prj-elev tn-elev))
                    (if diff-prev
                      (progn
                        (setq dist {step})
                        (if (>= diff-curr 0)
                          (setq total-fill (+ total-fill (* (/ (+ (abs diff-prev) (abs diff-curr)) 2) dist)))
                          (setq total-cut  (+ total-cut  (* (/ (+ (abs diff-prev) (abs diff-curr)) 2) dist)))
                        )
                        (setq result-rows (cons
                          (list sta tn-elev prj-elev diff-curr)
                          result-rows
                        ))
                      )
                    )
                    (setq diff-prev diff-curr)
                    (setq sta (+ sta {step}))
                  )
                  (list
                    (cons "alignment" "{alignment_name}")
                    (cons "total_cut_m3"  total-cut)
                    (cons "total_fill_m3" total-fill)
                    (cons "net_m3" (- total-cut total-fill))
                    (cons "stations" (reverse result-rows))
                  )
                )
              )
            )
          )
        )
        (vol-by-sections)
        """
        try:
            result = self.conn.send_lisp(lisp.strip())
            if isinstance(result, list):
                result = dict(result)

            if result and "total_cut_m3" in result:
                cut = float(result.get("total_cut_m3", 0))
                fill = float(result.get("total_fill_m3", 0))
                net = cut - fill
                result["summary"] = (
                    f"Déblai : {cut:.1f} m³  |  Remblai : {fill:.1f} m³  |  "
                    f"Net : {'+' if net >= 0 else ''}{net:.1f} m³"
                )
                result["bilan"] = "excédent_déblai" if net > 0 else (
                    "excédent_remblai" if net < 0 else "équilibre"
                )

            return result or {"error": "Aucun résultat"}

        except Exception as e:
            return {"alignment": alignment_name, "error": str(e)}

    # ------------------------------------------------------------------
    # Tableau de volumes dans AutoCAD
    # ------------------------------------------------------------------

    def draw_volume_table(
        self,
        volume_result: dict,
        x: float,
        y: float,
        layer: str = "COTATION",
    ) -> dict:
        """
        Dessine un tableau récapitulatif des volumes dans AutoCAD.

        Args:
            volume_result: Résultat retourné par calculate_volumes_*.
            x, y: Position d'insertion du tableau.
            layer: Calque cible.
        """
        from ..autocad.annotation import AnnotationTools

        annot = AnnotationTools(self.conn)

        cut = volume_result.get("volume_cut_m3", volume_result.get("total_cut_m3", 0))
        fill = volume_result.get("volume_fill_m3", volume_result.get("total_fill_m3", 0))
        net = float(cut) - float(fill)
        base = volume_result.get("base_surface", volume_result.get("alignment", "-"))
        comp = volume_result.get("comparison_surface", "-")

        data = [
            ["BILAN DES VOLUMES DE TERRASSEMENT"],
            ["Surface de référence", str(base)],
            ["Surface projetée", str(comp)],
            ["Volume de déblai", f"{float(cut):.2f} m³"],
            ["Volume de remblai", f"{float(fill):.2f} m³"],
            ["Volume net", f"{'+' if net >= 0 else ''}{net:.2f} m³"],
            ["Bilan", "Excédent déblai" if net > 0 else ("Excédent remblai" if net < 0 else "Équilibre")],
        ]

        table = annot.add_table(
            x=x, y=y,
            rows=len(data), cols=2,
            data=data,
            row_height=8.0,
            col_width=60.0,
            layer=layer,
        )

        return {
            "table_handle": table.get("handle"),
            "position": [x, y],
            "rows": len(data),
            "summary": volume_result.get("summary", ""),
        }

    # ------------------------------------------------------------------
    # Volume simple par comparaison manuelle (sans Civil 3D)
    # ------------------------------------------------------------------

    def estimate_volume_simple(
        self,
        base_points: list[dict],
        platform_elevation: float,
        grid_size: float = 5.0,
    ) -> dict:
        """
        Estimation de volumes par méthode des prismes (grille régulière).
        Utilisable sans Civil 3D (calcul Python pur).

        Args:
            base_points: Points altimétriques [{"x": x, "y": y, "z": z}, ...].
            platform_elevation: Altitude de la plateforme projetée.
            grid_size: Pas de la grille d'interpolation (m).
        """
        if not base_points:
            return {"error": "Aucun point fourni"}

        # Interpolation bilinéaire simple par voisin le plus proche
        xs = [p["x"] for p in base_points]
        ys = [p["y"] for p in base_points]
        zs = [p["z"] for p in base_points]

        x_min, x_max = min(xs), max(xs)
        y_min, y_max = min(ys), max(ys)

        total_cut = 0.0
        total_fill = 0.0
        cell_area = grid_size ** 2
        cells = 0

        gx = x_min
        while gx <= x_max:
            gy = y_min
            while gy <= y_max:
                # Trouver le point le plus proche
                min_dist = float("inf")
                nearest_z = platform_elevation
                for i, (px, py, pz) in enumerate(zip(xs, ys, zs)):
                    d = math.sqrt((gx - px) ** 2 + (gy - py) ** 2)
                    if d < min_dist:
                        min_dist = d
                        nearest_z = pz

                diff = nearest_z - platform_elevation
                if diff > 0:
                    total_cut += diff * cell_area
                else:
                    total_fill += abs(diff) * cell_area

                cells += 1
                gy += grid_size
            gx += grid_size

        net = total_cut - total_fill

        return {
            "method": "prism_grid",
            "grid_size_m": grid_size,
            "cells": cells,
            "platform_elevation": platform_elevation,
            "volume_cut_m3": round(total_cut, 2),
            "volume_fill_m3": round(total_fill, 2),
            "net_volume_m3": round(net, 2),
            "summary": (
                f"Déblai : {total_cut:.1f} m³  |  Remblai : {total_fill:.1f} m³  |  "
                f"Net : {'+' if net >= 0 else ''}{net:.1f} m³"
            ),
            "bilan": "excédent_déblai" if net > 0 else (
                "excédent_remblai" if net < 0 else "équilibre"
            ),
        }
