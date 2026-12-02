# EvolveX

Residency tracking, skills, talent-to-demand matching and training planning for **EvolveX**, a fictional
IT services company (10,000 employees, 9 IBUs). All people, clients and projects are synthetic.

*Available* means an employee who isn't allocated to a project. The app shows it as "Available" everywhere; in the
database and the API the status value is still `bench` (with fields such as `bench_aging_days`).

| Stage | Scope | Status |
|---|---|---|
| 1 | Skill taxonomy + synthetic data generator | ✅ |
| 2 | FastAPI backend (auth, roles, residency engine, profiles, talent search) + React: dashboard, explorer, profiles | ✅ |
| 3 | Matching engine, demands (form + live supply check), match pipeline, release approvals | ✅ |
| 4 | Demand assistant chatbot (Gemini + LangGraph, rule-based fallback) alongside the form | ✅ |
| 5 | Training pipeline planner: demand plans, HR approval of over-provisioning, batch calendar, future-need batches, onboarding | ✅ |
| 6 | Upskilling advisor: per-person recommendations, learning paths, self-enrolment, view across all available people | ✅ |
| 7 | Nightly jobs, System page, one-command scripts, Docker, CI | ✅ |

## Layout
```
evolvex/
├── scripts/                 # setup / dev / test / reset-data / build (.ps1 + .sh)
├── Dockerfile, docker-compose.yml, docker/entrypoint.sh
├── .github/workflows/ci.yml
├── data_generator/          # Stage 1 — python -m data_generator.generate
├── data/                    # generated: csv/, evolvex.db, data_report.md
├── backend/
│   ├── app/
│   │   ├── main.py          # FastAPI app, CORS, error mapping, startup migration + residency refresh
│   │   ├── config.py        # env-driven settings (DB path, JWT, demo mode, as-of date)
│   │   ├── db.py            # sqlite3 helpers (swap for Postgres later)
│   │   ├── migrations.py    # idempotent column/index additions
│   │   ├── deps.py          # DB-per-request, current user, role guards
│   │   ├── schemas.py       # request bodies
│   │   ├── routers/         # auth, employees (+ /me), residency, reference (skills, meta, certifications)
│   │   └── services/        # framework-free business logic (unit-tested)
│   │       ├── residency.py # gaps-and-islands residency engine → residency_snapshot
│   │       ├── employees.py # search, 360 profile, self-service skills/certs, HR review
│   │       ├── skills.py    # normaliser: exact → synonym → fuzzy
│   │       └── auth.py      # PBKDF2 passwords, JWT
│   ├── tests/               # test_services.py (logic) + test_api.py (HTTP, needs fastapi+httpx)
│   └── requirements.txt
└── frontend/                # React + Vite (no UI library)
    └── src/ pages/ components/
```

## Run it

**Prerequisites:** Python 3.10+ (3.11/3.12 recommended) and Node.js 18+.

### Quick start with the scripts
| | Windows (PowerShell) | macOS / Linux |
|---|---|---|
| One-time setup (venv, packages incl. the transformer, data, `backend/.env`) | `.\scripts\setup.ps1` (`-NoML` to skip the transformer) | `sh scripts/setup.sh` (`--no-ml`) |
| Run (backend :8000 + frontend :5173) | `.\scripts\dev.ps1` | `sh scripts/dev.sh` |
| Tests | `.\scripts\test.ps1` | `sh scripts/test.sh` |
| Regenerate clean data (stop the backend first) | `.\scripts\reset-data.ps1` | `sh scripts/reset-data.sh` |
| Production-style: build the UI, serve everything on :8000 | `.\scripts\build.ps1` | `cd frontend && npm run build` then start uvicorn |

If PowerShell refuses to run scripts: `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` (once).
Open http://localhost:5173 — the login page lists a demo account per role (password `EvolveX@123`).

### Manually
```bash
python -m venv .venv && .venv\Scripts\activate          # macOS/Linux: source .venv/bin/activate
pip install -r backend/requirements.txt
pip install -r backend/requirements-ml.txt               # transformer for semantic search (optional, ~1 GB)
python -m data_generator.generate --out data              # only if data/evolvex.db is missing
cd backend && uvicorn app.main:app --reload --port 8000   # terminal 1  → http://localhost:8000/docs
cd frontend && npm install && npm run dev                 # terminal 2  → http://localhost:5173
cd backend && pytest                                      # tests
```

### Docker
The image includes the transformer (CPU PyTorch); `WITH_ML=0 docker compose up --build` builds a smaller one without it.
```bash
docker compose up --build          # → http://localhost:8000 (UI + API in one container)
```
The database lives in `./data` (generated on first start if missing). Pass `GEMINI_API_KEY` via your shell or a
`.env` file next to `docker-compose.yml`.

### Nightly job
Runs inside the backend every day at `EVOLVEX_NIGHTLY_AT` (default `02:00`, `off` to disable), or on demand from the
**System** page (manager/HR) or `python -m app.jobs nightly` (from `backend/`). Steps: roll training forward by date
(completed courses add/raise skills: Beginner→2, Intermediate→3, Advanced→4) → recompute residency → re-run matching
for open demands → retrain the career-path model if skill history changed → refresh upskilling recommendations. Every run is logged (`job_runs`). Because the synthetic data is
dated **2026-11-25**, the clock stays there unless you set `EVOLVEX_AS_OF=` (empty) in `backend/.env` to use today's date.

### CI
`.github/workflows/ci.yml` (GitHub Actions): generates the data and runs the backend tests, builds the frontend, then
builds the Docker image.

### Configuration (`backend/.env`, see `.env.example`)
`GEMINI_API_KEY`, `GEMINI_MODEL`, `EVOLVEX_JWT_SECRET`, `EVOLVEX_AS_OF`, `EVOLVEX_NIGHTLY_AT`, `EVOLVEX_DB`,
`EVOLVEX_DEMO_MODE`, `EVOLVEX_USE_LANGGRAPH`, `EVOLVEX_LOG_LEVEL`.

## Roles
| Role | Who | Can |
|---|---|---|
| employee | A1–A3 delivery staff | view own profile, add skills/tools (or pick them up from an uploaded resume), add certifications with proof, see upskilling recommendations and start learning |
| lead | B1–B2 | + residency dashboard, talent explorer, every profile, raise demands (assistant or form) |
| manager | C1+ | + recompute residency, approve releases (Stage 3) |
| hr | HR / TA / RMG | + verify certifications against the uploaded proof, approve training plans and the over-provisioning factor |

## Residency rules
- Stints on the same project/account separated by ≤ 30 days are continuous.
- **Rotation due** when current account residency > the account's threshold (24 months).
- Allocated people stay visible for demands but carry **"Approval needed"** — their release needs PM/manager sign-off.
- Cool-off: after leaving an account, an employee can't be redeployed there for `cool_off_months` (6).
- The data is generated as of **2026-11-25**; `EVOLVEX_AS_OF=""` switches the engine to the real date.

## Matching engine (Stage 3) — `backend/app/services/matching.py`
1. **Candidate pool**: available (unallocated) + in-training + allocated people rolling off before *needed-by + 30 days* + allocated people past
   the 24-month rotation threshold (optionally: every allocated person).
2. **Hard filters**: grade within the band (one grade below allowed as a stretch) · location in the demand's list, or remote
   allowed, or open to relocation · not in cool-off for the demand's account · not already on the project ·
   ≥ 50% weighted mandatory-skill coverage.
3. **Score (0–100)**: mandatory 40 · good-to-have 15 · experience 10 · role family 10 · context (same IBU, domain skills,
   same project type) 10 · availability vs needed-by 10 · location 5 · up to +5 time-available priority (cost of unallocated time) ·
   −4 per missing / −2 per under-level mandatory skill.
   Skill credit = level vs required × recency (≤2 y: 1, ≤4 y: 0.85, older 0.7) × verified (1 / 0.85); a missing skill
   gets ≤ 0.45 partial credit through the skill graph (e.g. PySpark → Databricks).
4. **Gap plan**: each unmet mandatory skill → course from the catalogue + training days → `ready_by`; flags whether the
   person can be ready before needed-by.
5. **Pipeline**: suggested → shortlisted → nominated (available) / release requested → release approved (allocated: the
   project manager, or any manager of that IBU, decides) → selected. Re-running matching keeps pipeline statuses. When
   selections reach the number of positions, the demand becomes *Fulfilled – Internal*. Every action is logged in `match_events`.
6. **Supply check** (`POST /api/demands/supply-check`): eligible / fully-matching / trainable counts plus, for every
   mandatory skill, how many more people would fully match if it were good-to-have — used live by the form and by the
   Stage 4 chatbot.

Weights and thresholds are constants at the top of `matching.py`.

Someone from an unrelated role family (not their own, the one they were hired for, or a related family) is considered only
when they meet every mandatory skill — partially matching skill lists alone don't rank them (`different_role` exclusion).

## Demand assistant (Stage 4) — `backend/app/services/chat/`
A slot-filling conversation that asks, one question at a time, for everything a demand needs: role & positions →
mandatory skills (+ levels) → good-to-have → experience/grade → account → project → locations & remote → work mode →
start date → duration → shift → client interview → priority → over-provisioning factor. Any message can answer several
questions at once (paste a whole JD), change earlier answers ("location Pune", "make Kafka optional", "remove Docker"),
skip with defaults ("skip"), or start over. From the moment skills, engagement and location are known, every turn runs
the live **supply check** and names the bottleneck skill. "Create demand" creates it through the same service as the
form (`source = chatbot`) and runs matching; "Open in form" carries the draft into the form.

**Brains** — `llm.py`: with `GEMINI_API_KEY` set, Gemini (`GEMINI_MODEL`, default `gemini-3.8-flash`) extracts a
structured JSON patch (schema = `Patch`); its result is merged with the rule-based parser's (Gemini wins on conflicts), and
any Gemini error falls back to rules for that turn. Without a key everything runs on the rule-based parser (`rules.py`).
All values are validated in `apply.py` (skills via the taxonomy, accounts/projects by name, dates not in the past, …),
so the LLM can never write an invalid demand.

**Graph** — `graph.py`: `understand → apply → (cancel | create | check → respond)`. Compiled as a LangGraph `StateGraph`
when `langgraph` is installed; otherwise the same node functions run on a small built-in runner.

**Add your key later**: copy `backend/.env.example` to `backend/.env`, set `GEMINI_API_KEY=…`, restart the backend
(or `POST /api/chat/demand/status/reload` as manager/HR). The badge on the assistant page shows which brain is active.

## Training pipeline planner (Stage 5) — `backend/app/services/training.py`
**Demand plan** (button “Plan training for gaps” on a demand):
1. *Target* = positions × over-provisioning factor (set by the raiser; HR approves or changes it).
2. *Already fit* = people meeting every mandatory skill and available before needed-by.
3. *Trainees* = best near-fit candidates — available people first, then in-training, then rolling off (rotation-due optional) — whose
   gaps total ≤ 30 working days and can finish before **needed-by − interview buffer** (7 days with client interview, else 2).
   Optionally every other suitable available person ("now and future need").
4. *Schedule*: working days only, 3-day lead time. Each person's gap skills run in prerequisite order; learners free within
   5 working days of each other share a batch; classroom batches hold 6–25 (smaller groups take the self-paced course);
   up-skilling uses the Advanced course. Anyone who would finish late is swapped for the next candidate (3 rounds), and
   any remaining shortfall is reported with advice (hire externally / later date / relax a skill).
5. *Approval*: plans are `pending` until HR approves (HR can't approve their own). Approval books the batches and
   enrollments, stores HR as approver of the factor on the demand and shortlists the trainees in the match pipeline.
   Trainees in an active plan aren't offered to other plans. Cancelling an approved plan cancels its bookings.

**Future needs**: per skill, open need (× factor) + 2 months of recent run-rate vs. people available / rolling off at
level 3+; “Plan batch” prepares the available people closest to that skill (prerequisites, related skills, role family).
**Batch calendar** shows scheduled, running and proposed batches; **Onboarding** tracks new hires' curriculum progress;
employees see their upcoming training on *My profile*.

## Upskilling advisor (Stage 6) — `backend/app/services/upskilling.py`
For every skill a person doesn't yet have at level 3 (taken from open demands, their role family and the skill graph):

| Component | Max | How |
|---|---|---|
| Unlock | 35 | re-runs the **matching engine** on every open demand the person passes grade/location/cool-off for, with the skill added at level 3: counts new full matches, new eligibility and score gain |
| Market demand | 25 | open positions × over-provisioning factor (mandatory 1, good-to-have 0.4) + 2 months of the last 6 months' run-rate, square-root normalised |
| Adjacency | 20 | strongest prerequisite / related / same-family link to a skill they hold (× their level), or a head start if they're already at level 1–2 |
| Role fit | 15 | core / common / optional skill for their role family (80% for the role they were hired as) |
| Effort | −5 | training days incl. missing prerequisites (30 days = full penalty) |

Each recommendation lists plain-language reasons, the demands it opens up, an ordered **learning path** (missing
prerequisites first) with classroom and self-paced options, and open seats in scheduled batches. Skills already covered
as a prerequisite in a higher-ranked path are not repeated. Employees can **start learning** from *My profile*
(self-paced, or join a classroom batch with free seats) — enrolments are created in order with working-day dates.
Managers see the **Upskilling advisor**: the most-recommended skills across available people (→ “Plan batch” in the training
planner) and every available person's top 3, longest available first. The snapshot (`upskill_recs`) takes ~5 s to
compute and is refreshed with *Recompute*.

Only skills on the person's path are recommended: part of their current or hired-for role, building on a skill they hold
at level 2+ (prerequisite / adjacent / same family), one they already have at a low level, or domain knowledge in an
industry they already work in. Anything else would be a career switch, not upskilling (a data engineer is never pointed at
manual testing just because QA demand is high).

## Where AI is used
- **Demand assistant** (chat and email intake): Gemini turns free text / JD files into demand fields; the rule parser fills gaps and takes over if Gemini is off.
- **Shortlist explanations** (`services/explain.py`): one or two sentences per top candidate — why they fit, gaps and training,
  availability, approvals — on the demand page, in shortlist emails and on share links. Gemini writes them from the match
  facts in one call per demand; any sentence with a number not in that candidate's facts is discarded (fact check) and a
  deterministic template is used instead. Cached until the candidate's facts change.
- **Digest summaries**: every digest gets a template summary; when opened or emailed, Gemini rewrites it from the digest items
  (same fact check), cached per digest.
- **Career-path GNN** (`services/careers.py`): learns from skill history which skills people gain next; adds "fit by similar careers" to upskilling.
Without `GEMINI_API_KEY` everything works with the templates. Gemini calls have short timeouts and pause for 2 minutes after an outage.

## JD quality check and JD writer — `services/jd_quality.py`, `services/jd_writer.py`
On the demand form, in the demand assistant's side panel and on each demand page:
- **Usual skills for the role**, from data: the role family's core/common skills, how often each skill was mandatory in past
  demands for that role, and the chosen project's stack. Missing ones can be added in one click (mandatory or good-to-have).
- **Checks** with a 0–100 score and one-click fixes: missing core skills · core skills only under good-to-have · unusual
  mandatory skills for the role · too many mandatory skills (vs the role's usual count, with how many full matches each
  costs) · alternatives both mandatory (Snowflake *and* Databricks) · levels too high for the grade · experience vs grade ·
  start date too close for the supply · no good-to-have skills.
- **Ask AI to review**: Gemini's view for the exact title and seniority — must-haves, questionable mandatory skills,
  good-to-have ideas and short notes — restricted to real catalogue skills and fact-checked.
- **JD writer**: drafts a clean JD from the fields (Gemini; rejected if it drops a mandatory skill or invents a number;
  template otherwise). Editable; on a demand page it can be saved as the demand's JD.
- Email intake replies include the role's usual skills and any serious JD issues.

## Career-path model — fit by similar careers (Stage C) — `backend/app/services/careers.py`
A graph neural network that learns, from history, which skills people go on to gain next — the "sense of direction" the
rule-based upskilling score lacks. Pure numpy, no extra packages; trains in ~20 s on a laptop and is saved to `data/models/`.
- **Graph**: employees, skills, role families, industries (IBUs) and project types; edges for skills held, role, IBU,
  project types worked on, and the skill graph (prerequisite / adjacent / same family).
- **Model**: two rounds of LightGCN-style message passing. Only skills, roles, IBUs and project types have learned vectors;
  a person's vector is built from their neighbours (inductive), so it follows profile changes and works for new joiners.
  A skill's vector also averages the people who hold it, which is what carries "people like you".
- **Blend with role + industry popularity:** the final fit is ½ standardised graph score + ½ standardised popularity of the
  skill among people gaining skills in the same role family and IBU (`EVOLVEX_CAREERS_GRAPH_WEIGHT`, default 0.5; 1 = graph
  only). Popularity gets the obvious next skill right; the graph adds the career-specific ones. Together they beat both.
- **Training data**: skill first-used dates rebuild everyone's profile at six past dates (half a year apart) and the skills
  they actually gained in the following year (projects, training, certification) — 36,473+ examples. BPR loss
  (a skill they gained must outrank one they didn't), Adam. Nothing after a cut-off is seen in training.
- **In upskilling**: a bounded **+0–15 "fit by similar careers"** component (the skill's rank among the person's own
  candidates, scaled down when the model is unsure), plus a reason grounded in real outcomes: *"12 of the 50 most similar
  profiles picked it up within a year"*. A skill the rules consider off-path is allowed only with that evidence (5+ of 50);
  domain skills still need an industry the person works in. `EVOLVEX_CAREERS=off` restores the pure rule-based score.
- **Retrained** by the nightly job when skill history changes, from the System page ("Retrain now"), or on first start.

Offline test (`python -m app.eval_careers`): profiles at 2025-11-25 → the skills 4,879 people really gained in
the next 12 months (3.2 each on average), ranked among all skills they didn't have:

| Method | Recall@5 | Recall@10 | Hit@5 | NDCG@10 |
|---|---|---|---|---|
| popular | 0.117 | 0.198 | 0.313 | 0.146 |
| role popular | 0.465 | 0.634 | 0.821 | 0.502 |
| role + industry popular | 0.493 | 0.739 | 0.83 | 0.533 |
| co-occurrence | 0.435 | 0.622 | 0.786 | 0.47 |
| similar people | 0.45 | 0.616 | 0.787 | 0.481 |
| rules | 0.283 | 0.38 | 0.595 | 0.312 |
| GNN graph only | 0.486 | 0.737 | 0.815 | 0.528 |
| GNN | 0.517 | 0.756 | 0.839 | 0.549 |
| rules + GNN | 0.32 | 0.497 | 0.647 | 0.372 |

The blended GNN is the best predictor of where careers actually go — ahead of role + industry popularity (the strongest
simple method) and of the graph on its own. The rules score low here by design — they rank by company
demand (unlocks, open positions), not by what people tend to learn — and the GNN component lifts them on every metric.

## Semantic matching and talent search (Stage B) — `backend/app/services/semantic.py`
Every delivery employee gets a text profile (role, skills with levels, recent project work, verified certificates), embedded
once and refreshed nightly (only changed profiles are re-embedded).
- **Backends:** `transformer` — sentence-transformers `all-MiniLM-L6-v2`, local on the CPU, no API cost
  (`pip install -r backend/requirements-ml.txt`; the model downloads once, ~90 MB; first embedding of 10,000 profiles takes a
  few minutes and is cached in `data/embeddings/`). Without it, `tfidf` (word-based, no extra packages) is used and labelled as such.
- **Matching:** profile similarity to the demand text is a bounded adjustment of up to ±6 points relative to the eligible pool
  (shown as "Profile similarity" in the score breakdown). It re-orders people with similar skill scores; it never overrides
  the skill rules and the fit labels still describe skill fit. `EVOLVEX_SEMANTIC=off` gives exactly the skill engine.
- **Talent search (transformer + keywords, the default):** *Talent explorer → Describe who you need* — plain-English search
  over profile embeddings, blended 50/50 with skill-name scores when the request names skills (`EVOLVEX_SEARCH_KEYWORD_WEIGHT`).
  The result header says which mode ran ("semantic + skill names"); the System page shows the search setting.
- **Evaluation:** `cd backend && python -m app.eval_semantic` compares the old skill-keyword approach, TF-IDF and the
  transformer on 18 labelled plain-English requests (half naming skills, half paraphrased) and reports how matching rankings
  change; results are saved to `data/eval/semantic_eval.md`. Results with the transformer installed:

  | Method | Requests naming skills | Paraphrased requests | All (P@20) |
  |---|---|---|---|
  | Skill keywords (before) | 0.97 | 0.05 | 0.51 |
  | TF-IDF + keywords | 0.86 | 0.68 | 0.77 |
  | Transformer alone | 0.50 | 0.82 | 0.66 |
  | **Transformer + keywords (default)** | **0.98** | **0.83** | **0.91** |

  In matching the transformer kept 86% of each top 10 and changed no fit labels.
  Two paraphrased requests that every method missed now hit 1.00 through added synonyms
  (`services/skills.py` → `ADDED_SYNONYMS`, inserted into existing databases on start): "browser-based regression" /
  "browser automation" → Selenium, and "finance and controlling" → SAP FICO. Add more phrases there the same way.

  Synthetic data and our own relevance rule — a comparison between methods, not real-world accuracy.

## Email intake, shareable shortlists and weekly digests — `backend/app/services/mail/`, `sharing.py`, `digests.py`
People keep emailing HR instead of opening a tool, so the tool answers email.

**Email intake.** A lead, manager or HR person emails the demand inbox (`EVOLVEX_MAIL_ADDRESS`) in plain words, optionally with
the JD attached (PDF/Word). The email thread becomes a demand-assistant chat (same Gemini + rules parser):
- everything needed is there → the demand is created (optional details default), matching runs, and the reply has the top 10
  internal candidates, a shareable shortlist link and a link to the demand;
- something is missing → one reply lists everything still needed, with a fill-in block (`Location:`, `Needed by:` …).
  Replying on the same thread continues it (threading by subject tag and `In-Reply-To`; quoted history is ignored).

Safety: only app users (or addresses linked to them) are served and only leads/managers/HR can raise demands; non-users from
`EVOLVEX_MAIL_ALLOWED_DOMAINS` get a "not registered" note, anyone else is ignored; auto-replies/bounces are never answered;
replies are rate-limited per sender; `EVOLVEX_MAIL_REQUIRE_AUTH=1` acts only on mail that passed SPF/DKIM.

Modes (`EVOLVEX_MAIL_MODE`): **test** (default) — the *Email intake* page has a test mailbox: send an email as yourself, read
the automatic reply, answer on the thread; nothing leaves the laptop. **imap** — a real mailbox, checked every
`EVOLVEX_MAIL_POLL_SECONDS`. With Gmail: turn on 2-step verification, create an app password, then in `backend/.env` set
`EVOLVEX_MAIL_MODE=imap`, `EVOLVEX_MAIL_ADDRESS`, `EVOLVEX_MAIL_PASSWORD`, `EVOLVEX_MAIL_IMAP_HOST=imap.gmail.com`,
`EVOLVEX_MAIL_SMTP_HOST=smtp.gmail.com` (see `.env.example`). Demo users have made-up `@evolvex.com` addresses, so link your
real address to a demo user on the *Email intake* page — mail from it then counts as that user.

**Shareable shortlists.** *Share shortlist* on a demand (and every email reply) makes a read-only link with a frozen snapshot of
the chosen candidates — work details only, no contact data — that opens without signing in. HR links are marked
"HR-reviewed"; per-candidate notes, expiry (default 14 days), view counts and revoke are supported.

**Weekly digests.** Every `EVOLVEX_DIGEST_DAY` (default Monday) the nightly job builds a digest per person: leads/managers get
their open demands, release approvals waiting and their people past or near 24 months / rolling off; HR gets certificate and
plan approvals, demands with ready candidates nobody has acted on, and people unallocated for a long time in their IBU; everyone gets where they were
shortlisted, training starting, certificates needing action and (when available) the top skill to learn. It's on the *Weekly digest*
page and emailed to linked addresses. Managers/HR can generate it any time.

## Key API endpoints
| Method | Path | Who |
|---|---|---|
| POST | `/api/auth/login` · GET `/api/auth/me` · POST `/api/auth/change-password` | all |
| GET | `/api/residency/summary` · `/heatmap` · `/employees` | lead/manager/hr |
| POST | `/api/residency/refresh` | manager/hr |
| GET | `/api/employees?skills=pyspark,databricks&min_proficiency=3&status=bench` | lead/manager/hr |
| GET | `/api/employees/{emp_id}` | self or lead/manager/hr |
| GET/POST/DELETE | `/api/me/profile` · `/api/me/skills` · `/api/me/certifications` | self |
| POST | `/api/me/resume/parse` (PDF/DOCX → suggested skills, nothing saved) · `/api/me/resume/apply` | self |
| POST | `/api/me/certifications/{id}/proof` (attach / replace proof; a rejected certificate goes back to pending) | self |
| GET | `/api/certifications/{id}/proof` (the file; stored under `data/uploads/`) | owner, hr |
| POST | `/api/mail/test/send` (test mailbox) · `/api/mail/poll` (check real mailbox, manager/hr) | lead, manager, hr |
| GET | `/api/mail/status` · `/api/mail/messages` · `/api/mail/messages/{id}` | lead, manager, hr |
| GET/POST/DELETE | `/api/mail/aliases` (link a real email address to a profile) | self (manager/hr: anyone) |
| POST / GET | `/api/demands/{id}/share` · `/api/demands/{id}/shares` · DELETE `/api/share/{token}` | lead, manager, hr |
| GET | `/api/share/{token}` (shared shortlist) | public, by link |
| POST | `/api/demands/quality` (draft) · `/api/demands/quality/ai-review` · `/api/demands/jd-draft` · GET `/api/demands/{id}/quality` · POST `/api/demands/{id}/jd` | lead, manager, hr |
| GET | `/api/semantic/search?q=…` (plain-English talent search) · `/api/semantic/status` · POST `/api/admin/semantic/build` (manager/hr) | lead, manager, hr |
| GET / POST | `/api/digests/me` · `/api/digests/me/{id}/read` · `/api/admin/digests/run` (manager/hr) | self |
| GET / POST | `/api/certifications?status=pending` · `/api/certifications/{id}/review` (verify needs proof; reject needs a note) | hr |
| GET | `/api/skills/search?q=` · `/api/skills/normalize?text=` · `/api/meta` · `/api/projects?account_id=` | all |
| GET / POST | `/api/demands` · `/api/demands/supply-check` · `/api/demands/{id}` · PATCH `/api/demands/{id}/status` | lead/manager/hr |
| POST / GET | `/api/demands/{id}/match` · `/api/demands/{id}/matches` · POST `/api/demands/{id}/matches/{emp}/action` | lead/manager/hr |
| GET / POST | `/api/approvals` · `/api/approvals/{demand_id}/{emp_id}` | approver (PM) or IBU manager |
| POST / GET | `/api/training/plans/preview` · `/api/training/plans` · `/api/training/plans/{id}` · POST `…/{id}/decision` (hr) · `…/{id}/cancel` | lead/manager/hr |
| GET | `/api/training/calendar` · `/api/training/forecast` · `/api/training/onboarding` · `/api/training/my` | lead/manager/hr · `my`: all |
| GET / POST | `/api/me/upskilling` · `/api/me/upskilling/{skill_id}/start` · `/api/employees/{id}/upskilling` | self (or lead/manager/hr) |
| GET / POST | `/api/upskilling/bench` · `/api/upskilling/refresh` | lead/manager/hr · refresh: manager/hr |
| GET / POST | `/api/chat/demand/status` · `/api/chat/demand/sessions` · `/api/chat/demand/sessions/{id}` · `/api/chat/demand/sessions/{id}/messages` | lead/manager/hr |
