"""Run from the repo root: python -m unittest discover -s live-timing -p test_live_recovery.py"""
import sys
import tempfile
import session_store
import numpy
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch, Mock

# Test the production data flow without launching a Streamlit server.
st = Mock()
st.cache_resource.side_effect = st.fragment.side_effect = lambda **kw: lambda fn: fn
with patch.dict(sys.modules, {"streamlit": st}):
    import streamlit_app as app

NOW = 1798468412
def board(minutes=180, n=10, uid="restart", title=None):
    rows = [dict(id=i, team=team, name="Driver "+str(i), kart_number=str(k),
                 total_laps=n, last_time_raw=str(37000+i*10), number_of_pits=0)
            for i, (k, team) in enumerate([(18, "CIRCUIT BREAKERS"), (5, "TOP1 ESPORT")], 1)]
    return app.parse({"data": dict(race_heat_uuid=uid,
        event_name=title or f"ZAWODY DRUŻYNOWE ENDURANCE SERIES {minutes//60}H",
        duration_type="min", total_laps=minutes, stage_label="Wyścig",
        is_endurance=True, runs=rows)}, NOW)


class RestartTest(unittest.TestCase):
    def test_resume_and_disk_restart(self):
        m = app.Monitor()
        for i, (minutes, uid, title) in enumerate([(7,"fp","Trening 1"),(240,"old",None),(180,"restart",None)]):
            for n in range(1,11):
                self.assertTrue(m.ingest(board(minutes,n,uid,title), NOW-4000+1000*i+n*40))
        practice, old, current = m.heats
        self.assertEqual([x.stage for x in m.heats],[app.PRACTICE,app.RACE,app.RESUMED])
        self.assertEqual(len(current.history['1']),10)
        before = app.fit_karts(app.model_input(old), True, 0, False)[0]
        after = app.fit_karts(app.model_input(current), True, 0, False)[0]
        combined = app.provisional_scores(current,[practice],after,[(old,before.decisions)])
        self.assertEqual(len(combined),2)
        self.assertEqual(combined[0][2:4],(9,18))
        with tempfile.TemporaryDirectory() as d, patch.object(session_store,"CACHE",Path(d)/'state.json'), patch.object(app.time, "time", return_value=NOW):
            session_store.checkpoint(m.heats)
            m2 = app.Monitor()
            m2.restore_once()
            self.assertEqual(list(m.heats),list(m2.heats))
            self.assertTrue(m2.ingest(board(n=11),NOW))
            self.assertEqual(len(m2.heats),3)
            self.assertEqual(len(m2.heats[-1].history['1']),11)

    def test_legacy_heat(self):
        m = app.Monitor()
        m.ingest(board(), NOW)
        m.heats[0] = replace(m.heats[0], stage=app.OTHER)
        m.restore_once()
        self.assertEqual(m.heats[-1].stage,app.RESUMED)
        self.assertEqual(app.phase(board(), NOW+86400)[0],app.OTHER)

    def test_device_fallback_is_local(self):
        import json
        m = app.Monitor()
        m.ingest(board(240,uid="old"), NOW-4000)
        m.ingest(board(), NOW)
        raw = json.dumps(app.prior_sessions.pack([m.heats[0]]))
        got, = app.prior_sessions.unpack(raw, app, m.heats[1])
        self.assertEqual(app.model_input(got), app.model_input(m.heats[0]))
        self.assertLess(got.key, 0)
        self.assertFalse(app.prior_sessions.unpack('{"broken":4}', app, m.heats[1]))
