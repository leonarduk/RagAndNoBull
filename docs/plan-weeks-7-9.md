# Plan for Weeks 7-9: tracing, guardrail logging and audit trails

Status: proposal, written 22 December 2026 and updated the same day against `main` at `18bf712`, after the MCP server, the answer eval and the approval-gated agent were merged. All 12 tasks are now built. Values marked "proposed" need the owner's go-ahead. Section 8 lists what is decided and what is open.

**In short:** everything these three parts depend on is now built, so all of them can start, the audit trail included. The agent already keeps a run log, but it is not an audit trail: it records an approval only after the action, can be edited, and holds trip details with no end date. Tracing uses OpenTelemetry and saves to SQLite on this computer (decided); write the audit trail by hand with the standard library. Store no question, answer or source text by default.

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

A guardrail, here, is any check that can refuse a question, reject a reply or add a warning. Six protect the answering of questions today:

| Check | Where | What it decides |
| --- | --- | --- |
| Live-data word check | `app/live_data.py` | Refuse before searching |
| Relevance cut-off | `answer_question` in `app/answer.py` | Refuse if the best chunk scores too low |
| Hosted-model check | `answer_question` in `app/answer.py` | Block the question if the search found text that may not go to a hosted model |
| Model's not-covered reply | `check_reply` in `app/answer.py` | Refuse |
| Citation check | `check_reply` in `app/answer.py` | Reject a reply with no citation, or one it was not given |
| Community-source warning | `Answer.community_note` in `app/answer.py` | Answer, with a warning |

The agent adds four of its own:

| Check | Where | What it decides |
| --- | --- | --- |
| Local model only | `require_local` in `app/providers.py` | Refuse to start |
| Form confirmation | `app/form.py` | Look nothing up until the person agrees |
| Lookup rules | `_problem` and the limits in `app/agent.py` | Refuse a lookup the model chose, or stop it choosing more |
| Approval gate | `Gate` in `app/approval.py` | Perform an action only after a yes. This belongs to the audit trail, not the trace |

`app/api.py` and `app/mcp_server.py` also turn away malformed requests. Those never become a question, so they are out of scope.

## 2. Dependencies

| Piece of work | Needs | State of what it needs | Can start now? |
| --- | --- | --- | --- |
| Trace store and step timings | `answer_question`, `retrieve`, and `build_ask` in `app/cli.py`, which `ask`, `serve`, `mcp` and the agent all use | Built | Yes |
| Provider, model and token counts in a trace | Provider roles; `last_usage` on the generator | Built | Yes |
| Guardrail decisions in a trace | The checks above | Built, but the live-data check returns only yes or no, so it needs a small change to say why | Yes |
| Check traces against the refusal eval | `evals/refusal.py` | Built, and the answer eval that was changing `evals/` is merged | Yes |
| Cost per question | Token counts; a price table in configuration | Token counts built; price table not found in the code | Tokens yes, money later |
| Tool-call steps in a trace | The MCP server and the agent's lookups | Built | Yes |
| Audit trail | The approval-gated agent: its actions and its approval step | Built, with one action (`save_report`) | Yes |
| Azure port (Bedrock is set aside) | | Not needed: a trace records whichever provider is configured | |
| pgvector store | | Not needed: tracing sits above the store interface | |

Points about the existing plan:

- **Week 3 overlaps with Week 7.** The structured request logging in Week 3 of `PLAN.md` is tasks 1 to 3 below (decided), so build them once, whichever week comes first.
- **No question or answer text by default.** Week 3 used to say to log both. The owner decided against it (section 4).

- **Week 11 needs this.** The public demo is to show why each question was answered or refused, which tasks 2 and 6 record. It also means other people will use the service, which is the point at which decision 1 should be looked at again.
- **Each piece of work ends with learning steps** (`PLAN.md`, "Learning as we go"): a wiki page, one file to read, something to try and three questions. That applies to each week below.

### What the agent already records

Each run adds one JSON line per step to `data/<corpus>/runs/`: the confirmed form, each lookup with its inputs, status and time, each refused lookup, and the outcome of the approval. It is a good debugging log, but it leaves gaps that this plan has to close:

| Gap | Why it matters |
| --- | --- |
| The approval is written after the file is saved | If that write fails, the action has happened with no record |
| It can be edited or deleted without a sign | It is not evidence |
| It holds the form and the questions asked | These are personal, and decision 1 says not to store question text by default |
| Nothing deletes old runs | Trip details build up |
| A model failure is logged with its full error message | `ProviderError` can include part of the server's reply |

It stays on this computer and out of git, so none of this is a leak. What to do with it is decision 8.

## 3. Scope and order

Each task is one reviewable change with its tests. No hours are given, because there is nothing measured to base them on.

### Week 7: tracing

**Tasks 1 to 4 are built**, in `app/trace.py` and `app/trace_text.py`. Tracing added 12 ms per question: the median of 190 pairs, measured as section 6 describes, but with a fixed vector in place of the embedding model. With guardrail decisions as well it was 15 ms, measured the same way on 23 December 2026.

1. **Trace store.** A new `app/trace.py`: a trace with timed steps, saved to SQLite, and deletion by age.
   *Done when:* a trace can be saved, read back and deleted by age in offline tests, and a failed write prints a warning instead of raising an error.
2. **Trace the pipeline.** `answer_question` and `retrieve` take an optional trace and record the steps in section 4. No answer changes.
   *Done when:* each outcome (answered, live data, not covered by score, not covered by the model, blocked, rejected, error) produces the expected steps, and the existing tests pass unchanged. Token counts are returned with each reply, and a test with overlapping requests shows that none gets another's counts. Today they come from `last_usage`, which every request to one generator shares.
3. **Turn it on.** `ask`, `serve`, `mcp` and the agent's document questions save a trace for each question, from `build_ask`. Settings go in `config.example.yaml`. `POST /ask` also returns the trace's id. That only adds a field, so clients that ignore unknown fields are unaffected; one that rejects them (a strict schema) would break. Before shipping, confirm that no client does, or put the field behind an opt-in flag.
   *Done when:* the leak test in section 6 passes for every command, and old traces are deleted when any of them starts. In `mcp`, warnings go to stderr, because stdout belongs to the protocol. The median time added per question is under 50 ms, measured as section 6 describes.
4. **Read a trace.** `python -m app traces <corpus>` lists recent traces; adding an id shows one, step by step.
   *Done when:* the owner can say why a question was refused from this output alone.

### Week 8: guardrail logging

**Tasks 5 to 8 are built.** On 23 December 2026 the traces matched the refusal eval on all 38 development questions, with `qwen3.5:9b` on this computer. The outcome is worked out from the recorded decisions alone, not from the trace's status. Every outcome, reply and token count was the same as in the last run before decisions were recorded.

That run also showed that the relevance cut-off stopped none of the 38, so these questions do not test it. All four refusals by the model had extra text around the marker.

Four choices the plan left open:

- **An eval's traces go in their own file** beside its results in `evals/output/`, so 38 test questions do not swamp the counts of real ones.

- **An exception is recorded only when it changed the decision**, so `exception` means that the question would otherwise have been refused. "Can I get a refund?" is `no_match`.
- **An agent run gets its own trace**, because its lookup rules belong to no single question. `TraceStore.recent` returns questions unless it is asked for runs.
- **The local-model check and the form confirmation are not recorded.** Both happen before a run starts, and a run that never started leaves no trace.

5. **Say why the live-data check fired.** Return the rule that matched, or the exception that let the question through, instead of only yes or no.
   *Done when:* the reason is tested for each kind of rule, and every existing live-data test gives the same decision as before.
6. **Record every guardrail decision.** One row per check that ran, the agent's lookup rules included: its name, its decision, a fixed reason code and the numbers behind it.
   *Done when:* tests cover both the "stopped" and "let through" case for each check.
7. **Guardrail report.** `python -m app traces <corpus> --guardrails` counts how often each check ran and what it decided, over the traces still kept.
   *Done when:* the counts match a small hand-counted set of traces.
8. **Check it against the refusal eval.** Tag each trace from an eval run with its golden question's id, then compare the two records.
   *Done when:* the deciding step in the trace matches the eval's outcome on all 38 development questions, with a local model so that none is blocked. This never uses the held-out ones.

### Week 9: audit trail

**Tasks 9 to 11 are built**, in `app/audit.py`, `app/audit_text.py` and the gate in `app/approval.py`. `python -m app audit <corpus>` lists actions, an id shows one, and `--verify` looks for changes. `--verify <checksum>` also finds records cut off the end, if you noted that checksum earlier. There is one SQLite file a year. Details may only be numbers, so a place or a file name cannot be recorded by mistake. The file's rules also refuse `INSERT OR REPLACE`, which removes a record without setting off a delete rule. If the audit file cannot be written, the report is still shown, but not saved.

9. **Audit store.** A separate file that can only be added to, with a command to verify it.
   *Done when:* tests show that editing, deleting or reordering a record is refused or detected.
10. **Record the agent's actions.** `Gate.request` writes the proposal, the answer and the start before it calls `perform`, and the result after. This cannot be done in `app/agent_run.py`, which only sees the outcome.
    *Done when:* no action runs without an earlier matching approval, none runs if the audit file cannot be written, and an error the gate does not catch (it catches only `OSError`) still leaves a `started` record.
11. **Show one action's history.** From proposal to result, with a link to its run.
    *Done when:* the demo answers "what did the agent do, and who allowed it?" from the record alone.

### Tool calls (any time after task 3)

**Task 12 is built.** An agent run has one trace with a step per lookup, and shares its run id with its document questions and its audit records. `python -m app traces <corpus> <run id>` shows it as a whole. When an outside assistant calls a tool, each call leaves a trace of its own. Its `ask_documents` calls therefore leave two: the call, and the question. `--lookups` lists runs and calls, which are kept out of the list of questions.

12. **Trace tool calls.** One step per call to `train_times`, `weather_forecast` or `ask_documents`: tool name, who chose it (model, checklist or outside assistant), duration, status and time of lookup. Leave out the argument values and the reply. One agent run asks several questions, so give the run an id and store it on each of its traces.
    *Done when:* a found, a failed and a refused lookup all appear, one agent run can be listed as a whole, and the leak test covers the arguments.

### Cut order

If time is short, cut from the top:

1. Task 12, tool calls.
2. Task 7, the report: a database query gives the same counts.
3. Task 11, the action history view.

Protect tasks 1 to 3, 5, 6, 9 and 10.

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
| Identity | Random trace id, UTC start time, corpus, entry point (`ask`, `serve`, `mcp`, `agent` or eval) | Golden question id for eval runs only; run id for the agent only |
| Question | Its length in characters, kept as long as the trace. Even a length says a little about a question | Not the text, and not a plain hash: a short question can be guessed and checked against a hash |
| Outcome | Status, or `error` with the kind of error | Never the error message: `ProviderError` can include part of the server's reply, which may repeat the question |
| Steps | Name, duration and status for: live-data check, embed question, search, relevance check, hosted-model check, generate, citation check | A step that did not run is absent. Durations use Python's `perf_counter` |
| Models | Provider profile name, embedding model, generation model, reasoning setting | Not the server's address, which can hold credentials |
| Tokens | Prompt and reply counts, if the server reports them | Work out cost when reporting, because prices change |
| Settings | Chunks per question, cut-off, search type, prompt and settings checksums | Same names as the eval output, so the two can be compared |
| Chunks | For each chunk found: source id, start and end position, page checksum, rank, score, and whether it was cited | The text can be looked up in the local index or download while that version is kept. After a re-index or a new download it may be gone: the checksum shows that the page changed, but cannot bring the text back, so such a trace is only partly reproducible |
| Guardrails | Check name, decision, reason code, numbers | See below |

Reasons are fixed codes, never copied text:

| Check | Example of what is recorded |
| --- | --- |
| Live data | `always`, `with_specific_time`, `exception` or `no_match`, and the matching phrase from `settings.yaml`. Record that a date was present, but not which date, because the date comes from the question |
| Relevance | Best score 0.58, cut-off 0.65 |
| Hosted model | `local_model`, `all_shareable` or `blocked`, and the ids of the sources that blocked it |
| Not covered | `exact`, or `marker_with_extra_text` |
| Citations | `empty_reply`, `no_citation` or `unknown_citation` |
| Community warning | Shown or not |
| Agent's lookup rules | `no_such_tool`, `bad_inputs`, `not_in_form`, `repeat` or `limit`. The current messages are free text, so they need codes. The tool's name is kept only if it is one of the three known ones, because any other name is the model's own text |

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
| Agent run log (no longer written; see decision 8) | `data/<corpus>/runs/` | Old files stay until the owner deletes them |
| Audit trail | `data/<corpus>/audit/`, one file a year | Until the owner deletes a whole file |

- `data/` and `*.sqlite` are already in `.gitignore`, so neither can be committed by accident. Results published in the README are counts only.
- SQLite is already in use, needs no new dependency, and makes deletion by age and counting simple. A plain log file would be easier to write but harder to prune and query.
- Turn on SQLite's `secure_delete`. It is [normally off](https://www.sqlite.org/pragma.html#pragma_secure_delete), which can leave deleted text in the file (checked 22 December 2026). This does not cover backups.

### What must never be logged

- **Secrets:** API keys, request headers, environment variables, server addresses, or a dump of `config.yaml`.
- **Personal data:** names, bookings, itineraries, passport details, budgets, or a caller's network address.
- **Source text:** chunk text, snippets, or the prompt sent to the model, which contains the chunks. Renfe's legal notice forbids reuse without permission, so its text must not be copied into logs. Applying this to every source is simpler and safer than checking each licence.
- **Answer text:** it can quote a source or repeat the question. Store its length and its citations.

Build each record from a fixed list of allowed fields. Trying to find and remove private text afterwards misses things.

Even so, a trace is not anonymous. The time and the chunks used show the topic of a question, so treat the file as private.

### Question text

A question can hold personal details, such as "I'm flying on 14 March with my son, who has a Spanish passport".

- **Default (decided):** do not store it. To investigate a bad answer, ask the question again; for eval runs, the question's id is enough.
- **Opt-in for debugging:** a `question_text` setting, off by default, that prints a warning at start-up and deletes the text after 7 days. Never use it with real private data. Leave it out until it is needed.

The trace's rules cover only the trace. A question also goes to the configured model, and `ask` leaves it in the shell's history.

### What the audit trail records

One record for each event in an action's life: `proposed`, then `approved` or `declined`, then `started`, then `done` or `failed`. A second request after a no is recorded as `declined` without asking, which is what the gate does.

- **Fields:** event number, UTC time, action id, run id, action kind, who acted (`agent` or `person`, never a personal name; proposed, see decision 9), result code, and the checksum of the previous record.
- **Arguments:** only fields each action declares safe, plus a checksum of everything shown. For `save_report` the safe field is the length of the text. The file name is not safe: it holds the date and places of the trip. The checksum has the guessing problem described above, so review this before recording anything but invented trips.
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

**Decided on 22 December 2026: OpenTelemetry**, with our own exporter that saves a fixed list of fields to SQLite on this computer. The recommendation below was to write it by hand, and is kept for its reasons.

**Recommendation at the time: write it by hand.** One process on one computer has at most seven steps per question. The hard part is deciding what to leave out, and no library does that: OpenTelemetry's own guidance says it [cannot tell what is sensitive](https://opentelemetry.io/docs/security/handling-sensitive-data/) in your application.

**Avoid the cloud versions.** They need an account, and questions typed by a user would leave the computer. The repo's rule is that hosted services get public documents only.

The OpenTelemetry conventions also support the choice in section 4: they say prompts and replies [should not be captured by default](https://github.com/open-telemetry/semantic-conventions-genai/blob/main/docs/README.md#capturing-instructions-inputs-and-outputs).

## 6. Tests and measures of success

### Offline tests

All use `FakeGenerator`, `HashEmbedder`, a temporary folder and a fake clock. They run on Linux and Windows like the rest.

- **Each outcome:** the expected steps, guardrail decisions and status, including a model error part-way through.
- **Leaks, the most important test:** put a unique marker in the question, a chunk, the model's reply, the API key, the server address and an error message. Run every outcome, then search the raw bytes of the trace file for each marker. None may appear.
- **Failure:** with the trace file locked or read-only, the answer is unchanged and a warning is printed.
- **Deletion:** old traces go, new ones stay, and the deleted bytes are gone from the database file and any journal or write-ahead file beside it. This says nothing about backups or copies.
- **Threads:** several requests to `serve` give separate, complete traces, and each one is still in the file when it is opened again.
- **Busy database:** many requests save at the same moment, in SQLite's default mode and in write-ahead (WAL) mode if that is used. Those that wait within the busy timeout are all saved. If the timeout runs out, that trace is lost, a warning is printed, and the answer is unchanged.
- **Question text, only if that setting is built:** while it is off, the leak test's marker is nowhere in the file. While it is on, the text is stored, then gone after 7 days, and the rest of the trace, with the question's length, stays for its 30 days.
- **Audit:** an action with no approval, a second request after a no, an unwritable file, a crash between `started` and the result, and an edited record. An action with no result is shown as "outcome unknown", not as failed.

### Measures of success

| Measure | Target (proposed) |
| --- | --- |
| Deciding step in the trace matches the refusal eval | 38 of 38 development questions |
| Markers found in the leak test | 0 |
| Eval outcomes that change when tracing is on | 0, comparing two runs with the same models. If any differ, first repeat a run without tracing to see how much the model varies by itself |
| Added time per question | Median under 50 ms. A first guess, checked in task 3: ask the 38 development questions of the travel index five times with tracing and five times without, using a fake model, because the variation of a real one could hide so small a difference. Model calls average 3.9 s in the README's baseline |
| Actions with no earlier matching approval | 0 |

The 38 of 38 is a check that the records are right. It says nothing about how good the guardrails are, which is the refusal eval's job.

## 7. Risks

| Risk | What to do |
| --- | --- |
| Private text gets into a log by a side route, such as an error message | Fixed list of fields, fixed reason codes, and the leak test |
| Not storing questions makes real failures hard to reproduce | Accept it for now; add the opt-in setting if it proves a problem |
| Three overlapping records of an agent run: run log, trace and audit trail | Decision 8. Give each a separate job, and link them by run id |
| Request logging gets built twice, in Week 3 and Week 7 | Decided: tasks 1 to 3 are the Week 3 item, and `PLAN.md` says so |
| Real use tempts changes to the guardrails without measurement | Turn a missed refusal into a new golden question, then run an experiment |
| The held-out questions leak into tuning | No task runs them. If their final run is traced, do not use those traces for tuning |
| Work grows into a monitoring product | Keep to the out-of-scope list |

What an audit trail needs from the agent, checked against the code:

| Need | In the code today |
| --- | --- |
| One place that every action passes through | Yes: `Gate.request` |
| An approval tied to exactly what is performed | Yes: the gate performs the same frozen object it showed, and keeps no approvals, so no expiry time is needed |
| A stable id for each action | Yes, since task 10 |
| A list of which details are safe to record | Yes, since task 10: `safe_details` on each action |

## 8. Decisions for the owner

| # | Decision | Status | Answer or recommendation |
| --- | --- | --- | --- |
| 1 | Store question and answer text? | **Decided**, 22 December 2026 | No, not by default. Revisit if other people use the service, or bad answers keep proving impossible to reproduce |
| 2 | Are tasks 1 to 3 the Week 3 request logging item? | **Decided**, 22 December 2026 | Yes, build them once |
| 3 | Write tracing by hand, or add OpenTelemetry? | **Decided**, 22 December 2026 | OpenTelemetry, saving to SQLite on this computer through our own exporter. The recommendation had been to write it by hand |
| 4 | Is tracing on by default? | **Decided**, 22 December 2026 | Yes, since it holds no text |
| 5 | How long to keep records? | Traces **decided**, 22 December 2026; audit files **provisional**, awaiting the owner | Traces 30 days; audit files until deleted by hand |
| 6 | If the agent is not built, what happens to Week 9? | No longer needed | The agent is built, so the audit trail goes ahead |
| 7 | Do Weeks 7-9 belong in this repo? | Settled by `PLAN.md` | Yes: it now says that all of it is part of this repo's plan. Each piece still needs the owner's go-ahead |
| 8 | What happens to the agent's run log? | **Provisional**, 23 December 2026: replaced, awaiting the owner. One commit, so it can be undone by itself. Old files are not deleted | Once tasks 10 and 12 work, replace it with the trace and the audit trail, which hold no trip details. Until then, delete runs after 30 days. The cost: you can no longer look back at what a trip's form said |
| 9 | How does the audit trail say who acted? | **Provisional**, 23 December 2026: built as recommended, awaiting the owner | `agent` or `person`, never a name. One person uses this on their own computer, so a name adds personal data and no information |
