"""Tests : python -m pytest havre/  (ou python havre/test_havre.py)"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(__file__))

from scoring import calculer_points  # noqa: E402
from storage import SQLiteBackend, Store  # noqa: E402


def test_football():
    assert calculer_points("Football", 2, 1, 2, 1) == 3
    assert calculer_points("Football", 1, 0, 3, 0) == 1
    assert calculer_points("Football", 1, 1, 0, 0) == 1
    assert calculer_points("Football", 0, 1, 2, 1) == 0
    assert calculer_points("Football", 2, 1, None, None) == 0
    assert calculer_points("Football", 2, 1, 2, 1, coef=2) == 6


def test_basket():
    assert calculer_points("Basket", 82, 75, 82, 75) == 9
    assert calculer_points("Basket", 80, 72, 82, 75) == 4   # écart 8 vs 7
    assert calculer_points("Basket", 85, 70, 82, 75) == 2   # écart 15 vs 7
    assert calculer_points("Basket", 85, 73, 82, 75) == 3   # écart 12 vs 7 -> ±7
    assert calculer_points("Basket", 70, 78, 82, 75) == 0


def test_handball():
    assert calculer_points("Handball", 30, 28, 31, 29) == 4  # même écart
    assert calculer_points("Handball", 30, 27, 31, 29) == 3  # écart à 1 près
    assert calculer_points("Handball", 28, 28, 25, 25) == 4  # nul, même écart (0)
    assert calculer_points("Handball", 31, 29, 31, 29) == 7


def test_store_flow():
    with tempfile.TemporaryDirectory() as d:
        store = Store(SQLiteBackend(os.path.join(d, "t.db")))
        assert len(store.clubs()) >= 4
        ok, _, p, nouveau = store.connexion("Mika", "1234", "mika@exemple.fr")
        assert ok and p == "Mika" and nouveau
        assert store.connexion("mika", "0000")[0] is False
        assert store.connexion("MIKA", "1234") == (True, "Content de te revoir, Mika !", "Mika", False)
        assert store.connexion("Zoe", "12a4")[0] is False
        assert store.connexion("Zoe", "1234", "pas-un-email")[0] is False
        assert store.joueur("Mika")["email"] == "mika@exemple.fr"
        assert store.joueur("Mika")["paye"] == 0
        store.set_paye("Mika", True)
        assert store.joueur("Mika")["paye"] == 1
        assert store.set_email("Mika", "faux") is False
        assert store.set_email("Mika", "")
        assert store.joueur("Mika")["email"] is None
        store.reset_pin("Mika", "9999")
        assert store.connexion("Mika", "9999")[0]

        club = store.clubs()[0]
        mid = store.save_match(None, club_id=club["id"], adversaire="Rouen", domicile=1,
                               date="2030-01-01", heure="20:00", competition="", coef=2)
        store.save_pronos("Mika", {mid: (2, 0)})
        store.save_pronos("Mika", {mid: (3, 1)})
        pr = store.pronos()
        assert len(pr) == 1 and (pr[0]["prono_havre"], pr[0]["prono_adv"]) == (3, 1)

        m = store.matchs()[0]
        assert m["score_havre"] is None and m["coef"] == 2
        store.set_resultat(m, 3, 1)
        m = store.matchs()[0]
        assert (m["score_havre"], m["score_adv"]) == (3, 1)

        store.delete_match(mid)
        assert store.matchs() == [] and store.pronos() == []


def test_migration_ancienne_base():
    """Une base créée par la 1re version (sans email/paye) doit continuer à fonctionner."""
    import sqlite3
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "old.db")
        conn = sqlite3.connect(path)
        conn.execute("CREATE TABLE joueurs (pseudo, pin_hash, cree_le)")
        conn.execute("INSERT INTO joueurs VALUES ('Ancien', 'x', '2026-01-01')")
        conn.commit()
        conn.close()
        store = Store(SQLiteBackend(path))
        j = store.joueur("Ancien")
        assert j["email"] is None and j["paye"] is None
        store.set_paye("Ancien", True)
        assert store.joueur("Ancien")["paye"] == 1


def test_emails():
    from notifications import email_bienvenue, email_recap, envoyer_email
    liens = {"cagnotte": "https://pay/x", "whatsapp": "https://wa/x", "participation": "5 €"}
    sujet, corps = email_bienvenue("Mika", liens)
    assert "Mika" in corps and "https://pay/x" in corps and "5 €" in corps and "https://wa/x" in corps
    _, corps = email_recap("Mika", ["Sam. — HAC 2 – 1 Rouen"], liens, paye=False)
    assert "HAC 2 – 1 Rouen" in corps and "rappel" in corps and "https://pay/x" in corps
    _, corps = email_recap("Mika", ["x"], liens, paye=True)
    assert "rappel" not in corps and "https://pay/x" not in corps and "https://wa/x" in corps
    assert envoyer_email(None, "a@b.fr", "s", "c") == (False, "e-mail non configuré")


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("OK", name)
