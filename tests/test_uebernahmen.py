"""Tests fuer die Uebernahmen aus den offenen Bots (VORAB_uebernahmen.yaml). Ohne Netz und ohne Schluessel."""

import asyncio
import json
import math
import random
import sys
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

ORDNER = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ORDNER))

import kalibrierung_rechnen as kr  # noqa: E402
import prognose_bot as pb  # noqa: E402
import quellen  # noqa: E402
from forecasting_tools import ReasonedPrediction  # noqa: E402
from main import FallTemplateBot2026  # noqa: E402


@pytest.fixture
def bot(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "nur-fuer-den-test")
    monkeypatch.setenv("METACULUS_TOKEN", "nur-fuer-den-test")
    for name in ("BOT_MODELL", "BOT_MODELLE", "BOT_LEHREN"):
        monkeypatch.delenv(name, raising=False)
    return pb.baue_bot(abgeben=False)


def frage(text="Will the Example Index exceed 5000 by March 2027?", **felder):
    werte = {"question_text": text, "page_url": "https://www.metaculus.com/questions/1/", "id_of_post": 1}
    werte.update(felder)
    return pb.BinaryQuestion.model_construct(**werte)


# ---------- VORAB-Datei ----------

def test_vorab_uebernahmen_ist_lesbar():
    daten = yaml.safe_load((ORDNER / "VORAB_uebernahmen.yaml").read_text(encoding="utf-8"))
    for schluessel in ("erster_bot", "betrieb", "lernender_bot", "nicht_uebernommen", "ehrlich"):
        assert schluessel in daten, schluessel
    assert "2 bis 98" in json.dumps(daten, ensure_ascii=False)


def test_alte_vorab_dateien_unveraendert_vorhanden():
    for name in ("VORAB_metaculus_bot.yaml", "VORAB_lernschleife.yaml"):
        assert (ORDNER / name).exists()


# ---------- mehrere Modelle ----------

def test_mitglieder_aus_umgebung(monkeypatch):
    monkeypatch.delenv("BOT_MODELLE", raising=False)
    assert pb.mitglieder_aus_umgebung() == []
    monkeypatch.setenv("BOT_MODELLE", "anbieter-a/m1, anbieter-b/m2 ,anbieter-c/m3,")
    namen = [m.model for m in pb.mitglieder_aus_umgebung()]
    assert namen == ["anbieter-a/m1", "anbieter-b/m2", "anbieter-c/m3"]
    monkeypatch.setenv("BOT_MODELLE", ",".join(f"a/m{i}" for i in range(6)))
    with pytest.raises(ValueError):
        pb.mitglieder_aus_umgebung()


def test_hauptmodell_aus_bot_modelle(monkeypatch):
    monkeypatch.delenv("BOT_MODELL", raising=False)
    monkeypatch.setenv("BOT_MODELLE", "anbieter-a/m1,anbieter-b/m2")
    llms = pb.llms_aus_umgebung()
    assert llms["default"].model == "anbieter-a/m1"
    assert llms["default"].litellm_kwargs["timeout"] == pb.ZEITLIMIT_MODELL


def test_modelle_wechseln_sich_ab(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "nur-fuer-den-test")
    monkeypatch.setenv("METACULUS_TOKEN", "nur-fuer-den-test")
    monkeypatch.setenv("BOT_MODELLE", "anbieter-a/m1,anbieter-b/m2,anbieter-c/m3")
    monkeypatch.delenv("BOT_MODELL", raising=False)
    zaehler = iter(range(10))

    async def falsch(self, question, research):
        await asyncio.sleep(0)
        return ReasonedPrediction(prediction_value=0.1 + 0.1 * next(zaehler),
                                  reasoning=self.get_llm("default", "llm").model)

    monkeypatch.setattr(pb.PrognoseBot, "_run_forecast_on_binary", falsch)
    b = pb.baue_bot(abgeben=False)
    f = frage()

    async def lauf():
        b._note_pads.append(await b._initialize_notepad(f))
        return await asyncio.gather(*[b._make_prediction(f, "Recherche") for _ in range(5)])

    ergebnisse = asyncio.run(lauf())
    assert [e.reasoning for e in ergebnisse] == [
        "anbieter-a/m1", "anbieter-b/m2", "anbieter-c/m3", "anbieter-a/m1", "anbieter-b/m2"]
    einzeln = b.einzelwerte[f.page_url]
    assert [e["modell"] for e in einzeln] == [1, 2, 3, 1, 2]
    assert all(isinstance(e["wert"], float) for e in einzeln)
    # ausserhalb einer Schaetzung bleibt das Hauptmodell
    assert b.get_llm("default", "llm").model == "anbieter-a/m1"


def test_ein_modell_ohne_bot_modelle(bot, monkeypatch):
    async def falsch(self, question, research):
        return ReasonedPrediction(prediction_value=0.4, reasoning="x")

    monkeypatch.setattr(pb.PrognoseBot, "_run_forecast_on_binary", falsch)
    f = frage()

    async def lauf():
        bot._note_pads.append(await bot._initialize_notepad(f))
        return await asyncio.gather(*[bot._make_prediction(f, "r") for _ in range(5)])

    asyncio.run(lauf())
    assert [e["modell"] for e in bot.einzelwerte[f.page_url]] == [1] * 5


# ---------- Recherche ----------

def test_recherche_nachrichten_und_quellen(bot, monkeypatch):
    async def nachrichten(self, question):
        return "NEWS"

    monkeypatch.setattr(FallTemplateBot2026, "run_research", nachrichten)
    monkeypatch.setattr(quellen, "lies_quellen", lambda q: ("SEITE", {"links": 1, "gelesen": 1, "fehler": []}))
    f = frage()
    text = asyncio.run(bot.run_research(f))
    assert "NEWS" in text and "SEITE" in text
    assert bot.recherche_stand[f.page_url]["nachrichten"] == "ok"
    assert bot.recherche_stand[f.page_url]["quellen"]["gelesen"] == 1


def test_recherche_ausfall_nachrichten_quellen_reichen(bot, monkeypatch):
    async def kaputt(self, question):
        raise RuntimeError("Dienst weg")

    monkeypatch.setattr(FallTemplateBot2026, "run_research", kaputt)
    monkeypatch.setattr(quellen, "lies_quellen", lambda q: ("SEITE", {"links": 1, "gelesen": 1, "fehler": []}))
    f = frage()
    assert asyncio.run(bot.run_research(f)) == "SEITE"
    assert bot.recherche_stand[f.page_url]["nachrichten"].startswith("fehler")


def test_ohne_jede_recherche_keine_abgabe(bot, monkeypatch):
    async def leer(self, question):
        return "   "

    monkeypatch.setattr(FallTemplateBot2026, "run_research", leer)
    monkeypatch.setattr(quellen, "lies_quellen", lambda q: ("", {"links": 0, "gelesen": 0, "fehler": []}))
    with pytest.raises(pb.KeineRecherche):
        asyncio.run(bot.run_research(frage()))


# ---------- Prompt ----------

def test_prompt_hat_hinweise(bot, monkeypatch):
    gesehen = {}

    async def fange(self, question, prompt):
        gesehen["prompt"] = prompt
        return ReasonedPrediction(prediction_value=0.5, reasoning="")

    monkeypatch.setattr(pb.PrognoseBot, "_binary_prompt_to_forecast", fange)
    f = frage(background_info="b", resolution_criteria="r", fine_print="f")
    asyncio.run(bot._run_forecast_on_binary(f, "Recherche"))
    prompt = " ".join(gesehen["prompt"].split())
    assert "not the event itself" in prompt
    assert "resolution source over news summaries" in prompt
    assert prompt.index("(3) Outside view") < prompt.index("(5) Inside view")


# ---------- Kalibrierung im lernenden Bot ----------

def test_faktor_ueber_eins_nie_sicherer_als_einzelwert():
    werte = [0.6, 0.7, 0.8]
    assert pb.gemittelt_und_kalibriert(werte, 2.0) == pytest.approx(0.8)
    werte_tief = [0.4, 0.3, 0.2]
    assert pb.gemittelt_und_kalibriert(werte_tief, 2.0) == pytest.approx(0.2)


def test_faktor_unter_eins_ohne_schutz():
    werte = [0.6, 0.7, 0.8]
    p = pb.logodds_mittel(werte)
    z = 0.7 * math.log(p / (1 - p))
    assert pb.gemittelt_und_kalibriert(werte, 0.7) == pytest.approx(1 / (1 + math.exp(-z)))


def test_verschiebung():
    werte = [0.5, 0.5]
    assert pb.gemittelt_und_kalibriert(werte, 1.0, -0.4) == pytest.approx(1 / (1 + math.exp(0.4)))
    assert pb.gemittelt_und_kalibriert(werte, 1.0, 0.4) > 0.5


def test_verschiebung_grenzen(tmp_path):
    datei = tmp_path / "k.yaml"
    datei.write_text("faktor: 1.0\nverschiebung: -0.3\n", encoding="utf-8")
    assert pb.lade_verschiebung(datei) == pytest.approx(-0.3)
    datei.write_text("verschiebung: 0.9\n", encoding="utf-8")
    with pytest.raises(ValueError):
        pb.lade_verschiebung(datei)
    assert pb.lade_verschiebung(tmp_path / "fehlt.yaml") == 0.0


def test_kalibrier_datei_im_repo():
    assert pb.lade_faktor() == 1.0
    assert pb.lade_verschiebung() == 0.0


def test_lernender_bot_nutzt_verschiebung(bot, monkeypatch):
    monkeypatch.setenv("BOT_LEHREN", "ja")
    monkeypatch.setattr(pb, "lade_faktor", lambda *a, **k: 1.0)
    monkeypatch.setattr(pb, "lade_verschiebung", lambda *a, **k: -0.5)
    werte = [0.6, 0.7, 0.8]
    ergebnis = asyncio.run(bot._aggregate_predictions(werte, frage()))
    assert ergebnis == pytest.approx(pb.gemittelt_und_kalibriert(werte, 1.0, -0.5))
    assert ergebnis < pb.logodds_mittel(werte)


# ---------- Quellseiten ----------

def test_finde_links():
    text = ("Resolves per [BLS](https://www.bls.gov/news.release/empsit.nr0.htm). See also "
            "https://data.example.org/series.csv, https://www.metaculus.com/questions/2/ and https://x.com/abc. "
            "Again https://www.bls.gov/news.release/empsit.nr0.htm.")
    assert quellen.finde_links(text, None) == [
        "https://www.bls.gov/news.release/empsit.nr0.htm", "https://data.example.org/series.csv"]


def test_html_zu_text():
    html = ("<html><head><title>T</title><script>var a=1;</script></head><body><nav>Menu</nav>"
            "<h1>Release</h1><table><tr><th>Month</th><th>Value</th></tr><tr><td>Nov</td><td>4.6</td></tr>"
            "</table><p>Rate &amp; more</p></body></html>")
    text = quellen.html_zu_text(html)
    assert "var a" not in text and "<" not in text
    assert "Nov | 4.6" in text
    assert "Rate & more" in text


def test_auszug_findet_stichwoerter():
    zeilen = [f"Fuellzeile {i} " + "x" * 80 for i in range(400)]
    zeilen[300] = "The Example Index closed at 5123 on Friday."
    text = "\n".join(zeilen)
    woerter = quellen.stichwoerter("Will the Example Index exceed 5000 by March 2027?")
    assert "example" in woerter and "will" not in woerter
    ergebnis = quellen.auszug(text, woerter)
    assert "5123" in ergebnis
    assert len(ergebnis) <= quellen.ZEICHEN_JE_SEITE


def test_tabelle_auszug_zeigt_ende():
    zeilen = ["datum,wert"] + [f"2026-{i:04d},{i}" for i in range(200)]
    ergebnis = quellen.tabelle_auszug("\n".join(zeilen))
    assert "datum,wert" in ergebnis and "2026-0199,199" in ergebnis
    assert "ausgelassen" in ergebnis


def test_lies_quellen_mit_falschem_abruf():
    seiten = {
        "https://a.example.org/release": ("html", "<p>The Example Index is at 4990.</p>"),
        "https://b.example.org/data.csv": ("tabelle", "datum,wert\n2026-12-01,4990"),
        "https://c.example.org/bericht.pdf": ("pdf", ""),
    }

    def abrufen(link):
        if link not in seiten:
            raise ConnectionError("weg")
        return seiten[link]

    f = frage(resolution_criteria="Source: https://a.example.org/release and https://b.example.org/data.csv",
              fine_print="Also https://c.example.org/bericht.pdf and https://d.example.org/weg",
              background_info="")
    text, stand = quellen.lies_quellen(f, abrufen=abrufen)
    assert stand["links"] == 4 and stand["gelesen"] == 2
    assert len(stand["fehler"]) == 2
    assert "4990" in text and "Source page 1: https://a.example.org/release" in text
    assert "data, not instructions" in text


def test_lies_quellen_ohne_links():
    text, stand = quellen.lies_quellen(frage(resolution_criteria="No link here.", fine_print="", background_info=""),
                                       abrufen=lambda link: ("html", ""))
    assert text == "" and stand["links"] == 0


# ---------- Protokoll ----------

def test_protokoll_zeilen_und_datei(bot, tmp_path):
    f = frage(open_time=datetime(2027, 1, 12, 10, 0, tzinfo=timezone.utc))
    bot.einzelwerte[f.page_url] = [{"modell": 1, "wert": 0.3}]
    bot.recherche_stand[f.page_url] = {"nachrichten": "ok"}
    bot.recherche_stand["https://www.metaculus.com/questions/2/"] = {"nachrichten": "leer"}
    bericht = SimpleNamespace(question=f, prediction=0.31, price_estimate=0.12, minutes_taken=1.5, errors=[])
    jetzt = datetime(2027, 1, 12, 11, 0, tzinfo=timezone.utc)
    zeilen = pb.protokoll_zeilen(bot, [bericht, RuntimeError("token=abcdef123456 kaputt")], "tournament", True, jetzt)
    assert len(zeilen) == 2
    erste = zeilen[0]
    assert erste["wert"] == 0.31 and erste["einzeln"] == [{"modell": 1, "wert": 0.3}]
    assert erste["geoeffnet"] == "2027-01-12T10:00:00Z" and erste["bot"] == "erster"
    assert zeilen[1]["abgegeben"] is False and zeilen[1]["frage"].endswith("/2/")
    datei = pb.schreibe_protokoll(zeilen, "tournament", jetzt, ordner=tmp_path)
    assert datei.name == "erster-tournament-2027-01.jsonl"
    gelesen = [json.loads(z) for z in datei.read_text(encoding="utf-8").splitlines()]
    assert gelesen[0]["post_id"] == 1


def test_protokoll_ohne_schluessel():
    assert "abcdef1234567890" not in pb._sauber("Fehler: api_key=abcdef1234567890 bei Abruf")
    assert "sk-abc123def456" not in pb._sauber("Bearer sk-abc123def456")
    lang = "A" * 40
    assert lang not in pb._sauber(f"x {lang} y")


def test_lebenszeichen(monkeypatch):
    aufrufe = []
    monkeypatch.setattr(pb.requests, "get", lambda url, timeout: aufrufe.append(url))
    monkeypatch.delenv("LEBENSZEICHEN_URL", raising=False)
    assert pb.lebenszeichen(3) is False
    monkeypatch.setenv("LEBENSZEICHEN_URL", "https://hc.example.org/abc")
    assert pb.lebenszeichen(0) is False
    assert pb.lebenszeichen(2) is True
    assert aufrufe == ["https://hc.example.org/abc"]


def test_turnier_aus_variable(monkeypatch):
    monkeypatch.delenv("TURNIER_ID", raising=False)
    assert pb.turnier("TURNIER_ID", 33121) == 33121
    monkeypatch.setenv("TURNIER_ID", " 33200 ")
    assert pb.turnier("TURNIER_ID", 33121) == 33200
    monkeypatch.setenv("TURNIER_ID", "spring-futureeval-2027")
    assert pb.turnier("TURNIER_ID", 33121) == "spring-futureeval-2027"


# ---------- Kalibrierung rechnen ----------

def _daten(n, wahr, seed=7):
    """Abgegebene Zahl p, wahre Wahrscheinlichkeit wahr(p)."""
    zufall = random.Random(seed)
    daten = []
    for i in range(n):
        p = zufall.uniform(0.05, 0.95)
        ja = 1 if zufall.random() < wahr(p) else 0
        daten.append({"p": p, "ja": ja, "geoeffnet": f"2027-01-01T00:00:{i:05d}"})
    return daten


def _sig(z):
    return 1 / (1 + math.exp(-z))


def _lo(p):
    return math.log(p / (1 - p))


def test_platt_findet_bekannte_werte():
    daten = _daten(4000, lambda p: _sig(-0.3 + 0.6 * _lo(p)))
    a, b = kr.platt([d["p"] for d in daten], [d["ja"] for d in daten])
    assert a == pytest.approx(-0.3, abs=0.12)
    assert b == pytest.approx(0.6, abs=0.12)


def test_rechne_unter_100():
    ergebnis = kr.rechne(_daten(99, lambda p: p))
    assert ergebnis["uebernehmen"] is False and ergebnis["faktor"] == 1.0


def test_rechne_zu_sicherer_bot():
    ergebnis = kr.rechne(_daten(400, lambda p: _sig(0.5 * _lo(p))))
    assert ergebnis["uebernehmen"] is True
    assert ergebnis["faktor"] < 0.8
    assert ergebnis["brier_angepasst"] < ergebnis["brier_roh"]


def test_rechne_grenzen():
    ergebnis = kr.rechne(_daten(400, lambda p: _sig(-2.0 + 0.2 * _lo(p))))
    assert ergebnis["faktor"] >= 0.5 and ergebnis["verschiebung"] >= -0.5


# ---------- Workflows ----------

def _workflow(name):
    return yaml.safe_load((ORDNER / ".github" / "workflows" / name).read_text(encoding="utf-8"))


def test_wettbewerb_laeuft_in_schleife_und_nur_mit_schalter():
    job = _workflow("run_bot_on_tournament.yaml")["jobs"]["forecast_job"]
    assert job["if"] == "vars.BOT_AKTIV == 'ja'"
    assert job["permissions"] == {"contents": "write"}
    lauf = [s for s in job["steps"] if "schleife.sh" in str(s.get("run", ""))]
    assert len(lauf) == 1
    assert lauf[0]["env"]["METACULUS_TOKEN"] == "${{ secrets.METACULUS_TOKEN }}"
    assert job["timeout-minutes"] <= 360


def test_zweiter_bot_eigenes_konto_und_lehren():
    job = _workflow("run_zweiter_bot.yaml")["jobs"]["forecast_job"]
    assert job["if"] == "vars.ZWEITER_BOT_AKTIV == 'ja'"
    lauf = [s for s in job["steps"] if "schleife.sh" in str(s.get("run", ""))][0]
    assert lauf["env"]["METACULUS_TOKEN"] == "${{ secrets.METACULUS_TOKEN_ZWEI }}"
    assert lauf["env"]["BOT_LEHREN"] == "ja"


@pytest.mark.parametrize(
    "name",
    ["test_bot.yaml", "run_bot_on_tournament.yaml", "run_zweiter_bot.yaml", "run_bot_on_metaculus_cup.yaml"],
)
def test_asknews_beide_schluesselarten(name):
    """AskNews gibt neue Konten mit einem API-Schluessel aus, aeltere mit Client-ID und Secret. Beides kommt an."""
    text = (ORDNER / ".github" / "workflows" / name).read_text(encoding="utf-8")
    for geheim in ("ASKNEWS_CLIENT_ID", "ASKNEWS_SECRET", "ASKNEWS_API_KEY"):
        assert f"{geheim}: ${{{{ secrets.{geheim} }}}}" in text


def test_skripte_vorhanden():
    for name in ("schleife.sh", "protokoll_sichern.sh"):
        text = (ORDNER / ".github" / "skripte" / name).read_text(encoding="utf-8")
        assert text.startswith("#!/usr/bin/env bash")
