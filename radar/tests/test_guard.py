from datetime import datetime
from zoneinfo import ZoneInfo

from radar.guard import should_run

MAD = ZoneInfo("Europe/Madrid")


def at(y, mo, d, h, mi=30):
    return datetime(y, mo, d, h, mi, tzinfo=MAD)


def utc(y, mo, d, h, mi):
    return datetime(y, mo, d, h, mi, tzinfo=ZoneInfo("UTC")).astimezone(MAD)


def test_night_slot_summer_and_winter(tmp_path):
    # Cron 23:17 UTC de domingo a jueves -> 0:17 (invierno) o 1:17 (verano) de lunes a viernes.
    for now, local in ((utc(2026, 12, 6, 23, 17), "2026-12-07 00:17"), (utc(2026, 12, 10, 23, 17), "2026-12-11 00:17"),
                       (utc(2026, 7, 5, 23, 17), "2026-07-06 01:17"), (utc(2026, 7, 9, 23, 17), "2026-07-10 01:17")):
        assert f"{now:%Y-%m-%d %H:%M}" == local
        assert should_run(now, "schedule", tmp_path)[0]


def test_all_markets_closed_before_the_night_slot():
    # Nueva York cierra a las 16:00 (allí). También en las semanas con cambio de hora desfasado.
    ny = ZoneInfo("America/New_York")
    for y, mo, d in ((2026, 1, 15), (2026, 3, 16), (2026, 7, 15), (2026, 10, 28), (2026, 12, 23)):
        close = datetime(y, mo, d, 16, tzinfo=ny).astimezone(MAD)
        assert (close.day, close.hour <= 22) == (d, True)


def test_morning_slots_still_work_as_backup(tmp_path):
    assert should_run(at(2026, 9, 28, 7), "schedule", tmp_path)[0]
    assert should_run(at(2026, 9, 28, 8), "schedule", tmp_path)[0]
    assert should_run(at(2026, 12, 1, 6), "schedule", tmp_path)[0]


def test_skips_weekend_and_existing_report(tmp_path):
    assert not should_run(at(2026, 9, 26, 7), "schedule", tmp_path)[0]  # sábado
    assert not should_run(at(2026, 9, 26, 0, 40), "schedule", tmp_path)[0]  # viernes con retraso hasta el sábado
    assert not should_run(at(2026, 9, 27, 1, 17), "schedule", tmp_path)[0]  # domingo
    (tmp_path / "2026-09-28.json").write_text("{}")
    assert not should_run(at(2026, 9, 28, 8), "schedule", tmp_path)[0]


def test_manual_always_runs(tmp_path):
    assert should_run(at(2026, 9, 26, 3), "workflow_dispatch", tmp_path)[0]


def test_late_github_runs_still_produce_the_report(tmp_path):
    # 29-sep-2026: GitHub lanzó las ejecuciones a las 13:29 y 15:12 de Madrid
    assert should_run(at(2026, 9, 29, 13, 29), "schedule", tmp_path)[0]
    assert should_run(at(2026, 9, 29, 15, 12), "schedule", tmp_path)[0]
    assert should_run(at(2026, 9, 29, 23, 50), "schedule", tmp_path)[0]


def test_backup_slots_do_not_duplicate(tmp_path):
    runs = [should_run(at(2026, 9, 30, h), "schedule", tmp_path)[0] for h in (0, 2, 7, 8, 9, 11, 14)]
    assert all(runs)  # sin informe, cualquiera puede correr
    (tmp_path / "2026-09-30.json").write_text("{}")  # la primera lo crea
    assert not any(should_run(at(2026, 9, 30, h), "schedule", tmp_path)[0] for h in (2, 7, 8, 9, 11, 14))
