"""Serveur web : l'appli, son API et le moteur de planning."""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import hmac
import logging
import os
import sys
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from aiohttp import web

from .historique import TROU, Historique
from .liaison import URL_LOCALE, LiaisonCloud, LiaisonDemo, LiaisonLocale, NonConnecte, normaliser
from .moteur import Moteur
from .planning import Cible, Invalide, calculer, valider, valider_niveau, valider_temp
from .stockage import Stockage

WEB = Path(__file__).parent / "web"
COOKIE = "poele"
DUREE_SESSION = 180 * 86400
PUBLICS = {"/", "/app.js", "/suivi.js", "/style.css", "/icone.svg", "/manifest.webmanifest", "/sante", "/api/connexion"}
MOTEUR = web.AppKey("moteur", Moteur)
CLE = web.AppKey("cle", bytes)
MOT_DE_PASSE = web.AppKey("mot_de_passe", str)
DEMO = web.AppKey("demo", bool)
ESSAIS = web.AppKey("essais", list)
ZONE = web.AppKey("zone", ZoneInfo)
PERIODES = {"24": 24, "168": 168, "720": 720}  # heures


# ------------------------------------------------------------------ session
def _jeton(cle: bytes, expire: int) -> str:
    return f"{expire}.{hmac.new(cle, str(expire).encode(), hashlib.sha256).hexdigest()}"


def _jeton_valide(cle: bytes, jeton: str) -> bool:
    expire = jeton.partition(".")[0]
    if not (expire.isascii() and expire.isdigit()) or int(expire) < time.time():
        return False
    return hmac.compare_digest(_jeton(cle, int(expire)).encode(), jeton.encode())


@web.middleware
async def garde(requete: web.Request, handler):
    try:
        if requete.path not in PUBLICS and not _jeton_valide(requete.app[CLE], requete.cookies.get(COOKIE, "")):
            reponse = web.json_response({"erreur": "Connexion nécessaire."}, status=401)
        else:
            reponse = await handler(requete)
    except Invalide as err:
        reponse = web.json_response({"erreur": str(err)}, status=400)
    except NonConnecte:
        reponse = web.json_response({"erreur": "Le poêle ne répond pas pour l'instant."}, status=503)
    reponse.headers["Content-Security-Policy"] = "default-src 'self'; frame-ancestors 'none'"
    reponse.headers["X-Content-Type-Options"] = "nosniff"
    reponse.headers["Referrer-Policy"] = "no-referrer"
    reponse.headers["Cache-Control"] = "no-store" if requete.path.startswith("/api/") else "no-cache"
    return reponse


async def _corps(requete: web.Request) -> dict:
    try:
        corps = await requete.json()
    except ValueError:
        corps = None
    if not isinstance(corps, dict):
        raise Invalide("Format incorrect.")
    return corps


async def connexion(requete: web.Request) -> web.Response:
    # Au plus 10 échecs par quart d'heure, toutes origines confondues.
    essais = requete.app[ESSAIS]
    essais[:] = [t for t in essais if time.monotonic() - t < 900]
    if len(essais) >= 10:
        return web.json_response({"erreur": "Trop d'essais. Réessayez dans un quart d'heure."}, status=429)
    recu = (await _corps(requete)).get("mot_de_passe")
    if not isinstance(recu, str) or not hmac.compare_digest(recu.encode(), requete.app[MOT_DE_PASSE].encode()):
        essais.append(time.monotonic())
        return web.json_response({"erreur": "Mot de passe incorrect."}, status=403)
    reponse = web.json_response({"ok": True})
    https = requete.secure or requete.headers.get("X-Forwarded-Proto") == "https"
    reponse.set_cookie(
        COOKIE, _jeton(requete.app[CLE], int(time.time()) + DUREE_SESSION),
        max_age=DUREE_SESSION, httponly=True, samesite="Strict", secure=https,
    )
    return reponse


async def deconnexion(_: web.Request) -> web.Response:
    reponse = web.json_response({"ok": True})
    reponse.del_cookie(COOKIE)
    return reponse


# ------------------------------------------------------------------ API
def _iso(instant: datetime | None) -> str | None:
    return instant.strftime("%Y-%m-%dT%H:%M") if instant else None


def _resume(cible: Cible) -> dict:
    return {"libelle": cible.libelle, "marche": cible.marche, "temp": cible.temp,
            "puissance": cible.puissance, "ventilation": cible.ventilation}


def _vue(app: web.Application) -> dict:
    m = app[MOTEUR]
    etat, moment = m.etat, m.moment
    suivant = calculer(m.config, moment.prochain) if moment and moment.prochain else None
    return {
        "demo": app[DEMO],
        "poele": etat and {
            "libelle": etat.libelle, "marche": etat.marche, "allumage": etat.allumage,
            "extinction": etat.extinction, "alarme": etat.alarme, "ambiante": etat.ambiante,
            "consigne": etat.consigne, "profil": etat.profil_special, "auto": etat.auto, "puissance": etat.puissance,
            "ventilation": etat.ventilation, "eco": etat.eco,
        },
        "en_cours": _resume(m.travail.cible) if m.travail else None,
        "derogation": m.derogation,
        "planning": moment and {
            "actuel": _resume(moment.cible),
            "prochain": _iso(moment.prochain),
            "suivant": _resume(suivant.cible) if suivant else None,
        },
        "config": m.config,
        "journal": m.stockage.donnees["journal"][:60],
    }


async def lire(requete: web.Request) -> web.Response:
    return web.json_response(_vue(requete.app))


async def historique(requete: web.Request) -> web.Response:
    heures = PERIODES.get(requete.query.get("heures", "24"))
    if heures is None:
        raise Invalide("Période inconnue.")
    h = requete.app[MOTEUR].historique
    fin = int(time.time()) + 1  # inclut la mesure de la seconde en cours
    debut = fin - heures * 3600
    return web.json_response({
        "debut": debut, "fin": fin, "trou": TROU,
        "mesures": h.extrait(debut, fin),
        "bilan": h.bilan(debut, fin),
        "jours": h.par_jour(debut, fin, requete.app[ZONE]),
    })


async def configurer(requete: web.Request) -> web.Response:
    await requete.app[MOTEUR].configurer(valider(await _corps(requete)))
    return web.json_response(_vue(requete.app))


async def commander(requete: web.Request) -> web.Response:
    corps = await _corps(requete)
    if corps.get("marche") is False:
        cible = Cible(marche=False)
    elif corps.get("marche") is True:
        cible = Cible(
            marche=True, temp=valider_temp(corps.get("temp")),
            puissance=valider_niveau(corps.get("puissance"), 1, 5, "Puissance"),
            ventilation=valider_niveau(corps.get("ventilation"), 0, 6, "Ventilation"),
        )
    else:
        raise Invalide("Format incorrect.")
    await requete.app[MOTEUR].commander(cible)
    return web.json_response(_vue(requete.app))


async def acquitter(requete: web.Request) -> web.Response:
    await requete.app[MOTEUR].acquitter()
    return web.json_response(_vue(requete.app))


async def sante(_: web.Request) -> web.Response:
    return web.Response(text="ok")


def _fichier(nom: str):
    async def servir(_: web.Request) -> web.FileResponse:
        return web.FileResponse(WEB / nom)

    return servir


def creer(liaison, stockage: Stockage, historique_: Historique, mot_de_passe: str, *, demo: bool = False,
          fuseau: str = "Europe/Paris", periode: float = 5.0) -> web.Application:
    zone = ZoneInfo(fuseau)
    app = web.Application(middlewares=[garde], client_max_size=64 * 1024)
    app[MOTEUR] = Moteur(liaison, stockage, lambda: datetime.now(zone).replace(tzinfo=None),
                         historique=historique_)
    app[ZONE] = zone
    # Changer le mot de passe ferme toutes les sessions.
    app[CLE] = hashlib.sha256((stockage.donnees["secret"] + mot_de_passe).encode()).digest()
    app[MOT_DE_PASSE] = mot_de_passe
    app[DEMO] = demo
    app[ESSAIS] = []

    async def cycle(app: web.Application):
        await liaison.demarrer()
        tache = asyncio.create_task(app[MOTEUR].boucle(periode))
        yield
        tache.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await tache
        await liaison.arreter()

    app.cleanup_ctx.append(cycle)
    app.router.add_get("/", _fichier("index.html"))
    for nom in ("app.js", "suivi.js", "style.css", "icone.svg", "manifest.webmanifest"):
        app.router.add_get(f"/{nom}", _fichier(nom))
    app.router.add_get("/sante", sante)
    app.router.add_post("/api/connexion", connexion)
    app.router.add_post("/api/deconnexion", deconnexion)
    app.router.add_get("/api/etat", lire)
    app.router.add_get("/api/historique", historique)
    app.router.add_put("/api/config", configurer)
    app.router.add_post("/api/commande", commander)
    app.router.add_post("/api/acquitter", acquitter)
    return app


async def _depuis_environnement() -> web.Application:
    env = os.environ
    mot_de_passe = env.get("POELE_MOT_DE_PASSE", "")
    if len(mot_de_passe) < 10:
        raise ValueError("POELE_MOT_DE_PASSE : 10 caractères minimum")
    mode = env.get("POELE_LIAISON", "cloud").strip().lower()
    if mode == "cloud":
        liaison = LiaisonCloud(*normaliser(env.get("POELE_SERIE", ""), env.get("POELE_MAC", "")))
    elif mode == "locale":
        liaison = LiaisonLocale(env.get("POELE_ADRESSE") or URL_LOCALE)
    elif mode == "demo":
        liaison = LiaisonDemo()
    else:
        raise ValueError("POELE_LIAISON : cloud, locale ou demo")
    dossier = env.get("POELE_DONNEES", "donnees")
    return creer(liaison, Stockage(dossier), Historique(dossier), mot_de_passe,
                 demo=mode == "demo", fuseau=env.get("POELE_FUSEAU", "Europe/Paris"))


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("aiohttp.access").setLevel(logging.WARNING)

    async def fabrique() -> web.Application:
        try:
            return await _depuis_environnement()
        except ValueError as err:
            sys.exit(f"Configuration incorrecte. {err}")

    web.run_app(fabrique(), port=int(os.environ.get("PORT", "8080")))


if __name__ == "__main__":
    main()
