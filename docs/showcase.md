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

`build` copies only sources whose licence is verified, and never one marked `local_only`. The files of the others are not opened. For travel that leaves 13 of 15 sources: both Renfe pages are left out ([why](source-licences.md)).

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

## Privacy

- **Not saved:** questions, answers and network addresses, including in the logs. A failure is logged only by its kind.
- **Saved for 30 days:** a [trace](../README.md#traces) with the time, the question's length, the passages used and, after a refusal, the rule that caused it. That rule can hint at the topic, and the page says so.
- **In memory, for up to a day:** each visitor's address, scrambled with a key that changes at every restart.
- **Sent elsewhere:** with a hosted model, the question goes to that company. The page says so and names it. The hosting company may keep its own logs of addresses.

## Before it goes online

- The owner chooses the host, the model and the cap.
- Set `hosts` to the page's address, and `visitor_header` to the header the hosting company uses. Check it with two different connections.
- Use the host's HTTPS. This server speaks plain HTTP and expects something in front of it.
- Run `score` again with the hosted model. Until then the page warns that its scores came from another model.
