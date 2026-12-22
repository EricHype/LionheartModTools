"""Tests for gr2_rig_writer.py (a creature with its own skeleton).

    python -m unittest tests.test_gr2_rig_writer -v

Needs the game's `data.dat.vanilla.bak` and skips without it. Writes only to a temporary folder.

In-game check, 2026-12-22: Tailbear (the bear plus three tail bones and a tail mesh, built by `build`) wagged its
tail standing and walking.
"""
from __future__ import annotations

import copy
import json
import struct
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import gr2_anim_writer as aw  # noqa: E402
import gr2_format as gf  # noqa: E402
import gr2_rig_writer as rw  # noqa: E402
import gr2_to_gltf as g2g  # noqa: E402
from canedit_core import default_vanilla_dat  # noqa: E402
from gltf_to_gr2 import read_accessor, read_gltf_or_glb  # noqa: E402
from gr2_to_gltf import field, flat, _group_repeated_records  # noqa: E402

DAT = default_vanilla_dat()
BEAR = "Resources/Models3D/Enemies/Animals/Bear Cub/"


def bones(raw):
    m = field(gf.GrannyFile.load_from_bytes(raw).root_elements, "Models").value[0]
    return {field(r, "Name").value: r
            for r in _group_repeated_records(field(field(m, "Skeleton").value, "Bones").value, rw.BONE_FIELDS)}


def binding_names(raw):
    m = field(gf.GrannyFile.load_from_bytes(raw).root_elements, "Models").value[0]
    mesh = field(_group_repeated_records(field(m, "MeshBindings").value, ["Mesh"])[0], "Mesh").value
    return {field(r, "BoneName").value for r in _group_repeated_records(field(mesh, "BoneBindings").value, ["BoneName"])}


def track_names(raw):
    tg = field(field(gf.GrannyFile.load_from_bytes(raw).root_elements, "Animations").value[0], "TrackGroups").value[0]
    return [field(t, "Name").value for t in _group_repeated_records(field(tg, "TransformTracks").value, ["Name"])]


@unittest.skipUnless(DAT.is_file(), "needs data.dat.vanilla.bak")
class RigWriterTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        d = Path(cls.tmp.name)
        with zipfile.ZipFile(DAT) as z:
            for f in ("Bear.MODEL.GR2", "Walk.ANIMATION.GR2"):
                (d / f).write_bytes(z.read(BEAR + f))
        g2g.export_model(str(d / "Bear.MODEL.GR2"), str(d / "bear.gltf"), [str(d / "Walk.ANIMATION.GR2")])
        cls.gltf, cls.bin = read_gltf_or_glb(d / "bear.gltf")
        cls.model = (d / "Bear.MODEL.GR2").read_bytes()
        cls.walk = (d / "Walk.ANIMATION.GR2").read_bytes()

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def renamed(self, rename):
        g = copy.deepcopy(self.gltf)
        for n in g["nodes"]:
            if n.get("name") in rename:
                n["name"] = rename[n["name"]]
        return g

    def test_shipped_skeleton_round_trips(self):
        out, rep = rw.write_model(self.model, self.gltf, self.bin)
        a, b = bones(self.model), bones(out)
        self.assertEqual(list(a), list(b))
        for n in a:
            ta, tb = field(a[n], "Transform").value, field(b[n], "Transform").value
            self.assertEqual(ta["flags"], tb["flags"], n)
            self.assertEqual(field(a[n], "ParentIndex").value, field(b[n], "ParentIndex").value, n)
            for x, y in zip(ta["translation"], tb["translation"]):
                self.assertAlmostEqual(x, y, delta=1e-4)
            for x, y in zip(flat(field(a[n], "InverseWorldTransform")), flat(field(b[n], "InverseWorldTransform"))):
                self.assertAlmostEqual(x, y, delta=1e-4)
        self.assertEqual(rep["meshes"][0]["vertices"], 307)

    def test_new_names_reach_the_mesh_and_the_clips(self):
        rename = {n: "Paw " + n[6:] for n in bones(self.model) if n != "Bip01"}
        g = self.renamed(rename)
        out, rep = rw.write_model(self.model, g, self.bin)
        self.assertEqual(set(bones(out)), set(rename.values()) | {"Bip01"})
        self.assertTrue(binding_names(out) <= set(rename.values()))
        clip, r = aw.write_clip(self.walk, g, self.bin, bones=rep["names"])
        self.assertEqual(track_names(clip), rep["names"])
        self.assertEqual(r["from_rest"], [])

    def test_an_added_bone_is_written(self):
        g = copy.deepcopy(self.gltf)
        names = [n.get("name") for n in g["nodes"]]
        head = names.index("Bip01 Head")
        g["nodes"].append({"name": "Horn", "translation": [10.0, 0.0, 0.0], "children": []})
        g["nodes"][head]["children"].append(len(g["nodes"]) - 1)
        skin = g["skins"][0]
        ibms = read_accessor(g, self.bin, skin["inverseBindMatrices"])
        head_world = rw._mat4_inverse_affine(rw._rowmajor(list(ibms[skin["joints"].index(head)])))
        horn_world = rw._mat4_mul(head_world, [[1, 0, 0, 10.0], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]])
        blob = bytearray(self.bin)
        while len(blob) % 4:
            blob.append(0)
        g["bufferViews"].append({"buffer": 0, "byteOffset": len(blob), "byteLength": 64 * (len(ibms) + 1)})
        for m in list(ibms) + [rw._mat4_to_flat_colmajor(rw._mat4_inverse_affine(horn_world))]:
            blob += struct.pack("<16f", *m)
        g["accessors"].append({"bufferView": len(g["bufferViews"]) - 1, "componentType": 5126,
                               "count": len(ibms) + 1, "type": "MAT4"})
        skin["inverseBindMatrices"] = len(g["accessors"]) - 1
        skin["joints"].append(len(g["nodes"]) - 1)
        out, rep = rw.write_model(self.model, g, bytes(blob))
        b = bones(out)
        self.assertEqual(len(b), 32)
        horn = field(b["Horn"], "Transform").value
        self.assertEqual(list(b)[field(b["Horn"], "ParentIndex").value], "Bip01 Head")
        for x, y in zip(horn["translation"], (10.0, 0.0, 0.0)):
            self.assertAlmostEqual(x, y, delta=1e-3)
        clip, r = aw.write_clip(self.walk, g, bytes(blob), bones=rep["names"])
        self.assertIn("Horn", track_names(clip))
        self.assertEqual(r["from_rest"], ["Horn"])          # no channels: held at its rest pose

    def test_the_root_must_be_bip01(self):
        with self.assertRaisesRegex(ValueError, "named Bip01"):
            rw.write_model(self.model, self.renamed({"Bip01": "Root"}), self.bin)
        with self.assertRaisesRegex(ValueError, "Bip01 track"):
            aw.write_clip(self.walk, self.gltf, self.bin, bones=["Root"])

    def test_duplicate_names_are_refused(self):
        with self.assertRaisesRegex(ValueError, "unique"):
            rw.write_model(self.model, self.renamed({"Bip01 L Hand": "Bip01 R Hand"}), self.bin)

    def test_build_needs_every_clip(self):
        with tempfile.TemporaryDirectory() as t:
            rig = Path(t) / "rig.gltf"
            g = copy.deepcopy(self.gltf)
            g["buffers"][0]["uri"] = "rig.bin"
            (Path(t) / "rig.bin").write_bytes(self.bin)
            rig.write_text(json.dumps(g))
            with self.assertRaisesRegex(ValueError, "no animation for template clips"):
                rw.build("Characters/Monsters/Animals/Bear Cub", "Characters/Monsters/Animals/Testbear", rig,
                         Path(t) / "mod")
            self.assertFalse((Path(t) / "mod").exists())     # nothing written before the check


class AccessorTest(unittest.TestCase):
    def test_accessor_byte_offset_and_stride(self):
        data = struct.pack("<8f", 9, 9, 1, 2, 9, 9, 3, 4)
        g = {"bufferViews": [{"buffer": 0, "byteLength": 32, "byteStride": 16}],
             "accessors": [{"bufferView": 0, "byteOffset": 8, "componentType": 5126, "count": 2, "type": "VEC2"}]}
        self.assertEqual(read_accessor(g, data, 0), [(1.0, 2.0), (3.0, 4.0)])


if __name__ == "__main__":
    unittest.main()
