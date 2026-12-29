from datetime import datetime, timedelta, timezone

from top1_history.meteo import by_hour, weather28, samples
from top1_history.pipeline import forecast, local_time


def test_training_hours_and_knowledge_cutoff():
    rows=weather28()
    assert len(rows)==30
    original=by_hour(rows,'2026-12-28T23:00:00Z')
    revised=by_hour(rows,'2026-12-29T11:00:00Z')
    assert len(original)==len(revised)==24
    assert original[rows[12]['valid_at']]['rh_pct']==85
    assert revised[rows[12]['valid_at']]['rh_pct']==93
    assert revised[rows[12]['valid_at']]['kind']=='station'
    assert local_time(rows[12]['valid_at'])=='2026-12-28 12:00 PL'
    assert not by_hour(rows,'2026-12-28T15:00:00Z')
    assert (rows[12]['temp_c'],rows[12]['rh_pct'])==(5.0,85)


def test_hall_calibration_is_learned_and_never_uses_future_measurements():
    start=datetime(2026,1,1,tzinfo=timezone.utc)
    times=[start+timedelta(days=i//2,hours=i%2) for i in range(7)]
    wx=samples([(t,0,85) for t in times],start)
    inside=[dict(row,kind="indoor",temp_c=5,rh_pct=63,available_at=row['valid_at']) for row in wx[:-1]]
    key=times[-1].isoformat()
    assert by_hour(wx+inside,times[4])[key]["scale"]=="outdoor"
    fitted=by_hour(wx+inside,times[-1])[key]
    assert (fitted['kind'],fitted['temp_c'],fitted['rh_pct'])==('calibrated',5,63)
    assert wx[-1]["temp_c"]==0


def test_pits_restart_and_different_hours_in_a_stint():
    wx=weather28()
    stamp="2026-12-28T22:06:00Z"
    lap=dict(team="team",event_id="top1-2026-12-28",session_id="s",run_id="run",
        stage="restart",name="3H",driver="a",kart="1",stint=1,status="observed",
        observed_at=stamp,started_at=wx[12]["valid_at"],duration_ms=38000,kind="normal")
    rows=[dict(lap,lap_number=i+1,weather_hour=wx[12+i//2]["valid_at"]) for i in range(4)]
    rows.append(dict(lap,lap_number=5,pit=True,duration_ms=90000))
    report=forecast(rows,wx,as_of=stamp)
    assert report['summary'][0]["czyste"]==4
    s,=report['stints']
    assert (s['stage'],s['temp_c'],s['rh_pct'],s['pace_ms'])==("race",5.5,85.5,38000)
    assert report['predictions'][0]['korekta_s']==0
    assert forecast(rows,wx,as_of=wx[13]["valid_at"])['predictions']==[]
    assert forecast(rows,[],as_of=stamp)['predictions']==report['predictions']
    assert report['predictions'][0]['efekt_kierowcy_s'] is None
    assert report['predictions'][0]['efekt_gokarta_s'] is None


def test_stint_confirmations_are_specific_and_time_bound():
    import pytest
    from top1_history.recover import identify
    lap=dict(driver="A",kart="1",stint=2,run_id="r",observed_at="2026-03-10T18:00:00Z")
    session=dict(session_id="session",laps=[lap,dict(lap,pit=True),dict(lap,stint=1)])
    confirmation=dict(driver="A",kart="1",stint=2,run_id="r",session_id="session",
                      driver_id="a",kart_id="k1",known_at="2026-03-10T19:00:00+00:00")
    with pytest.raises(ValueError):
        identify([session],[dict(confirmation,kart="2")])
    identify([session],[confirmation])
    assert lap["driver_id"]=="a" and lap["known_at"]==confirmation["known_at"]
    assert all("driver_id" not in other for other in session["laps"][1:])
