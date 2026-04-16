"""
autodesk-mcp — Serveur MCP pour AutoCAD, Civil 3D et Map 3D
============================================================
Expose ~60 outils couvrant : dessin, calques, BIM, SIG, Civil 3D,
Map 3D, géoréférencement, échange de données, audit et contrôle qualité.

Lancement : python server.py
Claude Desktop : voir README pour la configuration MCP.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

import structlog
from mcp.server.fastmcp import FastMCP

# ------------------------------------------------------------------
# Initialisation logging & config
# ------------------------------------------------------------------
import logging

# Rediriger TOUS les logs vers stderr — stdout est réservé au protocole JSON-RPC MCP
logging.basicConfig(
    stream=sys.stderr,
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)

structlog.configure(
    processors=[
        structlog.processors.TimeStamper(fmt="iso"),
        structlog.dev.ConsoleRenderer(),
    ],
    logger_factory=structlog.PrintLoggerFactory(file=sys.stderr),
)
log = structlog.get_logger("autodesk-mcp")

CONFIG_PATH = Path(__file__).parent / "config.json"
config: dict = {}
if CONFIG_PATH.exists():
    config = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))

# ------------------------------------------------------------------
# Connexion Autodesk (lazy — on ne connecte qu'au premier appel)
# ------------------------------------------------------------------
from src.autocad.connection import AutoCADConnection

_conn: AutoCADConnection | None = None


def get_conn() -> AutoCADConnection:
    global _conn
    if _conn is None:
        _conn = AutoCADConnection(config)
        app_type = _conn.connect(
            preferred=config.get("autocad", {}).get("preferred_app", "auto")
        )
        log.info("Connexion établie", app=app_type.value)
    return _conn


# ------------------------------------------------------------------
# Instanciation des outils (lazy)
# ------------------------------------------------------------------
from src.autocad.drawing import DrawingTools
from src.autocad.layers import LayerTools
from src.autocad.annotation import AnnotationTools
from src.autocad.blocks import BlockTools
from src.autocad.audit import AuditTools
from src.autocad.selection import SelectionTools
from src.civil3d.surfaces import SurfaceTools
from src.civil3d.alignments import AlignmentTools
from src.civil3d.profiles import ProfileTools
from src.civil3d.parcels import ParcelTools
from src.civil3d.corridors import CorridorTools
from src.civil3d.volumes import VolumeTools
from src.civil3d.export import ExportTools
from src.civil3d.foncier import FoncierTools
from src.gis.coordinates import CoordinateTools
from src.gis.georef import GeoreferencingTools
from src.gis.shp import ShapefileTools
from src.map3d.features import MapFeatureTools


def drawing() -> DrawingTools:
    return DrawingTools(get_conn())


def layers() -> LayerTools:
    return LayerTools(get_conn(), config)


def annotation() -> AnnotationTools:
    return AnnotationTools(get_conn())


def blocks() -> BlockTools:
    return BlockTools(get_conn())


def surfaces() -> SurfaceTools:
    return SurfaceTools(get_conn())


def alignments() -> AlignmentTools:
    return AlignmentTools(get_conn())


def profiles() -> ProfileTools:
    return ProfileTools(get_conn())


def parcels() -> ParcelTools:
    return ParcelTools(get_conn())


def corridors() -> CorridorTools:
    return CorridorTools(get_conn())


def volumes() -> VolumeTools:
    return VolumeTools(get_conn())


def foncier() -> FoncierTools:
    return FoncierTools(get_conn())


def exports() -> ExportTools:
    return ExportTools(get_conn())


_coord_tools = CoordinateTools()


def georef() -> GeoreferencingTools:
    return GeoreferencingTools(get_conn(), config)


def shp() -> ShapefileTools:
    return ShapefileTools(get_conn(), config)


def map_features() -> MapFeatureTools:
    return MapFeatureTools(get_conn())


def audit() -> AuditTools:
    return AuditTools(get_conn(), config)


def selection() -> SelectionTools:
    return SelectionTools(get_conn())


# ------------------------------------------------------------------
# Serveur FastMCP
# ------------------------------------------------------------------
mcp = FastMCP(
    "autodesk-mcp",
    instructions="""
Serveur MCP pour AutoCAD, Civil 3D et Map 3D.

Domaines couverts :
- Dessin : lignes, polylignes, cercles, arcs, rectangles, ellipses, splines, points, hachures
- Calques : création, gestion, standards BIM/SIG
- Annotations : textes, cotations, repères, tableaux
- BIM : blocs, attributs, XREFs, extraction de données
- Civil 3D : surfaces TIN/MNT, alignements, profils en long
- Map 3D : données d'objet, requêtes spatiales
- SIG/GIS : transformations de coordonnées (EPSG), géoréférencement
- Échange : import/export GeoJSON, Shapefile, DXF
- Audit & Contrôle qualité : audit complet, doublons, calques vides, conformité standards,
  vérification CRS, complétude des attributs, entités hors emprise, purge, corrections auto

Pour toute question sur l'état du dessin ou des entités, commencer par
`get_drawing_info` ou `list_entities`. Utiliser les calques standards
via `setup_standard_layers` pour un dessin conforme aux bonnes pratiques.
Avant livraison d'un dessin, lancer `full_drawing_audit` pour un rapport complet.
""",
)


# ==================================================================
# GROUPE 1 — CONNEXION & ÉTAT
# ==================================================================

@mcp.tool()
def get_drawing_info() -> dict:
    """Retourne les informations sur le dessin actif et la connexion Autodesk."""
    return get_conn().get_info()


@mcp.tool()
def list_entities(
    layer_filter: str = "",
    type_filter: str = "",
    limit: int = 200,
) -> list[dict]:
    """
    Liste les entités du dessin avec filtres optionnels.
    Utilise ssget LISP pour filtrer par calque côté AutoCAD (rapide, pas de scan complet).

    ⚠️ NE PAS appeler cet outil avant lines_to_polygons ou create_polygon_at_point —
    ces outils acceptent directement layer_filter sans passer par list_entities.

    Args:
        layer_filter: Filtrer par nom de calque EXACT (ex: 'PARCELLE 240 Extension').
                      Avec ce filtre, seules les entités du calque sont lues (rapide).
        type_filter: Filtrer par type ('line', 'circle', 'polyline', etc.).
        limit: Nombre maximum d'entités retournées (défaut: 200).
    """
    return drawing().get_entities(
        layer_filter=layer_filter or None,
        type_filter=type_filter or None,
        limit=limit,
    )


# ==================================================================
# GROUPE 2 — DESSIN DE BASE
# ==================================================================

@mcp.tool()
def draw_line(
    x1: float, y1: float,
    x2: float, y2: float,
    z1: float = 0.0, z2: float = 0.0,
    layer: str = "",
    color: int = -1,
) -> dict:
    """
    Trace une ligne droite entre deux points.

    Args:
        x1, y1, z1: Point de départ (coordonnées X, Y, Z).
        x2, y2, z2: Point d'arrivée.
        layer: Nom du calque cible.
        color: Couleur ACI (1=rouge, 2=jaune, 3=vert, 4=cyan, 5=bleu, 6=magenta, 7=blanc).
    """
    return drawing().draw_line(x1, y1, x2, y2, z1, z2,
                                layer=layer or None,
                                color=color if color >= 0 else None)


@mcp.tool()
def draw_polyline(
    points: list[list[float]],
    closed: bool = False,
    layer: str = "",
    color: int = -1,
) -> dict:
    """
    Trace une polyligne 2D à partir d'une liste de points.

    Args:
        points: Liste de points [[x, y], [x, y], ...].
        closed: Ferme la polyligne (polygone).
        layer: Calque cible.
        color: Couleur ACI.
    """
    return drawing().draw_polyline(points, closed=closed,
                                    layer=layer or None,
                                    color=color if color >= 0 else None)


@mcp.tool()
def draw_circle(
    cx: float, cy: float,
    radius: float,
    cz: float = 0.0,
    layer: str = "",
    color: int = -1,
) -> dict:
    """
    Dessine un cercle.

    Args:
        cx, cy, cz: Centre du cercle.
        radius: Rayon.
        layer: Calque cible.
        color: Couleur ACI.
    """
    return drawing().draw_circle(cx, cy, radius, cz,
                                  layer=layer or None,
                                  color=color if color >= 0 else None)


@mcp.tool()
def draw_arc(
    cx: float, cy: float,
    radius: float,
    start_angle: float,
    end_angle: float,
    cz: float = 0.0,
    layer: str = "",
) -> dict:
    """
    Dessine un arc de cercle.

    Args:
        cx, cy, cz: Centre.
        radius: Rayon.
        start_angle: Angle de départ (en degrés, 0° = Est).
        end_angle: Angle de fin (en degrés).
        layer: Calque cible.
    """
    return drawing().draw_arc(cx, cy, radius, start_angle, end_angle, cz, layer=layer or None)


@mcp.tool()
def draw_rectangle(
    x1: float, y1: float,
    x2: float, y2: float,
    layer: str = "",
    color: int = -1,
) -> dict:
    """
    Dessine un rectangle défini par deux coins opposés.

    Args:
        x1, y1: Coin inférieur gauche.
        x2, y2: Coin supérieur droit.
        layer: Calque cible.
        color: Couleur ACI.
    """
    return drawing().draw_rectangle(x1, y1, x2, y2,
                                     layer=layer or None,
                                     color=color if color >= 0 else None)


@mcp.tool()
def draw_spline(
    points: list[list[float]],
    layer: str = "",
) -> dict:
    """
    Dessine une spline interpolée par les points donnés.

    Args:
        points: Liste de points [[x, y, z], ...].
        layer: Calque cible.
    """
    return drawing().draw_spline(points, layer=layer or None)


@mcp.tool()
def draw_point(
    x: float, y: float, z: float = 0.0,
    layer: str = "",
) -> dict:
    """
    Insère un point (entité POINT AutoCAD).

    Args:
        x, y, z: Coordonnées.
        layer: Calque cible.
    """
    return drawing().draw_point(x, y, z, layer=layer or None)


@mcp.tool()
def draw_hatch(
    boundary_handles: list[str],
    pattern: str = "SOLID",
    scale: float = 1.0,
    angle: float = 0.0,
    layer: str = "",
) -> dict:
    """
    Ajoute une hachure à l'intérieur d'un contour fermé.

    Args:
        boundary_handles: Handles des entités formant le contour.
        pattern: Motif de hachure (SOLID, ANSI31, EARTH, GRASS, etc.).
        scale: Échelle du motif.
        angle: Angle de rotation (degrés).
        layer: Calque cible.
    """
    return drawing().draw_hatch(boundary_handles, pattern, scale, angle, layer=layer or None)


@mcp.tool()
def delete_entity(handle: str) -> dict:
    """
    Supprime une entité du dessin par son handle.

    Args:
        handle: Handle hexadécimal de l'entité (ex: '1A3F').
    """
    return drawing().delete_entity(handle)


@mcp.tool()
def zoom_extents() -> dict:
    """Ajuste le zoom pour afficher tout le contenu du dessin."""
    return drawing().zoom_extents()


@mcp.tool()
def zoom_to_entity(handle: str, padding: float = 1.2) -> dict:
    """
    Zoom centré sur une entité AutoCAD identifiée par son handle.
    Récupère l'emprise de l'entité et ajuste la vue avec une marge.

    Args:
        handle: Handle hexadécimal de l'entité (ex: '2A3F').
                Obtenu via list_entities ou get_drawing_info.
        padding: Facteur de marge autour de l'entité (1.2 = 20% de marge, défaut).
    """
    return drawing().zoom_to_entity(handle, padding)


@mcp.tool()
def undo_last() -> dict:
    """Annule la dernière opération dans AutoCAD."""
    return drawing().undo()


# ==================================================================
# GROUPE 2b — SÉLECTION ACTIVE
# ==================================================================

@mcp.tool()
def get_selected_entities() -> dict:
    """
    Lit les entités actuellement sélectionnées (surlignées) dans AutoCAD.
    Retourne leur liste avec handle, type d'objet, calque et emprise.

    ⚠️ Sélectionnez d'abord des objets dans AutoCAD avant d'appeler cet outil.
    Méthodes : sélection implicite (ssget "I"), puis ActiveSelectionSet COM.
    """
    return selection().get_selected_entities()


@mcp.tool()
def extract_selection_vertices(
    entity_types: list[str] | None = None,
) -> dict:
    """
    Extrait les coordonnées (X, Y, Z) de tous les sommets des entités sélectionnées.
    Supporte : polylignes 2D/3D, lignes, arcs, cercles, splines, points.

    Args:
        entity_types: Filtrer par type AutoCAD (ex: ['AcDbPolyline', 'AcDb2dPolyline']).
                      Si None, traite tous les types sélectionnés.

    ⚠️ Sélectionnez d'abord des entités dans AutoCAD.
    """
    return selection().extract_selection_vertices(entity_types)


@mcp.tool()
def get_selection_stats() -> dict:
    """
    Résumé statistique des entités sélectionnées dans AutoCAD :
    - Nombre total d'entités
    - Types d'objets présents (polyligne, ligne, cercle…)
    - Calques impliqués
    - Emprise globale (bounding box) de la sélection

    ⚠️ Sélectionnez d'abord des entités dans AutoCAD.
    """
    return selection().get_selection_stats()


@mcp.tool()
def move_selection_to_layer(layer_name: str) -> dict:
    """
    Déplace toutes les entités sélectionnées vers le calque spécifié.
    Crée le calque s'il n'existe pas (AutoCAD le crée automatiquement).

    Args:
        layer_name: Nom du calque cible (ex: 'VOIRIE', 'LIMITE', 'SIG_RESEAU').

    ⚠️ Sélectionnez d'abord des entités dans AutoCAD.
    """
    return selection().move_selection_to_layer(layer_name)


@mcp.tool()
def get_selection_area() -> dict:
    """
    Calcule la surface totale des entités fermées sélectionnées
    (polylignes fermées, cercles, hachures).
    Retourne la surface de chaque entité et le total.

    ⚠️ Sélectionnez d'abord des entités dans AutoCAD.
    """
    return selection().get_selection_area()


# ==================================================================
# GROUPE 3 — CALQUES (LAYERS)
# ==================================================================

@mcp.tool()
def create_layer(
    name: str,
    color: int = 7,
    linetype: str = "Continuous",
    lineweight: float = 0.25,
    description: str = "",
) -> dict:
    """
    Crée ou récupère un calque AutoCAD.

    Args:
        name: Nom du calque.
        color: Couleur ACI (1-256).
        linetype: Type de ligne ('Continuous', 'DASHED', 'CENTER', 'HIDDEN', etc.).
        lineweight: Épaisseur de ligne en mm.
        description: Description du calque.
    """
    return layers().create_layer(name, color, linetype, lineweight, description)


@mcp.tool()
def set_current_layer(name: str) -> dict:
    """
    Définit le calque actif.

    Args:
        name: Nom du calque à activer.
    """
    return layers().set_current_layer(name)


@mcp.tool()
def list_layers() -> list[dict]:
    """Liste tous les calques du dessin avec leurs propriétés."""
    return layers().list_layers()


@mcp.tool()
def toggle_layer(name: str, on: bool = True) -> dict:
    """
    Active ou désactive un calque.

    Args:
        name: Nom du calque.
        on: True pour activer, False pour désactiver.
    """
    return layers().toggle_layer(name, on)


@mcp.tool()
def freeze_layer(name: str, freeze: bool = True) -> dict:
    """
    Gèle ou dégèle un calque.

    Args:
        name: Nom du calque.
        freeze: True pour geler, False pour dégeler.
    """
    return layers().freeze_layer(name, freeze)


@mcp.tool()
def setup_standard_layers() -> dict:
    """
    Crée tous les calques standards BIM/SIG définis dans la configuration.
    Inclut : TOPO, VOIRIE, BATIMENT, HYDROLOGIE, VEGETATION, COTATION,
    CIVIL_SURFACE, CIVIL_ALIGN, CIVIL_PROFIL, SIG_POINT, SIG_LIGNE, SIG_POLYGONE, etc.
    """
    return layers().setup_standard_layers()


# ==================================================================
# GROUPE 4 — ANNOTATIONS
# ==================================================================

@mcp.tool()
def add_text(
    text: str,
    x: float, y: float,
    height: float = 2.5,
    rotation: float = 0.0,
    layer: str = "",
) -> dict:
    """
    Ajoute un texte simple (DTEXT).

    Args:
        text: Contenu du texte.
        x, y: Position du point d'insertion.
        height: Hauteur du texte en unités dessin.
        rotation: Rotation en degrés.
        layer: Calque cible.
    """
    return annotation().add_text(text, x, y, height, rotation, layer=layer or None)


@mcp.tool()
def add_mtext(
    text: str,
    x: float, y: float,
    width: float = 100.0,
    height: float = 2.5,
    layer: str = "",
) -> dict:
    """
    Ajoute un texte multiligne (MTEXT) avec retour automatique.

    Args:
        text: Contenu (supporte les balises MTEXT : \\P pour paragraphe).
        x, y: Point d'ancrage.
        width: Largeur du bloc texte.
        height: Hauteur des caractères.
        layer: Calque cible.
    """
    return annotation().add_mtext(text, x, y, width, height, layer=layer or None)


@mcp.tool()
def add_dimension_linear(
    x1: float, y1: float,
    x2: float, y2: float,
    dim_line_x: float, dim_line_y: float,
    layer: str = "",
) -> dict:
    """
    Ajoute une cotation linéaire (alignée) entre deux points.

    Args:
        x1, y1: Premier point mesuré.
        x2, y2: Deuxième point mesuré.
        dim_line_x, dim_line_y: Position de la ligne de cote.
        layer: Calque cible.
    """
    return annotation().add_dimension_linear(x1, y1, x2, y2, dim_line_x, dim_line_y,
                                              layer=layer or None)


@mcp.tool()
def add_label(
    text: str,
    x: float, y: float,
    pointer_x: float = 0.0,
    pointer_y: float = 0.0,
    height: float = 2.5,
    layer: str = "",
) -> dict:
    """
    Ajoute une étiquette avec ou sans flèche de repère.

    Args:
        text: Texte de l'étiquette.
        x, y: Position du texte.
        pointer_x, pointer_y: Pointe de la flèche (0,0 = pas de flèche).
        height: Hauteur du texte.
        layer: Calque cible.
    """
    px = pointer_x if (pointer_x != 0.0 or pointer_y != 0.0) else None
    py = pointer_y if (pointer_x != 0.0 or pointer_y != 0.0) else None
    return annotation().add_label(text, x, y, px, py, height, layer=layer or None)


@mcp.tool()
def add_table(
    x: float, y: float,
    rows: int, cols: int,
    data: list[list[str]],
    row_height: float = 10.0,
    col_width: float = 30.0,
    layer: str = "",
) -> dict:
    """
    Crée un tableau AutoCAD avec données.

    Args:
        x, y: Position du coin supérieur gauche.
        rows, cols: Nombre de lignes et colonnes.
        data: Données [["col1", "col2", ...], ["val1", "val2", ...], ...].
        row_height: Hauteur des lignes.
        col_width: Largeur des colonnes.
        layer: Calque cible.
    """
    return annotation().add_table(x, y, rows, cols, row_height, col_width, data, layer=layer or None)


# ==================================================================
# GROUPE 5 — BIM : BLOCS & ATTRIBUTS
# ==================================================================

@mcp.tool()
def insert_block(
    block_name: str,
    x: float, y: float, z: float = 0.0,
    x_scale: float = 1.0, y_scale: float = 1.0, z_scale: float = 1.0,
    rotation: float = 0.0,
    layer: str = "",
    attributes: dict[str, str] = {},
) -> dict:
    """
    Insère un bloc (symbole) avec attributs BIM.

    Args:
        block_name: Nom du bloc dans le dessin.
        x, y, z: Point d'insertion.
        x_scale, y_scale, z_scale: Facteurs d'échelle.
        rotation: Rotation en degrés.
        layer: Calque cible.
        attributes: Dictionnaire TAG -> Valeur pour les attributs du bloc.
    """
    return blocks().insert_block(block_name, x, y, z, x_scale, y_scale, z_scale,
                                  rotation, layer=layer or None, attributes=attributes)


@mcp.tool()
def list_blocks() -> list[dict]:
    """Liste toutes les définitions de blocs disponibles dans le dessin."""
    return blocks().list_blocks()


@mcp.tool()
def extract_attributes(
    block_name: str = "",
    layer: str = "",
) -> list[dict]:
    """
    Extrait les attributs de toutes les insertions de blocs (pour export BIM).

    Args:
        block_name: Filtrer par nom de bloc (optionnel).
        layer: Filtrer par calque (optionnel).
    """
    return blocks().extract_attributes(
        block_name=block_name or None,
        layer=layer or None,
    )


@mcp.tool()
def update_attributes(
    handle: str,
    attributes: dict[str, str],
) -> dict:
    """
    Met à jour les attributs d'une insertion de bloc.

    Args:
        handle: Handle de l'insertion de bloc.
        attributes: Dictionnaire TAG -> Nouvelle valeur.
    """
    return blocks().update_attributes(handle, attributes)


@mcp.tool()
def xref_attach(
    file_path: str,
    x: float = 0.0, y: float = 0.0, z: float = 0.0,
    scale: float = 1.0,
    overlay: bool = False,
) -> dict:
    """
    Attache un fichier DWG externe (XREF).

    Args:
        file_path: Chemin complet vers le fichier DWG.
        x, y, z: Point d'insertion.
        scale: Facteur d'échelle.
        overlay: True pour une superposition (Overlay), False pour une référence (Attach).
    """
    return blocks().xref_attach(file_path, x, y, z, scale, overlay)


# ==================================================================
# GROUPE 6 — CIVIL 3D : SURFACES
# ==================================================================

@mcp.tool()
def list_civil_surfaces() -> list[dict]:
    """Liste toutes les surfaces Civil 3D (TIN, Grid, MNT) du dessin."""
    return surfaces().list_surfaces()


@mcp.tool()
def create_tin_surface(
    name: str,
    description: str = "",
    layer: str = "CIVIL_SURFACE",
) -> dict:
    """
    Crée une surface TIN (Triangulated Irregular Network) dans Civil 3D.

    Args:
        name: Nom de la surface.
        description: Description optionnelle.
        layer: Calque cible.
    """
    return surfaces().create_tin_surface(name, description, layer)


@mcp.tool()
def get_surface_elevation(
    surface_name: str,
    x: float,
    y: float,
) -> dict:
    """
    Retourne l'altitude d'un point sur une surface Civil 3D.

    Args:
        surface_name: Nom de la surface.
        x, y: Coordonnées du point.
    """
    return surfaces().get_surface_elevation(surface_name, x, y)


@mcp.tool()
def get_surface_stats(surface_name: str) -> dict:
    """
    Retourne les statistiques d'une surface Civil 3D :
    altitude min/max/moyenne, superficie 2D/3D, nombre de points.

    Args:
        surface_name: Nom de la surface.
    """
    return surfaces().get_surface_stats(surface_name)


@mcp.tool()
def create_contours(
    surface_name: str,
    minor_interval: float = 1.0,
    major_interval: float = 5.0,
    layer: str = "CIVIL_SURFACE",
) -> dict:
    """
    Génère les courbes de niveau d'une surface Civil 3D.

    Args:
        surface_name: Nom de la surface.
        minor_interval: Équidistance des courbes secondaires (m).
        major_interval: Équidistance des courbes maîtresses (m).
        layer: Calque pour les courbes générées.
    """
    return surfaces().create_contours(surface_name, minor_interval, major_interval, layer)


# ==================================================================
# GROUPE 7 — CIVIL 3D : ALIGNEMENTS
# ==================================================================

@mcp.tool()
def list_alignments() -> list[dict]:
    """Liste tous les alignements Civil 3D du dessin."""
    return alignments().list_alignments()


@mcp.tool()
def create_alignment_from_polyline(
    polyline_handle: str,
    name: str,
    site_name: str = "",
    layer: str = "CIVIL_ALIGN",
    starting_station: float = 0.0,
) -> dict:
    """
    Crée un alignement Civil 3D à partir d'une polyligne existante.

    Args:
        polyline_handle: Handle de la polyligne source.
        name: Nom du nouvel alignement.
        site_name: Nom du site Civil 3D (optionnel).
        layer: Calque cible.
        starting_station: Station de départ (PR0 par défaut).
    """
    return alignments().create_alignment_from_polyline(
        polyline_handle, name, site_name, layer, starting_station=starting_station
    )


@mcp.tool()
def get_point_at_station(
    alignment_name: str,
    station: float,
    offset: float = 0.0,
) -> dict:
    """
    Retourne les coordonnées XY d'un point sur un alignement à une station donnée.

    Args:
        alignment_name: Nom de l'alignement.
        station: Position en mètres (PR).
        offset: Déport latéral en mètres (positif = gauche).
    """
    return alignments().get_point_at_station(alignment_name, station, offset)


# ==================================================================
# GROUPE 8 — CIVIL 3D : PROFILS
# ==================================================================

@mcp.tool()
def list_profiles(alignment_name: str = "") -> list[dict]:
    """
    Liste les profils en long d'un alignement (ou de tous).

    Args:
        alignment_name: Filtrer par nom d'alignement (optionnel).
    """
    return profiles().list_profiles(alignment_name or None)


@mcp.tool()
def create_surface_profile(
    alignment_name: str,
    surface_name: str,
    profile_name: str = "",
    layer: str = "CIVIL_PROFIL",
) -> dict:
    """
    Crée un profil en long du terrain naturel à partir d'une surface Civil 3D.

    Args:
        alignment_name: Nom de l'alignement de référence.
        surface_name: Nom de la surface à profiler.
        profile_name: Nom du profil créé (auto si vide).
        layer: Calque cible.
    """
    return profiles().create_surface_profile(
        alignment_name, surface_name, profile_name or None, layer
    )


@mcp.tool()
def get_profile_elevations(
    alignment_name: str,
    profile_name: str,
    step: float = 10.0,
) -> dict:
    """
    Retourne les élévations d'un profil à intervalles réguliers (pour analyse).

    Args:
        alignment_name: Nom de l'alignement.
        profile_name: Nom du profil.
        step: Pas d'échantillonnage en mètres.
    """
    return profiles().get_profile_elevations(alignment_name, profile_name, step)


# ==================================================================
# GROUPE 9 — SIG / COORDONNÉES
# ==================================================================

@mcp.tool()
def transform_coordinates(
    x: float, y: float,
    z: float = 0.0,
    from_crs: str = "EPSG:4326",
    to_crs: str = "EPSG:2154",
) -> dict:
    """
    Transforme les coordonnées d'un point d'un système de référence à un autre.

    Args:
        x: Longitude (ou X en projection).
        y: Latitude (ou Y en projection).
        z: Altitude (optionnel).
        from_crs: CRS source (EPSG:4326, lambert93, wgs84, utm31n, etc.).
        to_crs: CRS cible.

    Alias disponibles : wgs84, lambert93, rgf93, cc42..cc50, utm31n, utm32n,
                        web_mercator, lambert2e, ntf
    """
    return _coord_tools.transform_point(x, y, z, from_crs, to_crs)


@mcp.tool()
def transform_points_batch(
    points: list[list[float]],
    from_crs: str = "EPSG:4326",
    to_crs: str = "EPSG:2154",
) -> dict:
    """
    Transforme un ensemble de points en lot.

    Args:
        points: Liste [[x, y], [x, y, z], ...].
        from_crs: CRS source.
        to_crs: CRS cible.
    """
    return _coord_tools.transform_points(points, from_crs, to_crs)


@mcp.tool()
def dd_to_dms(degrees: float, is_latitude: bool = True) -> dict:
    """
    Convertit des degrés décimaux (DD) en Degrés Minutes Secondes (DMS).

    Args:
        degrees: Valeur en degrés décimaux.
        is_latitude: True pour latitude (N/S), False pour longitude (E/W).
    """
    return _coord_tools.dd_to_dms(degrees, is_latitude)


@mcp.tool()
def calculate_distance(
    x1: float, y1: float,
    x2: float, y2: float,
    crs: str = "EPSG:2154",
    geodesic: bool = False,
) -> dict:
    """
    Calcule la distance entre deux points.

    Args:
        x1, y1: Premier point.
        x2, y2: Deuxième point.
        crs: Système de référence des coordonnées.
        geodesic: True pour la distance géodésique (sur l'ellipsoïde), False pour euclidienne.
    """
    return _coord_tools.calculate_distance(x1, y1, x2, y2, crs, geodesic)


@mcp.tool()
def calculate_area_polygon(
    points: list[list[float]],
    crs: str = "EPSG:2154",
) -> dict:
    """
    Calcule l'aire d'un polygone défini par une liste de points.

    Args:
        points: Sommets du polygone [[x, y], ...].
        crs: Système de référence.
    """
    return _coord_tools.calculate_area(points, crs)


@mcp.tool()
def get_crs_info(crs: str) -> dict:
    """
    Retourne les informations d'un système de référence de coordonnées.

    Args:
        crs: Code EPSG (ex: 'EPSG:2154') ou alias (ex: 'lambert93').
    """
    return _coord_tools.get_crs_info(crs)


@mcp.tool()
def list_common_crs() -> list[dict]:
    """Liste les systèmes de coordonnées courants disponibles (France, Europe, monde)."""
    return _coord_tools.list_common_crs()


@mcp.tool()
def transform_to_multiple_crs(
    x: float,
    y: float,
    source_crs: str = "EPSG:2154",
    target_systems: list[str] | None = None,
) -> dict:
    """
    Convertit un point vers plusieurs systèmes de coordonnées en une seule opération.
    Retourne les coordonnées transformées dans chaque système cible, y compris WGS84
    (lat/lon GPS) pour géolocalisation immédiate.

    Args:
        x, y: Coordonnées du point source.
        source_crs: Système source, ex: 'EPSG:3944', 'cc44', 'lambert93', 'EPSG:2154'.
        target_systems: Liste de CRS cibles (codes EPSG ou alias).
                        Si None, utilise l'ensemble standard : WGS84, Lambert 93,
                        toutes les CC (CC42–CC50), UTM 30/31/32N, Web Mercator.
    """
    return _coord_tools.transform_to_multiple_crs(x, y, source_crs, target_systems)


@mcp.tool()
def get_coordinates_in_all_crs(
    x: float,
    y: float,
    source_crs: str = "EPSG:2154",
    groups: list[str] | None = None,
) -> dict:
    """
    Retourne les coordonnées d'un point dans TOUS les systèmes de référence courants,
    regroupés par famille. Très utile pour vérifier la cohérence géographique d'un point.

    Familles disponibles :
    - 'geographic' : WGS84 GPS (lat/lon)
    - 'rgf93'      : Lambert 93 + toutes les CC42–CC50
    - 'ntf'        : Lambert I/II/III historique (NTF)
    - 'utm'        : UTM 28N à 33N
    - 'web'        : Web Mercator (Google Maps / OpenStreetMap)

    Args:
        x, y: Coordonnées du point source.
        source_crs: Système source (EPSG ou alias comme 'cc44', 'lambert93').
        groups: Familles à inclure (liste parmi les valeurs ci-dessus).
                Si None, retourne tous les groupes.

    Exemple d'usage :
        get_coordinates_in_all_crs(1513187, 3223404, source_crs='EPSG:3944')
        → retourne ce point en WGS84, Lambert 93, toutes CC, UTM 31N, etc.
    """
    return _coord_tools.get_coordinates_in_all_crs(x, y, source_crs, groups)


# ==================================================================
# GROUPE 10 — GÉORÉFÉRENCEMENT
# ==================================================================

@mcp.tool()
def assign_coordinate_system(
    crs: str = "EPSG:2154",
) -> dict:
    """
    Assigne un système de coordonnées au dessin (Map 3D / Civil 3D).

    Args:
        crs: Code EPSG ou alias. Ex: 'lambert93', 'EPSG:2154', 'utm31n'.
    """
    return georef().assign_coordinate_system(crs)


@mcp.tool()
def get_drawing_crs() -> dict:
    """
    Retourne le système de coordonnées du dessin actif.
    Si aucun CRS n'est assigné dans Map 3D, effectue automatiquement une détection
    par analyse des coordonnées du dessin (EXTMIN/EXTMAX) et identifie le CRS
    parmi les projections françaises connues (Lambert 93, CC42–CC50, NTF, UTM).
    Retourne toujours le CRS détecté si le dessin est géoréférencé.
    """
    return georef().get_drawing_coordinate_system()


@mcp.tool()
def detect_coordinate_system() -> dict:
    """
    Détecte automatiquement le système de coordonnées du dessin en analysant
    les coordonnées du centre de l'étendue (EXTMIN/EXTMAX).

    Compare les coordonnées aux plages connues des projections françaises :
    Lambert 93 (EPSG:2154), CC42–CC50 (EPSG:3942–3950),
    Lambert NTF I/II/III/IV, UTM 30N/31N/32N.

    Retourne :
    - georeferenced (bool) : le dessin est-il géoréférencé ?
    - detected_crs : nom du système détecté
    - epsg : code EPSG (ex: EPSG:3950)
    - crs_assigned : un CRS est-il déjà assigné dans Map 3D ?
    - status : 'ok' | 'georeferenced_not_assigned' | 'not_georeferenced'
    - action : commande MAPCSASSIGN à taper si CRS non assigné
    """
    return georef().detect_coordinate_system()


@mcp.tool()
def set_geographic_marker(
    longitude: float,
    latitude: float,
    north_direction: float = 0.0,
) -> dict:
    """
    Définit le marqueur géographique du dessin (lie l'origine aux coordonnées GPS).

    Args:
        longitude: Longitude en degrés décimaux (WGS84).
        latitude: Latitude en degrés décimaux (WGS84).
        north_direction: Angle du Nord géographique en degrés.
    """
    return georef().set_geographic_marker(longitude, latitude, north_direction)


@mcp.tool()
def import_georeferenced_points(
    points: list[dict],
    from_crs: str = "EPSG:4326",
    to_crs: str = "EPSG:2154",
    layer: str = "SIG_POINT",
    draw_labels: bool = True,
    label_field: str = "name",
) -> dict:
    """
    Importe des points géoréférencés dans AutoCAD avec reprojection automatique.

    Args:
        points: Liste de dicts avec clés 'x', 'y', 'z' (optionnel), 'name', etc.
                Exemple: [{"x": 2.35, "y": 48.85, "name": "Paris"}]
        from_crs: CRS des coordonnées d'entrée.
        to_crs: CRS cible dans le dessin.
        layer: Calque cible.
        draw_labels: Afficher les noms des points.
        label_field: Champ utilisé comme étiquette.
    """
    return georef().import_points_georeferenced(
        points, from_crs, to_crs, layer, True, draw_labels, label_field
    )


# ==================================================================
# GROUPE 11 — ÉCHANGE DE DONNÉES (SIG)
# ==================================================================

@mcp.tool()
def import_geojson(
    geojson_path: str,
    layer_name: str = "",
    from_crs: str = "EPSG:4326",
    to_crs: str = "EPSG:2154",
    color: int = 3,
) -> dict:
    """
    Importe un fichier GeoJSON dans AutoCAD avec reprojection automatique.

    Args:
        geojson_path: Chemin vers le fichier .geojson ou .json.
        layer_name: Calque cible (nom du fichier par défaut).
        from_crs: CRS des données GeoJSON (souvent WGS84 / EPSG:4326).
        to_crs: CRS cible dans le dessin.
        color: Couleur ACI des entités.
    """
    return shp().import_geojson(
        geojson_path, layer_name or None, from_crs, to_crs, color
    )


@mcp.tool()
def import_shapefile(
    shp_path: str,
    layer_name: str = "",
    from_crs: str = "",
    to_crs: str = "EPSG:2154",
    color: int = 3,
    simplify_tolerance: float = 0.0,
) -> dict:
    """
    Importe un fichier Shapefile (.shp) dans AutoCAD.
    Nécessite geopandas et fiona (pip install geopandas fiona).

    Args:
        shp_path: Chemin vers le fichier .shp.
        layer_name: Calque cible.
        from_crs: CRS source (détecté automatiquement si vide).
        to_crs: CRS cible dans le dessin.
        color: Couleur ACI.
        simplify_tolerance: Tolérance de simplification géométrique en mètres.
    """
    return shp().import_shapefile(
        shp_path, layer_name or None,
        from_crs or None, to_crs, color, simplify_tolerance
    )


@mcp.tool()
def export_to_dxf(
    output_path: str,
    layer_filter: str = "",
) -> dict:
    """
    Exporte le dessin (ou un calque) en DXF.

    Args:
        output_path: Chemin de sortie (ex: C:/temp/export.dxf).
        layer_filter: Exporter uniquement ce calque (optionnel).
    """
    return shp().export_to_dxf(output_path, layer_filter or None)


@mcp.tool()
def export_to_geojson(
    output_path: str,
    layer_filter: str = "",
    drawing_crs: str = "EPSG:2154",
    output_crs: str = "EPSG:4326",
) -> dict:
    """
    Exporte les entités du dessin en GeoJSON (avec reprojection vers WGS84 par défaut).

    Args:
        output_path: Chemin du fichier GeoJSON de sortie.
        layer_filter: Exporter uniquement ce calque (optionnel).
        drawing_crs: CRS des coordonnées dans le dessin.
        output_crs: CRS des coordonnées dans le fichier GeoJSON.
    """
    return shp().export_to_geojson(
        output_path, layer_filter or None, drawing_crs, output_crs
    )


# ==================================================================
# GROUPE 12 — MAP 3D : DONNÉES D'OBJET
# ==================================================================

@mcp.tool()
def list_object_data_tables() -> list[dict]:
    """Liste toutes les tables de données d'objet (ODT) Map 3D du dessin."""
    return map_features().list_object_data_tables()


@mcp.tool()
def create_object_data_table(
    table_name: str,
    fields: list[dict],
) -> dict:
    """
    Crée une table de données d'objet (Object Data Table) Map 3D.

    Args:
        table_name: Nom de la table.
        fields: Liste de définitions de champs.
                Exemple: [{"name": "NOM", "type": "character", "size": 50},
                          {"name": "SUPERFICIE", "type": "real"},
                          {"name": "CODE", "type": "integer"}]
                Types: character, integer, real, logical, point
    """
    return map_features().create_object_data_table(table_name, fields)


@mcp.tool()
def attach_object_data(
    handle: str,
    table_name: str,
    data: dict,
) -> dict:
    """
    Attache des données d'objet (attributs SIG) à une entité AutoCAD.

    Args:
        handle: Handle de l'entité cible.
        table_name: Nom de la table de données d'objet.
        data: Dictionnaire {NOM_CHAMP: valeur}.
    """
    return map_features().attach_object_data(handle, table_name, data)


@mcp.tool()
def query_by_object_data(
    table_name: str,
    field: str,
    operator: str,
    value: str,
    layer: str = "",
) -> dict:
    """
    Requête spatiale Map 3D : sélectionne les entités selon leurs données d'objet.

    Args:
        table_name: Nom de la table de données d'objet.
        field: Nom du champ à filtrer.
        operator: Opérateur : '=', '!=', '<', '>', '<=', '>='.
        value: Valeur de comparaison.
        layer: Filtrer sur ce calque uniquement (optionnel).
    """
    return map_features().query_by_object_data(table_name, field, operator, value, layer or None)


@mcp.tool()
def get_entity_object_data(handle: str) -> dict:
    """
    Retourne toutes les données d'objet Map 3D attachées à une entité.

    Args:
        handle: Handle de l'entité.
    """
    return map_features().get_entity_object_data(handle)


# ==================================================================
# GROUPE 13 — AUDIT & CONTRÔLE QUALITÉ
# ==================================================================

@mcp.tool()
def full_drawing_audit() -> dict:
    """
    Audit complet du dessin : analyse toutes les catégories de contrôle et
    retourne un rapport détaillé avec score de qualité (0-100).

    Catégories auditées :
    - Infos du dessin (unités, enregistrement)
    - Conformité des calques
    - Statistiques des entités
    - Doublons géométriques
    - Calques vides
    - Textes vides
    - Blocs et XREFs
    - Anomalies géométriques (entités de longueur nulle, etc.)
    """
    return audit().full_audit()


@mcp.tool()
def check_layer_standards() -> dict:
    """
    Vérifie que le dessin respecte les calques standards définis dans la configuration.
    Rapport : calques manquants, couleurs/linetypes incorrects, taux de conformité.
    """
    return audit().check_layer_standards()


@mcp.tool()
def check_coordinate_system() -> dict:
    """
    Vérifie que le dessin a un système de coordonnées (CRS) correctement assigné.
    Retourne les infos sur les unités et le CRS Map 3D si disponible.
    """
    return audit().check_coordinate_system()


@mcp.tool()
def check_block_attributes(
    block_name: str,
    required_attributes: list[str],
) -> dict:
    """
    Vérifie que toutes les insertions d'un bloc ont les attributs BIM requis renseignés.

    Args:
        block_name: Nom du bloc à contrôler.
        required_attributes: Liste des tags d'attributs obligatoires.
                             Exemple: ["DESIGNATION", "MATÉRIAU", "DIAMETRE"]
    """
    return audit().check_block_attributes_completeness(block_name, required_attributes)


@mcp.tool()
def find_entities_outside_extents(
    min_x: float, min_y: float,
    max_x: float, max_y: float,
) -> dict:
    """
    Trouve les entités situées en dehors d'une emprise géographique.
    Utile pour détecter des entités mal placées ou des erreurs de saisie.

    Args:
        min_x, min_y: Coin inférieur gauche de la zone valide.
        max_x, max_y: Coin supérieur droit de la zone valide.
    """
    return audit().find_entities_outside_extents(min_x, min_y, max_x, max_y)


@mcp.tool()
def find_duplicate_entities() -> dict:
    """
    Détecte les entités géométriquement dupliquées (même position, type et calque).
    Retourne la liste des doublons avec leurs handles.
    """
    return audit()._find_duplicates()


@mcp.tool()
def purge_drawing() -> dict:
    """
    Lance la commande PURGER AutoCAD pour supprimer tous les éléments inutilisés :
    blocs non insérés, calques vides, linetypes inutilisés, styles inutilisés, etc.
    """
    return audit().purge_drawing()


@mcp.tool()
def audit_and_fix_drawing() -> dict:
    """
    Lance la commande VERIF (AUDIT) AutoCAD pour détecter et corriger
    les erreurs internes de la base de données du dessin.
    """
    return audit().audit_and_fix()


@mcp.tool()
def delete_empty_texts() -> dict:
    """Détecte et supprime tous les textes vides (DTEXT et MTEXT) du dessin."""
    return audit().delete_empty_texts()


@mcp.tool()
def delete_duplicate_entities(dry_run: bool = True) -> dict:
    """
    Supprime les entités dupliquées détectées.

    Args:
        dry_run: True = liste seulement (sans supprimer), False = suppression effective.
                 Toujours commencer par dry_run=True pour valider avant suppression.
    """
    return audit().delete_duplicate_entities(dry_run)


@mcp.tool()
def fix_layer_standards() -> dict:
    """
    Corrige automatiquement les calques non conformes aux standards :
    crée les calques manquants et corrige les couleurs/linetypes incorrects.
    """
    return audit().fix_layer_standards()


# ==================================================================
# GROUPE 14 — CIVIL 3D : POINTS SURFACE & PLATEFORME
# ==================================================================

@mcp.tool()
def add_points_to_surface(
    surface_name: str,
    points: list[dict],
) -> dict:
    """
    Ajoute des points altimètriques à une surface TIN Civil 3D et reconstruit la triangulation.

    Args:
        surface_name: Nom de la surface cible (doit exister — utiliser create_tin_surface d'abord).
        points: Liste de points avec altitude.
                Format : [{"x": 1702500, "y": 9203500, "z": 104.5}, ...]
                Au moins 3 points sont nécessaires pour triangulation.
    """
    return surfaces().add_points_to_surface(surface_name, points)


@mcp.tool()
def create_grading_surface(
    name: str,
    origin_x: float,
    origin_y: float,
    width: float,
    height: float,
    elevation: float,
    layer: str = "CIVIL_SURFACE",
) -> dict:
    """
    Crée une surface de plateforme horizontale (terrassement) à altitude constante.
    Dessine automatiquement le rectangle de délimitation et crée la surface TIN.

    Args:
        name: Nom de la surface créée.
        origin_x, origin_y: Coin inférieur gauche de la plateforme.
        width: Largeur (m).
        height: Profondeur (m).
        elevation: Altitude de la plateforme (m NGF).
        layer: Calque cible.
    """
    return surfaces().create_grading_surface(name, origin_x, origin_y, width, height, elevation, layer)


@mcp.tool()
def create_volume_surface(
    name: str,
    base_surface: str,
    comparison_surface: str,
    description: str = "",
) -> dict:
    """
    Crée une surface de volume Civil 3D (différence entre terrain naturel et projet).
    Nécessaire avant de lire les volumes déblai/remblai avec get_surface_stats.

    Args:
        name: Nom de la surface de volume créée.
        base_surface: Surface de référence (ex: MNT terrain naturel).
        comparison_surface: Surface comparée (ex: plateforme projetée).
        description: Description optionnelle.
    """
    return surfaces().create_volume_surface(name, base_surface, comparison_surface, description)


# ==================================================================
# GROUPE 15 — CIVIL 3D : PARCELLES / LOTISSEMENT
# ==================================================================

@mcp.tool()
def create_lotissement(
    origin_x: float,
    origin_y: float,
    parcel_width: float = 25.0,
    parcel_depth: float = 30.0,
    nb_parcels: int = 5,
    road_width: float = 6.0,
    orientation: str = "horizontal",
    base_name: str = "L",
    site_name: str = "Lotissement",
    layer: str = "LIMITE",
) -> dict:
    """
    Crée un lotissement complet : N parcelles rectangulaires contiguës + voie centrale.
    Dessine automatiquement les contours, les étiquettes (nom + surface) et l'axe de voirie.

    Args:
        origin_x, origin_y: Point de départ du lotissement (coin bas-gauche).
        parcel_width: Largeur de chaque parcelle en mètres.
        parcel_depth: Profondeur de chaque parcelle en mètres.
        nb_parcels: Nombre de parcelles à créer.
        road_width: Largeur de la voie centrale en mètres.
        orientation: 'horizontal' (parcelles côte à côte) ou 'vertical' (empilées).
        base_name: Préfixe du nom (ex: 'L' → L1, L2… ou 'LOT' → LOT1, LOT2…).
        site_name: Nom du site Civil 3D pour les parcelles formelles.
        layer: Calque pour les contours de parcelles.
    """
    return parcels().create_lotissement(
        origin_x, origin_y, parcel_width, parcel_depth,
        nb_parcels, road_width, orientation, base_name, site_name, layer,
    )


@mcp.tool()
def create_lotissement_grid(
    origin_x: float,
    origin_y: float,
    parcel_width: float = 20.0,
    parcel_depth: float = 25.0,
    nb_cols: int = 2,
    nb_rows: int = 2,
    road_width: float = 6.0,
    base_name: str = "LOT",
    site_name: str = "Lotissement",
    layer: str = "LIMITE",
    label_layer: str = "TEXTE",
    add_markers: bool = True,
    marker_radius: float = 1.0,
    marker_layer: str = "SIG_POINT",
) -> dict:
    """
    Crée un lotissement en QUADRILLAGE (nb_cols × nb_rows parcelles).
    Ajoute automatiquement :
    - les contours de chaque parcelle
    - les étiquettes (nom + surface) centrées
    - une voie centrale horizontale entre les rangées du milieu
    - les sommets numérotés (1, 2, 3…) à chaque angle unique
    - des bornes (cercles) sur chaque sommet

    Args:
        origin_x, origin_y: Point de départ bas-gauche du lotissement.
        parcel_width: Largeur d'une parcelle en mètres.
        parcel_depth: Profondeur d'une parcelle en mètres.
        nb_cols: Nombre de colonnes de parcelles.
        nb_rows: Nombre de rangées de parcelles.
        road_width: Largeur de la voie centrale entre les deux blocs de rangées (m).
        base_name: Préfixe des noms (ex: 'LOT' → LOT1, LOT2…).
        site_name: Nom du site Civil 3D.
        layer: Calque pour les contours de parcelles.
        label_layer: Calque pour les étiquettes texte.
        add_markers: Ajouter bornes (cercles) et numéros de sommets.
        marker_radius: Rayon des bornes en mètres.
        marker_layer: Calque pour les bornes.
    """
    return parcels().create_lotissement_grid(
        origin_x, origin_y, parcel_width, parcel_depth,
        nb_cols, nb_rows, road_width, base_name, site_name, layer,
        label_layer, add_markers, marker_radius, marker_layer,
    )


@mcp.tool()
def list_parcels(site_name: str = "") -> list[dict]:
    """
    Liste les parcelles Civil 3D (objets Parcel formels) avec leurs surfaces et périmètres.

    Args:
        site_name: Filtrer par nom de site (optionnel — tous les sites si vide).
    """
    return parcels().list_parcels(site_name or None)


@mcp.tool()
def get_parcel_info(parcel_name: str, site_name: str = "") -> dict:
    """
    Retourne les informations détaillées d'une parcelle Civil 3D.

    Args:
        parcel_name: Nom de la parcelle.
        site_name: Nom du site (optionnel).
    """
    return parcels().get_parcel_info(parcel_name, site_name)


@mcp.tool()
def add_parcel_labels(
    site_name: str,
    area_label: bool = True,
) -> dict:
    """
    Ajoute les étiquettes de surface (m²) à toutes les parcelles d'un site Civil 3D.

    Args:
        site_name: Nom du site Civil 3D.
        area_label: Afficher la surface en m².
    """
    return parcels().add_parcel_labels(site_name, area_label=area_label)


# ==================================================================
# GROUPE 15b — FONCIER : SUBDIVISION, RECUL, TABLEAU
# ==================================================================

@mcp.tool()
def draw_parcel_from_points(
    points: list[list[float]],
    label: str = "",
    layer: str = "LIMITE",
    label_layer: str = "TEXTE",
    label_height: float = 2.0,
) -> dict:
    """
    Crée une parcelle fermée à partir d'une liste de coordonnées [[x,y], ...].
    Calcule automatiquement la surface et place l'étiquette au centroïde.

    Args:
        points: Liste de coordonnées [[x1,y1], [x2,y2], ...] (min 3 points).
        label: Nom de la parcelle (ex: 'P1', 'LOT-5').
        layer: Calque du contour.
        label_height: Hauteur du texte en mètres.
    """
    return foncier().draw_parcel_from_points(points, label, layer, label_layer, label_height)


@mcp.tool()
def subdivide_polygon_grid(
    polygon_handle: str,
    nb_cols: int = 2,
    nb_rows: int = 4,
    base_name: str = "",
    label_height: float = 2.0,
    grid_layer: str = "LIMITE",
    label_layer: str = "TEXTE",
    number_cells: bool = True,
) -> dict:
    """
    Subdivise un polygone existant en une grille nb_cols × nb_rows.
    Dessine les lignes internes et numérote chaque cellule.
    Seules les cellules dont le centre est à l'intérieur du polygone sont numérotées
    (utile pour les parcelles de forme irrégulière).

    Args:
        polygon_handle: Handle AutoCAD du polygone à subdiviser (récupéré via list_entities).
        nb_cols: Nombre de colonnes.
        nb_rows: Nombre de rangées.
        number_cells: Numéroter chaque cellule (1, 2, 3…).
        label_height: Hauteur des numéros en mètres.
    """
    return foncier().subdivide_polygon_grid(
        polygon_handle, nb_cols, nb_rows, base_name, label_height, grid_layer, label_layer, 6, number_cells
    )


@mcp.tool()
def create_lotissement_inside_polygon(
    polygon_handle: str,
    nb_cols: int = 2,
    nb_rows: int = 2,
    road_width: float = 6.0,
    margin: float = 3.0,
    base_name: str = "LOT",
    layer: str = "LIMITE",
    label_layer: str = "TEXTE",
    road_layer: str = "VOIRIE",
    add_markers: bool = True,
    marker_radius: float = 0.8,
) -> dict:
    """
    Crée un lotissement en grille à l'intérieur d'un polygone existant.
    Respecte la forme de la parcelle englobante et n'insère que les lots
    dont le centre est à l'intérieur du polygone.

    Args:
        polygon_handle: Handle AutoCAD de la parcelle englobante.
        nb_cols / nb_rows: Dimensions de la grille de lots.
        road_width: Largeur de la voie centrale entre les deux blocs (m).
        margin: Recul intérieur depuis la limite de la parcelle (m).
        base_name: Préfixe des noms (ex: 'LOT' → LOT1, LOT2…).
        add_markers: Ajouter bornes (cercles) et numéros de sommets.
        marker_radius: Rayon des bornes en mètres.
    """
    return foncier().create_lotissement_inside_polygon(
        polygon_handle, nb_cols, nb_rows, road_width, margin,
        base_name, layer, label_layer, road_layer, add_markers, marker_radius,
    )


@mcp.tool()
def draw_setback_lines(
    polygon_handle: str,
    setback: float = 3.0,
    layer: str = "IMPLANTATION",
) -> dict:
    """
    Dessine les lignes de recul (implantation) à l'intérieur d'une parcelle.
    Effectue un offset vers l'intérieur en respectant les angles du polygone.
    Retourne la surface constructible résultante.

    Args:
        polygon_handle: Handle AutoCAD de la parcelle.
        setback: Distance de recul en mètres (ex: 3.0 pour un recul de 3 m).
        layer: Calque des lignes de recul (ex: 'IMPLANTATION', 'RECUL').
    """
    return foncier().draw_setback_lines(polygon_handle, setback, layer)


@mcp.tool()
def split_polygon_by_area(
    polygon_handle: str,
    target_area: float,
    split_direction: str = "vertical",
    part_a_name: str = "LOT-A",
    part_b_name: str = "LOT-B",
    layer: str = "LIMITE",
) -> dict:
    """
    Divise une parcelle en deux parties selon une surface cible.
    Calcule automatiquement la position de la ligne de coupe.

    Args:
        polygon_handle: Handle AutoCAD de la parcelle à couper.
        target_area: Surface souhaitée pour la partie A en m².
        split_direction: 'vertical' (coupe par X) ou 'horizontal' (coupe par Y).
        part_a_name: Nom de la première partie.
        part_b_name: Nom de la deuxième partie.
    """
    return foncier().split_polygon_by_area(
        polygon_handle, target_area, split_direction, part_a_name, part_b_name, layer
    )


@mcp.tool()
def number_polygon_vertices(
    polygon_handle: str,
    start_num: int = 1,
    marker_radius: float = 0.8,
    label_height: float = 1.2,
    marker_layer: str = "SIG_POINT",
) -> dict:
    """
    Numérote les sommets d'un polygone et place des bornes (cercles) à chaque sommet.
    Utile pour la numérotation des points de bornage d'une parcelle foncière.

    Args:
        polygon_handle: Handle AutoCAD de la polyligne / parcelle.
        start_num: Numéro du premier sommet (défaut: 1).
        marker_radius: Rayon des bornes en mètres.
        marker_layer: Calque des bornes et numéros.
    """
    return foncier().number_polygon_vertices(polygon_handle, start_num, marker_radius, label_height, marker_layer)


@mcp.tool()
def draw_foncier_table(
    parcels: list[dict],
    origin_x: float,
    origin_y: float,
    row_height: float = 5.0,
    text_height: float = 2.0,
    layer: str = "TABLEAU",
) -> dict:
    """
    Dessine un tableau foncier récapitulatif dans le dessin AutoCAD.
    Colonnes : N°, Propriétaire, Surface (m²), Observations.

    Args:
        parcels: Liste de dicts avec clés : num, proprietaire, surface, observations.
                 Exemple : [{"num": 1, "proprietaire": "Dupont", "surface": 450, "observations": ""}]
        origin_x/y: Coin bas-gauche du tableau (coordonnées AutoCAD).
        row_height: Hauteur d'une ligne en mètres.
        text_height: Hauteur des textes en mètres.
    """
    return foncier().draw_foncier_table(parcels, origin_x, origin_y, None, row_height, text_height, layer)


@mcp.tool()
def create_polygon_at_point(
    x: float,
    y: float,
    layer: str = "LIMITE",
    label: str = "",
    label_layer: str = "TEXTE",
    label_height: float = 2.0,
) -> dict:
    """
    Crée un polygone fermé à partir d'un point intérieur en utilisant la commande
    AutoCAD BOUNDARY. AutoCAD détecte automatiquement la frontière fermée (lignes,
    arcs, polylignes) entourant ce point et crée une polyligne fermée.

    Équivalent du bouton "Frontière" d'AutoCAD → clic à l'intérieur d'une zone.
    Idéal pour transformer des lignes de géomètre en polygones de parcelles.

    Args:
        x, y: Coordonnées d'un point INTÉRIEUR à la parcelle souhaitée.
              Exemple : centroïde approximatif de la parcelle P1.
        layer: Calque de la polyligne créée (ex: 'LIMITE', 'PARCELLE').
        label: Nom de la parcelle à afficher au centre (ex: 'P1', 'LOT-3').
        label_height: Hauteur du texte en mètres.
    """
    return foncier().create_polygon_at_point(x, y, layer, label, label_layer, label_height)



# ==================================================================
# GROUPE 16 — CIVIL 3D : CORRIDORS & ASSEMBLAGES
# ==================================================================

@mcp.tool()
def create_road_assembly(
    name: str,
    carriageway_width: float = 6.0,
    shoulder_width: float = 1.0,
    ditch_width: float = 0.5,
    ditch_depth: float = 0.3,
    cross_slope: float = 2.5,
    layer: str = "CIVIL_CORRIDOR",
) -> dict:
    """
    Crée un assemblage de chaussée standard (gabarit de voirie) dans Civil 3D.
    Structure : Fossé | Accotement | Chaussée | AXE | Chaussée | Accotement | Fossé

    Args:
        name: Nom de l'assemblage.
        carriageway_width: Largeur totale de chaussée (m) — divisée en 2 côtés.
        shoulder_width: Largeur d'accotement par côté (m).
        ditch_width: Largeur du fossé (m).
        ditch_depth: Profondeur du fossé (m).
        cross_slope: Pente transversale en % (ex: 2.5 pour 2.5%).
        layer: Calque cible.
    """
    return corridors().create_road_assembly(
        name, carriageway_width, shoulder_width, ditch_width, ditch_depth, cross_slope, layer
    )


@mcp.tool()
def create_corridor(
    name: str,
    alignment_name: str,
    profile_name: str,
    assembly_name: str,
    description: str = "",
    layer: str = "CIVIL_CORRIDOR",
    start_station: float = -1.0,
    end_station: float = -1.0,
    station_step: float = 5.0,
) -> dict:
    """
    Crée un corridor Civil 3D (modèle 3D de la route) à partir d'un alignement,
    d'un profil en long et d'un assemblage de chaussée.

    Args:
        name: Nom du corridor.
        alignment_name: Nom de l'alignement horizontal de référence.
        profile_name: Nom du profil en long projet (profil de référence).
        assembly_name: Nom de l'assemblage de chaussée à appliquer.
        description: Description du corridor.
        layer: Calque cible.
        start_station: Station de départ (-1 = début de l'alignement).
        end_station: Station de fin (-1 = fin de l'alignement).
        station_step: Pas de calcul des profils en travers en mètres.
    """
    return corridors().create_corridor(
        name, alignment_name, profile_name, assembly_name, description, layer,
        start_station if start_station >= 0 else None,
        end_station if end_station >= 0 else None,
        station_step,
    )


@mcp.tool()
def list_corridors() -> list[dict]:
    """Liste tous les corridors Civil 3D du dessin."""
    return corridors().list_corridors()


@mcp.tool()
def list_assemblies() -> list[dict]:
    """Liste tous les assemblages de chaussée du dessin."""
    return corridors().list_assemblies()


@mcp.tool()
def extract_corridor_surface(
    corridor_name: str,
    surface_name: str,
    layer: str = "CIVIL_SURFACE",
) -> dict:
    """
    Extrait la surface de chaussée d'un corridor Civil 3D.
    La surface extraite peut être utilisée pour le calcul de volumes déblai/remblai.

    Args:
        corridor_name: Nom du corridor source.
        surface_name: Nom de la surface créée.
        layer: Calque cible.
    """
    return corridors().extract_corridor_surface(corridor_name, surface_name, layer)


# ==================================================================
# GROUPE 17 — CIVIL 3D : VOLUMES DE TERRASSEMENT
# ==================================================================

@mcp.tool()
def calculate_volumes(
    base_surface: str,
    comparison_surface: str,
    volume_surface_name: str = "",
) -> dict:
    """
    Calcule les volumes de déblai et remblai entre deux surfaces TIN Civil 3D.
    Crée automatiquement une surface de volume (TIN Volume Surface).

    Args:
        base_surface: Nom de la surface terrain naturel (référence).
        comparison_surface: Nom de la surface projetée (plateforme, chaussée...).
        volume_surface_name: Nom de la surface de volume créée (auto si vide).

    Retourne : volume_cut_m3, volume_fill_m3, net_volume_m3, area_2d_m2, bilan.
    """
    return volumes().calculate_volumes_from_surfaces(
        base_surface, comparison_surface,
        volume_surface_name or None,
    )


@mcp.tool()
def calculate_volumes_by_sections(
    alignment_name: str,
    tn_profile_name: str,
    project_profile_name: str,
    step: float = 10.0,
) -> dict:
    """
    Calcule les volumes de terrassement par la méthode Average End Area (sections droites).
    Plus précis pour les routes et canaux linéaires.

    Args:
        alignment_name: Nom de l'alignement.
        tn_profile_name: Nom du profil terrain naturel.
        project_profile_name: Nom du profil projet (projet en long).
        step: Pas d'échantillonnage entre deux sections (m).

    Retourne : volumes par station + totaux déblai/remblai/net.
    """
    return volumes().calculate_volumes_by_sections(
        alignment_name, tn_profile_name, project_profile_name, step
    )


@mcp.tool()
def estimate_volume_simple(
    base_points: list[dict],
    platform_elevation: float,
    grid_size: float = 5.0,
) -> dict:
    """
    Estimation rapide des volumes par méthode des prismes (grille régulière).
    Utilisable même sans Civil 3D — calcul Python pur à partir de points altimétriques.

    Args:
        base_points: Points altimétriques du terrain [{"x": x, "y": y, "z": z}, ...].
        platform_elevation: Altitude cible de la plateforme (m NGF).
        grid_size: Pas de la grille d'interpolation en mètres.

    Retourne : volume_cut_m3, volume_fill_m3, net_volume_m3, bilan.
    """
    return volumes().estimate_volume_simple(base_points, platform_elevation, grid_size)


@mcp.tool()
def draw_volume_table(
    base_surface: str,
    comparison_surface: str,
    x: float,
    y: float,
    layer: str = "COTATION",
) -> dict:
    """
    Calcule les volumes et dessine automatiquement un tableau récapitulatif dans AutoCAD.

    Args:
        base_surface: Surface terrain naturel.
        comparison_surface: Surface projetée.
        x, y: Position d'insertion du tableau dans le dessin.
        layer: Calque cible du tableau.
    """
    vol_result = volumes().calculate_volumes_from_surfaces(base_surface, comparison_surface)
    return volumes().draw_volume_table(vol_result, x, y, layer)


# ==================================================================
# GROUPE 18 — EXPORT : LANDXML, DWG, PDF
# ==================================================================

@mcp.tool()
def export_landxml(
    output_path: str,
    include_surfaces: bool = True,
    include_alignments: bool = True,
    include_profiles: bool = True,
    include_parcels: bool = True,
    surface_names: list[str] = [],
    alignment_names: list[str] = [],
) -> dict:
    """
    Exporte le projet Civil 3D en LandXML 1.2.
    Format standard d'échange BIM/SIG compatible Revit, QGIS, Novapoint, Trimble, etc.

    Args:
        output_path: Chemin complet du fichier de sortie (ex: C:/projets/lotissement.xml).
        include_surfaces: Inclure les surfaces TIN/MNT.
        include_alignments: Inclure les alignements.
        include_profiles: Inclure les profils en long.
        include_parcels: Inclure les parcelles.
        surface_names: Filtrer sur ces surfaces (toutes si liste vide).
        alignment_names: Filtrer sur ces alignements (tous si liste vide).
    """
    return exports().export_landxml(
        output_path,
        include_surfaces, include_alignments,
        include_profiles, include_parcels,
        surface_names or None, alignment_names or None,
    )


@mcp.tool()
def export_dwg(
    output_path: str,
    version: str = "R2018",
) -> dict:
    """
    Sauvegarde le dessin en DWG dans un nouveau fichier.

    Args:
        output_path: Chemin de sortie (ex: C:/projets/lotissement_MCP.dwg).
        version: Version DWG cible ('R2010', 'R2013', 'R2018', 'R2023').
    """
    return exports().export_dwg(output_path, version)


@mcp.tool()
def export_project_complete(
    output_dir: str,
    project_name: str,
    formats: list[str] = ["landxml", "dwg", "dxf"],
) -> dict:
    """
    Exporte le projet complet dans tous les formats demandés en une seule opération.

    Args:
        output_dir: Répertoire de sortie (créé si inexistant).
        project_name: Nom de base des fichiers générés.
        formats: Liste de formats : 'landxml', 'dwg', 'dxf', 'pdf'.
                 Exemple: ["landxml", "dwg", "dxf"]

    Retourne les chemins complets de tous les fichiers exportés.
    """
    return exports().export_project(output_dir, project_name, formats)


# ==================================================================
# POINT D'ENTRÉE
# ==================================================================

if __name__ == "__main__":
    log.info(
        "Démarrage autodesk-mcp",
        version=config.get("app", {}).get("version", "1.0.0"),
    )
    # Créer le dossier IPC si nécessaire
    ipc_dir = Path(config.get("autocad", {}).get("ipc_temp_dir", "C:/temp/autocad_mcp"))
    ipc_dir.mkdir(parents=True, exist_ok=True)

    mcp.run(transport="stdio")
