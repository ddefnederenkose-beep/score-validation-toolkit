from datetime import date

import numpy as np
import pandas as pd
import pytest

from score_validation.data.bars import DailyBar, PriceFetchError, QuoteMeta
from score_validation.data.fx import MAX_FX_GAP_DAYS, fx_ticker, major_currency, to_usd
from score_validation.data.retry import with_retries
from score_validation.data.store import load_meta, load_usd_closes, write_bars, write_meta


def test_minor_units_and_fx_tickers():
    assert major_currency("GBp") == ("GBP", 100.0)
    assert major_currency("ZAc") == ("ZAR", 100.0)
    assert major_currency("eur") == ("EUR", 1.0)
    assert fx_ticker("GBp") == "GBPUSD=X"
    assert fx_ticker("USD") is None


def test_to_usd_uses_latest_rate_on_or_before_and_refuses_old_rates():
    days = pd.to_datetime(["2026-10-12", "2026-10-13", "2026-10-14", "2026-10-30"])
    local = pd.Series([2500.0, 2600.0, 2700.0, 2800.0], index=days)
    rates = pd.Series([1.30, 1.20], index=pd.to_datetime(["2026-10-12", "2026-10-14"]))
    usd = to_usd(local, "GBp", rates)
    assert usd.iloc[0] == pytest.approx(25 * 1.30)
    assert usd.iloc[1] == pytest.approx(26 * 1.30)  # no rate on the 13th: uses the 12th
    assert usd.iloc[2] == pytest.approx(27 * 1.20)
    assert (days[3] - days[2]).days > MAX_FX_GAP_DAYS
    assert np.isnan(usd.iloc[3])  # 16-day-old rate is not reused


def test_to_usd_without_rates_raises_for_foreign_currency():
    local = pd.Series([1.0], index=pd.to_datetime(["2026-10-12"]))
    assert to_usd(local, "USD", None).iloc[0] == 1.0
    with pytest.raises(ValueError, match="EURUSD"):
        to_usd(local, "EUR", None)


def test_store_roundtrip_and_usd_conversion(tmp_path):
    bars = (DailyBar(date(2026, 10, 12), 100.0), DailyBar(date(2026, 10, 13), 110.0))
    write_bars("ENI.MI", bars, tmp_path)
    write_bars("EURUSD=X", (DailyBar(date(2026, 10, 12), 1.15),), tmp_path)
    write_bars("AAPL", bars, tmp_path)
    write_meta({"ENI.MI": QuoteMeta("EUR", "EQUITY", "Europe/Rome")}, tmp_path)
    write_meta({"AAPL": QuoteMeta("USD", "EQUITY", "America/New_York")}, tmp_path)  # merges
    assert set(load_meta(tmp_path)) == {"ENI.MI", "AAPL"}
    usd = load_usd_closes(["ENI.MI", "AAPL", "MISSING"], tmp_path)
    assert list(usd.columns) == ["ENI.MI", "AAPL"]
    assert usd.loc["2026-10-13", "ENI.MI"] == pytest.approx(110 * 1.15)
    assert usd.loc["2026-10-13", "AAPL"] == 110.0


def test_store_refuses_unknown_currency_missing_fx_and_empty_files(tmp_path):
    write_bars("X", (DailyBar(date(2026, 10, 12), 1.0),), tmp_path)
    with pytest.raises(ValueError, match="no quote currency"):
        load_usd_closes(["X"], tmp_path)
    write_meta({"X": QuoteMeta("JPY", "EQUITY", "Asia/Tokyo")}, tmp_path)
    with pytest.raises(ValueError, match="JPYUSD=X was not downloaded"):
        load_usd_closes(["X"], tmp_path)
    with pytest.raises(ValueError, match="empty"):
        write_bars("Y", (), tmp_path)


def test_with_retries_backs_off_then_succeeds_or_reraises():
    calls, sleeps = [], []

    def flaky():
        calls.append(1)
        if len(calls) < 3:
            raise PriceFetchError("temporary")
        return "ok"

    assert with_retries(flaky, attempts=3, base_delay=0.5, sleep=sleeps.append) == "ok"
    assert sleeps == [0.5, 1.0]

    def broken():
        raise PriceFetchError("down")

    with pytest.raises(PriceFetchError):
        with_retries(broken, attempts=2, sleep=lambda s: None)

    def bug():
        raise KeyError("not retried")

    with pytest.raises(KeyError):
        with_retries(bug, attempts=5, sleep=lambda s: pytest.fail("should not sleep"))


def test_metadata_file_does_not_collide_with_a_ticker_named_meta(tmp_path):
    # macOS/Windows file names are case-insensitive: META.csv must not be the metadata file.
    bars = (DailyBar(date(2026, 10, 12), 700.0),)
    write_bars("META", bars, tmp_path)
    write_meta({"META": QuoteMeta("USD", "EQUITY", "America/New_York")}, tmp_path)
    assert load_bars_close(tmp_path) == 700.0
    assert load_usd_closes(["META"], tmp_path).iloc[0, 0] == 700.0


def load_bars_close(prices_dir):
    from score_validation.data.store import load_bars

    return float(load_bars("META", prices_dir)["close"].iloc[0])


def test_price_file_names_are_validated(tmp_path):
    with pytest.raises(ValueError, match="invalid ticker"):
        write_bars("_quote_meta", (DailyBar(date(2026, 1, 1), 1.0),), tmp_path)


def test_kuwaiti_fils_divide_by_a_thousand_not_a_hundred():
    # Yahoo quotes Kuwait in fils and calls the currency KWF; the tradable pair is KWD.
    assert major_currency("KWF") == ("KWD", 1000.0)
    assert fx_ticker("KWF") == "KWDUSD=X"
    local = pd.Series([3_000.0], index=pd.to_datetime(["2026-10-05"]))  # 3,000 fils = 3 KWD
    rates = pd.Series([3.27], index=pd.to_datetime(["2026-10-05"]))
    assert to_usd(local, "KWF", rates).iloc[0] == pytest.approx(3 * 3.27)
