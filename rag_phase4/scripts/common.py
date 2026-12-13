from __future__ import annotations
import hashlib, json, re
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parents[1]
DATA = PACKAGE_ROOT / "data"
ARTIFACTS = PACKAGE_ROOT / "artifacts"
STOPWORDS = set("a an the and or but if then than to of in on at for from by with about is are was were be been being do does did can could should would may might will what where when which who why how i me my mine we our you your it this that these those into onto up down out as not no yes please tell show find get use open view see want need have has had it there".split())
SYNONYMS = {
 "fundus":"retinal retina screening image upload", "retina":"retinal screening", "scan":"screening retinal image",
 "history":"records trends health history", "book":"booking appointment schedule visit", "visit":"appointment consultation",
 "meds":"medication prescriptions adherence", "medicine":"medication prescriptions", "medicines":"medication prescriptions",
 "taken":"dose adherence medication", "snooze":"dose medication adherence", "calibration":"equipment service calibration",
 "doctor":"clinician provider doctor", "hospital":"facility hospital provider", "admin":"superadmin verification governance audit",
 "sidebar":"navigation menu drawer", "menu":"navigation drawer", "blur":"vision simulator blur effect",
 "lens":"glasses contact lens prescription vault", "qr":"health card sharing secure code", "sync":"offline synchronization pending actions",
 "privileges":"hospital doctor privileges clinical authority", "watchlist":"bookmark saved case follow up",
 "reconcile":"medication reconciliation review", "equipment":"eye equipment device lifecycle service calibration",
}

def normalize(text: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", (text or "").lower()))

def tokens(text: str) -> list[str]:
    out=[]
    for tok in normalize(text).split():
        if tok in STOPWORDS: continue
        out.append(tok)
        if tok in SYNONYMS: out.extend(x for x in normalize(SYNONYMS[tok]).split() if x not in STOPWORDS)
    return out

def load_json(path: Path): return json.loads(path.read_text(encoding="utf-8"))
def write_json(path: Path, value):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(value,indent=2,ensure_ascii=False),encoding="utf-8")
def normalized_source_text(path: Path) -> str:
    return path.read_text(encoding="utf-8",errors="replace").replace("\r\n","\n").replace("\r","\n").lstrip("\ufeff").rstrip("\n")
def sha256_text(text: str) -> str: return hashlib.sha256(text.encode("utf-8")).hexdigest()
def load_documents(): return load_json(DATA/"app_help_documents.json")["documents"]
