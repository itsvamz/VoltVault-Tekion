# Turn 5: appraisal agent (LangGraph + LangChain)

Read `CLAUDE.md`, `docs/TECH_PLAN.md` (section "Appraisal agent") and PROGRESS.md. Branch `semifinal`.

## Build

- **Package:** create `apps/api/app/agent/`, using `langgraph` and `langchain-core`. Pin versions. Check whether they install in the Vercel function without numpy. If they do, run the agent in the API. If they don't, run it as a separate service, `apps/agent_service/` (FastAPI), and have the API call it. Record the decision.
- **Graph nodes, as in the plan:**
  1. `gather`: VIN decode, Tekion record, readings.
  2. `read_screen` (optional): an existing attachment goes through the existing reader chain. The technician-confirmed value is the only one used.
  3. `health`: Model H.
  4. `life`: Model L, falling back to the forecast until Turn 7 ships.
  5. `price`: Model P, falling back to the rule until Turn 8 ships.
  6. `explain`: drafts text.
  7. `approve`: `interrupt()` waits for a person.
  8. `send`: writes the outbox only after approval.
- Tools wrap the existing Python functions directly; they are not HTTP calls back into the same API.
- **Branches:**
  - No confirmed reading → the graph ends in `capture_requested` and creates a capture task on the work queue.
  - Out of domain → uses the prior and says so.
  - Rejected or edited offer → back to `price` with the manager's edit and reason, then a re-run.
- **Durable pause:** use the LangGraph checkpointer on the app database (Postgres saver when `DATABASE_URL` is PostgreSQL, SQLite saver locally). A run waiting for approval survives a server restart and resumes exactly where it stopped. Test this by tearing down and recreating the app between the two calls.
- **LLM for text only:**
  - Any OpenAI-compatible endpoint (`AI_BASE_URL`, `AI_CHAT_MODEL`, `AI_API_KEY`), or Anthropic via `langchain-anthropic` if `ANTHROPIC_API_KEY` is set.
  - With no model configured, a deterministic template writes the explanation.
  - The prompt receives only tool outputs.
- **Number-match test:** every number in the explanation must equal, after formatting, a number in the tool outputs. If the LLM draft fails, the run falls back to the template and logs it. Test this with a fake LLM that injects a wrong number.
- **Tracing:** an `agent_runs` and `agent_steps` table (dealer-scoped) stores per-step inputs, outputs, tool calls, model versions, approver, reason and timestamps. Optional LangSmith is controlled by env only.

## Routes

- `POST /api/vehicles/{id}/agent-appraisals` (manager): starts a run.
- `GET /api/agent-appraisals/{run}` returns its state and steps.
- `POST /api/agent-appraisals/{run}/decision` with `{action: accept|edit|reject, amount?, reason}`: requires a reason of at least 10 characters for edit or reject. `accept` writes the immutable decision (with model versions) and then the outbox entry.
- Role checks match the appraisal desk: only managers start runs or decide; sales see nothing.

## UI

An "AI appraisal" panel on the vehicle appraisal desk:
- a step timeline (Gather → … → Send) with each step's status and outputs;
- the drafted offer and explanation, with "Approve", "Edit" and "Reject";
- after approval, "Sent to Tekion outbox".

The dashboard copilot gets a "Drafts waiting for approval" list. Every number carries a "How?" link to its tool.

## Tests

- Graph paths: happy path, no reading, out of domain, reject → re-run, edit, double approval (idempotent), and a restart mid-pause.
- Number-match, role checks, and that the outbox is never written before approval.
- A Playwright journey: start → approve → outbox.

## Acceptance

- [ ] All suites pass. The agent works with and without an LLM key.
- [ ] Commits on `semifinal`. PROGRESS.md updated. `model_registry.json` lists the agent.
