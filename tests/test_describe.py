"""Tests for `describe.py`: parse, compose and merge of descriptions (spec section 8)."""

from __future__ import annotations

import pytest

from dullroar_invoicing.describe import Category, compose, merge, parse

CATEGORIES = [
    Category("Meetings", ("Meeting",)),
    Category("Discussions", ("Discussion",)),
    Category("Analyses", ("Analysis",)),
]


def roundtrip(text: str) -> str:
    sections, leftover = parse(text, CATEGORIES)
    return compose(sections, CATEGORIES, leftover)


def test_singular_label_becomes_plural_and_newline_becomes_space():
    text = "Meetings: Sample review. Analysis: Testing sample functions from\nthe example system."
    sections, leftover = parse(text, CATEGORIES)
    assert sections == {
        "Meetings": ["Sample review"],
        "Analyses": ["Testing sample functions from the example system"],
    }
    assert leftover == ""
    expected = (
        "Meetings: Sample review. Analyses: Testing sample functions from the example system."
    )
    assert compose(sections, CATEGORIES, leftover) == expected


def test_wrapped_sample_round_trips():
    text = "Meetings: Data strategy. Analyses: ADO 1001,\nSAMPLE_COLUMN."
    expected = "Meetings: Data strategy. Analyses: ADO 1001, SAMPLE_COLUMN."
    assert roundtrip(text) == expected
    assert roundtrip(expected) == expected


def test_compose_example_from_spec():
    sections = {"Meetings": ["Data strategy"], "Analyses": ["ADO 1001, SAMPLE_COLUMN"]}
    expected = "Meetings: Data strategy. Analyses: ADO 1001, SAMPLE_COLUMN."
    assert compose(sections, CATEGORIES) == expected


def test_repeated_label_joins_with_semicolon():
    text = "Meetings: standup. Analysis: ADO 1. Meeting: planning."
    sections, _ = parse(text, CATEGORIES)
    assert sections == {"Meetings": ["standup", "planning"], "Analyses": ["ADO 1"]}
    assert roundtrip(text) == "Meetings: standup; planning. Analyses: ADO 1."


def test_output_is_in_config_order():
    text = "Analysis: ADO 1. Discussion: scope. Meeting: standup."
    sections, _ = parse(text, CATEGORIES)
    assert list(sections) == ["Meetings", "Discussions", "Analyses"]
    assert roundtrip(text) == "Meetings: standup. Discussions: scope. Analyses: ADO 1."


def test_leftover_before_first_label_is_kept_first():
    text = "Travel to site. Meetings: kickoff."
    sections, leftover = parse(text, CATEGORIES)
    assert leftover == "Travel to site."
    assert sections == {"Meetings": ["kickoff"]}
    assert roundtrip(text) == "Travel to site. Meetings: kickoff."


def test_text_without_label_is_all_leftover():
    sections, leftover = parse("General  support\nwork", CATEGORIES)
    assert sections == {}
    assert leftover == "General support work"
    assert roundtrip("General  support\nwork") == "General support work"


def test_no_categories_gives_leftover():
    assert parse("Meetings: standup.", []) == ({}, "Meetings: standup.")


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Meetings: standup.", "Meetings: standup."),
        ("Meetings: standup", "Meetings: standup."),
        ("Meetings: standup..", "Meetings: standup."),
        ("Meetings: why now?", "Meetings: why now?"),
        ("Meetings: done!", "Meetings: done!"),
        ("Meetings: why now? Analysis: done!", "Meetings: why now? Analyses: done!"),
    ],
)
def test_trailing_marks_are_not_doubled(text, expected):
    assert roundtrip(text) == expected


def test_compose_does_not_double_a_dot_in_a_section():
    assert compose({"Meetings": ["standup."]}, CATEGORIES) == "Meetings: standup."


def test_original_casing_is_kept():
    text = "analysis: PRofile load for ADO 99."
    assert roundtrip(text) == "Analyses: PRofile load for ADO 99."


def test_labels_are_case_insensitive_and_allow_spaces_before_colon():
    text = "MEETING : standup. discussions:scope"
    assert roundtrip(text) == "Meetings: standup. Discussions: scope."


def test_label_must_be_a_whole_word():
    text = "Meetings: premeeting: notes."
    sections, _ = parse(text, CATEGORIES)
    assert sections == {"Meetings": ["premeeting: notes"]}


def test_text_in_parentheses_is_kept():
    text = "Meetings: standup (x2). Analysis: ADO 5 (x3), ADO 6 (part 1 of 2)"
    expected = "Meetings: standup (x2). Analyses: ADO 5 (x3), ADO 6 (part 1 of 2)."
    assert roundtrip(text) == expected


def test_empty_segment_is_dropped():
    assert roundtrip("Meetings: . Analysis: ADO 1.") == "Analyses: ADO 1."
    assert roundtrip("") == ""


def test_compose_skips_empty_sections_and_accepts_aliases():
    sections = {"analysis": ["ADO 1"], "Meetings": [], "Discussions": ["  "]}
    assert compose(sections, CATEGORIES) == "Analyses: ADO 1."


def test_compose_rejects_an_unknown_category():
    with pytest.raises(ValueError, match="Travel"):
        compose({"Travel": ["site visit"]}, CATEGORIES)


def test_merge_two_entries_of_one_day():
    first = "Meetings: standup. Analysis: ADO 1."
    second = "Analysis: ADO 2 (x2). Discussion: scope?"
    expected = "Meetings: standup. Discussions: scope? Analyses: ADO 1; ADO 2 (x2)."
    assert merge([first, second], CATEGORIES) == expected


def test_merge_keeps_leftover_text_first():
    merged = merge(["Travel. Meetings: kickoff.", "Setup. Meeting: review."], CATEGORIES)
    assert merged == "Travel. Setup. Meetings: kickoff; review."


def test_merge_of_one_entry_is_parse_then_compose():
    text = "Meeting: standup. Analysis: ADO 1"
    assert merge([text], CATEGORIES) == roundtrip(text)


@pytest.mark.parametrize(
    "text",
    [
        "Meetings: Sample review. Analysis: Testing sample functions from\nthe example system.",
        "Meetings: Data strategy. Analyses: ADO 1001,\nSAMPLE_COLUMN.",
        "Intro text. Meeting: a. Meeting: b? Analysis: c...",
        "Meetings: standup; planning. Discussion: scope!",
        "No label here",
    ],
)
def test_parse_then_compose_is_stable(text):
    once = roundtrip(text)
    assert roundtrip(once) == once


def test_works_with_the_config_model_category():
    from dullroar_invoicing.model import Category as ModelCategory

    categories = [ModelCategory("Meetings", ("Meeting",))]
    assert merge(["Meeting: standup"], categories) == "Meetings: standup."
