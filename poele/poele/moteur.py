"""Applique le planning au poêle et vérifie qu'il a obéi.

Le planning n'agit qu'aux transitions : une commande faite entre-temps (appli,
télécommande) tient jusqu'au prochain changement. Chaque application est
comparée à l'état renvoyé par le poêle, puis répétée un nombre limité de fois.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime
from typing import Any

from . import protocole as mcz
from .historique import Historique
from .liaison import NonConnecte
from .planning import Cible, Moment, calculer, valider_mode
from .stockage import Stockage

_LOG = logging.getLogger(__name__)

FRAICHEUR = 180.0  # au-delà, l'état connu n'est plus fiable
ESSAIS_MAX = 3
DELAI_ESSAI = 60.0  # laisse au poêle le temps de répondre avant de répéter
DELAI_SURCHAUFFE = 300.0


@dataclass
class Travail:
    """Une cible en cours d'application."""

    cible: Cible
    essais: dict[str, int] = field(default_factory=dict)
    envoye_a: float = float("-inf")
    complements: bool = False  # puissance et ventilation envoyées


class Moteur:
    def __init__(
        self, liaison: Any, stockage: Stockage, horloge: Callable[[], datetime],
        mono: Callable[[], float] = time.monotonic, historique: Historique | None = None,
    ) -> None:
        self.liaison = liaison
        self.stockage = stockage
        self.historique = historique
        self._horloge = horloge
        self._mono = mono
        self._verrou = asyncio.Lock()
        self.travail: Travail | None = None
        self._en_allumage = False
        self._alarme: int | None = None
        self._surchauffe_a = float("-inf")
        active = stockage.donnees["active"]
        self._active = Cible(**{**active, **valider_mode(active, power=True)}) if active else None
        self._apres_power = False

    # -------------------------------------------------------------- accès
    @property
    def config(self) -> dict:
        return self.stockage.donnees["config"]

    @property
    def moment(self) -> Moment | None:
        return calculer(self.config, self._horloge())

    @property
    def etat(self) -> mcz.Etat | None:
        """État du poêle, seulement s'il est récent."""
        l = self.liaison
        if l.connecte and l.etat and self._mono() - l.recu_a <= FRAICHEUR:
            return l.etat
        return None

    @property
    def derogation(self) -> bool:
        """Une commande directe remplace le planning jusqu'au prochain changement."""
        return self.config["actif"] and self._active is not None and self._active.cle == "direct"

    def noter(self, texte: str, probleme: bool = False) -> None:
        _LOG.info(texte)
        self.stockage.noter(self._horloge().strftime("%Y-%m-%dT%H:%M"), texte, probleme)

    # -------------------------------------------------------------- actions de l'utilisateur
    async def configurer(self, config: dict) -> None:
        async with self._verrou:
            avant = self.config["actif"]
            self.stockage.donnees["config"] = config
            if config["actif"] and not avant:
                self.stockage.donnees["cle"] = None  # appliquer tout de suite
                self.noter("Planning activé")
            elif avant and not config["actif"]:
                self.travail = None
                self.noter("Planning désactivé : le poêle reste dans son état actuel")
            self.stockage.enregistrer()
        await self.tic()

    async def commander(self, cible: Cible) -> None:
        async with self._verrou:
            if self.etat is None:
                raise NonConnecte
            moment = self.moment
            self.stockage.donnees["cle"] = moment.cible.cle if moment else None
            self._lancer(replace(cible, cle="direct", libelle="Commande directe", eco=self.config["eco"]))
        await self.tic()

    async def acquitter(self) -> None:
        async with self._verrou:
            if self.etat is None:
                raise NonConnecte
            await self.liaison.envoyer(mcz.cmd_acquitter())
            self.noter("Alarme acquittée depuis l'appli")

    # -------------------------------------------------------------- boucle
    async def boucle(self, periode: float = 5.0) -> None:
        while True:
            try:
                await self.tic()
            except Exception:  # une erreur ne doit pas arrêter le planning
                _LOG.exception("Erreur du moteur")
            await asyncio.sleep(periode)

    async def tic(self) -> None:
        async with self._verrou:
            moment = self.moment
            if moment and moment.cible.cle != self.stockage.donnees["cle"]:
                # Pas encore marquée comme traitée : un redémarrage la reprendra.
                if self.travail is None or self.travail.cible.cle != moment.cible.cle:
                    self._lancer(moment.cible)
            etat = self.etat
            if etat is None:
                return
            if self.historique:
                try:
                    self.historique.noter(etat)
                except OSError:  # disque plein : le pilotage du poêle passe avant les courbes
                    _LOG.exception("Historique non enregistré")
            try:
                self._surveiller(etat)
                await self._surchauffe(etat)
                if self.travail:
                    await self._avancer(self.travail, etat)
            except NonConnecte:
                pass  # repris au prochain tic

    def _lancer(self, cible: Cible) -> None:
        self.travail = Travail(cible)
        self._apres_power = False
        self._active = cible
        self.stockage.donnees["active"] = asdict(cible)
        self.stockage.enregistrer()

    def _finir(self, texte: str, probleme: bool = False) -> None:
        assert self.travail
        if self.travail.cible.cle != "direct":
            self.stockage.donnees["cle"] = self.travail.cible.cle
        self.travail = None
        self.noter(texte, probleme)

    def _surveiller(self, etat: mcz.Etat) -> None:
        if etat.alarme and etat.code != self._alarme:
            self.noter(f"Alarme du poêle : {etat.libelle}", True)
        self._alarme = etat.code if etat.alarme else None
        # Après un allumage (redémarrage éco compris), le poêle peut revenir en
        # manuel : on remet les réglages demandés.
        if self._en_allumage and etat.etabli and not self.travail and self._active and self._active.marche:
            self.travail = Travail(self._active)
        # Power s'arrête tout seul après 20 minutes : on revient alors en Dynamic.
        if self._apres_power and etat.etabli and etat.mode != "power" and not self.travail:
            self._apres_power = False
            self.travail = Travail(self._active)
        self._en_allumage = etat.allumage

    def _trop_chaud(self, etat: mcz.Etat) -> bool:
        return etat.ambiante is not None and etat.ambiante >= self.config["temp_max"]

    async def _surchauffe(self, etat: mcz.Etat) -> None:
        """En manuel le poêle ne s'arrête pas à la consigne : on repasse en auto."""
        if etat.etabli and etat.mode in ("manuel", "power") and self._trop_chaud(etat):
            if self._mono() - self._surchauffe_a >= DELAI_SURCHAUFFE:
                self._surchauffe_a = self._mono()
                for commande in mcz.cmds_mode("dynamic"):
                    await self.liaison.envoyer(commande)
                self.noter(f"Pièce à {etat.ambiante:g} °C : retour en mode Dynamic", True)

    async def _avancer(self, t: Travail, etat: mcz.Etat) -> None:
        c = t.cible
        if etat.alarme:
            self._finir(f"{c.libelle} : non appliqué, le poêle est en alarme", True)
            return
        # Attendre une réponse postérieure au dernier envoi.
        if self.liaison.recu_a <= t.envoye_a:
            return

        if not c.marche:
            if etat.eteint or etat.extinction:
                self._finir(f"{c.libelle} : poêle éteint")
            elif etat.marche:
                await self._essayer(t, "l'extinction", [mcz.cmd_marche(False)])
            return

        if etat.eteint:
            commandes = [mcz.cmd_chrono(False)] if etat.chrono else []
            commandes += [mcz.cmd_consigne(c.temp), mcz.cmd_marche(True)]
            await self._essayer(t, "l'allumage", commandes)
            return
        if etat.allumage and etat.consigne != c.temp and t.essais.get("la consigne", 0) < ESSAIS_MAX:
            # Sans attendre la flamme ; si le poêle l'ignore, elle sera renvoyée ensuite.
            await self._essayer(t, "la consigne", [mcz.cmd_consigne(c.temp)])
            return
        if not etat.etabli:
            return  # allumage, extinction ou diagnostic en cours : patienter

        mode = "dynamic" if c.mode in ("manuel", "power") and self._trop_chaud(etat) else c.mode
        commandes = []
        if etat.chrono:
            commandes.append(mcz.cmd_chrono(False))
        if etat.mode != mode:  # avant la consigne : un mode peut apporter la sienne
            commandes += mcz.cmds_mode(mode)
        if etat.consigne != c.temp and etat.mode != "power":
            commandes.append(mcz.cmd_consigne(c.temp))
        if c.eco is not None and etat.eco != c.eco:
            commandes.append(mcz.cmd_eco(c.eco))
        if commandes:
            await self._essayer(t, "les réglages", commandes)
            return
        if not t.complements:
            # Envoyés une fois le bon mode en place ; la valeur relue suit le
            # régime réel et ne permet pas de vérifier la demande.
            if mode == "manuel":
                await self.liaison.envoyer(mcz.cmd_puissance(c.puissance))
            if c.ventilation is not None:
                await self.liaison.envoyer(mcz.cmd_ventilation(c.ventilation))
            t.complements = True
        if mode == "power":
            self._active = replace(c, mode="dynamic")
            self._apres_power = True
        regime = f"mode {mcz.MODES[mode]}" + (f", puissance {c.puissance}" if mode == "manuel" else "")
        self._finir(f"{c.libelle} : {c.temp:g} °C, {regime}")

    async def _essayer(self, t: Travail, quoi: str, commandes: list[str]) -> None:
        maintenant = self._mono()
        essais = t.essais.get(quoi, 0)
        if essais and maintenant - t.envoye_a < DELAI_ESSAI:
            return
        if essais >= ESSAIS_MAX:
            self._finir(f"{t.cible.libelle} : le poêle n'a pas confirmé {quoi} après {ESSAIS_MAX} essais", True)
            return
        for commande in commandes:
            await self.liaison.envoyer(commande)
        # Compté seulement si tout est parti : une coupure ne consomme pas d'essai.
        t.essais[quoi] = essais + 1
        t.envoye_a = self._mono()
