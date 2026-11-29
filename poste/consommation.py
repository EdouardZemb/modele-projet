"""La consommation des sessions de Claude Code. Il lit en lecture seule les fichiers de session
(`~/.claude/projects`) et rend, sans appeler aucun modèle, un rapport en texte de la consommation,
puis des alertes à seuils réglables.

Usage : `python -B poste/consommation.py [--jours N] [options]`, de n'importe où. Bibliothèque
standard seule. Codes : 0 sans alerte, 1 avec au moins une, 64 pour une erreur d'usage (une option
inconnue, abrégée ou mal formée ; une valeur hors de ses bornes ; une racine qui n'est pas un
dossier ; un cache dans un dépôt git). Un fichier ou un dossier illisible ne change pas le code : il
compte dans la ligne « lecture » du rapport.

Ce qu'il lit. Un fichier de session est un `.jsonl`, une ligne par objet JSON. Une session
principale est `<projet>/<session>.jsonl` ; un agent est `<projet>/<session>/subagents/…/agent-<id>.jsonl`
(ou, forme ancienne, `<projet>/agent-<id>.jsonl`). Seules les lignes `"type": "assistant"` sont lues :
un tour par `message.id` (un message de l'API s'écrit sur plusieurs lignes, une par bloc), avec son
horodatage, son modèle et ses quatre compteurs d'usage, plus le nom de chaque appel d'outil et le
premier mot d'une commande `Bash` ou `PowerShell`, plus les lancements d'agents (outils `Agent` et
`Task`). Une ligne qui ne se décode pas en UTF-8 strict ou en JSON est illisible ; une ligne dont la
forme n'est pas celle attendue est de forme inconnue : ni l'une ni l'autre n'est jamais prise pour
une valeur, et chacune est comptée. Les messages `<synthetic>` ne viennent pas de l'API : écartés,
comptés.

Ce qu'il n'affiche ni ne garde jamais. Aucun contenu : ni texte, ni raisonnement, ni commande au-delà
de son premier mot, ni invite, ni chemin de fichier lu. Les noms (modèle, outil, type d'agent,
premier mot) ne s'affichent que faits de caractères sûrs, sinon « (illisible) » ou « (autre) ».
Un identifiant de session ou d'agent s'affiche par ses 8 premiers caractères. Le cache ne garde que
ces fiches, jamais une ligne lue. Il n'écrit nulle part ailleurs que dans son cache, hors de tout
dépôt git.

Ses limites : un message copié dans deux fichiers (une session reprise) compte deux fois ; un
fichier dont la date a été remise avant ses tours les cache ; un fichier réécrit à la même taille et
à la même date n'est pas relu ; seuls les agents lancés par l'outil `Agent` ou `Task` disent leur
modèle demandé ; le poids n'est ni le quota ni un prix ; une ligne illisible ou de forme inconnue
n'est jamais prise pour une valeur, mais les compteurs d'une ligne bien formée sont crus ; sous
Windows sans `LongPathsEnabled`, un chemin de plus de 260 caractères ne s'ouvre pas : il compte
parmi les fichiers illisibles ; un poste qui déplace la configuration de Claude Code
(`CLAUDE_CONFIG_DIR`) passe `--racine`.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

EXIT_RIEN = 0
EXIT_ALERTE = 1
EXIT_USAGE = 64
PREFIXE = "consommation : "
VERSION_CACHE = 1

ILLISIBLE = "(illisible)"
AUTRE = "(autre)"
OUTILS_DE_LANCEMENT = ("Agent", "Task")
OUTILS_DE_COMMANDE = ("Bash", "PowerShell")

RE_HORODATAGE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(\.[0-9]+)?Z")
RE_NOM = re.compile(r"[A-Za-z0-9_.:<>-]{1,80}")
RE_MOT = re.compile(r"[A-Za-z0-9_.-]{1,40}")
COMPTEURS = (
    "input_tokens",
    "output_tokens",
    "cache_creation_input_tokens",
    "cache_read_input_tokens",
)


def affichable(nom: object) -> str:
    """Un nom de modèle, d'outil ou de type d'agent : tel quel s'il est fait de caractères sûrs."""
    if isinstance(nom, str) and RE_NOM.fullmatch(nom):
        return nom
    return ILLISIBLE


def premier_mot(commande: object) -> str:
    """Le premier mot d'une commande, s'il est sûr ; jamais rien de la suite."""
    if not isinstance(commande, str):
        return AUTRE
    mots = commande.split()
    if mots and RE_MOT.fullmatch(mots[0]):
        return mots[0]
    return AUTRE


def nom_du_projet(dossier: str) -> str:
    """Le nom d'un dossier de projet, sans son worktree, borné à 30 caractères, imprimable."""
    nom = dossier
    for coupe in ("--claude-worktrees-", "-worktrees-"):
        place = nom.find(coupe)
        if place > 0:
            nom = nom[:place]
            break
    nom = "".join(c if c.isprintable() else "?" for c in nom)
    if len(nom) > 30:
        nom = "…" + nom[-29:]
    return nom


def _nom_d_outil(nom: str) -> str:
    """Un outil `mcp__<serveur>__<outil>` se compte sous `mcp__<serveur>`."""
    nom = affichable(nom)
    if nom.startswith("mcp__") and "__" in nom[5:]:
        return "mcp__" + nom[5:].split("__")[0]
    return nom


def _compteur_valide(valeur: object) -> bool:
    return isinstance(valeur, int) and not isinstance(valeur, bool) and valeur >= 0


def _tour_lu(ligne: dict) -> tuple | None:
    """Ce que dit une ligne assistant de forme connue, ou `None` si sa forme est inconnue :
    `(horodatage, id, modèle, compteurs, blocs)`. Rien n'est lu d'une ligne qui ne va pas."""
    message = ligne.get("message")
    if not isinstance(message, dict):
        return None
    identifiant = message.get("id")
    if not isinstance(identifiant, str) or not identifiant:
        return None
    modele = message.get("model")
    if not isinstance(modele, str):
        return None
    usage = message.get("usage")
    if not isinstance(usage, dict):
        return None
    compteurs = [usage.get(cle) for cle in COMPTEURS]
    if not all(_compteur_valide(c) for c in compteurs):
        return None
    contenu = message.get("content", [])
    if not isinstance(contenu, list) or not all(isinstance(b, dict) for b in contenu):
        return None
    horodatage = ligne.get("timestamp")
    if not isinstance(horodatage, str) or not RE_HORODATAGE.fullmatch(horodatage):
        return None
    for bloc in contenu:
        if bloc.get("type") == "tool_use" and not (
            isinstance(bloc.get("id"), str)
            and isinstance(bloc.get("name"), str)
            and isinstance(bloc.get("input"), dict)
        ):
            return None
    return horodatage, identifiant, modele, compteurs, contenu


def _decoder(brut: bytes) -> object:
    """Une ligne en UTF-8 strict, puis en JSON ; lève `ValueError` ou `RecursionError`."""
    return json.loads(brut.decode("utf-8"))


def lire_fichier(chemin: Path, racine: Path) -> dict:
    """La fiche d'un fichier de session, sans `taille` ni `mtime_ns`. Le fichier se lit en binaire,
    ligne à ligne : la mémoire tient la ligne, pas le fichier. Lève `OSError` s'il ne s'ouvre pas
    ou ne se lit pas."""
    parts = chemin.relative_to(racine).parts
    nom_du_fichier = parts[-1]
    agent = (
        nom_du_fichier[len("agent-") : -len(".jsonl")]
        if nom_du_fichier.startswith("agent-")
        else None
    )
    session = parts[1].removesuffix(".jsonl") if len(parts) > 1 else ""
    fiche = {
        "projet": nom_du_projet(parts[0]),
        "role": "agent" if "subagents" in parts or agent is not None else "principal",
        "workflow": "workflows" in parts,
        "session": session,
        "agent": agent,
        "tours": [],
        "outils": [],
        "lancements": [],
        "illisibles": 0,
        "inconnues": 0,
        "synthetiques": 0,
    }
    messages: set[str] = set()
    appels: set[str] = set()
    with open(chemin, "rb") as f:
        for brut in f:
            if not brut.strip():
                continue
            try:
                ligne = _decoder(brut)
            except (ValueError, RecursionError):
                fiche["illisibles"] += 1
                continue
            if not isinstance(ligne, dict):
                fiche["inconnues"] += 1
                continue
            if ligne.get("type") != "assistant":
                continue
            lu = _tour_lu(ligne)
            if lu is None:
                fiche["inconnues"] += 1
                continue
            horodatage, identifiant, modele, compteurs, blocs = lu
            if modele == "<synthetic>":
                fiche["synthetiques"] += 1
                continue
            if ligne.get("isSidechain") is True:
                fiche["role"] = "agent"
            if identifiant not in messages:
                messages.add(identifiant)
                fiche["tours"].append([horodatage, affichable(modele), *compteurs])
            for bloc in blocs:
                if bloc.get("type") != "tool_use" or bloc["id"] in appels:
                    continue
                appels.add(bloc["id"])
                nom, entree = bloc["name"], bloc["input"]
                mot = premier_mot(entree.get("command")) if nom in OUTILS_DE_COMMANDE else ""
                fiche["outils"].append([horodatage, _nom_d_outil(nom), mot])
                if nom in OUTILS_DE_LANCEMENT:
                    type_ = (
                        affichable(entree["subagent_type"])
                        if "subagent_type" in entree
                        else "(aucun)"
                    )
                    demande = affichable(entree["model"]) if "model" in entree else "(non dit)"
                    fiche["lancements"].append([horodatage, type_, demande])
    return fiche
