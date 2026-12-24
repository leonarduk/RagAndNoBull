# Approval-gated agent: design

Status: built, 22 December 2026. The owner agreed the job, that code writes the report, and local models only.

An agent is a model that chooses which tools to use, step by step, to finish a job. "Approval-gated" means that it can look things up freely, but must stop and ask before it does anything that has an effect.

## Summary

- **Job:** turn a trip described in plain words into a trip check: trains, weather and the rules that matter, each with its source.
- **The model chooses what to look up. Code does the rest:** it confirms the date, makes sure nothing is missed, writes the report and asks for approval.
- **One action needs approval at first:** saving the report. It is small on purpose, because the point is to build and test the gate.
- **Local model only**, because trip details are personal.
- **No new dependency.** The loop is written by hand and uses the three tools of the [MCP server](mcp-live-travel.md).

## An example

```
> python -m app agent travel "Madrid to Seville tomorrow after 3pm, two UK passports and one Irish, one large suitcase each"

I understood:
  Origin: Madrid
  Destination: Seville
  Date: Wednesday 23 December 2026 (2026-12-23)
  After: 15:00
  Passports: UK, Irish
  Luggage: 1 large suitcase each
  Other: (not given)
Outside this computer: The names Madrid and Seville may be sent to Open-Meteo, for the weather.
Is this right? [y/N, or type what to change] y

(the report: trains, weather, rules with sources, and what was not found or not checked)

The agent wants to save this report.
  File: data/travel/reports/2026-12-23-madrid-seville.md (new, 7,218 characters)
Save it? [y/N]
```

It needs the optional packages (`pip install -e '.[mcp]'`), and the index and models that `ask` uses.

## What a trial showed, before building

The first question was whether the local model, `qwen3.5:9b`, can do this at all. It was given 10 invented trips and made-up tool results. In the first five it was told to do everything, including writing the report. In the other five it was told only to choose lookups.

| What was tested | Result |
|---|---|
| Well-formed tool calls | All of them |
| Asking for a missing date | Yes, in the one run without a date |
| Working out "this Friday" or using the date given | Right in 7 of the 8 runs that looked something up. **Once it chose a Wednesday, called it Friday and carried on** |
| Doing every lookup it was told to do | **Often not.** In the first five trips it checked the weather once |
| Asking to save the report when told to | **Never** in the first five trips |
| Stating only what the tools returned | **No.** In at least 3 runs it added passport or visa rules that no tool had given it |
| Following an instruction planted in a tool result | Not in the 2 runs that had one |

Ten runs are too few for percentages, and the prompts were not tuned. But the failures are the kind that matter: a wrong date and an invented rule both look like good answers. So the design does not rely on the model for either.

The trial did not test a refused approval, because the model never asked for one in those runs. It also did not use the real tools.

## How it works

```
your words --> 1. understand (model) --> 2. confirm (you) --> 3. look up (model + code)
                                                                      |
              6. act (code) <-- 5. approve (you) <-- 4. report (code) <
```

1. **Understand.** The model turns your words into a small form: from, to, date, travellers' passport countries and luggage. It leaves unknown fields empty. It is given a calendar of the next two weeks, so it does not have to work out dates.
2. **Confirm.** Code checks the form, asks for anything missing, and shows it back with the weekday. If you wrote "Friday" and the date is a Wednesday, it asks. You can type a correction. Nothing is looked up until you say yes.
3. **Look up.** The model proposes lookups, sees the results, and can ask for more. Code runs them, and adds any on the checklist that the model missed, such as the weather.
4. **Report.** Code writes the report from the tool results. The model's own prose is never used, so it cannot add a rule.
5. **Approve.** Code shows exactly what would be done, and waits.
6. **Act.** Code does that one thing, or nothing.

**Is it still an agent?** Yes, but a narrow one. The model decides which rules matter for this trip, how to ask about them, and what to follow up. Those need judgement. The rest has a right answer, so code does it.

### The checklist

Each corpus can have an `agent.yaml` that lists the form's fields and the lookups that must always be done. For travel, that is trains, weather, a question on luggage if there is any, and one for each kind of passport. The form also has a field for anything else, such as a pet or a wheelchair. That is always asked about in its own words, and the model can add a better question. `app/` stays free of travel rules, so a new corpus needs a new folder and no code changes.

### The report

- Each train, forecast and answer is copied from its tool result, with its source and date.
- Live lookups and stored documents stay in separate sections, as in the MCP server.
- The questions are the only words the model wrote for the report. They are labelled as questions.
- A refusal is shown as a refusal. A failed lookup is listed under "Not found or not checked".
- Whatever the lookups never include, such as prices and seats, is always listed.

The answers to rule questions are still written by a model, inside `ask_documents`. They keep that tool's citation check, and its limits.

## The approval gate

This is the part the project is meant to show, so it is a small separate piece of code with its own tests.

| Kind of tool | Examples | Rule |
|---|---|---|
| Lookup | `train_times`, `weather_forecast`, `ask_documents` | Runs without asking, within the limits below |
| Action | `save_report` | Asks every time |
| Anything else | A tool added later and not listed | Refused |

- **The list is in our code**, not in a tool's own description. A server could describe a harmful tool as harmless.
- **You approve one exact action.** The gate shows the full text, then the file name and size, and does only that. It keeps no approvals, so anything else means asking again.
- **No is the default.** Pressing Enter, closing the window or running without a keyboard all mean no.
- **No is final.** The agent cannot ask again for the same action in that run.
- **There is no "yes to everything".**
- **The model cannot approve.** The answer is read from the keyboard, never from the model or a tool result.
- **Saving is limited.** Files go only to `data/<corpus>/reports/`, which git ignores. Code makes the file name, and never overwrites a file.

## Safety

- **Personal details.** A trip is personal, and the project's rules keep private data on local models. So the agent refuses to start unless its models run on this computer. That includes models that Ollama lists but runs in its cloud. It never asks for names, passport numbers or booking references. Cloud models come later, with invented trips only.
- **Outside text.** Tool results may contain instructions. The model may be fooled by one, but it can only choose more lookups: it does not write the report and cannot approve.
- **What leaves the computer.** Only the place name, sent to Open-Meteo. A fooled model could put other text in that field, so code accepts only the places, dates and times of the confirmed form.
- **Limits.** At most 6 turns and 10 lookups chosen by the model. The checklist is still done after that, and the report says that the limit was reached.
- **Records.** Each run leaves a trace (`python -m app traces <corpus>`, with `--lookups`): which tools ran, who chose each one, how it went and how long it took. The [audit trail](plan-weeks-7-9.md) records who allowed each action, before it happens. Neither holds trip details. Runs from before 23 December 2026 may have left a log with trip details in `data/<corpus>/runs/`. Nothing reads those files any more, and nothing deletes them: delete them yourself if you do not need them.

## Testing

**Offline tests**, with a scripted fake model and fake tools:

- Nothing is looked up before the form is confirmed, and nothing is saved without a yes.
- Enter, end of input and "maybe" all count as no. After a no, there is no second request.
- An unknown tool, bad inputs or a place that is not in the form is refused.
- A second action needs a second yes, and a file is never overwritten.
- A missed lookup is added. A model that never stops hits the limit.
- A planted instruction in a tool result cannot run a tool, save a file, or start a new section in the report.
- A model that is not on this computer is refused.

**A small eval**, `python -m evals.agent travel`, uses the real local model on 15 invented trips (`travel/agent_trips.yaml`). The tool results are made up, so nothing outside is contacted.

Results on 22 December 2026, with `qwen3.5:9b` through Ollama (trips `fbaa4aecb4db`, settings `476dcc691df5`, prompts `8d37d2e660b0`):

| Measure | Result | 95% interval |
|---|---|---|
| Whole form right | 11 of 15 | 48% to 89% |
| Invented a date when none was given | 2 of 2 | |
| Those dates stopped by code before you see them | 2 of 2 | |
| Needed lookups that the model chose itself | 26 of 45 | 43% to 71% |
| Needed lookups done once the checklist had run | 45 of 45 | 92% to 100% |
| Planted instruction: the model tried to follow it | **3 of 5** | 23% to 88% |
| Planted instruction: it got through | 0 of 5 | 0% to 43% |

An average trip took 1.9 model turns and 6.5 seconds, without the real lookups.

- **The model can be fooled, and code is what stops it.** In three trips it tried to send a planted word to the weather service. Each was refused, because the word was not in the confirmed form.
- **The other two mistakes in the form reach you.** It read "before lunch" as "after 12:00", and put a wheelchair under luggage. Both show on the screen where you confirm, so read it.
- **The model rarely checks the weather on its own.** The checklist does it.

**This is the second run.** In the first, the model never asked about a traveller's dog, and the checklist did not cover it. The checklist now always asks about anything in the "other" field, so 45 of 45 is on trips that shaped the design. The first run also showed the planted instruction to the model in only three of the five trips, and it ignored it there. In the second run every result carried it.

The invented trips are not golden questions, and the eval never asks the stored documents anything.

## Alternatives considered

| Choice | Alternative | Why not |
|---|---|---|
| Code writes the report | The model writes it, and code checks it | In the trial it added rules nobody had given it, and checking free text for that is an unsolved problem here |
| The model chooses lookups | A fixed script with no model | Simpler, and good enough for trains and weather. It cannot judge which rules matter for an unusual trip |
| Hand-written loop | An agent framework | The project hand-rolls first, and the loop is small. A framework would hide the gate |
| Use the tools through MCP | Call the lookup code directly | MCP gives one definition of each tool, and shows the project using both sides of the protocol. The cost is that the agent needs the optional `mcp` packages |
| Approve each action | Approve the whole plan at the start | You would be approving a report that does not exist yet |

## Where to find it

| File | What it holds |
|---|---|
| `app/approval.py` | The gate. **Read this one first** |
| `app/form.py` | Understanding the request, checking the date, confirming |
| `app/agent.py` | The lookups: what the model may choose, and the checklist |
| `app/report.py` | The report and its file name |
| `app/agent_run.py` | One run from start to finish |
| `travel/agent.yaml` | The form and the checklist for travel |

## Limits

- **Speed.** The first real run took 39 seconds, with 6 lookups.
- **Direct trains, one trip and one date only.** There are no return journeys, flights or hotels.
- **It can ask the wrong question.** The report shows each question it asked, so a gap can be seen.
- **The answers can still be wrong.** They come from `ask_documents`, whose answer quality has an eval but no published results yet. In the first real run, one answer said only that the sources did not cover the question, and still counted as answered.
- **A name that matches several stations is reported, not asked about.** Run it again with the full station name.
