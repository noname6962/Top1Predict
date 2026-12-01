"""Kontrolowane wyścigi do sprawdzania modelu i detektora po zmianach silnika."""
from pathlib import Path
from random import Random
from statistics import mean
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / ".deps")]

from analysis_core.models import Lap
from analysis_core.performance import analyze


def race(seed, scenario):
    rng = Random(seed)
    teams, injected = {}, set()
    for t in range(5):
        laps, clock = [], 0
        for stint in range(1, 5 if scenario == "krótki" else 11):
            driver, kart = 2*t+stint%2, (t+stint)%5+1
            if scenario in ("most", "rozłączny"):
                kart = 1+(t+stint)%3 if t < 3 else 4+(t+stint//2)%2
                if scenario == "most" and t == 4 and stint == 6:
                    kart = 3
            stint_effect = rng.gauss(0, .12)
            noise = 0.0
            spike = rng.random() < .17
            for j in range(14):
                number = len(laps)+1
                noise = .60*noise + rng.gauss(0, .07)
                pace = 37+.10*(driver-4.5)+.14*(kart-3)+stint_effect+noise
                pace += .04*((clock+18500)//300000)
                if spike and j == 8:
                    pace += rng.choice([1.8, -1.2])
                    injected.add((str(t), number))
                ms = round(1000*pace)
                clock += ms
                laps.append(Lap(number, str(driver), ms, stint=stint, kart=kart))
        if t == 0 and scenario == "most":
            del laps[85]
        teams[str(t)] = laps
    return teams, injected


def evaluate(scenario, seeds, full):
    errors, covered, widths, sensitive = [], [], [], []
    fitted = tp = fp = fn = 0
    for seed in seeds:
        teams, injected = race(seed, scenario)
        r = analyze(teams, all_stints=full)
        alerts = {d.key for d in r.decisions if d.atypical}
        recorded = {d.key for d in r.decisions}
        tp += len(alerts & injected)
        fp += len(alerts - injected)
        fn += len((injected & recorded) - alerts)
        if not r.model_available:
            continue
        fitted += 1
        available = {k["name"] for k in r.karts if k["enough"]}
        if not {1, 5} <= available:
            continue
        pair = r.relative["kart"][1, 5]
        truth = -.56
        errors.append(abs(pair["effect"]-truth))
        if pair["low"] is not None:
            covered.append(pair["low"] <= truth <= pair["high"])
            widths.append(pair["high"] - pair["low"])
        if pair["sensitivity"] is not None:
            sensitive.append(pair["sensitivity"])
    def avg(values):
        return f"{mean(values):.3f}" if values else "—"
    return [scenario, "pełny" if full else "szybki", f"{fitted}/{len(seeds)}", len(errors), avg(errors),
            len(covered), avg(covered), avg(widths), avg(sensitive), tp, fp, fn]


if __name__ == "__main__":
    print("scenariusz | metoda | modele | kontrasty | MAE | przedziały | pokrycie | szerokość | czułość | TP | FP | FN")
    # Ziarna 0–59 stanowiły pilotaż. Te identyczne dla obu metod wyścigi są osobnym sprawdzianem.
    for name in ("pełny", "krótki", "most", "rozłączny"):
        for full in (False, True):
            print(" | ".join(map(str, evaluate(name, range(60, 120), full))))
