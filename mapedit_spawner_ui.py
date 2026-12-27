"""The map editor's spawner dialog: which creatures a spawner makes, how many, and for which party strengths.

The model is mapedit_spawners.Spawner. A spawner has one or more tiers; the game uses a tier for parties up to its
strength, so a creature with Tough and Super versions gets a tier each, and a new creature with one version needs
one tier. The creature list is every creature can the game will find, the open map's mod's own first.
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView, QCompleter, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QHBoxLayout, QHeaderView,
    QLabel, QPushButton, QSpinBox, QTableWidget, QTableWidgetItem, QVBoxLayout, QFormLayout, QMessageBox,
)

import mapedit_spawners as ms

HELP = ("The game uses the first tier whose party strength is at or above the party's. A creature with Tough and "
        "Super versions gets a tier each (a shipped wasp spawner: 1 Wasp up to 2, 2-3 Wasp Tough up to 10, 3-4 "
        "Wasp Super up to 25). One tier up to 60, the highest the shipped maps use, meets every party. Where a tier "
        "has several creatures, each one made is chosen by weight.")


def creature_label(ref: str, mine: bool) -> str:
    name = ref[len("Monster Cans/"):] if ref.startswith("Monster Cans/") else ref
    return name + ("   (your mod)" if mine else "")


class CreatureBox(QComboBox):
    """A searchable creature picker; the current creature's ref is currentData(). A ref the list does not hold (a
    Character Template, or a can that is missing) is shown as it is, so nothing is lost by opening the dialog."""

    def __init__(self, creatures: dict[str, bool], ref: str = ""):
        super().__init__()
        self.setEditable(True)
        self.setInsertPolicy(QComboBox.NoInsert)
        for r, mine in creatures.items():
            self.addItem(creature_label(r, mine), r)
        if ref and self.findData(ref) < 0:
            self.addItem(ref, ref)
        comp = QCompleter([self.itemText(i) for i in range(self.count())], self)
        comp.setCaseSensitivity(Qt.CaseInsensitive)
        comp.setFilterMode(Qt.MatchContains)
        self.setCompleter(comp)
        self.setCurrentIndex(max(0, self.findData(ref)) if ref else 0)

    def ref(self) -> str:
        i = self.findText(self.currentText())
        return self.itemData(i) if i >= 0 else self.currentText().strip()


class SpawnerDialog(QDialog):
    def __init__(self, parent, spawner: ms.Spawner, creatures: dict[str, bool], title="Spawner"):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(720, 560)
        self.sp = ms.clone(spawner)
        self.creatures = creatures
        lay = QVBoxLayout(self)
        note = QLabel(HELP)
        note.setWordWrap(True)
        lay.addWidget(note)

        form = QFormLayout()
        self.radius = QSpinBox()
        self.radius.setRange(0, 5000)
        self.radius.setSuffix(" units")
        self.radius.setToolTip("Creatures appear anywhere within this distance of the spawner.")
        if self.sp.radius is None:
            self.radius.setEnabled(False)
            self.radius.setSpecialValueText("its own area (not an oval)")
            self.radius.setValue(0)
        else:
            self.radius.setValue(self.sp.radius)
        form.addRow("Spread", self.radius)
        lay.addLayout(form)

        lay.addWidget(QLabel("Tiers"))
        self.tiers = QTableWidget(0, 3)
        self.tiers.setHorizontalHeaderLabels(["Party strength up to", "At least", "At most"])
        self.tiers.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.tiers.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.tiers.setSelectionMode(QAbstractItemView.SingleSelection)
        self.tiers.verticalHeader().setVisible(False)
        self.tiers.currentCellChanged.connect(lambda r, *_: self._show_creatures(r))
        lay.addWidget(self.tiers, 1)
        row = QHBoxLayout()
        b = QPushButton("Add tier")
        b.clicked.connect(self.add_tier)
        row.addWidget(b)
        self.remove_tier_button = QPushButton("Remove tier")
        self.remove_tier_button.clicked.connect(self.remove_tier)
        row.addWidget(self.remove_tier_button)
        row.addStretch(1)
        lay.addLayout(row)

        self.creatures_label = QLabel("Creatures")
        lay.addWidget(self.creatures_label)
        self.things = QTableWidget(0, 2)
        self.things.setHorizontalHeaderLabels(["Creature", "Weight"])
        self.things.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.things.verticalHeader().setVisible(False)
        lay.addWidget(self.things, 1)
        row = QHBoxLayout()
        b = QPushButton("Add creature")
        b.clicked.connect(self.add_creature)
        row.addWidget(b)
        b = QPushButton("Remove creature")
        b.clicked.connect(self.remove_creature)
        row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)

        self._shown = -1
        self._fill_tiers()

    # -- tiers ---------------------------------------------------------------

    def _fill_tiers(self, select=0):
        self.tiers.blockSignals(True)
        self.tiers.setRowCount(len(self.sp.tiers))
        for r, t in enumerate(self.sp.tiers):
            strength = QDoubleSpinBox()
            strength.setRange(0, 1000)
            strength.setDecimals(1)
            strength.setValue(t.strength)
            lo, hi = QSpinBox(), QSpinBox()
            for w, v in ((lo, t.qmin), (hi, t.qmax)):
                w.setRange(0, 50)
                w.setValue(v)
            for c, w in enumerate((strength, lo, hi)):
                self.tiers.setCellWidget(r, c, w)
        self.tiers.blockSignals(False)
        self._shown = -1
        if self.sp.tiers:
            self.tiers.setCurrentCell(min(select, len(self.sp.tiers) - 1), 0)
            self._show_creatures(self.tiers.currentRow())
        else:
            self._show_creatures(-1)
        self.remove_tier_button.setEnabled(len(self.sp.tiers) > 1)

    def _read_tiers(self):
        for r, t in enumerate(self.sp.tiers):
            t.strength = self.tiers.cellWidget(r, 0).value()
            t.qmin = self.tiers.cellWidget(r, 1).value()
            t.qmax = self.tiers.cellWidget(r, 2).value()

    def add_tier(self):
        self._read_things()
        self._read_tiers()
        top = max((t.strength for t in self.sp.tiers), default=0)
        last = self.sp.tiers[-1].creatures if self.sp.tiers else []
        self.sp.tiers.append(ms.Tier(ms.TOP_STRENGTH if not self.sp.tiers else top + 10, 1, 1,
                                     [(r, w) for r, w in last]))
        self._fill_tiers(len(self.sp.tiers) - 1)

    def remove_tier(self):
        r = self.tiers.currentRow()
        if r < 0 or len(self.sp.tiers) < 2:
            return
        self._read_things()
        self._read_tiers()
        del self.sp.tiers[r]
        self._fill_tiers(max(0, r - 1))

    # -- creatures of the selected tier -----------------------------------------

    def _show_creatures(self, r):
        self._read_things()
        self._shown = r
        t = self.sp.tiers[r] if 0 <= r < len(self.sp.tiers) else None
        self.things.setRowCount(len(t.creatures) if t else 0)
        if t:
            self.creatures_label.setText(f"Creatures in the tier up to strength {t.strength:g}")
            for i, (ref, w) in enumerate(t.creatures):
                self._set_thing_row(i, ref, w)

    def _set_thing_row(self, i, ref, w):
        self.things.setCellWidget(i, 0, CreatureBox(self.creatures, ref))
        weight = QSpinBox()
        weight.setRange(0, 100)
        weight.setValue(w)
        self.things.setCellWidget(i, 1, weight)

    def _read_things(self):
        r = self._shown
        if not (0 <= r < len(self.sp.tiers)):
            return
        t = self.sp.tiers[r]
        new = []
        for i in range(self.things.rowCount()):
            box, weight = self.things.cellWidget(i, 0), self.things.cellWidget(i, 1)
            if box is not None:
                new.append((box.ref(), weight.value()))
        # creatures keep their own nodes while they stay in place, so an unchanged one is written back unchanged
        t.thing_src = t.thing_src[:len(new)]
        t.creatures = new

    def add_creature(self):
        r = self._shown
        if not (0 <= r < len(self.sp.tiers)):
            return
        i = self.things.rowCount()
        self.things.setRowCount(i + 1)
        self._set_thing_row(i, next(iter(self.creatures), ""), 1)

    def remove_creature(self):
        i = self.things.currentRow()
        if i < 0:
            i = self.things.rowCount() - 1
        if i < 0:
            return
        self._read_things()
        t = self.sp.tiers[self._shown]
        del t.creatures[i]
        if i < len(t.thing_src):
            del t.thing_src[i]
        self._show_creatures(self._shown)

    # -- result -------------------------------------------------------------

    def result_spawner(self) -> ms.Spawner:
        self._read_things()
        self._read_tiers()
        if self.sp.radius is not None:
            self.sp.radius = self.radius.value()
        return self.sp

    def accept(self):
        sp = self.result_spawner()
        unknown = [ref for t in sp.tiers for ref, _ in t.creatures if ref not in self.creatures
                   and not ref.lower().startswith("levels/")]
        probs = ms.problems(sp) + [f"{ref} is not a creature the game has; the map would crash loading it."
                                   for ref in unknown]
        if probs:
            hard = unknown or not sp.tiers or any(not t.creatures for t in sp.tiers)
            if hard:
                QMessageBox.warning(self, "Not yet", "\n\n".join(probs))
                return
            if QMessageBox.question(self, "Check", "\n\n".join(probs) + "\n\nKeep it anyway?") != QMessageBox.Yes:
                return
        super().accept()
