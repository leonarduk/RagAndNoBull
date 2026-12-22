# Plan for Weeks 7-9: tracing, guardrail logging and audit trails

Status: proposal, written 22 December 2026 against `origin/main` at `b2e0a2e`. Nothing here is built. Values marked "proposed" need the owner's go-ahead. Decisions 1 and 2 in section 8 were made by the owner on 22 December 2026; the rest are open.

**In short:** tracing and guardrail logging need only what is already built, so they can start now. The audit trail records approved actions, so it waits for the approval-gated agent. The travel lookup (MCP) server adds one more step to trace but is not required, and the Azure and Bedrock port is not needed. Write it by hand with the standard library, and store no question, answer or source text by default.

## 1. What the three parts are for

| Part | Question it answers | Example | If it cannot be written |
| --- | --- | --- | --- |
| **Tracing** | What happened to this question, and where did the time go? | Search took 0.1 s and the model 3.8 s; chunks 4 and 7 were cited | Answer anyway, and print a warning |
| **Guardrail logging** | Which safety check stopped this question, or let it through, and why? | Refused by the relevance cut-off: best score 0.58, needed 0.65 | Same as tracing |
| **Audit trail** | Who allowed this action, what exactly did they allow, and what came of it? | The owner approved one tool call at 14:02; it finished at 14:03 | Do not perform the action |

How they differ:

- **A trace is for debugging.** It is disposable, kept briefly and may have gaps.
- **A guardrail log is for checking the safety rules.** It records every check that ran, not only those that fired. Without the ones that let a question through, you cannot tell a rule that is never needed from one that never works. It is part of the trace, not a second system.
- **An audit trail is evidence.** It covers actions, not questions. It is only added to, never edited, and is written before the action happens. It is a separate file, because its rules on failure and deletion are the opposite of a trace's.

A guardrail, here, is any check that can refuse a question, reject a reply or add a warning. Five exist today:

| Check | Where | What it decides |
| --- | --- | --- |
| Live-data word check | `app/live_data.py` | Refuse before searching |
| Relevance cut-off | `answer_question` in `app/answer.py` | Refuse if the best chunk scores too low |
| Model's not-covered reply | `check_reply` in `app/answer.py` | Refuse |
| Citation check | `check_reply` in `app/answer.py` | Reject a reply with no citation, or one it was not given |
| Community-source warning | `Answer.community_note` in `app/answer.py` | Answer, with a warning |

`app/api.py` also turns away malformed requests. Those never become a question, so they are out of scope.

## 2. Dependencies

| Piece of work | Needs | State of what it needs | Can start now? |
| --- | --- | --- | --- |
| Trace store and step timings | `answer_question`, `retrieve`, `ask`, `serve` | Built | Yes |
| Provider, model and token counts in a trace | Provider roles; `last_usage` on the generator | Built | Yes |
| Guardrail decisions in a trace | The five checks above | Built, but the live-data check returns only yes or no, so it needs a small change to say why | Yes |
| Check traces against the refusal eval | `evals/refusal.py` | Built; Week 2 is changing `evals/` | Yes, after the answer eval merges |
| Cost per question | Token counts; a price table in configuration | Token counts built; price table not found in the code | Tokens yes, money later |
| Tool-call steps in a trace | The MCP server | Planned, no code | No |
| Audit trail | The approval-gated agent: its actions and its approval step | Planned, no code or design found | No |
| Azure and Bedrock port | | Not needed: a trace records whichever provider is configured | |
| pgvector store | | Not needed: tracing sits above the store interface | |

Two points about the existing plan:

- **Week 3 overlaps with Week 7.** `PLAN.md` lists "structured request logging: question, retrieved chunk IDs, answer, latency, cost" in Week 3 and says Weeks 7-9 build on it. Tasks 1 to 3 below are that item (decided), so build them once, whichever week comes first.
- **Week 3 says to log the question and answer.** The owner has decided against that: traces leave both out by default (section 4). `PLAN.md` still has the old wording.

Weeks 7-9 are independent of Weeks 4-6 for the first two parts only. If the agent is not built, drop the audit trail. An audit trail of invented actions would prove nothing.

## 3. Scope and order

Each task is one reviewable change with its tests. No hours are given, because there is nothing measured to base them on.

### Week 7: tracing

1. **Trace store.** A new `app/trace.py`: a trace with timed steps, saved to SQLite, and deletion by age.
   *Done when:* a trace can be saved, read back and deleted by age in offline tests, and a failed write prints a warning instead of raising an error.
2. **Trace the pipeline.** `answer_question` and `retrieve` take an optional trace and record the steps in section 4. No answer changes.
   *Done when:* each outcome (answered, live data, not covered by score, not covered by the model, rejected, error) produces the expected steps, and the existing tests pass unchanged.
3. **Turn it on.** `ask` and `serve` save a trace for each question. Settings go in `config.example.yaml`. `POST /ask` also returns the trace's id.
   *Done when:* the leak test in section 6 passes for both commands, and old traces are deleted when either command starts.
4. **Read a trace.** `python -m app traces <corpus>` lists recent traces; adding an id shows one, step by step.
   *Done when:* the owner can say why a question was refused from this output alone.

### Week 8: guardrail logging

5. **Say why the live-data check fired.** Return the rule that matched, or the exception that let the question through, instead of only yes or no.
   *Done when:* the reason is tested for each kind of rule, and every existing live-data test gives the same decision as before.
6. **Record every guardrail decision.** One row per check that ran: its name, its decision, a fixed reason code and the numbers behind it.
   *Done when:* tests cover both the "stopped" and "let through" case for each check.
7. **Guardrail report.** `python -m app traces <corpus> --guardrails` counts how often each check ran and what it decided, over the traces still kept.
   *Done when:* the counts match a small hand-counted set of traces.
8. **Check it against the refusal eval.** Tag each trace from an eval run with its golden question's id, then compare the two records.
   *Done when:* the deciding step in the trace matches the eval's outcome on all 38 development questions. This never uses the held-out ones.

### Week 9: audit trail (only once the agent exists)

9. **Audit store.** A separate file that can only be added to, with a command to verify it.
   *Done when:* tests show that editing, deleting or reordering a record is refused or detected.
10. **Record the agent's actions.** Write the proposal, the approval or rejection, the start, and the result.
    *Done when:* no action runs without an earlier matching approval, and none runs if the audit file cannot be written.
11. **Show one action's history.** From proposal to result, with a link to its trace.
    *Done when:* the demo answers "what did the agent do, and who allowed it?" from the record alone.

### If the MCP server exists

12. **Trace tool calls.** One step per call: tool name, site, duration, status and time of lookup. Leave out the argument values and the reply.
    *Done when:* a recorded lookup and a failed one both appear in a trace, and the leak test covers their arguments.

### Cut order

If time is short, cut from the top:

1. The optional OpenTelemetry comparison (section 5).
2. Task 12, tool calls.
3. Task 7, the report: a database query gives the same counts.
4. Task 11, the action history view.

Protect tasks 1 to 3, 5 and 6 first. If the agent exists, protect 9 and 10 too.

### Out of scope

- Dashboards, a web page for traces, alerts and metrics servers.
- Hosted tracing services.
- New guardrails, or tuning the current ones. This work only records them. Changing one is an experiment with its own results row.
- Logging real personal data, several users, or logins.
- Any claim that the audit trail meets a legal or regulatory standard.

## 4. What is recorded for one question

### Fields

| Group | Recorded | Notes |
| --- | --- | --- |
| Identity | Random trace id, UTC start time, corpus, entry point (`ask`, `serve` or eval) | Golden question id for eval runs only |
| Question | Its length in characters | Not the text, and not a plain hash: a short question can be guessed and checked against a hash |
| Outcome | Status, or `error` with the kind of error | Never the error message: `ProviderError` can include part of the server's reply, which may repeat the question |
| Steps | Name, duration and status for: live-data check, embed question, search, relevance check, generate, citation check | A step that did not run is absent. Durations use Python's `perf_counter` |
| Models | Provider profile name, embedding model, generation model, reasoning setting | Not the server's address, which can hold credentials |
| Tokens | Prompt and reply counts, if the server reports them | Work out cost when reporting, because prices change |
| Settings | Chunks per question, cut-off, search type, prompt and settings checksums | Same names as the eval output, so the two can be compared |
| Chunks | For each chunk found: source id, start and end position, page checksum, rank, score, and whether it was cited | The text can be looked up in the local index or download while that version is kept |
| Guardrails | Check name, decision, reason code, numbers | See below |

Reasons are fixed codes, never copied text:

| Check | Example of what is recorded |
| --- | --- |
| Live data | `always`, `with_specific_time`, `exception` or `no_match`, and the matching phrase from `settings.yaml`. Record that a date was present, but not which date, because the date comes from the question |
| Relevance | Best score 0.58, cut-off 0.65 |
| Not covered | `exact`, or `marker_with_extra_text` |
| Citations | `empty_reply`, `no_citation` or `unknown_citation` |
| Community warning | Shown or not |

### Example

An invented example of a refused question:

```json
{
  "trace_id": "3f0c...",
  "started_at": "2027-02-15T14:02:11Z",
  "corpus": "travel",
  "entry": "serve",
  "question_characters": 48,
  "status": "not_covered",
  "steps": [
    {"name": "live_data", "ms": 0.4},
    {"name": "embed", "ms": 61.0},
    {"name": "search", "ms": 9.2},
    {"name": "relevance", "ms": 0.1}
  ],
  "guardrails": [
    {"check": "live_data", "decision": "allowed", "reason": "no_match"},
    {"check": "relevance", "decision": "refused", "reason": "below_cutoff", "score": 0.58, "cutoff": 0.65}
  ]
}
```

No generate step appears because the model was never asked.

### Where it is stored and for how long

| Record | Place | Kept for (proposed) |
| --- | --- | --- |
| Traces and guardrail decisions | `data/<corpus>/traces.sqlite` | 30 days |
| Question text, if turned on | A separate table in the same file | 7 days |
| Audit trail | `data/<corpus>/audit/`, one file a year | Until the owner deletes a whole file |

- `data/` and `*.sqlite` are already in `.gitignore`, so neither can be committed by accident. Results published in the README are counts only.
- SQLite is already in use, needs no new dependency, and makes deletion by age and counting simple. A plain log file would be easier to write but harder to prune and query.
- Turn on SQLite's `secure_delete`. It is [normally off](https://www.sqlite.org/pragma.html#pragma_secure_delete), which can leave deleted text in the file (checked 22 December 2026). This does not cover backups.

### What must never be logged

- **Secrets:** API keys, request headers, environment variables, server addresses, or a dump of `config.yaml`.
- **Personal data:** names, bookings, itineraries, passport details, budgets, or a caller's network address.
- **Source text:** chunk text, snippets, or the prompt sent to the model, which contains the chunks. Renfe states no reuse terms, so its text must not be copied into logs. Applying this to every source is simpler and safer than checking each licence.
- **Answer text:** it can quote a source or repeat the question. Store its length and its citations.

Build each record from a fixed list of allowed fields. Trying to find and remove private text afterwards misses things.

Even so, a trace is not anonymous. The time and the chunks used show the topic of a question, so treat the file as private.

### Question text

A question can hold personal details, such as "I'm flying on 14 March with my son, who has a Spanish passport".

- **Default (decided):** do not store it. To investigate a bad answer, ask the question again; for eval runs, the question's id is enough.
- **Opt-in for debugging:** a `question_text` setting, off by default, that prints a warning at start-up and deletes the text after 7 days. Never use it with real private data. Leave it out until it is needed.

The trace's rules cover only the trace. A question also goes to the configured model, and `ask` leaves it in the shell's history.

### What the audit trail records

One record for each event in an action's life: `proposed`, then `approved`, `rejected` or `expired`, then `started`, then `finished` or `failed`.

- **Fields:** event number, UTC time, action id, trace id, tool name, who acted (`agent` or `owner`, never a personal name), result code, and the checksum of the previous record.
- **Arguments:** only fields each tool declares safe, plus a checksum of the full set. An approval covers those exact arguments, so any change needs a new one. The checksum has the guessing problem described above, so review this before using anything but synthetic data.
- **Order:** `started` is saved before the action runs. A `started` with no result means the outcome is unknown, and must be shown that way, not as a failure.
- **Tamper evidence:** database triggers block edits, and the chain of checksums reveals most changes. Someone who controls the file can still remove the triggers and rebuild the chain, or cut records off the end. Noting the latest checksum elsewhere catches both. Call it "tamper-evident", not "tamper-proof".

## 5. Options for tracing

Facts below were checked on the linked official pages on 22 December 2026.

| Option | For | Against |
| --- | --- | --- |
| **Written by hand (recommended)** | No new dependency; works offline; fits the rule to hand-roll first; the fixed field list is ours to test | No ready-made viewer; other tools cannot read it |
| **OpenTelemetry**, the common open standard | Traces are [stable in Python](https://opentelemetry.io/docs/languages/python/); widely recognised; many tools can read it | [The SDK](https://pypi.org/project/opentelemetry-sdk/) (1.46.2) brings in three more packages. You still need somewhere to view traces. The [conventions for AI calls](https://github.com/open-telemetry/semantic-conventions-genai) are marked "Development", had their first release (0.1.0) on 21 November 2026, and may change |
| **Langfuse**, self-hosted or cloud | Built for AI applications, with a viewer. [Mostly MIT-licensed](https://github.com/langfuse/langfuse/blob/main/LICENSE) | [Self-hosting](https://langfuse.com/self-hosting) needs two app containers plus Postgres, ClickHouse, Redis or Valkey, and file storage. The [free cloud plan](https://langfuse.com/pricing) gives 50,000 units a month and 30 days of access |
| **Arize Phoenix**, self-hosted | [Free to self-host](https://arize.com/docs/phoenix/self-hosting/license) | Another service and dependency to run. The Elastic License 2.0 is source-available |
| **LangSmith** | Hosted viewer; [free plan](https://www.langchain.com/pricing) with 5,000 base traces a month and one seat | Self-hosting is on the Enterprise plan only |

**Recommendation: write it by hand.** One process on one computer has at most six steps per question. The hard part is deciding what to leave out, and no library does that: OpenTelemetry's own guidance says it [cannot tell what is sensitive](https://opentelemetry.io/docs/security/handling-sensitive-data/) in your application.

**Avoid the cloud versions.** They need an account, and questions typed by a user would leave the computer. The repo's rule is that hosted services get public documents only.

The OpenTelemetry conventions also support the choice in section 4: they say prompts and replies [should not be captured by default](https://github.com/open-telemetry/semantic-conventions-genai/blob/main/docs/README.md#capturing-instructions-inputs-and-outputs).

**Optional last step:** export a few traces to OpenTelemetry and compare the two, as the project does with frameworks. It needs the owner's approval for the dependency. Reconsider OpenTelemetry properly if the service is split across several processes, if traces must go to a shared tool, or once the AI conventions are stable.

## 6. Tests and measures of success

### Offline tests

All use `FakeGenerator`, `HashEmbedder`, a temporary folder and a fake clock. They run on Linux and Windows like the rest.

- **Each outcome:** the expected steps, guardrail decisions and status, including a model error part-way through.
- **Leaks, the most important test:** put a unique marker in the question, a chunk, the model's reply, the API key, the server address and an error message. Run every outcome, then search the raw bytes of the trace file for each marker. None may appear.
- **Failure:** with the trace file locked or read-only, the answer is unchanged and a warning is printed.
- **Deletion:** old traces go, new ones stay, and the deleted bytes are gone from the file.
- **Threads:** several requests to `serve` give separate, complete traces.
- **Audit:** an action with no approval, a changed argument, an unwritable file, a crash between `started` and the result, and an edited record.

### Measures of success

| Measure | Target (proposed) |
| --- | --- |
| Deciding step in the trace matches the refusal eval | 38 of 38 development questions |
| Markers found in the leak test | 0 |
| Eval outcomes that change when tracing is on | 0, comparing two runs with the same models. If any differ, first repeat a run without tracing to see how much the model varies by itself |
| Added time per question | Median under 50 ms. Model calls average 3.9 s in the README's baseline |
| Actions with no earlier matching approval | 0 |

The 38 of 38 is a check that the records are right. It says nothing about how good the guardrails are, which is the refusal eval's job.

## 7. Risks

| Risk | What to do |
| --- | --- |
| Private text gets into a log by a side route, such as an error message | Fixed list of fields, fixed reason codes, and the leak test |
| Not storing questions makes real failures hard to reproduce | Accept it for now; add the opt-in setting if it proves a problem |
| Clashes with the Week 2 work in `evals/` | Do task 8 after that merges. Tasks 1 to 7 need no change in `evals/` |
| Request logging gets built twice, in Week 3 and Week 7 | Decided: tasks 1 to 3 are the Week 3 item. Update `PLAN.md` to say so |
| Real use tempts changes to the guardrails without measurement | Turn a missed refusal into a new golden question, then run an experiment |
| The held-out questions leak into tuning | No task runs them. If their final run is traced, do not use those traces for tuning |
| The audit design does not fit the agent | Do not build it first. Give the agent's design the four needs below |
| Work grows into a monitoring product | Keep to the out-of-scope list |

What the agent's design should provide so an audit trail can be added without rework:

1. One place in the code that every action passes through.
2. A stable id for each proposed action.
3. An approval tied to exact arguments, with an expiry time.
4. A list, for each tool, of which arguments are safe to record.

## 8. Decisions for the owner

| # | Decision | Status | Answer or recommendation |
| --- | --- | --- | --- |
| 1 | Store question and answer text? `PLAN.md` Week 3 says yes | **Decided**, 22 December 2026 | No, not by default. Revisit if other people use the service, or bad answers keep proving impossible to reproduce |
| 2 | Are tasks 1 to 3 the Week 3 request logging item? | **Decided**, 22 December 2026 | Yes, build them once |
| 3 | Write tracing by hand, or add OpenTelemetry? | Open | By hand; compare later if wanted |
| 4 | Is tracing on by default? | Open | Yes, since it holds no text |
| 5 | How long to keep records? | Open | Traces 30 days; audit files until deleted by hand |
| 6 | If the agent is not built, what happens to Week 9? | Open | Drop the audit trail |
| 7 | Do Weeks 7-9 belong in this repo? `PLAN.md` says they are part of the wider skills plan | Open | Yes for tracing and guardrails, which describe this service. The audit trail goes wherever the agent lives |
