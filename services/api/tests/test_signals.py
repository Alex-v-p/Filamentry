from datetime import UTC, datetime, timedelta

from filamentry.core.signals import Reading, SignalState

NOW = datetime(2026, 1, 15, 17, tzinfo=UTC)


def test_an_old_reading_turns_stale_and_keeps_its_value() -> None:
    reading = Reading[int](state=SignalState.FRESH, value=47, observed_at=NOW)

    assert reading.aged(NOW + timedelta(seconds=30), fresh_for_s=30).state is SignalState.FRESH

    old = reading.aged(NOW + timedelta(seconds=31), fresh_for_s=30)

    assert old.state is SignalState.STALE
    assert old.value == 47


def test_a_missing_capability_never_becomes_stale() -> None:
    reading = Reading[int](state=SignalState.UNSUPPORTED)

    assert reading.aged(NOW, fresh_for_s=0).state is SignalState.UNSUPPORTED


def test_a_reading_without_a_time_or_from_the_future_is_not_fresh() -> None:
    timeless = Reading[int](state=SignalState.FRESH, value=47)
    future = Reading[int](
        state=SignalState.FRESH, value=47, observed_at=NOW + timedelta(minutes=10)
    )

    assert timeless.aged(NOW, fresh_for_s=30).state is SignalState.UNKNOWN
    assert future.aged(NOW, fresh_for_s=30).state is SignalState.STALE
