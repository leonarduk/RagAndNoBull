import csv
import json
from pathlib import Path

import pytest
from showcase_sample import SECRET, build_release, download, make_models, write_corpus

from app.golden import load_golden
from app.providers import Config, HashEmbedder
from app.sources import load_sources
from showcase import release as releases
from showcase.__main__ import main
from showcase.release import ReleaseError
from showcase.scores import measure
from showcase.settings import load_page


@pytest.fixture
def corpus(tmp_path):
    return write_corpus(tmp_path)


def test_only_sources_that_may_be_shown_are_copied_and_the_others_are_never_opened(corpus, tmp_path):
    raw = download(corpus, tmp_path / "raw")
    for path in raw.glob("private*"):
        path.unlink()  # building must work without it, so it cannot have been read
    release = releases.build(corpus, tmp_path / "showcase", Config({}, {}), HashEmbedder(), releases.copy_pages(raw))
    assert [entry.id for entry in load_sources(release.corpus_dir / "sources.yaml")] == ["luggage", "wiki"]
    everything = b"".join(path.read_bytes() for path in release.folder.rglob("*") if path.is_file())
    assert SECRET.encode() not in everything and b"Nobody has read" not in everything


def test_questions_that_lost_a_page_and_held_out_questions_are_left_out(corpus, tmp_path):
    _, release = build_release(corpus, tmp_path)
    rows = {row["id"]: row for row in load_golden(release.corpus_dir)}
    assert list(rows) == ["1", "2", "4"]
    assert rows["4"]["expected_snippet"] == "luggage: travels free of charge"  # the other way to answer it is gone
    about = release.read("release.json")
    assert about["questions_lost"] == ["3", "6"] and (about["sources"], about["sources_left_out"]) == (2, 2)
    assert "Held out" not in (release.corpus_dir / "golden.csv").read_text(encoding="utf-8")


def test_a_changed_passage_or_a_missing_page_stops_the_build_and_leaves_nothing(corpus, tmp_path):
    root = tmp_path / "showcase"
    changed = download(corpus, tmp_path / "raw", {"luggage": b"Two suitcases.", "wiki": b"w", "private": b"p", "unchecked": b"u"})
    for pages, message in ((releases.copy_pages(changed), "no longer on their pages.*Q1"), (releases.copy_pages(tmp_path / "none"), "not downloaded")):
        with pytest.raises(ReleaseError, match=message):
            releases.build(corpus, root, Config({}, {}), HashEmbedder(), pages)
    assert list((root / "releases").iterdir()) == []
    with pytest.raises(ReleaseError, match="there is no release"):
        releases.current(root, "demo")


def test_a_new_release_takes_over_and_old_ones_are_deleted(corpus, tmp_path):
    names = [build_release(corpus, tmp_path)[1].name for _ in range(5)]
    root = tmp_path / "showcase"
    assert releases.current(root, "demo").name == names[-1]
    assert sorted(path.name for path in (root / "releases").iterdir()) == sorted(names[-3:])


def test_scores_hold_counts_and_no_answers(corpus, tmp_path):
    models = make_models(["Three suitcases, secretly [1]."])
    scores = measure(build_release(corpus, tmp_path, models)[1], models)
    assert scores["search"]["passed"] == {"1": True, "4": True} and scores["outcomes"]["passed"] == {"1": True, "2": True, "4": True}
    assert (scores["refused_when_it_should"]["count"], scores["refused_when_it_should_not"]["count"]) == (1, 0)
    assert scores["generation_model"] == "fake-model" and scores["questions_lost"] == ["3", "6"]
    assert "secretly" not in json.dumps(scores) and "suitcases" not in json.dumps(scores)


def test_the_commands_build_and_score(corpus, tmp_path, capsys):
    download(corpus, tmp_path / "data" / "demo" / "raw")
    config = tmp_path / "config.yaml"
    config.write_text("{}", encoding="utf-8")
    shared = [str(corpus), "--config", str(config), "--root", str(tmp_path / "showcase")]
    assert main(["build", *shared, "--downloads", str(tmp_path / "data")], make_models()) == 0
    assert "2 sources" in (out := capsys.readouterr().out) and "Q3, Q6" in out
    assert main(["score", *shared], make_models()) == 0
    assert "every passage found                       2/2" in capsys.readouterr().out
    assert main(["build", *shared, "--downloads", "nowhere"], make_models()) == 1
    assert "not downloaded" in capsys.readouterr().err


def test_the_travel_page_has_a_credit_for_every_licence_and_no_held_out_example():
    travel = Path(__file__).resolve().parents[1] / "travel"
    page = load_page(travel)
    assert {entry.licence for entry in releases.public_sources(travel)} <= set(page.credits)
    with open(travel / "golden.csv", encoding="utf-8", newline="") as handle:
        held_out = [set(row["question"].lower().rstrip("?").split()) for row in csv.DictReader(handle) if row["held_out"] == "yes"]
    for example in page.examples:
        words = set(example.lower().rstrip("?").split())
        # On failure this must not print the question, so only the example is named.
        assert max(len(words & other) / len(words | other) for other in held_out) < 0.5, f"too close to a held-out question: {example}"
