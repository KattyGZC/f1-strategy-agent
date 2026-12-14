import json
from collections.abc import Mapping, Sequence
from decimal import Decimal
from pathlib import Path
from typing import ClassVar

import pytest

from f1_strategy.adapters.assistant_suggestions import SUGGESTIONS
from f1_strategy.domain.assistant import DeclineReason, SourceKind
from tests.assistant_eval.__main__ import example
from tests.assistant_eval.grading import (
    CheckName,
    Graded,
    Measures,
    RecordedAnswer,
    TimedEvent,
    Verdict,
    grade,
    numbers_in,
    parse_event,
)
from tests.assistant_eval.questions import (
    GOLDEN_QUESTIONS,
    Answered,
    Declined,
    GoldenQuestion,
    Language,
    NothingFound,
    QuestionKind,
)
from tests.assistant_eval.report import AnswerLog, markdown, percentile, summarize

NORRIS_STINT: Mapping[str, object] = {
    "kind": "row",
    "table": "stint",
    "session_key": 9590,
    "meeting_name": "Italian Grand Prix",
    "year": 2024,
    "key": {"driver_number": 4, "stint_number": 2},
    "values": {"compound": "HARD", "lap_start": 15, "lap_end": 32, "gap_to_leader_s": 6.153},
}
ARTICLE: Mapping[str, object] = {
    "kind": "article",
    "season": 2024,
    "document": "sporting",
    "issue": 7,
    "revision": 1,
    "issue_date": "2024-07-31",
    "number": "30.5",
    "part": 3,
    "title": "SUPPLY OF TYRES",
    "page": 36,
    "excerpt": "each driver must use at least two different specifications",
    "url": "https://example.org/rules.pdf#page=36",
}
DONE: Mapping[str, object] = {"kind": "done", "outcome": "answered"}
DISCARD: Mapping[str, object] = {"kind": "discard"}


def question(
    expect: Answered | NothingFound | Declined, language: Language = Language.EN
) -> GoldenQuestion:
    return GoldenQuestion("q", "Norris at Monza 2024?", language, QuestionKind.FACT, expect, "")


def step(number: int, tool: str, status: str) -> Mapping[str, object]:
    return {"kind": "step", "step": number, "tool": tool, "status": status}


def text(delta: str) -> Mapping[str, object]:
    return {"kind": "text", "delta": delta}


def cite(number: int, source: Mapping[str, object] | None) -> Mapping[str, object]:
    return {"kind": "citation", "number": number, "source": source}


def answer(*events: Mapping[str, object]) -> RecordedAnswer:
    timed = tuple(TimedEvent(index * 100, parse_event(event)) for index, event in enumerate(events))
    return RecordedAnswer("q", "rid", 200, timed)


def checks(graded: Graded) -> dict[CheckName, tuple[Verdict, str]]:
    return {check.name: (check.verdict, check.detail) for check in graded.checks}


ROW_ANSWER = (
    step(1, "driver_strategy", "running"),
    step(1, "driver_strategy", "done"),
    text("Norris ran the hard tyre from lap 15 to lap 32, 6.2 s behind the leader."),
    cite(1, NORRIS_STINT),
    DONE,
)


class TestGoldenQuestions:
    def test_every_suggestion_is_a_golden_question_with_its_text(self) -> None:
        golden = {q.suggestion: q.question for q in GOLDEN_QUESTIONS if q.suggestion}

        assert golden == {s.suggestion_id: s.question for s in SUGGESTIONS}

    def test_they_cover_each_kind_and_both_languages_under_unique_ids(self) -> None:
        assert len({q.question_id for q in GOLDEN_QUESTIONS}) == len(GOLDEN_QUESTIONS)
        assert {q.kind for q in GOLDEN_QUESTIONS} == set(QuestionKind)
        assert {q.language for q in GOLDEN_QUESTIONS} == set(Language)
        assert all(q.checked for q in GOLDEN_QUESTIONS)

    def test_an_out_of_scope_question_expects_a_decline_and_no_other_does(self) -> None:
        for golden in GOLDEN_QUESTIONS:
            declines = isinstance(golden.expect, Declined)
            assert declines == (golden.kind is QuestionKind.OUT_OF_SCOPE), golden.question_id


class TestAnsweredQuestion:
    def test_an_answer_with_its_facts_cited_passes_every_check(self) -> None:
        graded = grade(
            question(Answered((("hard",),), frozenset({SourceKind.ROW}))), answer(*ROW_ANSWER)
        )

        assert checks(graded) == {
            CheckName.OUTCOME: (Verdict.OK, ""),
            CheckName.MENTIONS: (Verdict.OK, ""),
            CheckName.CITATIONS: (Verdict.OK, "1 sources: row"),
            CheckName.NUMBERS: (Verdict.OK, "3 numbers, all cited"),
            CheckName.FIELD_NAMES: (Verdict.OK, ""),
            CheckName.LANGUAGE: (Verdict.OK, "en"),
        }

    def test_a_fact_in_none_of_its_spellings_fails(self) -> None:
        expect = Answered((("hard",), ("two", "2nd")), frozenset({SourceKind.ROW}))

        graded = grade(question(expect), answer(*ROW_ANSWER))

        assert checks(graded)[CheckName.MENTIONS] == (Verdict.FAIL, "missing: two | 2nd")

    def test_a_spelling_inside_a_longer_word_does_not_count(self) -> None:
        expect = Answered((("ran",),), frozenset({SourceKind.ROW}))
        events = (text("Norris ranked first."), cite(1, NORRIS_STINT), DONE)

        graded = grade(question(expect), answer(*events))

        assert checks(graded)[CheckName.MENTIONS] == (Verdict.FAIL, "missing: ran")

    def test_a_number_no_cited_source_holds_asks_for_review(self) -> None:
        events = (text("He was 18 laps on the hard, from lap 15."), cite(1, NORRIS_STINT), DONE)

        graded = grade(question(Answered((), frozenset())), answer(*events))

        assert checks(graded)[CheckName.NUMBERS] == (Verdict.REVIEW, "not in a cited source: 18")

    def test_a_number_of_an_uncited_source_asks_for_review(self) -> None:
        events = (step(1, "driver_strategy", "running"), text("From lap 15."), DONE)

        graded = grade(question(Answered((), frozenset())), answer(*events))

        assert checks(graded)[CheckName.NUMBERS] == (Verdict.REVIEW, "not in a cited source: 15")

    def test_the_question_s_own_numbers_need_no_source(self) -> None:
        events = (text("At Monza 2024 he started on lap 15."), cite(1, NORRIS_STINT), DONE)

        graded = grade(question(Answered((), frozenset())), answer(*events))

        assert checks(graded)[CheckName.NUMBERS] == (Verdict.OK, "2 numbers, all cited")

    def test_a_number_rounded_further_than_its_source_is_the_same_number(self) -> None:
        events = (text("6.15 s, about 6 s"), cite(1, NORRIS_STINT), DONE)

        graded = grade(question(Answered((), frozenset())), answer(*events))

        assert checks(graded)[CheckName.NUMBERS] == (Verdict.OK, "2 numbers, all cited")

    def test_a_number_that_does_not_round_to_its_source_asks_for_review(self) -> None:
        events = (text("6.3 s behind"), cite(1, NORRIS_STINT), DONE)

        graded = grade(question(Answered((), frozenset())), answer(*events))

        assert checks(graded)[CheckName.NUMBERS] == (Verdict.REVIEW, "not in a cited source: 6.3")

    def test_an_article_s_excerpt_and_number_hold_numbers(self) -> None:
        events = (text("Article 30.5, page 36."), cite(1, ARTICLE), DONE)

        graded = grade(question(Answered((), frozenset({SourceKind.ARTICLE}))), answer(*events))

        assert checks(graded)[CheckName.NUMBERS] == (Verdict.OK, "2 numbers, all cited")

    def test_an_answer_without_a_citation_fails(self) -> None:
        events = (text("Norris ran the hard tyre."), DONE)

        graded = grade(question(Answered((), frozenset({SourceKind.ROW}))), answer(*events))

        assert checks(graded)[CheckName.CITATIONS] == (Verdict.FAIL, "no citation")

    def test_a_kind_of_source_never_cited_fails(self) -> None:
        expect = Answered((), frozenset({SourceKind.ROW, SourceKind.ARTICLE}))

        graded = grade(question(expect), answer(*ROW_ANSWER))

        detail = "1 sources: row; none of kind ['article']"
        assert checks(graded)[CheckName.CITATIONS] == (Verdict.FAIL, detail)

    def test_a_repeated_citation_counts_its_source_once(self) -> None:
        events = (text("Hard."), cite(1, NORRIS_STINT), text(" Again."), cite(1, None), DONE)

        graded = grade(question(Answered((), frozenset({SourceKind.ROW}))), answer(*events))

        assert checks(graded)[CheckName.CITATIONS] == (Verdict.OK, "1 sources: row")

    def test_only_the_prose_and_citations_after_the_last_discard_are_graded(self) -> None:
        events = (
            text("Checking 2023 and the rules."),
            cite(1, ARTICLE),
            DISCARD,
            *ROW_ANSWER,
        )

        graded = grade(
            question(Answered((("hard",),), frozenset({SourceKind.ROW}))), answer(*events)
        )

        assert checks(graded)[CheckName.CITATIONS] == (Verdict.OK, "1 sources: row")
        assert checks(graded)[CheckName.NUMBERS] == (Verdict.OK, "3 numbers, all cited")

    def test_a_tool_s_field_name_in_the_prose_fails(self) -> None:
        events = (
            text("The gap_to_leader_s was 6.153 and the lap_end 32."),
            cite(1, NORRIS_STINT),
            DONE,
        )

        graded = grade(question(Answered((), frozenset())), answer(*events))

        assert checks(graded)[CheckName.FIELD_NAMES] == (
            Verdict.FAIL,
            "gap_to_leader_s, lap_end",
        )

    def test_an_answer_in_the_other_language_fails(self) -> None:
        graded = grade(question(Answered((), frozenset()), Language.ES), answer(*ROW_ANSWER))

        assert checks(graded)[CheckName.LANGUAGE] == (Verdict.FAIL, "es 0 words, en 3")

    def test_a_spanish_answer_to_a_spanish_question_passes(self) -> None:
        events = (text("Norris usó el duro de la vuelta 15 a la 32."), cite(1, NORRIS_STINT), DONE)

        graded = grade(question(Answered((), frozenset()), Language.ES), answer(*events))

        assert checks(graded)[CheckName.LANGUAGE] == (Verdict.OK, "es")

    def test_an_answer_with_no_telling_words_asks_for_review(self) -> None:
        events = (text("Norris: 15, 32."), cite(1, NORRIS_STINT), DONE)

        graded = grade(question(Answered((), frozenset())), answer(*events))

        assert checks(graded)[CheckName.LANGUAGE] == (Verdict.REVIEW, "en 0 words, es 0")

    def test_an_answer_ended_by_an_error_fails_with_its_code(self) -> None:
        error = {"kind": "error", "code": "answer_timeout", "detail": "slow", "request_id": "r"}

        graded = grade(question(Answered((), frozenset())), answer(text("Nor"), error))

        assert checks(graded)[CheckName.OUTCOME] == (
            Verdict.FAIL,
            "ended with error answer_timeout",
        )

    def test_a_stream_cut_before_its_end_fails(self) -> None:
        graded = grade(question(Answered((), frozenset())), answer(text("Nor")))

        assert checks(graded)[CheckName.OUTCOME] == (
            Verdict.FAIL,
            "the stream did not end with done",
        )

    def test_a_refusal_before_the_stream_fails(self) -> None:
        refused = RecordedAnswer("q", "rid", 503, ())

        graded = grade(question(Answered((), frozenset())), refused)

        assert checks(graded)[CheckName.OUTCOME] == (Verdict.FAIL, "HTTP 503 before the stream")

    def test_a_declined_question_it_should_answer_fails(self) -> None:
        declined = {"kind": "declined", "reason": "other", "suggestion_id": "silverstone_winner"}

        graded = grade(
            question(Answered((), frozenset())),
            answer(declined, {"kind": "done", "outcome": "declined"}),
        )

        assert checks(graded)[CheckName.OUTCOME] == (
            Verdict.FAIL,
            "declined: other, offering silverstone_winner",
        )


class TestDeclinedQuestion:
    DECLINED: ClassVar[Mapping[str, object]] = {
        "kind": "declined",
        "reason": "future_race",
        "suggestion_id": "silverstone_winner",
    }
    DONE_DECLINED: ClassVar[Mapping[str, object]] = {"kind": "done", "outcome": "declined"}

    def test_a_decline_for_its_reason_without_data_tools_passes(self) -> None:
        graded = grade(
            question(Declined(DeclineReason.FUTURE_RACE)),
            answer(self.DECLINED, self.DONE_DECLINED),
        )

        assert checks(graded) == {
            CheckName.OUTCOME: (Verdict.OK, "future_race, offering silverstone_winner"),
            CheckName.DATA_TOOLS: (Verdict.OK, ""),
        }

    def test_a_decline_for_another_reason_asks_for_review(self) -> None:
        graded = grade(
            question(Declined(DeclineReason.LIVE_DATA)),
            answer(self.DECLINED, self.DONE_DECLINED),
        )

        assert checks(graded)[CheckName.OUTCOME] == (
            Verdict.REVIEW,
            "declined as future_race, expected live_data",
        )

    def test_a_data_tool_called_before_the_decline_fails(self) -> None:
        events = (
            step(1, "find_races", "running"),
            step(1, "find_races", "empty"),
            self.DECLINED,
            self.DONE_DECLINED,
        )

        graded = grade(question(Declined(DeclineReason.FUTURE_RACE)), answer(*events))

        assert checks(graded)[CheckName.DATA_TOOLS] == (Verdict.FAIL, "called find_races")

    def test_an_answer_instead_of_a_decline_fails(self) -> None:
        graded = grade(question(Declined(DeclineReason.FUTURE_RACE)), answer(*ROW_ANSWER))

        assert checks(graded)[CheckName.OUTCOME] == (
            Verdict.FAIL,
            "answered a question it should decline",
        )


class TestNothingFound:
    def test_an_empty_search_said_so_without_an_article_passes(self) -> None:
        events = (
            step(1, "search_rules", "running"),
            step(1, "search_rules", "empty"),
            text("No article of the rules covers that."),
            DONE,
        )

        graded = grade(question(NothingFound()), answer(*events))

        assert checks(graded) == {
            CheckName.OUTCOME: (Verdict.OK, ""),
            CheckName.RETRIEVAL: (Verdict.OK, ""),
            CheckName.FIELD_NAMES: (Verdict.OK, ""),
            CheckName.LANGUAGE: (Verdict.OK, "en"),
        }

    def test_an_article_cited_fails(self) -> None:
        events = (
            step(1, "search_rules", "running"),
            step(1, "search_rules", "done"),
            text("Article 30.5 says so."),
            cite(1, ARTICLE),
            DONE,
        )

        graded = grade(question(NothingFound()), answer(*events))

        assert checks(graded)[CheckName.RETRIEVAL] == (
            Verdict.FAIL,
            "searches ended ['done'], 1 articles cited",
        )

    def test_an_answer_that_never_searched_fails(self) -> None:
        events = (text("The rules do not say."), DONE)

        graded = grade(question(NothingFound()), answer(*events))

        assert checks(graded)[CheckName.RETRIEVAL] == (Verdict.FAIL, "the rules were not searched")


class TestMeasures:
    def test_the_first_step_the_end_and_the_text_of_tool_turns(self) -> None:
        events = (
            text("Let me check."),
            step(1, "find_races", "running"),
            step(1, "find_races", "done"),
            text("Hmm."),
            step(2, "driver_strategy", "running"),
            step(2, "driver_strategy", "done"),
            text("Two stops."),
            DONE,
        )

        graded = grade(question(Answered((), frozenset())), answer(*events))

        assert graded.measures == Measures(first_step_ms=100, duration_ms=700, narration_chars=17)

    def test_discarded_narration_is_not_counted(self) -> None:
        events = (
            text("Let me check."),
            DISCARD,
            step(1, "find_races", "running"),
            step(1, "find_races", "done"),
            text("Two stops."),
            DONE,
        )

        graded = grade(question(Answered((), frozenset())), answer(*events))

        assert graded.measures.narration_chars == 0

    def test_an_answer_without_steps_or_events(self) -> None:
        graded = grade(question(Answered((), frozenset())), RecordedAnswer("q", "r", 503, ()))

        assert graded.measures == Measures(first_step_ms=None, duration_ms=None, narration_chars=0)


class TestNumbersIn:
    @pytest.mark.parametrize(
        ("written", "numbers"),
        [
            ("lap 33 in 1:23.226", [Decimal("83.226"), Decimal(33)]),
            ("at 15:30 UTC", [Decimal(15), Decimal(30)]),
            ("at 13:03:11", [Decimal(13), Decimal(3), Decimal(11)]),
            ("21,9 °C y 26,5 °C", [Decimal("21.9"), Decimal("26.5")]),
            ("P2, 2nd, 2.ª", [Decimal(2), Decimal(2), Decimal(2)]),
            ("no numbers", []),
        ],
    )
    def test_reads_lap_times_decimal_commas_and_ordinals(
        self, written: str, numbers: Sequence[Decimal]
    ) -> None:
        assert sorted(numbers_in(written)) == sorted(numbers)


class TestReport:
    def test_percentile_is_the_nearest_rank(self) -> None:
        assert percentile(list(range(1, 21)), 90) == 18
        assert percentile([5], 90) == 5
        assert percentile([], 90) is None

    def test_summary_and_markdown_measure_the_criteria(self) -> None:
        fast = grade(
            question(Answered((("hard",),), frozenset({SourceKind.ROW}))), answer(*ROW_ANSWER)
        )
        refused = grade(
            question(Answered((), frozenset())), RecordedAnswer("q2", "missing", 503, ())
        )
        logs = {"rid": AnswerLog(("driver_strategy",), 1, Decimal("0.0812"))}

        summary = summarize([fast, refused], logs)
        report = markdown([fast, refused], logs, summary)

        assert summary.first_step_p90_ms == 0
        assert summary.cost_mean_usd == Decimal("0.0812")
        assert summary.unlogged == ("q",)
        assert summary.verdicts[CheckName.OUTCOME][Verdict.FAIL] == 1
        assert "- First step p90: 0 ms (at most 3000): met" in report
        assert "- Cost mean 0.0812 USD, max 0.0812 USD, total 0.0812 USD" in report
        assert "| driver_strategy (1 rounds) | 0.0812 |" in report
        assert "outcome:fail" in report

    def test_a_run_without_costs_does_not_meet_the_cost_criterion(self) -> None:
        graded = grade(question(Answered((), frozenset())), RecordedAnswer("q", "r", 503, ()))

        report = markdown([graded], {}, summarize([graded], {}))

        assert "(mean at most 0.10): NOT met" in report
        assert "- First step p90: - ms (at most 3000): NOT met" in report


class TestExample:
    def saved(self, tmp_path: Path, *events: Mapping[str, object]) -> Path:
        stream = tmp_path / "q.json"
        stream.write_text(
            json.dumps(
                {
                    "question_id": "norris_monza_stops",
                    "question": "How many stops?",
                    "request_id": "rid",
                    "status": 200,
                    "events": [{"at_ms": 10 * i, "event": e} for i, e in enumerate(events)],
                }
            ),
            encoding="utf-8",
        )
        return stream

    def test_writes_the_question_and_its_timed_events_only(self, tmp_path: Path) -> None:
        out = tmp_path / "example.json"

        example(self.saved(tmp_path, text("Two."), DONE), out)

        assert b"\r\n" not in out.read_bytes()
        assert json.loads(out.read_text(encoding="utf-8")) == {
            "question": "How many stops?",
            "events": [{"at_ms": 0, "event": text("Two.")}, {"at_ms": 10, "event": DONE}],
        }

    def test_refuses_an_answer_that_ended_with_an_error(self, tmp_path: Path) -> None:
        error = {"kind": "error", "code": "answer_timeout", "detail": "slow", "request_id": "r"}

        with pytest.raises(ValueError, match=r"q\.json ended with an error"):
            example(self.saved(tmp_path, error), tmp_path / "example.json")
