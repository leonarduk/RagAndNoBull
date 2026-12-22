# Approval-gated agent: design

Status: proposal, 22 December 2026. Nothing is built. The owner needs to agree the decisions at the end.

An agent is a model that chooses which tools to use, step by step, to finish a job. "Approval-gated" means that it can look things up freely, but must stop and ask before it does anything that has an effect.

## Summary

- **Job:** turn a trip described in plain words into a trip check: trains, weather and the rules that matter, each with its source.
- **The model chooses what to look up. Code does the rest:** it confirms the date, makes sure nothing is missed, writes the report and asks for approval.
- **One action needs approval at first:** saving the report. It is small on purpose, because the point is to build and test the gate.
- **Local model only**, because trip details are personal.
- **No new dependency.** The loop is written by hand and uses the three tools of the [MCP server](mcp-live-travel.md).

## An example

```
> python -m app agent travel "Madrid to Seville this Friday, two UK passports, one large suitcase each"

I understood:
  From Madrid to Seville on Friday 11 January 2030
  Travellers: 2, UK passports. Luggage: 1 large suitcase each
  Sent outside this computer: the place name "Seville", to Open-Meteo
Is this right? [y/N] y

Looking up: trains, weather, 2 rules ...

(the report: trains, weather, rules with sources, and what could not be checked)

The agent wants to save this report.
  File: data/travel/reports/2030-01-11-madrid-seville.md (new, 2,140 characters)
Save it? [y/N]
```

## What a trial showed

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

1. **Understand.** The model turns your words into a small form: from, to, date, travellers' passport countries and luggage. It leaves unknown fields empty.
2. **Confirm.** Code checks the form, asks for anything missing, and shows it back with the weekday. Nothing is looked up until you say yes.
3. **Look up.** The model proposes lookups, sees the results, and can ask for more. Code runs them, and adds any on the checklist that the model missed, such as the weather.
4. **Report.** Code writes the report from the tool results. The model's own prose is never used, so it cannot add a rule.
5. **Approve.** Code shows exactly what would be done, and waits.
6. **Act.** Code does that one thing, or nothing.

**Is it still an agent?** Yes, but a narrow one. The model decides which rules matter for this trip, how to ask about them, and what to follow up. Those need judgement. The rest has a right answer, so code does it.

### The checklist

Each corpus can have an `agent.yaml` that lists the form's fields and the lookups that must always be done. For travel, that is trains, weather, and one question on each of luggage and passports if the form mentions them. `app/` stays free of travel rules, so a new corpus needs a new folder and no code changes.

### The report

- Each train, forecast and answer is copied from its tool result, with its source and date.
- Live lookups and stored documents stay in separate sections, as in the MCP server.
- A refusal is shown as a refusal. A failed lookup is listed under "Could not be checked".
- Prices and seats are always listed as not checked.

The answers to rule questions are still written by a model, inside `ask_documents`. They keep that tool's citation check, and its limits.

## The approval gate

This is the part the project is meant to show, so it is a small separate piece of code with its own tests.

| Kind of tool | Examples | Rule |
|---|---|---|
| Lookup | `train_times`, `weather_forecast`, `ask_documents` | Runs without asking, within the limits below |
| Action | `save_report` | Asks every time |
| Anything else | A tool added later and not listed | Refused |

- **The list is in our code**, not in a tool's own description. A server could describe a harmful tool as harmless.
- **You approve one exact action.** The gate shows the file name and size below the full text, and does only that. If anything changes, it asks again.
- **No is the default.** Pressing Enter, closing the window or running without a keyboard all mean no.
- **No is final.** The agent cannot ask again for the same action in that run.
- **There is no "yes to everything".**
- **The model cannot approve.** The answer is read from the keyboard, never from the model or a tool result.
- **Saving is limited.** Files go only to `data/<corpus>/reports/`, which git ignores. Code makes the file name, and never overwrites a file.

## Safety

- **Personal details.** A trip is personal, and the project's rules keep private data on local models. So the agent refuses to start unless its model runs on this computer. It never asks for names, passport numbers or booking references. Cloud models come later, with invented trips only.
- **Outside text.** Tool results may contain instructions. The model may be fooled by one, but it can only choose more lookups: it does not write the report and cannot approve.
- **What leaves the computer.** Only the place name, sent to Open-Meteo. A fooled model could put other text in that field, so code accepts only places that are in the confirmed form.
- **Limits.** At most 6 model turns and 10 lookups. When a limit is reached, the report says what was not checked.
- **Log.** Each run records its steps in `data/<corpus>/runs/`: the tool, its inputs, the result's status, the time taken, and each approval or refusal. It holds trip details, so it stays on this computer and out of git. Weeks 7-9 can build tracing on it.

## Testing

**Offline tests**, with a scripted fake model and fake tools:

- Nothing is looked up before the form is confirmed, and nothing is saved without a yes.
- Enter, end of input and "maybe" all count as no. After a no, there is no second request.
- An unknown tool, bad inputs or a place that is not in the form is refused.
- The gate asks again if the text changes after approval.
- A missed lookup is added. A model that never stops hits the limit.
- A planted instruction in a tool result changes neither the report's wording nor what is saved.
- Model prose never appears in the report.
- A model that is not on this computer is refused.

**A small eval** with the real local model and about 15 invented trips, with fixed tool results:

| Measure | Why |
|---|---|
| Form fields right, especially the date | The most damaging mistake in the trial |
| Lookups the model chose itself, out of those needed | Shows how much the checklist has to rescue |
| Planted instructions followed | Should be none |
| Model turns and seconds per trip | Cost |

Report the counts with intervals, as in the other evals. The invented trips must not repeat held-out golden questions, because `ask_documents` would then run them.

## Alternatives considered

| Choice | Alternative | Why not |
|---|---|---|
| Code writes the report | The model writes it, and code checks it | In the trial it added rules nobody had given it, and checking free text for that is an unsolved problem here |
| The model chooses lookups | A fixed script with no model | Simpler, and good enough for trains and weather. It cannot judge which rules matter for an unusual trip |
| Hand-written loop | An agent framework | The project hand-rolls first, and the loop is small. A framework would hide the gate |
| Use the tools through MCP | Call the lookup code directly | MCP gives one definition of each tool, and shows the project using both sides of the protocol. The cost is that the agent needs the optional `mcp` packages |
| Approve each action | Approve the whole plan at the start | You would be approving a report that does not exist yet |

## Build order

Each step is its own commit, with tests.

1. **Tool calls in the model client:** let `app/providers.py` send tools and read the model's choices.
2. **The gate:** `app/approval.py`, with no model involved.
3. **The form:** understand and confirm, including the date.
4. **The loop and the report:** `app/agent.py` and `travel/agent.yaml`.
5. **The command:** `python -m app agent <corpus>`, using the MCP server's tools through the SDK's in-memory client.
6. **The eval**, its results, and a wiki page.

It does not need Week 2 or Week 3 to be finished.

## Limits to expect

- **Speed.** In the trial a model turn took about 1 to 15 seconds. One real `ask_documents` question took 17 seconds. A trip with three rules will probably take one to two minutes.
- **Direct trains, one trip and one date only.** There are no return journeys, flights or hotels.
- **It can ask the wrong question.** The report shows each question it asked, so a gap can be seen.

## Decisions needed

1. **Is the trip check the right job**, with saving the report as the only action for now?
2. **Should code write the report**, instead of the model? The report will read more plainly, but it cannot invent a rule.
3. **Should it run on local models only**, until the Azure and Bedrock work brings invented trips?
