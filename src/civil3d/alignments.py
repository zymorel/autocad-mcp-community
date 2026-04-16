"""
Outils Civil 3D — Alignements (routes, voies ferrées, canaux).
"""
from __future__ import annotations

import structlog

log = structlog.get_logger(__name__)


class AlignmentTools:
    """Gestion des alignements Civil 3D."""

    def __init__(self, conn):
        self.conn = conn

    def list_alignments(self) -> list[dict]:
        """Liste tous les alignements du dessin."""
        if self.conn.is_headless:
            return []

        lisp = """
        (defun list-aligns (/ doc aligns result a)
          (setq doc (vla-get-activedocument (vlax-get-acad-object)))
          (setq aligns (vlax-get doc 'Alignments))
          (setq result '())
          (vlax-for a aligns
            (setq result (cons
              (list
                (cons "name" (vlax-get a 'Name))
                (cons "length" (vlax-get a 'Length))
                (cons "start_station" (vlax-get a 'StartingStation))
                (cons "end_station" (vlax-get a 'EndingStation))
                (cons "description" (vlax-get a 'Description))
              )
              result
            ))
          )
          result
        )
        (list-aligns)
        """
        try:
            return self.conn.send_lisp(lisp.strip()) or []
        except Exception as e:
            log.warning("Impossible de lister les alignements", error=str(e))
            return []

    def create_alignment_from_polyline(
        self,
        polyline_handle: str,
        name: str,
        site_name: str = "",
        layer: str = "CIVIL_ALIGN",
        style: str = "Standard",
        label_style: str = "Standard",
        starting_station: float = 0.0,
    ) -> dict:
        """Crée un alignement à partir d'une polyligne existante."""
        if self.conn.is_headless:
            return {"name": name, "mode": "headless"}

        lisp = f"""
        (defun create-align (/ doc aligns pline align)
          (setq doc (vla-get-activedocument (vlax-get-acad-object)))
          (setq pline (handent "{polyline_handle}"))
          (if (null pline)
            (list (cons "error" "Polyligne introuvable"))
            (progn
              (setq aligns (vlax-get doc 'Alignments))
              (setq align (vlax-invoke aligns 'AddFromPolylineEx
                pline "{name}" "{site_name}" "{layer}" "{style}" "{label_style}" {starting_station}
              ))
              (if align
                (list
                  (cons "name" "{name}")
                  (cons "length" (vlax-get align 'Length))
                  (cons "success" 1)
                )
                (list (cons "success" 0))
              )
            )
          )
        )
        (create-align)
        """
        try:
            result = self.conn.send_lisp(lisp.strip())
            return {"name": name, "polyline": polyline_handle, "result": result}
        except Exception as e:
            return {"name": name, "error": str(e)}

    def get_alignment_geometry(self, alignment_name: str) -> dict:
        """Retourne la géométrie d'un alignement (éléments: droites, arcs, clothoïdes)."""
        if self.conn.is_headless:
            return {"name": alignment_name, "mode": "headless"}

        lisp = f"""
        (defun align-geom (/ doc aligns a elems result el type)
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
              (setq elems (vlax-get a 'Entities))
              (setq result '())
              (vlax-for el elems
                (setq result (cons
                  (list
                    (cons "type" (vlax-get el 'Type))
                    (cons "length" (vlax-get el 'Length))
                    (cons "start_station" (vlax-get el 'StartStation))
                    (cons "end_station" (vlax-get el 'EndStation))
                  )
                  result
                ))
              )
              (list
                (cons "name" "{alignment_name}")
                (cons "length" (vlax-get a 'Length))
                (cons "entities" result)
              )
            )
          )
        )
        (align-geom)
        """
        try:
            return self.conn.send_lisp(lisp.strip()) or {}
        except Exception as e:
            return {"name": alignment_name, "error": str(e)}

    def get_point_at_station(
        self,
        alignment_name: str,
        station: float,
        offset: float = 0.0,
    ) -> dict:
        """Retourne les coordonnées d'un point à un PR (station + déport)."""
        if self.conn.is_headless:
            return {"alignment": alignment_name, "station": station}

        lisp = f"""
        (defun station-to-point (/ doc aligns a x y)
          (setq doc (vla-get-activedocument (vlax-get-acad-object)))
          (setq aligns (vlax-get doc 'Alignments))
          (setq a nil)
          (vlax-for al aligns
            (if (= (vlax-get al 'Name) "{alignment_name}")
              (setq a al)
            )
          )
          (if a
            (progn
              (vlax-invoke a 'PointLocation {station} {offset} 'x 'y)
              (list (cons "x" x) (cons "y" y) (cons "station" {station}) (cons "offset" {offset}))
            )
            (list (cons "error" "Alignement introuvable"))
          )
        )
        (station-to-point)
        """
        try:
            return self.conn.send_lisp(lisp.strip()) or {}
        except Exception as e:
            return {"alignment": alignment_name, "station": station, "error": str(e)}

    def label_station(
        self,
        alignment_name: str,
        station: float,
        label: str | None = None,
        layer: str = "CIVIL_ALIGN",
    ) -> dict:
        """Ajoute une étiquette de station (PR) sur un alignement."""
        if self.conn.is_headless:
            return {"alignment": alignment_name, "station": station}

        label_text = label or f"PR {station:.0f}"
        lisp = f"""
        (defun add-station-label (/ doc aligns a x y)
          (setq doc (vla-get-activedocument (vlax-get-acad-object)))
          (setq aligns (vlax-get doc 'Alignments))
          (setq a nil)
          (vlax-for al aligns
            (if (= (vlax-get al 'Name) "{alignment_name}")
              (setq a al)
            )
          )
          (if a
            (progn
              (vlax-invoke a 'PointLocation {station} 0.0 'x 'y)
              (vla-addtext
                (vla-get-modelspace doc)
                "{label_text}"
                (vlax-3d-point x y 0)
                2.5
              )
              "OK"
            )
            "Alignement introuvable"
          )
        )
        (add-station-label)
        """
        try:
            self.conn.send_lisp(lisp.strip())
            return {"alignment": alignment_name, "station": station, "label": label_text}
        except Exception as e:
            return {"alignment": alignment_name, "error": str(e)}
