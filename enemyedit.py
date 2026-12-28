"""The enemy editor: change a creature, change its model, watch its animations, make new ones.

The item editor's sibling, built the same way: a list of every creature on the left, a 3D
preview that plays the model's animations, and cards for what a person changes. Everything
saves into your own mod; the game's files are never written.

    python enemyedit.py [--mod <mod folder>] [--game <Lionheart folder>]

The core is `enemyedit_core` (byte-identical load and save of every creature and race), the
preview is `enemyedit_preview`, and the startup, error box and engine checks are shared
with `itemedit`.
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

import tempfile

from PySide6.QtCore import QSettings, Qt, QThread, QUrl, Signal
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtGui import QAction, QDesktopServices, QFontDatabase, QKeySequence, QPixmap, QUndoCommand, QUndoStack
from PySide6.QtWidgets import (
    QApplication, QComboBox, QDialog, QDialogButtonBox, QDockWidget, QDoubleSpinBox, QFileDialog,
    QFormLayout, QGridLayout, QGroupBox, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QMainWindow, QMessageBox, QPlainTextEdit, QPushButton, QScrollArea, QSplitter,
    QSpinBox, QStackedWidget, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

import canedit
import canedit_core
import enemyedit_core as core
import enemyedit_import as importer
import artcheck
import blender_kit as kit
import enemyedit_reach as reach
import enemyedit_sound as sound_import
import enemyedit_modelsound as modelsound
import enemyedit_addanim as addanim
import itemedit
import itemedit_setup as setup
import itemedit_test as testmenu
import itemedit_core as icore
from enemyedit_preview import ModelCache, PreviewWidget, ViewerServer
from icontool import Library
from itemedit import DamageDialog, StatPicker, commit_edit, engine_check, note
from qtwidgets import NoScrollComboBox
from resource_format import parse_resource_text

APP = "Lionheart Enemy Editor"
ORG = "LionheartModTools"
ROLE = Qt.UserRole + 1

WELCOME = """<h2>Lionheart enemy editor</h2>
<p>Pick a creature in the list on the left. You can:</p>
<ol>
<li><b>Change it.</b> Edit its name, level and stats on the cards. Press <b>Save into my
mod</b> when you're done.</li>
<li><b>Change its model.</b> On the Model card, pick another creature's look. The editor
refuses a model that is missing an animation this creature needs.</li>
<li><b>Watch its animations.</b> The preview plays every animation its model has. Drag to
turn it, scroll to zoom.</li>
<li><b>Make a new enemy from it.</b> Press <b>Make a new enemy from this</b>. The copy gets
its own stats, so changing it never changes the original.</li>
</ol>
<p><b>Tough</b> and <b>Super</b> are separate creatures. The game picks them for stronger
parties, so changing a Gray Wolf does not change a Gray Wolf Tough.</p>
"""


# ---------------------------------------------------------------------------
# Undo: snapshot both files
# ---------------------------------------------------------------------------

def snapshot(c: core.Creature):
    def one(d):
        return None if d is None else (d.rel, d._raw, d.origin, d.to_bytes())
    return one(c.can), one(c.race)


def restore(c: core.Creature, snap):
    def one(s):
        if s is None:
            return None
        rel, raw, origin, now = s
        d = core.ResDoc(rel, raw, origin)
        d.root = parse_resource_text(now.decode("latin-1"))
        return d
    c.can, c.race = one(snap[0]), one(snap[1])


class SnapshotCommand(QUndoCommand):
    def __init__(self, window, label, before, after):
        super().__init__(label)
        self.window, self.before, self.after, self.first = window, before, after, True

    def redo(self):
        if self.first:
            self.first = False
            return
        self.window.restore_snapshot(self.after)

    def undo(self):
        self.window.restore_snapshot(self.before)


# ---------------------------------------------------------------------------
# Dialogs
# ---------------------------------------------------------------------------

class ModelPicker(QDialog):
    """Choose another model. Each row says whether it has every animation this creature
    calls, and picking one previews it."""

    def __init__(self, parent, creature: core.Creature, models: list[str],
                 users: dict[str, int], preview: PreviewWidget):
        super().__init__(parent)
        self.setWindowTitle("Change the model")
        self.creature, self.preview = creature, preview
        lay = QVBoxLayout(self)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search: wolf, skeleton, goblin...")
        lay.addWidget(self.search)
        self.list = QListWidget()
        lay.addWidget(self.list, 1)
        self.verdict = QLabel()
        self.verdict.setWordWrap(True)
        lay.addWidget(self.verdict)
        lay.addWidget(note("Only models that can do everything this creature does can be "
                           "chosen. The preview behind this window shows the one you pick."))
        self.buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        lay.addWidget(self.buttons)
        self.models, self.users = models, users
        self.search.textChanged.connect(self._fill)
        self.list.currentItemChanged.connect(self._pick)
        self.resize(460, 560)
        self._fill("")

    def _fill(self, text):
        self.list.clear()
        words = text.lower().split()
        for m in self.models:
            if words and not all(w in m.lower() for w in words):
                continue
            n = self.users.get(m.lower(), 0)
            label = m.split("/", 1)[-1] + (f"   (used by {n})" if n else "")
            it = QListWidgetItem(label)
            it.setData(ROLE, m)
            if m.lower() == self.creature.model.lower():
                it.setText(label + "   [current]")
            self.list.addItem(it)

    def _pick(self, cur, _prev):
        self.buttons.button(QDialogButtonBox.Ok).setEnabled(False)
        if cur is None:
            return
        ref = cur.data(ROLE)
        missing = self.creature.missing_sequences(ref)
        info = core.model_info(self.creature.lib, ref)
        if not info.mesh:
            self.verdict.setText("This model has no mesh the editor can find.")
            return
        bones = [] if missing else self.creature.missing_bones(ref)
        if missing:
            self.verdict.setText(f"<b>Can't use:</b> it has no animation for "
                                 f"{', '.join(missing)}, which this creature needs.")
        elif bones:
            self.verdict.setText(f"<b>Can't use:</b> it has no bone called {', '.join(bones)}, "
                                 f"which this creature launches or attaches from.")
        else:
            self.verdict.setText(f"OK: it has every animation this creature uses "
                                 f"({len(info.clips)} in all).")
            self.buttons.button(QDialogButtonBox.Ok).setEnabled(True)
        self.preview.show_model(ref)

    def chosen(self) -> str | None:
        it = self.list.currentItem()
        return it.data(ROLE) if it is not None else None


class SpawnThread(QThread):
    """Builds the spawn index off the UI thread, with its own Library (a zip handle must not
    be shared between threads)."""
    done = Signal(object)

    def __init__(self, vanilla, mod):
        super().__init__()
        self.vanilla, self.mod = vanilla, mod

    def run(self):
        try:
            self.done.emit(reach.SpawnIndex(Library(self.vanilla, self.mod)))
        except Exception as e:
            self.done.emit(e)


class Worker(QThread):
    """Runs fn off the UI thread and emits its result, or the exception it raised."""
    done = Signal(object)

    def __init__(self, fn):
        super().__init__()
        self.fn = fn

    def run(self):
        try:
            self.done.emit(self.fn())
        except Exception as e:
            self.done.emit(e)


class ImportWizard(QDialog):
    """Import a model: choose a .glb or .gltf, see which route it takes and onto which creature, build it into the
    mod, then pick a creature to make a new enemy from wearing it. The work is enemyedit_import's; each slow step
    runs in a Worker with its own Library."""

    def __init__(self, parent, vanilla: Path, mod: Path, entries: list[dict]):
        super().__init__(parent)
        self.setWindowTitle("Import a model")
        self.vanilla, self.mod, self.entries = vanilla, mod, entries
        self.plan, self.new_ref, self.base_rel, self.worker = None, None, None, None
        lay = QVBoxLayout(self)
        self.pages = QStackedWidget()
        lay.addWidget(self.pages, 1)
        self.busy = QLabel()
        self.busy.setStyleSheet("color: #555;")
        lay.addWidget(self.busy)

        # 1. the file
        w = QWidget()
        v = QVBoxLayout(w)
        v.addWidget(note("Bring in a model made elsewhere: generated, downloaded or made in Blender. "
                         "A plain mesh is fitted onto the shipped creature it suits best and moves with that "
                         "creature's animations. A model with its own skeleton and animations is built as it is."))
        form = QFormLayout()
        row = QHBoxLayout()
        self.file = QLineEdit()
        self.file.setPlaceholderText("A .glb or .gltf file")
        browse = QPushButton("Browse...")
        browse.clicked.connect(self._browse)
        row.addWidget(self.file, 1)
        row.addWidget(browse)
        form.addRow("Model file", row)
        self.up = QComboBox()
        self.up.addItem("Y is up (glTF and Blender's usual export)", "y")
        self.up.addItem("Z is up", "z")
        form.addRow("Which way is up", self.up)
        self.name = QLineEdit()
        self.name.setPlaceholderText("The model's name, for example Grave Ghoul")
        form.addRow("Name", self.name)
        v.addLayout(form)
        v.addStretch(1)
        self.check_button = QPushButton("Check it")
        self.check_button.clicked.connect(self._analyse)
        v.addWidget(self.check_button)
        self.pages.addWidget(w)

        # 2. the plan
        w = QWidget()
        v = QVBoxLayout(w)
        self.words = QLabel()
        self.words.setWordWrap(True)
        v.addWidget(self.words)
        form = QFormLayout()
        self.template = QComboBox()
        self.template.currentIndexChanged.connect(self._template_changed)
        form.addRow("Build it on", self.template)
        self.size = QDoubleSpinBox()
        self.size.setRange(0.2, 5.0)
        self.size.setSingleStep(0.05)
        self.size.setValue(1.0)
        self.size.setSuffix(" x as tall")
        form.addRow("Size", self.size)
        self.texture = QComboBox()
        self.texture.activated.connect(self._texture_picked)
        form.addRow("Texture", self.texture)
        self.texture_png = None
        self.texture_note = note("")
        v.addLayout(form)
        self.size_note = note("")
        self.shoot_note = note("")
        v.addWidget(self.shoot_note)
        v.addWidget(self.size_note)
        v.addWidget(self.texture_note)
        self.details = QPlainTextEdit()
        self.details.setReadOnly(True)
        self.details.hide()
        v.addWidget(self.details, 1)
        v.addStretch(1)                          # keeps the form at the top while the details are hidden
        row = QHBoxLayout()
        show = QPushButton("Details")
        show.clicked.connect(lambda: self.details.setVisible(not self.details.isVisible()))
        row.addWidget(show)
        row.addStretch(1)
        back = QPushButton("Back")
        back.clicked.connect(lambda: self.pages.setCurrentIndex(0))
        row.addWidget(back)
        self.build_button = QPushButton("Build it into my mod")
        self.build_button.clicked.connect(self._build)
        row.addWidget(self.build_button)
        v.addLayout(row)
        self.pages.addWidget(w)

        # 3. done
        w = QWidget()
        v = QVBoxLayout(w)
        self.done_words = QLabel()
        self.done_words.setWordWrap(True)
        v.addWidget(self.done_words)
        self.art_pic = QLabel()                  # the art check's lineup: the new model beside shipped peers
        self.art_pic.setAlignment(Qt.AlignCenter)
        self.art_pic.hide()
        v.addWidget(self.art_pic)
        self.art_words = QLabel()
        self.art_words.setWordWrap(True)
        self.art_words.setTextFormat(Qt.RichText)
        self.art_words.linkActivated.connect(lambda url: QDesktopServices.openUrl(QUrl.fromLocalFile(url)))
        v.addWidget(self.art_words)
        self.wearers = QListWidget()
        v.addWidget(self.wearers, 1)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.hide()
        v.addWidget(self.log, 1)
        row = QHBoxLayout()
        self.art_button = QPushButton("Check its art again")
        self.art_button.clicked.connect(self._art_check)
        self.art_button.hide()
        row.addWidget(self.art_button)
        show = QPushButton("What was written")
        show.clicked.connect(lambda: self.log.setVisible(not self.log.isVisible()))
        row.addWidget(show)
        row.addStretch(1)
        close = QPushButton("Close")
        close.clicked.connect(self.reject)
        row.addWidget(close)
        self.make_button = QPushButton("Make a new enemy from it")
        self.make_button.clicked.connect(self._make)
        row.addWidget(self.make_button)
        v.addLayout(row)
        self.pages.addWidget(w)
        self.resize(620, 460)

    def _browse(self):
        f, _ = QFileDialog.getOpenFileName(self, "Choose a model", "", "glTF models (*.glb *.gltf)")
        if f:
            self.file.setText(f)
            if not self.name.text().strip():
                self.name.setText(Path(f).stem.replace("_", " ").title())

    def _run(self, text: str, fn, then):
        self.busy.setText(text)
        for b in (self.check_button, self.build_button, self.make_button, self.art_button):
            b.setEnabled(False)
        self.worker = Worker(fn)
        self.worker.done.connect(lambda r: self._finished(r, then))
        self.worker.start()

    def _finished(self, result, then):
        self.busy.setText("")
        for b in (self.check_button, self.build_button, self.make_button, self.art_button):
            b.setEnabled(True)
        self.make_button.setEnabled(self.pages.currentIndex() != 2 or self.wearers.count() > 0)
        if isinstance(result, Exception):
            QMessageBox.warning(self, APP, str(result))
            return
        then(result)

    def _analyse(self):
        path = Path(self.file.text().strip())
        if not path.is_file():
            QMessageBox.warning(self, APP, "Choose a model file first.")
            return
        try:
            importer.new_ref_for(self.name.text())
        except importer.ImportError_ as e:
            QMessageBox.warning(self, APP, str(e))
            return
        up, vanilla, mod = self.up.currentData(), self.vanilla, self.mod
        self._run("Checking its shape against every shipped skeleton (up to a minute)...",
                  lambda: importer.analyse(Library(vanilla, mod), path, up), self._planned)

    def _planned(self, plan):
        self.plan = plan
        self.words.setText(plan.words())
        self.template.blockSignals(True)
        self.template.clear()
        for t in plan.templates:
            self.template.addItem(t.rsplit("/", 1)[-1] + ("   (suggested)" if t == plan.template else "")
                                  + ("   (shoots)" if t in plan.shooters else ""), t)
        self.template.blockSignals(False)
        self.size.setEnabled(plan.route != "rigged")
        self.details.setPlainText(plan.report or "Animations in the file: " + ", ".join(plan.animations))
        self._template_changed()
        self._fill_textures()
        self.pages.setCurrentIndex(1)

    def _fill_textures(self):
        """The file's own texture first when it has a readable one; the template's; a PNG chosen by hand."""
        keep = self.texture.currentData()
        self.texture.blockSignals(True)
        self.texture.clear()
        if self.plan.texture == "png":
            self.texture.addItem("The model's own texture", "model")
        t = self.template.currentData() or self.plan.template
        self.texture.addItem(f"Keep {t.rsplit('/', 1)[-1]}'s texture", "template")
        self.texture.addItem("Choose a PNG..." if self.texture_png is None
                             else f"This PNG: {self.texture_png.name}", "png")
        if self.texture_png is not None:
            self.texture.setCurrentIndex(self.texture.count() - 1)
        elif keep and self.texture.findData(keep) >= 0:
            self.texture.setCurrentIndex(self.texture.findData(keep))
        self.texture.blockSignals(False)
        self.texture_note.setText("Its own texture is a JPEG or another format the editor can't read: save it as PNG "
                                  "and choose it with Choose a PNG." if self.plan.texture == "other" else "")
        self.texture_note.setVisible(self.plan.texture == "other")

    def _texture_picked(self, i):
        if self.texture.itemData(i) != "png":
            return
        f, _ = QFileDialog.getOpenFileName(self, "Choose a texture", "", "PNG images (*.png)")
        if f:
            self.texture_png = Path(f)
        self._fill_textures()
        if not f and self.texture_png is None:
            self.texture.setCurrentIndex(0)

    def _texture_choice(self):
        d = self.texture.currentData()
        if d == "png":
            return self.texture_png or "template"
        return d or "template"

    def _template_changed(self, *_):
        if self.plan is None:
            return
        t = self.template.currentData()
        if self.texture.count():
            self._fill_textures()
        sh = self.plan.shooters.get(t)
        self.shoot_note.setText(
            f"{t.rsplit('/', 1)[-1]} shoots: its shots start from its {sh.bone.replace('Bip01 ', '')}, and the new "
            f"model keeps that bone. Make your enemy from {sh.can.rsplit('/', 1)[-1][:-4]} (listed first once it's "
            "built), which fights the player and has the ranged attack. Any weapon its model holds stays in its hands."
            if sh else ("To make an enemy that shoots, build it on one marked (shoots)."
                        if self.plan.shooters else ""))
        if self.plan.route == "rigged":
            self.size_note.setText("A model with its own skeleton keeps the size it was made at.")
        elif t not in self.plan.same and self.plan.route in ("reproportion", "new skeleton"):
            self.size_note.setText(f"Built on {t.rsplit('/', 1)[-1]} it is fitted as it is: no stretched skeleton "
                                   "and no added bones.")
        else:
            self.size_note.setText(f"1 makes it as tall as {t.rsplit('/', 1)[-1]}. Check its size beside "
                                   "others in the preview once it's built.")

    def _build(self):
        plan, name, mod, vanilla = self.plan, self.name.text(), self.mod, self.vanilla
        template, size, entries = self.template.currentData(), self.size.value(), self.entries
        texture = self._texture_choice()

        def work():
            if plan.route == "rigged":               # what the rig writer would accept but the game or editor would not
                probs = kit.check(plan.mesh, template, str(vanilla), mod)
                if probs:
                    raise importer.ImportError_("It can't be built on " + template.rsplit("/", 1)[-1] + " yet:\n\n"
                                                + "\n".join("- " + x for x in probs))
            log = importer.build(plan, name, mod, vanilla, size, template, texture=texture)
            lib = Library(vanilla, mod)
            sh = plan.shooters.get(template)
            return log, importer.compatible(lib, plan.new_ref, entries, template, prefer=sh.can if sh else "")
        self._run("Building the model into your mod (up to two minutes)...", work, self._built)

    def _built(self, result):
        log, wearers = result
        self.new_ref = self.plan.new_ref
        self.log.setPlainText("\n".join(log))
        names = {e["rel"]: e.get("name") or e["rel"].rsplit("/", 1)[-1][:-4] for e in self.entries}
        self.wearers.clear()
        for rel in wearers:
            it = QListWidgetItem(names.get(rel, rel))
            it.setData(ROLE, rel)
            self.wearers.addItem(it)
        if wearers:
            self.wearers.setCurrentRow(0)
            self.done_words.setText(f"<b>{self.new_ref.rsplit('/', 1)[-1]}</b> is in your mod. Pick the creature "
                                    "to make a new enemy from: its stats, attacks and sounds are copied, and it "
                                    "wears the new model. These can wear it: every animation and bone they use is "
                                    "on it.")
        else:
            self.make_button.setEnabled(False)
            self.done_words.setText(f"<b>{self.new_ref.rsplit('/', 1)[-1]}</b> is in your mod, but no creature "
                                    "can wear it as it is: none uses only animations it has. Close, then use "
                                    "Change the model on a creature to see what's missing.")
        self.pages.setCurrentIndex(2)
        self._art_check()

    def _blender(self):
        settings = getattr(self.parent(), "settings", None)
        try:
            return artcheck.blender_path(settings.value("blender") if settings is not None else None)
        except FileNotFoundError:
            return None

    def _art_check(self):
        """Render it beside the shipped creatures nearest on the art measures, and say what stands out: the step
        that would have caught the first serpent (murky, grey, three times the triangles) before anyone saw it."""
        blender = self._blender()
        if blender is None:
            self.art_words.setText("Its art can't be checked here without Blender. Install it (blender.org), then "
                                   "check it beside the game's creatures with <i>python artcheck.py check "
                                   f"\"{self.new_ref}\" --mod &lt;your mod&gt;</i>.")
            return
        vanilla, mod, ref = self.vanilla, self.mod, self.new_ref
        built_on = self.template.currentData() or self.plan.template

        def work():
            lib = Library(vanilla, mod)
            # its own kind first: the creature it was built on, if the game ships it; the nearest fill the rest
            peers = [built_on] if lib.in_vanilla("Cache/Models/" + built_on + ".mdl16") else []
            folder = artcheck.check(lib, ref, peers, blender, log=lambda s: None, fill=4 - len(peers))
            return artcheck.summary(folder)
        self._run("Checking how it looks beside the game's creatures (about a minute)...", work, self._art_done)

    def _art_done(self, s):
        pic = QPixmap(str(s["lineup"]))
        if not pic.isNull():
            self.art_pic.setPixmap(pic.scaledToWidth(min(580, pic.width()), Qt.SmoothTransformation))
            self.art_pic.show()
            self.resize(max(self.width(), 640), max(self.height(), 820))
        name = self.new_ref.rsplit("/", 1)[-1]
        peers = ", ".join(s["peers"]) or "the nearest shipped creatures"
        if s["edges"] is None:
            verdict = "There is no shipped baseline to compare it with."
        elif s["share"] < 0.2:
            verdict = (f"<b>It may look out of place.</b> {s['edges']} of its measures are at the edge of the shipped "
                       f"range, more than {1 - s['share']:.0%} of the game's models (most have {s['median']}).")
        else:
            verdict = (f"{s['edges']} of its measures are at the edge of the shipped range; most of the game's models "
                       f"have {s['median']}, so that alone doesn't make it stand out.")
        outside = "".join(f"<li>{x}</li>" for x in s["outside"][:6])
        self.art_words.setText(
            f"<b>Art check:</b> {name} beside {peers}, as the player sees them (top) and up close (bottom). Do its "
            f"light and colour sit with theirs, and can you tell what it is and which way it faces? {verdict}"
            + (f"<ul>{outside}</ul>" if outside else " ")
            + f"<a href='{s['report']}'>Open the full report</a>, which says what to change for each.")
        self.art_button.show()

    def _make(self):
        it = self.wearers.currentItem()
        if it is None:
            return
        self.base_rel = it.data(ROLE)
        self.accept()

    def reject(self):
        if self.worker is not None and self.worker.isRunning():
            QMessageBox.information(self, APP, "Wait for it to finish first.")
            return
        super().reject()


class AddAnimationDialog(QDialog):
    """Add an animation to a model the mod owns: a glTF file (from the Blender kit), which of its animations, the name
    it gets, and the animation it is like (whose triggers and sounds it starts with). enemyedit_addanim.py does it."""

    def __init__(self, parent, lib: Library, mod: Path, ref: str):
        super().__init__(parent)
        self.setWindowTitle("Add an animation")
        self.lib, self.mod, self.ref, self.written, self.gltf = lib, mod, ref, [], None
        self.names = addanim.clip_names(lib, ref)
        lay = QVBoxLayout(self)
        lay.addWidget(note("Animate it in a Blender kit (Model card), export the file as glTF, and choose it here. A "
                           "creature plays an animation by its name, or its name plus a number: an Attack02 beside "
                           "Attack01 joins the attacks it already makes."))
        form = QFormLayout()
        pick = QPushButton("Choose a glTF file...")
        pick.clicked.connect(self._choose)
        self.file_label = QLabel("(none)")
        row = QHBoxLayout()
        row.addWidget(pick)
        row.addWidget(self.file_label, 1)
        form.addRow("File", row)
        self.anim = QComboBox()
        self.anim.currentTextChanged.connect(self._suggest)
        form.addRow("Its animation", self.anim)
        self.name = QLineEdit()
        self.name.textChanged.connect(self._explain)
        form.addRow("Name", self.name)
        self.like = QComboBox()
        self.like.addItems(self.names)
        form.addRow("Like", self.like)
        lay.addLayout(form)
        self.words = note("")
        lay.addWidget(self.words)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("Add it")
        buttons.accepted.connect(self._add)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)

    def _choose(self):
        f, _ = QFileDialog.getOpenFileName(self, "Choose an animation", "", "glTF (*.glb *.gltf)")
        if f:
            self.set_file(Path(f))

    def set_file(self, path: Path):
        from gltf_to_gr2 import read_gltf_or_glb
        try:
            gltf, _ = read_gltf_or_glb(path)
        except Exception as e:
            QMessageBox.warning(self, APP, f"That file can't be read: {e}")
            return
        names = [a.get("name", "") for a in gltf.get("animations", [])]
        if not names:
            QMessageBox.warning(self, APP, "That file has no animations. Export it from Blender with the action "
                                "included.")
            return
        self.gltf = path
        self.file_label.setText(path.name)
        self.anim.clear()
        new = [n for n in names if n.lower() not in {x.lower() for x in self.names}]
        self.anim.addItems(new + [n for n in names if n not in new])   # the ones the model lacks first

    def _suggest(self, text):
        if text and not self.name.text():
            self.name.setText(text)
        self._explain()

    def _explain(self):
        n = self.name.text().strip()
        if not n:
            self.words.setText("")
            return
        like = addanim.similar_clip(self.names, n)
        self.like.setCurrentText(like)
        j = addanim.joins(self.names, n)
        self.words.setText(f"It starts with {like}'s strikes and sounds. "
                           + (f"Creatures that call {j[0]} will play it too, chosen at random among the {j[0]}s."
                              if j else "Nothing plays it yet: use Play one after attacks... on the Model card to have it played now "
                              "and then between attacks."))

    def _add(self):
        if self.gltf is None:
            QMessageBox.warning(self, APP, "Choose the glTF file first.")
            return
        try:
            self.written = addanim.add_animation(self.lib, self.mod, self.ref, self.name.text().strip(), self.gltf,
                                                 self.anim.currentText() or None, self.like.currentText())
        except icore.ItemError as e:
            QMessageBox.warning(self, APP, str(e))
            return
        self.accept()


class StrikeDialog(QDialog):
    """When each of a model's strikes, launches and sounds fires, as a share of its animation. Only for a model with
    animations of its own (built in a Blender kit, or with a new skeleton): writes their sidecars into the mod."""

    FPS = 30                                     # the Blender kit's frame rate, so frames match the artist's

    def __init__(self, parent, lib, mod: Path, info: core.ModelInfo, play=None):
        super().__init__(parent)
        self.lib, self.mod, self.info = lib, Path(mod), info
        self.setWindowTitle("Strike timing")
        v = QVBoxLayout(self)
        v.addWidget(note(f"When each blow of {info.ref.rsplit('/', 1)[-1]} lands, as a share of its animation. Put "
                         "it on the frame where the blow hits in your animation. Frames are counted at "
                         f"{self.FPS} a second, as in the Blender kit."))
        grid = QGridLayout()
        for col, head in enumerate(("Animation", "What", "At", "", "")):
            grid.addWidget(QLabel(f"<b>{head}</b>"), 0, col)
        self.rows = []
        trig = [t for t in core.clip_triggers(lib, info)]
        trig.sort(key=lambda t: (info.clips.index(t.clip), t.label == "sound", t.percent))
        secs = {c: core.clip_seconds(lib, c) for c in info.clips}
        for r, t in enumerate(trig, 1):
            name = QLabel(f"<a href='{t.clip_name}'>{t.clip_name}</a>")
            if play:
                name.linkActivated.connect(play)
            spin = QDoubleSpinBox()
            spin.setRange(1, 99)
            spin.setDecimals(0)
            spin.setSuffix(" %")
            spin.setValue(t.percent)
            frame, warn = QLabel(), QLabel()
            warn.setStyleSheet("color: #a05a00")
            row = (t, spin, frame, warn, secs.get(t.clip))
            spin.valueChanged.connect(lambda _=0, row=row: self._show(row))
            for col, w in enumerate((name, QLabel(t.label), spin, frame, warn)):
                grid.addWidget(w, r, col)
            self.rows.append(row)
            self._show(row)
        v.addLayout(grid)
        v.addWidget(note("The animations play at the speed their files set, so a share of the animation is the "
                         "same moment however long you made it."))
        bb = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.save)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)
        self.written = []

    def _show(self, row):
        t, spin, frame, warn, secs = row
        if secs:
            n = round(secs * self.FPS)
            frame.setText(f"frame {round(spin.value() / 100 * n)} of {n}")
        late = t.label == "STRIKE" and t.interrupt is not None and spin.value() > t.interrupt
        warn.setText(f"after {t.interrupt:g}%, where the attack can be cut off" if late else "")
        warn.setToolTip("Past its Can Interrupt After point, something may cut the attack off before the blow "
                        "lands. Twelve shipped attacks strike this late, the Ghoul Male's Attack02 among them."
                        if late else "")

    def save(self):
        try:
            for t, spin, *_ in self.rows:
                if spin.value() != round(t.percent):          # an untouched fractional time stays as it is
                    self.written.append(core.set_trigger_time(self.lib, self.mod, t.clip, t.index, spin.value()))
        except icore.ItemError as e:
            QMessageBox.warning(self, APP, str(e))
            return
        self.accept()


class KitDialog(QDialog):
    """Make a Blender kit for a model: blender_kit.make in a Worker, then offer to open it in Blender."""

    def __init__(self, parent, vanilla: Path, mod: Path | None, template: str, settings: QSettings):
        super().__init__(parent)
        self.setWindowTitle("Make a Blender kit")
        self.vanilla, self.mod, self.template, self.settings = vanilla, mod, template, settings
        self.worker, self.out = None, None
        leaf = template.rsplit("/", 1)[-1]
        lay = QVBoxLayout(self)
        lay.addWidget(note(f"A Blender file for animating a model that will be built on <b>{leaf}</b>. It has one "
                           f"action for each animation {leaf} has, already named and the right length, with a marker "
                           "where each strike lands. Animate, export as glTF, then bring the file in with "
                           "<b>Import a model...</b>."))
        self.sheet = QPlainTextEdit()
        self.sheet.setReadOnly(True)
        self.sheet.setFont(QFontDatabase.systemFont(QFontDatabase.FixedFont))     # the sheet is a table
        self.sheet.setLineWrapMode(QPlainTextEdit.NoWrap)
        lay.addWidget(self.sheet, 1)
        form = QFormLayout()
        self.start = QComboBox()
        self.start.addItem(f"{leaf}'s own skeleton and animations", "")
        self.start.addItem("My own rigged model (.glb or .gltf)...", "rig")
        self.start.activated.connect(self._start_changed)
        form.addRow("Start from", self.start)
        self.rig = None
        row = QHBoxLayout()
        self.blender = QLineEdit(settings.value("blender", "") or self._default_blender())
        find = QPushButton("Browse...")
        find.clicked.connect(self._find_blender)
        row.addWidget(self.blender, 1)
        row.addWidget(find)
        form.addRow("Blender", row)
        lay.addLayout(form)
        self.busy = QLabel()
        self.busy.setStyleSheet("color: #555;")
        lay.addWidget(self.busy)
        row = QHBoxLayout()
        row.addStretch(1)
        self.close_button = QPushButton("Close")
        self.close_button.clicked.connect(self.reject)
        self.make_button = QPushButton("Make it...")
        self.make_button.clicked.connect(self._make)
        self.open_button = QPushButton("Open it in Blender")
        self.open_button.clicked.connect(self._open)
        self.open_button.hide()
        for b in (self.close_button, self.make_button, self.open_button):
            row.addWidget(b)
        lay.addLayout(row)
        self.resize(780, 500)
        self._run("Reading its animations...", lambda: self._sheet(vanilla, mod, template), self.sheet.setPlainText)

    @staticmethod
    def _default_blender() -> str:
        try:
            return str(kit.find_blender())
        except FileNotFoundError:
            return ""

    @staticmethod
    def _sheet(vanilla, mod, template) -> str:
        return kit.sheet_text(template, kit.clip_sheet(template, str(vanilla), mod),
                              kit.launch_bones(template, str(vanilla), mod))

    def _start_changed(self, i):
        if self.start.itemData(i) != "rig":
            self.rig = None
            return
        f, _ = QFileDialog.getOpenFileName(self, "Choose your rigged model", "", "glTF models (*.glb *.gltf)")
        if f:
            self.rig = Path(f)
            self.start.setItemText(1, f"My own rigged model: {self.rig.name}")
        else:
            self.start.setCurrentIndex(0)

    def _find_blender(self):
        f, _ = QFileDialog.getOpenFileName(self, "Find blender.exe", "", "Blender (blender.exe)")
        if f:
            self.blender.setText(f)

    def _run(self, text, fn, then):
        self.busy.setText(text)
        self.make_button.setEnabled(False)
        self.worker = Worker(fn)
        self.worker.done.connect(lambda r: self._finished(r, then))
        self.worker.start()

    def _finished(self, result, then):
        self.busy.setText("")
        self.make_button.setEnabled(True)
        if isinstance(result, Exception):
            QMessageBox.warning(self, APP, str(result))
            return
        then(result)

    def _make(self):
        blender = self.blender.text().strip()
        if not blender or not Path(blender).is_file():
            QMessageBox.warning(self, APP, "Blender is needed to make the kit. Install it from blender.org (4.4 or "
                                "later), then find blender.exe with Browse.")
            return
        leaf = self.template.rsplit("/", 1)[-1]
        f, _ = QFileDialog.getSaveFileName(self, "Save the kit", f"{leaf} kit.blend", "Blender files (*.blend)")
        if not f:
            return
        self.settings.setValue("blender", blender)
        out, template, rig, vanilla, mod = Path(f), self.template, self.rig, self.vanilla, self.mod
        self._run("Making the kit in Blender (up to a minute)...",
                  lambda: kit.make(template, out, rig, str(vanilla), mod, blender, log=lambda s: None), self._made)

    def _made(self, out):
        self.out = out
        self.busy.setText(f"Saved {out}. In Blender, export with File > Export > glTF 2.0, +Y Up unticked and "
                          "animation mode Actions.")
        self.busy.setWordWrap(True)
        self.open_button.show()

    def _open(self):
        import subprocess
        subprocess.Popen([self.blender.text().strip(), str(self.out)])

    def reject(self):
        if self.worker is not None and self.worker.isRunning():
            QMessageBox.information(self, APP, "Wait for it to finish first.")
            return
        super().reject()


class CombatHost:
    """Lets canedit's Combat AI panel run inside this window. The panel pushes its own
    QUndoCommands; each is applied here and recorded as one snapshot undo step, so Ctrl+Z
    walks back panel edits and card edits alike."""

    def __init__(self, window, creature: core.Creature):
        self.window = window
        self.doc = canedit_core.CanDocument(creature.can.to_bytes(), path=None,
                                            resource_path=creature.can.rel)
        self.doc.root = creature.can.root          # the panel edits the creature's own tree
        self.panel = canedit.CombatPanel(self)

    def push(self, command):
        before = snapshot(self.window.creature)
        command.redo()
        after = snapshot(self.window.creature)
        if after != before:
            self.window.undo.push(SnapshotCommand(self.window, command.text(), before, after))
        self.panel.sync()
        self.window.refresh()

    def mark_dirty(self):
        pass

    def statusBar(self):
        return self.window.statusBar()

    def show_in_tree(self, node):
        self.window.statusBar().showMessage(
            "The raw tree view is in the can editor (canedit.py); this editor shows cards.", 8000)


class ListPicker(QDialog):
    """A searchable list; `extra` makes rows with a second line of explanation."""

    def __init__(self, parent, title: str, rows: list[tuple[str, str, str]], hint: str = "",
                 on_pick=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.rows, self.on_pick = rows, on_pick
        lay = QVBoxLayout(self)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search...")
        lay.addWidget(self.search)
        self.list = QListWidget()
        lay.addWidget(self.list, 1)
        if hint:
            lay.addWidget(note(hint))
        b = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        b.accepted.connect(self.accept)
        b.rejected.connect(self.reject)
        lay.addWidget(b)
        self.search.textChanged.connect(self._fill)
        if on_pick:
            self.list.currentItemChanged.connect(
                lambda cur, _p: cur is not None and on_pick(cur.data(ROLE)))
        self.resize(520, 560)
        self._fill("")

    def _fill(self, text):
        self.list.clear()
        words = text.lower().split()
        for value, label, extra in self.rows:
            if words and not all(w in (label + " " + extra).lower() for w in words):
                continue
            it = QListWidgetItem(label + (f"\n    {extra}" if extra else ""))
            it.setData(ROLE, value)
            self.list.addItem(it)
            if self.list.count() >= 600 and not words:
                break

    def chosen(self):
        it = self.list.currentItem()
        return it.data(ROLE) if it is not None else None


class NewEnemyDialog(QDialog):
    def __init__(self, parent, c: core.Creature):
        super().__init__(parent)
        self.setWindowTitle(f"Make a new enemy from {c.name}")
        lay = QVBoxLayout(self)
        lay.addWidget(note(f"This copies <b>{c.name}</b> and its stats under a new name. The "
                           "copy has its own stats, so changing it never changes the "
                           "original. It isn't in the game until something spawns it."))
        form = QFormLayout()
        self.name, self.file = QLineEdit(), QLineEdit()
        self.name.setPlaceholderText("The name the combat log shows")
        self.file.setPlaceholderText("The file name (filled in for you)")
        self._auto = True
        self.name.textChanged.connect(lambda t: self._auto and self.file.setText(
            "".join(ch for ch in t if ch.isalnum() or ch in " '-_")))
        self.file.textEdited.connect(lambda _t: setattr(self, "_auto", False))
        form.addRow("Name", self.name)
        form.addRow("File name", self.file)
        lay.addLayout(form)
        b = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        b.accepted.connect(self.accept)
        b.rejected.connect(self.reject)
        lay.addWidget(b)


# ---------------------------------------------------------------------------
# The window
# ---------------------------------------------------------------------------

class EnemyWindow(QMainWindow):
    def __init__(self, vanilla: Path, mod: Path | None = None, game: Path | None = None):
        super().__init__()
        self.vanilla = Path(vanilla)
        self.game = Path(game) if game else self.vanilla.parent
        self.settings = QSettings(ORG, "enemyedit")
        if mod is None:
            last = self.settings.value("mod", "") or QSettings(ORG, "itemedit").value("mod", "")
            mod = Path(last) if last and (Path(last) / "mod.json").is_file() else None
        self.mod: Path | None = None
        self.creature: core.Creature | None = None
        self.undo = QUndoStack(self)
        self.undo.cleanChanged.connect(self._clean_changed)
        self.server = None
        self.spawns = None
        self._spawn_thread = None
        self._threads: set = set()
        self._build_menus()
        self._build_library()
        self._build_central()
        self.resize(1300, 860)
        self.set_mod(mod)

    # -- setup ------------------------------------------------------------------

    def _build_menus(self):
        f = self.menuBar().addMenu("&File")
        for text, slot, key in (("&Choose my mod...", self.choose_mod, None),
                                ("&New mod...", self.new_mod, None),
                                ("&Save into my mod", self.save, QKeySequence.Save),
                                ("&Quit", self.close, QKeySequence.Quit)):
            a = QAction(text, self)
            a.triggered.connect(slot)
            if key is not None:
                a.setShortcut(key)
            f.addAction(a)
        e = self.menuBar().addMenu("&Edit")
        u = self.undo.createUndoAction(self, "&Undo")
        u.setShortcut(QKeySequence.Undo)
        r = self.undo.createRedoAction(self, "&Redo")
        r.setShortcut(QKeySequence.Redo)
        e.addAction(u)
        e.addAction(r)
        tb = self.addToolBar("Mod")
        tb.setMovable(False)
        self.mod_label = QLabel()
        self.mod_label.setContentsMargins(6, 0, 12, 0)
        tb.addWidget(self.mod_label)
        for text, slot in (("Choose my mod...", self.choose_mod), ("New mod...", self.new_mod),
                           ("Import a model...", self.import_model),
                           ("Install my mod in the game", self.install_into_game)):
            b = QPushButton(text)
            b.clicked.connect(slot)
            tb.addWidget(b)
        tb.addSeparator()
        self.test_label = QLabel()
        self.test_label.setContentsMargins(12, 0, 6, 0)
        self.test_label.setStyleSheet("color: #b35c00; font-weight: bold;")
        self.test_manage = QPushButton("Test menu...")
        self.test_manage.clicked.connect(lambda: self.mod and itemedit.test_menu_dialog(
            self, self.mod, self.lib, lambda: self.set_mod(self.mod)))
        self.test_label_act = tb.addWidget(self.test_label)
        self.test_manage_act = tb.addWidget(self.test_manage)

    def _sync_test_banner(self):
        text = itemedit.test_banner_text(self.mod)
        self.test_label.setText(text)
        self.test_label_act.setVisible(bool(text))
        self.test_manage_act.setVisible(bool(text))

    def _build_library(self):
        dock = QDockWidget("Creatures", self)
        dock.setFeatures(QDockWidget.NoDockWidgetFeatures)
        w = QWidget()
        lay = QVBoxLayout(w)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search creatures...")
        self.search.textChanged.connect(self._fill_library)
        lay.addWidget(self.search)
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.currentItemChanged.connect(self._on_pick)
        lay.addWidget(self.tree, 1)
        dock.setWidget(w)
        dock.setMinimumWidth(260)
        dock.setMaximumWidth(360)
        self.addDockWidget(Qt.LeftDockWidgetArea, dock)

    def _build_central(self):
        self.stack = QStackedWidget()
        welcome = QLabel(WELCOME)
        welcome.setWordWrap(True)
        welcome.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        welcome.setContentsMargins(24, 24, 24, 24)
        self.stack.addWidget(welcome)

        page = QWidget()
        outer = QVBoxLayout(page)
        head = QHBoxLayout()
        col = QVBoxLayout()
        self.head_name = QLabel()
        f = self.head_name.font()
        f.setPointSize(f.pointSize() + 5)
        f.setBold(True)
        self.head_name.setFont(f)
        self.head_where = note("")
        col.addWidget(self.head_name)
        col.addWidget(self.head_where)
        head.addLayout(col, 1)
        self.new_button = QPushButton("Make a new enemy from this...")
        self.new_button.clicked.connect(self.make_new)
        self.save_button = QPushButton("Save into my mod")
        self.save_button.clicked.connect(self.save)
        self.spawn_button = QPushButton("Spawn it in the game...")
        self.spawn_button.clicked.connect(self.spawn_in_game)
        head.addWidget(self.new_button)
        head.addWidget(self.save_button)
        head.addWidget(self.spawn_button)
        outer.addLayout(head)

        split = QSplitter(Qt.Horizontal)
        left = QWidget()
        lv = QVBoxLayout(left)
        lv.setContentsMargins(0, 0, 0, 0)
        self.preview_holder = QVBoxLayout()
        lv.addLayout(self.preview_holder, 1)
        lv.addWidget(QLabel("<b>Problems</b>"))
        self.problems = QLabel()
        self.problems.setTextFormat(Qt.RichText)
        self.problems.setWordWrap(True)
        lv.addWidget(self.problems)
        lv.addWidget(QLabel("<b>Where it appears</b>"))
        self.reach_label = QLabel()
        self.reach_label.setTextFormat(Qt.RichText)
        self.reach_label.setWordWrap(True)
        lv.addWidget(self.reach_label)
        lv.addWidget(note(core.REACH_NOTE))
        split.addWidget(left)
        self.cards_area = QScrollArea()
        self.cards_area.setWidgetResizable(True)
        split.addWidget(self.cards_area)
        split.setSizes([620, 560])
        outer.addWidget(split, 1)
        self.stack.addWidget(page)
        self.setCentralWidget(self.stack)

    # -- mod and library ------------------------------------------------------------

    def set_mod(self, mod: Path | None):
        if mod is not None and not (Path(mod) / "mod.json").is_file():
            mod = None
        self.mod = Path(mod).resolve() if mod else None
        if self.mod:
            self.settings.setValue("mod", str(self.mod))
        self.lib = Library(self.vanilla, self.mod)
        self.models = core.creature_models(self.lib)
        self.races = core.race_index(self.lib)
        self.entries = self._entries()
        self.model_users = {}
        for e in self.entries:
            self.model_users[e["model"].lower()] = self.model_users.get(e["model"].lower(), 0) + 1
        self.drop_choices = core.drop_choices(self.lib)
        self.stat_choices = [c for c in icore.stat_choices(self.lib)
                             if c.group in ("Resistances and damage", "Other stats", "Skills")]
        self.mod_label.setText(f"My mod: <b>{self.mod.name}</b>" if self.mod
                               else "My mod: <i>none yet</i>")
        self._sync_test_banner()
        self._start_spawns()
        if not hasattr(self, "preview"):
            self.cache = ModelCache(self.lib)
            self.server = ViewerServer(self.cache.root)
            self.preview = PreviewWidget(self.cache, self.server)
            self.preview_holder.addWidget(self.preview)
        else:
            self.cache.lib = self.lib
        self._fill_library()
        if self.creature is not None:
            self.open_rel(self.creature.can.rel, force=True)

    def _entries(self) -> list[dict]:
        out = []
        for n in core.creature_cans(self.lib):
            raw = self.lib.read(n)
            m = re.search(rb"User Assigned Name=([^\r\n]*)", raw)
            mm = re.search(rb"\n\t\tModel=([^\r\n]+)", raw)
            stem = n.rsplit("/", 1)[-1][:-4]
            name = (m.group(1).decode("latin-1").strip() if m else "") or stem
            tier = core.tier_of(stem)
            parts = n[len(core.CAN_ROOT):].split("/")
            group = parts[0] if len(parts) > 1 else "Other"
            out.append({"rel": n, "name": name + (f" ({tier})" if tier else ""), "stem": stem,
                        "group": group, "origin": self.lib.where(n),
                        "model": mm.group(1).decode().strip() if mm else ""})
        out.sort(key=lambda e: (e["group"].lower(), e["name"].lower()))
        return out

    def _fill_library(self, *_):
        words = self.search.text().lower().split()
        keep = self.creature.can.rel if self.creature else None
        self.tree.blockSignals(True)
        self.tree.clear()
        groups, select = {}, None
        for e in self.entries:
            hay = f"{e['name']} {e['stem']} {e['group']}".lower()
            if words and not all(w in hay for w in words):
                continue
            g = groups.get(e["group"])
            if g is None:
                g = QTreeWidgetItem([e["group"]])
                g.setFlags(Qt.ItemIsEnabled)
                groups[e["group"]] = g
                self.tree.addTopLevelItem(g)
            it = QTreeWidgetItem([e["name"] + ("   (in my mod)" if e["origin"] == "mod" else "")])
            it.setData(0, ROLE, e["rel"])
            it.setToolTip(0, e["rel"])
            g.addChild(it)
            if e["rel"] == keep:
                select = it
        if words:
            self.tree.expandAll()
        self.tree.blockSignals(False)
        if select is not None:
            self.tree.setCurrentItem(select)
            select.parent().setExpanded(True)

    def _on_pick(self, cur, _prev):
        rel = cur.data(0, ROLE) if cur is not None else None
        if rel and (self.creature is None or rel != self.creature.can.rel):
            self.open_rel(rel)

    def choose_mod(self):
        if not self._confirm_discard():
            return
        folder = QFileDialog.getExistingDirectory(self, "Choose your mod folder",
                                                  str(self.mod.parent) if self.mod else "")
        if folder:
            if not (Path(folder) / "mod.json").is_file():
                QMessageBox.warning(self, APP, f"{folder} has no mod.json, so it is not a mod "
                                    "folder.")
                return
            self.set_mod(Path(folder))

    def new_mod(self):
        if not self._confirm_discard():
            return
        name, ok = QInputDialog.getText(self, "New mod", "What is your mod called?")
        if not ok or not name.strip():
            return
        parent = QFileDialog.getExistingDirectory(self, "Choose the folder to make the mod in")
        if not parent:
            return
        try:
            self.set_mod(icore.create_mod(Path(parent), name))
        except icore.ItemError as e:
            QMessageBox.warning(self, APP, str(e))

    # -- opening and editing --------------------------------------------------------

    def _confirm_discard(self) -> bool:
        if self.creature is None or not self.creature.dirty:
            return True
        r = QMessageBox.question(self, APP, f"{self.creature.name} has changes that are not "
                                 "saved. Save them into your mod first?",
                                 QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel)
        if r == QMessageBox.Save:
            return self.save()
        return r == QMessageBox.Discard

    def open_rel(self, rel: str, force: bool = False):
        if not force and not self._confirm_discard():
            self._fill_library()
            return
        try:
            c = core.Creature.from_library(self.lib, rel)
        except (icore.ItemError, ValueError, OSError) as e:
            QMessageBox.warning(self, APP, f"Cannot open {rel}: {e}")
            return
        self.set_creature(c)

    def set_creature(self, c: core.Creature):
        self.creature = c
        self.undo.clear()
        self.stack.setCurrentIndex(1)
        self.rebuild()
        self.preview.show_model(c.model)

    def edit(self, label: str, fn, rebuild: bool = False) -> bool:
        before = snapshot(self.creature)
        try:
            fn()
        except icore.ItemError as e:
            restore(self.creature, before)
            QMessageBox.warning(self, APP, str(e))
            self.rebuild()
            return False
        after = snapshot(self.creature)
        if after != before:
            self.undo.push(SnapshotCommand(self, label, before, after))
        if rebuild:
            self.rebuild()
        else:
            self.refresh()
        return True

    def restore_snapshot(self, snap):
        model = self.creature.model
        restore(self.creature, snap)
        self.rebuild()
        if self.creature.model != model:
            self.preview.show_model(self.creature.model)

    def _shared_race_ok(self) -> bool:
        """Before a stat edit on a shared race, offer the creature its own copy."""
        c = self.creature
        if c.race is None or c.race.origin == "new":
            return True
        others = [u for u in c.race_users(self.races) if u.lower() != c.can.rel.lower()]
        if not others or getattr(self, "_shared_ok_for", None) == c.race.rel:
            return True
        names = ", ".join(u.rsplit("/", 1)[-1][:-4] for u in others[:6])
        r = QMessageBox.question(
            self, APP, f"{c.name}'s stats are shared with: {names}.\n\nGive {c.name} its own "
            "copy first, so only it changes? (No changes them all.)",
            QMessageBox.Yes | QMessageBox.No | QMessageBox.Cancel)
        if r == QMessageBox.Cancel:
            return False
        if r == QMessageBox.Yes:
            self.edit("Give it its own stats", c.fork_race, rebuild=True)
        else:
            self._shared_ok_for = c.race.rel
        return True

    def stat_edit(self, label: str, fn) -> bool:
        if not self._shared_race_ok():
            self.rebuild()
            return False
        return self.edit(label, fn, rebuild=True)

    # -- drawing ----------------------------------------------------------------------

    def _clean_changed(self, _clean):
        try:
            self._title()
        except RuntimeError:            # the stack can signal while the window is torn down
            pass

    def _title(self):
        c = self.creature
        self.setWindowTitle(f"{c.name}{' *' if c.dirty else ''} - {APP}" if c else APP)

    def rebuild(self):
        c = self.creature
        if c is None:
            return
        tier = core.tier_of(c.stem)
        self.head_name.setText(c.name + (f"  ({tier})" if tier else ""))
        where = {"vanilla": "From the game. Saving puts your version in your mod.",
                 "mod": f"In your mod: {c.can.rel}",
                 "new": "New, not saved yet. Save puts it in your mod."}[c.can.origin]
        self.head_where.setText(where)
        cards = QWidget()
        lay = QVBoxLayout(cards)
        lay.addWidget(self._basics_card())
        lay.addWidget(self._stats_card())
        lay.addWidget(self._attacks_card())
        lay.addWidget(self._behaviour_card())
        lay.addWidget(self._drops_card())
        lay.addWidget(self._sounds_card())
        lay.addWidget(self._model_card())
        lay.addStretch(1)
        old = self.cards_area.takeWidget()
        if old is not None:
            old.deleteLater()
        self.cards_area.setWidget(cards)
        self.refresh()

    def refresh(self):
        c = self.creature
        esc = lambda s: s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        probs = c.problems()
        self.problems.setText("<br>".join("&bull; " + esc(p) for p in probs) if probs
                              else "<span style='color:palette(dark)'>None found.</span>")
        self.refresh_reach()
        self._title()

    def _start_spawns(self):
        self.spawns = None
        t = SpawnThread(self.vanilla, self.mod)
        t.done.connect(self._spawns_ready)
        t.finished.connect(lambda t=t: self._threads.discard(t))
        self._threads.add(t)
        self._spawn_thread = t
        t.start()

    def _spawns_ready(self, index):
        if self.sender() is not self._spawn_thread:
            return
        self.spawns = index
        self.refresh_reach()

    def wait_for_spawns(self, ms: int = 30000):
        if self.spawns is None and self._spawn_thread is not None:
            self._spawn_thread.wait(ms)
            QApplication.processEvents()

    def refresh_reach(self):
        c = self.creature
        if c is None or not hasattr(self, "reach_label"):
            return
        if self.spawns is None:
            self.reach_label.setText("<i>Looking through the maps...</i>")
            return
        if isinstance(self.spawns, Exception):
            self.reach_label.setText(f"<i>Could not look: {self.spawns}</i>")
            return
        ref = c.can.ref
        esc = lambda s: s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        lines = reach.summary(self.spawns.where(ref))
        stem = c.stem
        base = re.sub(r" (Tough|Super)$", "", stem)
        tiers = [t for t in (base, base + " Tough", base + " Super") if t != stem and
                 self.lib.exists(c.can.rel.rsplit("/", 1)[0] + "/" + t + ".can")]
        if tiers:
            lines.append("Other versions: " + ", ".join(tiers) + ". Each is a creature of its "
                         "own, chosen for a different party strength.")
        self.reach_label.setText("<br>".join("&bull; " + esc(s) for s in lines))

    # -- cards ------------------------------------------------------------------------

    def _basics_card(self) -> QGroupBox:
        c = self.creature
        box = QGroupBox("Basics")
        form = QFormLayout(box)

        def set_name(t):
            self.edit("Change name", lambda: c.set_name(t))
            self.head_name.setText(c.name)
        form.addRow("Name", commit_edit(c.name, set_name))
        form.addRow("", note("The name the combat log uses."))
        form.addRow("Level", commit_edit(c.level, lambda t: self.edit(
            "Change level", lambda: c.set_level(t)), width=80))
        form.addRow("Kind", QLabel(", ".join(c.categories) or "(none)"))
        form.addRow("Fights", note(c.targets_words()))
        if c.experience:
            form.addRow("Experience", commit_edit(c.experience, lambda t: self.edit(
                "Change experience", lambda: c.set_experience(t)), width=80))
            form.addRow("", note("What a kill pays. Its death action names a number too, but the game "
                                 "pays this one."))
        else:
            form.addRow("Experience", QLabel("none"))
            form.addRow("", note("This creature has no experience value of its own, so a kill pays "
                                 "nothing."))
        return box

    def _stats_card(self) -> QGroupBox:
        c = self.creature
        box = QGroupBox("Stats")
        grid = QGridLayout(box)
        grid.setColumnStretch(1, 1)
        row = 0
        if c.race is None:
            grid.addWidget(note(f"Its race ({c.race_ref}) is missing, so its stats can't be "
                                "edited."), 0, 0, 1, 3)
            return box
        others = [u for u in c.race_users(self.races) if u.lower() != c.can.rel.lower()]
        if others and c.race.origin != "new":
            names = ", ".join(u.rsplit("/", 1)[-1][:-4] for u in others[:6])
            grid.addWidget(note(f"Shared with: {names}. Changing these changes them too."),
                           row, 0, 1, 2)
            own = QPushButton("Give it its own stats")
            own.clicked.connect(lambda: self.edit("Give it its own stats", c.fork_race,
                                                  rebuild=True))
            grid.addWidget(own, row, 2)
            row += 1
        first = ["Derived Character Attributes/(HP) Hit Points",
                 "Derived Character Attributes/(AC) Armor Class"]
        presets = sorted(c.presets(), key=lambda p: (p.target not in first,
                                                     first.index(p.target) if p.target in first else 0,
                                                     p.label.lower()))
        for p in presets + c.skills():
            grid.addWidget(QLabel(p.label), row, 0)
            grid.addWidget(commit_edit(p.value, lambda t, tg=p.target: self.stat_edit(
                f"Change {icore.readable(tg)}", lambda: c.set_preset(tg, t)), width=80), row, 1)
            if p.target not in first:
                rm = QPushButton("Remove")
                rm.clicked.connect(lambda _c=False, tg=p.target: self.stat_edit(
                    f"Remove {icore.readable(tg)}", lambda: c.remove_preset(tg)))
                grid.addWidget(rm, row, 2)
            row += 1
        add = QPushButton("Add a resistance, stat or skill...")
        add.clicked.connect(self.add_stat)
        grid.addWidget(add, row, 0, 1, 2)
        row += 1
        grid.addWidget(note("Resistances are percentages; a minus number is a weakness."),
                       row, 0, 1, 3)
        row += 1
        grid.addWidget(QLabel("<b>Attributes</b>"), row, 0)
        row += 1
        for target, value in c.attributes():
            grid.addWidget(QLabel(icore.readable(target)), row, 0)
            grid.addWidget(commit_edit(value, lambda t, tg=target: self.stat_edit(
                f"Change {icore.readable(tg)}", lambda: c.set_attribute(tg, t)), width=80), row, 1)
            row += 1
        return box

    def _attacks_card(self) -> QGroupBox:
        c = self.creature
        box = QGroupBox("Attacks")
        lay = QVBoxLayout(box)
        weapons = c.weapons()
        if not weapons:
            lay.addWidget(note("It carries no weapon of its own."))
        for wp in weapons:
            title = "Ranged attack" if wp.ranged else "Melee attack"
            lay.addWidget(QLabel(f"<b>{title}</b>" + (f": {wp.name}" if wp.name !=
                                                      "natural weapon" else "")))
            grid = QGridLayout()
            grid.setColumnStretch(5, 1)
            row = 0
            for line in icore.damage_lines(wp):
                if line.kind == "over time":
                    grid.addWidget(QLabel(f"{line.damage_type} damage over time"), row, 0, 1, 5)
                    row += 1
                    continue
                types = NoScrollComboBox()
                types.addItems(icore.DAMAGE_TYPES)
                types.setCurrentText(line.damage_type)
                types.currentTextChanged.connect(lambda t, ln=line: self.edit(
                    "Change damage type", lambda: icore.set_damage_type(ln, t)))
                grid.addWidget(types, row, 0)
                if line.editable:
                    lo, hi = icore.damage_range(line)
                    st = {"lo": lo, "hi": hi}

                    def commit(which, text, ln=line, st=st):
                        st[which] = text
                        self.edit("Change damage", lambda: icore.set_damage_range(
                            ln, st["lo"], st["hi"]), rebuild=ln.kind == "fixed")
                    grid.addWidget(commit_edit(lo, lambda t, f=commit: f("lo", t), width=60), row, 1)
                    grid.addWidget(QLabel("to"), row, 2)
                    grid.addWidget(commit_edit(hi, lambda t, f=commit: f("hi", t), width=60), row, 3)
                else:
                    grid.addWidget(note("a formula this editor leaves as it is"), row, 1, 1, 4)
                row += 1
            reach = wp.reach
            if reach is not None and reach.get("Max Attack Range") is not None:
                grid.addWidget(QLabel("Reach"), row, 0)
                grid.addWidget(commit_edit(reach.get("Max Attack Range"), lambda t, r=reach: self.edit(
                    "Change reach", lambda: r.set("Max Attack Range",
                                                  icore.parse_number(t, "Reach"))), width=60), row, 1)
                grid.addWidget(note("How far its attack reaches. The AI also decides how close "
                                    "it gets (Behaviour card)."), row, 2, 1, 4)
                row += 1
            lay.addLayout(grid)
            for ammo in wp.ammunition:
                lay.addWidget(note(f"Its shots are {icore.readable(ammo)}: the damage of a "
                                   "shot belongs to that item. Change it in the item editor "
                                   "(\"Also show creature weapons\")."))
            hits = icore.on_hits(wp)
            for h in hits:
                v = icore.on_hit_values(h)
                text = (icore.on_hit_sentence(h) or h.summary) if h.kind != "other" else h.summary
                r = QHBoxLayout()
                r.addWidget(note(text), 1)
                rm = QPushButton("Remove")
                rm.clicked.connect(lambda _c=False, wv=wp, b=h.behaviour: self.edit(
                    "Remove strike effect", lambda: icore.remove_behaviour(wv, b), rebuild=True))
                r.addWidget(rm)
                lay.addLayout(r)
            add = QPushButton("Add a strike effect...")
            add.clicked.connect(lambda _c=False, wv=wp: self.add_strike(wv))
            lay.addWidget(add)
        if weapons:
            lay.addWidget(note("Strike effects (a chance to deal extra damage on a hit, at "
                               "once or over time) work on items; on a creature's own attack "
                               "they haven't been checked in the game yet."))
        return box

    def _behaviour_card(self) -> QGroupBox:
        box = QGroupBox("Behaviour")
        lay = QVBoxLayout(box)
        self.combat = CombatHost(self, self.creature)
        self.combat.panel.load(self.combat.doc)
        # the can editor's jump-to-raw-tree buttons have no tree to jump to here
        for b in self.combat.panel.findChildren(QPushButton):
            if b.text().startswith("Show in Can tree") or b.text() == "Show":
                b.hide()
        lay.addWidget(self.combat.panel)
        return box

    def _drops_card(self) -> QGroupBox:
        c = self.creature
        box = QGroupBox("Drops")
        lay = QVBoxLayout(box)
        drops = c.drops()
        comments = {d.ref: d.comment for d in self.drop_choices}
        if not drops:
            lay.addWidget(note("No drop recipes."))
        for d in drops:
            r = QHBoxLayout()
            lab = QLabel(d.label)
            lab.setToolTip(comments.get(d.ref, d.ref))
            r.addWidget(lab, 1)
            ch = QPushButton("Change...")
            ch.clicked.connect(lambda _c=False, d=d: self.pick_drop(d))
            rm = QPushButton("Remove")
            rm.clicked.connect(lambda _c=False, d=d: self.edit(
                "Remove drop", lambda: c.remove_drop(d), rebuild=True))
            r.addWidget(ch)
            r.addWidget(rm)
            lay.addLayout(r)
            if comments.get(d.ref):
                lay.addWidget(note(comments[d.ref]))
        gens = c.item_generators()
        if gens:
            lay.addWidget(note("It also drops, from its own death action: "
                               + ", ".join(dict.fromkeys(gens)) + "."))
        if c._drop_array() is not None:
            add = QPushButton("Add a drop...")
            add.clicked.connect(lambda: self.pick_drop(None))
            lay.addWidget(add)
        else:
            lay.addWidget(note("Its death action has no place for drops, so the editor "
                               "doesn't add any."))
        lay.addWidget(note("Drops happen only when the player kills it. Each drop is one of "
                           "the game's shared recipes, such as a gold pile at 1 in 2."))
        return box

    def _sounds_card(self) -> QGroupBox:
        c = self.creature
        box = QGroupBox("Sounds")
        grid = QGridLayout(box)
        grid.setColumnStretch(1, 1)
        sounds = c.sounds()
        if not sounds:
            grid.addWidget(note("No sounds of its own."), 0, 0, 1, 4)
        for row, s in enumerate(sounds):
            grid.addWidget(QLabel(s.when), row, 0)
            grid.addWidget(QLabel(s.file.rsplit("/", 1)[-1]), row, 1)
            play = QPushButton("Play")
            play.clicked.connect(lambda _c=False, f=s.file: self.play_sound(f))
            ch = QPushButton("Change...")
            ch.clicked.connect(lambda _c=False, s=s: self.pick_sound(s))
            imp = QPushButton("Import...")
            imp.setToolTip("Use a sound of your own: an Ogg Vorbis file, copied into your mod.")
            imp.clicked.connect(lambda _c=False, s=s: self.import_sound(s))
            grid.addWidget(play, row, 2)
            grid.addWidget(ch, row, 3)
            grid.addWidget(imp, row, 4)
        row = len(sounds) or 1
        msounds = modelsound.model_sounds(self.lib, c.model) if c.model else []
        if not msounds:
            return box
        owned = modelsound.owns_model(self.lib, c.model)
        grid.addWidget(QLabel(f"<b>From its model</b> ({c.model.rsplit('/', 1)[-1]})"), row, 0, 1, 5)
        row += 1
        if not owned:
            grid.addWidget(note("Its model plays these from its animations. They are shared by every creature on "
                                "this model, so give it its own animations to change them."), row, 0, 1, 4)
            own = QPushButton("Give it its own animations...")
            own.clicked.connect(self.own_model_sounds)
            grid.addWidget(own, row, 4)
            row += 1
        for s in msounds:
            grid.addWidget(QLabel(s.words()), row, 0)
            grid.addWidget(QLabel(s.file.rsplit("/", 1)[-1]), row, 1)
            play = QPushButton("Play")
            play.clicked.connect(lambda _c=False, f=s.file: self.play_sound(f))
            grid.addWidget(play, row, 2)
            if owned:
                ch = QPushButton("Change...")
                ch.clicked.connect(lambda _c=False, s=s: self.change_model_sound(s))
                imp = QPushButton("Import...")
                imp.clicked.connect(lambda _c=False, s=s: self.change_model_sound(s, imported=True))
                grid.addWidget(ch, row, 3)
                grid.addWidget(imp, row, 4)
            row += 1
        return box

    def _model_card(self) -> QGroupBox:
        c = self.creature
        box = QGroupBox("Model")
        lay = QVBoxLayout(box)
        info = core.model_info(self.lib, c.model)
        n = self.model_users.get(c.model.lower(), 0)
        lay.addWidget(QLabel(f"<b>{c.model.split('/', 1)[-1]}</b>"
                             + (f"  (used by {n} creature{'s' * (n != 1)})" if n else "")))
        if info.clips:
            clips = QLabel("Animations: " + ", ".join(
                f"<a href='{x}'>{x}</a>" for x in info.clip_names))
            clips.setWordWrap(True)
            clips.linkActivated.connect(self.preview.play)
            lay.addWidget(clips)
        used = c.sequences_used()
        if used:
            lay.addWidget(note("This creature uses: " + ", ".join(used) + ". Another model must "
                               "have all of them."))
        for anim, k, n_opts in c.after_attack():
            row = QHBoxLayout()
            row.addWidget(QLabel(f"After attacks: <a href='{anim}'>{anim}</a>, {k} in {n_opts}"))
            row.itemAt(0).widget().linkActivated.connect(self.preview.play)
            row.addStretch(1)
            rm = QPushButton("Stop")
            rm.setToolTip(f"Stop playing {anim} after attacks.")
            rm.clicked.connect(lambda _=False, a=anim: self.edit(f"Stop {a}",
                                                                 lambda: self.creature.stop_after_attack(a), True))
            row.addWidget(rm)
            lay.addLayout(row)
        sight = c.on_sight()
        if sight:
            row = QHBoxLayout()
            row.addWidget(QLabel(f"When it first sees someone: <a href='{sight}'>{sight}</a>"))
            row.itemAt(0).widget().linkActivated.connect(self.preview.play)
            row.addStretch(1)
            rm = QPushButton("Stop")
            rm.setToolTip(f"Stop playing {sight} when it first sees someone.")
            rm.clicked.connect(lambda: self.edit("Stop on sight", lambda: self.creature.stop_on_sight(), True))
            row.addWidget(rm)
            lay.addLayout(row)
        unplayed = c.unplayed_animations()
        if unplayed:
            lay.addWidget(note("Nothing plays: " + ", ".join(unplayed) + ". Play one after attacks to use it."))
        after = QPushButton("Play one after attacks...")
        choices = c.after_attack_choices()
        after.setEnabled(choices is not None and bool(info.clips))
        after.setToolTip("Now and then after an attack, it plays an animation: a howl, a roar, a taunt."
                         if choices is not None else
                         "What it does after attacks isn't a random choice, so nothing can be added to it.")
        after.clicked.connect(self.play_after_attack)
        lay.addWidget(after)
        seen = QPushButton("Play one when it first sees someone...")
        seen.setEnabled(bool(info.clips) and c._attack_ai() is not None)
        seen.setToolTip("A roar or a howl as it notices each new enemy, before it fights.")
        seen.clicked.connect(self.play_on_sight)
        lay.addWidget(seen)
        if info.scaling:
            lay.addWidget(note(f"Size: {info.scaling}. The size belongs to the model, so it "
                               "can't be changed for one creature."))
        change = QPushButton("Change the model...")
        change.clicked.connect(self.change_model)
        lay.addWidget(change)
        blend = QPushButton("Make a Blender kit...")
        blend.setToolTip("A Blender file for animating a model to build on this one: every animation named and "
                         "timed, with a marker where each strike lands.")
        blend.clicked.connect(self.blender_kit)
        lay.addWidget(blend)
        strike = QPushButton("Strike timing...")
        own = core.owns_clips(self.lib, info)
        strike.setEnabled(own)
        strike.setToolTip("When each blow of this model's own animations lands." if own else
                          "This model moves with another's animations, shared by every creature on them. Give it "
                          "its own animations first (on the Sounds card).")
        strike.clicked.connect(lambda: self.strike_timing(info))
        lay.addWidget(strike)
        add = QPushButton("Add an animation...")
        owned = modelsound.owns_model(self.lib, c.model)
        add.setEnabled(owned)
        add.setToolTip("A new animation from a Blender kit, such as a second attack." if owned else
                       "Its animations are shared by every creature on this model. Give it its own animations first "
                       "(on the Sounds card).")
        add.clicked.connect(self.add_animation)
        lay.addWidget(add)
        return box

    # -- actions ------------------------------------------------------------------------

    def add_stat(self):
        dlg = StatPicker(self, self.stat_choices)
        dlg.setWindowTitle("Add a resistance, stat or skill")
        dlg.percent.hide()
        if dlg.exec() != QDialog.Accepted or not dlg.chosen():
            return
        target, amount = dlg.chosen(), dlg.amount.text()
        self.stat_edit(f"Add {icore.readable(target)}",
                       lambda: self.creature.set_preset(target, amount))

    def add_strike(self, wp):
        dlg = DamageDialog(self, extra=False)
        if dlg.exec() != QDialog.Accepted:
            return
        duration = dlg.duration.text() if dlg.over_time.isChecked() else None
        self.edit("Add strike effect", lambda: icore.add_on_hit(
            wp, dlg.chance.text(), dlg.type_box.currentText(), dlg.lo.text(), dlg.hi.text(),
            duration), rebuild=True)

    def pick_drop(self, drop):
        rows = [(d.ref, d.label, d.comment) for d in self.drop_choices]
        dlg = ListPicker(self, "Change the drop" if drop else "Add a drop", rows,
                         "Each is one of the game's own drop recipes; the line under it is "
                         "what its author wrote it does.")
        if dlg.exec() != QDialog.Accepted or not dlg.chosen():
            return
        ref = dlg.chosen()
        c = self.creature
        if drop is None:
            self.edit("Add drop", lambda: c.add_drop(ref), rebuild=True)
        else:
            self.edit("Change drop", lambda: c.set_drop(drop, ref), rebuild=True)

    def pick_sound(self, sound):
        f = self._pick_sound_file(sound.when)
        if f:
            self.edit("Change sound", lambda: self.creature.set_sound(sound, f), rebuild=True)

    def _import_sound_file(self, title: str):
        """Ask for an Ogg Vorbis file and copy it into the mod (Sounds/Imported/<mod id>/). Returns (Sound= value, a
        description of the file), or None."""
        if not self._need_mod():
            return None
        f, _ = QFileDialog.getOpenFileName(self, f"Import a sound: {title}", "",
                                           "Ogg Vorbis sounds (*.ogg);;All files (*)")
        if not f:
            return None
        try:
            info = sound_import.read_ogg(Path(f).read_bytes())
        except (sound_import.SoundError, OSError) as e:
            QMessageBox.warning(self, APP, str(e))
            return None
        warn = sound_import.warnings(info)
        if warn and QMessageBox.question(self, APP, "\n\n".join(warn) + "\n\nImport it anyway?") != QMessageBox.Yes:
            return None
        replace = self.lib.exists("Sounds/" + sound_import.sound_ref(self.mod, Path(f).stem))
        if replace and QMessageBox.question(self, APP, f"Your mod already has a sound called {Path(f).stem}. "
                                            "Replace it with this file?") != QMessageBox.Yes:
            return None
        try:
            ref = sound_import.import_sound(self.lib, self.mod, Path(f), replace=replace)
        except sound_import.SoundError as e:
            QMessageBox.warning(self, APP, str(e))
            return None
        self.lib.add_mod_file("Sounds/" + ref)
        if hasattr(self, "_sound_rows"):
            del self._sound_rows                 # the picker lists it from now on
        return ref, f"{Path(f).name} ({info.words()})"

    def import_sound(self, sound):
        """Copy an Ogg Vorbis file into the mod and make this sound play it."""
        got = self._import_sound_file(sound.when)
        if got is None:
            return
        ref, what = got
        if self.edit("Import sound", lambda: self.creature.set_sound(sound, ref), rebuild=True):
            self.statusBar().showMessage(f"{what} is in your mod as {ref}. Save the creature to keep the change.",
                                         15000)
            self.play_sound(ref)

    # -- the model's own sounds (enemyedit_modelsound.py) ---------------------------

    def _pick_sound_file(self, title: str):
        if not hasattr(self, "_sound_rows"):
            self._sound_rows = [(f, f, "") for f in core.sound_choices(self.lib)]
        dlg = ListPicker(self, f"Sound: {title}", self._sound_rows, "Picking a sound plays it.",
                         on_pick=self.play_sound)
        return dlg.chosen() if dlg.exec() == QDialog.Accepted and dlg.chosen() else None

    def change_model_sound(self, snd, imported: bool = False):
        """Point one of the model's sounds at another file. Written straight into the mod, like Strike timing."""
        if imported:
            got = self._import_sound_file(snd.words())
            f = got[0] if got else None
        else:
            f = self._pick_sound_file(snd.words())
        if not f:
            return
        try:
            out = modelsound.set_model_sound(self.lib, self.mod, snd, f, self.creature.model)
        except icore.ItemError as e:
            QMessageBox.warning(self, APP, str(e))
            return
        self.statusBar().showMessage(f"{snd.words()} now plays {f.rsplit('/', 1)[-1]}. Written into your mod "
                                     f"({out.name}); undo doesn't reach it.", 15000)
        self.play_sound(f)
        self.rebuild()

    def own_model_sounds(self):
        """Give the creature's model its own copy of its animations and manifest, so its sounds can change."""
        c = self.creature
        if not self._need_mod():
            return
        mine = self.lib.where(modelsound.manifest_rel(c.model)) == "mod" and \
            not self.lib.in_vanilla(modelsound.manifest_rel(c.model))
        name = c.model.rsplit("/", 1)[-1] if mine else c.stem
        if not mine:
            name, ok = QInputDialog.getText(
                self, APP, f"{c.model.rsplit('/', 1)[-1]} is shared by every creature that wears it. This makes "
                "a copy of the model with its own animations, for this creature to wear. Name the copy:", text=name)
            if not ok or not name.strip():
                return
        try:
            written, ref = modelsound.own_animations(self.lib, self.mod, c.model, name)
        except icore.ItemError as e:
            QMessageBox.warning(self, APP, str(e))
            return
        if ref.lower() != c.model.lower():
            self.models.append(ref)
            self.edit("Give it its own animations", lambda: c.set_model(ref), rebuild=True)
            self.statusBar().showMessage(f"It wears {ref.rsplit('/', 1)[-1]} now, with its own animations "
                                         f"({len(written)} files in your mod). Save the creature to keep that.", 15000)
        else:
            self.rebuild()
            self.statusBar().showMessage(f"{ref.rsplit('/', 1)[-1]} has its own animations now ({len(written)} "
                                         "files in your mod).", 15000)

    def play_sound(self, file: str):
        rel = "Sounds/" + file
        if not self.lib.exists(rel):
            self.statusBar().showMessage(f"There is no sound file {file}.", 6000)
            return
        if not hasattr(self, "_player"):
            self._player = QMediaPlayer(self)
            self._audio = QAudioOutput(self)
            self._player.setAudioOutput(self._audio)
            self._sound_dir = tempfile.TemporaryDirectory()
        path = Path(self._sound_dir.name) / (str(abs(hash(rel))) + Path(rel).suffix)
        path.write_bytes(self.lib.read(rel))
        self._player.stop()
        self._player.setSource(QUrl.fromLocalFile(str(path)))
        self._player.play()

    def change_model(self):
        c = self.creature
        dlg = ModelPicker(self, c, self.models, self.model_users, self.preview)
        ok = dlg.exec() == QDialog.Accepted and dlg.chosen()
        if ok and dlg.chosen().lower() != c.model.lower():
            if self.edit("Change model", lambda: c.set_model(dlg.chosen()), rebuild=True):
                self.preview.show_model(c.model)
                return
        self.preview.show_model(c.model)

    def spawn_in_game(self):
        c = self.creature
        if c is None:
            return
        if c.dirty and not self.save():
            return
        if not self._need_mod():
            return
        c = self.creature
        try:
            testmenu.add_creature(self.lib, self.mod, c.can.rel, c.name)
        except icore.ItemError as e:
            QMessageBox.warning(self, APP, str(e))
            return
        self.set_mod(self.mod)
        QMessageBox.information(
            self, APP,
            f"Added \"Summon: {c.name}\" to the test menu in your mod.\n\n"
            "1. Press \"Install my mod in the game\" at the top.\n"
            f"2. In the game, talk to {testmenu.WHERE}.\n"
            f"3. Choose \"{testmenu.HOOK_TEXT}\", then \"Summon: {c.name}\". It appears "
            "beside you, ready to fight.\n\nIt works on a save you already have. Summoning "
            "from a conversation hasn't been checked in the game yet, so tell us if nothing "
            "appears.\n\nThe test menu stays in your mod until you take it out with the Test "
            "menu button at the top.")

    def install_into_game(self):
        if not self._need_mod():
            return
        if self.creature is not None and self.creature.dirty:
            r = QMessageBox.question(self, APP, f"Save your changes to {self.creature.name} "
                                     "first, so they are installed too?",
                                     QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel)
            if r == QMessageBox.Cancel or (r == QMessageBox.Save and not self.save()):
                return
        if not setup.is_game_dir(self.game):
            QMessageBox.warning(self, APP, f"Cannot find the game at {self.game}.")
            return
        if setup.game_running():
            QMessageBox.warning(self, APP, "Lionheart is running. Close the game first: it "
                                "locks the file the mod is installed into.")
            return
        if QMessageBox.question(
                self, APP, f"Install {self.mod.name} into the game at {self.game}?\n\nThis "
                "rebuilds the game's data.dat with your mod in it, which can take a minute.",
                QMessageBox.Yes | QMessageBox.Cancel) != QMessageBox.Yes:
            return
        self.setEnabled(False)
        self.statusBar().showMessage("Installing your mod into the game...")
        QApplication.setOverrideCursor(Qt.WaitCursor)
        t = itemedit.InstallThread(self.mod, self.game)
        self._install_thread = t
        self._threads.add(t)
        t.finished.connect(lambda t=t: self._threads.discard(t))
        t.done.connect(self._install_done)
        t.start()

    def _install_done(self, ok: bool, text: str):
        QApplication.restoreOverrideCursor()
        self.setEnabled(True)
        tail = "\n".join(text.splitlines()[-12:])
        if ok:
            self.statusBar().showMessage("Installed. Start the game to try it.", 15000)
            QMessageBox.information(self, APP, "Installed. Start Lionheart to try it.\n\n" + tail)
        else:
            self.statusBar().showMessage("Not installed.", 15000)
            QMessageBox.warning(self, APP, "Your mod was not installed:\n\n" + tail)

    def strike_timing(self, info):
        dlg = StrikeDialog(self, self.lib, self.mod, info, self.preview.play)
        if dlg.exec() == QDialog.Accepted and dlg.written:
            n = len(dlg.written)
            self.statusBar().showMessage(f"Timing saved into your mod ({n} animation file{'s' * (n != 1)}). "
                                         "Install your mod to try it.", 15000)

    def play_after_attack(self):
        c = self.creature
        if c is None:
            return
        info = core.model_info(self.lib, c.model)
        unplayed = c.unplayed_animations()
        names = unplayed + [x for x in info.clip_names if x not in unplayed]
        choices = c.after_attack_choices() or 0
        dlg = QDialog(self)
        dlg.setWindowTitle("Play one after attacks")
        lay = QVBoxLayout(dlg)
        form = QFormLayout()
        anim = QComboBox()
        anim.addItems(names)
        form.addRow("Animation", anim)
        often = QSpinBox()
        often.setRange(1, 20)
        often.setValue(4)
        often.setPrefix("1 in ")
        if choices:
            often.setEnabled(False)
            often.setValue(choices + 1)
        form.addRow("How often", often)
        lay.addLayout(form)
        lay.addWidget(note(f"It already makes one of {choices} choices after each attack (mostly picking its next "
                           f"attack), so this becomes one more: 1 in {choices + 1}." if choices else
                           "After that many attacks on average it stops, plays it, and fights on. The others do "
                           "nothing, so its attacks don't change."))
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(dlg.accept)
        buttons.rejected.connect(dlg.reject)
        lay.addWidget(buttons)
        anim.currentTextChanged.connect(self.preview.play)
        if dlg.exec() == QDialog.Accepted:
            a, n = anim.currentText(), often.value()
            self.edit(f"Play {a} after attacks", lambda: self.creature.play_after_attack(a, n), True)

    def play_on_sight(self):
        c = self.creature
        if c is None:
            return
        info = core.model_info(self.lib, c.model)
        unplayed = c.unplayed_animations()
        names = unplayed + [x for x in info.clip_names if x not in unplayed]
        if not names:
            return
        anim, ok = QInputDialog.getItem(self, "Play one when it first sees someone",
                                        "Each time it notices someone new, it plays this, then fights.\n"
                                        "Animation:", names, 0, False)
        if ok and anim:
            self.edit(f"Play {anim} on sight", lambda: self.creature.play_on_sight(anim), True)

    def add_animation(self):
        c = self.creature
        if c is None or not self._need_mod():
            return
        dlg = AddAnimationDialog(self, self.lib, self.mod, c.model)
        if dlg.exec() == QDialog.Accepted and dlg.written:
            self.rebuild()
            self.statusBar().showMessage(f"{dlg.name.text().strip()} is in your mod ({len(dlg.written)} files). "
                                         "Install your mod to try it.", 15000)

    def blender_kit(self):
        c = self.creature
        if c is None:
            return
        KitDialog(self, self.vanilla, self.mod, c.model, self.settings).exec()

    def import_model(self):
        if not self._confirm_discard() or not self._need_mod():
            return
        dlg = ImportWizard(self, self.vanilla, self.mod, self.entries)
        accepted = dlg.exec() == QDialog.Accepted
        if dlg.new_ref is None:
            return
        self.set_mod(self.mod)                   # the new model joins the list
        if not accepted or not dlg.base_rel:
            self.statusBar().showMessage(f"{dlg.new_ref.rsplit('/', 1)[-1]} is in your mod. Change the model "
                                         "on a creature to use it.", 15000)
            return
        base = core.Creature.from_library(self.lib, dlg.base_rel)
        nd = NewEnemyDialog(self, base)
        nd.name.setText(dlg.new_ref.rsplit("/", 1)[-1])
        if nd.exec() != QDialog.Accepted:
            return
        try:
            new = base.clone(nd.file.text(), nd.name.text())
            new.set_model(dlg.new_ref)
        except icore.ItemError as e:
            QMessageBox.warning(self, APP, str(e))
            return
        self.set_creature(new)

    def make_new(self):
        if self.creature is None or not self._confirm_discard():
            return
        dlg = NewEnemyDialog(self, self.creature)
        if dlg.exec() != QDialog.Accepted:
            return
        try:
            new = self.creature.clone(dlg.file.text(), dlg.name.text())
        except icore.ItemError as e:
            QMessageBox.warning(self, APP, str(e))
            return
        self.set_creature(new)

    def _need_mod(self) -> bool:
        if self.mod is not None:
            return True
        r = QMessageBox.question(self, APP, "You have not picked a mod yet. Make a new mod now? "
                                 "(No lets you pick an existing one.)",
                                 QMessageBox.Yes | QMessageBox.No | QMessageBox.Cancel)
        if r == QMessageBox.Yes:
            self.new_mod()
        elif r == QMessageBox.No:
            self.choose_mod()
        return self.mod is not None

    def save(self) -> bool:
        c = self.creature
        if c is None or not c.dirty:
            return True
        if not self._need_mod():
            return False
        probs = c.problems()
        if probs and QMessageBox.warning(
                self, APP, "There are problems:\n\n" + "\n".join("- " + p for p in probs)
                + "\n\nSave anyway?", QMessageBox.Save | QMessageBox.Cancel) != QMessageBox.Save:
            return False
        if c.can.origin == "vanilla" and c.can.dirty:
            if QMessageBox.question(
                    self, APP, f"This puts your version of {c.name} in your mod. With the mod "
                    "installed, every one of them in the game changes.\n\n" + core.REACH_NOTE,
                    QMessageBox.Save | QMessageBox.Cancel) != QMessageBox.Save:
                return False
        try:
            written = c.save_into_mod(self.mod)
        except (icore.ItemError, OSError, ValueError) as e:
            QMessageBox.critical(self, APP, f"Not saved: {e}")
            return False
        self.undo.setClean()
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            found = engine_check(self.mod, self.vanilla)
        except Exception as e:
            found = [f"The checker itself failed: {e}"]
        finally:
            QApplication.restoreOverrideCursor()
        if found:
            QMessageBox.warning(self, APP, "Saved, but the engine checks found problems in your "
                                "mod:\n\n" + "\n".join("- " + m for m in found[:15]))
        self.statusBar().showMessage(
            f"Saved {len(written)} file(s). Engine checks "
            + (f"found {len(found)} problem(s)." if found else "passed."), 10000)
        rel = c.can.rel
        self.creature = None
        self.set_mod(self.mod)
        self.open_rel(rel, force=True)
        return True

    def closeEvent(self, event):
        if not self._confirm_discard():
            event.ignore()
            return
        self.preview.wait_threads()
        for t in list(self._threads):
            t.wait()
        if self.server:
            self.server.close()
        event.accept()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--mod", type=Path, help="your mod folder")
    ap.add_argument("--game", type=Path, help="the Lionheart folder")
    ap.add_argument("--vanilla", type=Path, help="data.dat.vanilla.bak, if not in the game folder")
    ap.add_argument("--open", help="a creature to open, by its file path")
    args = ap.parse_args(argv)
    app = QApplication(sys.argv[:1])
    app.setApplicationName(APP)
    itemedit.install_error_box(APP)
    settings = QSettings(ORG, "itemedit")       # the game folder is shared with the item editor
    if args.vanilla:
        if not args.vanilla.is_file():
            QMessageBox.critical(None, APP, f"There is no file at {args.vanilla}.")
            return 1
        vanilla, game = args.vanilla, args.game or args.vanilla.parent
    else:
        game = itemedit.find_game(settings, args.game, APP)
        if game is None:
            return 1
        vanilla = itemedit.original_files(game, APP)
        if vanilla is None:
            return 1
    settings.setValue("game", str(game))
    win = EnemyWindow(vanilla, args.mod, game)
    if args.open:
        win.open_rel(args.open)
    win.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
