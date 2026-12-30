"""Liaisons réelles contre de faux serveurs, et API web."""

import asyncio
import json
from dataclasses import replace

from aiohttp import CookieJar, web
from aiohttp.test_utils import TestClient, TestServer

from poele.historique import Historique
from poele.liaison import LiaisonCloud, LiaisonDemo, LiaisonLocale, normaliser
from poele.protocole import DEMANDE_ETAT, cmd_consigne, lire_etat
from poele.serveur import creer
from poele.stockage import Stockage

CHAMPS = {1: 13, 2: 6, 6: 37, 22: 1, 23: 0, 25: 0, 26: 38, 29: 13}
TRAME = "|".join(["01"] + [format(CHAMPS.get(i, 0), "x") for i in range(1, 61)])
RAPIDE = dict(intervalle=0.2, attente=(0.05, 0.1), espacement=0.01)


async def attendre(condition):
    async with asyncio.timeout(5):
        while not condition():
            await asyncio.sleep(0.02)


def test_trame():
    e = lire_etat(TRAME)
    assert (e.libelle, e.ambiante, e.consigne, e.puissance, e.auto) == ("Puissance 3", 18.5, 19, 3, True)
    assert [replace(e, profil=n, auto=x).mode for n, x in
            ((13, True), (3, True), (11, True), (0, False), (4, True), (None, None))] == [
                "confort", "confort", "dynamic", "manuel", "power", None]
    assert lire_etat("00|1") is None and lire_etat("01|zz") is None and lire_etat("") is None
    assert normaliser("ab 123456", "aa:bb:cc:dd:ee:ff") == ("AB123456", "AABBCCDDEEFF")


def test_liaison_locale_et_reconnexion():
    async def scenario():
        recus, sockets = [], []

        async def poele(requete):
            ws = web.WebSocketResponse()
            await ws.prepare(requete)
            sockets.append(ws)
            async for m in ws:
                recus.append(m.data)
                if m.data == DEMANDE_ETAT:
                    await ws.send_str(TRAME)
            return ws

        app = web.Application()
        app.router.add_get("/", poele)
        async with TestServer(app) as serveur:
            l = LiaisonLocale(str(serveur.make_url("/")), **RAPIDE)
            await l.demarrer()
            await attendre(lambda: l.etat)
            await l.envoyer(cmd_consigne(20.5))
            await attendre(lambda: "C|WriteParametri|42|41" in recus)
            await sockets[0].close()
            await attendre(lambda: len(sockets) == 2 and l.connecte)
            await l.arreter()

    asyncio.run(scenario())


def test_liaison_cloud():
    async def scenario():
        recus = []

        async def cloud(requete):
            assert requete.query["EIO"] == "3"
            ws = web.WebSocketResponse()
            await ws.prepare(requete)
            await ws.send_str('0{"sid":"x","upgrades":[],"pingInterval":25000,"pingTimeout":5000}')
            await ws.send_str("40")
            async for m in ws:
                if m.data.startswith("42"):
                    nom, corps = json.loads(m.data[2:])
                    recus.append((nom, corps))
                    if corps.get("richiesta") == DEMANDE_ETAT:
                        await ws.send_str("42" + json.dumps(["rispondo", {"stringaRicevuta": TRAME}]))
            return ws

        app = web.Application()
        app.router.add_get("/socket.io/", cloud)
        async with TestServer(app) as serveur:
            l = LiaisonCloud("AB123456", "AABBCCDDEEFF", url=str(serveur.make_url("")), **RAPIDE)
            await l.demarrer()
            await attendre(lambda: l.etat)
            await l.envoyer(cmd_consigne(20))
            ident = {"serialNumber": "AB123456", "macAddress": "AABBCCDDEEFF"}
            assert recus[0] == ("join", {**ident, "type": "Android-App"})
            await attendre(lambda: ("chiedo", {**ident, "tipoChiamata": 1, "richiesta": "C|WriteParametri|42|40"}) in recus)
            await l.arreter()

    asyncio.run(scenario())


def test_api(tmp_path):
    async def scenario():
        app = creer(LiaisonDemo(), Stockage(tmp_path), Historique(tmp_path), "motdepasse!", demo=True, periode=0.05)
        async with TestClient(TestServer(app), cookie_jar=CookieJar(unsafe=True)) as c:
            assert (await c.get("/")).status == 200
            assert (await c.get("/api/etat")).status == 401
            assert (await c.put("/api/config", json={})).status == 401
            assert (await c.get("/api/etat", cookies={"poele": "9999999999.abc"})).status == 401
            assert (await c.post("/api/connexion", json={"mot_de_passe": "non"})).status == 403
            assert (await c.post("/api/connexion", json={"mot_de_passe": "motdepasse!"})).status == 200
            etat = await (await c.get("/api/etat")).json()
            assert etat["poele"]["libelle"] == "Éteint"
            assert (await c.put("/api/config", json={"actif": 1})).status == 400
            assert (await c.put("/api/config", data=b"[")).status == 400
            assert (await c.put("/api/config", json=etat["config"])).status == 200
            assert (await c.post("/api/commande", json={"marche": True, "temp": 99})).status == 400
            r = await c.post("/api/commande", json={"marche": True, "temp": 21, "puissance": None, "ventilation": 2})
            assert (await r.json())["poele"]["marche"]
            h = await (await c.get("/api/historique?heures=24")).json()
            assert h["mesures"] and h["bilan"]["mini"] == 18
            assert (await c.get("/api/historique?heures=9")).status == 400
            await c.post("/api/deconnexion")
            assert (await c.get("/api/etat")).status == 401
            for _ in range(9):
                await c.post("/api/connexion", json={"mot_de_passe": "non"})
            assert (await c.post("/api/connexion", json={"mot_de_passe": "motdepasse!"})).status == 429

    asyncio.run(scenario())
