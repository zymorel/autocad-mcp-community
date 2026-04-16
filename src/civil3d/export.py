"""
Outils Civil 3D — Export LandXML, DWG, DXF, PDF.
LandXML est le format d'échange standard pour les données Civil 3D.
"""
from __future__ import annotations

import json
import math
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path
from typing import Any

import structlog

log = structlog.get_logger(__name__)


class ExportTools:
    """Export des données Civil 3D vers différents formats."""

    def __init__(self, conn):
        self.conn = conn

    # ------------------------------------------------------------------
    # LandXML — Export natif Civil 3D
    # ------------------------------------------------------------------

    def export_landxml(
        self,
        output_path: str,
        include_surfaces: bool = True,
        include_alignments: bool = True,
        include_profiles: bool = True,
        include_parcels: bool = True,
        surface_names: list[str] | None = None,
        alignment_names: list[str] | None = None,
    ) -> dict:
        """
        Exporte le dessin en LandXML via la commande native Civil 3D LANDXMLOUT.
        LandXML est compatible avec la plupart des logiciels SIG et BIM
        (Revit, Novapoint, Trimble, QGIS via plugin, etc.).

        Args:
            output_path: Chemin complet du fichier .xml de sortie.
            include_surfaces: Inclure les surfaces TIN/MNT.
            include_alignments: Inclure les alignements.
            include_profiles: Inclure les profils en long.
            include_parcels: Inclure les parcelles.
            surface_names: Filtrer sur ces surfaces (toutes si None).
            alignment_names: Filtrer sur ces alignements (tous si None).
        """
        output = Path(output_path)
        output.parent.mkdir(parents=True, exist_ok=True)

        if self.conn.is_headless:
            # En mode headless, générer un LandXML minimal depuis ezdxf
            return self._generate_minimal_landxml(output_path)

        # Méthode 1 : commande native LANDXMLOUT (Civil 3D)
        try:
            result_native = self._export_via_command(output_path)
            if result_native.get("success"):
                return result_native
        except Exception as e:
            log.warning("LANDXMLOUT natif échoué, fallback LISP", error=str(e))

        # Méthode 2 : via API COM/LISP
        return self._export_via_lisp(
            output_path,
            include_surfaces, include_alignments,
            include_profiles, include_parcels,
            surface_names, alignment_names,
        )

    def _export_via_command(self, output_path: str) -> dict:
        """Lance la commande LANDXMLOUT AutoCAD/Civil 3D."""
        # La commande LANDXMLOUT ouvre une boîte de dialogue — on peut la simuler
        # avec un script AutoLISP pour contourner l'UI
        lisp = f"""
        (defun export-landxml (/ doc result)
          (setq doc (vla-get-activedocument (vlax-get-acad-object)))
          (if (vlax-method-applicable-p doc 'ExportLandXML)
            (progn
              (vlax-invoke doc 'ExportLandXML "{output_path.replace(chr(92), '/')}")
              (list (cons "exported" "{output_path}") (cons "success" 1))
            )
            (list (cons "success" 0) (cons "method" "ExportLandXML not available"))
          )
        )
        (export-landxml)
        """
        result = self.conn.send_lisp(lisp.strip())
        if isinstance(result, list):
            result = dict(result)
        return result or {}

    def _export_via_lisp(
        self, output_path, inc_surfaces, inc_alignments,
        inc_profiles, inc_parcels, surface_names, alignment_names,
    ) -> dict:
        """Construit le LandXML manuellement via LISP + Python."""

        # Collecter les données via LISP
        data = {}

        if inc_surfaces:
            data["surfaces"] = self._collect_surfaces_lisp(surface_names)
        if inc_alignments:
            data["alignments"] = self._collect_alignments_lisp(alignment_names)
        if inc_profiles:
            data["profiles"] = self._collect_profiles_lisp(alignment_names)
        if inc_parcels:
            data["parcels"] = self._collect_parcels_lisp()

        # Générer le fichier LandXML
        xml_path = self._write_landxml(output_path, data)

        return {
            "exported": output_path,
            "method": "python_landxml",
            "surfaces": len(data.get("surfaces", [])),
            "alignments": len(data.get("alignments", [])),
            "parcels": len(data.get("parcels", [])),
            "file_size_kb": round(Path(output_path).stat().st_size / 1024, 1) if Path(output_path).exists() else 0,
        }

    def _collect_surfaces_lisp(self, names_filter: list[str] | None) -> list[dict]:
        """Collecte les données des surfaces via LISP."""
        filter_expr = "T"
        if names_filter:
            quoted = " ".join([f'"{n}"' for n in names_filter])
            filter_expr = f'(member (vlax-get s \'Name) (list {quoted}))'

        lisp = f"""
        (defun get-surfaces (/ doc surfaces result s pts)
          (setq doc (vla-get-activedocument (vlax-get-acad-object)))
          (setq surfaces (vlax-get doc 'Surfaces))
          (setq result '())
          (vlax-for s surfaces
            (if {filter_expr}
              (setq result (cons
                (list
                  (cons "name" (vlax-get s 'Name))
                  (cons "min_z" (vlax-get s 'MinimumElevation))
                  (cons "max_z" (vlax-get s 'MaximumElevation))
                  (cons "mean_z" (vlax-get s 'MeanElevation))
                  (cons "area_2d" (vlax-get s 'Area2D))
                )
                result
              ))
            )
          )
          result
        )
        (get-surfaces)
        """
        try:
            return self.conn.send_lisp(lisp.strip()) or []
        except Exception:
            return []

    def _collect_alignments_lisp(self, names_filter: list[str] | None) -> list[dict]:
        """Collecte les alignements."""
        filter_expr = "T"
        if names_filter:
            quoted = " ".join([f'"{n}"' for n in names_filter])
            filter_expr = f'(member (vlax-get a \'Name) (list {quoted}))'

        lisp = f"""
        (defun get-aligns (/ doc aligns result a)
          (setq doc (vla-get-activedocument (vlax-get-acad-object)))
          (setq aligns (vlax-get doc 'Alignments))
          (setq result '())
          (vlax-for a aligns
            (if {filter_expr}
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
          )
          result
        )
        (get-aligns)
        """
        try:
            return self.conn.send_lisp(lisp.strip()) or []
        except Exception:
            return []

    def _collect_profiles_lisp(self, alignment_filter: list[str] | None) -> list[dict]:
        """Collecte les profils en long."""
        lisp = """
        (defun get-profiles (/ doc aligns result a profs p)
          (setq doc (vla-get-activedocument (vlax-get-acad-object)))
          (setq aligns (vlax-get doc 'Alignments))
          (setq result '())
          (vlax-for a aligns
            (setq profs (vlax-get a 'Profiles))
            (vlax-for p profs
              (setq result (cons
                (list
                  (cons "name" (vlax-get p 'Name))
                  (cons "alignment" (vlax-get a 'Name))
                  (cons "type" (vlax-get p 'ProfileType))
                )
                result
              ))
            )
          )
          result
        )
        (get-profiles)
        """
        try:
            return self.conn.send_lisp(lisp.strip()) or []
        except Exception:
            return []

    def _collect_parcels_lisp(self) -> list[dict]:
        """Collecte les parcelles."""
        lisp = """
        (defun get-parcels (/ doc sites result site parcels p)
          (setq doc (vla-get-activedocument (vlax-get-acad-object)))
          (setq sites (vlax-get doc 'Sites))
          (setq result '())
          (vlax-for site sites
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
          result
        )
        (get-parcels)
        """
        try:
            return self.conn.send_lisp(lisp.strip()) or []
        except Exception:
            return []

    def _write_landxml(self, output_path: str, data: dict) -> str:
        """Génère le fichier LandXML 1.2 à partir des données collectées."""
        now = datetime.now().isoformat()

        root = ET.Element("LandXML", {
            "xmlns": "http://www.landxml.org/schema/LandXML-1.2",
            "xmlns:xsi": "http://www.w3.org/2001/XMLSchema-instance",
            "version": "1.2",
            "date": now[:10],
            "time": now[11:19],
            "readOnly": "false",
            "language": "French",
        })

        # Project
        project = ET.SubElement(root, "Project", {"name": "autodesk-mcp export"})

        # Application
        ET.SubElement(root, "Application", {
            "name": "autodesk-mcp",
            "manufacturer": "Claude AI",
            "version": "1.0",
        })

        # Surfaces
        if data.get("surfaces"):
            surfs_el = ET.SubElement(root, "Surfaces")
            for srf in data["surfaces"]:
                name = srf.get("name", "Surface") if isinstance(srf, dict) else str(srf)
                ET.SubElement(surfs_el, "Surface", {
                    "name": name,
                    "desc": f"min={srf.get('min_z', 0):.3f} max={srf.get('max_z', 0):.3f}" if isinstance(srf, dict) else "",
                })

        # Alignments
        if data.get("alignments"):
            aligns_el = ET.SubElement(root, "Alignments")
            for al in data["alignments"]:
                if isinstance(al, dict):
                    name = al.get("name", "Alignment")
                    length = al.get("length", 0)
                    start_sta = al.get("start_station", 0)
                    al_el = ET.SubElement(aligns_el, "Alignment", {
                        "name": name,
                        "length": f"{length:.4f}",
                        "staStart": f"{start_sta:.4f}",
                        "desc": al.get("description", ""),
                    })

        # Parcels
        if data.get("parcels"):
            parcels_el = ET.SubElement(root, "Parcels")
            for p in data["parcels"]:
                if isinstance(p, dict):
                    ET.SubElement(parcels_el, "Parcel", {
                        "name": p.get("name", "Parcel"),
                        "area": f"{p.get('area', 0):.4f}",
                        "desc": f"Site: {p.get('site', '')}",
                    })

        # Écriture
        tree = ET.ElementTree(root)
        ET.indent(tree, space="  ")
        tree.write(output_path, encoding="UTF-8", xml_declaration=True)

        return output_path

    def _generate_minimal_landxml(self, output_path: str) -> dict:
        """LandXML minimal en mode headless."""
        self._write_landxml(output_path, {})
        return {
            "exported": output_path,
            "method": "headless_minimal",
            "note": "LandXML minimal généré (mode headless, aucune donnée Civil 3D)",
        }

    # ------------------------------------------------------------------
    # Export DWG
    # ------------------------------------------------------------------

    def export_dwg(
        self,
        output_path: str,
        version: str = "R2018",
    ) -> dict:
        """
        Sauvegarde le dessin en DWG.

        Args:
            output_path: Chemin de sortie (.dwg).
            version: Version DWG ('R2010', 'R2013', 'R2018', 'R2023').
        """
        if self.conn.is_headless:
            return {"exported": output_path, "mode": "headless"}

        version_map = {
            "R2010": 24, "R2013": 27, "R2018": 32, "R2023": 37,
        }
        ver_code = version_map.get(version, 32)

        try:
            Path(output_path).parent.mkdir(parents=True, exist_ok=True)
            self.conn.doc.SaveAs(output_path, ver_code)
            size = Path(output_path).stat().st_size if Path(output_path).exists() else 0
            return {
                "exported": output_path,
                "format": f"DWG {version}",
                "size_kb": round(size / 1024, 1),
            }
        except Exception as e:
            raise RuntimeError(f"Erreur export DWG : {e}") from e

    def export_pdf(
        self,
        output_path: str,
        page_setup: str = "ISO A3",
        scale: float = 1000.0,
    ) -> dict:
        """
        Exporte le dessin en PDF via la commande PLOT AutoCAD.

        Args:
            output_path: Chemin de sortie (.pdf).
            page_setup: Format de page ('ISO A4', 'ISO A3', 'ISO A1').
            scale: Échelle d'impression (1:1000 par défaut).
        """
        if self.conn.is_headless:
            return {"exported": output_path, "mode": "headless"}

        lisp = f"""
        (defun export-pdf (/ doc plot-info)
          (setq doc (vla-get-activedocument (vlax-get-acad-object)))
          (setq plot-info (vla-get-plot doc))
          (vla-put-configname plot-info "DWG To PDF.pc3")
          (vla-put-canonicalmedianame plot-info "{page_setup}")
          (vla-put-plottofile plot-info :vlax-true)
          (vla-put-plotfilename plot-info "{output_path.replace(chr(92), '/')}")
          (vla-plotandwait doc)
          (list (cons "exported" "{output_path}") (cons "success" 1))
        )
        (export-pdf)
        """
        try:
            result = self.conn.send_lisp(lisp.strip())
            return {
                "exported": output_path,
                "format": "PDF",
                "page_setup": page_setup,
                "result": result,
            }
        except Exception as e:
            # Fallback : commande PLOT
            try:
                self.conn.send_command(f'PLOT YES "" "" "" "" "" "" "" "" "" Y')
                return {"exported": output_path, "format": "PDF", "method": "command"}
            except Exception as e2:
                return {"exported": output_path, "error": str(e2)}

    # ------------------------------------------------------------------
    # Export complet du projet
    # ------------------------------------------------------------------

    def export_project(
        self,
        output_dir: str,
        project_name: str,
        formats: list[str] | None = None,
    ) -> dict:
        """
        Exporte le projet complet dans plusieurs formats simultanément.

        Args:
            output_dir: Répertoire de sortie.
            project_name: Nom du projet (utilisé dans les noms de fichiers).
            formats: Liste de formats ['landxml', 'dwg', 'dxf', 'pdf']. Tous par défaut.
        """
        formats = formats or ["landxml", "dwg", "dxf"]
        out = Path(output_dir)
        out.mkdir(parents=True, exist_ok=True)

        results = {}

        if "landxml" in formats:
            path = str(out / f"{project_name}.xml")
            results["landxml"] = self.export_landxml(path)

        if "dwg" in formats:
            path = str(out / f"{project_name}.dwg")
            results["dwg"] = self.export_dwg(path)

        if "dxf" in formats:
            from ..gis.shp import ShapefileTools
            path = str(out / f"{project_name}.dxf")
            results["dxf"] = ShapefileTools(self.conn, {}).export_to_dxf(path)

        if "pdf" in formats:
            path = str(out / f"{project_name}.pdf")
            results["pdf"] = self.export_pdf(path)

        return {
            "project": project_name,
            "output_dir": output_dir,
            "exports": results,
            "files": {
                fmt: str(out / f"{project_name}.{_ext(fmt)}")
                for fmt in formats
            },
        }


def _ext(fmt: str) -> str:
    return {"landxml": "xml", "dwg": "dwg", "dxf": "dxf", "pdf": "pdf"}.get(fmt, fmt)
