"""Tests for importing a sound (enemyedit_sound.py) and the enemy editor's Import... on the Sounds card.

    python -m unittest tests.test_enemyedit_sound -v

Needs the game's `data.dat.vanilla.bak` (a shipped Ogg Vorbis sound is the file imported); the window test also
needs PySide6. Writes only to temporary folders.
"""
from __future__ import annotations

import json
import os
import struct
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import enemyedit_sound as es  # noqa: E402
from canedit_core import default_vanilla_dat  # noqa: E402
from icontool import Library  # noqa: E402

DAT = default_vanilla_dat()
PAIN = "Sounds/Enemies/Animals/Wolf Pain.ogg"
WOLF = "Resources/Monster Cans/Animals/Wolf Gray.can"


def ogg_page(packet: bytes, htype: int = 2, gran: int = 0) -> bytes:
    """One Ogg page holding one packet (the reader does not check the CRC)."""
    segs = bytes([255] * (len(packet) // 255) + [len(packet) % 255])
    return b"OggS" + struct.pack("<BBqIIIB", 0, htype, gran, 1, 0, 0, len(segs)) + segs + packet


def vorbis_with(rate: int, seconds: float) -> bytes:
    """A shipped sound with its rate and length rewritten: what the reader sees of a file made at another rate."""
    with zipfile.ZipFile(DAT) as z:
        data = bytearray(z.read(PAIN))
    i = data.find(b"\x01vorbis")
    data[i + 12:i + 16] = struct.pack("<I", rate)
    k = data.rfind(b"OggS")
    data[k + 6:k + 14] = struct.pack("<q", int(seconds * rate))
    return bytes(data)


def new_mod(d: Path, mod_id="my-mod") -> Path:
    mod = d / "mod"
    (mod / "files").mkdir(parents=True)
    (mod / "mod.json").write_text(json.dumps({"id": mod_id, "files": []}, indent=2))
    return mod


@unittest.skipUnless(DAT.is_file(), "needs data.dat.vanilla.bak")
class SoundTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = Path(self.tmp.name)
        with zipfile.ZipFile(DAT) as z:
            self.pain = z.read(PAIN)
            self.wav = z.read("Sounds/!None.wav")

    def tearDown(self):
        self.tmp.cleanup()

    def test_reads_every_shipped_sound(self):
        """All 1,422 real shipped sounds read as Ogg Vorbis at the rates measured; the 14 WAVs are placeholders."""
        rates, wavs = {}, 0
        with zipfile.ZipFile(DAT) as z:
            for n in z.namelist():
                if n.startswith("Sounds/"):
                    try:
                        i = es.read_ogg(z.read(n))
                    except es.SoundError as e:
                        self.assertIn("WAV", str(e), n)
                        wavs += 1
                        continue
                    rates[(i.channels, i.rate)] = rates.get((i.channels, i.rate), 0) + 1
        self.assertEqual(rates, {(1, 44100): 1018, (2, 44100): 266, (1, 22050): 138})
        self.assertEqual(wavs, 14)

    def test_wolf_pain(self):
        i = es.read_ogg(self.pain)
        self.assertEqual((i.channels, i.rate), (1, 44100))
        self.assertTrue(0.1 < i.seconds < 5, i.seconds)
        self.assertEqual(es.warnings(i), [])

    def test_refusals_say_how_to_fix(self):
        cases = {
            "WAV": self.wav,
            "MP3": b"ID3\x03\x00" + bytes(100),
            "FLAC": b"fLaC" + bytes(100),
            "Opus": ogg_page(b"OpusHead\x01\x01" + bytes(20)),
            "isn't a sound file": b"hello",
            "isn't Vorbis": ogg_page(b"\x7fFLAC" + bytes(40)),
            "cut short": self.pain[:200],
        }
        for word, data in cases.items():
            with self.assertRaises(es.SoundError, msg=word) as cm:
                es.read_ogg(data)
            self.assertIn(word, str(cm.exception))
        with self.assertRaises(es.SoundError) as cm:
            es.read_ogg(self.wav)
        self.assertIn("Audacity", str(cm.exception))

    def test_warnings(self):
        self.assertIn("48,000 Hz", es.warnings(es.read_ogg(vorbis_with(48000, 1.0)))[0])
        self.assertIn("runs 9.0 s", es.warnings(es.read_ogg(vorbis_with(44100, 9.0)))[0])

    def test_import_into_a_mod(self):
        mod = new_mod(self.d)
        src = self.d / "Hiss.ogg"
        src.write_bytes(self.pain)
        lib = Library(DAT, mod)
        ref = es.import_sound(lib, mod, src)
        self.assertEqual(ref, "Imported/my-mod/Hiss.ogg")
        self.assertEqual((mod / "files" / "Sounds" / "Imported" / "my-mod" / "Hiss.ogg").read_bytes(), self.pain)
        self.assertEqual(json.loads((mod / "mod.json").read_text())["files"], ["Sounds/" + ref])
        lib.add_mod_file("Sounds/" + ref)
        self.assertTrue(lib.exists("Sounds/" + ref))
        with self.assertRaisesRegex(es.SoundError, "already a sound called Hiss"):
            es.import_sound(lib, mod, src)
        self.assertEqual(es.import_sound(lib, mod, src, replace=True), ref)
        self.assertEqual(json.loads((mod / "mod.json").read_text())["files"], ["Sounds/" + ref])   # listed once
        with self.assertRaisesRegex(es.SoundError, "letters, numbers"):
            es.import_sound(lib, mod, src, name="../x")
        bad = self.d / "bad.ogg"
        bad.write_bytes(self.wav)
        with self.assertRaisesRegex(es.SoundError, "WAV"):
            es.import_sound(lib, mod, bad)
        self.assertFalse((mod / "files" / "Sounds" / "Imported" / "my-mod" / "bad.ogg").exists())


try:
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox
    HAVE_QT = True
except ImportError:
    HAVE_QT = False


@unittest.skipUnless(HAVE_QT and DAT.is_file(), "needs PySide6 and the vanilla archive")
class SoundWindowTest(unittest.TestCase):
    def test_import_on_the_sounds_card(self):
        app = QApplication.instance() or QApplication([])  # noqa: F841
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            QSettings.setDefaultFormat(QSettings.IniFormat)
            QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, str(t))
            os.environ["LOCALAPPDATA"] = str(t)
            import enemyedit
            import itemedit_core as icore
            mod = icore.create_mod(t, "Sound Test")
            src = t / "Hiss.ogg"
            with zipfile.ZipFile(DAT) as z:
                src.write_bytes(z.read(PAIN))
            saved = QFileDialog.getOpenFileName, QMessageBox.question, QMessageBox.warning
            warned = []
            QFileDialog.getOpenFileName = staticmethod(lambda *a, **k: (str(src), ""))
            QMessageBox.question = staticmethod(
                lambda *a, **k: QMessageBox.Save if "puts your version" in str(a[2]) else QMessageBox.Yes)
            QMessageBox.warning = staticmethod(lambda *a, **k: warned.append(a[2]))
            try:
                w = enemyedit.EnemyWindow(DAT, mod)
                w.play_sound = lambda f: None              # no audio device in a test
                w.open_rel(WOLF)
                hurt = next(s for s in w.creature.sounds() if s.when == "When hurt")
                w.import_sound(hurt)
                ref = json.loads((mod / "mod.json").read_text())["id"]
                ref = f"Imported/{ref}/Hiss.ogg"
                self.assertEqual(warned, [])
                self.assertIn(ref, [s.file for s in w.creature.sounds()])
                self.assertIn(ref, enemyedit.core.sound_choices(w.lib))
                w.undo.undo()
                self.assertNotIn(ref, [s.file for s in w.creature.sounds()])
                w.undo.redo()
                self.assertTrue(w.save())
                files = json.loads((mod / "mod.json").read_text())["files"]
                self.assertIn("Sounds/" + ref, files)
                self.assertIn(WOLF, files)
                w.import_sound(next(s for s in w.creature.sounds() if s.when == "When hurt"))  # again: replaces
                self.assertEqual(warned, [])
                self.assertEqual(json.loads((mod / "mod.json").read_text())["files"].count("Sounds/" + ref), 1)
                w.creature = None
                w.close()
            finally:
                QFileDialog.getOpenFileName, QMessageBox.question, QMessageBox.warning = saved


if __name__ == "__main__":
    unittest.main()
