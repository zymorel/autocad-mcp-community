"""
Outils Civil 3D — Profils en long et profils en travers.
"""
from __future__ import annotations

import structlog

log = structlog.get_logger(__name__)


class ProfileTools:
    """Gestion des profils Civil 3D."""

    def __init__(self, conn):
        self.conn = conn

    def list_profiles(self, alignment_name: str | None = None) -> list[dict]:
        """Liste les profils (d'un alignement ou de tous)."""
        if self.conn.is_headless:
            return []

        filter_expr = f'(= (vlax-get a \'Name) "{alignment_name}")' if alignment_name else "T"
        lisp = f"""
        (defun list-profiles (/ doc aligns result a profs p)
          (setq doc (vla-get-activedocument (vlax-get-acad-object)))
          (setq aligns (vlax-get doc 'Alignments))
          (setq result '())
          (vlax-for a aligns
            (if {filter_expr}
              (progn
                (setq profs (vlax-get a 'Profiles))
                (vlax-for p profs
                  (setq result (cons
                    (list
                      (cons "name" (vlax-get p 'Name))
                      (cons "alignment" (vlax-get a 'Name))
                      (cons "type" (vlax-get p 'ProfileType))
                      (cons "layer" (vlax-get p 'Layer))
                    )
                    result
                  ))
                )
              )
            )
          )
          result
        )
        (list-profiles)
        """
        try:
            return self.conn.send_lisp(lisp.strip()) or []
        except Exception as e:
            log.warning("Impossible de lister les profils", error=str(e))
            return []

    def create_surface_profile(
        self,
        alignment_name: str,
        surface_name: str,
        profile_name: str | None = None,
        layer: str = "CIVIL_PROFIL",
        style: str = "Standard",
        sampling_offset_left: float = 0.0,
        sampling_offset_right: float = 0.0,
    ) -> dict:
        """Crée un profil en long à partir d'une surface (profil du terrain naturel)."""
        if self.conn.is_headless:
            return {"alignment": alignment_name, "surface": surface_name, "mode": "headless"}

        name = profile_name or f"{alignment_name} - {surface_name}"
        lisp = f"""
        (defun create-surface-profile (/ doc aligns a profs profile)
          (setq doc (vla-get-activedocument (vlax-get-acad-object)))
          (setq aligns (vlax-get doc 'Alignments))
          (setq a nil)
          (vlax-for al aligns
            (if (= (vlax-get al 'Name) "{alignment_name}")
              (setq a al)
            )
          )
          (if (null a)
            (list (cons "error" "Alignement introuvable"))
            (progn
              (setq profs (vlax-get a 'Profiles))
              (setq profile (vlax-invoke profs 'AddSurfaceProfile
                "{name}" "{surface_name}" {sampling_offset_left} {sampling_offset_right} nil "{style}" "{layer}"
              ))
              (if profile
                (list (cons "name" "{name}") (cons "success" 1))
                (list (cons "success" 0))
              )
            )
          )
        )
        (create-surface-profile)
        """
        try:
            result = self.conn.send_lisp(lisp.strip())
            return {
                "alignment": alignment_name,
                "surface": surface_name,
                "profile_name": name,
                "result": result,
            }
        except Exception as e:
            return {"alignment": alignment_name, "surface": surface_name, "error": str(e)}

    def get_profile_elevations(
        self,
        alignment_name: str,
        profile_name: str,
        step: float = 10.0,
    ) -> dict:
        """
        Retourne les élévations d'un profil à intervalles réguliers.
        Utile pour l'export ou l'analyse de déblai/remblai.
        """
        if self.conn.is_headless:
            return {"profile": profile_name, "mode": "headless"}

        lisp = f"""
        (defun profile-elevs (/ doc aligns a profs p elev result sta)
          (setq doc (vla-get-activedocument (vlax-get-acad-object)))
          (setq aligns (vlax-get doc 'Alignments))
          (setq a nil)
          (vlax-for al aligns
            (if (= (vlax-get al 'Name) "{alignment_name}")
              (setq a al)
            )
          )
          (if (null a)
            (list (cons "error" "Alignement introuvable"))
            (progn
              (setq profs (vlax-get a 'Profiles))
              (setq p nil)
              (vlax-for pr profs
                (if (= (vlax-get pr 'Name) "{profile_name}")
                  (setq p pr)
                )
              )
              (if (null p)
                (list (cons "error" "Profil introuvable"))
                (progn
                  (setq result '())
                  (setq sta (vlax-get a 'StartingStation))
                  (while (<= sta (vlax-get a 'EndingStation))
                    (setq elev (vlax-invoke p 'ElevationAt sta))
                    (setq result (cons (list sta elev) result))
                    (setq sta (+ sta {step}))
                  )
                  (reverse result)
                )
              )
            )
          )
        )
        (profile-elevs)
        """
        try:
            data = self.conn.send_lisp(lisp.strip()) or []
            return {
                "alignment": alignment_name,
                "profile": profile_name,
                "step": step,
                "stations": data,
            }
        except Exception as e:
            return {"profile": profile_name, "error": str(e)}
