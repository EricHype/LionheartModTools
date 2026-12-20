"""Test-only: the Slave Pits slavers stop attacking, so the bot can play the captive scenes. Blanks Valid Targets in the
Thug and Assassin cans the pits spawn, over Fixt's current copies. Disable it after the run."""
import json, re, sys
from pathlib import Path
sys.path.insert(0, r"C:\Users\vkays\LionheartFixt\tools")
import lhbuild
HERE = Path(__file__).parent
names = sorted({n[len("Resources/"):] for n in lhbuild.zf.namelist()
                if n.startswith(("Resources/Monster Cans/Thugs/", "Resources/Monster Cans/Assasin")) and n.endswith(".can")})
files = []
for rel in names:
    z = lhbuild.read("Resources/" + rel)
    z2, n = re.subn(r"(\r\n\t*Valid Targets=)[^\r\n]*", r"\1", z)
    while True:
        a = z2.find("Attack AI=C")
        if a < 0:
            break
        v = a + len("Attack AI=")
        z2 = z2[:v] + z2[lhbuild.balanced(z2, v):]
    if not n:
        continue
    out = HERE / "files" / "Resources" / rel
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(z2.encode("latin-1"))
    files.append("Resources/" + rel)
(HERE / "mod.json").write_text(json.dumps({"mod_format_version": 1, "id": "pits-truce-probe", "name": "Pits Truce Probe",
    "version": "0.1.0", "author": "vkays", "description": "Test only: the Slave Pits thugs and assassins have no targets and no attack AI. Disable after the bot run.",
    "files": files}, indent=2) + "\n")
print(len(files), "cans")
