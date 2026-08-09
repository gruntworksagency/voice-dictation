"""Slice 4: dictionary, replacements, aliases, snippets, and local storage."""

from __future__ import annotations

import json

import pytest

from voicedictation.vocabulary import (
    Entry,
    EntryKind,
    Vocabulary,
    VocabularyError,
    VocabularyStore,
    normalise,
)


def snippet(trigger, replacement):
    return Entry(EntryKind.SNIPPET, trigger, replacement)


def replacement(trigger, value):
    return Entry(EntryKind.REPLACEMENT, trigger, value)


def alias(trigger, value):
    return Entry(EntryKind.ALIAS, trigger, value)


# -- matching ---------------------------------------------------------------


def test_replacement_is_applied():
    vocab = Vocabulary([replacement("get hub", "GitHub")])
    result = vocab.process("push it to get hub please")
    assert result.text == "push it to GitHub please"
    assert result.applied[0].replacement == "GitHub"


def test_matching_is_case_insensitive_but_output_casing_is_preserved():
    vocab = Vocabulary([replacement("get hub", "GitHub")])
    assert vocab.process("GET HUB").text == "GitHub"
    assert vocab.process("Get Hub").text == "GitHub"


def test_longest_trigger_wins():
    vocab = Vocabulary(
        [replacement("new york", "New York"), replacement("new york city", "NYC")]
    )
    assert vocab.process("I love new york city").text == "I love NYC"


def test_word_boundaries_prevent_partial_matches():
    vocab = Vocabulary([replacement("cat", "dog")])
    assert vocab.process("concatenate the category").text == "concatenate the category"
    assert vocab.process("the cat sat").text == "the dog sat"


def test_extra_whitespace_between_words_still_matches():
    vocab = Vocabulary([replacement("get hub", "GitHub")])
    assert vocab.process("get   hub").text == "GitHub"


def test_a_replacement_is_not_rewritten_by_another_rule():
    """One left-to-right pass per category makes the result order-independent."""
    vocab = Vocabulary([replacement("alpha", "beta"), replacement("beta", "gamma")])
    assert vocab.process("alpha").text == "beta"


def test_snippets_take_precedence_over_replacements():
    vocab = Vocabulary(
        [snippet("my address", "1 Example Street\nLondon"), replacement("street", "St")]
    )
    result = vocab.process("my address")
    # The snippet body is inserted verbatim: the replacement does not touch it.
    assert result.text == "1 Example Street\nLondon"


def test_snippet_preserves_formatting_exactly():
    body = "Dear  Sir/Madam,\n\n\tRegards,\n  Matt   "
    vocab = Vocabulary([snippet("sign off", body)])
    assert vocab.process("sign off").text == body


def test_aliases_apply_to_the_model_output_not_to_rule_output():
    """Each category sees the model's text, never another rule's output. A rule
    cascade would make the result depend on entry order, which is exactly the
    non-determinism this design rules out."""
    vocab = Vocabulary(
        [alias("kubernetes", "Kubernetes"), replacement("k eight s", "kubernetes")]
    )
    result = vocab.process("deploy kubernetes to k eight s")
    assert result.text == "deploy Kubernetes to kubernetes"


def test_disabled_entries_do_nothing():
    vocab = Vocabulary([Entry(EntryKind.REPLACEMENT, "get hub", "GitHub", enabled=False)])
    assert vocab.process("get hub").text == "get hub"


def test_processing_is_deterministic_across_runs():
    vocab = Vocabulary(
        [replacement("one", "1"), replacement("two", "2"), snippet("greet", "Hello there")]
    )
    text = "greet one two one"
    assert {vocab.process(text).text for _ in range(20)} == {"Hello there 1 2 1"}


def test_original_is_kept_for_reversibility():
    vocab = Vocabulary([replacement("get hub", "GitHub")])
    result = vocab.process("get hub")
    assert result.original == "get hub"
    assert result.changed is True


def test_unchanged_text_reports_nothing_applied():
    vocab = Vocabulary([replacement("get hub", "GitHub")])
    result = vocab.process("nothing to do here")
    assert result.changed is False
    assert result.applied == ()


def test_applied_transformations_are_observable():
    vocab = Vocabulary([snippet("sig", "Matt"), replacement("get hub", "GitHub")])
    result = vocab.process("sig on get hub")
    kinds = [a.kind for a in result.applied]
    assert kinds == [EntryKind.SNIPPET, EntryKind.REPLACEMENT]


def test_unicode_triggers_match():
    vocab = Vocabulary([replacement("café", "Café Ltd")])
    assert vocab.process("meet at café").text == "meet at Café Ltd"


def test_normalisation_folds_case_and_whitespace():
    assert normalise("  Get   Hub ") == normalise("get hub")


# -- conflicts and validation ----------------------------------------------


def test_duplicate_trigger_in_the_same_category_is_rejected():
    vocab = Vocabulary([replacement("term", "A")])
    with pytest.raises(VocabularyError, match="already exists"):
        vocab.add(replacement("TERM", "B"))


def test_the_same_trigger_in_two_categories_is_rejected():
    vocab = Vocabulary([snippet("sig", "Matt")])
    with pytest.raises(VocabularyError, match="only belong to one category"):
        vocab.add(replacement("sig", "signature"))


def test_replace_allows_an_intentional_overwrite():
    vocab = Vocabulary([replacement("term", "A")])
    vocab.add(replacement("term", "B"), replace=True)
    assert vocab.process("term").text == "B"
    assert len(vocab) == 1


def test_empty_trigger_is_rejected():
    with pytest.raises(VocabularyError, match="cannot be empty"):
        Entry(EntryKind.REPLACEMENT, "   ", "x")


def test_missing_replacement_is_rejected():
    with pytest.raises(VocabularyError, match="needs a replacement"):
        Entry(EntryKind.SNIPPET, "trigger", "")


def test_a_term_needs_no_replacement():
    entry = Entry(EntryKind.TERM, "Kubernetes")
    assert entry.replacement == ""


def test_conflicts_are_reported_for_review():
    vocab = Vocabulary()
    vocab._entries.append(snippet("dup", "a"))  # bypass add() to simulate bad import
    vocab._entries.append(replacement("dup", "b"))
    conflicts = vocab.conflicts()
    assert len(conflicts) == 1
    assert "more than one category" in conflicts[0].reason


# -- prompting --------------------------------------------------------------


def test_prompt_offers_desired_spellings_not_misheard_ones():
    vocab = Vocabulary([replacement("get hub", "GitHub"), Entry(EntryKind.TERM, "Anthropic")])
    terms = vocab.prompt_terms()
    assert "GitHub" in terms
    assert "Anthropic" in terms
    assert "get hub" not in terms


def test_prompt_excludes_multiline_snippet_bodies():
    vocab = Vocabulary([snippet("addr", "line one\nline two")])
    assert vocab.prompt_terms() == []


def test_prompt_deduplicates():
    vocab = Vocabulary([replacement("a b", "GitHub"), alias("c d", "github")])
    assert vocab.prompt_terms() == ["GitHub"]


def test_empty_vocabulary_has_no_prompt():
    assert Vocabulary().prompt() is None


# -- management -------------------------------------------------------------


def test_search_matches_triggers_and_replacements():
    vocab = Vocabulary([replacement("get hub", "GitHub"), snippet("sig", "Matt")])
    assert len(vocab.search("hub")) == 1
    assert len(vocab.search("matt")) == 1
    assert len(vocab.search("")) == 2


def test_enable_disable_and_delete():
    vocab = Vocabulary([replacement("x", "y")])
    assert vocab.set_enabled(EntryKind.REPLACEMENT, "x", False) is True
    assert vocab.process("x").text == "x"
    assert vocab.set_enabled(EntryKind.REPLACEMENT, "x", True) is True
    assert vocab.process("x").text == "y"
    assert vocab.remove(EntryKind.REPLACEMENT, "x") is True
    assert vocab.remove(EntryKind.REPLACEMENT, "x") is False


def test_changes_take_effect_immediately():
    """No restart: the matcher cache is invalidated on every mutation."""
    vocab = Vocabulary()
    assert vocab.process("get hub").text == "get hub"
    vocab.add(replacement("get hub", "GitHub"))
    assert vocab.process("get hub").text == "GitHub"


# -- import / export --------------------------------------------------------


def test_json_round_trip():
    original = Vocabulary([snippet("sig", "Matt\nSmith"), replacement("get hub", "GitHub")])
    restored = Vocabulary.from_json(original.to_json())
    assert restored.process("sig").text == "Matt\nSmith"
    assert len(restored) == 2


def test_csv_round_trip_preserves_multiline_snippets():
    original = Vocabulary([snippet("addr", "line one\nline two")])
    restored = Vocabulary.from_csv(original.to_csv())
    assert restored.process("addr").text == "line one\nline two"


def test_csv_missing_columns_is_rejected_with_a_clear_message():
    with pytest.raises(VocabularyError, match="missing required column"):
        Vocabulary.from_csv("foo,bar\n1,2\n")


def test_csv_reports_the_offending_row():
    csv_text = "kind,trigger,replacement\nreplacement,good,ok\nreplacement,,missing\n"
    with pytest.raises(VocabularyError, match="row 3"):
        Vocabulary.from_csv(csv_text)


def test_unknown_kind_is_rejected():
    with pytest.raises(VocabularyError, match="unknown or missing entry kind"):
        Vocabulary.from_json(json.dumps({"entries": [{"kind": "wat", "trigger": "x"}]}))


def test_malformed_json_is_rejected_with_a_readable_message():
    with pytest.raises(VocabularyError, match="not valid JSON"):
        Vocabulary.from_json("{not json")


def test_missing_entries_list_is_rejected():
    with pytest.raises(VocabularyError, match="entries"):
        Vocabulary.from_json('{"version": 1}')


def test_csv_enabled_column_accepts_common_spellings():
    csv_text = "kind,trigger,replacement,enabled\nreplacement,a,A,false\nreplacement,b,B,true\n"
    vocab = Vocabulary.from_csv(csv_text)
    assert vocab.process("a b").text == "a B"


# -- storage ----------------------------------------------------------------


def test_store_round_trip(tmp_path):
    store = VocabularyStore(tmp_path / "sub" / "vocabulary.json")
    store.save(Vocabulary([replacement("get hub", "GitHub")]))

    assert store.load().process("get hub").text == "GitHub"


def test_missing_file_gives_an_empty_vocabulary(tmp_path):
    assert len(VocabularyStore(tmp_path / "absent.json").load()) == 0


def test_corrupt_file_is_set_aside_and_startup_continues(tmp_path):
    path = tmp_path / "vocabulary.json"
    path.write_text("{{{ this is not json", encoding="utf-8")
    store = VocabularyStore(path)

    assert len(store.load()) == 0, "a damaged file must not stop dictation"
    assert store.backup_path.exists(), "the user's data must not be destroyed"
    assert "not json" in store.backup_path.read_text(encoding="utf-8")


def test_save_is_atomic(tmp_path):
    """No .tmp file is left behind, so a crash cannot leave a truncated file."""
    path = tmp_path / "vocabulary.json"
    store = VocabularyStore(path)
    store.save(Vocabulary([replacement("a", "b")]))

    assert path.exists()
    assert list(tmp_path.glob("*.tmp")) == []


def test_storage_stays_on_device(tmp_path):
    """The module has no network capability at all: assert it imports none."""
    import voicedictation.vocabulary as module

    source = open(module.__file__, encoding="utf-8").read()
    for forbidden in ("import requests", "urllib", "http.client", "socket", "aiohttp"):
        assert forbidden not in source


def test_snippet_output_is_frozen_against_later_categories():
    """A saved snippet must survive verbatim even when a replacement rule would
    otherwise rewrite words inside it."""
    vocab = Vocabulary(
        [snippet("sign off", "Kind regards,\nMatt Street"), replacement("street", "St")]
    )
    result = vocab.process("sign off and the street outside")
    assert result.text == "Kind regards,\nMatt Street and the St outside"


def test_replacement_output_is_frozen_against_aliases():
    vocab = Vocabulary([replacement("a b", "gamma"), alias("gamma", "GAMMA")])
    assert vocab.process("a b and gamma").text == "gamma and GAMMA"
