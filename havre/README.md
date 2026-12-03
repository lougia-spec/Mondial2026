# ⚓ Pronos Havrais

Concours de pronostics entre amis sur les matchs des clubs professionnels du Havre
(HAC football, HAC féminines, STB basket, HAC handball, Dock's hockey… liste modifiable).

## Fonctionnalités
- Inscription / connexion par **pseudo + code PIN** (4 chiffres, stocké haché)
- Pronostics modifiables **jusqu'au coup d'envoi** (heure de Paris), verrouillés ensuite
- **Barème adapté à chaque sport** (au basket, l'écart compte autant que le vainqueur ; pas de nul au basket/hockey/volley)
- **Coefficient** par match (derby, coupe…) qui multiplie les points
- Classement général et **par sport**, top 5 dans la barre latérale
- Pronos des autres joueurs dévoilés au coup d'envoi, avec tendances
- Espace **admin** : clubs, calendrier, saisie/correction des résultats, reset des PIN

## Lancer en local
```bash
pip install -r requirements.txt
export HAVRE_ADMIN_PASSWORD=monmotdepasse   # ou .streamlit/secrets.toml à la racine du dépôt
streamlit run havre/app.py
python havre/test_havre.py                  # tests
```

## Stockage
- Par défaut : SQLite dans `havre/data/pronos.db` (chemin modifiable via `HAVRE_DB_PATH`).
- **Sur Streamlit Cloud, le disque est effacé à chaque redémarrage** : configure un Google Sheet
  (`[havre] sheet_key` + `[gcp_service_account]`, modèle : `havre/.streamlit/secrets.toml.example`).
  Les onglets `clubs`, `matchs`, `joueurs`, `pronos` sont créés automatiquement.

Pour déployer sur Streamlit Cloud : nouvelle app sur ce dépôt, fichier principal `havre/app.py`.
