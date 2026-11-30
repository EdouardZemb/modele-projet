"""La consommation des sessions de Claude Code, `poste/consommation.py` : la fiche d'un fichier de
session. Chaque session de ces tests est écrite à la main, jamais copiée ni dérivée d'une session
réelle.
"""

import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest
from conftest import RACINE

sys.path.insert(0, str(RACINE / "poste"))
import consommation

# Un texte unique, porté par chaque champ de contenu des sessions du banc : la fiche ne le garde jamais.
MARQUEUR = "Zorglub-c0a7e2"
QUAND = "2026-11-28T10:00:00.000Z"
QUAND_2 = "2026-11-28T10:00:01.000Z"
QUAND_3 = "2026-11-28T10:00:02.000Z"


def tour(
    id,
    modele="claude-sonnet-5-5",
    entree=0,
    sortie=0,
    ecriture=0,
    lecture=0,
    quand=QUAND,
    blocs=(),
    sidechain=False,
):
    """Une ligne assistant écrite à la main : le contenu, lui, porte le marqueur."""
    return {
        "type": "assistant",
        "cwd": MARQUEUR,
        "gitBranch": MARQUEUR,
        "slug": MARQUEUR,
        "isSidechain": sidechain,
        "timestamp": quand,
        "message": {
            "id": id,
            "model": modele,
            "content": [
                {"type": "text", "text": MARQUEUR},
                {"type": "thinking", "thinking": MARQUEUR},
                *blocs,
            ],
            "usage": {
                "input_tokens": entree,
                "output_tokens": sortie,
                "cache_creation_input_tokens": ecriture,
                "cache_read_input_tokens": lecture,
            },
        },
    }


def outil(id, nom, entree):
    return {"type": "tool_use", "id": id, "name": nom, "input": entree}


def ecrire(racine, relatif, lignes):
    """Écrit les lignes en LF : un `dict` en JSON compact, un `str` ou des `bytes` tels quels."""
    chemin = Path(racine, *relatif.split("/"))
    chemin.parent.mkdir(parents=True, exist_ok=True)
    morceaux = []
    for ligne in lignes:
        if isinstance(ligne, dict):
            ligne = json.dumps(ligne, separators=(",", ":"), ensure_ascii=False)
        if isinstance(ligne, str):
            ligne = ligne.encode("utf-8")
        morceaux.append(ligne + b"\n")
    chemin.write_bytes(b"".join(morceaux))
    return chemin


def fiche_de(tmp_path, lignes, relatif="p/s1.jsonl"):
    chemin = ecrire(tmp_path, relatif, lignes)
    return consommation.lire_fichier(chemin, tmp_path)


def test_un_message_sur_plusieurs_lignes_compte_une_fois(tmp_path):
    # chaque ligne du message porte son propre horodatage : le tour garde celui de la première
    usage = {"entree": 10, "sortie": 20, "ecriture": 30, "lecture": 40}
    fiche = fiche_de(
        tmp_path,
        [
            tour("m1", blocs=[{"type": "text", "text": "a"}], quand=QUAND, **usage),
            tour("m1", blocs=[{"type": "thinking", "thinking": "b"}], quand=QUAND_2, **usage),
            tour("m1", blocs=[outil("t1", "Read", {})], quand=QUAND_3, **usage),
        ],
    )
    assert fiche["tours"] == [[QUAND, "claude-sonnet-5-5", 10, 20, 30, 40]]
    assert [o[1:] for o in fiche["outils"]] == [["Read", ""]]


def test_un_appel_d_outil_compte_une_fois(tmp_path):
    # le même appel sur deux lignes d'horodatages distincts : un seul appel, au premier horodatage
    bloc = outil("t1", "Read", {})
    fiche = fiche_de(
        tmp_path,
        [tour("m1", blocs=[bloc], quand=QUAND), tour("m1", blocs=[bloc], quand=QUAND_2)],
    )
    assert fiche["outils"] == [[QUAND, "Read", ""]]
    assert len(fiche["tours"]) == 1


def test_ligne_illisible_comptee(tmp_path):
    fiche = fiche_de(
        tmp_path,
        [
            "{pas du json",
            b"\xff{}",
            b"\xff\xfe" + '{"type":"assistant"}'.encode("utf-16-le"),
            b"[" * 100000,
            tour("m1"),
        ],
    )
    assert fiche["illisibles"] == 4
    assert len(fiche["tours"]) == 1
    assert fiche["inconnues"] == 0


def test_derniere_ligne_tronquee(tmp_path):
    chemin = ecrire(tmp_path, "p/s1.jsonl", [tour("m1"), tour("m2")])
    entier = json.dumps(tour("m3"), separators=(",", ":"))
    with open(chemin, "ab") as f:
        f.write(entier[: len(entier) // 2].encode("utf-8"))
    fiche = consommation.lire_fichier(chemin, tmp_path)
    assert fiche["illisibles"] == 1
    assert len(fiche["tours"]) == 2


_ABSENT = object()
_USAGE = ["message", "usage"]


def _modifie(chemin, valeur):
    """Une fabrique de ligne assistant dont `chemin` (une suite de clés) prend `valeur`."""

    def faire():
        ligne = tour("m1")
        cible = ligne
        for cle in chemin[:-1]:
            cible = cible[cle]
        if valeur is _ABSENT:
            del cible[chemin[-1]]
        else:
            cible[chemin[-1]] = valeur
        return ligne

    return faire


CAS_INCONNUS = {
    "message liste": _modifie(["message"], [1]),
    "compteur texte": _modifie([*_USAGE, "input_tokens"], "12"),
    "compteur bool": _modifie([*_USAGE, "output_tokens"], True),
    "compteur negatif": _modifie([*_USAGE, "cache_creation_input_tokens"], -1),
    "compteur flottant": _modifie([*_USAGE, "cache_read_input_tokens"], 1.5),
    "horodatage avec espace": _modifie(["timestamp"], "2026-11-28 10:00:00.000Z"),
    "horodatage avec decalage": _modifie(["timestamp"], "2026-11-28T10:00:00+01:00"),
    "horodatage absent": _modifie(["timestamp"], _ABSENT),
    "horodatage arabe": _modifie(["timestamp"], "٢٠٢٦-١١-٢٨T١٠:٠٠:٠٠.٠٠٠Z"),
    "id absent": _modifie(["message", "id"], _ABSENT),
    "id vide": _modifie(["message", "id"], ""),
    "modele nombre": _modifie(["message", "model"], 12),
    "content objet": _modifie(["message", "content"], {}),
    "element de content texte": _modifie(["message", "content"], ["x"]),
    "outil au nom nombre": _modifie(["message", "content"], [outil("t1", 12, {})]),
    "Bash au input texte": _modifie(["message", "content"], [outil("t1", "Bash", "ls")]),
    "Agent sans input": _modifie(
        ["message", "content"], [{"type": "tool_use", "id": "t1", "name": "Agent"}]
    ),
    "horodatage avec caractere de trop": _modifie(["timestamp"], QUAND + "x"),
    "outil sans id": _modifie(
        ["message", "content"], [{"type": "tool_use", "name": "Read", "input": {}}]
    ),
    "sans type": _modifie(["type"], _ABSENT),
    "type non texte": _modifie(["type"], 3),
    "ligne liste": lambda: "[1]",
}


@pytest.mark.parametrize("fabrique", CAS_INCONNUS.values(), ids=CAS_INCONNUS.keys())
def test_forme_inconnue_comptee(tmp_path, fabrique):
    fiche = fiche_de(tmp_path, [fabrique()])
    assert fiche["inconnues"] == 1
    assert fiche["illisibles"] == 0
    assert fiche["tours"] == []
    assert fiche["outils"] == []


def test_synthetique_ecarte(tmp_path):
    fiche = fiche_de(tmp_path, [tour("m1", modele="<synthetic>")])
    assert fiche["synthetiques"] == 1
    assert fiche["tours"] == []
    assert fiche["inconnues"] == 0


def test_synthetique_mal_forme_est_de_forme_inconnue(tmp_path):
    ligne = tour("m1", modele="<synthetic>")
    ligne["message"]["usage"]["input_tokens"] = "12"
    fiche = fiche_de(tmp_path, [ligne])
    assert (fiche["inconnues"], fiche["synthetiques"]) == (1, 0)
    assert fiche["tours"] == []


def test_autres_types_ignores(tmp_path):
    fiche = fiche_de(
        tmp_path,
        [
            {"type": "user", "message": {"content": MARQUEUR}},
            {"type": "summary", "summary": MARQUEUR},
        ],
    )
    assert (fiche["illisibles"], fiche["inconnues"], fiche["synthetiques"]) == (0, 0, 0)
    assert fiche["tours"] == [] and fiche["outils"] == [] and fiche["lancements"] == []


def test_ligne_vide_ignoree(tmp_path):
    fiche = fiche_de(tmp_path, ["", "   \t", tour("m1")])
    assert fiche["illisibles"] == 0
    assert len(fiche["tours"]) == 1


@pytest.mark.parametrize(
    "relatif, sidechain, attendu",
    [
        ("p/s1.jsonl", False, ("principal", "s1", None, False)),
        ("p/s1/subagents/agent-a1.jsonl", False, ("agent", "s1", "a1", False)),
        ("p/s1/subagents/workflows/wf_x/agent-a2.jsonl", False, ("agent", "s1", "a2", True)),
        ("p/agent-a3.jsonl", False, ("agent", "agent-a3", "a3", False)),
        ("p/s2.jsonl", True, ("agent", "s2", None, False)),
    ],
)
def test_role_et_identifiants(tmp_path, relatif, sidechain, attendu):
    fiche = fiche_de(tmp_path, [tour("m1", sidechain=sidechain)], relatif=relatif)
    assert (fiche["role"], fiche["session"], fiche["agent"], fiche["workflow"]) == attendu
    assert fiche["projet"] == "p"


@pytest.mark.parametrize(
    "dossier, attendu",
    [
        ("C--a-worktrees-b", "C--a"),
        ("C--a--claude-worktrees-b-worktrees-c", "C--a"),
        ("-worktrees-b", "-worktrees-b"),
        ("C--" + "x" * 27, "C--" + "x" * 27),
        ("C--" + "x" * 28, "…-" + "x" * 28),
        ("C--" + "x" * 37, "…" + "x" * 29),
        ("C--projet-é", "C--projet-é"),
        ("C--a\x07b", "C--a?b"),
    ],
)
def test_nom_du_projet(dossier, attendu):
    assert consommation.nom_du_projet(dossier) == attendu


@pytest.mark.parametrize(
    "commande, attendu",
    [
        ("git status", "git"),
        ("  cd /x && ls", "cd"),
        ("\u2003git log", "git"),
        (" git log", "git"),
        ("Get-ChildItem -Path x", "Get-ChildItem"),
        ("a" * 40, "a" * 40),
        ("FOO=1 make", "(autre)"),
        ("./run.sh", "(autre)"),
        ("", "(autre)"),
        ("a" * 41, "(autre)"),
        (None, "(autre)"),
        (12, "(autre)"),
    ],
)
def test_premier_mot(commande, attendu):
    assert consommation.premier_mot(commande) == attendu


def test_mot_des_outils(tmp_path):
    fiche = fiche_de(
        tmp_path,
        [
            tour(
                "m1",
                blocs=[
                    outil("t1", "Bash", {"command": "git status"}),
                    outil("t2", "PowerShell", {"command": "Get-Date"}),
                    outil("t3", "Read", {"command": "git"}),
                ],
            )
        ],
    )
    assert fiche["outils"] == [
        [QUAND, "Bash", "git"],
        [QUAND, "PowerShell", "Get-Date"],
        [QUAND, "Read", ""],
    ]


def test_outil_mcp_replie_sous_son_serveur(tmp_path):
    fiche = fiche_de(tmp_path, [tour("m1", blocs=[outil("t1", "mcp__srv__lire", {})])])
    assert fiche["outils"] == [[QUAND, "mcp__srv", ""]]


def test_lancement_d_agent(tmp_path):
    fiche = fiche_de(
        tmp_path,
        [
            tour(
                "m1",
                blocs=[
                    outil("a1", "Agent", {"subagent_type": "Explore", "model": "sonnet"}),
                    outil("a2", "Task", {"subagent_type": "Explore"}),
                    outil("a3", "Task", {"model": "haiku"}),
                ],
            )
        ],
    )
    assert fiche["lancements"] == [
        [QUAND, "Explore", "sonnet"],
        [QUAND, "Explore", "(non dit)"],
        [QUAND, "(aucun)", "haiku"],
    ]


@pytest.mark.parametrize(
    "nom, attendu",
    [
        ("claude-opus-5-5", "claude-opus-5-5"),
        ("<synthetic>", "<synthetic>"),
        ("mcp__x__y", "mcp__x__y"),
        ("x" * 80, "x" * 80),
        ("a b", "(illisible)"),
        ("é", "(illisible)"),
        ("", "(illisible)"),
        ("x" * 81, "(illisible)"),
        (12, "(illisible)"),
    ],
)
def test_affichable(nom, attendu):
    assert consommation.affichable(nom) == attendu


def test_la_fiche_ne_porte_aucun_contenu(tmp_path):
    fiche = fiche_de(
        tmp_path,
        [
            tour(
                "m1",
                blocs=[
                    outil(
                        "a1",
                        "Agent",
                        {
                            "subagent_type": "Explore",
                            "prompt": MARQUEUR,
                            "description": MARQUEUR,
                            "file_path": MARQUEUR,
                        },
                    ),
                    outil("t1", "Bash", {"command": "git " + MARQUEUR}),
                ],
            ),
            {"type": "user", "message": {"content": MARQUEUR}},
            {"type": "attachment", "attachment": MARQUEUR},
        ],
    )
    assert fiche["lancements"] and fiche["outils"][-1][2] == "git"
    assert MARQUEUR not in json.dumps(fiche, ensure_ascii=False)


def test_compteurs_nuls_lus(tmp_path):
    fiche = fiche_de(tmp_path, [tour("m1")])
    assert fiche["tours"] == [[QUAND, "claude-sonnet-5-5", 0, 0, 0, 0]]
    assert fiche["inconnues"] == 0


def test_fichier_absent_leve_oserror(tmp_path):
    with pytest.raises(OSError):
        consommation.lire_fichier(tmp_path / "p" / "s1.jsonl", tmp_path)


# --- l'inventaire et le cache (P6, P7) ---

MAINTENANT = datetime(2026, 11, 29, 12, 0, tzinfo=timezone.utc)
MAINTENANT_NS = int(MAINTENANT.timestamp()) * 10**9
DEPUIS_NS = MAINTENANT_NS - 14 * 86400 * 10**9
UNE_SECONDE = 10**9


def date(chemin, ns):
    os.utime(chemin, ns=(ns, ns))


def racine_de_quatre(racine):
    """Deux projets, quatre fichiers de session, tous datés de `MAINTENANT`."""
    for relatif in (
        "p/s1.jsonl",
        "p/s2.jsonl",
        "q/s3.jsonl",
        "p/s1/subagents/agent-a1.jsonl",
    ):
        date(ecrire(racine, relatif, [tour("m1", entree=1)]), MAINTENANT_NS)
    return racine


@pytest.fixture
def lectures(monkeypatch):
    """Les fichiers que `lire_fichier` ouvre, dans l'ordre."""
    vus = []
    reel = consommation.lire_fichier

    def compte(chemin, racine):
        vus.append(chemin)
        return reel(chemin, racine)

    monkeypatch.setattr(consommation, "lire_fichier", compte)
    return vus


def test_second_passage_ne_relit_que_ce_qui_a_change(tmp_path, lectures):
    racine = racine_de_quatre(tmp_path)
    fiches, cache, comptes = consommation.collecter(racine, DEPUIS_NS, {})
    assert len(fiches) == 4
    assert len(lectures) == 4
    assert comptes == {"ouverts": 4, "caches": 0, "hors": 0, "autres": 0, "erreurs": 0}
    lectures.clear()
    fiches, cache, comptes = consommation.collecter(racine, DEPUIS_NS, cache)
    assert lectures == []
    assert comptes["caches"] == 4
    assert comptes["ouverts"] == 0
    assert len(fiches) == 4
    # une ligne ajoutée à un fichier (sa taille change), la date d'un autre d'une seconde (sa taille
    # reste) : les deux se relisent
    with open(racine / "p" / "s1.jsonl", "ab") as f:
        f.write(json.dumps(tour("m2", entree=2)).encode("utf-8") + b"\n")
    date(racine / "p" / "s1.jsonl", MAINTENANT_NS)
    date(racine / "q" / "s3.jsonl", MAINTENANT_NS + UNE_SECONDE)
    fiches, cache, comptes = consommation.collecter(racine, DEPUIS_NS, cache)
    assert comptes["ouverts"] == 2
    assert comptes["caches"] == 2
    assert sorted(c.name for c in lectures) == ["s1.jsonl", "s3.jsonl"]
    ajoutee = cache["p/s1.jsonl"]
    assert len(ajoutee["tours"]) == 2
    assert ajoutee["mtime_ns"] == MAINTENANT_NS
    assert ajoutee["taille"] == (racine / "p" / "s1.jsonl").stat().st_size


def test_fichier_hors_fenetre_non_ouvert(tmp_path, lectures):
    racine = racine_de_quatre(tmp_path)
    _, cache, _ = consommation.collecter(racine, DEPUIS_NS, {})
    date(racine / "p" / "s2.jsonl", MAINTENANT_NS - 15 * 86400 * 10**9)
    lectures.clear()
    fiches, cache2, comptes = consommation.collecter(racine, DEPUIS_NS, cache)
    assert lectures == []
    assert comptes["hors"] == 1
    assert comptes["caches"] == 3
    assert len(fiches) == 3
    assert cache2["p/s2.jsonl"] == cache["p/s2.jsonl"]
    # sans cache, le fichier hors de la fenêtre n'est pas ouvert non plus
    fiches, cache3, comptes = consommation.collecter(racine, DEPUIS_NS, {})
    assert comptes["hors"] == 1
    assert "p/s2.jsonl" not in cache3
    assert all(c.name != "s2.jsonl" for c in lectures)


def test_fichier_a_la_borne_ouvert(tmp_path):
    racine = racine_de_quatre(tmp_path)
    date(racine / "p" / "s2.jsonl", DEPUIS_NS)
    fichiers, hors, _, _ = consommation.inventaire(racine, DEPUIS_NS)
    assert hors == 0
    assert racine / "p" / "s2.jsonl" in [f[0] for f in fichiers]
    date(racine / "p" / "s2.jsonl", DEPUIS_NS - 1)
    fichiers, hors, _, _ = consommation.inventaire(racine, DEPUIS_NS)
    assert hors == 1
    assert len(fichiers) == 3


def test_fichier_disparu_retire_du_cache(tmp_path):
    racine = racine_de_quatre(tmp_path)
    _, cache, _ = consommation.collecter(racine, DEPUIS_NS, {})
    (racine / "q" / "s3.jsonl").unlink()
    fiches, cache, _ = consommation.collecter(racine, DEPUIS_NS, cache)
    assert "q/s3.jsonl" not in cache
    assert len(cache) == 3
    assert len(fiches) == 3


def _lier(lien, cible):
    """Un dossier lié : une jonction sous Windows, sinon un lien symbolique ; le test se saute quand
    le système refuse."""
    if os.name == "nt":
        try:
            subprocess.run(
                ["cmd", "/c", "mklink", "/J", str(lien), str(cible)],
                check=True,
                capture_output=True,
            )
            return
        except (OSError, subprocess.CalledProcessError):
            pass
    try:
        os.symlink(cible, lien, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("le système refuse de créer un dossier lié")


def test_dossier_lie_non_suivi(tmp_path):
    racine = racine_de_quatre(tmp_path)
    _lier(racine / "lien", racine / "p")
    assert (racine / "lien" / "s1.jsonl").is_file()
    fichiers, _, _, erreurs = consommation.inventaire(racine, DEPUIS_NS)
    relatifs = sorted(f[0].relative_to(racine).as_posix() for f in fichiers)
    assert relatifs == [
        "p/s1.jsonl",
        "p/s1/subagents/agent-a1.jsonl",
        "p/s2.jsonl",
        "q/s3.jsonl",
    ]
    assert erreurs == 0


def test_dossier_lie_non_suivi_par_les_attributs_de_reparse(tmp_path, monkeypatch):
    if os.name != "nt":
        pytest.skip("une jonction ne se crée que sous Windows")
    monkeypatch.delattr(os.path, "isjunction", raising=False)
    test_dossier_lie_non_suivi(tmp_path)


def test_cle_du_cache_en_posix(tmp_path):
    ecrire(tmp_path, "p/s1/subagents/agent-a1.jsonl", [tour("m1")])
    date(tmp_path / "p" / "s1" / "subagents" / "agent-a1.jsonl", MAINTENANT_NS)
    _, cache, _ = consommation.collecter(tmp_path, DEPUIS_NS, {})
    assert set(cache) == {"p/s1/subagents/agent-a1.jsonl"}
    assert cache["p/s1/subagents/agent-a1.jsonl"]["role"] == "agent"


def test_dossier_illisible_compte(tmp_path, monkeypatch):
    racine = racine_de_quatre(tmp_path)
    reel = os.walk

    def marche(top, onerror=None, **kw):
        if onerror is not None:
            onerror(PermissionError("dossier illisible"))
        yield from reel(top, onerror=onerror, **kw)

    monkeypatch.setattr(os, "walk", marche)
    fiches, _, comptes = consommation.collecter(racine, DEPUIS_NS, {})
    assert comptes["erreurs"] == 1
    assert len(fiches) == 4
    monkeypatch.undo()

    reel_lire = consommation.lire_fichier

    def lit(chemin, racine_):
        if chemin.name == "s2.jsonl":
            raise OSError("illisible")
        return reel_lire(chemin, racine_)

    monkeypatch.setattr(consommation, "lire_fichier", lit)
    fiches, cache, comptes = consommation.collecter(racine, DEPUIS_NS, {})
    assert comptes["erreurs"] == 1
    assert comptes["ouverts"] == 3
    assert len(fiches) == 3
    assert "p/s2.jsonl" not in cache


def test_seules_les_formes_de_session_comptent(tmp_path, lectures):
    ligne = [tour("m1", entree=1)]
    for relatif in (
        "p/s1.jsonl",
        "p/memory/MEMORY.md",
        "p/s1/tool-results/x.txt",
        "p/s1/tool-results/y.jsonl",
        "p/s1/subagents/agent-a1.meta.json",
        "p/s1/subagents/workflows/wf_x/journal.jsonl",
    ):
        date(ecrire(tmp_path, relatif, ligne), MAINTENANT_NS)
    _, cache, comptes = consommation.collecter(tmp_path, DEPUIS_NS, {})
    assert [c.name for c in lectures] == ["s1.jsonl"]
    assert comptes["autres"] == 2
    assert comptes["ouverts"] == 1
    assert set(cache) == {"p/s1.jsonl"}


def test_formes_d_agent_et_fichier_a_la_racine(tmp_path):
    ligne = [tour("m1", entree=1)]
    for relatif in (
        "p/agent-old.jsonl",
        "p/s1/subagents/workflows/wf_x/agent-w1.jsonl",
        "p/s1/subagents/agent-a1.jsonl",
        "seul.jsonl",
        "p/s1/autre/agent-z.jsonl",
    ):
        date(ecrire(tmp_path, relatif, ligne), MAINTENANT_NS)
    fichiers, hors, autres, erreurs = consommation.inventaire(tmp_path, DEPUIS_NS)
    relatifs = sorted(f[0].relative_to(tmp_path).as_posix() for f in fichiers)
    assert relatifs == [
        "p/agent-old.jsonl",
        "p/s1/subagents/agent-a1.jsonl",
        "p/s1/subagents/workflows/wf_x/agent-w1.jsonl",
    ]
    assert (hors, autres, erreurs) == (0, 2, 0)
    taille = (tmp_path / "p" / "agent-old.jsonl").stat().st_size
    ancien = next(f for f in fichiers if f[0].name == "agent-old.jsonl")
    assert ancien[1:] == (taille, MAINTENANT_NS)


def _entete(r, **autre):
    base = {"version": 3, "racine": str(r), "fiches": {}}
    base.update(autre)
    return base


@pytest.mark.parametrize(
    "contenu, note",
    [
        ('{"vers', "cache : illisible, refait"),
        ("[]", "cache : illisible, refait"),
        (lambda r: json.dumps(_entete(r, version=1)), "cache : d'une autre version, refait"),
        (lambda r: json.dumps(_entete(r, version=2)), "cache : d'une autre version, refait"),
        (lambda r: json.dumps(_entete(r, fiches=[])), "cache : illisible, refait"),
        (lambda r: json.dumps(_entete(r, version=True)), "cache : d'une autre version, refait"),
        (lambda r: json.dumps(_entete(r, version=2.0)), "cache : d'une autre version, refait"),
        (lambda r: json.dumps(_entete(r, version=3.0)), "cache : d'une autre version, refait"),
        (
            lambda r: json.dumps(_entete(r, racine="/ailleurs")),
            "cache : d'une autre racine, refait",
        ),
    ],
)
def test_cache_refait(tmp_path, contenu, note):
    racine = tmp_path / "racine"
    racine.mkdir()
    chemin = tmp_path / "cache.json"
    chemin.write_text(contenu(racine) if callable(contenu) else contenu, encoding="utf-8")
    assert consommation.charger_cache(chemin, racine) == ({}, note)


def test_cache_absent_est_neuf(tmp_path):
    assert consommation.charger_cache(tmp_path / "rien.json", tmp_path) == ({}, None)


def test_cache_octets_invalides_refait(tmp_path):
    chemin = tmp_path / "cache.json"
    chemin.write_bytes(b"\xff\xfe{}")
    assert consommation.charger_cache(chemin, tmp_path) == ({}, "cache : illisible, refait")


def test_cache_fiche_mal_formee(tmp_path, lectures):
    racine = racine_de_quatre(tmp_path / "sessions")
    _, cache, _ = consommation.collecter(racine, DEPUIS_NS, {})
    abimee = {k: v for k, v in cache["q/s3.jsonl"].items() if k != "tours"}
    chemin = tmp_path / "cache.json"
    chemin.write_text(
        json.dumps(_entete(racine, fiches={**cache, "q/s3.jsonl": abimee})), encoding="utf-8"
    )
    charge, note = consommation.charger_cache(chemin, racine)
    assert note is None
    assert set(charge) == {"p/s1.jsonl", "p/s2.jsonl", "p/s1/subagents/agent-a1.jsonl"}
    lectures.clear()
    _, _, comptes = consommation.collecter(racine, DEPUIS_NS, charge)
    assert [c.name for c in lectures] == ["s3.jsonl"]
    assert comptes["caches"] == 3


def test_cache_fiche_au_mauvais_type(tmp_path):
    racine = racine_de_quatre(tmp_path / "sessions")
    _, cache, _ = consommation.collecter(racine, DEPUIS_NS, {})
    mauvaises = {
        "p/s1.jsonl": {**cache["p/s1.jsonl"], "taille": True},
        "p/s2.jsonl": {**cache["p/s2.jsonl"], "tours": [["x", "m", 1, 2, 3]]},
        "q/s3.jsonl": {**cache["q/s3.jsonl"], "role": "autre"},
        "p/s1/subagents/agent-a1.jsonl": {**cache["p/s1/subagents/agent-a1.jsonl"], "agent": 3},
    }
    chemin = tmp_path / "cache.json"
    chemin.write_text(json.dumps(_entete(racine, fiches=mauvaises)), encoding="utf-8")
    assert consommation.charger_cache(chemin, racine) == ({}, None)


def test_cache_outils_et_lancements_mal_formes(tmp_path):
    racine = racine_de_quatre(tmp_path / "sessions")
    _, cache, _ = consommation.collecter(racine, DEPUIS_NS, {})
    fiche = cache["p/s1.jsonl"]
    assert consommation.fiche_valide(fiche) is True
    for cle, mauvais in (
        ("outils", [[QUAND, "Read"]]),
        ("outils", [[QUAND, "Read", 3]]),
        ("outils", "Read"),
        ("lancements", [[QUAND, "Explore"]]),
        ("lancements", [[QUAND, "Explore", 3]]),
        ("lancements", "Explore"),
    ):
        assert consommation.fiche_valide({**fiche, cle: mauvais}) is False, (cle, mauvais)


def test_cache_meme_racine_relative_ou_absolue(tmp_path, monkeypatch):
    racine = tmp_path / "racine"
    racine.mkdir()
    monkeypatch.chdir(tmp_path)
    chemin = tmp_path / "cache.json"
    assert consommation.ecrire_cache(chemin, Path("racine"), {}) is True
    assert consommation.charger_cache(chemin, racine) == ({}, None)
    assert consommation.ecrire_cache(chemin, racine, {}) is True
    assert consommation.charger_cache(chemin, Path("racine")) == ({}, None)


def test_cache_aller_retour(tmp_path):
    racine = racine_de_quatre(tmp_path / "sessions")
    ecrire(racine, "p/s5.jsonl", [tour("m9", blocs=[outil("t1", "Bash", {"command": "ls -la"})])])
    date(racine / "p" / "s5.jsonl", MAINTENANT_NS)
    _, cache, _ = consommation.collecter(racine, DEPUIS_NS, {})
    chemin = tmp_path / "cache.json"
    assert consommation.ecrire_cache(chemin, racine, cache) is True
    brut = chemin.read_bytes()
    assert brut.endswith(b"\n")
    assert b"\r" not in brut
    assert MARQUEUR.encode("utf-8") not in brut
    contenu = json.loads(brut.decode("utf-8"))
    assert contenu["version"] == 3
    assert contenu["racine"] == str(racine)
    assert consommation.charger_cache(chemin, racine) == (cache, None)


def test_cache_dossier_cree(tmp_path):
    chemin = tmp_path / "a" / "b" / "c.json"
    assert consommation.ecrire_cache(chemin, tmp_path, {}) is True
    assert chemin.is_file()


def test_cache_remplacement_refuse(tmp_path, monkeypatch):
    def refuse(*_args, **_kw):
        raise PermissionError("cible ouverte ailleurs")

    monkeypatch.setattr(os, "replace", refuse)
    dossier = tmp_path / "cache"
    assert consommation.ecrire_cache(dossier / "c.json", tmp_path, {}) is False
    assert list(dossier.iterdir()) == []


def test_cache_interruption_retire_le_temporaire(tmp_path, monkeypatch):
    def interrompt(*_args, **_kw):
        raise KeyboardInterrupt

    monkeypatch.setattr(os, "replace", interrompt)
    dossier = tmp_path / "cache"
    with pytest.raises(KeyboardInterrupt):
        consommation.ecrire_cache(dossier / "c.json", tmp_path, {})
    assert list(dossier.iterdir()) == []


def test_cache_parent_fichier(tmp_path):
    (tmp_path / "f").write_text("x", encoding="utf-8")
    assert consommation.ecrire_cache(tmp_path / "f" / "c.json", tmp_path, {}) is False


@pytest.mark.parametrize(
    "windows, avec_local, xdg, attendu",
    [
        (True, True, None, "local"),
        (True, False, None, "defaut"),
        (False, False, "rel", "defaut"),
        (False, False, "absolu", "xdg"),
        (False, True, None, "defaut"),
    ],
)
def test_chemin_du_cache(tmp_path, windows, avec_local, xdg, attendu):
    absolu = str(tmp_path)
    environ = {}
    if avec_local:
        environ["LOCALAPPDATA"] = absolu
    if xdg is not None:
        environ["XDG_CACHE_HOME"] = absolu if xdg == "absolu" else "rel"
    fin = Path("modele-projet") / "consommation-cache.json"
    attendu = {
        "local": Path(absolu) / fin,
        "xdg": Path(absolu) / fin,
        "defaut": Path.home() / ".cache" / fin,
    }[attendu]
    assert consommation.chemin_du_cache(environ, windows) == attendu


def test_dans_un_depot(tmp_path, monkeypatch):
    if any((p / ".git").exists() for p in [tmp_path, *tmp_path.parents]):
        pytest.skip("tmp_path est dans un dépôt git")
    assert consommation.dans_un_depot(tmp_path / "c.json") is False
    (tmp_path / "d1" / ".git").mkdir(parents=True)
    assert consommation.dans_un_depot(tmp_path / "d1" / "sous" / "c.json") is True
    (tmp_path / "d2").mkdir()
    (tmp_path / "d2" / ".git").write_text("gitdir: ailleurs\n", encoding="utf-8")
    assert consommation.dans_un_depot(tmp_path / "d2" / "c.json") is True
    monkeypatch.chdir(tmp_path / "d1")
    assert consommation.dans_un_depot(Path("x.json")) is True
    # un chemin relatif se juge sur ses parents absolus, non sur « . »
    (tmp_path / "d1" / "sous").mkdir()
    monkeypatch.chdir(tmp_path / "d1" / "sous")
    assert consommation.dans_un_depot(Path("x.json")) is True


# --- Le rapport : le poids, les rôles, les projets, les tailles de contexte ---

DEPUIS = "2026-11-15T12:00:00"
VEILLE = "2026-11-14T10:00:00.000Z"
COEFFICIENTS = (1, 5, 1.25, 0.1)
ATTENTES = "appels d'attente (Monitor, sleep, timeout, until)"
POIDS = "poids (une approximation : ni la formule du quota, ni le prix des modèles)"
TITRE_MOTS = "## Premier mot des commandes (Bash, PowerShell)"


def fiches_de(tmp_path, fichiers):
    return [fiche_de(tmp_path, lignes, relatif) for relatif, lignes in fichiers.items()]


def rapport_de(tmp_path, fichiers, coefficients=COEFFICIENTS, lourdes=12):
    return consommation.rapport(fiches_de(tmp_path, fichiers), DEPUIS, coefficients, lourdes)


def une_ligne(lignes, debut):
    trouvees = [ligne for ligne in lignes if ligne.startswith(debut)]
    assert len(trouvees) == 1, (debut, trouvees)
    return trouvees[0]


def test_fenetre_sur_la_date_du_tour(tmp_path):
    lignes = rapport_de(
        tmp_path,
        {
            "p/s1.jsonl": [
                tour("m1", entree=1, quand="2026-11-15T11:59:59.999Z"),
                tour("m2", entree=1, quand="2026-11-15T12:00:00.000Z"),
            ]
        },
    )
    assert "session principale : 100 % du poids, 1 tours, 1 sessions" in lignes


def test_poids_et_coefficients(tmp_path):
    t = [QUAND, "m", 1000, 100, 200, 10000]
    assert consommation.poids(t, (1, 5, 1.25, 0.1)) == 2750
    assert consommation.poids(t, (2, 1, 0, 0)) == 2100
    fichiers = {"p/s1.jsonl": [tour("m1", entree=1000, sortie=100, ecriture=200, lecture=10000)]}
    assert (
        POIDS + " = 1 × entrée + 5 × sortie + 1,25 × écriture du cache + 0,1 × lecture du cache"
        in rapport_de(tmp_path, fichiers)
    )
    assert (
        POIDS + " = 2 × entrée + 1 × sortie + 0 × écriture du cache + 0 × lecture du cache"
        in rapport_de(tmp_path, fichiers, coefficients=(2, 1, 0, 0))
    )


def test_composition(tmp_path):
    lignes = rapport_de(
        tmp_path,
        {"p/s1.jsonl": [tour("m1", entree=1000, sortie=100, ecriture=200, lecture=10000)]},
    )
    assert (
        "composition : entrée 36 %, sortie 18 %, écriture du cache 9 %, lecture du cache 36 % ;"
        " poids total 2 750" in lignes
    )


def test_par_role(tmp_path):
    lignes = rapport_de(
        tmp_path,
        {
            "p/s1.jsonl": [tour("m1", modele="claude-opus-5-5", entree=3000)],
            "p/s1/subagents/agent-a1.jsonl": [tour("m2", entree=1000, sidechain=True)],
            "p/s1/subagents/workflows/wf_1/agent-a2.jsonl": [
                tour("m3", entree=1000, sidechain=True)
            ],
        },
    )
    principal = lignes.index("session principale : 60 % du poids, 1 tours, 1 sessions")
    attendu = (
        "agent : 40 % du poids, 2 tours, 2 agents, dont 1 de workflow ;"
        " tours par agent : médiane 1, max 1"
    )
    agent = lignes.index(attendu)
    assert lignes[principal + 1] == "  modèles : claude-opus-5-5 100 % (1 tours)"
    assert lignes[agent + 1] == "  modèles : claude-sonnet-5-5 100 % (2 tours)"
    assert lignes[principal + 2].startswith("  contexte du tour : ")
    assert lignes[agent + 2].startswith("  contexte du tour : ")


def test_tours_par_agent(tmp_path):
    lignes = rapport_de(
        tmp_path,
        {
            "p/s1/subagents/agent-a1.jsonl": petits_tours(1, sidechain=True),
            "p/s1/subagents/agent-a2.jsonl": petits_tours(3, sidechain=True),
        },
    )
    assert "tours par agent : médiane 1, max 3" in une_ligne(lignes, "agent : ")


def tranches(lignes):
    ligne = next(x for x in lignes if x.startswith("  contexte du tour : "))
    return [int(n) for n in re.findall(r"\((\d+)\)", ligne)]


def test_tranches_de_contexte(tmp_path):
    contextes = [49999, 50000, 149999, 150000, 299999, 300000, 499999, 500000]
    lignes = rapport_de(
        tmp_path,
        {"p/s1.jsonl": [tour(f"m{i}", lecture=c) for i, c in enumerate(contextes)]},
    )
    assert tranches(lignes) == [1, 2, 2, 2, 1]


def test_tranches_part_du_poids(tmp_path):
    lignes = rapport_de(
        tmp_path, {"p/s1.jsonl": [tour("m1", lecture=40000), tour("m2", lecture=160000)]}
    )
    assert (
        "  contexte du tour : < 50 k 20 % (1), 50-150 k 0 % (0), 150-300 k 80 % (1),"
        " 300-500 k 0 % (0), >= 500 k 0 % (0)" in lignes
    )


def test_par_projet(tmp_path):
    lignes = rapport_de(
        tmp_path,
        {
            "a/s1.jsonl": [tour("m1", lecture=150000), tour("m2", lecture=150001)],
            "a/s1/subagents/agent-a1.jsonl": [tour("m3", lecture=10000, sidechain=True)],
            "b/s1.jsonl": [tour("m4", entree=1000)],
        },
    )
    a = (
        "a : 97 % du poids, 1 sessions, 1 agents, 3 tours, agents 3 %, contexte moyen 103 k,"
        " 1 tours au-delà de 150 k"
    )
    b = (
        "b : 3 % du poids, 1 sessions, 0 agents, 1 tours, agents 0 %, contexte moyen 1 k,"
        " 0 tours au-delà de 150 k"
    )
    assert a in lignes
    assert b in lignes
    assert lignes.index(a) < lignes.index(b)


def quatre_agents():
    return {
        f"p/s1/subagents/agent-a{i}.jsonl": [tour(f"m{i}", lecture=10000 * i, sidechain=True)]
        for i in (1, 2, 3, 4)
    }


def test_premier_tour_des_agents(tmp_path):
    lignes = rapport_de(tmp_path, quatre_agents())
    assert "p : 4 agents, min 10 k, médiane 20 k, 9e décile 40 k" in lignes
    assert "tous : 4 agents, min 10 k, médiane 20 k, 9e décile 40 k" in lignes


def test_le_premier_tour_n_est_pas_le_plus_gros(tmp_path):
    fichiers = {
        "p/s1/subagents/agent-a1.jsonl": [
            tour("m1", lecture=10000, sidechain=True),
            tour("m2", lecture=90000, sidechain=True),
        ]
    }
    lignes = rapport_de(tmp_path, fichiers)
    assert "p : 1 agents, min 10 k, médiane 10 k, 9e décile 10 k" in lignes
    assert "tous : 1 agents, min 10 k, médiane 10 k, 9e décile 10 k" in lignes
    assert alertes_de(tmp_path / "x", fichiers) == AUCUNE


def test_agent_a_cheval_sur_la_fenetre_rapport(tmp_path):
    fichiers = quatre_agents()
    fichiers["p/s1/subagents/agent-a5.jsonl"] = [
        tour("m5", lecture=90000, quand=VEILLE, sidechain=True),
        tour("m6", lecture=5000, sidechain=True),
        tour("m7", lecture=5000, sidechain=True),
    ]
    lignes = rapport_de(tmp_path, fichiers)
    assert "p : 4 agents, min 10 k, médiane 20 k, 9e décile 40 k" in lignes
    assert "tous : 4 agents, min 10 k, médiane 20 k, 9e décile 40 k" in lignes
    assert " du poids, 6 tours, 5 agents, " in une_ligne(lignes, "agent : ")


@pytest.mark.parametrize(
    "valeurs, attendu",
    [
        ([1, 2, 3, 4], (1, 2, 4)),
        ([4, 1, 3, 2], (1, 2, 4)),
        ([10], (10, 10, 10)),
        ([1, 2, 3], (1, 2, 3)),
        ([1, 2, 3, 4, 5], (1, 3, 5)),
        (list(range(1, 11)), (1, 5, 9)),
        ([7, 3, 10, 1, 9, 2, 8, 4, 6, 5], (1, 5, 9)),
    ],
)
def test_rangs(valeurs, attendu):
    assert consommation.rangs(valeurs) == attendu


def test_lancements(tmp_path):
    lignes = rapport_de(
        tmp_path,
        {
            "p/s1.jsonl": [
                tour(
                    "m1",
                    blocs=[
                        outil("t1", "Agent", {"subagent_type": "Explore", "model": "sonnet"}),
                        outil("t2", "Agent", {"subagent_type": "Explore", "model": "sonnet"}),
                        outil("t3", "Task", {}),
                    ],
                ),
                tour(
                    "m2",
                    quand=VEILLE,
                    blocs=[outil("t4", "Agent", {"subagent_type": "Plan", "model": "opus"})],
                ),
            ]
        },
    )
    deux = "2 : type Explore, modèle demandé sonnet"
    un = "1 : type (aucun), modèle demandé (non dit)"
    assert lignes.index(deux) < lignes.index(un)
    assert "sans modèle demandé : 1 sur 3" in lignes
    assert not any("type Plan" in ligne for ligne in lignes)


def test_outils_et_premier_mot(tmp_path):
    lignes = rapport_de(
        tmp_path,
        {
            "p/s1.jsonl": [
                tour("m1", blocs=[outil("t1", "Bash", {"command": "git status"})]),
                tour("m2", blocs=[outil("t2", "Bash", {"command": "git status"})]),
                tour(
                    "m3",
                    blocs=[
                        outil("t3", "PowerShell", {"command": "Get-ChildItem x"}),
                        outil("t4", "Read", {}),
                        outil("t5", "mcp__srv__lire", {}),
                        outil("t6", "mcp__srv__ecrire", {}),
                    ],
                ),
                # un tour d'avant la fenêtre : ses appels ne comptent pas
                tour(
                    "m4",
                    quand=VEILLE,
                    blocs=[
                        outil("t7", "Bash", {"command": "git status"}),
                        outil("t8", "Monitor", {}),
                    ],
                ),
            ]
        },
    )
    mots = lignes.index(TITRE_MOTS)
    outils, apres = lignes[:mots], lignes[mots:]
    for ligne in ("Bash : 2", "mcp__srv : 2", "PowerShell : 1", "Read : 1"):
        assert ligne in outils
    for ligne in ("git : 2", "Get-ChildItem : 1", ATTENTES + " : 0"):
        assert ligne in apres
    assert "Read : 1" not in apres


def test_appels_d_attente(tmp_path):
    lignes = rapport_de(
        tmp_path,
        {
            "p/s1.jsonl": [
                tour(
                    "m1",
                    blocs=[
                        outil("t1", "Monitor", {}),
                        outil("t2", "Bash", {"command": "sleep 5"}),
                        outil("t3", "Bash", {"command": "timeout 3 x"}),
                        outil("t4", "Bash", {"command": "until x; do"}),
                        outil("t5", "Bash", {"command": "sleepy"}),
                        outil("t6", "PowerShell", {"command": "Start-Sleep 1"}),
                    ],
                )
            ]
        },
    )
    assert ATTENTES + " : 4" in lignes


def test_est_attente():
    assert consommation.est_attente([QUAND, "Monitor", ""]) is True
    assert consommation.est_attente([QUAND, "PowerShell", "timeout"]) is True
    assert consommation.est_attente([QUAND, "Read", "sleep"]) is False
    assert consommation.est_attente([QUAND, "Bash", "sleepy"]) is False


def test_sections_vides(tmp_path):
    lignes = rapport_de(tmp_path, {"p/s1.jsonl": [tour("m1", entree=10)]})
    assert "agent : aucun dans la fenêtre" in lignes
    assert "aucun agent dans la fenêtre" in lignes
    assert "aucun lancement dans la fenêtre" in lignes
    assert lignes.count("aucun appel d'outil dans la fenêtre") == 2
    assert tranches(lignes) == [1, 0, 0, 0, 0]


def test_outils_sans_commande(tmp_path):
    lignes = rapport_de(tmp_path, {"p/s1.jsonl": [tour("m1", blocs=[outil("t1", "Read", {})])]})
    assert lignes[lignes.index("## Outils (appels)") + 1] == "Read : 1"
    mots = lignes.index(TITRE_MOTS)
    assert lignes[mots + 1] == "aucune commande Bash ou PowerShell dans la fenêtre"
    assert lignes[mots + 2] == ATTENTES + " : 0"
    assert "aucun appel d'outil dans la fenêtre" not in lignes


def test_les_plus_lourdes(tmp_path):
    fichiers = {f"p/s{i}.jsonl": [tour(f"m{i}", entree=1000 * (i + 1))] for i in range(14)}
    lignes = rapport_de(tmp_path, fichiers)
    apres = lignes[lignes.index("## Les 12 plus lourdes") + 1 :]
    assert len(apres) == 12
    assert apres[0] == "14 000 | p | principale | 1 tours | 2026-11-28 | s13"
    trois = rapport_de(tmp_path, fichiers, lourdes=3)
    apres = trois[trois.index("## Les 3 plus lourdes") + 1 :]
    assert len(apres) == 3
    assert apres[2] == "12 000 | p | principale | 1 tours | 2026-11-28 | s11"


def test_par_modele(tmp_path):
    lignes = rapport_de(
        tmp_path,
        {
            "p/s1.jsonl": [
                tour("m1", modele="claude-opus-5-5", entree=1000),
                tour("m2", modele="claude-sonnet-5-5", entree=3000),
            ]
        },
    )
    debut = lignes.index("## Par modèle")
    assert lignes[debut + 1 : debut + 3] == [
        "claude-sonnet-5-5 : 75 % du poids, 1 tours",
        "claude-opus-5-5 : 25 % du poids, 1 tours",
    ]


TITRE_WORKFLOW = "## Agents de workflow (modèle demandé, lu dans leurs métadonnées)"
WORKFLOW = "p/s1/subagents/workflows/wf_1/agent-{}.jsonl"


def meta(relatif_jsonl, contenu, racine):
    """Écrit le `.meta.json` voisin d'un agent : un `dict` en JSON, des `bytes` tels quels."""
    chemin = Path(racine, *relatif_jsonl.removesuffix(".jsonl").split("/")).with_suffix(
        ".meta.json"
    )
    chemin.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(contenu, (dict, list)):
        contenu = json.dumps(contenu).encode("utf-8")
    chemin.write_bytes(contenu)


def test_agents_de_workflow(tmp_path):
    lignes = rapport_de(
        tmp_path,
        {
            WORKFLOW.format("a1"): [tour("m1", entree=1, sidechain=True)],
            "p/s1/subagents/agent-a2.jsonl": [tour("m2", entree=1, sidechain=True)],
        },
    )
    debut = lignes.index(TITRE_WORKFLOW)
    assert lignes[debut + 1 : debut + 3] == [
        "1 : modèle demandé (non dit)",
        "sans modèle demandé : 1 sur 1",
    ]
    assert any("2 agents, dont 1 de workflow" in ligne for ligne in lignes)
    assert not any("n'est pas lu" in ligne for ligne in lignes)


def test_modele_demande_des_agents_de_workflow(tmp_path):
    fichiers = {
        WORKFLOW.format(f"a{i}"): [tour(f"m{i}", entree=1, sidechain=True)] for i in range(5)
    }
    fiches = []
    for i, (relatif, lignes) in enumerate(fichiers.items()):
        chemin = ecrire(tmp_path, relatif, lignes)
        contenu = [
            {"model": "sonnet"},
            {"model": "claude-opus-5-5"},
            {},
            None,
            {"model": [1]},
        ][i]
        if contenu is not None:
            meta(relatif, contenu, tmp_path)
        fiches.append(consommation.lire_fichier(chemin, tmp_path))
    assert [f["demande"] for f in fiches] == [
        "sonnet",
        "claude-opus-5-5",
        "(non dit)",
        "(non dit)",
        "(illisible)",
    ]
    lignes = consommation.rapport(fiches, DEPUIS, COEFFICIENTS, 12)
    debut = lignes.index(TITRE_WORKFLOW)
    assert lignes[debut : debut + 6] == [
        TITRE_WORKFLOW,
        "2 : modèle demandé (non dit)",
        "1 : modèle demandé (illisible)",
        "1 : modèle demandé claude-opus-5-5",
        "1 : modèle demandé sonnet",
        "sans modèle demandé : 2 sur 5",
    ]


def test_meta_des_autres_agents_non_lue(tmp_path):
    relatif = "p/s1/subagents/agent-a1.jsonl"
    meta(relatif, {"model": "haiku"}, tmp_path)
    fiche = fiche_de(tmp_path, [tour("m1", entree=1, sidechain=True)], relatif)
    assert fiche["demande"] is None
    meta("p/s2.jsonl", {"model": "haiku"}, tmp_path)
    assert fiche_de(tmp_path, [tour("m1", entree=1)], "p/s2.jsonl")["demande"] is None
    lignes = consommation.rapport([fiche], DEPUIS, COEFFICIENTS, 12)
    assert lignes[lignes.index(TITRE_WORKFLOW) + 1] == "aucun agent de workflow dans la fenêtre"


def test_agent_de_workflow_hors_de_la_fenetre(tmp_path):
    # tous ses tours précèdent `DEPUIS` : il n'entre pas dans la section, même avec un modèle demandé
    fiches = []
    for relatif, lignes in {
        WORKFLOW.format("a1"): [tour("m1", entree=1, sidechain=True, quand=VEILLE)],
        "p/s2.jsonl": [tour("m2", entree=1)],
    }.items():
        if "workflows" in relatif:
            meta(relatif, {"model": "sonnet"}, tmp_path)
        fiches.append(fiche_de(tmp_path, lignes, relatif))
    assert fiches[0]["demande"] == "sonnet"
    lignes = consommation.rapport(fiches, DEPUIS, COEFFICIENTS, 12)
    assert lignes[lignes.index(TITRE_WORKFLOW) + 1] == "aucun agent de workflow dans la fenêtre"


def test_meta_sans_contenu(tmp_path):
    relatif = WORKFLOW.format("a1")
    meta(relatif, {"description": MARQUEUR, "model": MARQUEUR + " avec des espaces"}, tmp_path)
    fiche = fiche_de(tmp_path, [tour("m1", entree=1, sidechain=True)], relatif)
    assert fiche["demande"] == "(illisible)"
    lignes = consommation.rapport([fiche], DEPUIS, COEFFICIENTS, 12)
    assert "1 : modèle demandé (illisible)" in lignes
    assert MARQUEUR not in chr(10).join(lignes)
    assert MARQUEUR not in json.dumps(fiche)


@pytest.mark.parametrize(
    "contenu",
    [
        bytes([255, 254]) + '{"model":"sonnet"}'.encode("utf-16-le"),
        b"[" * 100000,
        bytes([255]) + b"{}",
        b'{"model":42}',
        b'{"model":null}',
        b'{"model":""}',
        b"",
        b'"sonnet"',
        b"[1]",
    ],
    ids=[
        "utf16",
        "imbrication",
        "octet-invalide",
        "nombre",
        "null",
        "vide",
        "fichier-vide",
        "texte",
        "liste",
    ],
)
def test_meta_illisible_ne_remonte_pas(tmp_path, contenu):
    relatif = WORKFLOW.format("a1")
    meta(relatif, contenu, tmp_path)
    fiche = fiche_de(
        tmp_path,
        [tour("m1", entree=1, sidechain=True), tour("m2", entree=1, sidechain=True)],
        relatif,
    )
    assert fiche["demande"] == "(illisible)"
    assert len(fiche["tours"]) == 2


def test_meta_est_un_dossier_ne_remonte_pas(tmp_path):
    relatif = WORKFLOW.format("a1")
    (tmp_path / "p/s1/subagents/workflows/wf_1/agent-a1.meta.json").mkdir(parents=True)
    fiche = fiche_de(tmp_path, [tour("m1", entree=1, sidechain=True)], relatif)
    assert fiche["demande"] == "(illisible)"


def test_demande_entre_dans_le_cache(tmp_path):
    relatif = WORKFLOW.format("a1")
    meta(relatif, {"model": "sonnet"}, tmp_path)
    date(ecrire(tmp_path, relatif, [tour("m1", entree=1, sidechain=True)]), MAINTENANT_NS)
    _, cache, _ = consommation.collecter(tmp_path, DEPUIS_NS, {})
    cle = relatif
    assert cache[cle]["demande"] == "sonnet"
    assert consommation.fiche_valide(cache[cle])
    assert not consommation.fiche_valide({**cache[cle], "demande": None})
    assert not consommation.fiche_valide({**cache[cle], "demande": 3})
    sans = {k: v for k, v in cache[cle].items() if k != "demande"}
    assert not consommation.fiche_valide(sans)


@pytest.mark.parametrize(
    "relatif, attendu",
    [
        ("workflows/s1/subagents/agent-a1.jsonl", False),
        ("workflows/s1.jsonl", False),
        ("p/s1/subagents/workflows/wf_x/agent-a2.jsonl", True),
        ("p/s1/subagents/agent-a3.jsonl", False),
        ("p/agent-a4.jsonl", False),
    ],
)
def test_drapeau_workflow_apres_subagents(tmp_path, relatif, attendu):
    fiche = fiche_de(tmp_path, [tour("m1")], relatif=relatif)
    assert fiche["workflow"] is attendu


def test_dernier_jour_des_plus_lourdes(tmp_path):
    lignes = rapport_de(
        tmp_path,
        {
            "p/s1.jsonl": [
                tour("m1", entree=1000, quand="2026-11-20T10:00:00.000Z"),
                tour("m2", entree=1000, quand="2026-11-25T10:00:00.000Z"),
                tour("m3", entree=1000, quand="2026-11-22T10:00:00.000Z"),
            ]
        },
    )
    assert "3 000 | p | principale | 3 tours | 2026-11-25 | s1" in lignes


def test_identifiant_coupe_a_huit_caracteres(tmp_path):
    lignes = rapport_de(
        tmp_path,
        {
            "p/abcdefghijkl.jsonl": [tour("m1", entree=1000)],
            "p/abcdefghijkl/subagents/agent-ABCDEFGHIJKL.jsonl": [
                tour("m2", entree=500, sidechain=True)
            ],
        },
    )
    assert "1 000 | p | principale | 1 tours | 2026-11-28 | abcdefgh" in lignes
    assert "500 | p | agent | 1 tours | 2026-11-28 | abcdefgh/ABCDEFGH" in lignes


def test_agents_seuls_sans_session_principale(tmp_path):
    lignes = rapport_de(tmp_path, {AGENT: [tour("m1", entree=1, sidechain=True)]})
    assert "session principale : aucune dans la fenêtre" in lignes


def test_limite_de_vingt_outils(tmp_path):
    blocs = [outil(f"t{i}", f"Out{i:02d}", {}) for i in range(1, 22)]
    lignes = rapport_de(tmp_path, {"p/s1.jsonl": [tour("m1", blocs=blocs)]})
    debut = lignes.index("## Outils (appels)")
    assert lignes[debut + 1 : lignes.index(TITRE_MOTS)] == [f"Out{i:02d} : 1" for i in range(1, 21)]


def test_limite_de_vingt_cinq_mots(tmp_path):
    blocs = [outil(f"t{i}", "Bash", {"command": f"w{i:02d}"}) for i in range(1, 27)]
    lignes = rapport_de(tmp_path, {"p/s1.jsonl": [tour("m1", blocs=blocs)]})
    debut = lignes.index(TITRE_MOTS)
    fin = lignes.index(ATTENTES + " : 0")
    assert lignes[debut + 1 : fin] == [f"w{i:02d} : 1" for i in range(1, 26)]


def test_lancement_et_premier_tour_a_la_borne(tmp_path):
    pile = DEPUIS + ".000Z"
    agent = [tour("m2", lecture=70000, quand=pile, sidechain=True)]
    lignes = rapport_de(
        tmp_path,
        {
            "p/s1.jsonl": [
                tour(
                    "m1",
                    quand=pile,
                    blocs=[outil("t1", "Agent", {"subagent_type": "Explore", "model": "sonnet"})],
                )
            ],
            AGENT: agent,
        },
    )
    assert "1 : type Explore, modèle demandé sonnet" in lignes
    assert "tous : 1 agents, min 70 k, médiane 70 k, 9e décile 70 k" in lignes
    alerte, n = alertes_de(tmp_path, {AGENT: agent})
    assert n == 1
    assert "alerte : p s1/a1 : agent parti de 70 000 jetons (seuil 60 000)" in alerte


def test_pourcent_et_nombre():
    assert consommation.pourcent(1, 8) == 13
    assert consommation.pourcent(1, 0) == 0
    assert consommation.nombre(2.5) == "3"
    assert consommation.nombre(1234567) == "1 234 567"
    assert consommation.nombre(999.4) == "999"


def test_aucun_tour_dans_la_fenetre(tmp_path):
    avant = {"p/s1.jsonl": [tour("m1", entree=5, quand=VEILLE)]}
    assert rapport_de(tmp_path, avant) == ["aucun tour dans la fenêtre"]
    assert consommation.rapport([], DEPUIS, COEFFICIENTS, 12) == ["aucun tour dans la fenêtre"]


# --- Les alertes (P11) ---

SEUILS = consommation.Seuils()
AUCUNE = (["## Alertes", "aucune alerte"], 0)
AGENT = "p/s1/subagents/agent-a1.jsonl"


def alertes_de(tmp_path, fichiers, seuils=SEUILS):
    return consommation.alertes(fiches_de(tmp_path, fichiers), DEPUIS, seuils)


def petits_tours(n, **reste):
    return [tour(f"m{i}", entree=1, **reste) for i in range(n)]


def attentes(de_chaque, en_plus=(), quand=QUAND):
    """Un tour dont les blocs font `de_chaque` appels de chacune des quatre sortes d'attente, puis
    les commandes `Bash` de `en_plus`."""
    sortes = [
        ("Monitor", {}),
        ("Bash", {"command": "sleep 1"}),
        ("Bash", {"command": "timeout 3 x"}),
        ("PowerShell", {"command": "until x; do"}),
    ]
    blocs = [
        outil(f"t{i}-{j}", nom, entree)
        for i, (nom, entree) in enumerate(sortes)
        for j in range(de_chaque)
    ]
    blocs += [outil(f"e{k}", "Bash", {"command": c}) for k, c in enumerate(en_plus)]
    return [tour("m1", blocs=blocs, quand=quand)]


def test_alerte_premier_tour(tmp_path):
    assert alertes_de(tmp_path, {AGENT: [tour("m1", entree=60000)]}) == AUCUNE
    lignes, n = alertes_de(tmp_path, {AGENT: [tour("m1", entree=40000, ecriture=20001)]})
    assert n == 1
    assert lignes == [
        "## Alertes",
        "agent parti de plus de 60 000 jetons : 1",
        "alerte : p s1/a1 : agent parti de 60 001 jetons (seuil 60 000)",
        "1 alertes",
    ]


def test_alerte_tours_agent(tmp_path):
    assert alertes_de(tmp_path, {AGENT: petits_tours(80)}) == AUCUNE
    lignes, n = alertes_de(tmp_path, {AGENT: petits_tours(81)})
    assert n == 1
    assert lignes[1:3] == [
        "agent de plus de 80 tours : 1",
        "alerte : p s1/a1 : agent de 81 tours (seuil 80)",
    ]


def test_alerte_contexte(tmp_path):
    assert alertes_de(tmp_path, {"p/s1.jsonl": [tour("m1", entree=300000)]}) == AUCUNE
    fichiers = {
        "p/s1.jsonl": [
            tour("m1", entree=300000),
            tour("m2", entree=100000, ecriture=100000, lecture=100001),
            tour("m3", lecture=400000),
        ]
    }
    lignes, n = alertes_de(tmp_path, fichiers)
    assert n == 1
    assert lignes[1:3] == [
        "session à un tour de plus de 300 000 jetons de contexte : 1",
        "alerte : p s1 : 2 tours au-delà de 300 000 jetons de contexte, le plus gros à 400 000",
    ]
    # un agent aussi
    lignes, _ = alertes_de(tmp_path / "x", {AGENT: [tour("m1", entree=300001)]})
    assert any(ligne.startswith("alerte : p s1/a1 : 1 tours au-delà") for ligne in lignes)
    # un identifiant qui n'est pas sûr s'affiche `?`
    lignes, _ = alertes_de(tmp_path / "y", {"p/sé1.jsonl": [tour("m1", entree=300001)]})
    assert (
        "alerte : p ? : 1 tours au-delà de 300 000 jetons de contexte, le plus gros à 300 001"
    ) in lignes


def test_alerte_agent_sur_opus(tmp_path):
    fichiers = {
        AGENT: [
            tour("m1", modele="claude-opus-5-5"),
            tour("m2", modele="claude-sonnet-5-5"),
            tour("m3", modele="claude-opus-5-5"),
            tour("m4", modele="claude-opus-5-5"),
        ]
    }
    lignes, n = alertes_de(tmp_path, fichiers)
    assert n == 1
    assert lignes[1:3] == [
        "agent sur un modèle « opus » : 1",
        "alerte : p s1/a1 : agent sur claude-opus-5-5 (3 tours)",
    ]
    principale = {"p/s1.jsonl": [tour("m1", modele="claude-opus-5-5")]}
    assert alertes_de(tmp_path / "x", principale) == AUCUNE
    lignes, _ = alertes_de(tmp_path, fichiers, SEUILS._replace(modele="sonnet"))
    assert lignes[1:3] == [
        "agent sur un modèle « sonnet » : 1",
        "alerte : p s1/a1 : agent sur claude-sonnet-5-5 (1 tours)",
    ]
    majuscules = {AGENT: [tour("m1", modele="CLAUDE-OPUS-X")]}
    lignes, _ = alertes_de(tmp_path / "y", majuscules)
    assert "alerte : p s1/a1 : agent sur CLAUDE-OPUS-X (1 tours)" in lignes


def test_alerte_attentes(tmp_path):
    # vingt appels d'attente, et trois commandes qui n'en sont pas : rien
    neutres = ("Start-Sleep 1", "sleepy", "sleepy 2")
    assert alertes_de(tmp_path, {"p/s1.jsonl": attentes(5, neutres)}) == AUCUNE
    lignes, n = alertes_de(tmp_path, {"p/s1.jsonl": attentes(5, ("sleep 9", *neutres))})
    assert n == 1
    assert lignes[1:3] == [
        "session de plus de 20 appels d'attente : 1",
        "alerte : p s1 : 21 appels d'attente (seuil 20)",
    ]
    # un agent aussi
    assert alertes_de(tmp_path / "x", {AGENT: attentes(6)})[1] == 1


def test_alerte_tours_principal(tmp_path):
    assert alertes_de(tmp_path, {"p/s1.jsonl": petits_tours(2000)}) == AUCUNE
    lignes, n = alertes_de(tmp_path, {"p/s1.jsonl": petits_tours(2001)})
    assert n == 1
    assert lignes[1:3] == [
        "session principale de plus de 2 000 tours : 1",
        "alerte : p s1 : session principale de 2 001 tours (seuil 2 000)",
    ]
    # un agent de 2 001 tours n'est pas une session principale
    lignes, _ = alertes_de(tmp_path / "x", {AGENT: petits_tours(2001)})
    assert not any("session principale" in ligne for ligne in lignes)


def test_agent_a_cheval_sur_la_fenetre_alerte(tmp_path):
    # le premier tour du fichier précède la fenêtre : l'alerte du premier tour ne le prend pas, ni
    # le tour suivant, qui est dans la fenêtre
    fichiers = {AGENT: [tour("m1", entree=90000, quand=VEILLE), tour("m2", entree=90000)]}
    assert alertes_de(tmp_path, fichiers) == AUCUNE


def test_alertes_hors_fenetre(tmp_path):
    fichiers = {
        "p/s1.jsonl": [
            tour("m0", entree=400000, quand=VEILLE),
            *attentes(5, ("sleep 9",), quand=VEILLE),
        ],
        AGENT: [
            tour(f"m{i}", modele="claude-opus-5-5", entree=90000, quand=VEILLE) for i in range(100)
        ],
    }
    assert alertes_de(tmp_path, fichiers) == AUCUNE


def test_ordre_des_alertes(tmp_path):
    fichiers = {
        "p/s1.jsonl": [tour("m1", entree=400000)],
        "q/s2.jsonl": [tour("m1", entree=500000)],
        "p/s1/subagents/agent-a1.jsonl": [tour("m1", entree=70000)],
        "p/s1/subagents/agent-a2.jsonl": [tour("m1", entree=90000)],
        "p/s1/subagents/agent-a3.jsonl": petits_tours(81),
    }
    lignes, n = alertes_de(tmp_path, fichiers)
    assert n == 5
    assert lignes == [
        "## Alertes",
        "agent parti de plus de 60 000 jetons : 2",
        "agent de plus de 80 tours : 1",
        "session à un tour de plus de 300 000 jetons de contexte : 2",
        "alerte : p s1/a2 : agent parti de 90 000 jetons (seuil 60 000)",
        "alerte : p s1/a1 : agent parti de 70 000 jetons (seuil 60 000)",
        "alerte : p s1/a3 : agent de 81 tours (seuil 80)",
        "alerte : q s2 : 1 tours au-delà de 300 000 jetons de contexte, le plus gros à 500 000",
        "alerte : p s1 : 1 tours au-delà de 300 000 jetons de contexte, le plus gros à 400 000",
        "5 alertes",
    ]


def test_alertes_de_meme_valeur_par_projet_puis_identifiant(tmp_path):
    fichiers = {
        "b/s1.jsonl": [tour("m1", entree=400000)],
        "a/s2.jsonl": [tour("m1", entree=400000)],
        "a/s1.jsonl": [tour("m1", entree=400000)],
    }
    lignes, n = alertes_de(tmp_path, fichiers)
    assert n == 3
    suite = "1 tours au-delà de 300 000 jetons de contexte, le plus gros à 400 000"
    assert lignes[2:5] == [
        f"alerte : a s1 : {suite}",
        f"alerte : a s2 : {suite}",
        f"alerte : b s1 : {suite}",
    ]


# --- La ligne de commande (P13) ---


def poser(racine, fichiers):
    """Écrit les fichiers, tous datés de `MAINTENANT`."""
    for relatif, lignes in fichiers.items():
        date(ecrire(racine, relatif, lignes), MAINTENANT_NS)
    return racine


def lancer(capsys, tmp_path, *options, racine=True, cache=True):
    """`main` sur `tmp_path/racine`, le cache dans `tmp_path` : le code, la sortie en lignes, la
    sortie d'erreur."""
    argv = []
    if racine:
        argv += ["--racine", str(tmp_path / "racine")]
    if cache:
        argv += ["--cache", str(tmp_path / "cache.json")]
    code = consommation.main([*argv, *options], maintenant=MAINTENANT)
    sortie = capsys.readouterr()
    return code, sortie.out.splitlines(), sortie.err


def test_defauts_de_la_ligne_de_commande(tmp_path, capsys):
    poser(
        tmp_path / "racine",
        {
            "p/s1/subagents/agent-a1.jsonl": [tour("m1", entree=60001)],
            "p/s2/subagents/agent-a2.jsonl": petits_tours(81),
            "p/s3.jsonl": [tour("m1", entree=300001)],
            "p/s4/subagents/agent-a4.jsonl": [tour("m1", modele="claude-opus-5-5", entree=1)],
            "p/s5.jsonl": [
                tour(
                    "m1",
                    blocs=[outil(f"t{i}", "Bash", {"command": "sleep 1"}) for i in range(21)],
                )
            ],
            "p/s6.jsonl": petits_tours(2001),
        },
    )
    code, lignes, _ = lancer(capsys, tmp_path)
    assert code == 1
    assert (
        "poids (une approximation : ni la formule du quota, ni le prix des modèles)"
        " = 1 × entrée + 5 × sortie + 1,25 × écriture du cache + 0,1 × lecture du cache"
    ) in lignes
    assert "## Les 12 plus lourdes" in lignes
    for attendu in (
        "agent parti de plus de 60 000 jetons : 1",
        "agent de plus de 80 tours : 1",
        "session à un tour de plus de 300 000 jetons de contexte : 1",
        "agent sur un modèle « opus » : 1",
        "session de plus de 20 appels d'attente : 1",
        "session principale de plus de 2 000 tours : 1",
        "6 alertes",
    ):
        assert attendu in lignes


USAGES_REFUSES = [
    ["--jours", "0"],
    ["--jours", "3651"],
    ["--jours", "x"],
    ["--jour", "3"],
    ["--poids-sortie", "-1"],
    ["--poids-sortie", "nan"],
    ["--poids-sortie", "inf"],
    ["--seuil-attentes", "-1"],
    ["--lourdes", "0"],
    ["--lourdes", "101"],
    ["--modele-agent", ""],
    ["--modele-agent", "a b"],
    ["--inconnue"],
    ["--racine", "ABSENT"],
    ["--racine", "FICHIER"],
    ["--racine", ""],
    ["--cache", ""],
]


def test_codes_de_sortie(tmp_path, capsys, monkeypatch):
    # une valeur vide ne doit toucher ni le dossier courant ni le cache réel, même si elle passait
    (tmp_path / "ailleurs").mkdir()
    monkeypatch.chdir(tmp_path / "ailleurs")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "cache-defaut"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache-defaut"))
    monkeypatch.setenv("HOME", str(tmp_path / "ailleurs"))
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "ailleurs"))
    poser(tmp_path / "racine", {"p/s1.jsonl": [tour("m1", entree=5)]})
    assert lancer(capsys, tmp_path)[0] == 0
    poser(tmp_path / "racine", {"p/s1.jsonl": [tour("m1", entree=300001)]})
    assert lancer(capsys, tmp_path)[0] == 1
    (tmp_path / "fichier").write_text("x", encoding="utf-8")
    remplace = {"ABSENT": str(tmp_path / "absent"), "FICHIER": str(tmp_path / "fichier")}
    for options in USAGES_REFUSES:
        code, lignes, erreur = lancer(capsys, tmp_path, *[remplace.get(o, o) for o in options])
        assert code == 64, options
        assert lignes == [], options
        assert erreur.startswith("consommation : usage invalide"), options
        assert erreur.endswith("(voir --help)\n"), options
    # aucune sortie d'erreur ne cite l'entrée fautive
    for options in (
        ["--jours", MARQUEUR],
        ["--racine", str(tmp_path / MARQUEUR)],
        ["--racine", str(tmp_path / "fichier" / MARQUEUR)],
        ["--seuil-contexte", MARQUEUR],
        [MARQUEUR],
    ):
        code, _, erreur = lancer(capsys, tmp_path, *options)
        assert code == 64
        assert "Zorglub" not in erreur
    code, lignes, _ = lancer(capsys, tmp_path, "--help")
    assert code == 0
    assert lignes


def test_raisons_des_valeurs_vides(tmp_path, capsys, monkeypatch):
    (tmp_path / "ailleurs").mkdir()
    monkeypatch.chdir(tmp_path / "ailleurs")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "cache-defaut"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache-defaut"))
    monkeypatch.setenv("HOME", str(tmp_path / "ailleurs"))
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "ailleurs"))
    code, _, erreur = lancer(capsys, tmp_path, "--racine", "")
    assert (code, erreur) == (64, "consommation : usage invalide : racine vide (voir --help)\n")
    code, _, erreur = lancer(capsys, tmp_path, "--cache", "")
    assert (code, erreur) == (64, "consommation : usage invalide : cache vide (voir --help)\n")


def test_aide_dit_les_options_et_leurs_defauts(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("COLUMNS", "200")
    monkeypatch.setenv("PYTHON_COLORS", "0")
    monkeypatch.delenv("FORCE_COLOR", raising=False)
    code, lignes, _ = lancer(capsys, tmp_path, "--help", racine=False, cache=False)
    assert code == 0
    blocs = {}
    courant = None
    for ligne in lignes:
        if ligne.startswith("  --"):
            courant = ligne.split()[0].rstrip(",")
            blocs[courant] = ligne.strip()
        elif ligne.startswith(" ") and courant:
            blocs[courant] += " " + ligne.strip()
    defauts = {
        "--jours": "14",
        "--lourdes": "12",
        "--seuil-premier-tour": "60000",
        "--seuil-tours-agent": "80",
        "--seuil-contexte": "300000",
        "--seuil-attentes": "20",
        "--seuil-tours-principal": "2000",
        "--modele-agent": "opus",
        "--poids-entree": "1.0",
        "--poids-sortie": "5.0",
        "--poids-ecriture": "1.25",
        "--poids-lecture": "0.1",
    }
    for nom, defaut in defauts.items():
        assert re.search(rf"(?<![\w.]){re.escape(defaut)}(?!\w)", blocs[nom]), (nom, blocs[nom])
    for nom in ("--racine", "--cache", "--sans-cache"):
        assert nom in blocs
    for nom, texte in blocs.items():
        if nom != "--help":
            assert len(texte.split()) >= 4, (nom, texte)  # une aide qui dit quelque chose


def test_fenetre_des_fichiers_de_bout_en_bout(tmp_path, capsys):
    poser(tmp_path / "racine", {"p/s1.jsonl": [tour("m1", entree=5)], "p/s2.jsonl": [tour("m2")]})
    date(tmp_path / "racine" / "p" / "s2.jsonl", MAINTENANT_NS - 15 * 86400 * 10**9)
    _, lignes, _ = lancer(capsys, tmp_path)
    assert lignes[1].startswith(
        "lecture : 1 fichiers ouverts, 0 pris au cache, 1 hors de la fenêtre, 0 autres .jsonl"
        " ignorés ;"
    )


def test_ligne_de_lecture_non_nulle(tmp_path, capsys):
    poser(
        tmp_path / "racine",
        {
            "p/s1.jsonl": [
                tour("m1", entree=5),
                "{pas du json",
                {"type": "assistant"},
                {"type": "assistant", "message": []},
                tour("m2", modele="<synthetic>"),
                tour("m3", modele="<synthetic>"),
                tour("m4", modele="<synthetic>"),
            ]
        },
    )
    _, lignes, _ = lancer(capsys, tmp_path)
    assert lignes[1] == (
        "lecture : 1 fichiers ouverts, 0 pris au cache, 0 hors de la fenêtre, 0 autres .jsonl"
        " ignorés ; 1 lignes illisibles, 2 de forme inconnue, 3 messages synthétiques écartés ;"
        " 0 fichiers ou dossiers illisibles"
    )


def test_seuil_a_zero_admis(tmp_path, capsys):
    poser(tmp_path / "racine", {"p/s1.jsonl": [tour("m1", blocs=[outil("t1", "Monitor", {})])]})
    assert lancer(capsys, tmp_path, "--sans-cache")[0] == 0
    code, lignes, _ = lancer(capsys, tmp_path, "--sans-cache", "--seuil-attentes", "0")
    assert code == 1
    assert "alerte : p s1 : 1 appels d'attente (seuil 0)" in lignes


def test_cache_dans_un_depot_refuse(tmp_path, capsys, monkeypatch):
    (tmp_path / "depot" / ".git").mkdir(parents=True)
    (tmp_path / "racine").mkdir()
    refus = "consommation : usage invalide : cache dans un dépôt git (voir --help)\n"
    chemin = str(tmp_path / "depot" / "sous" / "c.json")
    assert lancer(capsys, tmp_path, "--cache", chemin, cache=False) == (64, [], refus)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "depot" / "x"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "depot" / "x"))
    assert lancer(capsys, tmp_path, cache=False) == (64, [], refus)
    # sans cache, le chemin n'est pas jugé
    assert lancer(capsys, tmp_path, "--sans-cache", cache=False)[0] == 0


def test_cache_non_ecrit_par_main(tmp_path, capsys):
    poser(tmp_path / "racine", {"p/s1.jsonl": [tour("m1", entree=300001)]})
    (tmp_path / "fichier").write_text("x", encoding="utf-8")
    code, lignes, _ = lancer(
        capsys, tmp_path, "--cache", str(tmp_path / "fichier" / "c.json"), cache=False
    )
    assert lignes[-2] == "cache : non écrit"
    assert lignes[-1].startswith("durée : ")
    assert code == 1
    assert lancer(capsys, tmp_path, "--sans-cache")[0] == code


def test_cache_par_defaut(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "cache"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    racine_de_quatre(tmp_path / "racine")
    premier = lancer(capsys, tmp_path, cache=False)[1]
    assert premier[1].startswith("lecture : 4 fichiers ouverts, 0 pris au cache,")
    second = lancer(capsys, tmp_path, cache=False)[1]
    assert second[1].startswith("lecture : 0 fichiers ouverts, 4 pris au cache,")
    assert consommation.chemin_du_cache(os.environ, os.name == "nt").is_file()


def test_racine_par_defaut_absente(tmp_path, capsys, monkeypatch):
    (tmp_path / "maison").mkdir()
    monkeypatch.setenv("HOME", str(tmp_path / "maison"))
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "maison"))
    code, lignes, erreur = lancer(capsys, tmp_path, racine=False)
    assert (code, erreur) == (0, "")
    assert lignes[1] == (
        "lecture : 0 fichiers ouverts, 0 pris au cache, 0 hors de la fenêtre, 0 autres .jsonl"
        " ignorés ; 0 lignes illisibles, 0 de forme inconnue, 0 messages synthétiques écartés ;"
        " 0 fichiers ou dossiers illisibles"
    )
    assert "aucun tour dans la fenêtre" in lignes


def test_sans_cache(tmp_path, capsys):
    racine_de_quatre(tmp_path / "racine")
    for _ in range(2):
        _, lignes, _ = lancer(capsys, tmp_path, "--sans-cache")
        assert lignes[1].startswith("lecture : 4 fichiers ouverts, 0 pris au cache,")
    assert not (tmp_path / "cache.json").exists()


def test_main_deux_passages(tmp_path, capsys):
    racine_de_quatre(tmp_path / "racine")
    lancer(capsys, tmp_path)
    _, lignes, _ = lancer(capsys, tmp_path)
    assert lignes[1].startswith("lecture : 0 fichiers ouverts, 4 pris au cache,")


def test_main_sans_tour(tmp_path, capsys):
    (tmp_path / "racine").mkdir()
    code, lignes, _ = lancer(capsys, tmp_path)
    assert code == 0
    assert lignes[2:5] == ["aucun tour dans la fenêtre", "## Alertes", "aucune alerte"]


def test_entete(tmp_path, capsys):
    racine_de_quatre(tmp_path / "racine")
    _, lignes, _ = lancer(capsys, tmp_path)
    assert lignes[0] == "consommation : 14 jours, tours depuis le 2026-11-15 12:00 UTC"
    assert lignes[1].startswith("lecture : ")
    assert lignes[-1].startswith("durée : ")
    assert lignes[-1].endswith(" s")
    _, lignes, _ = lancer(capsys, tmp_path, "--jours", "1")
    assert lignes[0] == "consommation : 1 jours, tours depuis le 2026-11-28 12:00 UTC"


def test_sortie_ne_cite_aucun_contenu(tmp_path, capsys):
    agent = outil(
        "a1", "Agent", {"subagent_type": "Explore", "prompt": MARQUEUR, "description": MARQUEUR}
    )
    poser(
        tmp_path / "racine",
        {
            "p/s1.jsonl": [
                tour("m1", blocs=[agent, outil("t1", "Bash", {"command": "git " + MARQUEUR})]),
                {"type": "user", "message": {"content": MARQUEUR}},
            ],
            "p/s1/subagents/agent-a1.jsonl": [tour("m2", sidechain=True)],
        },
    )
    ecrire(
        tmp_path / "racine",
        "p/s1/subagents/agent-a1.meta.json",
        [{"description": MARQUEUR, "branch": MARQUEUR}],
    )
    code, lignes, erreur = lancer(capsys, tmp_path)
    assert code == 0
    assert lignes[1].startswith("lecture : 2 fichiers ouverts")
    assert MARQUEUR not in "\n".join(lignes) + erreur
    assert MARQUEUR not in (tmp_path / "cache.json").read_text(encoding="utf-8")


def test_sortie_en_utf8(tmp_path):
    # le tour est daté de l'heure réelle : le script lancé ainsi lit l'horloge
    maintenant = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    ecrire(tmp_path / "racine", "C--projet-é-ŝ/s1.jsonl", [tour("m1", entree=5, quand=maintenant)])
    r = subprocess.run(
        [
            sys.executable,
            "-B",
            str(RACINE / "poste" / "consommation.py"),
            "--racine",
            str(tmp_path / "racine"),
            "--sans-cache",
        ],
        capture_output=True,
        env={**os.environ, "PYTHONIOENCODING": "cp1252"},
        check=False,
    )
    assert r.returncode in (0, 1), r.stderr
    sortie = r.stdout.decode("utf-8")
    assert "ŝ" in sortie
    assert "fenêtre" in sortie


def test_coefficients_en_option(tmp_path, capsys):
    poser(tmp_path / "racine", {"p/s1.jsonl": [tour("m1", entree=1000, sortie=100, lecture=10000)]})
    _, lignes, _ = lancer(capsys, tmp_path, "--poids-sortie", "1", "--poids-lecture", "0")
    assert (
        "poids (une approximation : ni la formule du quota, ni le prix des modèles)"
        " = 1 × entrée + 1 × sortie + 1,25 × écriture du cache + 0 × lecture du cache"
    ) in lignes
    assert (
        "composition : entrée 91 %, sortie 9 %, écriture du cache 0 %, lecture du cache 0 % ;"
        " poids total 1 100"
    ) in lignes


# l'option, sa valeur juste sous celle du fichier, les fichiers, l'alerte qui naît
OPTIONS_DE_SEUIL = {
    "--seuil-premier-tour": (
        "59999",
        lambda: {AGENT: [tour("m1", entree=60000)]},
        "alerte : p s1/a1 : agent parti de 60 000 jetons (seuil 59 999)",
    ),
    "--seuil-tours-agent": (
        "79",
        lambda: {AGENT: petits_tours(80)},
        "alerte : p s1/a1 : agent de 80 tours (seuil 79)",
    ),
    "--seuil-contexte": (
        "299999",
        lambda: {"p/s1.jsonl": [tour("m1", entree=300000)]},
        "alerte : p s1 : 1 tours au-delà de 299 999 jetons de contexte, le plus gros à 300 000",
    ),
    "--seuil-attentes": (
        "19",
        lambda: {"p/s1.jsonl": attentes(5)},
        "alerte : p s1 : 20 appels d'attente (seuil 19)",
    ),
    "--seuil-tours-principal": (
        "1999",
        lambda: {"p/s1.jsonl": petits_tours(2000)},
        "alerte : p s1 : session principale de 2 000 tours (seuil 1 999)",
    ),
    "--modele-agent": (
        "sonnet",
        lambda: {AGENT: [tour("m1", modele="claude-sonnet-5-5")]},
        "alerte : p s1/a1 : agent sur claude-sonnet-5-5 (1 tours)",
    ),
}


@pytest.mark.parametrize("option", list(OPTIONS_DE_SEUIL))
def test_seuils_en_option(tmp_path, capsys, option):
    valeur, fichiers, attendue = OPTIONS_DE_SEUIL[option]
    poser(tmp_path / "racine", fichiers())
    assert lancer(capsys, tmp_path, "--sans-cache")[0] == 0
    code, lignes, _ = lancer(capsys, tmp_path, "--sans-cache", option, valeur)
    assert code == 1
    assert attendue in lignes
