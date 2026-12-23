"""Tests for gr2_mesh_writer.py: a mesh with new topology written into a shipped model.

    python -m unittest tests.test_gr2_mesh_writer -v

Needs the game's `data.dat.vanilla.bak`; the tests skip without it. Writes only to a temporary folder.

In-game check, 2026-12-22: the bear cub (Fang) subdivided to 1,624 triangles with each new vertex pushed out 12 units
loaded, rendered swollen beside the vanilla bear's screenshot, and played its idle without tearing. Rigid parts, the
same day: the player's helmet subdivided with new vertices pushed out 15 units rendered as a ball about three times
the head's size and stayed on the head through a walk. The Terror (adjacency tables rebuilt), the same day: subdivided
with no push it looked and walked like the vanilla Terror; with new vertices pushed out 8 units it drew as a bloated
pale shape and walked. And a negative one: a model whose sword was replaced by one zero-area triangle (to hide it)
drew nothing at all in game, body included, though the creature walked and fought; hence the area check.
"""
from __future__ import annotations

import json
import math
import struct
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import gr2_format as gf  # noqa: E402
import gr2_mesh_writer as w  # noqa: E402
import gr2_to_gltf as g2g  # noqa: E402
from canedit_core import default_vanilla_dat  # noqa: E402
from gltf_to_gr2 import read_gltf_or_glb  # noqa: E402
from gr2_to_gltf import field, flat, _group_repeated_records  # noqa: E402

DAT = default_vanilla_dat()
BEAR = "Resources/Models3D/Enemies/Animals/Bear Cub/Bear.MODEL.GR2"


def mesh_arrays(path: Path) -> dict:
    """name -> vertices (rounded, influences by bone name), indices, groups, boxes"""
    g = gf.GrannyFile.load_from_file(str(path))
    out = {}
    for m in field(g.root_elements, "Meshes").value:
        bb = _group_repeated_records(field(m, "BoneBindings").value, ["BoneName", "OBBMin", "OBBMax", "TriangleIndices"])
        names = [field(r, "BoneName").value for r in bb]
        verts = []
        for v in field(field(m, "PrimaryVertexData").value, "Vertices").value:
            if field(v, "BoneWeights") is None:  # rigid part: one bone, all weight
                ws, bi = [255, 0, 0, 0], [0, 0, 0, 0]
            else:
                ws, bi = flat(field(v, "BoneWeights")), flat(field(v, "BoneIndices"))
            verts.append((tuple(round(c, 4) for c in flat(field(v, "Position"))),
                          tuple(round(c, 4) for c in flat(field(v, "Normal"))),
                          tuple(round(c, 4) for c in flat(field(v, "TextureCoordinates0"))),
                          tuple(sorted((names[int(i)], int(x)) for i, x in zip(bi, ws) if x)),
                          tuple(int(x) for x in ws), tuple(int(i) for i in bi)))
        topo = field(m, "PrimaryTopology").value
        out[field(m, "Name").value] = {
            "verts": verts, "names": names,
            "indices": [e.value for e in field(topo, "Indices").value],
            "groups": [(field(r, "MaterialIndex").value, field(r, "TriFirst").value, field(r, "TriCount").value)
                       for r in _group_repeated_records(field(topo, "Groups").value, ["MaterialIndex"])],
            "boxes": {field(r, "BoneName").value: (flat(field(r, "OBBMin")), flat(field(r, "OBBMax"))) for r in bb},
        }
    return out


def subdivide(verts, groups, indices):
    """Each triangle into four, midpoints shared per edge."""
    verts, cache, out_i, out_g = list(verts), {}, [], []

    def mid(i, j):
        k = (min(i, j), max(i, j))
        if k not in cache:
            (pa, ja, wa, na, ua), (pb, jb, wb, nb, ub) = verts[i], verts[j]
            inf = {}
            for n, x in list(zip(ja, wa)) + list(zip(jb, wb)):
                if x > 0:
                    inf[n] = inf.get(n, 0) + x / 2
            top = sorted(inf.items(), key=lambda t: -t[1])[:4]
            top += [(top[0][0], 0.0)] * (4 - len(top))
            nrm = [(p + q) / 2 for p, q in zip(na, nb)]
            ln = math.sqrt(sum(c * c for c in nrm)) or 1
            cache[k] = len(verts)
            verts.append((tuple((p + q) / 2 for p, q in zip(pa, pb)), [t[0] for t in top], [t[1] for t in top],
                          tuple(c / ln for c in nrm), tuple((p + q) / 2 for p, q in zip(ua, ub))))
        return cache[k]

    for mat, first, count in groups:
        start = len(out_i) // 3
        for t in range(first, first + count):
            a, b, c = indices[3 * t:3 * t + 3]
            ab, bc, ca = mid(a, b), mid(b, c), mid(c, a)
            out_i += [a, ab, ca, ab, b, bc, ca, bc, c, ab, bc, ca]
        out_g.append((mat, start, 4 * count))
    return verts, out_g, out_i


@unittest.skipUnless(DAT.is_file(), "needs data.dat.vanilla.bak")
class MeshWriterTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.dir = Path(cls.tmp.name)
        cls.src = cls.dir / "bear.gr2"
        with zipfile.ZipFile(DAT) as z:
            cls.src.write_bytes(z.read(BEAR))
        cls.gltf = cls.dir / "bear.gltf"
        g2g.export_model(str(cls.src), str(cls.gltf), [])
        cls.orig = mesh_arrays(cls.src)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_unchanged_mesh_round_trips(self):
        out = self.dir / "same.gr2"
        w.write(str(self.src), str(self.gltf), str(out))
        new = mesh_arrays(out)
        for name, o in self.orig.items():
            n = new[name]
            self.assertEqual([v[:4] for v in o["verts"]], [v[:4] for v in n["verts"]])
            self.assertEqual(o["indices"], n["indices"])
            self.assertEqual(o["groups"], n["groups"])
            for bone, (lo, hi) in n["boxes"].items():  # recomputed boxes match the shipped ones
                for p, q in zip(lo + hi, o["boxes"][bone][0] + o["boxes"][bone][1]):
                    self.assertAlmostEqual(p, q, places=3, msg=bone)

    def test_new_topology(self):
        doc = w.Gr2Doc(self.src.read_bytes())
        gltf, bin_data = read_gltf_or_glb(self.gltf)
        model = field(doc.root, "Models").value[0]
        bones = w.skeleton_bones(doc, model)
        mesh = field(_group_repeated_records(field(model, "MeshBindings").value, ["Mesh"])[0], "Mesh").value
        v, g, i = w.mesh_from_gltf(gltf, bin_data, 0, [""])
        sv, sg, si = subdivide(v, g, i)
        w.replace_mesh(doc, mesh, bones, sv, sg, si)
        out = self.dir / "sub.gr2"
        out.write_bytes(doc.to_bytes())
        new = next(iter(mesh_arrays(out).values()))
        old = next(iter(self.orig.values()))
        self.assertEqual(len(new["indices"]), 4 * len(old["indices"]))
        self.assertEqual(len(new["verts"]), len(sv))
        self.assertTrue(all(0 <= k < len(new["verts"]) for k in new["indices"]))
        for v_ in new["verts"]:
            self.assertEqual(sum(v_[4]), 255)
            self.assertTrue(all(b < len(new["names"]) for b in v_[5]))
        for bone, (lo, hi) in new["boxes"].items():  # every influenced vertex sits inside its bone's box
            iwt = bones[bone]["iwt"]
            for v_ in new["verts"]:
                if any(n == bone for n, _ in v_[3]):
                    p = w.mat4_apply(iwt, v_[0])
                    self.assertTrue(all(lo[k] - 0.01 <= p[k] <= hi[k] + 0.01 for k in range(3)), bone)

    def test_mesh_without_area_is_refused(self):
        """A zero-area mesh, used to hide a part, made the whole model invisible in game (2026-12-22)."""
        doc = w.Gr2Doc(self.src.read_bytes())
        gltf, bin_data = read_gltf_or_glb(self.gltf)
        model = field(doc.root, "Models").value[0]
        mesh = field(_group_repeated_records(field(model, "MeshBindings").value, ["Mesh"])[0], "Mesh").value
        v, _, _ = w.mesh_from_gltf(gltf, bin_data, 0, [""])
        flat_ = [v[0]] * 3                                     # one triangle, all three corners at one point
        with self.assertRaisesRegex(ValueError, "invisible"):
            w.replace_mesh(doc, mesh, w.skeleton_bones(doc, model), flat_, [(0, 0, 1)], [0, 1, 2])

    def test_unknown_bone_is_refused(self):
        j = json.loads(self.gltf.read_text())
        node = j["skins"][0]["joints"][1]
        j["nodes"][node]["name"] = "Bip01 Not A Bone"
        bad = self.dir / "bad.gltf"
        bad.write_text(json.dumps(j))
        (self.dir / j["buffers"][0]["uri"]).exists() or self.skipTest("buffer missing")
        with self.assertRaisesRegex(ValueError, "lacks"):
            w.write(str(self.src), str(bad), str(self.dir / "bad.gr2"))


HEAD = "Resources/Models3D/Player Characters/Male/Heads/Human1.MODEL.GR2"


@unittest.skipUnless(DAT.is_file(), "needs data.dat.vanilla.bak")
class RigidPartTest(unittest.TestCase):
    """Player heads and helmets: 32-byte vertices, no weights, one bone binding."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.dir = Path(cls.tmp.name)
        cls.src = cls.dir / "head.gr2"
        with zipfile.ZipFile(DAT) as z:
            cls.src.write_bytes(z.read(HEAD))
        cls.gltf = cls.dir / "head.gltf"
        g2g.export_model(str(cls.src), str(cls.gltf), [])
        cls.orig = mesh_arrays(cls.src)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_unchanged_round_trips(self):
        out = self.dir / "same.gr2"
        w.write(str(self.src), str(self.gltf), str(out))
        new = mesh_arrays(out)
        for name, o in self.orig.items():
            n = new[name]
            self.assertEqual([v[:3] for v in o["verts"]], [v[:3] for v in n["verts"]])
            self.assertEqual(o["indices"], n["indices"])
            self.assertEqual(o["boxes"].keys(), n["boxes"].keys())
            for bone, (lo, hi) in n["boxes"].items():  # the box takes in the bone origin, as all 46 shipped ones do
                for p, q in zip(lo + hi, o["boxes"][bone][0] + o["boxes"][bone][1]):
                    self.assertAlmostEqual(p, q, places=4, msg=bone)

    def test_new_topology(self):
        doc = w.Gr2Doc(self.src.read_bytes())
        gltf, bin_data = read_gltf_or_glb(self.gltf)
        model = field(doc.root, "Models").value[0]
        mesh = field(_group_repeated_records(field(model, "MeshBindings").value, ["Mesh"])[0], "Mesh").value
        v, g, i = w.mesh_from_gltf(gltf, bin_data, 0, ["", ""])
        sv, sg, si = subdivide(v, g, i)
        w.replace_mesh(doc, mesh, w.skeleton_bones(doc, model), sv, sg, si)
        out = self.dir / "sub.gr2"
        out.write_bytes(doc.to_bytes())
        new = next(iter(mesh_arrays(out).values()))
        self.assertEqual(len(new["verts"]), len(sv))
        self.assertEqual(len(new["indices"]), 4 * len(i))

    def test_second_bone_is_refused(self):
        doc = w.Gr2Doc(self.src.read_bytes())
        gltf, bin_data = read_gltf_or_glb(self.gltf)
        model = field(doc.root, "Models").value[0]
        mesh = field(_group_repeated_records(field(model, "MeshBindings").value, ["Mesh"])[0], "Mesh").value
        v, g, i = w.mesh_from_gltf(gltf, bin_data, 0, ["", ""])
        v[0] = (v[0][0], ["HMA", "Bip01 Head"], [0.5, 0.5], v[0][3], v[0][4])
        with self.assertRaisesRegex(ValueError, "rigid part"):
            w.replace_mesh(doc, mesh, w.skeleton_bones(doc, model), v, g, i)


TERROR = "Resources/Models3D/Enemies/Terrors/Models/Terror/Terror.MODEL.gr2"


def topology(raw: bytes) -> dict:
    doc = w.Gr2Doc(raw)
    mesh = field(_group_repeated_records(field(field(doc.root, "Models").value[0], "MeshBindings").value, ["Mesh"])[0],
                 "Mesh").value
    out = {}
    for el in field(mesh, "PrimaryTopology").value:
        if el.name == "Groups" or el.value is None:
            continue
        n = doc.u32(el.data_sector_id, el.offset)
        p = doc.ptrs[el.data_sector_id].get(el.offset + 4)
        out[el.name] = list(struct.unpack_from("<%di" % n, doc.data[p.dst_sector], p.dst_offset)) if n else []
    vd = field(mesh, "PrimaryVertexData").value
    out["pos"] = [tuple(flat(field(r, "Position"))) for r in field(vd, "Vertices").value]
    return out


@unittest.skipUnless(DAT.is_file(), "needs data.dat.vanilla.bak")
class AdjacencyTest(unittest.TestCase):
    """The Terror's head, the only shipped mesh with adjacency tables (all four Terror models are the same file)."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.dir = Path(cls.tmp.name)
        cls.src = cls.dir / "terror.gr2"
        with zipfile.ZipFile(DAT) as z:
            cls.src.write_bytes(z.read(TERROR))
        cls.gltf = cls.dir / "terror.gltf"
        g2g.export_model(str(cls.src), str(cls.gltf), [])
        cls.orig = topology(cls.src.read_bytes())

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_rebuilt_tables_match_the_shipped_ones(self):
        out = self.dir / "same.gr2"
        w.write(str(self.src), str(self.gltf), str(out))
        new = topology(out.read_bytes())
        for t in ("Indices", "VertexToVertexMap", "SideToNeighborMap"):
            self.assertEqual(self.orig[t], new[t], t)
        # the shipped VertexToTriangleMap is stale (built under another triangle order); ours names a real triangle
        idx = new["Indices"]
        self.assertTrue(all(v in idx[3 * t:3 * t + 3] for v, t in enumerate(new["VertexToTriangleMap"])))

    def test_new_topology_gets_consistent_tables(self):
        doc = w.Gr2Doc(self.src.read_bytes())
        gltf, bin_data = read_gltf_or_glb(self.gltf)
        model = field(doc.root, "Models").value[0]
        mesh = field(_group_repeated_records(field(model, "MeshBindings").value, ["Mesh"])[0], "Mesh").value
        sv, sg, si = subdivide(*w.mesh_from_gltf(gltf, bin_data, 0, [""]))
        w.replace_mesh(doc, mesh, w.skeleton_bones(doc, model), sv, sg, si)
        new = topology(doc.to_bytes())
        idx, pos, v2v, s2n = new["Indices"], new["pos"], new["VertexToVertexMap"], new["SideToNeighborMap"]
        self.assertEqual((len(v2v), len(s2n)), (len(sv), len(si)))
        self.assertTrue(all(pos[v2v[v]] == pos[v] for v in range(len(pos))))

        def ends(side):
            t, k = side // 3, side % 3
            return {pos[idx[3 * t + k]], pos[idx[3 * t + (k + 1) % 3]]}
        for s in range(len(s2n)):
            n = (s2n[s] >> 2) * 3 + (s2n[s] & 3)
            self.assertEqual(ends(n), ends(s))


if __name__ == "__main__":
    unittest.main()
