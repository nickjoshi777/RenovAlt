# Documents and offers (quotes, invoices, certificates)
"""
Stores uploaded quotes, invoices and certificates for a project.

- Files go to the project's attachments/ folder (local + S3).
- The index lives in documents.json next to the other project JSON files (local + S3):
  {"documents": [...], "selected_offers": {measure_key: document_id},
   "plan_offer": {"key", "photo", "cost_min", "cost_max"}}
  plan_offer is our own estimate the user chose on Renovation plan; selected_offers are real quotes.
- read_document_with_ai() asks Gemini to pull the key figures out of a PDF or photo;
  those values stay "Read · confirm values" until the user confirms them.
"""

import base64
import json
import os
import re
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from services.chat_service import get_project_directory, save_attachment_locally
from services.i18n import t
from services.s3_storage_service import (
    get_aws_config,
    get_s3_chat_prefix,
    get_s3_object,
    put_s3_object,
    save_attachment_to_s3,
)

_S3_CHECKED: set = set()

DOC_TYPES = ["Quote", "Invoice", "Certificate", "Other"]  # stored values, stay English

# Measures a document can be linked to (keys match services/plan_service.py).
MEASURE_LABELS = {
    "windows": "Replace windows",
    "walls": "Walls & paint",
    "flooring": "New floor",
    "heating": "Heating",
    "lighting": "Lighting & electrics",
    "storage": "Storage & built-ins",
    "building": "Building data",
    "other": "Other",
}


def doc_type_label(doc_type: str) -> str:
    """A document type (stored in English) in the chosen language."""
    shown = {"Quote": t("Quote"), "Invoice": t("Invoice"), "Certificate": t("Certificate"), "Other": t("Other")}
    return shown.get(doc_type, doc_type or t("Other"))


def measure_label(measure: str) -> str:
    """The name of a measure key (see MEASURE_LABELS) in the chosen language."""
    shown = {
        "windows": t("Replace windows"),
        "walls": t("Walls & paint"),
        "flooring": t("New floor"),
        "heating": t("Heating"),
        "lighting": t("Lighting & electrics"),
        "storage": t("Storage & built-ins"),
        "building": t("Building data"),
        "other": t("Other"),
    }
    return shown.get(measure, measure or t("Other"))


def _index_path(user_email: str, project_number: int, project_name: str) -> str:
    return os.path.join(get_project_directory(user_email, project_number, project_name), "documents.json")


def _s3_key(user_email: str, project_number: int, project_name: str) -> str:
    return f"{get_s3_chat_prefix(user_email, project_number, project_name)}documents.json"


def load_documents(user_email: str, project_number: int, project_name: str, check_s3: bool = True) -> Dict[str, Any]:
    path = _index_path(user_email, project_number, project_name)
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                data.setdefault("documents", [])
                data.setdefault("selected_offers", {})
                return data
        except Exception as err:
            print(f"[DOCUMENTS] Could not read index: {err}")
    cfg = get_aws_config() if check_s3 else {}
    if cfg.get("is_configured") and cfg.get("bucket_name") and path not in _S3_CHECKED:
        _S3_CHECKED.add(path)  # a missing index is looked up in S3 only once per server run
        try:
            raw = get_s3_object(cfg["bucket_name"], _s3_key(user_email, project_number, project_name))
            if raw:
                data = json.loads(raw.decode("utf-8"))
                _write(user_email, project_number, project_name, data, sync=False)
                return data
        except Exception as err:
            print(f"[DOCUMENTS] S3 fetch notice: {err}")
    return {"documents": [], "selected_offers": {}}


def _write(user_email: str, project_number: int, project_name: str, data: Dict[str, Any], sync: bool = True) -> None:
    path = _index_path(user_email, project_number, project_name)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    if not sync:
        return
    cfg = get_aws_config()
    if cfg.get("is_configured") and cfg.get("bucket_name"):
        try:
            put_s3_object(cfg["bucket_name"], _s3_key(user_email, project_number, project_name),
                          json.dumps(data, indent=2, ensure_ascii=False).encode("utf-8"), "application/json")
        except Exception as err:
            print(f"[DOCUMENTS] S3 sync notice: {err}")


def add_document(
    user_email: str,
    project_number: int,
    project_name: str,
    file_bytes: bytes,
    filename: str,
    mime_type: str,
    fields: Dict[str, Any],
) -> Dict[str, Any]:
    local = save_attachment_locally(user_email, project_number, project_name, file_bytes, filename)
    stored_name = os.path.basename(local)
    try:
        save_attachment_to_s3(user_email, project_number, project_name, file_bytes, stored_name, mime_type)
    except Exception as err:
        print(f"[DOCUMENTS] S3 upload notice: {err}")

    doc = {
        "id": uuid.uuid4().hex[:12],
        "filename": filename,
        "stored_name": stored_name,
        "mime_type": mime_type,
        "uploaded_at": datetime.now(timezone.utc).isoformat(),
        "doc_type": "Other",
        "measure": "other",
        "supplier": "",
        "amount_eur": None,
        "labour_eur": None,
        "uw_value": None,
        "confirmed": False,
    }
    doc.update({k: v for k, v in fields.items() if k in doc})
    data = load_documents(user_email, project_number, project_name)
    data["documents"].append(doc)
    _write(user_email, project_number, project_name, data)
    return doc


def update_document(user_email: str, project_number: int, project_name: str, doc_id: str, fields: Dict[str, Any]) -> None:
    data = load_documents(user_email, project_number, project_name)
    for doc in data["documents"]:
        if doc["id"] == doc_id:
            doc.update(fields)
    _write(user_email, project_number, project_name, data)


def delete_document(user_email: str, project_number: int, project_name: str, doc_id: str) -> None:
    data = load_documents(user_email, project_number, project_name)
    data["documents"] = [d for d in data["documents"] if d["id"] != doc_id]
    data["selected_offers"] = {k: v for k, v in data["selected_offers"].items() if v != doc_id}
    _write(user_email, project_number, project_name, data)


def select_offer(user_email: str, project_number: int, project_name: str, measure: str, doc_id: Optional[str]) -> None:
    data = load_documents(user_email, project_number, project_name)
    if doc_id:
        data["selected_offers"][measure] = doc_id
    else:
        data["selected_offers"].pop(measure, None)
    _write(user_email, project_number, project_name, data)


def choose_plan_offer(user_email: str, project_number: int, project_name: str, offer: Dict[str, Any]) -> None:
    """Remembers which offer from Renovation plan the user wants (see "plan_offer" at the top)."""
    data = load_documents(user_email, project_number, project_name)
    data["plan_offer"] = offer
    _write(user_email, project_number, project_name, data)


def document_path(user_email: str, project_number: int, project_name: str, doc: Dict[str, Any]) -> str:
    return os.path.join(get_project_directory(user_email, project_number, project_name),
                        "attachments", doc.get("stored_name", ""))


def quotes_by_measure(data: Dict[str, Any]) -> Dict[str, List[Dict[str, Any]]]:
    out: Dict[str, List[Dict[str, Any]]] = {}
    for d in data.get("documents", []):
        if d.get("doc_type") == "Quote" and d.get("amount_eur"):
            out.setdefault(d.get("measure", "other"), []).append(d)
    return out


def _to_float(value: Any) -> Optional[float]:
    if value in (None, ""):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = re.sub(r"[^\d,.\-]", "", str(value))
    if "," in text and "." in text:
        text = text.replace(".", "").replace(",", ".") if text.rfind(",") > text.rfind(".") else text.replace(",", "")
    elif "," in text:
        text = text.replace(",", ".")
    try:
        return float(text)
    except ValueError:
        return None


def read_document_with_ai(file_bytes: bytes, mime_type: str) -> Dict[str, Any]:
    """
    Asks Gemini to read a quote/invoice/certificate. Returns any of:
    doc_type, measure, supplier, amount_eur, labour_eur, uw_value. Empty dict on failure.
    """
    try:
        from services.gemini_service import DEFAULT_MODEL, _generate_via_rest, get_gemini_api_key
    except Exception:
        return {}
    key = get_gemini_api_key()
    if not key or not mime_type or not (mime_type == "application/pdf" or mime_type.startswith("image/")):
        return {}

    prompt = (
        "Read this German renovation document. Return ONLY JSON with these keys:\n"
        '{"doc_type": "Quote|Invoice|Certificate|Other", '
        '"measure": "windows|walls|flooring|heating|lighting|storage|building|other", '
        '"supplier": "company name", "amount_eur": total gross amount as number or null, '
        '"labour_eur": labour cost (Lohnkosten/Arbeitskosten) as number or null, '
        '"uw_value": window U-value Uw in W/m²K as number or null}\n'
        "An energy certificate (Energieausweis) is doc_type Certificate with measure building."
    )
    try:
        raw = _generate_via_rest(
            api_key=key,
            contents=[{"role": "user", "parts": [
                {"inline_data": {"mime_type": mime_type, "data": base64.b64encode(file_bytes).decode("ascii")}},
                {"text": prompt},
            ]}],
            system_prompt="You extract figures from documents. Output strictly valid JSON only.",
            model=DEFAULT_MODEL,
        )
        match = re.search(r"\{.*\}", raw or "", re.DOTALL)
        if not match:
            return {}
        parsed = json.loads(match.group(0))
    except Exception as err:
        print(f"[DOCUMENTS] AI read failed: {err}")
        return {}

    result: Dict[str, Any] = {}
    if parsed.get("doc_type") in DOC_TYPES:
        result["doc_type"] = parsed["doc_type"]
    if parsed.get("measure") in MEASURE_LABELS:
        result["measure"] = parsed["measure"]
    if parsed.get("supplier"):
        result["supplier"] = str(parsed["supplier"])[:80]
    for k in ("amount_eur", "labour_eur", "uw_value"):
        v = _to_float(parsed.get(k))
        if v is not None and v >= 0:
            result[k] = v
    return result
