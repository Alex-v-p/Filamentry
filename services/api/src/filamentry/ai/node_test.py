"""The connection test (D8, "State of the node"): four steps, at most 30 seconds together.

It asks the owner's node only, through the same provider as everything else, so the address, cloud
and redirect checks are the same. It takes no turn (``turns``). What it sends is made up here:
nothing of the library or the printer.
"""

import struct
import zlib
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as NoResultInTime
from time import monotonic

from sqlalchemy.orm import Session

from filamentry.ai import service
from filamentry.ai.contracts import AiState
from filamentry.ai.models import Health
from filamentry.ai.providers.base import (
    AiError,
    AiProvider,
    ChatRequest,
    HealthReport,
    InvalidReply,
    ModelMissing,
    Picture,
    TimedOut,
)
from filamentry.ai.replies import ConnectionTestReply, ask_model
from filamentry.ai.schemas import ConnectionStep, ConnectionTest, StepOutcome, StepResult
from filamentry.core.clock import utc_now

TOTAL_S = 30.0


def _picture() -> Picture:
    """A plain square of 32 by 32 pixels."""
    size = 32
    row = b"\x00" + b"\xd0\x40\x30" * size

    def chunk(name: bytes, data: bytes) -> bytes:
        checksum = zlib.crc32(name + data)

        return struct.pack(">I", len(data)) + name + data + struct.pack(">I", checksum)

    header = struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0)
    png = (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(row * size))
        + chunk(b"IEND", b"")
    )

    return Picture("image/png", png)


def _ask(provider: AiProvider, timeout_s: float, *pictures: Picture) -> None:
    request = ChatRequest(
        task="connection_test",
        instructions="Set ok to true.",
        data={},
        reply_schema=ConnectionTestReply.model_json_schema(),
        pictures=pictures,
    )
    ask_model(provider, request, ConnectionTestReply, timeout_s=timeout_s)


def _compare(provider: AiProvider, timeout_s: float) -> None:
    vectors = provider.embeddings(["cable", "wire"], timeout_s=timeout_s, checkpoint=lambda: None)

    if len(vectors) != 2:
        raise InvalidReply("The AI server's vectors were not usable.")


def _run_step(
    pool: ThreadPoolExecutor, step: ConnectionStep, ends_at: float, work: Callable[[float], None]
) -> StepResult:
    """Waits from outside: a server that sends its answer drop by drop can't stretch the test."""
    began_at = monotonic()
    time_left_s = ends_at - began_at

    if time_left_s <= 0:
        return StepResult(step=step, outcome=StepOutcome.NOT_RUN, reason=None, took_s=None)

    reason: str | None = None

    try:
        pool.submit(work, time_left_s).result(timeout=time_left_s)
    except NoResultInTime:
        reason = TimedOut.code
    except AiError as error:
        reason = error.code

    return StepResult(
        step=step,
        outcome=StepOutcome.PASSED if reason is None else StepOutcome.FAILED,
        reason=reason,
        took_s=round(monotonic() - began_at),
    )


def _without_result(step: ConnectionStep, outcome: StepOutcome) -> StepResult:
    return StepResult(step=step, outcome=outcome, reason=None, took_s=None)


def ask_node(provider: AiProvider) -> tuple[HealthReport, ConnectionTest]:
    """Holds no transaction of its own."""
    ends_at = monotonic() + TOTAL_S
    # Each step has its own thread: one that hangs doesn't hold up the next.
    pool = ThreadPoolExecutor(max_workers=len(ConnectionStep), thread_name_prefix="ai-test")
    report = HealthReport(AiState.UNREACHABLE, "The AI took too long to answer.", TimedOut.code)

    def ask_address(_: float) -> None:
        nonlocal report
        report = provider.health()

        # A server that answers without the model for text has a right address.
        if report.state is not AiState.READY and report.code != ModelMissing.code:
            error = AiError(report.detail or "The AI server didn't answer.")
            error.code = report.code or AiError.code
            raise error

    def ask_text(timeout_s: float) -> None:
        if report.code == ModelMissing.code:
            raise ModelMissing(report.detail or "The server does not have this model.")

        _ask(provider, timeout_s)

    others: list[tuple[ConnectionStep, str | None, Callable[[float], None]]] = [
        (ConnectionStep.TEXT, provider.model_name(), ask_text),
        (
            ConnectionStep.PICTURES,
            provider.model_name(vision=True),
            lambda timeout_s: _ask(provider, timeout_s, _picture()),
        ),
        (
            ConnectionStep.MEANING,
            provider.embedding_model_name(),
            lambda timeout_s: _compare(provider, timeout_s),
        ),
    ]

    try:
        address = _run_step(pool, ConnectionStep.ADDRESS, ends_at, ask_address)
        steps = [address]

        for step, model, work in others:
            if not model:
                steps.append(_without_result(step, StepOutcome.NOT_SET_UP))
            elif address.outcome is not StepOutcome.PASSED:
                steps.append(_without_result(step, StepOutcome.NOT_RUN))
            else:
                steps.append(_run_step(pool, step, ends_at, work))
    finally:
        pool.shutdown(wait=False, cancel_futures=True)

    return report, ConnectionTest(steps=steps, tested_at=utc_now())


def store(session: Session, report: HealthReport, test: ConnectionTest) -> None:
    """From now on it decides which features can work, until a later test."""
    outcomes = {step.step: step.outcome for step in test.steps}
    text = outcomes[ConnectionStep.TEXT]
    capabilities = None

    if text in (StepOutcome.PASSED, StepOutcome.FAILED):
        capabilities = {"json_reply": text is StepOutcome.PASSED}

    service.store_health(session, report.state, report.detail, capabilities)
    service.store_test(
        session, [step.model_dump(mode="json") for step in test.steps], test.tested_at
    )


def test_connection(session: Session) -> ConnectionTest:
    """Refuses without a node, and while AI is off: then nothing may leave."""
    report, test = ask_node(service.node_to_test(session))
    store(session, report, test)

    return test


def last_test(health: Health | None) -> ConnectionTest | None:
    if health is None or health.test_steps is None or health.tested_at is None:
        return None

    return ConnectionTest(
        steps=[StepResult.model_validate(step) for step in health.test_steps["steps"]],
        tested_at=health.tested_at,
    )
