"""
Audit, contrôle qualité et diagnostic des dessins AutoCAD / Civil 3D / Map 3D.
Vérification de normes, détection d'erreurs, nettoyage du dessin.
"""
from __future__ import annotations

import math
from collections import defaultdict
from pathlib import Path
from typing import Any

import structlog

log = structlog.get_logger(__name__)


class AuditTools:
    """Contrôle qualité et audit des dessins AutoCAD."""

    def __init__(self, conn, config: dict):
        self.conn = conn
        self.layer_standards: dict = config.get("layers", {}).get("standards", {})

    # ------------------------------------------------------------------
    # 1. Audit global du dessin
    # ------------------------------------------------------------------

    def full_audit(self) -> dict:
        """
        Audit complet : parcourt toutes les catégories de contrôle.
        Retourne un rapport structuré avec score de qualité.
        """
        report = {
            "drawing": self._audit_drawing_info(),
            "layers": self._audit_layers(),
            "entities": self._audit_entities(),
            "duplicates": self._find_duplicates(),
            "empty_layers": self._find_empty_layers(),
            "orphan_texts": self._find_orphan_texts(),
            "blocks": self._audit_blocks(),
            "geometry": self._audit_geometry(),
        }

        # Calcul du score de qualité (0-100)
        issues = sum(len(v.get("issues", [])) for v in report.values() if isinstance(v, dict))
        warnings = sum(len(v.get("warnings", [])) for v in report.values() if isinstance(v, dict))
        report["summary"] = {
            "total_issues": issues,
            "total_warnings": warnings,
            "quality_score": max(0, 100 - issues * 10 - warnings * 3),
            "passed": issues == 0,
        }
        return report

    def _audit_drawing_info(self) -> dict:
        """Vérifie les informations de base du dessin."""
        issues = []
        warnings = []
        info = {}

        if self.conn.is_headless:
            return {"info": {}, "issues": [], "warnings": [], "mode": "headless"}

        try:
            doc = self.conn.doc
            full_name = doc.FullName
            saved = doc.Saved
            units = doc.GetVariable("INSUNITS")

            info = {
                "file": full_name or "Sans titre",
                "saved": saved,
                "units": units,
                "units_name": _units_name(units),
            }

            if not full_name:
                warnings.append("Le dessin n'a pas encore été enregistré")
            if not saved:
                warnings.append("Il y a des modifications non enregistrées")
            if units == 0:
                issues.append("INSUNITS = 0 : unités non définies — risque de problèmes d'échelle")
            elif units not in (4, 6):  # 4=mm, 6=m
                warnings.append(f"INSUNITS = {units} ({_units_name(units)}) : recommandé m ou mm")

        except Exception as e:
            issues.append(f"Erreur lecture infos dessin : {e}")

        return {"info": info, "issues": issues, "warnings": warnings}

    # ------------------------------------------------------------------
    # 2. Audit des calques
    # ------------------------------------------------------------------

    def _audit_layers(self) -> dict:
        """Vérifie la conformité des calques."""
        issues = []
        warnings = []
        details = []

        if self.conn.is_headless:
            return {"issues": [], "warnings": [], "details": []}

        try:
            layers = self.conn.doc.Layers
            for i in range(layers.Count):
                layer = layers.Item(i)
                name = layer.Name
                info = {"name": name, "color": layer.color, "on": layer.LayerOn, "frozen": layer.Freeze}

                if name == "0" and layer.color != 7:
                    warnings.append(f"Calque '0' : couleur modifiée (ACI {layer.color})")
                if name.startswith("*"):
                    continue  # model/paper space
                if name.lower() == "defpoints":
                    continue

                # Vérifier si le calque est inconnu (non standard)
                if self.layer_standards and name not in self.layer_standards and name != "0":
                    info["non_standard"] = True
                    warnings.append(f"Calque '{name}' non répertorié dans les standards")

                details.append(info)

        except Exception as e:
            issues.append(f"Erreur audit calques : {e}")

        return {"count": len(details), "details": details, "issues": issues, "warnings": warnings}

    # ------------------------------------------------------------------
    # 3. Audit des entités
    # ------------------------------------------------------------------

    def _audit_entities(self) -> dict:
        """Analyse les entités du dessin."""
        if self.conn.is_headless:
            return {"issues": [], "warnings": [], "counts": {}}

        issues = []
        warnings = []
        counts: dict[str, int] = defaultdict(int)
        layer0_entities = 0
        byblock_entities = 0
        zero_length = 0

        try:
            model = self.conn.model
            for i in range(model.Count):
                try:
                    ent = model.Item(i)
                    obj_type = ent.ObjectName.replace("AcDb", "")
                    counts[obj_type] += 1

                    if ent.Layer == "0":
                        layer0_entities += 1
                    if hasattr(ent, "color") and ent.color == 0:  # ByBlock
                        byblock_entities += 1

                    # Vérifier longueur nulle
                    if obj_type in ("Line", "Polyline", "LWPolyline"):
                        try:
                            if hasattr(ent, "Length") and ent.Length < 1e-9:
                                zero_length += 1
                        except Exception:
                            pass

                except Exception:
                    continue

            total = sum(counts.values())
            if layer0_entities > 5:
                warnings.append(
                    f"{layer0_entities} entité(s) sur le calque '0' — "
                    "recommandé : utiliser des calques nommés"
                )
            if byblock_entities > 0:
                warnings.append(f"{byblock_entities} entité(s) avec couleur PARBLOC (ByBlock) hors bloc")
            if zero_length > 0:
                issues.append(f"{zero_length} entité(s) de longueur nulle détectée(s)")

        except Exception as e:
            issues.append(f"Erreur audit entités : {e}")
            counts = {}
            total = 0

        return {
            "total": total,
            "counts": dict(counts),
            "layer0_entities": layer0_entities,
            "zero_length": zero_length,
            "issues": issues,
            "warnings": warnings,
        }

    # ------------------------------------------------------------------
    # 4. Doublons
    # ------------------------------------------------------------------

    def _find_duplicates(self) -> dict:
        """Détecte les entités géométriquement dupliquées (même position/taille)."""
        if self.conn.is_headless:
            return {"duplicates": [], "count": 0}

        seen = {}
        duplicates = []

        try:
            model = self.conn.model
            for i in range(model.Count):
                try:
                    ent = model.Item(i)
                    key = _entity_signature(ent)
                    if key in seen:
                        duplicates.append({
                            "handle": ent.Handle,
                            "duplicate_of": seen[key],
                            "type": ent.ObjectName,
                            "layer": ent.Layer,
                        })
                    else:
                        seen[key] = ent.Handle
                except Exception:
                    continue
        except Exception as e:
            return {"error": str(e), "duplicates": [], "count": 0}

        return {
            "count": len(duplicates),
            "duplicates": duplicates[:50],  # Limiter à 50
            "issues": [f"{len(duplicates)} doublon(s) détecté(s)"] if duplicates else [],
            "warnings": [],
        }

    # ------------------------------------------------------------------
    # 5. Calques vides
    # ------------------------------------------------------------------

    def _find_empty_layers(self) -> dict:
        """Trouve les calques sans aucune entité."""
        if self.conn.is_headless:
            return {"empty_layers": [], "count": 0}

        layer_usage: dict[str, int] = defaultdict(int)
        warnings = []

        try:
            model = self.conn.model
            for i in range(model.Count):
                try:
                    layer_usage[model.Item(i).Layer] += 1
                except Exception:
                    continue

            all_layers = []
            layers = self.conn.doc.Layers
            for i in range(layers.Count):
                try:
                    name = layers.Item(i).Name
                    if not name.startswith("*"):
                        all_layers.append(name)
                except Exception:
                    continue

            empty = [name for name in all_layers if layer_usage.get(name, 0) == 0]
            if empty:
                warnings.append(f"{len(empty)} calque(s) vide(s) : {', '.join(empty[:10])}")

        except Exception as e:
            return {"error": str(e), "empty_layers": [], "count": 0}

        return {
            "count": len(empty),
            "empty_layers": empty,
            "issues": [],
            "warnings": warnings,
        }

    # ------------------------------------------------------------------
    # 6. Textes orphelins / hors limites
    # ------------------------------------------------------------------

    def _find_orphan_texts(self) -> dict:
        """Détecte les textes vides ou très courts."""
        if self.conn.is_headless:
            return {"issues": [], "warnings": []}

        empty_texts = []
        warnings = []
        try:
            model = self.conn.model
            for i in range(model.Count):
                try:
                    ent = model.Item(i)
                    if ent.ObjectName in ("AcDbText", "AcDbMText"):
                        text_str = ent.TextString if hasattr(ent, "TextString") else ""
                        if not text_str.strip():
                            empty_texts.append({"handle": ent.Handle, "layer": ent.Layer})
                except Exception:
                    continue

            if empty_texts:
                warnings.append(f"{len(empty_texts)} texte(s) vide(s) détecté(s)")

        except Exception as e:
            return {"error": str(e), "issues": [], "warnings": []}

        return {
            "empty_texts": empty_texts,
            "count": len(empty_texts),
            "issues": [],
            "warnings": warnings,
        }

    # ------------------------------------------------------------------
    # 7. Audit des blocs
    # ------------------------------------------------------------------

    def _audit_blocks(self) -> dict:
        """Vérifie les définitions et insertions de blocs."""
        if self.conn.is_headless:
            return {"issues": [], "warnings": []}

        issues = []
        warnings = []
        blocks_info = []

        try:
            doc = self.conn.doc
            blocks = doc.Blocks

            xref_blocks = []
            empty_blocks = []

            for i in range(blocks.Count):
                try:
                    b = blocks.Item(i)
                    if b.Name.startswith("*"):
                        continue
                    info = {"name": b.Name, "count": b.Count, "xref": b.IsXRef}
                    if b.IsXRef:
                        xref_blocks.append(b.Name)
                    if b.Count == 0 and not b.IsXRef:
                        empty_blocks.append(b.Name)
                    blocks_info.append(info)
                except Exception:
                    continue

            if empty_blocks:
                warnings.append(f"Blocs vides (non utilisés) : {', '.join(empty_blocks[:10])}")
            if xref_blocks:
                warnings.append(f"Références externes (XREF) : {', '.join(xref_blocks[:5])}")

        except Exception as e:
            issues.append(f"Erreur audit blocs : {e}")

        return {
            "blocks": blocks_info,
            "count": len(blocks_info),
            "issues": issues,
            "warnings": warnings,
        }

    # ------------------------------------------------------------------
    # 8. Audit géométrique
    # ------------------------------------------------------------------

    def _audit_geometry(self) -> dict:
        """Vérifie les problèmes géométriques courants."""
        if self.conn.is_headless:
            return {"issues": [], "warnings": []}

        issues = []
        warnings = []
        unclosed_poly = 0
        very_short = 0

        try:
            model = self.conn.model
            for i in range(model.Count):
                try:
                    ent = model.Item(i)
                    if ent.ObjectName in ("AcDbPolyline", "AcDb2dPolyline"):
                        if not ent.Closed and ent.Length < 1.0:
                            very_short += 1
                    if ent.ObjectName == "AcDbLine":
                        if ent.Length < 0.001:
                            very_short += 1
                except Exception:
                    continue

            if very_short > 0:
                warnings.append(f"{very_short} entité(s) très courte(s) (< 1mm)")

        except Exception as e:
            issues.append(f"Erreur audit géométrie : {e}")

        return {
            "issues": issues,
            "warnings": warnings,
            "very_short_entities": very_short,
        }

    # ------------------------------------------------------------------
    # Contrôles ciblés
    # ------------------------------------------------------------------

    def check_layer_standards(self) -> dict:
        """
        Vérifie que le dessin respecte les calques standards définis en configuration.
        Rapport détaillé : calques manquants, couleurs incorrectes.
        """
        if self.conn.is_headless:
            return {"missing": list(self.layer_standards.keys()), "incorrect": []}

        if not self.layer_standards:
            return {"message": "Aucun standard de calque défini dans config.json"}

        missing = []
        incorrect = []
        existing_layers = {}

        try:
            layers = self.conn.doc.Layers
            for i in range(layers.Count):
                try:
                    l = layers.Item(i)
                    existing_layers[l.Name] = {"color": l.color, "linetype": l.Linetype}
                except Exception:
                    continue
        except Exception as e:
            return {"error": str(e)}

        for name, expected in self.layer_standards.items():
            if name not in existing_layers:
                missing.append({"name": name, "expected": expected})
            else:
                actual = existing_layers[name]
                issues_here = []
                if actual["color"] != expected.get("color"):
                    issues_here.append(
                        f"couleur: attendu {expected.get('color')}, actuel {actual['color']}"
                    )
                if actual["linetype"].upper() != expected.get("linetype", "").upper():
                    issues_here.append(
                        f"linetype: attendu {expected.get('linetype')}, actuel {actual['linetype']}"
                    )
                if issues_here:
                    incorrect.append({"name": name, "issues": issues_here})

        return {
            "total_standards": len(self.layer_standards),
            "missing": missing,
            "incorrect": incorrect,
            "conformity_percent": round(
                100 * (len(self.layer_standards) - len(missing) - len(incorrect))
                / max(len(self.layer_standards), 1),
                1,
            ),
            "passed": len(missing) == 0 and len(incorrect) == 0,
        }

    def check_coordinate_system(self) -> dict:
        """Vérifie que le dessin a un système de coordonnées assigné."""
        if self.conn.is_headless:
            return {"crs_assigned": False, "mode": "headless"}

        try:
            units = self.conn.doc.GetVariable("INSUNITS")
            result = {"insunits": units, "units_name": _units_name(units)}

            # Lire le CRS Map 3D/Civil 3D via plusieurs méthodes
            crs = None
            for varname in ("MAPCRSNAME", "MAPCRS", "MAPCOORDINATESYSTEM"):
                try:
                    val = self.conn.doc.GetVariable(varname)
                    if val and str(val).strip() not in ("", "nil", "None"):
                        crs = str(val).strip()
                        break
                except Exception:
                    pass
            if not crs:
                for expr in ('(getvar "MAPCRSNAME")', "(mapcsgetcurrent)"):
                    try:
                        val = self.conn.send_lisp(expr)
                        if val and str(val).strip() not in ("", "nil", "None"):
                            crs = str(val).strip()
                            break
                    except Exception:
                        pass
            result["crs_name"] = crs
            result["crs_assigned"] = bool(crs)

            if not result["crs_assigned"]:
                result["recommendation"] = (
                    "Utiliser assign_coordinate_system pour définir le CRS du dessin"
                )

            return result
        except Exception as e:
            return {"error": str(e), "crs_assigned": False}

    def check_block_attributes_completeness(
        self,
        block_name: str,
        required_attributes: list[str],
    ) -> dict:
        """
        Vérifie que toutes les insertions d'un bloc ont les attributs requis renseignés.

        Args:
            block_name: Nom du bloc à contrôler.
            required_attributes: Liste des tags d'attributs obligatoires.
        """
        if self.conn.is_headless:
            return {"block": block_name, "mode": "headless"}

        ok = []
        missing_attrs = []
        empty_attrs = []

        try:
            model = self.conn.model
            for i in range(model.Count):
                try:
                    ent = model.Item(i)
                    if ent.ObjectName != "AcDbBlockReference" or ent.Name != block_name:
                        continue

                    attrs = {a.TagString.upper(): a.TextString for a in ent.GetAttributes()}
                    handle = ent.Handle

                    missing = [r for r in required_attributes if r.upper() not in attrs]
                    empty = [r for r in required_attributes if r.upper() in attrs and not attrs[r.upper()].strip()]

                    if missing:
                        missing_attrs.append({"handle": handle, "missing": missing})
                    elif empty:
                        empty_attrs.append({"handle": handle, "empty": empty})
                    else:
                        ok.append(handle)

                except Exception:
                    continue
        except Exception as e:
            return {"block": block_name, "error": str(e)}

        return {
            "block": block_name,
            "required_attributes": required_attributes,
            "total_insertions": len(ok) + len(missing_attrs) + len(empty_attrs),
            "complete": len(ok),
            "missing_attributes": missing_attrs,
            "empty_attributes": empty_attrs,
            "passed": len(missing_attrs) == 0 and len(empty_attrs) == 0,
        }

    def find_entities_outside_extents(
        self,
        min_x: float, min_y: float,
        max_x: float, max_y: float,
    ) -> dict:
        """
        Trouve les entités situées en dehors d'une emprise géographique.

        Args:
            min_x, min_y: Coin bas-gauche de la zone valide.
            max_x, max_y: Coin haut-droit de la zone valide.
        """
        if self.conn.is_headless:
            return {"outside": [], "count": 0}

        outside = []
        try:
            model = self.conn.model
            for i in range(model.Count):
                try:
                    ent = model.Item(i)
                    pos = _entity_position(ent)
                    if pos and (
                        pos[0] < min_x or pos[0] > max_x or
                        pos[1] < min_y or pos[1] > max_y
                    ):
                        outside.append({
                            "handle": ent.Handle,
                            "type": ent.ObjectName,
                            "layer": ent.Layer,
                            "position": pos,
                        })
                except Exception:
                    continue
        except Exception as e:
            return {"error": str(e), "outside": [], "count": 0}

        return {
            "extents": [min_x, min_y, max_x, max_y],
            "count": len(outside),
            "outside": outside,
            "issues": [f"{len(outside)} entité(s) hors emprise"] if outside else [],
            "warnings": [],
        }

    # ------------------------------------------------------------------
    # Nettoyage
    # ------------------------------------------------------------------

    def purge_drawing(self) -> dict:
        """Lance la commande PURGER pour supprimer les éléments inutilisés."""
        if self.conn.is_headless:
            return {"purged": False, "mode": "headless"}
        try:
            self.conn.send_command("PURGE A  N")  # Purge All, No confirmation
            return {"purged": True, "command": "PURGE"}
        except Exception as e:
            return {"purged": False, "error": str(e)}

    def audit_and_fix(self) -> dict:
        """Lance la commande VERIF (AUDIT) AutoCAD pour corriger les erreurs internes."""
        if self.conn.is_headless:
            return {"audited": False, "mode": "headless"}
        try:
            self.conn.send_command("VERIF O")  # AUDIT Yes (corriger)
            return {"audited": True, "command": "VERIF"}
        except Exception:
            try:
                self.conn.send_command("AUDIT Y")
                return {"audited": True, "command": "AUDIT"}
            except Exception as e:
                return {"audited": False, "error": str(e)}

    def delete_empty_texts(self) -> dict:
        """Supprime tous les textes vides du dessin."""
        if self.conn.is_headless:
            return {"deleted": 0}

        deleted = 0
        to_delete = []
        try:
            model = self.conn.model
            for i in range(model.Count):
                try:
                    ent = model.Item(i)
                    if ent.ObjectName in ("AcDbText", "AcDbMText"):
                        if not ent.TextString.strip():
                            to_delete.append(ent)
                except Exception:
                    continue

            for ent in to_delete:
                try:
                    ent.Delete()
                    deleted += 1
                except Exception:
                    pass

        except Exception as e:
            return {"deleted": deleted, "error": str(e)}

        return {"deleted": deleted}

    def delete_duplicate_entities(self, dry_run: bool = True) -> dict:
        """
        Supprime les entités dupliquées.

        Args:
            dry_run: Si True, liste seulement sans supprimer.
        """
        dups_report = self._find_duplicates()
        duplicates = dups_report.get("duplicates", [])

        if dry_run or not duplicates:
            return {
                "count": len(duplicates),
                "duplicates": duplicates,
                "dry_run": dry_run,
                "deleted": 0,
            }

        deleted = 0
        try:
            model = self.conn.model
            handles_to_delete = {d["handle"] for d in duplicates}
            for i in range(model.Count - 1, -1, -1):
                try:
                    ent = model.Item(i)
                    if ent.Handle in handles_to_delete:
                        ent.Delete()
                        deleted += 1
                except Exception:
                    continue
        except Exception as e:
            return {"deleted": deleted, "error": str(e)}

        return {
            "count": len(duplicates),
            "deleted": deleted,
            "dry_run": False,
        }

    def fix_layer_standards(self) -> dict:
        """Corrige automatiquement les calques non conformes aux standards."""
        if self.conn.is_headless:
            return {"fixed": [], "mode": "headless"}

        if not self.layer_standards:
            return {"message": "Aucun standard défini"}

        from .layers import LayerTools
        layer_tools = LayerTools(self.conn, {"layers": {"standards": self.layer_standards}})

        fixed = []
        created = []
        try:
            layers = self.conn.doc.Layers
            existing = {}
            for i in range(layers.Count):
                try:
                    l = layers.Item(i)
                    existing[l.Name] = l
                except Exception:
                    continue

            for name, expected in self.layer_standards.items():
                if name not in existing:
                    layer_tools.create_layer(
                        name,
                        color=expected.get("color", 7),
                        linetype=expected.get("linetype", "Continuous"),
                        description=expected.get("description", ""),
                    )
                    created.append(name)
                else:
                    layer = existing[name]
                    changed = []
                    if layer.color != expected.get("color", layer.color):
                        layer.color = expected["color"]
                        changed.append(f"couleur -> {expected['color']}")
                    if changed:
                        fixed.append({"name": name, "changes": changed})

        except Exception as e:
            return {"error": str(e), "fixed": fixed, "created": created}

        return {
            "created": created,
            "fixed": fixed,
            "total_changes": len(created) + len(fixed),
        }


# ------------------------------------------------------------------
# Utilitaires internes
# ------------------------------------------------------------------

def _units_name(code: int) -> str:
    names = {
        0: "Non défini", 1: "pouces", 2: "pieds", 3: "miles",
        4: "millimètres", 5: "centimètres", 6: "mètres", 7: "kilomètres",
        8: "microinches", 9: "mils", 10: "yards", 11: "angströms",
        12: "nanomètres", 13: "microns", 14: "décimètres",
        15: "décamètres", 16: "hectomètres", 17: "gigamètres",
        18: "unités astronomiques", 19: "années-lumière", 20: "parsecs",
    }
    return names.get(code, f"code {code}")


def _entity_signature(ent) -> str:
    """Calcule une signature de l'entité pour détecter les doublons."""
    try:
        obj_type = ent.ObjectName
        layer = ent.Layer
        pos = _entity_position(ent)
        if pos:
            return f"{obj_type}|{layer}|{pos[0]:.3f}|{pos[1]:.3f}"
        return f"{obj_type}|{layer}|?"
    except Exception:
        return "?"


def _entity_position(ent) -> list[float] | None:
    """Retourne la position principale d'une entité."""
    try:
        if hasattr(ent, "InsertionPoint"):
            return list(ent.InsertionPoint[:2])
        if hasattr(ent, "Center"):
            return list(ent.Center[:2])
        if hasattr(ent, "StartPoint"):
            return list(ent.StartPoint[:2])
        if hasattr(ent, "Coordinates"):
            return list(ent.Coordinates[:2])
    except Exception:
        pass
    return None
