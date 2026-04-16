"""
Gestion des calques (layers) AutoCAD / Civil 3D / Map 3D.
"""
from __future__ import annotations

import structlog

log = structlog.get_logger(__name__)

# Palette ACI (AutoCAD Color Index)
COLOR_NAMES = {
    "rouge": 1, "jaune": 2, "vert": 3, "cyan": 4, "bleu": 5,
    "magenta": 6, "blanc": 7, "gris": 8, "gris_clair": 9,
    "red": 1, "yellow": 2, "green": 3, "blue": 5, "white": 7, "gray": 8,
}


class LayerTools:
    """Gestion des calques AutoCAD."""

    def __init__(self, conn, config: dict):
        self.conn = conn
        self.layer_standards: dict = config.get("layers", {}).get("standards", {})

    def create_layer(
        self,
        name: str,
        color: int | str = 7,
        linetype: str = "Continuous",
        lineweight: float = 0.25,
        description: str = "",
        on: bool = True,
        freeze: bool = False,
        locked: bool = False,
    ) -> dict:
        """Crée un calque ou récupère l'existant."""
        color_index = COLOR_NAMES.get(str(color).lower(), int(color) if str(color).isdigit() else 7)

        if self.conn.is_headless:
            return self._headless_create(name, color_index, linetype)

        layers = self.conn.doc.Layers
        try:
            layer = layers.Item(name)
            created = False
        except Exception:
            layer = layers.Add(name)
            created = True

        layer.color = color_index
        layer.Linetype = linetype
        layer.LayerOn = on
        layer.Freeze = freeze
        layer.Lock = locked

        return {
            "name": name,
            "color": color_index,
            "linetype": linetype,
            "created": created,
            "on": on,
            "freeze": freeze,
            "locked": locked,
        }

    def set_current_layer(self, name: str) -> dict:
        """Définit le calque actif."""
        if self.conn.is_headless:
            return {"current_layer": name, "mode": "headless"}

        try:
            layer = self.conn.doc.Layers.Item(name)
        except Exception:
            layer = self.conn.doc.Layers.Add(name)

        self.conn.doc.ActiveLayer = layer
        return {"current_layer": name}

    def delete_layer(self, name: str, move_entities_to: str = "0") -> dict:
        """Supprime un calque (déplace les entités sur un autre calque)."""
        if self.conn.is_headless:
            return {"deleted": name}

        # Déplacer les entités du calque vers le calque cible
        model = self.conn.model
        for i in range(model.Count):
            try:
                ent = model.Item(i)
                if ent.Layer == name:
                    ent.Layer = move_entities_to
            except Exception:
                continue

        try:
            self.conn.doc.Layers.Item(name).Delete()
            return {"deleted": name, "success": True}
        except Exception as e:
            return {"deleted": name, "success": False, "error": str(e)}

    def list_layers(self) -> list[dict]:
        """Liste tous les calques du dessin."""
        if self.conn.is_headless:
            return [{"name": k, **v} for k, v in self.layer_standards.items()]

        layers = self.conn.doc.Layers
        result = []
        for i in range(layers.Count):
            try:
                l = layers.Item(i)
                result.append({
                    "name": l.Name,
                    "color": l.color,
                    "linetype": l.Linetype,
                    "on": l.LayerOn,
                    "freeze": l.Freeze,
                    "locked": l.Lock,
                })
            except Exception:
                continue
        return result

    def rename_layer(self, old_name: str, new_name: str) -> dict:
        """Renomme un calque."""
        if self.conn.is_headless:
            return {"renamed": f"{old_name} -> {new_name}"}

        try:
            layer = self.conn.doc.Layers.Item(old_name)
            layer.Name = new_name
            return {"old": old_name, "new": new_name, "success": True}
        except Exception as e:
            return {"old": old_name, "new": new_name, "success": False, "error": str(e)}

    def toggle_layer(self, name: str, on: bool | None = None) -> dict:
        """Active/désactive un calque."""
        if self.conn.is_headless:
            return {"layer": name, "toggled": True}

        try:
            layer = self.conn.doc.Layers.Item(name)
            new_state = not layer.LayerOn if on is None else on
            layer.LayerOn = new_state
            return {"layer": name, "on": new_state}
        except Exception as e:
            return {"layer": name, "error": str(e)}

    def freeze_layer(self, name: str, freeze: bool = True) -> dict:
        """Gèle / dégèle un calque."""
        if self.conn.is_headless:
            return {"layer": name, "frozen": freeze}

        try:
            layer = self.conn.doc.Layers.Item(name)
            layer.Freeze = freeze
            return {"layer": name, "frozen": freeze}
        except Exception as e:
            return {"layer": name, "error": str(e)}

    def setup_standard_layers(self) -> dict:
        """Crée tous les calques standards définis dans la configuration."""
        created = []
        for name, props in self.layer_standards.items():
            self.create_layer(
                name=name,
                color=props.get("color", 7),
                linetype=props.get("linetype", "Continuous"),
                description=props.get("description", ""),
            )
            created.append(name)
        return {"created": created, "count": len(created)}

    def move_entities_to_layer(self, source_layer: str, target_layer: str) -> dict:
        """Déplace toutes les entités d'un calque vers un autre."""
        if self.conn.is_headless:
            return {"moved": 0}

        count = 0
        model = self.conn.model
        for i in range(model.Count):
            try:
                ent = model.Item(i)
                if ent.Layer == source_layer:
                    ent.Layer = target_layer
                    count += 1
            except Exception:
                continue
        return {"source": source_layer, "target": target_layer, "moved": count}

    # ------------------------------------------------------------------
    # Headless
    # ------------------------------------------------------------------

    def _headless_create(self, name: str, color: int, linetype: str) -> dict:
        if not hasattr(self.conn, "_ezdxf_doc") or self.conn._ezdxf_doc is None:
            import ezdxf
            self.conn._ezdxf_doc = ezdxf.new("R2010")
            self.conn._ezdxf_msp = self.conn._ezdxf_doc.modelspace()

        doc = self.conn._ezdxf_doc
        if name not in doc.layers:
            doc.layers.add(name, color=color)
        return {"name": name, "color": color, "linetype": linetype, "mode": "headless"}
