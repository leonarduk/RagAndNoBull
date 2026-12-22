import datetime as dt
from pathlib import Path

import pytest

from app.agent_settings import AgentConfigError, fill, load_agent_settings
from app.form import agree_form
from app.providers import FakeToolModel

TODAY = dt.date(2030, 1, 8)  # a Tuesday
SETTINGS = load_agent_settings(Path("travel"))
TRIP = {"origin": "Alba", "destination": "Brisa", "date": "2030-01-11"}


def form(**changes):
    return [("fill_form", {**TRIP, **changes})]


def agree(request, turns, answers):
    """Returns (form, everything shown, prompts)."""
    model, shown, prompts, answers = FakeToolModel(*turns), [], [], list(answers)

    def ask(prompt):
        prompts.append(prompt)
        return answers.pop(0)

    values = agree_form(request, SETTINGS, model, ask, shown.append, TODAY)
    assert not answers
    return values, "\n".join(shown), prompts


def test_the_form_is_shown_with_the_weekday_and_what_leaves_the_computer():
    values, shown, prompts = agree("Alba to Brisa this Friday, UK passports", [form(passports=["UK", "UK"])], ["y"])
    assert values == {**TRIP, "passports": ("UK",)}
    assert "Friday 11 January 2030 (2030-01-11)" in shown and "Luggage: (not given)" in shown
    assert "Alba and Brisa may be sent to Open-Meteo" in shown and "[y/N" in prompts[0]


@pytest.mark.parametrize("answer", ["", "n", "No"])
def test_no_stops(answer):
    assert agree("Alba to Brisa on Friday", [form()], [answer])[0] is None


def test_a_date_that_is_not_the_named_weekday_is_questioned():
    values, _, prompts = agree("Alba to Brisa this Friday", [form(date="2030-01-16"), form()], ["Friday 11 January", "y"])
    assert "You wrote friday, but I read that as Wednesday 16 January 2030" in prompts[0]
    assert values["date"] == "2030-01-11"


@pytest.mark.parametrize("request_text, date, trusted", [
    ("tomorrow", "2030-01-09", True), ("tomorrow", "2030-01-10", False),
    ("the day after tomorrow", "2030-01-10", True), ("the day after tomorrow", "2030-01-09", False),
    ("today", "2030-01-08", True), ("on 11 January", "2030-01-11", True), ("next week", "2030-01-15", True),
    ("Friday 11 January", "2030-01-12", False), ("Friday, back on Sunday", "2030-01-11", True),
    ("I am booking today for 11 January", "2030-01-11", True), ("on 7 January", "2030-01-07", False),
    ("some time", "2030-01-11", False),
])
def test_when_a_date_is_trusted(request_text, date, trusted):
    _, _, prompts = agree(f"Alba to Brisa {request_text}", [form(date=date)], [""])
    assert prompts[0].startswith("Is this right?") == trusted


def test_a_missing_field_is_asked_for_and_the_answer_reaches_the_model():
    model = FakeToolModel([("fill_form", {"origin": "Alba", "date": "2030-01-11"})], form())
    answers = ["Brisa", "y"]
    assert agree_form("From Alba on Friday", SETTINGS, model, lambda prompt: answers.pop(0), lambda text: None, TODAY) == TRIP
    assert "Where are you going? Brisa" in model.calls[1][1]["content"]


def test_a_correction_is_read_and_confirmed_again():
    values, _, prompts = agree("Alba to Brisa on Friday", [form(), form(date="2030-01-12")], ["I meant Saturday", "y"])
    assert values["date"] == "2030-01-12" and len(prompts) == 2


def test_it_gives_up_instead_of_asking_for_ever():
    values, shown, _ = agree("Alba to Brisa on Friday", [form()] * 6, ["change it"] * 6)
    assert values is None and "start again" in shown


@pytest.mark.parametrize("turn", [[], [("other_tool", TRIP)], [("fill_form", None)], [("fill_form", {"origin": 5, "date": "Friday"})]])
def test_a_useless_reply_leads_to_a_question(turn):
    assert agree("Alba to Brisa on Friday", [turn], [""])[2] == ["Where does the train leave from? "]


def test_malformed_values_are_dropped():
    found = form(after="25:00", luggage="x" * 101, passports=[None, "UK\x1b[2J"], colour="red")
    values, _, _ = agree("Alba to Brisa on Friday", [found], ["y"])
    assert values == {**TRIP, "passports": ("UK [2J",)}


def test_values_are_not_read_as_templates():
    assert fill("{origin} to {destination}", {"origin": "{destination}", "destination": "Brisa"}) == "{destination} to Brisa"


GOOD = """job: j
title: "{a}"
file: "{a}"
fields: {a: {type: text, description: d, required: true, ask: Where}}
checks: [{tool: t, inputs: {x: "{a}"}}]
"""


@pytest.mark.parametrize("old, new", [
    ('x: "{a}"', 'x: "{b}"'), ("type: text", "type: number"), (", ask: Where", ""), ("tool: t", "tool: t, each: a"),
    ("tool: t", "tool: t, when: b"), ("job: j", "work: j"), ("checks:", "check:"), ('x: "{a}"', "x: 5"), (GOOD, "["),
])
def test_bad_settings_are_refused(tmp_path, old, new):
    path = tmp_path / "agent.yaml"
    path.write_text(GOOD)
    load_agent_settings(tmp_path)
    assert old in GOOD
    path.write_text(GOOD.replace(old, new))
    with pytest.raises(AgentConfigError):
        load_agent_settings(tmp_path)


def test_a_corpus_without_an_agent_is_explained(tmp_path):
    with pytest.raises(AgentConfigError, match="agent.yaml"):
        load_agent_settings(tmp_path)
