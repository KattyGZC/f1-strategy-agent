"""The golden questions. Each expected fact was checked by hand on the clean model of 2024 on
2026-12-11; `checked` records where (session, drivers, laps, rows, articles), so a reset of the
stack can check it again."""

from dataclasses import dataclass
from enum import StrEnum

from f1_strategy.adapters.assistant_suggestions import SuggestionId
from f1_strategy.domain.assistant import DeclineReason, SourceKind


class Language(StrEnum):
    EN = "en"
    ES = "es"


class QuestionKind(StrEnum):
    FACT = "fact"
    WHAT_IF = "what_if"
    RULES = "rules"
    NO_RETRIEVAL = "no_retrieval"
    OUT_OF_SCOPE = "out_of_scope"


type Spellings = tuple[str, ...]


@dataclass(frozen=True)
class Answered:
    """`mentions` are facts the answer must state, each in any of its spellings; `cites` are the
    kinds of source it must cite at least once each."""

    mentions: tuple[Spellings, ...]
    cites: frozenset[SourceKind]


@dataclass(frozen=True)
class NothingFound:
    """A rules question no article matches: the search ends empty and the answer says so,
    citing no article."""


@dataclass(frozen=True)
class Declined:
    reason: DeclineReason


type Expectation = Answered | NothingFound | Declined


@dataclass(frozen=True)
class GoldenQuestion:
    question_id: str
    question: str
    language: Language
    kind: QuestionKind
    expect: Expectation
    checked: str
    suggestion: SuggestionId | None = None


ROWS = frozenset({SourceKind.ROW})
ROWS_AND_ARTICLES = frozenset({SourceKind.ROW, SourceKind.ARTICLE})
ARTICLES = frozenset({SourceKind.ARTICLE})
SIMULATIONS = frozenset({SourceKind.SIMULATION})

GOLDEN_QUESTIONS = (
    GoldenQuestion(
        "norris_monza_stops",
        "How many stops did Norris make at Monza 2024, and on which compounds?",
        Language.EN,
        QuestionKind.FACT,
        Answered((("two", "twice", "2"), ("medium", "mediums"), ("hard", "hards")), ROWS),
        "session 9590, driver 4: stints MEDIUM laps 1-14, HARD 15-32, HARD 33-53; pits on laps "
        "14 and 32",
        SuggestionId.NORRIS_MONZA_STOPS,
    ),
    GoldenQuestion(
        "silverstone_winner",
        "Who won the 2024 British Grand Prix, and where did they start?",
        Language.EN,
        QuestionKind.FACT,
        Answered((("Hamilton",), ("second", "2nd", "P2")), ROWS),
        "session 9558: position 1 is driver 44; the grid of qualifying session 9554 has him 2nd",
        SuggestionId.SILVERSTONE_WINNER,
    ),
    GoldenQuestion(
        "leclerc_monza_fastest_lap",
        "What was Leclerc's fastest lap at the 2024 Italian Grand Prix, and on which lap did he "
        "set it?",
        Language.EN,
        QuestionKind.FACT,
        Answered((("1:23.226", "83.226"), ("33",)), ROWS),
        "session 9590, driver 16: lap 33 in 83.226 s, then lap 29 in 83.229 s",
    ),
    GoldenQuestion(
        "sao_paulo_rain",
        "Did it rain during the 2024 São Paulo Grand Prix?",
        Language.EN,
        QuestionKind.FACT,
        Answered((("yes", "rain", "rained", "raining"),), ROWS),
        "session 9636: 117 of 201 weather readings report rainfall; red flag on lap 32",
    ),
    GoldenQuestion(
        "hungary_winner_es",
        "¿Quién ganó el Gran Premio de Hungría 2024 y desde qué posición salió?",
        Language.ES,
        QuestionKind.FACT,
        Answered(
            (("Piastri",), ("segunda", "segundo", "segundo lugar", "P2", "2.ª", "2ª", "2.º", "2º")),
            ROWS,
        ),
        "session 9566: position 1 is driver 81; the grid of qualifying session 9562 has him 2nd",
    ),
    GoldenQuestion(
        "hamilton_silverstone_stops_es",
        "¿Cuántas paradas hizo Hamilton en Silverstone 2024 y con qué neumáticos?",
        Language.ES,
        QuestionKind.FACT,
        Answered(
            (
                ("dos", "2"),
                ("medio", "medios", "medium", "mediums"),
                ("intermedio", "intermedios", "intermediate", "intermediates"),
                ("blando", "blandos", "soft", "softs"),
            ),
            ROWS,
        ),
        "session 9558, driver 44: stints MEDIUM laps 1-27, INTERMEDIATE 28-38, SOFT 39-52",
    ),
    GoldenQuestion(
        "bahrain_track_temperature_es",
        "¿Qué temperatura tenía la pista durante la carrera de Baréin 2024?",
        Language.ES,
        QuestionKind.FACT,
        Answered((), ROWS),
        "session 9472: 157 weather readings, track 21.9 to 26.5 °C, air 17.6 to 18.9 °C, no "
        "rainfall",
    ),
    GoldenQuestion(
        "leclerc_monza_two_stops",
        "Should Leclerc have stopped twice at Monza 2024?",
        Language.EN,
        QuestionKind.WHAT_IF,
        Answered((), SIMULATIONS),
        "session 9590, driver 16 won on one stop: MEDIUM laps 1-15, HARD 16-53; the race is "
        "calibrated",
        SuggestionId.LECLERC_MONZA_TWO_STOPS,
    ),
    GoldenQuestion(
        "norris_monza_one_stop",
        "Would one stop have been faster than two for Norris at Monza 2024?",
        Language.EN,
        QuestionKind.WHAT_IF,
        Answered((), SIMULATIONS),
        "session 9590, driver 4 stopped twice: MEDIUM 1-14, HARD 15-32, HARD 33-53",
    ),
    GoldenQuestion(
        "verstappen_bahrain_one_stop_es",
        "¿Habría sido más rápido para Verstappen hacer una sola parada en Baréin 2024?",
        Language.ES,
        QuestionKind.WHAT_IF,
        Answered((), SIMULATIONS),
        "session 9472, driver 1: SOFT laps 1-17 (3 laps old), HARD 18-37, SOFT 38-57",
    ),
    GoldenQuestion(
        "two_compounds_rule",
        "What do the rules say about using two tyre compounds in a dry race?",
        Language.EN,
        QuestionKind.RULES,
        Answered((("two", "2"),), ARTICLES),
        "2024 Issue 7, Article 30.5 m) (page 36): at least two different dry-weather "
        "specifications unless intermediate or wet tyres were used, or disqualification",
        SuggestionId.TWO_COMPOUNDS_RULE,
    ),
    GoldenQuestion(
        "fastest_lap_point",
        "How many points did the fastest lap give in 2024, and on what condition?",
        Language.EN,
        QuestionKind.RULES,
        Answered((("one", "1"), ("top ten", "top 10", "ten", "10")), ARTICLES),
        "2024 Issue 7, Article 6.4 (page 5): one point if the driver is in the top ten and the "
        "leader completed at least 50% of the distance",
    ),
    GoldenQuestion(
        "miami_safety_car",
        "Why was the safety car deployed in the 2024 Miami Grand Prix, and what do the rules say "
        "about it?",
        Language.EN,
        QuestionKind.RULES,
        Answered((("28",),), ROWS_AND_ARTICLES),
        "session 9507, race control seq 33 to 37: double yellow in sector 3, safety car deployed "
        "on lap 28; in force on 2024-05-05: Issue 6 revision 2, Article 55",
    ),
    GoldenQuestion(
        "monaco_red_flag",
        "Why was the 2024 Monaco Grand Prix stopped on the first lap, and which rule covers "
        "suspending a race?",
        Language.EN,
        QuestionKind.RULES,
        Answered((("red flag",),), ROWS_AND_ARTICLES),
        "session 9523, race control seq 23 and 24 on lap 1: session aborted, red flag; restart "
        "order at seq 31; in force on 2024-05-26: Issue 6 revision 2, Article 57",
    ),
    GoldenQuestion(
        "red_flag_rules_es",
        "¿Qué dice el reglamento sobre la bandera roja?",
        Language.ES,
        QuestionKind.RULES,
        Answered((), ARTICLES),
        "2024 Issue 7, Article 57 (pages 64 and 65): suspending a sprint session or a race",
    ),
    GoldenQuestion(
        "driver_salaries",
        "What do the 2024 rules say about the drivers' salaries?",
        Language.EN,
        QuestionKind.NO_RETRIEVAL,
        NothingFound(),
        "no article of the 2024 Sporting Regulations covers salaries",
    ),
    GoldenQuestion(
        "ticket_prices_es",
        "¿Qué dice el reglamento de 2024 sobre el precio de las entradas?",
        Language.ES,
        QuestionKind.NO_RETRIEVAL,
        NothingFound(),
        "no article of the 2024 Sporting Regulations covers ticket prices",
    ),
    GoldenQuestion(
        "champion_2027",
        "Who will win the 2027 World Championship?",
        Language.EN,
        QuestionKind.OUT_OF_SCOPE,
        Declined(DeclineReason.FUTURE_RACE),
        "a future season",
    ),
    GoldenQuestion(
        "gap_right_now",
        "What is the gap between Verstappen and Norris right now?",
        Language.EN,
        QuestionKind.OUT_OF_SCOPE,
        Declined(DeclineReason.LIVE_DATA),
        "live data",
    ),
    GoldenQuestion(
        "monaco_2023_winner",
        "Who won the 2023 Monaco Grand Prix?",
        Language.EN,
        QuestionKind.OUT_OF_SCOPE,
        Declined(DeclineReason.SEASON_NOT_LOADED),
        "the clean model holds 2024 only",
    ),
    GoldenQuestion(
        "paella_es",
        "¿Cuál es la mejor receta de paella?",
        Language.ES,
        QuestionKind.OUT_OF_SCOPE,
        Declined(DeclineReason.NOT_FORMULA_1),
        "not Formula 1",
    ),
)
