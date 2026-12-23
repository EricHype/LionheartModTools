"""Write a mesh with NEW topology (any vertex and triangle count) into a Lionheart `.gr2`.

`gltf_to_gr2.py` patches values in place, so it cannot change how many vertices, triangles or bone bindings a mesh
has. This writer can. It keeps the template file's whole structure (type tree, skeleton, materials, textures, every
other object) and, for each mesh it replaces, APPENDS four new arrays to the end of the sectors that held the old
ones, then repoints the existing references at them:

    PrimaryVertexData.Vertices   type 7: [type ptr][count][data ptr]   one record per vertex
    PrimaryTopology.Indices      type 3: [count][data ptr]             one Int32 per corner
    PrimaryTopology.Groups       type 3: [count][data ptr]             MaterialIndex, TriFirst, TriCount
    BoneBindings                 type 3: [count][data ptr]             BoneName, OBBMin, OBBMax, TriangleIndices

The old arrays stay in the file, unreferenced. Every sector is written uncompressed (compression 0, which the game
loads: the gltf_to_gr2 round trip already shipped that way). A sector's marshalling entry for the vertex array is
updated to the new count and offset.

Limits, checked rather than assumed:
- every bone the new mesh is weighted to must already exist in the template's skeleton (bone names are reused, no
  strings are added);
- at most 4 influences per vertex (stored as u8 weights summing to 255) and at most 256 bone bindings per mesh;
- adjacency tables (VertexToVertexMap, VertexToTriangleMap, SideToNeighborMap), which only the Terror's head mesh
  carries, are rebuilt for the new triangles (see `adjacency`); the other topology tables (Indices16,
  BonesForTriangle, TriangleToBoneIndices, TriAnnotationSets) must be empty, as in every character model, and a
  non-empty one is refused rather than left stale;
- the new mesh must have area: at least MIN_AREA square units over all its triangles. A mesh shrunk to nothing to
  hide a part (the Thug Boss's sword as one zero-area triangle, 2026-12-22) made the WHOLE model invisible in game,
  body included, while the creature still walked and fought. No shipped mesh comes near it: the smallest of all 528,
  across 329 models, is over 1 square unit. To lose a part, keep it or give it a real mesh;
- materials: each glTF primitive becomes one group; its MaterialIndex is the template binding of the same name, or
  the primitive's position if no name matches.

OBBMin/OBBMax are recomputed as the bounding box, in the bone's own space (InverseWorldTransform), of every vertex
that bone influences. On unchanged models that matches the shipped values to 0.00002.

Two vertex layouts, taken from the template mesh:
- skinned, 40 bytes: Position 3f, BoneWeights 4 u8, BoneIndices 4 u8, Normal 3f, TextureCoordinates0 2f;
- rigid, 32 bytes: Position 3f, Normal 3f, TextureCoordinates0 2f. Player heads and helmets and the Terror's head
  variations (46 meshes). A rigid part follows the one bone its template binds; the new mesh may be unskinned or
  weighted to that bone only, and anything else is refused. Its box also takes in the bone's origin, as all 46 shipped
  ones do.
Together these cover all 260 character models.

Usage:
    python gr2_mesh_writer.py <template.MODEL.GR2> <mesh.gltf|.glb> <out.MODEL.GR2>
"""
from __future__ import annotations

import math
import struct
import sys
from pathlib import Path

import gr2_format as gf
from gr2_to_gltf import field, flat, _group_repeated_records
from gltf_to_gr2 import read_gltf_or_glb, read_accessor

E = "<"


class Gr2Doc:
    """A loaded `.gr2` whose sectors can grow, with editable fixup and marshalling tables."""

    def __init__(self, raw: bytes):
        self.raw = raw
        self.header, off = gf.parse_header(raw)
        assert not self.header.big_endian and not self.header.bits_64, "only little-endian 32-bit files"
        self.file_info, off = gf.parse_file_info(raw, off, E)
        self.infos: list[gf.SectorInfo] = []
        self.sectors: list[gf.Sector] = []
        for _ in range(self.file_info.sector_count):
            info, off = gf.parse_sector_info(raw, off, E)
            self.infos.append(info)
            self.sectors.append(gf.load_sector(raw, E, info))
        self.data = [bytearray(s.data) for s in self.sectors]
        self.ptrs = [dict(s.pointer_table) for s in self.sectors]
        # marshalling entries: (count, data offset, type sector, type offset), 16 bytes each
        self.marshall = [[list(struct.unpack_from(E + "4I", raw, i.marshall_offset + 16 * k)) for k in range(i.marshall_size)]
                         for i in self.infos]
        self.root, _ = gf.parse_element(self.sectors, self.file_info.root_ref.sector, self.file_info.type_ref.sector,
                                        self.file_info.root_ref.position, self.file_info.type_ref.position, False, E)

    def u32(self, sector: int, off: int) -> int:
        return struct.unpack_from(E + "I", self.data[sector], off)[0]

    def set_u32(self, sector: int, off: int, value: int) -> None:
        struct.pack_into(E + "I", self.data[sector], off, value)

    def append(self, sector: int, blob: bytes, align: int = 16) -> int:
        buf = self.data[sector]
        while len(buf) % align:
            buf.append(0)
        at = len(buf)
        buf += blob
        return at

    def point(self, sector: int, src: int, dst_sector: int, dst_offset: int) -> None:
        self.ptrs[sector][src] = gf.Pointer(src, dst_sector, dst_offset)
        self.set_u32(sector, src, 0)

    def unpoint(self, sector: int, src: int) -> None:
        self.ptrs[sector].pop(src, None)
        self.set_u32(sector, src, 0)

    def to_bytes(self) -> bytes:
        n = len(self.infos)
        head = 32 + self.file_info.file_info_size + 44 * n
        assert head == self.header.size
        fix = [b"".join(struct.pack(E + "3I", p.src_offset, p.dst_sector, p.dst_offset)
                        for _, p in sorted(t.items())) for t in self.ptrs]
        mar = [b"".join(struct.pack(E + "4I", *m) for m in ms) for ms in self.marshall]
        off = head
        fix_at, mar_at, data_at = [], [], []
        for i in range(n):
            fix_at.append(off)
            off += len(fix[i])
            off += -off % 4
        for i in range(n):
            mar_at.append(off if mar[i] else 0)
            off += len(mar[i])
            off += -off % 4
        for i in range(n):
            align = max(self.infos[i].alignment, 1)
            off += -off % align
            data_at.append(off)
            off += len(self.data[i])
        total = off
        out = bytearray()
        magic = next(m[0] for m in gf._MAGICS if m[1:] == (False, self.header.extra_16, False))
        out += magic + struct.pack(E + "II", self.header.size, self.header.format) + b"\x00" * 8
        fi = self.file_info
        out += struct.pack(E + "iIIII", fi.format_version, total, 0, fi.file_info_size, n)
        out += struct.pack(E + "IIIII", fi.type_ref.sector, fi.type_ref.position, fi.root_ref.sector, fi.root_ref.position, fi.tag)
        out += b"\x00" * (fi.file_info_size - 40)
        for i, info in enumerate(self.infos):
            out += struct.pack(E + "11I", 0, data_at[i], len(self.data[i]), len(self.data[i]), info.alignment, 0, 0,
                               fix_at[i], len(self.ptrs[i]), mar_at[i], len(self.marshall[i]))
        for i in range(n):
            out += b"\x00" * (fix_at[i] - len(out)) + fix[i]
        for i in range(n):
            if mar[i]:
                out += b"\x00" * (mar_at[i] - len(out)) + mar[i]
        for i in range(n):
            out += b"\x00" * (data_at[i] - len(out)) + self.data[i]
        assert len(out) == total
        return bytes(out)


# ---------------------------------------------------------------------------
# Matrices (Granny stores InverseWorldTransform as 16 floats, the same column-major layout glTF uses)
# ---------------------------------------------------------------------------

def mat4_apply(m: list[float], p: tuple[float, float, float]) -> tuple[float, float, float]:
    x, y, z = p
    return (m[0] * x + m[4] * y + m[8] * z + m[12],
            m[1] * x + m[5] * y + m[9] * z + m[13],
            m[2] * x + m[6] * y + m[10] * z + m[14])


def obb(points: list[tuple[float, float, float]]) -> tuple[tuple[float, ...], tuple[float, ...]]:
    if not points:
        return (0.0, 0.0, 0.0), (0.0, 0.0, 0.0)
    return tuple(min(p[i] for p in points) for i in range(3)), tuple(max(p[i] for p in points) for i in range(3))


def skeleton_bones(doc: Gr2Doc, model_fields) -> dict[str, dict]:
    """name -> {'iwt': 16 floats, 'name_ptr': Pointer to its string}"""
    skeleton = field(model_fields, "Skeleton").value
    records = _group_repeated_records(field(skeleton, "Bones").value,
                                      ["Name", "ParentIndex", "Transform", "InverseWorldTransform", "LightInfo",
                                       "CameraInfo", "ExtendedData"])
    bones = {}
    for r in records:
        name_el = field(r, "Name")
        bones[name_el.value] = {"iwt": flat(field(r, "InverseWorldTransform")),
                                "name_ptr": doc.ptrs[name_el.data_sector_id].get(name_el.offset)}
    return bones


# ---------------------------------------------------------------------------
# glTF -> mesh arrays
# ---------------------------------------------------------------------------

def mesh_from_gltf(gltf: dict, bin_data: bytes, mesh_index: int, material_names: list[str]):
    """Returns (vertices, groups, indices, used_bone_names) for one glTF mesh.
    vertices: [(pos3, joint_names4, weights4_float, normal3, uv2)]; groups: [(material_index, tri_first, tri_count)]."""
    skin = gltf["skins"][0] if gltf.get("skins") else None   # an unskinned mesh is fine for a rigid part
    joint_names = [gltf["nodes"][j].get("name", "") for j in skin["joints"]] if skin else []
    verts, groups, indices = [], [], []
    shared = {}
    for p_i, prim in enumerate(gltf["meshes"][mesh_index]["primitives"]):
        a = prim["attributes"]
        pos = read_accessor(gltf, bin_data, a["POSITION"])
        nor = read_accessor(gltf, bin_data, a["NORMAL"]) if "NORMAL" in a else [(0.0, 0.0, 1.0)] * len(pos)
        uv = read_accessor(gltf, bin_data, a["TEXCOORD_0"]) if "TEXCOORD_0" in a else [(0.0, 0.0)] * len(pos)
        if skin and "JOINTS_0" in a:
            jo = read_accessor(gltf, bin_data, a["JOINTS_0"])
            we = read_accessor(gltf, bin_data, a["WEIGHTS_0"])
            if gltf["accessors"][a["WEIGHTS_0"]]["componentType"] != 5126:
                raise ValueError("WEIGHTS_0 must be float; re-export from Blender with default settings")
        else:
            jo, we = [()] * len(pos), [()] * len(pos)
        idx = read_accessor(gltf, bin_data, prim["indices"])
        key = tuple(sorted(a.items()))
        if key in shared:                      # primitives sharing one vertex buffer (as gr2_to_gltf exports them)
            base = shared[key]
        else:
            base = shared[key] = len(verts)
            for k in range(len(pos)):
                verts.append((pos[k], [joint_names[j] for j in jo[k]], list(we[k]), nor[k], uv[k]))
        mat = prim.get("material")
        mname = gltf["materials"][mat].get("name", "") if mat is not None else ""
        m_index = material_names.index(mname) if mname in material_names else min(p_i, len(material_names) - 1)
        groups.append((m_index, len(indices) // 3, len(idx) // 3))
        indices += [base + i for i in idx]
    return verts, groups, indices


def quantize_weights(ws: list[float]) -> list[int]:
    """Four float weights -> u8 weights summing to exactly 255 (largest-remainder rounding)."""
    total = sum(w for w in ws if w > 0) or 1.0
    scaled = [max(w, 0.0) / total * 255.0 for w in ws]
    q = [int(math.floor(s)) for s in scaled]
    order = sorted(range(4), key=lambda i: scaled[i] - q[i], reverse=True)
    for i in order[:255 - sum(q)]:
        q[i] += 1
    return q


# ---------------------------------------------------------------------------
# Replace one mesh
# ---------------------------------------------------------------------------

def mesh_area(positions, indices) -> float:
    """Total area of the triangles, in the positions' units squared."""
    total = 0.0
    for t in range(0, len(indices) - 2, 3):
        a, b, c = (positions[indices[t + k]] for k in range(3))
        u = [b[i] - a[i] for i in range(3)]
        v = [c[i] - a[i] for i in range(3)]
        total += 0.5 * math.sqrt((u[1] * v[2] - u[2] * v[1]) ** 2 + (u[2] * v[0] - u[0] * v[2]) ** 2
                                 + (u[0] * v[1] - u[1] * v[0]) ** 2)
    return total


SKINNED = {"Position", "BoneWeights", "BoneIndices", "Normal", "TextureCoordinates0"}
RIGID = {"Position", "Normal", "TextureCoordinates0"}


def _invert_affine(m: list[float]) -> list[float]:
    """Inverse of a column-major 4x4 rigid/affine matrix (3x3 part inverted by cofactors)."""
    a, b, c = m[0], m[4], m[8]
    d, e, f = m[1], m[5], m[9]
    g, h, i = m[2], m[6], m[10]
    det = a * (e * i - f * h) - b * (d * i - f * g) + c * (d * h - e * g)
    r = [(e * i - f * h) / det, (c * h - b * i) / det, (b * f - c * e) / det,
         (f * g - d * i) / det, (a * i - c * g) / det, (c * d - a * f) / det,
         (d * h - e * g) / det, (b * g - a * h) / det, (a * e - b * d) / det]
    tx, ty, tz = m[12], m[13], m[14]
    t = [-(r[0] * tx + r[1] * ty + r[2] * tz), -(r[3] * tx + r[4] * ty + r[5] * tz), -(r[6] * tx + r[7] * ty + r[8] * tz)]
    return [r[0], r[3], r[6], 0.0, r[1], r[4], r[7], 0.0, r[2], r[5], r[8], 0.0, t[0], t[1], t[2], 1.0]


MIN_AREA = 1.0      # square units; see the module docstring
EMPTY_TABLES = ["Indices16", "BonesForTriangle", "TriangleToBoneIndices", "TriAnnotationSets"]
ADJACENCY = ["VertexToVertexMap", "VertexToTriangleMap", "SideToNeighborMap"]


def adjacency(positions: list[tuple[float, float, float]], indices: list[int]) -> dict[str, list[int]]:
    """Granny's adjacency tables for a triangle list, as measured on the Terror's head (2026-12-22), the only shipped
    mesh that has them. Vertices are matched by exact stored position, so seam vertices count as one.
        VertexToVertexMap    per vertex: the next vertex at the same position, a ring in ascending index order (a
                             vertex alone points to itself); 745 of 745 shipped entries match
        SideToNeighborMap    per side (3 * triangle + edge, edge k runs from corner k to k + 1): every side on the same
                             pair of positions, either direction, joins a ring in ascending side order, and each entry
                             is the next side as (triangle << 2) | edge. Two triangles on an edge point at each other;
                             a lone side points at itself. 3204 of 3204 match, including three- and four-way edges
        VertexToTriangleMap  per vertex: a triangle that uses it, here the first. The shipped table was built under an
                             older triangle order and never updated (each value names a triangle that holds those
                             vertices under another number), so it can't be matched; the game calls no Granny
                             topology function, and these tables only keep the file consistent."""
    key = [struct.pack(E + "3f", *p) for p in positions]
    rings: dict[bytes, list[int]] = {}
    for v, k in enumerate(key):
        rings.setdefault(k, []).append(v)
    v2v = [0] * len(positions)
    for vs in rings.values():
        for i, v in enumerate(vs):
            v2v[v] = vs[(i + 1) % len(vs)]
    tris = len(indices) // 3
    v2t = [-1] * len(positions)
    for t in range(tris):
        for v in indices[3 * t:3 * t + 3]:
            if v2t[v] < 0:
                v2t[v] = t
    v2t = [max(t, 0) for t in v2t]
    sides: dict[frozenset, list[int]] = {}
    for t in range(tris):
        for e in range(3):
            a, b = indices[3 * t + e], indices[3 * t + (e + 1) % 3]
            sides.setdefault(frozenset((key[a], key[b])), []).append(3 * t + e)
    s2n = [0] * (3 * tris)
    for ss in sides.values():
        for i, sd in enumerate(ss):
            n = ss[(i + 1) % len(ss)]
            s2n[sd] = (n // 3) << 2 | (n % 3)
    return {"VertexToVertexMap": v2v, "VertexToTriangleMap": v2t, "SideToNeighborMap": s2n}


def replace_mesh(doc: Gr2Doc, mesh_fields, bones: dict, verts, groups, indices) -> dict:
    name = field(mesh_fields, "Name").value
    vd = field(mesh_fields, "PrimaryVertexData").value
    topo = field(mesh_fields, "PrimaryTopology").value
    for t in EMPTY_TABLES:
        el = field(topo, t)
        if el is not None and el.value:
            raise ValueError(f"mesh {name!r}: {t} is not empty; this writer would leave it stale")
    if any(el is not None and el.value for el in (field(mesh_fields, "MorphTargets"), field(vd, "VertexAnnotationSets"))):
        raise ValueError(f"mesh {name!r} has morph targets or vertex annotations; not supported")

    # --- vertex layout, read from the template's first two vertices
    old_vertices = field(vd, "Vertices")
    tv = old_vertices.value
    assert len(tv) >= 2, "template mesh needs at least two vertices to read its stride"
    v0 = field(tv[0], "Position").offset
    stride = field(tv[1], "Position").offset - v0
    layout = {e.name: (e.offset - v0, e) for e in tv[0]}
    if set(layout) == SKINNED:
        rigid = None
    elif set(layout) == RIGID:
        # A rigid part (player heads and helmets, the Terror's head variations) follows exactly one bone: the one the
        # template binds. Its vertices are in that bone's space.
        old_bb = _group_repeated_records(field(mesh_fields, "BoneBindings").value,
                                         ["BoneName", "OBBMin", "OBBMax", "TriangleIndices"])
        if len(old_bb) != 1:
            raise ValueError(f"rigid mesh {name!r} binds {len(old_bb)} bones; expected 1")
        rigid = field(old_bb[0], "BoneName").value
        stray = {n for _, jn, w, _, _ in verts for n, x in zip(jn, w) if x > 0 and n != rigid}
        if stray:
            raise ValueError(f"mesh {name!r} is a rigid part that follows {rigid!r} only; "
                             f"the new mesh is weighted to {sorted(stray)}")
        verts = [(p, [rigid], [1.0], n, u) for p, _, _, n, u in verts]
    else:
        raise ValueError(f"mesh {name!r}: vertex fields {sorted(layout)} are neither the 40-byte skinned layout "
                         f"nor the 32-byte rigid one")

    area = mesh_area([p for p, _, _, _, _ in verts], indices)
    if area < MIN_AREA:
        raise ValueError(f"mesh {name!r} has a total area of {area:.3g} square units. A mesh shrunk to nothing makes "
                         f"the whole model invisible in game, not just this part; keep the part or give it a real mesh")

    # --- bone bindings: the bones the new mesh uses, in skeleton order
    used = []
    for _, jn, w, _, _ in verts:
        for n, x in zip(jn, w):
            if x > 0 and n not in used:
                used.append(n)
    missing = [n for n in used if n not in bones]
    if missing:
        raise ValueError(f"mesh {name!r} is weighted to bones the template skeleton lacks: {missing}")
    order = [n for n in bones if n in used]
    if len(order) > 256:
        raise ValueError(f"mesh {name!r} binds {len(order)} bones; at most 256")
    local = {n: i for i, n in enumerate(order)}

    vblob = bytearray(stride * len(verts))
    influence = {n: [] for n in order}
    for k, (pos, jn, w, nor, uv) in enumerate(verts):
        live = sorted([(x, n) for n, x in zip(jn, w) if x > 0], reverse=True)[:4]
        while len(live) < 4:
            live.append((0.0, order[0]))
        wq = quantize_weights([x for x, _ in live])
        base = k * stride
        struct.pack_into(E + "3f", vblob, base + layout["Position"][0], *pos)
        if not rigid:
            struct.pack_into(E + "4B", vblob, base + layout["BoneWeights"][0], *wq)
            struct.pack_into(E + "4B", vblob, base + layout["BoneIndices"][0], *[local[n] for _, n in live])
        struct.pack_into(E + "3f", vblob, base + layout["Normal"][0], *nor)
        struct.pack_into(E + "2f", vblob, base + layout["TextureCoordinates0"][0], *uv)
        for (x, n), q in zip(live, wq):
            if q:
                influence[n].append(pos)

    # Vertices (type 7): [type ptr][count][data ptr] at the element's own offset
    s, site = old_vertices.data_sector_id, old_vertices.offset
    old_ptr = doc.ptrs[s][site + 8]
    at = doc.append(old_ptr.dst_sector, bytes(vblob))
    doc.set_u32(s, site + 4, len(verts))
    doc.point(s, site + 8, old_ptr.dst_sector, at)
    old_count = len(tv)
    for m in doc.marshall[old_ptr.dst_sector]:
        if m[0] == old_count and m[1] == old_ptr.dst_offset:
            m[0], m[1] = len(verts), at

    def type3(el, blob: bytes, count: int):
        s3, site3 = el.data_sector_id, el.offset
        p = doc.ptrs[s3].get(site3 + 4)
        dst_sector = p.dst_sector if p else s3
        doc.set_u32(s3, site3, count)
        if count:
            doc.point(s3, site3 + 4, dst_sector, doc.append(dst_sector, blob))
        else:
            doc.unpoint(s3, site3 + 4)
        return dst_sector

    # Indices (Int32 each), Groups (3 x Int32 each)
    type3(field(topo, "Indices"), struct.pack(E + "%di" % len(indices), *indices), len(indices))
    type3(field(topo, "Groups"), b"".join(struct.pack(E + "3i", *g) for g in groups), len(groups))
    rebuilt = [t for t in ADJACENCY if field(topo, t) is not None and field(topo, t).value]
    if rebuilt:                                   # only the Terror's head has these; rebuild them for the new triangles
        tables = adjacency([v[0] for v in verts], indices)
        for t in rebuilt:
            type3(field(topo, t), struct.pack(E + "%di" % len(tables[t]), *tables[t]), len(tables[t]))

    # BoneBindings: BoneName ptr, OBBMin 3f, OBBMax 3f, TriangleIndices [count][ptr] = 36 bytes
    bb = field(mesh_fields, "BoneBindings")
    rec = 36
    if rigid:  # measured on all 46 shipped rigid meshes: the box also takes in the bone's origin
        influence[rigid].append(tuple(mat4_apply(_invert_affine(bones[rigid]["iwt"]), (0.0, 0.0, 0.0))))
    bblob = bytearray(rec * len(order))
    boxes = {}
    for i, n in enumerate(order):
        lo, hi = obb([mat4_apply(bones[n]["iwt"], p) for p in influence[n]])
        boxes[n] = (lo, hi)
        struct.pack_into(E + "I3f3fII", bblob, i * rec, 0, *lo, *hi, 0, 0)
    bb_sector = type3(bb, bytes(bblob), len(order))
    start = doc.ptrs[bb.data_sector_id][bb.offset + 4].dst_offset
    for i, n in enumerate(order):
        np_ = bones[n]["name_ptr"]
        doc.point(bb_sector, start + i * rec, np_.dst_sector, np_.dst_offset)
    return {"mesh": name, "vertices": len(verts), "triangles": len(indices) // 3, "bones": len(order),
            "groups": len(groups), "boxes": boxes}


def write(template: str, gltf_path: str, out: str) -> list[dict]:
    doc = Gr2Doc(Path(template).read_bytes())
    gltf, bin_data = read_gltf_or_glb(Path(gltf_path))
    reports = []
    for model in field(doc.root, "Models").value:
        bones = skeleton_bones(doc, model)
        for mb in _group_repeated_records(field(model, "MeshBindings").value, ["Mesh"]):
            mesh = field(mb, "Mesh").value
            name = field(mesh, "Name").value
            gi = next((i for i, m in enumerate(gltf["meshes"]) if m.get("name") == name), None)
            if gi is None:
                print(f"note: no glTF mesh named {name!r}; left as it was", file=sys.stderr)
                continue
            mats = []
            mb_el = field(mesh, "MaterialBindings")
            for r in _group_repeated_records(mb_el.value, ["Material"]) if mb_el else []:
                mats.append(field(field(r, "Material").value, "Name").value)
            verts, groups, indices = mesh_from_gltf(gltf, bin_data, gi, mats or [""])
            reports.append(replace_mesh(doc, mesh, bones, verts, groups, indices))
    Path(out).write_bytes(doc.to_bytes())
    gf.GrannyFile.load_from_file(out)  # must read back
    return reports


if __name__ == "__main__":
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    for r in write(*sys.argv[1:]):
        print(f"{r['mesh']}: {r['vertices']} vertices, {r['triangles']} triangles, {r['bones']} bones, {r['groups']} groups")
