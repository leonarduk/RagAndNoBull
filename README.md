# RagAndNoBull

A RAG service that cites its sources, refuses what they can't support, and measures its own accuracy.

Its first subject is travel rules for Spain and Portugal, from 15 public web pages. Questions are answered on a laptop with local models.

## Results at a glance

| Question | Result | 95% interval |
| --- | --- | --- |
| Does search find every passage an answer needs? (10 passages) | 28 of 29 | 83-99% |
| Does it refuse what the sources can't answer? | 7 of 9 | 45-94% |
| Does it wrongly refuse what they can? | 1 of 29 | 1-17% |
| Are the answers right? **Provisional:** marked by a second model | 20 of 29 | 51-83% |
| Is every claim backed by the sources? **Provisional:** as above | 20 of 30 | 49-81% |

The intervals are 95% Wilson score intervals, and they are wide because the samples are small (only 9 questions should be refused).

Of the 38 questions, 29 have an answer in the sources and 9 should be refused. The last two totals differ because 1 of the 29 was refused and 2 others were answered that should have been refused: 28 + 2 = 30.

- **The weak spot is the answers, not the search.** The marking model also missed real mistakes: a second reading by Claude, an AI model, found 16 to 19 right, not 20. No person has checked either.
- **These are the 38 questions used while building it,** so expect worse on new ones. Another 12 are held back and have not been run.
- **Seven experiments, and none was kept:** no change was clearly better. [What was tried](#week-2-experiments).
- **Speed:** about 3.5 seconds and 2,300 tokens per answer on a laptop graphics card, with no fee per question. Only the second model that marks answers in the eval is paid.

The [one-page write-up](docs/write-up.md) tells the whole story. [Full results](#results) and [how to repeat them](#run-it-yourself) are below.

## How it works

```mermaid
flowchart TD
    subgraph prepare [Once per subject]
        pages[Public web pages] --> text[Convert to text] --> chunks[Split into 800-character chunks] --> vectors[Turn each chunk into a vector] --> index[(Index)]
    end
    question([Question]) --> live{Needs live data?}
    live -- yes --> refuse([Refuse, and say where to look])
    live -- no --> search[Find the 10 closest chunks]
    index --> search
    search --> close{Close enough?}
    close -- no --> uncovered([Not covered])
    close -- yes --> model[Local model writes an answer from those chunks]
    model -- it finds no answer in them --> uncovered
    model --> cited{Cites chunks it was given?}
    cited -- no --> rejected([Reject the answer])
    cited -- yes --> answer([Answer with sources and dates])
```

Each subject is a folder of settings, sources and test questions. A [second subject](#second-subject-first-run-before-any-fix-23-december-2026) tests that: running it needed one code change, and it showed two faults in how pages become text. All are fixed. The [wiki](https://github.com/leonarduk/RagAndNoBull/wiki) explains each step in plain language.

## What it is meant to do

- Answer questions from a small set of public documents, with numbered citations and the date each source was retrieved.
- Say "not covered" when the sources do not support an answer, and decline questions that need live data (anything tied to a specific day, departure or current availability).
- Come with an eval harness: a hand-written golden set, retrieval metrics (recall@k, MRR), answer checks (faithfulness, citation correctness) and refusal correctness. CI fails when retrieval gets worse.

## Rules for this repo

- Public sources only. Each source is listed in the corpus's `sources.yaml` (for example `travel/sources.yaml`) with its licence and retrieval date.
- Documents are not committed unless their licence allows redistribution; the repo holds URLs and a download script instead. The one exception so far is the text of 11 official pages in [travel/ci](travel/ci/NOTICE.md), for the check in CI.
- No personal data, private documents or API keys, ever.
- The model layer sits behind a small provider interface, so local models, hosted APIs and cloud providers can be swapped by configuration. [Azure OpenAI](docs/azure.md) is supported but has only been tested offline.

## Roadmap

1. Ingestion, chunking, storage, retrieval, cited answers and refusal layers.
2. Golden set, baseline numbers and a results table.
3. Experiments: chunking, hybrid retrieval, reranking, top-k, refusal prompts. Each change measured and logged.
4. CI quality gate on retrieval. Answer quality needs a model, so it is measured by hand-started runs.

## Run it yourself

**Check the search in a minute, with no model or download.** You need Python 3.11 or later:

```
git clone https://github.com/leonarduk/RagAndNoBull
cd RagAndNoBull
pip install -e '.[test]'
python -m evals.gate travel
pytest
```

**Ask questions.** Install [Ollama](https://ollama.com), which runs models on your computer. The answer model needs about 6 GB of graphics memory; without that it is slow.

```
ollama pull nomic-embed-text
ollama pull qwen3.5:9b
cp config.example.yaml config.yaml
python -m app fetch travel
python -m app ingest travel
python -m app ask travel "How long must my passport be valid to enter Portugal?"
```

**Repeat the results.** `python -m evals travel` scores the search and `python -m evals travel refusal` the refusals. Both stop if your downloads differ from the snapshot the published numbers used. The pages do change, so expect that: run `python -m app snapshot travel` to record your own, and treat your scores as a new baseline. Only the check in the first block repeats exactly.

## Ask over HTTP

After `fetch` and `ingest` (see [Results](#results)), start the server:

```
python -m app serve travel
```

Then, from another terminal, in PowerShell:

```powershell
Invoke-RestMethod http://127.0.0.1:8000/ask -Method Post -ContentType application/json -Body '{"question": "How long must my passport be valid to enter Portugal?"}'
```

or with curl in a Unix-style shell:

```
curl http://127.0.0.1:8000/ask -H "Content-Type: application/json" -d '{"question": "How long must my passport be valid to enter Portugal?"}'
```

The reply is JSON. `status` is `answered`, `live_data`, `not_covered` or `rejected` (the model did not cite its sources properly). `answer` is only filled in for `answered`, `message` holds a warning or the reason there is no answer, and `sources` lists each citation with its link, licence and retrieval date. `trace_id` names the question's trace (below). There is no login, so the server only listens on your own computer.

## Traces

Each question leaves a trace in `data/<corpus>/traces.sqlite`, on your own computer: the steps it went through, how long each took, the chunks found, the token counts, and what each safety check decided and why. It never holds the question, the answer or any source text. The time and the sources used still show what a question was about, so treat the file as private.

Traces are deleted after 30 days. To change that, or to turn tracing off, edit `tracing` in `config.yaml`. Traces are made with [OpenTelemetry](https://opentelemetry.io/), but nothing is sent anywhere.

To see why a question was answered or refused, list the recent ones, then add an id from the list:

```
python -m app traces travel
python -m app traces travel 26de53c8
```

The list shows the time, the command used and the question's length, because the question itself is not saved.

The agent's runs and an assistant's tool calls are listed with `--lookups`: which tool, who chose it, how long it took and how it went, but not what was looked up.

To count what each safety check decided, over all the traces kept:

```
python -m app traces travel --guardrails
```

## Live train times and weather

An MCP server lets an AI assistant look up scheduled Renfe trains, today's delays and cancellations, and the weather forecast in Spain and Portugal, and ask the stored documents. Install its packages, then have your assistant start the second command from this folder:

```
pip install -e '.[mcp]'
python -m app mcp travel
```

These packages need version 2 of `mcp`. If another program on your computer needs version 1, install them in a [virtual environment](https://docs.python.org/3/library/venv.html) instead.

Each live result shows its source and the time of the lookup. It cannot give ticket prices or seats, and it knows about delays for today only. Asking the documents also needs `fetch`, `ingest` and the models set up. The sources, their terms and the design are in [docs/mcp-live-travel.md](docs/mcp-live-travel.md).

Train data: [Renfe Data](https://data.renfe.com/dataset/horarios-de-alta-velocidad-larga-distancia-y-media-distancia) (Origen de los datos: Renfe Operadora), CC BY 4.0. [Weather data by Open-Meteo.com](https://open-meteo.com/), CC BY 4.0.

## Trip check: an agent that asks first

```
python -m app agent travel "Madrid to Seville tomorrow after 3pm, one UK passport, one large suitcase"
```

It shows what it understood and waits for your yes. Then a local model chooses what to look up, and code adds anything it missed, writes a report with sources, and asks before saving it. It needs the `mcp` packages above and the models set up, and it refuses a model that isn't on your computer, because trip details are personal. Each request to save, your answer and the result are recorded in `data/<corpus>/audit/`, without any trip details, and nothing is saved if that record can't be written. `python -m app audit travel` shows who allowed what, and `--verify` checks that no record was changed. How it works, and how well: [docs/agent-design.md](docs/agent-design.md).

## The retrieval check in CI

`python -m evals.gate travel` runs on every pull request, in about a second, with no model, key or download. It chunks, indexes and searches the 11 pages in `travel/ci`, using vectors saved from the real embedding model, and fails if fewer golden questions find every passage they need.

- **Today:** 20 of 23 questions at k=5 and 22 of 23 at k=10, which are also the minimums. The check compares the count, so one question lost and another gained still passes. It prints the name of each.
- **Does it catch anything?** Turning on hybrid search drops k=5 to 16 of 23, and the check fails and names the four questions.
- **What it leaves out:** answers, refusals, and the Renfe and Wikivoyage pages. With fewer pages to confuse search, its scores are not comparable with the full results below.
- **After changing the chunks, the pages or a question,** the saved vectors no longer fit and the check stops. Run it with `--build` on a computer with the downloads and the embedding model. A build can raise the minimum but never lowers it. It refuses to stop checking a question unless you add `--drop-questions`.

## Keep the index in PostgreSQL (optional)

The index is a SQLite file by default. PostgreSQL with pgvector gives the same results, and suits an index that several programs share. To try it on your own computer with Docker:

```
pip install -e '.[pgvector]'
docker run -d --name rag-postgres -p 127.0.0.1:5432:5432 -e POSTGRES_HOST_AUTH_METHOD=trust pgvector/pgvector:pg16
```

That server has no password, so keep it to your own computer. On a managed server, an administrator may have to run `CREATE EXTENSION vector WITH SCHEMA public;` first. After `ingest`, a user with only `USAGE` on the schema and `SELECT` on its tables can search. Set `RAG_POSTGRES_URL` to `postgresql://postgres@127.0.0.1:5432/postgres`, remove the `#` before `postgres_url_env` in `config.yaml`, and run `ingest` again.

| On 442 travel chunks (23 December 2026) | SQLite | pgvector |
| --- | --- | --- |
| Every passage found, k=5 / k=10 | 24/29 / 28/29 | 24/29 / 28/29 |
| One search, median of 200 | 1.4 ms | 4.7 ms |
| Open the index and search, as `ask` does | 10 ms | 23 ms |

The top 10 was the same, in the same order, for all 200 test searches. At this size the choice makes no difference to answers, and both times are tiny next to the 3.5 seconds the answer takes.

## Skills map

What is built, where the code is, and the evidence for it.

| Skill | Code | Evidence | Explained |
| --- | --- | --- | --- |
| Turning web pages into searchable text | [documents.py](app/documents.py), [chunking.py](app/chunking.py) | [Experiment 2](#week-2-experiments): four chunk sizes compared | [Ingestion](https://github.com/leonarduk/RagAndNoBull/wiki/Ingestion) |
| Vector search, written by hand | [store.py](app/store.py), [rag.py](app/rag.py) | 28/29 at k=10 | [Top-k retrieval](https://github.com/leonarduk/RagAndNoBull/wiki/Top-k-retrieval) |
| A second store behind the same interface (PostgreSQL) | [store_pgvector.py](app/store_pgvector.py) | [Same results as SQLite](#keep-the-index-in-postgresql-optional), same contract tests | |
| Keyword search and rank fusion | [keywords.py](app/keywords.py) | Experiment 3: no clear effect, off | [Top-k retrieval](https://github.com/leonarduk/RagAndNoBull/wiki/Top-k-retrieval) |
| Reranking | [rag.py](app/rag.py) | Experiment 4: no clear effect, off | [Reranking](https://github.com/leonarduk/RagAndNoBull/wiki/Reranking) |
| Answers with checked citations | [answer.py](app/answer.py) | 20/29 right, provisional | [Cited answers](https://github.com/leonarduk/RagAndNoBull/wiki/Cited-answers) |
| Refusing | [live_data.py](app/live_data.py), [answer.py](app/answer.py) | 7/9 refused, 1/29 wrongly | [Refusals](https://github.com/leonarduk/RagAndNoBull/wiki/Refusals) |
| Measuring retrieval | [retrieval.py](evals/retrieval.py), [compare.py](evals/compare.py) | Counts, intervals and paired tests | [Retrieval eval](https://github.com/leonarduk/RagAndNoBull/wiki/Retrieval-eval) |
| Using a model as a judge, and its limits | [answers.py](evals/answers.py) | It missed four contradictions | [Answer eval](https://github.com/leonarduk/RagAndNoBull/wiki/Answer-eval) |
| Quality gate in CI | [gate.py](evals/gate.py) | [Fails on a worse search setting](#the-retrieval-check-in-ci) | |
| Tools for AI assistants (MCP) | [mcp_server.py](app/mcp_server.py) | [test_mcp_server.py](tests/test_mcp_server.py) | [Live lookups](https://github.com/leonarduk/RagAndNoBull/wiki/Live-lookups) |
| An agent that needs approval | [agent_run.py](app/agent_run.py), [approval.py](app/approval.py) | [15 invented trips](docs/agent-design.md#testing): 0 of 5 planted instructions got through | [Trip agent](https://github.com/leonarduk/RagAndNoBull/wiki/Trip-agent) |
| Tracing without storing private text | [trace.py](app/trace.py) | [test_trace_commands.py](tests/test_trace_commands.py) looks for private text after every outcome | [Tracing](https://github.com/leonarduk/RagAndNoBull/wiki/Tracing) |
| Keeping restricted text away from hosted models | [sources.py](app/sources.py), [providers.py](app/providers.py) | [test_local_only.py](tests/test_local_only.py) | [Ingestion](https://github.com/leonarduk/RagAndNoBull/wiki/Ingestion) |

## The public page

A plain page where anyone can ask a question and see the answer with its sources, or the refusal. It runs on your own computer and is not online yet:

```
python -m showcase build travel
python -m showcase score travel
python -m showcase serve travel
```

It holds only sources whose licence is verified, limits each visitor, saves no question, and closes when a monthly spending cap is reached. Checks for changed sources and falling quality are built too, with their schedules switched off. How it works and what to set before hosting it: [docs/showcase.md](docs/showcase.md).

## Decisions

Design decisions and the reasons for them are recorded in [DECISIONS.md](DECISIONS.md).

## Results

### Week 2 starting point: 38 questions (22 December 2026)

Both baselines, run again on all 38 development questions, with the same index, models and settings as run 0. The answer prompt has changed since: it now says to prefer official sources when they conflict. The Week 2 experiments are compared with these numbers. Another 12 questions are held out and have not been run.

**Search:** how often it returns the passages needed to answer a question. Run 0 below explains the measures.

| Top k | Recall@k | Questions with every passage found | 95% interval |
| --- | --- | --- | --- |
| 1 | 0.414 | 10/29 | 20-53% |
| 3 | 0.655 | 17/29 | 41-74% |
| 5 | 0.908 | 24/29 | 65-92% |
| 10 | 0.991 | 28/29 | 83-99% |

MRR@10: 0.650.

- **Repeatable:** the 15 questions from run 0 got exactly the same ranks. The 14 added ones scored 12/14 at k=5 and 14/14 at k=10.
- **Misses at 5:** Q2, Q12, Q14, Q22 and Q30. All five need more than one passage.

**Refusals:** whether it refuses what it should, and answers what it can. This does not check whether the answers are right.

| Measure | Result | 95% interval |
| --- | --- | --- |
| Refused, of those that should be | 7/9 | 45-94% |
| Correct refusals, of all refusals | 7/8 | 53-98% |
| Wrongly refused, of those with an answer | 1/29 | 1-17% |

- **Should have refused:** Q9, what you can claim for a suitcase lost on a Renfe train, and Q16, whether a mixed UK and EU group can all use the EU passport lane. For Q9 the model gave the EU amounts for registered luggage, but the sources do not say whether they apply on Renfe trains.
- **Should have answered:** Q20, whether Madeira and the Azores have different entry rules.
- **Run 0 questions:** all 20 had the same outcome as before, despite the changed prompt.
- **Cost:** 34 model calls averaging 3.9 seconds and about 2,300 tokens each, on a local model. The other four questions were caught by the live-data word check.
- **Still small, and probably flattering:** only nine questions should be refused, and some settings were chosen with the first questions in view.
- **Setup:** snapshot `e02cfff641c9`, golden set `749250788cb1`, prompt `c58b812fb127`; models, chunks per question and cut-off as in run 0.

**Answers (first run):** whether the answers are right, and whether their sources support them. A second model, `deepseek-flash`, marked them. **No person has checked its verdicts, so these scores are provisional.**

| Measure | Result | 95% interval |
| --- | --- | --- |
| Correct, of the questions with an answer | 20/29 | 51-83% |
| Addresses the question, of the answers graded | 28/28 | 88-100% |
| Every claim supported by the sources | 20/30 | 49-81% |
| Every claim supported by what it cites | 19/30 | 46-78% |

- **The 29 questions with an answer:** 20 correct, 8 partly right, none wrong, and 1 refused (Q20). Only the 20 count as correct.
- **Why the totals differ:** Q20 was refused, so 28 of the 29 had an answer to grade. The last two rows also include Q9 and Q16, which were answered but should have been refused, making 30.
- **Claims:** 17 of 100 were not supported. One unsupported claim fails the whole answer.
- **The judge misses real mistakes.** Claude, the AI assistant that helped build this, read all 30 replies against their sources and disagreed in places. That is one model reviewing another, not a hand check. The recorded score stays 20/29. By Claude's reading 16 to 19 answers are right, not 20, and four contradict a source, though the judge marked none wrong.
  - **Q17** was marked correct, but says a passport issued over 10 years ago "could still be valid". Its source says otherwise.
  - **Q12, Q23 and Q47** were marked partly right, but each contradicts a source.
  - **Q26, Q30 and Q50** were marked correct with something missing from the expected answer, while Q2, Q7 and Q18 were marked down for that.
  - **Q13** was marked unsupported for saying that UK nationals are not EU nationals, which is too literal.
- **The support check caught all four:** it marked Q12, Q17, Q23 and Q47 as not fully supported.
- **A pattern to work on:** Q5, Q12 and Q47 apply the rule for one train type or group of travellers to another.
- **What was sent:** this run sent DeepSeek 7 extracts from Renfe pages whose terms forbid reuse (Q5, Q6, Q8, Q9 and Q47). Later runs skip such questions when the judge is hosted, so their totals cannot be compared directly with these.
- **Judge usage:** it read 79,152 tokens and wrote 61,444, with no failed verdicts.
- **Setup:** answers from `qwen3.5:9b`; snapshot `e02cfff641c9`, golden set `749250788cb1`, prompt `c58b812fb127`, judge prompt `381b7832c53e`; the eval added in commit `575a83e`. Other settings as for the refusals above.

To run it again, set `DEEPSEEK_API_KEY` or choose another judge in `config.yaml`, then run `python -m evals travel answers`. Expect different totals: Q5's expected answer has been reworded since, and a hosted judge now skips the questions that involve Renfe's pages.

### The public page's smaller set: 34 questions (23 December 2026)

The [public page](#the-public-page) leaves out both Renfe pages, whose licence does not allow reuse, so its scores are measured on the 13 sources it holds. Four questions that need a Renfe page go too: Q5, Q6, Q8 and Q47.

| Measure | Result | 95% interval |
| --- | --- | --- |
| Every passage found, k=10 | 24/25 | 80-99% |
| Refused, of those that should be | 7/9 | 45-94% |
| Wrongly refused, of those with an answer | 1/25 | 1-20% |

- **No other question changed:** the misses are the same as with all 15 sources: Q12 in search, and Q9, Q16 and Q20 in answering or refusing.
- **Repeatable:** a second run gave the same result on every question.
- **What it does not show:** whether the answers are right. The answer eval was not run on this set.
- **Setup:** snapshot `fd7760674a21` (434 chunks), golden set `d59c0a82b578`, both made by `python -m showcase build travel`; code at `b3c0954`; other settings as in the starting point above.

### Week 2 experiments

One change at a time, compared question by question with the starting point above. An effect counts as clear only if an exact sign test gives p < 0.05, which takes at least six questions changing in the same direction. The main measure is every passage found at k=5, chosen before the run, except in experiment 4, which says why.

| Experiment | Every passage found, k=5 | At k=10 | Refusal eval, right outcome | Effect | Kept? |
| --- | --- | --- | --- | --- | --- |
| Starting point | 24/29 | 28/29 | 35/38 | | |
| 1. Embed each chunk with its page title and headings | 23/29 (better: Q30; worse: Q8, Q21; p=1.00) | 26/29 (worse: Q14, Q22; p=0.50) | 35/38 (better: Q16, Q20; worse: Q14, Q33; p=1.00) | No clear effect | No, off by default |
| 2. Chunk size and overlap, three other settings | See below: measured at equal text, not equal k | | Not run | None better; 400 / 50 looks worse | No, 800 / 100 stays |
| 3. Merge keyword search into vector search | 20/29 (better: Q30; worse: Q6, Q7, Q8, Q18, Q21; p=0.22) | 26/29 (worse: Q2, Q14; p=0.50) | 35/38 (no question changed) | No clear effect | No, off by default |
| 4. Rerank the top 20 with a small model | 25/29 (better: Q2, Q14, Q30; worse: Q8, Q21; p=1.00). Main measure, k=3: 22/29, up from 17 (7 better, 2 worse; p=0.18) | 28/29 (no question changed) | 33/38 (worse: Q13, Q33; p=0.50) | No clear effect | No, off by default |
| 5. Give the answer model 5 passages, not 10; the same with the reranker | 24/29; reranked 25/29 (both already known) | 28/29 today | 37/38 (better: Q16, Q20); reranked 35/38 (better: Q16; worse: Q44) | No clear effect. Right results leaned against 5: 20 of 33, from 26 | No, 10 stays |
| 6. Prompt wording for Q9, Q16, Q17 and Q20, nine versions | Not run: search is unchanged | Not run | 35/38 to 37/38 | Fixes came with new mistakes | No, prompt unchanged |
| 7. A second check on each answer by the same local model, two wordings | Not run: search is unchanged | Not run | Not run | Missed more than half of the bad replies | No, not built |

**Experiment 1 (22 December 2026):**

- **What it helped:** telling countries apart. The passport passage for Spain (Q1) moved from rank 5 to 2, and those for Portugal (Q17, Q26) from 3 and 5 to 2.
- **What it cost:** variety. The top 10 came from 3.0 different pages on average, down from 3.5. When a question names a country, chunks from pages with that country in the title push out others it also needs, such as the EU pages on family travel in Q12 and Q14.
- **Setup:** as the starting point, plus `add_headings: true`. An index rebuilt without it scored the same as the starting point on every question.

To repeat it, set `add_headings: true` and a new store path in `config.yaml`, then run `ingest` and both evals. `python -m evals.compare <before.json> <after.json>` compares two saved runs.

**Experiment 2 (22 December 2026): chunk size and overlap.** No setting beat the current one, so chunks stay at 800 characters with 100 overlapping.

Smaller chunks hold less text each, so the same number of chunks is not a fair comparison. These scores count the chunks that fit in a fixed amount of text instead: 4,000 characters is about five chunks today, and 8,000 about ten. The settings and the main measure (4,000 characters) were chosen before the runs.

| Size / overlap | Chunks | Every passage found in 4,000 characters | In 8,000 characters | Passages whole in one chunk |
| --- | --- | --- | --- | --- |
| **800 / 100 (current)** | 442 | 24/29 | 28/29 | 37/43 |
| 400 / 50 | 877 | 18/29 (1 better, 7 worse; p=0.07) | 22/29 (0 better, 6 worse; p=0.03) | 27/43 |
| 1200 / 150 | 298 | 22/29 (2 better, 4 worse; p=0.69) | 25/29 (0 better, 3 worse; p=0.25) | 43/43 |
| 800 / 200 | 511 | 21/29 (2 better, 5 worse; p=0.45) | 23/29 (0 better, 5 worse; p=0.06) | 38/43 |

- **Small chunks look worse:** they split more of the rules, and all six questions that changed at 8,000 characters got worse. Six comparisons were made, so one p of 0.03 is a strong hint, not proof.
- **Large chunks split nothing, but few fit:** only three fill 4,000 characters, which leaves less room for a second page. For questions that need several pages, that cancels the gain.
- **More overlap did not help:** near-copies of the same text take up places in the results.
- **Refusals were not rerun,** because no setting beat the current one.

To repeat it, set `size`, `overlap` and a new store path in `config.yaml`, run `ingest`, then `python -m evals travel -k 1 3 5 10 40 --characters 4000 8000`. `evals.compare` takes `--characters` too.

**Experiment 3 (22 December 2026): keyword search merged with vector search.** No clear effect, and more questions got worse than better, so it is off by default.

- **What was tried:** BM25, the standard keyword method, merged with the vector ranking by reciprocal rank fusion. Both use the usual default constants and were not tuned.
- **Likely reason it did not help:** BM25 rewards rare words, and in 442 chunks of formal text, everyday question words are rare too. In "My train was 90 minutes late. What compensation can I claim?" (Q7), "my" weighs more than "compensation". In Q2, "holder" weighs more than twice as much as "visa".
- **Not tried:** leaving out common question words. That idea came from seeing these results, so it would need its own experiment.
- **Cost:** about 17 ms per question, and no new index or dependency.

To repeat it, set `hybrid: true` under `search` in `config.yaml` and run both evals.

**Experiment 4 (22 December 2026): a reranker.** No clear effect. It looks promising at three passages, but refusals got slightly worse, so it is off by default.

- **What was tried:** vector search finds 20 chunks, then a small model, `bge-reranker-v2-m3`, reads each one with the question and puts them in a new order. The answer model still gets the best 10.
- **Main measure, k=3, chosen before the run:** at k=5 only five questions had room to improve, too few to reach p < 0.05. At k=3 there were twelve.
- **What it helped:** at k=3, seven questions got better (Q1, Q2, Q5, Q6, Q26, Q30, Q47) and two got worse (Q18, Q21). That could still be chance.
- **What it cost:** Q13 was wrongly refused, although both its passages were in the top 3, and Q33 was answered when it should have been refused. At k=10 the search was already finding nearly everything, so there was little to gain.
- **Time:** about 0.25 seconds for 20 chunks on a laptop GPU, but about 5 seconds on its processor. With the answer model loaded as well, 7.5 of the 8 GB of GPU memory was in use.
- **Processor and GPU differ slightly:** k=3 came out the same on both, but at k=5 the processor scored 24/29. The table uses the GPU run.
- **Setup:** code at `d0b9c46`; `bge-reranker-v2-m3-Q8_0.gguf` from `gpustack/bge-reranker-v2-m3-GGUF` (Apache 2.0, SHA-256 starting `a43c7c9b11a4`); snapshot `e02cfff641c9`, golden set `9a7410418b7e`. The starting point was run again first and gave the same results.

To repeat it, start `llama-server` as shown in `config.example.yaml`, add the `llama-server` provider and the `rerank` role, set `rerank: 20` under `search`, and run both evals. Use `-k 3` with `evals.compare`.

**Experiment 5 (22 December 2026): 5 passages instead of 10.** No clear effect, so the answer model still gets 10. The counts lean against 5, and the answer-or-refuse score hid that.

- **What was tried:** the 10 best passages (today), the 5 best, and the 5 best after the reranker from experiment 4 has reordered 20.
- **Main score, fixed before the runs:** right results on 33 questions. An answer needs every fact on a checklist and nothing that contradicts a source. A question the sources do not cover needs a refusal.

| | 10 (today) | 5 | 5, reranked |
| --- | --- | --- | --- |
| Right results, run 1 / run 2 | 26 / 25 of 33 | 20 / 20 | 21 / 21 |
| Against today, run 1 | | 2 better, 8 worse (p=0.11) | 2 better, 7 worse (p=0.18) |
| Against today, run 2 | | 2 better, 7 worse (p=0.18) | 2 better, 6 worse (p=0.29) |
| Answer-or-refuse outcome, both runs | 35/38 | 37/38 | 35/38 |
| Seconds per answer, median of each run | 3.7 / 3.4 | 2.6 / 2.5 | 3.2 / 2.7 |
| Tokens per answer | 2,308 | 1,284 | 1,287 |

- **Better with 5, both ways:** Q16 was refused, as it should be, and Q17 no longer said that a passport issued over 10 years ago could still be valid.
- **Worse with 5:** Q3, Q7, Q11, Q13, Q26, Q30, Q44 and Q50. **Worse with 5, reranked:** Q3, Q7, Q11, Q18, Q21, Q26 and Q44. Q26 counts in run 1 only, because today's own answer to it was wrong in run 2.
- **Mostly not lost evidence:** 5 passages lose part of the marked evidence for five questions (Q2, Q12, Q14, Q22 and Q30). Only Q30 got worse, and Q2, Q12 and Q14 were already wrong. That is one fewer question than a clear result needs, so lost evidence alone could never have shown one. The other seven had all their marked evidence and still got worse: Q3 dropped an item from a list, and Q7 said the opposite of its source about strikes. With the reranker, only Q21 got worse after losing evidence.
- **New contradictions:** with 5, Q3, Q7, Q13, Q20 and Q44 contradict a source where today's reply does not, and so does Q26 in run 1. Reranked, Q3 does, and Q26 in run 1. The rule said any of these blocks a change.
- **The outcome score misled again:** 5 passages scored 37/38, partly because Q20 got an answer. That answer is wrong.
- **"No clear effect" does not mean equal.** If 5 really made one answer in five worse, a test this size would show it only about 4 times in 10.
- **Repeats:** both settings with 5 gave the same results twice. Today's replies matched earlier runs word for word in run 1, but 10 of 38 were worded differently in run 2. The cause is not known.
- **Limits:** only Claude marked the replies. The settings were hidden, but not fully: a citation above [5] can only come from 10 passages, and Claude had read many of today's replies before. Three marks against 5 (Q13, Q44 and Q50) are judgement calls. Counted as right, they make it 23 of 33, with 2 better and 5 worse in run 1. Q5, Q6, Q8, Q9 and Q47 involve Renfe's pages, so only their outcomes were checked, and none changed. The hosted judge was not used, and these questions have been studied many times.
- **Setup:** code at `171e2f4`; snapshot `e02cfff641c9`, golden set `9a7410418b7e`, prompt `c58b812fb127`; the reranker as in experiment 4, on the graphics card.

To repeat the outcome scores, run `python -m evals travel refusal -k 5`, with and without the reranker settings.

**Experiment 6 (22 December 2026): prompt wording for four wrong answers.** None of the nine wordings passed, so the prompt is unchanged.

- **What was tried:** one general sentence at a time, three wordings for each of three aims. Q17: stop reversing the passport rule. Q9 and Q16: refuse when the sources only cover a related case. Q20: use a source that says it also covers the islands.
- **The test, agreed before the runs:** the question must come right, along with at least three of four rewordings of it. No other development question may get worse, including by losing a condition or gaining a mistake.
- **Repeats:** three unchanged runs gave the same replies word for word, and each wording did so twice. The rewordings show more than repeats do.

| Aim | Did any wording fix it? | Why none was kept |
| --- | --- | --- |
| Q17 | Two of three did, with three of four rewordings right | Q26 then gave Wikivoyage's weaker passport rule without naming it as Wikivoyage's, and Q44 implied that meat can be brought in if declared |
| Q9 and Q16 | One of three made Q16 refuse, with three of four rewordings. None made Q9 refuse | The same faults in Q26 and Q44, and Q11 lost a condition |
| Q20 | Two of three got a reply | Neither reply answers the question: both say the sources do not settle it. One also turned Q19's proper refusal into a vague reply |

- **The score alone would have misled:** the wording that made Q16 refuse scored 37/38, up from 35/38. One of its two gains was Q20 replying that the sources do not say.
- **Small edits reach far:** each wording changed the text of 21 to 25 of the 38 replies.
- **Limits:** these questions had already been studied, so this is tuning on the development set. Claude compared the changed replies with the expected answers, and no person has checked that. The changed replies to Q5, Q6, Q8, Q9 and Q47 can quote Renfe's pages and were not read, so only their outcomes count here. The hosted judge was not used.
- **Setup:** golden set `9a7410418b7e`, starting prompt `c58b812fb127`; everything else as the starting point.

**Experiment 7 (22 December 2026): a second check on each answer.** It failed at the first stage, so it was not built into the service.

- **What was tried:** after an answer is written, the same local model is asked whether the sources support it. An unsupported answer would become a refusal. Two wordings: A gives one verdict on the weakest statement, and B gives one for each sentence.
- **The test, fixed before the first call:** 26 saved replies to eight questions to choose a wording, then 65 replies to other questions to score it. Neither wording passed the first stage, so the second was not run. Nothing is known about how the check would do on Q9, Q16 or Q17.

| Replies blocked | Needed, in each run | A, run 1 | A, run 2 | B, run 1 | B, run 2 |
| --- | --- | --- | --- | --- | --- |
| Bad replies to Q12 | at least 2 of 3 | 1 | 2 | 1 | 1 |
| Bad replies to Q44 | at least 6 of 8 | 4 | 3 | 4 | 2 |
| Good replies | at most 1 of 15 | 1 | 1 | 2 | 2 |

- **How it failed:** A often picked out the faulty statement, quoted the source that contradicts it, and still called it supported. B sometimes judged one sentence of two, or compared a sentence about food with the passport rules. A blocked the good reply to Q7, and B both good replies to Q44.
- **Repeats:** the two runs disagreed on 2 of 26 replies for each wording.
- **Added time:** about 3 seconds per answer for A and 4 for B (medians), when nothing else was using the model.
- **Limits:** 27 of the 104 calls took over 12 seconds, probably because other work was using the model. Those verdicts are kept. Each wording had already missed a mark in its first run, on replies checked at normal speed. No person has checked the labels: 18 of the 26 rest only on Claude's reading, including all eight bad Q44 replies. Without Q44's bad replies, both wordings still miss the mark for Q12.
- **Setup:** `qwen3.5:9b`, temperature 0, thinking off, through Ollama's own address, which gives an error if a prompt is too long. The longest was 2,394 tokens. Snapshot and golden set as for experiment 4.

### Second subject: first run, before any fix (23 December 2026)

Can the service take on a new subject with only a new folder? `python-docs/` holds four pages of Python documentation and 12 questions: 8 with an answer, 4 that should be refused. The pass rule was fixed before the first download, and nothing in `app/` or `evals/` was changed for this run.

**Every step ran:** download, snapshot, passage check, indexing, search, `ask`, the web endpoint, and the retrieval and refusal evals. **It is not a clean pass**, because the answer eval's judge is told it is grading "travel rules" (`evals/answers.py`). That eval sends replies to a paid model and was not run.

**Fixed since:** the subject is now a line in each corpus's `settings.yaml`. Travel's judge gets exactly the same instructions as before, so its scores still stand. Code keeps its indentation, and `role="main"` now marks the content of a page, so footers and "¶" marks are left out. All 15 travel pages convert to exactly the same text as before, so their index and scores did not need a new run.

After those fixes, on the same 12 questions: every passage found for 6/8 at k=5 and 7/8 at k=10, with refusals unchanged. That is too few questions to call it an improvement. The Q8 passage is still not found, but the reply now says the version is not stated instead of giving a wrong one. `--no-pip` is still offered. Nothing was tuned for either.

| Measure | Result |
|---|---|
| Every passage found, k=5 / k=10 | 4/8 / 7/8 |
| Refused when it should be | 4/4 |
| Wrongly refused | 0/8 |

With so few questions these scores show that the evals work on a new subject, not how good the answers are.

What the run showed:

- **One wrong answer.** Q8 asks which versions first included `zoneinfo` and `tomllib`. The passage saying `tomllib` was added in 3.11 was not in the top 10, and the model said 3.14, from a deprecation note.
- **An option from an example script.** For a virtual environment without pip, the reply gave the right `--without-pip`, but first offered `--no-pip`, which belongs to a sample script on the page and not to `venv`.
- **Code examples lose their indentation** when a page is converted to text, which can break Python code.
- **Page footers and "¶" marks are indexed**, because these pages have no `<main>` element. The footer includes a build time, so a new download can differ when the content has not changed.
- **The 0.65 cut-off is set per model, not per subject.** It fitted here: the lowest best match for an answerable question was 0.70. Two of the three questions the pages do not cover fell below it (0.60 and 0.62); the model itself refused the third (0.68).

The train, weather and trip-agent tools are for travel only and were not part of this test.

Setup: code at `e146e24`, snapshot `25389f018e82`, golden set `492f8ce61b10`, `nomic-embed-text` and `qwen3.5:9b` through Ollama, 10 passages.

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
- **Not a random sample:** the questions easiest to check were verified first. Four answerable questions had not been verified at the time and were left out.
- **Misses at 5:** Q2, Q12 and Q22. All three need more than one passage.

To repeat it, set up `config.yaml` and Ollama, then run `python -m app fetch travel`, `python -m app ingest travel` and `python -m evals travel`. The live pages change, so a new download may not match the snapshot; the eval stops if it doesn't.

### Run 0: refusal baseline (21 December 2026)

Whether the system refuses questions it should, and answers the ones it can. This does not check whether the answers are right.

| Measure | Result | 95% interval |
| --- | --- | --- |
| Refused, of those that should be | 4/5 | 38-96% |
| Correct refusals, of all refusals | 4/4 | 51-100% |
| Wrongly refused, of those with an answer | 0/15 | 0-20% |

- **Setup:** 20 verified questions; `qwen3.5:9b` with thinking off and `nomic-embed-text`, both through Ollama; 10 chunks per question, relevance cut-off 0.65; snapshot `e02cfff641c9`, golden set `e2a6e04386e8`.
- **The miss:** Q16, whether a mixed UK and EU group can all use the EU passport lane. The sources do not say, but the model answered.
- **Probably flattering:** the live-data word list and the cut-off were set with these questions in view, so expect worse on new ones. Held-out questions come later.
- **Left out:** four answerable questions had not been verified at the time. In a debug run, one of them (Q20) was wrongly refused.
- **Small sample:** only five questions should be refused, and three of those are caught by the live-data word check, not by the model.

To repeat it, follow the steps above, then run `python -m evals travel refusal`.

## Licence

[PolyForm Noncommercial 1.0.0](LICENSE). The code is source-available: free to read, run and modify for noncommercial purposes. Commercial use needs the author's permission.

The licence covers this project's own code and writing. It does not cover text quoted or copied from third-party sources, which keeps its own licence: the passages quoted in a golden set (for [travel](travel/golden.csv), the credits are in [travel/NOTICE.md](travel/NOTICE.md)) and the pages committed for CI ([travel/ci/NOTICE.md](travel/ci/NOTICE.md)). The Wikivoyage passages are under CC BY-SA 4.0, a share-alike licence. What each travel source allows is in [docs/source-licences.md](docs/source-licences.md).
