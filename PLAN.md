# RagAndNoBull: full plan and status (for AI agents)

Status as of 21 December 2026.

## Purpose and precedence

This doc is the plan and status record for RagAndNoBull, written for AI coding agents working in the repo: Session 2 of 4 in Week 1 is built, and nothing from Session 3 onward exists yet.

- **Read order:** `AGENTS.md` (rules), `DECISIONS.md` (choices and reasons), then this doc (plan and status). If they disagree, the repo files win and this doc is stale.
- **Project:** a RAG service that cites its sources with retrieval dates, refuses what they cannot support, and measures its own accuracy. The evals are the point, not the pipeline. It is a public portfolio repo, so the commit history is read by reviewers.
- **Repo:** `github.com/leonarduk/RagAndNoBull` (renamed from RagToNoBull on 21 Dec 2026), PolyForm Noncommercial 1.0.0. The local git remote still uses the old URL and works through GitHub’s redirect.
- **Owner:** the repo owner, working part-time. They want plans and explicit go-aheads: build only when asked, and never push until they say “push”.
- **Git state (21 December 2026):** remote `main` is at `3672239`. Six Session 2 commits (`1ad509c` to `aa057ea`) exist only locally.

## Status at a glance

Sessions 1 and 2 are built and tested offline (57 tests pass); everything from retrieval onward is not started, and four items need the owner’s own checking against real pages.

Status words: **Complete** = done and covered by offline tests or committed. **Needs owner check** = built or drafted, but only the owner can verify it against live pages. **Not started**.

| Area | Status | Evidence |
| --- | --- | --- |
| Repo setup: README, `.gitignore`, `DECISIONS.md`, licence, `AGENTS.md` and `CLAUDE.md`, description, rename | Complete | Pushed; remote `main` at `3672239` |
| Secret scanning and push protection on GitHub | Not started | Owner action in repo settings |
| Decisions log | Complete | All decisions recorded, none open |
| Source manifest `travel/sources.yaml` | Needs owner check | 17 sources, 3 licences verified, 14 unverified |
| Golden set v0 `travel/golden.csv` | Needs owner check | 25 questions, all `verified=no`, none held out yet |
| Provider interface and offline test embedder | Complete | `app/providers.py`, 12 tests |
| Fixed-size chunking | Complete | `app/chunking.py`, 8 tests |
| Document conversion, manifest loader, downloader | Needs owner check | Offline tests pass; never run on real pages |
| SQLite store and contract tests | Complete | `app/store.py`, 12 contract tests |
| Ingestion pipeline and `fetch` and `ingest` commands | Needs owner check | Dry run with stub pages and the hash embedder only |
| Retrieval, cited answers, refusal layers (Session 3) | Not started |  |
| Golden-set labelling, eval script, baseline run (Session 4) | Not started |  |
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

- `app/rag.py` or similar: retrieval, prompt, cited answers, refusal layers (Session 3).
- API endpoint `/ask` and the CLI `ask` command (Session 3).
- `evals/`: runner, metrics, results output, git-ignored (Session 4 onward).
- A pgvector `Store` implementation behind the same contract tests (Week 2).
- A configurable live-data word list in `travel/` settings (Session 3).
- `.github/` workflow running the eval subset and the quality gate (Week 3).

## Week 1: pipeline and first baseline

Week 1 is four sessions of about 7 hours in total, planned for early January 2027; Sessions 1 and 2 are built, so the next agent task is Session 3. Done when: a question returns passages and a cited answer with source dates, and a baseline score is recorded in the README results table.

### Session 1: repo setup, decisions, corpus (about 1.5 hours)

- **Done:** README, `.gitignore`, `DECISIONS.md`, PolyForm licence, `AGENTS.md` and `CLAUDE.md`, repo description, rename to RagAndNoBull. `travel/sources.yaml` lists 17 public sources. `travel/golden.csv` holds 25 drafted questions covering Spain, Portugal, EU rail rights and mixed UK and EU passport groups.
- **Remaining, owner:** turn on secret scanning and push protection; check each of the 25 expected answers against its page; verify the 14 unconfirmed licences and drop sources that fail; confirm the English URL for the Your Europe rail page (the manifest URL ends in `index_ja.htm`); read the Wikivoyage pages (this agent’s network blocks that host).
- **Gate:** if verifying answers takes far longer than planned, or answers are guesses, switch corpus (see the decision gate below).

### Session 2: ingestion, chunking, storage (about 2 hours)

- **Done:** provider interface with an offline embedder, chunking, document conversion, downloader, SQLite store with contract tests, ingestion pipeline and CLI. Commits `1ad509c` to `aa057ea`, local only.
- **Remaining, owner:** run `fetch` and `ingest` on a machine with network access and an embedding model, and report sources that fail conversion (script-rendered pages may yield “no text extracted”).
- **Remaining, agent:** confirm in current DeepSeek docs whether it offers an embeddings endpoint; if not, embeddings stay on Ollama. Not yet checked.

### Session 3: retrieval and cited answers (about 2 hours), not started

1. Top-k retrieval returning scores and source metadata. Commit: “add top-k retrieval”.
2. Answer function: numbered sources, cite as \[1\], \[2\], reply with an exact not-covered marker when the sources lack the answer; return citations with title, URL, retrieval date, licence and a short snippet. Commit: “add cited answers with retrieval dates”.
3. Refusal layers, simplest first: a relevance score threshold (no relevant chunks means no model call), the model’s not-covered marker, and a live-data check driven by the corpus’s configurable word list. Commit: “add refusal layers: score threshold, not-covered marker, live-data guard”.
4. CLI `ask` command and a minimal `/ask` endpoint. Commit: “add cli and /ask endpoint”.
5. Tests with `FakeGenerator`: cited answer, refusal on no relevant sources, on live-data, and when the model says not covered.

Done when: a real question gets citations with dates, and a live-data question and an unrelated question each get a clean refusal.

### Session 4: golden set and baseline run (about 1.5-2 hours), not started

1. Add an `expected_snippet` column: the exact answering passage for every answerable question, checked by hand. Commit: “add golden set v0 with labelled passages”.
2. Reach at least 25 questions with 10-15 marked held out in a separate column. Do not look at their results until the end of Week 3.
3. Eval script: recall@k and MRR for retrieval. Commit: “add retrieval eval: recall@k and mrr”.
4. Refusal correctness for unanswerable and live-data questions. Commit: “add refusal eval”.
5. Run the baseline, one command, and record run 0 in the README results table even if poor. Commit: “record baseline results (run 0)”.

### End of Week 1

The owner writes a short review note in `DECISIONS.md`: where retrieval fails first, which questions are hard and why, how long source preparation took (a gate if over about 3 hours), and the first guess for the biggest Week 2 improvement. **Decision gate:** keep the travel corpus unless source preparation took far longer than planned, expected answers could not be verified, or more than half the questions were hard to write because sources were vague or contradictory.

## Weeks 2 and 3: evals, experiments, CI, write-up

Weeks 2 and 3 add about 13 hours (7 and 6) and are all not started; Week 2 measures what helps, and Week 3 locks it in with a CI gate and the held-out run.

### Week 2: evals and experiments (about 7 hours)

- Finish the golden set at 40-60 questions, each with its source passage. Keep 10-15 held out.
- Retrieval metrics: recall@k and MRR. Answer metrics: faithfulness (every claim supported by retrieved text), answer relevance, citation correctness.
- LLM-as-judge for some answer metrics. Hand-check about 15 answers and record how often the owner agrees with the judge.
- Track latency and cost per query next to quality.
- Add the pgvector store (Docker) as a second `Store` implementation. Run the same contract tests and evals on both and record the quality and latency comparison. Cut this first if time runs short.
- Swap test: run the pipeline on a tiny second corpus of 3-4 documents. If that needs code changes beyond sources and a golden set, fix the design.
- Experiments, one change at a time, each its own commit and results-table row: (1) chunk size and overlap, at least three settings; (2) hybrid keyword plus vector retrieval; (3) a reranker; (4) top-k and context size; (5) prompt wording for refusals and for stating the source date.
- Outcome: a results table with at least five experiments and a clear view of which change helped most.

### Week 3: CI, hardening, write-up (about 6 hours)

- Eval run in CI: a fast subset on every pull request, the full set nightly or on demand. Fail the build if retrieval or faithfulness drops below a threshold set from the baseline.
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
- **Not yet done:** an `expected_snippet` column, the exact answering passage for each answerable question. The held-out column is empty: mark 10-15 only after answers are verified, and do not tune on them.
- **Provenance warning:** the draft answers came from page summaries, not verbatim text, so each must be checked by hand against its page. A test (`tests/test_corpus_data.py`) checks that every cited source id exists.

## Open items, risks and commands

Eight items are open; the first four are the owner’s and block a trustworthy baseline, and the rest the agent can take once asked.

**Open items**

1. Owner: turn on GitHub secret scanning and push protection.
2. Owner: verify the 25 golden answers and the 14 unverified licences against the pages; confirm the English Your Europe URL.
3. Owner: run `fetch` and `ingest` live and report conversion failures; allow `en.wikivoyage.org` for the agent, or paste the Get in and Get around sections.
4. Owner: say “push” when ready to publish the six local commits.
5. Agent: check whether DeepSeek offers an embeddings endpoint before relying on it for the embed role.
6. Agent, when asked: build Session 3 (retrieval, cited answers, refusals).
7. Agent, when asked: add about 15 more questions (Portugal logistics, stale-risk, multi-passage) toward 40-60, after the first 25 are verified.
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
