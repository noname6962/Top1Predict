from email.message import EmailMessage
import pytest
from racefacer_import.mht import parse_mht, parse_time
from analysis_core.diagnostics import source_diagnostics
from analysis_core.models import Source
from analysis_core.engine import classify, metrics
from analysis_core.models import Settings
from storage import load_event, save_event


def archive():
    html = '''<html><body><div><div>Team:</div><div>Racing</div></div>
    <div><div>Total Laps:</div><div>2 laps</div></div>
    <table><tr><th>Driver</th><th>Stints</th><th>Laps</th></tr><tr><td>Jan</td><td>1</td><td>3</td></tr></table>
    <table><tr><th>#</th><th>Driver</th><th>Lap Time</th><th>S1</th><th>S2</th></tr>
    <tr><td>2</td><td>Jan</td><td>1:06.835</td><td>2147483.647</td><td>-2144.00-22</td></tr>
    <tr><td>1</td><td>Jan</td><td>36.961</td><td>19.537</td><td>17.424</td></tr></table></body></html>'''
    msg = EmailMessage(); msg.set_content(html, subtype="html")
    return msg.as_bytes()


def test_parse_mht_keeps_lap_with_bad_sectors():
    src = parse_mht("test.mht", archive())
    assert src.team_name == "Racing"
    assert [l.number for l in src.laps] == [1, 2]
    assert src.laps[1].time_ms == 66835
    assert src.laps[1].sector1_ms is None and src.laps[1].sector2_ms is None
    warnings, information = source_diagnostics(src)
    assert not any("niepoprawny sektor" in x for x in warnings)
    assert any("niepoprawny sektor" in x for x in information)
    assert any("zdublowaniu" in x for x in information)
    analyzed, _ = classify(src.laps, Settings())
    assert len(analyzed) == 2 and analyzed[1].time_ms == 66835
    assert any("Podsumowanie kierowców" in x for x in src.warnings)
    assert src.content_b64


def test_old_event_messages_are_informational_and_actual_errors_remain_warnings():
    source = Source("a", "A", [], warnings=[
        "Okrążenie 46: niepoprawny sektor S2; czas okrążenia zachowano.",
        "Sprawdź, czy zapis MHT pochodzi z końca wyścigu; kompletność nie jest gwarantowana.",
        "Numery okrążeń nie tworzą pełnego ciągu od 1.",
    ])
    warnings, information = source_diagnostics(source)
    assert len(warnings) == 1 and "pełnego ciągu" in warnings[0]
    assert len(information) == 2


def test_invalid_sector_after_change_keeps_lap_in_pace_analysis():
    rows = []
    for number in range(1, 11):
        driver = "Jan" if number <= 5 else "Adam"
        lap_time = "1:07.000" if number == 5 else "37.000"
        sector = "-2144.00-22" if number == 6 else "17.000"
        rows.append(f"<tr><td>{number}</td><td>{driver}</td><td>{lap_time}</td><td>{sector}</td></tr>")
    msg = EmailMessage()
    msg.set_content("<table><tr><th>#</th><th>Driver</th><th>Lap Time</th><th>S2</th></tr>" + "".join(rows) + "</table>", subtype="html")
    source = parse_mht("race.mht", msg.as_bytes())
    laps, _ = classify(source.laps, Settings())
    assert laps[4].kind == "change"
    assert laps[5].sector2_ms is None and laps[5].kind == "normal"
    assert metrics(laps)["valid"] == 8  # start i zmiana są wyłączone, okrążenie 6 zostaje
    assert any("Okrążenie 6" in info for info in source.information)


def test_times_and_invalid_file():
    assert parse_time("36.961") == 36961
    assert parse_time("1:06.835") == 66835
    assert parse_time("-") is None
    with pytest.raises(ValueError): parse_time("1:2:3")
    with pytest.raises(ValueError): parse_mht("bad.mht", b"not an MHT")


def test_event_persistence(tmp_path):
    path = tmp_path / "event.top1db"
    doc = {"name": "Próba", "overrides": {"1": {"kind": "change"}}}
    save_event(path, doc)
    assert load_event(path) == doc
    path.unlink()
