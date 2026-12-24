# AGENTS.md

Guidance for AI coding agents working in this repository. This is the single source of truth; `CLAUDE.md` imports it. Read `README.md` for the project goal, `DECISIONS.md` for the choices already made and why, and `PLAN.md` for the full plan and what is built.

## What this is

RagAndNoBull is a RAG service that cites its sources, refuses what they can't support, and measures its own accuracy. It is a public portfolio repo, so the commit history is read by reviewers. The evals are the point of the project, not the pipeline.

Status: early. Built so far: provider interface, chunking, document conversion, downloader, SQLite store, the ingestion pipeline and the snapshot manifest, golden-set passage checks, top-k retrieval, cited answers (`python -m app fetch|snapshot|golden|ingest|search|ask|serve|mcp|agent|traces|audit <corpus>`), the local `POST /ask` endpoint, an MCP server with live train times and weather (`pip install -e '.[mcp]'`), an approval-gated trip agent that uses it, its eval (`python -m evals.agent <corpus>`), and the retrieval, refusal and answer evals (`python -m evals <corpus> [retrieval|refusal|answers]`), a retrieval check for CI on committed page text (`python -m evals.gate <corpus>`; `--build` after a change to chunks, pages or golden questions), with offline tests (`pip install -e '.[test]'`, then `pytest`). Refusals are built too: a live-data check, a relevance cut-off and the model's own not-covered reply. Each question leaves a trace in `data/<corpus>/traces.sqlite` (`app/trace.py`), which must never hold question, answer or source text. The index is in SQLite, or in PostgreSQL with pgvector when `postgres_url_env` is set (`pip install -e '.[pgvector]'`); its tests need a server: `RAG_TEST_POSTGRES_URL` and `pytest -m service`. The public page is `python -m showcase build|score|serve|baseline|check|refresh <corpus>` ([docs/showcase.md](docs/showcase.md)); it is not hosted, and hosting it needs the owner. The layout below is the plan, so check the tree before assuming a file is there.

## Hard rules

- **The repo is public and its history is permanent.** Never commit secrets, API keys, `.env` files, personal data (itineraries, bookings, names, passport details, budgets), private documents or downloaded corpora.
- **Public sources only.** Every source is listed in its corpus's `sources.yaml` (for example `travel/sources.yaml`) with its licence and retrieval date. Commit URLs and a download script, not documents, unless the licence allows redistribution.
- **Hosted APIs (DeepSeek, Azure, Bedrock) get public documents only, and never a source marked `local_only: true`** in `sources.yaml`. Real private data stays on local models. The code enforces the mark (`tests/test_local_only.py`), but it cannot stop an agent: if you run on a hosted model, do not open those downloads, index rows or saved eval output that quotes them.
- **`main` only accepts pull requests.** A GitHub ruleset blocks direct pushes, force pushes and deletion, for the owner too. Work on a branch. Do not push it, open a pull request or merge one without an explicit instruction from the owner.
- **Do not add a dependency, framework or feature outside the plan** without asking. Hand-roll first; compare frameworks later.
- **Never tune against the held-out golden questions** (marked in the golden set). They are run once, at the end of Week 3.

## Design decisions to respect

Full list and reasons are in `DECISIONS.md`. In short:

- Embeddings and generation sit behind a provider interface. Providers are named profiles (base URL, model, key from the environment) assigned to the roles embed, generate and judge. One OpenAI-compatible client covers LM Studio, DeepSeek and Ollama's embeddings; chat with Ollama uses its own API, which can refuse a prompt that is too long. Model names live in configuration, not code.
- The vector store sits behind a small interface: add chunks, top-k search with optional filters, list sources, delete a source. SQLite with numpy exact cosine search is the default; pgvector is optional. Both must pass the same contract tests.
- The corpus is configuration. The pipeline has no travel-specific logic. The live-data guard's word list, and the subject the answer eval's judge is told, are in `<corpus>/settings.yaml`.
- Every answer cites its sources with the retrieval date. Questions the sources can't support get a refusal, and live-data questions (anything that depends on a specific day, departure or current availability) are never answered from documents. A fixed fee, rule or published warning is not live data: answer it with its retrieval date. When sources disagree, those marked `community: true` in `sources.yaml` lose to the others.
- Store the embedding model name with the index. Changing it means re-indexing.
- Log the provider and model on every eval run and results row.

## Planned layout

```
app/                  generic pipeline: config, providers, chunking, store, ingest, rag, API, CLI
evals/                generic eval runner; its output/ is git-ignored
showcase/             the public page: releases without restricted sources, limits, spending cap, server
tests/                offline unit tests, plus database tests marked as needing a service
travel/               first corpus (sub-project): sources.yaml, golden set, corpus settings
<corpus>/             any later corpus follows the same layout
DECISIONS.md          decisions log: add a row when a choice is made
```

Each corpus is a sub-project in its own top-level folder. It holds its `sources.yaml`, its golden set and its corpus-specific settings (such as the live-data word list). Code in `app/`, `evals/` and `showcase/` must not depend on any one corpus. A new corpus should need a new folder and no code changes.

## Working conventions

- Language: Python. Keep the pipeline small and clear.
- Unit tests must run offline with no model server and no database. Use the hash-based test embedder and a fake model. Mark tests that need Postgres or a model server.
- One change per commit, with a descriptive message ("add chunking baseline", "add retrieval metrics"). No "wip" commits and no squashing the history into one commit: merge pull requests with a merge commit or a rebase.
- Change one thing at a time in experiments, and record each result in the results table in the README, with the commit that produced it.
- When a decision changes, update `DECISIONS.md` in the same commit.
- Write the golden set before tuning anything. Check every expected answer against its source by hand.

## Before every commit or push

1. Run the tests, `ruff check .` and `mypy` (`pip install -e '.[lint,pdf,certs,mcp,pgvector]'`). GitHub also runs them for every pull request, the tests on Linux and Windows.
2. Check the diff for secrets and personal data. GitHub also looks for secrets with gitleaks, but only after the push, when the secret is already public, and it cannot recognise personal data. If a secret gets out, replace it first: deleting it does not help.
3. Confirm `DECISIONS.md` and the README still match the code.

## Licence

PolyForm Noncommercial 1.0.0 (see `LICENSE`). Do not change the licence or add code copied from other projects without checking that the licences are compatible.
