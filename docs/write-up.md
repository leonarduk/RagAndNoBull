# One-page write-up

*23 December 2026. The numbers come from the [README](../README.md#results), which has the setup behind each one.*

## The problem

A language model will answer almost anything, whether or not it knows. For rules that matter, such as whether your passport is valid, a confident wrong answer is worse than none. This project answers only from a fixed set of public documents, cites them with their dates, refuses when they don't cover the question, and measures how often it gets each of those right.

The first subject is travel rules for Spain and Portugal: 15 web pages and 50 hand-checked questions. Of those, 38 were used while building and 12 are held back for one final run, which **has not happened yet**.

## Starting point

- **Search** found every passage an answer needs for 24 of 29 questions in the top 5 results, and 28 of 29 in the top 10.
- **Refusals:** 7 of the 9 questions it should refuse, and 1 of the 29 it should answer.
- **Answers:** 20 of 29 right, marked by a second model. This is provisional: no person has checked the marking, and Claude's own reading found 16 to 19.

So search mostly works, and the answers are the weak part. The commonest mistake is applying one group's rule to another, such as one type of train or traveller.

## What was tried

Each change was compared question by question, with the main measure fixed first.

| Change | Result | Kept? |
| --- | --- | --- |
| Add page titles to each chunk | Better on some questions, worse on others | No |
| Smaller, larger or more overlapping chunks | None better, small ones look worse | No |
| Add keyword search | 1 better, 5 worse in the top 5 | No |
| Rerank results with a small model | 22 of 29 in the top 3, from 17. Two refusals got worse | No |
| Give the model 5 passages, not 10 | About a third less waiting, but 20 of 33 right, from 26 | No |
| Reword the prompt, nine ways | Each fix brought new mistakes | No |
| Have the model check its own answer | Missed more than half of the bad ones | No |

None was a clear improvement, and none was kept. With 29 questions only a large effect can show, so "no clear effect" doesn't mean "no effect".

## What was learned

- **A better score can hide worse answers.** The refusal test counts whether a question was answered or refused as it should be, not whether the answer is right. With 5 passages, and with one rewording, that score rose from 35 to 37 of 38. Part of the rise was question 20, which had been wrongly refused. It now got a reply, but the reply was wrong with 5 passages and said nothing useful with the rewording. Only reading the replies showed it.
- **A model is a lenient marker.** The judge marked no answer wrong, yet four contradicted their sources.
- **"The subject is only configuration" needed testing.** A second subject, four pages of Python documentation, needed one code change to run every step: the judge's instructions said "travel rules". It also showed two faults in how pages become text: code lost its indentation, and footers were kept as content. All three are fixed.
- **Permission is part of the design.** One publisher forbids reuse of its pages. They now stay on this computer, and code enforces it, but only after one early test had sent seven extracts to a hosted model.

## Cost and speed

An answer takes about 3.5 seconds and 2,300 tokens on a laptop graphics card, with no fee. The one paid step is the marking model, which read 79,000 tokens and wrote 61,000 for one full run. Its price was not recorded.

## How this maps to regulated finance

This is a comparison, not a claim that it meets any regulation.

| In this project | The same need in a bank |
| --- | --- |
| Citations with retrieval dates | Showing which version of a policy an answer relied on |
| Refusing when sources are silent | Not giving customers or staff unsupported guidance |
| Text that may not leave the computer | Data residency and confidentiality |
| Fixed test set, and a check on every change | Model validation and change control |
| Traces without question text | Audit without keeping personal data |
| Agent actions that need a yes | Human approval for actions with consequences |

## Known limits

- The test sets are small, and the published scores are on questions seen during development.
- No person has checked the answer marking.
- Three known questions are answered or refused wrongly (Q9, Q16 and Q20), and Q17 still states a passport rule wrongly.
- The sources are a snapshot. Rules change, so this is not travel advice.
- The check in CI covers search on 11 of the 15 pages. It does not test answers.
