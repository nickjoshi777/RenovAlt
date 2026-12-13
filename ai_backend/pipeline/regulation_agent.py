"""Regulation agent.

1. Build several GERMAN search queries, ONE PER TOPIC (each work item, tenancy, permit, grants/tax).
   A single mixed query let grant pages crowd out e.g. the tenant rent-increase law.
2. Retrieve passages from Qdrant per topic, drop table fragments and duplicates, merge round-robin so
   every topic gets slots.
3. A Pydantic AI agent (qwen2.5:3b) TRANSLATES each passage into English. Translation, not interpretation:
   in testing the 3B model invented rules when asked to reason about legal text, but translates faithfully.
   Citations (document, section, page) are copied from stored metadata by code, never written by the LLM.
   If the LLM fails, the German passage itself is shown."""
from pydantic_ai import Agent
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.providers.ollama import OllamaProvider

import re

import asyncio

from pipeline import config, cost_agent, dbg, rag
from pipeline.config import KNOWLEDGE_DIR, LLM_MODEL, OLLAMA_URL, PARSED_DIR
from pipeline.documents import REGISTRY
from pipeline.schemas import Finding, Grant, Notice, RegulationReport, RoomRequest

_agent: Agent | None = None
MAX_PASSAGES = 4

# work item -> German search terms matching the law / guideline texts
DE_TERMS = {
    "windows": "Fenster Austausch Wärmeschutz Wärmedurchgangskoeffizient Anforderungen",
    "painting": "Anstrich Innenausbau Instandhaltung genehmigungsfrei Bauordnung",
    "flooring": "Fußboden Bodenbelag Schallschutz Wärmeschutz Instandhaltung",
    "heating": "Heizung Heizungsanlage Austausch erneuerbare Energien Heizungsförderung",
    "insulation": "Dämmung Wärmedämmung Gebäudehülle Anforderungen",
    "lighting": "Elektroinstallation Beleuchtung Brandschutz",
    "ceiling": "Decke Deckenverkleidung Brandschutz Schallschutz Instandhaltung",
    "plaster": "Putz Innenputz Instandhaltung genehmigungsfrei Bauordnung",
    "doors": "Innentür Tür Austausch Brandschutz Rettungsweg genehmigungsfrei",
    "wardrobe": "Einbauschrank Innenausbau genehmigungsfrei Bauordnung",
    "bathroom": "Bad Sanitär Wasserinstallation Abwasser Badumbau Umbau Wohnung Genehmigung",
    "kitchen": "Küche Umbau Gasinstallation Elektroinstallation Lüftung Abluft",
}
TENANT_DE = "Modernisierungsmaßnahmen Mieter Vermieter Duldung Ankündigung Mieterhöhung nach Modernisierung Miete"
PERMIT_DE = "Genehmigung Baugenehmigung genehmigungsfreie Vorhaben Bauordnung Hessen"
GRANT_DE = "Förderung Zuschuss Kredit Einzelmaßnahmen Antrag Voraussetzungen Wohngebäude"
TAX_DE = "Steuerermäßigung Handwerkerleistungen energetische Maßnahmen Eigentümer"
HERITAGE_DE = "Denkmalschutz Genehmigung Denkmal Kulturdenkmal"

TENANT_WORDS = ("rent", "landlord", "tenant", "miete", "vermieter", "mieter", "lease")


def _get_agent() -> Agent:
    global _agent
    if _agent is None:
        model = OpenAIChatModel(LLM_MODEL, provider=OllamaProvider(base_url=f"{OLLAMA_URL}/v1"))
        _agent = Agent(
            model,
            instructions=(
                "Translate the German legal text into plain English. Translate faithfully; do not add, explain "
                "or interpret anything. Output only the translation, at most 3 sentences."
            ),
            model_settings={"temperature": 0, "max_tokens": 250},
        )
    return _agent


def german_queries(room: RoomRequest, focus: str = "", items: list[str] | None = None) -> list[tuple[str, str]]:
    """[(topic label, German query), ...], most important first.
    `items` = the jobs found by the Scope agent (keyword matching only if it is not given)."""
    text = f"{room.query} {focus}".lower()
    if items is None:
        items = cost_agent.detect_items(text, cost_agent._catalog())
    queries: list[tuple[str, str]] = []
    if room.tenure == "Rented" or any(w in text for w in TENANT_WORDS):
        queries.append(("Tenancy", TENANT_DE))
    for i in items:
        if i in DE_TERMS:
            queries.append((i.capitalize(), DE_TERMS[i]))
    if any(w in text for w in ("permit", "approval", "allowed", "allow", "genehmig")) or not queries:
        queries.append(("Permit", PERMIT_DE))
    if any(w in text for w in ("heritage", "denkmal", "listed")):
        queries.append(("Heritage", HERITAGE_DE))
    if any(w in text for w in ("grant", "subsid", "fund", "förder", "loan")) or room.tenure == "Own":
        queries.append(("Grants", GRANT_DE))
    if any(w in text for w in ("tax", "steuer")):
        queries.append(("Tax", TAX_DE))
    return queries


def _is_table(text: str) -> bool:
    lines = [ln for ln in text.splitlines() if ln.strip()]
    return bool(lines) and sum(ln.lstrip().startswith("|") for ln in lines) / len(lines) > 0.5


def _clean(text: str) -> str:
    """Flatten Docling table rows ('| 63 | Zu § 63 ... |') into readable text. Several HBO rules (e.g. which
    works need no building permit) are stored as tables, so dropping tables would drop real answers."""
    out = []
    for n, line in enumerate(text.splitlines()):
        if "Nichtamtliches Inhaltsverzeichnis" in line or (n > 0 and line.startswith("## ")):
            continue                                   # website boilerplate / repeated headings
        if line.lstrip().startswith("|"):
            cells, seen = [], set()
            for c in line.strip().strip("|").split("|"):
                c = " ".join(c.split())
                if c and not set(c) <= set("-: ") and c not in seen:
                    seen.add(c)
                    cells.append(c)
            if cells:
                out.append(" — ".join(cells))
        elif line.strip():
            out.append(line)
    return "\n".join(out)


def _usable(text: str) -> bool:
    """Keep passages that are mostly words; drop number tables, empty fragments and tiny scraps."""
    letters = sum(ch.isalpha() for ch in text)
    return len(text) >= 120 and letters / max(len(text), 1) > 0.6


def _norm(text: str) -> str:
    return "".join(text.lower().split())[:120]


def _type_label(p: dict) -> str:
    return {"funding": "Grant / funding rule", "law": "Law", "guidance": "Official guidance"}.get(p["doc_type"], "Source")


def retrieve(room: RoomRequest, focus: str = "", items: list[str] | None = None) -> list[dict]:
    """Per-topic search, merged round-robin; each passage is tagged with the topic that found it."""
    text = f"{room.query} {focus}".lower()
    if items is None:
        items = cost_agent.detect_items(text, cost_agent._catalog())
    wants_heating = "heating" in items
    per_topic: list[list[dict]] = []
    for topic, q in german_queries(room, focus, items):
        hits = rag.search(q, k=8) + rag.search(q, k=4, jurisdiction="hessen")
        hits = [{**h, "text": _clean(h["text"]), "found_by": topic} for h in hits
                if wants_heating or h["doc_id"] not in ("kfw_458", "kfw_merkblatt_458_heizung_privat")]
        hits = [h for h in hits if _usable(h["text"])]
        per_topic.append(sorted(hits, key=lambda h: -h["score"]))

    seen, merged = set(), []
    for rank in range(8):
        for hits in per_topic:
            if rank < len(hits):
                p = hits[rank]
                key = _norm(p["text"])
                if key not in seen:
                    seen.add(key)
                    merged.append(p)
            if len(merged) >= MAX_PASSAGES:
                return merged
    return merged


GRANT_APPLIES_TO = ["windows", "insulation"]      # BEG 'Gebäudehülle' (building envelope) work in our price list


MODERNISATION_ITEMS = ["windows", "insulation", "heating", "bathroom", "kitchen"]   # 'Modernisierung' in tenancy law
_NUMBER_WORDS = {"ein": 1, "einen": 1, "zwei": 2, "drei": 3, "vier": 4, "sechs": 6}


def find_notice(room: RoomRequest, items: list[str], log=None) -> Notice | None:
    """Tenant protection: how long BEFORE the start must the landlord announce modernisation work?
    Read from the stored BGB text (section 555c) with a regex, NO LLM: the document's own number.
    Only relevant for tenants and for modernisation-type work, otherwise None. The Schedule agent uses it."""
    log = log or (lambda title, detail="": None)
    work = [i for i in items if i in MODERNISATION_ITEMS]
    if room.tenure != "Rented" or not work:
        return None
    md = (KNOWLEDGE_DIR / "bgb_modernisierung_555b_559.md").read_text(encoding="utf-8")
    # The text says: "... spätestens drei Monate vor ihrem Beginn in Textform anzukündigen"
    m = re.search(r"spätestens (\w+) Monate? vor ihrem Beginn", md)
    if not m or m.group(1).lower() not in _NUMBER_WORDS:
        return None
    notice = Notice(months=_NUMBER_WORDS[m.group(1).lower()], source="BGB (Modernisierung §§ 555b-559d)",
                    section="§ 555c Ankündigung von Modernisierungsmaßnahmen")
    log(f"Notice period found: {notice.months} months", f"Read from {notice.source}, {notice.section}. Handed to the Schedule agent.")
    return notice


def find_grant(room: RoomRequest, log=None, items: list[str] | None = None) -> Grant | None:
    """Find the federal BEG EM base grant for building-envelope work (windows, insulation) in the stored
    BEG document and hand it to the Cost agent. Plain text lookup + regex, NO LLM, so the percentage is the
    document's own number. Only owners can apply (tenants cannot), so tenants get None."""
    log = log or (lambda title, detail="": None)
    if items is None:
        items = cost_agent.detect_items(room.query, cost_agent._catalog())
    wanted = [i for i in items if i in GRANT_APPLIES_TO]
    if room.tenure != "Own" or not wanted:
        return None
    doc = next(d for d in REGISTRY if d.doc_id == "beg_em")
    md = (PARSED_DIR / f"{doc.stem}.md").read_text(encoding="utf-8")
    # The funding-rate table in §8.4.1 has a row like:  | Gebäudehülle | 15 % | 5 % | ...
    m = re.search(r"\|\s*Gebäudehülle\s*\|\s*(\d+)\s*%", md)
    if not m:
        return None
    grant = Grant(rate=int(m.group(1)) / 100, applies_to=wanted, source=doc.title,
                  section="8.4.1 Fördersätze Einzelmaßnahme (Gebäudehülle)",
                  note="Base rate only. Bonuses and eligibility conditions (e.g. apply BEFORE starting work, "
                       "specialist company) are in the document.")
    log(f"Grant found: {int(grant.rate * 100)} % for {', '.join(wanted)}",
        f"Read from {grant.source}, {grant.section}. Handed to the Cost agent.")
    return grant


async def check(room: RoomRequest, focus: str = "", log=None,
                items: list[str] | None = None) -> tuple[RegulationReport, list[dict]]:
    """Returns (report, retrieved_passages). Passages are kept so the UI can show the evidence.
    `log(title, detail)` is called at every step so the UI can show the agent working.
    `items` = the jobs found by the Scope agent."""
    log = log or (lambda title, detail="": None)
    log("Step 1: build one German search query per topic",
        "\n".join(f"{t}: {q}" for t, q in german_queries(room, focus, items)))
    passages = retrieve(room, focus, items)
    log(f"Step 2: Qdrant vector search (bge-m3 embeddings) -> {len(passages)} passages kept",
        "\n".join(f"{p['title']} · {p['section']} · p.{p['page']} · score {p['score']} · found by {p['found_by']}"
                  for p in passages))
    # ===== BREAKPOINT 6 (debug mode): inside the REGULATION agent. ======================================
    # `passages` = the law/guideline passages Qdrant returned (with document, section, page, score).
    # Next, the LLM only translates them; the citations come from this stored data, never from the LLM.
    if dbg.attached():
        breakpoint()
    async def translate(n: int, p: dict) -> Finding:
        body = p["text"].split("\n", 1)[-1][:500]
        if not config.PARALLEL_STEPS:
            log(f"Step 3.{n}: LLM {LLM_MODEL} translates passage {n}/{len(passages)} (translation only, no legal reasoning)",
                body[:300])
        try:
            statement = str((await _get_agent().run(body)).output).strip()
        except Exception as exc:
            print(f"[regulation_agent] translation failed: {type(exc).__name__}: {str(exc)[:200]}", flush=True)
            statement = body[:260].replace("\n", " ") + " ... (German original, translation failed)"
        log(f"Step 3.{n} done", statement[:300])
        return Finding(topic=f"{p['found_by']} · {_type_label(p)}", statement=statement,
                       source=p["title"], section=p["section"], page=p["page"])

    # The passages do not depend on each other. PARALLEL: all translation requests are sent together and the
    # results are put back in the original order (gather keeps the order). Otherwise one after another.
    if config.PARALLEL_STEPS:
        log(f"Step 3: LLM {LLM_MODEL} translates {len(passages)} passages in parallel (translation only, no legal reasoning)")
        findings = list(await asyncio.gather(*(translate(n, p) for n, p in enumerate(passages, 1))))
    else:
        findings = [await translate(n, p) for n, p in enumerate(passages, 1)]
    return (RegulationReport(
        findings=findings,
        caveat="Passages are retrieved by similarity and translated by a small local model. Whether a rule "
               "applies to you still needs checking against the cited source. Informational only, not legal advice."),
        passages)
