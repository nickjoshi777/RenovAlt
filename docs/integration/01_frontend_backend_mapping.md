# Frontend-to-Backend Integration Mapping

Status date: 12.12.2026 · Folder: `RenovAIte_merged` (branch `integration`, based on the team's `UpdatedUI`)

Legend: ✅ implemented and tested · 🟡 implemented, not yet tested end to end · 🔵 proposed (not built) · ❌ missing

## 1. How the frontend talks to the backend today

The frontend is a **Streamlit** app. It does **not** make HTTP/API calls: every screen imports Python
services and calls them directly in the same process. The AI agents (`ai_backend/pipeline`) are reached the
same way, through one bridge module:

```
Streamlit screen ──Python call──▶ services/*.py              (team: SQLite, S3, Gemini, offer engine)
AI agents page   ──Python call──▶ services/agent_bridge.py ──▶ ai_backend/pipeline/orchestrator.py
                                                                 ├─ Planner, Scope, Regulation ──HTTP──▶ Ollama (remote, Tailscale)
                                                                 ├─ Qdrant (embedded, ai_backend/qdrant_data)
                                                                 └─ Cost, Schedule (deterministic Python)
```

A FastAPI layer between Streamlit and the agents is **proposed** (section 4), pending the architecture decision.

## 2. Screen inventory

| # | Screen | Purpose | User inputs / actions | Backend logic called (today) | Status |
|---|---|---|---|---|---|
| 1 | Login / Register | Accounts | email, password, full name; Sign in / Create account | `auth_service.login_user`, `register_user` (SQLite + optional S3 sync) | ✅ (team tests) |
| 2 | Projects dashboard | List, create, open, edit, delete projects; 5-step journey | "What do you want to renovate?", description, scope chips; Edit / Delete | `project_service`, `question_relevance.suggested_scope`, `questionnaire_service.save_scope`, `documents_service.load_documents` | 🟡 |
| 3 | Assistant (chat) | Project chat, voice messages, suggested questions | chat input, voice, attachments | `chat_service`, `gemini_service.generate_chat_response_stream`, `transcribe_audio`, `suggestion_service`, `summary_service` | 🟡 (needs Gemini key) |
| 4 | My building | Building data, room questions, room photo (required) | building form, questionnaire (select / multiselect / number / text / photo upload), custom questions | `building_service.save_building_details`, `questionnaire_service.save_questionnaire_answers`, `chat_service.save_attachment_locally`, `s3_storage_service` | 🟡 |
| 5 | Renovation plan | 3 offers (Budget / Balanced / Premium), prices, BEG grant, before/after image, brief download, choose offer, email | Try again, View larger, Download brief, Choose this offer | `plan_service.build_offers` → `deterministic_engine` + `offer_catalog`; `offer_images_service.request_offer_image` (Gemini, 3 parallel); `email_service.send_email` | ✅ offers (team tests) · 🟡 images |
| 6 | **AI agents** (new) | Runs the PydanticAI workflow on the project data | Run AI agents, Re-check | `agent_bridge.to_room_request` → `agent_bridge.run_agents` → `orchestrator.run` | 🟡 bridge tested offline; full run pending (remote Ollama offline) |
| 7 | Documents and offers | Chosen offer, quotes compared after funding | select document, download, "Use this offer in plan" | `documents_service`, `plan_service.offer_after_funding` | 🟡 |
| 8 | 6-step intake wizard | Older detailed intake (user, building, room, now, dream, guardrails) | step forms, Save | `validators`, `data_export`, `storage_prep_service`, `s3_storage_service` | 🟡 (team tests) |

States handled by the frontend: missing building data / dream answers / photo ("Go to My building"),
missing Gemini key, image "Try again", busy logo while processing. The AI agents page adds: model-server
status line, live agent timeline, error message if a run fails.

## 3. Data contract: frontend project → agent request

`services/agent_bridge.to_room_request(project, building, answers)` → `RoomRequest` (Pydantic, validated).

| RoomRequest field | Taken from (frontend) | Rule |
|---|---|---|
| `building_type` | `building.building_type` | Apartment / Multi-family → `Flat`, otherwise `House` |
| `building_age` | `building.year_built` | < 1990 → `Old (before 1990)`; unknown → Old (cautious) |
| `occupancy` | — | not asked by the frontend → `People living in it` (assumption) |
| `tenure` | `building.ownership_role` | Tenant → `Rented`, otherwise `Own` |
| `city` | `building.city` | default `Frankfurt am Main` |
| `room_name` | `project.project_name` | |
| `floor_area` | `now_twin.now_floor_area` via `compute_renovation_plan` | same value the offers use; clamped to 3.5–99 m² |
| `ceiling_height_m` | `now_twin.now_ceiling_height` | default 2.5 m |
| `windows_count` | `now_twin.now_window_count` | default 1 |
| `window_type`, `heating` | now_twin answers mentioning window / heat | keyword match, else "Not sure" |
| `query` | description + `dream_scope` + other `dream_*` answers | joined into one sentence for the Scope agent |
| `budget_eur` | `dream_twin.dream_budget_scope` | `plan_service.budget_limit`, only if ≥ €500 |

Output: `(answer: str, deps.results, steps, events)` — `results` holds `plan`, `scope`, `regulations`,
`passages`, `grant`, `notice`, `cost`, `budget`, `schedule`, `skipped`.

## 4. Proposed API contracts (🔵 not built — needs decision 1: add FastAPI?)

| Endpoint | Method | Request | Response | Logic | Used by screen |
|---|---|---|---|---|---|
| `/health` | GET | — | `{ollama_ok, model, model_ok, index_chunks}` | `agent_bridge.backend_status` | 6 |
| `/api/agents/run` | POST | `RoomRequest` (JSON) | `AgentRunResponse {answer, plan, scope, regulations, cost, schedule, skipped, events}` | `orchestrator.run_async` | 6 |
| `/api/offers` | POST | `{now_twin, dream_twin, building, project_name, description}` | `OfferSet` (3 offers) | `plan_service.build_offers` | 5 |
| `/api/offers/{key}/image` | POST | photo (multipart) + change text | image bytes / job status | `offer_images_service` | 5 |
| `/api/regulations/search` | GET | `q`, `k`, `jurisdiction` | passages with source, section, page, score | `rag.search` | 6 (evidence) |

Errors: `422` invalid input (Pydantic), `503` model server unreachable, `504` agent timeout,
`500` unexpected — always `{code, message}` (pattern already used in the `api/` prototype).

## 5. Agent dependency map (input to the parallel-execution work)

```
RoomRequest
   ├─▶ Planner (LLM) ─┐
   └─▶ Scope (LLM) ───┴─▶ jobs ─┬─▶ Regulation: search (Qdrant) ─▶ translate passages (LLM ×4)
                                ├─▶ grant + tenant notice (code, reads stored documents)
                                │        └─▶ Cost (code) ─▶ budget loop ─▶ Schedule (code)
                                └─▶ Image (Gemini, cloud) — independent of all of the above
```

Measured constraint (10.12.2026): the remote Ollama serves **one request at a time** and Mistral uses
4.2 of 5.1 GB GPU memory, so LLM calls cannot run faster in parallel. Real candidates: Gemini image
alongside the Ollama chain, cost/schedule before the translations, translation cache, one batched
embedding call. To be measured before/after — no improvement is claimed yet.

## 6. Open items

| Item | Status |
|---|---|
| Full AI-agents run from the merged app | pending: remote Ollama offline on 12.12. |
| Two cost engines (team `deterministic_engine` vs. `ai_backend` `cost_agent`) give different prices | decision 2 |
| Two image implementations (team `offer_images_service` vs. `ai_backend` `image_agent`) | decision 3 (agents page does not request images) |
| FastAPI layer | decision 1 |
| PydanticAI tools in the main pipeline | none registered yet ("tools: 0") |
| Risk agent "Before you start" (`ai_backend/pipeline/risk_agent.py`) | 🟡 built 12.12.2026: 8 rules in code on twin data (year built, floor covering, defects, jobs, description) with hand-checked citations: GefStoffV § 5a; TRGS 519 (asbestos); TRGS 521 (old mineral wool); TrinkwV § 17 (lead pipes); HBO Anlage zu § 63 (load-bearing walls); UBA mould guide 2024. PydanticAI wording agent with output validator + `ModelRetry`. 22 offline tests pass (rules real, LLM mocked with `FunctionModel`). Lead-pipe rule uses our own assumption 'built before 1990' (TrinkwV names no year). Not yet run against the real model. Shown on the AI agents page (works without Ollama). |
| Risk levels (`ai_backend/pipeline/risk_matrix.py`) | 🟡 12.12.2026: hazards scored with the DGUV/IFA "Risikomatrix nach Nohl" (09/2020, cells copied from the published image; likelihood × harm → low/medium/high). Mould scored with UBA Schimmelleitfaden 2024 Tabelle 8 (category 1/2/3 by size), using a new optional twin question `now_mould_size` (services/questionnaire_service.py + question_relevance.py). Legal duties and tips are not scored. Likelihood and harm per rule are our documented judgement. Asbest-Richtlinie (Fassung 1996, from DGUV Information 201-050, PDF pp. 1–23 only) added to `knowledge/`, not yet embedded; its Hessen adoption status was not checked. 80 tests pass. |
| Parallel steps (`PARALLEL_STEPS`, default on) | 🟡 12.12.2026: three independent spots run at the same time, everything else keeps the same sequential order: (1) the Gemini image starts at once (it needs only the checkbox and the photo) and its result is collected at its usual step 4; (2) the regulation agent translates its legal passages together (`asyncio.gather`, order of findings kept); (3) risk wording (4b) and cost advisor (4c) run together. `PARALLEL_STEPS=0` in `ai_backend/.env` switches back to fully sequential. Per-step seconds are stored in `results['timings']`. Proven only with mocked agents (tests/test_parallel.py: about 2.1 s sequential vs 1.1 s parallel with fake delays). Real speed-up for (2) and (3) depends on how many requests the Ollama server processes at once (`OLLAMA_NUM_PARALLEL`); not measured, Ollama unreachable. 84 tests pass. |
| New sources in `ai_backend/knowledge/` (6 documents: GefStoffV, TRGS 519, UBA mould guide, HBO Oct 2025, TrinkwV 2023, TRGS 521; 692 chunks) | 🟡 files added; not yet embedded in Qdrant (needs bge-m3 on the remote Ollama: run `build_index.py` with the app closed) |
| Duplicate `kfw_merkblatt_458_heizung_privat` (same text as `kfw_458`) | ✅ moved to `ai_backend/knowledge_archive/` (not indexed); its chunks are removed at the next `build_index.py` |
| HBO version | newest consolidated official text found: ministry reading version, October 2025; check for 2026 amendments before the final presentation |
| Old wiring / electrics risk rule | ❌ not built: no source document in the knowledge base yet |
