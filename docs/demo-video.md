# Demo video: script and shot list

For a recording of about 2 minutes 30 seconds. The owner records it.

**Before recording**

1. Run `python -m app ask travel "test"` once, so the models are loaded and the first answer isn't slow.
2. Use a clean terminal with large text. Close anything that shows a name, email address or key.
3. Don't open the Renfe pages or ask about luggage: the video is public, and Renfe's text may not be shown. The code only keeps that text away from hosted models, so it won't stop you.
4. Check that each reply still says what the script says. If it doesn't, change the script, not the reply.
5. Never use a held-out question.

| Time | On screen | Say |
| --- | --- | --- |
| 0:00 | README title and results table | "This answers questions from public documents, and it refuses when they don't have the answer. The name is a promise, so I measured it." |
| 0:15 | `python -m app ask travel "How long must my passport be valid to enter Portugal?"` | "Here's a normal question. It gives the rule, a numbered source, and the date that page was downloaded. It also adds a weaker rule from a page that volunteers write, and warns you to follow the official one." |
| 0:40 | Open the cited GOV.UK link | "The source is one click away, so you don't have to trust the model." |
| 0:50 | `python -m app ask travel "How much is a train from Madrid to Seville tomorrow?"` | "This depends on tomorrow. No saved page can know it, so it says so, and the model is never asked." |
| 1:05 | `python -m app ask travel "What is the capital of Australia?"` | "The model surely knows this one. The documents don't, so it still refuses." |
| 1:20 | `python -m app traces travel`, then one trace | "Every question leaves a record of what was found and why it answered or refused, without storing the question." |
| 1:40 | README experiments table | "I tried seven improvements. None was clearly better, so I kept none. One scored higher while giving a wrong answer, which only showed up when the replies were read." |
| 2:05 | `python -m evals.gate travel` | "This runs on every change. If search gets worse, the change is blocked." |
| 2:15 | README results table, answers row | "The weak spot is the answers: about two in three are right, and that marking still needs a person to check it. That's what I'd work on next." |
| 2:25 | Repository address | "The code and every result are here." |

**After recording:** watch it once for anything private, then add the link to the README. On GitHub, pin the repository and add the topics `rag`, `evals` and `llm`.
