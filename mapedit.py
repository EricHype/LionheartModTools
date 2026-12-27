"""PySide6 desktop map editor for Lionheart `.zax` files (phase 1: entity placement).

Usage:
    python mapedit.py "<path to .zax>" [--data-root <game data dir>]

All the risky logic -- parsing, editing, validation, terrain rendering, sprite decoding --
lives in `mapedit_core.py` and `zax_render.py`. This file is the Qt front end over them:
`QGraphicsScene`/`QGraphicsView` for the map, dock widgets for the sprite palette,
selected-entity properties and live validation issues, and a `QUndoStack` for move / add /
delete. See docs/map-editor-design.md, "The rendering model" and "Phase 1", for the spec.
"""
from __future__ import annotations

import argparse
import copy
import json
import math
import sys
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, QMimeData, QProcess, QPointF, QSize, QRectF
from PySide6.QtGui import (
    QImage, QPixmap, QColor, QBrush, QPen, QUndoStack, QUndoCommand, QKeySequence,
    QCursor, QPainter, QIcon, QPainterPath, QPainterPathStroker,
)
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QGraphicsScene, QGraphicsView, QGraphicsPixmapItem,
    QGraphicsEllipseItem, QGraphicsLineItem, QGraphicsItem, QDockWidget, QWidget,
    QGraphicsPathItem,
    QVBoxLayout, QFormLayout,
    QLineEdit, QDoubleSpinBox, QSpinBox, QCheckBox, QListWidget, QListWidgetItem,
    QTreeWidget, QTreeWidgetItem, QLabel, QMessageBox, QDialog, QPlainTextEdit,
    QGraphicsSimpleTextItem, QAbstractSpinBox, QProgressBar,
    QDialogButtonBox, QInputDialog, QMenu, QFileDialog, QPushButton,
)

import zax_render as zr
from mapedit_core import (
    MapDocument, SpriteCatalogue, validate, tiling_vector, known_non_tiling,
    TerrainLayer, GRID_CELL, plan_wall_run, MAX_RUN_PIECES,
    learn_vector_from_map, entity_layer, LAYERS, node_anchor,
)
from script_schema import dialog_refs, dialog_ref_to_relpath
from dialogedit import DialogWindow
from resource_format import ResourceNode
from mapedit_script import ScriptDock
from mapedit_prefabs import (
    Prefab, prefab_from_nodes, load_library, save_library, VANILLA_LIBRARY, USER_LIBRARY,
)
import mapedit_spawners as spawners
from mapedit_spawner_ui import SpawnerDialog

DEFAULT_DATA_ROOT = (
    r"C:\Program Files (x86)\GOG Galaxy\Games\Lionheart - Legacy of the Crusader\data"
)


# ---------------------------------------------------------------------------
# Pixel conversion (shared by entity items and palette thumbnails)
# ---------------------------------------------------------------------------

def pixels_to_qpixmap(data: dict) -> QPixmap:
    """Convert a `SpriteCatalogue.pixels()`/`decode_icon()` dict to a QPixmap."""
    w, h = data["width"], data["height"]
    flat = bytes(v for row in data["rows"] for px in row for v in px)
    img = QImage(flat, w, h, QImage.Format_RGBA8888)
    return QPixmap.fromImage(img.copy())


def blank_sprite_stand_in(w: int, h: int) -> QPixmap:
    """A translucent hatched box, for sprites whose decode has no visible pixels."""
    pm = QPixmap(max(1, w), max(1, h))
    pm.fill(QColor(255, 110, 200, 60))
    painter = QPainter(pm)
    painter.setPen(QPen(QColor(255, 110, 200, 220), 1))
    painter.drawRect(0, 0, pm.width() - 1, pm.height() - 1)
    painter.setPen(QPen(QColor(255, 110, 200, 120), 1))
    painter.drawLine(0, 0, pm.width() - 1, pm.height() - 1)
    painter.drawLine(0, pm.height() - 1, pm.width() - 1, 0)
    painter.end()
    return pm


def make_eyedropper_cursor() -> QCursor:
    """Draw a pipette cursor, hotspot at the tip.

    Drawn rather than shipped as an asset: the project carries no image files, and a
    generated cursor cannot go missing or fail to load. White outline under a dark body
    so it stays visible over both the pale courtyard and dark ground.
    """
    size = 32
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)

    # barrel: a diagonal stroke from the tip (bottom-left) up to the bulb (top-right)
    tip = QPointF(3.5, 28.5)
    neck = QPointF(11.0, 21.0)
    bulb_a = QPointF(19.0, 13.0)
    bulb_b = QPointF(27.0, 5.0)

    outline = QPen(QColor(255, 255, 255, 230), 5.0, Qt.SolidLine, Qt.RoundCap)
    body = QPen(QColor(30, 30, 34), 3.0, Qt.SolidLine, Qt.RoundCap)
    for pen in (outline, body):
        p.setPen(pen)
        p.drawLine(tip, neck)
    # wider barrel section
    for pen, w in ((outline, 9.0), (body, 6.5)):
        p.setPen(QPen(pen.color(), w, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(neck, bulb_a)
    # squeeze bulb
    for pen, w in ((outline, 12.0), (body, 9.0)):
        p.setPen(QPen(pen.color(), w, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(bulb_a, bulb_b)
    # a bright dot exactly on the hotspot, so the pick point is unambiguous
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(255, 255, 255))
    p.drawEllipse(QPointF(2.5, 29.5), 1.6, 1.6)
    p.end()
    return QCursor(pm, 2, 30)


def make_brush_cursor(radius_px: float) -> QCursor:
    """Draw a circle-plus-crosshair cursor whose circle spans `radius_px` screen pixels,
    so the terrain brush's on-screen footprint is visible before the first click.
    """
    d = max(8, min(220, int(round(radius_px * 2))))
    size = d + 6
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    c = size / 2
    pen_outline = QPen(QColor(0, 0, 0, 180), 3.0)
    pen_body = QPen(QColor(255, 255, 255, 230), 1.5)
    for pen in (pen_outline, pen_body):
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(QPointF(c, c), d / 2, d / 2)
        p.drawLine(QPointF(c - 5, c), QPointF(c + 5, c))
        p.drawLine(QPointF(c, c - 5), QPointF(c, c + 5))
    p.end()
    return QCursor(pm, int(c), int(c))


def make_terrain_canvas(doc: MapDocument, data_root: Path) -> "zr.Canvas":
    """Build a full-resolution zax_render Canvas for the map's terrain.

    Kept around (not discarded like a one-shot render) so a paint stroke can hand a
    region back to `zax_render.render_terrain` and redraw only that rectangle, rather
    than reprocessing the whole map on every mouse-move step.
    """
    w, h = max(1, doc.width), max(1, doc.height)
    canvas = zr.Canvas(w, h, zr.BACKGROUND)
    plasma = doc.root.get("Plasma Ground")
    if isinstance(plasma, ResourceNode):
        try:
            zr.render_terrain(canvas, data_root, plasma, elevation_textures=True)
        except Exception:
            pass
    return canvas


def canvas_to_qpixmap(canvas: "zr.Canvas") -> QPixmap:
    img = QImage(bytes(canvas.pixels), canvas.width, canvas.height, QImage.Format_RGBA8888)
    return QPixmap.fromImage(img.copy())


def terrain_region_image(canvas: "zr.Canvas", x0: int, y0: int, x1: int, y1: int) -> QImage:
    """Extract the sub-rectangle [x0,x1) x [y0,y1) of a zax_render Canvas as a QImage,
    for compositing just that rectangle back onto the terrain pixmap."""
    w, h = x1 - x0, y1 - y0
    stride = canvas.width * 4
    buf = bytearray(w * 4 * h)
    src = canvas.pixels
    for row in range(h):
        src_off = (y0 + row) * stride + x0 * 4
        dst_off = row * w * 4
        buf[dst_off:dst_off + w * 4] = src[src_off:src_off + w * 4]
    img = QImage(bytes(buf), w, h, QImage.Format_RGBA8888)
    return img.copy()


def entity_centre(entity) -> tuple[float, float] | None:
    """Map coordinates to centre the view on, or None if it has no place on the map.

    `Entity.x`/`.y` read Position X/Y and fall back to 0. Trigger zones --
    `CFreeRangePoly`, `CWayPointsPolygon` -- carry no position at all, only a
    `Polygon=` vertex list, so that fallback would send the view to the map's
    top-left corner instead of to the thing that was searched for.
    """
    poly = entity.node.get("Polygon")
    if isinstance(poly, str) and poly.strip():
        try:
            nums = [float(v) for v in poly.split(",") if v.strip()]
        except ValueError:
            nums = []
        if len(nums) >= 4:
            xs, ys = nums[0::2], nums[1::2]
            n = min(len(xs), len(ys))
            return sum(xs[:n]) / n, sum(ys[:n]) / n
    if entity.node.get("Position X") is None:
        return None
    return entity.x, entity.y


def union_bounds(a: tuple, b: tuple) -> tuple:
    return (min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3]))


# ---------------------------------------------------------------------------
# Scene item for one scenery entity
# ---------------------------------------------------------------------------

class EntityItem(QGraphicsPixmapItem):
    """A placed entity. Wraps an `Entity`; dragging writes back on release.

    Covers both plain scenery and the non-scenery entities that give a map its meaning --
    spawn points, doors, generators, chests. Those are drawn faded with a name label so
    they read as reference rather than decoration, because you place props *relative* to
    them: the chest-inside-a-rock bug came from not being able to see the chest.
    """

    def __init__(self, entity, pixmap: QPixmap, info, window: "MainWindow",
                 *, marker: bool = False):
        super().__init__(pixmap)
        self.entity = entity
        self.info = info
        self.window = window
        self.marker = marker
        self.layer = entity_layer(entity)
        self.setFlags(QGraphicsItem.ItemIsSelectable | QGraphicsItem.ItemIsMovable)
        self.setPos(entity.x - info.hotspot_x, entity.y - info.hotspot_y)
        self.setZValue(entity.y)
        if marker:
            # Editor/* placeholders carry Visible=0 because the game must not draw them.
            # In the editor they are exactly what we DO want to see, so ignore that flag
            # for markers and distinguish them by opacity + label instead.
            self.setOpacity(0.75)
            self.setVisible(True)
            label = QGraphicsSimpleTextItem(entity.name or entity.model.rsplit("/", 1)[-1],
                                            self)
            label.setBrush(QBrush(QColor(255, 235, 140)))
            font = label.font()
            font.setPointSizeF(max(7.0, font.pointSizeF()))
            font.setBold(True)
            label.setFont(font)
            # Keep the caption legible however far the view is zoomed out.
            label.setFlag(QGraphicsItem.ItemIgnoresTransformations, True)
            label.setPos(pixmap.width() / 2, -4)
            self._label = label
        else:
            self.setVisible((entity.node.get("Visible") or "1") != "0")
            self._label = None
        self._press_pos = None

    def sync_from_entity(self) -> None:
        self.setPos(self.entity.x - self.info.hotspot_x, self.entity.y - self.info.hotspot_y)

    def dragged_anchor(self) -> tuple[float, float]:
        """Where the entity's anchor is now, given where Qt has dragged the item."""
        return self.x() + self.info.hotspot_x, self.y() + self.info.hotspot_y

    def mousePressEvent(self, event):
        super().mousePressEvent(event)
        self._press_pos = drag_start(self)

    def mouseDoubleClickEvent(self, event):
        # Double-click opens this entity's dialogue. The obvious gesture, and it saves
        # reading down an action tree to find which .DialogTree an NPC actually uses.
        if event.button() == Qt.LeftButton:
            self.window.open_dialogue_for(self.entity)
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def mouseReleaseEvent(self, event):
        super().mouseReleaseEvent(event)
        if self._press_pos is not None:
            self.window.commit_drag(self._press_pos)
            self._press_pos = None


def drag_start(grabbed) -> dict:
    """Anchors of every selected item at the start of a drag. Qt drags every selected
    movable item, not only the one under the mouse; recording just that one left the
    rest of a multi-selection moved on screen but not in the saved map."""
    start = {it: it.entity.anchor for it in grabbed.scene().selectedItems()
             if isinstance(it, MAP_ITEM_TYPES)}
    start.setdefault(grabbed, grabbed.entity.anchor)
    return start


# Area outlines, by class. What each class does in-game is not established here, so
# the editor names them by class rather than guessing "walkable" or "trigger".
AREA_COLOURS = {
    "CFreeRangePoly": QColor(120, 220, 120),
    "CRenderablePolygon": QColor(240, 170, 80),
    "CWayPointsPolygon": QColor(110, 200, 240),
}
LOOT_AREA_COLOUR = QColor(255, 110, 200)
AREA_HIT_PX = 8        # how close, in screen pixels, a click must be to an outline


class PolygonItem(QGraphicsPathItem):
    """A positionless object drawn from its `Polygon=` vertex list: CFreeRangePoly,
    CRenderablePolygon, CWayPointsPolygon -- ~9,100 in the shipped maps, 73 of them
    carrying loot, none drawn before.

    Clicks hit the *outline* only (shape() is a stroke, not the fill), or a walkable
    area spanning a room would swallow every click inside it. Dragging shifts every
    vertex; vertex editing is not offered.
    """
    marker = True       # editor reference, like Editor/* markers: shown regardless of Visible
    info = None

    def __init__(self, entity, window: "MainWindow"):
        super().__init__()
        self.entity = entity
        self.window = window
        self.layer = entity_layer(entity)
        colour = (LOOT_AREA_COLOUR if self.layer == "loot"
                  else AREA_COLOURS.get(entity.node.type_name, QColor(200, 200, 200)))
        pen = QPen(colour, 2)
        pen.setCosmetic(True)           # constant thickness at any zoom
        self.setPen(pen)
        fill = QColor(colour)
        fill.setAlpha(45 if self.layer == "loot" else 18)
        self.setBrush(QBrush(fill))
        self.setFlags(QGraphicsItem.ItemIsSelectable | QGraphicsItem.ItemIsMovable)
        self._hit = float(AREA_HIT_PX)
        self._press_pos = None
        self.sync_from_entity()
        name = entity.name.strip()
        self.setToolTip(f"{entity.node.type_name}" + (f"  \"{name}\"" if name else "")
                        + f"\n{len(entity.polygon or [])} vertices")

    def sync_from_entity(self) -> None:
        pts = self.entity.polygon or []
        path = QPainterPath()
        if pts:
            path.moveTo(*pts[0])
            for x, y in pts[1:]:
                path.lineTo(x, y)
            if pts[0] == pts[-1]:
                path.closeSubpath()     # 6 shipped waypoint paths are open; keep them so
        self.prepareGeometryChange()
        self.setPath(path)
        self.setPos(0, 0)               # vertices are absolute; a drag offsets pos

    def dragged_anchor(self) -> tuple[float, float]:
        ax, ay = self.entity.anchor
        return ax + self.x(), ay + self.y()

    def set_hit_width(self, scene_units: float) -> None:
        if scene_units != self._hit:
            self.prepareGeometryChange()
            self._hit = scene_units

    def shape(self) -> QPainterPath:
        stroker = QPainterPathStroker()
        stroker.setWidth(self._hit)
        return stroker.createStroke(self.path())

    def boundingRect(self) -> QRectF:
        m = self._hit / 2
        return self.path().boundingRect().adjusted(-m, -m, m, m)

    def mousePressEvent(self, event):
        super().mousePressEvent(event)
        self._press_pos = drag_start(self)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.window.open_dialogue_for(self.entity)
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def mouseReleaseEvent(self, event):
        super().mouseReleaseEvent(event)
        if self._press_pos is not None:
            self.window.commit_drag(self._press_pos)
            self._press_pos = None


MAP_ITEM_TYPES = (EntityItem, PolygonItem)


# ---------------------------------------------------------------------------
# Undo commands
# ---------------------------------------------------------------------------

class MoveEntityCommand(QUndoCommand):
    def __init__(self, window: "MainWindow", entity, item: EntityItem, old, new):
        label = f"Move {entity.name or entity.model.rsplit('/', 1)[-1]}"
        super().__init__(label)
        self.window = window
        self.entity = entity
        self.item = item
        self.old = old
        self.new = new

    def _apply(self, x, y):
        self.entity.move_anchor_to(x, y)
        self.item.sync_from_entity()
        self.item.setZValue(self.window.depth_for(self.item))
        self.window.doc.dirty = True
        self.window.schedule_validate()
        if self.window._current_entity is self.entity:
            self.window.show_entity_properties(self.entity)

    def redo(self):
        self._apply(*self.new)

    def undo(self):
        self._apply(*self.old)


class AddEntityCommand(QUndoCommand):
    def __init__(self, window: "MainWindow", model, x, y, *,
                 collideable=True, half_height=False, source=None):
        verb = "Paste" if source is not None else "Add"
        super().__init__(f"{verb} {model.rsplit('/', 1)[-1]}")
        self.window = window
        self.model = model
        self.x = x
        self.y = y
        self.collideable = collideable
        self.half_height = half_height
        self.source = source  # a ResourceNode to clone instead of a fresh template
        self.entity = None  # created on first redo, then identity is preserved
        self.item = None

    def redo(self):
        doc = self.window.doc
        if self.entity is None and self.source is not None:
            self.entity = doc.add_entity_copy(self.source, self.x, self.y)
        elif self.entity is None:
            self.entity = doc.add_entity(
                self.model, self.x, self.y,
                collideable=self.collideable, half_height=self.half_height)
        else:
            doc.tree.fields.append(("Level Part", self.entity.node))
            doc.dirty = True
        self.item = self.window.create_item(self.entity, marker=not self.entity.is_scenery())
        if self.item is not None:
            self.window.scene.addItem(self.item)
            self.window.entity_items[id(self.entity.node)] = self.item
            self.window.select_item(self.item)
        self.window.schedule_validate()

    def undo(self):
        self.window.doc.remove_entity(self.entity)
        if self.item is not None:
            self.window.scene.removeItem(self.item)
            self.window.entity_items.pop(id(self.entity.node), None)
        self.window.schedule_validate()


class EditSpawnerCommand(QUndoCommand):
    """Replace a spawner's tiers and spread. Read and write leave every shipped spawner byte-identical, so undo
    writes back the spawner as it was read."""

    def __init__(self, window: "MainWindow", entity, old, new):
        super().__init__(f"Edit {entity.name or 'spawner'}")
        self.window, self.entity, self.old, self.new = window, entity, old, new

    def _apply(self, sp):
        spawners.write(self.entity.node, sp)
        self.window.doc.dirty = True
        self.window.show_entity_properties(self.entity)
        self.window.schedule_validate()

    def redo(self):
        self._apply(self.new)

    def undo(self):
        self._apply(self.old)


class DeleteEntityCommand(QUndoCommand):
    def __init__(self, window: "MainWindow", entity, item: EntityItem | None):
        label = f"Delete {entity.name or entity.model.rsplit('/', 1)[-1]}"
        super().__init__(label)
        self.window = window
        self.entity = entity
        self.item = item
        self.index = None  # captured on first redo, for exact reinsertion on undo

    def redo(self):
        doc = self.window.doc
        for i, (key, value) in enumerate(doc.tree.fields):
            if value is self.entity.node:
                self.index = i
                break
        doc.remove_entity(self.entity)
        if self.item is not None:
            self.window.scene.removeItem(self.item)
            self.window.entity_items.pop(id(self.entity.node), None)
        self.window.schedule_validate()

    def undo(self):
        doc = self.window.doc
        idx = self.index if self.index is not None else len(doc.tree.fields)
        doc.tree.fields.insert(idx, ("Level Part", self.entity.node))
        doc.dirty = True
        if self.item is not None:
            self.window.scene.addItem(self.item)
            self.window.entity_items[id(self.entity.node)] = self.item
        self.window.schedule_validate()


class PaintTerrainCommand(QUndoCommand):
    """One stroke's worth of terrain painting. `before`/`after` are `TerrainLayer.snapshot()`
    results captured at mouse-press and mouse-release; redo/undo swap between them and
    re-render only the stroke's bounding box, not the whole map."""

    def __init__(self, window: "MainWindow", before: list, after: list, bounds: tuple):
        super().__init__("Paint terrain")
        self.window = window
        self.before = before
        self.after = after
        self.bounds = bounds

    def _apply(self, snap):
        self.window.terrain_layer.restore(snap)
        self.window.redraw_terrain_bounds(self.bounds)
        self.window.setWindowTitle(self.window._title())

    def redo(self):
        self._apply(self.after)

    def undo(self):
        self._apply(self.before)


# ---------------------------------------------------------------------------
# Palette (directory-grouped tree, lazy thumbnails, drag source)
# ---------------------------------------------------------------------------

class PaletteTree(QTreeWidget):
    """Drag source: mime text is the full model path of the dragged leaf."""

    def mimeData(self, items):
        md = QMimeData()
        leaves = [it for it in items if it.data(0, Qt.UserRole)]
        if leaves:
            md.setText(leaves[0].data(0, Qt.UserRole))
        return md


# ---------------------------------------------------------------------------
# Map view (click-to-place, drag-drop-to-place, otherwise normal QGraphicsView)
# ---------------------------------------------------------------------------

# Added to the depth of everything but scenery while Markers on Top is on. Map y tops
# out in the low thousands; the highlight ring sits at 1e9, above this.
MARKER_DEPTH = 1e6

# What Show Markers (M) toggles: every layer of point markers. Not scenery, and not
# areas, which start hidden and have their own row in the Layers panel.
MARKER_LAYERS = ("loot", "characters", "logic", "effects")

PREFAB_PREFIX = "prefab:"   # palette leaf data for a prefab; no model path starts so


class MapView(QGraphicsView):
    # A 4096x960 map does not fit on screen at 1:1, so zooming out far enough to see the
    # whole thing matters more here than zooming in. Lower bound is generous for that.
    MIN_SCALE = 0.05
    MAX_SCALE = 8.0
    ZOOM_STEP = 1.25

    def __init__(self, scene: QGraphicsScene, window: "MainWindow"):
        super().__init__(scene)
        self.window = window
        self._cycle_from = None      # (item, press view pos, item map pos) at press
        self._cycle_at = None        # scene point a pending cycle steps through
        self._cycle_timer = QTimer(self)
        self._cycle_timer.setSingleShot(True)
        self._cycle_timer.timeout.connect(self._do_cycle)
        self.setDragMode(QGraphicsView.RubberBandDrag)
        self.setAcceptDrops(True)
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.AnchorViewCenter)
        # Needed so holding Alt swaps the cursor without waiting for a click, and so
        # keyPress/keyRelease reach us at all.
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self._eyedropper_cursor = make_eyedropper_cursor()
        self._cursor_is_dropper = False
        self._paint_mode = False
        self._paint_active = False
        self._paint_cursor = None
        self._run_mode = False
        self._run_start = None      # scene coords of the piece the run grows from
        self._pan_mode = False      # the Pan tool: plain left-drag pans
        self._pan_from = None
        self._space_held = False

    # -- panning ------------------------------------------------------------
    #
    # The map is 4096x960, so getting around is constant. Three ways, because the
    # obvious one is not available to everyone:
    #
    #   Space + left-drag   works in every mode, including mid-paint
    #   middle-drag         the desktop-mouse habit
    #   the Pan tool (H)    plain left-drag, for a laptop trackpad with no middle button
    #
    # Left-drag on empty canvas is deliberately NOT a pan here, unlike the dialogue
    # editor: rubber-band selection is load-bearing in this window because multi-select
    # feeds multi-delete. Hence the explicit tool rather than taking the gesture.
    #
    # Scrollbars are moved directly rather than switching to ScrollHandDrag, which only
    # listens to the left button and would take entity dragging with it.

    def pan_active(self) -> bool:
        return self._pan_mode or self._space_held

    def _start_pan(self, pos) -> None:
        self._pan_from = pos
        self.viewport().setCursor(Qt.ClosedHandCursor)

    def _end_pan(self) -> None:
        self._pan_from = None
        if self.pan_active():
            self.viewport().setCursor(Qt.OpenHandCursor)
        else:
            self.viewport().unsetCursor()
            self._cursor_is_dropper = False
            self.refresh_cursor()

    def _pan_by(self, pos) -> None:
        delta = pos - self._pan_from
        self._pan_from = pos
        h, v = self.horizontalScrollBar(), self.verticalScrollBar()
        h.setValue(h.value() - delta.x())
        v.setValue(v.value() - delta.y())

    def set_pan_mode(self, enabled: bool) -> None:
        self._pan_mode = enabled
        self._pan_from = None
        if enabled:
            self.setDragMode(QGraphicsView.NoDrag)
            self.viewport().setCursor(Qt.OpenHandCursor)
        else:
            self.setDragMode(QGraphicsView.RubberBandDrag)
            self.viewport().unsetCursor()
            self._cursor_is_dropper = False
            self.refresh_cursor()

    def refresh_cursor(self) -> None:
        """Show the pipette whenever the next click would pick -- sticky mode OR Alt.

        Driven from mouse-move and key events rather than set once, because the Alt path
        has no toggle to hang it off: without this, holding Alt gives no feedback at all
        until you click and something unexpected happens.
        """
        want = self.window.eyedropper_active(QApplication.keyboardModifiers())
        if want == self._cursor_is_dropper:
            return
        self._cursor_is_dropper = want
        if want:
            self.viewport().setCursor(self._eyedropper_cursor)
        else:
            self.viewport().unsetCursor()

    def keyPressEvent(self, event):
        # [ and ] resize the brush, the usual paint-app binding. Handled here rather
        # than as a window-wide QAction shortcut so the keys still type normally in the
        # palette filter and the property fields -- a shortcut would swallow them
        # everywhere, which is the trap Backspace-to-delete already had to work around.
        if self._paint_mode and event.key() in (Qt.Key_BracketLeft, Qt.Key_BracketRight):
            step = -1 if event.key() == Qt.Key_BracketLeft else 1
            self.window.nudge_brush_radius(step)
            event.accept()
            return
        # Escape abandons a run in progress. Same reasoning as above for handling it
        # here: a window-wide Escape would also close dialogs and clear the filter box.
        if self._run_mode and event.key() == Qt.Key_Escape and self._run_start is not None:
            self.cancel_wall_run()
            event.accept()
            return
        # isAutoRepeat: holding Space repeats the press, which would otherwise reset the
        # cursor on every repeat while a drag is under way.
        if event.key() == Qt.Key_Space and not event.isAutoRepeat():
            self._space_held = True
            if self._pan_from is None:
                self.viewport().setCursor(Qt.OpenHandCursor)
            event.accept()
            return
        super().keyPressEvent(event)
        self.refresh_cursor()

    def keyReleaseEvent(self, event):
        if event.key() == Qt.Key_Space and not event.isAutoRepeat():
            self._space_held = False
            if self._pan_from is None:
                self._end_pan()
            event.accept()
            return
        super().keyReleaseEvent(event)
        self.refresh_cursor()

    def focusOutEvent(self, event):
        # Alt-tabbing with Space down would otherwise strand the view in pan mode, with
        # no key release ever arriving to clear it.
        if self._space_held:
            self._space_held = False
            self._pan_from = None
            self._end_pan()
        super().focusOutEvent(event)

    def enterEvent(self, event):
        super().enterEvent(event)
        self.refresh_cursor()

    def mouseMoveEvent(self, event):
        if self._pan_from is not None:
            self._pan_by(event.position().toPoint())
            event.accept()
            return
        if self._paint_mode:
            if self._paint_active and (event.buttons() & Qt.LeftButton):
                self._paint_at(event.position().toPoint())
            event.accept()
            return
        if self._run_mode and self._run_start is not None:
            scene_pos = self.mapToScene(event.position().toPoint())
            self.window.preview_wall_run(self._run_start,
                                         (scene_pos.x(), scene_pos.y()))
            event.accept()
            return
        super().mouseMoveEvent(event)
        self.refresh_cursor()

    # -- wall run mode ------------------------------------------------------

    def set_wall_run_mode(self, enabled: bool) -> None:
        """Switch the view between normal interaction and laying wall runs.

        Like paint mode this takes over left-drag, so RubberBandDrag goes off. The
        crosshair is the standard "you are drawing, not picking" cursor and reads as
        clearly different from both the arrow and the brush circle.
        """
        self._run_mode = enabled
        self.cancel_wall_run()
        if enabled:
            self.setDragMode(QGraphicsView.NoDrag)
            self.update_run_cursor()
        else:
            self.setDragMode(QGraphicsView.RubberBandDrag)
            self.viewport().unsetCursor()
            self._cursor_is_dropper = False
            self.refresh_cursor()

    def update_run_cursor(self) -> None:
        """Crosshair when a run can be laid, forbidden sign when it cannot.

        Only 8 of 4787 sprites have a hand-measured step, so "this piece cannot run" is
        the common case, not the exception. The first version said so in the status bar
        only, and the honest result was a tool that looked broken: you click, and
        nothing visible happens. The cursor makes the refusal impossible to miss before
        the click rather than after it.
        """
        if not self._run_mode:
            return
        can = self.window.run_vector_for(self.window.selected_palette_model) is not None
        self.viewport().setCursor(Qt.CrossCursor if can else Qt.ForbiddenCursor)

    def cancel_wall_run(self) -> None:
        self._run_start = None
        self.window.clear_wall_run_preview()

    # -- terrain paint mode -------------------------------------------------

    def set_terrain_paint_mode(self, enabled: bool) -> None:
        """Switch the view between normal interaction and terrain painting.

        RubberBandDrag is turned off while painting -- left-drag must paint, not select
        -- and restored on exit. The brush cursor is (re)built for the current zoom.
        """
        self._paint_mode = enabled
        self._paint_active = False
        if enabled:
            self.setDragMode(QGraphicsView.NoDrag)
            self.update_paint_cursor()
        else:
            self.setDragMode(QGraphicsView.RubberBandDrag)
            self.viewport().unsetCursor()
            self._cursor_is_dropper = False
            self.refresh_cursor()

    def update_paint_cursor(self) -> None:
        """Rebuild the brush cursor for the current radius setting and zoom level."""
        radius_cells = self.window.terrain_radius_spin.value()
        radius_world = radius_cells * GRID_CELL if radius_cells > 0 else GRID_CELL * 0.35
        radius_px = max(4.0, radius_world * self.current_scale())
        self._paint_cursor = make_brush_cursor(radius_px)
        if self._paint_mode:
            self.viewport().setCursor(self._paint_cursor)

    def _paint_at(self, view_pos) -> None:
        scene_pos = self.mapToScene(view_pos)
        self.window.paint_terrain_at(scene_pos.x(), scene_pos.y())

    # -- zoom ------------------------------------------------------------

    def current_scale(self) -> float:
        return self.transform().m11()

    def zoom_by(self, factor: float, anchor_under_mouse: bool = True) -> None:
        """Multiply the zoom, clamped. Keeping the point under the cursor fixed is what
        makes wheel zoom feel right; keyboard zoom anchors on the view centre instead."""
        target = self.current_scale() * factor
        if target < self.MIN_SCALE:
            factor = self.MIN_SCALE / self.current_scale()
        elif target > self.MAX_SCALE:
            factor = self.MAX_SCALE / self.current_scale()
        if abs(factor - 1.0) < 1e-9:
            return
        old_anchor = self.transformationAnchor()
        if not anchor_under_mouse:
            self.setTransformationAnchor(QGraphicsView.AnchorViewCenter)
        self.scale(factor, factor)
        self.setTransformationAnchor(old_anchor)
        self.window.report_zoom(self.current_scale())
        if self._paint_mode:
            self.update_paint_cursor()

    def zoom_in(self):
        self.zoom_by(self.ZOOM_STEP, anchor_under_mouse=False)

    def zoom_out(self):
        self.zoom_by(1 / self.ZOOM_STEP, anchor_under_mouse=False)

    def zoom_reset(self):
        self.resetTransform()
        self.window.report_zoom(self.current_scale())
        if self._paint_mode:
            self.update_paint_cursor()

    def zoom_fit(self):
        """Fit the whole map in the view -- the default on open for a wide map."""
        rect = self.scene().sceneRect()
        if rect.isEmpty():
            return
        self.fitInView(rect, Qt.KeepAspectRatio)
        self.window.report_zoom(self.current_scale())
        if self._paint_mode:
            self.update_paint_cursor()

    def wheelEvent(self, event):
        delta = event.angleDelta().y()
        if delta:
            self.zoom_by(self.ZOOM_STEP if delta > 0 else 1 / self.ZOOM_STEP)
            event.accept()
            return
        super().wheelEvent(event)

    def mousePressEvent(self, event):
        # Checked before the tool modes so Space-drag and middle-drag pan even while
        # painting terrain or laying a wall run.
        if event.button() == Qt.MiddleButton or (
                event.button() == Qt.LeftButton and self.pan_active()):
            self._start_pan(event.position().toPoint())
            event.accept()
            return
        if self._paint_mode:
            if event.button() == Qt.LeftButton:
                self._paint_active = True
                self.window.begin_paint_stroke()
                self._paint_at(event.position().toPoint())
                event.accept()
                return
            super().mousePressEvent(event)
            return
        if self._run_mode:
            if event.button() == Qt.LeftButton:
                scene_pos = self.mapToScene(event.position().toPoint())
                self._run_start = self.window.begin_wall_run(scene_pos.x(), scene_pos.y())
                if self._run_start is not None:
                    self.window.preview_wall_run(self._run_start, self._run_start)
                event.accept()
                return
            super().mousePressEvent(event)
            return
        if event.button() == Qt.LeftButton:
            # position() not pos(): the latter is deprecated in Qt 6 and warns on every
            # click, which is a lot of noise in a tool you click constantly.
            scene_pos = self.mapToScene(event.position().toPoint())
            # Entities only. scene.itemAt() also returns the terrain picture and the
            # validation circles, which cover the ground -- so "nothing under the
            # cursor" was never true over terrain, and click-to-place never fired.
            item = self.window.entity_at(scene_pos)

            # Eyedropper: pick the clicked entity's model in the palette, so "more of
            # that" does not mean hunting for it among 4787 entries. Alt is the usual
            # modifier for this in paint tools; the toolbar toggle does the same thing
            # without needing a modifier held.
            if self.window.eyedropper_active(event.modifiers()):
                item = self.window.entity_at(scene_pos, include_locked=True)
                if isinstance(item, EntityItem) and item.entity.model:
                    self.window.pick_model(item.entity.model)
                else:
                    self.window.statusBar().showMessage(
                        "Eyedropper: nothing under the cursor.", 3000)
                event.accept()
                return

            if self.window.selected_prefab is not None and item is None:
                self.window.place_prefab_at(scene_pos.x(), scene_pos.y(),
                                            self.window.selected_prefab)
                event.accept()
                return
            if self.window.selected_palette_model and item is None:
                shift = bool(event.modifiers() & Qt.ShiftModifier)
                self.window.place_entity_at(scene_pos.x(), scene_pos.y(), snap=shift)
                event.accept()
                return

            # Clicking where the one selected item is, without dragging, steps down to
            # the item beneath it (see mouseReleaseEvent). The selection can be anywhere
            # in the stack by then, so look through all of it, not just the top.
            selected = [it for it in self.scene().selectedItems()
                        if isinstance(it, MAP_ITEM_TYPES)]
            self._cycle_from = None
            if len(selected) == 1 and event.modifiers() == Qt.NoModifier:
                current = selected[0]
                stack = self.window.entities_at(scene_pos)
                if current in stack:
                    self._cycle_from = (current, event.position().toPoint(),
                                        (current.entity.x, current.entity.y))
                    if stack[0] is not current:
                        # Qt would select the topmost item here and restart the cycle.
                        # Keep the buried selection; it can be dragged once on top.
                        event.accept()
                        return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        if self._pan_from is not None and event.button() in (
                Qt.MiddleButton, Qt.LeftButton):
            self._end_pan()
            event.accept()
            return
        if self._paint_mode:
            if self._paint_active and event.button() == Qt.LeftButton:
                self._paint_active = False
                self.window.end_paint_stroke()
            event.accept()
            return
        if self._run_mode:
            if event.button() == Qt.LeftButton and self._run_start is not None:
                scene_pos = self.mapToScene(event.position().toPoint())
                self.window.commit_wall_run(self._run_start,
                                            (scene_pos.x(), scene_pos.y()))
                self.cancel_wall_run()
            event.accept()
            return
        super().mouseReleaseEvent(event)
        cycle, self._cycle_from = self._cycle_from, None
        if cycle is not None and event.button() == Qt.LeftButton:
            item, press_pos, press_xy = cycle
            moved = (event.position().toPoint() - press_pos).manhattanLength()
            if moved <= 3 and (item.entity.x, item.entity.y) == press_xy:
                # Deferred by the double-click interval: a double-click opens the
                # item's dialogue, and its first click must not have already moved
                # the selection to whatever lies underneath.
                self._cycle_at = self.mapToScene(press_pos)
                self._cycle_timer.start(QApplication.doubleClickInterval())

    def mouseDoubleClickEvent(self, event):
        self._cycle_timer.stop()
        super().mouseDoubleClickEvent(event)

    def _do_cycle(self) -> None:
        if self._cycle_at is not None:
            self.window.select_next_in_stack(self._cycle_at)
        self._cycle_at = None

    def contextMenuEvent(self, event):
        if self._paint_mode or self._run_mode:
            return
        scene_pos = self.mapToScene(event.pos())
        stack = self.window.entities_at(scene_pos)
        menu = QMenu(self)
        if not stack:
            menu.addAction("Nothing selectable here").setEnabled(False)
        else:
            menu.addSection(f"Select ({len(stack)} here, topmost first)")
            layer_names = dict(LAYERS)
            for it in stack:
                ent = it.entity
                label = ent.name.strip() or ent.model.rsplit("/", 1)[-1]
                act = menu.addAction(f"{label}    \u2014 {layer_names[it.layer]}")
                act.setCheckable(True)
                act.setChecked(it.isSelected())
                act.triggered.connect(lambda _=False, it=it: self.window.select_only(it))
        menu.exec(event.globalPos())

    def dragEnterEvent(self, event):
        if event.mimeData().hasText():
            event.acceptProposedAction()

    def dragMoveEvent(self, event):
        if event.mimeData().hasText():
            event.acceptProposedAction()

    def dropEvent(self, event):
        model = event.mimeData().text()
        pos = event.position().toPoint() if hasattr(event, "position") else event.pos()
        scene_pos = self.mapToScene(pos)
        if model.startswith(PREFAB_PREFIX):
            prefab = self.window.prefabs.get(model[len(PREFAB_PREFIX):])
            if prefab is not None:
                self.window.place_prefab_at(scene_pos.x(), scene_pos.y(), prefab)
                event.acceptProposedAction()
        elif model:
            self.window.place_entity_at(scene_pos.x(), scene_pos.y(), model=model)
            event.acceptProposedAction()


# ---------------------------------------------------------------------------
# Main window
# ---------------------------------------------------------------------------

class MainWindow(QMainWindow):
    def __init__(self, zax_path: Path, data_root: Path):
        super().__init__()
        self.doc = MapDocument(zax_path)
        # Coerce: several helpers do `data_root / "Cache" / ...`, which fails on a str.
        # main() happens to pass a Path, so a str only breaks for other callers/tests.
        data_root = Path(data_root)
        self.cat = SpriteCatalogue(data_root)
        self.data_root = data_root
        # modmanager works on the game directory, which is the data root's parent.
        self.game_dir = Path(data_root).resolve().parent
        self._deploy_proc = None

        # Terrain paint state. TerrainLayer parses the whole elevation grid up front, so
        # build it once here; None means this map has no Plasma Ground and terrain
        # painting stays disabled (the dock/action reflect that once _build_ui runs).
        try:
            self.terrain_layer = TerrainLayer(self.doc)
        except ValueError:
            self.terrain_layer = None
        self.terrain_paint_index = 0
        self._paint_snapshot = None          # TerrainLayer.snapshot() at stroke start
        self._paint_stroke_bounds = None     # union of dirty rects painted this stroke
        self._pending_redraw = None          # dirty rect awaiting the coalesced repaint
        self._redraw_timer = QTimer(self)
        self._redraw_timer.setSingleShot(True)
        self._redraw_timer.timeout.connect(self.flush_pending_redraw)

        self.pixmap_cache: dict[str, QPixmap | None] = {}
        self.blank_models: set[str] = set()   # drawn with blank_sprite_stand_in()
        self.entity_items: dict[int, EntityItem] = {}
        self.overlay_items: list[QGraphicsEllipseItem] = []
        self.highlight_items: list[QGraphicsItem] = []
        self.focused_node_id = None
        # Per-layer toggles (LAYERS keys), and whether a tool -- terrain paint, pan,
        # wall run -- has switched entity interaction off. refresh_item combines them.
        # Areas start hidden: ~45 outlines per map is clutter until you want them.
        self.layer_visible = {key: key != "areas" for key, _ in LAYERS}
        self.layer_locked = {key: False for key, _ in LAYERS}
        self._entities_interactive = True
        self.issues = []
        self.selected_palette_model: str | None = None
        self.selected_prefab: Prefab | None = None   # set instead of the model, never both
        self.prefabs: dict[str, Prefab] = {}
        self._prefab_root: QTreeWidgetItem | None = None
        self.last_placed_by_model: dict[str, tuple[float, float]] = {}
        # Wall run state
        self._run_preview_items: list[QGraphicsPixmapItem] = []
        self._run_preview_positions: list[tuple[int, int]] = []
        self._run_anchor_entity = None   # existing piece the run grows from, if any
        self._dialog_windows = []        # kept alive; Qt does not own them
        self._run_vec = None             # step resolved at drag start
        self._suppress_autoselect = False
        # Copied entities, as private snapshots of their nodes taken at copy time, so
        # moving or deleting the originals afterwards does not change what pastes.
        self._entity_clipboard: list[ResourceNode] = []
        self._paste_count = 0
        self._updating_props = False
        self._palette_leaf_items: list[QTreeWidgetItem] = []

        self.undo_stack = QUndoStack(self)

        self.validate_timer = QTimer(self)
        self.validate_timer.setSingleShot(True)
        self.validate_timer.timeout.connect(self.run_validate)

        self.filter_timer = QTimer(self)
        self.filter_timer.setSingleShot(True)
        self.filter_timer.timeout.connect(self.apply_filter)
        self.entity_filter_timer = QTimer(self)
        self.entity_filter_timer.setSingleShot(True)
        self.entity_filter_timer.timeout.connect(self.apply_entity_filter)

        self._build_scene()
        self._build_ui()

        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            self._load_terrain()
            self._populate_scene()
            self._populate_palette()
            self._populate_terrain_dock()
            # Directly, not via the validate timer: that is debounced by 300ms, so the
            # dock would sit empty for the first moments after a map opens.
            self.refresh_entity_list()
        finally:
            QApplication.restoreOverrideCursor()

        self.setWindowTitle(self._title())
        self.schedule_validate()

    # -- scene / terrain / entities ---------------------------------------

    def _build_scene(self):
        self.scene = QGraphicsScene(0, 0, self.doc.width, self.doc.height, self)
        self.scene.selectionChanged.connect(self.on_scene_selection_changed)
        self.view = MapView(self.scene, self)
        self.setCentralWidget(self.view)

    def _load_terrain(self):
        # Keep the Canvas (not just the QPixmap made from it) so a paint stroke can hand
        # zax_render.render_terrain a region and redraw just that rectangle afterwards.
        self.terrain_canvas = make_terrain_canvas(self.doc, self.data_root)
        self.terrain_pixmap = canvas_to_qpixmap(self.terrain_canvas)
        bg = QGraphicsPixmapItem(self.terrain_pixmap)
        bg.setZValue(-1000)
        bg.setPos(0, 0)
        self.scene.addItem(bg)
        self.terrain_item = bg

    def make_pixmap(self, model: str) -> QPixmap | None:
        if model in self.pixmap_cache:
            return self.pixmap_cache[model]
        data = self.cat.pixels(model)
        pm = pixels_to_qpixmap(data) if data is not None else None
        if data is not None and not any(px[3] for row in data["rows"] for px in row):
            # Decodes to nothing but transparency. ~1,900 placed objects in the shipped
            # maps do -- every hidden treasure (Special Effects/Secret Icon), the Dwarf
            # brick walls, candles, smoke -- because decode_icon reads the first frame
            # of the file's colour plane, and for these that frame is empty. Drawn as
            # is they are invisible, and unclickable too, since a pixmap item hit-tests
            # against its opaque pixels. Stand in a box of the same size and hotspot.
            pm = blank_sprite_stand_in(data["width"], data["height"])
            self.blank_models.add(model)
        self.pixmap_cache[model] = pm
        return pm

    def create_item(self, entity, *, marker: bool = False):
        if not entity.model and entity.polygon:
            item = PolygonItem(entity, self)
            item.set_hit_width(AREA_HIT_PX / max(self.view.current_scale(), 1e-6))
            self.refresh_item(item)
            return item
        info = self.cat.info(entity.model)
        pm = self.make_pixmap(entity.model)
        if info is None or pm is None:
            return None
        item = EntityItem(entity, pm, info, self, marker=marker)
        if entity.model in self.blank_models:
            item.setShapeMode(QGraphicsPixmapItem.BoundingRectShape)
            item.setToolTip(f"{entity.model}\n(sprite decodes blank; drawn as a box)")
        # Entities placed/undone while a tool has switched entities off must match
        # whatever is already on the map, and likewise for the layer toggles.
        self.refresh_item(item)
        return item

    def _populate_scene(self):
        for ent in self.doc.entities():
            if not ent.model and not ent.polygon:
                continue            # no art to draw and no position that means anything
            item = self.create_item(ent, marker=not ent.is_scenery())
            if item is None:
                continue
            self.scene.addItem(item)
            self.entity_items[id(ent.node)] = item

    # -- palette ------------------------------------------------------------

    def _build_ui(self):
        # Palette dock
        palette_widget = QWidget()
        palette_layout = QVBoxLayout(palette_widget)
        self.filter_edit = QLineEdit()
        self.filter_edit.setPlaceholderText("Filter models...")
        self.filter_edit.textChanged.connect(lambda _: self.filter_timer.start(150))
        palette_layout.addWidget(self.filter_edit)

        self.palette_tree = PaletteTree()
        self.palette_tree.setHeaderHidden(True)
        self.palette_tree.setDragEnabled(True)
        self.palette_tree.itemSelectionChanged.connect(self.on_palette_selection_changed)
        self.palette_tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.palette_tree.customContextMenuRequested.connect(self.on_palette_context_menu)
        palette_layout.addWidget(self.palette_tree, stretch=1)

        self.preview_label = QLabel("(no preview)")
        self.preview_label.setFixedHeight(100)
        self.preview_label.setAlignment(Qt.AlignCenter)
        palette_layout.addWidget(self.preview_label)

        palette_dock = QDockWidget("Palette", self)
        palette_dock.setWidget(palette_widget)
        self.addDockWidget(Qt.LeftDockWidgetArea, palette_dock)

        # Entity list. The map draws generators and spawn points as faded markers, but
        # two of them can sit at exactly the same coordinates -- Test Pocket has two
        # Lucia generators both at (900, 400) -- and then only the top one is clickable.
        # A list reaches every entity by name regardless of what is stacked on what.
        entity_widget = QWidget()
        entity_layout = QVBoxLayout(entity_widget)
        self.entity_search = QLineEdit()
        self.entity_search.setPlaceholderText("Find entity by name...  (Ctrl+F)")
        self.entity_search.setClearButtonEnabled(True)
        self.entity_search.textChanged.connect(
            lambda _: self.entity_filter_timer.start(120))
        # Enter jumps straight to the top hit, so the whole interaction can be
        # "Ctrl+F, type part of a name, Enter" without touching the mouse.
        self.entity_search.returnPressed.connect(self.focus_first_match)
        entity_layout.addWidget(self.entity_search)

        self.entity_list = QListWidget()
        self.entity_list.itemClicked.connect(self.on_entity_list_clicked)
        self.entity_list.itemDoubleClicked.connect(self.on_entity_list_double_clicked)
        entity_layout.addWidget(self.entity_list, stretch=1)

        self.entity_count_label = QLabel("")
        self.entity_count_label.setStyleSheet("color: #999;")
        entity_layout.addWidget(self.entity_count_label)

        self.entity_dock = entity_dock = QDockWidget("Entities", self)
        entity_dock.setWidget(entity_widget)
        self.addDockWidget(Qt.LeftDockWidgetArea, entity_dock)
        self.tabifyDockWidget(palette_dock, entity_dock)
        palette_dock.raise_()

        # Property dock
        prop_widget = QWidget()
        form = QFormLayout(prop_widget)
        self.prop_name = QLineEdit()
        self.prop_model = QLineEdit()
        self.prop_model.setReadOnly(True)
        self.prop_x = QDoubleSpinBox()
        self.prop_y = QDoubleSpinBox()
        for spin in (self.prop_x, self.prop_y):
            spin.setRange(-1_000_000, 1_000_000)
            spin.setDecimals(2)
        self.prop_visible = QCheckBox("Visible")
        self.prop_collideable = QCheckBox("Collideable")
        self.prop_half = QCheckBox("Half Height")
        self.prop_full = QCheckBox("Full Height")

        self.prop_name.editingFinished.connect(self.on_prop_name_changed)
        self.prop_x.editingFinished.connect(self.on_prop_pos_changed)
        self.prop_y.editingFinished.connect(self.on_prop_pos_changed)
        self.prop_visible.toggled.connect(self.on_prop_visible_changed)
        self.prop_collideable.toggled.connect(self.on_prop_collideable_changed)
        self.prop_half.toggled.connect(self.on_prop_half_changed)
        self.prop_full.toggled.connect(self.on_prop_full_changed)

        form.addRow("Name", self.prop_name)
        form.addRow("Model", self.prop_model)
        form.addRow("Position X", self.prop_x)
        form.addRow("Position Y", self.prop_y)
        form.addRow(self.prop_visible)
        form.addRow(self.prop_collideable)
        form.addRow(self.prop_half)
        form.addRow(self.prop_full)
        self.prop_spawner = QLabel()
        self.prop_spawner.setWordWrap(True)
        self.prop_spawner_button = QPushButton("Edit spawner...")
        self.prop_spawner_button.setToolTip("Which creatures this spawner makes, how many, and for which party strengths")
        self.prop_spawner_button.clicked.connect(self.edit_selected_spawner)
        form.addRow(self.prop_spawner)
        form.addRow(self.prop_spawner_button)

        prop_dock = QDockWidget("Properties", self)
        prop_dock.setWidget(prop_widget)
        self.addDockWidget(Qt.RightDockWidgetArea, prop_dock)
        self.show_entity_properties(None)

        # Issues dock
        self.issue_list = QListWidget()
        self.issue_list.itemClicked.connect(self.on_issue_clicked)
        issue_dock = QDockWidget("Validation Issues", self)
        issue_dock.setWidget(self.issue_list)
        self.addDockWidget(Qt.BottomDockWidgetArea, issue_dock)

        # Script dock: the action tree hanging off the selected entity. Tabbed with the
        # issue list rather than stacked -- both want the full width, and you are either
        # laying out geometry or writing behaviour, rarely both at once.
        self.script_dock_widget = ScriptDock(self)
        script_dock = QDockWidget("Entity Script", self)
        script_dock.setWidget(self.script_dock_widget)
        self.addDockWidget(Qt.BottomDockWidgetArea, script_dock)
        self.tabifyDockWidget(issue_dock, script_dock)
        issue_dock.raise_()

        # Terrain dock: texture picker + brush radius for terrain paint mode.
        terrain_widget = QWidget()
        terrain_layout = QVBoxLayout(terrain_widget)

        note = QLabel(
            "Texture order is light-to-dark and matters: adjacent indices are what a "
            "blend passes through, so a painted edge softens toward its neighbor in "
            "the list, not toward some other texture.")
        note.setWordWrap(True)
        note.setStyleSheet("color: palette(mid);")
        terrain_layout.addWidget(note)

        self.terrain_texture_list = QListWidget()
        self.terrain_texture_list.setIconSize(QSize(48, 48))
        self.terrain_texture_list.currentRowChanged.connect(self.on_terrain_texture_changed)
        terrain_layout.addWidget(self.terrain_texture_list, stretch=1)

        radius_form = QFormLayout()
        self.terrain_radius_spin = QSpinBox()
        self.terrain_radius_spin.setRange(0, 8)
        self.terrain_radius_spin.setValue(1)
        self.terrain_radius_spin.setToolTip(
            "Brush radius in grid cells (0 paints a single vertex).\n"
            "Painting always registers instantly; only the redraw costs time, and it\n"
            "grows with the area. On a large map a wide brush repaints in about half a\n"
            "second, so the picture lags the strokes slightly.")
        self.terrain_radius_spin.valueChanged.connect(self.on_terrain_radius_changed)
        radius_form.addRow("Brush radius", self.terrain_radius_spin)
        terrain_layout.addLayout(radius_form)

        terrain_dock = QDockWidget("Terrain", self)
        terrain_dock.setWidget(terrain_widget)
        self.addDockWidget(Qt.RightDockWidgetArea, terrain_dock)

        # Layers: one row per LAYERS entry, Show and Lock as checkable columns.
        self.layer_tree = QTreeWidget()
        self.layer_tree.setColumnCount(3)
        self.layer_tree.setHeaderLabels(["Layer", "Show", "Lock"])
        self.layer_tree.setRootIsDecorated(False)
        self.layer_tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.layer_tree.customContextMenuRequested.connect(self.on_layer_context_menu)
        self._layer_rows: dict[str, QTreeWidgetItem] = {}
        self._updating_layers = False
        for key, label in LAYERS:
            row = QTreeWidgetItem([label, "", ""])
            row.setData(0, Qt.UserRole, key)
            row.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable)
            row.setCheckState(1, Qt.Checked if self.layer_visible[key] else Qt.Unchecked)
            row.setCheckState(2, Qt.Unchecked)
            self.layer_tree.addTopLevelItem(row)
            self._layer_rows[key] = row
        self.layer_tree.resizeColumnToContents(0)
        self.layer_tree.itemChanged.connect(self.on_layer_row_changed)
        layer_dock = QDockWidget("Layers", self)
        layer_dock.setWidget(self.layer_tree)
        self.addDockWidget(Qt.RightDockWidgetArea, layer_dock)

        # Menus
        file_menu = self.menuBar().addMenu("&File")
        save_action = file_menu.addAction("&Save")
        save_action.setShortcut(QKeySequence.Save)
        save_action.triggered.connect(self.save)
        file_menu.addSeparator()
        self.deploy_action = file_menu.addAction("&Deploy to game...")
        self.deploy_action.setShortcut(QKeySequence("Ctrl+B"))
        self.deploy_action.setStatusTip(
            "Save, then run modmanager install + build so the change reaches the game "
            "(several minutes)")
        self.deploy_action.triggered.connect(self.deploy)

        edit_menu = self.menuBar().addMenu("&Edit")
        undo_action = self.undo_stack.createUndoAction(self, "&Undo")
        undo_action.setShortcut(QKeySequence.Undo)
        redo_action = self.undo_stack.createRedoAction(self, "&Redo")
        redo_action.setShortcut(QKeySequence("Ctrl+Shift+Z"))
        edit_menu.addAction(undo_action)
        edit_menu.addAction(redo_action)
        edit_menu.addSeparator()
        self.delete_action = delete_action = edit_menu.addAction("&Delete Entity")
        # Backspace as well as Delete: on a laptop keyboard Delete is often awkward or
        # absent, and Backspace is what the hand reaches for.
        delete_action.setShortcuts([QKeySequence(Qt.Key_Delete),
                                    QKeySequence(Qt.Key_Backspace)])
        delete_action.triggered.connect(self.delete_selected)
        copy_action = edit_menu.addAction("&Copy Entity")
        copy_action.setShortcut(QKeySequence.Copy)
        copy_action.triggered.connect(self.copy_selected)
        paste_action = edit_menu.addAction("&Paste Entity")
        paste_action.setShortcut(QKeySequence.Paste)
        paste_action.setStatusTip(
            "Paste the copied entities at the mouse cursor (or beside the originals)")
        paste_action.triggered.connect(self.paste_entities)
        spawner_action = edit_menu.addAction("Add Creature &Spawner...")
        spawner_action.setStatusTip(
            "Place a spawner for any creature, your mod's new ones included, at the centre of the view")
        spawner_action.triggered.connect(self.add_spawner)
        prefab_action = edit_menu.addAction("Save Selection as P&refab...")
        prefab_action.setStatusTip(
            "Store the selected entities as one placeable group in the palette's Prefabs")
        prefab_action.triggered.connect(self.save_selection_as_prefab)
        edit_menu.addSeparator()
        find_action = edit_menu.addAction("&Find Entity...")
        find_action.setShortcut(QKeySequence.Find)
        find_action.setStatusTip(
            "Search placed entities by name and centre the view on the match.")
        find_action.triggered.connect(self.focus_entity_search)

        tools_menu = self.menuBar().addMenu("&Tools")
        self.eyedropper_action = tools_menu.addAction("&Eyedropper")
        self.eyedropper_action.setCheckable(True)
        self.eyedropper_action.setShortcut(QKeySequence("I"))
        self.eyedropper_action.setStatusTip(
            "Click an object to select its model in the palette (or hold Alt)")
        self.eyedropper_action.toggled.connect(self.on_eyedropper_toggled)

        self.dialogue_action = tools_menu.addAction("Open &Dialogue for Selection")
        self.dialogue_action.setShortcut(QKeySequence("Ctrl+D"))
        self.dialogue_action.setStatusTip(
            "Open the .DialogTree this entity's scripts point at (or double-click it)")
        self.dialogue_action.triggered.connect(self.open_dialogue_for_selection)
        tools_menu.addSeparator()

        self.pan_action = tools_menu.addAction("&Pan")
        self.pan_action.setCheckable(True)
        self.pan_action.setShortcut(QKeySequence("H"))
        self.pan_action.setStatusTip(
            "Left-drag to move around the map. Hold Space to pan without leaving the "
            "current tool; middle-drag works too")
        self.pan_action.toggled.connect(self.on_pan_toggled)

        self.wall_run_action = tools_menu.addAction("&Wall Run")
        self.wall_run_action.setCheckable(True)
        self.wall_run_action.setShortcut(QKeySequence("R"))
        self.wall_run_action.setStatusTip(
            "Drag to lay a run of the selected wall piece along its measured tiling "
            "vector; start on an existing piece to extend a run")
        self.wall_run_action.toggled.connect(self.on_wall_run_toggled)

        self.terrain_paint_action = tools_menu.addAction("&Terrain Paint")
        self.terrain_paint_action.setCheckable(True)
        self.terrain_paint_action.setShortcut(QKeySequence("T"))
        self.terrain_paint_action.setStatusTip(
            "Left-drag to paint the selected ground texture index onto the terrain grid")
        self.terrain_paint_action.toggled.connect(self.on_terrain_paint_toggled)

        view_menu = self.menuBar().addMenu("&View")
        zoom_in = view_menu.addAction("Zoom &In")
        zoom_in.setShortcuts([QKeySequence.ZoomIn, QKeySequence("Ctrl+=")])
        zoom_in.triggered.connect(self.view.zoom_in)
        zoom_out = view_menu.addAction("Zoom &Out")
        zoom_out.setShortcuts([QKeySequence.ZoomOut, QKeySequence("Ctrl+-")])
        zoom_out.triggered.connect(self.view.zoom_out)
        fit = view_menu.addAction("&Fit Map in Window")
        fit.setShortcut(QKeySequence("Ctrl+0"))
        fit.triggered.connect(self.view.zoom_fit)
        actual = view_menu.addAction("&Actual Size (100%)")
        actual.setShortcut(QKeySequence("Ctrl+1"))
        actual.triggered.connect(self.view.zoom_reset)
        view_menu.addSeparator()
        self.isolate_action = view_menu.addAction("&Isolate Found Entity")
        self.isolate_action.setCheckable(True)
        self.isolate_action.setShortcut(QKeySequence("Ctrl+Shift+I"))
        self.isolate_action.setStatusTip(
            "Hide everything except the entity you last selected. Big building "
            "sprites are sorted in front of small markers that sit at a lower y, "
            "so a door can be completely buried by its own building.")
        self.isolate_action.toggled.connect(self.on_isolate_toggled)

        self.markers_action = view_menu.addAction("Show &Markers")
        self.markers_action.setCheckable(True)
        self.markers_action.setChecked(True)
        self.markers_action.setShortcut(QKeySequence("M"))
        self.markers_action.setStatusTip(
            "Show spawn points, doors, generators and other non-scenery entities")
        self.markers_action.toggled.connect(self.on_markers_toggled)

        self.markers_on_top_action = view_menu.addAction("Markers on &Top")
        self.markers_on_top_action.setCheckable(True)
        self.markers_on_top_action.setChecked(True)
        self.markers_on_top_action.setShortcut(QKeySequence("Shift+M"))
        self.markers_on_top_action.setStatusTip(
            "Draw treasures, chests, spawners, triggers and effects above all scenery, "
            "so a rock drawn in front cannot hide them. Off shows the game's own order.")
        self.markers_on_top_action.toggled.connect(self.on_markers_on_top_toggled)

        self.lock_scenery_action = view_menu.addAction("&Lock Scenery")
        self.lock_scenery_action.setCheckable(True)
        self.lock_scenery_action.setShortcut(QKeySequence("Shift+L"))
        self.lock_scenery_action.setStatusTip(
            "Scenery stays visible but cannot be clicked, dragged or box-selected -- "
            "for picking out treasures and triggers in a dense cave. The eyedropper "
            "still reads it.")
        self.lock_scenery_action.toggled.connect(
            lambda on: self.set_layer_locked("scenery", on))

        self.statusBar()
        self.zoom_label = QLabel()
        self.statusBar().addPermanentWidget(self.zoom_label)

    def _populate_palette(self):
        self._populate_prefabs()
        self.models = self.cat.list_models()
        group_cache: dict[tuple, QTreeWidgetItem] = {}
        for model in self.models:
            parts = model.split("/")
            parent = None
            prefix: tuple = ()
            for part in parts[:-1]:
                prefix = prefix + (part,)
                node = group_cache.get(prefix)
                if node is None:
                    node = QTreeWidgetItem([part])
                    if parent is None:
                        self.palette_tree.addTopLevelItem(node)
                    else:
                        parent.addChild(node)
                    group_cache[prefix] = node
                parent = node
            leaf = QTreeWidgetItem([parts[-1]])
            leaf.setData(0, Qt.UserRole, model)
            # Say which assets tile before they are picked, not after they are placed.
            # The Fence set looks like wall material and is not -- laying it in a run
            # leaves a visible jog at every joint, which cost a build cycle to discover.
            vec = tiling_vector(model)
            if vec is not None:
                leaf.setText(0, f"{parts[-1]}   [tiles {vec[0]},{vec[1]}]")
                leaf.setForeground(0, QBrush(QColor(150, 220, 150)))
                leaf.setToolTip(0, f"{model}\nTiles into runs; step {vec[0]},{vec[1]}. "
                                   f"Hold Shift when placing to snap to it.")
            elif known_non_tiling(model):
                leaf.setForeground(0, QBrush(QColor(220, 160, 120)))
                leaf.setToolTip(0, f"{model}\nScatter decoration - does NOT tile into "
                                   f"runs. Laying these end to end leaves visible gaps.")
            else:
                leaf.setToolTip(0, model)
            if parent is None:
                self.palette_tree.addTopLevelItem(leaf)
            else:
                parent.addChild(leaf)
            self._palette_leaf_items.append(leaf)

    def _populate_prefabs(self, select_key: str | None = None) -> None:
        """(Re)build the Prefabs branch of the palette from both libraries. It goes
        first, above the 4787 raw sprites, since it is what a room is built from."""
        vanilla = load_library(VANILLA_LIBRARY, builtin=True)
        try:
            user = load_library(USER_LIBRARY, builtin=False)
        except (OSError, ValueError, KeyError) as exc:
            # A hand-edited or half-written file must not stop the editor opening.
            user = []
            self.statusBar().showMessage(f"Could not read {USER_LIBRARY}: {exc}", 10000)
        self.prefabs = {p.key: p for p in vanilla + user}

        if self._prefab_root is not None:
            stale = set()
            stack = [self._prefab_root]
            while stack:
                it = stack.pop()
                stale.add(id(it))
                stack.extend(it.child(i) for i in range(it.childCount()))
            self._palette_leaf_items = [leaf for leaf in self._palette_leaf_items
                                        if id(leaf) not in stale]
            self.palette_tree.takeTopLevelItem(
                self.palette_tree.indexOfTopLevelItem(self._prefab_root))
        root = self._prefab_root = QTreeWidgetItem(["\u2605 Prefabs"])
        self.palette_tree.insertTopLevelItem(0, root)
        mine = QTreeWidgetItem(["My prefabs"])
        shipped = QTreeWidgetItem(["From the shipped maps"])
        root.addChildren([mine, shipped])
        groups: dict[str, QTreeWidgetItem] = {}
        selected = None
        for prefab in self.prefabs.values():
            parent = mine
            if prefab.builtin:
                parent = groups.get(prefab.folder)
                if parent is None:
                    parent = groups[prefab.folder] = QTreeWidgetItem([prefab.folder])
                    shipped.addChild(parent)
            label = prefab.name + (f"   [x{prefab.seen}]" if prefab.seen else "")
            leaf = QTreeWidgetItem([label])
            leaf.setData(0, Qt.UserRole, PREFAB_PREFIX + prefab.key)
            leaf.setForeground(0, QBrush(QColor(150, 190, 240)))
            parts = "\n".join(
                f"  {n.get('Model')}" + (f"  ({dx:+},{dy:+})" if dx or dy else "")
                for dx, dy, n in prefab.pieces)
            where = (f"Used {prefab.seen} times in the shipped maps." if prefab.builtin
                     else f"Yours; stored in {USER_LIBRARY}. Right-click to delete.")
            leaf.setToolTip(0, f"{len(prefab.pieces)} pieces:\n{parts}\n{where}")
            parent.addChild(leaf)
            self._palette_leaf_items.append(leaf)
            if prefab.key == select_key:
                selected = leaf
        if not mine.childCount():
            hint = QTreeWidgetItem(["(select entities, then Edit > Save Selection as Prefab)"])
            hint.setDisabled(True)
            mine.addChild(hint)
        root.setExpanded(True)
        mine.setExpanded(True)
        if selected is not None:
            self.palette_tree.setCurrentItem(selected)
            self.palette_tree.scrollToItem(selected)

    def apply_filter(self):
        text = self.filter_edit.text().strip().lower()
        for leaf in self._palette_leaf_items:
            model = leaf.data(0, Qt.UserRole) or ""
            leaf.setHidden(bool(text) and text not in model.lower())

        def update_group(item: QTreeWidgetItem) -> bool:
            any_visible = False
            for i in range(item.childCount()):
                child = item.child(i)
                if child.childCount() > 0:
                    visible = update_group(child)
                else:
                    visible = not child.isHidden()
                any_visible = any_visible or visible
            item.setHidden(not any_visible)
            return any_visible

        for i in range(self.palette_tree.topLevelItemCount()):
            update_group(self.palette_tree.topLevelItem(i))
        if text:
            self.palette_tree.expandAll()

    def on_palette_selection_changed(self):
        items = self.palette_tree.selectedItems()
        model = items[0].data(0, Qt.UserRole) if items else None
        self.selected_prefab = None
        if model and model.startswith(PREFAB_PREFIX):
            self.selected_palette_model = None
            self.selected_prefab = self.prefabs.get(model[len(PREFAB_PREFIX):])
            pm = self.prefab_pixmap(self.selected_prefab) if self.selected_prefab else None
            if pm is not None:
                self.preview_label.setPixmap(
                    pm.scaled(96, 96, Qt.KeepAspectRatio, Qt.SmoothTransformation))
            else:
                self.preview_label.setPixmap(QPixmap())
                self.preview_label.setText("(no preview)")
            return
        self.selected_palette_model = model
        if model is None:
            self.preview_label.setText("(no preview)")
            self.preview_label.setPixmap(QPixmap())
            return
        pm = self.make_pixmap(model)
        if pm is not None and not pm.isNull():
            self.preview_label.setPixmap(
                pm.scaled(96, 96, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        else:
            self.preview_label.setText("(no preview)")
        self._show_tiling_status(model)

    # -- prefabs ----------------------------------------------------------------

    def prefab_pixmap(self, prefab: Prefab) -> QPixmap | None:
        """The group composited as it will be placed, pieces drawn in file order."""
        parts = []
        for dx, dy, node in prefab.pieces:
            model = node.get("Model") or ""
            info, pm = self.cat.info(model), self.make_pixmap(model)
            if info is not None and pm is not None and not pm.isNull():
                parts.append((dx - info.hotspot_x, dy - info.hotspot_y, pm))
        if not parts:
            return None
        x0 = min(x for x, _, _ in parts)
        y0 = min(y for _, y, _ in parts)
        x1 = max(x + pm.width() for x, _, pm in parts)
        y1 = max(y + pm.height() for _, y, pm in parts)
        out = QPixmap(int(x1 - x0), int(y1 - y0))
        out.fill(Qt.transparent)
        painter = QPainter(out)
        for x, y, pm in parts:
            painter.drawPixmap(int(x - x0), int(y - y0), pm)
        painter.end()
        return out

    def place_prefab_at(self, x: float, y: float, prefab: Prefab) -> None:
        x, y = round(x), round(y)
        self._add_copies([(n, x + dx, y + dy) for dx, dy, n in prefab.pieces],
                         f"Place {prefab.name}")
        self.statusBar().showMessage(
            f"Placed {prefab.name} ({len(prefab.pieces)} pieces). "
            f"Ctrl+Z removes the whole group.", 5000)

    def save_selection_as_prefab(self) -> None:
        items = [it for it in self.scene.selectedItems() if isinstance(it, MAP_ITEM_TYPES)]
        if not items:
            self.statusBar().showMessage(
                "Select the entities to save first (drag a box around them).", 5000)
            return
        default = " + ".join(it.entity.model.rsplit("/", 1)[-1] for it in items[:3])
        name, ok = QInputDialog.getText(
            self, "Save prefab", f"Name for this {len(items)}-piece prefab:", text=default)
        name = name.strip()
        if not ok or not name:
            return
        user = [p for p in self.prefabs.values() if not p.builtin]
        if any(p.name == name for p in user):
            if QMessageBox.question(self, "Save prefab", f'Replace your prefab "{name}"?'
                                    ) != QMessageBox.Yes:
                return
            user = [p for p in user if p.name != name]
        prefab = prefab_from_nodes(name, [it.entity.node for it in items])
        try:
            save_library(USER_LIBRARY, user + [prefab])
        except OSError as exc:
            QMessageBox.warning(self, "Save prefab", f"Could not write {USER_LIBRARY}:\n{exc}")
            return
        self._populate_prefabs(select_key=prefab.key)
        self.statusBar().showMessage(
            f'Saved prefab "{name}" ({len(items)} pieces) to the palette.', 5000)

    def on_palette_context_menu(self, pos) -> None:
        leaf = self.palette_tree.itemAt(pos)
        data = leaf.data(0, Qt.UserRole) if leaf is not None else None
        prefab = (self.prefabs.get(data[len(PREFAB_PREFIX):])
                  if data and data.startswith(PREFAB_PREFIX) else None)
        if prefab is None or prefab.builtin:
            return
        menu = QMenu(self)
        delete = menu.addAction(f'Delete prefab "{prefab.name}"')
        if menu.exec(self.palette_tree.viewport().mapToGlobal(pos)) is not delete:
            return
        user = [p for p in self.prefabs.values() if not p.builtin and p.key != prefab.key]
        try:
            save_library(USER_LIBRARY, user)
        except OSError as exc:
            QMessageBox.warning(self, "Delete prefab", f"Could not write {USER_LIBRARY}:\n{exc}")
            return
        self.selected_prefab = None
        self._populate_prefabs()

    # -- placement / snapping ------------------------------------------------

    def place_entity_at(self, x: float, y: float, model: str | None = None,
                         snap: bool = False):
        model = model or self.selected_palette_model
        if not model:
            return
        if snap:
            vec = tiling_vector(model)
            last = self.last_placed_by_model.get(model)
            if vec is not None and last is not None:
                x, y = last[0] + vec[0], last[1] + vec[1]
        x, y = round(x), round(y)
        cmd = AddEntityCommand(self, model, x, y)
        self.undo_stack.push(cmd)
        self.last_placed_by_model[model] = (x, y)

    # -- wall runs ------------------------------------------------------------

    def run_vector_for(self, model: str | None) -> tuple[int, int] | None:
        """The step to lay `model` at: hand-measured if known, else learned from the map."""
        if not model:
            return None
        return tiling_vector(model) or learn_vector_from_map(self.doc.entities(), model)

    ANCHOR_RADIUS = 48      # world units; how close a click must be to snap to a piece

    def _anchor_near(self, model: str, x: float, y: float):
        """The placed piece of `model` nearest (x, y), within ANCHOR_RADIUS.

        Proximity rather than scene.itemAt: QGraphicsPixmapItem hit-tests against the
        pixmap's alpha mask, and an entity's own position is its hotspot -- for a wall
        that is the base of the sprite, which is usually a transparent pixel. Hit-testing
        there missed the piece being clicked on almost every time.
        """
        best, best_d = None, self.ANCHOR_RADIUS
        for ent in self.doc.entities():
            if ent.model != model:
                continue
            d = math.hypot(ent.x - x, ent.y - y)
            if d <= best_d:
                best, best_d = ent, d
        return best

    def begin_wall_run(self, x: float, y: float):
        """Start a run at (x, y), or at the piece already under the cursor.

        Anchoring to an existing piece of the same model is what makes the tool usable
        for extending a wall: click the last piece of a run, drag, and the new pieces
        continue the exact lattice instead of starting a parallel one a few units off.
        Returns the start point, or None if there is nothing to lay.
        """
        model = self.selected_palette_model
        if not model:
            self.statusBar().showMessage(
                "Wall run: select a wall piece in the palette first.", 6000)
            return None
        if self.run_vector_for(model) is None:
            probe = plan_wall_run(model, (x, y), (x, y))
            self.statusBar().showMessage(
                self._run_message(probe, probe.positions, 0), 8000)
            return None

        # Resolve the step once per drag. Learning it walks every entity and counts
        # pairwise deltas, and preview runs on every mouse-move -- doing it per move
        # would make a long drag crawl. It also cannot change mid-drag: ghosts are not
        # entities, so there is nothing new for it to learn from until release.
        self._run_vec = self.run_vector_for(model)
        anchor = self._anchor_near(model, x, y)
        self._run_anchor_entity = anchor
        return (anchor.x, anchor.y) if anchor is not None else (x, y)

    def _run_message(self, run, placements, skipped) -> str:
        """Always says something. A run that adds nothing is the case most in need of
        explaining -- silence there is what makes the tool look broken."""
        if run.reason:
            msg = run.reason
            if run.alternatives:
                names = ", ".join(m.rsplit("/", 1)[-1] for m in run.alternatives)
                msg += f"  Pieces that do: {names}."
            return msg

        name = run.model.rsplit("/", 1)[-1]
        if not placements:
            step = self._run_vec or (0, 0)
            if skipped:
                return (f"{name}: nothing to add, all {skipped} position"
                        f"{'' if skipped == 1 else 's'} already filled. "
                        f"Drag past the end of the run to extend it.")
            return (f"{name}: drag further -- the next piece sits "
                    f"{step[0]}, {step[1]} from here.")

        n = len(placements)
        msg = f"{name}: {n} piece{'' if n == 1 else 's'}"
        if skipped:
            msg += f" ({skipped} already there)"
        if run.off_axis >= 1:
            msg += f", {run.off_axis:.0f} px off the drag"
        if run.truncated:
            msg += f" (capped at {MAX_RUN_PIECES})"
        return msg

    OCCUPIED_EPS = 4        # world units; closer than this counts as the same spot

    def _plan_run(self, start, end):
        """Plan the run, then drop every position that already holds this piece.

        Skipping occupied positions rather than just the anchor is what stops the tool
        stacking invisible duplicates: dragging back along a wall you already built used
        to place a second copy of every piece, exactly on top of the first. As a bonus
        the same rule makes the tool fill *gaps* in an existing run and leave the rest
        alone, which is the case that let the arena ship with an open corner.

        Returns (run, placements, skipped).
        """
        model = self.selected_palette_model
        run = plan_wall_run(model, start, end, vec=self._run_vec)
        if not run.positions:
            return run, [], 0
        taken = [(e.x, e.y) for e in self.doc.entities() if e.model == model]
        placements = [
            p for p in run.positions
            if not any(math.hypot(p[0] - tx, p[1] - ty) <= self.OCCUPIED_EPS
                       for tx, ty in taken)
        ]
        return run, placements, len(run.positions) - len(placements)

    def preview_wall_run(self, start, end) -> None:
        run, placements, skipped = self._plan_run(start, end)
        self.statusBar().showMessage(self._run_message(run, placements, skipped))

        # Rebuild only when the plan actually changed. A drag fires hundreds of moves and
        # most land on the same step, so re-creating a 40-item ghost each time is wasted
        # work that shows up as lag on a long run.
        if placements == self._run_preview_positions:
            return
        self._run_preview_positions = list(placements)
        self.clear_wall_run_preview(keep_positions=True)
        pixmap = self.make_pixmap(run.model)
        info = self.cat.info(run.model) if pixmap is not None else None
        if pixmap is None or info is None:
            return
        for px, py in placements:
            ghost = QGraphicsPixmapItem(pixmap)
            ghost.setPos(px - info.hotspot_x, py - info.hotspot_y)
            ghost.setZValue(py)
            ghost.setOpacity(0.5)
            self.scene.addItem(ghost)
            self._run_preview_items.append(ghost)

    def clear_wall_run_preview(self, *, keep_positions: bool = False) -> None:
        for ghost in self._run_preview_items:
            self.scene.removeItem(ghost)
        self._run_preview_items = []
        if not keep_positions:
            self._run_preview_positions = []

    def commit_wall_run(self, start, end) -> None:
        run, placements, skipped = self._plan_run(start, end)
        if not placements:
            # Always report. A release that adds nothing used to say nothing at all,
            # which is indistinguishable from the tool being broken.
            self.statusBar().showMessage(self._run_message(run, placements, skipped), 8000)
            return
        label = f"Lay {len(placements)} x {run.model.rsplit('/', 1)[-1]}"
        self._suppress_autoselect = True
        try:
            self.undo_stack.beginMacro(label)
            for px, py in placements:
                self.undo_stack.push(AddEntityCommand(self, run.model, px, py))
            self.undo_stack.endMacro()
        finally:
            self._suppress_autoselect = False
        self.last_placed_by_model[run.model] = placements[-1]
        self.statusBar().showMessage(f"{label}. Ctrl+Z undoes the whole run.", 5000)

    def push_move(self, entity, item, old, new):
        self.undo_stack.push(MoveEntityCommand(self, entity, item, old, new))

    def commit_drag(self, start: dict) -> None:
        """Write a finished drag back to the map: every item whose picture moved from
        its recorded start, as one undo step."""
        moves = []
        for item, (old_x, old_y) in start.items():
            new_x, new_y = item.dragged_anchor()
            if round(new_x, 3) != round(old_x, 3) or round(new_y, 3) != round(old_y, 3):
                moves.append((item, (old_x, old_y), (new_x, new_y)))
        if len(moves) > 1:
            self.undo_stack.beginMacro(f"Move {len(moves)} entities")
        for item, old, new in moves:
            self.push_move(item.entity, item, old, new)
        if len(moves) > 1:
            self.undo_stack.endMacro()

    def select_item(self, item: EntityItem):
        # Laying a run pushes one Add per piece, and each would otherwise select and
        # centre on itself -- forty selection changes and forty view jumps for one drag,
        # ending with the camera parked on the last piece.
        if self._suppress_autoselect:
            return
        self.scene.clearSelection()
        item.setSelected(True)
        self.view.centerOn(item)

    def delete_selected(self):
        # Delete and Backspace are window-wide shortcuts, so they fire even when focus is
        # in the palette filter or a property field -- where both keys must edit text
        # instead. Without this guard, backspacing a typo in the filter box silently
        # deletes whatever happens to be selected on the map.
        # self.focusWidget() before the application-wide one: the latter returns None
        # whenever the window is not active, and a None there would fall straight
        # through to the delete.
        focus = self.focusWidget() or QApplication.focusWidget()
        if isinstance(focus, (QLineEdit, QAbstractSpinBox, QPlainTextEdit)):
            return
        items = [it for it in self.scene.selectedItems() if isinstance(it, MAP_ITEM_TYPES)]
        if not items:
            return
        if len(items) > 1:
            self.undo_stack.beginMacro("Delete entities")
        for item in items:
            self.undo_stack.push(DeleteEntityCommand(self, item.entity, item))
        if len(items) > 1:
            self.undo_stack.endMacro()

    def _text_has_focus(self) -> bool:
        # Same reasoning as delete_selected: Ctrl+C/V in the filter box or a property
        # field must copy text, not entities.
        focus = self.focusWidget() or QApplication.focusWidget()
        return isinstance(focus, (QLineEdit, QAbstractSpinBox, QPlainTextEdit))

    def copy_selected(self):
        if self._text_has_focus():
            return
        items = [it for it in self.scene.selectedItems() if isinstance(it, MAP_ITEM_TYPES)]
        if not items:
            self.statusBar().showMessage("Copy: nothing selected.", 3000)
            return
        self._entity_clipboard = [copy.deepcopy(it.entity.node) for it in items]
        self._paste_count = 0
        self.statusBar().showMessage(
            f"Copied {len(items)} entit{'y' if len(items) == 1 else 'ies'}.", 3000)

    def _add_copies(self, placements, label: str) -> list:
        """Clone each (node, x, y) into the map as one undo step and select the result.
        The pieces are marked as one group so they are not reported overlapping each
        other: stacked on one point is how a door or a lit wall is built."""
        self._suppress_autoselect = True
        try:
            self.undo_stack.beginMacro(label)
            cmds = []
            for node, x, y in placements:
                cmd = AddEntityCommand(self, node.get("Model") or "", x, y, source=node)
                self.undo_stack.push(cmd)
                cmds.append(cmd)
            self.undo_stack.endMacro()
        finally:
            self._suppress_autoselect = False
        if len(cmds) > 1:
            self.doc.group_together([c.entity for c in cmds])
            self.schedule_validate()
        self.scene.clearSelection()
        for cmd in cmds:
            if cmd.item is not None:
                cmd.item.setSelected(True)
        return cmds

    def paste_entities(self):
        if self._text_has_focus() or not self._entity_clipboard:
            return
        anchors = [node_anchor(n) for n in self._entity_clipboard]
        xs = [x for x, _ in anchors]
        ys = [y for _, y in anchors]
        cx, cy = sum(xs) / len(xs), sum(ys) / len(ys)
        # At the mouse if it is over the map -- that is where you were looking -- keeping
        # the group's layout. Otherwise beside the originals, stepping further each time
        # so repeated pastes do not stack invisibly on one spot.
        view_pos = self.view.viewport().mapFromGlobal(QCursor.pos())
        if self.view.viewport().rect().contains(view_pos):
            target = self.view.mapToScene(view_pos)
            dx, dy = target.x() - cx, target.y() - cy
        else:
            self._paste_count += 1
            dx = dy = 32 * self._paste_count

        n = len(self._entity_clipboard)
        cmds = self._add_copies(
            [(node, round(x + dx), round(y + dy))
             for node, x, y in zip(self._entity_clipboard, xs, ys)],
            f"Paste {n} entit{'y' if n == 1 else 'ies'}")
        named = [c.entity.name for c in cmds if c.entity.name]
        msg = f"Pasted {n} entit{'y' if n == 1 else 'ies'}."
        if named:
            # Scripts find entities by name, so a pasted copy answers to the same one.
            msg += f" Note: copies keep their names ({', '.join(sorted(set(named)))})."
        self.statusBar().showMessage(msg, 6000)

    # -- properties dock ------------------------------------------------------

    def on_scene_selection_changed(self):
        items = [it for it in self.scene.selectedItems() if isinstance(it, MAP_ITEM_TYPES)]
        entity = items[0].entity if items else None
        self.show_entity_properties(entity)
        self.script_dock_widget.set_entity(entity)
        if entity is not None:
            self._show_tiling_status(entity.model)

    def show_entity_properties(self, entity):
        self._updating_props = True
        self._current_entity = entity
        enabled = entity is not None
        for w in (self.prop_name, self.prop_x, self.prop_y, self.prop_visible,
                  self.prop_collideable, self.prop_half, self.prop_full):
            w.setEnabled(enabled)
        if entity is None:
            self.prop_name.clear()
            self.prop_model.clear()
            self.prop_x.setValue(0)
            self.prop_y.setValue(0)
            self.prop_visible.setChecked(False)
            self.prop_collideable.setChecked(False)
            self.prop_half.setChecked(False)
            self.prop_full.setChecked(False)
        else:
            self.prop_name.setText(entity.name)
            self.prop_model.setText(entity.model)
            # The anchor: Position X/Y, or an area's centroid (editing it shifts the area).
            ax, ay = entity.anchor
            self.prop_x.setValue(ax)
            self.prop_y.setValue(ay)
            self.prop_visible.setChecked((entity.node.get("Visible") or "1") != "0")
            self.prop_collideable.setChecked((entity.node.get("Collideable") or "0") == "1")
            self.prop_half.setChecked((entity.node.get("Half Height") or "0") == "1")
            self.prop_full.setChecked((entity.node.get("Full Height") or "0") == "1")
        is_sp = entity is not None and spawners.is_spawner(entity.node)
        self.prop_spawner.setVisible(is_sp)
        self.prop_spawner_button.setVisible(is_sp)
        if is_sp:
            self.prop_spawner.setText("Spawns:\n" + spawners.summary(spawners.read(entity.node)))
        self._updating_props = False

    def on_prop_name_changed(self):
        if self._updating_props or self._current_entity is None:
            return
        self._current_entity.set_field("Name", self.prop_name.text())
        self.doc.dirty = True
        self.schedule_validate()

    def on_prop_pos_changed(self):
        if self._updating_props or self._current_entity is None:
            return
        entity = self._current_entity
        old = entity.anchor
        new = (self.prop_x.value(), self.prop_y.value())
        if round(old[0], 3) == round(new[0], 3) and round(old[1], 3) == round(new[1], 3):
            return
        item = self.entity_items.get(id(entity.node))
        if item is not None:
            self.push_move(entity, item, old, new)
        else:
            entity.move_anchor_to(*new)
            self.doc.dirty = True
            self.schedule_validate()

    def on_prop_visible_changed(self, checked: bool):
        if self._updating_props or self._current_entity is None:
            return
        entity = self._current_entity
        entity.set_field("Visible", "1" if checked else "0")
        item = self.entity_items.get(id(entity.node))
        if item is not None:
            self.refresh_item(item)
        self.doc.dirty = True
        self.schedule_validate()

    def on_prop_collideable_changed(self, checked: bool):
        if self._updating_props or self._current_entity is None:
            return
        self._current_entity.set_field("Collideable", "1" if checked else "0")
        self.doc.dirty = True
        self.schedule_validate()

    def on_prop_half_changed(self, checked: bool):
        if self._updating_props or self._current_entity is None:
            return
        entity = self._current_entity
        if checked:
            entity.set_field("Half Height", "1")
            entity.set_field("Full Height", "0")
            self._updating_props = True
            self.prop_full.setChecked(False)
            self._updating_props = False
        elif not self.prop_full.isChecked():
            # Mutually exclusive pair must keep exactly one set; re-check this one.
            self._updating_props = True
            self.prop_half.setChecked(True)
            self._updating_props = False
            return
        self.doc.dirty = True
        self.schedule_validate()

    def on_prop_full_changed(self, checked: bool):
        if self._updating_props or self._current_entity is None:
            return
        entity = self._current_entity
        if checked:
            entity.set_field("Full Height", "1")
            entity.set_field("Half Height", "0")
            self._updating_props = True
            self.prop_half.setChecked(False)
            self._updating_props = False
        elif not self.prop_half.isChecked():
            self._updating_props = True
            self.prop_full.setChecked(True)
            self._updating_props = False
            return
        self.doc.dirty = True
        self.schedule_validate()

    # -- validation overlay ------------------------------------------------

    def schedule_validate(self):
        self.setWindowTitle(self._title())
        self.validate_timer.start(300)

    def run_validate(self):
        self.issues = validate(self.doc, self.cat)
        self.issues += self._spawner_issues()
        self._refresh_issue_list()
        self._refresh_overlay()
        self.setWindowTitle(self._title())
        # Placing the second copy of a piece is what makes its step learnable, so the
        # run cursor can go from forbidden to crosshair purely as a result of an edit.
        self.view.update_run_cursor()
        # Adds, deletes and renames all land here, so this is the one place the entity
        # list -- and the layer counts -- have to be kept in step with.
        self.refresh_entity_list()
        self.refresh_layer_counts()

    def _refresh_issue_list(self):
        self.issue_list.clear()
        for issue in self.issues:
            li = QListWidgetItem(f"[{issue.severity}] {issue.message}")
            li.setData(Qt.UserRole, issue)
            if issue.severity == "error":
                li.setForeground(QColor("#c0392b"))
            self.issue_list.addItem(li)

    def _refresh_overlay(self):
        for it in self.overlay_items:
            self.scene.removeItem(it)
        self.overlay_items.clear()
        brush = QBrush(QColor(255, 0, 0, 70))
        pen = QPen(Qt.NoPen)
        for issue in self.issues:
            if issue.severity != "error":
                continue
            for ent in issue.entities:
                info = self.cat.info(ent.model)
                if info is None:
                    continue
                r = info.radius
                circle = QGraphicsEllipseItem(ent.x - r, ent.y - r, 2 * r, 2 * r)
                circle.setBrush(brush)
                circle.setPen(pen)
                circle.setZValue(-1)
                self.scene.addItem(circle)
                self.overlay_items.append(circle)

    def on_issue_clicked(self, list_item: QListWidgetItem):
        issue = list_item.data(Qt.UserRole)
        if not issue.entities:
            return
        item = self.entity_items.get(id(issue.entities[0].node))
        if item is not None:
            self.select_item(item)

    def _show_tiling_status(self, model: str):
        name = model.rsplit("/", 1)[-1]
        measured = tiling_vector(model)
        vec = measured or learn_vector_from_map(self.doc.entities(), model)
        if vec:
            source = "tiling step" if measured else "step learned from this map"
            self.statusBar().showMessage(
                f"{name}: {source} ({vec[0]}, {vec[1]}). Press R and drag to lay a run.")
        elif known_non_tiling(model):
            self.statusBar().showMessage(f"{name}: scatter decoration, does not tile.")
        else:
            self.statusBar().showMessage(
                f"{name}: no tiling step known. Place two where you want them and the "
                "run tool (R) will copy that spacing.")
        # The palette drives the run cursor: which piece is selected decides whether a
        # run is possible at all.
        self.view.update_run_cursor()

    # -- save / close ----------------------------------------------------

    def _title(self) -> str:
        star = "*" if self.doc.dirty else ""
        return f"{self.doc.path.name}{star} - Lionheart Map Editor"

    def report_zoom(self, scale: float) -> None:
        self.zoom_label.setText(f"  {scale * 100:.0f}%  ")
        width = AREA_HIT_PX / max(scale, 1e-6)
        for item in self.entity_items.values():
            if isinstance(item, PolygonItem):
                item.set_hit_width(width)

    def on_markers_toggled(self, shown: bool) -> None:
        # A shortcut over the layer panel: every layer except scenery.
        if self._updating_layers:
            return
        for key in MARKER_LAYERS:
            self.set_layer_visible(key, shown, quiet=True)
        n = sum(1 for item in self.entity_items.values() if item.layer in MARKER_LAYERS)
        self.statusBar().showMessage(
            f"{'Showing' if shown else 'Hiding'} {n} marker(s).", 4000)

    # -- eyedropper ------------------------------------------------------

    def eyedropper_active(self, modifiers=None) -> bool:
        """True when the next click should pick a model rather than place or select."""
        if self.eyedropper_action.isChecked():
            return True
        return bool(modifiers is not None and (modifiers & Qt.AltModifier))

    def on_eyedropper_toggled(self, checked: bool) -> None:
        if checked:
            for other in (self.terrain_paint_action, self.wall_run_action,
                          self.pan_action):
                if other.isChecked():
                    other.setChecked(False)
        self.view.refresh_cursor()
        if checked:
            self.statusBar().showMessage(
                "Eyedropper: click an object to select its model in the palette.")
        else:
            self.statusBar().clearMessage()

    def pick_model(self, model: str) -> None:
        """Select `model` in the palette tree, revealing and scrolling to it."""
        if not model:
            return
        leaf = next((it for it in self._palette_leaf_items
                     if it.data(0, Qt.UserRole) == model), None)
        if leaf is None:
            self.statusBar().showMessage(
                f"{model} is not in the palette (not under Environments/).", 5000)
            return

        # A filter can be hiding the match; clear it rather than silently doing nothing.
        # apply_filter must be called directly -- filter_edit.textChanged only restarts a
        # 150ms debounce timer, so relying on the signal would select a still-hidden row.
        if leaf.isHidden() and self.filter_edit.text().strip():
            self.filter_edit.clear()
            self.filter_timer.stop()
            self.apply_filter()

        parent = leaf.parent()
        while parent is not None:
            parent.setExpanded(True)
            parent = parent.parent()
        self.palette_tree.setCurrentItem(leaf)      # fires selection-changed
        self.palette_tree.scrollToItem(leaf, QTreeWidget.PositionAtCenter)

        vec = tiling_vector(model)
        extra = f"  tiling step {vec}" if vec else ""
        self.statusBar().showMessage(
            f"Picked {model.rsplit('/', 1)[-1]}{extra}", 5000)

    # -- terrain paint -----------------------------------------------------

    def _populate_terrain_dock(self) -> None:
        self.terrain_texture_list.clear()
        if self.terrain_layer is None:
            self.terrain_texture_list.addItem("(no Plasma Ground on this map)")
            self.terrain_texture_list.setEnabled(False)
            self.terrain_radius_spin.setEnabled(False)
            self.terrain_paint_action.setEnabled(False)
            return
        for name in self.terrain_layer.textures:
            icon = self._terrain_texture_icon(name)
            item = QListWidgetItem(icon, name) if icon is not None else QListWidgetItem(name)
            self.terrain_texture_list.addItem(item)
        if self.terrain_texture_list.count():
            self.terrain_texture_list.setCurrentRow(0)

    def _terrain_texture_icon(self, name: str) -> QIcon | None:
        # Ground textures live under Cache/Textures/*.frm16, not Cache/Models -- outside
        # SpriteCatalogue's remit, which only knows Cache/Models/Environments/**. Reuse
        # zax_render's loader (itself just mdl16_format.decode_icon on that path) rather
        # than duplicating the decode here.
        data = zr.load_ground_texture(self.data_root, name)
        if data is None:
            return None
        pm = pixels_to_qpixmap(data)
        if pm.isNull():
            return None
        pm = pm.scaled(48, 48, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        return QIcon(pm)

    def on_terrain_texture_changed(self, row: int) -> None:
        if row < 0:
            return
        self.terrain_paint_index = row
        if self.terrain_paint_action.isChecked() and self.terrain_layer is not None:
            names = self.terrain_layer.textures
            label = names[row] if 0 <= row < len(names) else "?"
            self.statusBar().showMessage(
                f"Terrain paint: texture index {row} ({label})", 4000)

    def on_terrain_radius_changed(self, _value: int) -> None:
        if self.view._paint_mode:
            self.view.update_paint_cursor()

    def on_pan_toggled(self, checked: bool) -> None:
        if checked:
            for other in (self.eyedropper_action, self.terrain_paint_action,
                          self.wall_run_action):
                if other.isChecked():
                    other.setChecked(False)
        self.set_entities_interactive(not checked)
        self.view.set_pan_mode(checked)
        if checked:
            self.statusBar().showMessage(
                "Pan: left-drag to move around. Space-drag and middle-drag pan from "
                "any tool.")
        else:
            self.statusBar().clearMessage()

    def on_wall_run_toggled(self, checked: bool) -> None:
        if checked:
            for other in (self.eyedropper_action, self.terrain_paint_action,
                          self.pan_action):
                if other.isChecked():
                    other.setChecked(False)
        self.set_entities_interactive(not checked)
        self.view.set_wall_run_mode(checked)
        if not checked:
            self.statusBar().clearMessage()
            return
        model = self.selected_palette_model
        if model and self.run_vector_for(model) is not None:
            self.statusBar().showMessage(
                f"Wall run: drag to lay {model.rsplit('/', 1)[-1]}. Start on an "
                "existing piece to extend that run; Escape cancels.")
        elif model:
            self.statusBar().showMessage(
                f"Wall run: no step known for {model.rsplit('/', 1)[-1]} (cursor shows "
                "the forbidden sign). Place two of them and the spacing is learned.")
        else:
            self.statusBar().showMessage(
                "Wall run: select a piece in the palette first.")

    def on_terrain_paint_toggled(self, checked: bool) -> None:
        if checked and self.terrain_layer is None:
            self.terrain_paint_action.setChecked(False)
            return
        for other in (self.eyedropper_action, self.wall_run_action, self.pan_action):
            if checked and other.isChecked():
                other.setChecked(False)
        self.set_entities_interactive(not checked)
        self.view.set_terrain_paint_mode(checked)
        if checked:
            self.statusBar().showMessage(
                "Terrain paint: left-drag to paint; release to commit an undo step.")
        else:
            self.statusBar().clearMessage()

    def set_entities_interactive(self, enabled: bool) -> None:
        """Toggle whether entity items can be selected/dragged. Turned off while terrain
        painting so a left-drag over an entity paints the ground instead of moving it."""
        self._entities_interactive = enabled
        self.refresh_all_items()
        if not enabled:
            self.scene.clearSelection()

    def nudge_brush_radius(self, step: int) -> None:
        spin = self.terrain_radius_spin
        new = max(spin.minimum(), min(spin.maximum(), spin.value() + step))
        if new == spin.value():
            self.statusBar().showMessage(
                f"Brush radius {new} is the {'smallest' if step < 0 else 'largest'}.",
                2000)
            return
        spin.setValue(new)      # fires valueChanged, which resizes the cursor
        self.statusBar().showMessage(f"Brush radius {new}", 2000)

    def flush_pending_redraw(self) -> None:
        """Redraw whatever has accumulated since the last repaint."""
        self._redraw_timer.stop()
        pending, self._pending_redraw = self._pending_redraw, None
        if pending is not None:
            self.redraw_terrain_bounds(pending)

    def begin_paint_stroke(self) -> None:
        if self.terrain_layer is None:
            return
        self._paint_snapshot = self.terrain_layer.snapshot()
        self._paint_stroke_bounds = None
        self._pending_redraw = None

    def paint_terrain_at(self, x: float, y: float) -> None:
        if self.terrain_layer is None:
            return
        col, row = TerrainLayer.world_to_grid(x, y)
        radius = self.terrain_radius_spin.value()
        changed = self.terrain_layer.paint(col, row, self.terrain_paint_index, radius=radius)
        if not changed:
            return
        self.terrain_layer.flush()
        bounds = self._dirty_bounds(col, row, radius)
        if bounds is None:
            return
        self._paint_stroke_bounds = (
            bounds if self._paint_stroke_bounds is None
            else union_bounds(self._paint_stroke_bounds, bounds))

        # Coalesce redraws instead of redrawing per mouse-move. A single step costs
        # 0.05s at radius 0 but 0.97s at radius 8 on Gate District, and a drag emits
        # move events far faster than that -- redrawing each one makes the whole app
        # stall. The grid itself is updated immediately (it is cheap), so no paint is
        # lost; only the repaint is batched, and end_paint_stroke() forces a final one.
        self._pending_redraw = (
            bounds if self._pending_redraw is None
            else union_bounds(self._pending_redraw, bounds))
        if not self._redraw_timer.isActive():
            self._redraw_timer.start(60)

    def _dirty_bounds(self, col: int, row: int, radius: int) -> tuple | None:
        """World-pixel rect touched by a paint at grid (col,row) with `radius` cells.

        +1/+2 margin because a vertex affects the tiles straddling it on both sides,
        clamped to the map -- see the terrain-paint design note for the derivation.
        """
        x0 = max(0, (col - radius - 1) * GRID_CELL)
        y0 = max(0, (row - radius - 1) * GRID_CELL)
        x1 = min(self.doc.width, (col + radius + 2) * GRID_CELL)
        y1 = min(self.doc.height, (row + radius + 2) * GRID_CELL)
        if x1 <= x0 or y1 <= y0:
            return None
        return (x0, y0, x1, y1)

    def redraw_terrain_bounds(self, bounds: tuple) -> None:
        """Re-render just `bounds` (x0,y0,x1,y1 in world pixels) into the terrain canvas
        and composite that rectangle onto the on-screen pixmap."""
        if bounds is None:
            return
        plasma = self.doc.root.get("Plasma Ground")
        if not isinstance(plasma, ResourceNode):
            return
        x0, y0, x1, y1 = bounds
        zr.render_terrain(self.terrain_canvas, self.data_root, plasma,
                          elevation_textures=True, region=(x0, y0, x1, y1))
        sub_img = terrain_region_image(self.terrain_canvas, x0, y0, x1, y1)
        painter = QPainter(self.terrain_pixmap)
        painter.setCompositionMode(QPainter.CompositionMode_Source)
        painter.drawImage(x0, y0, sub_img)
        painter.end()
        # QPixmap is copy-on-write; painting into self.terrain_pixmap detaches it from
        # whatever the item is currently showing, so the item needs the update pushed
        # back to it explicitly.
        self.terrain_item.setPixmap(self.terrain_pixmap)
        self.terrain_item.update(QRectF(x0, y0, x1 - x0, y1 - y0))

    def end_paint_stroke(self) -> None:
        # Always settle the coalesced redraw, even on a no-op stroke -- otherwise the
        # last few paint steps of a drag would stay invisible until the next one.
        self.flush_pending_redraw()
        if self.terrain_layer is None or self._paint_snapshot is None:
            return
        before = self._paint_snapshot
        bounds = self._paint_stroke_bounds
        self._paint_snapshot = None
        self._paint_stroke_bounds = None
        after = self.terrain_layer.snapshot()
        if before == after:
            return   # no vertex actually changed -- nothing to undo, nothing to save
        self.undo_stack.push(PaintTerrainCommand(self, before, after, bounds))
        self.setWindowTitle(self._title())

    def save(self):
        try:
            self.doc.save()
            added = self.register_in_mod()
        except Exception as exc:
            QMessageBox.critical(self, "Save failed", str(exc))
            return
        self.setWindowTitle(self._title())
        self.statusBar().showMessage(
            ("Saved, and added to the mod's file list. " if added else "Saved. ")
            + "Run modmanager.py install and build for this change to reach the game.", 8000)

    def register_in_mod(self) -> bool:
        """List this map in its mod's mod.json if it is not there yet; True if it was added. modmanager refuses to
        install a mod whose files/ holds a file mod.json does not list, so a map copied into a mod and saved here
        would otherwise never reach the game (found 2026-12-26 placing a spawner in the Blacksmith map)."""
        ctx, root = self._mod_context(), self._mods_root()
        if not ctx or root is None or not (root / ctx[0] / "mod.json").is_file():
            return False
        from canedit_core import register_in_mod_json
        return register_in_mod_json(root / ctx[0], ctx[1])

    # -- deploy ----------------------------------------------------------

    # -- entity list ---------------------------------------------------------

    def refresh_entity_list(self) -> None:
        """List the entities that carry meaning: anything named, plus every marker.

        Scenery is excluded -- a thousand rocks and wall pieces would bury the handful
        of things you actually navigate to.
        """
        self.entity_list.clear()
        for ent in self.doc.entities():
            name = (ent.name or "").strip()
            is_marker = ent.model.startswith("Editor/")
            if not name and not is_marker:
                continue
            label = name or ent.model.rsplit("/", 1)[-1]
            refs = dialog_refs(ent.node)
            if refs:
                label += "   [dialogue]"
            item = QListWidgetItem(label)
            item.setData(Qt.UserRole, id(ent.node))
            centre = entity_centre(ent)
            where = f"({centre[0]:g}, {centre[1]:g})" if centre else "no position"
            item.setToolTip(
                f"{ent.node.type_name}  at {where}\n{ent.model or '(no model)'}"
                + (f"\n\nDialogue: {refs[0]}" if refs else ""))
            # Searched against by apply_entity_filter: name, model and type, so
            # "door" finds it by name and "CFreeRangePoly" finds it by kind.
            item.setData(Qt.UserRole + 1,
                         f"{name}\n{ent.model}\n{ent.node.type_name}".lower())
            if refs:
                item.setForeground(QBrush(QColor(150, 210, 235)))
            elif is_marker:
                item.setForeground(QBrush(QColor(235, 220, 150)))
            self.entity_list.addItem(item)
        self.apply_entity_filter()

    def _entity_for_list_item(self, item):
        node_id = item.data(Qt.UserRole)
        for ent in self.doc.entities():
            if id(ent.node) == node_id:
                return ent
        return None

    def apply_entity_filter(self) -> None:
        """Hide list rows that do not match the search box.

        Hiding rather than rebuilding keeps the current selection and the scroll
        position stable while you type.
        """
        needle = self.entity_search.text().strip().lower()
        terms = needle.split()
        shown = 0
        for i in range(self.entity_list.count()):
            item = self.entity_list.item(i)
            hay = item.data(Qt.UserRole + 1) or item.text().lower()
            # All terms must appear, in any order: "door store" finds
            # "Door Ilk Store Room" without needing the exact phrase.
            match = all(t in hay for t in terms)
            item.setHidden(not match)
            shown += bool(match)
        total = self.entity_list.count()
        self.entity_count_label.setText(
            f"{total} entities" if not terms
            else f"{shown} of {total} match")

    def visible_entity_items(self) -> list:
        return [self.entity_list.item(i) for i in range(self.entity_list.count())
                if not self.entity_list.item(i).isHidden()]

    def focus_entity_search(self) -> None:
        """Ctrl+F: surface the Entities dock and put the caret in the box."""
        self.entity_dock.show()
        self.entity_dock.raise_()
        self.entity_search.setFocus()
        self.entity_search.selectAll()

    def focus_first_match(self) -> None:
        self.entity_filter_timer.stop()
        self.apply_entity_filter()
        items = self.visible_entity_items()
        if not items:
            self.statusBar().showMessage(
                f"No entity matches {self.entity_search.text()!r}.", 4000)
            return
        # Terms match in any order, so a companion entity can satisfy the same
        # words: "door ilk store room" also matches "Relocate into Ilk Store Room
        # if Door Relocate fails poly". Prefer whichever name contains the typed
        # phrase intact, so Enter lands on the thing that was actually asked for.
        phrase = " ".join(self.entity_search.text().strip().lower().split())
        best = next((it for it in items
                     if phrase and phrase in it.text().lower()), items[0])
        self.entity_list.setCurrentItem(best)
        self.on_entity_list_clicked(best)

    def on_entity_list_clicked(self, item) -> None:
        ent = self._entity_for_list_item(item)
        if ent is None:
            return
        scene_item = self.entity_items.get(id(ent.node))
        if scene_item is not None and not self.layer_visible.get(scene_item.layer, True):
            # Hidden items cannot be selected; asking for one by name is a request to see it.
            self.set_layer_visible(scene_item.layer, True)
        if scene_item is not None:
            self.scene.clearSelection()
            scene_item.setSelected(True)
            self.view.centerOn(scene_item)
        else:
            # No sprite to select -- polygons and anything whose model failed to
            # decode. Centre on the coordinates anyway, otherwise searching for a
            # trigger zone silently leaves the view where it was.
            centre = entity_centre(ent)
            if centre is not None:
                self.view.centerOn(*centre)
            self.show_entity_properties(ent)
            self.script_dock_widget.set_entity(ent)
        centre = entity_centre(ent)
        self.focused_node_id = id(ent.node)
        if centre is not None:
            self.highlight_at(*centre)
        self._apply_isolate()
        buried = self.covering_sprites(ent)
        msg = (f"{ent.name or ent.model or ent.node.type_name}"
               + (f"  at ({centre[0]:g}, {centre[1]:g})" if centre else "  (no position)"))
        if buried:
            msg += ("  --  drawn behind %s; Ctrl+Shift+I to isolate"
                    % ", ".join(sorted(buried)[:2]))
        self.statusBar().showMessage(msg, 8000)

    def covering_sprites(self, ent) -> set[str]:
        """Names of sprites that overlap this entity AND draw on top of it.

        Depth is setZValue(entity.y), so anything whose y is larger wins. A 1464x877
        building anchored two units below a 43x93 door hides it completely -- which is
        indistinguishable, on screen, from the door not being there at all.
        """
        info = self.cat.info(ent.model)
        if info is None:
            return set()
        ax, ay = ent.x - info.hotspot_x, ent.y - info.hotspot_y
        bx, by = ax + info.width, ay + info.height
        out = set()
        lifted = self._markers_on_top() and entity_layer(ent) != "scenery"
        for other in self.doc.entities():
            if other.node is ent.node or not other.model:
                continue
            if lifted and entity_layer(other) == "scenery":
                continue        # drawn above all scenery, so none of it can bury this
            oi = self.cat.info(other.model)
            if oi is None or other.y <= ent.y:
                continue
            ox, oy = other.x - oi.hotspot_x, other.y - oi.hotspot_y
            if ox + oi.width <= ax or ox >= bx or oy + oi.height <= ay or oy >= by:
                continue
            # Only bother reporting things big enough to actually bury it.
            if oi.width * oi.height >= info.width * info.height * 4:
                out.add(other.name.strip() or other.model.rsplit("/", 1)[-1])
        return out

    def highlight_at(self, x: float, y: float) -> None:
        """Ring + crosshair above every sprite, so the target is findable even when
        something opaque is drawn over it."""
        for it in self.highlight_items:
            self.scene.removeItem(it)
        self.highlight_items.clear()
        pen = QPen(QColor(255, 90, 90))
        pen.setWidth(3)
        pen.setCosmetic(True)          # constant thickness at any zoom
        r = 46
        ring = QGraphicsEllipseItem(x - r, y - r, 2 * r, 2 * r)
        ring.setPen(pen)
        ring.setBrush(QBrush(Qt.NoBrush))
        parts = [ring]
        for dx, dy in ((0, 1), (1, 0)):
            line = QGraphicsLineItem(x - dx * r * 2, y - dy * r * 2,
                                     x + dx * r * 2, y + dy * r * 2)
            line.setPen(pen)
            parts.append(line)
        for p in parts:
            p.setZValue(1e9)           # above every entity, whose z is its y
            p.setFlag(QGraphicsItem.ItemIsSelectable, False)
            self.scene.addItem(p)
            self.highlight_items.append(p)

    def _natural_visible(self, item) -> bool:
        if not self.layer_visible.get(item.layer, True):
            return False
        if item.marker:
            return True     # Visible=0 is for the game; markers are what we want to see
        return (item.entity.node.get("Visible") or "1") != "0"

    def depth_for(self, item) -> float:
        """Draw order. The game's rule -- lower on the map is in front -- unless Markers
        on Top lifts everything but scenery above it. 54 of the 116 hidden treasures in
        the shipped maps sit inside a sprite drawn in front of them, and are unclickable
        in the game's order. Markers still sort among themselves by y."""
        y = item.entity.anchor[1]
        if self._markers_on_top() and item.layer != "scenery":
            return y + MARKER_DEPTH
        return y

    def _markers_on_top(self) -> bool:
        action = getattr(self, "markers_on_top_action", None)
        return action is None or action.isChecked()

    def on_markers_on_top_toggled(self, on: bool) -> None:
        self.refresh_all_items()
        self.statusBar().showMessage(
            "Markers drawn above scenery." if on
            else "Game draw order: lower on the map is in front.", 4000)

    def refresh_item(self, item) -> None:
        """Visibility, interactivity and depth for one item, from every toggle that
        affects them: layers, Show Markers, Isolate, and tools that switch entities off.
        The one place these are decided, so no toggle can quietly undo another."""
        if self.isolate_action.isChecked():
            visible = id(item.entity.node) == self.focused_node_id
        else:
            visible = self._natural_visible(item)
        item.setVisible(visible)
        interactive = self._entities_interactive and not self.layer_locked.get(item.layer)
        item.setFlag(QGraphicsItem.ItemIsSelectable, interactive)
        item.setFlag(QGraphicsItem.ItemIsMovable, interactive)
        if not interactive and item.isSelected():
            item.setSelected(False)
        item.setZValue(self.depth_for(item))

    def entity_at(self, scene_pos, *, include_locked: bool = False):
        """Topmost visible entity under `scene_pos` that can be clicked (or, with
        `include_locked`, that could be if its layer were unlocked). Transparent
        pixels do not count: pixmap items hit-test against their mask."""
        for it in self.scene.items(scene_pos, Qt.IntersectsItemShape,
                                   Qt.DescendingOrder, self.view.transform()):
            if not isinstance(it, MAP_ITEM_TYPES) or not it.isVisible():
                continue
            if include_locked or it.flags() & QGraphicsItem.ItemIsSelectable:
                return it
        return None

    def entities_at(self, scene_pos) -> list:
        """Every visible, selectable entity under `scene_pos`, topmost first."""
        return [it for it in self.scene.items(scene_pos, Qt.IntersectsItemShape,
                                              Qt.DescendingOrder, self.view.transform())
                if isinstance(it, MAP_ITEM_TYPES) and it.isVisible()
                and it.flags() & QGraphicsItem.ItemIsSelectable]

    def select_only(self, item) -> None:
        # Unlike select_item, does not recentre: you picked it from where you are looking.
        self.scene.clearSelection()
        item.setSelected(True)

    def select_next_in_stack(self, scene_pos) -> None:
        stack = self.entities_at(scene_pos)
        current = [i for i, it in enumerate(stack) if it.isSelected()]
        if len(stack) < 2 or len(current) != 1:
            return
        nxt = stack[(current[0] + 1) % len(stack)]
        self.select_only(nxt)
        ent = nxt.entity
        self.statusBar().showMessage(
            f"{current[0] + 2 if current[0] + 1 < len(stack) else 1} of {len(stack)} here: "
            f"{ent.name.strip() or ent.model.rsplit('/', 1)[-1]}. Click again for the next; "
            "right-click lists them all.", 5000)

    def set_layer_locked(self, layer: str, locked: bool, *, quiet: bool = False) -> None:
        if self.layer_locked.get(layer) == locked:
            return
        self.layer_locked[layer] = locked
        if layer == "scenery" and self.lock_scenery_action.isChecked() != locked:
            self.lock_scenery_action.setChecked(locked)     # re-enters, returns above
        self._sync_layer_controls()
        self.refresh_all_items()
        if not quiet:
            label = dict(LAYERS)[layer]
            self.statusBar().showMessage(
                f"{label} {'locked: visible, but clicks pass through' if locked else 'unlocked'}.",
                4000)

    def set_layer_visible(self, layer: str, visible: bool, *, quiet: bool = False) -> None:
        if self.layer_visible.get(layer) == visible:
            return
        self.layer_visible[layer] = visible
        self._sync_layer_controls()
        self.refresh_all_items()
        if not quiet:
            self.statusBar().showMessage(
                f"{dict(LAYERS)[layer]} {'shown' if visible else 'hidden'}.", 3000)

    def _sync_layer_controls(self) -> None:
        """Make the panel's checkboxes and the View menu agree with the layer state."""
        self._updating_layers = True
        try:
            for key, row in self._layer_rows.items():
                row.setCheckState(1, Qt.Checked if self.layer_visible[key] else Qt.Unchecked)
                row.setCheckState(2, Qt.Checked if self.layer_locked[key] else Qt.Unchecked)
            markers = all(self.layer_visible[k] for k in MARKER_LAYERS)
            self.markers_action.setChecked(markers)
        finally:
            self._updating_layers = False

    def on_layer_row_changed(self, row: QTreeWidgetItem, column: int) -> None:
        if self._updating_layers:
            return
        key = row.data(0, Qt.UserRole)
        if column == 1:
            self.set_layer_visible(key, row.checkState(1) == Qt.Checked)
        elif column == 2:
            self.set_layer_locked(key, row.checkState(2) == Qt.Checked)

    def refresh_layer_counts(self) -> None:
        # Counted from the document, not the scene, so layers with nothing drawn
        # (areas, sprites that failed to load) still say what is there.
        counts = {key: 0 for key, _ in LAYERS}
        for ent in self.doc.entities():
            counts[entity_layer(ent)] += 1
        self._updating_layers = True
        try:
            for key, label in LAYERS:
                self._layer_rows[key].setText(0, f"{label} ({counts[key]})")
        finally:
            self._updating_layers = False

    def on_layer_context_menu(self, pos) -> None:
        row = self.layer_tree.itemAt(pos)
        if row is None:
            return
        key = row.data(0, Qt.UserRole)
        label = dict(LAYERS)[key]
        menu = QMenu(self)
        only = menu.addAction(f"Show only {label}")
        everything = menu.addAction("Show all layers")
        menu.addSeparator()
        select = menu.addAction(f"Select all in {label}")
        chosen = menu.exec(self.layer_tree.viewport().mapToGlobal(pos))
        if chosen is only:
            for k, _ in LAYERS:
                self.set_layer_visible(k, k == key, quiet=True)
            self.statusBar().showMessage(f"Showing only {label}.", 3000)
        elif chosen is everything:
            for k, _ in LAYERS:
                self.set_layer_visible(k, True, quiet=True)
            self.statusBar().showMessage("Showing all layers.", 3000)
        elif chosen is select:
            self.select_layer(key)

    def select_layer(self, key: str) -> None:
        if not self.layer_visible[key]:
            self.set_layer_visible(key, True, quiet=True)
        self.scene.clearSelection()
        picked = [it for it in self.entity_items.values()
                  if it.layer == key and it.isVisible()
                  and it.flags() & QGraphicsItem.ItemIsSelectable]
        for it in picked:
            it.setSelected(True)
        why = ""
        if not picked and self.layer_locked[key]:
            why = " -- the layer is locked"
        self.statusBar().showMessage(
            f"Selected {len(picked)} in {dict(LAYERS)[key]}{why}.", 4000)

    def refresh_all_items(self) -> None:
        for item in self.entity_items.values():
            self.refresh_item(item)

    def _apply_isolate(self) -> None:
        self.refresh_all_items()

    def on_isolate_toggled(self, on: bool) -> None:
        self._apply_isolate()
        if on and self.focused_node_id is None:
            self.statusBar().showMessage(
                "Isolate is on, but nothing is selected yet -- find an entity "
                "(Ctrl+F) and everything else will hide.", 6000)
        else:
            self.statusBar().showMessage(
                "Isolating the selected entity." if on
                else "Showing all entities again.", 4000)

    def on_entity_list_double_clicked(self, item) -> None:
        ent = self._entity_for_list_item(item)
        if ent is not None:
            self.open_dialogue_for(ent)

    # -- spawners ------------------------------------------------------------

    def _creature_lib(self):
        """The game's files as this map's mod sees them, for the creature list; None if data.dat's vanilla copy is
        not there (the editor then cannot list creatures, and says so)."""
        if not hasattr(self, "_creature_library"):
            from icontool import Library
            from canedit_core import default_vanilla_dat
            ctx, root = self._mod_context(), self._mods_root()
            mod = root / ctx[0] if ctx and root else None
            try:
                self._creature_library = Library(default_vanilla_dat(self.game_dir), mod)
            except (SystemExit, OSError, ValueError):
                self._creature_library = None
        return self._creature_library

    def _known_creatures(self) -> set[str] | None:
        """Every can name a spawner could use: the game's, this mod's, and any other mod's beside it (an enabled
        mod can provide a creature too)."""
        if not hasattr(self, "_known_creature_refs"):
            lib = self._creature_lib()
            if lib is None:
                self._known_creature_refs = None
            else:
                known = spawners.known_refs(lib)
                root = self._mods_root()
                for files in (root.glob("*/files") if root else []):
                    for can in files.rglob("*.can"):
                        rel = can.relative_to(files).as_posix().lower()
                        known.add(rel[:-4])
                        if rel.startswith("resources/"):
                            known.add(rel[len("resources/"):-4])
                self._known_creature_refs = known
        return self._known_creature_refs

    def _spawner_issues(self):
        from mapedit_core import Issue, Entity
        known = self._known_creatures()
        if known is None:
            return []
        out = []
        ents = {id(e.node): e for e in self.doc.entities()}
        for node, ref in spawners.missing_creatures([e.node for e in ents.values()], known):
            e = ents[id(node)]
            out.append(Issue("error", f"{e.name or 'a spawner'} makes {ref}, which no mod or game file provides: "
                                      "the map crashes when it loads", [e], (e.x, e.y)))
        return out

    def _creature_choices(self):
        lib = self._creature_lib()
        if lib is None:
            QMessageBox.warning(self, "No creature list",
                                "The creature list is read from data.dat.vanilla.bak in the game folder, which "
                                "modmanager.py makes the first time it builds. Build once, then try again.")
            return None
        return spawners.creature_refs(lib)

    def add_spawner(self):
        creatures = self._creature_choices()
        if creatures is None:
            return
        first = next(iter(creatures), "")
        sp = spawners.Spawner([spawners.Tier(spawners.TOP_STRENGTH, 1, 1, [(first, 1)])])
        dlg = SpawnerDialog(self, sp, creatures, "Add creature spawner")
        if dlg.exec() != QDialog.Accepted:
            return
        centre = self.view.mapToScene(self.view.viewport().rect().center())
        node = spawners.new_spawner(dlg.result_spawner(), round(centre.x()), round(centre.y()))
        self.undo_stack.push(AddEntityCommand(self, spawners.SPAWNER_MODEL, centre.x(), centre.y(), source=node))
        self.statusBar().showMessage(
            "Spawner placed at the centre of the view; drag it where you want it. New spawners do not appear on a "
            "save that has already visited this map.", 10000)

    def edit_selected_spawner(self):
        entity = self.selected_entity()
        if entity is None or not spawners.is_spawner(entity.node):
            self.statusBar().showMessage("Select a spawner first.", 4000)
            return
        creatures = self._creature_choices()
        if creatures is None:
            return
        old = spawners.read(entity.node)
        dlg = SpawnerDialog(self, old, creatures, f"Spawner: {entity.name}")
        if dlg.exec() != QDialog.Accepted:
            return
        new = dlg.result_spawner()
        if new != old or new.radius != old.radius:
            self.undo_stack.push(EditSpawnerCommand(self, entity, old, new))

    # -- dialogue ------------------------------------------------------------

    def _mods_root(self) -> Path | None:
        """The `mods/` directory this map lives under, if it lives under one."""
        parts = self.doc.path.resolve().parts
        try:
            i = len(parts) - 1 - parts[::-1].index("files")
        except ValueError:
            return None
        return Path(*parts[:i - 1]) if i >= 1 else None

    def resolve_dialog_ref(self, ref: str):
        """Find the file a `Dialog Tree File=` value names.

        Searched in the order the game itself would resolve it: the mod that owns this
        map first, then any other mod, then the installed game. A vanilla file is still
        worth opening -- the dialogue editor takes it read-only -- because reading how
        the shipped conversations are built is half of learning to write one.

        Returns (path, is_game_file) or None.
        """
        rel = dialog_ref_to_relpath(ref)
        mods_root = self._mods_root()
        if mods_root is not None:
            ctx = self._mod_context()
            own = ctx[0] if ctx else None
            candidates = []
            if own:
                candidates.append(mods_root / own / "files" / rel)
            for mod_dir in sorted(mods_root.glob("*")):
                if mod_dir.is_dir() and mod_dir.name != own:
                    candidates.append(mod_dir / "files" / rel)
            for path in candidates:
                if path.is_file():
                    return path, False
        game = self.data_root / rel
        if game.is_file():
            return game, True
        return None

    def open_dialogue_for(self, entity) -> None:
        """Open the dialogue an entity's scripts point at."""
        refs = dialog_refs(entity.node)
        name = entity.name or entity.model.rsplit("/", 1)[-1]
        if not refs:
            self.statusBar().showMessage(
                f"{name} has no dialogue: nothing in its scripts sets a "
                "Dialog Tree File.", 6000)
            return

        # More than one is normal -- a gendered or perk-gated NPC has a variant per
        # branch. Ask rather than guess which one was meant.
        ref = refs[0]
        if len(refs) > 1:
            choice, ok = QInputDialog.getItem(
                self, "Which dialogue?", f"{name} has {len(refs)}:", refs, 0, False)
            if not ok:
                return
            ref = choice

        found = self.resolve_dialog_ref(ref)
        if found is None:
            QMessageBox.warning(
                self, "Dialogue not found",
                f"{name} points at:\n\n{ref}\n\nNo matching .DialogTree exists in any "
                "mod or in the game directory. A dangling reference like this fails "
                "in-game as a conversation that simply never opens.")
            return

        path, is_game_file = found
        window = DialogWindow(path, self._mods_root(), self.data_root)
        window.resize(1400, 900)
        window.show()
        # Held so Python does not collect the window the moment this returns.
        self._dialog_windows.append(window)
        self.statusBar().showMessage(
            f"Opened {path.name}" + ("  --  read-only, this is the shipped game file"
                                     if is_game_file else ""), 6000)

    def open_dialogue_for_selection(self) -> None:
        entity = self.selected_entity()
        if entity is None:
            self.statusBar().showMessage(
                "Select an NPC or generator first, then open its dialogue.", 4000)
            return
        self.open_dialogue_for(entity)

    def selected_entity(self):
        items = [i for i in self.scene.selectedItems() if isinstance(i, MAP_ITEM_TYPES)]
        return items[0].entity if items else None

    def _mod_context(self):
        """Work out which mod this file belongs to, and who else ships the same path.

        Returns (mod_id, relative_path, winner) or None if the file is not inside a
        mod's `files/` tree. `winner` is the mod that actually reaches the game for
        this path -- the last enabled mod that ships it.
        """
        parts = self.doc.path.resolve().parts
        try:
            i = len(parts) - 1 - parts[::-1].index("files")
        except ValueError:
            return None
        if i < 1:
            return None
        mod_id = parts[i - 1]
        repo = Path(*parts[:i - 1])            # .../mods
        rel = Path(*parts[i + 1:]).as_posix()

        winner = mod_id
        enabled_path = self.game_dir / "mods" / "enabled.json"
        if enabled_path.exists():
            try:
                order = json.loads(enabled_path.read_text())
                if isinstance(order, dict):
                    order = order.get("enabled", [])
                for other in order:                     # last enabled mod wins
                    if (repo / other / "files" / rel).exists():
                        winner = other
            except Exception:
                pass
        return mod_id, rel, winner

    def deploy(self):
        """Save, then run modmanager install + build so the edit reaches the game."""
        if self._deploy_proc is not None:
            QMessageBox.information(self, "Deploy", "A deploy is already running.")
            return

        ctx = self._mod_context()
        if ctx is None:
            QMessageBox.warning(
                self, "Not a mod file",
                "This .zax is not inside a mod's files/ directory, so there is nothing "
                "to install. Deploy only works on files under mods/<id>/files/.")
            return
        mod_id, rel, winner = ctx

        # The trap this exists to catch: several mods can ship the same path, and only
        # the last enabled one reaches the game. Editing a losing copy looks like the
        # deploy silently did nothing.
        if winner != mod_id:
            QMessageBox.warning(
                self, "This copy will not reach the game",
                f"You are editing <b>{mod_id}</b>'s copy of<br><code>{rel}</code><br><br>"
                f"but <b>{winner}</b> also ships that file and loads later, so its copy "
                f"wins the conflict.<br><br>Edit "
                f"<code>mods/{winner}/files/{rel}</code> instead, or reorder the mods.")
            return

        if self.doc.dirty:
            self.save()
            if self.doc.dirty:      # save failed and already reported
                return

        dlg = QDialog(self)
        dlg.setWindowTitle("Deploy to game")
        dlg.resize(720, 380)
        layout = QVBoxLayout(dlg)
        layout.addWidget(QLabel(
            f"Installing and rebuilding <b>{mod_id}</b>.<br>"
            "A full repack takes several minutes. Do not launch the game until it "
            "finishes - it locks data.dat and the final step will fail."))
        phase = QLabel("Starting...")
        layout.addWidget(phase)
        bar = QProgressBar()
        bar.setRange(0, 0)          # busy until the repack starts producing bytes
        layout.addWidget(bar)

        log = QPlainTextEdit()
        log.setReadOnly(True)
        log.setStyleSheet("font-family: Consolas, monospace;")
        layout.addWidget(log)
        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        buttons.rejected.connect(dlg.reject)
        buttons.button(QDialogButtonBox.Close).setEnabled(False)
        layout.addWidget(buttons)

        steps = [
            ("Installing the mod", [sys.executable, "modmanager.py", "install",
                                    f"mods/{mod_id}", str(self.game_dir)]),
            ("Repacking data.dat", [sys.executable, "modmanager.py", "build",
                                    str(self.game_dir)]),
        ]

        # modmanager prints nothing during the repack, which is the part that takes
        # minutes -- but archive.repack streams into data.dat.build.tmp.tmp and that
        # grows to roughly the size of the vanilla archive. Polling it gives a real
        # percentage instead of a bar that just spins.
        growing = self.game_dir / "data.dat.build.tmp.tmp"
        vanilla = self.game_dir / "data.dat.vanilla.bak"
        try:
            expected = vanilla.stat().st_size
        except OSError:
            expected = 0

        # A build that was interrupted leaves this file behind at whatever size it had
        # reached -- 1.5GB was sitting there when this was written. Left in place the bar
        # would open at 94% and sit there, so clear it first. It is scratch either way:
        # archive.repack recreates it, and nothing reads it afterwards.
        try:
            if growing.exists():
                stale_mb = growing.stat().st_size // (1 << 20)
                growing.unlink()
                log.appendPlainText(
                    f"Removed {stale_mb} MB of scratch left by an interrupted build.\n")
        except OSError:
            pass        # not fatal; at worst the percentage starts high

        def poll_progress():
            try:
                done = growing.stat().st_size
            except OSError:
                return          # not started yet, or already renamed into place
            if expected <= 0:
                return
            pct = min(99, int(done * 100 / expected))
            if bar.maximum() == 0:
                bar.setRange(0, 100)
            bar.setValue(pct)
            phase.setText(f"Repacking data.dat - {done // (1 << 20)} of "
                          f"{expected // (1 << 20)} MB")

        progress_timer = QTimer(dlg)
        progress_timer.timeout.connect(poll_progress)
        progress_timer.start(400)

        def run_next():
            if not steps:
                progress_timer.stop()
                bar.setRange(0, 100)
                bar.setValue(100)
                phase.setText("Done - the change is live in the game.")
                log.appendPlainText("\nDone. The change is live in the game.")
                buttons.button(QDialogButtonBox.Close).setEnabled(True)
                self._deploy_proc = None
                self.deploy_action.setEnabled(True)
                self.statusBar().showMessage("Deploy finished.", 8000)
                return
            label, cmd = steps.pop(0)
            phase.setText(label + "...")
            log.appendPlainText(f"$ {' '.join(cmd[1:])}\n")
            proc = QProcess(dlg)
            proc.setWorkingDirectory(str(Path(__file__).resolve().parent))
            proc.setProcessChannelMode(QProcess.MergedChannels)
            proc.readyReadStandardOutput.connect(
                lambda p=proc: log.appendPlainText(
                    bytes(p.readAllStandardOutput()).decode("utf-8", "replace").rstrip()))

            def finished(code, _status, p=proc):
                if code != 0:
                    progress_timer.stop()
                    bar.setRange(0, 100)
                    bar.setValue(0)
                    phase.setText(f"Failed (exit {code}).")
                    log.appendPlainText(f"\nFAILED (exit {code}). Nothing further run.")
                    buttons.button(QDialogButtonBox.Close).setEnabled(True)
                    self._deploy_proc = None
                    self.deploy_action.setEnabled(True)
                    return
                run_next()

            proc.finished.connect(finished)
            self._deploy_proc = proc
            proc.start(cmd[0], cmd[1:])

        self.deploy_action.setEnabled(False)
        run_next()
        dlg.exec()

    def closeEvent(self, event):
        if self.doc.dirty:
            reply = QMessageBox.question(
                self, "Unsaved changes",
                "This map has unsaved changes. Save before closing?",
                QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel,
                QMessageBox.Save)
            if reply == QMessageBox.Save:
                self.save()
                if self.doc.dirty:
                    event.ignore()
                    return
            elif reply == QMessageBox.Cancel:
                event.ignore()
                return
        event.accept()


def main() -> int:
    parser = argparse.ArgumentParser(description="Lionheart .zax map editor")
    parser.add_argument("zax_path", nargs="?",
                        help="path to the .zax map file (e.g. under mods/); "
                             "without one, a file picker opens")
    parser.add_argument("--data-root", default=DEFAULT_DATA_ROOT,
                        help="game data root (contains Cache/Models, Cache/Textures)")
    parser.add_argument("--focus", metavar="NAME", default=None,
                        help="open centred on the first entity matching NAME "
                             "(same rules as Ctrl+F: terms match in any order)")
    args = parser.parse_args()

    app = QApplication(sys.argv)
    zax_path = args.zax_path
    if not zax_path:
        # Opened from Map Editor.bat with no file dropped on it. pythonw has no console,
        # so a missing-argument error would just quit silently: ask instead.
        zax_path, _ = QFileDialog.getOpenFileName(
            None, "Open a map", str(Path(__file__).parent / "mods"),
            "Lionheart maps (*.zax);;All files (*)")
        if not zax_path:
            return 0
    window = MainWindow(Path(zax_path), Path(args.data_root))
    window.resize(1400, 900)
    window.show()
    # Fit after show(), so the viewport has its real size -- fitting before it is laid
    # out computes against a placeholder and lands at the wrong zoom.
    window.view.zoom_fit()
    if args.focus:
        # Deferred: the entity list is filled by the first validation pass, which is
        # on a timer, so searching immediately would find an empty list.
        def go():
            window.entity_search.setText(args.focus)
            window.focus_first_match()
            window.view.zoom_reset()
            window.entity_dock.raise_()
        QTimer.singleShot(600, go)
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
