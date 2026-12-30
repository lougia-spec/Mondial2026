import asyncio
from datetime import datetime, timedelta

import pytest

from poele.liaison import NonConnecte
from poele.moteur import Moteur
from poele.planning import Cible
from poele.protocole import Etat
from poele.stockage import Stockage

from .test_planning import a, config, plage, semaine

BASE = dict(code=0, ventilation=6, ambiante=18.0, auto=True, eco=False, chrono=False, consigne=19.0, puissance=None, profil=1)


class FauxPoele:
    def __init__(self, banc):
        self.banc, self.v, self.sourd, self.connecte = banc, dict(BASE), False, True
        self.commandes = []
        self.lire()

    def lire(self):
        self.etat, self.recu_a = Etat(**self.v), self.banc.t

    async def envoyer(self, commande):
        if not self.connecte:
            raise NonConnecte
        p, n = map(int, commande.split("|")[2:])
        self.commandes.append((p, n))
        if self.sourd:
            return
        if p == 34:
            self.v["code"] = 1 if n == 1 else 40
        elif p in (40, 41, 1111):
            self.v[{40: "auto", 41: "eco", 1111: "chrono"}[p]] = bool(n)
        elif p == 149:
            self.v["profil"] = n
        elif p == 42:
            self.v["consigne"] = n / 2


class Banc:
    def __init__(self, dossier, cfg, depart):
        self.t, self.depart, self.dossier = 1000.0, depart, dossier
        self.poele = FauxPoele(self)
        self.stockage = Stockage(dossier)
        self.stockage.donnees["config"] = cfg
        self.redemarrer()

    def redemarrer(self):
        self.stockage.enregistrer()
        self.stockage = Stockage(self.dossier)
        self.m = Moteur(self.poele, self.stockage,
                        lambda: self.depart + timedelta(seconds=self.t - 1000), lambda: self.t)

    def passer(self, secondes):
        for _ in range(int(secondes // 10)):
            self.t += 10
            if self.poele.connecte:
                self.poele.lire()
            asyncio.run(self.m.tic())

    def mettre(self, **v):
        self.poele.v.update(v)

    def prises(self):
        sortie, self.poele.commandes = self.poele.commandes, []
        return sortie

    @property
    def journal(self):
        return self.stockage.donnees["journal"]


PLAN = semaine(j0=[plage("06:00", "09:00", 21, puissance=3, ventilation=4)])


@pytest.fixture
def banc(tmp_path):
    return lambda depart=a(5, 59), **c: Banc(tmp_path, config(**({"jours": PLAN} | c)), depart)


def test_cycle_complet(banc):
    b = banc()
    b.passer(30)
    assert b.prises() == []  # déjà éteint
    b.passer(60)
    assert b.prises() == [(42, 42), (34, 1)]
    b.passer(300)
    assert b.prises() == []  # patiente pendant l'allumage
    b.mettre(code=13, auto=True)
    b.passer(30)
    assert b.prises() == [(149, 0), (40, 0), (36, 3), (37, 4)]
    b.passer(3600)
    assert b.prises() == []
    b.passer(2 * 3600)
    assert b.prises() == [(34, 40)]


def test_poele_muet_essais_limites(banc):
    b = banc(a(6))
    b.poele.sourd = True
    b.passer(3600)
    assert b.prises().count((34, 1)) == 3
    assert b.journal[0]["probleme"]


def test_alarme_jamais_rallume(banc):
    b = banc(a(6))
    b.mettre(code=50)
    b.passer(1800)
    assert b.prises() == []
    b.mettre(code=0)  # acquittée sur place : on attend la prochaine plage
    b.passer(1800)
    assert b.prises() == []


def test_commande_directe_tient_jusqu_a_la_transition(banc):
    b = banc(a(6))
    b.mettre(code=13)
    b.passer(60)
    b.prises()
    asyncio.run(b.m.commander(Cible(marche=False)))
    b.mettre(code=0)
    b.passer(3600)
    assert b.prises() == [(34, 40)] and b.m.derogation
    b.passer(3 * 3600)
    assert not b.m.derogation


def test_coupure_puis_reprise(banc):
    b = banc()
    b.poele.connecte = False
    b.passer(1800)
    assert b.prises() == []
    b.poele.connecte = True
    b.passer(20)
    assert (34, 1) in b.prises()


def test_redemarrage_serveur(banc):
    b = banc(a(6))
    b.mettre(code=13)
    b.passer(60)
    b.prises()
    b.redemarrer()
    b.mettre(consigne=24.0)  # changé à la télécommande
    b.passer(600)
    assert b.prises() == []


def test_attend_la_fin_de_l_extinction(banc):
    b = banc(a(6))
    b.mettre(code=41)
    b.passer(600)
    assert b.prises() == []
    b.mettre(code=0)
    b.passer(20)
    assert (34, 1) in b.prises()


def test_reglages_remis_apres_un_redemarrage_eco(banc):
    b = banc(a(6), jours=semaine(j0=[plage("06:00", "09:00", 21)]), eco=True)
    b.mettre(code=13, eco=True)
    b.passer(60)
    b.prises()
    b.mettre(code=4)
    b.passer(60)
    b.mettre(code=13, auto=False, eco=False)
    b.passer(60)
    assert b.prises() == [(40, 1), (149, 1), (41, 1)]


def test_surchauffe_en_manuel(banc):
    b = banc(a(6))
    b.mettre(code=13, auto=False)
    b.passer(60)
    b.prises()
    b.mettre(ambiante=26.0)
    b.passer(600)
    assert b.prises() == [(40, 1), (149, 1)]


def test_nouvelle_consigne_pendant_l_allumage(banc):
    for ignore in (False, True):
        b = banc(a(12), actif=False)
        b.mettre(code=4, consigne=22.0)
        b.passer(20)
        b.poele.sourd = ignore
        asyncio.run(b.m.commander(Cible(marche=True, temp=20.0)))
        b.passer(600)
        assert (42, 40) in b.prises()
        b.poele.sourd = False
        b.mettre(code=13)
        b.passer(120)
        assert b.poele.v["consigne"] == 20 and b.m.travail is None
        assert not b.journal[0]["probleme"]


@pytest.mark.parametrize("mode, attendu", [
    ("dynamic", [(40, 1), (149, 1)]), ("confort", [(40, 1), (149, 3)]),
    ("nuit", [(40, 1), (149, 2)]), ("manuel", [(149, 0), (40, 0), (36, 3)]),
])
def test_modes(banc, mode, attendu):
    b = banc(a(6), jours=semaine(j0=[plage("06:00", "09:00", 19, mode=mode)]))
    b.mettre(code=13, profil=2 if mode != "nuit" else 3)
    b.passer(120)
    assert b.prises() == attendu
    assert b.poele.etat.mode == mode and b.m.travail is None and not b.journal[0]["probleme"]


def test_power_puis_retour_en_dynamic(banc):
    b = banc(a(12), actif=False)
    b.mettre(code=13)
    b.passer(10)
    asyncio.run(b.m.commander(Cible(marche=True, temp=19.0, mode="power")))
    b.passer(1200)
    assert b.prises() == [(40, 1), (149, 4)]
    b.mettre(auto=False, profil=0)  # fin des 20 minutes
    b.passer(60)
    assert b.prises() == [(40, 1), (149, 1)]


def test_chrono_interne_coupe(banc):
    b = banc(a(6))
    b.mettre(code=13, chrono=True)
    b.passer(20)
    assert b.prises()[0] == (1111, 0)


def test_commande_refusee_sans_liaison(banc):
    b = banc()
    b.poele.connecte = False
    with pytest.raises(NonConnecte):
        asyncio.run(b.m.commander(Cible(marche=False)))


def test_desactive_ne_touche_a_rien(banc):
    b = banc(a(6), actif=False)
    b.mettre(code=13)
    b.passer(4 * 3600)
    assert b.prises() == []
