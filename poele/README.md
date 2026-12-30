# Mon poêle

Appli web pour programmer un poêle MCZ **Maestro de première génération** (ancienne appli « MCZ Maestro »),
y compris hors de chez soi.

- Planning par jour, autant de plages que voulu : température, mode (Dynamic, Comfort, Overnight, Manual), puissance, ventilation.
- Absence : poêle éteint ou température réduite jusqu'à la date de retour.
- Suivi : courbes de la température et de la consigne, périodes de marche, bilan par jour (90 jours conservés).
- Commande directe, valable jusqu'au prochain changement du planning.
- Chaque ordre est vérifié dans l'état renvoyé par le poêle, avec trois essais au plus. Tout est noté dans un journal.

Le serveur doit rester allumé : c'est lui qui suit le planning, pas le téléphone.

> Projet personnel, sans lien avec MCZ. Il a été testé avec un poêle simulé, **pas encore avec un vrai poêle** :
> faites les premiers essais en étant devant. L'appli ne remplace ni les sécurités du poêle ni l'entretien.
> Avant un allumage à distance, le brasero doit être propre, la porte fermée et rien ne doit gêner devant l'appareil.

## 1. Choisir la liaison

| `POELE_LIAISON` | Quand | Où installer le serveur |
|---|---|---|
| `cloud` | Le poêle est relié à la box (mode « à distance » de l'ancienne appli) | N'importe où : hébergeur en ligne ou appareil à la maison |
| `locale` | Le poêle n'est pas relié à la box | À la maison, sur un appareil connecté au Wi-Fi du poêle |
| `demo` | Essayer sans poêle | N'importe où |

**Vérification avant d'aller plus loin :** pour `cloud`, l'ancienne appli MCZ doit piloter le poêle avec le Wi-Fi du
téléphone coupé (en 4G/5G). Sinon, cette appli-ci n'y arrivera pas non plus.

En `locale`, l'appareil a besoin de deux connexions pour être joignable de l'extérieur : le Wi-Fi du poêle, et un câble
réseau vers la box.

## 2. Installer

Avec Docker :

```sh
cp .env.example .env     # puis compléter
docker compose up -d --build
```

Sur un Mac, avec Python 3.11 ou plus : `bash mac.sh`. Le planning s'arrête si le Mac s'éteint ou si son capot est fermé.

Sans Docker (Python 3.11 ou plus) :

```sh
pip install -r requirements.txt
POELE_LIAISON=demo POELE_MOT_DE_PASSE=demonstration python -m poele.serveur
```

L'appli s'ouvre sur `http://<adresse>:8080`. Sur le téléphone, « Ajouter à l'écran d'accueil » l'installe comme une appli.

| Variable | Rôle |
|---|---|
| `POELE_MOT_DE_PASSE` | Obligatoire, 10 caractères minimum |
| `POELE_SERIE`, `POELE_MAC` | Liaison `cloud` : à lire sur l'étiquette du poêle |
| `POELE_ADRESSE` | Liaison `locale`, par défaut `ws://192.168.120.1:81` |
| `POELE_DONNEES` | Dossier des réglages, à conserver entre les redémarrages (`/donnees` dans Docker) |
| `POELE_FUSEAU` | Par défaut `Europe/Paris` |
| `PORT` | Par défaut `8080` |

Chez un hébergeur, il faut une offre **sans mise en veille** et **avec stockage persistant**, un seul exemplaire du
serveur, et une adresse en `https`.

**Ne publiez jamais le numéro de série et l'adresse MAC :** ils suffisent à piloter le poêle. Le dépôt est public ;
le fichier `.env` est ignoré par git.

### Exemple : Railway

1. Nouveau projet depuis ce dépôt GitHub, branche contenant `poele/`, « Root Directory » = `/poele`.
2. Ajouter un volume monté sur `/donnees`.
3. Renseigner `POELE_LIAISON=cloud`, `POELE_SERIE`, `POELE_MAC` et `POELE_MOT_DE_PASSE` dans « Variables ».
4. Générer un domaine public dans les réglages réseau, puis ouvrir l'adresse.

## Bon à savoir

- Mêmes modes que l'appli MCZ : Dynamic, Comfort, Overnight, Manual et, en commande directe seulement, Power. Après Power (20 min), le
  poêle est remis en Dynamic.
- Le planning coupe la programmation interne du poêle (« Chrono ») pour éviter que les deux se contredisent.
- En alarme, le poêle n'est jamais rallumé automatiquement. Après acquittement, le planning attend la plage suivante.
- Désactiver le planning laisse le poêle dans son état actuel.
- La puissance et la ventilation demandées sont envoyées mais ne peuvent pas être vérifiées : le poêle renvoie son
  régime réel, pas la demande.

## Développement

```sh
pip install -r requirements-dev.txt && python -m pytest
```

`protocole.py` (trames), `liaison.py` (connexions), `planning.py` (calcul), `moteur.py` (application et vérification),
`historique.py` (mesures), `serveur.py` (web). `socketio_client.py` vient de [Alardware/mcz-maestro](https://github.com/Alardware/mcz-maestro)
(MIT), dont le code a aussi servi de documentation du protocole.
