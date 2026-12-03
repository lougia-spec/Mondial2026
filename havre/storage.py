"""Stockage des données : SQLite en local, Google Sheets si configuré.

Les deux moteurs exposent les mêmes primitives (lire / insérer / modifier /
supprimer) ; toute la logique métier est dans la classe Store.
"""
import hashlib
import os
import re
import sqlite3
import time
from datetime import datetime

SCHEMA = {
    "clubs": ["id", "nom", "sport", "competition", "actif"],
    "matchs": ["id", "club_id", "adversaire", "domicile", "date", "heure",
               "competition", "coef", "score_havre", "score_adv"],
    "joueurs": ["pseudo", "pin_hash", "cree_le", "email", "paye"],
    "pronos": ["pseudo", "match_id", "prono_havre", "prono_adv", "maj_le"],
}

INT_FIELDS = {"id", "club_id", "domicile", "coef", "score_havre", "score_adv",
              "match_id", "prono_havre", "prono_adv", "actif", "paye"}

CLUBS_DEFAUT = [
    ("HAC Football", "Football", "Ligue 1"),
    ("HAC Féminines", "Football", "Première Ligue (D1 féminine)"),
    ("STB Le Havre", "Basket", "Championnat de France"),
    ("HAC Handball", "Handball", "Championnat de France féminin"),
    ("Les Dock's du Havre", "Hockey sur glace", "Championnat de France"),
]


def _norm(table, row):
    out = {}
    for col in SCHEMA[table]:
        v = row.get(col, "")
        if v is None or (isinstance(v, str) and v.strip() == ""):
            out[col] = None
        elif col in INT_FIELDS:
            try:
                out[col] = int(float(v))
            except (TypeError, ValueError):
                out[col] = None
        else:
            out[col] = str(v)
    return out


def hash_pin(pseudo, pin):
    return hashlib.sha256(f"havre::{pseudo.lower()}::{pin}".encode()).hexdigest()


def email_valide(email):
    return re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email or "") is not None


def maintenant():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


# ---------------------------------------------------------------- moteurs ---

class SQLiteBackend:
    nom = "SQLite (local)"

    def __init__(self, path):
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        for table, cols in SCHEMA.items():
            self.conn.execute(
                f"CREATE TABLE IF NOT EXISTS {table} ({', '.join(cols)})")
            # migration : ajoute les colonnes apparues dans une version plus récente
            presentes = {r[1] for r in self.conn.execute(f"PRAGMA table_info({table})")}
            for col in cols:
                if col not in presentes:
                    self.conn.execute(f"ALTER TABLE {table} ADD COLUMN {col}")
        self.conn.commit()

    def all(self, table):
        rows = self.conn.execute(f"SELECT * FROM {table}").fetchall()
        return [_norm(table, dict(r)) for r in rows]

    def insert(self, table, row):
        cols = SCHEMA[table]
        self.conn.execute(
            f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
            [row.get(c) for c in cols])
        self.conn.commit()

    def update(self, table, keys, row):
        sets = ", ".join(f"{c} = ?" for c in SCHEMA[table])
        where = " AND ".join(f"{k} = ?" for k in keys)
        self.conn.execute(f"UPDATE {table} SET {sets} WHERE {where}",
                          [row.get(c) for c in SCHEMA[table]] + list(keys.values()))
        self.conn.commit()

    def delete(self, table, keys):
        where = " AND ".join(f"{k} = ?" for k in keys)
        self.conn.execute(f"DELETE FROM {table} WHERE {where}", list(keys.values()))
        self.conn.commit()


class GSheetsBackend:
    nom = "Google Sheets"

    CACHE_TTL = 20  # secondes, pour rester sous les quotas de l'API Google

    def __init__(self, spreadsheet):
        self.ss = spreadsheet
        self._ws = {}
        self._cache = {}
        existants = {ws.title: ws for ws in self.ss.worksheets()}
        for table, cols in SCHEMA.items():
            ws = existants.get(table)
            if ws is None:
                ws = self.ss.add_worksheet(title=table, rows=200, cols=len(cols))
                ws.append_row(cols)
            else:
                header = ws.row_values(1)
                if not header:
                    ws.append_row(cols)
                elif header != cols and cols[:len(header)] == header:
                    # migration : nouvelles colonnes ajoutées en fin de ligne
                    if ws.col_count < len(cols):
                        ws.add_cols(len(cols) - ws.col_count)
                    ws.update(values=[cols], range_name="A1")
            self._ws[table] = ws

    def _rows(self, table):
        values = self._ws[table].get_all_values()
        if not values:
            return []
        header = values[0]
        return [dict(zip(header, v)) for v in values[1:]]

    def all(self, table):
        hit = self._cache.get(table)
        if hit and time.time() - hit[0] < self.CACHE_TTL:
            return [dict(r) for r in hit[1]]
        rows = [_norm(table, r) for r in self._rows(table)]
        self._cache[table] = (time.time(), rows)
        return [dict(r) for r in rows]

    @staticmethod
    def _cell(v):
        return "" if v is None else v

    def insert(self, table, row):
        self._ws[table].append_row([self._cell(row.get(c)) for c in SCHEMA[table]],
                                   value_input_option="RAW")
        self._cache.pop(table, None)

    def _find(self, table, keys):
        self._cache.pop(table, None)  # toujours relire avant d'écrire
        for i, r in enumerate(self.all(table)):
            if all(r.get(k) == v for k, v in keys.items()):
                return i + 2  # +1 pour l'en-tête, +1 car les lignes commencent à 1
        return None

    def update(self, table, keys, row):
        n = self._find(table, keys)
        if n is not None:
            self._ws[table].update(
                values=[[self._cell(row.get(c)) for c in SCHEMA[table]]],
                range_name=f"A{n}", value_input_option="RAW")
        self._cache.pop(table, None)

    def delete(self, table, keys):
        n = self._find(table, keys)
        if n is not None:
            self._ws[table].delete_rows(n)
        self._cache.pop(table, None)


# ------------------------------------------------------------ métier ---

class Store:
    def __init__(self, backend):
        self.db = backend
        if not self.db.all("clubs"):
            for nom, sport, compet in CLUBS_DEFAUT:
                self.save_club(None, nom, sport, compet, True)

    @property
    def nom_moteur(self):
        return self.db.nom

    def _next_id(self, table):
        ids = [r["id"] for r in self.db.all(table) if r["id"] is not None]
        return max(ids, default=0) + 1

    # clubs
    def clubs(self, actifs_seulement=False):
        clubs = sorted(self.db.all("clubs"), key=lambda c: c["id"])
        return [c for c in clubs if c["actif"]] if actifs_seulement else clubs

    def save_club(self, club_id, nom, sport, competition, actif):
        row = {"id": club_id, "nom": nom.strip(), "sport": sport,
               "competition": competition.strip(), "actif": 1 if actif else 0}
        if club_id is None:
            row["id"] = self._next_id("clubs")
            self.db.insert("clubs", row)
        else:
            self.db.update("clubs", {"id": club_id}, row)
        return row["id"]

    def delete_club(self, club_id):
        for m in self.matchs():
            if m["club_id"] == club_id:
                self.delete_match(m["id"])
        self.db.delete("clubs", {"id": club_id})

    # matchs
    def matchs(self):
        return sorted(self.db.all("matchs"),
                      key=lambda m: (m["date"] or "", m["heure"] or ""))

    def save_match(self, match_id, **champs):
        row = {c: champs.get(c) for c in SCHEMA["matchs"]}
        row["coef"] = row.get("coef") or 1
        if match_id is None:
            row["id"] = self._next_id("matchs")
            self.db.insert("matchs", row)
        else:
            row["id"] = match_id
            self.db.update("matchs", {"id": match_id}, row)
        return row["id"]

    def set_resultat(self, match, score_havre, score_adv):
        row = dict(match)
        row["score_havre"], row["score_adv"] = score_havre, score_adv
        self.db.update("matchs", {"id": match["id"]}, row)

    def delete_match(self, match_id):
        for p in self.db.all("pronos"):
            if p["match_id"] == match_id:
                self.db.delete("pronos", {"pseudo": p["pseudo"], "match_id": match_id})
        self.db.delete("matchs", {"id": match_id})

    # joueurs
    def joueurs(self):
        return self.db.all("joueurs")

    def connexion(self, pseudo, pin, email=None):
        """Retourne (ok, message, pseudo canonique, nouveau_compte).

        Crée le compte s'il n'existe pas."""
        pseudo = pseudo.strip()
        if len(pseudo) < 2:
            return False, "Le pseudo doit faire au moins 2 caractères.", None, False
        if not (pin.isdigit() and len(pin) == 4):
            return False, "Le code PIN doit contenir exactement 4 chiffres.", None, False
        for j in self.joueurs():
            if j["pseudo"].lower() == pseudo.lower():
                if j["pin_hash"] == hash_pin(j["pseudo"], pin):
                    return True, f"Content de te revoir, {j['pseudo']} !", j["pseudo"], False
                return False, "Code PIN incorrect pour ce pseudo.", None, False
        email = (email or "").strip()
        if email and not email_valide(email):
            return False, "Adresse e-mail invalide.", None, False
        self.db.insert("joueurs", {"pseudo": pseudo, "pin_hash": hash_pin(pseudo, pin),
                                   "cree_le": maintenant(), "email": email or None, "paye": 0})
        return True, f"Bienvenue {pseudo} ! Ton compte est créé.", pseudo, True

    def joueur(self, pseudo):
        return next((j for j in self.joueurs() if j["pseudo"] == pseudo), None)

    def _maj_joueur(self, pseudo, **champs):
        j = self.joueur(pseudo)
        if j is not None:
            j.update(champs)
            self.db.update("joueurs", {"pseudo": pseudo}, j)

    def set_email(self, pseudo, email):
        email = (email or "").strip()
        if email and not email_valide(email):
            return False
        self._maj_joueur(pseudo, email=email or None)
        return True

    def set_paye(self, pseudo, paye):
        self._maj_joueur(pseudo, paye=1 if paye else 0)

    def reset_pin(self, pseudo, nouveau_pin):
        self._maj_joueur(pseudo, pin_hash=hash_pin(pseudo, nouveau_pin))

    # pronos
    def pronos(self):
        return self.db.all("pronos")

    def save_pronos(self, pseudo, saisies):
        """saisies : {match_id: (prono_havre, prono_adv)}"""
        existants = {p["match_id"]: p for p in self.pronos() if p["pseudo"] == pseudo}
        for match_id, (ph, pa) in saisies.items():
            row = {"pseudo": pseudo, "match_id": match_id, "prono_havre": ph,
                   "prono_adv": pa, "maj_le": maintenant()}
            old = existants.get(match_id)
            if old is None:
                self.db.insert("pronos", row)
            elif (old["prono_havre"], old["prono_adv"]) != (ph, pa):
                self.db.update("pronos", {"pseudo": pseudo, "match_id": match_id}, row)
