from rentalmind.runtime.events import EventLog


def test_bounded_event_log_retains_only_the_newest_runs() -> None:
    log = EventLog(max_runs=2)
    for index in range(3):
        run_id = f"run-{index}"
        log.append(
            run_id=run_id,
            session_id="session",
            event_type="RunCreated",
            payload={},
            seq=1,
        )

    assert log.for_run("run-0") == ()
    assert len(log.for_run("run-1")) == 1
    assert len(log.for_run("run-2")) == 1
