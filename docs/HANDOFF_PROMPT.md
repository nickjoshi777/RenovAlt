I am the Product Manager of our one-month university project RenovAIte (AI room-renovation assistant). Act as a senior full-stack / PydanticAI developer and technical project coordinator. Continue the work from a previous session. Read this whole message first.

## Where we are
Working folder: `E:\Frankfurt UAS\Winter 26-27\Project\RenovAIte_merged` (work ONLY here).
- It is a local git copy of the team repo github.com/nickjoshi777/RenovAlt, branch `UpdatedUI` (Streamlit frontend by Nikhil Joshi), now on local branch `integration`. The origin remote was removed on purpose.
- My PydanticAI agent pipeline was copied into `ai_backend/`: `pipeline/` (planner, scope_agent, regulation_agent, cost_agent, schedule_agent, image_agent, orchestrator, rag), `data/` (cost_catalog.json, schedule_rules.json), `knowledge/` + `parsed/` (German law documents + Docling Markdown), `qdrant_data/` (its own embedded Qdrant copy, 1,269 chunks, bge-m3), `.env` (git-ignored).
- New files that connect them: `services/agent_bridge.py` (frontend project -> `RoomRequest` -> `orchestrator.run`) and `views/agents_view.py` (new workspace page "AI agents"). Only change to team code: 7 lines in `views/chat_view.py` to add that page.
- Read `docs/integration/01_frontend_backend_mapping.md` first: screen inventory, data contract, proposed API, agent dependency map, open items.

## How to run
- Python: `E:\Frankfurt UAS\Winter 26-27\Project\renovalte\backend\.venv\Scripts\python.exe` (has streamlit, pydantic-ai-slim 2.71, qdrant-client, google-genai, boto3; NOT fastapi, NOT pytest).
- App: `<python> -m streamlit run main.py --server.port 8502` from the merged folder. Port 8501 is my old demo (`renovalte/backend/demo`) — do not use it, do not touch that folder.
- Team tests: `<python> -m unittest discover -s tests` (22 tests, all passed on 12.12.2026).

## Remote LLM
- The LLM runs in Ollama on my friend's laptop over Tailscale. Address and model are set only in `ai_backend/.env` (`OLLAMA_URL`, `LLM_MODEL`, `EMBED_MODEL=bge-m3`). Never hardcode the IP; `.env.example` has placeholders.
- Measured: qwen3.5:9b too slow (planner step 318 s, 3.4 tokens/s, half on CPU). mistral:latest: full request 55–67 s (3 real tests on 10.12.), weaker German→English translation. Ollama serves one request at a time, so parallel LLM calls do not speed up.
- The friend's laptop often goes offline. Check `curl.exe http://<host>:11434/api/tags` before any live test.

## Facts found in the code (do not overstate in docs)
- Only planner, scope and regulation (translation) use an LLM via PydanticAI. Cost and Schedule are deterministic Python; Image calls Gemini directly. No PydanticAI tools are registered in the pipeline ("tools: 0").
- There are two cost engines (team `services/deterministic_engine.py` + `plan_service`/`offer_catalog`, used by Renovation plan; and `ai_backend/pipeline/cost_agent.py`, used by AI agents) — prices differ.
- Two image implementations (team `services/offer_images_service.py`, 3 parallel + cached; `ai_backend/pipeline/image_agent.py`). The AI agents page does not request images.
- The older `renovalte/api/` FastAPI prototype (e5-small embeddings, llama3.2:3b) is separate and not used.
- Privacy: the GitHub repo contains real user data in `data/users/` (emails, chats, voice recordings). Flag it, do not change it without asking.

## Open decisions (ask me before acting on them)
1. Add a FastAPI layer between Streamlit and the agents? (recommended: yes)
2. Single cost engine? (recommended: team `deterministic_engine`)
3. Which image code stays? (recommended: team `offer_images_service`)
4. LLM model? (recommended: mistral for demos)
5. Who are Group Member 1 and 2 and what does each own?

## Next steps (plan)
1. When the friend's Ollama is online: run the AI agents page / bridge end to end and record real timings.
2. After my decisions: FastAPI (`/health`, `/api/agents/run`), PydanticAI tools for cost/schedule/search, merge cost engines, parallel stage (Gemini image alongside the Ollama chain, translation cache, batched embeddings) with before/after measurements, connect Streamlit to the API.
3. Tests (label mocked vs. real integration clearly), notebooks with real outputs, PM folder (backlog, sprint plan, sprint reviews, team matrix, dashboard), professor presentation docs with diagrams.

## Rules
Inspect before modifying; preserve working code; no LangChain; keep PydanticAI, Qdrant, Ollama, Streamlit; no hardcoded secrets; never invent test results, progress or team contributions; never present proposed features as implemented; no git commit or push unless I explicitly say so; ask before destructive or major architectural changes; keep me informed of every major decision, blocker and completed feature. Work step by step.

Start by confirming you have read `docs/integration/01_frontend_backend_mapping.md`, check whether the remote Ollama is reachable, and tell me what you will do next.
