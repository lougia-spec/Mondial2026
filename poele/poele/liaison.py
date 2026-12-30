"""Liaisons avec le poêle.

- LiaisonCloud : par Internet, si le poêle est relié à la box ;
- LiaisonLocale : en direct, depuis un appareil connecté au Wi-Fi du poêle ;
- LiaisonDemo : poêle simulé.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import re
import time
from collections.abc import Callable
from typing import Any

import aiohttp

from .protocole import DEMANDE_ETAT, Etat, lire_etat
from .socketio_client import SocketIOClient, SocketIOError

_LOG = logging.getLogger(__name__)
URL_CLOUD = "http://app.mcz.it:9000"
URL_LOCALE = "ws://192.168.120.1:81"  # adresse du poêle sur son propre Wi-Fi


class NonConnecte(Exception):
    """Commande impossible : pas de liaison."""


def normaliser(serie: str, mac: str) -> tuple[str, str]:
    serie = re.sub(r"\s", "", serie).upper()
    mac = re.sub(r"[\s:.\-]", "", mac).upper()
    if not re.fullmatch(r"[0-9A-Z]{6,20}", serie):
        raise ValueError("POELE_SERIE : numéro de série incorrect")
    if not re.fullmatch(r"[0-9A-F]{12}", mac):
        raise ValueError("POELE_MAC : adresse MAC incorrecte (12 caractères 0-9 A-F)")
    return serie, mac


class _Session:
    """Ce que chaque type de liaison doit fournir une fois ouverte."""

    connected: bool

    async def demander(self, demande: str) -> None: ...

    async def close(self) -> None: ...


class _SessionCloud(_Session):
    def __init__(self, client: SocketIOClient, identite: dict[str, str]) -> None:
        self._client = client
        self._identite = identite

    @property
    def connected(self) -> bool:
        return self._client.connected

    async def demander(self, demande: str) -> None:
        try:
            await self._client.emit("chiedo", {**self._identite, "tipoChiamata": 1, "richiesta": demande})
        except SocketIOError as err:
            raise NonConnecte(str(err)) from err

    async def close(self) -> None:
        await self._client.close()


class _SessionLocale(_Session):
    def __init__(self, ws: aiohttp.ClientWebSocketResponse, recevoir: Callable[[Any], None]) -> None:
        self._ws = ws
        self._recevoir = recevoir
        self._lecteur = asyncio.create_task(self._lire())

    @property
    def connected(self) -> bool:
        return not self._ws.closed and not self._lecteur.done()

    async def _lire(self) -> None:
        async for message in self._ws:
            if message.type == aiohttp.WSMsgType.TEXT:
                self._recevoir(message.data)

    async def demander(self, demande: str) -> None:
        try:
            await self._ws.send_str(demande)
        except (ConnectionError, RuntimeError, aiohttp.ClientError) as err:
            raise NonConnecte(str(err)) from err

    async def close(self) -> None:
        self._lecteur.cancel()
        await self._ws.close()


class _Liaison:
    """Session permanente : reconnexion, relève régulière de l'état, commandes espacées."""

    def __init__(
        self, *, intervalle: float = 30.0, silence_max: float = 120.0,
        attente: tuple[float, float] = (5.0, 60.0), espacement: float = 1.0,
    ) -> None:
        self._intervalle = intervalle
        self._silence_max = silence_max
        self._attente = attente
        self._espacement = espacement
        self._client: _Session | None = None
        self._verrou = asyncio.Lock()
        self._tache: asyncio.Task | None = None
        self._rappel: asyncio.Task | None = None
        self.etat: Etat | None = None
        self.recu_a = 0.0  # time.monotonic()
        self.erreur = False  # la dernière tentative de connexion a échoué

    async def _ouvrir(self, session: aiohttp.ClientSession) -> _Session:
        raise NotImplementedError

    @property
    def connecte(self) -> bool:
        return self._client is not None and self._client.connected

    async def demarrer(self) -> None:
        self._tache = asyncio.create_task(self._boucle())

    async def arreter(self) -> None:
        for tache in (self._rappel, self._tache):
            if tache:
                tache.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await tache

    async def _boucle(self) -> None:
        attente = self._attente[0]
        async with aiohttp.ClientSession() as session:
            while True:
                client: _Session | None = None
                debut = time.monotonic()
                try:
                    client = self._client = await self._ouvrir(session)
                    self.erreur = False
                    while client.connected:
                        await self._emettre(DEMANDE_ETAT)
                        await asyncio.sleep(self._intervalle)
                        if time.monotonic() - max(self.recu_a, debut) > self._silence_max:
                            _LOG.warning("Le poêle ne répond plus, nouvelle connexion")
                            break
                        if self.recu_a > debut:
                            attente = self._attente[0]
                except (SocketIOError, NonConnecte, aiohttp.ClientError, TimeoutError) as err:
                    self.erreur = True
                    _LOG.warning("Liaison avec le poêle : %r", err)
                finally:
                    self._client = None
                    if client:
                        await client.close()
                await asyncio.sleep(attente)
                attente = min(attente * 2, self._attente[1])

    def _recevoir(self, trame: Any) -> None:
        etat = lire_etat(trame) if isinstance(trame, str) else None
        if etat:
            self.etat, self.recu_a = etat, time.monotonic()

    async def _emettre(self, demande: str) -> None:
        async with self._verrou:
            client = self._client
            if client is None:
                raise NonConnecte
            await client.demander(demande)
            await asyncio.sleep(self._espacement)  # le module du poêle perd les rafales

    async def envoyer(self, commande: str) -> None:
        await self._emettre(commande)
        if self._rappel:
            self._rappel.cancel()
        self._rappel = asyncio.create_task(self._relire())

    async def _relire(self) -> None:
        await asyncio.sleep(3)
        with contextlib.suppress(NonConnecte):
            await self._emettre(DEMANDE_ETAT)


class LiaisonCloud(_Liaison):
    """Par le cloud MCZ, comme l'ancienne appli en mode « à distance »."""

    def __init__(self, serie: str, mac: str, *, url: str = URL_CLOUD, **reglages: Any) -> None:
        super().__init__(**reglages)
        self._identite = {"serialNumber": serie, "macAddress": mac}
        self._url = url

    def _evenement(self, nom: str, donnees: Any) -> None:
        if nom == "rispondo" and isinstance(donnees, dict):
            self._recevoir(donnees.get("stringaRicevuta"))

    async def _ouvrir(self, session: aiohttp.ClientSession) -> _Session:
        client = SocketIOClient(session, self._url, self._evenement)
        try:
            await client.connect()
            await client.emit("join", {**self._identite, "type": "Android-App"})
        except BaseException:
            await client.close()
            raise
        return _SessionCloud(client, self._identite)


class LiaisonLocale(_Liaison):
    """En direct sur le Wi-Fi du poêle, comme l'ancienne appli en mode « maison »."""

    def __init__(self, url: str = URL_LOCALE, **reglages: Any) -> None:
        super().__init__(**reglages)
        self._url = url

    async def _ouvrir(self, session: aiohttp.ClientSession) -> _Session:
        ws = await session.ws_connect(self._url, timeout=aiohttp.ClientWSTimeout(ws_close=5))
        return _SessionLocale(ws, self._recevoir)


class LiaisonDemo:
    """Poêle simulé, en accéléré : s'allume en 40 s, s'éteint en 20 s."""

    connecte = True
    erreur = False

    def __init__(self) -> None:
        self._v = dict(code=0, ventilation=6, ambiante=18.0, auto=True, eco=False, chrono=False,
                       consigne=19.0, puissance=None, profil=1)
        self._manuel = 3
        self._profil_a = 0.0
        self._depuis = time.monotonic()
        self._temp = 18.0
        self._tache: asyncio.Task | None = None
        self._publier()

    def _publier(self) -> None:
        self.etat = Etat(**self._v)
        self.recu_a = time.monotonic()

    async def demarrer(self) -> None:
        self._tache = asyncio.create_task(self._boucle())

    async def arreter(self) -> None:
        if self._tache:
            self._tache.cancel()

    async def _boucle(self) -> None:
        while True:
            await asyncio.sleep(2)
            self._avancer()

    def _avancer(self) -> None:
        v, duree = self._v, time.monotonic() - self._depuis
        if v["code"] in range(1, 11) and duree > 10:
            v["code"] = {1: 3, 3: 4, 4: 10}.get(v["code"], 13)
            self._depuis = time.monotonic()
            if v["code"] == 13:
                v["auto"], v["eco"] = False, False  # comme certains vrais poêles après un allumage
        elif v["code"] in (40, 41) and duree > 10:
            v["code"] = 41 if v["code"] == 40 else 0
            self._depuis = time.monotonic()
        if 11 <= v["code"] <= 15:
            ecart = v["consigne"] - self._temp
            v["puissance"] = (5 if ecart > 2 else 3 if ecart > 0.5 else 1) if v["auto"] else self._manuel
            v["code"] = 10 + v["puissance"]
            self._temp += 0.01 * v["puissance"]
        else:
            v["puissance"] = None
        if v["profil"] == 4 and time.monotonic() - self._profil_a > 30:
            v["profil"], v["auto"] = 0, False  # fin du mode Power
        self._temp -= 0.002 * (self._temp - 12)
        v["ambiante"] = round(self._temp * 2) / 2
        self._publier()

    async def envoyer(self, commande: str) -> None:
        _, _, parametre, valeur = commande.split("|")
        p, n, v = int(parametre), int(valeur), self._v
        if p == 34:
            if n == 1 and v["code"] == 0:
                v["code"], self._depuis = 1, time.monotonic()
            elif n == 40 and v["code"] not in (0, 40, 41):
                v["code"], self._depuis = 40, time.monotonic()
        elif p == 42:
            v["consigne"] = n / 2
        elif p == 36:
            self._manuel = n
        elif p == 37:
            v["ventilation"] = n
        elif p in (40, 41, 1111):
            v[{40: "auto", 41: "eco", 1111: "chrono"}[p]] = bool(n)
        elif p == 149:
            v["profil"], self._profil_a = n, time.monotonic()
        elif p == 1 and v["code"] >= 50:
            v["code"] = 0
        self._avancer()
