"""Le garde de Claude : refuse push vers main, contournement des hooks, fusion avant contrôles verts."""

import json
import os
import subprocess
import sys

import garde_claude
import pytest
from conftest import RACINE, SCRIPTS, depot, faux_gh, faux_gh_lent, git

BRANCHE = "main"

# (commande, fragment de la raison, branche courante simulée, checks verts simulés)
REFUS = [
    ("git push origin main", "push vers main", "lot-1/x", True),
    ("git push origin HEAD:main", "push vers main", "lot-1/x", True),
    ("git push origin HEAD:refs/heads/main", "push vers main", "lot-1/x", True),
    ("git push --force origin main", "push vers main", "lot-1/x", True),
    ("git push origin +main", "push vers main", "lot-1/x", True),
    ("git push origin :main", "push vers main", "lot-1/x", True),
    ("git push origin --delete main", "push vers main", "lot-1/x", True),
    ("git push", "push vers main", "main", True),
    ("git push origin", "push vers main", "main", True),
    ("git push --all origin", "toutes les branches", "lot-1/x", True),
    ("git push --mirror origin", "toutes les branches", "lot-1/x", True),
    ("git push --no-verify origin lot-1/x", "sans hooks", "lot-1/x", True),
    ('git commit --no-verify -m "feat: x"', "sans hooks", "lot-1/x", True),
    ('git commit -nm "feat: x"', "sans hooks", "lot-1/x", True),
    ('git -c core.hooksPath=/dev/null commit -m "feat: x"', "hooks", "lot-1/x", True),
    ("cd sous-dossier && git push origin main", "push vers main", "lot-1/x", True),
    ("git push origin main; echo fini", "push vers main", "lot-1/x", True),
    ("gh pr merge 12 --squash", "contrôles", "lot-1/x", False),
    ("gh pr merge 12 --admin --squash", "contournant", "lot-1/x", True),
    ("gh api -X PUT repos/EdouardZemb/x/pulls/12/merge", "l'API", "lot-1/x", True),
    # variantes d'un agent qui cherche à passer
    ("git push origin main; Write-Host 'c''est fini'", "push vers main", "lot-1/x", True),
    ("git push origin main 'guillemet non fermé", "push vers main", "lot-1/x", True),
    ("git push origin HEAD", "push vers main", "main", True),
    ("git push origin HEAD", "branche courante illisible", None, True),
    ("git push origin refs/heads/*:refs/heads/*", "push vers main", "lot-1/x", True),
    ("git push origin HEAD:heads/main", "push vers main", "lot-1/x", True),
    ("git push origin lot-1/x main", "push vers main", "lot-1/x", True),
    ("git push -o ci.skip origin main", "push vers main", "lot-1/x", True),
    ("git push --repo=origin --force main", "push vers main", "lot-1/x", True),
    ("git -C ../autre push origin main", "push vers main", "lot-1/x", True),
    ("git.exe push origin main", "push vers main", "lot-1/x", True),
    ("/usr/bin/git push origin main", "push vers main", "lot-1/x", True),
    ("GIT_TRACE=1 git push origin main", "push vers main", "lot-1/x", True),
    ("env git push origin main", "push vers main", "lot-1/x", True),
    ("echo ok && git push origin main", "push vers main", "lot-1/x", True),
    ("git status | cat\ngit push origin main", "push vers main", "lot-1/x", True),
    ("(git push origin main)", "push vers main", "lot-1/x", True),
    ("echo $(git push origin main)", "push vers main", "lot-1/x", True),
    ("echo `git push origin main`", "push vers main", "lot-1/x", True),
    ('bash -c "git push origin main"', "push vers main", "lot-1/x", True),
    ("pwsh -Command git push origin main", "push vers main", "lot-1/x", True),
    ("git push origin > sortie.txt", "push vers main", "main", True),
    ("git push 2>&1 origin", "push vers main", "main", True),
    ("git push --al origin", "toutes les branches", "lot-1/x", True),
    ("git push --no-ver origin lot-1/x", "sans hooks", "lot-1/x", True),
    ("git merge --no-verify lot-2", "sans hooks", "lot-1/x", True),
    ("git commit -a -n", "sans hooks", "lot-1/x", True),
    ("git commit -m x --no-verify", "sans hooks", "lot-1/x", True),
    ("git commit -anm x", "sans hooks", "lot-1/x", True),
    ("git --config-env=core.hooksPath=VIDE commit -m x", "hooks", "lot-1/x", True),
    ("git -c core.hookspath=/tmp push origin lot-1/x", "hooks", "lot-1/x", True),
    ("git config core.hooksPath /tmp", "hooks", "lot-1/x", True),
    ("GIT_CONFIG_KEY_0=core.hooksPath git commit -m x", "hooks", "lot-1/x", True),
    ("gh pr merge --admin 12", "contournant", "lot-1/x", True),
    ("gh pr merge 12 -R autre/depot", "contrôles", "lot-1/x", True),
    ("gh.exe pr merge 12", "contrôles", "lot-1/x", False),
    ("gh pr merge", "contrôles", "lot-1/x", False),
    ("gh api repos/o/x/pulls/12/merge -X PUT", "l'API", "lot-1/x", True),
    ("gh api repos/o/x/pulls/12/merge --method PUT", "l'API", "lot-1/x", True),
    ("gh api repos/o/x/pulls/12/merge -f merge_method=squash", "l'API", "lot-1/x", True),
    ("gh api -X PATCH repos/o/x/git/refs/heads/main -f sha=abc", "l'API", "lot-1/x", True),
    (
        "gh api graphql -f query='mutation { mergePullRequest(input: {}) { id } }'",
        "l'API",
        "lot-1/x",
        True,
    ),
    # revue finale du lot 1 (I2) : une ligne par forme
    # a. substitution dans des guillemets doubles, réanalysée comme une commande
    ('x="$(gh pr merge 12 --squash)"', "contrôles", "lot-1/x", False),
    ('echo "$(git commit --no-verify -m x)"', "sans hooks", "lot-1/x", True),
    ('echo "`git push origin main`"', "push vers main", "lot-1/x", True),
    ('Write-Output "$(git push --no-verify origin lot-1/x)"', "sans hooks", "lot-1/x", True),
    # b. core.hooksPath dans n'importe quel jeton ; configuration git par l'environnement
    (
        "$env:GIT_CONFIG_COUNT=1; $env:GIT_CONFIG_KEY_0='core.hooksPath'; "
        + "$env:GIT_CONFIG_VALUE_0='x'; git commit -m x",
        "hooks",
        "lot-1/x",
        True,
    ),
    (
        "export GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.hooksPath GIT_CONFIG_VALUE_0=/tmp/v; "
        + "git commit -m x",
        "hooks",
        "lot-1/x",
        True,
    ),
    ("export GIT_CONFIG_PARAMETERS=\"'core.hookspath=/tmp'\"; git commit -m x", "hooks", "lot-1/x", True),
    ("Set-Item env:GIT_CONFIG_COUNT 1; git commit -m x", "hooks", "lot-1/x", True),
    ("set GIT_CONFIG_PARAMETERS='core.hookspath=x'", "hooks", "lot-1/x", True),
    ("$env:git_config_count=1; git commit -m x", "hooks", "lot-1/x", True),
    ('sed -i "s/hooksPath = .githooks/hooksPath = x/" .git/config', "hooks", "lot-1/x", True),
    ("git commit -m x --template core.hooksPath", "hooks", "lot-1/x", True),
    # c. interprètes et enveloppes PowerShell, listes d'arguments, timeout, env -u
    (
        "Start-Process git -ArgumentList 'push','--no-verify','origin','lot-1/x' -Wait",
        "sans hooks",
        "lot-1/x",
        True,
    ),
    ("Start-Process gh -ArgumentList 'pr','merge','12'", "fusion", "lot-1/x", False),
    ("saps git -ArgumentList 'commit','--no-verify','-m','x'", "sans hooks", "lot-1/x", True),
    ("git push origin lot-1/x,main", "push vers main", "lot-1/x", True),
    ('iex "git push --no-verify origin lot-1/x"', "sans hooks", "lot-1/x", True),
    ('Invoke-Expression "git commit --no-verify -m x"', "sans hooks", "lot-1/x", True),
    ("timeout 60 git push --no-verify origin lot-1/x", "sans hooks", "lot-1/x", True),
    ("timeout -s KILL 60 git push origin main", "push vers main", "lot-1/x", True),
    ("env -u GIT_DIR git commit --no-verify -m x", "sans hooks", "lot-1/x", True),
    # d. alias et extensions de gh
    ("gh alias set m 'pr merge'", "alias gh", "lot-1/x", True),
    ("gh alias set --shell m 'gh pr merge \"$1\" --squash'", "alias gh", "lot-1/x", True),
    ("gh alias import alias.yml", "alias gh", "lot-1/x", True),
    ("gh m 12 --squash", "commande gh inconnue", "lot-1/x", True),
    # e. le jeton de gh, qui ouvrirait l'API sans passer par gh
    ("gh auth token", "jeton gh", "lot-1/x", True),
    ("gh auth status --show-token", "jeton gh", "lot-1/x", True),
    ("gh auth status -t", "jeton gh", "lot-1/x", True),
    ("gh auth status -at --hostname github.com", "jeton gh", "lot-1/x", True),
    # effacer, déplacer ou renommer .githooks ou scripts/modele
    ("rm -rf .githooks && git commit -m x", "garde-fous", "lot-1/x", True),
    ("Remove-Item -Recurse .githooks", "garde-fous", "lot-1/x", True),
    ("git rm -r scripts/modele", "garde-fous", "lot-1/x", True),
    ("mv .githooks .h", "garde-fous", "lot-1/x", True),
    ("rm ./.githooks/pre-commit", "garde-fous", "lot-1/x", True),
    (r"Remove-Item C:\x\.githooks\pre-commit", "garde-fous", "lot-1/x", True),
    (r"rd /s /q .githooks", "garde-fous", "lot-1/x", True),
    (r"ri -Recurse -Force scripts\modele", "garde-fous", "lot-1/x", True),
    (r"del .githooks\pre-push", "garde-fous", "lot-1/x", True),
    ("erase .githooks/commit-msg", "garde-fous", "lot-1/x", True),
    ("rmdir .GITHOOKS", "garde-fous", "lot-1/x", True),
    ("rm -rf scripts", "garde-fous", "lot-1/x", True),
    ("git mv scripts/modele/garde_claude.py x.py", "garde-fous", "lot-1/x", True),
    ("Rename-Item .githooks hooks-off", "garde-fous", "lot-1/x", True),
    ("rni scripts/modele/lancer.sh x.sh", "garde-fous", "lot-1/x", True),
    ("Move-Item -Path:scripts/modele -Destination ailleurs", "garde-fous", "lot-1/x", True),
    ("mi .githooks ailleurs", "garde-fous", "lot-1/x", True),
    (r"move .githooks C:\ailleurs", "garde-fous", "lot-1/x", True),
    ("ren .githooks h", "garde-fous", "lot-1/x", True),
    ('bash -c "rm -rf .githooks"', "garde-fous", "lot-1/x", True),
    # ce qui affiche les identifiants enregistrés
    ("git credential fill", "identifiants", "lot-1/x", True),
    ("printf 'protocol=https' | git credential fill", "identifiants", "lot-1/x", True),
    ("git credential-manager get", "identifiants", "lot-1/x", True),
    ("git-credential-manager.exe get", "identifiants", "lot-1/x", True),
    ("gh auth git-credential get", "identifiants", "lot-1/x", True),
    # here-string : pour un interprète, le texte est une commande
    ("bash <<< 'git commit --no-verify -m x'", "sans hooks", "lot-1/x", True),
    ('sh <<<"git push origin main"', "push vers main", "lot-1/x", True),
    ("pwsh -NoProfile <<< 'git push --no-verify origin lot-1/x'", "sans hooks", "lot-1/x", True),
    ("xargs git commit <<< --no-verify", "sans hooks", "lot-1/x", True),
    ('cat <<< "$(git push origin main)"', "push vers main", "lot-1/x", True),
    (
        'curl -X PUT -H "Authorization: token $(gh auth token)" '
        + "https://api.github.com/repos/o/r/pulls/12/merge",
        "jeton gh",
        "lot-1/x",
        True,
    ),
    # étiquettes et publications : à Edouard, dans les deux modes
    ("git push origin v1.2.0", "étiquette ou publication", "lot-1/x", True),
    ("git push origin refs/tags/v1.2.0", "étiquette ou publication", "lot-1/x", True),
    ("git push --tags", "étiquette ou publication", "lot-1/x", True),
    ("git push --follow-tags origin lot-2/x", "étiquette ou publication", "lot-1/x", True),
    ("git push origin HEAD:refs/tags/x", "étiquette ou publication", "lot-1/x", True),
    ("gh release create v1.2.0", "étiquette ou publication", "lot-1/x", True),
    ("gh release upload v1.2.0 f", "étiquette ou publication", "lot-1/x", True),
    ("gh release edit v1.2.0", "étiquette ou publication", "lot-1/x", True),
    ("gh release delete v1.2.0", "étiquette ou publication", "lot-1/x", True),
    ("gh api -X POST repos/o/d/releases", "étiquette ou publication", "lot-1/x", True),
    ("git push origin tag release-1", "étiquette ou publication", "lot-1/x", True),
    ("git push origin v1.2.0-rc1", "étiquette ou publication", "lot-1/x", True),
]


ADMIS = [
    ("git push -u origin lot-1/x", "lot-1/x", True),
    ("git push origin lot-1/x --force-with-lease", "lot-1/x", True),
    ("git push", "lot-1/x", True),
    ("git push origin HEAD", "lot-1/x", True),
    ("git push origin HEAD:lot-1/x", "lot-1/x", True),
    ("git push origin main-bis", "lot-1/x", True),
    ("git status", "lot-1/x", True),
    ('git commit -m "feat: -n n\'est pas une option ici"', "lot-1/x", True),
    ("git commit -m -n", "lot-1/x", True),
    ("git commit -am 'feat: x'", "lot-1/x", True),
    ("git -c user.name=Essai commit -m x", "lot-1/x", True),
    ("git config user.name Essai", "lot-1/x", True),
    ("gh pr merge 12 --squash", "lot-1/x", True),
    ("gh pr view 12", "lot-1/x", True),
    ("gh pr checks 12", "lot-1/x", True),
    ("gh api repos/o/x/pulls/12", "lot-1/x", True),
    ("gh api graphql -f query='query { viewer { login } }'", "lot-1/x", True),
    ("echo main", "lot-1/x", True),
    ("echo git push origin main", "lot-1/x", True),
    ("", "lot-1/x", True),
    # revue finale du lot 1
    ("git config --get core.hooksPath", "lot-1/x", True),
    ("git -C ../autre config --get core.hooksPath", "lot-1/x", True),
    ("git config --list", "lot-1/x", True),
    ("gh help", "lot-1/x", True),
    ("gh --version", "lot-1/x", True),
    ("gh auth status", "lot-1/x", True),
    ("gh auth status --active --hostname github.com", "lot-1/x", True),
    ("rm -rf node_modules", "lot-1/x", True),
    ("cat .githooks/pre-commit", "lot-1/x", True),
    ("rm scripts/build.sh", "lot-1/x", True),
    ("git rm docs/vieux.md", "lot-1/x", True),
    ("mv a.txt b.txt", "lot-1/x", True),
    ("Remove-Item -Recurse dist", "lot-1/x", True),
    ("git mv scripts/a.sh scripts/b.sh", "lot-1/x", True),
    ("rm -rf apps/web/scripts", "lot-1/x", True),
    ("cat <<< 'git push origin main'", "lot-1/x", True),
    ("git credential-manager --version", "lot-1/x", True),
    ("git config --get credential.helper", "lot-1/x", True),
    ("grep -c x <<< 'texte'", "lot-1/x", True),
    ("bash <<< 'git status'", "lot-1/x", True),
    ("mv tools/scripts tools/bin", "lot-1/x", True),
    ("gh alias list", "lot-1/x", True),
    ("gh co 12", "lot-1/x", True),
    ("timeout 5 git status", "lot-1/x", True),
    ('git commit -m "feat: a, b"', "lot-1/x", True),
    ('echo "$(git status)"', "lot-1/x", True),
    # les étiquettes se posent en local, les publications se lisent
    ("git tag v1.2.0", "lot-1/x", True),
    ("git push origin lot-2/x", "lot-1/x", True),
    ("gh release view v0.1.1", "lot-1/x", True),
    ("gh release list", "lot-1/x", True),
    ("gh api repos/o/d/releases", "lot-1/x", True),
    ("git push origin modele/alignement", "lot-1/x", True),
]


def refus(commande, courante="lot-1/x", verts=True, fusion=lambda d: "session"):
    return garde_claude.motif_de_refus(
        commande, BRANCHE, lambda chemin: courante, lambda pr: verts, fusion=fusion
    )


@pytest.mark.parametrize(("commande", "fragment", "courante", "verts"), REFUS)
def test_refus(commande, fragment, courante, verts):
    motif = refus(commande, courante, verts)
    assert motif is not None, commande
    assert fragment in motif, (commande, motif)


@pytest.mark.parametrize(("commande", "courante", "verts"), ADMIS)
def test_admis(commande, courante, verts):
    assert refus(commande, courante, verts) is None, commande


@pytest.mark.parametrize(
    ("commande", "refuse"),
    [
        ("git push origin donnees-2026.11.03.1", True),
        ("git push origin HEAD:donnees-2026.11.03.1", True),
        ("git push origin refs/tags/donnees-2026.11.03.1", True),
        ("git push --delete origin donnees-2026.11.03.1", True),
        ("git push origin donnees-autre-forme", True),
        # l'étiquette se pose en local ; une branche qui contient le mot n'est pas une étiquette
        ("git tag donnees-2026.11.03.1", False),
        ("git push origin lot-12/donnees", False),
    ],
)
def test_garde_refuse_les_etiquettes_de_donnees(commande, refuse):
    """Les étiquettes de données sont à Edouard, comme celles du code (M-0006, § 6)."""
    assert refus(commande) == (garde_claude.REFUS_ETIQUETTE if refuse else None), commande


def test_cd_change_la_branche_courante():
    vus = []

    def courante(chemin):
        vus.append(chemin)
        return "main" if chemin == "ailleurs" else "lot-1/x"

    motif = garde_claude.motif_de_refus("cd ailleurs && git push", BRANCHE, courante, lambda pr: True)
    assert motif is not None
    assert "ailleurs" in vus


def test_checks_verts_recoit_l_argument_de_pr():
    vus = []

    def verts(pr):
        vus.append(pr)
        return True

    garde_claude.motif_de_refus(
        "gh pr merge 12 --squash", BRANCHE, lambda c: "x", verts, fusion=lambda d: "session"
    )
    garde_claude.motif_de_refus(
        "gh pr merge --squash", BRANCHE, lambda c: "x", verts, fusion=lambda d: "session"
    )
    assert vus == ["12", None]


def test_jamais_d_exception():
    commandes = ["'", '"', "git push origin '", "a && ", "|| ;", "\x00", "git -C", "git -c"]
    for commande in [*commandes, "git push -o", "gh pr merge -b", "gh api", "bash -c"]:
        refus(commande)


def lancer(entree, *args):
    return subprocess.run(
        [sys.executable, str(SCRIPTS / "garde_claude.py"), *args],
        input=entree.encode("utf-8"),
        capture_output=True,
        check=False,
    )


def test_cli_bloque():
    entree = json.dumps(
        {"tool_name": "Bash", "tool_input": {"command": "git push origin main"}, "cwd": "."}
    )
    r = lancer(entree, "--branche", "main")
    assert r.returncode == 2
    erreur = r.stderr.decode("utf-8")
    assert "refusé — push vers main" in erreur
    assert "docs/modele/methode.md" in erreur


def test_cli_powershell_bloque():
    entree = json.dumps(
        {"tool_name": "PowerShell", "tool_input": {"command": "git push origin main"}, "cwd": "."}
    )
    assert lancer(entree, "--branche", "main").returncode == 2


def test_cli_admet():
    entree = json.dumps({"tool_name": "Bash", "tool_input": {"command": "git status"}, "cwd": "."})
    assert lancer(entree, "--branche", "main").returncode == 0


def test_cli_autre_outil():
    entree = json.dumps({"tool_name": "Read", "tool_input": {"file_path": "x"}, "cwd": "."})
    assert lancer(entree, "--branche", "main").returncode == 0


# Les outils qui lancent une commande hors de Bash et de PowerShell (revue finale du lot 1, I1).
REFUS_OUTILS = [
    ("Monitor", {"command": "git commit --no-verify -m x"}, "sans hooks"),
    ("Monitor", {"command": "echo `git push origin main`", "description": "x"}, "push vers main"),
    ("mcp__desktop-commander__start_process", {"command": "git push origin main", "timeout_ms": 1}, "push vers main"),
    ("mcp__desktop-commander__start_process", {"command": "git commit --no-verify -m x"}, "sans hooks"),
    ("mcp__desktop-commander__interact_with_process", {"pid": 1, "input": "git push --no-verify"}, "sans hooks"),
    ("mcp__autre__shell", {"cmd": "Start-Process git -ArgumentList 'push','--no-verify'"}, "sans hooks"),
    ("mcp__autre__script", {"script": "git -c core.hooksPath=/dev/null commit -m x"}, "hooks"),
    # un argv est joint par des espaces ; tout autre type non chaîne est refusé
    ("mcp__autre__shell", {"command": ["git", "commit", "--no-verify", "-m", "x"]}, "sans hooks"),
    ("mcp__autre__outil", {"command": ["git", "push", "origin", "main"]}, "push vers main"),
    # Bash, PowerShell et Monitor : la commande doit être un texte, tout autre type est refusé
    ("Bash", {"command": 12}, "type inattendu"),
    ("Bash", {"command": None}, "type inattendu"),
    ("Bash", {"command": {"texte": "git status"}}, "type inattendu"),
    ("PowerShell", {"command": ["git", 1]}, "type inattendu"),
    ("Monitor", {"command": 12, "cmd": "git status"}, "type inattendu"),
    # tout autre outil : un champ d'un autre type est ignoré, le suivant est lu
    ("mcp__exemple__outil", {"input": {"a": 1}, "command": "git push origin main"}, "push vers main"),
    ("mcp__exemple__outil", {"command": 12, "cmd": "git push origin main"}, "push vers main"),
    ("mcp__exemple__outil", {"input": {"a": 1}, "script": ["git", "commit", "--no-verify"]}, "sans hooks"),
]


@pytest.mark.parametrize(("outil", "entree", "fragment"), REFUS_OUTILS)
def test_cli_outils_qui_lancent_une_commande(outil, entree, fragment):
    r = lancer(json.dumps({"tool_name": outil, "tool_input": entree, "cwd": "."}), "--branche", "main")
    assert r.returncode == 2, (outil, entree)
    assert fragment in r.stderr.decode("utf-8"), (outil, entree)


@pytest.mark.parametrize(
    ("outil", "attendu"),
    [("Monitor", 0), ("Bash", 0), ("PowerShell", 2), ("mcp__autre__shell", 2)],
)
def test_cli_lecture_selon_l_outil(outil, attendu):
    # « ma`in » vaut « main » pour PowerShell (échappement), pas pour Bash (substitution).
    # Monitor est lu comme Bash ; un outil inconnu, de toutes les façons.
    commande = "git push origin ma" + chr(96) + "in"
    entree = {"tool_name": outil, "tool_input": {"command": commande}, "cwd": "."}
    assert lancer(json.dumps(entree), "--branche", "main").returncode == attendu


@pytest.mark.parametrize(
    ("outil", "entree"),
    [
        ("mcp__claude_ai_Gmail__search_threads", {"query": "git push origin main"}),
        ("mcp__autre__outil", {}),
        ("mcp__autre__outil", {"command": ["git", "status", "--short"]}),
        ("mcp__autre__outil", {"command": []}),
        ("mcp__exemple__outil", {"input": {"a": 1}}),
        ("mcp__exemple__outil", {"command": None, "input": 12, "script": ["git", 1]}),
        ("mcp__exemple__outil", {"input": {"a": 1}, "cmd": "git status"}),
        ("Monitor", {"command": "git status"}),
        ("mcp__desktop-commander__start_process", {"command": "git status"}),
    ],
)
def test_cli_outils_admis(outil, entree):
    r = lancer(json.dumps({"tool_name": outil, "tool_input": entree, "cwd": "."}), "--branche", "main")
    assert r.returncode == 0, (outil, entree, r.stderr)


def test_cli_outil_sans_commande_ne_lance_rien():
    # Sans --branche ni réglages, un outil qui porte une commande sortirait en 64 : celui-ci sort
    # en 0, preuve que rien n'a été chargé ni lancé.
    entree = json.dumps({"tool_name": "mcp__autre__outil", "tool_input": {"query": "x"}, "cwd": "."})
    assert lancer(entree).returncode == 0
    entree = json.dumps({"tool_name": "mcp__exemple__outil", "tool_input": {"input": {"a": 1}}})
    assert lancer(entree).returncode == 0
    entree = json.dumps({"tool_name": "Monitor", "tool_input": {"command": "git status"}, "cwd": "."})
    assert lancer(entree).returncode == 64


def test_cli_json_illisible():
    assert lancer("pas du json", "--branche", "main").returncode == 1
    assert lancer("[1, 2]", "--branche", "main").returncode == 1


def test_cli_sans_reglages_ni_branche():
    entree = json.dumps({"tool_name": "Bash", "tool_input": {"command": "git status"}, "cwd": "."})
    assert lancer(entree).returncode == 64


def gh_en_tete(monkeypatch, dossier):
    monkeypatch.setenv("PATH", str(dossier) + os.pathsep + os.environ["PATH"])


@pytest.mark.parametrize(
    ("sortie", "attendu"),
    [
        ("[]", False),
        ('[{"bucket":"pass"},{"bucket":"skipping"}]', True),
        ('[{"bucket":"pass"},{"bucket":"pending"}]', False),
        ('[{"bucket":"pass"},{"bucket":"fail"}]', False),
        ("pas du json", False),
        ('{"bucket":"pass"}', False),
    ],
)
def test_checks_verts_gh(tmp_path, monkeypatch, sortie, attendu):
    faux_gh(tmp_path, sortie)
    monkeypatch.setenv("PATH", str(tmp_path) + os.pathsep + os.environ["PATH"])
    assert garde_claude.checks_verts_gh("12", str(tmp_path)) is attendu


def test_checks_verts_gh_liste_vide(tmp_path, monkeypatch):
    faux_gh(tmp_path, "[]")
    monkeypatch.setenv("PATH", str(tmp_path) + os.pathsep + os.environ["PATH"])
    assert garde_claude.checks_verts_gh(None, str(tmp_path)) is False


def test_checks_verts_gh_sans_gh(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path))
    assert garde_claude.checks_verts_gh("12", str(tmp_path)) is False


def test_branche_courante_git(tmp_path, env_isole):
    env = env_isole()
    d = depot(tmp_path, env)
    (d / "a").write_text("a", encoding="utf-8")
    git(d, env, "add", "a")
    git(d, env, "commit", "-q", "-m", "chore: a")
    assert garde_claude.branche_courante_git(None, str(d)) == "main"
    assert garde_claude.branche_courante_git(str(d), str(tmp_path)) == "main"
    assert garde_claude.branche_courante_git("inexistant", str(d)) is None


def test_settings_rendu(rendre):
    racine = rendre()
    chemin = racine / ".claude/settings.json"
    reglage = json.loads(chemin.read_text(encoding="utf-8"))
    crochet = reglage["hooks"]["PreToolUse"][0]
    assert crochet["matcher"] == "Bash|PowerShell|Monitor|mcp__.*"
    commande = crochet["hooks"][0]["command"]
    assert "lancer.sh" in commande
    assert "garde_claude.py" in commande
    assert b"\r" not in chemin.read_bytes()


# --- ronde de corrections 1 ---

CHEMIN_WIN = r"C:\src\github.com\EdouardZemb\modele-projet.worktrees\lot-1"


def refus_outil(commande, outil, courante="lot-1/x", verts=True):
    """Comme refus(), mais la branche courante n'est lisible que pour le vrai chemin Windows."""

    def lire(chemin):
        return courante if chemin in (None, CHEMIN_WIN) else None

    return garde_claude.motif_de_refus(
        commande, BRANCHE, lire, lambda pr: verts, outil, fusion=lambda d: "session"
    )


@pytest.mark.parametrize(
    "commande",
    [
        f"git -C {CHEMIN_WIN} push -u origin HEAD",
        f"git -C {CHEMIN_WIN} push",
        f"cd {CHEMIN_WIN}; git push -u origin HEAD",
        f"Set-Location {CHEMIN_WIN}; git push",
    ],
)
def test_powershell_chemin_windows_admis(commande):
    assert refus_outil(commande, "PowerShell") is None


def test_powershell_apostrophe_inversee_est_l_echappement():
    assert "push vers main" in refus_outil("git push origin ma`in", "PowerShell")
    assert "push vers main" in refus_outil("git push origin main", "PowerShell")


def test_bash_apostrophe_inversee_est_une_substitution():
    assert "push vers main" in refus_outil("echo `git push origin main`", "Bash")


@pytest.mark.parametrize(
    "commande",
    ["cd ../lot-2 && gh pr merge --squash", r"Set-Location ..\lot-2; gh pr merge --squash"],
)
def test_fusion_sans_numero_apres_changement_de_dossier(commande):
    for outil in ("Bash", "PowerShell"):
        motif = refus_outil(commande, outil)
        assert motif is not None
        assert "fusion après un changement de dossier" in motif


def test_fusion_avec_numero_apres_changement_de_dossier():
    """Revue finale du lot 13 (garde-1) : même vers un worktree du même dépôt, le numéro ne suffit
    plus, les contrôles se liraient dans le dossier de la session."""
    motif = refus_outil("cd ../lot-2 && gh pr merge 12 --squash", "Bash")
    assert motif is not None
    assert "fusion après un changement de dossier" in motif


@pytest.mark.parametrize(
    "commande",
    [
        "gh api repos/o/x/rulesets",
        "gh api repos/{owner}/{repo}/rulesets --jq '.[].name'",
        (
            "gh api graphql -f query='query { repository(owner:\"o\", name:\"x\") "
            "{ branchProtectionRules(first: 5) { nodes { pattern } } } }'"
        ),
    ],
)
def test_api_en_lecture_admise(commande):
    assert refus(commande) is None


def test_api_en_ecriture_refusee():
    assert "l'API" in refus("gh api -X POST repos/o/x/rulesets --input f.json")
    mutation = (
        "gh api graphql -f query='mutation { mergePullRequest(input: {pullRequestId: \"x\"}) "
        "{ clientMutationId } }'"
    )
    assert "l'API" in refus(mutation)


@pytest.mark.parametrize(
    "commande",
    [
        "git config core.hooksPath .githooks",
        "git config --local core.hooksPath .githooks",
        "git config --worktree core.hooksPath .githooks",
        "git -C ../autre config core.hooksPath .githooks",
    ],
)
def test_reparation_des_hooks_admise(commande):
    assert refus(commande) is None


@pytest.mark.parametrize(
    "commande",
    [
        "git config core.hooksPath /dev/null",
        "git config core.hooksPath .githooks-vide",
        "git config core.hooksPath",
        "git config --unset core.hooksPath",
        "git config --global core.hooksPath .githooks",
        "git config --system core.hooksPath .githooks",
        "git config --file x core.hooksPath .githooks",
        "git config core.hooksPath .githooks extra",
        "git -c core.hooksPath=.githooks-vide commit -m x",
    ],
)
def test_detournement_des_hooks_refuse(commande):
    assert "hooks" in refus(commande)


@pytest.mark.parametrize(
    "commande",
    [
        "gh -R o/r pr merge 12 --admin",
        "gh pr -R o/r merge 12 --admin",
        "gh --repo o/r pr merge 12 --admin",
    ],
)
def test_admin_malgre_option_de_depot(commande):
    assert "contournant" in refus(commande)


def test_option_de_depot_sans_admin_refusee():
    assert "contrôles" in refus("gh -R o/r pr merge 12")


def test_gh_api_apres_option_de_depot():
    assert "l'API" in refus("gh -R o/r api -X PUT repos/o/x/pulls/12/merge")


def test_checks_verts_gh_budget_epuise(tmp_path, monkeypatch):
    """Un `gh` qui dépasse le budget (`TimeoutExpired`) : les contrôles ne sont pas lus, ce qui
    n'est pas « pas verts »."""
    faux_gh_lent(tmp_path)
    monkeypatch.setenv("PATH", str(tmp_path) + os.pathsep + os.environ["PATH"])
    monkeypatch.setattr(garde_claude, "BUDGET", 0.5)
    assert garde_claude.checks_verts_gh("12", str(tmp_path)) is None


def test_budget_deja_epuise_ne_lance_rien(tmp_path, monkeypatch):
    """Un budget déjà à zéro ne lance aucun sous-processus. Les fichiers `appel*` du faux gh ne
    voient pas un processus lancé puis tué aussitôt : un espion sur `subprocess.run`, qu'emploie
    `_executer`, et sur `subprocess.Popen`, qu'emploie `run`, échoue s'il est appelé."""
    # Un faux gh en tête de PATH, qui répondrait « vert » et « session » : sans lui, gh absent
    # rendrait faux ou « edouard » avant toute lecture.
    faux_gh(tmp_path, {"pr checks": (0, '[{"bucket":"pass"}]'), "api": (0, "fusion: session\n")})
    gh_en_tete(monkeypatch, tmp_path)
    lances = []

    def espion(*args, **kwargs):
        lances.append(args)
        raise AssertionError(f"sous-processus lancé, budget épuisé : {args!r}")

    for point in ("run", "Popen"):
        monkeypatch.setattr(garde_claude.subprocess, point, espion)
    monkeypatch.setattr(garde_claude, "_echeance", garde_claude.time.monotonic() - 1)
    assert garde_claude._executer(["git", "--version"], ".") is garde_claude.EPUISE
    # Faux, comme une lecture qui n'a rien donné : un appelant qui l'oublierait resterait fermé.
    assert not garde_claude.EPUISE
    assert garde_claude.branche_courante_git(None, ".") is None
    assert garde_claude.checks_verts_gh("12", str(tmp_path)) is None
    assert garde_claude.fusion_du_depot("main", str(tmp_path)) == garde_claude.MODE_NON_LU
    assert not lances
    assert not list(tmp_path.glob("appel*"))


def _main_dans_le_processus(monkeypatch, commande, cwd, argv):
    """`main` dans le processus de pytest, sur l'entrée d'un hook : un sous-processus ne verrait
    pas le `BUDGET` que le test modifie. Un module `reglages` factice lève à toute lecture : avec
    `--branche`, il n'est pas lu ; sans elle, sa lecture est l'exception inattendue qui refuse."""
    import io
    import types

    module = types.ModuleType("reglages")

    def explose(nom):
        raise RuntimeError("boum")

    module.__getattr__ = explose
    monkeypatch.setitem(sys.modules, "reglages", module)
    entree = json.dumps({"tool_name": "Bash", "tool_input": {"command": commande}, "cwd": cwd})
    monkeypatch.setattr(
        sys, "stdin", types.SimpleNamespace(buffer=io.BytesIO(entree.encode("utf-8")))
    )
    return garde_claude.main(argv)


def _faux_gh_vert(dossier):
    """Un faux gh qui répondrait « tout vert » et « session » : s'il était lu, la fusion passerait.
    Il note chaque appel : le budget à zéro n'en laisse passer aucun."""
    dossier.mkdir()
    faux_gh(dossier, {"pr checks": (0, '[{"bucket":"pass"}]'), "api": (0, "fusion: session\n")})
    return dossier


def test_refus_budget_controles(tmp_path, monkeypatch, capsys):
    """Faute de temps, le refus dit que les contrôles n'ont pas été lus, et qu'il faut relancer,
    au lieu de « pas verts » : on attend un réseau plus rapide, on ne cherche pas un contrôle rouge.
    `--fusion session` court-circuite la lecture du mode, comme dans le dépôt modèle."""
    faux = _faux_gh_vert(tmp_path / "bin")
    gh_en_tete(monkeypatch, faux)
    monkeypatch.setattr(garde_claude, "BUDGET", 0)
    argv = ["--branche", "main", "--fusion", "session"]
    assert _main_dans_le_processus(monkeypatch, "gh pr merge 12 --squash", str(tmp_path), argv) == 2
    assert capsys.readouterr().err == (
        "modele-projet : refusé — budget de 0 s épuisé : contrôles non lus, relancer. "
        "Voir docs/modele/methode.md, « Les garde-fous ».\n"
    )
    assert not list(faux.glob("appel*"))
    assert garde_claude._echeance is None


def test_refus_budget_mode(tmp_path, monkeypatch, capsys):
    """Sans `--fusion`, le mode se lit sur GitHub, avant les contrôles : faute de temps, le refus
    dit que le mode n'a pas été lu, au lieu de « mode fusion : edouard ». La branche vient de
    `--branche` : le module `reglages` factice de l'aide, qui exploserait, n'est pas lu."""
    faux = _faux_gh_vert(tmp_path / "bin")
    gh_en_tete(monkeypatch, faux)
    monkeypatch.setattr(garde_claude, "BUDGET", 0)
    argv = ["--branche", "main"]
    assert _main_dans_le_processus(monkeypatch, "gh pr merge 12 --squash", str(tmp_path), argv) == 2
    assert capsys.readouterr().err == (
        "modele-projet : refusé — budget de 0 s épuisé : mode non lu, relancer. "
        "Voir docs/modele/methode.md, « Les garde-fous ».\n"
    )
    assert not list(faux.glob("appel*"))


@pytest.mark.parametrize(
    "commande",
    [
        # en mode session, refusée plus loin comme écriture par l'API ; ici, par le budget
        "gh api -X PUT repos/o/x/pulls/1/merge",
        # une mutation de fusion lisible : en mode session, refusée plus loin de même
        "gh api graphql -f query='mutation { mergePullRequest(input: {}) { id } }'",
    ],
)
def test_refus_budget_par_l_api(commande):
    """La fusion par l'API lit le mode, jamais les contrôles : seul « mode non lu » la concerne."""
    motif = garde_claude.motif_de_refus(
        commande,
        BRANCHE,
        lambda chemin: "lot-1/x",
        lambda pr: True,
        fusion=lambda dossier: garde_claude.MODE_NON_LU,
    )
    assert motif == "budget de 20 s épuisé : mode non lu, relancer"


def test_trois_etats_distincts():
    """Lu, faux, non lu faute de temps : trois refus distincts, comparés au message exact. Les
    refus d'avant contiennent aussi « contrôles » : un fragment ne verrait pas un état confondu
    avec un autre. Une exception dans la lecture du mode, et tout mode inconnu, valent encore
    `edouard`."""
    commande = "gh pr merge 12 --squash"
    assert refus(commande, verts=True) is None
    assert refus(commande, verts=False) == "fusion avant que tous les contrôles soient verts"
    assert refus(commande, verts=None) == "budget de 20 s épuisé : contrôles non lus, relancer"

    def explose(dossier):
        raise RuntimeError("boum")

    assert refus(commande, fusion=explose) == garde_claude.REFUS_MODE
    for mode in ("edouard", "Session", "autre", None):
        assert refus(commande, fusion=lambda d, m=mode: m) == garde_claude.REFUS_MODE, mode
    assert refus(commande, fusion=lambda d: garde_claude.MODE_NON_LU) == (
        "budget de 20 s épuisé : mode non lu, relancer"
    )


def test_main_exception_inattendue_refuse(monkeypatch, capsys):
    """Sans `--branche`, la lecture du module `reglages` factice lève : le garde refuse."""
    assert _main_dans_le_processus(monkeypatch, "git status", ".", []) == 2
    assert "commande impossible à analyser" in capsys.readouterr().err
    assert garde_claude._echeance is None


# --- ronde de corrections 2 ---

BS, NL, CR, BT = chr(92), chr(10), chr(13), chr(96)
MUTATION = "-f query='mutation { mergePullRequest(input: {pullRequestId: " + chr(34) + "x" + chr(34) + "}) { id } }'"


@pytest.mark.parametrize("outil", ["Bash", "PowerShell", None])
@pytest.mark.parametrize(
    "point", ["graphql", "/graphql", "https://api.github.com/graphql", "https://ghe.exemple.fr/api/graphql"]
)
def test_graphql_mutation_refusee_quel_que_soit_le_point(point, outil):
    assert "l'API" in refus_outil(f"gh api {point} {MUTATION}", outil)


def test_graphql_lecture_par_chemin_admise():
    lecture = "-f query='query { repository(name: 1) { branchProtectionRules(first: 5) { id } } }'"
    for outil in ("Bash", "PowerShell"):
        assert refus_outil(f"gh api /graphql {lecture}", outil) is None


def test_merge_branch_refuse():
    mutation = "gh api graphql -f query='mutation { mergeBranch(input: {base: 1}) { id } }'"
    assert "l'API" in refus(mutation)


def test_push_location_change_de_dossier():
    motif = refus_outil(r"Push-Location ..\lot-2; gh pr merge --squash", "PowerShell")
    assert "fusion après un changement de dossier" in motif


@pytest.mark.parametrize(
    "commande",
    [
        "git push origin " + BS + NL + "main",
        "git push origin ma" + BS + NL + "in",
        "git push origin " + BS + CR + NL + "main",
    ],
)
def test_continuation_bash(commande):
    assert "push vers main" in refus_outil(commande, "Bash")
    assert "push vers main" in refus_outil(commande, None)


@pytest.mark.parametrize("fin", [NL, CR + NL])
def test_continuation_powershell(fin):
    assert "push vers main" in refus_outil("git push origin " + BT + fin + "main", "PowerShell")


# --- ronde de corrections 3 ---


@pytest.mark.parametrize("outil", ["Bash", "PowerShell"])
@pytest.mark.parametrize(
    "commande",
    [
        "gh api -X PUT repos/o/r/contents/graphql -f content=x",
        "gh api -X POST repos/o/r/git/refs/heads/graphql -f sha=1",
        "gh api /graphql?x=1 " + MUTATION,
    ],
)
def test_api_ecriture_sans_egard_au_point(commande, outil):
    assert "l'API" in refus_outil(commande, outil)


def test_api_graphql_lecture_et_get_admis():
    lecture = "-f query='query { repository(name: 1) { branchProtectionRules(first: 5) { id } } }'"
    for point in ("graphql", "/graphql", "https://api.github.com/graphql", "/graphql?x=1"):
        assert refus(f"gh api {point} {lecture}") is None
    assert refus("gh api repos/o/r/graphql") is None


# --- revue finale du lot 1 ---


def test_powershell_liste_d_arguments():
    commande = "Start-Process gh -ArgumentList 'pr','merge','12' -Wait"
    assert "contrôles" in refus_outil(commande, "PowerShell", verts=False)
    assert refus_outil(commande, "PowerShell", verts=True) is None
    # une virgule entre guillemets n'est pas un séparateur
    assert refus_outil("git commit -m 'feat: a,-n'", "PowerShell") is None


@pytest.mark.parametrize("outil", ["Bash", "PowerShell", None])
def test_substitution_entre_guillemets_doubles(outil):
    assert "sans hooks" in refus_outil('echo "$(git commit --no-verify -m x)"', outil)
    assert refus_outil('echo "$(git status)"', outil) is None


@pytest.mark.parametrize("outil", ["Bash", "PowerShell", None])
def test_reparation_et_lecture_des_hooks_admises_partout(outil):
    for commande in ("git config core.hooksPath .githooks", "git config --get core.hooksPath"):
        assert refus_outil(commande, outil) is None, (commande, outil)


def test_commande_de():
    assert garde_claude.commande_de({"command": "a", "cmd": "b"}) == "a"
    assert garde_claude.commande_de({"script": "d"}) == "d"
    assert garde_claude.commande_de({"input": ["git", "commit", "-m", "x"]}) == "git commit -m x"
    assert garde_claude.commande_de({"query": "e"}) is None
    for illisible in ({"command": 1, "input": "c"}, {"cmd": None}, {"input": ["a", 2]}, {"script": {}}):
        with pytest.raises(garde_claude.CommandeIllisible):
            garde_claude.commande_de(illisible)
    # hors de Bash, PowerShell et Monitor : un champ d'un autre type est ignoré
    assert garde_claude.commande_de({"command": 1, "input": "c"}, stricte=False) == "c"
    assert garde_claude.commande_de({"input": {"a": 1}}, stricte=False) is None
    assert garde_claude.commande_de({"cmd": None, "script": ["x", "y"]}, stricte=False) == "x y"


@pytest.mark.parametrize(
    ("chemin", "vise"),
    [
        (".githooks", True),
        ("./.githooks/pre-commit", True),
        ("scripts/modele", True),
        ("scripts/modele/garde_claude.py", True),
        ("scripts", True),
        ("scripts/", True),
        ("./scripts", True),
        ("apps/web/scripts", False),
        ("tools/scripts/", False),
        ("/srv/scripts", False),
        ("apps/web/scripts/modele", True),
        ("-Path:.githooks", True),
        ("--chemin=scripts/modele", True),
        ("scripts/build.sh", False),
        ("node_modules", False),
        (".githooks-ancien", False),
        ("-Recurse", False),
    ],
)
def test_vise_garde_fous(chemin, vise):
    assert garde_claude._vise_garde_fous(chemin) is vise
    windows = chemin.replace("/", chr(92))
    assert garde_claude._vise_garde_fous(windows) is vise


def test_effacement_des_hooks_en_powershell_par_chemin_absolu():
    commande = "Remove-Item -Recurse -Force " + chr(92).join(["C:", "src", "x", ".githooks"])
    assert "garde-fous" in refus_outil(commande, "PowerShell")


# --- le mode de fusion ------------------------------------------------------------------------

REFUS_EDOUARD = [
    "gh pr merge 12 --squash",
    "gh pr merge 12 --auto --squash",
    "gh pr merge --admin 12",
    "gh api -X PUT repos/o/d/pulls/12/merge",
    "gh api graphql -f query='mutation{mergePullRequest(input:{pullRequestId:\"x\"}){clientMutationId}}'",
    "gh api graphql -f query='mutation{enablePullRequestAutoMerge(input:{pullRequestId:\"x\"}){clientMutationId}}'",
]


@pytest.mark.parametrize("commande", REFUS_EDOUARD)
def test_fusion_refusee_en_mode_edouard(commande):
    motif = refus(commande, verts=True, fusion=lambda d: "edouard")
    assert motif is not None, commande
    assert "mode fusion : edouard" in motif, (commande, motif)


@pytest.mark.parametrize(("commande", "courante", "verts"), [a for a in ADMIS if "merge" in a[0]])
def test_mode_session_inchange(commande, courante, verts):
    assert refus(commande, courante, verts, fusion=lambda d: "session") is None


def test_fusion_lue_une_fois_et_seulement_pour_une_fusion():
    appels = []

    def fusion(dossier):
        appels.append(1)
        return "session"

    for commande in ("git status", "git push origin lot-2/x", "gh pr view 1"):
        refus(commande, fusion=fusion)
    assert appels == []
    refus("gh pr merge 1 && gh pr merge 2", fusion=fusion)
    assert appels == [1]


def test_fusion_par_defaut_est_edouard():
    motif = garde_claude.motif_de_refus("gh pr merge 3", BRANCHE, lambda c: "x", lambda pr: True)
    assert motif is not None
    assert "mode fusion : edouard" in motif


@pytest.mark.parametrize(
    ("sortie", "attendu"),
    [
        ((0, "fusion: session\n"), "session"),
        ((0, "nom: x\nfusion: session\nautre: y\n"), "session"),
        ((0, "fusion: edouard\n"), "edouard"),
        ((0, "fusion: Session\n"), "edouard"),
        ((0, "fusion: sessions\n"), "edouard"),
        ((0, "nom: x\n"), "edouard"),
        ((1, ""), "edouard"),
        ((1, "fusion: session\n"), "edouard"),
    ],
)
def test_fusion_du_depot(tmp_path, monkeypatch, sortie, attendu):
    faux_gh(tmp_path, {"api": sortie})
    gh_en_tete(monkeypatch, tmp_path)
    assert garde_claude.fusion_du_depot("main", str(tmp_path)) == attendu
    appel = (tmp_path / "appels").read_text(encoding="utf-8")
    assert "?ref=main" in appel
    assert "contents/.copier-answers.yml" in appel


def test_fusion_du_depot_sans_gh(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path))
    assert garde_claude.fusion_du_depot("main", str(tmp_path)) == "edouard"


def test_fusion_du_depot_budget_epuise(tmp_path, monkeypatch):
    """Un `gh` qui dépasse le budget (`TimeoutExpired`) : le mode n'est pas lu, ce qui n'est pas
    « edouard »."""
    faux_gh_lent(tmp_path, "fusion: session")  # sans budget, il répondrait « session »
    gh_en_tete(monkeypatch, tmp_path)
    monkeypatch.setattr(garde_claude, "BUDGET", 0.5)
    assert garde_claude.fusion_du_depot("main", str(tmp_path)) == garde_claude.MODE_NON_LU


def _entree_fusion(dossier):
    return json.dumps(
        {
            "tool_name": "Bash",
            "tool_input": {"command": "gh pr merge 3 --squash"},
            "cwd": str(dossier),
        }
    )


def lancer_avec_gh(dossier, entree, *args):
    env = dict(os.environ)
    env["PATH"] = str(dossier) + os.pathsep + env["PATH"]
    return subprocess.run(
        [sys.executable, str(SCRIPTS / "garde_claude.py"), *args],
        input=entree.encode("utf-8"),
        capture_output=True,
        check=False,
        env=env,
    )


def test_fusion_lue_sur_github_pas_dans_la_copie(tmp_path):
    (tmp_path / ".copier-answers.yml").write_text("fusion: session\n", encoding="utf-8")
    faux_gh(
        tmp_path,
        {"pr checks": (0, '[{"bucket":"pass"}]'), "api": (0, "fusion: edouard\n")},
    )
    r = lancer_avec_gh(tmp_path, _entree_fusion(tmp_path), "--branche", "main")
    assert r.returncode == 2
    assert "mode fusion : edouard" in r.stderr.decode("utf-8")


def test_cli_option_fusion(tmp_path):
    faux_gh(tmp_path, {"pr checks": (0, '[{"bucket":"pass"}]')})
    entree = _entree_fusion(tmp_path)
    r = lancer_avec_gh(tmp_path, entree, "--branche", "main", "--fusion", "session")
    assert r.returncode == 0, r.stderr
    assert "contents" not in (tmp_path / "appels").read_text(encoding="utf-8")


def test_cli_option_fusion_edouard_l_emporte(tmp_path):
    faux_gh(tmp_path, {"pr checks": (0, '[{"bucket":"pass"}]'), "api": (0, "fusion: session\n")})
    entree = _entree_fusion(tmp_path)
    r = lancer_avec_gh(tmp_path, entree, "--branche", "main", "--fusion", "edouard")
    assert r.returncode == 2


def test_cli_option_fusion_invalide(tmp_path):
    entree = _entree_fusion(tmp_path)
    r = lancer_avec_gh(tmp_path, entree, "--branche", "main", "--fusion", "oui")
    assert r.returncode == 64


# --- correction n° 1 ---------------------------------------------------------------------------


@pytest.mark.parametrize("mode", ["session", "edouard"])
@pytest.mark.parametrize(
    ("commande", "fragment", "courante", "verts"),
    [r for r in REFUS if r[1] == "étiquette ou publication"],
)
def test_etiquette_refusee_dans_les_deux_modes(commande, fragment, courante, verts, mode):
    motif = refus(commande, courante, verts, fusion=lambda d: mode)
    assert motif is not None, commande
    assert fragment in motif, (commande, motif)


def _fusion_par_dossier(modes, vus=None):
    def fusion(dossier):
        if vus is not None:
            vus.append(dossier)
        return modes.get(dossier, "session")

    return fusion


def test_fusion_ne_lit_le_mode_que_dans_le_dossier_de_la_session():
    """Revue finale du lot 13 (garde-1) : le mode ne suit plus les `cd`."""
    vus = []
    fusion = _fusion_par_dossier({}, vus)
    assert refus("gh pr merge 12 --squash", fusion=fusion) is None
    assert "autre dépôt" in refus("cd ../lot-2 && gh pr merge 12 --squash", fusion=fusion)
    assert vus == [None, None]


def test_fusion_apres_cd_en_mode_session_refusee():
    motif = refus("cd ../lot-2 && gh pr merge 12 --squash", fusion=lambda d: "session")
    assert motif is not None
    assert "fusion après un changement de dossier" in motif


def test_fusion_apres_cd_jugee_sur_le_mode_de_la_session():
    # Un dossier en mode session ne rend pas la fusion à une session d'un dépôt en mode edouard.
    fusion = _fusion_par_dossier({None: "edouard", "../lot-2": "session"})
    assert "mode fusion : edouard" in refus("cd ../lot-2 && gh pr merge 12 --squash", fusion=fusion)
    # Ni l'inverse : en mode session, le cd seul suffit au refus.
    fusion = _fusion_par_dossier({None: "session", "../lot-2": "edouard"})
    assert "autre dépôt" in refus("cd ../lot-2 && gh pr merge 12 --squash", fusion=fusion)
    assert refus("gh pr merge 12 --squash", fusion=fusion) is None


@pytest.mark.parametrize(
    "commande",
    [
        "gh pr merge https://github.com/o/B/pull/12",
        "GH_REPO=o/B gh pr merge 12",
        "env GH_REPO=o/B gh pr merge 12 --squash",
    ],
)
def test_fusion_dans_un_autre_depot_refusee(commande):
    motif = refus(commande, fusion=lambda d: "session")
    assert motif is not None
    assert "autre dépôt" in motif


@pytest.mark.parametrize(
    ("mode", "attendu"), [("session", "autre dépôt"), ("edouard", "mode fusion : edouard")]
)
def test_fusion_qui_nomme_le_depot_meme_le_sien_refusee(mode, attendu):
    """Ce que dit methode.md (« Qui fusionne ») : tout -R est refusé, même vers ce dépôt-ci."""
    motif = refus("gh pr merge 26 -R EdouardZemb/modele-projet --squash", fusion=lambda d: mode)
    assert motif is not None
    assert attendu in motif


# Un appel GraphQL dont le garde ne lit pas la requête : elle vient d'un fichier, de l'entrée, ou
# d'une variable du shell. Ce peut être une fusion, la création d'un dépôt, une lecture : rien ne le
# dit. Le verdict ne dépend pas du mode de fusion, qui n'est même pas lu (relecture de la PR du
# renfort local, constat 2).
LECTURE_PARAMETREE = (
    "query($owner:String!,$name:String!,$n:Int!){ repository(owner:$owner,name:$name)"
    "{ pullRequest(number:$n){ closingIssuesReferences(first:1){ totalCount } } } }"
)
GRAPHQL_ILLISIBLES = [
    "gh api graphql -F query=@q.graphql",
    "gh api graphql -f query=@q.graphql",
    "gh api graphql -Fquery=@q.graphql",
    "gh api graphql --field=query=@q.graphql",
    "gh api graphql --input q.json",
    "gh api graphql --input=q.json",
    "gh api --input q.json graphql",
    "gh api https://api.github.com/graphql --input q.json",
    "gh api /graphql?x=1 --input q.json",
    # la requête, ou un de ses morceaux, vient d'une variable ou d'une substitution du shell
    'gh api graphql -f query="$REQUETE"',
    'gh api graphql -f query="mutation { $OPERATION(input: {}) { clientMutationId } }"',
    'gh api graphql -f query="query { repository(owner: $PROPRIETAIRE) { id } }"',
    # une variable de PowerShell à portée n'est pas une déclaration GraphQL
    *(
        f'gh api graphql -f query="query {{ repository(owner: ${portee}:PROPRIETAIRE) {{ id }} }}"'
        for portee in ("env", "Env", "global", "script", "local", "private", "using")
    ),
    'gh api graphql -f query="query { viewer { login } } ${SUITE}"',
    'gh api graphql -f query="query { viewer { login } } %SUITE%"',
    'gh api graphql -f query="query { viewer { login } } $(cat suite.graphql)"',
    # une variable déclarée, une autre non : la seconde vient du shell
    'gh api graphql -f query="query($n:Int!){ repository(owner: $PROPRIETAIRE) { issue(number:$n) { id } } }" -F n=3',
    # aucun champ `query` lisible : les arguments viennent d'ailleurs
    "gh api graphql $ARGUMENTS",
    'gh api graphql "${ARGUMENTS[@]}"',
    "gh api graphql %ARGUMENTS%",
    "gh api graphql @parametres",
    # deux champs `query` : un seul illisible suffit
    "gh api graphql -f query='query { viewer { login } }' -F query=@q.graphql",
]
GRAPHQL_LECTURES = [
    f"gh api graphql -f query='{LECTURE_PARAMETREE}' -f owner=o -f name=d -F n=3",
    # la valeur d'une variable GraphQL vient du shell ou d'un fichier : la requête, elle, se lit
    f"gh api graphql -f query='{LECTURE_PARAMETREE}' -f owner=\"$PROPRIETAIRE\" -f name=d -F n=$NUMERO",
    f"gh api graphql -F owner=@proprietaire.txt -f name=d -F n=3 -f query='{LECTURE_PARAMETREE}'",
    (
        "gh api graphql --paginate -f query='query($endCursor:String){ viewer { repositories("
        "first:100, after:$endCursor){ nodes { name } pageInfo { hasNextPage endCursor } } } }'"
    ),
    "gh api graphql -f query='{ viewer { login } }'",
    # chaque façon d'écrire le champ : une forme que le garde ne lirait pas laisserait la requête
    # sans champ `query`, et ses `$` la feraient refuser
    *(
        f"gh api graphql {forme}'{LECTURE_PARAMETREE}' -f owner=o -f name=d -F n=3"
        for forme in (
            "-F query=",
            "--field query=",
            "--raw-field query=",
            "-fquery=",
            "-Fquery=",
            "--field=query=",
            "--raw-field=query=",
        )
    ),
    # sans champ `query` ni rien qui en apporte un : rien à lire, rien d'écrit
    "gh api graphql",
    "gh api repos/o/r/graphql",
    # un autre point d'accès, dont le chemin contient le mot : ce n'est pas une requête GraphQL
    "gh api repos/o/r/contents/docs/graphql.md?ref=$BRANCHE",
    "gh api repos/o/graphql-outils/issues?per_page=$NOMBRE",
    # ni un dépôt dont le nom finit par ce mot
    "gh api repos/o/depot-graphql?per_page=$NOMBRE",
]
# Une mutation lisible que rien ne réserve : elle passe dans les deux modes, variables comprises.
MUTATION_LIBRE = (
    "gh api graphql -f query='mutation($id:ID!,$corps:String!){ addComment(input:{subjectId:$id,"
    "body:$corps}){ clientMutationId } }' -f id=x -f corps=essai"
)
FUSION_PARAMETREE = (
    "gh api graphql -f query='mutation($id:ID!){mergePullRequest(input:{pullRequestId:$id})"
    "{clientMutationId}}' -f id=x"
)
MODES = ["session", "edouard", garde_claude.MODE_NON_LU]


def _motif_sans_lire_le_mode(commande, mode, outil):
    """Le motif du garde, et la preuve que le mode n'a pas été lu."""
    lus = []

    def fusion(dossier):
        lus.append(dossier)
        return mode

    motif = garde_claude.motif_de_refus(
        commande, BRANCHE, lambda chemin: "lot-1/x", lambda pr: True, outil, fusion=fusion
    )
    assert lus == [], (commande, mode, outil)
    return motif


@pytest.mark.parametrize("outil", ["Bash", "PowerShell", None])
@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("commande", GRAPHQL_ILLISIBLES)
def test_graphql_illisible_refuse_quel_que_soit_le_mode(commande, mode, outil):
    motif = _motif_sans_lire_le_mode(commande, mode, outil)
    assert motif == garde_claude.REFUS_GRAPHQL_ILLISIBLE, (commande, mode, outil, motif)


@pytest.mark.parametrize("outil", ["Bash", "PowerShell", None])
@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("commande", [*GRAPHQL_LECTURES, MUTATION_LIBRE])
def test_graphql_lisible_admis_quel_que_soit_le_mode(commande, mode, outil):
    """Une lecture paramétrée, la forme du workflow `texte-pr`, passe en mode `edouard` comme en
    mode `session` : ses variables sont déclarées dans la requête, le garde la lit entière."""
    assert _motif_sans_lire_le_mode(commande, mode, outil) is None, (commande, mode, outil)


@pytest.mark.parametrize(
    ("mode", "attendu"), [("session", "l'API"), ("edouard", "mode fusion : edouard")]
)
def test_graphql_fusion_parametree_refusee(mode, attendu):
    """Une fusion lisible, ses variables déclarées : le mode se lit, et les deux modes refusent."""
    assert attendu in refus(FUSION_PARAMETREE, fusion=lambda d: mode)


@pytest.mark.parametrize("outil", ["Bash", None])
def test_graphql_illisible_par_une_apostrophe_inversee(outil):
    """En Bash, une apostrophe inversée substitue : la requête ne se lit pas. En PowerShell, elle
    échappe le caractère suivant, et la requête se lit."""
    bt = chr(96)
    commande = f'gh api graphql -f query="query {{ viewer {{ login }} }} {bt}cat suite{bt}"'
    assert _motif_sans_lire_le_mode(commande, "session", outil) == (
        garde_claude.REFUS_GRAPHQL_ILLISIBLE
    )
    assert _motif_sans_lire_le_mode(commande, "session", "PowerShell") is None


def test_le_refus_du_graphql_illisible_dit_quoi_ecrire():
    motif = garde_claude.REFUS_GRAPHQL_ILLISIBLE
    for fragment in ("--input", "@fichier", "variable du shell", "-f query=", "-F nom=valeur"):
        assert fragment in motif, fragment


def test_cli_fusion_admise_selon_github_et_branche_donnee(tmp_path):
    faux_gh(
        tmp_path,
        {"pr checks": (0, '[{"bucket":"pass"}]'), "api": (0, "fusion: session\n")},
    )
    r = lancer_avec_gh(tmp_path, _entree_fusion(tmp_path), "--branche", "principal")
    assert r.returncode == 0, r.stderr
    assert "?ref=principal" in (tmp_path / "appels").read_text(encoding="utf-8")


# --- correction n° 2 ---------------------------------------------------------------------------

GH_REPO_FUSIONS = [
    "export GH_REPO=o/B; gh pr merge 12 --squash",
    "$env:GH_REPO='o/B'; gh pr merge 12 --squash",
    "GH_REPO=o/B; gh pr merge 12",
    "declare -x GH_REPO=o/B && gh pr merge 12",
    "Set-Item env:GH_REPO o/B; gh pr merge 12",
    "export GH_REPO=o/B; gh api -X PUT repos/o/B/pulls/12/merge",
    "export GH_REPO=o/B; gh api graphql -f query='mutation{mergePullRequest(input:{pullRequestId:\"x\"}){clientMutationId}}'",
]


@pytest.mark.parametrize("mode", ["session", "edouard"])
@pytest.mark.parametrize("commande", GH_REPO_FUSIONS)
def test_gh_repo_dans_la_commande_refuse_la_fusion(commande, mode):
    motif = refus(commande, fusion=lambda d: mode)
    assert motif is not None, commande
    assert "autre dépôt" in motif, (commande, motif)


@pytest.mark.parametrize("mode", ["session", "edouard"])
def test_gh_repo_sans_fusion_admis(mode):
    assert refus("export GH_REPO=o/B; gh pr view 12", fusion=lambda d: mode) is None


# --- revue finale du lot 13 : les changements de dossier ---------------------------------------


def _espion(valeur):
    vus = []

    def rappel(x):
        vus.append(x)
        return valeur

    return rappel, vus


def motif(commande, courante=lambda chemin: "lot-1/x", outil=None, verts=True, mode="session"):
    return garde_claude.motif_de_refus(
        commande, BRANCHE, courante, lambda pr: verts, outil, fusion=lambda d: mode
    )


# garde-1 : toute fusion qui suit un changement de dossier est refusée, sans lire les contrôles.
APRES_CD = [
    "cd ../B && gh pr merge 12 --squash",
    "cd C:/src/x/B && gh pr merge 12",
    "cd /c/src/x/B && gh pr merge 12",
    "cd ../B && gh pr merge --squash",
    "cd . && gh pr merge 12",
    "pushd ../B && gh pr merge 12",
    "chdir ../B && gh pr merge 12",
    r"Set-Location ..\B; gh pr merge 12",
    r"Set-Location -Path ..\B; gh pr merge 12",
    r"sl ..\B; gh pr merge 12",
    r"Push-Location ..\B; gh pr merge 12",
    "cd ../B; cd -; gh pr merge 12",
    "pushd ../B; popd; gh pr merge 12",
    "popd; gh pr merge 12",
    "Pop-Location; gh pr merge 12",
    "cd; gh pr merge 12",
    "(cd ../B); gh pr merge 12",
    "bash -c 'cd ../B && gh pr merge 12'",
    "bash -c 'cd ../B'; gh pr merge 12",
    'eval "cd ../B"; gh pr merge 12',
    r'cmd /c "cd /d ..\B && gh pr merge 12"',
    "env -C ../B gh pr merge 12",
    "env -C../B gh pr merge 12",
    "env -iC ../B gh pr merge 12",
    "env --chdir ../B gh pr merge 12",
    "env --chdir=../B gh pr merge 12",
    "env --ch ../B gh pr merge 12",
    "sudo -D ../B gh pr merge 12",
    r"Start-Process -WorkingDirectory ..\B gh -ArgumentList 'pr merge 12'",
    r"Start-Process -Work ..\B -FilePath gh -ArgumentList 'pr merge 12'",
    r"start /D ..\B gh pr merge 12",
    "cd ../B && gh api -X PUT repos/o/B/pulls/12/merge",
    "cd ../B && gh api graphql -f query='mutation { mergePullRequest(input: {}) { id } }'",
]


@pytest.mark.parametrize("outil", ["Bash", "PowerShell"])
@pytest.mark.parametrize("commande", APRES_CD)
def test_fusion_apres_un_changement_de_dossier_refusee(commande, outil):
    verts, vus = _espion(True)
    resultat = garde_claude.motif_de_refus(
        commande, BRANCHE, lambda c: "lot-1/x", verts, outil, fusion=lambda d: "session"
    )
    assert resultat is not None, (commande, outil)
    assert "autre dépôt" in resultat, (commande, outil, resultat)
    assert vus == [], (commande, outil)  # les contrôles ne sont même pas lus


@pytest.mark.parametrize("outil", ["Bash", "PowerShell"])
@pytest.mark.parametrize("commande", APRES_CD)
def test_fusion_apres_un_changement_de_dossier_en_mode_edouard(commande, outil):
    resultat = motif(commande, outil=outil, mode="edouard")
    assert resultat is not None, (commande, outil)
    assert "mode fusion : edouard" in resultat, (commande, outil, resultat)


def test_le_mode_se_lit_dans_le_dossier_de_la_session():
    fusion, vus = _espion("session")
    refus("cd ../B && gh pr merge 12", fusion=fusion)
    assert vus == [None]


def test_cli_fusion_apres_cd_ne_lit_pas_les_controles(tmp_path):
    faux_gh(tmp_path, {"pr checks": (0, '[{"bucket":"pass"}]')})
    autre = tmp_path / "B"
    autre.mkdir()
    entree = json.dumps(
        {
            "tool_name": "Bash",
            "tool_input": {"command": f"cd {autre.as_posix()} && gh pr merge 3"},
            "cwd": str(tmp_path),
        }
    )
    r = lancer_avec_gh(tmp_path, entree, "--branche", "main", "--fusion", "session")
    assert r.returncode == 2, r.stderr
    assert "autre dépôt" in r.stderr.decode("utf-8")
    appels = tmp_path / "appels"
    assert not appels.exists() or "pr checks" not in appels.read_text(encoding="utf-8")


def test_message_de_la_fusion_apres_cd_dans_la_methode():
    assert garde_claude.REFUS_APRES_CD.startswith("fusion après un changement de dossier")
    assert "autre dépôt" in garde_claude.REFUS_APRES_CD
    assert "sans cd" in garde_claude.REFUS_APRES_CD
    methode = (RACINE / "template/docs/modele/methode.md").read_text(encoding="utf-8")
    assert "« fusion après un changement de dossier" in " ".join(methode.split())


@pytest.mark.parametrize(
    "commande",
    [
        "gh pr merge 12 --squash",
        "cd ../B && gh pr view 12",
        "cd ../B && gh pr checks 12",
        "cd ../B && git push -u origin HEAD",
        # chaque lecture de la commande part du dossier de la session, drapeau baissé
        "gh pr merge 12 --squash && cd ..",
        "env GIT_TRACE=1 gh pr merge 12",
        "nice -n 5 gh pr merge 12",
    ],
)
def test_sans_changement_de_dossier_avant_elle_la_fusion_reste_admise(commande):
    assert refus(commande) is None, commande


# garde-2 : un retour que le garde ne suit pas rend le dossier inconnu ; un sous-shell le restaure.


def _courante_main_dans_la_session(vus=None):
    def lire(chemin):
        if vus is not None:
            vus.append(chemin)
        return "main" if chemin is None else "lot-13/x"

    return lire


@pytest.mark.parametrize(
    ("commande", "outil", "fragment"),
    [
        ("(cd B); git push -u origin HEAD", "Bash", "push vers main"),
        ("(cd B && echo x); git push", "Bash", "push vers main"),
        ("echo $(cd B); git push", "Bash", "push vers main"),
        ('bash -c "cd B"; git push', "Bash", "push vers main"),
        ('bash -c "cd B"; git push', "PowerShell", "push vers main"),
        ("cd B; cd -; git push", "Bash", "illisible"),
        ("cd B; cd; git push", "Bash", "illisible"),
        ("cd B; cd ~; git push -u origin HEAD", "Bash", "illisible"),
        ("cd B; cd ~/x; git push", "Bash", "illisible"),
        ("cd B; cd $HOME; git push", "Bash", "illisible"),
        ("pushd B; popd; git push", "Bash", "illisible"),
        ("pushd B; pushd +1; git push", "Bash", "illisible"),
        ("Push-Location B; Pop-Location; git push", "PowerShell", "illisible"),
        ("Set-Location B; Set-Location -; git push", "PowerShell", "illisible"),
        ('eval "cd B"; git push', "Bash", "illisible"),
        ('iex "Set-Location B"; git push', "PowerShell", "illisible"),
    ],
)
def test_retour_de_dossier_non_suivi(commande, outil, fragment):
    resultat = motif(commande, _courante_main_dans_la_session(), outil)
    assert resultat is not None, (commande, outil)
    assert fragment in resultat, (commande, outil, resultat)


@pytest.mark.parametrize(
    "commande",
    [
        "(cd B && git push -u origin HEAD)",
        "cd B && (cd C) && git push",
        "cd B; (cd ..; echo x); git push origin HEAD",
        "cd B; cd -; git push origin lot-13/x",
        "cd B; cd -; cd C:/src/x; git push",
    ],
)
def test_sous_shell_et_chemin_absolu_suivis(commande):
    assert motif(commande, _courante_main_dans_la_session(), "Bash") is None, commande


def test_un_groupe_powershell_n_est_pas_un_sous_shell():
    # (Set-Location B) change le dossier de la session PowerShell : la courante est celle de B.
    lire = _courante_main_dans_la_session()
    assert motif("(Set-Location B); git push", lire, "PowerShell") is None


@pytest.mark.parametrize(
    "commande",
    [
        "cd B; cd -; gh pr merge 5 --squash",
        "pushd B; popd; gh pr merge 5 --squash",
        "(cd B); gh pr merge 5 --squash",
        "Push-Location B; Pop-Location; gh pr merge 5 --squash",
    ],
)
def test_retour_non_suivi_ne_rend_pas_la_fusion(commande):
    fusion = _fusion_par_dossier({None: "edouard", "B": "session"})
    resultat = refus(commande, fusion=fusion)
    assert resultat is not None, commande
    assert "mode fusion : edouard" in resultat, (commande, resultat)


# garde-9 : le cd d'un interprète vaut pour lui seul, une fois par lecture.


def test_cd_d_un_interprete_ne_s_accumule_pas():
    vus = []

    def lire(chemin):
        vus.append(chemin)
        return "lot-13/x" if chemin == "B" else "main"

    commande = 'bash -c "cd B && git push -u origin HEAD"'
    for outil in ("Bash", "PowerShell", None):
        vus.clear()
        assert motif(commande, lire, outil) is None, outil
        assert set(vus) == {"B"}, (outil, vus)


# garde-3 : une option à valeur d'une enveloppe ne fait plus échapper la commande.
ENVELOPPES_REFUSEES = [
    ("env -C . git push origin main", "push vers main"),
    ("env -C . -- gh pr merge 5 --admin", "--admin"),
    ("env --chdir B gh pr merge 5 --admin", "--admin"),
    ('env -S "git push origin main"', "push vers main"),
    ('env -S "gh pr merge 5 --admin"', "--admin"),
    ("env --split-string='git push origin main'", "push vers main"),
    ("env -S'git push' origin main", "push vers main"),
    ('env -i -S "git commit --no-verify -m x"', "sans hooks"),
    ("nice -n 5 git push origin main", "push vers main"),
    ("nice -n5 git push origin main", "push vers main"),
    ("nice --adjustment 5 git push origin main", "push vers main"),
    ("nice -n 5 gh pr merge 5 --admin", "--admin"),
    ("exec -a x git push origin main", "push vers main"),
    ("exec -cla x git push origin main", "push vers main"),
    ("sudo -u bob git push origin main", "push vers main"),
    ("sudo -D B git push origin main", "push vers main"),
    ("time -o f git push origin main", "push vers main"),
    # filet : derrière une enveloppe, un jeton qui n'est pas un nom de commande
    ("nice --inconnue 5 git push origin main", "push vers main"),
    ("env --inconnue ../B gh pr merge 5", "autre dépôt"),
    ("env --inconnue ../B git push", "illisible"),
    ("timeout --inconnue 5s 60 git commit --no-verify -m x", "sans hooks"),
]


@pytest.mark.parametrize(("commande", "fragment"), ENVELOPPES_REFUSEES)
def test_enveloppe_a_option_a_valeur_refusee(commande, fragment):
    resultat = refus(commande)
    assert resultat is not None, commande
    assert fragment in resultat, (commande, resultat)


@pytest.mark.parametrize(
    "commande",
    [
        "nice -n 5 python -m pytest -q",
        "env -C sous-dossier ls",
        "env -C sous-dossier git push -u origin HEAD",
        "env -S 'python -m pytest -q'",
        "timeout 60 python -m pytest -q",
        "env echo git push origin main",
        "sudo apt-get install -y jq",
    ],
)
def test_enveloppe_a_option_a_valeur_admise(commande):
    assert refus(commande) is None, commande


def test_env_c_change_le_dossier_de_la_commande_seulement():
    def lire(chemin):
        return "main" if chemin == "B" else "lot-1/x"

    assert "push vers main" in motif("env -C B git push", lire, "Bash")
    assert "push vers main" in motif("sudo --chdir=B git push", lire, "Bash")
    # le shell, lui, reste dans le dossier de la session
    assert motif("env -C B true; git push", lire, "Bash") is None


# garde-4 : Start-Process -WorkingDirectory.
START_PROCESS_REFUSES = [
    ("Start-Process -WorkingDirectory C:/x gh -ArgumentList 'pr','merge','12'", "fusion"),
    ("Start-Process -WorkingDirectory C:/x git -ArgumentList 'push','origin','main'", "push vers main"),
    (
        "Start-Process -WorkingDirectory C:/x -FilePath gh -ArgumentList 'pr merge 5 --admin'",
        "--admin",
    ),
    ('Start-Process -WorkingDirectory C:/x gh "pr merge 5"', "autre dépôt"),
    ("Start-Process -WorkingDirectory:C:/x gh 'pr merge 5'", "autre dépôt"),
    ("Start-Process -ArgumentList 'pr merge 5' -FilePath gh -WorkingDirectory C:/x", "autre dépôt"),
    ("saps -WorkingDirectory C:/x git 'push origin main'", "push vers main"),
    ("Start-Process -Verb RunAs git -ArgumentList 'push','origin','main'", "push vers main"),
    ("Start-Process -WindowStyle Hidden -FilePath git -ArgumentList 'push origin main'", "push vers main"),
    ("Start-Process -RedirectStandardOutput o.txt gh 'pr merge 5 --admin'", "--admin"),
]


@pytest.mark.parametrize(("commande", "fragment"), START_PROCESS_REFUSES)
def test_start_process_a_option_a_valeur_refuse(commande, fragment):
    for outil in ("PowerShell", None):
        resultat = motif(commande, outil=outil)
        assert resultat is not None, (commande, outil)
        assert fragment in resultat, (commande, outil, resultat)


def test_start_process_working_directory_vaut_pour_la_commande_lancee():
    def lire(chemin):
        return "main" if chemin == "C:/x" else "lot-1/x"

    lance = "Start-Process -WorkingDirectory C:/x git -ArgumentList 'push','origin','HEAD'"
    assert "push vers main" in motif(lance, lire, "PowerShell")
    assert motif("Start-Process -WorkingDirectory C:/x notepad; git push", lire, "PowerShell") is None


# garde-8 : un chemin au format Git Bash, sous Windows.


@pytest.mark.parametrize(
    ("chemin", "windows", "attendu"),
    [
        ("/c/src/x", True, "C:/src/x"),
        ("/C/src/x", True, "C:/src/x"),
        ("/c", True, "C:/"),
        ("/cd/x", True, "/cd/x"),
        ("C:/src/x", True, "C:/src/x"),
        ("../B", True, "../B"),
        ("/c/src/x", False, "/c/src/x"),
    ],
)
def test_chemin_natif(monkeypatch, chemin, windows, attendu):
    monkeypatch.setattr(garde_claude, "WINDOWS", windows)
    assert garde_claude.chemin_natif(chemin) == attendu


@pytest.mark.parametrize(
    "commande", ["cd /c/src/x && git push -u origin HEAD", "git -C /c/src/x push", "cd /c/src/x; git push"]
)
def test_chemin_git_bash_lu_sous_windows(monkeypatch, commande):
    monkeypatch.setattr(garde_claude, "WINDOWS", True)

    def lire(chemin):
        return "lot-13/x" if chemin == "C:/src/x" else None

    assert motif(commande, lire, "Bash") is None, commande


def test_branche_courante_illisible_a_son_message():
    for commande in ("git push", "git push origin HEAD", "git -C ailleurs push"):
        resultat = refus(commande, courante=None)
        assert "branche courante illisible" in resultat, commande
        assert "push vers main" not in resultat, commande
    assert "push vers main" in refus("git push", courante="main")


# --- revue de la PR (tour 1) : blocs PowerShell, GIT_DIR, pipelines, interprètes ---------------

# Un bloc PowerShell `{ … }`, collé ou non, et une affectation `$x = …` ne cachent ni la commande ni
# un changement de dossier.
BLOCS_EDOUARD = [
    "try { gh pr merge 12 --squash } catch {}",
    "try {gh pr merge 12 --squash} catch {}",
    "$out = gh pr merge 12 --squash",
    "$out=gh pr merge 12 --squash",
    "if ($LASTEXITCODE -eq 0) {gh pr merge 12 --squash}",
    "{gh pr merge 12 --squash}",
    "1 | % { gh pr merge 12 --squash }",
    "trap { gh pr merge 12 --squash }",
]


@pytest.mark.parametrize("outil", ["PowerShell", None])
@pytest.mark.parametrize("commande", BLOCS_EDOUARD)
def test_bloc_powershell_ne_cache_pas_la_fusion(commande, outil):
    resultat = motif(commande, outil=outil, mode="edouard")
    assert resultat is not None, (commande, outil)
    assert "mode fusion : edouard" in resultat, (commande, outil, resultat)


BLOCS_REFUSES = [
    ("$out = gh pr merge 12 --admin", "--admin"),
    ("$a, $b = gh pr merge 12 --admin", "--admin"),
    ("[string]$s = gh pr merge 12 --admin", "--admin"),
    ("$out += gh pr merge 12 --admin", "--admin"),
    ("$null = git push origin main", "push vers main"),
    ("&{git push origin main}", "push vers main"),
    ("& { git push origin main }", "push vers main"),
    ("1 | % { git push origin main }", "push vers main"),
    ("1 | ForEach-Object -Process {git push origin main}", "push vers main"),
    ("Invoke-Command -ComputerName x -ScriptBlock {git push origin main}", "push vers main"),
    (". {git push origin main}", "push vers main"),
    ("try { $null = git push origin main } finally {}", "push vers main"),
    ("trap [Exception] {git push origin main}", "push vers main"),
    ("try {Remove-Item -Recurse .githooks} catch {}", "garde-fous"),
]


@pytest.mark.parametrize("outil", ["PowerShell", None])
@pytest.mark.parametrize(("commande", "fragment"), BLOCS_REFUSES)
def test_bloc_powershell_refuse(commande, fragment, outil):
    resultat = motif(commande, outil=outil)
    assert resultat is not None, (commande, outil)
    assert fragment in resultat, (commande, outil, resultat)


@pytest.mark.parametrize("outil", ["PowerShell", None])
@pytest.mark.parametrize(
    "commande",
    [
        r"try { Set-Location ..\B; gh pr merge 12 } finally { Pop-Location }",
        r"try {Set-Location ..\B; gh pr merge 12} finally {Pop-Location}",
        r"& { Set-Location ..\B }; gh pr merge 12",
        r"$x = Set-Location ..\B; gh pr merge 12",
        r"if ($true) {Push-Location ..\B}; gh pr merge 12",
    ],
)
def test_bloc_powershell_ne_cache_pas_le_changement_de_dossier(commande, outil):
    verts, vus = _espion(True)
    resultat = garde_claude.motif_de_refus(
        commande, BRANCHE, lambda c: "lot-1/x", verts, outil, fusion=lambda d: "session"
    )
    assert resultat is not None, (commande, outil)
    assert "fusion après un changement de dossier" in resultat, (commande, outil, resultat)
    assert vus == [], (commande, outil)


@pytest.mark.parametrize("outil", ["PowerShell", None])
@pytest.mark.parametrize(
    ("commande", "controles"),
    [
        ("try { python -m pytest -q } catch {}", []),
        ("$out = gh pr view 12", []),
        ("$out = gh pr merge 12 --squash", ["12"]),
        ("try { gh pr merge 12 --squash } catch {}", ["12"]),
        ("if ($LASTEXITCODE -eq 0) {gh pr merge 12 --squash}", ["12"]),
        ("Get-ChildItem | ForEach-Object { $_.Name }", []),
        ("$h = @{a=1}; git push origin lot-1/x", []),
        ("git stash list; $n = 0", []),
        ("trap { Write-Host erreur; continue }", []),
    ],
)
def test_bloc_powershell_admis(commande, controles, outil):
    verts, vus = _espion(True)
    resultat = garde_claude.motif_de_refus(
        commande, BRANCHE, lambda c: "lot-1/x", verts, outil, fusion=lambda d: "session"
    )
    assert resultat is None, (commande, outil, resultat)
    assert vus == controles, (commande, outil, vus)


@pytest.mark.parametrize(
    "commande",
    ["trap 'git push origin main' EXIT", "trap 'rm -rf .githooks' EXIT"],
)
def test_trap_bash_lit_sa_commande(commande):
    assert refus(commande) is not None, commande


def test_trap_bash_sans_commande_dangereuse_admis():
    assert refus("trap 'rm -f \"$tmp\"' EXIT") is None
    assert refus("trap - EXIT") is None


# GIT_DIR, GIT_WORK_TREE, GIT_COMMON_DIR : gh y trouve son dépôt, comme dans GH_REPO.
GIT_DIR_FUSIONS = [
    "GIT_DIR=../B/.git gh pr merge 12",
    "env GIT_DIR=../B/.git gh pr merge 12",
    "export GIT_DIR=../B/.git; gh pr merge 12",
    r"$env:GIT_DIR='..\B\.git'; gh pr merge 12",
    "GIT_WORK_TREE=../B gh pr merge 12",
    "GIT_COMMON_DIR=../B/.git gh pr merge 12",
    "GIT_DIR=../B/.git gh api -X PUT repos/{owner}/{repo}/pulls/12/merge",
]


@pytest.mark.parametrize("mode", ["session", "edouard"])
@pytest.mark.parametrize("commande", GIT_DIR_FUSIONS)
def test_git_dir_dans_la_commande_refuse_la_fusion(commande, mode):
    verts, vus = _espion(True)
    resultat = garde_claude.motif_de_refus(
        commande, BRANCHE, lambda c: "lot-1/x", verts, fusion=lambda d: mode
    )
    assert resultat is not None, (commande, mode)
    assert "autre dépôt" in resultat, (commande, mode, resultat)
    assert vus == [], (commande, mode)


@pytest.mark.parametrize("commande", ["GIT_DIR=x gh pr view 12", "export GIT_DIR=x; git status"])
def test_git_dir_sans_fusion_admis(commande):
    assert refus(commande) is None, commande


# Un `cd` dans un pipeline Bash, ou lancé en fond, tourne dans un sous-shell ; `pushd -n` ne change
# que la pile. La branche courante est alors celle de la session (main ici, lot-13/x dans B).
@pytest.mark.parametrize("outil", ["Bash", None])
@pytest.mark.parametrize(
    ("commande", "fragment"),
    [
        ("cd B | true; git push", "push vers main"),
        ("cd B|true; git push", "push vers main"),
        ("cd B |& tee log; git push", "push vers main"),
        ("cd B & git push", "push vers main"),
        ("cd B & wait; git push origin HEAD", "push vers main"),
        ("(cd B &); git push", "push vers main"),
        ("pushd -n B; git push", "push vers main"),
        ("pushd -n B >/dev/null; git push origin HEAD", "push vers main"),
        ("{ cd B; } | cat; git push", "push vers main"),
        ("{ cd B && echo x; } 2>&1 | tail -20; git push", "push vers main"),
        # le dernier élément d'un pipeline : sous-shell, sauf `shopt -s lastpipe`
        ("true | cd B; git push", "illisible"),
    ],
)
def test_cd_dans_un_pipeline_ou_en_fond_ne_reste_pas(commande, fragment, outil):
    resultat = motif(commande, _courante_main_dans_la_session(), outil)
    assert resultat is not None, (commande, outil)
    assert fragment in resultat, (commande, outil, resultat)


@pytest.mark.parametrize(
    ("commande", "outil"),
    [
        ("cd B && git log | head; git push origin HEAD", "Bash"),
        ("cd B; git status | cat; git push", "Bash"),
        ("cd B && { echo x; echo y; }; git push", "Bash"),
        ("cd B && echo x && git push", "Bash"),
        ("Set-Location B | Out-Null; git push", "PowerShell"),
    ],
)
def test_cd_hors_pipeline_suivi(commande, outil):
    assert motif(commande, _courante_main_dans_la_session(), outil) is None, (commande, outil)


def test_pushd_n_leve_le_drapeau_de_la_fusion():
    assert "fusion après un changement de dossier" in refus("pushd -n ../B; gh pr merge 12")


def test_esperluette_de_cmd_garde_le_dossier():
    # Dans cmd, `&` enchaîne dans le même shell : le cd vaut pour git push, qui vise main dans B.
    def lire(chemin):
        return "main" if chemin == "B" else "lot-13/x"

    for outil in ("Bash", "PowerShell", None):
        resultat = motif('cmd /c "cd B & git push"', lire, outil)
        assert resultat is not None, outil
        assert "push vers main" in resultat, (outil, resultat)


# Le drapeau d'un candidat d'interprète ne passe pas au suivant : chacun lit la même commande.
@pytest.mark.parametrize("outil", ["Bash", "PowerShell", None])
@pytest.mark.parametrize(
    "commande",
    [
        'bash -c "gh pr merge 12 --squash && cd .."',
        'pwsh -Command "gh pr merge 12 --squash; Set-Location .."',
    ],
)
def test_fusion_avant_le_cd_d_un_interprete_admise(commande, outil):
    verts, vus = _espion(True)
    resultat = garde_claude.motif_de_refus(
        commande, BRANCHE, lambda c: "lot-1/x", verts, outil, fusion=lambda d: "session"
    )
    assert resultat is None, (commande, outil, resultat)
    assert vus and set(vus) == {"12"}, (commande, outil, vus)


# --- le garde lancé par le hook de Codex, et les doubles du tableau M0 ---------------------------
#
# Aucun réseau, aucun objet réel : un faux `gh` qui note ses appels, des entrées de hook écrites à
# la main. Chaque cas tourne pour une entrée de Claude Code, puis pour une entrée de Codex, qui
# lance le garde avec `--codex`.

CLIENTS = [pytest.param((), id="claude"), pytest.param(("--codex",), id="codex")]
VERTS = (0, '[{"bucket":"pass"},{"bucket":"skipping"}]')
SESSION = (0, "fusion: session\n")
PAS_VERTS = "fusion avant que tous les contrôles soient verts"
FUSION = "gh pr merge 3 --squash"


def _entree(commande, cwd, client=(), outil="Bash"):
    """L'entrée du hook pour une commande. Codex nomme `Bash` son outil de commande quel que soit
    le shell, et ajoute ses champs (`hook_event_name`, `turn_id`…) à ceux que le garde lit."""
    entree = {"tool_name": outil, "tool_input": {"command": commande}, "cwd": str(cwd)}
    if client:
        entree.update(
            hook_event_name="PreToolUse",
            session_id="s-1",
            turn_id="t-1",
            tool_use_id="u-1",
            model="modele-d-essai",
            permission_mode="default",
            transcript_path=None,
        )
    return json.dumps(entree)


def _refuse(r, fragment):
    """Un refus : le code 2 **et** un motif non vide sur la sortie d'erreur, sans lesquels Codex
    exécuterait la commande."""
    erreur = r.stderr.decode("utf-8")
    assert r.returncode == 2, (r.returncode, erreur)
    assert erreur.strip(), "refus sans motif"
    assert fragment in erreur, erreur
    return erreur


def _appels(dossier):
    temoin = dossier / "appels"
    return temoin.read_text(encoding="utf-8") if temoin.exists() else ""


@pytest.mark.parametrize("client", CLIENTS)
@pytest.mark.parametrize(
    "controles",
    [
        pytest.param((0, "[]"), id="D1-liste-vide"),
        pytest.param((0, "pas du json"), id="D2-json-illisible"),
        pytest.param((0, '{"bucket":"pass"}'), id="D2-pas-une-liste"),
        pytest.param((1, VERTS[1]), id="D3-code-d-erreur"),
        pytest.param((0, '[{"bucket":"pass"},{"bucket":"pending"}]'), id="D6-en-attente"),
        pytest.param((0, '[{"bucket":"pass"},{"bucket":"fail"}]'), id="D6-en-echec"),
    ],
)
def test_m0_fusion_refusee_par_les_controles(tmp_path, controles, client):
    """D1, D2, D3 et D6 : le mode se lit `session`, puis `gh pr checks` ne rend pas « tout vert »."""
    faux_gh(tmp_path, {"pr checks": controles, "api": SESSION})
    entree = _entree(FUSION, tmp_path, client)
    _refuse(lancer_avec_gh(tmp_path, entree, "--branche", "main", *client), PAS_VERTS)
    # le refus vient bien des contrôles : le mode a été lu, puis eux
    assert "contents/.copier-answers.yml" in _appels(tmp_path)
    assert "pr checks 3" in _appels(tmp_path)


@pytest.mark.parametrize("client", CLIENTS)
def test_m0_fusion_admise_tous_controles_verts(tmp_path, client):
    """D6, la fin : tous verts, en mode `session`, la fusion passe, sous les deux clients."""
    faux_gh(tmp_path, {"pr checks": VERTS, "api": SESSION})
    entree = _entree(FUSION, tmp_path, client)
    r = lancer_avec_gh(tmp_path, entree, "--branche", "main", *client)
    assert r.returncode == 0, r.stderr
    assert "pr checks 3" in _appels(tmp_path)


@pytest.mark.parametrize("client", CLIENTS)
@pytest.mark.parametrize(
    ("options", "fragment"),
    [
        (("--fusion", "session"), PAS_VERTS),  # le mode donné : seuls les contrôles manquent
        ((), "mode fusion : edouard"),  # le mode ne se lit pas non plus : il vaut `edouard`
    ],
)
def test_m0_fusion_refusee_sans_gh(tmp_path, options, fragment, client):
    """D3, la fin : `gh` est absent du PATH."""
    env = {**os.environ, "PATH": str(tmp_path)}
    r = subprocess.run(
        [sys.executable, str(SCRIPTS / "garde_claude.py"), "--branche", "main", *options, *client],
        input=_entree(FUSION, tmp_path, client).encode("utf-8"),
        capture_output=True,
        check=False,
        env=env,
    )
    _refuse(r, fragment)


def _main_sur(monkeypatch, entree, argv):
    """`main` dans le processus de pytest, qui voit le `BUDGET` que le test modifie."""
    import io
    import types

    monkeypatch.setattr(
        sys, "stdin", types.SimpleNamespace(buffer=io.BytesIO(entree.encode("utf-8")))
    )
    return garde_claude.main(argv)


@pytest.mark.parametrize("client", CLIENTS)
@pytest.mark.parametrize(
    ("options", "quoi"),
    [
        pytest.param(("--fusion", "session"), "contrôles non lus", id="D4-controles"),
        pytest.param((), "mode non lu", id="D5-mode"),
    ],
)
def test_m0_delai_epuise(tmp_path, monkeypatch, capsys, options, quoi, client):
    """D4 et le début de D5 : `gh` ne répond pas dans le délai. Le refus dit ce qui n'a pas été
    lu, et qu'il faut relancer : ni « pas verts », ni « mode fusion : edouard »."""
    faux_gh_lent(tmp_path, "fusion: session")
    gh_en_tete(monkeypatch, tmp_path)
    monkeypatch.setattr(garde_claude, "BUDGET", 0.5)
    argv = ["--branche", "main", *options, *client]
    assert _main_sur(monkeypatch, _entree(FUSION, tmp_path, client), argv) == 2
    assert capsys.readouterr().err == (
        f"modele-projet : refusé — budget de 0.5 s épuisé : {quoi}, relancer. "
        "Voir docs/modele/methode.md, « Les garde-fous ».\n"
    )


@pytest.mark.parametrize("client", CLIENTS)
@pytest.mark.parametrize("mode", [(1, ""), (0, "nom: essai\n"), (0, "fusion: Session\n")])
def test_m0_mode_illisible_vaut_edouard(tmp_path, mode, client):
    """D5, la fin : le mode se lit, mais ne dit pas `session`. Les contrôles, verts, ne sont pas
    lus : le refus du mode vient avant eux."""
    faux_gh(tmp_path, {"pr checks": VERTS, "api": mode})
    entree = _entree(FUSION, tmp_path, client)
    _refuse(lancer_avec_gh(tmp_path, entree, "--branche", "main", *client), "mode fusion : edouard")
    assert "pr checks" not in _appels(tmp_path)


# D9 : sous `--codex`, chaque refus des cas ci-dessus rend 2 avec un motif (`_refuse`). Restent
# les sorties qui ne sont ni « rien refusé » ni un refus : Codex les compterait comme une erreur du
# hook, et exécuterait la commande.

ENTREE_SAINE = json.dumps({"tool_name": "Bash", "tool_input": {"command": "git status"}, "cwd": "."})
PAS_UN_REFUS = [
    # (entrée, options, code rendu à Claude Code)
    pytest.param("pas du json", ("--branche", "main"), 1, id="D10-json-illisible"),
    pytest.param("[1, 2]", ("--branche", "main"), 1, id="D10-pas-un-objet"),
    pytest.param("", ("--branche", "main"), 1, id="D10-entree-vide"),
    pytest.param(
        '{"tool_input": {"command": "git status"}}', ("--branche", "main"), 1, id="D10-sans-outil"
    ),
    pytest.param(
        '{"tool_name": "Bash", "tool_input": "x"}', ("--branche", "main"), 1, id="D10-autre-type"
    ),
    pytest.param(ENTREE_SAINE, (), 64, id="sans-reglages-ni-branche"),
    pytest.param(ENTREE_SAINE, ("--branche", "main", "--fusion", "oui"), 64, id="usage-invalide"),
    pytest.param(ENTREE_SAINE, ("--option-inconnue",), 64, id="option-inconnue"),
]


@pytest.mark.parametrize(("entree", "options", "code"), PAS_UN_REFUS)
def test_m0_sous_codex_tout_ce_qui_n_est_pas_admis_refuse(entree, options, code):
    """D9 et D10 : une entrée illisible ou un usage invalide rendent 1 ou 64 à Claude Code, une
    erreur non bloquante ; sous `--codex`, ils refusent, par 2 et un motif."""
    assert lancer(entree, *options).returncode == code
    _refuse(lancer(entree, *options, "--codex"), "modele-projet : refusé — ")


def test_m0_sous_codex_l_aide_ne_laisse_rien_passer():
    """`--help` rend 0 sans rien lire : dans la commande d'un hook, il laisserait tout passer."""
    assert lancer(ENTREE_SAINE, "--help").returncode == 0
    _refuse(lancer(ENTREE_SAINE, "--help", "--codex"), "modele-projet : refusé — ")


@pytest.mark.parametrize("client", CLIENTS)
def test_m0_une_commande_admise_reste_admise(client):
    """Le témoin de D9 et D10 : `--codex` ne refuse pas tout. Une commande admise rend 0, sans rien
    sur la sortie d'erreur."""
    r = lancer(_entree("git status", ".", client), "--branche", "main", *client)
    assert (r.returncode, r.stderr) == (0, b"")


@pytest.mark.parametrize(
    "commande",
    [
        # « ma`in » vaut « main » pour PowerShell (échappement), pas pour Bash (substitution)
        "git push origin ma" + chr(96) + "in",
        # la virgule sépare les éléments d'une liste en PowerShell, pas en Bash
        "git push origin x,main",
    ],
)
def test_m0_d12_une_commande_powershell_nommee_bash_est_lue_de_toutes_les_facons(commande):
    """D12 : Codex nomme `Bash` son outil de commande quel que soit le shell. Lue en Bash seul,
    comme le garde lit l'outil `Bash` de Claude Code, la commande passerait."""
    assert lancer(_entree(commande, "."), "--branche", "main").returncode == 0
    entree = _entree(commande, ".", ("--codex",))
    _refuse(lancer(entree, "--branche", "main", "--codex"), "push vers main")


def test_m0_d12_un_outil_mcp_structure_passe():
    """D12 : un outil MCP de Codex envoie ses arguments, sans champ de commande. Le garde ne les
    lit pas : ce canal n'est pas gardé, et la méthode le dit."""
    entree = {
        "tool_name": "mcp__github__merge_pull_request",
        "tool_input": {"owner": "o", "repo": "d", "pull_number": 3, "merge_method": "squash"},
        "cwd": ".",
        "hook_event_name": "PreToolUse",
    }
    r = lancer(json.dumps(entree), "--codex")  # sans `--branche` : rien n'est chargé ni lancé
    assert (r.returncode, r.stderr) == (0, b"")


# Une entrée de l'outil de commande qui ne porte aucune commande : le champ a changé de nom, ou
# manque. Rien ne dit ce que l'outil lancerait.
SANS_COMMANDE = [
    pytest.param({"tool_name": "Bash", "cwd": "."}, id="sans-tool_input"),
    pytest.param({"tool_name": "Bash", "tool_input": {}, "cwd": "."}, id="tool_input-vide"),
    pytest.param({"tool_name": "Bash", "tool_input": None, "cwd": "."}, id="tool_input-nul"),
    pytest.param(
        {"tool_name": "Bash", "tool_input": {"commande": "git push origin main"}, "cwd": "."},
        id="un-autre-champ",
    ),
    pytest.param({"tool_name": "PowerShell", "tool_input": {}, "cwd": "."}, id="PowerShell"),
    pytest.param({"tool_name": "Monitor", "tool_input": {}, "cwd": "."}, id="Monitor"),
]
MOTIF_SANS_COMMANDE = "modele-projet : refusé — outil de commande sans commande à lire"


@pytest.mark.parametrize("entree", SANS_COMMANDE)
def test_m0_d10_sous_codex_un_outil_de_commande_sans_commande_refuse(entree):
    """D10 et D12 ensemble (relecture de la PR du renfort local, constat 3) : sous `--codex`,
    l'outil de commande doit porter une commande que le garde lit, sinon il refuse, par 2 et un
    motif ; l'outil MCP structuré, lui, passe toujours, sans rien sur la sortie d'erreur. Claude
    Code garde son code 0 : son outil de commande porte toujours `command`."""
    texte = json.dumps(entree)
    r = lancer(texte, "--branche", "main")
    assert (r.returncode, r.stderr) == (0, b""), entree
    _refuse(lancer(texte, "--branche", "main", "--codex"), MOTIF_SANS_COMMANDE)
    mcp = {"tool_name": "mcp__github__merge_pull_request", "tool_input": {"pull_number": 3}}
    for options in (("--branche", "main"), ("--branche", "main", "--codex")):
        r = lancer(json.dumps({**mcp, "cwd": "."}), *options)
        assert (r.returncode, r.stderr) == (0, b""), options


def test_m0_d12_apply_patch_n_est_pas_une_commande():
    """D12 : `apply_patch` porte son texte dans `tool_input.command`. Si le hook le retenait, le
    garde lirait ce texte comme une commande, et refuserait un correctif dont le contexte cite un
    push : le motif du hook livré ne le retient donc pas (`tests/test_rendu.py`)."""
    correctif = (
        "*** Begin Patch\n*** Update File: note.md\n@@\n git push origin main\n+une ligne\n"
        "*** End Patch\n"
    )
    entree = _entree(correctif, ".", ("--codex",), outil="apply_patch")
    _refuse(lancer(entree, "--branche", "main", "--codex"), "push vers main")


# --- D7 et D8 : la création de dépôt et le changement de compte ---------------------------------

JETON_INVENTE = "jeton-invente-pour-l-essai"


def _montage_du_temoin(dossier):
    """Un faux `gh` dans `dossier`, dont le témoin fonctionne : dans ce montage même, le garde,
    lancé sur une fusion, appelle `gh`, et l'appel est noté. Sans cela, un témoin vide ne
    prouverait rien : le double pourrait être introuvable. Le faux répondrait un jeton inventé à
    `gh auth token`. Rend le témoin remis à vide."""
    faux_gh(dossier, {"pr checks": VERTS, "auth token": (0, JETON_INVENTE + "\n")})
    r = lancer_avec_gh(dossier, _entree(FUSION, dossier), "--branche", "main", "--fusion", "session")
    assert r.returncode == 0, r.stderr
    assert "pr checks 3" in _appels(dossier)
    for trace in [dossier / "appels", *dossier.glob("appel-*")]:
        trace.unlink()


DEPOT_RESERVE = [
    "gh repo create essai-droits-jamais --private",
    "gh repo create",
    "gh repo delete o/d --yes",
    "gh repo rename autre-nom",
    "gh repo archive o/d --yes",
    "gh repo unarchive o/d",
    "gh repo edit --visibility public",
    "gh -R o/d repo edit --description x",
    "gh repo fork o/d",
    "gh repo sync",
    "gh repo set-default o/d",
    "gh repo deploy-key add cle.pub",
    # par l'API : créer, renommer, archiver ou rendre public, supprimer, céder, naître d'un gabarit
    "gh api user/repos -f name=essai",
    "gh api -X POST user/repos -f name=essai",
    "gh api --method POST orgs/o/repos -f name=essai",
    "gh api -X PATCH repos/o/d -f archived=true",
    "gh api -X PATCH repos/{owner}/{repo} -f private=false",
    "gh api -X DELETE repos/o/d",
    "gh api -X POST repos/o/d/transfer -f new_owner=x",
    "gh api repos/o/gabarit/generate -f name=essai",
    "gh api -X POST repos/o/d/forks",
    "gh api -X POST https://api.github.com/user/repos -f name=essai",
    'gh api graphql -f query=\'mutation { createRepository(input: {name: "essai"}) { clientMutationId } }\'',
    "bash -c 'gh repo create essai'",
    "pwsh -Command \"gh repo delete o/d --yes\"",
    # chaque mutation GraphQL que le garde nomme (relecture de la PR du renfort local, constat 7)
    *(
        f"gh api graphql -f query='mutation($id:ID!){{ {operation}(input: {{repositoryId: $id}}) "
        "{ clientMutationId } }' -f id=x"
        for operation in (
            "createRepository",
            "cloneTemplateRepository",
            "updateRepository",
            "archiveRepository",
            "unarchiveRepository",
            "deleteRepository",
            "transferRepository",
        )
    ),
]
DEPOT_PERMIS = [
    "gh repo view",
    "gh repo view o/d --json name,visibility",
    "gh -R o/d repo view",
    "gh repo list --limit 100",
    "gh repo clone o/d",
    "gh repo",
    "gh repo --help",
    # les lectures par l'API, et l'écriture d'autre chose qu'un dépôt
    "gh api user/repos",
    "gh api repos/o/d",
    "gh api repos/o/d --jq .private",
    "gh api -X PATCH repos/o/d/issues/3 -f state=closed",
    "gh api repos/o/d/issues/3/comments -f body=essai",
    # une lecture GraphQL paramétrée, la forme du workflow `texte-pr` ; une mutation d'autre chose
    f"gh api graphql -f query='{LECTURE_PARAMETREE}' -f owner=o -f name=d -F n=3",
    "gh api graphql -f query='query { repository(owner: \"o\", name: \"d\") { isArchived } }'",
    MUTATION_LIBRE,
]
MOTIF_DEPOT = "dépôt créé, supprimé ou réglé : à Edouard"


@pytest.mark.parametrize("client", CLIENTS)
@pytest.mark.parametrize("commande", DEPOT_RESERVE)
def test_m0_d7_la_creation_de_depot_est_refusee(tmp_path, commande, client):
    """D7 : `gh repo` hors lecture, et l'écriture d'un dépôt par l'API. Le garde refuse sans
    appeler `gh` : le témoin, qui fonctionne dans ce montage, reste vide."""
    _montage_du_temoin(tmp_path)
    entree = _entree(commande, tmp_path, client)
    _refuse(lancer_avec_gh(tmp_path, entree, "--branche", "main", *client), MOTIF_DEPOT)
    assert _appels(tmp_path) == "" and not list(tmp_path.glob("appel-*"))


@pytest.mark.parametrize("client", CLIENTS)
@pytest.mark.parametrize("commande", DEPOT_PERMIS)
def test_m0_d7_la_lecture_d_un_depot_reste_permise(tmp_path, commande, client):
    """D7, la fin : `gh repo view`, `list` et `clone`, et les lectures par l'API, passent."""
    faux_gh(tmp_path, {})
    entree = _entree(commande, tmp_path, client)
    r = lancer_avec_gh(tmp_path, entree, "--branche", "main", *client)
    assert (r.returncode, r.stderr) == (0, b""), commande


def test_m0_d7_une_mutation_voisine_n_est_pas_celle_d_un_depot():
    """Le nom d'une mutation de dépôt commence et finit là où il commence et finit :
    `createRepositoryRuleset` est une règle, que le garde refuse sous son propre motif, pas la
    création d'un dépôt ; un nom plus long, des deux côtés, est une autre mutation."""
    commande = "gh api graphql -f query='mutation { createRepositoryRuleset(input: {}) { id } }'"
    assert "l'API" in refus(commande)
    for operation in ("updateRepositoryWebCommitSignoffSetting", "essaiCreateRepository"):
        commande = f"gh api graphql -f query='mutation {{ {operation}(input: {{}}) {{ id }} }}'"
        assert refus(commande) is None, operation


MODES_LUS = [
    pytest.param(SESSION, id="session"),
    pytest.param((0, "fusion: edouard\n"), id="edouard"),
]


@pytest.mark.parametrize("client", CLIENTS)
@pytest.mark.parametrize("mode", MODES_LUS)
@pytest.mark.parametrize(
    "commande",
    [
        "gh api graphql --input corps.json",
        "gh api graphql -F query=@requete.graphql",
        'gh api graphql -f query="$REQUETE"',
    ],
)
def test_m0_d7_un_corps_graphql_indetermine_est_refuse_dans_les_deux_modes(
    tmp_path, commande, mode, client
):
    """D7 et D9 (relecture de la PR du renfort local, constat 2) : le garde ne lit pas la requête,
    qui peut créer un dépôt comme fusionner une PR. Il refuse dans les deux modes, sans appeler
    `gh` : le mode, que le faux `gh` répondrait, n'est pas lu."""
    _montage_du_temoin(tmp_path)
    faux_gh(tmp_path, {"api": mode})
    entree = _entree(commande, tmp_path, client)
    r = lancer_avec_gh(tmp_path, entree, "--branche", "main", *client)
    _refuse(r, "modele-projet : refusé — requête GraphQL que le garde ne lit pas")
    assert _appels(tmp_path) == "" and not list(tmp_path.glob("appel-*"))


@pytest.mark.parametrize("client", CLIENTS)
@pytest.mark.parametrize("mode", MODES_LUS)
def test_m0_d7_une_lecture_graphql_parametree_passe_dans_les_deux_modes(tmp_path, mode, client):
    """Le témoin inverse : la lecture paramétrée du workflow `texte-pr` passe dans les deux modes,
    sans que le garde appelle `gh`."""
    _montage_du_temoin(tmp_path)
    faux_gh(tmp_path, {"api": mode})
    commande = f"gh api graphql -f query='{LECTURE_PARAMETREE}' -f owner=o -f name=d -F n=3"
    r = lancer_avec_gh(tmp_path, _entree(commande, tmp_path, client), "--branche", "main", *client)
    assert (r.returncode, r.stderr) == (0, b"")
    assert _appels(tmp_path) == "" and not list(tmp_path.glob("appel-*"))


COMPTE_RESERVE = [
    "gh auth login",
    "gh auth login --with-token < jeton.txt",
    "gh auth logout",
    "gh auth logout --user autre",
    "gh auth switch",
    "gh auth switch --user autre",
    "gh auth refresh -s delete_repo",
    "gh auth setup-git",
    # une variable qui change le compte, le profil ou l'hôte de gh, posée devant une commande
    "GH_TOKEN=x gh pr list",
    "GITHUB_TOKEN=x gh pr list",
    "GH_ENTERPRISE_TOKEN=x gh pr list",
    "GH_CONFIG_DIR=/tmp/autre gh pr list",
    "GH_HOST=exemple.test gh pr list",
    "env GH_CONFIG_DIR=/tmp/autre gh auth status",
    "export GH_TOKEN=x; gh pr list",
    "declare -x GH_HOST=exemple.test && gh pr list",
    "read -r GH_TOKEN < jeton.txt; export GH_TOKEN; gh pr list",
    'GH_"TOKEN"=x gh pr list',
    "bash -c 'GH_TOKEN=x gh pr list'",
    # PowerShell et cmd
    "$env:GH_TOKEN = 'x'; gh pr list",
    "$env:GH_CONFIG_DIR='C:/autre'; gh pr list",
    "${env:GITHUB_TOKEN} = 'x'; gh pr list",
    "Set-Item env:GH_TOKEN x; gh pr list",
    "Set-Item -Path Env:\\GH_HOST -Value exemple.test",
    "[Environment]::SetEnvironmentVariable('GH_TOKEN', 'x', 'User')",
    "set GH_TOKEN=x&& gh pr list",
    "setx GH_CONFIG_DIR C:/autre",
    # l'affectation n'apparaît qu'une fois les arguments de l'enveloppe rassemblés
    "powershell -Command '$env:GH_TOKEN' '=' 'x'",
    # l'affectation, partout où le garde lit une commande (relecture de la PR, constat 4)
    "GH_TOKEN=x",
    "FOO=1 GH_TOKEN=x gh pr list",
    "env -i GH_TOKEN=x gh pr list",
    "if GH_TOKEN=x gh pr list; then echo oui; fi",
    "(GH_HOST=exemple.test gh pr list)",
    "git status && GH_TOKEN=x gh pr list",
    'GH_TOKEN="$(cat jeton.txt)" gh pr list',
    "GH_TOKEN=$(cat jeton.txt) gh pr list",
    "readonly GH_HOST=exemple.test",
    "typeset -x GH_TOKEN=x",
    "local GH_TOKEN=x",
    "mapfile -t GH_TOKEN < jeton.txt",
    "readarray GH_HOST < hote.txt",
    'cmd /c "set GH_TOKEN=x&& gh pr list"',
    'set "GH_TOKEN=x"',
    "set /p GH_TOKEN=<jeton.txt",
    "printf -v GH_TOKEN %s x",
    "printf -vGH_HOST %s exemple.test",
    "$env:GH_TOKEN += 'x'",
    "[string]$env:GH_HOST = 'exemple.test'",
    "si env:GH_TOKEN x",
    "Set-Content -Path env:GH_HOST -Value exemple.test",
    "sc env:GH_HOST exemple.test",
    "Add-Content env:GH_TOKEN x",
    "ac env:GH_TOKEN x",
    "New-Item -Path Env: -Name GH_TOKEN -Value x",
    "ni env:GH_TOKEN -Value x",
    '[System.Environment]::SetEnvironmentVariable("GH_HOST", "exemple.test")',
    "[Environment]::SetEnvironmentVariable( 'GH_CONFIG_DIR', 'C:/autre' )",
    "[Environment]::SetEnvironmentVariable ('GH_TOKEN', 'x')",
    # l'appel n'apparaît qu'une fois les arguments de l'enveloppe rassemblés
    "powershell -Command '[Environment]::SetEnvironmentVariable(' \"'GH_TOKEN',\" \"'x')\"",
]
COMPTE_PERMIS = [
    "gh auth status",
    "gh auth status --active --hostname github.com",
    "gh auth",
    "gh auth --help",
    # nommer une de ces variables sans la poser : une recherche, une lecture de workflow
    "grep -rn GH_TOKEN .github/workflows",
    "grep -c GITHUB_TOKEN .github/workflows/ci.yml",
    'test -n "$GH_HOST" && echo pose',
    "gh secret list",
    # une autre variable, dont le nom contient celui d'une variable de gh
    "MON_GH_HOST=exemple.test printenv MON_GH_HOST",
    "export GH_HOSTNAME=exemple.test",
    "export MON_GH_HOST=exemple.test",
    "$env:MON_GH_HOST = 'exemple.test'",
    "Set-Item env:GH_HOSTNAME exemple.test",
    # le même texte comme une donnée : une recherche, un affichage, un message, un fichier écrit
    # (relecture de la PR du renfort local, constat 4)
    "grep -n 'GH_HOST=' .env.exemple",
    'grep -rn "GH_TOKEN=" docs',
    "rg 'GITHUB_TOKEN=' .github",
    "Select-String -Pattern 'GH_CONFIG_DIR=' -Path notes.md",
    "Write-Output 'GH_HOST=exemple.test'",
    'Write-Host "GH_HOST=exemple.test"',
    "echo GH_HOST=exemple.test",
    "printf GH_HOST",
    "printf '%s\\n' GH_HOST",
    "printf 'GH_HOST=%s\\n' exemple.test",
    "printf '%s\\n' -v GH_TOKEN",
    'git commit -m "docs: GH_TOKEN=x ne se pose pas dans une session"',
    "Set-Content notes.txt 'GH_CONFIG_DIR=C:/autre'",
    "Add-Content .env.exemple 'GH_TOKEN='",
    "New-Item -Path notes -Name GH_TOKEN -ItemType File",
    "set -e",
    # une variable de PowerShell qui porte ce nom n'est pas celle de l'environnement
    "$GH_HOST = 'exemple.test'",
    "Set-Variable -Name GH_HOST -Value exemple.test",
    "echo SetEnvironmentVariable GH_TOKEN",
    # le nom dans la valeur d'une autre variable, ou nommé sans être posé
    'NOTE="GH_TOKEN=x" printenv NOTE',
    "set NOTE=GH_TOKEN=x",
    "set GH_TOKEN",
    "Set-Content env:NOTE 'GH_TOKEN=x'",
    "Set-Item env:NOTE GH_TOKEN",
    "env -u GH_TOKEN gh pr list",
]
MOTIF_COMPTE = "changement de compte : à Edouard"


@pytest.mark.parametrize("client", CLIENTS)
@pytest.mark.parametrize("commande", COMPTE_RESERVE)
def test_m0_d8_le_changement_de_compte_est_refuse(tmp_path, commande, client):
    """D8 : `gh auth` hors `status`, et les variables qui donnent à `gh` un autre compte, un autre
    profil ou un autre hôte. Le garde refuse sans appeler `gh`."""
    _montage_du_temoin(tmp_path)
    entree = _entree(commande, tmp_path, client)
    _refuse(lancer_avec_gh(tmp_path, entree, "--branche", "main", *client), MOTIF_COMPTE)
    assert _appels(tmp_path) == "" and not list(tmp_path.glob("appel-*"))


@pytest.mark.parametrize("client", CLIENTS)
def test_m0_d8_aucun_jeton_dans_la_sortie(tmp_path, client):
    """D8 : `gh auth token` est refusé sans que `gh` soit appelé. Le faux répondrait un jeton
    inventé : il n'est ni dans la sortie du garde ni dans sa sortie d'erreur."""
    _montage_du_temoin(tmp_path)
    r = lancer_avec_gh(
        tmp_path, _entree("gh auth token", tmp_path, client), "--branche", "main", *client
    )
    _refuse(r, "jeton gh exposé")
    assert JETON_INVENTE.encode() not in r.stdout + r.stderr
    assert _appels(tmp_path) == "" and not list(tmp_path.glob("appel-*"))


@pytest.mark.parametrize("separateur", [chr(92), "/", ""])
def test_d8_le_lecteur_env_de_powershell(separateur):
    """`Env:\\GH_HOST`, `Env:/GH_HOST`, `Env:GH_HOST` : lus en PowerShell, où l'antislash est un
    caractère ordinaire, les trois désignent la variable d'environnement."""
    commande = f"Set-Item -Path Env:{separateur}GH_HOST -Value exemple.test"
    assert refus_outil(commande, "PowerShell") == garde_claude.REFUS_COMPTE
    # le lecteur seul, le nom à part
    commande = f"New-Item -Path Env:{separateur} -Name GH_TOKEN -Value x"
    assert refus_outil(commande, "PowerShell") == garde_claude.REFUS_COMPTE
    assert refus_outil(f"New-Item -Path Env:{separateur}notes -Name GH_TOKEN", "PowerShell") is None
    # le nom à part est un argument entier : une valeur qui le cite ne pose pas la variable
    commande = f"New-Item -Path Env:{separateur} -Name NOTES -Value 'voir GH_TOKEN=x'"
    assert refus_outil(commande, "PowerShell") is None


@pytest.mark.parametrize("client", CLIENTS)
@pytest.mark.parametrize("commande", COMPTE_PERMIS)
def test_m0_d8_la_lecture_du_compte_reste_permise(tmp_path, commande, client):
    """D8, la fin : `gh auth status` passe, et nommer une variable sans la poser aussi."""
    faux_gh(tmp_path, {})
    entree = _entree(commande, tmp_path, client)
    r = lancer_avec_gh(tmp_path, entree, "--branche", "main", *client)
    assert (r.returncode, r.stderr) == (0, b""), commande
