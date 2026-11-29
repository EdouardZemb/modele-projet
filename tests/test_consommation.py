"""La consommation des sessions de Claude Code, `poste/consommation.py` : la fiche d'un fichier de
session. Chaque session de ces tests est écrite à la main, jamais copiée ni dérivée d'une session
réelle.
"""

import json
import os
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
    base = {"version": 1, "racine": str(r), "fiches": {}}
    base.update(autre)
    return base


@pytest.mark.parametrize(
    "contenu, note",
    [
        ('{"vers', "cache : illisible, refait"),
        ("[]", "cache : illisible, refait"),
        (lambda r: json.dumps(_entete(r, version=2)), "cache : d'une autre version, refait"),
        (lambda r: json.dumps(_entete(r, version=True)), "cache : d'une autre version, refait"),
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
    assert contenu["version"] == 1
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
