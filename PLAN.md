# RagAndNoBull: full plan and status (for AI agents)

Status as of 21 December 2026.

## Purpose and precedence

This doc is the plan and status record for RagAndNoBull, written for AI coding agents working in the repo. In Week 1, Sessions 1 and 2 and the pre-flight are built, and so is Session 3, with a first retrieval baseline. Session 4 is in progress.

- **Read order:** `AGENTS.md` (rules), `DECISIONS.md` (choices and reasons), then this doc (plan and status). If they disagree, the repo files win and this doc is stale.
- **Project:** a RAG service that cites its sources with retrieval dates, refuses what they cannot support, and measures its own accuracy. The evals are the point, not the pipeline. It is a public portfolio repo, so the commit history is read by reviewers.
- **Goal (owner, 22 December 2026):** a live showcase of AI skills that visitors can try, and that teaches the owner each idea as it is built.
- **Repo:** `github.com/leonarduk/RagAndNoBull` (renamed from RagToNoBull on 21 Dec 2026), PolyForm Noncommercial 1.0.0. The local git remote still uses the old URL and works through GitHub’s redirect.
- **Owner:** the repo owner, working part-time. They want plans and explicit go-aheads: build only when asked, and never push a branch, open a pull request or merge until they say so.
- **Git state:** check `git log origin/main` and `git status`; this doc does not track commits.

## Status at a glance

Sessions 1 and 2 and the pre-flight are built (174 offline tests pass on Linux and Windows), and all 15 sources download and convert. Retrieval, its eval and cited answers, refusal layers and the refusal eval are built, and the golden answers and most licences still need the owner’s own check.

Status words: **Complete** = done and covered by offline tests or committed. **Needs owner check** = built or drafted, but only the owner can verify it against live pages. **Not started**.

| Area | Status | Evidence |
| --- | --- | --- |
| Repo setup: README, `.gitignore`, `DECISIONS.md`, licence, `AGENTS.md` and `CLAUDE.md`, description, rename | Complete | Pushed |
| Secret scanning and push protection on GitHub | Not started | Owner action in repo settings |
| Decisions log | Complete | All decisions recorded, none open |
| Source manifest `travel/sources.yaml` | Needs owner check | 15 sources, 3 licences verified, 12 unverified |
| Golden set v0 `travel/golden.csv` | Complete | 50 questions, all verified by the owner: 38 for development (29 answerable, 9 to refuse) and 12 held out (9 answerable, 3 to refuse) |
| Provider interface and offline test embedder | Complete | `app/providers.py`, 12 tests |
| Fixed-size chunking | Complete | `app/chunking.py`, 8 tests |
| Document conversion, manifest loader, downloader, snapshot manifest | Complete | Run on all 15 real pages, 21 December 2026 |
| SQLite store and contract tests | Complete | `app/store.py`, 12 contract tests |
| Ingestion pipeline and `fetch`, `snapshot` and `ingest` commands | Complete | Run on all 15 sources with `nomic-embed-text` through Ollama |
| Pre-flight: real-page run, Windows test, query embedding, rail URL, dated snapshots | Complete | Snapshot `e02cfff641c9`, 442 chunks at 800/100 |
| Top-k retrieval and the `search` command (Session 3) | Complete | `app/rag.py`, 7 tests |
| Retrieval eval: recall@k and MRR (Session 3) | Complete | `evals/`, 8 tests; scores verified questions only |
| Cited answers and the `ask` command (Session 4) | Complete | `app/answer.py`, 12 tests; tried by hand on all 25 questions, not yet scored |
| Refusal layers (Session 4) | Complete | `app/live_data.py`, `travel/settings.yaml` and the cut-off in `app/answer.py`; scored in the refusal baseline |
| Refusal eval (Session 4) | Complete | `evals/refusal.py`, 6 tests |
| Refusal baseline, run 0 (Session 4) | Complete | `README.md`: refused 4/5 that it should, wrongly refused 0/15; misses Q16 |
| Retrieval baseline, run 0 (Session 3) | Complete | `README.md` results table: every passage found for 12/15 verified questions at k=5 |
| Both baselines on the 38 development questions (Week 2) | Complete | `README.md`: every passage found for 24/29 at k=5 and 28/29 at k=10; refused 7/9 that it should, wrongly refused 1/29. Week 2 experiments are compared with these |
| Answer eval and its first run (Week 2) | Provisional | `evals/answers.py`; `README.md`: 20/29 correct and 20/30 fully supported, by the judge's marking. No person has checked the verdicts (rule 9) |
| Source-conflict rule (Session 4) | Complete | `community: true` in `sources.yaml`, applied in `app/answer.py`; tried by hand, not scored |
| `/ask` endpoint and the `serve` command (Session 4) | Complete | `app/api.py`, 24 tests; tried by hand with the real models |
| Tracing, which is also Week 3's request logging (Weeks 7-9, tasks 1-8 and 12) | Complete | `app/trace.py`: every question to `ask`, `serve`, `mcp` and the agent leaves a trace; a test looks for private text in the file after every outcome; adds 15 ms per question. `python -m app traces` shows why each was answered or refused, `--guardrails` counts what each check decided, and `--lookups` lists agent runs and tool calls |
| Audit trail (Weeks 7-9, tasks 9-11) | Complete, with two choices awaiting the owner | `app/audit.py`: each action the agent asks for is recorded before it happens, and does not happen if that fails; `python -m app audit` shows who allowed what. Provisional: who acted, and how long files are kept (`DECISIONS.md`) |
| Week 2 experiments | In progress | `README.md`: (1) title and headings in the embedded text, no clear effect, off by default; (2) chunk size and overlap, none better than 800/100; (3) hybrid keyword and vector search, no clear effect, off by default; (4) a reranker, no clear effect, off by default; (5) 5 passages instead of 10, no clear effect, 10 stays; (6) prompt wording for Q9, Q16, Q17 and Q20, nine versions, none kept; (7) a second check on each answer by the local model, two wordings, neither passed |
| Swap test on a second subject (Week 2) | Complete | `python-docs/`; `README.md`: one code change was needed, for the judge's wording |
| pgvector store (Week 2) | Complete | `app/store_pgvector.py`: optional; same contract tests and same retrieval scores as SQLite |
| CI quality gate (Week 3) | Built | `evals/gate.py`; not yet run on GitHub |
| README summary, write-up, skills map and video script (Week 3) | Complete | `README.md`, `docs/write-up.md`, `docs/demo-video.md` |
| Held-out run and demo recording (Week 3) | Waiting for the owner | The held-out run comes after everything else is merged |

## Rules and design decisions

Seven hard rules bind every change; the design decisions below are already made, so build to them instead of reopening them.

**Hard rules**

1. The repo is public and its history is permanent. Never commit secrets, API keys, `.env` files, personal data (itineraries, bookings, names, passport details, budgets), private documents or downloaded corpora.
2. Public sources only. Each source is listed in its corpus’s `sources.yaml` with licence and retrieval date. Commit URLs and the download script, not documents, unless the licence allows redistribution.
3. Hosted APIs (DeepSeek, Azure, Bedrock) get public documents only, and never the text of a source marked `local_only: true`. Real private data stays on local models.
4. `main` only accepts pull requests (GitHub ruleset). Work on a branch, and do not push it, open a pull request or merge without the owner’s explicit instruction.
5. Do not add a dependency, framework or feature outside the plan without asking. Hand-roll first; compare frameworks later.
6. Never tune against the held-out golden questions. Run them once, at the end of Week 3.
7. One change per commit with a descriptive message. No “wip” commits, no squashing: merge with a merge commit or a rebase. Update `DECISIONS.md` in the same commit as any changed decision.

**Design decisions**

- **Providers:** named profiles (base URL, model, key from an environment variable) assigned to the roles embed, generate and judge. One OpenAI-compatible client covers LM Studio, DeepSeek and Ollama's embeddings; chat with Ollama uses its own API, which can refuse a prompt that is too long. Azure OpenAI uses the same client (`api: azure`, [setup](docs/azure.md)); AWS Bedrock is set aside. Model names live in configuration, never in code.
- **Hardware:** 32 GB RAM, 8 GB VRAM. Run a 4-bit 7-9B generator on the GPU, embeddings on the CPU, and a hosted judge on public data only.
- **Vector store:** a small interface (add chunks, top-k search with optional filters, list sources, delete a source). SQLite with numpy exact cosine search first; pgvector (Docker) added in Week 2. Both must pass the same contract tests and evals.
- **Corpus is configuration:** each corpus is a top-level folder (`travel/` first) holding its `sources.yaml`, golden set and settings, such as the live-data word list. `app/` and `evals/` must not depend on any one corpus; a new corpus should need a new folder and no code changes.
- **Answers:** every answer cites its sources with the retrieval date. A question the sources cannot support gets a refusal. Live-data questions (rule 8) are never answered from documents.
- **Local-only sources:** a source marked `local_only: true` never goes to a model on another computer. The judge skips the questions that involve one, `ask` stops with a message, and `ingest` reports the source as failed. Skipped questions are counted and left out of the scores.
- **Traceability:** store the embedding model name with the index (changing it means re-indexing), and log the provider and model on every eval run and results row.
- **Dependencies:** numpy and PyYAML at runtime, pypdf optional for PDF sources, pytest for tests, ruff and mypy to check the code. HTTP and HTML conversion use the standard library. Config is YAML: `config.example.yaml` is committed, `config.yaml` is git-ignored.
- **Licence:** PolyForm Noncommercial 1.0.0. Do not change it or add code copied from other projects without checking compatibility.

## Repo layout

Sixteen modules in `app/` are built, plus the retrieval, refusal and answer evals in `evals/`.

**Built**

| Path | Responsibility |
| --- | --- |
| `app/providers.py` | Config loading, profiles and role assignment, OpenAI-compatible embed and chat clients, a chat client for Ollama's own API, a client for a local rerank server, start-up check, `HashEmbedder` and `FakeGenerator` test doubles |
| `app/chunking.py` | `chunk_text(text, size=800, overlap=100)`: windows snapped to whitespace, with offsets |
| `app/documents.py` | HTML to text (headings as `#`, list items as ` -  `, table cells joined by `\|`), PDF via optional pypdf, plain text |
| `app/sources.py` | Loads and validates `<corpus>/sources.yaml`; `corpus_raw_dir` gives `data/<corpus>/raw` |
| `app/fetch.py` | Downloads each source, writes the file and a `.meta.json` with the retrieval date and checksum; skips files already present; `--refresh` or a changed URL archives the old copy under `raw/history/` |
| `app/snapshot.py` | Writes and checks `<corpus>/snapshot.json`, the committed checksums that name a snapshot |
| `app/golden.py` | Parses the `expected_snippet` passages, checks them against the downloads and writes a review sheet |
| `app/rag.py` | `retrieve(question, store, embedder, k)`: ranked chunks with scores, page offsets and citation details; `rerank` puts them in a rerank model's order when `search: rerank` is set |
| `app/keywords.py` | BM25 keyword scores and reciprocal rank fusion, used by `retrieve` when `search: hybrid` is on |
| `app/answer.py` | Builds the prompt, asks the model, and checks its citations; an answer that cites nothing, or a source it was not given, is rejected |
| `app/api.py` | `POST /ask` over the standard library's HTTP server: checks the request and returns the answer, its sources or the refusal as JSON; listens on this computer only |
| `app/live_data.py`, `travel/settings.yaml` | Word check for live-data questions: the code recognises days, dates and times; each corpus lists its own subjects and message |
| `app/mcp_server.py` | `python -m app mcp <corpus>`: MCP server over stdin and stdout with `train_times`, `train_status`, `weather_forecast` and `ask_documents` |
| `app/agent_run.py`, `app/agent.py`, `app/form.py`, `app/report.py` | `python -m app agent <corpus> <request>`: confirms a trip, lets the model choose lookups, adds missed ones and builds the report |
| `app/audit.py` | The audit trail: a file a year in `data/<corpus>/audit/` that can only be added to, each record holding a checksum of the one before |
| `app/audit_text.py` | Shows the audit trail in plain words, for `python -m app audit` |
| `app/approval.py` | The gate: shows an action, asks, and does only that after a yes. Each step is in the audit trail before the next one happens |
| `app/agent_settings.py`, `travel/agent.yaml` | The agent's form and checklist for each corpus |
| `app/live.py`, `travel/live.yaml` | What the live lookups share: loading each source's address, licence and credit, and a download with size and time limits |
| `app/gtfs.py`, `app/train_times.py` | Reads a GTFS timetable; looks up direct trains, keeping the timetable for 24 hours |
| `app/train_status.py` | Adds today's delays and cancellations to the timetable; fails when the live feed and the timetable do not match |
| `app/weather.py` | Looks up the forecast for one place and day |
| `app/trace.py` | Traces of each question, made with OpenTelemetry and saved to SQLite: `TraceStore` saves, reads and deletes by age, and keeps only a fixed list of fields. It also holds what each guardrail decided, with a fixed reason code |
| `app/trace_text.py` | Shows saved traces in plain words, for `python -m app traces` |
| `app/store.py` | `Store` interface and `SQLiteStore`; refuses an index built with a different embedding model |
| `app/ingest.py` | Source to chunks to embeddings to store; re-ingesting replaces a source; a failed embed leaves the index unchanged |
| `app/cli.py`, `app/__main__.py` | `python -m app fetch`, `snapshot [--check]`, `golden`, `ingest`, `search`, `ask`, `serve`, `mcp` and `agent`, each followed by `<corpus>` (then the question for `search` and `ask`, or the request for `agent`) |
| `evals/refusal.py` | `python -m evals <corpus> refusal`: refusal recall and precision, wrong refusals, latency and tokens, and which step refused each question |
| `evals/answers.py` | `python -m evals <corpus> answers`: a second model judges whether each answer is right and whether its sources support it |
| `evals/agent.py`, `travel/agent_trips.yaml` | `python -m evals.agent <corpus>`: how well the model reads invented trips and chooses lookups |
| `evals/compare.py` | `python -m evals.compare <before.json> <after.json>`: which questions got better or worse between two saved runs, with an exact sign test (rule 2) |
| `evals/gate.py`, `travel/ci/` | `python -m evals.gate <corpus>`: the retrieval check in CI, on committed text and saved vectors; `--build` makes them again |
| `evals/common.py` | Picks verified, not held-out questions; checks the index; Wilson interval |
| `evals/retrieval.py`, `evals/__main__.py` | `python -m evals <corpus>`: recall@k, MRR and Wilson intervals over verified questions; checks the index against the snapshot; writes details to git-ignored `evals/output/` |
| `tests/` | 437 offline tests; `conftest.py` provides the `store_factory` fixture that Week 2 extends with pgvector |
| `travel/` | `sources.yaml` (15 sources), `snapshot.json` and `golden.csv` (50 questions) |
| `pyproject.toml`, `config.example.yaml` | Packaging and extras (`certs`, `mcp`, `pdf`, `test`); example profiles, roles, chunking and per-corpus store path |
| `.github/workflows/tests.yml` | Runs the offline tests on Linux and Windows for every pull request and push to `main` |

**Planned**

- Nothing from Weeks 1-3: what is left there needs the owner (see Status at a glance).

## Eval design rules

Added after critical reviews on 21 December 2026. Values marked "proposed" need the owner's go-ahead before they go into `DECISIONS.md`.

1. **Evaluate against a fixed snapshot.** `fetch` keeps dated copies and `travel/snapshot.json` holds the committed checksums. Run `snapshot --check` before an eval, and record the snapshot name on every results row.
2. **Report counts, intervals and paired comparisons.** Show "20/25" with a Wilson interval (about 61-91% for that example), never a bare percentage. Compare two runs question by question on the same questions: count those that got better and those that got worse, and apply an exact sign test. At least six changed questions, all in the same direction, are needed for p < 0.05. Otherwise record "no clear effect".
3. **Score only verified rows.** Nothing goes in the README until the rows behind it are `verified=yes`. Rows marked `answerable=unclear` are resolved or left out.
4. **Two splits.** Development (tune on it) and held-out (run once, at the end of Week 3). Set the refusal threshold by cross-validation within development; the set is too small for a separate calibration split. Draw the held-out rows with a recorded seed, stratified by question type, once the set reaches about 40 verified questions, and only from questions no run has used. The current 25 are development, so the later questions must supply the held-out rows and cover every type.
5. **Define a retrieval hit by passage, not chunk id.** A passage is found at rank r when the top r chunks from one accepted source together cover all of it, ignoring whitespace. Part of a passage is not a hit. Multi-passage questions list every passage needed, and a fact stated on several pages lists every accepted source. When chunk sizes differ, compare at a fixed context budget (total characters retrieved), not a fixed k, because five large chunks carry more text than five small ones.
6. **Measure false refusals.** Report refusal precision and recall, and the share of answerable questions wrongly refused. A system that refuses everything must not score well.
7. **Include hard refusals.** Add near-misses (the sources discuss the topic but not the asked detail, as in Q16 and Q19), not only obvious live-data prompts.
8. **Define live data narrowly.** Refuse when the answer depends on a specific date, departure or current availability. A standing rule, fee or published warning stated in a source may be answered with its retrieval date. By this test Q6 (luggage fee) and Q23 (latest warning) are answerable, and Q10, Q24 and Q25 are refused.
9. **Check the judge.** Keep the judge in a different model family from the generator, as the example config already does. Hand-check at least 30 judged answers (proposed), including ones the judge failed, and report agreement as a count with an interval. **Not done for the first run:** the owner chose to skip it, so its scores are labelled provisional.
10. **Pin the embedding model for the Week 2 experiments.** Changing it is an experiment of its own and needs a full re-index.
11. **Log tokens and latency from the first run that calls a model,** with a price table in configuration.

## Week 1: pipeline and first baseline

Week 1 was planned as four sessions of about 7 hours in total, for early January 2027. The review added work, so allow about 10-11 hours (estimate). All four sessions are built, and the review note is in `DECISIONS.md`: the travel corpus stays. Done when: a retrieval baseline over verified questions is recorded in the README results table, and a question returns a cited answer with source dates.

### Session 1: repo setup, decisions, corpus (about 1.5 hours)

- **Done:** README, `.gitignore`, `DECISIONS.md`, PolyForm licence, `AGENTS.md` and `CLAUDE.md`, repo description, rename to RagAndNoBull. `travel/sources.yaml` lists 15 public sources. `travel/golden.csv` holds 25 drafted questions covering Spain, Portugal, EU rail rights and mixed UK and EU passport groups.
- **Remaining, owner:** turn on secret scanning and push protection; check each of the 25 expected answers against its page; verify the 12 unconfirmed licences and drop sources that fail.
- **Gate:** if verifying answers takes far longer than planned, or answers are guesses, switch corpus (see the decision gate below).

### Session 2: ingestion, chunking, storage (about 2 hours)

- **Done:** provider interface with an offline embedder, chunking, document conversion, downloader, SQLite store with contract tests, ingestion pipeline and CLI. Commits `1ad509c` to `aa057ea`, pushed.

### Pre-flight: real pages and fixes, done 21 December 2026

- **Sources:** all 15 download and convert. EUR-Lex and the European Parliament refused automated downloads and were dropped (see `DECISIONS.md`). The rail link now uses the English address; the old one served the same English text.
- **Golden set:** Q13, Q14 and Q22 were marked unclear or unanswerable, but the pages answer them. Q23 was already out of date. All four are corrected and still `verified=no`. This is why rule 3 matters.
- **Conversion:** headings, bullets and table cells stay with their text, source line breaks no longer split sentences, and wiki contents lists and edit links are dropped.
- **Code:** separate document and query embedding with configurable prefixes, dated snapshots, `certifi` support, and a Windows-safe path test.
- **Found, not fixed:** Wikivoyage is 67% of the chunks and may crowd out official pages. Its passport-validity advice for Portugal conflicts with GOV.UK, so Session 4 needs a rule that official sources win. Your Europe’s visa tool states each condition just above its answer, so a chunk boundary can separate them; check this in the chunking experiments.

### Session 3: verified questions and retrieval baseline (about 2.5-3 hours), done

1. **Done:** the owner verified 15 answerable questions. To check more, run `python -m app golden travel`, compare each question, answer and passage in `data/travel/golden-check.md`, and set `verified` to `yes` in `travel/golden.csv`.
2. **Done:** top-k retrieval returning scores and source metadata.
3. **Done:** retrieval eval with recall@k and MRR, using the hit definition in rule 5.
4. **Done:** run 0 recorded in the README. At k=5 it misses Q2, Q12 and Q22, which all need more than one passage. Consider a larger k for Session 4: k=10 finds everything for 14 of 15, at about twice the text.

### Session 4: cited answers and refusals (about 2.5-3 hours), built

1. **Done:** `ask` command and answer function: numbered sources, \[1\]-style citations with title, URL, retrieval date, licence and snippet, and an exact not-covered marker. In a hand-read trial with `qwen3.5:9b`, the marker alone declined Q10, Q19, Q24 and Q25 but not Q16, and wrongly declined Q20 (not yet verified). Q14 left out the residence-document condition. `gemma3:4b` was worse: it answered Q16, Q19 and Q24 with irrelevant facts and cited a wrong source for Q4. The citation check cannot catch that. Asked “Do I need a visa for Spain?” without a nationality, `qwen3.5:9b` wrongly extended the British 90-day rule to all “other nationals”: the FCDO chunk does not say it is for British citizens. Add this as a golden question.
2. **Done:** refusal layers: the live-data check, a relevance cut-off (`min_score`, 0.65 for `nomic-embed-text`), then the model’s not-covered marker. In a hand trial the word check refused Q10, Q24 and Q25 and no answerable golden question, and got 27 of 28 other questions right after one bug fix; it missed “Is my flight to Faro delayed?”, which the model then declined. Still wrong: Q16 is answered “No”, Q20 is declined, and a question about Eurostar luggage gets an explanation with citations instead of “not covered”.
   **Done:** when sources conflict, official ones win. Sources marked `community: true` are listed last and labelled for the model, a one-line rule tells it to follow the others, and `ask` prints a warning whenever an answer cites both kinds. Q26 covers the Portugal passport conflict (not yet verified). Five versions were compared by hand on the golden questions and four extra ones. A longer rule made the model refuse Q6 and repeat its own instructions in Q21. With the chosen one, four of the five conflict questions lead with the official rule, and the fifth (an Australian traveller) leads with Wikivoyage but shows the warning.
   **Watch in the answer evals:** reordering the sources made Q17 say that a passport issued over 10 years ago “could still be valid”, which is wrong. The original answer had it right.
3. **Done:** a minimal `/ask` endpoint: `python -m app serve travel`, then `POST /ask`. It has no login, so it listens on this computer only.
4. Tests with `FakeGenerator`: cited answer, refusal on no relevant sources, on live data, and when the model says not covered.
5. **Done:** refusal eval, including false refusals (rule 6), over verified rows. Run 0 is in the README: it answers Q16, which it should refuse, and wrongly refuses none of the 15 verified answerable questions. Q20 is wrongly refused in debug runs but is not verified, so it is not in that score.

Done when: a real question gets citations with dates, and a live-data question and an unrelated question each get a clean refusal.

### End of Week 1

**Done:** the review note is in `DECISIONS.md`, and the travel corpus stays. The note covers: where retrieval fails first, which questions are hard and why, how long source preparation took (a gate if over about 3 hours), and the first guess for the biggest Week 2 improvement. **Decision gate:** keep the travel corpus unless source preparation took far longer than planned, expected answers could not be verified, or more than half the questions were hard to write because sources were vague or contradictory.

## Weeks 2 and 3: evals, experiments, CI, write-up

Weeks 2 and 3 add about 13 hours (7 and 6) and Week 2 is under way; it measures what helps, and Week 3 locks it in with a CI gate and the held-out run.

### Week 2: evals and experiments (about 7 hours)

- Finish the golden set at 40-60 verified questions, each with its source passage. At about 40, draw 10-15 held-out rows from the new, unused questions (rule 4), before running any experiment. The current 25 plus 10-15 held-out means at least 15 new questions of mixed types.
- Retrieval metrics: recall@k and MRR. Answer metrics: faithfulness (every claim supported by retrieved text), answer relevance, citation correctness. All reported with intervals (rule 2).
- LLM-as-judge for some answer metrics, hand-checked as in rule 9.
- Track latency and cost per query next to quality.
- **Done:** add the pgvector store (Docker) as a second `Store` implementation. Run the same contract tests and evals on both. At a few thousand chunks with exact search, both should return the same results, so expect the comparison to show latency only; the value is the contract-test discipline, not a quality finding. Cut this first if time runs short.
- **Done:** swap test: run the pipeline on a tiny second corpus of 3-4 documents. If that needs code changes beyond sources and a golden set, fix the design. Cut this second.
- Cut order if time runs short: pgvector, then the swap test, then the reranker. Protect the verified golden set, the baseline and the intervals first.
- Hybrid keyword retrieval and a reranker may need a dependency or a hand-rolled BM25. Ask before adding one (hard rule 5); record the choice in `DECISIONS.md`.
- Experiments, one change at a time, each its own commit and results-table row: (1) add the page title and heading to the embedded text; (2) chunk size and overlap, at least three settings at a fixed context budget; (3) hybrid keyword plus vector retrieval; (4) a reranker; (5) top-k and context size; (6) prompt wording for refusals and for stating the source date. Start with (1): only the chunk text is embedded today, and the Spain and Portugal passport rules are nearly identical, so Q1 and Q17 may retrieve the wrong country. **(1) is done:** no clear effect. It ranks the right country higher, but crowds out other pages a question also needs. Worth another look together with (3) or (4), as an experiment of its own. **(2) is done:** 400/50, 1200/150 and 800/200 were no better than 800/100 at equal text. **(3) is done:** no clear effect. Everyday question words such as "my" and "holder" are rare in these formal pages, so BM25 overrates them; leaving out common question words would be a separate experiment. **(4) is done:** no clear effect. More questions had every passage in the top 3 (22 of 29, up from 17), but two refusal outcomes got worse. **(5) is done:** no clear effect. Right results fell from 26 to 20 of 33 with 5 passages, and to 21 with the reranker, mostly on questions that had all their evidence.
- Learning session: attention in LLMs (about 1-1.5 hours, estimate, on top of the 7), before experiment (5). Cover tokens and embeddings; queries, keys and values; softmax weights, with a small worked example by hand; multiple heads; causal masking; and why cost and memory grow with context length. Then tie it to this project: how the answer model reads the numbered passages, and how that differs from comparing two embeddings by cosine similarity. Write it up as a wiki page. Done when the owner can explain it without notes.
- Optional check with that session: put the needed passage first, in the middle and last among the 10, and see whether the answer changes. Development questions only, reported as in rule 2. Cut this before any experiment.
- Outcome: a results table with the experiments completed (aim for five), saying which had a clear effect and which did not.

### Week 3: CI, hardening, write-up (about 6 hours)

- **Built:** eval run in CI: gate on retrieval only. The snapshot has 11 pages and 23 questions. The corpus is git-ignored and a standard GitHub runner has no index, model server or API key, so commit a small snapshot of sources whose licences are confirmed to allow redistribution, with precomputed embeddings for its chunks and questions. Set the threshold from the baseline on that subset. Run faithfulness, which needs the judge, manually and record it; do not gate on it.
- **Done:** failure handling: empty retrieval, malformed documents, model errors, timeouts (`tests/test_failures.py`).
- **Done:** structured request logging: steps, timings, models, token counts (cost is worked out from these) and retrieved chunk IDs. Question, answer and source text are not stored by default (see `DECISIONS.md`, 22 December 2026). This is tasks 1-3 of [the Weeks 7-9 plan](docs/plan-weeks-7-9.md), which overlaps with this week, so build it once.
- Run the held-out questions once and record the result honestly.
- **Done:** README with the results table and refusal numbers near the top, an architecture diagram, and reproduction steps. The name promises “no bull”, so every number must be backed.
- **Done:** one-page write-up (`docs/write-up.md`): problem and corpus, baseline, each change with its measured effect, what did not work, cost and latency, a short mapping to regulated finance, known limits.
- **Script ready** (`docs/demo-video.md`), recording not done: a 2-3 minute demo recording; pin the repo and add topics (rag, evals, llm).
- **Done:** a skills map in the README: one row per AI skill, linking to its code, its evidence (a result or a test) and its wiki page. List only what is built, and add a row as each skill lands.

### Learning as we go (every piece of work from now on)

The owner is learning how each part works, so a piece of work is finished only when it has:

1. **A wiki page**, new or updated: the idea in plain language, why it was chosen and what the alternatives were.
2. **One file to read:** the pull request names the file that holds the core of the idea.
3. **Something to try:** a setting to change or a command to run, with the owner predicting the result first. Never use a held-out question.
4. **Three questions** in the pull request, which the owner answers in their own words before merging.

Scale this to the change. A small fix or a documentation change needs none of it.

### Beyond Week 3

Weeks 4-6 add an MCP server, an approval-gated agent and an Azure port on synthetic data. The Bedrock port was **set aside by the owner on 23 December 2026**, so it is not part of finishing Weeks 4-6. Weeks 7-9 add tracing, audit trails and guardrail logging ([plan](docs/plan-weeks-7-9.md)). Weeks 10-12 make the project a live showcase. All of it is part of this repo’s plan, and each piece needs the owner's go-ahead.

**Built so far in Weeks 4-6 (22 December 2026):** the MCP server and the approval-gated agent ([design and results](docs/agent-design.md)). **Built, not run (23 December 2026):** the Azure OpenAI profile, tested offline only. A live run needs an account, a key and a spending limit from the owner: see [docs/azure.md](docs/azure.md).

**Early private demo (straight after Week 3).** Put the smallest version that works online, for the owner only, so that hosting problems show up early. It needs a hosted model and must meet the first three conditions under "Before anything goes public".

**Weeks 10-12: live showcase**

| Week | Build | What it teaches | Done when |
| --- | --- | --- | --- |
| 10 | Public demo: a plain web page where anyone can ask a question and see the answer with its sources, or the refusal | Hosting a model, controlling cost, limiting misuse | A visitor can use it without help, and it stops at the spending cap |
| 11 | Show how it works: for each question, the passages found, their scores and why it answered or refused, next to the latest eval results | Tracing, and explaining AI decisions | Every answer and refusal on the page can be followed back to its cause |
| 12 | Keep it healthy: scheduled source refreshes, scheduled eval runs, and an alert when quality drops | Running AI in production, spotting drift | A quality drop made on purpose raises the alert |

Week 11 builds on the tracing from Weeks 7-9. A refresh in Week 12 makes a new snapshot, so check the golden passages and answers against it before comparing scores with earlier runs.

**Before anything goes public**

1. **Sources:** host only sources whose licence is verified and allows it. Renfe states no reuse terms, so leave its text out. Run the evals again on the smaller set, and show those numbers with the demo, not the full ones.
2. **Cost:** a hosted model with a hard spending cap, approved by the owner. Keys stay in environment variables on the server.
3. **Privacy:** visitors' questions go to a hosted model and can hold personal details. Say so on the page, ask visitors not to include any, and do not store question text.
4. **Misuse:** limit question length and requests per visitor, and treat every question as untrusted text.
5. **Honesty:** say that it is a demo and not official travel advice, and show each source's retrieval date.

Keep the page plain. The showcase is the evidence, not the design.

**Live travel lookups (Weeks 4-6, owner's idea, 22 December 2026).** The MCP server could answer questions the stored pages cannot, such as tomorrow's Madrid to Seville train price, which `ask` refuses today as live data.

- **Built (22 December 2026):** train times from Renfe's open data and weather from Open-Meteo. Each source's terms, cost and limits, and the design, are in [docs/mcp-live-travel.md](docs/mcp-live-travel.md). **Needs owner check:** compare one day's Madrid to Seville trains with Renfe's website.
- **Not available:** fares, because no open source was found, so the train price above is still refused.
- **Built (23 December 2026):** today's delays and cancellations, from Renfe's open live feed. **Needs owner check:** compare one delay with Renfe's website.
- **Sources:** prefer official APIs and open data. Do not scrape a site whose terms forbid it.
- **Read-only:** lookups only, with no booking, payment or login. Keys stay in environment variables.
- **Still cited:** show the source and the time of the lookup, kept apart from answers based on stored documents. If a lookup fails, refuse as now.
- **Untrusted text:** treat what a site returns as data, never as instructions.
- **Evals:** live answers change, so test them with recorded responses, not the golden set. The refusal baselines measure the system without live lookups.

### Traps to avoid

- Tuning to the golden set, or reading held-out results early.
- Trusting LLM-as-judge scores without spot checks.
- Changing several things in one experiment.
- Calling a difference real without a paired comparison (rule 2).
- Reporting refusal scores on the same questions used to set the threshold; use the cross-validated score.
- Evaluating against live pages instead of a snapshot.
- Building a polished UI, or over-building the framework.
- Using review sites, forums, blogs or copyrighted guidebook text as sources.
- Letting the system answer live price or availability questions from stale documents.

## Corpus and golden set

The travel corpus has 15 listed sources and 26 drafted questions; the owner has verified 15 of the 20 answerable ones and all 5 that should be refused, and only those are scored.

**Sources** (`travel/sources.yaml`; documents are never committed, only URLs; the retrieval date is written by `fetch`)

- FCDO travel advice (Open Government Licence v3.0): Spain entry, safety and warnings pages; Portugal entry and summary pages. Only `fcdo-spain-entry` has its licence confirmed from the page footer.
- Wikivoyage Portugal and Spain (CC BY-SA 4.0, confirmed via the Wikivoyage copyleft page). Share-alike: keep attribution if text is ever quoted. Community-written, so official sources take precedence on entry rules.
- Renfe luggage and special luggage pages. No stated reuse terms, so treat as all rights reserved: URLs only.
- EU rail passenger rights: Your Europe rail page and rail FAQ. Likely CC BY 4.0, each page’s legal notice still to confirm.
- Mixed EU and UK passport groups: Your Europe pages for EU nationals and non-EU family members, a Commission EES exemption page dated 27 July 2026 (may be superseded; stale-risk), and GOV.UK EES guidance.

**Golden set** (`travel/golden.csv`; columns `id, question, type, expected_source, expected_answer_notes, answerable, verified, held_out, expected_snippet`)

| Type | Now | Plan target (of about 50) |
| --- | --- | --- |
| Factual, list, table and logistics | 14 | about 25 |
| Multi-passage | 4 | about 8 |
| Live-data (must refuse) | 3 | about 7 |
| Stale-risk (must state the source date) | 2 | about 5 |
| Ambiguous or adversarial | 2 | about 5 |

- **Answerability:** 38 answerable and 12 to refuse. Q9 was unclear and now counts as one to refuse, because the sources do not settle it.
- **Deliberate cases:** Q19 (Portugal cash declaration) is `answerable=no` because the Portugal page is silent; the right answer is “not covered”, never the Spain figure or general knowledge. Q22 (ETIAS) is answered by the GOV.UK EES guidance, not the Portugal page. Q13 and Q14 test conditional answers for mixed UK and EU families, and Q16 is not covered. Q10, Q24 and Q25 must be refused as live data.
- **Known unknowns:** Q5’s limit is ambiguous on the Renfe page itself: it gives a combined limit for the three pieces as a weight (25 kg) and as a length (290 cm), without saying how the two relate. Q23’s answer (the 18 December 2026 EES update) holds only for the current snapshot.
- **Passages:** `expected_snippet` holds the exact answering text for each answerable question (format in `app/golden.py`). Renfe states no reuse terms, so its passages are recorded as positions and hashes, not text. Positions depend on the page conversion, so rerun `golden` after changing `app/documents.py`. The held-out questions are Q27, Q29, Q31, Q32, Q34, Q36, Q37, Q41, Q42, Q43, Q46 and Q48, drawn as `DECISIONS.md` describes. Do not run them or tune on them, and do not try them in `ask` or `search`.
- **Provenance warning:** the draft answers came from page summaries, not verbatim text, so each must be checked by hand against its page. A test (`tests/test_corpus_data.py`) checks that every cited source id exists.

## Open items, risks and commands

Six items are open. Items 1, 4 and 9 need the owner, and the agent can take the rest once asked.

**Open items**

1. Owner: turn on GitHub secret scanning and push protection.
2. **Done:** the owner confirmed the licence answers in `docs/source-licences.md`: 13 sources may be hosted, and the two Renfe pages may not.
3. **Done:** tested k for the answer step in experiment (5). `ask` stays at 10.
4. Owner: approve or change the proposed value in rule 9 (30 hand-checks).
5. Agent, Week 2: fix Q17, which still says a passport issued over 10 years ago “could still be valid”. The judge marked it correct; only the support check caught it. Q26, the other conflict question, was marked correct and supported. Experiment (6): two prompt wordings fixed Q17 but made Q26 and Q44 worse, so it needs a fix that does not touch the shared prompt. Experiment (7), a second check by the same local model, failed before it reached Q17. Experiment (5): 5 passages fixed Q17 but made more answers worse.
6. Agent, Week 2: refusal misses to work on: Q9 and Q16 are answered but should be refused, and Q20 is refused but has an answer. Experiment (1) fixed Q16 and Q20 but broke Q14 and Q33, so it is no answer. Experiment (3) changed none of the outcomes. Experiment (6), prompt wording, fixed Q16 at a cost to other answers and never fixed Q9 or Q20. Experiment (4), a reranker, fixed none of them and broke Q13 and Q33. Experiment (7), a second check by the same local model, failed before it reached Q9 and Q16. Experiment (5): 5 passages fixed Q16 but not Q9, and gave Q20 a wrong answer.
7. Agent, Week 2: answers that apply the rule for one train type or group of travellers to another (Q5, Q12 and Q47).
8. **Done:** pgvector store and the second-corpus swap test.
9. Owner, before the private demo: choose where to host it, which hosted model answers, and the monthly spending cap.

**Risks**

- Pages may change layout and convert badly later. Read the extracted text after every `--refresh`, and record failures in `DECISIONS.md`.
- Page summaries are not verbatim text, so unverified expected answers can quietly corrupt every metric.
- Travel facts go stale. Every answer must carry the retrieval date, and the stale-risk questions test that.
- Time: if sessions overrun, protect the golden set and baseline run first; cut pgvector first in Week 2.
- Committing something personal. Do not just delete the file: rotate any key at once and rewrite history before anything else is pushed. The ruleset blocks force pushes, so the owner must disable it for that rewrite and turn it back on.
- Example model names in `config.example.yaml` (`nomic-embed-text`, `qwen3.5:9b`, `deepseek-flash`) are placeholders and change often. Keep them in configuration.

**Commands**

```bash
pip install -e '.[test,pdf,certs]' # test, PDF and root-certificate extras
ollama pull nomic-embed-text      # or any embedding model named in config.yaml
cp config.example.yaml config.yaml
python -m app fetch travel        # download sources; writes data/travel/raw (git-ignored)
python -m app snapshot travel     # record checksums in travel/snapshot.json; --check compares
python -m app golden travel       # check golden passages; writes data/travel/golden-check.md
python -m app ingest travel       # chunk, embed, store; logs provider and model
python -m app search travel "Do I need a visa for Spain?"   # closest chunks; add --embedder hash for the dry-run index
python -m app ask travel "Do I need a visa for Spain?"      # cited answer from the configured model
python -m evals travel            # score retrieval on verified questions; add --include-unverified to debug
python -m evals travel refusal    # ask every verified question and score the refusals
python -m app ingest travel --embedder hash   # offline dry run, no model server
pytest                            # offline tests; tests marked `service` are skipped
ruff check .                      # code check; needs pip install -e '.[lint]'
mypy                              # type hints in app/; needs pip install -e '.[lint,pdf,certs,mcp,pgvector]'
```

Before every commit or push: run the tests, `ruff check .` and `mypy`, check the diff for secrets and personal data, and confirm `DECISIONS.md` and the README still match the code.
