"""La consommation des sessions de Claude Code, `poste/consommation.py` : la fiche d'un fichier de
session. Chaque session de ces tests est écrite à la main, jamais copiée ni dérivée d'une session
réelle.
"""

import json
import sys
from pathlib import Path

import pytest
from conftest import RACINE

sys.path.insert(0, str(RACINE / "poste"))
import consommation

# Un texte unique, porté par chaque champ de contenu des sessions du banc : la fiche ne le garde jamais.
MARQUEUR = "Zorglub-c0a7e2"
QUAND = "2026-11-28T10:00:00.000Z"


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
    usage = {"entree": 10, "sortie": 20, "ecriture": 30, "lecture": 40}
    fiche = fiche_de(
        tmp_path,
        [
            tour("m1", blocs=[{"type": "text", "text": "a"}], **usage),
            tour("m1", blocs=[{"type": "thinking", "thinking": "b"}], **usage),
            tour("m1", blocs=[outil("t1", "Read", {})], **usage),
        ],
    )
    assert fiche["tours"] == [[QUAND, "claude-sonnet-5-5", 10, 20, 30, 40]]
    assert fiche["outils"] == [[QUAND, "Read", ""]]


def test_un_appel_d_outil_compte_une_fois(tmp_path):
    bloc = outil("t1", "Read", {})
    fiche = fiche_de(tmp_path, [tour("m1", blocs=[bloc]), tour("m1", blocs=[bloc])])
    assert len(fiche["outils"]) == 1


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
