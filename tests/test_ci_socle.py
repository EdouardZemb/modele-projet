"""La CI du socle, la règle de protection et Dependabot."""

import functools
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
import yaml
from conftest import RACINE, REPONSES_SERVEUR, SH, git, sans_echappatoire
from test_plan import A_PY, EFFETS_ABSENTE, plan, plan_neuf

SOCLE = ".github/workflows/modele-socle.yml"
CI = ".github/workflows/ci.yml"
TEXTE_PR = ".github/workflows/modele-texte-pr.yml"
# Les étapes du job `texte-pr`, dans leur ordre.
ETAPES_TEXTE_PR = (
    "Confidentialité et format du titre et du corps de la PR",
    "Les issues que la PR ferme (API)",
    "Les écarts à la spec et la tête relue",
)


def charger(rendu, chemin):
    return yaml.safe_load((rendu / chemin).read_text(encoding="utf-8"))


def declencheurs(doc):
    # PyYAML lit la clé `on` comme True.
    return doc.get("on", doc.get(True))


def test_socle_reutilisable(rendre):
    doc = charger(rendre(), SOCLE)
    assert "workflow_call" in declencheurs(doc)
    assert set(doc["jobs"]) == {"secrets", "confidentialite"}
    for identifiant, job in doc["jobs"].items():
        assert job["name"] == identifiant


def test_actions_epinglees(rendre):
    rendu = rendre()
    for chemin in (rendu / ".github/workflows").glob("*.yml"):
        for uses in re.findall(
            r"^\s*(?:-\s*)?uses:\s*(\S+)", chemin.read_text(encoding="utf-8"), re.MULTILINE
        ):
            if not uses.startswith("./"):
                assert re.search(r"@[0-9a-f]{40}\b", uses), f"{chemin.name}: {uses}"


def test_expressions_github_intactes(rendre):
    rendu = rendre()
    assert "${{ github.ref }}" in (rendu / CI).read_text(encoding="utf-8")
    assert "${{ secrets.GITHUB_TOKEN }}" in (rendu / SOCLE).read_text(encoding="utf-8")


def test_ci_appelle_le_socle(rendre):
    job = charger(rendre(), CI)["jobs"]["socle"]
    assert job["uses"] == "./.github/workflows/modele-socle.yml"
    assert job["secrets"] == "inherit"


def test_ci_pousse_sur_branche_principale(rendre):
    doc = charger(rendre(branche_principale="principal"), CI)
    assert declencheurs(doc)["push"]["branches"] == ["principal"]


def test_ruleset_coherent(rendre):
    """Les contextes requis : chaque job du socle, appelé par `ci.yml`, et chaque job de
    `modele-texte-pr.yml`, qui tourne seul, sans préfixe."""
    rendu = rendre()
    jobs = charger(rendu, SOCLE)["jobs"].values()
    jobs_texte = charger(rendu, TEXTE_PR)["jobs"].values()
    ruleset = json.loads((rendu / ".github/modele/ruleset-main.json").read_text(encoding="utf-8"))
    regles = {r["type"]: r for r in ruleset["rules"]}
    contextes = {
        c["context"]
        for c in regles["required_status_checks"]["parameters"]["required_status_checks"]
    }
    assert contextes == {f"socle / {job['name']}" for job in jobs} | {
        job["name"] for job in jobs_texte
    }
    assert ruleset["conditions"]["ref_name"]["include"] == ["~DEFAULT_BRANCH"]
    assert {"deletion", "non_fast_forward", "pull_request"} <= set(regles)


@pytest.mark.parametrize("cible", ["aucune", "serveur"])
def test_dependabot(rendre, cible):
    doc = charger(
        rendre(**(REPONSES_SERVEUR if cible == "serveur" else {})), ".github/dependabot.yml"
    )
    (maj,) = [u for u in doc["updates"] if u["package-ecosystem"] == "github-actions"]
    assert maj["cooldown"]["default-days"] == 3
    assert maj["schedule"]["timezone"] == "Europe/Zurich"
    assert {u["package-ecosystem"] for u in doc["updates"]} <= {"github-actions", "docker"}
    # En cible serveur, les images : le Dockerfile du projet et celui de l'image de test.
    docker = [u for u in doc["updates"] if u["package-ecosystem"] == "docker"]
    assert sorted(u["directory"] for u in docker) == (
        ["/", "/tests/deploiement"] if cible == "serveur" else []
    )
    for u in docker:
        assert u["schedule"] == maj["schedule"]
        assert u["cooldown"] == maj["cooldown"]
        assert u["commit-message"] == maj["commit-message"]
        # Une majeure d'image de base est une décision, pas une mise à jour de routine (R93).
        assert u["ignore"] == [
            {"dependency-name": "*", "update-types": ["version-update:semver-major"]}
        ]


# --- revue finale du lot 1 : messages de commit (I4), $RUNNER_TEMP (L.35), garde branché (m4),
# historique complet (I7) ---

HISTORIQUE = ".github/workflows/modele-historique.yml"


def etape(rendu, nom):
    etapes = charger(rendu, SOCLE)["jobs"]["confidentialite"]["steps"]
    (trouvee,) = [e for e in etapes if e.get("name") == nom]
    return trouvee


def test_messages_de_commit_examines(rendre):
    e = etape(rendre(), "Confidentialité des messages de commit")
    assert e["env"] == {
        "MOTIFS_INTERDITS": "${{ secrets.MOTIFS_INTERDITS }}",
        "DEPOT_PRIVE": "${{ github.event.repository.private }}",
        "BRANCHE_DEFAUT": "${{ github.event.repository.default_branch }}",
    }
    assert 'git log --format=%B "$BASE..HEAD" > "$RUNNER_TEMP/messages.txt"' in e["run"]
    assert 'git log --format=%B HEAD > "$RUNNER_TEMP/messages.txt"' in e["run"]
    assert 'confidentialite.py --exiger-prives --texte "$RUNNER_TEMP/messages.txt"' in e["run"]


def etape_texte_pr(rendu, nom):
    etapes = charger(rendu, TEXTE_PR)["jobs"]["texte-pr"]["steps"]
    (trouvee,) = [e for e in etapes if e.get("name") == nom]
    return trouvee


def test_texte_de_pr_dans_runner_temp(rendre):
    e = etape_texte_pr(rendre(), "Confidentialité et format du titre et du corps de la PR")
    assert '> "$RUNNER_TEMP/pr.txt"' in e["run"]
    assert '--texte "$RUNNER_TEMP/pr.txt"' in e["run"]
    assert "pr.txt\n" not in e["run"].replace('"$RUNNER_TEMP/pr.txt"', "")


@pytest.mark.skipif(SH is None, reason="aucun sh trouvé")
def test_etape_des_messages_refuse_un_motif(rendre, env_isole, tmp_path):
    rendu = rendre()
    run = etape(rendu, "Confidentialité des messages de commit")["run"]
    env = env_isole()
    git(rendu, env, "init", "-q", "-b", "main")
    git(rendu, env, "config", "core.autocrlf", "false")
    git(rendu, env, "add", "-A")
    git(rendu, env, "commit", "-q", "-m", "feat: base")
    base = git(rendu, env, "rev-parse", "HEAD").strip()
    git(rendu, env, "commit", "-q", "--allow-empty", "-m", "feat: x\n\nnoeud 192.168" + ".1.20")
    temp = tmp_path / "runner-temp"
    temp.mkdir()
    env.update(
        MOTIFS_INTERDITS="motif-essai",
        RUNNER_TEMP=str(temp),
        PATH=str(Path(sys.executable).parent) + os.pathsep + env["PATH"],
    )

    def lancer_etape(base):
        return subprocess.run(
            [SH, "-c", run],
            check=False,
            cwd=rendu,
            env={**env, "BASE": base},
            capture_output=True,
            text=True,
            encoding="utf-8",
        )

    for b in (base, "0" * 40):  # une plage, puis la base nulle (tout l'historique)
        r = lancer_etape(b)
        assert r.returncode == 1, (b, r.stderr)
        assert "messages.txt:3 — adresse IP privée" in r.stderr
        assert "192.168" not in r.stdout + r.stderr
    git(rendu, env, "commit", "-q", "--allow-empty", "-m", "feat: propre")
    apres_le_constat = git(rendu, env, "rev-parse", "HEAD~1").strip()
    assert lancer_etape(apres_le_constat).returncode == 0


@pytest.mark.skipif(SH is None, reason="aucun sh trouvé")
def test_etape_du_texte_de_pr_refuse_un_motif_du_corps(rendre, env_isole, tmp_path):
    """La confidentialité du titre et du corps de la PR, lancée comme le runner la lance : par
    `bash -e`, ici `sh -e`, plus strict, chaque variable prise de l'`env` de l'étape, résolu sur un
    événement simulé, et aucune autre. Un motif de la liste privée dans le corps seul refuse, à la
    ligne 2 de `pr.txt`, celle du corps ; sans la liste privée, le secret absent, l'étape refuse ;
    un corps propre passe."""
    rendu = rendre()
    e = etape_texte_pr(rendu, "Confidentialité et format du titre et du corps de la PR")
    temp = tmp_path / "runner-temp"
    temp.mkdir()
    base = env_isole()
    for nom in ("TITRE", "CORPS", "BRANCHE_DEFAUT"):
        base.pop(nom, None)
    base.update(
        RUNNER_TEMP=str(temp),
        PATH=str(Path(sys.executable).parent) + os.pathsep + base["PATH"],
    )

    def lancer_etape(motifs, corps):
        evenement = {
            "${{ secrets.MOTIFS_INTERDITS }}": motifs,
            "${{ github.event.repository.private }}": "false",
            "${{ github.event.repository.default_branch }}": "main",
            "${{ github.event.pull_request.title }}": "feat: un titre propre",
            "${{ github.event.pull_request.body }}": corps,
        }
        r = subprocess.run(
            [SH, "-e", "-c", e["run"]],
            check=False,
            cwd=rendu,
            env={**base, **{nom: evenement[expr] for nom, expr in e["env"].items()}},
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        return r.returncode, r.stdout + r.stderr

    code, sortie = lancer_etape("motif-essai", "Le corps cite motif-essai.")
    assert code == 1, sortie
    assert "pr.txt:2 — motif privé n°1" in sortie, sortie
    assert "motif-essai" not in sortie, sortie
    code, sortie = lancer_etape("", "Un corps propre.")  # le secret absent
    assert code != 0, sortie
    assert "liste de motifs privés exigée mais absente" in sortie, sortie
    code, sortie = lancer_etape("motif-essai", "Un corps propre.")
    assert code == 0, sortie


def script_du_garde(rendu):
    run = etape(rendu, "Le garde de Claude est branché")["run"]
    assert run.startswith("python - <<'FIN'\n")
    return run.split("\n", 1)[1].rsplit("FIN", 1)[0]


def _avec_matcher(original, matcher):
    doc = json.loads(original)
    doc["hooks"]["PreToolUse"][0]["matcher"] = matcher
    return json.dumps(doc)


def _signaux(original, matcher="startup|resume", commande=None, retirer=False):
    doc = json.loads(original)
    (groupe,) = doc["hooks"]["SessionStart"]
    if retirer:
        del doc["hooks"]["SessionStart"]
    else:
        if matcher is None:
            groupe.pop("matcher", None)
        else:
            groupe["matcher"] = matcher
        if commande is not None:
            groupe["hooks"][0]["command"] = commande
    return json.dumps(doc)


def _desactive(original):
    doc = json.loads(original)
    doc["disableAllHooks"] = True
    return json.dumps(doc)


def test_etape_du_garde_branche(rendre):
    rendu = rendre()
    reglages = rendu / ".claude/settings.json"
    original = reglages.read_text(encoding="utf-8")
    cas = [
        ("intact", original, 0),
        ("conflit", "<<<<<<< avant\n" + original + "=======\n{}\n>>>>>>> après\n", 1),
        (
            "sans garde",
            json.dumps(
                {
                    "hooks": {
                        "PreToolUse": [],
                        "SessionStart": json.loads(original)["hooks"]["SessionStart"],
                    }
                }
            ),
            1,
        ),
        ("sans signaux", _signaux(original, retirer=True), 1),
        ("signaux sans resume", _signaux(original, "startup"), 1),
        ("signaux universels", _signaux(original, "*"), 0),
        ("signaux sans matcher", _signaux(original, None), 0),
        ("signaux sans script", _signaux(original, commande="sh lancer.sh garde_claude.py"), 1),
        ("absent", None, 1),
        # relecture de la vague, n5 : l'ancien matcher, ou les hooks coupés, ne passent plus
        ("ancien matcher", _avec_matcher(original, "Bash|PowerShell"), 1),
        ("matcher Bash seul", _avec_matcher(original, "Bash"), 1),
        ("matcher universel", _avec_matcher(original, "*"), 0),
        ("matcher sans MCP", _avec_matcher(original, "Bash|PowerShell|Monitor"), 0),
        ("hooks coupés", _desactive(original), 1),
    ]
    for nom, contenu, attendu in cas:
        if contenu is None:
            reglages.unlink(missing_ok=True)
        else:
            reglages.write_text(contenu, encoding="utf-8")
        r = subprocess.run(
            [sys.executable, "-"],
            input=script_du_garde(rendu),
            check=False,
            cwd=rendu,
            capture_output=True,
            text=True,
        )
        assert r.returncode == attendu, (nom, r.stderr)


def script_du_garde_de_codex(rendu):
    run = etape(rendu, "Le garde de Codex est branché")["run"]
    assert run.startswith("python - <<'FIN'\n")
    script = run.split("\n", 1)[1].rsplit("FIN", 1)[0]
    # En ASCII : le test le passe à Python par un tube, dans l'encodage du poste.
    assert script.isascii()
    return script


def _hook_codex_retouche(original, **champs):
    """Le fichier de hooks, un champ du groupe (`matcher`) ou de son gestionnaire changé ; None
    retire le champ."""
    doc = json.loads(original)
    (groupe,) = doc["hooks"]["PreToolUse"]
    for champ, valeur in champs.items():
        cible = groupe if champ == "matcher" else groupe["hooks"][0]
        if valeur is None:
            cible.pop(champ, None)
        else:
            cible[champ] = valeur
    return json.dumps(doc)


def _hook_codex_avec_groupe(original, matcher, garde=True):
    """Le fichier de hooks, un second groupe ajouté : le même gestionnaire (`garde`), ou un autre."""
    doc = json.loads(original)
    (groupe,) = doc["hooks"]["PreToolUse"]
    autre = {"type": "command", "command": "echo autre", "commandWindows": "echo autre"}
    de_plus = {"hooks": groupe["hooks"] if garde else [autre]}
    if matcher is not None:
        de_plus["matcher"] = matcher
    doc["hooks"]["PreToolUse"].append(de_plus)
    return json.dumps(doc)


def test_etape_du_garde_de_codex_branche(rendre):
    """La CI du socle vérifie la déclaration du garde dans Codex, telle que le dépôt la porte : le
    contrat de son filtre (il retient `Bash` et un outil MCP, il écarte `apply_patch` et ses alias
    `Edit` et `Write`), et la commande de chaque plateforme (la racine du dépôt, le lanceur de la
    plateforme, le garde, `--codex`, puis le refus de repli). Le motif se lit comme Codex le lit :
    mot à mot, ou cherché dans le nom. Elle ne lit ni l'approbation ni l'activation du poste."""
    rendu = rendre()
    hooks = rendu / ".codex/hooks.json"
    original = hooks.read_text(encoding="utf-8")
    crochet = json.loads(original)["hooks"]["PreToolUse"][0]["hooks"][0]
    retouche = functools.partial(_hook_codex_retouche, original)
    groupe_de_plus = functools.partial(_hook_codex_avec_groupe, original)
    sh, cmd = crochet["command"], crochet["commandWindows"]
    motif = "modele-projet : refus du hook de Codex, code non nul."
    repli_sh = ' || { echo "' + motif + '" >&2; exit 2; }'
    repli_cmd = " || (echo " + motif + " 1>&2 & exit 2)"
    assert repli_sh in sh
    assert repli_cmd in cmd
    # le garde sur deux groupes, qui à eux deux retiennent `Bash` et les outils MCP
    deux_groupes = json.dumps(
        {
            "hooks": {
                "PreToolUse": [
                    {"matcher": "Bash", "hooks": [crochet]},
                    {"matcher": "^mcp__.*$", "hooks": [crochet]},
                ]
            }
        }
    )
    cas = [
        ("intact", original, 0),
        ("conflit", "<<<<<<< avant\n" + original + "=======\n{}\n>>>>>>> après\n", 1),
        ("absent", None, 1),
        ("vide", "{}", 1),
        ("sans hook", json.dumps({"hooks": {"PreToolUse": []}}), 1),
        # --- la commande de chaque plateforme
        ("sans command", retouche(command=None), 1),
        ("sans commandWindows", retouche(commandWindows=None), 1),
        ("command sans l'option", retouche(command=sh.replace(" --codex", "")), 1),
        ("commandWindows sans l'option", retouche(commandWindows=cmd.replace(" --codex", "")), 1),
        ("une option d'un autre nom", retouche(command=sh.replace("--codex", "--codex-plus")), 1),
        ("commandWindows sans le garde", retouche(commandWindows="echo --codex"), 1),
        # les deux fragments cherchés jusqu'ici, dans une commande qui ne lance rien
        ("command qui affiche", retouche(command="echo garde_claude.py --codex"), 1),
        ("commandWindows qui affiche", retouche(commandWindows="echo garde_claude.py --codex"), 1),
        # sans le repli, un lanceur absent ne rend pas 2 : Codex laisserait passer
        ("command sans son repli", retouche(command=sh.replace(repli_sh, "")), 1),
        ("commandWindows sans son repli", retouche(commandWindows=cmd.replace(repli_cmd, "")), 1),
        ("command au repli muet", retouche(command=sh.replace(repli_sh, " || exit 2")), 1),
        # Codex ne lit un refus que dans le code 2 avec un motif sur la sortie d'erreur
        ("command au motif vide", retouche(command=sh.replace(motif, "")), 1),
        ("commandWindows au motif vide", retouche(commandWindows=cmd.replace(motif, ".")), 1),
        ("command au motif sur la sortie", retouche(command=sh.replace(" >&2", "")), 1),
        (
            "commandWindows au motif sur la sortie",
            retouche(commandWindows=cmd.replace(" 1>&2", "")),
            1,
        ),
        ("command au repli qui admet", retouche(command=sh.replace("exit 2", "exit 0")), 1),
        (
            "commandWindows au repli qui admet",
            retouche(commandWindows=cmd.replace("exit 2", "exit 0")),
            1,
        ),
        ("command sans le lanceur", retouche(command=sh.replace("lancer.sh", "lancer.cmd")), 1),
        (
            "commandWindows sans le lanceur",
            retouche(commandWindows=cmd.replace("lancer.cmd", "lancer.sh")),
            1,
        ),
        ("command d'un autre script", retouche(command=sh.replace("garde_claude", "autre")), 1),
        (
            "commandWindows d'un autre script",
            retouche(commandWindows=cmd.replace("garde_claude", "autre")),
            1,
        ),
        ("command hors de la racine", retouche(command=sh.replace("--show-toplevel", "HEAD")), 1),
        (
            "commandWindows hors de la racine",
            retouche(commandWindows=cmd.replace("--show-toplevel", "HEAD")),
            1,
        ),
        # le dossier des scripts est celui du dépôt : la forme de la racine du modèle, sous
        # `template/`, désigne dans un projet un lanceur qui n'existe pas
        (
            "command sous un autre dossier",
            retouche(command=sh.replace("$r/scripts/", "$r/template/scripts/")),
            1,
        ),
        (
            "commandWindows sous un autre dossier",
            retouche(commandWindows=cmd.replace("%i\\scripts\\", "%i\\template\\scripts\\")),
            1,
        ),
        ("command suivie d'une autre", retouche(command=sh + "; true"), 1),
        ("commandWindows suivie d'une autre", retouche(commandWindows=cmd + " & ver"), 1),
        ("command précédée d'une autre", retouche(command="true || " + sh), 1),
        ("commandWindows précédée d'une autre", retouche(commandWindows="ver || " + cmd), 1),
        # les options du garde, que la racine du modèle porte, restent admises
        (
            "command avec une option",
            retouche(command=sh.replace(" --codex", " --fusion session --codex")),
            0,
        ),
        (
            "commandWindows avec une option",
            retouche(commandWindows=cmd.replace(" --codex", " --branche main --codex")),
            0,
        ),
        ("un gestionnaire d'un autre type", retouche(type="prompt"), 1),
        # --- le contrat du filtre : ce qu'il retient
        ("matcher sans Bash", retouche(matcher="^mcp__.*$"), 1),
        ("matcher d'un autre outil", retouche(matcher="apply_patch"), 1),
        ("matcher illisible", retouche(matcher="("), 1),
        # `Bash` seul perd tous les outils MCP
        ("matcher sans MCP", retouche(matcher="Bash"), 1),
        ("matcher sans MCP, ancré", retouche(matcher="^Bash$"), 1),
        # un motif fait de lettres se compare mot à mot : `Bas` ne retient pas `Bash`
        ("matcher mot à mot, tronqué", retouche(matcher="Bas|mcp__temoin__outil"), 1),
        ("matcher mot à mot, entier", retouche(matcher="Bash|mcp__temoin__outil"), 0),
        # tout autre motif est cherché dans le nom, et non comparé au nom entier
        ("matcher cherché", retouche(matcher="Bas.|mcp__"), 0),
        ("deux groupes du garde", deux_groupes, 0),
        # --- le contrat du filtre : ce qu'il écarte
        ("matcher avec apply_patch", retouche(matcher="^(Bash|mcp__.*|apply_patch)$"), 1),
        ("matcher avec Edit", retouche(matcher="^(Bash|mcp__.*|Edit)$"), 1),
        ("matcher avec Write", retouche(matcher="^(Bash|mcp__.*|Write)$"), 1),
        ("matcher universel", retouche(matcher="*"), 1),
        ("matcher vide", retouche(matcher=""), 1),
        ("sans matcher", retouche(matcher=None), 1),
        ("un second groupe du garde, sur apply_patch", groupe_de_plus("apply_patch"), 1),
        ("un second groupe du garde, sur Edit", groupe_de_plus("Edit"), 1),
        ("un second groupe du garde, sur Write", groupe_de_plus("Write"), 1),
        ("un second groupe du garde, universel", groupe_de_plus("*"), 1),
        ("un second groupe du garde, sans filtre", groupe_de_plus(None), 1),
        ("un second groupe du garde, au filtre vide", groupe_de_plus(""), 1),
        # un second groupe qui ne retient aucun correctif ne change rien
        ("un second groupe du garde, sur un outil MCP", groupe_de_plus("^mcp__autre__"), 0),
        # un autre hook du projet sur les correctifs n'est pas le garde
        ("un autre hook sur apply_patch", groupe_de_plus("apply_patch", garde=False), 0),
    ]
    for nom, contenu, attendu in cas:
        if contenu is None:
            hooks.unlink(missing_ok=True)
        else:
            hooks.write_text(contenu, encoding="utf-8")
        r = subprocess.run(
            [sys.executable, "-"],
            input=script_du_garde_de_codex(rendu),
            check=False,
            cwd=rendu,
            capture_output=True,
            text=True,
        )
        assert r.returncode == attendu, (nom, r.stderr)


def test_historique_complet(rendre):
    rendu = rendre()
    doc = charger(rendu, HISTORIQUE)
    on = declencheurs(doc)
    assert set(on) == {"workflow_dispatch", "schedule"}
    assert on["schedule"] == [{"cron": "0 5 * * 1"}]
    assert doc["permissions"] == {"contents": "read"}
    assert set(doc["jobs"]) == {"historique"}
    job = doc["jobs"]["historique"]
    assert job["name"] == "historique"
    checkout, gitleaks, *_ = job["steps"]
    assert checkout["uses"].startswith("actions/checkout@")
    assert checkout["with"] == {"fetch-depth": 0, "persist-credentials": False}
    etapes_socle = charger(rendu, SOCLE)["jobs"]["secrets"]["steps"]
    (gitleaks_socle,) = [e for e in etapes_socle if "gitleaks" in e.get("uses", "")]
    assert gitleaks["uses"] == gitleaks_socle["uses"]
    assert gitleaks["env"] == gitleaks_socle["env"]
    assert "${{ secrets.GITHUB_TOKEN }}" in (rendu / HISTORIQUE).read_text(encoding="utf-8")


def test_historique_lance_la_porte(rendre):
    """Après gitleaks, la porte relit l'historique ; Python est posé comme dans le socle."""
    rendu = rendre()
    etapes = charger(rendu, HISTORIQUE)["jobs"]["historique"]["steps"]
    noms = [e.get("name") for e in etapes]
    (rang,) = [i for i, n in enumerate(noms) if n == "Confidentialité de l'historique"]
    (python_socle,) = [
        e
        for e in charger(rendu, SOCLE)["jobs"]["confidentialite"]["steps"]
        if e.get("uses", "").startswith("actions/setup-python@")
    ]
    assert etapes[rang - 1] == python_socle
    porte = etapes[rang]
    assert porte["run"] == (
        "python scripts/modele/confidentialite.py --exiger-prives --historique "
        "--acceptes .github/constats-acceptes.txt"
    )
    assert porte["env"] == {"MOTIFS_INTERDITS": "${{ secrets.MOTIFS_INTERDITS }}"}
    # la visibilité et la branche par défaut viennent de l'API, avant la porte, jamais de
    # github.event.repository (absent d'un déclenchement planifié)
    (lecture,) = [e for e in etapes[:rang] if e.get("name") == "Visibilité du dépôt"]
    assert lecture["env"] == {"GH_TOKEN": "${{ github.token }}"}
    assert "set -euo pipefail" in lecture["run"]
    assert "gh api" in lecture["run"]
    assert "DEPOT_PRIVE=" in lecture["run"] and "BRANCHE_DEFAUT=" in lecture["run"]
    assert '>> "$GITHUB_ENV"' in lecture["run"]
    assert "github.event.repository" not in (rendu / HISTORIQUE).read_text(encoding="utf-8")


def test_historique_hors_contextes_requis(rendre):
    rendu = rendre()
    ruleset = json.loads((rendu / ".github/modele/ruleset-main.json").read_text(encoding="utf-8"))
    regles = {r["type"]: r for r in ruleset["rules"]}
    contextes = {
        c["context"]
        for c in regles["required_status_checks"]["parameters"]["required_status_checks"]
    }
    assert contextes == {"socle / secrets", "socle / confidentialite", "texte-pr"}


def test_la_porte_recoit_la_visibilite_et_la_branche_par_defaut(rendre):
    """En CI, la visibilité réelle l'emporte, et la nature se lit sur la branche par défaut : dans
    le socle, pour le diff et les messages de commit ; dans `texte-pr`, pour le texte de la PR."""
    rendu = rendre()
    etapes = charger(rendu, SOCLE)["jobs"]["confidentialite"]["steps"]
    portes = [e for e in etapes if "confidentialite.py" in e.get("run", "")]
    assert [e["name"] for e in portes] == [
        "Confidentialité du diff",
        "Confidentialité des messages de commit",
    ]
    etapes_texte = charger(rendu, TEXTE_PR)["jobs"]["texte-pr"]["steps"]
    portes_texte = [e for e in etapes_texte if "confidentialite.py" in e.get("run", "")]
    assert [e["name"] for e in portes_texte] == [
        "Confidentialité et format du titre et du corps de la PR"
    ]
    for e in portes + portes_texte:
        assert e["env"]["DEPOT_PRIVE"] == "${{ github.event.repository.private }}", e["name"]
        branche = e["env"]["BRANCHE_DEFAUT"]
        assert branche == "${{ github.event.repository.default_branch }}", e["name"]


def test_etape_de_la_documentation(rendre):
    """La licence et la carte de la racine : l'avant-dernière étape du job `confidentialite`, juste
    avant la mémoire, pour qu'un refus n'arrête pas le contrôle du garde, avec la visibilité et la
    branche par défaut que lit la nature. La mémoire passe après elle : un refus de la licence ou
    de la carte la saute, la CI étant déjà rouge, et elle n'a rien à cacher à une étape qui la
    suivrait. Le job garde son seul `setup-python`. L'étape entière : un `continue-on-error` ou un
    `if:` ferait taire le refus."""
    etapes = charger(rendre(), SOCLE)["jobs"]["confidentialite"]["steps"]
    assert etapes[-2] == {
        "name": "La documentation de la racine (licence, carte)",
        "env": {
            "DEPOT_PRIVE": "${{ github.event.repository.private }}",
            "BRANCHE_DEFAUT": "${{ github.event.repository.default_branch }}",
        },
        "run": "python scripts/modele/documentation.py",
    }
    assert sum("setup-python" in e.get("uses", "") for e in etapes) == 1


def test_etape_de_la_memoire(rendre):
    """La mémoire de `CLAUDE.md` : la dernière étape du job `confidentialite`, sans `env`, sans
    `if:` ni `continue-on-error`. Elle avertit en annotation, et ne refuse pas encore : le budget
    franchi se refusera à la version suivante du modèle."""
    etapes = charger(rendre(), SOCLE)["jobs"]["confidentialite"]["steps"]
    assert etapes[-1] == {
        "name": "La mémoire de CLAUDE.md (budget)",
        "run": "python scripts/modele/documentation.py --memoire",
    }


def test_la_ci_ne_lance_pas_les_avertissements(rendre):
    """Les avertissements de la documentation ne se lancent qu'au `SessionStart` : aucun workflow,
    rendu ou du modèle, ne les appelle, par aucune de leurs deux options."""
    dossiers = [rendre() / ".github/workflows", RACINE / ".github/workflows"]
    dossiers.append(RACINE / "template/.github/workflows")
    fichiers = [f for d in dossiers if d.is_dir() for f in d.iterdir() if f.is_file()]
    assert fichiers
    for f in fichiers:
        texte = f.read_text(encoding="utf-8")
        for option in ("--avertissements", "--gabarits-vides"):
            assert option not in texte, (f.name, option)


ETAPE_DES_PLANS = "Les plans (.claude/plans)"
# Un plan conforme : il cite la ligne 2 de `src/a.py`, et chacune de ses tâches a une case.
MECA_CONFORME = "- `src/a.py:2` — `def f(` — la fonction existe déjà."
PLAN_CONFORME = plan_neuf(meca=MECA_CONFORME)
RESUME_CONFORME = "1 mécanismes vérifiés, 0 non vérifiés, 0 outils, 0 effets, 1 revues"
# Un plan en cours : sans « Effets cherchés », qu'exige seul un plan neuf (`--neuf`).
PLAN_EN_COURS = plan(meca=MECA_CONFORME)


@pytest.mark.skipif(SH is None, reason="aucun sh trouvé")
def test_etape_des_plans(rendre, env_isole, tmp_path):
    """Les plans d'une PR : l'étape précède « La documentation de la racine » et « La mémoire », sans
    second `setup-python` ni échappatoire. Le runner la lance par `bash -e`, le socle ne déclarant
    pas de shell ; le test la lance par `sh -e` (`dash` sous Ubuntu), plus strict, avec l'`env` de
    l'étape résolu sur un événement simulé. Elle vérifie en entier chaque plan que la PR ajoute, et
    sans ouvrir ses lieux chaque plan qu'elle modifie, dont les numéros de ligne dérivent avec le
    code. Au push sur la branche principale, un plan ajouté se vérifie aussi sans ouvrir ses lieux,
    vérifiés à la PR : une autre fusion a pu les décaler. Tout autre événement, ou aucun, vérifie
    en entier. Une base nulle ne contrôle rien ; une base inconnue arrête l'étape, au lieu de
    passer sur une liste vide. `-z` garde un nom non ASCII tel quel, la pathspec descend dans un
    sous-dossier, et chaque plan est lu, même après un refus, la liste des plans modifiés comprise.
    Un plan renommé compte pour ajouté et pour supprimé (`--no-renames`). Hors d'une base nulle,
    l'étape écrit « Plans ajoutés : N, modifiés : M, supprimés : S. » avant la ligne du push, les
    comptes lus par `wc -c` sur les octets nuls de `git diff -z`, un `wc` BSD compris. Un plan
    ajouté, renommé compris, reçoit `--neuf`, à la PR comme au push : sans « Effets cherchés », il
    refuse ; le même plan, modifié, passe, sans `--neuf`."""
    rendu = rendre()
    job = charger(rendu, SOCLE)["jobs"]["confidentialite"]
    noms = [e.get("name") for e in job["steps"]]
    assert noms[-3:] == [
        ETAPE_DES_PLANS,
        "La documentation de la racine (licence, carte)",
        "La mémoire de CLAUDE.md (budget)",
    ]
    assert sum("setup-python" in e.get("uses", "") for e in job["steps"]) == 1
    sans_echappatoire(job, ETAPE_DES_PLANS)
    # L'événement arrive par l'`env`, jamais par un `if:` (LE-62) : au push, le socle appelé par
    # `ci.yml` lit le `github` de l'appelant.
    env_etape = etape(rendu, ETAPE_DES_PLANS)["env"]
    assert env_etape == {"EVENEMENT": "${{ github.event_name }}"}
    run = etape(rendu, ETAPE_DES_PLANS)["run"]
    env = env_isole()
    env.pop("EVENEMENT", None)
    git(rendu, env, "init", "-q", "-b", "main")
    git(rendu, env, "config", "core.autocrlf", "false")
    (rendu / "src").mkdir()
    (rendu / "src/a.py").write_bytes(A_PY.encode("utf-8"))
    git(rendu, env, "add", "-A")
    git(rendu, env, "commit", "-q", "-m", "feat: base")
    base = git(rendu, env, "rev-parse", "HEAD").strip()
    temp = tmp_path / "runner-temp"
    temp.mkdir()
    env.update(
        RUNNER_TEMP=str(temp),
        PATH=str(Path(sys.executable).parent) + os.pathsep + env["PATH"],
    )

    def commit(depuis, fichiers):
        """Un commit sur `depuis` qui écrit `fichiers` ({chemin : texte}) ; il rend son SHA. Un
        texte à `None` retire le fichier."""
        git(rendu, env, "checkout", "-q", "--detach", depuis)
        for chemin, texte in fichiers.items():
            if texte is None:
                (rendu / chemin).unlink()
                continue
            (rendu / chemin).parent.mkdir(parents=True, exist_ok=True)
            (rendu / chemin).write_bytes(texte.encode("utf-8"))
        git(rendu, env, "add", "-A")
        git(rendu, env, "commit", "-q", "--allow-empty", "-m", "feat: essai")
        return git(rendu, env, "rev-parse", "HEAD").strip()

    def lancer(base, evenement="pull_request"):
        resolu = {"${{ github.event_name }}": evenement}
        r = subprocess.run(
            [SH, "-e", "-c", run],
            check=False,
            cwd=rendu,
            env={**env, "BASE": base, **{nom: resolu[e] for nom, e in env_etape.items()}},
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        return r.returncode, r.stdout + r.stderr

    commit(base, {".claude/plans/a.md": "# Un plan sans ses sections\n"})
    code, sortie = lancer(base)
    assert code != 0, sortie
    assert "plan : .claude/plans/a.md : section « Mécanismes annoncés » absente" in sortie, sortie
    commit(base, {"src/b.py": "x = 1\n"})
    assert lancer(base)[0] == 0
    code, sortie = lancer("0" * 40)
    assert code == 0, sortie
    assert "Base nulle : plans non contrôlés." in sortie, sortie
    code, sortie = lancer("1234abcd" * 5)  # une base absente du dépôt
    assert code != 0, sortie
    commit(base, {".claude/plans/réécriture.md": PLAN_CONFORME})
    code, sortie = lancer(base)
    assert code == 0, sortie
    assert f"plan : .claude/plans/réécriture.md : {RESUME_CONFORME}" in sortie, sortie
    commit(base, {".claude/plans/x/b.md": PLAN_CONFORME})
    code, sortie = lancer(base)
    assert code == 0, sortie
    assert f"plan : .claude/plans/x/b.md : {RESUME_CONFORME}" in sortie, sortie
    commit(base, {".claude/plans/a.md": "# Un plan\n", ".claude/plans/b.md": PLAN_CONFORME})
    code, sortie = lancer(base)
    assert code != 0, sortie
    assert f"plan : .claude/plans/b.md : {RESUME_CONFORME}" in sortie, sortie
    # La liste des plans modifiés passe même après le refus d'un plan ajouté : `a.md` ajouté et
    # refusé, `b.md`, présent dans la base, modifié et conforme.
    avec_b = commit(base, {".claude/plans/b.md": PLAN_CONFORME})
    commit(
        avec_b,
        {
            ".claude/plans/a.md": "# Un plan\n",
            ".claude/plans/b.md": PLAN_CONFORME.replace("- [ ]", "- [x]", 1),
        },
    )
    code, sortie = lancer(avec_b)
    assert code != 0, sortie
    assert "plan : .claude/plans/a.md : section « Mécanismes annoncés » absente" in sortie, sortie
    assert "plan : .claude/plans/b.md : 1 mécanismes, lieux non ouverts" in sortie, sortie
    # Un plan modifié qui perd une section refuse seul, sans aucun plan ajouté : `b.md`, conforme
    # dans la base, perd « Revues ».
    commit(avec_b, {".claude/plans/b.md": plan(meca=MECA_CONFORME, revues=None)})
    changes = git(rendu, env, "diff", "--name-status", "--no-renames", f"{avec_b}...HEAD")
    assert changes == "M\t.claude/plans/b.md\n", changes
    for evenement in ("pull_request", "push"):
        code, sortie = lancer(avec_b, evenement)
        assert code != 0, (evenement, sortie)
        assert "plan : .claude/plans/b.md : section « Revues » absente" in sortie, sortie
    # Une PR d'implémentation modifie son plan avec le code qu'il cite : deux lignes en tête du
    # fichier, une case cochée. Le plan modifié passe ; ajouté par ce même commit, il refuse.
    avec_le_plan = commit(base, {".claude/plans/p.md": PLAN_CONFORME})
    derive = {
        "src/a.py": "# un\n# deux\n" + A_PY,
        ".claude/plans/p.md": PLAN_CONFORME.replace("- [ ]", "- [x]", 1),
    }
    commit(avec_le_plan, derive)
    code, sortie = lancer(avec_le_plan)
    assert code == 0, sortie
    assert "plan : .claude/plans/p.md : 1 mécanismes, lieux non ouverts" in sortie, sortie
    commit(base, derive)
    code, sortie = lancer(base)
    assert code != 0, sortie
    assert "extrait absent de src/a.py:2" in sortie, sortie
    # Au push sur la branche principale, `BASE` est le commit d'avant (`github.event.before`).
    # Une autre PR, fusionnée entre la dernière CI de la PR du plan et sa fusion, a décalé la ligne
    # citée : le plan, que le commit de fusion ajoute, se vérifie sans ouvrir ses lieux, vérifiés
    # à la PR, et passe. Le même écart refuse à la PR, et sous tout autre événement, ou aucun.
    autre_fusion = commit(base, {"src/a.py": "# un\n# deux\n" + A_PY})
    commit(autre_fusion, {".claude/plans/p.md": PLAN_CONFORME})
    code, sortie = lancer(autre_fusion, "push")
    assert code == 0, sortie
    assert (
        "Push : un plan ajouté se vérifie sans ouvrir ses lieux, vérifiés à la PR, et comme un "
        "plan neuf."
    ) in sortie
    assert "plan : .claude/plans/p.md : 1 mécanismes, lieux non ouverts" in sortie, sortie
    for evenement in ("pull_request", "workflow_dispatch", ""):
        code, sortie = lancer(autre_fusion, evenement)
        assert code != 0, (evenement, sortie)
        assert "extrait absent de src/a.py:2" in sortie, (evenement, sortie)
        assert "Push :" not in sortie, (evenement, sortie)
    # Au push, un plan ajouté sans ses sections refuse toujours.
    commit(autre_fusion, {".claude/plans/a.md": "# Un plan sans ses sections\n"})
    code, sortie = lancer(autre_fusion, "push")
    assert code != 0, sortie
    assert "plan : .claude/plans/a.md : section « Mécanismes annoncés » absente" in sortie, sortie
    # Un plan renommé, puis rendu non conforme (un lieu faux), est un plan ajouté : sans
    # `--no-renames`, git le dirait renommé, ni ajouté ni modifié, et aucune liste ne le lirait.
    git(rendu, env, "checkout", "-q", "--detach", avec_le_plan)
    git(rendu, env, "mv", ".claude/plans/p.md", ".claude/plans/q.md")
    faux = PLAN_CONFORME.replace("`src/a.py:2`", "`src/a.py:3`", 1)
    assert faux != PLAN_CONFORME
    (rendu / ".claude/plans/q.md").write_bytes(faux.encode("utf-8"))
    git(rendu, env, "add", ".claude/plans/q.md")
    git(rendu, env, "commit", "-q", "-m", "feat: le plan renommé")
    renommes = git(
        rendu, env, "diff", "--name-status", "--diff-filter=R", f"{avec_le_plan}...HEAD"
    )
    assert renommes.startswith("R") and ".claude/plans/q.md" in renommes, renommes
    code, sortie = lancer(avec_le_plan)
    assert code != 0, sortie
    attendu = "plan : .claude/plans/q.md : Mécanismes annoncés, ligne 2 : extrait absent de "
    assert attendu + "src/a.py:3" in sortie, sortie

    # Un plan neuf : un plan ajouté qui n'a pas « Effets cherchés » refuse, à la PR comme au push
    # (`--neuf` à chaque appel des plans ajoutés) ; le même plan, modifié, passe, comme un plan en
    # cours ; renommé, il refuse comme un ajouté.
    ajoute = commit(base, {".claude/plans/e.md": PLAN_EN_COURS})
    for evenement in ("pull_request", "push"):
        code, sortie = lancer(base, evenement)
        assert code != 0, (evenement, sortie)
        assert f"plan : .claude/plans/e.md : {EFFETS_ABSENTE}" in sortie, (evenement, sortie)
    commit(ajoute, {".claude/plans/e.md": PLAN_EN_COURS.replace("- [ ]", "- [x]", 1)})
    for evenement in ("pull_request", "push"):
        code, sortie = lancer(ajoute, evenement)
        assert code == 0, (evenement, sortie)
        assert EFFETS_ABSENTE not in sortie, (evenement, sortie)
    git(rendu, env, "checkout", "-q", "--detach", ajoute)
    git(rendu, env, "mv", ".claude/plans/e.md", ".claude/plans/f.md")
    git(rendu, env, "commit", "-q", "-m", "feat: le plan en cours renommé")
    for evenement in ("pull_request", "push"):
        code, sortie = lancer(ajoute, evenement)
        assert code != 0, (evenement, sortie)
        assert f"plan : .claude/plans/f.md : {EFFETS_ABSENTE}" in sortie, (evenement, sortie)

    # La ligne de comptes : combien de plans la PR ajoute, modifie et supprime, hors d'une
    # base nulle.
    def comptes(ajoutes, modifies, supprimes):
        return f"Plans ajoutés : {ajoutes}, modifiés : {modifies}, supprimés : {supprimes}."

    commit(base, {".claude/plans/a.md": PLAN_CONFORME})
    code, sortie = lancer(base)
    assert code == 0, sortie
    assert comptes(1, 0, 0) in sortie, sortie
    commit(base, {"src/b.py": "x = 1\n"})
    code, sortie = lancer(base)
    assert code == 0, sortie
    assert comptes(0, 0, 0) in sortie, sortie
    commit(base, {".claude/plans/a.md": PLAN_CONFORME, ".claude/plans/b.md": PLAN_CONFORME})
    code, sortie = lancer(base)
    assert code == 0, sortie
    assert comptes(2, 0, 0) in sortie, sortie
    code, sortie = lancer("0" * 40)
    assert code == 0, sortie
    assert "Plans ajoutés" not in sortie, sortie
    # `a.md` ajouté et `b.md`, présent dans la base, modifié ; puis `b.md` retiré ; puis `b.md`
    # renommé en `c.md`, contenu égal : un renommage est un ajout et une suppression.
    avec_b = commit(base, {".claude/plans/b.md": PLAN_CONFORME})
    modifie = PLAN_CONFORME.replace("- [ ]", "- [x]", 1)
    commit(avec_b, {".claude/plans/a.md": PLAN_CONFORME, ".claude/plans/b.md": modifie})
    code, sortie = lancer(avec_b)
    assert code == 0, sortie
    assert comptes(1, 1, 0) in sortie, sortie
    commit(avec_b, {".claude/plans/b.md": None})
    code, sortie = lancer(avec_b)
    assert code == 0, sortie
    assert comptes(0, 0, 1) in sortie, sortie
    git(rendu, env, "checkout", "-q", "--detach", avec_b)
    git(rendu, env, "mv", ".claude/plans/b.md", ".claude/plans/c.md")
    git(rendu, env, "commit", "-q", "-m", "feat: le plan renommé sans changement")
    code, sortie = lancer(avec_b)
    assert code == 0, sortie
    assert comptes(1, 0, 1) in sortie, sortie
    # Au push, la ligne de comptes précède celle du push.
    code, sortie = lancer(avec_b, "push")
    assert code == 0, sortie
    assert comptes(1, 0, 1) in sortie, sortie
    assert sortie.index(comptes(1, 0, 1)) < sortie.index("Push : un plan ajouté"), sortie
    # Un `wc` BSD fait précéder son compte d'espaces : la ligne de comptes n'en garde aucun.
    # Le cas ne tourne pas sous Windows : l'étape ne tourne que sur le runner Ubuntu, où il passe.
    # Sous Windows, le chemin dépend du `sh` trouvé, et le lanceur de Git (`bin/sh.exe`) met
    # `/usr/bin` devant le faux `wc`, qui n'est alors pas appelé.
    if sys.platform != "win32":
        faux = tmp_path / "faux-wc"
        faux.mkdir()
        wc = faux / "wc"
        wc.write_text(
            "#!/bin/sh\n"
            ': > "$(dirname "$0")/temoin"\n'
            "printf '      %s\\n' \"$(/usr/bin/wc -c)\"\n",
            encoding="utf-8",
            newline="",
        )
        wc.chmod(0o755)
        chemin = env["PATH"]
        env["PATH"] = str(faux) + os.pathsep + chemin
        try:
            code, sortie = lancer(avec_b)
        finally:
            env["PATH"] = chemin
        assert (faux / "temoin").exists(), "le faux wc n'a pas été appelé"
        assert code == 0, sortie
        assert comptes(1, 0, 1) in sortie, sortie


def test_texte_pr_yml(rendre):
    """Le workflow du texte de la PR, seul à écouter `edited` (AM-2) : la confidentialité et le
    format du titre et du corps, déplacés du socle, puis les écarts à la spec et la tête relue
    (`texte_pr.py`), qui lit le corps dans son environnement, jamais dans ses arguments."""
    gabarit = RACINE / "template" / TEXTE_PR
    # il porte des expressions de GitHub : il n'est pas un gabarit Jinja, et il est rendu tel quel
    assert not gabarit.name.endswith(".jinja")
    texte_gabarit = gabarit.read_text(encoding="utf-8")
    assert "${{" in texte_gabarit
    assert "{%" not in texte_gabarit and "{#" not in texte_gabarit
    rendu = rendre()
    texte = (rendu / TEXTE_PR).read_text(encoding="utf-8")
    assert texte == texte_gabarit
    assert texte.splitlines()[0] == (
        "# Géré par le modèle — ne pas modifier ici (docs/modele/methode.md)."
    )
    # le `ci.yml` d'un projet déjà né, semé, écoute encore `edited` jusqu'à ce qu'il le retire ;
    # le workflow lui-même est géré : « ce fichier est semé » se lisait comme s'il parlait de lui
    entete = " ".join(ligne[1:].strip() for ligne in texte.splitlines() if ligne.startswith("#"))
    assert (
        "Le `ci.yml` d'un projet est semé : à sa mise à jour, un projet déjà né en retire `edited` "
        "lui-même"
    ) in entete
    assert "ce fichier est semé" not in entete.lower()

    # chaque action épinglée par SHA, celui du socle
    socle = dict(
        re.findall(r"uses:\s*([^@\s]+)@([0-9a-f]{40})", (rendu / SOCLE).read_text("utf-8"))
    )
    actions = re.findall(r"^\s*(?:-\s*)?uses:\s*(\S+)", texte, re.MULTILINE)
    assert actions
    for uses in actions:
        action, _, sha = uses.partition("@")
        assert re.fullmatch(r"[0-9a-f]{40}", sha), uses
        assert socle.get(action) == sha, uses

    doc = yaml.safe_load(texte)
    assert declencheurs(doc) == {
        "pull_request": {"types": ["opened", "edited", "synchronize", "reopened"]}
    }
    assert doc["concurrency"] == {"group": "texte-pr-${{ github.ref }}", "cancel-in-progress": True}
    assert doc["permissions"] == {"contents": "read", "pull-requests": "read", "issues": "read"}
    assert list(doc["jobs"]) == ["texte-pr"]
    job = doc["jobs"]["texte-pr"]
    assert job["name"] == "texte-pr"
    (checkout,) = [e for e in job["steps"] if e.get("uses", "").startswith("actions/checkout@")]
    assert checkout["with"]["fetch-depth"] == 0  # la nature se lit sur la branche par défaut

    # aucune échappatoire : un job sauté ou une étape tolérée compteraient « succès »
    sans_echappatoire(job, *ETAPES_TEXTE_PR)
    noms = [e.get("name") for e in job["steps"]]
    assert [n for n in noms if n in ETAPES_TEXTE_PR] == list(ETAPES_TEXTE_PR)

    deplacee = etape_texte_pr(rendu, "Confidentialité et format du titre et du corps de la PR")
    # la porte lit la liste privée, comme le socle, et l'exige ; le titre et le corps ; la
    # visibilité réelle et la branche par défaut, où se lit la nature
    assert deplacee["env"] == {
        "MOTIFS_INTERDITS": "${{ secrets.MOTIFS_INTERDITS }}",
        "DEPOT_PRIVE": "${{ github.event.repository.private }}",
        "BRANCHE_DEFAUT": "${{ github.event.repository.default_branch }}",
        "TITRE": "${{ github.event.pull_request.title }}",
        "CORPS": "${{ github.event.pull_request.body }}",
    }
    lignes = deplacee["run"].splitlines()
    assert (
        'python scripts/modele/confidentialite.py --exiger-prives --texte "$RUNNER_TEMP/pr.txt"'
    ) in lignes
    assert 'python scripts/modele/commits.py --titre "$TITRE"' in lignes
    api = etape_texte_pr(rendu, "Les issues que la PR ferme (API)")
    assert api["env"] == {
        "GH_TOKEN": "${{ github.token }}",
        "DEPOT": "${{ github.repository }}",
        "NUMERO": "${{ github.event.pull_request.number }}",
    }
    # la réponse de l'API, écrite dans le fichier que lit l'étape du script, plus bas
    ecrits = re.findall(r'> ("\$RUNNER_TEMP/[^"]*")', api["run"])
    assert ecrits == ['"$RUNNER_TEMP/fermetures.json"'], ecrits
    for fragment in (
        "closingIssuesReferences",
        "totalCount",
        "-f owner=",  # -F changerait en booléen ou en nombre un dépôt nommé `true` ou `null`
        "-f name=",
        "-F n=",
        "|| true",  # le code de gh mis de côté : c'est texte_pr.py qui juge la réponse
    ):
        assert fragment in api["run"], fragment
    script = etape_texte_pr(rendu, "Les écarts à la spec et la tête relue")
    assert script["env"] == {
        "CORPS": "${{ github.event.pull_request.body }}",
        "AUTEUR": "${{ github.event.pull_request.user.login }}",
        "TETE": "${{ github.event.pull_request.head.sha }}",
    }
    assert script["run"] == (
        'python scripts/modele/texte_pr.py --fermetures "$RUNNER_TEMP/fermetures.json"'
    )
    assert script["run"].endswith(" --fermetures " + ecrits[0])  # le fichier que l'API a écrit
    for e in job["steps"]:
        for ligne in e.get("run", "").splitlines():
            if "texte_pr.py" in ligne:
                assert "CORPS" not in ligne, ligne


def test_secrets_chiffres_controles(rendre):
    etapes = charger(rendre(), SOCLE)["jobs"]["secrets"]["steps"]
    python = next(i for i, e in enumerate(etapes) if "setup-python" in e.get("uses", ""))
    controle = next(
        i
        for i, e in enumerate(etapes)
        if e.get("run") == "python scripts/modele/verifier_secrets.py"
    )
    assert python < controle
    depot = yaml.safe_load(Path(CI).read_text(encoding="utf-8"))["jobs"]["secrets"]["steps"]
    assert any(e.get("run") == "python template/scripts/modele/verifier_secrets.py" for e in depot)
