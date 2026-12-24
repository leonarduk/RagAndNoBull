import json
import shutil

import pytest

from app.cli import main as app_main
from app.providers import HashEmbedder
from evals import gate

CONFIG = """providers: {local: {base_url: 'http://127.0.0.1:1/v1', api_key_fallback: none}}
roles: {embed: {provider: local, model: fake}}
chunking: {size: %d, overlap: 10}
"""
SOURCES = """sources:
  - {id: luggage, title: Luggage, url: 'https://example.test/l', licence: CC BY 4.0, licence_verified: true, commit_text: true}
  - {id: private, title: Private, url: 'https://example.test/p', licence: All rights reserved, local_only: true}
"""
GOLDEN = """id,question,answerable,verified,held_out,expected_snippet
1,How many suitcases may a passenger carry?,yes,yes,,luggage: three suitcases on the train
2,How do bicycles travel?,yes,yes,,luggage: Bicycles travel folded
3,PRIVATE question?,yes,yes,,private: SECRET TEXT
4,HELD OUT question?,yes,yes,yes,luggage: three suitcases on the train
"""
PAGES = {
    "https://example.test/l": "Each passenger may carry three suitcases on the train. Bicycles travel folded in a cover. Dogs need a ticket of their own.",
    "https://example.test/p": "SECRET TEXT that may not be copied.",
}


@pytest.fixture
def corpus(tmp_path, monkeypatch):
    folder = tmp_path / "demo"
    folder.mkdir()
    (folder / "sources.yaml").write_text(SOURCES, encoding="utf-8")
    (folder / "golden.csv").write_text(GOLDEN, encoding="utf-8")
    (tmp_path / "config.yaml").write_text(CONFIG % 60, encoding="utf-8")
    monkeypatch.setattr(gate, "build_embedder", lambda config: HashEmbedder())
    for command in ("fetch", "snapshot"):
        assert app_main([command, str(folder), "--data-root", str(tmp_path / "data")],
                        opener=lambda url: (PAGES[url].encode(), "text/plain")) == 0
    return folder


def run(corpus, *extra):
    root = corpus.parent
    return gate.main([str(corpus), "--config", str(root / "config.yaml"), "--data-root", str(root / "data"), *extra])


def test_a_build_saves_only_text_that_may_be_copied_and_questions_it_can_answer(corpus, capsys):
    assert run(corpus, "--build") == 0
    saved = {path.name for path in (corpus / "ci").iterdir()}
    assert saved == {"luggage.txt", "luggage.meta.json", "vectors.npz", "gate.json", "NOTICE.md"}
    assert not any(b"SECRET" in path.read_bytes() for path in (corpus / "ci").iterdir())
    found = json.loads((corpus / "ci" / "gate.json").read_text(encoding="utf-8"))
    assert found["found"]["10"] == ["1", "2"] and found["minimum"] == {"5": 2, "10": 2}
    notice = (corpus / "ci" / "NOTICE.md").read_text(encoding="utf-8").splitlines()
    assert [line for line in notice if line in gate.LICENCE_LINKS.values()] == [gate.LICENCE_LINKS["CC BY 4.0"]]


def test_the_check_needs_no_downloads_and_no_model(corpus, monkeypatch, capsys):
    run(corpus, "--build")
    shutil.rmtree(corpus.parent / "data")
    monkeypatch.setattr(HashEmbedder, "embed_documents", None)
    monkeypatch.setattr(HashEmbedder, "embed_query", None)
    assert run(corpus) == 0
    assert "ok      every passage found in the top 5: 2/2, minimum 2" in capsys.readouterr().out


def test_worse_search_fails_the_check_and_names_the_question(corpus, monkeypatch, capsys):
    run(corpus, "--build")
    search = gate.SQLiteStore.search
    monkeypatch.setattr(gate.SQLiteStore, "search", lambda *args: [h for h in search(*args) if "Bicycles" not in h.text])
    assert run(corpus) == 1
    out = capsys.readouterr().out
    assert "FAILED  every passage found in the top 5: 1/2, minimum 2" in out and "no longer found: Q2" in out


def test_a_question_that_drops_out_of_the_check_fails_it(corpus, capsys):
    run(corpus, "--build")
    path = corpus / "ci" / "gate.json"
    path.write_text(path.read_text(encoding="utf-8").replace('"5": 2', '"5": 1').replace('"10": 2', '"10": 1'), encoding="utf-8")
    golden = corpus / "golden.csv"
    golden.write_text(golden.read_text(encoding="utf-8").replace("luggage: Bicycles travel folded", "private: SECRET TEXT"), encoding="utf-8")
    assert run(corpus) == 1
    out = capsys.readouterr().out
    assert "FAILED  no longer checked: Q2" in out and "top 5: 1/1, minimum 1" in out


def test_a_new_build_does_not_lower_the_minimum(corpus, capsys):
    run(corpus, "--build")
    path = corpus / "ci" / "gate.json"
    path.write_text(path.read_text(encoding="utf-8").replace('"5": 2', '"5": 3'), encoding="utf-8")
    assert run(corpus, "--build") == 1
    assert "minimum 3" in capsys.readouterr().out


def test_a_new_build_raises_the_minimum(corpus, capsys):
    run(corpus, "--build")
    path = corpus / "ci" / "gate.json"
    path.write_text(path.read_text(encoding="utf-8").replace('"5": 2', '"5": 1'), encoding="utf-8")
    assert run(corpus, "--build") == 0
    assert "top 5: 2/2, minimum 2" in capsys.readouterr().out


def test_a_new_build_drops_a_question_only_when_asked(corpus, capsys):
    run(corpus, "--build")
    path, golden = corpus / "ci" / "gate.json", corpus / "golden.csv"
    # As if search already missed Q2, so that dropping it would not lower the count.
    before = path.read_text(encoding="utf-8").replace('"5": 2', '"5": 1').replace('"10": 2', '"10": 1')
    path.write_text(before, encoding="utf-8")
    golden.write_text(golden.read_text(encoding="utf-8").replace("luggage: Bicycles travel folded", "private: SECRET TEXT"), encoding="utf-8")
    assert run(corpus, "--build") == 1
    assert "would stop checking Q2" in capsys.readouterr().err and path.read_text(encoding="utf-8") == before
    assert run(corpus, "--build", "--drop-questions") == 0
    assert run(corpus) == 0


def test_a_page_with_a_damaged_meta_file_is_a_clear_error(corpus, capsys):
    run(corpus, "--build")
    (corpus / "ci" / "luggage.meta.json").write_text("{}", encoding="utf-8")
    assert run(corpus) == 1
    assert "no usable text for luggage" in capsys.readouterr().err


def test_another_embedding_model_stops_the_check(corpus, monkeypatch, capsys):
    run(corpus, "--build")
    other = HashEmbedder()
    other.index_name = "another-model"
    monkeypatch.setattr(gate, "build_embedder", lambda config: other)
    assert run(corpus) == 1
    assert "not 'another-model'" in capsys.readouterr().err


def test_other_chunks_stop_the_check_instead_of_being_scored(corpus, capsys):
    run(corpus, "--build")
    (corpus.parent / "config.yaml").write_text(CONFIG % 45, encoding="utf-8")
    assert run(corpus) == 1
    assert "no saved vector" in capsys.readouterr().err


@pytest.mark.parametrize("change", [("licence_verified: true", "licence_verified: false"),
                                    ("commit_text: true", "commit_text: true, local_only: true"),
                                    ("licence: CC BY 4.0", "licence: Some Other Licence")])
def test_text_without_a_clear_licence_is_never_committed(corpus, change, capsys):
    path = corpus / "sources.yaml"
    path.write_text(path.read_text(encoding="utf-8").replace(*change), encoding="utf-8")
    assert run(corpus, "--build") == 1
    assert "luggage is marked commit_text, but" in capsys.readouterr().err and not (corpus / "ci").exists()


@pytest.mark.parametrize("text", ["{", "[]", "{}", '{"embedding_model": "x", "snapshot": "y", "questions": [], "minimum": {"5": 1}, "found": {"5": [], "10": []}}',
                                  '{"embedding_model": "x", "snapshot": "y", "questions": [], "minimum": ["5", "10"], "found": {"5": [], "10": []}}',
                                  '{"embedding_model": "x", "snapshot": "y", "questions": [], "minimum": {"5": "1", "10": "1"}, "found": {"5": [], "10": []}}',
                                  '{"embedding_model": "x", "snapshot": "y", "questions": 5, "minimum": {"5": 1, "10": 1}, "found": {"5": [], "10": []}}'])
def test_a_damaged_gate_file_is_a_clear_error(corpus, text, capsys):
    run(corpus, "--build")
    (corpus / "ci" / "gate.json").write_text(text, encoding="utf-8")
    assert run(corpus) != 0
    assert "gate.json is damaged" in capsys.readouterr().err


def test_a_corpus_without_saved_text_says_what_to_do(corpus, capsys):
    assert run(corpus) == 1
    assert "run the check with --build" in capsys.readouterr().err
