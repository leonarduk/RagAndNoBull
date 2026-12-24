# The public page

A plain web page where anyone can ask a question and see the answer with its sources, or the refusal. It is built and runs on this computer. It is not hosted anywhere.

## Run it here

After `python -m app fetch travel`, and with `config.yaml` and the models set up:

```
python -m showcase build travel
python -m showcase score travel
python -m showcase serve travel
```

Then open http://127.0.0.1:8000. The three steps make the smaller corpus, test it with the free evals, and serve the page with those scores on it.

## What it may show

`build` copies only sources whose licence is verified, and never one marked `local_only`. The files of the others are not opened, and with `--fetch`, which a new server needs, they are not downloaded either. For travel that leaves 13 of 15 sources: both Renfe pages are left out ([why](source-licences.md)).

The golden questions shrink with it. Four of the 38 development questions need a Renfe page, so they are left out: Q5, Q6, Q8 and Q47. Held-out questions are never copied.

Each result is a **release**: a folder in `data/showcase/<corpus>/releases/` with its pages, its index and the scores measured on them, so the page can never show one set's scores with another's sources. The newest three are kept.

Each source shows its publisher, the date it was saved and the credit its licence asks for, set in `<corpus>/showcase.yaml`. A licence with no credit there stops the server. An answer that cites Wikivoyage says it may be reused under CC BY-SA 4.0.

## Why it answered or refused

Under each result the page gives the reason and how often that kind of result was right in the latest tests. Opening "Steps and passages" shows each step with its time, then every passage found, with its score, its text and whether the answer used it.

This comes from the question's [trace](../README.md#traces), which holds no text, only where each passage is. The server adds the passages' text from the search it has just done and sends it all with the answer. It cannot be looked up later, by the visitor or by anyone else. Tracing therefore has to be on: the server does not start without it.

The code is in `showcase/evidence.py`, and the reasons are worded in `app/trace_text.py`, as for `python -m app traces`.

## Limits

Set these under `showcase` in `config.yaml`. `config.example.yaml` explains each one.

| Risk | What stops it |
| --- | --- |
| Long questions | 300 characters |
| One visitor asking too much | 10 questions an hour and 30 a day |
| Everyone asking at once | One question at a time, four waiting, and the rest are asked to try later |
| A large bill | The spending cap, below |
| Text that tries to take over the page | Replies and sources are shown as text, never as HTML, and the browser is told to run only the page's own script |
| A question that tries to give the model orders | It can only produce text: the model has no tools and sees only public pages. A reply that cites no source is not shown |

Visitors are told apart by network address, so people who share one also share its limit. Restarting the server clears these counts, but not the spending.

## The spending cap

Each call to a model that costs money is paid for in advance:

1. Work out the most the call could cost. A token is at least one byte, so the request's size limits what is read, and the request itself limits the length of the reply.
2. Set that amount aside in `spending.sqlite`. If it would pass the month's cap, the call is not made and the page closes.
3. Afterwards, correct it to the real cost. If the call failed or did not report its tokens, the full amount stays counted.

The page stays closed until the next month (UTC) or until the cap is raised. Setting `monthly_cap: 0` closes it at once, after a restart. If the record cannot be read, nothing is sent. A hosted model with no price or no cap stops the server from starting.

**What it does not cover:** the cost of the server itself, and prices that are wrong in `config.yaml`. So use prepaid credit with automatic top-up turned off as well. That is a second limit, held by the provider.

## Keeping it healthy

| Command | What it does | Finds |
| --- | --- | --- |
| `python -m showcase refresh travel` | Downloads the sources, builds a new release beside the one in use, tests it, and switches to it if it is no worse | Pages that changed, moved or broke |
| `python -m showcase check travel` | Runs the free evals again on the release in use | Changes in the models, the settings or the code |
| `python -m showcase watch <address>` | Asks an online page how its last check went | A bad check, a page that is down, and checks that stopped running |

Each compares every question with `travel/showcase-baseline.json`, set with `python -m showcase baseline travel` after `score`. Set a new baseline on purpose only, never to silence an alert.

**An alert is raised when:**

- at least 2 more questions got worse than better in search, or 3 in answering or refusing (`alert_when_worse_by` in `travel/showcase.yaml`)
- a golden passage is no longer on its page, or a page could not be downloaded
- the run could not finish for any other reason. A check that did not run says nothing about quality

A smaller drop is printed as a note. These levels are an early warning, not proof: a clear effect takes six questions changing in the same direction (see the README's experiments).

After an alert, the command ends with exit code 2, writes the details to `health.json`, and the page tells visitors that a problem was found. After `check`, the page also shows the new, worse scores. After a bad refresh the page keeps its earlier sources, with their earlier dates.

**After a refresh, read the pages it names.** The run checks that each golden passage is still there. It cannot tell that a new sentence elsewhere on the page changes the right answer.

### Tried on purpose (23 December 2026)

| Change | Result | Alert |
| --- | --- | --- |
| None: `check` on the same release | Same as the baseline | No |
| None: `refresh` with the live pages | 30 of 34 right outcomes, from 31 (Q14). Only the dates changed on two pages | No, a note |
| Chunks of 200 characters, not 800 | Search found everything for 7 of 25 questions, from 24 | Yes, and not put on the page |
| Relevance cut-off of 0.80, not 0.65 | 19 of 34 right outcomes, from 31 | Yes |

### Schedules: switched off

- **On GitHub:** `.github/workflows/showcase-upkeep.yml` downloads the sources, tests search and watches the online page. Remove the `#` from its `schedule` lines to turn it on. A failed run sends an email. It has not been run on GitHub yet.
- **On the server:** the full `refresh` needs the answer model, so run it where the page is. A weekly cron line would be `40 5 * * 1  cd /app && python -m showcase refresh travel`. With a paid model each run asks up to 34 questions, and that counts towards the spending cap.

## Privacy

- **Not saved:** questions, answers and network addresses, including in the logs. A failure is logged only by its kind.
- **Saved for 30 days:** a [trace](../README.md#traces) with the time, the question's length, the passages used and what each safety check decided, including the phrase from `settings.yaml` that matched. That can hint at the topic, and the page says so.
- **In memory, for up to a day:** each visitor's address, scrambled with a key that changes at every restart.
- **Sent elsewhere:** with a hosted model, the question goes to that company. The page says so and names it. The hosting company may keep its own logs of addresses.

## Before it goes online

- The owner chooses the host, the model and the cap: [options, prices and a recommendation](hosting-options.md).
- Set `hosts` to the page's address, and `visitor_header` to the header the hosting company uses. Check it with two different connections.
- Use the host's HTTPS. This server speaks plain HTTP and expects something in front of it.
- Run `score` again with the hosted model. Until then the page warns that its scores came from another model.
