#!/bin/bash
# Installe (la première fois) puis lance l'appli sur un Mac : bash mac.sh
# Réglages et données dans ~/.poele. Pour ressaisir les identifiants : bash mac.sh --identifiants
set -eu
cd "$(dirname "$0")"
DOSSIER="$HOME/.poele"
mkdir -p "$DOSSIER"
chmod 700 "$DOSSIER"

PYTHON=""
for p in python3.14 python3.13 python3.12 python3.11 python3; do
  if command -v "$p" >/dev/null && "$p" -c 'import sys; sys.exit(sys.version_info < (3, 11))' 2>/dev/null; then
    PYTHON="$p"
    break
  fi
done
if [ -z "$PYTHON" ]; then
  echo "Il manque Python 3.11 ou plus. Installez-le depuis https://www.python.org/downloads/ puis relancez."
  exit 1
fi

if [ ! -f "$DOSSIER/env" ] || [ "${1:-}" = "--identifiants" ]; then
  echo "Identifiants du poêle (appli MCZ > Liste des dispositifs). Ils restent sur ce Mac."
  read -r -p "Numéro de série : " serie
  read -r -p "Adresse MAC : " mac
  while :; do
    read -r -s -p "Choisissez un mot de passe pour l'appli (10 caractères minimum, invisible à la saisie) : " mdp
    echo
    [ "${#mdp}" -ge 10 ] && break
    echo "Trop court."
  done
  (umask 077; printf '%s\n%s\n%s\n' "$serie" "$mac" "$mdp" > "$DOSSIER/env")
fi
{ read -r POELE_SERIE; read -r POELE_MAC; read -r POELE_MOT_DE_PASSE; } < "$DOSSIER/env"
export POELE_SERIE POELE_MAC POELE_MOT_DE_PASSE
export POELE_LIAISON="${POELE_LIAISON:-cloud}" POELE_DONNEES="$DOSSIER/donnees"

[ -x "$DOSSIER/venv/bin/python" ] || "$PYTHON" -m venv "$DOSSIER/venv"
echo "Préparation…"
"$DOSSIER/venv/bin/python" -m pip install -q --disable-pip-version-check -r requirements.txt

echo
echo "Sur ce Mac :      http://localhost:${PORT:-8080}"
echo "Sur l'iPhone :    http://$(scutil --get LocalHostName 2>/dev/null || hostname).local:${PORT:-8080}  (même Wi-Fi)"
echo "Laissez cette fenêtre ouverte. Pour arrêter : Ctrl + C. Identifiants à corriger : bash mac.sh --identifiants"
echo
# caffeinate empêche la mise en veille automatique (pas celle due au capot fermé).
exec caffeinate -i "$DOSSIER/venv/bin/python" -m poele.serveur
