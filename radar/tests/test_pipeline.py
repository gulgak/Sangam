import json

import pandas as pd
import pytest

from radar import radar
from radar import scoring as sc

REQUIRED = {
    "ticker": str, "name": str, "market": str, "market_name": str, "sector": str,
    "price": float, "last_date": str, "score": float, "tech_score": float, "label": str,
    "summary": str, "signals_pos": list, "signals_neg": list, "rank": int, "loss_making": bool,
}
NULLABLE_NUM = ["fund_score", "ret_1m", "ret_3m", "ret_6m", "ret_12m", "rsi", "adx", "rvol",
                "dist_52w_high", "rs_3m", "rs_6m", "pe_trailing", "pe_forward", "peg",
                "pe_sector_median", "eps_growth", "pe_expansion", "backing", "roe",
                "debt_to_equity", "revenue_growth", "target_upside"]


def run(tmp_path, cutoff="2026-09-28"):
    code = radar.main(["--source", "fixture", "--out", str(tmp_path), "--cutoff", cutoff])
    assert code == 0
    return json.loads((tmp_path / "latest.json").read_text())


def test_end_to_end_fixture(tmp_path):
    rep = run(tmp_path)
    assert rep["universe_size"] == 31 and "BAD1" in rep["failed"]
    assert rep["coverage"] >= 0.9
    assert rep["data_date"] <= rep["cutoff"]
    rk = rep["ranking"]
    assert len(rk) == rep["in_uptrend"] > 0
    assert [x["rank"] for x in rk] == list(range(1, len(rk) + 1))
    assert all(a["score"] >= b["score"] for a, b in zip(rk, rk[1:]))
    for x in rk:
        for k, typ in REQUIRED.items():
            assert isinstance(x[k], typ), (x["ticker"], k)
        for k in NULLABLE_NUM:
            assert x[k] is None or isinstance(x[k], (int, float)), (x["ticker"], k)
        assert 0 <= x["score"] <= 100
        assert x["label"] in (sc.LABEL_SUSTAINABLE, sc.LABEL_UNBACKED, sc.LABEL_OVERBOUGHT, sc.LABEL_WATCH)
    by = {x["ticker"]: x for x in rk}
    assert "BEAR" not in by
    # Misma serie de precios, distintos fundamentales:
    assert by["SOST"]["label"] == sc.LABEL_SUSTAINABLE
    assert by["PERX"]["label"] == sc.LABEL_UNBACKED
    assert by["SOST"]["score"] > by["NOFD"]["score"] > by["PERX"]["score"]
    assert by["LOSS"]["loss_making"] and by["LOSS"]["pe_trailing"] is None
    assert by["NOFD"]["fund_score"] is None


def test_history_written_and_deduplicated(tmp_path):
    run(tmp_path, "2026-09-28")
    run(tmp_path, "2026-09-29")
    run(tmp_path, "2026-09-29")
    idx = json.loads((tmp_path / "history" / "index.json").read_text())
    assert idx == ["2026-09-29", "2026-09-28"]
    day = json.loads((tmp_path / "history" / "2026-09-29.json").read_text())
    assert len(day["ranking"]) <= 30 and "failed" not in day


def test_todays_partial_bar_is_dropped(tmp_path):
    # La serie sintética tiene una barra el lunes 28 (día de corte): debe descartarse
    # y la última sesión analizada ha de ser el viernes 25.
    rep = run(tmp_path, "2026-09-28")
    assert rep["data_date"] == "2026-09-25"


def test_spark_is_one_point_per_week():
    # 60 semanas de lunes a viernes; el cierre vale el número de semana -> los puntos son 8…60.
    days = pd.bdate_range("2025-08-04", periods=300)
    close = pd.Series([i // 5 + 1 for i in range(300)], index=days, dtype=float)
    assert close.index[-1] == pd.Timestamp("2026-09-25")
    assert radar.spark(close) == [round(1000 * w / 60) for w in range(8, 61)]
    # Un festivo usa el cierre anterior y una acción con menos de un año da menos puntos.
    assert radar.spark(close.drop(pd.Timestamp("2026-09-18"))) == radar.spark(close)
    assert radar.spark(close.iloc[-11:]) == [round(1000 * w / 60) for w in (58, 59, 60)]


def test_spark_only_in_the_latest_report(tmp_path):
    rep = run(tmp_path)
    for x in rep["ranking"]:
        assert len(x["spark"]) == 53 and x["spark"][-1] == 1000 and all(isinstance(v, int) for v in x["spark"])
    by = {x["ticker"]: x for x in rep["ranking"]}
    # Hace 52 semanas y 252 sesiones son casi el mismo día: la gráfica cuadra con la rentabilidad.
    assert 1000 / by["SOST"]["spark"][0] - 1 == pytest.approx(by["SOST"]["ret_12m"], abs=0.08)
    day = json.loads((tmp_path / "history" / "2026-09-28.json").read_text())
    assert day["ranking"] and all("spark" not in x for x in day["ranking"])


def test_prices_of_every_analysed_ticker(tmp_path):
    rep = run(tmp_path)
    data = json.loads((tmp_path / "precios.json").read_text())
    assert data["cutoff"] == "2026-09-28" and list(data["precios"]) == ["2026-09-25"]  # nunca la sesión abierta
    prices = data["precios"]["2026-09-25"]
    assert len(prices) == rep["analysed"] and "BEAR" in prices and "BAD1" not in prices
    assert not any(t.startswith("^") for t in prices)
    for x in rep["ranking"]:
        assert prices[x["ticker"]] == pytest.approx(x["price"], abs=0.006)


def test_exchange_rates_use_closed_days_and_never_break_the_report():
    def serie(values, end):
        return pd.DataFrame({"Close": values}, index=pd.bdate_range(end=end, periods=len(values)))

    class Source:
        def prices(self, tickers):
            assert "EURUSD=X" in tickers and "EURGBP=X" in tickers
            return {"EURUSD=X": serie([1.10, 1.17349217, 9.99], "2026-09-28"),  # la barra de hoy no cuenta
                    "EURGBP=X": serie([0.87], "2026-09-10")}                    # dato viejo: fuera

    class Broken:
        def prices(self, tickers):
            raise RuntimeError("Yahoo no responde")

    assert radar.exchange_rates(Source(), "2026-09-28") == {"USD": 1.17349}
    assert radar.exchange_rates(Broken(), "2026-09-28") == {}


def test_names_and_currencies_accumulate(tmp_path):
    rep = run(tmp_path)
    path = tmp_path / "precios.json"
    data = json.loads(path.read_text())
    assert data["acciones"]["SOST"] == ["Sostenible SA", "USD"]
    assert len(data["acciones"]) == len(rep["ranking"]) and "BEAR" not in data["acciones"]  # nunca ha salido
    data["acciones"]["VIEJA.L"] = ["Vieja plc", "GBp"]                                      # salió otro día
    path.write_text(json.dumps(data))
    run(tmp_path, "2026-09-29")
    assert json.loads(path.read_text())["acciones"]["VIEJA.L"] == ["Vieja plc", "GBp"]
    # sin el archivo (primera vez) se recuperan del histórico
    path.unlink()
    old = json.loads((tmp_path / "history" / "2026-09-28.json").read_text())
    old["ranking"][0].update(ticker="ANTIGUA.PA", name="Antigua SA", currency="EUR")
    (tmp_path / "history" / "2026-09-28.json").write_text(json.dumps(old))
    run(tmp_path, "2026-09-30")
    assert json.loads(path.read_text())["acciones"]["ANTIGUA.PA"] == ["Antigua SA", "EUR"]


def test_report_survives_a_failure_saving_prices(tmp_path, monkeypatch):
    def broken(*a, **k):
        raise RuntimeError("disco lleno")

    monkeypatch.setattr(radar, "write_prices", broken)
    assert run(tmp_path)["ranking"] and not (tmp_path / "precios.json").exists()
