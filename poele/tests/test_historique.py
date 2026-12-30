import time
from dataclasses import replace
from zoneinfo import ZoneInfo

from poele.historique import ALLUMAGE, CHAUFFE, ETEINT, PAUSE, Historique, Mesure, phase
from poele.protocole import Etat

ETAT = Etat(code=0, ventilation=6, ambiante=18.0, auto=True, eco=False, chrono=False, consigne=20.0, puissance=None)
T = int(time.time()) - 5 * 86400


def test_phases():
    assert [phase(replace(ETAT, code=c)) for c in (0, 4, 13, 45, 42)] == [ETEINT, ALLUMAGE, CHAUFFE, PAUSE, CHAUFFE]


def test_enregistre_les_changements_et_un_battement(tmp_path):
    h = Historique(tmp_path)
    for s in range(0, 1300, 5):
        h.noter(ETAT, T + s)
    h.noter(replace(ETAT, ambiante=18.5), T + 1300)
    assert [m.t - T for m in h.mesures] == [0, 600, 1200, 1300]
    assert Historique(tmp_path).mesures == h.mesures


def test_fichier_abime_et_anciennes_mesures(tmp_path):
    (tmp_path / "historique.csv").write_text(f"{T - 100 * 86400},18,20,0\n{T},18,,0\n{T + 60},1")
    h = Historique(tmp_path)
    assert h.mesures == [Mesure(T, 18.0, None, 0)]
    h.noter(ETAT, T + 90)
    assert len(Historique(tmp_path).mesures) == 2


def test_bilan(tmp_path):
    h = Historique(tmp_path)
    for s, code, temp in ((0, 0, 18), (600, 4, 18), (1200, 13, 19), (1800, 13, 21), (2400, 0, 21)):
        h.noter(replace(ETAT, code=code, ambiante=float(temp)), T + s)
    assert h.bilan(T, T + 3000) == {"marche": 1800, "allumages": 1, "mini": 18, "maxi": 21}
    # Période commençant en pleine chauffe : la durée compte, pas l'allumage.
    assert h.bilan(T + 1500, T + 3000)["marche"] == 900 and h.bilan(T + 1500, T + 3000)["allumages"] == 0


def test_un_trou_ne_compte_pas_comme_du_chauffage(tmp_path):
    h = Historique(tmp_path)
    h.noter(replace(ETAT, code=13), T)
    h.noter(ETAT, T + 8 * 3600)
    assert h.bilan(T, T + 9 * 3600)["marche"] == 900
    assert h.extrait(T + 3600, T + 7200) == []


def test_par_jour(tmp_path):
    h = Historique(tmp_path)
    for s in range(0, 2 * 86400, 600):
        h.noter(replace(ETAT, code=13), T + s)
    jours = h.par_jour(T, T + 2 * 86400, ZoneInfo("Europe/Paris"))
    assert len(jours) == 3 and jours[0]["jour"] > jours[-1]["jour"]
    assert sum(j["marche"] for j in jours) == 2 * 86400
