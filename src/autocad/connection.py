"""
Gestion de la connexion à AutoCAD / Civil 3D / Map 3D via COM (Windows).
Supporte le mode headless (ezdxf) si AutoCAD n'est pas disponible.
"""
from __future__ import annotations

import json
import os
import time
import uuid
from enum import Enum
from pathlib import Path
from typing import Any

import structlog

log = structlog.get_logger(__name__)


class AppType(str, Enum):
    AUTOCAD = "autocad"
    CIVIL3D = "civil3d"
    MAP3D = "map3d"
    HEADLESS = "headless"


class AutoCADConnection:
    """Connexion principale à AutoCAD/Civil 3D/Map 3D via COM."""

    COM_IDS = {
        AppType.CIVIL3D: [
            "AeccXUiLand.AeccApplication.14.0",
            "AeccXUiLand.AeccApplication.13.5",
            "AeccXUiLand.AeccApplication.13.0",
        ],
        AppType.MAP3D: [
            "AutoCAD.Application.24",
            "AutoCAD.Application.23",
            "AutoCAD.Application",
        ],
        AppType.AUTOCAD: [
            "AutoCAD.Application.24",
            "AutoCAD.Application.23",
            "AutoCAD.Application",
        ],
    }

    def __init__(self, config: dict):
        self.config = config
        self.acad_config = config.get("autocad", {})
        self.ipc_dir = Path(self.acad_config.get("ipc_temp_dir", "C:/temp/autocad_mcp"))
        self.ipc_timeout = self.acad_config.get("ipc_timeout", 30)
        self._app = None
        self._doc = None
        self._model = None
        self._app_type = AppType.HEADLESS
        self._connected = False

    # ------------------------------------------------------------------
    # Connexion
    # ------------------------------------------------------------------

    def connect(self, preferred: str = "auto") -> AppType:
        """Connecte au logiciel Autodesk disponible."""
        try:
            import win32com.client as win32
        except ImportError:
            log.warning("pywin32 non disponible, mode headless activé")
            self._app_type = AppType.HEADLESS
            return AppType.HEADLESS

        order = (
            [AppType.CIVIL3D, AppType.MAP3D, AppType.AUTOCAD]
            if preferred == "auto"
            else [AppType(preferred), AppType.AUTOCAD]
        )

        for app_type in order:
            for prog_id in self.COM_IDS[app_type]:
                try:
                    self._app = win32.GetActiveObject(prog_id)
                    self._doc = self._app.ActiveDocument
                    self._model = self._doc.ModelSpace
                    self._app_type = app_type
                    self._connected = True
                    log.info("Connecté", app=prog_id, type=app_type)
                    self._setup_ipc()
                    return app_type
                except Exception:
                    continue

        log.warning("Aucun logiciel Autodesk trouvé, mode headless")
        self._app_type = AppType.HEADLESS
        return AppType.HEADLESS

    def _setup_ipc(self):
        """Crée le dossier IPC et charge le dispatcher AutoLISP."""
        self.ipc_dir.mkdir(parents=True, exist_ok=True)
        dispatcher = Path(__file__).parent.parent / "lisp" / "dispatcher.lsp"
        if dispatcher.exists() and self._app:
            try:
                self._app.ActiveDocument.SendCommand(
                    f'(load "{dispatcher.as_posix()}")\n'
                )
                time.sleep(0.5)
                log.info("Dispatcher LISP chargé")
            except Exception as e:
                log.warning("Impossible de charger le dispatcher LISP", error=str(e))

    # ------------------------------------------------------------------
    # Propriétés
    # ------------------------------------------------------------------

    @property
    def app(self):
        return self._app

    @property
    def doc(self):
        return self._doc

    @property
    def model(self):
        return self._model

    @property
    def app_type(self) -> AppType:
        return self._app_type

    @property
    def is_connected(self) -> bool:
        return self._connected or self._app_type == AppType.HEADLESS

    @property
    def is_civil3d(self) -> bool:
        return self._app_type == AppType.CIVIL3D

    @property
    def is_headless(self) -> bool:
        return self._app_type == AppType.HEADLESS

    # ------------------------------------------------------------------
    # IPC — Envoi de commandes AutoLISP
    # ------------------------------------------------------------------

    def send_lisp(self, expression: str, timeout: int | None = None) -> Any:
        """Envoie une expression AutoLISP et retourne le résultat."""
        if self._app_type == AppType.HEADLESS:
            raise RuntimeError("Mode headless : LISP non disponible")

        cmd_id = str(uuid.uuid4())[:8]
        cmd_file = self.ipc_dir / f"cmd_{cmd_id}.json"
        res_file = self.ipc_dir / f"res_{cmd_id}.json"
        timeout = timeout or self.ipc_timeout

        payload = {"id": cmd_id, "expression": expression}
        cmd_file.write_text(json.dumps(payload))

        try:
            self._app.ActiveDocument.SendCommand(
                f'(mcp-dispatch "{cmd_file.as_posix()}" "{res_file.as_posix()}")\n'
            )
        except Exception as e:
            raise RuntimeError(f"Erreur envoi commande LISP : {e}") from e

        deadline = time.time() + timeout
        while time.time() < deadline:
            if res_file.exists():
                result = json.loads(res_file.read_text())
                cmd_file.unlink(missing_ok=True)
                res_file.unlink(missing_ok=True)
                if result.get("error"):
                    raise RuntimeError(result["error"])
                return result.get("result")
            time.sleep(0.1)

        cmd_file.unlink(missing_ok=True)
        raise TimeoutError(f"Timeout LISP après {timeout}s : {expression[:80]}")

    def send_command(self, command: str) -> None:
        """Envoie une commande AutoCAD directement (via SendCommand)."""
        if self._app_type == AppType.HEADLESS:
            raise RuntimeError("Mode headless : commandes non disponibles")
        self._app.ActiveDocument.SendCommand(command + "\n")
        time.sleep(self.acad_config.get("command_delay", 0.3))

    # ------------------------------------------------------------------
    # Utilitaires
    # ------------------------------------------------------------------

    def get_info(self) -> dict:
        """Retourne les informations sur la connexion et le dessin actif."""
        if self._app_type == AppType.HEADLESS:
            return {"type": "headless", "connected": False}
        try:
            doc = self._doc
            return {
                "type": self._app_type.value,
                "connected": True,
                "app_version": self._app.Version,
                "document": doc.FullName if doc.FullName else "Sans nom",
                "saved": doc.Saved,
                "units": doc.GetVariable("INSUNITS"),
                "entities_count": self._model.Count,
            }
        except Exception as e:
            return {"type": self._app_type.value, "connected": True, "error": str(e)}

    def refresh(self):
        """Rafraîchit le document actif."""
        if not self.is_headless:
            try:
                self._doc = self._app.ActiveDocument
                self._model = self._doc.ModelSpace
            except Exception:
                pass
