"""Tests fuer das Zaehlen alter FutureEval-Wettbewerbe (VORAB_alte_wettbewerbe.yaml). Ohne Netz und ohne Schluessel."""

import asyncio
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import yaml

ORDNER = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ORDNER))

import alte_wettbewerbe as aw  # noqa: E402

REGEL = aw.lade_regel()
FE = [t["id"] for t in REGEL["quelle"]["futureeval"]]
CUP = [t["id"] for t in REGEL["quelle"]["cup_nur_auskunft"]]
LAUFEND = [t["id"] for t in REGEL["quelle"]["laufend_nur_sichtbarkeit"]]
START = datetime(2025, 1, 1, tzinfo=timezone.utc)


def zeile(turnier, aufloesung, tage=7.0, gemeinschaft=None, nummer=[0]):
    nummer[0] += 1
    return {
        "post": nummer[0],
        "frage": nummer[0],
        "turnier": turnier,
        "geoeffnet": START.isoformat(),
        "geplant": (START + timedelta(days=tage)).isoformat(),
        "aufgeloest_am": None,
        "aufloesung": aufloesung,
        "gemeinschaft": gemeinschaft,
    }


def saison(turnier, ja, nein, tage=7.0):
    return [zeile(turnier, "yes", tage) for _ in range(ja)] + [zeile(turnier, "no", tage) for _ in range(nein)]


# ---------- Regeldatei ----------

def test_vorab_ist_lesbar_und_passt_zum_programm():
    daten = yaml.safe_load((ORDNER / "VORAB_alte_wettbewerbe.yaml").read_text(encoding="utf-8"))
    for schluessel in ("quelle", "zahlen", "regel", "nicht", "ehrlich"):
        assert schluessel in daten
    assert FE == [3349, 32506, 32627, 32721, 32813, 32916, 33022]
    assert CUP == [32726, 32828, 32921, 33021]
    assert LAUFEND == [33121]
    text = json.dumps(daten["regel"], ensure_ascii=False)
    assert "300" in text and "40 %" in text and "60 %" in text and "zwei Drittel" in text and "30" in text
    assert "100 Fragen" in text and "10 Prozentpunkte" in text and "Höchstens zwei" in text
    assert aw.MIN_FRAGEN_GESAMT == 300 and aw.GRENZE_UNTEN == 0.40 and aw.GRENZE_OBEN == 0.60
    assert aw.MIN_FRAGEN_SAISON == 30 and aw.MIN_FRAGEN_FRIST == 100 and aw.ABSTAND_FRIST == 0.10
    assert aw.HOECHSTENS_SAETZE == 2


def test_prompt_text_wie_vorab():
    vorab = REGEL["regel"]["R1_grundrate_im_prompt"]["dann"]
    assert "Base rate: of {n} resolved yes/no questions in past FutureEval seasons, {p} % resolved Yes." in vorab
    assert "Weigh this before the evidence, and move away from it only for clear reasons." in vorab
    zusatz = REGEL["regel"]["R1_grundrate_im_prompt"]["zusatz_frist"]
    assert "For questions resolving within {a} to {b} days of opening it was {q} % ({m}" in zusatz


# ---------- Zaehlen ----------

def test_zaehlen_je_wettbewerb_und_zusammen():
    fragen = {FE[0]: saison(FE[0], 3, 7) + [zeile(FE[0], "annulled"), zeile(FE[0], None)], CUP[0]: saison(CUP[0], 1, 1)}
    ergebnis = aw.auswerten(fragen, REGEL)
    e = ergebnis["Z1_ja_anteil"][str(FE[0])]
    assert (e["gesehen"], e["ja"], e["nein"], e["annulliert_oder_mehrdeutig"], e["ohne_aufloesung"]) == (12, 3, 7, 1, 1)
    assert e["anteil_ja"] == 0.3
    assert ergebnis["Z1_ja_anteil"]["futureeval_zusammen"]["ja"] == 3
    assert ergebnis["Z1_ja_anteil"]["cup_zusammen"]["anteil_ja"] == 0.5
    assert ergebnis["Z1_ja_anteil"][str(FE[1])]["anteil_ja"] is None


def test_fristen():
    fragen = {FE[0]: saison(FE[0], 1, 3, tage=14.0) + saison(FE[0], 2, 2, tage=30) + saison(FE[0], 1, 0, tage=90.2)}
    z2 = aw.auswerten(fragen, REGEL)["Z2_nach_frist"]
    assert z2["bis_14"]["fragen"] == 4 and z2["bis_14"]["anteil_ja"] == 0.25
    assert z2["15_bis_60"]["fragen"] == 4 and z2["15_bis_60"]["anteil_ja"] == 0.5
    assert z2["ueber_60"]["fragen"] == 1 and z2["ueber_60"]["bis_tagen"] == 91


def test_gemeinschaft_nur_auskunft():
    fragen = {FE[0]: [zeile(FE[0], "yes", gemeinschaft=0.9), zeile(FE[0], "no", gemeinschaft=0.2)]}
    z3 = aw.auswerten(fragen, REGEL)["Z3_gemeinschaft"]
    assert z3["fragen"] == 2
    assert z3["brier_gemeinschaft"] == round((0.01 + 0.04) / 2, 4)
    assert z3["brier_fester_anteil"] == 0.25


def test_sichtbarkeit_laufend():
    fragen = {LAUFEND[0]: [zeile(LAUFEND[0], None), zeile(LAUFEND[0], None), zeile(LAUFEND[0], "no")]}
    z4 = aw.auswerten(fragen, REGEL)["Z4_sichtbarkeit"][str(LAUFEND[0])]
    assert z4 == {"name": "Herbst 2026", "gesehen": 3, "mit_aufloesung": 1}


# ---------- Regel R1 ----------

def _viele(ja_je_saison=20, nein_je_saison=40, tage=7.0):
    return {t: saison(t, ja_je_saison, nein_je_saison, tage) for t in FE}


def test_r1_erfuellt():
    ergebnis = aw.auswerten(_viele(), REGEL)
    zeile_text = aw.prompt_zeile(ergebnis, REGEL)
    assert zeile_text == (
        "Base rate: of 420 resolved yes/no questions in past FutureEval seasons, 33 % resolved Yes. "
        "Weigh this before the evidence, and move away from it only for clear reasons."
    )


def test_r1_zu_wenige_fragen():
    fragen = {t: saison(t, 10, 30) for t in FE}  # 280 Fragen
    assert aw.prompt_zeile(aw.auswerten(fragen, REGEL), REGEL) is None


def test_r1_anteil_in_der_mitte():
    ergebnis = aw.auswerten(_viele(ja_je_saison=27, nein_je_saison=33), REGEL)  # 45 %
    assert aw.prompt_zeile(ergebnis, REGEL) is None


def test_r1_grenze_genau_40_zaehlt():
    ergebnis = aw.auswerten(_viele(ja_je_saison=24, nein_je_saison=36), REGEL)  # genau 40 %
    assert aw.prompt_zeile(ergebnis, REGEL) is not None


def test_r1_saisons_uneinig():
    fragen = {t: saison(t, 5, 55) for t in FE[:4]}
    fragen.update({t: saison(t, 35, 25) for t in FE[4:]})  # 3 von 7 Saisons ueber 50 %
    ergebnis = aw.auswerten(fragen, REGEL)
    assert ergebnis["Z1_ja_anteil"]["futureeval_zusammen"]["anteil_ja"] < 0.4
    assert aw.prompt_zeile(ergebnis, REGEL) is None


def test_r1_kleine_saisons_zaehlen_nicht_mit():
    fragen = {t: saison(t, 20, 60) for t in FE[:5]}
    fragen.update({t: saison(t, 20, 5) for t in FE[5:]})  # unter 30 Fragen, zaehlen nicht fuer die Seite
    assert aw.prompt_zeile(aw.auswerten(fragen, REGEL), REGEL) is not None


def test_r1_hoher_anteil():
    ergebnis = aw.auswerten(_viele(ja_je_saison=40, nein_je_saison=20), REGEL)
    assert "67 % resolved Yes" in aw.prompt_zeile(ergebnis, REGEL)


def test_r1_frist_saetze():
    fragen = {}
    for t in FE:
        fragen[t] = saison(t, 2, 18, tage=7) + saison(t, 10, 10, tage=30) + saison(t, 8, 12, tage=120)
    ergebnis = aw.auswerten(fragen, REGEL)  # gesamt 140/420 = 33 %, kurz 10 %, mittel 50 %, lang 40 %
    text = aw.prompt_zeile(ergebnis, REGEL)
    assert "For questions resolving within 0 to 14 days of opening it was 10 % (140 questions)." in text
    assert "For questions resolving within 15 to 60 days of opening it was 50 % (140 questions)." in text
    assert "61 to" not in text  # nur 7 Punkte weg und hoechstens zwei Saetze
    assert text.index("0 to 14") < text.index("15 to 60")


def test_r1_hoechstens_zwei_saetze():
    fragen = {}
    for t in FE:
        fragen[t] = saison(t, 0, 20, tage=7) + saison(t, 20, 0, tage=30) + saison(t, 0, 20, tage=120)
    text = aw.prompt_zeile(aw.auswerten(fragen, REGEL), REGEL)
    assert text.count("For questions resolving") == 2


def test_prozent_rundet_halbe_nach_oben():
    assert aw._prozent(0.325) == 33 and aw._prozent(0.335) == 34 and aw._prozent(0.3349) == 33


# ---------- Abruf, ohne Netz ----------

class FalscherClient:
    def __init__(self):
        self.gefragt = []

    async def get_questions_matching_filter(self, api_filter, num_questions=None, error_if_question_target_missed=True):
        turnier = api_filter.allowed_tournaments[0]
        self.gefragt.append((turnier, api_filter.allowed_types, api_filter.group_question_mode, num_questions))
        if turnier == CUP[0]:
            raise RuntimeError("403 Forbidden Token geheim123")
        return [
            SimpleNamespace(
                id_of_post=turnier * 10, id_of_question=turnier * 10 + 1, open_time=START,
                scheduled_resolution_time=START + timedelta(days=3), actual_resolution_time=None,
                resolution_string="no", community_prediction_at_access_time=0.3,
                question_text="GEHEIMER FRAGETEXT", page_url="https://example.invalid/x",
            )
        ]


def test_zaehlen_mit_falschem_client(monkeypatch):
    monkeypatch.setenv("METACULUS_TOKEN", "geheim123")
    client = FalscherClient()
    ergebnis = asyncio.run(aw.zaehlen(REGEL, client=client))
    assert len(client.gefragt) == len(FE) + len(CUP) + len(LAUFEND)
    assert all(t == ["binary"] and g == "exclude" and n == 5000 for _, t, g, n in client.gefragt)
    assert str(CUP[0]) in ergebnis["fehler"]
    assert "geheim123" not in json.dumps(ergebnis)
    text = json.dumps(ergebnis, ensure_ascii=False)
    assert "GEHEIMER FRAGETEXT" not in text and "example.invalid" not in text
    assert all("gemeinschaft" not in z for z in ergebnis["fragen"])
    assert set(ergebnis["fragen"][0]) == {"post", "frage", "turnier", "geoeffnet", "geplant", "aufgeloest_am", "aufloesung"}
    assert ergebnis["Z1_ja_anteil"]["futureeval_zusammen"]["nein"] == len(FE)
    assert ergebnis["Z3_gemeinschaft"]["fragen"] == len(FE)
    assert ergebnis["R1_prompt_zeile"] is None
    md = aw.zusammenfassung(ergebnis)
    assert "Regel R1 nicht erfüllt" in md and "Fehler:" in md


def test_ohne_token_bricht_ab(monkeypatch, capsys):
    monkeypatch.delenv("METACULUS_TOKEN", raising=False)
    assert aw.main(["zaehlen", "--json", "/tmp/x.json", "--md", "/tmp/x.md"]) == 1


def test_prompt_zeile_befehl(tmp_path, capsys):
    pfad = tmp_path / "e.json"
    pfad.write_text(json.dumps(aw.auswerten(_viele(), REGEL)), encoding="utf-8")
    assert aw.main(["prompt_zeile", str(pfad)]) == 0
    assert "Base rate: of 420" in capsys.readouterr().out


# ---------- Workflow ----------

def test_workflow_nur_von_hand_und_ohne_modellschluessel():
    text = (ORDNER / ".github" / "workflows" / "alte_wettbewerbe.yaml").read_text(encoding="utf-8")
    daten = yaml.safe_load(text)
    ausloeser = daten.get("on", daten.get(True))
    assert list(ausloeser) == ["workflow_dispatch"]
    assert "METACULUS_TOKEN: ${{ secrets.METACULUS_TOKEN }}" in text
    for schluessel in ("OPENROUTER", "ASKNEWS", "OPENAI", "ANTHROPIC"):
        assert schluessel not in text
    assert "refs/heads/berichte" in text and "alte_wettbewerbe/" in text
