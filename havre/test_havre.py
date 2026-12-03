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
        ok, _, p = store.connexion("Mika", "1234")
        assert ok and p == "Mika"
        assert store.connexion("mika", "0000")[0] is False
        assert store.connexion("MIKA", "1234") == (True, "Content de te revoir, Mika !", "Mika")
        assert store.connexion("Zoe", "12a4")[0] is False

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


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("OK", name)
