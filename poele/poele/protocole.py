"""Protocole des poêles MCZ Maestro de première génération.

Une trame est une suite de champs hexadécimaux séparés par « | » ; le champ 0
donne le type ("01" = état). Les écritures sont de la forme
``C|WriteParametri|<paramètre>|<valeur>``. Aucun accès réseau ici.
"""

from __future__ import annotations

from dataclasses import dataclass

DEMANDE_ETAT = "C|RecuperoInfo"

ETATS = {
    0: "Éteint", 1: "Vérification", 2: "Nettoyage à froid", 3: "Chargement des granulés",
    4: "Allumage", 5: "Allumage", 6: "Nettoyage à chaud", 7: "Chargement des granulés",
    8: "Allumage", 9: "Allumage", 10: "Stabilisation", 11: "Puissance 1", 12: "Puissance 2",
    13: "Puissance 3", 14: "Puissance 4", 15: "Puissance 5", 30: "Diagnostic", 31: "En marche",
    40: "Extinction", 41: "Refroidissement", 42: "Nettoyage", 43: "Nettoyage",
    44: "Déblocage de la vis", 45: "Pause éco", 46: "En veille", 48: "Diagnostic",
    49: "Chargement de la vis", 50: "A01 : allumage raté", 51: "A02 : flamme éteinte",
    52: "A03 : surchauffe du réservoir", 53: "A04 : fumées trop chaudes",
    54: "A05 : conduit obstrué ou vent", 55: "A06 : mauvais tirage", 56: "A09 : sonde de fumées",
    57: "A11 : motoréducteur", 58: "A13 : carte électronique trop chaude", 59: "A14 : défaut Active",
    60: "A18 : eau trop chaude", 61: "A19 : sonde d'eau", 62: "A20 : sonde auxiliaire",
    63: "A21 : pressostat", 64: "A22 : sonde d'ambiance", 65: "A23 : fermeture du brasero",
    66: "A12 : contrôle du motoréducteur", 67: "A17 : vis bloquée", 69: "Attente alarmes de sécurité",
}

MODES = {"dynamic": "Dynamic", "confort": "Comfort", "nuit": "Overnight", "manuel": "Manual", "power": "Power"}
_PROFILS = {"manuel": 0, "dynamic": 1, "nuit": 2, "confort": 3, "power": 4}

_ALLUMAGE = frozenset(range(1, 11))
_EN_ROUTE = frozenset({*range(11, 16), 31, 42, 43, 44, 45, 46, 49})
_ALARMES = frozenset({*range(50, 68), 69})


@dataclass(frozen=True)
class Etat:
    code: int
    ventilation: int | None
    ambiante: float | None
    auto: bool | None  # mode Dynamic ; False = Manuel
    eco: bool | None
    chrono: bool | None  # programmation interne du poêle
    consigne: float | None
    puissance: int | None
    profil: int | None = None

    @property
    def mode(self) -> str | None:
        """Mode de l'appli MCZ : régulation active + numéro de profil (parfois majoré de 10)."""
        if self.auto is None:
            return None
        if not self.auto:
            return "manuel"
        profil = (self.profil or 0) % 10
        return next((m for m, n in _PROFILS.items() if n == profil and n > 1), "dynamic")

    @property
    def libelle(self) -> str:
        return ETATS.get(self.code, f"État inconnu ({self.code})")

    @property
    def allumage(self) -> bool:
        return self.code in _ALLUMAGE

    @property
    def etabli(self) -> bool:
        """Allumage terminé (pauses éco et nettoyages compris)."""
        return self.code in _EN_ROUTE

    @property
    def marche(self) -> bool:
        return self.allumage or self.etabli

    @property
    def extinction(self) -> bool:
        return self.code in (40, 41)

    @property
    def eteint(self) -> bool:
        return self.code == 0

    @property
    def alarme(self) -> bool:
        return self.code in _ALARMES


def lire_etat(trame: str) -> Etat | None:
    """Décode une trame d'état ; None si c'en est une autre ou si elle est illisible."""
    champs = trame.split("|")
    if champs[0] != "01":
        return None

    def h(i: int) -> int | None:
        try:
            return int(champs[i], 16)
        except (IndexError, ValueError):
            return None

    code = h(1)
    if code is None:
        return None

    def demi(i: int) -> float | None:
        v = h(i)
        return None if v is None else v / 2

    def oui(i: int) -> bool | None:
        v = h(i)
        return None if v is None else v != 0

    p = h(29)
    return Etat(
        code=code, ventilation=h(2), ambiante=demi(6), auto=oui(22), eco=oui(23), chrono=oui(25),
        consigne=demi(26), puissance=p - 10 if p is not None and 11 <= p <= 15 else None,
        profil=h(18),
    )


def _ecrire(parametre: int, valeur: int) -> str:
    return f"C|WriteParametri|{parametre}|{valeur}"


def cmd_marche(on: bool) -> str:
    return _ecrire(34, 1 if on else 40)


def cmd_consigne(temp: float) -> str:
    return _ecrire(42, round(temp * 2))


def cmd_puissance(niveau: int) -> str:
    return _ecrire(36, niveau)


def cmd_ventilation(vitesse: int) -> str:
    """0 = arrêt, 1 à 5, 6 = auto."""
    return _ecrire(37, vitesse)


def cmds_mode(mode: str) -> list[str]:
    """Change de mode, dans le même ordre que l'appli MCZ."""
    profil = _ecrire(149, _PROFILS[mode])
    return [profil, _ecrire(40, 0)] if mode == "manuel" else [_ecrire(40, 1), profil]


def cmd_eco(on: bool) -> str:
    return _ecrire(41, int(on))


def cmd_chrono(on: bool) -> str:
    return _ecrire(1111, int(on))


def cmd_acquitter() -> str:
    return _ecrire(1, 255)
