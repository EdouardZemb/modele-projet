"""Le rendu du modèle : réponses, validation, gabarits résiduels, fins de ligne."""

import json
import re
import sys

import garde_claude
import pytest
import yaml
from conftest import (
    MOTIF_DU_TEMOIN,
    RACINE,
    REFUS_DU_HOOK_CODEX,
    REPONSES_DONNEES_SERVEUR,
    REPONSES_SERVEUR,
    TEMOIN_DU_GARDE,
    env_du_temoin,
    fichiers_texte,
    git,
    hook_codex,
    lancer_hook_codex,
    retenu_par_codex,
    temoin_vide,
)


def test_reponses_enregistrees(rendre):
    rendu = rendre()
    reponses = yaml.safe_load((rendu / ".copier-answers.yml").read_text(encoding="utf-8"))
    assert reponses["nom"] == "essai"
    assert reponses["description"] == "Projet d'essai"
    assert reponses["nature"] == "code"
    assert "visibilite" not in reponses
    assert reponses["cible"] == "aucune"
    assert reponses["branche_principale"] == "main"
    assert reponses["fusion"] == "session"
    assert "_commit" in reponses
    assert "_src_path" in reponses


def test_nature_par_defaut_code(rendre):
    rendu = rendre()
    reglages = (rendu / "scripts/modele/reglages.py").read_text(encoding="utf-8")
    assert 'NATURE = "code"' in reglages
    assert "VISIBILITE" not in reglages


def test_visibilite_passee_en_donnee_ne_fait_pas_un_depot_de_donnees(rendre):
    """`--data visibilite=prive` (le script du poste) n'est pas une ancienne réponse : un projet
    neuf naît de code (M-0006 § 1). Seule une mise à jour lit l'ancienne réponse."""
    rendu = rendre(visibilite="prive")
    reglages = (rendu / "scripts/modele/reglages.py").read_text(encoding="utf-8")
    assert 'NATURE = "code"' in reglages
    reponses = yaml.safe_load((rendu / ".copier-answers.yml").read_text(encoding="utf-8"))
    assert reponses["nature"] == "code"


# Le domaine et le bloc de ports n'ont de défaut que là où l'instance n'est pas posée, dans un dépôt
# de code (M-0006, § 4) : un projet qui porte son instance ne naît jamais sur les valeurs d'exemple.
@pytest.mark.parametrize("question", ["domaine", "bloc_ports"])
@pytest.mark.parametrize(
    "reponses", [REPONSES_SERVEUR, REPONSES_DONNEES_SERVEUR], ids=["un-depot", "donnees"]
)
def test_domaine_sans_defaut(rendre, reponses, question):
    with pytest.raises(Exception, match=question):
        rendre(**{cle: valeur for cle, valeur in reponses.items() if cle != question})


def test_exploitation_sans_visibilite():
    gabarit = RACINE / "template/docs/{% if cible == 'serveur' %}exploitation.md{% endif %}.jinja"
    assert "visibilite" not in gabarit.read_text(encoding="utf-8")


def test_fusion_edouard_enregistree(rendre):
    rendu = rendre(fusion="edouard")
    reponses = yaml.safe_load((rendu / ".copier-answers.yml").read_text(encoding="utf-8"))
    assert reponses["fusion"] == "edouard"


@pytest.mark.parametrize(("fusion", "attendu"), [("session", True), ("edouard", False)])
def test_fusion_rendue_lue_par_le_garde(rendre, fusion, attendu):
    # Le garde lit `.copier-answers.yml` tel qu'écrit, octet pour octet : si Copier y mettait un
    # jour des guillemets, tous les projets passeraient en `edouard` sans bruit.
    rendu = rendre(fusion=fusion)
    texte = (rendu / ".copier-answers.yml").read_bytes().decode("utf-8", errors="replace")
    assert bool(garde_claude.REPONSE_SESSION.search(texte)) is attendu, texte


@pytest.mark.parametrize("nom", ["Ancrage", "1projet", "mon_projet", "a b"])
def test_nom_invalide_refuse(rendre, nom):
    with pytest.raises(Exception, match="minuscules"):
        rendre(nom=nom)


# Un reste de Jinja : `{{` qui n'ouvre ni un `${{` de GitHub ni une action de gabarit Go.
RESTE_DE_JINJA = re.compile(r"(?<!\$)\{\{(?!-?\s*(?:\.|index\b|json\b|range\b|end\b|if\b))")


def test_regex_reste_de_jinja():
    assert RESTE_DE_JINJA.search("image: {{ nom }}")
    assert RESTE_DE_JINJA.search("{{nom}}")
    assert not RESTE_DE_JINJA.search("{{index .RepoDigests 0}}")
    assert not RESTE_DE_JINJA.search("{{ json .State.Health }}")
    # le format de `docker image inspect` du ménage des images (lot 9)
    assert not RESTE_DE_JINJA.search('{{range .RepoTags}}{{.}} {{end}}')
    assert RESTE_DE_JINJA.search("{{ joindre }}")
    assert not RESTE_DE_JINJA.search("${{ secrets.X }}")


@pytest.mark.parametrize("cible", ["aucune", "serveur"])
def test_settings_porte_garde_et_signaux(rendre, cible):
    reponses = REPONSES_SERVEUR if cible == "serveur" else {}
    doc = json.loads((rendre(**reponses) / ".claude/settings.json").read_text(encoding="utf-8"))
    (groupe,) = doc["hooks"]["SessionStart"]
    assert groupe["matcher"] == "startup|resume"
    (crochet,) = groupe["hooks"]
    assert crochet["type"] == "command" and crochet["timeout"] == 30
    assert (
        crochet["command"]
        == 'sh "$CLAUDE_PROJECT_DIR/scripts/modele/lancer.sh" "$CLAUDE_PROJECT_DIR/scripts/modele/signaux.py"'
    )
    assert "garde_claude.py" in doc["hooks"]["PreToolUse"][0]["hooks"][0]["command"]


@pytest.mark.parametrize("reponses", [{}, REPONSES_SERVEUR], ids=["aucune", "serveur"])
def test_aucun_reste_de_gabarit(rendre, reponses):
    rendu = rendre(**reponses)
    fichiers = fichiers_texte(rendu)
    assert fichiers, "aucun fichier rendu : le test passerait à vide"
    for chemin in fichiers:
        assert not chemin.name.endswith(".jinja"), chemin
        texte = chemin.read_text(encoding="utf-8")
        assert "{%" not in texte, chemin
        assert not RESTE_DE_JINJA.search(texte), chemin


def test_fins_de_ligne_lf(rendre):
    rendu = rendre()
    fichiers = fichiers_texte(rendu)
    assert fichiers, "aucun fichier rendu : le test passerait à vide"
    for chemin in fichiers:
        assert b"\r" not in chemin.read_bytes(), chemin


@pytest.mark.parametrize("compte", ["-x", "a b", "x-", "a--b"])
def test_compte_invalide_refuse(rendre, compte):
    with pytest.raises(Exception, match="compte GitHub"):
        rendre(compte=compte)


@pytest.mark.parametrize("reponses", [{}, {"cible": "serveur"}, REPONSES_DONNEES_SERVEUR])
def test_entrees_des_agents(rendre, reponses):
    rendu = rendre(**reponses)
    agents = (rendu / "AGENTS.md").read_text(encoding="utf-8")
    assert "[l’essentiel](docs/modele/essentiel.md)" in agents
    assert "Projet d'essai" in agents
    assert (rendu / "CLAUDE.md").read_text(encoding="utf-8").splitlines() == [
        "@docs/modele/essentiel.md", "@AGENTS.md"
    ]
    assert "(AGENTS.md" in (rendu / "README.md").read_text(encoding="utf-8")


# --- le hook de Codex (`.codex/hooks.json`) ------------------------------------------------------

# Les deux commandes du hook d'un projet rendu. Codex les lance depuis le dossier de la session,
# sans variable qui nomme le projet : chacune cherche la racine par git. Sous Windows, elle part
# par `cmd.exe /C`, qui ne trouve pas `sh` : `commandWindows` passe par `lancer.cmd`. Chacune finit
# par un refus (2, et un motif) pour tout code non nul : Codex exécuterait la commande sinon.
COMMANDE_CODEX = (
    "sh -c 'r=$(git rev-parse --show-toplevel) && "
    'sh "$r/scripts/modele/lancer.sh" "$r/scripts/modele/garde_claude.py" --codex || '
    '{ echo "' + REFUS_DU_HOOK_CODEX + '" >&2; exit 2; }' + "'"
)
COMMANDE_CODEX_WINDOWS = (
    "(for /f \"delims=\" %i in ('git rev-parse --show-toplevel') do "
    '@call "%i\\scripts\\modele\\lancer.cmd" "%i\\scripts\\modele\\garde_claude.py" --codex) || '
    "(echo " + REFUS_DU_HOOK_CODEX + " 1>&2 & exit 2)"
)
TROIS_CIBLES = [
    pytest.param({}, id="aucune"),
    pytest.param(REPONSES_SERVEUR, id="serveur"),
    pytest.param(REPONSES_DONNEES_SERVEUR, id="donnees"),
]


@pytest.mark.parametrize("reponses", TROIS_CIBLES)
def test_hook_codex_rendu(rendre, reponses):
    """Le garde est branché dans Codex, à la forme que lit Codex 0.172.0, dans les trois cibles."""
    racine = rendre(**reponses)
    matcher, crochet = hook_codex(racine)
    assert crochet == {
        "type": "command",
        "command": COMMANDE_CODEX,
        "commandWindows": COMMANDE_CODEX_WINDOWS,
        "timeout": 30,
    }
    assert matcher == "^(Bash|mcp__.*)$"
    assert b"\r" not in (racine / ".codex/hooks.json").read_bytes()
    for lanceur in ("lancer.sh", "lancer.cmd", "garde_claude.py"):
        assert (racine / "scripts/modele" / lanceur).is_file(), lanceur


@pytest.mark.parametrize(
    ("outil", "retenu"),
    [
        ("Bash", True),
        ("mcp__github__merge_pull_request", True),
        ("mcp__autre__shell", True),
        # `apply_patch` porte son texte dans `tool_input.command` : le garde le lirait comme une
        # commande. Codex le fait correspondre aussi à `Edit` et à `Write`.
        ("apply_patch", False),
        ("Edit", False),
        ("Write", False),
        # le motif est ancré : Codex cherche une expression dans le nom, il ne la compare pas
        ("BashOutput", False),
        ("x_mcp__y", False),
    ],
)
def test_hook_codex_motif(rendre, outil, retenu):
    matcher, _ = hook_codex(RACINE / "template")
    assert retenu_par_codex(matcher, outil) is retenu


@pytest.fixture
def projet_codex(rendre, env_isole, tmp_path):
    """Un projet rendu, dépôt git, un sous-dossier, et un faux `gh` dont le témoin fonctionne."""
    racine = rendre()
    env, faux = env_du_temoin(tmp_path, env_isole())
    git(racine, env, "init", "-q", "-b", "main")
    return racine, racine / "docs/modele", env, faux


def test_m0_d11_la_commande_du_hook_de_codex_trouve_le_garde(projet_codex):
    """D11 : lancée comme Codex la lance, depuis un sous-dossier, la commande du hook d'un projet
    rendu trouve le garde, qui refuse la commande témoin sans appeler `gh`, et admet le reste."""
    racine, sous_dossier, env, faux = projet_codex
    _, crochet = hook_codex(racine)
    for cwd in (sous_dossier, racine):
        code, erreur = lancer_hook_codex(crochet, TEMOIN_DU_GARDE, cwd, env)
        assert code == 2, (cwd, erreur)
        assert erreur.startswith("modele-projet : refusé — " + MOTIF_DU_TEMOIN), (cwd, erreur)
        assert temoin_vide(faux), cwd
        assert lancer_hook_codex(crochet, "git status", cwd, env) == (0, ""), cwd


def test_hook_codex_refuse_hors_d_un_depot(projet_codex, tmp_path):
    """Hors de tout dépôt git, la commande ne trouve pas le garde : elle refuse, au lieu de rendre
    un code que Codex compterait comme une erreur du hook."""
    racine, _, env, faux = projet_codex
    _, crochet = hook_codex(racine)
    ailleurs = tmp_path / "ailleurs"
    ailleurs.mkdir()
    env = {**env, "GIT_CEILING_DIRECTORIES": str(tmp_path)}
    code, erreur = lancer_hook_codex(crochet, "git status", ailleurs, env)
    assert code == 2, erreur
    assert REFUS_DU_HOOK_CODEX in erreur
    assert temoin_vide(faux)


def test_hook_codex_refuse_sans_le_lanceur(projet_codex):
    """Le lanceur ou le garde absents du projet (une branche d'avant le hook, un fichier effacé) :
    tant que le shell lance la commande, elle refuse. Ce test ne dit rien du cas où Codex ne
    parvient pas à lancer le shell, ni d'un hook non approuvé : là, la commande s'exécute."""
    racine, sous_dossier, env, faux = projet_codex
    _, crochet = hook_codex(racine)
    lanceur = "lancer.cmd" if sys.platform == "win32" else "lancer.sh"
    for absent in (lanceur, "garde_claude.py"):
        fichier = racine / "scripts/modele" / absent
        contenu = fichier.read_bytes()
        fichier.unlink()
        try:
            code, erreur = lancer_hook_codex(crochet, "git status", sous_dossier, env)
        finally:
            fichier.write_bytes(contenu)
        assert code == 2, (absent, erreur)
        assert REFUS_DU_HOOK_CODEX in erreur, (absent, erreur)
    assert lancer_hook_codex(crochet, "git status", sous_dossier, env) == (0, "")
    assert temoin_vide(faux)
