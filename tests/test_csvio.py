import pytest

from score_validation.data.csvio import atomic_write_text, parse_number, read_rows


@pytest.mark.parametrize(
    ("text", "delimiter", "expected"),
    [
        ("1030.50", ",", 1030.5),
        ("1,030.50", ",", 1030.5),
        ("1030,50", ";", 1030.5),
        ("1.030,50", ";", 1030.5),
        ("1.030,50", ",", 1030.5),
        ("1,030", ",", 1030.0),
        (" 12 345,6 ", ";", 12345.6),
        ("-3,5", ";", -3.5),
        ("1.030", ";", 1030.0),
        ("12.345.678", ";", 12345678.0),
        ("1.03", ";", 1.03),
        ("1.030", ",", 1.03),
    ],
)
def test_parse_number_formats(text, delimiter, expected):
    assert parse_number(text, delimiter) == pytest.approx(expected)


def test_parse_number_rejects_garbage():
    with pytest.raises(ValueError):
        parse_number("abc")
    with pytest.raises(ValueError):
        parse_number("")


def test_read_rows_handles_bom_semicolons_and_padding(tmp_path):
    p = tmp_path / "x.csv"
    p.write_text("﻿ date ; price \nA; 1,5 \n", encoding="utf-8")
    rows, delimiter = read_rows(p, ("date", "price"))
    assert delimiter == ";"
    assert rows == [{"date": "A", "price": "1,5"}]


def test_read_rows_reports_missing_columns(tmp_path):
    p = tmp_path / "x.csv"
    p.write_text("a,b\n1,2\n")
    with pytest.raises(ValueError, match="missing columns"):
        read_rows(p, ("a", "c"))


def test_atomic_write_replaces_and_leaves_no_temp_files(tmp_path):
    p = tmp_path / "sub" / "f.csv"
    atomic_write_text(p, "one")
    atomic_write_text(p, "two")
    assert p.read_text() == "two"
    assert [x.name for x in p.parent.iterdir()] == ["f.csv"]
