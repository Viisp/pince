"""Compare deux programmes : temps de démarrage, ouverture du panneau, mémoire, processeur au repos.
    python mesure.py nom=chemin.exe [nom=chemin.exe ...]   (les variables PINCE_DATA et PINCE_RUST_DATA s'appliquent)
Ne ferme que les programmes qu'il a lui-même lancés. Refuse de mesurer une app déjà ouverte."""
import json
import statistics
import subprocess
import sys
import time
from pathlib import Path

import outils as o


def one(exe, rest):
    t0 = time.perf_counter()
    p = subprocess.Popen([exe, "--hidden"])
    ready = o.wait_for(lambda: o.tray_window(p.pid) or p.poll() is not None, 60)
    start = time.perf_counter() - t0
    if not ready or p.poll() is not None:
        raise SystemExit(f"{exe} : pas démarré (déjà ouvert ?)")
    try:
        time.sleep(rest)
        r = {"demarrage_ms": start * 1000, "memoire_repos": o.memory(p.pid)}
        c = o.cpu_seconds(p.pid)
        time.sleep(4)
        r["processeur_repos_pct"] = round((o.cpu_seconds(p.pid) - c) / 4 * 100, 2)
        opens = []
        for _ in range(5):
            t = time.perf_counter()
            o.click_tray(p.pid)
            found = o.wait_for(lambda: (q := o.popup(p.pid)) and o.painted(q[1]) and q, 5, 0.001)
            opens.append((time.perf_counter() - t) * 1000 if found else None)
            if found:
                r["memoire_ouvert"] = o.memory(p.pid)
            time.sleep(0.4)
            o.keys(0x1B)
            o.wait_for(lambda: not o.popup(p.pid), 3)
            time.sleep(0.4)
        r["ouverture_ms"] = opens
        time.sleep(2)
        r["memoire_apres"] = o.memory(p.pid)
        return r
    finally:
        p.kill()
        p.wait()


def main():
    runs = 3
    for arg in sys.argv[1:]:
        name, exe = arg.split("=", 1)
        if exe.isdigit():       # nom=numéro : app déjà ouverte, on lit seulement sa mémoire
            print(name, "memoire [gestionnaire, réservée, totale] Mo", o.memory(int(exe)), flush=True)
            continue
        rs = [one(exe, 10) for _ in range(runs)]
        opens = [x for r in rs for x in r["ouverture_ms"] if x is not None]
        folder = Path(exe).parent
        print(name, json.dumps({
            "demarrage_ms (chaque essai)": [round(r["demarrage_ms"]) for r in rs],
            "ouverture_ms (médiane)": round(statistics.median(opens)) if opens else None,
            "ouverture_ms (première)": [r["ouverture_ms"][0] and round(r["ouverture_ms"][0]) for r in rs],
            "memoire_repos [gestionnaire, réservée, totale] Mo": rs[-1]["memoire_repos"],
            "memoire_ouvert": rs[-1].get("memoire_ouvert"),
            "memoire_apres": rs[-1]["memoire_apres"],
            "processeur_repos_%": rs[-1]["processeur_repos_pct"],
            "disque_Mo": round(sum(f.stat().st_size for f in folder.rglob("*") if f.is_file()
                                   and "donnees" not in f.parts) / 2**20, 1),
        }, ensure_ascii=False), flush=True)


main()
