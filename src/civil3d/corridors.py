"""
Outils Civil 3D — Corridors, assemblages, profils en travers.
Création de routes avec chaussée, accotements et fossés.
"""
from __future__ import annotations

import math
from typing import Any

import structlog

log = structlog.get_logger(__name__)


class CorridorTools:
    """Gestion des corridors Civil 3D."""

    def __init__(self, conn):
        self.conn = conn

    # ------------------------------------------------------------------
    # Assemblage (gabarit de chaussée)
    # ------------------------------------------------------------------

    def create_road_assembly(
        self,
        name: str,
        carriageway_width: float = 6.0,
        shoulder_width: float = 1.0,
        ditch_width: float = 0.5,
        ditch_depth: float = 0.3,
        cross_slope: float = 2.5,
        layer: str = "CIVIL_CORRIDOR",
    ) -> dict:
        """
        Crée un assemblage de chaussée standard :
        Fossé | Accotement | Chaussée (gauche) | AXE | Chaussée (droite) | Accotement | Fossé

        Args:
            name: Nom de l'assemblage.
            carriageway_width: Demi-largeur de chaussée (total = × 2).
            shoulder_width: Largeur d'accotement (chaque côté).
            ditch_width: Largeur du fossé.
            ditch_depth: Profondeur du fossé.
            cross_slope: Pente transversale en %.
            layer: Calque cible.
        """
        if self.conn.is_headless:
            return {"name": name, "type": "assembly", "mode": "headless"}

        half_road = carriageway_width / 2.0

        lisp = f"""
        (defun create-assembly (/ doc assy sub-assy)
          (setq doc (vla-get-activedocument (vlax-get-acad-object)))
          (setq assy (vlax-invoke
            (vlax-get doc 'Assemblies) 'Add "{name}" "{layer}"
          ))
          (if (null assy)
            (list (cons "error" "Impossible de créer l'assemblage"))
            (progn
              ;; Sous-assemblage chaussée droite
              (vlax-invoke assy 'AddLaneSuperelevationAOR
                "LaneRight" "Right" {half_road} {cross_slope} 0
              )
              ;; Sous-assemblage chaussée gauche
              (vlax-invoke assy 'AddLaneSuperelevationAOR
                "LaneLeft" "Left" {half_road} {cross_slope} 0
              )
              ;; Accotements
              (vlax-invoke assy 'AddShoulderExtensionAOR
                "ShoulderRight" "Right" {shoulder_width} {cross_slope * 2} 0
              )
              (vlax-invoke assy 'AddShoulderExtensionAOR
                "ShoulderLeft" "Left" {shoulder_width} {cross_slope * 2} 0
              )
              (list
                (cons "name" "{name}")
                (cons "carriageway" {carriageway_width})
                (cons "shoulder" {shoulder_width})
                (cons "total_width" {carriageway_width + shoulder_width * 2})
                (cons "success" 1)
              )
            )
          )
        )
        (create-assembly)
        """
        try:
            result = self.conn.send_lisp(lisp.strip())
            return {
                "name": name,
                "type": "assembly",
                "carriageway_width": carriageway_width,
                "shoulder_width": shoulder_width,
                "total_width": carriageway_width + shoulder_width * 2,
                "result": result,
            }
        except Exception as e:
            return {"name": name, "error": str(e)}

    # ------------------------------------------------------------------
    # Corridor
    # ------------------------------------------------------------------

    def create_corridor(
        self,
        name: str,
        alignment_name: str,
        profile_name: str,
        assembly_name: str,
        description: str = "",
        layer: str = "CIVIL_CORRIDOR",
        start_station: float | None = None,
        end_station: float | None = None,
        station_step: float = 5.0,
    ) -> dict:
        """
        Crée un corridor Civil 3D à partir d'un alignement, d'un profil et d'un assemblage.

        Args:
            name: Nom du corridor.
            alignment_name: Alignement horizontal de référence.
            profile_name: Profil en long de référence (profil projet).
            assembly_name: Assemblage de chaussée.
            layer: Calque cible.
            start_station: Station de départ (départ alignement par défaut).
            end_station: Station de fin.
            station_step: Pas de calcul des profils en travers (m).
        """
        if self.conn.is_headless:
            return {"name": name, "type": "corridor", "mode": "headless"}

        start_lisp = str(start_station) if start_station is not None else "nil"
        end_lisp = str(end_station) if end_station is not None else "nil"

        lisp = f"""
        (defun create-corridor (/ doc corridors align profile assy corr)
          (setq doc (vla-get-activedocument (vlax-get-acad-object)))

          ;; Récupérer l'alignement
          (setq align nil)
          (vlax-for a (vlax-get doc 'Alignments)
            (if (= (vlax-get a 'Name) "{alignment_name}")
              (setq align a)
            )
          )
          (if (null align)
            (list (cons "error" "Alignement introuvable: {alignment_name}"))
            (progn
              ;; Récupérer le profil
              (setq profile nil)
              (vlax-for p (vlax-get align 'Profiles)
                (if (= (vlax-get p 'Name) "{profile_name}")
                  (setq profile p)
                )
              )
              (if (null profile)
                (list (cons "error" "Profil introuvable: {profile_name}"))
                (progn
                  ;; Récupérer l'assemblage
                  (setq assy nil)
                  (vlax-for a (vlax-get doc 'Assemblies)
                    (if (= (vlax-get a 'Name) "{assembly_name}")
                      (setq assy a)
                    )
                  )
                  (if (null assy)
                    (list (cons "error" "Assemblage introuvable: {assembly_name}"))
                    (progn
                      (setq corridors (vlax-get doc 'Corridors))
                      (setq corr (vlax-invoke corridors 'Add
                        "{name}" "{description}" "{layer}"
                      ))
                      ;; Ajouter la ligne de base
                      (vlax-invoke corr 'AddBaselineAndRegion
                        align profile assy
                        {start_lisp if start_station else "(vlax-get align 'StartingStation)"}
                        {end_lisp if end_station else "(vlax-get align 'EndingStation)"}
                        {station_step}
                      )
                      ;; Reconstruire le corridor
                      (vlax-invoke corr 'Rebuild)
                      (list
                        (cons "name" "{name}")
                        (cons "alignment" "{alignment_name}")
                        (cons "profile" "{profile_name}")
                        (cons "assembly" "{assembly_name}")
                        (cons "step" {station_step})
                        (cons "success" 1)
                      )
                    )
                  )
                )
              )
            )
          )
        )
        (create-corridor)
        """
        try:
            result = self.conn.send_lisp(lisp.strip())
            return {
                "name": name,
                "type": "corridor",
                "alignment": alignment_name,
                "profile": profile_name,
                "assembly": assembly_name,
                "station_step": station_step,
                "result": result,
            }
        except Exception as e:
            return {"name": name, "error": str(e)}

    def list_corridors(self) -> list[dict]:
        """Liste tous les corridors du dessin."""
        if self.conn.is_headless:
            return []

        lisp = """
        (defun list-corridors (/ doc result c)
          (setq doc (vla-get-activedocument (vlax-get-acad-object)))
          (setq result '())
          (vlax-for c (vlax-get doc 'Corridors)
            (setq result (cons
              (list
                (cons "name" (vlax-get c 'Name))
                (cons "description" (vlax-get c 'Description))
                (cons "layer" (vlax-get c 'Layer))
              )
              result
            ))
          )
          result
        )
        (list-corridors)
        """
        try:
            return self.conn.send_lisp(lisp.strip()) or []
        except Exception as e:
            log.warning("Impossible de lister les corridors", error=str(e))
            return []

    def rebuild_corridor(self, corridor_name: str) -> dict:
        """Reconstruit un corridor (recalcule les profils en travers)."""
        if self.conn.is_headless:
            return {"name": corridor_name, "mode": "headless"}

        lisp = f"""
        (defun rebuild-corr (/ doc c found)
          (setq doc (vla-get-activedocument (vlax-get-acad-object)))
          (setq found nil)
          (vlax-for c (vlax-get doc 'Corridors)
            (if (= (vlax-get c 'Name) "{corridor_name}")
              (progn
                (vlax-invoke c 'Rebuild)
                (setq found T)
              )
            )
          )
          (if found
            (list (cons "name" "{corridor_name}") (cons "rebuilt" 1))
            (list (cons "error" "Corridor introuvable"))
          )
        )
        (rebuild-corr)
        """
        try:
            return self.conn.send_lisp(lisp.strip()) or {}
        except Exception as e:
            return {"name": corridor_name, "error": str(e)}

    def extract_corridor_surface(
        self,
        corridor_name: str,
        surface_name: str,
        layer: str = "CIVIL_SURFACE",
    ) -> dict:
        """
        Extrait la surface de chaussée d'un corridor (surface projet pour calcul de volumes).
        """
        if self.conn.is_headless:
            return {"corridor": corridor_name, "surface": surface_name, "mode": "headless"}

        lisp = f"""
        (defun extract-surface (/ doc corr surfaces srf)
          (setq doc (vla-get-activedocument (vlax-get-acad-object)))
          (setq corr nil)
          (vlax-for c (vlax-get doc 'Corridors)
            (if (= (vlax-get c 'Name) "{corridor_name}")
              (setq corr c)
            )
          )
          (if (null corr)
            (list (cons "error" "Corridor introuvable"))
            (progn
              (setq srf (vlax-invoke corr 'CreateSurface
                "{surface_name}" "Top" "{layer}" "Standard"
              ))
              (if srf
                (list (cons "surface" "{surface_name}") (cons "success" 1))
                (list (cons "error" "Extraction surface échouée"))
              )
            )
          )
        )
        (extract-surface)
        """
        try:
            result = self.conn.send_lisp(lisp.strip())
            return {
                "corridor": corridor_name,
                "surface": surface_name,
                "result": result,
            }
        except Exception as e:
            return {"corridor": corridor_name, "error": str(e)}

    def list_assemblies(self) -> list[dict]:
        """Liste tous les assemblages du dessin."""
        if self.conn.is_headless:
            return []

        lisp = """
        (defun list-assemblies (/ doc result a)
          (setq doc (vla-get-activedocument (vlax-get-acad-object)))
          (setq result '())
          (vlax-for a (vlax-get doc 'Assemblies)
            (setq result (cons
              (list
                (cons "name" (vlax-get a 'Name))
                (cons "description" (vlax-get a 'Description))
              )
              result
            ))
          )
          result
        )
        (list-assemblies)
        """
        try:
            return self.conn.send_lisp(lisp.strip()) or []
        except Exception as e:
            log.warning("Impossible de lister les assemblages", error=str(e))
            return []
