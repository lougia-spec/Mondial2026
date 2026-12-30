"""Historique des mesures pour les courbes, dans un fichier CSV complété au fil de l'eau.

Une ligne à chaque changement, et au moins une toutes les dix minutes : peu
d'écritures, et une absence de mesure (appli arrêtée, poêle injoignable) se voit.
"""

from __future__ import annotations

import os
import time
from bisect import bisect_left
from datetime import datetime, timedelta
from pathlib import Path
from typing import NamedTuple
from zoneinfo import ZoneInfo

from .protocole import Etat

BATTEMENT = 600  # secondes
TROU = 900  # au-delà, on considère qu'il manque des mesures
CONSERVATION = 90 * 86400

ETEINT, ALLUMAGE, CHAUFFE, PAUSE, EXTINCTION, ALARME = range(6)


class Mesure(NamedTuple):
    t: int
    piece: float | None
    consigne: float | None
    phase: int


def phase(etat: Etat) -> int:
    if etat.alarme:
        return ALARME
    if etat.allumage:
        return ALLUMAGE
    if etat.extinction:
        return EXTINCTION
    if etat.code in (45, 46):  # pause éco, veille
        return PAUSE
    return CHAUFFE if etat.etabli else ETEINT


def _lire(ligne: str) -> Mesure | None:
    try:
        t, piece, consigne, ph = ligne.strip().split(",")
        return Mesure(int(t), float(piece) if piece else None, float(consigne) if consigne else None, int(ph))
    except ValueError:
        return None  # ligne tronquée par une coupure de courant


class Historique:
    def __init__(self, dossier: str | Path) -> None:
        self._fichier = Path(dossier) / "historique.csv"
        self._fichier.parent.mkdir(parents=True, exist_ok=True)
        self.mesures: list[Mesure] = []
        if self._fichier.exists():
            lues = [_lire(x) for x in self._fichier.read_text("utf-8", errors="replace").splitlines()]
            limite = time.time() - CONSERVATION
            self.mesures = sorted(m for m in lues if m and m.t >= limite)
            temporaire = self._fichier.with_suffix(".tmp")
            temporaire.write_text("".join(self._ligne(m) for m in self.mesures), "utf-8")
            os.replace(temporaire, self._fichier)

    @staticmethod
    def _ligne(m: Mesure) -> str:
        return ",".join("" if v is None else str(v) for v in m) + "\n"

    def noter(self, etat: Etat, maintenant: float | None = None) -> None:
        t = int(time.time() if maintenant is None else maintenant)
        mesure = Mesure(t, etat.ambiante, etat.consigne, phase(etat))
        derniere = self.mesures[-1] if self.mesures else None
        if derniere and (t <= derniere.t or (mesure[1:] == derniere[1:] and t - derniere.t < BATTEMENT)):
            return
        self.mesures.append(mesure)
        with self._fichier.open("a", encoding="utf-8") as f:
            f.write(self._ligne(mesure))
        if self.mesures[0].t < t - CONSERVATION - 86400:
            del self.mesures[: bisect_left(self.mesures, (t - CONSERVATION,))]

    def extrait(self, debut: int, fin: int) -> list[Mesure]:
        """Mesures de la période, avec la valeur déjà en cours à son début."""
        i = bisect_left(self.mesures, (debut,))
        j = bisect_left(self.mesures, (fin,))
        sortie = self.mesures[i:j]
        if i and debut - self.mesures[i - 1].t <= TROU and not (sortie and sortie[0].t == debut):
            sortie = [self.mesures[i - 1]._replace(t=debut), *sortie]
        return sortie

    def bilan(self, debut: int, fin: int) -> dict:
        mesures = self.extrait(debut, fin)
        en_marche = (ALLUMAGE, CHAUFFE)
        duree = 0
        allumages = 0
        for k, m in enumerate(mesures):
            suivante = mesures[k + 1].t if k + 1 < len(mesures) else fin
            if m.phase in en_marche:
                duree += min(suivante - m.t, TROU)
                if k and mesures[k - 1].phase not in en_marche:
                    allumages += 1
        pieces = [m.piece for m in mesures if m.piece is not None]
        return {"marche": duree, "allumages": allumages,
                "mini": min(pieces, default=None), "maxi": max(pieces, default=None)}

    def par_jour(self, debut: int, fin: int, zone: ZoneInfo) -> list[dict]:
        """Bilan de chaque jour civil, du plus récent au plus ancien."""
        jour = datetime.fromtimestamp(debut, zone).replace(hour=0, minute=0, second=0, microsecond=0)
        sortie = []
        while jour.timestamp() < fin:
            demain = jour + timedelta(days=1)  # heure locale : juste aussi aux changements d'heure
            bilan = self.bilan(max(debut, int(jour.timestamp())), min(fin, int(demain.timestamp())))
            if bilan["mini"] is not None:
                sortie.append({"jour": jour.strftime("%Y-%m-%d"), **bilan})
            jour = demain
        return sortie[::-1]
