"""Tests fuer prognose_bot.py. Ohne Netz und ohne Schluessel."""

import asyncio
import math
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import prognose_bot as pb  # noqa: E402


def test_logodds_mittel_gleiche_werte():
    assert pb.logodds_mittel([0.3, 0.3, 0.3]) == pytest.approx(0.3)


def test_logodds_mittel_symmetrisch():
    assert pb.logodds_mittel([0.2, 0.8]) == pytest.approx(0.5)


def test_logodds_mittel_rechnet_in_logodds():
    werte = [0.1, 0.5, 0.9, 0.6, 0.7]
    erwartet = 1 / (1 + math.exp(-sum(math.log(p / (1 - p)) for p in werte) / len(werte)))
    assert pb.logodds_mittel(werte) == pytest.approx(erwartet)


def test_logodds_mittel_begrenzt():
    # 2 bis 98 % seit VORAB_uebernahmen.yaml (vorher 1 bis 99 %)
    assert pb.logodds_mittel([0.0, 0.0]) == pytest.approx(0.02)
    assert pb.logodds_mittel([1.0]) == pytest.approx(0.98)
    assert pb.logodds_mittel([0.015]) == pytest.approx(0.02)


def test_logodds_mittel_leer():
    with pytest.raises(ValueError):
        pb.logodds_mittel([])


def test_bot_aktiv(monkeypatch):
    monkeypatch.delenv("BOT_AKTIV", raising=False)
    assert pb.bot_aktiv() is False
    monkeypatch.setenv("BOT_AKTIV", "nein")
    assert pb.bot_aktiv() is False
    monkeypatch.setenv("BOT_AKTIV", " Ja ")
    assert pb.bot_aktiv() is True


def test_llms_aus_umgebung(monkeypatch):
    for name in ("BOT_MODELL", "BOT_MODELL_KLEIN", "BOT_RECHERCHE"):
        monkeypatch.delenv(name, raising=False)
    assert pb.llms_aus_umgebung() is None
    monkeypatch.setenv("BOT_MODELL", "anbieter/modell-gross")
    monkeypatch.setenv("BOT_MODELL_KLEIN", "anbieter/modell-klein")
    monkeypatch.setenv("BOT_RECHERCHE", "no_research")
    llms = pb.llms_aus_umgebung()
    assert llms["default"].model == "anbieter/modell-gross"
    assert llms["parser"] == "anbieter/modell-klein"
    assert llms["summarizer"] == "anbieter/modell-klein"
    assert llms["researcher"] == "no_research"


@pytest.mark.parametrize("datei", ["prognose_bot.py", "quellen.py", "kalibrierung_rechnen.py"])
def test_kein_modellname_im_code(datei):
    text = (Path(__file__).resolve().parents[1] / datei).read_text(encoding="utf-8").lower()
    for wort in ("gpt", "claude", "gemini", "grok", "sonnet", "opus", "haiku", "llama", "qwen"):
        assert wort not in text, wort


def test_turnier_ohne_freigabe_laeuft_nicht(monkeypatch, capsys):
    monkeypatch.delenv("BOT_AKTIV", raising=False)
    monkeypatch.setattr(sys, "argv", ["prognose_bot.py", "--mode", "tournament"])

    def nie(*a, **k):
        raise AssertionError("darf ohne Freigabe nicht laufen")

    monkeypatch.setattr(pb, "check_environment", nie)
    monkeypatch.setattr(pb, "baue_bot", nie)
    assert pb.main() == 0
    assert "BOT_AKTIV" in capsys.readouterr().out


def test_aggregation_ja_nein_nutzt_logodds(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "nur-fuer-den-test")
    monkeypatch.setenv("METACULUS_TOKEN", "nur-fuer-den-test")
    bot = pb.baue_bot(abgeben=False)
    frage = pb.BinaryQuestion.model_construct(question_text="Test?")
    werte = [0.1, 0.2, 0.9]
    ergebnis = asyncio.run(bot._aggregate_predictions(werte, frage))
    assert ergebnis == pytest.approx(pb.logodds_mittel(werte))
    assert ergebnis != pytest.approx(0.2)  # Median waere 0,2


def test_bot_einstellungen(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "nur-fuer-den-test")
    monkeypatch.setenv("METACULUS_TOKEN", "nur-fuer-den-test")
    bot = pb.baue_bot(abgeben=False)
    assert bot.predictions_per_research_report == 5
    assert bot.skip_previously_forecasted_questions is True
    assert bot.publish_reports_to_metaculus is False


# ---------- Lernschleife ----------

def test_lehren_aus_ohne_schalter(monkeypatch):
    monkeypatch.delenv("BOT_LEHREN", raising=False)
    assert pb.lehren_an() is False
    assert pb.PrognoseBot._lehren_abschnitt() == ""


def test_lehren_datei_im_repo_ist_lesbar_und_leer():
    assert pb.lade_lehren() == ""
    assert pb.lade_faktor() == 1.0


def test_lehren_werden_gelesen(tmp_path):
    datei = tmp_path / "LEHREN.md"
    datei.write_text(
        "Kopf\n<!-- LEHREN START -->\n<!-- Kommentar -->\n- Lesson one. (Belege 1, 2, 3, 2027-02-01)\n"
        "- Lesson two.\n<!-- LEHREN ENDE -->\nFuss\n",
        encoding="utf-8",
    )
    text = pb.lade_lehren(datei)
    assert text.splitlines() == ["- Lesson one. (Belege 1, 2, 3, 2027-02-01)", "- Lesson two."]


def test_lehren_ohne_markierung_fehler(tmp_path):
    datei = tmp_path / "LEHREN.md"
    datei.write_text("- ohne Markierung\n", encoding="utf-8")
    with pytest.raises(ValueError):
        pb.lade_lehren(datei)


def test_lehren_zu_lang_fehler(tmp_path):
    datei = tmp_path / "LEHREN.md"
    datei.write_text("<!-- LEHREN START -->\n- " + "x" * 5000 + "\n<!-- LEHREN ENDE -->\n", encoding="utf-8")
    with pytest.raises(ValueError):
        pb.lade_lehren(datei)


def test_lehren_im_prompt_nur_mit_schalter(monkeypatch):
    monkeypatch.setattr(pb, "lade_lehren", lambda *a, **k: "- Lesson one.")
    monkeypatch.setenv("BOT_LEHREN", "ja")
    assert "- Lesson one." in pb.PrognoseBot._lehren_abschnitt()
    monkeypatch.setenv("BOT_LEHREN", "nein")
    assert pb.PrognoseBot._lehren_abschnitt() == ""


def test_faktor_grenzen(tmp_path):
    datei = tmp_path / "k.yaml"
    datei.write_text("faktor: 1.3\n", encoding="utf-8")
    assert pb.lade_faktor(datei) == pytest.approx(1.3)
    datei.write_text("faktor: 3\n", encoding="utf-8")
    with pytest.raises(ValueError):
        pb.lade_faktor(datei)


def test_kalibriert():
    werte = [0.6, 0.7, 0.8]
    p = pb.logodds_mittel(werte)
    assert pb.gemittelt_und_kalibriert(werte, 1.0) == pytest.approx(p)
    mutiger = pb.gemittelt_und_kalibriert(werte, 1.5)
    vorsichtiger = pb.gemittelt_und_kalibriert(werte, 0.7)
    assert vorsichtiger < p < mutiger
    z = 1.5 * math.log(p / (1 - p))
    assert mutiger == pytest.approx(1 / (1 + math.exp(-z)))


def test_aggregation_erster_bot_ignoriert_faktor(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "nur-fuer-den-test")
    monkeypatch.setenv("METACULUS_TOKEN", "nur-fuer-den-test")
    monkeypatch.delenv("BOT_LEHREN", raising=False)
    monkeypatch.setattr(pb, "lade_faktor", lambda *a, **k: 2.0)
    bot = pb.baue_bot(abgeben=False)
    frage = pb.BinaryQuestion.model_construct(question_text="Test?")
    werte = [0.6, 0.7, 0.8]
    assert asyncio.run(bot._aggregate_predictions(werte, frage)) == pytest.approx(pb.logodds_mittel(werte))
    monkeypatch.setenv("BOT_LEHREN", "ja")
    assert asyncio.run(bot._aggregate_predictions(werte, frage)) == pytest.approx(pb.gemittelt_und_kalibriert(werte, 2.0))


def test_cup_ohne_freigabe_laeuft_nicht(monkeypatch, capsys):
    monkeypatch.delenv("CUP_AKTIV", raising=False)
    monkeypatch.setattr(sys, "argv", ["prognose_bot.py", "--mode", "metaculus_cup"])

    def nie(*a, **k):
        raise AssertionError("darf ohne Freigabe nicht laufen")

    monkeypatch.setattr(pb, "check_environment", nie)
    monkeypatch.setattr(pb, "baue_bot", nie)
    assert pb.main() == 0
    assert "CUP_AKTIV" in capsys.readouterr().out
