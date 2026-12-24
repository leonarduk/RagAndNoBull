import pytest

from app.live_data import LiveDataDecision, LiveDataError, LiveDataRules, load_live_data

RULES = LiveDataRules("Look elsewhere.", always=("exchange rate",), with_specific_time=("ticket", "open"), unless=("refund",))


@pytest.mark.parametrize("when", ["today", "tomorrow", "this week", "next month", "on Friday", "on 14 March", "on March 3rd",
                                  "on 2027-03-14", "at 9:15", "at 5pm", "RIGHT NOW"])
def test_a_live_subject_with_a_specific_time_is_live(when):
    assert RULES.matches(f"Are there Tickets {when}?")


@pytest.mark.parametrize("question", [
    "What does a ticket cost?",  # no specific time
    "Do I need a passport tomorrow?",  # no live subject
    "Is it open on Sundays?",  # a regular day, not a specific one
    "Can I get a refund on tomorrow's ticket?",  # about a rule
    "Which opener do I need today?",  # part of a word
    "I may ticket 3 bags",  # "may" is not a date here
])
def test_rules_and_general_questions_are_not_live(question):
    assert not RULES.matches(question)


def test_always_phrases_need_no_time():
    assert RULES.matches("What is the exchange\nrate?")


@pytest.mark.parametrize("question, expected", [
    ("What is the EXCHANGE RATE?", (True, "always", "exchange rate", False)),
    ("What is the exchange rate today?", (True, "always", "exchange rate", True)),
    ("Are there tickets on Friday?", (True, "with_specific_time", "ticket", True)),
    ("Can I get a refund on tomorrow's ticket?", (False, "exception", "refund", True)),
    ("Can I get a refund at the exchange rate?", (False, "exception", "refund", False)),
    ("Can I get a refund?", (False, "no_match", None, False)),  # nothing live, so the exception changed nothing
    ("What does a ticket cost?", (False, "no_match", None, False)),
    ("Do I need a passport tomorrow?", (False, "no_match", None, True)),
])
def test_the_reason_names_the_rule_but_not_the_date(question, expected):
    assert RULES.check(question) == LiveDataDecision(*expected)


def test_settings_are_optional_but_must_be_well_formed(tmp_path):
    settings = tmp_path / "settings.yaml"
    assert load_live_data(tmp_path) is None
    settings.write_text("other: 1\n", encoding="utf-8")
    assert load_live_data(tmp_path) is None
    settings.write_text("live_data: {message: Look, always: [exchange rate]}\n", encoding="utf-8")
    assert load_live_data(tmp_path) == LiveDataRules("Look", always=("exchange rate",))
    for bad, problem in [("{always: [a]}", "needs a message"), ("{message: m, allways: [a]}", "unknown"),
                         ("{message: m, always: price}", "list of phrases"), ("{message: m, always: [1]}", "list of phrases")]:
        settings.write_text(f"live_data: {bad}\n", encoding="utf-8")
        with pytest.raises(LiveDataError, match=problem):
            load_live_data(tmp_path)
