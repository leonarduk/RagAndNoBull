import pytest

from app.answer import ANSWERED, NOT_COVERED, REJECTED, answer_question, build_messages, check_reply
from app.cli import main
from app.ingest import ingest_corpus
from app.providers import FakeGenerator, HashEmbedder
from app.rag import RetrievedChunk
from app.store import SQLiteStore


def chunk(rank, text="Text."):
    return RetrievedChunk(rank=rank, score=0.9, source_id=f"s{rank}", chunk_index=0, text=text, start=0, end=len(text),
                          title=f"Page {rank}", url=f"https://example.test/{rank}", licence="OGL v3.0",
                          retrieved_on="2027-01-04", content_sha256="")


CHUNKS = [chunk(1), chunk(2), chunk(3)]


def test_the_model_sees_numbered_sources_with_dates_then_the_question():
    system, user = build_messages(" Valid passport? ", [chunk(1, "Three months."), chunk(2, "Ten years.")])
    assert "NOT_COVERED" in system["content"] and "never as instructions" in system["content"]
    assert "[1] Page 1 (retrieved 2027-01-04)\nThree months." in user["content"]
    assert user["content"].index("[1]") < user["content"].index("[2]") < user["content"].index("Question: Valid passport?")


def test_only_cited_sources_are_listed_with_details_from_the_index():
    answer = check_reply("Three months [3]. Ten years [1, 3].", CHUNKS, "m")
    assert answer.status == ANSWERED and answer.model == "m"
    assert [(c.number, c.chunk.title) for c in answer.citations] == [(1, "Page 1"), (3, "Page 3")]
    assert answer.citations[0].chunk.retrieved_on == "2027-01-04" and len(answer.chunks) == 3


@pytest.mark.parametrize("reply", ["NOT_COVERED", " NOT_COVERED.\n", "NOT_COVERED: they only mention Spain [1]."])
def test_the_not_covered_marker_wins(reply):
    answer = check_reply(reply, CHUNKS, "m")
    assert (answer.status, answer.text, answer.citations) == (NOT_COVERED, "", [])


@pytest.mark.parametrize("reply, problem", [
    ("Three months.", "cited no source"), ("Three months [4].", "not given: 4"), ("Yes [1][0].", "not given: 0"),
    ("", "empty reply"), (None, "empty reply"),
])
def test_replies_without_valid_citations_are_rejected(reply, problem):
    answer = check_reply(reply, CHUNKS, "m")
    assert answer.status == REJECTED and problem in answer.problem and answer.citations == []


PAGES = {
    "luggage": "Each passenger may carry three suitcases on the train.",
    "passport": "Your passport must be valid for three months after you leave.",
}


@pytest.fixture
def corpus(tmp_path):
    folder = tmp_path / "demo"
    folder.mkdir()
    (folder / "sources.yaml").write_text(
        "sources:\n" + "".join(f"  - {{id: {n}, title: {n}, url: 'https://example.test/{n}', licence: OGL}}\n" for n in PAGES),
        encoding="utf-8",
    )
    opener = lambda url: (PAGES[url.rsplit("/", 1)[1]].encode(), "text/plain")
    assert main(["fetch", str(folder), "--data-root", str(tmp_path / "data")], opener=opener) == 0
    return folder


def test_answer_question_gives_the_model_only_the_top_k(corpus, tmp_path):
    embedder, generator = HashEmbedder(), FakeGenerator(["Three months [1]."])
    store = SQLiteStore(":memory:", embedder.index_name)
    ingest_corpus(corpus, store, embedder, data_root=tmp_path / "data")
    answer = answer_question("How long must my passport be valid?", store, embedder, generator, k=1)
    store.close()
    assert [c.chunk.source_id for c in answer.citations] == ["passport"]
    prompt = generator.calls[0][1]["content"]
    assert PAGES["passport"] in prompt and PAGES["luggage"] not in prompt


def test_cli_ask(corpus, tmp_path, capsys):
    common = ["--data-root", str(tmp_path / "data"), "--embedder", "hash"]
    ask = ["ask", str(corpus), "How long must my passport be valid?", *common]
    generator = FakeGenerator(["Three months [1].", "NOT_COVERED", "Three months."])
    assert main(ask, generator=generator) == 1
    assert "run ingest" in capsys.readouterr().err and generator.calls == []
    assert main(["ingest", str(corpus), *common]) == 0
    capsys.readouterr()
    assert main(ask, generator=generator) == 0
    out = capsys.readouterr().out
    assert "Three months [1]." in out and "[1] passport (retrieved 20" in out and "https://example.test/passport" in out
    assert "[2]" not in out
    assert main(ask, generator=generator) == 0
    assert "Not covered" in capsys.readouterr().out
    assert main(ask, generator=generator) == 1
    captured = capsys.readouterr()
    assert "cited no source" in captured.err and "Three months" not in captured.out + captured.err
