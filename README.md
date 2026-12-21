# RagAndNoBull

A RAG service that cites its sources, refuses what they can't support, and measures its own accuracy.

**Status: work in progress.** The first retrieval baseline is below; there are no answer or refusal results yet. Numbers are published here as they exist, because a project called RagAndNoBull should not make claims it cannot back up.

## What it is meant to do

- Answer questions from a small set of public documents, with numbered citations and the date each source was retrieved.
- Say "not covered" when the sources do not support an answer, and decline questions that need live data (anything tied to a specific day, departure or current availability).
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

### Run 0: retrieval baseline (21 December 2026)

How often search returns the passages needed to answer a question. A passage counts as found only if the top `k` chunks cover all of it.

- **Recall@k:** the share of its needed passages found for each question, averaged over the questions. A question with one of two passages found scores 0.5, so at k=5 this is (12 + 3 × 0.5) / 15 = 0.900.
- **Every passage found:** stricter, as a question with only some of its passages found counts as a miss.
- **MRR@10:** 1 / the rank at which the first needed passage is complete, averaged over the questions.

| Top k | Recall@k | Questions with every passage found | 95% interval |
| --- | --- | --- | --- |
| 1 | 0.467 | 6/15 | 20-64% |
| 3 | 0.600 | 8/15 | 30-75% |
| 5 | 0.900 | 12/15 | 55-93% |
| 10 | 0.983 | 14/15 | 70-99% |

MRR@10: 0.666.

- **Setup:** 15 verified questions needing 23 passages; 442 chunks of up to 800 characters from 15 pages; `nomic-embed-text` through Ollama; snapshot `e02cfff641c9`, golden set `5d2c967ff9d2`.
- **Small sample:** the intervals are wide, so treat this as a starting point for comparisons, not a measure of quality in general.
- **Not a random sample:** the questions easiest to check were verified first. Four answerable questions are not verified yet and are left out.
- **Misses at 5:** Q2, Q12 and Q22. All three need more than one passage.

To repeat it, set up `config.yaml` and Ollama, then run `python -m app fetch travel`, `python -m app ingest travel` and `python -m evals travel`. The live pages change, so a new download may not match the snapshot; the eval stops if it doesn't.

## Licence

[PolyForm Noncommercial 1.0.0](LICENSE). The code is source-available: free to read, run and modify for noncommercial purposes. Commercial use needs the author's permission.
