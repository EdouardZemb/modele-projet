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
à la même date n'est pas relu ; seuls les agents lancés par l'outil `Agent` ou `Task` et les agents de
workflow disent leur modèle demandé, les seconds par le champ `model` de leur `agent-<id>.meta.json`
(voisin du `.jsonl`, lu une fois par fichier de session, et gardé par la fiche du cache) : ce champ
n'est pas documenté, il peut porter un alias (`sonnet`) ou un nom complet, et une métadonnée réécrite
après son `.jsonl` n'est pas relue ; le type d'un agent de workflow (`agentType`) n'est pas lu ; le
poids n'est ni le quota ni un prix ; une ligne illisible ou de forme inconnue
n'est jamais prise pour une valeur, mais les compteurs d'une ligne bien formée sont crus ; sous
Windows sans `LongPathsEnabled`, un chemin de plus de 260 caractères ne s'ouvre pas : il compte
parmi les fichiers illisibles ; un poste qui déplace la configuration de Claude Code
(`CLAUDE_CONFIG_DIR`) passe `--racine` ; sous Windows, une sortie redirigée sort en CRLF, comme
celle du relevé ; le rôle se juge par fichier entier : un fichier de session principale qui
porterait une ligne `isSidechain` passe tout entier aux agents ; un message garde l'usage de sa
première ligne : des lignes d'un même message aux usages différents ne sont pas sommées ; un appel
d'attente se reconnaît au seul premier mot de la commande (`cd x && sleep 5` n'en est pas un) ;
seul un agent lancé par l'outil `Agent` ou `Task` paraît parmi les lancements : un agent de
workflow a sa section, et un agent né autrement ne paraîtrait dans aucun des deux ; un dossier
lié (lien symbolique, jonction) sous la racine n'est pas suivi.
"""

from __future__ import annotations

import argparse
import bisect
import json
import math
import os
import re
import stat
import sys
import tempfile
import time
from collections.abc import Mapping
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import NamedTuple

EXIT_RIEN = 0
EXIT_ALERTE = 1
EXIT_USAGE = 64
PREFIXE = "consommation : "
PREFIXE_CACHE = "cache : "
VERSION_CACHE = 3
EPOQUE = datetime(1970, 1, 1, tzinfo=timezone.utc)

ILLISIBLE = "(illisible)"
NON_DIT = "(non dit)"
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


def _entier(valeur: object) -> bool:
    """Un compteur : un entier, jamais un booléen, positif ou nul."""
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
    if not all(_entier(c) for c in compteurs):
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


def _demande_du_workflow(chemin: Path) -> str:
    """Le modèle demandé à un agent de workflow : le champ `model` de son `agent-<id>.meta.json`,
    voisin du `.jsonl`, passé par `affichable`. `(non dit)` si le fichier ou le champ manque ;
    `(illisible)` si le fichier ne s'ouvre pas, ne se décode pas en UTF-8 strict, n'est pas un objet
    JSON, ou porte un `model` qui n'est pas un texte. Jamais rien d'autre du fichier, et aucune
    erreur ne remonte."""
    meta = chemin.with_name(chemin.name.removesuffix(".jsonl") + ".meta.json")
    try:
        with open(meta, "rb") as f:
            contenu = _decoder(f.read())
    except FileNotFoundError:
        return NON_DIT
    except (OSError, ValueError, RecursionError):
        return ILLISIBLE
    if not isinstance(contenu, dict):
        return ILLISIBLE
    if "model" not in contenu:
        return NON_DIT
    return affichable(contenu["model"])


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
    workflow = "subagents" in parts and "workflows" in parts[parts.index("subagents") + 1 :]
    fiche = {
        "projet": nom_du_projet(parts[0]),
        "role": "agent" if "subagents" in parts or agent is not None else "principal",
        "workflow": workflow,
        "demande": _demande_du_workflow(chemin) if workflow else None,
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
            type_ = ligne.get("type")
            if not isinstance(type_, str):
                fiche["inconnues"] += 1
                continue
            if type_ != "assistant":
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
                    genre = (
                        affichable(entree["subagent_type"])
                        if "subagent_type" in entree
                        else "(aucun)"
                    )
                    demande = affichable(entree["model"]) if "model" in entree else NON_DIT
                    fiche["lancements"].append([horodatage, genre, demande])
    return fiche


def _est_lie(chemin: str) -> bool:
    """Un lien symbolique ou une jonction. Une jonction Windows n'est pas un `islink`, quelle que soit
    la version de Python : `os.walk` la suivrait. `os.path.isjunction` ne vient qu'avec Python 3.12 ;
    avant lui, le repli lit les attributs de reparse."""
    if os.path.islink(chemin):
        return True
    jonction = getattr(os.path, "isjunction", None)
    if jonction is not None:
        return bool(jonction(chemin))
    try:
        attributs = getattr(os.lstat(chemin), "st_file_attributes", None)
    except OSError:
        return False
    return attributs is not None and bool(attributs & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def inventaire(racine: Path, depuis_ns: int) -> tuple[list[tuple[Path, int, int]], int, int, int]:
    """Les fichiers de session de la fenêtre, `(chemin, taille, mtime_ns)`, puis le nombre de
    fichiers hors de la fenêtre, d'autres `.jsonl` ignorés, de fichiers ou dossiers illisibles.
    Seules deux formes de chemin, relatives à la racine, sont des sessions : `<projet>/<s>.jsonl`, et
    `<projet>/<s>/subagents/…/agent-<id>.jsonl`. Un fichier dont la date précède la fenêtre n'est pas
    ouvert : un tour s'écrit quand il a lieu. Aucun dossier lié (lien symbolique, jonction) n'est
    suivi."""
    fichiers: list[tuple[Path, int, int]] = []
    hors = autres = erreurs = 0

    def dossier_illisible(_erreur: OSError) -> None:
        nonlocal erreurs
        erreurs += 1

    for dossier, sous_dossiers, noms in os.walk(racine, onerror=dossier_illisible):
        sous_dossiers[:] = sorted(
            d for d in sous_dossiers if not _est_lie(os.path.join(dossier, d))
        )
        for nom in sorted(noms):
            if not nom.endswith(".jsonl"):
                continue
            chemin = Path(dossier, nom)
            parts = chemin.relative_to(racine).parts
            principale = len(parts) == 2
            agent = len(parts) >= 4 and parts[2] == "subagents" and nom.startswith("agent-")
            if not (principale or agent):
                autres += 1
                continue
            try:
                etat = chemin.stat()
            except OSError:
                erreurs += 1
                continue
            if etat.st_mtime_ns < depuis_ns:
                hors += 1
                continue
            fichiers.append((chemin, etat.st_size, etat.st_mtime_ns))
    return fichiers, hors, autres, erreurs


def chemin_du_cache(environ: Mapping[str, str], windows: bool) -> Path:
    """Le cache : sous Windows `%LOCALAPPDATA%`, ailleurs `$XDG_CACHE_HOME` s'il est absolu, sinon
    `~/.cache`."""
    fin = Path("modele-projet") / "consommation-cache.json"
    local = environ.get("LOCALAPPDATA")
    if windows and local:
        return Path(local) / fin
    xdg = environ.get("XDG_CACHE_HOME")
    if xdg and Path(xdg).is_absolute():
        return Path(xdg) / fin
    return Path.home() / ".cache" / fin


def dans_un_depot(chemin: Path) -> bool:
    """Vrai si un dossier parent du chemin porte un `.git` (dossier ou fichier). Le chemin se juge
    sur `os.path.abspath`, non sur `Path.resolve`, qui ouvre le chemin sous Windows."""
    return any(
        os.path.exists(os.path.join(parent, ".git"))
        for parent in Path(os.path.abspath(chemin)).parents
    )


def _lignes_de(valeur: object, genres: tuple) -> bool:
    """Une liste de listes dont chaque élément a ces genres, dans l'ordre : `int` pour un compteur,
    `str` pour un texte."""
    if not isinstance(valeur, list):
        return False
    for ligne in valeur:
        if not isinstance(ligne, list) or len(ligne) != len(genres):
            return False
        for element, genre in zip(ligne, genres):
            if not (_entier(element) if genre is int else isinstance(element, str)):
                return False
    return True


def fiche_valide(fiche: object) -> bool:
    """Une fiche du cache a les clés et les types de P3, `taille` et `mtime_ns` compris."""
    if not isinstance(fiche, dict):
        return False
    return (
        isinstance(fiche.get("projet"), str)
        and fiche.get("role") in ("principal", "agent")
        and isinstance(fiche.get("workflow"), bool)
        and (
            isinstance(fiche.get("demande"), str)
            if fiche["workflow"]
            else fiche.get("demande") is None
        )
        and isinstance(fiche.get("session"), str)
        and (fiche.get("agent") is None or isinstance(fiche.get("agent"), str))
        and _lignes_de(fiche.get("tours"), (str, str, int, int, int, int))
        and _lignes_de(fiche.get("outils"), (str, str, str))
        and _lignes_de(fiche.get("lancements"), (str, str, str))
        and all(
            _entier(fiche.get(cle))
            for cle in ("illisibles", "inconnues", "synthetiques", "taille", "mtime_ns")
        )
    )


def _racine_du_cache(racine: Path) -> str:
    return os.path.abspath(racine)


def charger_cache(chemin: Path, racine: Path) -> tuple[dict[str, dict], str | None]:
    """Les fiches du cache et, au besoin, la ligne `cache : …` qui dit pourquoi il est refait. Absent,
    il est neuf ; une fiche qui ne va pas est écartée, et son fichier relu."""
    try:
        with open(chemin, "rb") as f:
            contenu = json.loads(f.read().decode("utf-8"))
    except FileNotFoundError:
        return {}, None
    except (OSError, ValueError, RecursionError):
        return {}, PREFIXE_CACHE + "illisible, refait"
    if not isinstance(contenu, dict) or not isinstance(contenu.get("fiches"), dict):
        return {}, PREFIXE_CACHE + "illisible, refait"
    version = contenu.get("version")
    if type(version) is not int or version != VERSION_CACHE:
        return {}, PREFIXE_CACHE + "d'une autre version, refait"
    if contenu.get("racine") != _racine_du_cache(racine):
        return {}, PREFIXE_CACHE + "d'une autre racine, refait"
    return {cle: f for cle, f in contenu["fiches"].items() if fiche_valide(f)}, None


def ecrire_cache(chemin: Path, racine: Path, fiches: dict[str, dict]) -> bool:
    """Écrit le cache dans un temporaire du même dossier, puis par `os.replace`. Rend `False`, sans
    lever et sans laisser de temporaire, quand il ne peut pas l'écrire. Une autre exception (Ctrl+C)
    retire le temporaire, puis se relève."""
    temporaire = None
    try:
        chemin.parent.mkdir(parents=True, exist_ok=True)
        descripteur, temporaire = tempfile.mkstemp(
            dir=chemin.parent, prefix=chemin.name + ".", suffix=".tmp"
        )
        with os.fdopen(descripteur, "w", encoding="utf-8", newline="\n") as f:
            json.dump(
                {"version": VERSION_CACHE, "racine": _racine_du_cache(racine), "fiches": fiches}, f
            )
            f.write("\n")
        os.replace(temporaire, chemin)
        return True
    except BaseException as erreur:
        if temporaire is not None:
            try:
                os.unlink(temporaire)
            except OSError:
                pass
        if isinstance(erreur, OSError):
            return False
        raise


def collecter(
    racine: Path, depuis_ns: int, cache: dict[str, dict]
) -> tuple[list[dict], dict[str, dict], dict[str, int]]:
    """Les fiches de la fenêtre, le cache à écrire, et les comptes. Une fiche se reprend quand la
    taille et `mtime_ns` du fichier sont ceux de la fiche ; sinon le fichier est relu. Les fiches des
    fichiers disparus s'en vont, celles des fichiers hors de la fenêtre restent."""
    fichiers, hors, autres, erreurs = inventaire(racine, depuis_ns)
    comptes = {"ouverts": 0, "caches": 0, "hors": hors, "autres": autres, "erreurs": erreurs}
    fiches: list[dict] = []
    neuf: dict[str, dict] = {}
    for chemin, taille, mtime_ns in fichiers:
        cle = chemin.relative_to(racine).as_posix()
        connue = cache.get(cle)
        if connue is not None and connue["taille"] == taille and connue["mtime_ns"] == mtime_ns:
            comptes["caches"] += 1
            fiche = connue
        else:
            try:
                fiche = lire_fichier(chemin, racine)
            except OSError:
                comptes["erreurs"] += 1
                continue
            fiche["taille"] = taille
            fiche["mtime_ns"] = mtime_ns
            comptes["ouverts"] += 1
        fiches.append(fiche)
        neuf[cle] = fiche
    for cle, fiche in cache.items():
        if cle not in neuf and os.path.exists(os.path.join(racine, *cle.split("/"))):
            neuf[cle] = fiche
    return fiches, neuf, comptes


# --- Le rapport ---

COEFFICIENTS = (1.0, 5.0, 1.25, 0.1)
MOTS_D_ATTENTE = ("sleep", "timeout", "until")
BORNES_DE_CONTEXTE = (50000, 150000, 300000, 500000)
TRANCHES = ("< 50 k", "50-150 k", "150-300 k", "300-500 k", ">= 500 k")
RE_IDENTIFIANT = re.compile(r"[A-Za-z0-9_-]{1,8}")


def poids(tour: list, coefficients: tuple[float, float, float, float]) -> float:
    """Le poids d'un tour : une somme pondérée de ses quatre compteurs."""
    return sum(c * n for c, n in zip(coefficients, tour[2:6]))


def contexte(tour: list) -> int:
    """Le contexte d'un tour : entrée, écriture et lecture du cache."""
    return tour[2] + tour[4] + tour[5]


def rangs(valeurs: list[int]) -> tuple[int, int, int]:
    """Le minimum, la médiane et le neuvième décile : le rang de `p` dixièmes est
    `ceil(p × n / 10)`, en entiers."""
    triees = sorted(valeurs)
    n = len(triees)
    return triees[0], triees[-(-5 * n // 10) - 1], triees[-(-9 * n // 10) - 1]


def pourcent(part: float, total: float) -> int:
    """Un pourcentage, la moitié vers le haut ; 0 si le total est nul."""
    if not total:
        return 0
    return math.floor(100 * part / total + 0.5)


def nombre(x: float) -> str:
    """L'entier le plus proche, la moitié vers le haut, groupé par trois chiffres avec une espace."""
    return f"{math.floor(x + 0.5):,}".replace(",", " ")


def est_attente(outil: list) -> bool:
    """Un appel d'attente : `Monitor`, ou `Bash` ou `PowerShell` dont le premier mot est `sleep`,
    `timeout` ou `until`."""
    return outil[1] == "Monitor" or (outil[1] in OUTILS_DE_COMMANDE and outil[2] in MOTS_D_ATTENTE)


def identifiant(fiche: dict) -> str:
    """Les 8 premiers caractères de la session, s'ils sont sûrs, `?` sinon ; pour un agent,
    `<session>/<agent>`."""

    def court(texte: str) -> str:
        return texte[:8] if RE_IDENTIFIANT.fullmatch(texte[:8]) else "?"

    if fiche["agent"] is None:
        return court(fiche["session"])
    return court(fiche["session"]) + "/" + court(fiche["agent"])


def _k(x: float) -> str:
    return nombre(x / 1000) + " k"


def _coefficient(c: float) -> str:
    return format(c, "g").replace(".", ",")


def _classement(comptes: dict[str, int], combien: int) -> list[tuple[str, int]]:
    return sorted(comptes.items(), key=lambda e: (-e[1], e[0]))[:combien]


class _Cumul:
    """Ce qu'un rôle ou un projet cumule : poids, tours, fichiers, modèles, tailles de contexte."""

    def __init__(self) -> None:
        self.poids = 0.0
        self.tours = 0
        self.fichiers = 0
        self.workflows = 0
        self.contexte = 0
        self.au_dela = 0
        self.tours_par_fichier: list[int] = []
        self.modeles: dict[str, list[float]] = {}
        self.tranches = [[0.0, 0] for _ in TRANCHES]

    def ajouter(self, fiche: dict, tours: list, coefficients: tuple) -> None:
        self.fichiers += 1
        self.workflows += fiche["workflow"]
        self.tours_par_fichier.append(len(tours))
        for t in tours:
            p, ctx = poids(t, coefficients), contexte(t)
            self.poids += p
            self.tours += 1
            self.contexte += ctx
            self.au_dela += ctx > 150000
            modele = self.modeles.setdefault(t[1], [0.0, 0])
            modele[0] += p
            modele[1] += 1
            tranche = self.tranches[bisect.bisect_right(BORNES_DE_CONTEXTE, ctx)]
            tranche[0] += p
            tranche[1] += 1


def _lignes_du_role(cumul: _Cumul, total: float, agent: bool) -> list[str]:
    if not cumul.tours:
        return [
            "agent : aucun dans la fenêtre"
            if agent
            else "session principale : aucune dans la fenêtre"
        ]
    debut = f"{pourcent(cumul.poids, total)} % du poids, {cumul.tours} tours, {cumul.fichiers}"
    if agent:
        _, mediane, _ = rangs(cumul.tours_par_fichier)
        entete = (
            f"agent : {debut} agents, dont {cumul.workflows} de workflow ;"
            f" tours par agent : médiane {mediane}, max {max(cumul.tours_par_fichier)}"
        )
    else:
        entete = f"session principale : {debut} sessions"
    modeles = sorted(cumul.modeles.items(), key=lambda e: (-e[1][0], e[0]))
    return [
        entete,
        "  modèles : "
        + ", ".join(f"{nom} {pourcent(p, cumul.poids)} % ({t} tours)" for nom, (p, t) in modeles),
        "  contexte du tour : "
        + ", ".join(
            f"{libelle} {pourcent(p, cumul.poids)} % ({t})"
            for libelle, (p, t) in zip(TRANCHES, cumul.tranches)
        ),
    ]


def rapport(
    fiches: list[dict],
    depuis: str,
    coefficients: tuple[float, float, float, float],
    lourdes: int,
) -> list[str]:
    """Les lignes du rapport, de la ligne du poids aux plus lourdes. Un tour, un appel d'outil ou un
    lancement est dans la fenêtre quand les 19 premiers caractères de son horodatage sont `>= depuis`.
    Un fichier compte dans un rôle, un projet ou les plus lourdes s'il a au moins un tour dans la
    fenêtre. Les compteurs s'agrègent en un passage sur les fiches."""
    composantes = [0.0] * 4
    roles = {"principal": _Cumul(), "agent": _Cumul()}
    projets: dict[str, dict[str, _Cumul]] = {}
    premiers: dict[str, list[int]] = {}
    modeles: dict[str, list[float]] = {}
    outils: dict[str, int] = {}
    mots: dict[str, int] = {}
    attentes = 0
    lancements: dict[tuple[str, str], int] = {}
    demandes: dict[str, int] = {}
    lourds: list[tuple[float, str, str, str, int, str]] = []
    for fiche in fiches:
        for o in fiche["outils"]:
            if o[0][:19] < depuis:
                continue
            outils[o[1]] = outils.get(o[1], 0) + 1
            if o[1] in OUTILS_DE_COMMANDE:
                mots[o[2]] = mots.get(o[2], 0) + 1
            attentes += est_attente(o)
        for lancement in fiche["lancements"]:
            if lancement[0][:19] >= depuis:
                cle = (lancement[1], lancement[2])
                lancements[cle] = lancements.get(cle, 0) + 1
        dans = [t for t in fiche["tours"] if t[0][:19] >= depuis]
        if not dans:
            continue
        role = fiche["role"]
        roles[role].ajouter(fiche, dans, coefficients)
        projet = projets.setdefault(fiche["projet"], {"principal": _Cumul(), "agent": _Cumul()})
        projet[role].ajouter(fiche, dans, coefficients)
        if fiche["workflow"]:
            demandes[fiche["demande"]] = demandes.get(fiche["demande"], 0) + 1
        if role == "agent" and fiche["tours"][0][0][:19] >= depuis:
            premiers.setdefault(fiche["projet"], []).append(contexte(fiche["tours"][0]))
        for t in dans:
            for i in range(4):
                composantes[i] += coefficients[i] * t[2 + i]
            modele = modeles.setdefault(t[1], [0.0, 0])
            modele[0] += poids(t, coefficients)
            modele[1] += 1
        lourds.append(
            (
                sum(poids(t, coefficients) for t in dans),
                fiche["projet"],
                "agent" if role == "agent" else "principale",
                identifiant(fiche),
                len(dans),
                max(t[0] for t in dans)[:10],
            )
        )
    if not lourds:
        return ["aucun tour dans la fenêtre"]
    total = sum(composantes)
    coef = [_coefficient(x) for x in coefficients]
    part = [pourcent(x, total) for x in composantes]
    lignes = [
        (
            "poids (une approximation : ni la formule du quota, ni le prix des modèles)"
            f" = {coef[0]} × entrée + {coef[1]} × sortie + {coef[2]} × écriture du cache"
            f" + {coef[3]} × lecture du cache"
        ),
        (
            f"composition : entrée {part[0]} %, sortie {part[1]} %, écriture du cache {part[2]} %,"
            f" lecture du cache {part[3]} % ; poids total {nombre(total)}"
        ),
        "## Par rôle",
        *_lignes_du_role(roles["principal"], total, False),
        *_lignes_du_role(roles["agent"], total, True),
        "## Par projet",
    ]
    classement = sorted(
        projets.items(), key=lambda e: (-(e[1]["principal"].poids + e[1]["agent"].poids), e[0])
    )
    for nom, p in classement:
        poids_p = p["principal"].poids + p["agent"].poids
        tours = p["principal"].tours + p["agent"].tours
        ctx = p["principal"].contexte + p["agent"].contexte
        au_dela = p["principal"].au_dela + p["agent"].au_dela
        lignes.append(
            f"{nom} : {pourcent(poids_p, total)} % du poids, {p['principal'].fichiers} sessions,"
            f" {p['agent'].fichiers} agents, {tours} tours,"
            f" agents {pourcent(p['agent'].poids, poids_p)} %,"
            f" contexte moyen {_k(ctx / tours)}, {au_dela} tours au-delà de 150 k"
        )
    lignes.append("## Par modèle")
    for nom, (p, t) in sorted(modeles.items(), key=lambda e: (-e[1][0], e[0])):
        lignes.append(f"{nom} : {pourcent(p, total)} % du poids, {t} tours")
    lignes.append("## Premier tour des agents (jetons de contexte)")
    if not premiers:
        lignes.append("aucun agent dans la fenêtre")
    else:
        tous = [c for valeurs in premiers.values() for c in valeurs]
        par_projet = sorted(premiers.items(), key=lambda e: (-len(e[1]), e[0]))
        for nom, valeurs in [*par_projet, ("tous", tous)]:
            minimum, mediane, decile = rangs(valeurs)
            lignes.append(
                f"{nom} : {len(valeurs)} agents, min {_k(minimum)}, médiane {_k(mediane)},"
                f" 9e décile {_k(decile)}"
            )
    lignes.append("## Lancements d'agents (outil Agent ou Task)")
    if not lancements:
        lignes.append("aucun lancement dans la fenêtre")
    else:
        for (type_, demande), n in sorted(lancements.items(), key=lambda e: (-e[1], e[0])):
            lignes.append(f"{n} : type {type_}, modèle demandé {demande}")
        sans = sum(n for (_, demande), n in lancements.items() if demande == NON_DIT)
        lignes.append(f"sans modèle demandé : {sans} sur {sum(lancements.values())}")
    lignes.append("## Agents de workflow (modèle demandé, lu dans leurs métadonnées)")
    if not demandes:
        lignes.append("aucun agent de workflow dans la fenêtre")
    else:
        for demande, n in sorted(demandes.items(), key=lambda e: (-e[1], e[0])):
            lignes.append(f"{n} : modèle demandé {demande}")
        lignes.append(
            f"sans modèle demandé : {demandes.get(NON_DIT, 0)} sur {sum(demandes.values())}"
        )
    lignes.append("## Outils (appels)")
    if not outils:
        lignes.append("aucun appel d'outil dans la fenêtre")
    lignes += [f"{nom} : {n}" for nom, n in _classement(outils, 20)]
    lignes.append("## Premier mot des commandes (Bash, PowerShell)")
    if not mots:
        lignes.append(
            "aucune commande Bash ou PowerShell dans la fenêtre"
            if outils
            else "aucun appel d'outil dans la fenêtre"
        )
    lignes += [f"{mot} : {n}" for mot, n in _classement(mots, 25)]
    lignes.append(f"appels d'attente (Monitor, sleep, timeout, until) : {attentes}")
    lignes.append(f"## Les {lourdes} plus lourdes")
    for p, projet, genre, ident, n, jour in sorted(lourds, key=lambda e: (-e[0], e[1], e[3]))[
        :lourdes
    ]:
        lignes.append(f"{nombre(p)} | {projet} | {genre} | {n} tours | {jour} | {ident}")
    return lignes


# --- Les alertes ---


class Seuils(NamedTuple):
    """Les seuils des alertes, chacun franchi au sens strict ; `modele` est un texte cherché, sans
    égard à la casse, dans le modèle d'un tour d'agent."""

    premier_tour: int = 60000
    tours_agent: int = 80
    contexte: int = 300000
    attentes: int = 20
    tours_principal: int = 2000
    modele: str = "opus"


def alertes(fiches: list[dict], depuis: str, seuils: Seuils) -> tuple[list[str], int]:
    """Les lignes de la section `## Alertes` et le nombre d'alertes. Une alerte porte sur un fichier,
    session principale seule ou agent seul, et sur ses seuls éléments de la fenêtre ; le premier tour
    d'un agent est celui du fichier, et ne compte que s'il est dans la fenêtre. Les sortes se suivent
    dans l'ordre des libellés, puis par valeur décroissante, projet et identifiant."""
    libelles = [
        f"agent parti de plus de {nombre(seuils.premier_tour)} jetons",
        f"agent de plus de {nombre(seuils.tours_agent)} tours",
        f"session à un tour de plus de {nombre(seuils.contexte)} jetons de contexte",
        f"agent sur un modèle « {seuils.modele} »",
        f"session de plus de {nombre(seuils.attentes)} appels d'attente",
        f"session principale de plus de {nombre(seuils.tours_principal)} tours",
    ]
    trouvees: list[list[tuple[int, str, str, str]]] = [[] for _ in libelles]

    def noter(qui: tuple[str, str], sorte: int, valeur: int, texte: str) -> None:
        projet, ident = qui
        trouvees[sorte].append((-valeur, projet, ident, f"alerte : {projet} {ident} : {texte}"))

    for fiche in fiches:
        dans = [t for t in fiche["tours"] if t[0][:19] >= depuis]
        agent = fiche["role"] == "agent"
        qui = (fiche["projet"], identifiant(fiche))

        if agent and fiche["tours"] and fiche["tours"][0][0][:19] >= depuis:
            depart = contexte(fiche["tours"][0])
            if depart > seuils.premier_tour:
                noter(
                    qui,
                    0,
                    depart,
                    f"agent parti de {nombre(depart)} jetons (seuil {nombre(seuils.premier_tour)})",
                )
        if agent and len(dans) > seuils.tours_agent:
            noter(
                qui,
                1,
                len(dans),
                f"agent de {nombre(len(dans))} tours (seuil {nombre(seuils.tours_agent)})",
            )
        gros = [contexte(t) for t in dans if contexte(t) > seuils.contexte]
        if gros:
            noter(
                qui,
                2,
                max(gros),
                f"{nombre(len(gros))} tours au-delà de {nombre(seuils.contexte)} jetons de contexte,"
                f" le plus gros à {nombre(max(gros))}",
            )
        if agent:
            modeles: dict[str, int] = {}
            for t in dans:
                if seuils.modele.lower() in t[1].lower():
                    modeles[t[1]] = modeles.get(t[1], 0) + 1
            if modeles:
                nom, n = _classement(modeles, 1)[0]
                noter(qui, 3, n, f"agent sur {nom} ({nombre(n)} tours)")
        attentes = sum(est_attente(o) for o in fiche["outils"] if o[0][:19] >= depuis)
        if attentes > seuils.attentes:
            noter(
                qui,
                4,
                attentes,
                f"{nombre(attentes)} appels d'attente (seuil {nombre(seuils.attentes)})",
            )
        if not agent and len(dans) > seuils.tours_principal:
            noter(
                qui,
                5,
                len(dans),
                f"session principale de {nombre(len(dans))} tours"
                f" (seuil {nombre(seuils.tours_principal)})",
            )
    lignes = ["## Alertes"]
    lignes += [f"{libelle} : {len(t)}" for libelle, t in zip(libelles, trouvees) if t]
    total = sum(len(t) for t in trouvees)
    for sorte in trouvees:
        lignes += [texte for _, _, _, texte in sorted(sorte)]
    lignes.append(f"{total} alertes" if total else "aucune alerte")
    return lignes, total


# --- La ligne de commande ---


class _Analyseur(argparse.ArgumentParser):
    def error(self, message: str):  # le message reçu pourrait citer l'entrée : on ne l'affiche pas
        self.exit(EXIT_USAGE, f"{PREFIXE}usage invalide (voir --help)\n")


def _entier_de(bas: int, haut: int | None = None):
    def convertir(texte: str) -> int:
        n = int(texte)
        if n < bas or (haut is not None and n > haut):
            raise ValueError("hors des bornes")
        return n

    return convertir


def _coefficient_valide(texte: str) -> float:
    c = float(texte)
    if not math.isfinite(c) or c < 0:
        raise ValueError("coefficient")
    return c


def _modele_valide(texte: str) -> str:
    if RE_NOM.fullmatch(texte) is None:
        raise ValueError("modèle")
    return texte


def _analyseur() -> argparse.ArgumentParser:
    d = Seuils._field_defaults
    p = _Analyseur(
        prog="consommation.py",
        allow_abbrev=False,
        description=(
            "La consommation des sessions de Claude Code : un rapport en texte, puis des alertes."
        ),
    )
    p.add_argument(
        "--jours",
        type=_entier_de(1, 3650),
        default=14,
        help="la fenêtre, en jours, de 1 à 3650 (défaut : %(default)s)",
    )
    p.add_argument("--racine", help="la racine des sessions (défaut : ~/.claude/projects)")
    p.add_argument("--cache", help="le fichier du cache (défaut : le cache de l'utilisateur)")
    p.add_argument("--sans-cache", action="store_true", help="ni lire ni écrire le cache")
    p.add_argument(
        "--lourdes",
        type=_entier_de(1, 100),
        default=12,
        help="combien de sessions les plus lourdes lister, de 1 à 100 (défaut : %(default)s)",
    )
    jetons = ("d'entrée", "de sortie", "d'écriture du cache", "de lecture du cache")
    for nom, jeton, c in zip(("entree", "sortie", "ecriture", "lecture"), jetons, COEFFICIENTS):
        p.add_argument(
            f"--poids-{nom}",
            type=_coefficient_valide,
            default=c,
            help=f"le coefficient du poids des jetons {jeton}, positif ou nul"
            " (défaut : %(default)s)",
        )
    seuils = {
        "premier-tour": "alerte un agent dont le premier tour dépasse ce contexte, en jetons",
        "tours-agent": "alerte un agent qui dépasse ce nombre de tours",
        "contexte": "alerte un tour qui dépasse ce contexte, en jetons",
        "attentes": "alerte un fichier qui dépasse ce nombre d'appels d'attente",
        "tours-principal": "alerte une session principale qui dépasse ce nombre de tours",
    }
    for nom, sens in seuils.items():
        p.add_argument(
            f"--seuil-{nom}",
            type=_entier_de(0),
            default=d[nom.replace("-", "_")],
            help=f"{sens}, 0 admis (défaut : %(default)s)",
        )
    p.add_argument(
        "--modele-agent",
        type=_modele_valide,
        default=d["modele"],
        help="alerte un agent dont le modèle contient ce texte, sans égard à la casse"
        " (défaut : %(default)s)",
    )
    return p


def _usage(raison: str) -> int:
    print(f"{PREFIXE}usage invalide : {raison} (voir --help)", file=sys.stderr)
    return EXIT_USAGE


def main(argv: list[str] | None = None, maintenant: datetime | None = None) -> int:
    for flux in (sys.stdout, sys.stderr):
        try:
            flux.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
        except (AttributeError, ValueError):
            pass
    debut = time.perf_counter()
    try:
        args = _analyseur().parse_args(argv)
    except SystemExit as sortie:
        return EXIT_RIEN if sortie.code in (0, None) else EXIT_USAGE
    absente = False
    if args.racine == "":
        return _usage("racine vide")
    if args.cache == "":
        return _usage("cache vide")
    if args.racine is not None:
        racine = Path(args.racine)
        if not racine.is_dir():
            return _usage("racine : un dossier attendu")
    else:
        racine = Path.home() / ".claude" / "projects"
        absente = not racine.is_dir()
    chemin = None
    if not args.sans_cache:
        chemin = Path(args.cache) if args.cache else chemin_du_cache(os.environ, os.name == "nt")
        if dans_un_depot(chemin):
            return _usage("cache dans un dépôt git")
    if maintenant is None:
        maintenant = datetime.now(timezone.utc)
    depuis_dt = maintenant - timedelta(days=args.jours)
    depuis = depuis_dt.strftime("%Y-%m-%dT%H:%M:%S")
    depuis_ns = (depuis_dt - EPOQUE) // timedelta(microseconds=1) * 1000
    cache: dict[str, dict] = {}
    notes: list[str] = []
    if chemin is not None and not absente:
        cache, note = charger_cache(chemin, racine)
        if note:
            notes.append(note)
    if absente:
        fiches: list[dict] = []
        neuf: dict[str, dict] = {}
        comptes = dict.fromkeys(("ouverts", "caches", "hors", "autres", "erreurs"), 0)
    else:
        fiches, neuf, comptes = collecter(racine, depuis_ns, cache)
    if chemin is not None and not absente and not ecrire_cache(chemin, racine, neuf):
        notes.append(PREFIXE_CACHE + "non écrit")
    seuils = Seuils(
        premier_tour=args.seuil_premier_tour,
        tours_agent=args.seuil_tours_agent,
        contexte=args.seuil_contexte,
        attentes=args.seuil_attentes,
        tours_principal=args.seuil_tours_principal,
        modele=args.modele_agent,
    )
    coefficients = (args.poids_entree, args.poids_sortie, args.poids_ecriture, args.poids_lecture)
    lignes_d_alerte, n_alertes = alertes(fiches, depuis, seuils)
    lecture = (
        f"lecture : {comptes['ouverts']} fichiers ouverts, {comptes['caches']} pris au cache,"
        f" {comptes['hors']} hors de la fenêtre, {comptes['autres']} autres .jsonl ignorés ;"
        f" {sum(f['illisibles'] for f in fiches)} lignes illisibles,"
        f" {sum(f['inconnues'] for f in fiches)} de forme inconnue,"
        f" {sum(f['synthetiques'] for f in fiches)} messages synthétiques écartés ;"
        f" {comptes['erreurs']} fichiers ou dossiers illisibles"
    )
    sortie = [
        f"{PREFIXE}{args.jours} jours, tours depuis le {depuis_dt.strftime('%Y-%m-%d %H:%M')} UTC",
        lecture,
        *rapport(fiches, depuis, coefficients, args.lourdes),
        *lignes_d_alerte,
        *notes,
        f"durée : {time.perf_counter() - debut:.1f} s".replace(".", ","),
    ]
    print("\n".join(sortie))
    return EXIT_ALERTE if n_alertes else EXIT_RIEN


if __name__ == "__main__":
    sys.exit(main())
