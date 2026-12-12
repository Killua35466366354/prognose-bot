"""Zaehlt die aufgeloesten Ja/Nein-Fragen alter FutureEval-Wettbewerbe (VORAB_alte_wettbewerbe.yaml).

Liest nur ueber die Schnittstelle von Metaculus, gibt nichts ab, ruft kein Modell auf und kostet kein Guthaben.
Schreibt keine Fragetexte und keine Titel, nur Nummer, Wettbewerb, Zeiten und Aufloesung je Frage.

    python alte_wettbewerbe.py zaehlen --json alte_wettbewerbe.json --md alte_wettbewerbe.md
    python alte_wettbewerbe.py prompt_zeile alte_wettbewerbe.json
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import math
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

import yaml

ORDNER = Path(__file__).resolve().parent
REGEL_DATEI = ORDNER / "VORAB_alte_wettbewerbe.yaml"

MIN_FRAGEN_GESAMT = 300
GRENZE_UNTEN = 0.40
GRENZE_OBEN = 0.60
MIN_FRAGEN_SAISON = 30
ANTEIL_SAISONS = 2 / 3
MIN_FRAGEN_FRIST = 100
ABSTAND_FRIST = 0.10
HOECHSTENS_SAETZE = 2
FRISTEN = (("bis_14", 0, 14), ("15_bis_60", 15, 60), ("ueber_60", 61, None))


def lade_regel(pfad: Path = REGEL_DATEI) -> dict:
    return yaml.safe_load(pfad.read_text(encoding="utf-8"))


def _zeit(wert) -> str | None:
    if wert is None:
        return None
    if isinstance(wert, datetime):
        if wert.tzinfo is None:
            wert = wert.replace(tzinfo=timezone.utc)
        return wert.astimezone(timezone.utc).isoformat()
    return str(wert)


def _als_zeit(text: str | None) -> datetime | None:
    if not text:
        return None
    try:
        zeit = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    return zeit if zeit.tzinfo else zeit.replace(tzinfo=timezone.utc)


def zeile_aus_frage(frage, turnier: int) -> dict:
    """Eine Frage ohne Text: Nummern, Zeiten, Aufloesung, Gemeinschaftszahl (nur fuer Z3)."""
    gemeinschaft = getattr(frage, "community_prediction_at_access_time", None)
    return {
        "post": getattr(frage, "id_of_post", None),
        "frage": getattr(frage, "id_of_question", None),
        "turnier": turnier,
        "geoeffnet": _zeit(getattr(frage, "open_time", None)),
        "geplant": _zeit(getattr(frage, "scheduled_resolution_time", None)),
        "aufgeloest_am": _zeit(getattr(frage, "actual_resolution_time", None)),
        "aufloesung": getattr(frage, "resolution_string", None),
        "gemeinschaft": float(gemeinschaft) if isinstance(gemeinschaft, (int, float)) else None,
    }


def _prozent(anteil: float) -> int:
    """Auf ganze Prozent, halbe nach oben."""
    return int(math.floor(anteil * 100 + 0.5))


def _zaehle(zeilen: list[dict]) -> dict:
    ja = sum(1 for z in zeilen if z["aufloesung"] == "yes")
    nein = sum(1 for z in zeilen if z["aufloesung"] == "no")
    offen = sum(1 for z in zeilen if z["aufloesung"] in (None, ""))
    sonst = len(zeilen) - ja - nein - offen
    return {
        "gesehen": len(zeilen),
        "ja": ja,
        "nein": nein,
        "annulliert_oder_mehrdeutig": sonst,
        "ohne_aufloesung": offen,
        "anteil_ja": round(ja / (ja + nein), 4) if ja + nein else None,
    }


def _frist_tage(zeile: dict) -> float | None:
    auf, geplant = _als_zeit(zeile["geoeffnet"]), _als_zeit(zeile["geplant"])
    if auf is None or geplant is None:
        return None
    return (geplant - auf).total_seconds() / 86400


def _frist_gruppe(tage: float) -> str:
    if tage <= 14:
        return "bis_14"
    if tage <= 60:
        return "15_bis_60"
    return "ueber_60"


def auswerten(fragen: dict[int, list[dict]], regel: dict) -> dict:
    """fragen: Turnier-Nummer -> Zeilen. Rechnet Z1 bis Z4 nach VORAB_alte_wettbewerbe.yaml."""
    quelle = regel["quelle"]
    fe_ids = [t["id"] for t in quelle["futureeval"]]
    cup_ids = [t["id"] for t in quelle["cup_nur_auskunft"]]
    laufend_ids = [t["id"] for t in quelle["laufend_nur_sichtbarkeit"]]
    namen = {t["id"]: t["name"] for gruppe in quelle.values() if isinstance(gruppe, list) for t in gruppe}

    z1 = {str(i): {"name": namen.get(i, str(i)), **_zaehle(fragen.get(i, []))} for i in fe_ids + cup_ids}
    fe_alle = [z for i in fe_ids for z in fragen.get(i, [])]
    cup_alle = [z for i in cup_ids for z in fragen.get(i, [])]
    z1["futureeval_zusammen"] = {"name": "FutureEval zusammen", **_zaehle(fe_alle)}
    z1["cup_zusammen"] = {"name": "Cups zusammen", **_zaehle(cup_alle)}

    z2: dict[str, dict] = {}
    gruppen: dict[str, list[dict]] = {name: [] for name, _, _ in FRISTEN}
    tage_je_gruppe: dict[str, list[float]] = {name: [] for name, _, _ in FRISTEN}
    for zeile in fe_alle:
        if zeile["aufloesung"] not in ("yes", "no"):
            continue
        tage = _frist_tage(zeile)
        if tage is None:
            continue
        gruppe = _frist_gruppe(tage)
        gruppen[gruppe].append(zeile)
        tage_je_gruppe[gruppe].append(tage)
    for name, von, bis in FRISTEN:
        zaehlung = _zaehle(gruppen[name])
        groesste = max(tage_je_gruppe[name]) if tage_je_gruppe[name] else None
        z2[name] = {
            "von_tagen": von,
            "bis_tagen": bis if bis is not None else (math.ceil(groesste) if groesste is not None else None),
            "fragen": zaehlung["ja"] + zaehlung["nein"],
            "ja": zaehlung["ja"],
            "anteil_ja": zaehlung["anteil_ja"],
        }

    grundrate = z1["futureeval_zusammen"]["anteil_ja"]
    mit_zahl = [z for z in fe_alle if z["aufloesung"] in ("yes", "no") and z["gemeinschaft"] is not None]
    if mit_zahl and grundrate is not None:
        def _brier(p_von):
            return round(sum((p_von(z) - (1.0 if z["aufloesung"] == "yes" else 0.0)) ** 2 for z in mit_zahl) / len(mit_zahl), 4)

        z3 = {
            "fragen": len(mit_zahl),
            "brier_gemeinschaft": _brier(lambda z: z["gemeinschaft"]),
            "brier_fester_anteil": _brier(lambda z: grundrate),
            "hinweis": "Nur Auskunft, kommt nie in einen Prompt",
        }
    else:
        z3 = {"fragen": 0, "hinweis": "Keine Gemeinschaftszahlen sichtbar"}

    z4 = {}
    for i in laufend_ids:
        zaehlung = _zaehle(fragen.get(i, []))
        z4[str(i)] = {
            "name": namen.get(i, str(i)),
            "gesehen": zaehlung["gesehen"],
            "mit_aufloesung": zaehlung["gesehen"] - zaehlung["ohne_aufloesung"],
        }

    return {"Z1_ja_anteil": z1, "Z2_nach_frist": z2, "Z3_gemeinschaft": z3, "Z4_sichtbarkeit": z4}


def prompt_zeile(ergebnis: dict, regel: dict) -> str | None:
    """Regel R1. Gibt die Zeile fuer den Ja/Nein-Prompt zurueck, oder None, wenn die Bedingung nicht erfuellt ist."""
    z1 = ergebnis["Z1_ja_anteil"]
    gesamt = z1["futureeval_zusammen"]
    n = gesamt["ja"] + gesamt["nein"]
    if n < MIN_FRAGEN_GESAMT or gesamt["anteil_ja"] is None:
        return None
    p = gesamt["ja"] / n
    if GRENZE_UNTEN < p < GRENZE_OBEN:
        return None
    saisons = [z1[str(t["id"])] for t in regel["quelle"]["futureeval"]]
    gross = [s for s in saisons if s["ja"] + s["nein"] >= MIN_FRAGEN_SAISON]
    if not gross:
        return None
    gleich = sum(1 for s in gross if (s["anteil_ja"] < 0.5 if p < 0.5 else s["anteil_ja"] > 0.5))
    if gleich < ANTEIL_SAISONS * len(gross) - 1e-9:
        return None

    zeile = (
        f"Base rate: of {n} resolved yes/no questions in past FutureEval seasons, {_prozent(p)} % resolved Yes. "
        "Weigh this before the evidence, and move away from it only for clear reasons."
    )
    kandidaten = []
    for name, _, _ in FRISTEN:
        gruppe = ergebnis["Z2_nach_frist"].get(name)
        if not gruppe or gruppe["fragen"] < MIN_FRAGEN_FRIST or gruppe["anteil_ja"] is None:
            continue
        q = gruppe["ja"] / gruppe["fragen"]
        if abs(q - p) >= ABSTAND_FRIST - 1e-9:
            kandidaten.append((abs(q - p), gruppe, q))
    kandidaten.sort(key=lambda k: -k[0])
    for _, gruppe, q in sorted(kandidaten[:HOECHSTENS_SAETZE], key=lambda k: k[1]["von_tagen"]):
        zeile += (
            f" For questions resolving within {gruppe['von_tagen']} to {gruppe['bis_tagen']} days of opening it was "
            f"{_prozent(q)} % ({gruppe['fragen']} questions)."
        )
    return zeile


def _sauber(text: str, token: str | None) -> str:
    text = str(text)
    if token:
        text = text.replace(token, "***")
    return " ".join(text.split())[:300]


async def hole_fragen(client, turnier: int) -> list[dict]:
    from forecasting_tools import ApiFilter

    filt = ApiFilter(allowed_types=["binary"], allowed_tournaments=[turnier], group_question_mode="exclude")
    fragen = await client.get_questions_matching_filter(filt, num_questions=5000, error_if_question_target_missed=False)
    return [zeile_aus_frage(f, turnier) for f in fragen]


async def zaehlen(regel: dict, client=None) -> dict:
    token = os.getenv("METACULUS_TOKEN")
    if client is None:
        from forecasting_tools import MetaculusClient

        client = MetaculusClient()
    alle_ids = [t["id"] for gruppe in regel["quelle"].values() if isinstance(gruppe, list) for t in gruppe]
    fragen: dict[int, list[dict]] = {}
    fehler: dict[str, str] = {}
    for turnier in alle_ids:
        try:
            fragen[turnier] = await hole_fragen(client, turnier)
        except Exception as e:  # ein Wettbewerb ohne Zugang soll die anderen nicht aufhalten
            fehler[str(turnier)] = _sauber(f"{type(e).__name__}: {e}", token)
            fragen[turnier] = []
    ergebnis = auswerten(fragen, regel)
    ergebnis["fehler"] = fehler
    ergebnis["R1_prompt_zeile"] = prompt_zeile(ergebnis, regel)
    # Je Frage nur Nummer, Wettbewerb, Zeiten und Aufloesung (VORAB quelle.oeffentlich), keine Gemeinschaftszahl
    ergebnis["fragen"] = [
        {k: v for k, v in z.items() if k != "gemeinschaft"} for turnier in alle_ids for z in fragen[turnier]
    ]
    return ergebnis


def _anteil_text(eintrag: dict) -> str:
    if eintrag["anteil_ja"] is None:
        return "keine aufgelösten Ja/Nein-Fragen sichtbar"
    n = eintrag["ja"] + eintrag["nein"]
    return f"{_prozent(eintrag['anteil_ja'])} % Ja von {n} Fragen"


def zusammenfassung(ergebnis: dict) -> str:
    z1 = ergebnis["Z1_ja_anteil"]
    zeilen = ["# Alte FutureEval-Wettbewerbe gezählt", ""]
    zeilen.append(f"Stand {ergebnis.get('stand', '')}, Regel VORAB_alte_wettbewerbe.yaml (sha256 {ergebnis.get('regel_sha256', '')[:12]}).")
    zeilen.append("")
    zeilen.append(f"FutureEval zusammen: {_anteil_text(z1['futureeval_zusammen'])}. Cups zusammen: {_anteil_text(z1['cup_zusammen'])}.")
    zeilen.append("")
    zeilen.append("| Wettbewerb | gesehen | Ja | Nein | annulliert | ohne Auflösung | Anteil Ja |")
    zeilen.append("|---|---|---|---|---|---|---|")
    for schluessel, e in z1.items():
        anteil = f"{_prozent(e['anteil_ja'])} %" if e["anteil_ja"] is not None else "-"
        zeilen.append(
            f"| {e['name']} | {e['gesehen']} | {e['ja']} | {e['nein']} | {e['annulliert_oder_mehrdeutig']} | "
            f"{e['ohne_aufloesung']} | {anteil} |"
        )
    zeilen.append("")
    zeilen.append("Nach Frist (FutureEval zusammen, Tage von Öffnung bis geplanter Auflösung):")
    for name, g in ergebnis["Z2_nach_frist"].items():
        anteil = f"{_prozent(g['anteil_ja'])} % Ja" if g["anteil_ja"] is not None else "keine Fragen"
        zeilen.append(f"- {g['von_tagen']} bis {g['bis_tagen'] if g['bis_tagen'] is not None else '?'} Tage: {anteil} ({g['fragen']} Fragen)")
    z3 = ergebnis["Z3_gemeinschaft"]
    zeilen.append("")
    if z3.get("fragen"):
        zeilen.append(
            f"Gemeinschaftszahl (nur Auskunft): Brier {z3['brier_gemeinschaft']} gegen {z3['brier_fester_anteil']} für den festen Anteil, {z3['fragen']} Fragen."
        )
    else:
        zeilen.append("Gemeinschaftszahl: keine sichtbar.")
    for e in ergebnis["Z4_sichtbarkeit"].values():
        zeilen.append(f"Laufend {e['name']}: {e['gesehen']} Ja/Nein-Fragen sichtbar, davon {e['mit_aufloesung']} schon mit Auflösung.")
    zeilen.append("")
    if ergebnis.get("R1_prompt_zeile"):
        zeilen.append("Regel R1 erfüllt. Zeile für den Prompt (kommt nur per PR mit Kirons Merge hinein):")
        zeilen.append("")
        zeilen.append(f"> {ergebnis['R1_prompt_zeile']}")
    else:
        zeilen.append("Regel R1 nicht erfüllt. Der Bot bleibt, wie er ist.")
    if ergebnis.get("fehler"):
        zeilen.append("")
        zeilen.append("Fehler:")
        for turnier, text in ergebnis["fehler"].items():
            zeilen.append(f"- {turnier}: {text}")
    return "\n".join(zeilen) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    unter = parser.add_subparsers(dest="befehl", required=True)
    z = unter.add_parser("zaehlen")
    z.add_argument("--json", type=Path, required=True)
    z.add_argument("--md", type=Path, required=True)
    p = unter.add_parser("prompt_zeile")
    p.add_argument("ergebnis", type=Path)
    args = parser.parse_args(argv)

    regel = lade_regel()
    if args.befehl == "prompt_zeile":
        ergebnis = json.loads(args.ergebnis.read_text(encoding="utf-8"))
        zeile = prompt_zeile(ergebnis, regel)
        print(zeile or "keine Zeile")
        return 0

    if not os.getenv("METACULUS_TOKEN"):
        print("METACULUS_TOKEN fehlt. Ohne Token zeigt Metaculus keine Auflösungen.", file=sys.stderr)
        return 1
    ergebnis = asyncio.run(zaehlen(regel))
    ergebnis = {
        "stand": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%MZ"),
        "regel_sha256": hashlib.sha256(REGEL_DATEI.read_bytes()).hexdigest(),
        **ergebnis,
    }
    args.json.write_text(json.dumps(ergebnis, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    args.md.write_text(zusammenfassung(ergebnis), encoding="utf-8")
    print(zusammenfassung(ergebnis))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
