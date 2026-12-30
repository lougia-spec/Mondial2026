import copy
from datetime import datetime

import pytest

from poele.planning import DEFAUT, Invalide, calculer, valider


def config(**champs):
    c = copy.deepcopy(DEFAUT) | {"actif": True} | champs
    return valider(c)


def plage(debut, fin, temp=20, **x):
    return {"debut": debut, "fin": fin, "temp": temp, "puissance": None, "ventilation": None} | x


def semaine(**jours):  # j0 = lundi
    return [jours.get(f"j{i}", []) for i in range(7)]


LUNDI = datetime(2027, 1, 4)


def a(heure, minute=0, jour=0):
    return LUNDI.replace(day=4 + jour, hour=heure, minute=minute)


def test_plage_et_transitions():
    c = config(jours=semaine(j0=[plage("06:30", "08:30"), plage("17:00", "22:00", 21, puissance=3)]))
    m = calculer(c, a(7))
    assert m.cible.marche and m.cible.temp == 20 and m.prochain == a(8, 30)
    assert not calculer(c, a(8, 30)).cible.marche
    assert calculer(c, a(12)).prochain == a(17)
    assert calculer(c, a(18)).cible.puissance == 3


def test_passage_de_minuit_et_de_semaine():
    c = config(jours=semaine(j6=[plage("22:00", "06:00")]))
    assert calculer(c, a(5)).cible.marche  # lundi matin, plage du dimanche
    assert not calculer(c, a(6)).cible.marche
    c = config(jours=semaine(j0=[plage("20:00", "00:00")]))
    assert calculer(c, a(23, 59)).cible.marche and not calculer(c, a(0, jour=1)).cible.marche


def test_cle_change_a_chaque_transition_seulement():
    c = config(jours=semaine(j0=[plage("06:00", "08:00"), plage("08:00", "10:00")]))
    assert calculer(c, a(6)).cible.cle == calculer(c, a(7)).cible.cle
    assert calculer(c, a(7)).cible.cle != calculer(c, a(8)).cible.cle
    autre = config(jours=semaine(j0=c["jours"][0], j3=[plage("06:00", "08:00")]))
    assert calculer(c, a(7)).cible.cle == calculer(autre, a(7)).cible.cle


def test_absence_et_repli():
    absence = {"debut": "2027-01-04T07:00", "fin": "2027-01-06T17:00", "type": "reduit", "temp": 12}
    c = config(jours=semaine(j0=[plage("06:00", "09:00")]), absence=absence)
    assert calculer(c, a(6)).prochain == a(7)
    m = calculer(c, a(12, jour=1))
    assert m.cible.temp == 12 and m.prochain == a(17, jour=2)
    assert not calculer(c, a(17, jour=2)).cible.marche


def test_modes_et_ancien_format():
    c = config(jours=semaine(j0=[plage("06:00", "09:00", puissance=2), plage("10:00", "12:00", ventilation=4),
                                 plage("13:00", "15:00", mode="confort", puissance=2, ventilation=4)]))
    assert [(p["mode"], p["puissance"], p["ventilation"]) for p in c["jours"][0]] == [
        ("manuel", 2, None), ("dynamic", None, 4), ("confort", None, None)]
    del c["jours"][0][0]["mode"]  # réglages enregistrés par une ancienne version
    assert calculer(c, a(7)).cible.mode == "manuel"
    for mode in ("power", "turbo", 3, []):
        with pytest.raises(Invalide):
            config(jours=semaine(j0=[plage("06:00", "09:00", mode=mode)]))


def test_rien_a_dire():
    assert calculer(config(), a(7)) is None
    assert calculer(config(actif=False, jours=semaine(j0=[plage("06:00", "09:00")])), a(7)) is None


@pytest.mark.parametrize("jours", [
    semaine(j0=[plage("06:00", "09:00"), plage("08:00", "10:00")]),
    semaine(j6=[plage("22:00", "07:00")], j0=[plage("06:00", "09:00")]),
    semaine(j0=[plage("06:00", "06:10")]),
    semaine(j0=[plage("06:00", "06:00")]),
    semaine(j0=[plage("06:00", "09:00", 45)]),
    semaine(j0=[plage("06:00", "09:00", puissance=6)]),
    semaine(j0=[plage("06:00", "09:00", puissance=True)]),
    semaine(j0=[plage("25:00", "09:00")]),
    [[]] * 6, "x", None,
])
def test_refus(jours):
    with pytest.raises(Invalide):
        config(jours=jours)
