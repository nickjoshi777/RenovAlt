"""Registry of source documents. Add new ones here (or just drop a file into demo/knowledge/)."""
from dataclasses import dataclass
from typing import Optional


@dataclass
class Doc:
    stem: str            # file stem in backend/data/parsed (without .md)
    doc_id: str
    title: str
    jurisdiction: str    # 'federal' | 'hessen'
    doc_type: str
    only_between: Optional[tuple] = None   # (start_marker, end_marker) to index just part of a huge file


REGISTRY = [
    Doc("01_GModG_Gesetz_inkl_Anlage7", "gmodg", "Gebäudemodernisierungsgesetz (GModG) inkl. Anlage 7", "federal", "law"),
    Doc("02_EStG_inkl_35a_35c", "estg", "Einkommensteuergesetz (EStG) §§ 35a, 35c", "federal", "law",
        only_between=("## § 35a ", "## § 36 ")),
    Doc("03_BEG_EM_Foerderrichtlinie_2026-07-17", "beg_em", "BEG EM Förderrichtlinie (2026-07-17)", "federal", "funding"),
    Doc("04_KfW_Merkblatt_458_Heizungsfoerderung_2026-09", "kfw_458", "KfW Merkblatt 458 Heizungsförderung", "federal", "funding"),
    Doc("05_HE-HBO_Handlungsempfehlungen_2024-04", "he_hbo", "Hessische Bauordnung (HBO) – Handlungsempfehlungen", "hessen", "guidance"),
    Doc("06_HDSchG_GVBl_2016_Nr18", "hdschg", "Hessisches Denkmalschutzgesetz (HDSchG)", "hessen", "law"),
    Doc("07_Merkblatt_Bauvorschriften_2026-07", "merkblatt_bau", "Merkblatt Bauvorschriften (Hessen)", "hessen", "guidance"),
]
