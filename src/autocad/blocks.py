"""
Gestion des blocs et attributs (BIM léger) : insertion, extraction,
manipulation des blocs AutoCAD / Civil 3D.
"""
from __future__ import annotations

import math
from typing import Any

import structlog

log = structlog.get_logger(__name__)


def _pt(x: float, y: float, z: float = 0.0):
    import win32com.client as win32
    return win32.VARIANT(win32.pythoncom.VT_ARRAY | win32.pythoncom.VT_R8, [x, y, z])


class BlockTools:
    """Outils de gestion des blocs AutoCAD."""

    def __init__(self, conn):
        self.conn = conn

    def insert_block(
        self,
        block_name: str,
        x: float,
        y: float,
        z: float = 0.0,
        x_scale: float = 1.0,
        y_scale: float = 1.0,
        z_scale: float = 1.0,
        rotation: float = 0.0,
        layer: str | None = None,
        attributes: dict[str, str] | None = None,
    ) -> dict:
        """Insère un bloc avec attributs optionnels."""
        if self.conn.is_headless:
            return {
                "type": "block_ref",
                "name": block_name,
                "position": [x, y, z],
                "mode": "headless",
            }

        try:
            ref = self.conn.model.InsertBlock(
                _pt(x, y, z),
                block_name,
                x_scale,
                y_scale,
                z_scale,
                math.radians(rotation),
            )
            if layer:
                ref.Layer = layer

            if attributes:
                for attr_ref in ref.GetAttributes():
                    tag = attr_ref.TagString.upper()
                    if tag in attributes:
                        attr_ref.TextString = str(attributes[tag])

            return {
                "type": "block_ref",
                "handle": ref.Handle,
                "name": block_name,
                "position": [x, y, z],
                "scale": [x_scale, y_scale, z_scale],
                "rotation": rotation,
                "attributes": attributes or {},
            }
        except Exception as e:
            raise RuntimeError(f"Erreur insertion bloc '{block_name}' : {e}") from e

    def create_block(
        self,
        name: str,
        base_x: float = 0.0,
        base_y: float = 0.0,
        base_z: float = 0.0,
    ) -> dict:
        """Crée une définition de bloc vide."""
        if self.conn.is_headless:
            return {"type": "block_def", "name": name, "mode": "headless"}

        try:
            block_def = self.conn.doc.Blocks.Add(_pt(base_x, base_y, base_z), name)
            return {
                "type": "block_def",
                "name": name,
                "base_point": [base_x, base_y, base_z],
            }
        except Exception as e:
            raise RuntimeError(f"Erreur création bloc '{name}' : {e}") from e

    def list_blocks(self) -> list[dict]:
        """Liste toutes les définitions de blocs du dessin."""
        if self.conn.is_headless:
            return []

        blocks = self.conn.doc.Blocks
        result = []
        for i in range(blocks.Count):
            try:
                b = blocks.Item(i)
                if not b.Name.startswith("*"):  # Ignore model/paper space
                    result.append({
                        "name": b.Name,
                        "entities_count": b.Count,
                        "is_xref": b.IsXRef,
                    })
            except Exception:
                continue
        return result

    def extract_attributes(
        self,
        block_name: str | None = None,
        layer: str | None = None,
    ) -> list[dict]:
        """Extrait les attributs de toutes les insertions de blocs."""
        if self.conn.is_headless:
            return []

        results = []
        model = self.conn.model
        for i in range(model.Count):
            try:
                ent = model.Item(i)
                if ent.ObjectName != "AcDbBlockReference":
                    continue
                if block_name and ent.Name != block_name:
                    continue
                if layer and ent.Layer != layer:
                    continue

                row = {
                    "handle": ent.Handle,
                    "block": ent.Name,
                    "layer": ent.Layer,
                    "position": list(ent.InsertionPoint),
                    "attributes": {},
                }
                for attr in ent.GetAttributes():
                    row["attributes"][attr.TagString] = attr.TextString

                results.append(row)
            except Exception:
                continue
        return results

    def update_attributes(
        self,
        handle: str,
        attributes: dict[str, str],
    ) -> dict:
        """Met à jour les attributs d'une insertion de bloc."""
        if self.conn.is_headless:
            return {"updated": handle, "attributes": attributes}

        model = self.conn.model
        for i in range(model.Count):
            try:
                ent = model.Item(i)
                if ent.Handle != handle:
                    continue
                for attr in ent.GetAttributes():
                    tag = attr.TagString.upper()
                    if tag in attributes:
                        attr.TextString = str(attributes[tag])
                return {"handle": handle, "updated": list(attributes.keys()), "success": True}
            except Exception:
                continue
        return {"handle": handle, "success": False, "error": "Handle introuvable"}

    def explode_block(self, handle: str) -> dict:
        """Explose une insertion de bloc en entités individuelles."""
        if self.conn.is_headless:
            return {"exploded": handle}

        model = self.conn.model
        for i in range(model.Count):
            try:
                ent = model.Item(i)
                if ent.Handle != handle:
                    continue
                exploded = ent.Explode()
                ent.Delete()
                return {
                    "handle": handle,
                    "exploded_count": len(exploded),
                    "success": True,
                }
            except Exception as e:
                return {"handle": handle, "success": False, "error": str(e)}
        return {"handle": handle, "success": False, "error": "Handle introuvable"}

    def get_block_count(self, block_name: str) -> dict:
        """Compte les insertions d'un bloc dans le dessin."""
        if self.conn.is_headless:
            return {"block": block_name, "count": 0}

        count = 0
        model = self.conn.model
        for i in range(model.Count):
            try:
                ent = model.Item(i)
                if ent.ObjectName == "AcDbBlockReference" and ent.Name == block_name:
                    count += 1
            except Exception:
                continue
        return {"block": block_name, "count": count}

    def xref_attach(
        self,
        file_path: str,
        x: float = 0.0,
        y: float = 0.0,
        z: float = 0.0,
        scale: float = 1.0,
        overlay: bool = False,
    ) -> dict:
        """Attache un fichier externe (XREF)."""
        if self.conn.is_headless:
            return {"type": "xref", "file": file_path, "mode": "headless"}

        try:
            xref_type = 1 if overlay else 0  # 0=Attached, 1=Overlay
            block = self.conn.doc.AttachExternalReference(
                file_path, file_path.split("/")[-1].split("\\")[-1],
                _pt(x, y, z), scale, scale, scale, 0.0, False, xref_type
            )
            return {
                "type": "xref",
                "file": file_path,
                "handle": block.Handle,
                "position": [x, y, z],
                "overlay": overlay,
            }
        except Exception as e:
            raise RuntimeError(f"Erreur XREF : {e}") from e
