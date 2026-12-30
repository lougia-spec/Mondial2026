"""Planning hebdomadaire : validation et calcul de la consigne à un instant donné.

Toutes les dates sont en heure locale, sans fuseau : « 6 h 30 » reste 6 h 30
au changement d'heure.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import date, datetime, time, timedelta
from typing import Any

from .protocole import MODES

TEMP_MIN, TEMP_MAX = 5.0, 30.0
DUREE_MIN = 30  # minutes : un cycle allumage + extinction plus court use le poêle
PLAGES_MAX = 12

DEFAUT: dict[str, Any] = {
    "actif": False,
    "jours": [[] for _ in range(7)],
    "hors_plage": {"type": "eteint", "temp": 16.0},
    "absence": None,
    "temp_max": 26.0,
    "eco": None,
}


class Invalide(ValueError):
    """Réglage refusé ; le message est destiné à l'utilisateur."""


@dataclass(frozen=True)
class Cible:
    """Ce que le poêle doit faire. La puissance ne sert qu'en mode manuel ; ventilation None = inchangée."""

    marche: bool
    temp: float | None = None
    mode: str = "dynamic"
    puissance: int | None = None
    ventilation: int | None = None
    eco: bool | None = None
    libelle: str = ""
    cle: str = ""


@dataclass(frozen=True)
class Moment:
    cible: Cible
    prochain: datetime | None


# ------------------------------------------------------------------ validation
def _objet(v: Any) -> dict:
    if not isinstance(v, dict):
        raise Invalide("Format incorrect.")
    return v


def _booleen(v: Any) -> bool:
    if not isinstance(v, bool):
        raise Invalide("Format incorrect.")
    return v


def valider_temp(v: Any) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not TEMP_MIN <= v <= TEMP_MAX:
        raise Invalide(f"La température doit être entre {TEMP_MIN:g} et {TEMP_MAX:g} °C.")
    return round(v * 2) / 2


def valider_niveau(v: Any, mini: int, maxi: int, nom: str) -> int | None:
    if v is None:
        return None
    if isinstance(v, bool) or not isinstance(v, int) or not mini <= v <= maxi:
        raise Invalide(f"{nom} : valeur entre {mini} et {maxi} attendue.")
    return v


def _heure(v: Any) -> time:
    try:
        return datetime.strptime(v, "%H:%M").time()
    except (TypeError, ValueError):
        raise Invalide("Heure incorrecte.") from None


def _instant(v: Any) -> datetime:
    try:
        return datetime.strptime(v, "%Y-%m-%dT%H:%M")
    except (TypeError, ValueError):
        raise Invalide("Date incorrecte.") from None


def _repli(v: Any) -> dict:
    v = _objet(v)
    if v.get("type") not in ("eteint", "reduit"):
        raise Invalide("Choisissez « éteint » ou « réduit ».")
    return {"type": v["type"], "temp": valider_temp(v.get("temp"))}


def valider_mode(v: dict, *, power: bool = False) -> dict:
    """Mode, puissance et ventilation. Sans mode (ancien format), il se déduit de la puissance."""
    puissance = valider_niveau(v.get("puissance"), 1, 5, "Puissance")
    ventilation = valider_niveau(v.get("ventilation"), 0, 6, "Ventilation")
    mode = v.get("mode", "manuel" if puissance else "dynamic")
    if not isinstance(mode, str) or mode not in MODES or (mode == "power" and not power):
        raise Invalide("Mode inconnu.")
    return {
        "mode": mode,
        "puissance": (puissance or 3) if mode == "manuel" else None,
        # Les autres modes règlent eux-mêmes les ventilateurs.
        "ventilation": ventilation if mode in ("manuel", "dynamic") else None,
    }


def _minutes(t: time) -> int:
    return t.hour * 60 + t.minute


def _plage(v: Any) -> dict:
    v = _objet(v)
    debut, fin = _heure(v.get("debut")), _heure(v.get("fin"))
    if debut == fin:
        raise Invalide("Une plage doit avoir une heure de fin différente du début.")
    if (_minutes(fin) - _minutes(debut)) % 1440 < DUREE_MIN:
        raise Invalide(f"Une plage doit durer au moins {DUREE_MIN} minutes.")
    return {
        "debut": debut.strftime("%H:%M"),
        "fin": fin.strftime("%H:%M"),
        "temp": valider_temp(v.get("temp")),
        **valider_mode(v),
    }


_JOURS = ("lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche")


def _chevauchements(jours: list[list[dict]]) -> None:
    semaine = 7 * 1440
    segments = []
    for j, plages in enumerate(jours):
        for p in plages:
            d = _minutes(_heure(p["debut"]))
            duree = (_minutes(_heure(p["fin"])) - d) % 1440
            segments.append((j * 1440 + d, duree, j))
    segments.sort()
    for i, (d, duree, j) in enumerate(segments):
        if len(segments) == 1:
            break
        suivant = segments[(i + 1) % len(segments)][0]
        ecart = suivant - d + (semaine if i == len(segments) - 1 else 0)
        if ecart < duree:
            raise Invalide(f"Deux plages se chevauchent ({_JOURS[j]}).")


def valider(v: Any) -> dict:
    """Renvoie une configuration propre, ou lève Invalide."""
    v = _objet(v)
    jours = v.get("jours")
    if not isinstance(jours, list) or len(jours) != 7 or not all(isinstance(j, list) for j in jours):
        raise Invalide("Le planning doit contenir sept jours.")
    if any(len(j) > PLAGES_MAX for j in jours):
        raise Invalide(f"{PLAGES_MAX} plages par jour au maximum.")
    propres = [sorted((_plage(p) for p in j), key=lambda p: p["debut"]) for j in jours]
    _chevauchements(propres)

    absence = v.get("absence")
    if absence is not None:
        debut, fin = _instant(absence.get("debut") if isinstance(absence, dict) else None), None
        fin = _instant(absence.get("fin"))
        if fin <= debut:
            raise Invalide("Le retour doit être après le départ.")
        absence = {
            "debut": debut.strftime("%Y-%m-%dT%H:%M"),
            "fin": fin.strftime("%Y-%m-%dT%H:%M"),
            **_repli(absence),
        }
    eco = v.get("eco")
    return {
        "actif": _booleen(v.get("actif")),
        "jours": propres,
        "hors_plage": _repli(v.get("hors_plage")),
        "absence": absence,
        "temp_max": valider_temp(v.get("temp_max")),
        "eco": None if eco is None else _booleen(eco),
    }


# ------------------------------------------------------------------ calcul
def _occurrences(jours: list[list[dict]], maintenant: datetime) -> list[tuple[datetime, datetime, dict]]:
    """Plages datées, de huit jours avant à huit jours après."""
    sortie = []
    aujourdhui: date = maintenant.date()
    for k in range(-8, 9):
        jour = aujourdhui + timedelta(days=k)
        for p in jours[jour.weekday()]:
            debut = datetime.combine(jour, _heure(p["debut"]))
            fin = datetime.combine(jour, _heure(p["fin"]))
            if fin <= debut:
                fin += timedelta(days=1)
            sortie.append((debut, fin, p))
    return sorted(sortie, key=lambda o: o[0])


def _avec_cle(origine: str, **champs: Any) -> Cible:
    """La clé change à chaque transition, et si la plage en cours est modifiée."""
    cible = Cible(**champs)
    contenu = {k: v for k, v in asdict(cible).items() if k not in ("cle", "libelle")}
    return Cible(**champs, cle=f"{origine}|{json.dumps(contenu, sort_keys=True)}")


def _cible_repli(origine: str, repli: dict, libelle: str, eco: bool | None) -> Cible:
    if repli["type"] == "eteint":
        return _avec_cle(origine, marche=False, libelle=libelle)
    return _avec_cle(origine, marche=True, temp=repli["temp"], eco=eco, libelle=libelle)


def calculer(config: dict, maintenant: datetime) -> Moment | None:
    """Cible du planning à cet instant ; None s'il n'a rien à dire."""
    if not config["actif"]:
        return None
    eco = config["eco"]
    absence = config["absence"]
    depart = None
    if absence:
        depart, retour = _instant(absence["debut"]), _instant(absence["fin"])
        if depart <= maintenant < retour:
            return Moment(_cible_repli(f"absence {depart}", absence, "Absence", eco), retour)

    occurrences = _occurrences(config["jours"], maintenant)
    if not occurrences:
        return None
    futurs = [d for d, _, _ in occurrences if d > maintenant]
    if depart and depart > maintenant:
        futurs.append(depart)

    for debut, fin, p in occurrences:
        if debut <= maintenant < fin:
            cible = _avec_cle(
                f"plage {debut}", marche=True, temp=p["temp"], **valider_mode(p), eco=eco,
                libelle=f"Plage {p['debut']} – {p['fin']}",
            )
            return Moment(cible, min([fin, *futurs]))
    precedente = max(f for _, f, _ in occurrences if f <= maintenant)
    return Moment(
        _cible_repli(f"hors {precedente}", config["hors_plage"], "Hors plage", eco),
        min(futurs),
    )
