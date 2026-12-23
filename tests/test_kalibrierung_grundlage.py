"""Welche Zahl und welche Fragen in die Kalibrierung kommen (VORAB_kalibrierung_grundlage.yaml)."""

import json
import math
import random
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from forecasting_tools import BinaryQuestion

ORDNER = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ORDNER))

import kalibrierung_rechnen as kr  # noqa: E402
import prognose_bot as pb  # noqa: E402

START = datetime(2027, 1, 10, tzinfo=timezone.utc)
STICHTAG = datetime(2027, 5, 3, tzinfo=timezone.utc)


def _iso(zeit):
    return zeit.strftime("%Y-%m-%dT%H:%M:%SZ")


def _zeile(nr, werte=(0.6, 0.7), wert=0.9, geplant=START + timedelta(days=30), **mehr):
    zeile = {
        "zeit": _iso(START), "bot": "lernender", "modus": "tournament", "frage_id": nr, "art": "BinaryQuestion",
        "geoeffnet": _iso(START), "geplant": _iso(geplant), "abgegeben": True, "wert": wert,
        "einzeln": [{"modell": 1, "wert": w} for w in werte],
    }
    return {**zeile, **mehr}


def _bericht(ausgaenge, tag=STICHTAG):
    return {"generated_at": _iso(tag), "questions": [{"question_id": n, "resolution": a} for n, a in ausgaenge.items()]}


# ---------- G1: die Zahl vor der Anpassung ----------

def test_p_ist_das_mittel_der_einzelschaetzungen_nicht_die_abgabe():
    daten, _ = kr.baue_daten([_zeile(1, werte=(0.6, 0.7), wert=0.95)], [_bericht({1: "yes"})], STICHTAG)
    assert daten == [{"p": pb.logodds_mittel([0.6, 0.7]), "ja": 1, "geoeffnet": _iso(START), "frage": 1}]


def test_zweite_kalibrierung_bleibt_beim_wahren_faktor():
    """Der Bot ist zu sicher (wahrer Faktor 0,5) und gibt schon angepasste Zahlen ab. Der Faktor darf nicht wegrutschen."""
    zufall = random.Random(3)
    protokoll, ausgaenge = [], {}
    for nr in range(1, 3001):
        roh = zufall.uniform(0.03, 0.97)
        logit = math.log(roh / (1 - roh))
        ausgaenge[nr] = "yes" if zufall.random() < 1 / (1 + math.exp(-0.5 * logit)) else "no"
        abgegeben = pb.gemittelt_und_kalibriert([roh], 0.5)
        protokoll.append(_zeile(nr, werte=(roh,), wert=abgegeben, geoeffnet=_iso(START + timedelta(minutes=nr))))
    ergebnis = kr.rechne_aus_protokoll(protokoll, [_bericht(ausgaenge)], STICHTAG)
    assert ergebnis["uebernehmen"] is True
    assert ergebnis["faktor"] == pytest.approx(0.5, abs=0.1)


# ---------- G2: nur faellige Fragen ----------

def test_frueh_aufgeloeste_frage_zaehlt_erst_wenn_sie_faellig_ist():
    zeile = _zeile(1, geplant=STICHTAG + timedelta(days=20))
    daten, zahlen = kr.baue_daten([zeile], [_bericht({1: "yes"})], STICHTAG)
    assert daten == [] and zahlen["noch_nicht_faellig"] == 1
    daten, zahlen = kr.baue_daten([zeile], [_bericht({1: "yes"})], STICHTAG + timedelta(days=27))
    assert len(daten) == 1 and zahlen["faellig"] == 1


def test_sieben_tage_wartezeit():
    genau = _zeile(1, geplant=STICHTAG - timedelta(days=7))
    knapp = _zeile(2, geplant=STICHTAG - timedelta(days=7) + timedelta(seconds=1))
    daten, zahlen = kr.baue_daten([genau, knapp], [_bericht({1: "no", 2: "no"})], STICHTAG)
    assert [d["frage"] for d in daten] == [1] and zahlen["noch_nicht_faellig"] == 1


def test_perfekter_bot_bekommt_mitten_in_der_saison_keine_schieflage():
    """Ja-Faelle loesen frueh auf, Nein-Faelle erst zur Frist. Alle aufgeloesten Fragen waeren schief, die faelligen nicht."""
    zufall = random.Random(11)
    stichtag = START + timedelta(days=80)
    protokoll, ausgaenge, alle = [], {}, []
    for nr in range(1, 6001):
        p = 1 / (1 + math.exp(-zufall.gauss(-0.6, 1.3)))
        p = min(0.98, max(0.02, p))
        offen = START + timedelta(days=zufall.uniform(0, 80))
        geplant = offen + timedelta(days=zufall.choice([10, 20, 40, 80]))
        ja = zufall.random() < p
        fertig = offen + (geplant - offen) * zufall.random() if ja else geplant
        if fertig <= stichtag:
            ausgaenge[nr] = "yes" if ja else "no"
            alle.append({"p": p, "ja": int(ja), "geoeffnet": _iso(offen)})
        protokoll.append(_zeile(nr, werte=(p,), geplant=geplant, geoeffnet=_iso(offen)))
    schief, _ = kr.platt([d["p"] for d in alle], [d["ja"] for d in alle])
    daten, _ = kr.baue_daten(protokoll, [_bericht(ausgaenge)], stichtag)
    gerade, _ = kr.platt([d["p"] for d in daten], [d["ja"] for d in daten])
    assert schief > 0.25
    assert abs(gerade) < 0.12


def test_unter_90_prozent_mit_ausgang_wird_nicht_gerechnet():
    protokoll = [_zeile(nr) for nr in range(1, 201)]
    viele = {nr: "yes" if nr % 3 else "no" for nr in range(1, 180)}
    ergebnis = kr.rechne_aus_protokoll(protokoll, [_bericht(viele)], STICHTAG)
    assert ergebnis["uebernehmen"] is False and "90 %" in ergebnis["grund"] and "faktor" not in ergebnis
    genug = {nr: "yes" if nr % 3 else "no" for nr in range(1, 181)}
    assert "90 %" not in kr.rechne_aus_protokoll(protokoll, [_bericht(genug)], STICHTAG).get("grund", "")


def test_annullierte_zaehlen_als_ausgang_aber_nicht_als_ja_oder_nein():
    protokoll = [_zeile(nr) for nr in (1, 2, 3, 4)]
    bericht = _bericht({1: "annulled", 2: "ambiguous", 3: "no", 4: None})
    daten, zahlen = kr.baue_daten(protokoll, [bericht], STICHTAG)
    assert [(d["frage"], d["ja"]) for d in daten] == [(3, 0)]
    assert zahlen["annulliert_oder_mehrdeutig"] == 2 and zahlen["faellig_ohne_ausgang"] == 1


def test_jede_frage_einmal_lernender_bot_vor_erstem_und_letzte_abgabe():
    protokoll = [
        _zeile(1, werte=(0.3,), zeit="2027-01-11T00:00:00Z"),
        _zeile(1, werte=(0.4,), zeit="2027-01-12T00:00:00Z"),
        _zeile(1, werte=(0.8,), zeit="2027-01-13T00:00:00Z", bot="erster"),
        _zeile(2, werte=(0.2,), bot="erster", modus="metaculus_cup"),
    ]
    daten, _ = kr.baue_daten(protokoll, [_bericht({1: "yes", 2: "no"})], STICHTAG)
    assert {d["frage"]: round(d["p"], 4) for d in daten} == {1: 0.4, 2: 0.2}


def test_testbereich_ohne_abgabe_und_andere_arten_zaehlen_nicht():
    protokoll = [
        _zeile(1, modus="test_questions"), _zeile(2, abgegeben=False), _zeile(3, art="NumericQuestion"),
        _zeile(4, geplant=START, einzeln=[]), _zeile(None), {**_zeile(5), "geplant": None},
    ]
    daten, zahlen = kr.baue_daten(protokoll, [_bericht({n: "yes" for n in range(1, 6)})], STICHTAG)
    assert daten == [] and zahlen["abgegeben"] == 3 and zahlen["ohne_angaben"] == 3


def test_der_neueste_bericht_gilt():
    alt = _bericht({1: "yes"}, tag=STICHTAG - timedelta(days=30))
    neu = _bericht({1: "annulled"}, tag=STICHTAG)
    daten, zahlen = kr.baue_daten([_zeile(1)], [neu, alt], STICHTAG)
    assert daten == [] and zahlen["annulliert_oder_mehrdeutig"] == 1


# ---------- G3: falsche Eingaben ----------

@pytest.mark.parametrize("kaputt, meldung", [
    ({"p": 0.4, "ja": -1}, "ja muss 0 oder 1"),
    ({"p": 0.4, "ja": None}, "ja muss 0 oder 1"),
    ({"p": 73, "ja": 1}, "p muss zwischen 0 und 1"),
    ({"p": 1, "ja": 1}, "p muss zwischen 0 und 1"),
    ({"p": None, "ja": 1}, "p muss zwischen 0 und 1"),
    ({"p": 0.4, "ja": 1, "geoeffnet": ""}, "geoeffnet fehlt"),
    ({"p": 0.4, "ja": 1, "frage": 1}, "doppelt"),
])
def test_falsche_eingaben_brechen_ab(kaputt, meldung):
    gut = [{"p": 0.3, "ja": i % 2, "geoeffnet": _iso(START), "frage": i} for i in range(150)]
    with pytest.raises(ValueError, match=meldung):
        kr.rechne(gut + [{"geoeffnet": _iso(START), **kaputt}])


def test_aufruf_mit_ordnern(tmp_path, capsys):
    (tmp_path / "protokoll").mkdir()
    (tmp_path / "berichte").mkdir()
    zeilen = "\n".join(json.dumps(_zeile(nr)) for nr in (1, 2))
    (tmp_path / "protokoll" / "lernender-tournament-2027-01.jsonl").write_text(zeilen, encoding="utf-8")
    (tmp_path / "berichte" / "review-2027-05-03.json").write_text(json.dumps(_bericht({1: "yes", 2: "no"})))
    aufruf = ["x", "--protokoll", str(tmp_path / "protokoll"), "--berichte", str(tmp_path / "berichte")]
    assert kr.main([*aufruf, "--stichtag", "2027-05-03"]) == 0
    ausgabe = capsys.readouterr().out
    assert "faellig: 2" in ausgabe and "uebernehmen: False" in ausgabe
    with pytest.raises(SystemExit):
        kr.main(aufruf)


def test_aufruf_mit_kaputten_daten(tmp_path, capsys):
    datei = tmp_path / "daten.jsonl"
    datei.write_text(json.dumps({"p": 73, "ja": 1, "geoeffnet": "2027-01-12T10:00:00Z"}), encoding="utf-8")
    assert kr.main(["x", str(datei)]) == 1
    ausgabe = capsys.readouterr().out
    assert "Abbruch" in ausgabe and "faktor" not in ausgabe


# ---------- Protokoll ----------

def _frage(nr, gruppe=None):
    return BinaryQuestion(
        question_text=f"Frage {nr}", id_of_post=7, id_of_question=nr, question_ids_of_group=gruppe,
        page_url="https://www.metaculus.com/questions/7", open_time=START,
        scheduled_resolution_time=START + timedelta(days=30),
    )


def test_protokoll_nennt_frage_nummer_und_geplantes_datum():
    bot = SimpleNamespace(einzelwerte={}, recherche_stand={})
    bericht = SimpleNamespace(question=_frage(70), prediction=0.4, price_estimate=None, minutes_taken=None, errors=[])
    zeile = pb.protokoll_zeilen(bot, [bericht], "tournament", True, START)[0]
    assert zeile["frage_id"] == 70 and zeile["geplant"] == "2027-02-09T00:00:00Z"


def test_unterfragen_einer_gruppe_mischen_ihre_schaetzungen_nicht():
    a, b = _frage(71, [71, 72]), _frage(72, [71, 72])
    assert pb._schluessel(a) != pb._schluessel(b)
    assert pb._schluessel(_frage(70)) == "https://www.metaculus.com/questions/7"


# ---------- Regeldatei ----------

def test_regel_und_programm_nennen_dieselben_zahlen():
    regel = yaml.safe_load((ORDNER / "VORAB_kalibrierung_grundlage.yaml").read_text(encoding="utf-8"))
    assert f"mindestens {kr.WARTEZEIT_TAGE} Tage" in regel["G2_welche_fragen"]["faellig"]
    assert f"Mindestens {kr.MINDEST_ANTEIL_MIT_AUSGANG:.0%}".replace("%", " %") in regel["G2_welche_fragen"]["vollstaendig"]
    assert f"Die {kr.MINDESTENS} Fragen" in regel["G2_welche_fragen"]["mindestens"]
