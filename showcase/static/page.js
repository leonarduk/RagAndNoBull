"use strict";
// Everything from the server is put on the page as text, never as HTML: an answer or a source could contain markup.

const $ = (id) => document.getElementById(id);
const HEADINGS = {
  answered: "Answer",
  live_data: "Not answered: this needs live information",
  not_covered: "Not answered: the sources don't cover this",
  rejected: "Not answered: the reply didn't show its sources properly",
  blocked: "Not answered",
};
let limit = 300;

function make(tag, text, props = {}) {
  const element = Object.assign(document.createElement(tag), props);
  if (text) element.textContent = text;
  return element;
}

function link(text, url) {
  const safe = /^https?:\/\//.test(url || "") ? url : "";
  return safe ? make("a", text, { href: safe, rel: "noopener noreferrer" }) : make("span", text);
}

function day(text) {
  return new Date(text).toLocaleDateString("en-GB", { day: "numeric", month: "long", year: "numeric", timeZone: "UTC" });
}

function credit(source) {
  const line = make("p", "", { className: "small" });
  line.append(source.credit + " ", link("Licence", source.licence_url));
  if (source.history_url) line.append(" · ", link("Authors", source.history_url));
  return line;
}

function percent(part) {
  return part.interval ? `, likely between ${Math.round(part.interval[0] * 100)}% and ${Math.round(part.interval[1] * 100)}%` : "";
}

// Turns [1] and [1, 2] in the answer into links to the sources below it.
function withLinks(target, text) {
  target.replaceChildren();
  for (const piece of text.split(/(\[\d+(?:\s*,\s*\d+)*\])/)) {
    if (!/^\[\d/.test(piece)) { target.append(piece); continue; }
    piece.slice(1, -1).split(",").forEach((number) => {
      target.append(make("a", `[${number.trim()}]`, { href: `#source-${number.trim()}` }));
    });
  }
}

function showAnswer(reply) {
  $("result-title").textContent = HEADINGS[reply.status] || "Not answered";
  withLinks($("answer"), reply.answer || "");
  $("message").textContent = [reply.message, ...(reply.notes || [])].filter(Boolean).join(" ");
  $("cited").replaceChildren();
  if (reply.sources.length) $("cited").append(make("h3", "Sources"));
  for (const source of reply.sources) {
    const box = make("div", "", { className: "source", id: `source-${source.number}` });
    const title = make("p", `[${source.number}] `);
    title.append(link(source.title, source.url));
    box.append(title, make("p", `Page saved on ${day(source.retrieved_on)}${source.community ? ", written by volunteers" : ""}`, { className: "small" }),
      make("blockquote", source.snippet), credit(source));
    $("cited").append(box);
  }
  showEvidence(reply);
  $("result").hidden = false;
  $("result").focus();
}

const STEPS = { live_data: "Live check", embed: "Read the question", search: "Search", relevance: "Relevance check", rerank: "Reorder",
  hosted_model: "Sharing check", generate: "Ask the model", citations: "Citation check" };

function showEvidence(reply) {
  const evidence = reply.evidence;
  $("reason").textContent = evidence ? evidence.reason : "The record of this question could not be read, so there is no explanation.";
  $("record").textContent = reply.track_record;
  $("how").hidden = !evidence;
  $("how").open = false;
  if (!evidence) return;
  $("steps").replaceChildren(...evidence.steps.map((step) => {
    const row = make("tr");
    row.append(make("td", STEPS[step.name] || step.name), make("td", step.did), make("td", `${step.seconds.toFixed(2)} s`));
    return row;
  }));
  $("how-note").textContent = `It took ${evidence.seconds.toFixed(1)} seconds.`
    + (evidence.passages.length ? " A chunk is a passage cut from a page. Its score says how close it is in meaning to your question: 1 is the most."
      + (evidence.cutoff === null ? "" : ` If the best score is below ${evidence.cutoff}, it refuses without asking the model.`)
      : " It stopped before searching, so there are no passages.");
  $("passages").replaceChildren();
  if (evidence.passages.length) $("passages").append(make("h3", `The ${evidence.passages.length} passages it found`));
  for (const passage of evidence.passages) {
    const box = make("div", "", { className: passage.cited ? "source cited" : "source" });
    const title = make("p", `[${passage.number}] `);
    title.append(link(passage.title, passage.url));
    const text = make("details");
    text.append(make("summary", "Read the passage"), make("blockquote", passage.text), credit(passage));
    box.append(title, make("p", `Score ${passage.score.toFixed(3)}, number ${passage.rank} in the search, ${passage.cited ? "used in the answer" : "not used"}. `
      + `Page saved on ${day(passage.retrieved_on)}.`, { className: "small" }), text);
    $("passages").append(box);
  }
}

async function ask(event) {
  event.preventDefault();
  $("ask").disabled = true;
  $("result").hidden = true;
  $("status").textContent = "Looking through the pages. This can take a few seconds…";
  try {
    const response = await fetch("ask", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ question: $("question").value }),
    });
    const reply = await response.json();
    $("status").textContent = "";
    if (response.ok) showAnswer(reply);
    else $("status").textContent = `Not sent to the model: ${reply.error}`.replace(/\.?$/, ".");
  } catch {
    $("status").textContent = "The demo could not be reached. Try again in a minute.";
  }
  $("ask").disabled = false;
}

function showScores(about) {
  const scores = about.scores;
  $("scores").hidden = false;
  if (!scores) { $("score-text").append(make("p", "This set of pages has not been tested yet.")); return; }
  const box = $("score-text");
  box.append(make("p", `Tested on ${day(scores.run_at)} with questions whose answers were checked by hand, using only the pages listed below.`));
  const list = make("ul");
  const add = (text) => list.append(make("li", text));
  add(`Search found everything needed for ${scores.search.count} of ${scores.search.total} questions${percent(scores.search)}.`);
  if (scores.outcomes) {
    const right = scores.refused_when_it_should, wrong = scores.refused_when_it_should_not;
    add(`It refused ${right.count} of ${right.total} questions that it should refuse${percent(right)}.`);
    add(`It wrongly refused ${wrong.count} of ${wrong.total} questions that have an answer${percent(wrong)}.`);
  }
  box.append(list, make("p", "This shows whether it answers or refuses when it should, not whether each answer is right. The test is small, "
    + "and the system was adjusted with these questions in view, so expect it to do somewhat worse on yours.", { className: "small" }));
  if (about.check) {
    box.append(make("p", about.check.ok ? `Last checked on ${day(about.check.on)}, with no drop in quality.`
      : `The check on ${day(about.check.on)} found a problem, so take extra care with answers until it is fixed.`, { className: about.check.ok ? "small" : "notice" }));
  }
  if (scores.generation_model && scores.generation_model !== about.model) {
    box.append(make("p", `These tests used a different AI model (${scores.generation_model}) from the one answering here (${about.model}), so they may not hold for it.`,
      { className: "notice" }));
  }
}

function showPages(about) {
  $("pages").hidden = false;
  const left = about.sources_left_out;
  $("pages-note").textContent = `${about.sources.length} saved pages. The dates show when each was saved.`
    + (left ? ` ${left} more pages used in the project's own tests are left out, because their licence doesn't allow showing them.` : "");
  for (const source of about.sources) {
    const item = make("li");
    item.append(link(source.title, source.url), make("p", `${source.publisher}, saved on ${day(source.retrieved_on)}`, { className: "small" }), credit(source));
    $("page-list").append(item);
  }
}

function countLeft() {
  $("left").textContent = `${$("question").value.length} of ${limit} characters`;
}

async function start() {
  $("form").addEventListener("submit", ask);
  $("question").addEventListener("input", countLeft);
  let about;
  try {
    const response = await fetch("about");
    if (!response.ok) throw new Error();
    about = await response.json();
  } catch {
    $("status").textContent = "The demo is not ready. Try again later.";
    $("ask").disabled = true;
    return;
  }
  limit = about.limits.characters;
  $("question").maxLength = limit;
  document.title = $("title").textContent = about.title;
  for (const id of ["intro", "advice", "privacy"]) $(id).textContent = about[id];
  $("privacy").append(` You can ask ${about.limits.hour} questions an hour and ${about.limits.day} a day.`);
  countLeft();
  $("examples").hidden = !about.examples.length;
  for (const example of about.examples) {
    const item = make("li");
    const button = make("button", example, { type: "button" });
    button.addEventListener("click", () => { $("question").value = example; countLeft(); $("form").requestSubmit(); });
    item.append(button);
    $("example-list").append(item);
  }
  showScores(about);
  showPages(about);
  if (!about.open) {
    $("closed").hidden = false;
    $("ask").disabled = true;
    $("examples").hidden = true;
  }
}

start();
