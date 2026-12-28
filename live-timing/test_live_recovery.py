"""Run from the repo root: python -m unittest discover -s live-timing -p test_live_recovery.py"""
import sys
import tempfile
import session_store
import racefacer_history
import prior_sessions
import numpy  # Load once, before temporarily patching sys.modules.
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


def live_3h(n=78, kart="18", pits=1):
    b = board(uid=app.racefacer_history.RESTART_ID)
    row = replace(b.rows[0],uid="24111", count=n, last=36903, kart=kart, driver="Second", pits=pits)
    m = app.Monitor()
    m.ingest(replace(b,rows=(row,)), NOW)
    return m, row


def results(n=78):
    rows = [["#", "Driver", "Lap Time", "S1", "S2"]]
    for i in range(n,0,-1):
        name = "First" if i <= 36 else "Second" if i <= 83 else "Third"
        t = {1:"49.404",36:"1:07.073",37:"39.429",78:"36.903",83:"1:06.962",84:"39.306"}.get(i,"37.000")
        rows.append([str(i), name, t, "2147483.647" if i==37 else "19.600",
                     "-2147445.00-218" if i==37 else "17.400"])
    return rows


class BackfillTest(unittest.TestCase):
    def test_merge_and_idempotency(self):
        monitor, r = live_3h()
        old = monitor.heats[-1]
        new = app.merge_laps(old,r,r.team,results())
        self.assertEqual(len(old.history[r.uid]),1)
        self.assertEqual(app.racefacer_history.gaps(new),{})
        h = new.history[r.uid]
        self.assertEqual(list(h),list(range(1,79)))
        self.assertEqual(h[35][1],"3")
        self.assertEqual(h[38][1],"18")
        self.assertEqual(h[36][0],67073)
        self.assertTrue(h[36][3] and h[37][3])
        self.assertEqual(h[37][6:8],(None,None))
        self.assertEqual(h[78],old.history[r.uid][78])
        self.assertIs(app.merge_laps(new,r,r.team,results()),new)
        self.assertEqual(app.pace(new,r),37000)
        result, counts = app.fit_karts(app.model_input(new),True,0,False)
        self.assertEqual(counts['gaps'],0)
        self.assertEqual(counts['no_clock'],0)
        self.assertEqual({d.lap.kart for d in result.decisions if d.eligible},{3,18})
        self.assertFalse(any(d.eligible for d in result.decisions if d.lap.number in (1,36,37)))

    def test_new_gaps_and_delayed_results(self):
        m, row = live_3h()
        heat = app.merge_laps(m.heats[-1],row,row.team,results())
        m.heats[-1]=heat
        row2=replace(row, count=100, last=37000, pits=2, kart="5", driver="Third")
        m.ingest(replace(heat.board,rows=(row2,)),NOW+850)
        next_heat = m.heats[-1]
        self.assertEqual(app.racefacer_history.gaps(next_heat),{row.uid:21})
        restored = app.merge_laps(next_heat,row2,row.team,results(100))
        self.assertEqual(len(restored.history[row.uid]),100)
        self.assertEqual(restored.history[row.uid][35][1],"3")
        self.assertEqual(restored.history[row.uid][82][1],"18")
        self.assertEqual(restored.history[row.uid][86][1],"5")
        self.assertEqual(restored.history[row.uid][78],heat.history[row.uid][78])
        late = app.merge_laps(replace(next_heat,history={row.uid:{i:restored.history[row.uid][i] for i in [78,100]}}),row,row.team,results())
        self.assertEqual(max(late.history[row.uid]),100)
        self.assertEqual(app.racefacer_history.gaps(late),{row.uid:21})

    def test_reject_wrong_team_and_conflicting_overlap(self):
        m,r = live_3h()
        h = m.heats[-1]
        self.assertIs(app.merge_laps(h,r,"Different team",results()),h)
        data = results()
        data[1][2]="34.001"
        self.assertIs(app.merge_laps(h,r,r.team,data),h)
        self.assertIs(app.merge_laps(h,r,r.team,[]),h)

    def test_no_blind_assignment_after_kart_change(self):
        m,r = live_3h(kart="99")
        h = app.merge_laps(m.heats[-1],r,r.team,results())
        self.assertEqual(h.history[r.uid][10][1],"—")
        self.assertEqual(h.history[r.uid][50][1],"99")
        self.assertEqual(app.prepare_laps(app.model_input(h),True)[2]["no_kart"],36)

    def test_repeated_auto_recovery_and_stale_results(self):
        from racefacer_history import Recovery
        m,r = live_3h()
        h=m.heats[-1]
        rec=Recovery()
        def fake(targets, emit):
            for target in targets:
                emit(target,target.team,results(target.count))
        with patch.object(app.racefacer_history,"scan",side_effect=fake) as scan:
            def drain(h):
                for _ in range(100):
                    h=rec.update(h,True,app.merge_laps)
                    if not rec.batch:
                        return h
                    app.time.sleep(.01)
                self.fail("worker did not finish")
            h=drain(h)
            self.assertEqual(rec.recovered,77)
            self.assertEqual(scan.call_count,1)
            rec.update(h,True,app.merge_laps)
            self.assertEqual(scan.call_count,1)
            reduced=h.history[r.uid].copy()
            del reduced[42]
            h=drain(replace(h,history={r.uid:reduced}))
            self.assertEqual(scan.call_count,2)
            self.assertEqual(rec.recovered,78)
            self.assertFalse(app.racefacer_history.gaps(h))
            rec.update(m.heats[-1],True,app.merge_laps)
            newer=replace(m.heats[-1],key=99)
            self.assertIs(rec.update(newer,False,app.merge_laps),newer)

    def test_incomplete_table_retries(self):
        import racefacer_history as rf
        m,r=live_3h()
        rec=rf.Recovery()
        from queue import SimpleQueue
        q=SimpleQueue()
        h=m.heats[-1]
        rec.batch=rf.Batch(h.key,h.board.uid,[r],q)
        q.put((r,r.team,results()[:-3]))
        q.put(None)
        new=rec.update(h,True,app.merge_laps)
        self.assertEqual(rf.gaps(new),{r.uid:3})
        self.assertGreater(rec.retry_at,app.time.monotonic())
        self.assertIsNone(rec.batch)

    def test_partial_then_full_recovers_kart_but_keeps_live_times(self):
        m,r=live_3h()
        h=m.heats[-1]
        partial=app.merge_laps(h,r,r.team,results()[:-3])
        self.assertEqual(partial.history[r.uid][30][1],"—")
        full=app.merge_laps(partial,r,r.team,results())
        self.assertEqual(full.history[r.uid][30][1],"3")
        self.assertEqual(full.history[r.uid][78],h.history[r.uid][78])
        self.assertEqual(full.history[r.uid][30][0],partial.history[r.uid][30][0])
        self.assertFalse(app.racefacer_history.gaps(full))

    def test_read_again_after_tab_was_closed(self):
        m,r=live_3h()
        new=replace(r,count=89,last=37081,pits=2,kart="5",driver="Third")
        b=replace(m.heats[-1].board,rows=(new,))
        data=results(89)
        data[1][2]="37.081"
        def scan(targets, emit):
            emit(targets[0],r.team,data)
        with tempfile.TemporaryDirectory() as d, patch.object(session_store,"CACHE",Path(d)/'state.json'), patch.object(app.time, "time", return_value=NOW+420), patch.object(app, "fetch_board",return_value=b), patch.object(racefacer_history,"scan",side_effect=scan) as mock_scan:
            m.read()
            for _ in range(100):
                if not m.recovery.batch:
                    break
                app.time.sleep(.01)
                m.read()
            self.assertEqual(mock_scan.call_count,1)
            h=m.heats[-1]
            self.assertEqual(len(h.history[r.uid]),89)
            self.assertEqual([h.history[r.uid][i][1] for i in [31,45,87]],["3","18","5"])
            restored=app.Monitor()
            restored.read()
            self.assertEqual(restored.heats[-1].history,h.history)
            self.assertEqual(mock_scan.call_count,1)

    def test_pit_driver_leads_timing_on_complete_board(self):
        # The live screen changed to the incoming driver at lap 138.
        # The authoritative lap list puts the change between 139 and 140.
        m,r = live_3h(n=143,kart="5",pits=3)
        r=replace(r,uid="24062",team="TOP1 WROCŁAW",last=37014)
        h=replace(m.heats[-1],board=replace(m.heats[-1].board,rows=(r,)))
        times = {38:"1:07.355",85:"1:08.057",138:"37.049",139:"1:07.144",140:"41.062",143:"37.014"}
        cells = [["#", "Driver", "Lap Time", "S1", "S2"]]
        for n in range(143,0,-1):
            name="A" if n<=38 or 86<=n<=139 else "B"
            cells.append([str(n), name, times.get(n,"37.000"), "-", "-"])
        saved=app.read_lap_table(r,r.team,cells)
        for n,v in saved.items():
            kart = "8" if n<=38 else "3" if n<=85 else "—" if n<=137 else "5"
            saved[n]=(v[0],kart,"B" if n>=138 else v[2],n==138,True,None,None,None)
            if n<=137:
                saved[n]+= ("RaceFacer",)
        h=replace(h,history={r.uid:dict(sorted(saved.items()))})
        self.assertEqual(racefacer_history.gaps(h),{})
        self.assertIn(r.uid,racefacer_history.pending(h))
        fixed=app.merge_laps(h,r,r.team,cells)
        laps=fixed.history[r.uid]
        self.assertEqual(racefacer_history.pending(fixed),{})
        self.assertEqual([v[0] for v in laps.values()],[v[0] for v in h.history[r.uid].values()])
        self.assertEqual(laps[139][:4],(67144,"18","A",True))
        self.assertEqual(laps[140][:4],(41062,"5","B",True))
        self.assertEqual(laps[138][1:3],("18","A"))
        self.assertEqual(laps[120][1],"18")
        self.assertEqual(app.recovered_count(laps),137)
        self.assertIs(app.merge_laps(fixed,r,r.team,cells),fixed)

    def test_conflicting_nonpit_evidence_disables_rotation(self):
        m,r=live_3h()
        h=m.heats[-1]
        saved={**h.history[r.uid],5:(37200,"99","First",False,True,None,None,None)}
        cells=results()
        parsed=app.read_lap_table(r,r.team,cells)
        self.assertIsNone(app.reconcile_stints(h,r,parsed,saved))
