"""
Prognose-Bot fuer den Metaculus-Wettbewerb FutureEval.

Baut auf der Vorlage von Metaculus auf (main.py, Klasse FallTemplateBot2026) und aendert nur drei Dinge:

1. Ja/Nein-Fragen bekommen unseren Ablauf aus dem Prognose-Buch: zuerst die Aufloesungsregel genau lesen, dann eine
   Grundrate aus einer Vergleichsgruppe, dann die Lage, und von der Grundrate nur in kleinen, begruendeten Schritten
   abweichen.
2. Die fuenf Schaetzungen je Ja/Nein-Frage werden in Log-Odds gemittelt statt mit dem Median.
3. Die Modelle kommen nur aus Umgebungsvariablen (Repository-Variablen bei GitHub), nie aus dem Code.

Alles andere (Recherche, Mehrfachauswahl, Zahlenfragen, Abgabe, Kommentare) bleibt wie in der Vorlage.
Was als Test zaehlt, steht in VORAB_metaculus_bot.yaml.

Lernschleife (VORAB_lernschleife.yaml): Nur wenn BOT_LEHREN = ja, liest der Bot die Lehren aus eigenen Fehlern
(lehren/LEHREN.md) und den Kalibrier-Faktor (lehren/kalibrierung.yaml). Beide Dateien aendern sich nur per PR.
Der erste Bot im Wettbewerb laeuft ohne sie.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import math
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

import yaml

from main import FallTemplateBot2026  # laedt auch .env und stellt laute Bibliotheken leise
from bot_helpers import check_environment, print_run_summary_banner, print_startup_banner
from forecasting_tools import (
    BinaryQuestion,
    GeneralLlm,
    MetaculusClient,
    MetaculusQuestion,
    ReasonedPrediction,
    clean_indents,
)

logger = logging.getLogger(__name__)

GRENZE_UNTEN = 0.01
GRENZE_OBEN = 0.99
SCHAETZUNGEN_JE_FRAGE = 5


def logodds_mittel(werte: list[float]) -> float:
    """Mittel in Log-Odds, vorher und nachher auf 1 bis 99 % begrenzt. Wie E3 im Prognose-Buch."""
    if not werte:
        raise ValueError("keine Schaetzung zum Mitteln")
    begrenzt = [min(GRENZE_OBEN, max(GRENZE_UNTEN, float(w))) for w in werte]
    logits = [math.log(p / (1 - p)) for p in begrenzt]
    mittel = sum(logits) / len(logits)
    p = 1 / (1 + math.exp(-mittel))
    return min(GRENZE_OBEN, max(GRENZE_UNTEN, p))


def llms_aus_umgebung() -> dict[str, str | GeneralLlm] | None:
    """Modelle aus BOT_MODELL, BOT_MODELL_KLEIN und BOT_RECHERCHE. Fehlt eine, nimmt die Vorlage ihren Standard."""
    llms: dict[str, str | GeneralLlm] = {}
    haupt = os.getenv("BOT_MODELL", "").strip()
    klein = os.getenv("BOT_MODELL_KLEIN", "").strip()
    recherche = os.getenv("BOT_RECHERCHE", "").strip()
    if haupt:
        llms["default"] = GeneralLlm(model=haupt, temperature=0.3, timeout=120, allowed_tries=2)
    if klein:
        llms["parser"] = klein
        llms["summarizer"] = klein
    if recherche:
        llms["researcher"] = recherche
    return llms or None


def bot_aktiv() -> bool:
    """Wettbewerbs-Laeufe nur, wenn die Repository-Variable BOT_AKTIV genau 'ja' ist."""
    return os.getenv("BOT_AKTIV", "").strip().lower() == "ja"


ORDNER = Path(__file__).resolve().parent
LEHREN_DATEI = ORDNER / "lehren" / "LEHREN.md"
KALIBRIER_DATEI = ORDNER / "lehren" / "kalibrierung.yaml"
LEHREN_START = "<!-- LEHREN START -->"
LEHREN_ENDE = "<!-- LEHREN ENDE -->"
LEHREN_MAX_ZEICHEN = 4000
FAKTOR_GRENZEN = (0.5, 2.0)


def lehren_an() -> bool:
    """Lehren und Kalibrier-Faktor nur, wenn BOT_LEHREN genau 'ja' ist (zweiter Bot, Uebung)."""
    return os.getenv("BOT_LEHREN", "").strip().lower() == "ja"


def lade_lehren(pfad: Path = LEHREN_DATEI) -> str:
    """Text zwischen den Markierungen in LEHREN.md, ohne Kommentarzeilen. Leer, wenn es keine Lehren gibt."""
    if not pfad.exists():
        return ""
    text = pfad.read_text(encoding="utf-8")
    if LEHREN_START not in text or LEHREN_ENDE not in text:
        raise ValueError(f"{pfad.name}: Markierungen fehlen")
    innen = text.split(LEHREN_START, 1)[1].split(LEHREN_ENDE, 1)[0]
    zeilen = [z.rstrip() for z in innen.splitlines() if z.strip() and not z.strip().startswith("<!--")]
    ergebnis = "\n".join(zeilen).strip()
    if len(ergebnis) > LEHREN_MAX_ZEICHEN:
        raise ValueError(f"{pfad.name}: mehr als {LEHREN_MAX_ZEICHEN} Zeichen Lehren")
    return ergebnis


def lade_faktor(pfad: Path = KALIBRIER_DATEI) -> float:
    """Kalibrier-Faktor fuer die Log-Odds aus kalibrierung.yaml, 1,0 heisst unveraendert."""
    if not pfad.exists():
        return 1.0
    daten = yaml.safe_load(pfad.read_text(encoding="utf-8")) or {}
    faktor = float(daten.get("faktor", 1.0))
    unten, oben = FAKTOR_GRENZEN
    if not unten <= faktor <= oben:
        raise ValueError(f"{pfad.name}: faktor {faktor} ausserhalb {unten} bis {oben}")
    return faktor


def gemittelt_und_kalibriert(werte: list[float], faktor: float) -> float:
    """Log-Odds-Mittel, danach die Log-Odds mal faktor, wieder auf 1 bis 99 % begrenzt."""
    p = logodds_mittel(werte)
    if faktor == 1.0:
        return p
    z = faktor * math.log(p / (1 - p))
    return min(GRENZE_OBEN, max(GRENZE_UNTEN, 1 / (1 + math.exp(-z))))


class PrognoseBot(FallTemplateBot2026):
    """Vorlage plus Grundrate zuerst und Log-Odds-Mittel bei Ja/Nein-Fragen."""

    async def _run_forecast_on_binary(
        self, question: BinaryQuestion, research: str
    ) -> ReasonedPrediction[float]:
        heute = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        prompt = clean_indents(
            f"""
            You are a careful, well-calibrated forecaster. Your score depends only on accuracy.

            Question:
            {question.question_text}

            Background:
            {question.background_info}

            The outcome is decided only by these criteria, which have not yet been satisfied:
            {question.resolution_criteria}

            {question.fine_print}

            Your research assistant says:
            {research}

            Today is {heute} (UTC).

            Work through these steps in order and write each one down:
            (1) Resolution: restate exactly what must happen for YES, by when, and which source decides. Note any
                technicality that could make the question resolve differently from what the headline suggests.
            (2) Time left until the outcome is known.
            (3) Outside view: name one reference class of similar past situations and estimate how often the YES
                outcome happened within a comparable time window. Give this base rate as a number.
            (4) Status quo: what happens if nothing changes from today.
            (5) Inside view: list the strongest dated evidence for YES and for NO from the research. Starting from
                the base rate, move in modest steps and say how far each piece of evidence moves you and why.
            (6) Check: is your final number more extreme than the evidence justifies? Stay away from 0 % and 100 %
                unless the outcome is already determined.
            {self._get_conditional_disclaimer_if_necessary(question)}
            {self._lehren_abschnitt()}
            The last thing you write is your final answer as: "Probability: ZZ%", 0-100
            """
        )
        return await self._binary_prompt_to_forecast(question, prompt)

    @staticmethod
    def _lehren_abschnitt() -> str:
        if not lehren_an():
            return ""
        lehren = lade_lehren()
        if not lehren:
            return ""
        return (
            "Lessons from your own resolved forecasts. They are general rules, not facts about this question. "
            "Apply a lesson only where it clearly fits:\n" + lehren + "\n"
        )

    async def _aggregate_predictions(self, predictions, question: MetaculusQuestion):
        if isinstance(question, BinaryQuestion) and predictions and all(
            isinstance(p, (int, float)) for p in predictions
        ):
            faktor = lade_faktor() if lehren_an() else 1.0
            return gemittelt_und_kalibriert([float(p) for p in predictions], faktor)
        return await super()._aggregate_predictions(predictions, question)


def baue_bot(abgeben: bool) -> PrognoseBot:
    return PrognoseBot(
        research_reports_per_question=1,
        predictions_per_research_report=SCHAETZUNGEN_JE_FRAGE,
        use_research_summary_to_forecast=False,
        publish_reports_to_metaculus=abgeben,
        folder_to_save_reports_to=None,
        skip_previously_forecasted_questions=True,
        extra_metadata_in_explanation=True,
        llms=llms_aus_umgebung(),
    )


TURNIER_SEITEN = {
    "tournament": "https://www.metaculus.com/futureeval/",
    "metaculus_cup": "https://www.metaculus.com/tournament/metaculus-cup-fall-2026/",
    "test_questions": "https://www.metaculus.com/tournament/bot-testing-area/",
}


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s")
    parser = argparse.ArgumentParser(description="Prognose-Bot fuer Metaculus FutureEval")
    parser.add_argument("--mode", choices=["tournament", "metaculus_cup", "test_questions"], default="test_questions")
    parser.add_argument("--ohne-abgabe", action="store_true", help="rechnen, aber nichts an Metaculus schicken")
    args = parser.parse_args()
    modus: Literal["tournament", "metaculus_cup", "test_questions"] = args.mode

    if modus == "tournament" and not bot_aktiv():
        print("BOT_AKTIV ist nicht 'ja'. Kein Wettbewerbs-Lauf. Das ist gewollt bis zum Saisonstart.")
        return 0
    if modus == "metaculus_cup" and os.getenv("CUP_AKTIV", "").strip().lower() != "ja":
        print("CUP_AKTIV ist nicht 'ja'. Keine Uebung im Metaculus Cup.")
        return 0

    check_environment(strict=True)
    abgeben = not args.ohne_abgabe
    print_startup_banner(modus, will_publish=abgeben)
    modell = os.getenv("BOT_MODELL", "").strip() or "Standard der Vorlage"
    print(f"Modell laut BOT_MODELL: {modell}. Schaetzungen je Frage: {SCHAETZUNGEN_JE_FRAGE}.")
    if lehren_an():
        anzahl = sum(1 for z in lade_lehren().splitlines() if z.lstrip().startswith("- "))
        print(f"Lernschleife an: {anzahl} Lehren, Kalibrier-Faktor {lade_faktor()}.")
    else:
        print("Lernschleife aus (erster Bot, unveraendert).")

    bot = baue_bot(abgeben)
    client = MetaculusClient()
    if modus == "tournament":
        berichte = asyncio.run(bot.forecast_on_tournament(client.CURRENT_AI_COMPETITION_ID, return_exceptions=True))
        berichte += asyncio.run(bot.forecast_on_tournament(client.CURRENT_MINIBENCH_ID, return_exceptions=True))
    elif modus == "metaculus_cup":
        # Uebung: eine Schaetzung je Frage, kein Nachschaetzen, damit das Guthaben reicht
        berichte = asyncio.run(bot.forecast_on_tournament(client.CURRENT_METACULUS_CUP_ID, return_exceptions=True))
    else:
        bot.skip_previously_forecasted_questions = False
        berichte = asyncio.run(bot.forecast_on_tournament("bot-testing-area", return_exceptions=True))

    bot.log_report_summary(berichte)
    print_run_summary_banner(berichte, will_publish=abgeben, tournament_url=TURNIER_SEITEN.get(modus))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
