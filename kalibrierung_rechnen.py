"""
Kalibrierung fuer den lernenden Bot rechnen (VORAB_uebernahmen.yaml, Abschnitt lernender_bot).

Platt-Skalierung wie in der Auswertung von Metaculus (Notizbuch 43356): angepasst = sigmoid(verschiebung + faktor *
logit(p)). Erst auf den aelteren 70 % der aufgeloesten Ja/Nein-Fragen anpassen und auf den neueren 30 % pruefen. Nur
wenn der Brier-Wert dort sinkt, wird auf allen Fragen neu angepasst und das Ergebnis vorgeschlagen.

Welche Zahl und welche Fragen zaehlen, steht in VORAB_kalibrierung_grundlage.yaml: das Log-Odds-Mittel der
Einzelschaetzungen vor der Anpassung (nie die abgegebene Zahl) und nur Fragen, deren geplante Aufloesung am Stichtag
mindestens 7 Tage vorbei ist.

Dieses Programm schreibt nichts. Es druckt nur. Den Faktor traegt ein Mensch oder ein Thread per PR ein.

Aufruf: python kalibrierung_rechnen.py --protokoll ORDNER --berichte ORDNER --stichtag 2027-05-03
Beide Ordner liegen im Zweig berichte (protokoll/ und berichte/).

Zum Nachrechnen fertiger Daten: python kalibrierung_rechnen.py daten.jsonl
Jede Zeile: {"p": 0.73, "ja": 1, "geoeffnet": "2027-01-12T10:00:00Z"}, p ist auch hier die Zahl vor der Anpassung.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

MINDESTENS = 100
WARTEZEIT_TAGE = 7
MINDEST_ANTEIL_MIT_AUSGANG = 0.9
ZAEHLENDE_LAEUFE = ("tournament", "metaculus_cup")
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


def pruefe(daten: list[dict]) -> None:
    """Bricht bei falschen Eingaben ab (VORAB_kalibrierung_grundlage.yaml, G3)."""
    gesehen: set = set()
    for nr, d in enumerate(daten, start=1):
        p, ja, frage = d.get("p"), d.get("ja"), d.get("frage")
        if isinstance(p, bool) or not isinstance(p, (int, float)) or not 0 < p < 1:
            raise ValueError(f"Zeile {nr}: p muss zwischen 0 und 1 liegen, nicht {p!r}")
        if isinstance(ja, bool) or ja not in (0, 1):
            raise ValueError(f"Zeile {nr}: ja muss 0 oder 1 sein, nicht {ja!r}")
        if not d.get("geoeffnet"):
            raise ValueError(f"Zeile {nr}: geoeffnet fehlt")
        if frage is not None:
            if frage in gesehen:
                raise ValueError(f"Zeile {nr}: Frage {frage} kommt doppelt vor")
            gesehen.add(frage)


def _zeitpunkt(text: str | None) -> datetime | None:
    if not text:
        return None
    zeit = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    return zeit if zeit.tzinfo else zeit.replace(tzinfo=timezone.utc)


def _letzte_abgaben(protokoll: list[dict]) -> list[dict]:
    """Je Ja/Nein-Frage eine Zeile: der lernende Bot vor dem ersten, sonst die letzte Abgabe."""
    beste: dict = {}
    for zeile in protokoll:
        if zeile.get("modus") not in ZAEHLENDE_LAEUFE or zeile.get("art") != "BinaryQuestion":
            continue
        if not zeile.get("abgegeben") or "wert" not in zeile:
            continue
        frage = zeile.get("frage_id") or f"ohne Nummer {zeile.get('frage')}"
        rang = (zeile.get("bot") == "lernender", str(zeile.get("zeit")))
        if frage not in beste or rang > beste[frage][0]:
            beste[frage] = (rang, zeile)
    return [zeile for _, zeile in beste.values()]


def baue_daten(protokoll: list[dict], berichte: list[dict], stichtag: datetime) -> tuple[list[dict], dict]:
    """Daten fuer rechne() aus Protokoll und Berichten nach VORAB_kalibrierung_grundlage.yaml, dazu die Zaehlungen."""
    from prognose_bot import logodds_mittel  # dieselbe Rechnung wie im Bot

    ausgaenge: dict = {}
    for bericht in sorted(berichte, key=lambda b: _zeitpunkt(b["generated_at"])):
        for frage in bericht["questions"]:
            ausgaenge[frage["question_id"]] = frage.get("resolution")

    grenze = stichtag - timedelta(days=WARTEZEIT_TAGE)
    zahlen = {"abgegeben": 0, "ohne_angaben": 0, "noch_nicht_faellig": 0, "faellig": 0, "faellig_ohne_ausgang": 0,
              "annulliert_oder_mehrdeutig": 0}
    daten: list[dict] = []
    for zeile in _letzte_abgaben(protokoll):
        zahlen["abgegeben"] += 1
        werte = [e.get("wert") for e in zeile.get("einzeln") or []]
        geplant = _zeitpunkt(zeile.get("geplant"))
        if not zeile.get("frage_id") or not zeile.get("geoeffnet") or geplant is None or not werte or None in werte:
            zahlen["ohne_angaben"] += 1
            continue
        if geplant > grenze:
            zahlen["noch_nicht_faellig"] += 1
            continue
        zahlen["faellig"] += 1
        ausgang = ausgaenge.get(zeile["frage_id"])
        if ausgang is None:
            zahlen["faellig_ohne_ausgang"] += 1
        elif ausgang in ("yes", "no"):
            daten.append({"p": logodds_mittel(werte), "ja": int(ausgang == "yes"), "geoeffnet": zeile["geoeffnet"],
                          "frage": zeile["frage_id"]})
        else:
            zahlen["annulliert_oder_mehrdeutig"] += 1
    return daten, zahlen


def rechne_aus_protokoll(protokoll: list[dict], berichte: list[dict], stichtag: datetime) -> dict:
    daten, zahlen = baue_daten(protokoll, berichte, stichtag)
    mit_ausgang = zahlen["faellig"] - zahlen["faellig_ohne_ausgang"]
    if mit_ausgang < MINDEST_ANTEIL_MIT_AUSGANG * zahlen["faellig"]:
        return {**zahlen, "fragen": len(daten), "uebernehmen": False,
                "grund": "unter 90 % der faelligen Fragen haben einen Ausgang, die Kalibrierung bleibt wie sie ist"}
    return {**zahlen, **rechne(daten)}


def rechne(daten: list[dict]) -> dict:
    """Vorschlag fuer lehren/kalibrierung.yaml nach VORAB_uebernahmen.yaml. p ist die Zahl vor der Anpassung."""
    pruefe(daten)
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


def _lies_jsonl(datei: Path) -> list[dict]:
    return [json.loads(z) for z in datei.read_text(encoding="utf-8").splitlines() if z.strip()]


def _lies_ordner(ordner: str, muster: str) -> list[Path]:
    dateien = sorted(Path(ordner).glob(muster))
    if not dateien:
        raise ValueError(f"{ordner}: keine Datei {muster}")
    return dateien


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Kalibrierung fuer den lernenden Bot rechnen. Druckt nur.")
    parser.add_argument("daten", nargs="?", help="fertige Daten als JSONL, nur zum Nachrechnen")
    parser.add_argument("--protokoll", help="Ordner protokoll/ aus dem Zweig berichte")
    parser.add_argument("--berichte", help="Ordner berichte/ aus dem Zweig berichte")
    parser.add_argument("--stichtag", help="Tag der Rechnung, zum Beispiel 2027-05-03")
    args = parser.parse_args(argv[1:])
    aus_protokoll = (args.protokoll, args.berichte, args.stichtag)
    if bool(args.daten) == any(aus_protokoll) or (any(aus_protokoll) and not all(aus_protokoll)):
        parser.error("entweder daten.jsonl oder --protokoll, --berichte und --stichtag zusammen")
    try:
        if args.daten:
            ergebnis = rechne(_lies_jsonl(Path(args.daten)))
        else:
            protokoll = [z for d in _lies_ordner(args.protokoll, "*.jsonl") for z in _lies_jsonl(d)]
            berichte = [json.loads(d.read_text(encoding="utf-8")) for d in _lies_ordner(args.berichte, "review-*.json")]
            ergebnis = rechne_aus_protokoll(protokoll, berichte, _zeitpunkt(args.stichtag))
    except ValueError as fehler:
        print(f"Abbruch, kein Vorschlag: {fehler}")
        return 1
    for schluessel, wert in ergebnis.items():
        print(f"{schluessel}: {wert}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
