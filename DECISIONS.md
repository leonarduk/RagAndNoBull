# Decisions

A log of the choices made in this project and why. Each row should be something that could be explained in an interview. Add a row when a choice is made, and mark open ones until they are.

| Date | Decision | Status | Why | Revisit when |
|---|---|---|---|---|
| 2026-12-21 | Public sources only, listed in the corpus's `sources.yaml` with licence and retrieval date | Decided | No confidentiality or IP questions; the repo is a public portfolio | A source's terms change |
| 2026-12-21 | Do not commit documents unless the licence allows it; commit URLs and a download script | Decided | Avoids redistribution problems | |
| 2026-12-21 | Hand-roll ingestion, chunking and retrieval before using a framework | Decided | Understand the failure modes first; allows a fair comparison later | Week 2 experiments |
| 2026-12-21 | Put embeddings and generation behind a provider interface | Decided | Lets local, hosted and cloud models be swapped by configuration | Adding Azure and AWS Bedrock providers |
| 2026-12-21 | Never answer live-data questions (prices, availability, a specific day's timetable) from documents | Decided | Documents go stale; a wrong answer costs money | A live-search tool is added |
| 2026-12-21 | Cite every answer with the source and its retrieval date | Decided | Rules change; the date tells the reader how far to trust the answer | |
| 2026-12-21 | Write the golden set before tuning; hold out 10-15 questions until the end | Decided | Prevents tuning to the test | |
| 2026-12-21 | Initial corpus is public travel documents; the corpus is configuration, not code: each corpus is a sub-project folder (`travel/` first) holding its `sources.yaml`, golden set and settings, with no domain-specific logic in the pipeline | Decided | Useful to me now, and a swap to another public corpus (for example regulatory or bank disclosures) should need new sources and a new golden set only | The end-of-Week-1 gate says source preparation is too slow |
| 2026-12-21 | Vector store: SQLite plus numpy exact cosine search behind a small store interface for Weeks 1-2; pgvector (Docker) added in Week 2 as a second implementation, with the same contract tests and evals run on both | Decided | The corpus is a few thousand chunks, so a quick baseline matters more than scale; two stores give a measured comparison. Unit tests stay offline; Postgres tests need a database | Week 2 runs short (pgvector is cut first), or the corpus grows past what exact search handles |
| 2026-12-21 | Model setup: named provider profiles (base URL, model, key from environment), assigned per role: embed, generate, judge. One OpenAI-compatible client covers Ollama, LM Studio and DeepSeek; Azure OpenAI and AWS Bedrock follow in Weeks 4-6 | Decided | Switch local or hosted models by configuration; the same switch pattern as in my other tooling, re-implemented here for RAG | A provider needs more than the OpenAI format |
| 2026-12-21 | Record provider and model name on every eval row, and store the embedding model name with the index (changing it means re-indexing) | Decided | Runs are only comparable when the models are known; vectors from different embedding models cannot be compared | |
| 2026-12-21 | Hosted APIs (including DeepSeek) are used with public documents only; real private data stays on local models | Decided | Private data must not leave the machine; a bank deployment would use an approved provider | |
| 2026-12-21 | Keep model names in configuration, not code | Decided | Hosted model names change often | |
| 2026-12-21 | Licence: PolyForm Noncommercial 1.0.0 (source-available, not open source) | Decided | Anyone may read, run and modify the code for noncommercial purposes; commercial use needs my permission. Public hosting still lets others view and fork it, which no licence can prevent | I want contributors or commercial users, or a lawyer's review says otherwise |
