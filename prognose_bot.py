"""
Prognose-Bot fuer den Metaculus-Wettbewerb FutureEval.

Baut auf der Vorlage von Metaculus auf (main.py, Klasse FallTemplateBot2026) und aendert nur das Folgende:

1. Ja/Nein-Fragen bekommen unseren Ablauf aus dem Prognose-Buch: zuerst die Aufloesungsregel genau lesen, dann eine
   Grundrate aus einer Vergleichsgruppe, dann die Lage, und von der Grundrate nur in kleinen, begruendeten Schritten
   abweichen.
2. Die fuenf Schaetzungen je Ja/Nein-Frage werden in Log-Odds gemittelt statt mit dem Median und auf 2 bis 98 %
   begrenzt.
3. Die Modelle kommen nur aus Umgebungsvariablen (Repository-Variablen bei GitHub), nie aus dem Code. Mit BOT_MODELLE
   teilen sich bis zu fuenf Modelle die fuenf Schaetzungen.
4. Zur Recherche der Vorlage kommen die Quellseiten, die in der Frage stehen (quellen.py). Gibt es gar keine Recherche,
   gibt der Bot nichts ab und versucht es im naechsten Durchlauf wieder.
5. Jede Abgabe kommt mit allen Einzelschaetzungen und dem Stand der Recherche ins Protokoll (Ordner protokoll_neu,
   der Workflow legt es in den Zweig berichte).

Punkte 2 (2 bis 98 %), 3 (BOT_MODELLE), 4 und 5 kommen aus VORAB_uebernahmen.yaml (Auswertung der offenen Bots von
Metaculus, 10.12.2026). Alles andere (Mehrfachauswahl, Zahlenfragen, Abgabe, Kommentare) bleibt wie in der Vorlage.
Was als Test zaehlt, steht in VORAB_metaculus_bot.yaml.

Lernschleife (VORAB_lernschleife.yaml, Kalibrierung neu nach VORAB_uebernahmen.yaml): Nur wenn BOT_LEHREN = ja, liest
der Bot die Lehren aus eigenen Fehlern (lehren/LEHREN.md) und die Kalibrierung (lehren/kalibrierung.yaml). Beide
Dateien aendern sich nur per PR. Der erste Bot im Wettbewerb laeuft ohne sie.
"""

from __future__ import annotations

import argparse
import asyncio
import contextvars
import json
import logging
import math
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

import requests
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
import quellen

logger = logging.getLogger(__name__)

GRENZE_UNTEN = 0.02
GRENZE_OBEN = 0.98
SCHAETZUNGEN_JE_FRAGE = 5
ZEITLIMIT_MODELL = 300


def _begrenzt(p: float) -> float:
    return min(GRENZE_OBEN, max(GRENZE_UNTEN, float(p)))


def _logit(p: float) -> float:
    return math.log(p / (1 - p))


def _sigmoid(z: float) -> float:
    return 1 / (1 + math.exp(-z))


def logodds_mittel(werte: list[float]) -> float:
    """Mittel in Log-Odds, vorher und nachher auf 2 bis 98 % begrenzt."""
    if not werte:
        raise ValueError("keine Schaetzung zum Mitteln")
    logits = [_logit(_begrenzt(w)) for w in werte]
    return _begrenzt(_sigmoid(sum(logits) / len(logits)))


def _modell(name: str) -> GeneralLlm:
    return GeneralLlm(model=name, temperature=0.3, timeout=ZEITLIMIT_MODELL, allowed_tries=2)


def mitglieder_aus_umgebung() -> list[GeneralLlm]:
    """Modelle aus BOT_MODELLE (mit Komma getrennt). Leer heisst: alle fuenf Schaetzungen mit dem Hauptmodell."""
    namen = [n.strip() for n in os.getenv("BOT_MODELLE", "").split(",") if n.strip()]
    if len(namen) > SCHAETZUNGEN_JE_FRAGE:
        raise ValueError(f"BOT_MODELLE nennt {len(namen)} Modelle, hoechstens {SCHAETZUNGEN_JE_FRAGE}")
    return [_modell(n) for n in namen]


def llms_aus_umgebung() -> dict[str, str | GeneralLlm] | None:
    """Modelle aus BOT_MODELL (oder dem ersten aus BOT_MODELLE), BOT_MODELL_KLEIN und BOT_RECHERCHE.

    Fehlt eine, nimmt die Vorlage ihren Standard."""
    llms: dict[str, str | GeneralLlm] = {}
    haupt = os.getenv("BOT_MODELL", "").strip()
    mitglieder = [n.strip() for n in os.getenv("BOT_MODELLE", "").split(",") if n.strip()]
    klein = os.getenv("BOT_MODELL_KLEIN", "").strip()
    recherche = os.getenv("BOT_RECHERCHE", "").strip()
    if haupt or mitglieder:
        llms["default"] = _modell(haupt or mitglieder[0])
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
VERSCHIEBUNG_GRENZEN = (-0.5, 0.5)
PROTOKOLL_ORDNER = ORDNER / "protokoll_neu"


def lehren_an() -> bool:
    """Lehren und Kalibrierung nur, wenn BOT_LEHREN genau 'ja' ist (zweiter Bot, Uebung)."""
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


def _kalibrier_daten(pfad: Path) -> dict:
    if not pfad.exists():
        return {}
    return yaml.safe_load(pfad.read_text(encoding="utf-8")) or {}


def lade_faktor(pfad: Path = KALIBRIER_DATEI) -> float:
    """Kalibrier-Faktor fuer die Log-Odds aus kalibrierung.yaml, 1,0 heisst unveraendert."""
    faktor = float(_kalibrier_daten(pfad).get("faktor", 1.0))
    unten, oben = FAKTOR_GRENZEN
    if not unten <= faktor <= oben:
        raise ValueError(f"{pfad.name}: faktor {faktor} ausserhalb {unten} bis {oben}")
    return faktor


def lade_verschiebung(pfad: Path = KALIBRIER_DATEI) -> float:
    """Verschiebung der Log-Odds aus kalibrierung.yaml (VORAB_uebernahmen.yaml), 0,0 heisst unveraendert."""
    verschiebung = float(_kalibrier_daten(pfad).get("verschiebung", 0.0))
    unten, oben = VERSCHIEBUNG_GRENZEN
    if not unten <= verschiebung <= oben:
        raise ValueError(f"{pfad.name}: verschiebung {verschiebung} ausserhalb {unten} bis {oben}")
    return verschiebung


def gemittelt_und_kalibriert(werte: list[float], faktor: float, verschiebung: float = 0.0) -> float:
    """Log-Odds-Mittel, dann Log-Odds mal faktor plus verschiebung, wieder auf 2 bis 98 % begrenzt.

    Schutz (VORAB_uebernahmen.yaml): Ein Faktor ueber 1 macht die Zahl nie sicherer als die sicherste
    Einzelschaetzung."""
    p = logodds_mittel(werte)
    if faktor == 1.0 and verschiebung == 0.0:
        return p
    z = faktor * _logit(p)
    if faktor > 1.0:
        einzel = [_logit(_begrenzt(w)) for w in werte]
        z = min(max(z, min(einzel)), max(einzel))
    return _begrenzt(_sigmoid(z + verschiebung))


class KeineRecherche(RuntimeError):
    """Keine Recherche-Quelle hat etwas geliefert. Dann wird nicht geschaetzt."""


_MITGLIED: contextvars.ContextVar[tuple[int, GeneralLlm] | None] = contextvars.ContextVar("mitglied", default=None)


def _schluessel(frage) -> str:
    schluessel = str(getattr(frage, "page_url", None) or getattr(frage, "question_text", None) or id(frage))
    if getattr(frage, "question_ids_of_group", None):  # Unterfragen einer Gruppe teilen sich eine Adresse
        schluessel += f"#{getattr(frage, 'id_of_question', None)}"
    return schluessel


class PrognoseBot(FallTemplateBot2026):
    """Vorlage plus Grundrate zuerst, Quellseiten, mehrere Modelle und Log-Odds-Mittel bei Ja/Nein-Fragen."""

    def __init__(self, *args, mitglieder: list[GeneralLlm] | None = None, **kwargs):
        super().__init__(*args, **kwargs)
        self._mitglieder: list[GeneralLlm] = list(mitglieder or [])
        self._platz_zaehler: dict[str, int] = {}
        self.einzelwerte: dict[str, list[dict]] = {}
        self.recherche_stand: dict[str, dict] = {}

    # ---------- mehrere Modelle ----------

    def get_llm(self, purpose: str = "default", guarantee_type=None):
        mitglied = _MITGLIED.get()
        if purpose == "default" and mitglied is not None:
            llm = mitglied[1]
            return llm.model if guarantee_type == "string_name" else llm
        return super().get_llm(purpose, guarantee_type)

    async def _make_prediction(self, question: MetaculusQuestion, research: str):
        schluessel = _schluessel(question)
        platz = self._platz_zaehler.get(schluessel, 0)
        self._platz_zaehler[schluessel] = platz + 1
        mitglied_nr = (platz % len(self._mitglieder)) + 1 if self._mitglieder else 1
        marke = _MITGLIED.set((mitglied_nr, self._mitglieder[mitglied_nr - 1])) if self._mitglieder else None
        try:
            vorhersage = await super()._make_prediction(question, research)
        finally:
            if marke is not None:
                _MITGLIED.reset(marke)
        wert = vorhersage.prediction_value
        self.einzelwerte.setdefault(schluessel, []).append(
            {"modell": mitglied_nr, "wert": round(float(wert), 4) if isinstance(wert, (int, float)) else None}
        )
        return vorhersage

    # ---------- Recherche ----------

    async def run_research(self, question: MetaculusQuestion) -> str:
        stand: dict = {}
        teile: list[str] = []
        try:
            nachrichten = await super().run_research(question)
            stand["nachrichten"] = "ok" if (nachrichten or "").strip() else "leer"
        except Exception as fehler:  # ein Ausfall der Nachrichten soll die Quellseiten nicht verhindern
            nachrichten = ""
            stand["nachrichten"] = f"fehler {type(fehler).__name__}"
        if (nachrichten or "").strip():
            teile.append(nachrichten)
        try:
            seiten, stand["quellen"] = await asyncio.to_thread(quellen.lies_quellen, question)
        except Exception as fehler:
            seiten, stand["quellen"] = "", {"fehler": [type(fehler).__name__]}
        if seiten:
            teile.append(seiten)
        self.recherche_stand[_schluessel(question)] = stand
        if not teile:
            raise KeineRecherche("Keine Recherche-Quelle hat etwas geliefert. Keine Abgabe, naechster Durchlauf.")
        return "\n\n".join(teile)

    # ---------- Ja/Nein ----------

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
            (1) Resolution: restate exactly what must happen for YES, by when, and which source decides. Check the
                exact time window, units and definitions. An announcement, a proposal or a first step is not the
                event itself unless the criteria say so. Note any technicality that could make the question resolve
                differently from what the headline suggests.
            (2) Time left until the outcome is known, and the date of the latest figure from the deciding source.
            (3) Outside view: name one reference class of similar past situations and estimate how often the YES
                outcome happened within a comparable time window. Give this base rate as a number.
            (4) Status quo: what happens if nothing changes from today.
            (5) Inside view: list the strongest dated evidence for YES and for NO from the research. Prefer figures
                read directly from the resolution source over news summaries. Deadlines set by governments and
                organisations often slip, and claims that something is "expected soon" are weak evidence. Starting
                from the base rate, move in modest steps and say how far each piece of evidence moves you and why.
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
            if lehren_an():
                return gemittelt_und_kalibriert([float(p) for p in predictions], lade_faktor(), lade_verschiebung())
            return logodds_mittel([float(p) for p in predictions])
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
        mitglieder=mitglieder_aus_umgebung(),
    )


# ---------- Protokoll und Lebenszeichen ----------

_GEHEIM = re.compile(r"(sk-[A-Za-z0-9_\-]{6,}|[A-Za-z0-9_\-]{32,}|(?i:(token|key|secret|bearer)[=: ]+)\S+)")


def _sauber(text: str, laenge: int = 300) -> str:
    """Fehlertext ohne alles, was wie ein Schluessel aussieht. Das Protokoll ist oeffentlich."""
    return _GEHEIM.sub("***", str(text))[:laenge]


def _zeit(wert) -> str | None:
    if isinstance(wert, datetime):
        return wert.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return None


def _wert_fuers_protokoll(vorhersage) -> dict:
    if isinstance(vorhersage, (int, float)):
        return {"wert": round(float(vorhersage), 4)}
    try:
        roh = vorhersage.model_dump(mode="json")
        text = json.dumps(roh, ensure_ascii=False)
    except Exception:
        text = str(vorhersage)
    return {"wert_text": text[:1500]}


def protokoll_zeilen(bot: PrognoseBot, berichte: list, modus: str, abgeben: bool, jetzt: datetime) -> list[dict]:
    """Eine Zeile je Frage, die in diesem Durchlauf bearbeitet wurde, ob mit Abgabe oder ohne."""
    zeit = jetzt.strftime("%Y-%m-%dT%H:%M:%SZ")
    welcher = "lernender" if lehren_an() else "erster"
    zeilen: list[dict] = []
    erledigt: set[str] = set()
    for bericht in berichte:
        if isinstance(bericht, BaseException):
            continue
        frage = bericht.question
        schluessel = _schluessel(frage)
        erledigt.add(schluessel)
        zeile = {
            "zeit": zeit,
            "bot": welcher,
            "modus": modus,
            "frage": getattr(frage, "page_url", None),
            "post_id": getattr(frage, "id_of_post", None),
            "frage_id": getattr(frage, "id_of_question", None),
            "art": type(frage).__name__,
            "geoeffnet": _zeit(getattr(frage, "open_time", None)),
            "schliesst": _zeit(getattr(frage, "close_time", None)),
            "geplant": _zeit(getattr(frage, "scheduled_resolution_time", None)),
            "abgegeben": bool(abgeben),
            **_wert_fuers_protokoll(bericht.prediction),
            "einzeln": bot.einzelwerte.get(schluessel, []),
            "recherche": bot.recherche_stand.get(schluessel, {}),
            "kosten_usd": round(float(bericht.price_estimate), 4) if bericht.price_estimate is not None else None,
            "minuten": round(float(bericht.minutes_taken), 2) if bericht.minutes_taken is not None else None,
        }
        if bericht.errors:
            zeile["kleine_fehler"] = [_sauber(f, 160) for f in bericht.errors[:5]]
        zeilen.append(zeile)
    fehler = [_sauber(b) for b in berichte if isinstance(b, BaseException)]
    for schluessel, stand in bot.recherche_stand.items():
        if schluessel in erledigt:
            continue
        zeilen.append({
            "zeit": zeit,
            "bot": welcher,
            "modus": modus,
            "frage": schluessel if schluessel.startswith("http") else None,
            "abgegeben": False,
            "recherche": stand,
            "einzeln": bot.einzelwerte.get(schluessel, []),
            "fehler": "keine Abgabe in diesem Durchlauf",
        })
    if fehler and not zeilen:
        zeilen.append({"zeit": zeit, "bot": welcher, "modus": modus, "abgegeben": False, "fehler": fehler[:5]})
    return zeilen


def schreibe_protokoll(zeilen: list[dict], modus: str, jetzt: datetime, ordner: Path = PROTOKOLL_ORDNER) -> Path | None:
    if not zeilen:
        return None
    ordner.mkdir(parents=True, exist_ok=True)
    welcher = "lernender" if lehren_an() else "erster"
    datei = ordner / f"{welcher}-{modus}-{jetzt.strftime('%Y-%m')}.jsonl"
    with datei.open("a", encoding="utf-8") as f:
        for zeile in zeilen:
            f.write(json.dumps(zeile, ensure_ascii=False, sort_keys=True) + "\n")
    return datei


def lebenszeichen(abgegeben: int) -> bool:
    """Meldet healthchecks.io, dass wirklich abgegeben wurde. Nur mit dem Secret LEBENSZEICHEN_URL.

    Bleibt die Meldung zwei Tage aus, schickt healthchecks.io eine E-Mail. So faellt ein Bot auf, der laeuft, aber
    nichts abgibt."""
    adresse = os.getenv("LEBENSZEICHEN_URL", "").strip()
    if not adresse or abgegeben <= 0:
        return False
    try:
        requests.get(adresse, timeout=10)
        return True
    except Exception:
        return False


def turnier(umgebung: str, standard):
    """Turnier-Nummer aus einer Repository-Variable, sonst die der Bibliothek. Hilft beim Saisonwechsel."""
    wert = os.getenv(umgebung, "").strip()
    if not wert:
        return standard
    return int(wert) if wert.isdigit() else wert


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
    bot = baue_bot(abgeben)
    if bot._mitglieder:
        print(f"Modelle laut BOT_MODELLE: {len(bot._mitglieder)}, sie teilen sich {SCHAETZUNGEN_JE_FRAGE} Schaetzungen.")
    else:
        modell = os.getenv("BOT_MODELL", "").strip() or "Standard der Vorlage"
        print(f"Modell laut BOT_MODELL: {modell}. Schaetzungen je Frage: {SCHAETZUNGEN_JE_FRAGE}.")
    if lehren_an():
        anzahl = sum(1 for z in lade_lehren().splitlines() if z.lstrip().startswith("- "))
        print(f"Lernschleife an: {anzahl} Lehren, Faktor {lade_faktor()}, Verschiebung {lade_verschiebung()}.")
    else:
        print("Lernschleife aus (erster Bot, unveraendert).")

    client = MetaculusClient()
    if modus == "tournament":
        haupt = turnier("TURNIER_ID", client.CURRENT_AI_COMPETITION_ID)
        berichte = asyncio.run(bot.forecast_on_tournament(haupt, return_exceptions=True))
        berichte += asyncio.run(bot.forecast_on_tournament(client.CURRENT_MINIBENCH_ID, return_exceptions=True))
    elif modus == "metaculus_cup":
        cup = turnier("CUP_ID", client.CURRENT_METACULUS_CUP_ID)
        berichte = asyncio.run(bot.forecast_on_tournament(cup, return_exceptions=True))
    else:
        bot.skip_previously_forecasted_questions = False
        berichte = asyncio.run(bot.forecast_on_tournament("bot-testing-area", return_exceptions=True))

    jetzt = datetime.now(timezone.utc)
    zeilen = protokoll_zeilen(bot, berichte, modus, abgeben, jetzt)
    datei = schreibe_protokoll(zeilen, modus, jetzt)
    abgegeben = sum(1 for z in zeilen if z.get("abgegeben") and ("wert" in z or "wert_text" in z))
    print(f"Protokoll: {len(zeilen)} Zeilen ({datei.name if datei else 'keine Datei'}), {abgegeben} Abgaben.")
    if lebenszeichen(abgegeben):
        print("Lebenszeichen gesendet.")

    bot.log_report_summary(berichte, raise_errors=False)
    print_run_summary_banner(berichte, will_publish=abgeben, tournament_url=TURNIER_SEITEN.get(modus))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
