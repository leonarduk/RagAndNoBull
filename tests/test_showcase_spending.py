import datetime as dt
import json
import threading
from decimal import Decimal

import pytest

from app.providers import ConfigError, ProviderError, build_generator, parse_config
from showcase.settings import Price, Spending, load_serving, prices_for
from showcase.spending import CapReached, Ledger, metered

PRICES = {"m": Price(Decimal("0.5"), Decimal(2)), "free": Price(Decimal(0), Decimal(0))}
MESSAGES = {"model": "m", "messages": [{"role": "user", "content": "Größe?"}]}


class Server:
    """Counts the calls that reach it, and replies with these token counts."""

    def __init__(self, usage=None, error=None):
        self.sent, self.usage, self.error = [], usage, error

    def __call__(self, url, headers, payload):
        self.sent.append((url, payload))
        if self.error:
            raise self.error
        return {"choices": [{"message": {"content": "ok"}}], "usage": self.usage}


def ledger(tmp_path, cap="1", month=1):
    return Ledger(tmp_path / "spending.sqlite", Decimal(cap), lambda: dt.datetime(2027, month, 5, tzinfo=dt.timezone.utc))


def pay(server, book, **settings):
    return metered(server, book, PRICES, Spending(max_output_tokens=100, **settings))


def test_a_call_costs_what_its_tokens_cost_and_the_reply_is_limited(tmp_path):
    server, book = Server({"prompt_tokens": 1001, "completion_tokens": 10}), ledger(tmp_path)
    pay(server, book)("https://a.test/chat/completions", {}, MESSAGES)
    assert server.sent[0][1]["max_tokens"] == 100 and "max_tokens" not in MESSAGES
    assert book.spent() == 521  # 1001 x 0.5 + 10 x 2, rounded up, in millionths


@pytest.mark.parametrize("server", [
    Server(None), Server({"prompt_tokens": "many"}), Server({"prompt_tokens": 5}), Server({"prompt_tokens": 5, "completion_tokens": 0}), Server({"prompt_tokens": -5, "completion_tokens": 1}), Server(error=ProviderError("timed out"))])
def test_a_call_that_fails_or_does_not_say_keeps_the_most_it_could_cost(tmp_path, server):
    book = ledger(tmp_path)
    try:
        pay(server, book)("https://a.test/chat/completions", {}, MESSAGES)
    except ProviderError:
        pass
    sent = len(json.dumps(server.sent[0][1], ensure_ascii=False).encode()) + 200
    assert book.spent() == -(-sent // 2) + 200


def test_an_embedding_writes_nothing_so_it_costs_only_what_it_read(tmp_path):
    book = ledger(tmp_path)
    reply = {"data": [], "usage": {"prompt_tokens": 8}}
    metered(lambda *call: reply, book, PRICES, Spending())("https://a.test/embeddings", {}, {"model": MESSAGES["model"], "input": ["a"]})
    assert book.spent() == 4  # 8 x 0.5


def test_at_the_cap_nothing_is_sent_and_it_stays_closed_until_the_cap_is_raised_or_the_month_ends(tmp_path):
    server = Server({"prompt_tokens": 100, "completion_tokens": 100})  # 250 each
    book = ledger(tmp_path, "0.001")
    send = pay(server, book)
    with pytest.raises(CapReached):
        for _ in range(100):
            send("https://a.test/chat/completions", {}, MESSAGES)
    made = len(server.sent)
    assert 0 < made < 5 and book.spent() <= 1000 and not book.is_open()
    with pytest.raises(CapReached):  # an embedding would still fit under the cap, but closed means closed
        send("https://a.test/embeddings", {}, {"model": "m", "input": ["a"]})
    assert len(server.sent) == made
    assert not ledger(tmp_path, "0.001").is_open()  # a restart does not forget
    assert not ledger(tmp_path, "0.0005").is_open()
    assert ledger(tmp_path, "0.002").is_open() and ledger(tmp_path, "0.001", month=2).is_open()


def test_questions_at_the_same_moment_cannot_pass_the_cap_together(tmp_path):
    server, book = Server(None), ledger(tmp_path, "0.002")
    send, refused = pay(server, book), []

    def ask():
        try:
            send("https://a.test/chat/completions", {}, MESSAGES)
        except CapReached:
            refused.append(1)

    threads = [threading.Thread(target=ask) for _ in range(20)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(server.sent) + len(refused) == 20 and refused and book.spent() <= 2000


def test_if_the_record_cannot_be_used_nothing_is_sent(tmp_path):
    (tmp_path / "spending.sqlite").write_bytes(b"this is not a database, but it is long enough to look like one" * 20)
    server = Server()
    with pytest.raises(ProviderError, match="cannot be used"):
        pay(server, ledger(tmp_path))("https://a.test/chat/completions", {}, MESSAGES)
    assert not server.sent


def test_a_cap_of_zero_closes_it_and_free_models_never_close(tmp_path):
    assert not ledger(tmp_path, "0").is_open()
    assert Ledger(tmp_path / "none.sqlite", None, free=True).is_open()
    server = Server()
    pay(server, ledger(tmp_path, "0"))("http://127.0.0.1/api/chat", {}, {**MESSAGES, "model": "free", "options": {"temperature": 0}})
    assert server.sent[0][1]["options"] == {"temperature": 0, "num_predict": 100}


def config(**showcase):
    return parse_config({"providers": {"far": {"base_url": "https://a.test", "api_key_fallback": "k"},
                                       "here": {"base_url": "http://127.0.0.1:1"}},
                         "roles": {"generate": {"provider": "far", "model": "m"}, "embed": {"provider": "here", "model": "e"}},
                         "showcase": showcase})


def test_a_hosted_model_needs_a_price_and_a_cap():
    roles = list(config().roles.values())
    with pytest.raises(ConfigError, match="no price for m"):
        prices_for(roles, load_serving(config()).spending)
    priced = {"prices": {"m": {"input": 0.1, "output": 0.5}}}
    with pytest.raises(ConfigError, match="needs a monthly_cap"):
        prices_for(roles, load_serving(config(spending=priced)).spending)
    prices = prices_for(roles, load_serving(config(spending={**priced, "monthly_cap": 5})).spending)
    assert prices["m"].input == Decimal("0.1") and prices["e"].input == 0


def test_the_real_client_goes_through_the_cap(tmp_path):
    server = Server({"prompt_tokens": 10, "completion_tokens": 10})
    generator = build_generator(config(), transport=pay(server, ledger(tmp_path, "0"), output_limit="max_completion_tokens"))
    with pytest.raises(CapReached):
        generator.reply(MESSAGES["messages"])
    assert not server.sent


@pytest.mark.parametrize("showcase", [
    {"limit": {}}, {"limits": {"questions_per_our": 5}}, {"limits": {"questions_per_hour": 0}}, {"limits": {"at_once": True}},
    {"spending": {"monthly_cap": -1}}, {"spending": {"monthly_cap": "lots"}}, {"spending": {"monthly_cap": float("nan")}},
    {"spending": {"prices": {"m": {"output": 1}}}}, {"spending": {"output_limit": "tokens"}}, {"hosts": "demo.test"}])
def test_a_misspelled_or_impossible_setting_is_an_error(showcase):
    with pytest.raises(ConfigError):
        load_serving(config(**showcase))
