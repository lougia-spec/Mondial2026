"""Réglages et journal, dans un seul fichier JSON écrit de façon atomique."""

from __future__ import annotations

import copy
import json
import os
import secrets
from pathlib import Path
from typing import Any

from .planning import DEFAUT

JOURNAL_MAX = 200


class Stockage:
    def __init__(self, dossier: str | Path) -> None:
        self._fichier = Path(dossier) / "poele.json"
        self._fichier.parent.mkdir(parents=True, exist_ok=True)
        self.donnees: dict[str, Any] = {
            "config": copy.deepcopy(DEFAUT),
            "cle": None,  # dernière transition du planning traitée
            "active": None,  # dernière cible demandée (planning ou commande directe)
            "journal": [],
            "secret": secrets.token_hex(32),
        }
        if self._fichier.exists():
            self.donnees.update(json.loads(self._fichier.read_text("utf-8")))
        self.enregistrer()

    def enregistrer(self) -> None:
        temporaire = self._fichier.with_suffix(".tmp")
        descripteur = os.open(temporaire, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(descripteur, "w", encoding="utf-8") as f:
            json.dump(self.donnees, f, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        temporaire.replace(self._fichier)

    def noter(self, quand: str, texte: str, probleme: bool = False) -> None:
        journal = self.donnees["journal"]
        journal.insert(0, {"quand": quand, "texte": texte, "probleme": probleme})
        del journal[JOURNAL_MAX:]
        self.enregistrer()
