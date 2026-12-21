# RagAndNoBull

A RAG service that cites its sources, refuses what they can't support, and measures its own accuracy.

**Status: work in progress.** No results yet. The numbers will be published here as they exist, because a project called RagAndNoBull should not make claims it cannot back up.

## What it is meant to do

- Answer questions from a small set of public documents, with numbered citations and the date each source was retrieved.
- Say "not covered" when the sources do not support an answer, and decline questions that need live data (prices, availability, a specific day's timetable).
- Come with an eval harness: a hand-written golden set, retrieval metrics (recall@k, MRR), answer checks (faithfulness, citation correctness) and refusal correctness, run in CI against a quality gate.

## Rules for this repo

- Public sources only. Each source is listed in the corpus's `sources.yaml` (for example `travel/sources.yaml`) with its licence and retrieval date.
- Documents are not committed unless their licence allows redistribution; the repo holds URLs and a download script instead.
- No personal data, private documents or API keys, ever.
- The model layer sits behind a small provider interface, so local models, hosted APIs and cloud providers can be swapped by configuration.

## Roadmap

1. Ingestion, chunking, storage, retrieval, cited answers and refusal layers.
2. Golden set, baseline numbers and a results table.
3. Experiments: chunking, hybrid retrieval, reranking, top-k, refusal prompts. Each change measured and logged.
4. CI quality gate on retrieval and faithfulness.

## Decisions

Design decisions and the reasons for them are recorded in [DECISIONS.md](DECISIONS.md).

## Results

Not yet available.

## Licence

[PolyForm Noncommercial 1.0.0](LICENSE). The code is source-available: free to read, run and modify for noncommercial purposes. Commercial use needs the author's permission.
