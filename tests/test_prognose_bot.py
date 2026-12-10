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
    assert pb.logodds_mittel([0.0, 0.0]) == pytest.approx(0.01)
    assert pb.logodds_mittel([1.0]) == pytest.approx(0.99)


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


def test_kein_modellname_im_code():
    text = (Path(__file__).resolve().parents[1] / "prognose_bot.py").read_text(encoding="utf-8").lower()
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
