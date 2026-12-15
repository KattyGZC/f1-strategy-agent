import argparse
import asyncio
import sys
from collections.abc import Awaitable, Callable, Coroutine, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path

from f1_strategy.adapters.clean_store import (
    PostgresCalibrationStore,
    PostgresCleanStore,
    connection_pool,
)
from f1_strategy.adapters.embeddings import VoyageEmbedder, VoyageError
from f1_strategy.adapters.fia import FiaClient, FiaError
from f1_strategy.adapters.http_client import HttpClient, HttpTransport, http_client
from f1_strategy.adapters.openf1 import OpenF1Client, OpenF1Error
from f1_strategy.adapters.pdf_text import PdfTextError, StoredEditionPages
from f1_strategy.adapters.rate_limit import (
    MINUTE_S,
    RateLimit,
    SlidingWindowRateLimiter,
    per_minute,
)
from f1_strategy.adapters.raw_store import (
    MongoClient,
    MongoRawStore,
    MongoRuleEditionStore,
    mongo_client,
)
from f1_strategy.adapters.rule_store import PostgresRuleIndex
from f1_strategy.adapters.rules_manifest import (
    RULES_MANIFEST,
    RulesManifestError,
    load_rules_manifest,
)
from f1_strategy.adapters.settings import Settings
from f1_strategy.application.calibration import (
    CalibrateSeason,
    CalibrationOutcome,
    CalibrationReport,
    SeasonNotTransformedError,
)
from f1_strategy.application.embedding import (
    EditionNotIngestedError,
    EmbeddingModel,
    EmbeddingPolicy,
    EmbeddingReport,
    EmbeddingShapeError,
    EmbedRules,
)
from f1_strategy.application.ingestion import (
    IngestionReport,
    IngestLatestGrandPrixTelemetry,
    IngestSeason,
    IngestSessionTelemetry,
    RawSource,
    RawStore,
    SessionNotFoundError,
    SessionNotSettledError,
)
from f1_strategy.application.rules_ingestion import (
    EditionHashMismatchError,
    IngestRules,
    NoEditionsError,
    RulesIngestionReport,
)
from f1_strategy.application.transform import (
    Outcome,
    SeasonNotIngestedError,
    TransformPolicy,
    TransformReport,
    TransformSeason,
)
from f1_strategy.domain.clean import CleanDataError
from f1_strategy.domain.openf1 import OpenF1PayloadError, SessionType
from f1_strategy.domain.retry import RetryPolicy
from f1_strategy.domain.rules import CHUNKER_VERSION, RulesFormatError


class MissingSecretError(LookupError):
    pass


SECOND_S = 1.0
DEFAULT_SESSION_TYPES = (SessionType.RACE, SessionType.QUALIFYING)
EXPECTED_FAILURES = (
    OpenF1Error,
    OpenF1PayloadError,
    SessionNotFoundError,
    SessionNotSettledError,
    SeasonNotIngestedError,
    SeasonNotTransformedError,
    CleanDataError,
    FiaError,
    RulesManifestError,
    NoEditionsError,
    EditionHashMismatchError,
    MissingSecretError,
    VoyageError,
    EditionNotIngestedError,
    EmbeddingShapeError,
    RulesFormatError,
    PdfTextError,
)

type Clock = Callable[[], datetime]
type Command = Callable[
    [argparse.Namespace, Settings, HttpTransport | None, Clock],
    Coroutine[object, object, int],
]
type Ingest = Callable[
    [argparse.Namespace, RawSource, RawStore, Settings, datetime], Awaitable[IngestionReport]
]


def _utc_now() -> datetime:
    return datetime.now(UTC)


def main(
    argv: Sequence[str] | None = None,
    transport: HttpTransport | None = None,
    clock: Clock = _utc_now,
) -> int:
    args = _parser().parse_args(argv)
    command: Command = args.command
    try:
        # The async PostgreSQL driver cannot run on the proactor loop that Windows uses by
        # default; the selector loop is the default elsewhere, so every platform runs the same.
        return asyncio.run(
            command(args, Settings(), transport, clock), loop_factory=asyncio.SelectorEventLoop
        )
    except EXPECTED_FAILURES as error:
        print(f"{args.failure} failed: {error}", file=sys.stderr)
        return 1


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="f1-strategy",
        description="Ingest raw OpenF1 data, load it into the clean model and calibrate the races",
    )
    commands = parser.add_subparsers(required=True)
    season = commands.add_parser("season", help="ingest every settled session of a season")
    _season_arguments(season)
    season.set_defaults(command=_ingest, ingest=_ingest_season, failure="ingestion")
    telemetry = commands.add_parser(
        "telemetry",
        help="car_data and location of one session; other sessions' telemetry is deleted",
    )
    telemetry.add_argument("--session-key", type=int, help="default: the latest settled Grand Prix")
    telemetry.set_defaults(command=_ingest, ingest=_ingest_telemetry, failure="ingestion")
    transform = commands.add_parser(
        "transform", help="load the ingested sessions of a season into the clean model"
    )
    _season_arguments(transform)
    transform.set_defaults(command=_transform, failure="transform")
    calibrate = commands.add_parser(
        "calibrate", help="calibrate the lap-time model of each race of a transformed season"
    )
    calibrate.add_argument("--year", type=int, required=True)
    calibrate.set_defaults(command=_calibrate, failure="calibration")
    rules = commands.add_parser(
        "rules", help="download the editions of a season's regulations listed in the manifest"
    )
    rules.add_argument("--year", type=int, required=True)
    rules.add_argument(
        "--manifest", type=Path, default=RULES_MANIFEST, help="default: the committed manifest"
    )
    rules.set_defaults(command=_ingest_rules, failure="rules ingestion")
    embed = commands.add_parser(
        "embed", help="split and embed the stored editions of a season's regulations"
    )
    embed.add_argument("--year", type=int, required=True)
    embed.add_argument(
        "--manifest", type=Path, default=RULES_MANIFEST, help="default: the committed manifest"
    )
    embed.set_defaults(command=_embed, failure="embedding")
    return parser


def _season_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--year", type=int, required=True)
    parser.add_argument(
        "--session-type",
        type=SessionType,
        action="append",
        choices=list(SessionType),
        dest="session_types",
        help=f"repeatable; default: {', '.join(DEFAULT_SESSION_TYPES)}",
    )


async def _ingest(
    args: argparse.Namespace,
    settings: Settings,
    transport: HttpTransport | None,
    clock: Clock,
) -> int:
    async with (
        _mongo(settings) as mongo,
        http_client(settings.openf1_timeout_s, transport, str(settings.openf1_base_url)) as http,
    ):
        source = _source(http, settings, clock)
        store = MongoRawStore(mongo, settings.mongo_database)
        await store.ensure_indexes()
        ingest: Ingest = args.ingest
        report = await ingest(args, source, store, settings, clock())
    print(_summary(report))
    return 0


async def _transform(
    args: argparse.Namespace,
    settings: Settings,
    _transport: HttpTransport | None,
    clock: Clock,
) -> int:
    pool = connection_pool(
        settings.postgres_uri.get_secret_value(),
        # One connection per worker, and one for the run table writes outside a claim.
        max_size=settings.transform_max_concurrency + 1,
        connect_timeout_s=settings.postgres_connect_timeout_s,
    )
    async with _mongo(settings) as mongo, pool:
        transform = TransformSeason(
            MongoRawStore(mongo, settings.mongo_database),
            PostgresCleanStore(pool),
            TransformPolicy(
                settings.transform_max_concurrency,
                RetryPolicy(settings.transform_max_attempts, settings.transform_backoff_base_s),
                timedelta(hours=settings.session_settle_h),
            ),
        )
        session_types = args.session_types or DEFAULT_SESSION_TYPES
        report = await transform(args.year, frozenset(session_types), clock())
    print(_transform_summary(report))
    for session in report.outcomes:
        for dropped in session.dropped:
            print(
                f"session {session.session_key} dropped {dropped.rows} "
                f"row{'s' if dropped.rows > 1 else ''} of {dropped.endpoint} for driver "
                f"{dropped.driver_number}, who is not in the session's drivers"
            )
    for failure in report.failures:
        print(f"session {failure.session_key} failed: {failure.error}", file=sys.stderr)
    return 1 if report.failures else 0


async def _calibrate(
    args: argparse.Namespace,
    settings: Settings,
    _transport: HttpTransport | None,
    clock: Clock,
) -> int:
    pool = connection_pool(
        settings.postgres_uri.get_secret_value(),
        max_size=1,
        connect_timeout_s=settings.postgres_connect_timeout_s,
    )
    async with pool:
        report = await CalibrateSeason(PostgresCalibrationStore(pool))(args.year, clock())
    print(_calibration_summary(report))
    for failure in report.failures:
        print(f"race {failure.session_key} failed: {failure.error}", file=sys.stderr)
    return 1 if report.failures else 0


async def _ingest_rules(
    args: argparse.Namespace,
    settings: Settings,
    transport: HttpTransport | None,
    clock: Clock,
) -> int:
    manifest = await asyncio.to_thread(load_rules_manifest, args.manifest)
    async with _mongo(settings) as mongo, http_client(settings.fia_timeout_s, transport) as http:
        source = FiaClient(
            http, RetryPolicy(settings.fia_max_attempts, settings.fia_backoff_base_s)
        )
        store = MongoRuleEditionStore(mongo, settings.mongo_database)
        report = await IngestRules(source, store, manifest)(args.year, clock())
    print(_rules_summary(args.year, report))
    return 0


async def _embed(
    args: argparse.Namespace,
    settings: Settings,
    transport: HttpTransport | None,
    _clock: Clock,
) -> int:
    key = settings.voyage_api_key.get_secret_value()
    if not key:
        raise MissingSecretError("VOYAGE_API_KEY is required to embed the regulations")
    manifest = await asyncio.to_thread(load_rules_manifest, args.manifest)
    model = EmbeddingModel(settings.embedding_model, settings.embedding_dimension)
    pool = connection_pool(
        settings.postgres_uri.get_secret_value(),
        max_size=1,
        connect_timeout_s=settings.postgres_connect_timeout_s,
    )
    voyage = http_client(
        settings.voyage_timeout_s,
        transport,
        str(settings.voyage_base_url),
        headers={"Authorization": f"Bearer {key}"},
    )
    async with _mongo(settings) as mongo, pool, voyage as http:
        embed = EmbedRules(
            StoredEditionPages(MongoRuleEditionStore(mongo, settings.mongo_database)),
            PostgresRuleIndex(pool),
            _embedder(http, settings, model),
            manifest,
            EmbeddingPolicy(model, CHUNKER_VERSION, settings.embedding_batch_size),
        )
        report = await embed(args.year)
    print(_embedding_summary(args.year, report))
    return 0


def _embedder(http: HttpClient, settings: Settings, model: EmbeddingModel) -> VoyageEmbedder:
    limiter = per_minute(settings.voyage_requests_per_minute)
    retry = RetryPolicy(settings.voyage_max_attempts, settings.voyage_backoff_base_s)
    return VoyageEmbedder(http, limiter, retry, model)


def _mongo(settings: Settings) -> MongoClient:
    return mongo_client(settings.mongo_uri.get_secret_value())


async def _ingest_season(
    args: argparse.Namespace,
    source: RawSource,
    store: RawStore,
    settings: Settings,
    now: datetime,
) -> IngestionReport:
    ingest_season = IngestSeason(
        source,
        store,
        settings.openf1_max_concurrency,
        timedelta(hours=settings.session_settle_h),
    )
    session_types = args.session_types or DEFAULT_SESSION_TYPES
    return await ingest_season(args.year, frozenset(session_types), now)


async def _ingest_telemetry(
    args: argparse.Namespace,
    source: RawSource,
    store: RawStore,
    settings: Settings,
    now: datetime,
) -> IngestionReport:
    adapters = (
        source,
        store,
        settings.openf1_max_concurrency,
        timedelta(hours=settings.session_settle_h),
        timedelta(minutes=settings.telemetry_window_min),
    )
    if args.session_key is None:
        return await IngestLatestGrandPrixTelemetry(*adapters)(now)
    return await IngestSessionTelemetry(*adapters)(args.session_key, now)


def _source(http: HttpClient, settings: Settings, clock: Clock) -> OpenF1Client:
    limiter = SlidingWindowRateLimiter(
        [
            RateLimit(settings.openf1_requests_per_second, SECOND_S),
            RateLimit(settings.openf1_requests_per_minute, MINUTE_S),
        ]
    )
    return OpenF1Client(
        http,
        limiter,
        RetryPolicy(settings.openf1_max_attempts, settings.openf1_backoff_base_s),
        clock=clock,
    )


def _transform_summary(report: TransformReport) -> str:
    counts = ", ".join(f"{report.count(outcome)} {outcome}" for outcome in Outcome)
    return f"transformed {len(report.outcomes)} sessions: {counts}"


def _calibration_summary(report: CalibrationReport) -> str:
    counts = ", ".join(f"{report.count(outcome)} {outcome}" for outcome in CalibrationOutcome)
    return f"calibrated {len(report.outcomes)} races: {counts}"


def _rules_summary(year: int, report: RulesIngestionReport) -> str:
    return (
        f"ingested {report.editions} editions of the {year} regulations: "
        f"{report.fetched} fetched, {report.already_stored} already stored"
    )


def _embedding_summary(year: int, report: EmbeddingReport) -> str:
    return (
        f"embedded {len(report.editions)} editions of the {year} regulations: "
        f"{report.split} split, {report.embedded} chunks embedded"
    )


def _summary(report: IngestionReport) -> str:
    return (
        f"ingested {report.sessions} sessions: {report.requests} requests, "
        f"{report.fetched} fetched, {report.already_stored} already stored, "
        f"{report.deleted} deleted"
    )


if __name__ == "__main__":
    sys.exit(main())
