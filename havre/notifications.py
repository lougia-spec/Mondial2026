"""Envoi des e-mails (inscription, récapitulatif des pronostics)."""
import smtplib
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText


def envoyer_email(config, destinataire, sujet, corps):
    """config : dict avec address, password, et éventuellement smtp_host / smtp_port.

    Retourne (ok, message d'erreur éventuel). Ne lève jamais d'exception : un
    e-mail raté ne doit pas empêcher l'enregistrement des pronostics.
    """
    if not config or not destinataire:
        return False, "e-mail non configuré"
    try:
        msg = MIMEMultipart()
        msg["From"] = config["address"]
        msg["To"] = destinataire
        msg["Subject"] = sujet
        msg.attach(MIMEText(corps, "plain", "utf-8"))
        host = config.get("smtp_host", "smtp.gmail.com")
        port = int(config.get("smtp_port", 587))
        with smtplib.SMTP(host, port, timeout=15) as server:
            server.starttls()
            server.login(config["address"], config["password"])
            server.sendmail(config["address"], destinataire, msg.as_string())
        return True, ""
    except Exception as e:  # noqa: BLE001
        return False, str(e)


def bloc_liens(liens):
    lignes = []
    if liens.get("cagnotte"):
        montant = f" de {liens['participation']}" if liens.get("participation") else ""
        lignes.append(f"💰 Participation{montant} à régler ici : {liens['cagnotte']}")
    if liens.get("whatsapp"):
        lignes.append(f"💬 Rejoins le groupe WhatsApp : {liens['whatsapp']}")
    if liens.get("app"):
        lignes.append(f"🔗 L'appli : {liens['app']}")
    return "\n".join(lignes)


def email_bienvenue(pseudo, liens):
    sujet = "⚓ Pronos Havrais - Bienvenue !"
    corps = (f"Salut {pseudo},\n\n"
             "Ton compte Pronos Havrais est créé. Garde bien ton code PIN, "
             "il te servira à te reconnecter.\n\n"
             f"{bloc_liens(liens)}\n\n"
             "Bons pronos et allez Le Havre ! 💙")
    return sujet, corps


def email_recap(pseudo, lignes, liens, paye):
    """lignes : liste de textes du type 'Sam. 6 déc. 20:00 — STB Le Havre 82 – 75 Caen'."""
    sujet = "⚓ Pronos Havrais - Tes pronostics sont enregistrés"
    rappel = ""
    if not paye and liens.get("cagnotte"):
        rappel = "\n⏳ Petit rappel : ta participation n'est pas encore réglée.\n"
    corps = (f"Salut {pseudo},\n\n"
             "Voici les pronostics que tu viens d'enregistrer :\n\n"
             + "\n".join(f"  • {l}" for l in lignes)
             + "\n\nTu peux les modifier jusqu'au coup d'envoi de chaque match.\n"
             + rappel + "\n"
             + bloc_liens({k: v for k, v in liens.items() if k != "cagnotte" or not paye})
             + "\n\nBonne chance ! 🍀")
    return sujet, corps
