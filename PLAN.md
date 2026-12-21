# RagAndNoBull: full plan and status (for AI agents)

Status as of 21 December 2026.

## Purpose and precedence

This doc is the plan and status record for RagAndNoBull, written for AI coding agents working in the repo: Session 2 of 4 in Week 1 is built, and nothing from Session 3 onward exists yet.

- **Read order:** `AGENTS.md` (rules), `DECISIONS.md` (choices and reasons), then this doc (plan and status). If they disagree, the repo files win and this doc is stale.
- **Project:** a RAG service that cites its sources with retrieval dates, refuses what they cannot support, and measures its own accuracy. The evals are the point, not the pipeline. It is a public portfolio repo, so the commit history is read by reviewers.
- **Repo:** `github.com/leonarduk/RagAndNoBull` (renamed from RagToNoBull on 21 Dec 2026), PolyForm Noncommercial 1.0.0. The local git remote still uses the old URL and works through GitHub’s redirect.
- **Owner:** the repo owner, working part-time. They want plans and explicit go-aheads: build only when asked, and never push until they say “push”.
- **Git state (21 December 2026):** remote `main` is at `be72ad5`, which includes the six Session 2 commits (`1ad509c` to `aa057ea`) and this doc's first version. Check `git log origin/main` before trusting this line.

## Status at a glance

Sessions 1 and 2 are built and tested offline (57 tests: all were reported passing where they were written; on Windows 56 pass and `test_raw_dir_is_per_corpus` fails because it expects forward slashes). Everything from retrieval onward is not started, and four items need the owner’s own checking against real pages.

Status words: **Complete** = done and covered by offline tests or committed. **Needs owner check** = built or drafted, but only the owner can verify it against live pages. **Not started**.

| Area | Status | Evidence |
| --- | --- | --- |
| Repo setup: README, `.gitignore`, `DECISIONS.md`, licence, `AGENTS.md` and `CLAUDE.md`, description, rename | Complete | Pushed |
| Secret scanning and push protection on GitHub | Not started | Owner action in repo settings |
| Decisions log | Complete | All decisions recorded, none open |
| Source manifest `travel/sources.yaml` | Needs owner check | 17 sources, 3 licences verified, 14 unverified |
| Golden set v0 `travel/golden.csv` | Needs owner check | 25 questions, all `verified=no`, none held out yet |
| Provider interface and offline test embedder | Complete | `app/providers.py`, 12 tests |
| Fixed-size chunking | Complete | `app/chunking.py`, 8 tests |
| Document conversion, manifest loader, downloader | Needs owner check | Offline tests pass; never run on real pages |
| SQLite store and contract tests | Complete | `app/store.py`, 12 contract tests |
| Ingestion pipeline and `fetch` and `ingest` commands | Needs owner check | Dry run with stub pages and the hash embedder only |
| Pre-flight: real-page run, Windows test, query embedding, rail URL, dated snapshots | Not started |  |
| Verified passages, retrieval, retrieval eval and baseline (Session 3) | Not started |  |
| Cited answers, refusal layers, refusal eval (Session 4) | Not started |  |
| pgvector store, experiments, swap test (Week 2) | Not started |  |
| CI quality gate, held-out run, write-up, demo (Week 3) | Not started |  |

## Rules and design decisions

Seven hard rules bind every change; the design decisions below are already made, so build to them instead of reopening them.

**Hard rules**

1. The repo is public and its history is permanent. Never commit secrets, API keys, `.env` files, personal data (itineraries, bookings, names, passport details, budgets), private documents or downloaded corpora.
2. Public sources only. Each source is listed in its corpus’s `sources.yaml` with licence and retrieval date. Commit URLs and the download script, not documents, unless the licence allows redistribution.
3. Hosted APIs (DeepSeek, Azure, Bedrock) get public documents only. Real private data stays on local models.
4. Do not push without the owner’s explicit instruction. Commit locally when asked, then wait.
5. Do not add a dependency, framework or feature outside the plan without asking. Hand-roll first; compare frameworks later.
6. Never tune against the held-out golden questions. Run them once, at the end of Week 3.
7. One change per commit with a descriptive message. No “wip” commits, no squashing. Update `DECISIONS.md` in the same commit as any changed decision.

**Design decisions**

- **Providers:** named profiles (base URL, model, key from an environment variable) assigned to the roles embed, generate and judge. One OpenAI-compatible client covers Ollama, LM Studio and DeepSeek. Azure OpenAI and AWS Bedrock follow in Weeks 4-6. Model names live in configuration, never in code.
- **Hardware:** 32 GB RAM, 8 GB VRAM. Run a 4-bit 7-9B generator on the GPU, embeddings on the CPU, and a hosted judge on public data only.
- **Vector store:** a small interface (add chunks, top-k search with optional filters, list sources, delete a source). SQLite with numpy exact cosine search first; pgvector (Docker) added in Week 2. Both must pass the same contract tests and evals.
- **Corpus is configuration:** each corpus is a top-level folder (`travel/` first) holding its `sources.yaml`, golden set and settings, such as the live-data word list. `app/` and `evals/` must not depend on any one corpus; a new corpus should need a new folder and no code changes.
- **Answers:** every answer cites its sources with the retrieval date. A question the sources cannot support gets a refusal. Live-data questions (prices, availability, a specific day’s timetable) are never answered from documents.
- **Traceability:** store the embedding model name with the index (changing it means re-indexing), and log the provider and model on every eval run and results row.
- **Dependencies:** numpy and PyYAML at runtime, pypdf optional for PDF sources, pytest for tests. HTTP and HTML conversion use the standard library. Config is YAML: `config.example.yaml` is committed, `config.yaml` is git-ignored.
- **Licence:** PolyForm Noncommercial 1.0.0. Do not change it or add code copied from other projects without checking compatibility.

## Repo layout

Nine modules in `app/` are built; retrieval, the answer layer, the eval runner and pgvector are still planned.

**Built**

| Path | Responsibility |
| --- | --- |
| `app/providers.py` | Config loading, profiles and role assignment, OpenAI-compatible embed and chat clients, start-up check, `HashEmbedder` and `FakeGenerator` test doubles |
| `app/chunking.py` | `chunk_text(text, size=800, overlap=100)`: windows snapped to whitespace, with offsets |
| `app/documents.py` | HTML to text (headings as `#`, list items as ` -  `, table cells joined by `\|`), PDF via optional pypdf, plain text |
| `app/sources.py` | Loads and validates `<corpus>/sources.yaml`; `corpus_raw_dir` gives `data/<corpus>/raw` |
| `app/fetch.py` | Downloads each source, writes the file and a `.meta.json` with the retrieval date and checksum; skips files already present |
| `app/store.py` | `Store` interface and `SQLiteStore`; refuses an index built with a different embedding model |
| `app/ingest.py` | Source to chunks to embeddings to store; re-ingesting replaces a source; a failed embed leaves the index unchanged |
| `app/cli.py`, `app/__main__.py` | `python -m app fetch <corpus>` and `python -m app ingest <corpus>` |
| `tests/` | 57 offline tests; `conftest.py` provides the `store_factory` fixture that Week 2 extends with pgvector |
| `travel/` | `sources.yaml` (17 sources) and `golden.csv` (25 questions) |
| `pyproject.toml`, `config.example.yaml` | Packaging and extras (`pdf`, `test`); example profiles, roles, chunking and per-corpus store path |

**Planned**

- `app/rag.py` or similar: retrieval, prompt, cited answers, refusal layers (retrieval in Session 3, the rest in Session 4).
- API endpoint `/ask` and the CLI `ask` command (Session 4).
- `evals/`: runner, metrics, results output, git-ignored (Session 3 onward).
- A pgvector `Store` implementation behind the same contract tests (Week 2).
- A configurable live-data word list in `travel/` settings (Session 4).
- `.github/` workflow running the eval subset and the quality gate (Week 3).

## Eval design rules

Added after critical reviews on 21 December 2026. Values marked "proposed" need the owner's go-ahead before they go into `DECISIONS.md`.

1. **Evaluate against a fixed snapshot.** `fetch` already saves each raw page with its SHA-256 and retrieval date, and skips pages it has. Still missing: `--refresh` overwrites the old copy (keep dated copies instead), and the checksums are not committed (add a small manifest, so a results row can name the snapshot it used).
2. **Report counts, intervals and paired comparisons.** Show "20/25" with a Wilson interval (about 61-91% for that example), never a bare percentage. Compare two runs question by question on the same questions: count those that got better and those that got worse, and apply an exact sign test. At least six changed questions, all in the same direction, are needed for p < 0.05. Otherwise record "no clear effect".
3. **Score only verified rows.** Nothing goes in the README until the rows behind it are `verified=yes`. Rows marked `answerable=unclear` are resolved or left out.
4. **Two splits.** Development (tune on it) and held-out (run once, at the end of Week 3). Set the refusal threshold by cross-validation within development; the set is too small for a separate calibration split. Draw the held-out rows with a recorded seed, stratified by question type, once the set reaches about 40 verified questions, and only from questions no run has used. The current 25 are development, so the later questions must supply the held-out rows and cover every type.
5. **Define a retrieval hit by passage, not chunk id.** A hit is a retrieved chunk from an accepted source that overlaps the expected passage. Multi-passage questions list every passage needed, and a fact stated on several pages lists every accepted source. When chunk sizes differ, compare at a fixed context budget (total characters retrieved), not a fixed k, because five large chunks carry more text than five small ones.
6. **Measure false refusals.** Report refusal precision and recall, and the share of answerable questions wrongly refused. A system that refuses everything must not score well.
7. **Include hard refusals.** Add near-misses (the sources discuss the topic but not the asked detail, as in Q19 and Q22), not only obvious live-data prompts.
8. **Define live data narrowly (proposed).** Refuse when the answer depends on a specific date, departure or current availability. A standing rule, fee or published warning stated in a source may be answered with its retrieval date. By this test Q6 (luggage fee) and Q23 (latest warning) are answerable, and Q10, Q24 and Q25 are refused. `AGENTS.md` and `DECISIONS.md` currently say "prices" without this distinction; update them together if the owner agrees.
9. **Check the judge.** Keep the judge in a different model family from the generator, as the example config already does. Hand-check at least 30 judged answers (proposed), including ones the judge failed, and report agreement as a count with an interval.
10. **Pin the embedding model for the Week 2 experiments.** Changing it is an experiment of its own and needs a full re-index.
11. **Log tokens and latency from the first run that calls a model,** with a price table in configuration.

## Week 1: pipeline and first baseline

Week 1 was planned as four sessions of about 7 hours in total, for early January 2027. The review added work, so allow about 10-11 hours (estimate). Sessions 1 and 2 are built; the next task is the pre-flight below, then the retrieval baseline, then answers. Done when: a retrieval baseline over verified questions is recorded in the README results table, and a question returns a cited answer with source dates.

### Session 1: repo setup, decisions, corpus (about 1.5 hours)

- **Done:** README, `.gitignore`, `DECISIONS.md`, PolyForm licence, `AGENTS.md` and `CLAUDE.md`, repo description, rename to RagAndNoBull. `travel/sources.yaml` lists 17 public sources. `travel/golden.csv` holds 25 drafted questions covering Spain, Portugal, EU rail rights and mixed UK and EU passport groups.
- **Remaining, owner:** turn on secret scanning and push protection; check each of the 25 expected answers against its page; verify the 14 unconfirmed licences and drop sources that fail; confirm the English URL for the Your Europe rail page (the manifest URL ends in `index_ja.htm`); read the Wikivoyage pages (this agent’s network blocks that host).
- **Gate:** if verifying answers takes far longer than planned, or answers are guesses, switch corpus (see the decision gate below).

### Session 2: ingestion, chunking, storage (about 2 hours)

- **Done:** provider interface with an offline embedder, chunking, document conversion, downloader, SQLite store with contract tests, ingestion pipeline and CLI. Commits `1ad509c` to `aa057ea`, pushed.
- **Remaining, owner:** run `fetch` and `ingest` on a machine with network access and an embedding model, and report sources that fail conversion (script-rendered pages may yield “no text extracted”).

### Pre-flight: real pages and fixes (about 1.5 hours), not started

1. Run `fetch travel`, then `ingest travel --embedder hash`, and read the extracted text of each source. This is the biggest untested assumption and could still change the corpus, so it comes first. Record failures in `DECISIONS.md`.
2. Fix `test_raw_dir_is_per_corpus` on Windows. Commit: “make raw dir test independent of path separator”.
3. Separate document and query embedding. `nomic-embed-text` expects a different prefix for each, and `embed(texts)` cannot tell them apart. Keep the prefixes in configuration. Commit: “separate document and query embedding”.
4. Replace the Japanese Your Europe rail URL with the English page. Commit: “use english rail rights page”.
5. Keep dated copies on `--refresh` and commit a checksum manifest (rule 1). Commit: “keep dated snapshots and record checksums”.

### Session 3: verified questions and retrieval baseline (about 2.5-3 hours), not started

1. Owner: verify about 15 answerable questions against the snapshot. Add an `expected_snippet` column holding the exact passage or passages. Commit: “add golden set v0 with labelled passages”.
2. Top-k retrieval returning scores and source metadata. Commit: “add top-k retrieval”.
3. Eval script: recall@k and MRR, using the hit definition in rule 5. Commit: “add retrieval eval: recall@k and mrr”.
4. Run the retrieval-only baseline with one command and record run 0 in the README, even if poor. Commit: “record retrieval baseline (run 0)”.

### Session 4: cited answers and refusals (about 2.5-3 hours), not started

1. Answer function: numbered sources, cite as \[1\], \[2\], reply with an exact not-covered marker when the sources lack the answer; return citations with title, URL, retrieval date, licence and a short snippet. Commit: “add cited answers with retrieval dates”.
2. Refusal layers, in the order they run: the live-data check (before retrieval, configured per corpus, following rule 8), then a relevance score threshold (no relevant chunks means no model call), then the model’s not-covered marker. A word list alone is unlikely to separate Q23 from Q24, so record where it fails. Commit: “add refusal layers: live-data guard, score threshold, not-covered marker”.
3. CLI `ask` command and a minimal `/ask` endpoint. Commit: “add cli and /ask endpoint”.
4. Tests with `FakeGenerator`: cited answer, refusal on no relevant sources, on live data, and when the model says not covered.
5. Refusal eval, including false refusals (rule 6), over verified rows. Commit: “add refusal eval”.

Done when: a real question gets citations with dates, and a live-data question and an unrelated question each get a clean refusal.

### End of Week 1

The owner writes a short review note in `DECISIONS.md`: where retrieval fails first, which questions are hard and why, how long source preparation took (a gate if over about 3 hours), and the first guess for the biggest Week 2 improvement. **Decision gate:** keep the travel corpus unless source preparation took far longer than planned, expected answers could not be verified, or more than half the questions were hard to write because sources were vague or contradictory.

## Weeks 2 and 3: evals, experiments, CI, write-up

Weeks 2 and 3 add about 13 hours (7 and 6) and are all not started; Week 2 measures what helps, and Week 3 locks it in with a CI gate and the held-out run.

### Week 2: evals and experiments (about 7 hours)

- Finish the golden set at 40-60 verified questions, each with its source passage. At about 40, draw 10-15 held-out rows from the new, unused questions (rule 4), before running any experiment. The current 25 plus 10-15 held-out means at least 15 new questions of mixed types.
- Retrieval metrics: recall@k and MRR. Answer metrics: faithfulness (every claim supported by retrieved text), answer relevance, citation correctness. All reported with intervals (rule 2).
- LLM-as-judge for some answer metrics, hand-checked as in rule 9.
- Track latency and cost per query next to quality.
- Add the pgvector store (Docker) as a second `Store` implementation. Run the same contract tests and evals on both. At a few thousand chunks with exact search, both should return the same results, so expect the comparison to show latency only; the value is the contract-test discipline, not a quality finding. Cut this first if time runs short.
- Swap test: run the pipeline on a tiny second corpus of 3-4 documents. If that needs code changes beyond sources and a golden set, fix the design. Cut this second.
- Cut order if time runs short: pgvector, then the swap test, then the reranker. Protect the verified golden set, the baseline and the intervals first.
- Hybrid keyword retrieval and a reranker may need a dependency or a hand-rolled BM25. Ask before adding one (hard rule 5); record the choice in `DECISIONS.md`.
- Experiments, one change at a time, each its own commit and results-table row: (1) add the page title and heading to the embedded text; (2) chunk size and overlap, at least three settings at a fixed context budget; (3) hybrid keyword plus vector retrieval; (4) a reranker; (5) top-k and context size; (6) prompt wording for refusals and for stating the source date. Start with (1): only the chunk text is embedded today, and the Spain and Portugal passport rules are nearly identical, so Q1 and Q17 may retrieve the wrong country.
- Outcome: a results table with the experiments completed (aim for five), saying which had a clear effect and which did not.

### Week 3: CI, hardening, write-up (about 6 hours)

- Eval run in CI: gate on retrieval only. The corpus is git-ignored and a standard GitHub runner has no index, model server or API key, so commit a small snapshot of sources whose licences are confirmed to allow redistribution, with precomputed embeddings for its chunks and questions. Set the threshold from the baseline on that subset. Run faithfulness, which needs the judge, manually and record it; do not gate on it.
- Failure handling: empty retrieval, malformed documents, model errors, timeouts.
- Structured request logging: question, retrieved chunk IDs, answer, latency, cost. Weeks 7-9 build on it.
- Run the held-out questions once and record the result honestly.
- README with the results table and refusal numbers near the top, an architecture diagram, and reproduction steps. The name promises “no bull”, so every number must be backed.
- One-page write-up: problem and corpus, baseline, each change with its measured effect, what did not work, cost and latency, a short mapping to regulated finance, known limits.
- A 2-3 minute demo recording; pin the repo and add topics (rag, evals, llm).

### Beyond Week 3

Weeks 4-6 add an MCP server, an approval-gated agent and an Azure and Bedrock port on synthetic data. Weeks 7-9 add tracing, audit trails and guardrail logging. Weeks 10-12 polish the work and prepare interview material. These belong to the wider 12-week skills plan, not this repo’s plan.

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

The travel corpus has 17 listed sources and 25 drafted questions; none of the questions is verified, so no score computed from them is trustworthy yet.

**Sources** (`travel/sources.yaml`; documents are never committed, only URLs; the retrieval date is written by `fetch`)

- FCDO travel advice (Open Government Licence v3.0): Spain entry, safety and warnings pages; Portugal entry and summary pages. Only `fcdo-spain-entry` has its licence confirmed from the page footer.
- Wikivoyage Portugal and Spain (CC BY-SA 4.0, confirmed via the Wikivoyage copyleft page). Share-alike: keep attribution if text is ever quoted. Never read by an agent, because the host is blocked from the agent environment used so far.
- Renfe luggage and special luggage pages. No stated reuse terms, so treat as all rights reserved: URLs only.
- EU rail passenger rights: Your Europe rail page (URL needs its English version), rail FAQ, EUR-Lex summary, European Parliament fact sheet. Likely CC BY 4.0, each page’s legal notice still to confirm.
- Mixed EU and UK passport groups: Your Europe pages for EU nationals and non-EU family members, a Commission EES exemption page dated 27 July 2026 (may be superseded; stale-risk), and GOV.UK EES guidance.

**Golden set** (`travel/golden.csv`; columns `id, question, type, expected_source, expected_answer_notes, answerable, verified, held_out`)

| Type | Now | Plan target (of about 50) |
| --- | --- | --- |
| Factual, list, table and logistics | 13 | about 25 |
| Multi-passage | 3 | about 8 |
| Live-data (must refuse) | 3 | about 7 |
| Stale-risk (must state the source date) | 1 | about 5 |
| Ambiguous or adversarial | 5 | about 5 |

- **Answerability:** 16 answerable, 6 not answerable (live-data questions, plus questions whose pages are silent), 3 unclear.
- **Deliberate cases:** Q19 (Portugal cash declaration) and Q22 (ETIAS) are `answerable=no` because the Portugal page is silent; the right answer is “not covered”, never the Spain figure or general knowledge. Q13, Q14 and Q16 test the edge of what the official sources say about mixed UK and EU groups. Q10, Q24 and Q25 must be refused as live data.
- **Known unknowns:** Q5’s weight and length wording needs checking on the Renfe page. Q23’s expected answer (the 1 December 2026 FCDO alert about Christmas markets and large gatherings) will go stale quickly.
- **Not yet done:** an `expected_snippet` column, the exact answering passage for each answerable question. The held-out column is empty: fill it from new, unused questions as rule 4 describes, and do not tune on them.
- **Provenance warning:** the draft answers came from page summaries, not verbatim text, so each must be checked by hand against its page. A test (`tests/test_corpus_data.py`) checks that every cited source id exists.

## Open items, risks and commands

Eight items are open; the first four are the owner’s and block a trustworthy baseline, and the rest the agent can take once asked.

**Open items**

1. Owner: turn on GitHub secret scanning and push protection.
2. Owner: verify the golden answers, starting with about 15 answerable ones; confirm the English Your Europe URL. Check licences for the 9 sources the questions use first (1 of those is confirmed), then the other 8, or drop them.
3. Owner, or agent when asked: run `fetch` and `ingest` live and report conversion failures. Wikivoyage was blocked in an earlier agent environment; recheck it there or paste the Get in and Get around sections.
4. Owner: approve or change the proposed values in rules 8 and 9 (live-data definition, 30 hand-checks), and the CI snapshot, which needs redistributable licences.
5. Agent, when asked: the pre-flight fixes (Windows test, query and document embedding, rail URL, dated snapshots).
6. Agent, when asked: build Session 3 (retrieval baseline), then Session 4 (cited answers, refusals).
7. Agent, when asked: add at least 15 more questions, covering every type (Portugal logistics, stale-risk, multi-passage) toward 40-60, after the first 25 are verified.
8. Agent, Week 2: pgvector store and the second-corpus swap test.

**Risks**

- Real pages may convert badly (script-rendered Renfe pages, PDFs). Prefer HTML sources first and record failures in `DECISIONS.md`.
- Page summaries are not verbatim text, so unverified expected answers can quietly corrupt every metric.
- Travel facts go stale. Every answer must carry the retrieval date, and the stale-risk questions test that.
- Time: if sessions overrun, protect the golden set and baseline run first; cut pgvector first in Week 2.
- Committing something personal. Do not just delete the file: rotate any key at once and rewrite history before anything else is pushed.
- Example model names in `config.example.yaml` (`nomic-embed-text`, `qwen2.5:7b-instruct`, `deepseek-flash`) are placeholders and change often. Keep them in configuration.

**Commands**

```bash
pip install -e '.[test,pdf]'      # install with test and PDF extras
ollama pull nomic-embed-text      # or any embedding model named in config.yaml
cp config.example.yaml config.yaml
python -m app fetch travel        # download sources; writes data/travel/raw (git-ignored)
python -m app ingest travel       # chunk, embed, store; logs provider and model
python -m app ingest travel --embedder hash   # offline dry run, no model server
pytest                            # offline tests; tests marked `service` are skipped
```

Before every commit or push: run the tests, check the diff for secrets and personal data, and confirm `DECISIONS.md` and the README still match the code.
