"""Barème des points, adapté à chaque sport.

Un pronostic est toujours exprimé du point de vue du club havrais :
(score du club havrais, score de l'adversaire).
"""

# Pour chaque sport :
#   - nul_possible : le match nul existe-t-il ?
#   - resultat     : points pour le bon résultat (victoire / nul / défaite)
#   - ecart        : bonus si l'écart prédit est proche de l'écart réel,
#                    liste de (tolérance, points), du plus précis au plus large
#   - exact        : bonus supplémentaire pour le score exact
#   - max_score    : borne haute de saisie d'un score
SPORTS = {
    "Football": {
        "emoji": "⚽", "nul_possible": True, "resultat": 1,
        "ecart": [], "exact": 2, "max_score": 15,
    },
    "Basket": {
        "emoji": "🏀", "nul_possible": False, "resultat": 2,
        "ecart": [(3, 2), (7, 1)], "exact": 5, "max_score": 200,
    },
    "Handball": {
        "emoji": "🤾", "nul_possible": True, "resultat": 2,
        "ecart": [(0, 2), (2, 1)], "exact": 3, "max_score": 60,
    },
    "Hockey sur glace": {
        "emoji": "🏒", "nul_possible": False, "resultat": 1,
        "ecart": [(0, 1)], "exact": 2, "max_score": 15,
    },
    "Rugby": {
        "emoji": "🏉", "nul_possible": True, "resultat": 2,
        "ecart": [(3, 2), (7, 1)], "exact": 5, "max_score": 100,
    },
    "Volley": {
        "emoji": "🏐", "nul_possible": False, "resultat": 2,
        "ecart": [], "exact": 2, "max_score": 3,
    },
    "Autre": {
        "emoji": "🏆", "nul_possible": True, "resultat": 1,
        "ecart": [], "exact": 2, "max_score": 200,
    },
}


def regles(sport):
    return SPORTS.get(sport, SPORTS["Autre"])


def _signe(a, b):
    return (a > b) - (a < b)


def calculer_points(sport, prono_havre, prono_adv, reel_havre, reel_adv, coef=1):
    """Retourne les points gagnés pour un pronostic (0 si le match n'est pas joué)."""
    if reel_havre is None or reel_adv is None:
        return 0
    if prono_havre is None or prono_adv is None:
        return 0
    try:
        ph, pa = int(prono_havre), int(prono_adv)
        rh, ra = int(reel_havre), int(reel_adv)
    except (TypeError, ValueError):
        return 0

    r = regles(sport)
    if _signe(ph, pa) != _signe(rh, ra):
        return 0

    points = r["resultat"]
    diff = abs((ph - pa) - (rh - ra))
    for tolerance, bonus in r["ecart"]:
        if diff <= tolerance:
            points += bonus
            break
    if ph == rh and pa == ra:
        points += r["exact"]
    return points * (coef or 1)


def max_points(sport):
    r = regles(sport)
    return r["resultat"] + (r["ecart"][0][1] if r["ecart"] else 0) + r["exact"]


def description_bareme(sport):
    r = regles(sport)
    lignes = [f"**{r['resultat']} pt(s)** pour le bon résultat"
              + (" (victoire, nul ou défaite)" if r["nul_possible"] else " (bon vainqueur)")]
    for tolerance, bonus in r["ecart"]:
        if tolerance == 0:
            lignes.append(f"**+{bonus}** si l'écart est exactement le bon")
        else:
            lignes.append(f"**+{bonus}** si l'écart est juste à ±{tolerance} près")
    if len(r["ecart"]) > 1:
        lignes.append("*(seul le meilleur bonus d'écart compte)*")
    lignes.append(f"**+{r['exact']}** pour le score exact")
    lignes.append(f"➡️ Maximum : **{max_points(sport)} pts** par match")
    return lignes
