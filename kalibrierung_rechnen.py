"""
Kalibrierung fuer den lernenden Bot rechnen (VORAB_uebernahmen.yaml, Abschnitt lernender_bot).

Platt-Skalierung wie in der Auswertung von Metaculus (Notizbuch 43356): angepasst = sigmoid(verschiebung + faktor *
logit(p)). Erst auf den aelteren 70 % der aufgeloesten Ja/Nein-Fragen anpassen und auf den neueren 30 % pruefen. Nur
wenn der Brier-Wert dort sinkt, wird auf allen Fragen neu angepasst und das Ergebnis vorgeschlagen.

Dieses Programm schreibt nichts. Es druckt nur. Den Faktor traegt ein Mensch oder ein Thread per PR ein.

Aufruf: python kalibrierung_rechnen.py daten.jsonl
Jede Zeile: {"p": 0.73, "ja": 1, "geoeffnet": "2027-01-12T10:00:00Z"}
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path

MINDESTENS = 100
ANTEIL_ANPASSEN = 0.7
FAKTOR_GRENZEN = (0.5, 2.0)
VERSCHIEBUNG_GRENZEN = (-0.5, 0.5)
P_GRENZE = 1e-4


def _logit(p: float) -> float:
    p = min(1 - P_GRENZE, max(P_GRENZE, p))
    return math.log(p / (1 - p))


def _sigmoid(z: float) -> float:
    if z >= 0:
        return 1 / (1 + math.exp(-z))
    e = math.exp(z)
    return e / (1 + e)


def platt(p: list[float], ja: list[int], schritte: int = 100) -> tuple[float, float]:
    """Logistische Regression von ja auf logit(p) mit Achsenabschnitt. Gibt (verschiebung, faktor) zurueck."""
    if len(p) != len(ja) or not p:
        raise ValueError("p und ja muessen gleich lang und nicht leer sein")
    if len(set(ja)) < 2:
        raise ValueError("es braucht Fragen mit ja und mit nein")
    x = [_logit(v) for v in p]
    a, b = 0.0, 1.0
    for _ in range(schritte):
        ga = gb = haa = hab = hbb = 0.0
        for xi, yi in zip(x, ja):
            q = _sigmoid(a + b * xi)
            r = yi - q
            w = q * (1 - q)
            ga += r
            gb += r * xi
            haa += w
            hab += w * xi
            hbb += w * xi * xi
        haa += 1e-9
        hbb += 1e-9
        det = haa * hbb - hab * hab
        if det <= 0:
            break
        da = (hbb * ga - hab * gb) / det
        db = (haa * gb - hab * ga) / det
        a += da
        b += db
        if abs(da) < 1e-10 and abs(db) < 1e-10:
            break
    return a, b


def anwenden(p: float, verschiebung: float, faktor: float) -> float:
    return _sigmoid(verschiebung + faktor * _logit(p))


def brier(p: list[float], ja: list[int]) -> float:
    return sum((pi - yi) ** 2 for pi, yi in zip(p, ja)) / len(p)


def _runden(wert: float, grenzen: tuple[float, float]) -> float:
    return round(min(grenzen[1], max(grenzen[0], round(wert / 0.05) * 0.05)), 2)


def rechne(daten: list[dict]) -> dict:
    """Vorschlag fuer lehren/kalibrierung.yaml nach VORAB_uebernahmen.yaml."""
    zeilen = sorted(daten, key=lambda d: str(d["geoeffnet"]))
    n = len(zeilen)
    ergebnis: dict = {"fragen": n, "faktor": 1.0, "verschiebung": 0.0, "uebernehmen": False}
    if n < MINDESTENS:
        ergebnis["grund"] = f"unter {MINDESTENS} aufgeloesten Ja/Nein-Fragen"
        return ergebnis
    p = [float(d["p"]) for d in zeilen]
    ja = [int(d["ja"]) for d in zeilen]
    schnitt = int(n * ANTEIL_ANPASSEN)
    try:
        a70, b70 = platt(p[:schnitt], ja[:schnitt])
    except ValueError as fehler:
        ergebnis["grund"] = str(fehler)
        return ergebnis
    if b70 <= 0:
        ergebnis["grund"] = "Steigung nicht positiv"
        return ergebnis
    probe_p, probe_ja = p[schnitt:], ja[schnitt:]
    roh = brier(probe_p, probe_ja)
    neu = brier([anwenden(v, a70, b70) for v in probe_p], probe_ja)
    ergebnis.update({"probe_fragen": len(probe_p), "brier_roh": round(roh, 4), "brier_angepasst": round(neu, 4)})
    if not neu < roh:
        ergebnis["grund"] = "auf den neueren 30 % nicht besser"
        return ergebnis
    a, b = platt(p, ja)
    ergebnis.update({
        "faktor": _runden(b, FAKTOR_GRENZEN),
        "verschiebung": _runden(a, VERSCHIEBUNG_GRENZEN),
        "uebernehmen": True,
        "steigung_roh": round(b, 4),
        "achsenabschnitt_roh": round(a, 4),
    })
    return ergebnis


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__)
        return 2
    daten = [json.loads(z) for z in Path(argv[1]).read_text(encoding="utf-8").splitlines() if z.strip()]
    for schluessel, wert in rechne(daten).items():
        print(f"{schluessel}: {wert}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
