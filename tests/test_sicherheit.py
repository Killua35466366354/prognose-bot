"""Schutz der hinterlegten Schluessel. Das Repo ist oeffentlich, jeder darf es kopieren und Pull Requests schicken."""

import re
from pathlib import Path

import pytest
import yaml

WORKFLOWS = sorted((Path(__file__).resolve().parents[1] / ".github" / "workflows").glob("*.y*ml"))
# Bei pull_request bekommt ein PR aus einer fremden Kopie weder Schluessel noch Schreibrecht. Bei Ausloesern wie
# pull_request_target, workflow_run oder issue_comment waere das anders, darum ist hier nur diese Liste erlaubt.
AUSLOESER = {"workflow_dispatch", "schedule", "pull_request"}
# Kein eigener bezahlter Schluessel (VORAB_metaculus_bot.yaml). Neue Namen nur mit Kirons Wort.
SCHLUESSEL = {
    "METACULUS_TOKEN", "METACULUS_TOKEN_ZWEI", "OPENROUTER_API_KEY", "ASKNEWS_CLIENT_ID", "ASKNEWS_SECRET",
    "ASKNEWS_API_KEY", "KEENABLE_API_KEY", "LEBENSZEICHEN_URL",
}


def _lies(pfad):
    d = yaml.safe_load(pfad.read_text(encoding="utf-8"))
    d["on"] = d.pop(True) if True in d else d["on"]  # YAML liest das Wort on als wahr
    return d


def _schritte(d):
    return [s for job in d["jobs"].values() for s in job.get("steps", [])]


def test_workflows_gefunden():
    assert len(WORKFLOWS) >= 7


@pytest.mark.parametrize("pfad", WORKFLOWS, ids=lambda p: p.name)
def test_nur_erlaubte_ausloeser(pfad):
    an = _lies(pfad)["on"]
    assert set([an] if isinstance(an, str) else an) <= AUSLOESER


@pytest.mark.parametrize("pfad", WORKFLOWS, ids=lambda p: p.name)
def test_was_bei_pull_requests_laeuft_hat_keine_schluessel_und_kein_schreibrecht(pfad):
    d = _lies(pfad)
    assert d["permissions"] == {"contents": "read"}
    if "pull_request" in d["on"]:
        assert "secrets" not in pfad.read_text(encoding="utf-8")
        assert all("permissions" not in job for job in d["jobs"].values())


@pytest.mark.parametrize("pfad", WORKFLOWS, ids=lambda p: p.name)
def test_nur_bekannte_schluessel(pfad):
    text = pfad.read_text(encoding="utf-8")
    assert set(re.findall(r"secrets\.(\w+)", text)) <= SCHLUESSEL
    assert not re.search(r"secrets\s*\[|toJSON\(\s*secrets", text)


@pytest.mark.parametrize("pfad", WORKFLOWS, ids=lambda p: p.name)
def test_bausteine_haengen_an_einem_festen_commit(pfad):
    """@v4 ist nur ein Zeiger, den der Anbieter umhaengen kann. Ein Commit bleibt, was er ist."""
    bausteine = [s["uses"] for s in _schritte(_lies(pfad)) if s.get("uses")]
    assert bausteine
    for b in bausteine:
        assert re.fullmatch(r"[\w-]+/[\w./-]+@[0-9a-f]{40}", b), b


@pytest.mark.parametrize("pfad", WORKFLOWS, ids=lambda p: p.name)
def test_keine_eingaben_direkt_im_befehl(pfad):
    """Eingaben kommen ueber env in den Befehl, sonst koennte ihr Text selbst zum Befehl werden."""
    for s in _schritte(_lies(pfad)):
        assert not re.search(r"\$\{\{\s*(inputs|github\.(event|head_ref))", str(s.get("run", "")))
