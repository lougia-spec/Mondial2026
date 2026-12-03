"""Pronos Havrais — concours de pronostics sur les clubs professionnels du Havre.

Lancer en local :  streamlit run havre/app.py
"""
import json
import os
from datetime import date, datetime, time as dtime
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st

from scoring import SPORTS, calculer_points, description_bareme, regles
from notifications import email_bienvenue, email_recap, envoyer_email
from storage import GSheetsBackend, SQLiteBackend, Store

TZ = ZoneInfo("Europe/Paris")
JOURS = ["Lundi", "Mardi", "Mercredi", "Jeudi", "Vendredi", "Samedi", "Dimanche"]
MOIS = ["janv.", "févr.", "mars", "avril", "mai", "juin", "juil.", "août",
        "sept.", "oct.", "nov.", "déc."]

st.set_page_config(page_title="Pronos Havrais", page_icon="⚓", layout="wide")
st.markdown("""
<style>
.stApp { background: linear-gradient(180deg, #e8f1fb 0%, #ffffff 40%); }
.stApp > header { background-color: transparent; }
.bandeau { background: linear-gradient(90deg, #0b2a4a, #1d5fa8); color: white;
           padding: 1rem 1.5rem; border-radius: 12px; margin-bottom: 1rem; }
.bandeau h1 { color: white; margin: 0; font-size: 2rem; }
.bandeau p { margin: 0; opacity: .85; }
</style>
""", unsafe_allow_html=True)


# ------------------------------------------------------------ config ---

def secret(*chemin, defaut=None):
    try:
        v = st.secrets
        for c in chemin:
            v = v[c]
        return v
    except Exception:
        return defaut


@st.cache_resource
def get_store():
    sheet_key = secret("havre", "sheet_key") or os.environ.get("HAVRE_SHEET_KEY")
    creds_json = secret("gcp_service_account", "json_file")
    if sheet_key and creds_json:
        try:
            import gspread
            from oauth2client.service_account import ServiceAccountCredentials
            scope = ["https://spreadsheets.google.com/feeds",
                     "https://www.googleapis.com/auth/drive"]
            creds = ServiceAccountCredentials.from_json_keyfile_dict(json.loads(creds_json), scope)
            ss = gspread.authorize(creds).open_by_key(sheet_key)
            return Store(GSheetsBackend(ss))
        except Exception as e:  # on retombe sur SQLite plutôt que de planter
            st.warning(f"Google Sheets indisponible ({e}) — utilisation du stockage local.")
    path = os.environ.get("HAVRE_DB_PATH",
                          os.path.join(os.path.dirname(__file__), "data", "pronos.db"))
    return Store(SQLiteBackend(path))


store = get_store()
ADMIN_PASSWORD = secret("havre", "admin_password") or os.environ.get("HAVRE_ADMIN_PASSWORD")

# Liens et cagnotte : tous facultatifs, n'apparaissent que s'ils sont renseignés.
LIENS = {
    "cagnotte": secret("havre", "lien_cagnotte") or os.environ.get("HAVRE_LIEN_CAGNOTTE"),
    "whatsapp": secret("havre", "lien_whatsapp") or os.environ.get("HAVRE_LIEN_WHATSAPP"),
    "participation": secret("havre", "participation") or os.environ.get("HAVRE_PARTICIPATION"),
    "app": secret("havre", "lien_app") or os.environ.get("HAVRE_LIEN_APP"),
}
REPARTITION = secret("havre", "repartition")  # texte libre (markdown) sur le partage des gains
_email_cfg = secret("email")
EMAIL_CONFIG = dict(_email_cfg) if _email_cfg and "address" in _email_cfg else None


# ----------------------------------------------------------- helpers ---

def coup_envoi(m):
    try:
        d = datetime.strptime(m["date"], "%Y-%m-%d").date()
        h = datetime.strptime(m["heure"] or "00:00", "%H:%M").time()
        return datetime.combine(d, h, tzinfo=TZ)
    except (TypeError, ValueError):
        return None


def est_ouvert(m):
    ko = coup_envoi(m)
    return m["score_havre"] is None and ko is not None and datetime.now(TZ) < ko


def est_joue(m):
    return m["score_havre"] is not None and m["score_adv"] is not None


def fmt_date(m):
    ko = coup_envoi(m)
    if ko is None:
        return "Date à définir"
    return f"{JOURS[ko.weekday()]} {ko.day} {MOIS[ko.month - 1]} · {ko:%H:%M}"


def club_de(m, clubs_par_id):
    return clubs_par_id.get(m["club_id"], {"nom": "?", "sport": "Autre", "competition": ""})


def affiche(m, club, sh=None, sa=None):
    """Libellé du match dans l'ordre domicile / extérieur, avec score éventuel."""
    emoji = regles(club["sport"])["emoji"]
    havre, adv = f"**{club['nom']}**", m["adversaire"]
    if m["domicile"]:
        (dom, s_dom), (ext, s_ext) = (havre, sh), (adv, sa)
    else:
        (dom, s_dom), (ext, s_ext) = (adv, sa), (havre, sh)
    if sh is None:
        return f"{emoji} {dom} – {ext}"
    return f"{emoji} {dom} {s_dom} – {s_ext} {ext}"


def calc_classement(pronos, matchs, clubs_par_id, sport=None):
    matchs_joues = {m["id"]: m for m in matchs if est_joue(m)}
    scores = {j["pseudo"]: {"Points": 0, "Pronos": 0, "Bons résultats": 0, "Scores exacts": 0}
              for j in store.joueurs()}
    for p in pronos:
        m = matchs_joues.get(p["match_id"])
        if m is None or p["pseudo"] not in scores:
            continue
        sp = club_de(m, clubs_par_id)["sport"]
        if sport and sp != sport:
            continue
        pts = calculer_points(sp, p["prono_havre"], p["prono_adv"],
                              m["score_havre"], m["score_adv"], m["coef"])
        s = scores[p["pseudo"]]
        s["Points"] += pts
        s["Pronos"] += 1
        s["Bons résultats"] += 1 if pts > 0 else 0
        s["Scores exacts"] += 1 if (p["prono_havre"], p["prono_adv"]) == (m["score_havre"], m["score_adv"]) else 0
    df = pd.DataFrame.from_dict(scores, orient="index")
    if df.empty:
        return df
    df.index.name = "Joueur"
    df = df[df["Pronos"] > 0].sort_values(["Points", "Scores exacts", "Bons résultats"],
                                          ascending=False).reset_index()
    df.insert(0, "Rang", df["Points"].rank(method="min", ascending=False).astype(int))
    medailles = {1: "🥇", 2: "🥈", 3: "🥉"}
    df["Rang"] = df["Rang"].map(lambda r: f"{medailles.get(r, '')} {r}".strip())
    return df


# ------------------------------------------------------------ données ---

clubs = store.clubs()
clubs_par_id = {c["id"]: c for c in clubs}
matchs = [m for m in store.matchs() if m["club_id"] in clubs_par_id]
pronos = store.pronos()
joueur = st.session_state.get("joueur")


# ------------------------------------------------------------ sidebar ---

with st.sidebar:
    st.markdown("## ⚓ Pronos Havrais")
    st.caption("Le concours de pronostics des clubs pros du Havre")
    st.divider()
    if joueur:
        st.success(f"Connecté : **{joueur}**")
        moi = store.joueur(joueur) or {}
        if LIENS["cagnotte"]:
            if moi.get("paye"):
                st.caption("💰 Participation : ✅ réglée, merci !")
            else:
                st.caption(f"💰 Participation{' (' + LIENS['participation'] + ')' if LIENS['participation'] else ''}"
                           " : ⏳ en attente")
                st.link_button("💳 Payer ma participation", LIENS["cagnotte"], use_container_width=True)
        if st.button("Se déconnecter", use_container_width=True):
            st.session_state.pop("joueur")
            st.rerun()
    else:
        with st.form("login"):
            st.write("#### 🔐 Connexion / Inscription")
            pseudo = st.text_input("Pseudo")
            pin = st.text_input("Code PIN (4 chiffres)", type="password", max_chars=4)
            email = st.text_input("E-mail (facultatif, à l'inscription)",
                                  help="Pour recevoir les liens du concours et le récap de tes pronostics.")
            st.caption("Nouveau ? Choisis un pseudo et un code : ton compte est créé automatiquement.")
            if st.form_submit_button("Entrer", use_container_width=True):
                ok, msg, canon, nouveau = store.connexion(pseudo, pin, email)
                if ok:
                    st.session_state["joueur"] = canon
                    if nouveau and email.strip() and EMAIL_CONFIG:
                        envoyer_email(EMAIL_CONFIG, email.strip(), *email_bienvenue(canon, LIENS))
                    st.session_state["flash"] = msg
                    st.rerun()
                st.error(msg)
    if LIENS["whatsapp"]:
        st.link_button("💬 Groupe WhatsApp", LIENS["whatsapp"], use_container_width=True)
    st.divider()
    st.write("#### 🏆 Top 5")
    top = calc_classement(pronos, matchs, clubs_par_id)
    if top.empty:
        st.caption("Aucun point marqué pour l'instant.")
    else:
        st.dataframe(top[["Rang", "Joueur", "Points"]].head(5), hide_index=True,
                     use_container_width=True)
    st.caption(f"{len(store.joueurs())} joueurs · stockage : {store.nom_moteur}")


if "flash" in st.session_state:
    st.toast(st.session_state.pop("flash"), icon="⚓")

st.markdown("""<div class="bandeau"><h1>⚓ Pronos Havrais</h1>
<p>HAC, STB, Dock's… pronostique les matchs des clubs pros du Havre et défie tes potes !</p></div>""",
            unsafe_allow_html=True)

onglets = ["🏠 Accueil", "📝 Pronostiquer", "🏆 Classement", "👀 Mes pronos",
           "🔎 Pronos par match", "📜 Règlement", "🔧 Admin"]
t_accueil, t_pronos, t_classement, t_mes, t_par_match, t_regles, t_admin = st.tabs(onglets)


# ------------------------------------------------------------ accueil ---

with t_accueil:
    a_venir = [m for m in matchs if not est_joue(m)]
    joues = [m for m in matchs if est_joue(m)][::-1]
    c1, c2 = st.columns(2)
    with c1:
        st.subheader("📅 Prochains matchs")
        if not a_venir:
            st.info("Aucun match programmé. L'administrateur peut en ajouter dans l'onglet 🔧 Admin.")
        for m in a_venir[:8]:
            club = club_de(m, clubs_par_id)
            with st.container(border=True):
                st.markdown(affiche(m, club))
                nb = sum(1 for p in pronos if p["match_id"] == m["id"])
                statut = "🟢 Pronos ouverts" if est_ouvert(m) else "🔒 En cours / en attente du score"
                coef = f" · ⭐ coef ×{m['coef']}" if (m["coef"] or 1) > 1 else ""
                st.caption(f"🕒 {fmt_date(m)} · {m['competition'] or club['competition']}{coef}  \n"
                           f"{statut} · {nb} prono(s)")
    with c2:
        st.subheader("✅ Derniers résultats")
        if not joues:
            st.info("Pas encore de résultat.")
        for m in joues[:8]:
            club = club_de(m, clubs_par_id)
            diff = m["score_havre"] - m["score_adv"]
            box = st.success if diff > 0 else (st.error if diff < 0 else st.warning)
            box(f"{affiche(m, club, m['score_havre'], m['score_adv'])}  \n{fmt_date(m)}")

    st.subheader("🏟️ Les clubs suivis")
    actifs = [c for c in clubs if c["actif"]]
    cols = st.columns(max(1, min(len(actifs), 5)))
    for i, c in enumerate(actifs):
        with cols[i % len(cols)]:
            with st.container(border=True):
                st.markdown(f"### {regles(c['sport'])['emoji']}")
                st.markdown(f"**{c['nom']}**")
                st.caption(f"{c['sport']} · {c['competition']}")


# ------------------------------------------------------- pronostiquer ---

with t_pronos:
    if not joueur:
        st.info("👈 Connecte-toi dans la barre latérale pour pronostiquer.")
    else:
        ouverts = [m for m in matchs if est_ouvert(m)]
        mes = {p["match_id"]: p for p in pronos if p["pseudo"] == joueur}
        if not ouverts:
            st.info("Aucun match ouvert aux pronostics pour le moment.")
        else:
            sports = sorted({club_de(m, clubs_par_id)["sport"] for m in ouverts})
            filtre = st.pills("Filtrer par sport", sports, selection_mode="multi", default=sports)
            ouverts = [m for m in ouverts if club_de(m, clubs_par_id)["sport"] in (filtre or sports)]
            st.caption("Les pronostics sont modifiables jusqu'au coup d'envoi. "
                       "Les scores sont saisis du point de vue domicile – extérieur.")
            with st.form("form_pronos"):
                saisies = {}
                for m in ouverts:
                    club = club_de(m, clubs_par_id)
                    r = regles(club["sport"])
                    deja = mes.get(m["id"])
                    with st.container(border=True):
                        st.markdown(f"{affiche(m, club)}  \n🕒 {fmt_date(m)}"
                                    + (f" · ⭐ coef ×{m['coef']}" if (m["coef"] or 1) > 1 else ""))
                        dom, ext = (club["nom"], m["adversaire"]) if m["domicile"] else (m["adversaire"], club["nom"])
                        vh = deja["prono_havre"] if deja else None
                        va = deja["prono_adv"] if deja else None
                        v_dom, v_ext = (vh, va) if m["domicile"] else (va, vh)
                        c1, c2 = st.columns(2)
                        s_dom = c1.number_input(dom, 0, r["max_score"], value=v_dom, key=f"d_{m['id']}",
                                                placeholder="—")
                        s_ext = c2.number_input(ext, 0, r["max_score"], value=v_ext, key=f"e_{m['id']}",
                                                placeholder="—")
                        if deja:
                            st.caption(f"✔️ Prono enregistré : {v_dom} – {v_ext}")
                        if s_dom is not None and s_ext is not None:
                            ph, pa = (s_dom, s_ext) if m["domicile"] else (s_ext, s_dom)
                            saisies[m["id"]] = (int(ph), int(pa), club["sport"])
                moi = store.joueur(joueur) or {}
                recap = False
                if EMAIL_CONFIG and moi.get("email"):
                    recap = st.checkbox(f"📧 M'envoyer un récap par e-mail ({moi['email']})", value=True)
                envoyer = st.form_submit_button("💾 Enregistrer mes pronostics", use_container_width=True,
                                                type="primary")
            if envoyer:
                a_sauver, erreurs = {}, []
                matchs_par_id = {m["id"]: m for m in matchs}
                for mid, (ph, pa, sport) in saisies.items():
                    if not est_ouvert(matchs_par_id[mid]):
                        erreurs.append(f"{matchs_par_id[mid]['adversaire']} : le match a commencé.")
                    elif ph == pa and not regles(sport)["nul_possible"]:
                        erreurs.append(f"{matchs_par_id[mid]['adversaire']} : pas de match nul en {sport.lower()} !")
                    else:
                        a_sauver[mid] = (ph, pa)
                for e in erreurs:
                    st.error(e)
                if a_sauver:
                    store.save_pronos(joueur, a_sauver)
                    st.success(f"✅ {len(a_sauver)} pronostic(s) enregistré(s). Bonne chance !")
                    st.balloons()
                    if recap:
                        mes_tous = {p["match_id"]: p for p in store.pronos() if p["pseudo"] == joueur}
                        lignes_recap = [
                            f"{fmt_date(m)} — " + affiche(m, club_de(m, clubs_par_id),
                                                          mes_tous[m["id"]]["prono_havre"],
                                                          mes_tous[m["id"]]["prono_adv"]).replace("**", "")
                            for m in matchs if est_ouvert(m) and m["id"] in mes_tous]
                        ok, err = envoyer_email(EMAIL_CONFIG, moi["email"],
                                                *email_recap(joueur, lignes_recap, LIENS, moi.get("paye")))
                        if ok:
                            st.caption("📧 Récap envoyé par e-mail.")
                        else:
                            st.caption(f"⚠️ Le récap par e-mail n'a pas pu être envoyé ({err}).")
                    if LIENS["cagnotte"] and not moi.get("paye"):
                        st.info("⏳ N'oublie pas de régler ta participation !")
                        st.link_button("💳 Payer ma participation", LIENS["cagnotte"])
                elif not erreurs:
                    st.warning("Remplis au moins un score complet.")


# --------------------------------------------------------- classement ---

with t_classement:
    st.subheader("🏆 Classement")
    sports_presents = sorted({c["sport"] for c in clubs})
    choix = st.segmented_control("Classement", ["Général"] + sports_presents, default="Général",
                                 label_visibility="collapsed")
    df = calc_classement(pronos, matchs, clubs_par_id, None if choix in (None, "Général") else choix)
    if df.empty:
        st.info("Le classement apparaîtra après le premier match terminé.")
    else:
        st.dataframe(df, hide_index=True, use_container_width=True)


# --------------------------------------------------------- mes pronos ---

with t_mes:
    if not joueur:
        st.info("👈 Connecte-toi pour voir tes pronostics.")
    else:
        mes = [p for p in pronos if p["pseudo"] == joueur]
        matchs_par_id = {m["id"]: m for m in matchs}
        lignes, total = [], 0
        for p in mes:
            m = matchs_par_id.get(p["match_id"])
            if not m:
                continue
            club = club_de(m, clubs_par_id)
            pts = calculer_points(club["sport"], p["prono_havre"], p["prono_adv"],
                                  m["score_havre"], m["score_adv"], m["coef"]) if est_joue(m) else None
            total += pts or 0
            ordre = (lambda h, a: f"{h} – {a}") if m["domicile"] else (lambda h, a: f"{a} – {h}")
            lignes.append({
                "Date": coup_envoi(m),
                "Match": affiche(m, club).replace("**", ""),
                "Mon prono": ordre(p["prono_havre"], p["prono_adv"]),
                "Score": ordre(m["score_havre"], m["score_adv"]) if est_joue(m) else "—",
                "Points": pts,
            })
        st.metric("Mes points", total)
        moi = store.joueur(joueur) or {}
        with st.expander("⚙️ Mon compte"):
            if LIENS["cagnotte"]:
                st.write("💰 Participation : " + ("✅ réglée" if moi.get("paye") else "⏳ en attente "
                         "(le statut est mis à jour par l'organisateur après réception)"))
            with st.form("mon_email"):
                nouvel_email = st.text_input("Mon e-mail", moi.get("email") or "")
                if st.form_submit_button("Enregistrer"):
                    if store.set_email(joueur, nouvel_email):
                        st.success("E-mail mis à jour.")
                    else:
                        st.error("Adresse e-mail invalide.")
        if lignes:
            df = pd.DataFrame(lignes).sort_values("Date", ascending=False)
            df["Date"] = df["Date"].map(lambda d: d.strftime("%d/%m/%Y %H:%M") if d else "")
            st.dataframe(df, hide_index=True, use_container_width=True)
        else:
            st.info("Tu n'as encore fait aucun pronostic.")


# --------------------------------------------------- pronos par match ---

with t_par_match:
    st.caption("Les pronostics des autres joueurs sont dévoilés au coup d'envoi.")
    visibles = [m for m in matchs if not est_ouvert(m)][::-1]
    if not visibles:
        st.info("Aucun match commencé pour l'instant.")
    else:
        libelles = {m["id"]: f"{fmt_date(m)} — {affiche(m, club_de(m, clubs_par_id)).replace('**', '')}"
                    for m in visibles}
        mid = st.selectbox("Match", list(libelles), format_func=libelles.get)
        m = next(x for x in visibles if x["id"] == mid)
        club = club_de(m, clubs_par_id)
        lst = [p for p in pronos if p["match_id"] == mid]
        if est_joue(m):
            st.markdown(f"### {affiche(m, club, m['score_havre'], m['score_adv'])}")
        if not lst:
            st.info("Personne n'a pronostiqué ce match.")
        else:
            v = sum(p["prono_havre"] > p["prono_adv"] for p in lst)
            n = sum(p["prono_havre"] == p["prono_adv"] for p in lst)
            d = len(lst) - v - n
            c1, c2, c3 = st.columns(3)
            c1.metric(f"Victoire {club['nom']}", f"{round(100 * v / len(lst))} %")
            c2.metric("Nul", f"{round(100 * n / len(lst))} %")
            c3.metric(f"Victoire {m['adversaire']}", f"{round(100 * d / len(lst))} %")
            ordre = (lambda h, a: f"{h} – {a}") if m["domicile"] else (lambda h, a: f"{a} – {h}")
            rows = [{"Joueur": p["pseudo"], "Prono": ordre(p["prono_havre"], p["prono_adv"]),
                     "Points": calculer_points(club["sport"], p["prono_havre"], p["prono_adv"],
                                               m["score_havre"], m["score_adv"], m["coef"])
                     if est_joue(m) else None} for p in lst]
            df = pd.DataFrame(rows).sort_values("Points", ascending=False, na_position="last")
            st.dataframe(df, hide_index=True, use_container_width=True)


# ---------------------------------------------------------- règlement ---

with t_regles:
    st.subheader("📜 Règlement")
    st.markdown("""
* Inscris-toi avec un **pseudo** et un **code PIN à 4 chiffres** (garde-le bien, il protège ton compte).
* Tu peux pronostiquer et **modifier** tes pronostics jusqu'au **coup d'envoi** de chaque match.
* Les pronostics des autres joueurs sont visibles une fois le match commencé.
* Le score retenu est le **score final officiel** (prolongations / tirs au but / shoot-out inclus
  selon la décision de l'administrateur, qui l'indique au besoin).
* Certains matchs (derbys, phases finales…) peuvent avoir un **coefficient** ⭐ qui multiplie les points.
* En cas d'égalité au classement : plus grand nombre de scores exacts, puis de bons résultats.
""")
    if LIENS["cagnotte"] or REPARTITION:
        st.markdown("### 💰 Cagnotte")
        if LIENS["participation"]:
            st.markdown(f"* Participation : **{LIENS['participation']}** par joueur.")
        if REPARTITION:
            st.markdown(REPARTITION)
        if LIENS["cagnotte"]:
            st.link_button("💳 Payer ma participation", LIENS["cagnotte"])
    st.markdown("### 🎯 Barème par sport")
    st.caption("Le barème est adapté à chaque sport : trouver le score exact d'un match de basket "
               "est bien plus dur qu'au foot, alors l'écart de points est aussi récompensé.")
    cols = st.columns(2)
    for i, sport in enumerate(s for s in SPORTS if s != "Autre"):
        with cols[i % 2]:
            with st.container(border=True):
                st.markdown(f"#### {SPORTS[sport]['emoji']} {sport}")
                st.markdown("\n".join(f"- {l}" for l in description_bareme(sport)))
    with st.expander("Exemple au basket"):
        st.markdown("""
Match réel : **STB 82 – 75** adversaire (écart +7)
- Prono 80 – 72 (écart +8, à 1 près) → 2 + 2 = **4 pts**
- Prono 85 – 70 (écart +15) → **2 pts** (bon vainqueur seulement)
- Prono 82 – 75 → 2 + 2 + 5 = **9 pts**
- Prono 70 – 78 → **0 pt**
""")


# -------------------------------------------------------------- admin ---

with t_admin:
    if not ADMIN_PASSWORD:
        st.warning("L'espace admin est désactivé : définis `admin_password` dans la section `[havre]` "
                   "des secrets Streamlit (ou la variable d'environnement `HAVRE_ADMIN_PASSWORD`).")
    elif not st.session_state.get("admin"):
        with st.form("admin_login"):
            mdp = st.text_input("Mot de passe administrateur", type="password")
            if st.form_submit_button("Déverrouiller"):
                if mdp == ADMIN_PASSWORD:
                    st.session_state["admin"] = True
                    st.rerun()
                st.error("Mot de passe incorrect.")
    else:
        if st.button("🔒 Quitter le mode admin"):
            st.session_state.pop("admin")
            st.rerun()
        a_res, a_match, a_clubs, a_joueurs = st.tabs(
            ["✍️ Saisir les résultats", "➕ Matchs", "🏟️ Clubs", "👥 Joueurs"])

        with a_res:
            en_attente = [m for m in matchs if not est_joue(m) and not est_ouvert(m)]
            futurs = [m for m in matchs if est_ouvert(m)]
            if not en_attente:
                st.info("Aucun match en attente de résultat.")
            for m in en_attente + futurs[:3]:
                club = club_de(m, clubs_par_id)
                r = regles(club["sport"])
                with st.form(f"res_{m['id']}"):
                    st.markdown(f"{affiche(m, club)} · {fmt_date(m)}"
                                + ("" if m in en_attente else " *(pas encore commencé)*"))
                    c1, c2, c3 = st.columns([2, 2, 1])
                    sh = c1.number_input(f"Score {club['nom']}", 0, r["max_score"], key=f"rh_{m['id']}")
                    sa = c2.number_input(f"Score {m['adversaire']}", 0, r["max_score"], key=f"ra_{m['id']}")
                    if c3.form_submit_button("Valider"):
                        store.set_resultat(m, int(sh), int(sa))
                        st.rerun()
            joues = [m for m in matchs if est_joue(m)]
            if joues:
                with st.expander("Corriger un résultat déjà saisi"):
                    lib = {m["id"]: f"{fmt_date(m)} — {affiche(m, club_de(m, clubs_par_id), m['score_havre'], m['score_adv']).replace('**', '')}"
                           for m in joues}
                    mid = st.selectbox("Match terminé", list(lib), format_func=lib.get, key="corr")
                    m = next(x for x in joues if x["id"] == mid)
                    if st.button("Annuler ce résultat (le match redevient 'en attente')"):
                        store.set_resultat(m, None, None)
                        st.rerun()

        with a_match:
            clubs_actifs = [c for c in clubs if c["actif"]]
            if not clubs_actifs:
                st.warning("Ajoute d'abord un club.")
            else:
                with st.form("nouveau_match", clear_on_submit=True):
                    st.write("#### Nouveau match")
                    c1, c2 = st.columns(2)
                    club_id = c1.selectbox("Club havrais", [c["id"] for c in clubs_actifs],
                                           format_func=lambda i: clubs_par_id[i]["nom"])
                    adversaire = c2.text_input("Adversaire")
                    c3, c4, c5 = st.columns(3)
                    jour = c3.date_input("Date", value=date.today(), format="DD/MM/YYYY")
                    heure = c4.time_input("Heure (Paris)", value=dtime(20, 0), step=900)
                    lieu = c5.radio("Lieu", ["Domicile", "Extérieur"], horizontal=True)
                    c6, c7 = st.columns([3, 1])
                    compet = c6.text_input("Compétition (vide = celle du club)",
                                           placeholder="Ex : Coupe de France, 1/8e de finale")
                    coef = c7.number_input("Coefficient", 1, 5, 1)
                    if st.form_submit_button("Ajouter le match", type="primary"):
                        if not adversaire.strip():
                            st.error("Indique l'adversaire.")
                        else:
                            store.save_match(None, club_id=club_id, adversaire=adversaire.strip(),
                                             domicile=1 if lieu == "Domicile" else 0,
                                             date=jour.isoformat(), heure=heure.strftime("%H:%M"),
                                             competition=compet.strip(), coef=int(coef))
                            st.success("Match ajouté !")
                            st.rerun()

            st.write("#### Matchs programmés")
            if matchs:
                df = pd.DataFrame([{
                    "ID": m["id"], "Date": fmt_date(m), "Club": club_de(m, clubs_par_id)["nom"],
                    "Adversaire": m["adversaire"], "Lieu": "Dom." if m["domicile"] else "Ext.",
                    "Coef": m["coef"],
                    "Score": f"{m['score_havre']}-{m['score_adv']}" if est_joue(m) else "",
                } for m in matchs])
                st.dataframe(df, hide_index=True, use_container_width=True)
                with st.expander("🗑️ Supprimer un match"):
                    mid = st.selectbox("Match à supprimer", [m["id"] for m in matchs],
                                       format_func=lambda i: f"#{i} " + next(
                                           f"{fmt_date(m)} {club_de(m, clubs_par_id)['nom']} – {m['adversaire']}"
                                           for m in matchs if m["id"] == i))
                    if st.button("Supprimer définitivement (et ses pronos)", type="secondary"):
                        store.delete_match(mid)
                        st.rerun()

        with a_clubs:
            st.write("#### Clubs")
            for c in clubs:
                with st.form(f"club_{c['id']}"):
                    c1, c2, c3, c4, c5 = st.columns([3, 2, 3, 1, 1])
                    nom = c1.text_input("Nom", c["nom"])
                    sport_list = list(SPORTS)
                    sport = c2.selectbox("Sport", sport_list,
                                         index=sport_list.index(c["sport"]) if c["sport"] in sport_list else len(sport_list) - 1)
                    compet = c3.text_input("Compétition", c["competition"] or "")
                    actif = c4.checkbox("Actif", bool(c["actif"]))
                    if c5.form_submit_button("💾"):
                        store.save_club(c["id"], nom, sport, compet, actif)
                        st.rerun()
            with st.form("nouveau_club", clear_on_submit=True):
                st.write("#### Ajouter un club")
                c1, c2, c3 = st.columns([3, 2, 3])
                nom = c1.text_input("Nom du club")
                sport = c2.selectbox("Sport", list(SPORTS))
                compet = c3.text_input("Compétition")
                if st.form_submit_button("Ajouter"):
                    if nom.strip():
                        store.save_club(None, nom, sport, compet, True)
                        st.rerun()
            st.caption("Décocher « Actif » masque un club sans perdre son historique.")

        with a_joueurs:
            js = store.joueurs()
            nb_payes = sum(1 for j in js if j["paye"])
            c1, c2, c3 = st.columns(3)
            c1.metric("Joueurs", len(js))
            c2.metric("Participations réglées", f"{nb_payes} / {len(js)}")
            c3.metric("Avec e-mail", sum(1 for j in js if j["email"]))
            if js:
                df_j = pd.DataFrame([{"Pseudo": j["pseudo"], "E-mail": j["email"] or "",
                                      "Payé": bool(j["paye"]), "Inscrit le": j["cree_le"],
                                      "Pronos": sum(p["pseudo"] == j["pseudo"] for p in pronos)}
                                     for j in js])
                st.caption("Coche « Payé » à réception d'une participation, puis enregistre.")
                edite = st.data_editor(df_j, hide_index=True, use_container_width=True,
                                       disabled=["Pseudo", "E-mail", "Inscrit le", "Pronos"],
                                       key="editeur_joueurs")
                if st.button("💾 Enregistrer les paiements"):
                    nb = 0
                    for avant, apres in zip(df_j.to_dict("records"), edite.to_dict("records")):
                        if avant["Payé"] != apres["Payé"]:
                            store.set_paye(apres["Pseudo"], apres["Payé"])
                            nb += 1
                    st.session_state["flash"] = f"{nb} statut(s) de paiement mis à jour."
                    st.rerun()
                emails = [j["email"] for j in js if j["email"]]
                if emails:
                    with st.expander("📋 Copier les e-mails (pour un envoi groupé)"):
                        st.code(", ".join(emails), language=None)
                        sans = [j["email"] for j in js if j["email"] and not j["paye"]]
                        if sans and LIENS["cagnotte"]:
                            st.write("Joueurs n'ayant pas encore payé :")
                            st.code(", ".join(sans), language=None)
                with st.form("reset_pin"):
                    st.write("Réinitialiser le code PIN d'un joueur qui l'a oublié")
                    c1, c2 = st.columns(2)
                    qui = c1.selectbox("Joueur", [j["pseudo"] for j in js])
                    nouveau = c2.text_input("Nouveau PIN (4 chiffres)", max_chars=4)
                    if st.form_submit_button("Réinitialiser"):
                        if nouveau.isdigit() and len(nouveau) == 4:
                            store.reset_pin(qui, nouveau)
                            st.success(f"PIN de {qui} réinitialisé.")
                        else:
                            st.error("Le PIN doit faire 4 chiffres.")
