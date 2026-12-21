# Decisions

A log of the choices made in this project and why. Each row should be something that could be explained in an interview. Add a row when a choice is made, and mark open ones until they are.

| Date | Decision | Status | Why | Revisit when |
|---|---|---|---|---|
| 2026-12-21 | Public sources only, listed in `sources.yaml` with licence and retrieval date | Decided | No confidentiality or IP questions; the repo is a public portfolio | A source's terms change |
| 2026-12-21 | Do not commit documents unless the licence allows it; commit URLs and a download script | Decided | Avoids redistribution problems | |
| 2026-12-21 | Hand-roll ingestion, chunking and retrieval before using a framework | Decided | Understand the failure modes first; allows a fair comparison later | Week 2 experiments |
| 2026-12-21 | Put embeddings and generation behind a provider interface | Decided | Lets local, hosted and cloud models be swapped by configuration | Adding Azure and AWS Bedrock providers |
| 2026-12-21 | Never answer live-data questions (prices, availability, a specific day's timetable) from documents | Decided | Documents go stale; a wrong answer costs money | A live-search tool is added |
| 2026-12-21 | Cite every answer with the source and its retrieval date | Decided | Rules change; the date tells the reader how far to trust the answer | |
| 2026-12-21 | Write the golden set before tuning; hold out 10-15 questions until the end | Decided | Prevents tuning to the test | |
| | Corpus (travel sources, or public regulatory and bank disclosures) | Open | Pending the corpus test and the end-of-Week-1 decision gate | End of Week 1 |
| | Vector store (SQLite first behind an interface, or Postgres with pgvector) | Open | | Before Session 2 |
| | Model setup for embeddings and generation (local server or hosted API) | Open | | Before Session 2 |
| | Licence for the repo | Open | | Before the repo is promoted |
