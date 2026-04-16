"""
Outils Map 3D — Données d'entité (Object Data, Feature Data).
"""
from __future__ import annotations

import structlog

log = structlog.get_logger(__name__)


class MapFeatureTools:
    """Gestion des données d'objet et des entités Map 3D."""

    def __init__(self, conn):
        self.conn = conn

    def create_object_data_table(
        self,
        table_name: str,
        fields: list[dict],
    ) -> dict:
        """
        Crée une table de données d'objet (Object Data Table).

        fields = [
            {"name": "NOM", "type": "character", "size": 50},
            {"name": "SUPERFICIE", "type": "real"},
            {"name": "CODE", "type": "integer"},
        ]
        Types: 'character', 'integer', 'real', 'logical', 'point'
        """
        if self.conn.is_headless:
            return {"table": table_name, "mode": "headless"}

        type_map = {
            "character": 0,
            "integer": 2,
            "real": 3,
            "logical": 4,
            "point": 9,
        }

        lisp_fields = " ".join([
            f'(list "{f["name"]}" {type_map.get(f["type"].lower(), 0)} {f.get("size", 32)})'
            for f in fields
        ])

        lisp = f"""
        (defun create-odt (/ doc odt-col odt)
          (setq doc (vla-get-activedocument (vlax-get-acad-object)))
          (setq odt-col (vlax-invoke (vlax-get doc 'ObjectDataTables) 'Item 0))
          (setq odt (vlax-invoke odt-col 'Add "{table_name}"))
          (if odt
            (progn
              (foreach fdef (list {lisp_fields})
                (vlax-invoke odt 'Add (car fdef) (cadr fdef) (caddr fdef) "" nil)
              )
              (list (cons "table" "{table_name}") (cons "fields" {len(fields)}) (cons "success" 1))
            )
            (list (cons "success" 0))
          )
        )
        (create-odt)
        """
        try:
            result = self.conn.send_lisp(lisp.strip())
            return {"table": table_name, "fields": fields, "result": result}
        except Exception as e:
            return {"table": table_name, "error": str(e)}

    def attach_object_data(
        self,
        handle: str,
        table_name: str,
        data: dict,
    ) -> dict:
        """Attache des données d'objet à une entité."""
        if self.conn.is_headless:
            return {"handle": handle, "table": table_name}

        # Construire les assignations de valeurs
        assignments = " ".join([
            f'(vlax-invoke rec \'SetAt (vlax-invoke odt \'IndexOf "{k}") "{v}")'
            for k, v in data.items()
        ])

        lisp = f"""
        (defun attach-od (/ doc ent odt rec)
          (setq doc (vla-get-activedocument (vlax-get-acad-object)))
          (setq ent (handent "{handle}"))
          (if (null ent)
            (list (cons "error" "Entité introuvable"))
            (progn
              (setq odt (vlax-invoke (vlax-get doc 'ObjectDataTables) 'Item "{table_name}"))
              (setq rec (vlax-invoke odt 'AttachEntity ent))
              {assignments}
              (list (cons "handle" "{handle}") (cons "success" 1))
            )
          )
        )
        (attach-od)
        """
        try:
            result = self.conn.send_lisp(lisp.strip())
            return {"handle": handle, "table": table_name, "data": data, "result": result}
        except Exception as e:
            return {"handle": handle, "error": str(e)}

    def query_by_object_data(
        self,
        table_name: str,
        field: str,
        operator: str,
        value: str | float | int,
        layer: str | None = None,
    ) -> dict:
        """
        Requête Map 3D sur les données d'objet.
        operator: '=', '!=', '<', '>', '<=', '>='
        """
        if self.conn.is_headless:
            return {"query": f"{field} {operator} {value}", "results": []}

        op_map = {"=": "eq", "!=": "ne", "<": "lt", ">": "gt", "<=": "le", ">=": "ge"}
        map_op = op_map.get(operator, "eq")

        layer_filter = f'(= (vlax-get ent \'Layer) "{layer}")' if layer else "T"

        lisp = f"""
        (defun map-query (/ doc model result ent odt rec val)
          (setq doc (vla-get-activedocument (vlax-get-acad-object)))
          (setq model (vla-get-modelspace doc))
          (setq result '())
          (vlax-for ent model
            (if {layer_filter}
              (progn
                (setq odt (vlax-invoke (vlax-get doc 'ObjectDataTables) 'Item "{table_name}"))
                (if (and odt (vlax-invoke odt 'HasEntityData ent))
                  (progn
                    (setq rec (vlax-invoke odt 'GetEntityData ent))
                    (setq val (vlax-invoke rec 'GetAt (vlax-invoke odt 'IndexOf "{field}")))
                    (if ({map_op} val "{value}")
                      (setq result (cons (vlax-get ent 'Handle) result))
                    )
                  )
                )
              )
            )
          )
          result
        )
        (map-query)
        """
        try:
            handles = self.conn.send_lisp(lisp.strip()) or []
            return {
                "query": f"{field} {operator} {value}",
                "table": table_name,
                "layer": layer,
                "handles": handles,
                "count": len(handles),
            }
        except Exception as e:
            return {"error": str(e)}

    def list_object_data_tables(self) -> list[dict]:
        """Liste toutes les tables de données d'objet du dessin."""
        if self.conn.is_headless:
            return []

        lisp = """
        (defun list-odt (/ doc odtcol result odt)
          (setq doc (vla-get-activedocument (vlax-get-acad-object)))
          (setq odtcol (vlax-get doc 'ObjectDataTables))
          (setq result '())
          (vlax-for odt odtcol
            (setq result (cons
              (list
                (cons "name" (vlax-get odt 'Name))
                (cons "count" (vlax-get odt 'Count))
              )
              result
            ))
          )
          result
        )
        (list-odt)
        """
        try:
            return self.conn.send_lisp(lisp.strip()) or []
        except Exception as e:
            log.warning("Impossible de lister les ODT", error=str(e))
            return []

    def get_entity_object_data(self, handle: str) -> dict:
        """Retourne toutes les données d'objet attachées à une entité."""
        if self.conn.is_headless:
            return {"handle": handle, "data": {}}

        lisp = f"""
        (defun get-od (/ doc ent odtcol result odt rec idx val name)
          (setq doc (vla-get-activedocument (vlax-get-acad-object)))
          (setq ent (handent "{handle}"))
          (if (null ent)
            (list (cons "error" "Entité introuvable"))
            (progn
              (setq odtcol (vlax-get doc 'ObjectDataTables))
              (setq result '())
              (vlax-for odt odtcol
                (if (vlax-invoke odt 'HasEntityData ent)
                  (progn
                    (setq rec (vlax-invoke odt 'GetEntityData ent))
                    (setq idx 0)
                    (while (< idx (vlax-get odt 'Count))
                      (setq name (vlax-get (vlax-invoke odt 'Item idx) 'Name))
                      (setq val (vlax-invoke rec 'GetAt idx))
                      (setq result (cons (cons name val) result))
                      (setq idx (1+ idx))
                    )
                  )
                )
              )
              result
            )
          )
        )
        (get-od)
        """
        try:
            data = self.conn.send_lisp(lisp.strip()) or {}
            return {"handle": handle, "data": data}
        except Exception as e:
            return {"handle": handle, "error": str(e)}
