"""`make assistant-eval`: asks the golden questions through the local stack's edge, one at a
time, then grades them. It spends credits: run it only when the author asks.

    ask      asks every question (or `--only` some), saves each stream, reads the answers' log
             lines, and writes the report
    grade    grades a saved run again, for free
    example  writes one saved answer as the Assistant tab's recorded example
"""

import argparse
import asyncio
import json
import shlex
import time
from collections.abc import AsyncIterator, Mapping, Sequence
from datetime import UTC, datetime
from decimal import Decimal
from http import HTTPStatus
from pathlib import Path

from f1_strategy.adapters.http.assistant import AnswerEventBody, ErrorEventBody
from f1_strategy.adapters.http_client import HttpClient, http_client
from tests.assistant_eval.grading import RecordedAnswer, TimedEvent, grade, parse_event
from tests.assistant_eval.questions import GOLDEN_QUESTIONS, GoldenQuestion
from tests.assistant_eval.report import AnswerLog, markdown, summarize

# The edge's `answers` zone takes 6 questions a minute per address (frontend/nginx.conf).
SECONDS_BETWEEN_QUESTIONS = 10.0
# Above ASSISTANT_ANSWER_TIMEOUT_S, so the answer's own limit ends it first.
REQUEST_TIMEOUT_S = 90.0
REQUEST_ID_HEADER = "x-request-id"
LOGS_FILE = "answers.jsonl"
REPORT_FILE = "report.md"
ANSWER_LOG_EVENT = "answer"
MS_PER_S = 1000


async def ask(base_url: str, logs_command: str, out: Path, only: Sequence[str]) -> None:
    questions = [q for q in GOLDEN_QUESTIONS if not only or q.question_id in only]
    async with http_client(REQUEST_TIMEOUT_S, None, base_url) as client:
        for index, question in enumerate(questions):
            if index:
                await asyncio.sleep(SECONDS_BETWEEN_QUESTIONS)
            answer = await _ask_one(client, question)
            _save(out / f"{question.question_id}.json", question, answer)
            print(f"{question.question_id}: HTTP {answer.status}, {len(answer.events)} events")  # noqa: T201 - progress for the author
            if answer.status == HTTPStatus.SERVICE_UNAVAILABLE:
                print("the assistant is paused or disabled: the run stops here")  # noqa: T201 - progress for the author
                break
    request_ids = {_load(path).request_id for path in _streams(out)}
    lines = await _answer_log_lines(logs_command, request_ids)
    _write(out / LOGS_FILE, "".join(f"{line}\n" for line in lines))
    _grade(out)


async def _ask_one(client: HttpClient, question: GoldenQuestion) -> RecordedAnswer:
    events: list[TimedEvent] = []
    started_s = time.perf_counter()
    body = {"question": question.question}
    async with client.stream("POST", "/api/answers", json=body) as response:
        if response.status_code == HTTPStatus.OK:
            async for data in _sse_data(response.aiter_lines()):
                at_ms = round((time.perf_counter() - started_s) * MS_PER_S)
                events.append(TimedEvent(at_ms, parse_event(json.loads(data))))
        else:
            await response.aread()
        return RecordedAnswer(
            question.question_id,
            response.headers.get(REQUEST_ID_HEADER, ""),
            response.status_code,
            tuple(events),
        )


async def _sse_data(lines: AsyncIterator[str]) -> AsyncIterator[str]:
    """Each event's `data`, one line of JSON: the route sends `model_dump_json`."""
    async for line in lines:
        if line.startswith("data:"):
            yield line.removeprefix("data:").strip()


async def _answer_log_lines(logs_command: str, request_ids: set[str]) -> list[str]:
    process = await asyncio.create_subprocess_exec(
        *shlex.split(logs_command),
        stdout=asyncio.subprocess.PIPE,
    )
    stdout, _ = await process.communicate()
    if process.returncode:
        raise RuntimeError(f"the logs command exited {process.returncode}")
    kept = []
    for line in stdout.decode().splitlines():
        record = _json_object(line)
        if record.get("event") == ANSWER_LOG_EVENT and record.get("request_id") in request_ids:
            kept.append(line)
    return kept


def _json_object(line: str) -> Mapping[str, object]:
    try:
        record = json.loads(line)
    except json.JSONDecodeError:
        return {}
    return record if isinstance(record, dict) else {}


def _grade(run: Path) -> None:
    by_id = {q.question_id: q for q in GOLDEN_QUESTIONS}
    graded = [grade(by_id[answer.question_id], answer) for answer in map(_load, _streams(run))]
    logs = _logs(run / LOGS_FILE)
    summary = summarize(graded, logs)
    report = markdown(graded, logs, summary)
    _write(run / REPORT_FILE, report)
    print(report)  # noqa: T201 - the report is the command's output


def _logs(path: Path) -> dict[str, AnswerLog]:
    logs = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        record = json.loads(line)
        logs[record["request_id"]] = AnswerLog(
            tools=tuple(record["tools"]),
            rounds=record["rounds"],
            cost_usd=Decimal(str(record["cost_usd"])),
        )
    return logs


def _streams(run: Path) -> list[Path]:
    order = {q.question_id: index for index, q in enumerate(GOLDEN_QUESTIONS)}
    paths = [path for path in run.glob("*.json") if path.stem in order]
    return sorted(paths, key=lambda path: order[path.stem])


def _save(path: Path, question: GoldenQuestion, answer: RecordedAnswer) -> None:
    saved = {
        "question_id": question.question_id,
        "question": question.question,
        "request_id": answer.request_id,
        "status": answer.status,
        "events": [_timed(event) for event in answer.events],
    }
    _write(path, json.dumps(saved, indent=2, ensure_ascii=False) + "\n")


def _timed(timed: TimedEvent) -> dict[str, object]:
    return {"at_ms": timed.at_ms, "event": _event_json(timed.event)}


def _event_json(event: AnswerEventBody) -> object:
    return json.loads(event.model_dump_json())


def _load(path: Path) -> RecordedAnswer:
    saved = json.loads(path.read_text(encoding="utf-8"))
    return RecordedAnswer(
        saved["question_id"],
        saved["request_id"],
        saved["status"],
        tuple(TimedEvent(e["at_ms"], parse_event(e["event"])) for e in saved["events"]),
    )


def example(stream: Path, out: Path) -> None:
    """The Assistant tab replays it while paused (phase 6, T14), so only an answer that did not
    end in an error is recorded."""
    answer = _load(stream)
    if any(isinstance(timed.event, ErrorEventBody) for timed in answer.events):
        raise ValueError(f"{stream.name} ended with an error; record an answered question")
    saved = json.loads(stream.read_text(encoding="utf-8"))
    recording = {"question": saved["question"], "events": saved["events"]}
    _write(out, json.dumps(recording, indent=2, ensure_ascii=False) + "\n")


def _write(path: Path, text: str) -> None:
    """LF on every system, as the repository keeps its files (`.gitattributes`); `write_text`
    would write CRLF on Windows."""
    path.write_bytes(text.encode())


def main() -> None:
    parser = argparse.ArgumentParser(prog="assistant-eval")
    commands = parser.add_subparsers(dest="command", required=True)
    asking = commands.add_parser("ask")
    asking.add_argument("--base-url", required=True)
    asking.add_argument("--logs-command", required=True)
    asking.add_argument("--out", type=Path, required=True)
    asking.add_argument("--only", nargs="*", default=())
    grading = commands.add_parser("grade")
    grading.add_argument("run", type=Path)
    writing = commands.add_parser("example")
    writing.add_argument("stream", type=Path)
    writing.add_argument("out", type=Path)
    args = parser.parse_args()
    match args.command:
        case "ask":
            run = args.out / datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
            run.mkdir(parents=True)
            asyncio.run(ask(args.base_url, args.logs_command, run, args.only))
        case "grade":
            _grade(args.run)
        case _:
            example(args.stream, args.out)


if __name__ == "__main__":
    main()
