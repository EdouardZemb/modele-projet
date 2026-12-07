"""Le dépôt modèle applique ses propres garde-fous, à sa racine."""

import functools
import hashlib
import http.server
import json
import os
import re
import stat
import subprocess
import sys
import threading

import documentation
import pytest
import yaml
from conftest import (
    MOTIF_DU_TEMOIN,
    PERIMES,
    RACINE,
    TEMOIN_DU_GARDE,
    env_du_temoin,
    hook_codex,
    lancer_hook_codex,
    sans_echappatoire,
    temoin_vide,
    trouver_bash,
)
from test_combinaisons import CLOTURE, SCHEMA, lien_casse

CI = RACINE / ".github/workflows/ci.yml"
TEXTE_PR = RACINE / ".github/workflows/texte-pr.yml"
COPIER = yaml.safe_load((RACINE / "copier.yml").read_text(encoding="utf-8"))


def test_ruleset_du_depot_modele():
    ruleset = json.loads((RACINE / ".github/ruleset-main.json").read_text(encoding="utf-8"))
    regles = {r["type"]: r for r in ruleset["rules"]}
    contextes = {
        c["context"]
        for c in regles["required_status_checks"]["parameters"]["required_status_checks"]
    }
    assert contextes == {
        "tests (ubuntu-latest)",
        "tests (windows-latest)",
        "secrets",
        "confidentialite",
        "mecanique",
        "fausse-app",
        "texte-pr",
        "menage-cible",
    }

    jobs = [
        *yaml.safe_load(CI.read_text(encoding="utf-8"))["jobs"].values(),
        *yaml.safe_load(TEXTE_PR.read_text(encoding="utf-8"))["jobs"].values(),
    ]
    produits = set()
    for job in jobs:
        oses = job.get("strategy", {}).get("matrix", {}).get("os")
        if oses:
            produits |= {f"{job['name']} ({os})" for os in oses}
        else:
            produits.add(job["name"])
    assert contextes <= produits


def test_le_job_des_tests_a_60_minutes():
    """LE-29, puis LE-40 : sous Windows, la suite a dépassé 15, puis 25 min, sans test en échec.
    Puis, sur les douze exécutions de `main` du 04 au 07/11, jusqu'à 31 min 41 : trois ont passé
    les trois quarts de 40 min. Puis 32 min 39 s sur la PR #118, sous le seuil de 33 min 45 du
    délai de 45 min, et le job 34 min 36 s sur la PR #123, au-delà : le premier avertissement,
    qui a fait monter le délai à 50 min, seuil 37 min 30. Puis 45 min 52 s sur la PR #135, qui ne
    changeait que des textes, quand la suite avait pris 32 min 25 s au push d'avant : la variance
    du runner. Edouard a décidé le 14/11 de monter le délai à 60 min, seuil 45 min."""
    jobs = yaml.safe_load(CI.read_text(encoding="utf-8"))["jobs"]
    assert jobs["tests"]["timeout-minutes"] == 60


def test_le_job_menage_cible_a_2_minutes():
    """LE-40 : le délai d'un job neuf se règle sur des durées mesurées, jamais à vide. Trois
    exécutions de `menage-cible` sur la PR #121 ont pris 46 s, 45 s et 42 s : environ deux fois la
    plus longue, arrondi à la minute supérieure. À 2 min, l'avertissement part au-delà de 90 s."""
    jobs = yaml.safe_load(CI.read_text(encoding="utf-8"))["jobs"]
    assert jobs["menage-cible"]["timeout-minutes"] == 2


DEBUT_JOB = "Début du job"
DUREE_JOB = "Durée du job"
NOTE_L_HEURE = 'echo "DEBUT_JOB=$(date +%s)" >> "$GITHUB_ENV"'


@pytest.mark.parametrize("nom", ["tests", "mecanique", "menage-cible"])
def test_duree_des_jobs(nom):
    """LE-40 : chaque job visé note l'heure à sa première étape ; sa dernière, lancée même en cas
    d'échec, écrit sa durée dans le résumé du job et avertit au-delà des trois quarts du délai.
    Aucun contexte de GitHub Actions ne donne `timeout-minutes` : `DELAI_MIN` le recopie, et ce test
    les tient égaux. Les deux étapes sont les mêmes dans chaque job, et `shell: bash` : sans lui,
    elles tourneraient sous `pwsh` sous Windows. Ni l'une ni l'autre ne porte le mot `pytest`, dont
    une seule commande du job peut porter le nom, ni `test_mecanique`."""
    jobs = yaml.safe_load(CI.read_text(encoding="utf-8"))["jobs"]
    job = jobs[nom]
    assert job["env"]["DELAI_MIN"] == job["timeout-minutes"]
    debut, duree = job["steps"][0], job["steps"][-1]
    # Rien d'autre sur ces étapes : ni `env` qui masquerait `DELAI_MIN`, ni `continue-on-error`.
    assert debut == {"name": DEBUT_JOB, "shell": "bash", "run": NOTE_L_HEURE}
    assert set(duree) == {"name", "if", "shell", "run"}
    assert duree["name"] == DUREE_JOB
    assert duree["if"] == "always()"
    assert duree["shell"] == "bash"
    reference = jobs["tests"]["steps"]
    assert debut["run"] == reference[0]["run"]
    assert duree["run"] == reference[-1]["run"]
    for etape in (debut, duree):
        for mot in ("pytest", "test_mecanique"):
            assert mot not in etape["run"], (etape["name"], mot)


AVERTISSEMENT_DE_DUREE = (
    "::warning::tests (Linux) : 33 min 46 s sur 45 min ; alléger la suite, ou monter le délai dans "
    "une PR avec son test"
)
AVERTISSEMENT_MECANIQUE = (
    "::warning::mecanique (Linux) : 15 min 01 s sur 20 min ; alléger la suite, ou monter le délai "
    "dans une PR avec son test"
)


def test_avertissement_de_duree(tmp_path):
    """Les deux étapes de durée, lancées comme GitHub lance une étape `shell: bash` (un fichier,
    `bash --noprofile --norc -e -o pipefail`), l'horloge figée par une fonction `date` : au-delà
    des trois quarts du délai, un avertissement ; aux trois quarts exactement (2 025 s sur 45 min),
    aucun. La durée va au résumé du job dans les deux cas. Un second délai, celui de `mecanique`
    (900 s sur 20 min), tient le seuil, le délai du résumé et le nom du job à `DELAI_MIN` et à
    `GITHUB_JOB` : un seuil de 2 025 s ou un « sur 45 min » écrits en dur passeraient les seuls cas
    à 45 min."""
    jobs = yaml.safe_load(CI.read_text(encoding="utf-8"))["jobs"]
    debut = jobs["tests"]["steps"][0]

    def lancer(run, **variables):
        script = tmp_path / "etape.sh"
        script.write_text("date() { echo 1700002026; }\n" + run, encoding="utf-8", newline="\n")
        return subprocess.run(
            [trouver_bash(), "--noprofile", "--norc", "-e", "-o", "pipefail", str(script)],
            env={**os.environ, **variables},
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )

    environnement = tmp_path / "github-env"
    r = lancer(debut["run"], GITHUB_ENV=str(environnement))
    assert r.returncode == 0, r.stdout + r.stderr
    assert environnement.read_text(encoding="utf-8") == "DEBUT_JOB=1700002026\n"

    # (job, DELAI_MIN, DEBUT_JOB, ligne du résumé, avertissement attendu ou None) ; l'horloge à
    # 1700002026. Chaque job lance sa propre étape « Durée du job ».
    for job, delai, debut_job, ligne, avertissement in (
        ("tests", "45", "1700000000", "tests (Linux) : 33 min 46 s sur 45 min",
         AVERTISSEMENT_DE_DUREE),
        ("tests", "45", "1700000001", "tests (Linux) : 33 min 45 s sur 45 min", None),
        # les secondes sur deux chiffres
        ("tests", "45", "1700001961", "tests (Linux) : 1 min 05 s sur 45 min", None),
        # un autre délai : 901 s dépasse les trois quarts de 20 min, 900 s les atteint
        ("mecanique", "20", "1700001125", "mecanique (Linux) : 15 min 01 s sur 20 min",
         AVERTISSEMENT_MECANIQUE),
        ("mecanique", "20", "1700001126", "mecanique (Linux) : 15 min 00 s sur 20 min", None),
    ):
        cas = (job, debut_job)
        resume = tmp_path / f"resume-{job}-{debut_job}"
        r = lancer(
            jobs[job]["steps"][-1]["run"],
            DELAI_MIN=delai,
            GITHUB_JOB=job,
            RUNNER_OS="Linux",
            GITHUB_STEP_SUMMARY=str(resume),
            DEBUT_JOB=debut_job,
        )
        assert r.returncode == 0, (cas, r.stdout + r.stderr)
        if avertissement is None:
            assert "::warning::" not in r.stdout, (cas, r.stdout)
        else:
            assert avertissement in r.stdout, (cas, r.stdout)
            assert r.stdout.count("::warning::") == 1, (cas, r.stdout)
        assert f"sur {delai} min" in resume.read_text(encoding="utf-8"), cas
        assert resume.read_text(encoding="utf-8") == ligne + "\n", cas


AUCUN_CACHE = "Aucun cache Python sous template/scripts/modele"


def test_aucun_cache_apres_les_tests(tmp_path):
    """AM-1 : après `pytest`, sur les deux systèmes, une étape échoue sur tout `__pycache__` sous
    `template/scripts/modele/`, que le garde protège. Elle lit le disque, pas git, qui ignore ce
    dossier ; sans le mot `pytest`, dont une seule commande du job peut porter le nom. Un `find` en
    échec (le dossier absent ou renommé) la fait échouer aussi, sans compter sur `-e` : sinon elle
    passerait à vide (LE-55)."""
    job = yaml.safe_load(CI.read_text(encoding="utf-8"))["jobs"]["tests"]
    etapes = job["steps"]
    (lancement,) = [e for e in etapes if "pytest" in e.get("run", "")]
    (etape,) = [e for e in etapes if e.get("name") == AUCUN_CACHE]
    assert etapes.index(etape) > etapes.index(lancement)
    # Sans `shell:`, l'étape tournerait sous `pwsh` sous Windows, où `find` est un autre programme.
    assert etape["shell"] == "bash"
    sans_echappatoire(job, AUCUN_CACHE)
    for mot in ("pytest", "git"):
        assert mot not in etape["run"], mot

    def lancer(dossier, options):
        return subprocess.run(
            [trouver_bash(), "--noprofile", "--norc", *options, "-c", etape["run"]],
            cwd=dossier,
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )

    propre = tmp_path / "propre"
    (propre / "template/scripts/modele").mkdir(parents=True)
    sale = tmp_path / "sale"
    (sale / "template/scripts/modele/__pycache__").mkdir(parents=True)
    (sale / "template/scripts/modele/__pycache__/x.pyc").write_bytes(b"")
    absent = tmp_path / "absent"
    (absent / "template/scripts").mkdir(parents=True)
    # Comme GitHub lance une étape `shell: bash`, puis sans `-e` ni `pipefail` : le refus est écrit.
    for options in (["-e", "-o", "pipefail"], []):
        r = lancer(propre, options)
        assert r.returncode == 0, (options, r.stdout + r.stderr)
        r = lancer(sale, options)
        assert r.returncode == 1, (options, r.stdout + r.stderr)
        assert "::error::un cache Python sous template/scripts/modele" in r.stdout, options
        r = lancer(absent, options)
        assert r.returncode == 1, (options, r.stdout + r.stderr)
        assert "::error::template/scripts/modele illisible" in r.stdout, options


def test_conftest_coupe_le_cache(tmp_path):
    """AM-1 : `tests/conftest.py` coupe le cache des imports des tests, et celui des scripts qu'ils
    lancent en sous-processus. Vérifié aussi dans un interprète neuf, sans `-B` ni la variable : un
    script importé plus tôt par la suite pose lui-même `sys.dont_write_bytecode`, et la variable
    peut venir de l'environnement du lancement."""
    assert sys.dont_write_bytecode is True
    assert os.environ["PYTHONDONTWRITEBYTECODE"] == "1"
    env = {k: v for k, v in os.environ.items() if k != "PYTHONDONTWRITEBYTECODE"}
    # Le cache de `conftest.py` lui-même s'écrit avant que son corps ne s'exécute : hors du dépôt.
    env["PYTHONPYCACHEPREFIX"] = str(tmp_path / "cache")
    code = (
        "import os, sys; sys.path.insert(0, sys.argv[1]); import conftest; "
        "print(sys.dont_write_bytecode, os.environ.get('PYTHONDONTWRITEBYTECODE'))"
    )
    r = subprocess.run(
        [sys.executable, "-c", code, str(RACINE / "tests")],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert r.returncode == 0, r.stderr
    assert r.stdout.split() == ["True", "1"], r.stdout + r.stderr


def test_mecanique_et_fausse_app_dans_la_ci_du_depot_modele():
    """R17 : seul le job mecanique lance les bats ; fausse-app passe l'action d'image d'un rendu."""
    jobs = yaml.safe_load(CI.read_text(encoding="utf-8"))["jobs"]

    def commandes(job):
        return [e["run"] for e in jobs[job]["steps"] if "run" in e]

    (pytest_tests,) = [c for c in commandes("tests") if "pytest" in c]
    assert pytest_tests == "python -m pytest -q --ignore=tests/test_mecanique.py"
    installation = next(c for c in commandes("tests") if "sans_saut=" in c)
    listes = [set(s.split(",")) for s in re.findall(r"sans_saut=(\S+)", installation)]
    # Windows, puis Ubuntu. bash : les étapes de CI lancées par test_ci_serveur.py (R20).
    assert listes == [
        {"sops", "age", "age-keygen", "powershell", "bash"},
        {"sops", "age", "age-keygen", "pwsh", "shellcheck", "bash"},
    ]

    mecanique = jobs["mecanique"]
    assert mecanique["runs-on"] == "ubuntu-latest"
    (bats,) = [e for e in mecanique["steps"] if "test_mecanique" in e.get("run", "")]
    assert bats["run"] == "python -m pytest -q tests/test_mecanique.py"
    assert bats["env"] == {"MODELE_TESTS_SANS_SAUT": "1"}

    fausse_app = jobs["fausse-app"]
    etapes = fausse_app["steps"]
    assert fausse_app["runs-on"] == "ubuntu-latest"
    texte = "\n".join(commandes("fausse-app"))
    for fragment in (
        "copier copy --vcs-ref HEAD --defaults --trust",
        "--data nom=fausse-app",
        "--data cible=serveur",
        # la chaîne à deux dépôts (M-0006, § 6) : la fausse app est un dépôt de code
        "--data nature=code",
        # explicite : la preuve de la sauvegarde ne dépend pas d'un défaut de copier.yml (R20)
        "--data sauvegardes=true",
        ". rendu",
        # les dossiers d'exemple compris
        "cp -R tests/modele/fausse-app/. rendu/",
    ):
        assert fragment in texte, fragment
    # L'instance (le domaine, le bloc de ports) vit dans le dépôt de données, que l'épreuve fabrique.
    for absent in ("nature=donnees", "bloc_ports", "domaine="):
        assert absent not in texte, absent
    (rendre,) = [e for e in etapes if "copier copy" in e.get("run", "")]
    # projet.env déclare les deux commandes de l'instance, que verifier-image.sh lance sur l'exemple
    # et deployer.sh sur les instantanés.
    for ligne in ("VERIFIER_CONFIG=verifier-config", "VERIFIER_CONTENU=verifier-contenu"):
        assert ligne in rendre["run"], ligne
    assert "rendu/deploiement/projet.env" in rendre["run"]
    (construire,) = [e for e in etapes if "uses" in e and "modele-image" in e["uses"]]
    assert construire == {
        "uses": "./rendu/.github/actions/modele-image-construire",
        "with": {"dossier": "rendu"},
    }
    assert etapes.index(rendre) < etapes.index(construire)
    # LE-41 : le magasin containerd du Docker du runner est coupé avant tout usage de Docker, juste
    # après le checkout qui apporte le script : une image construite avant serait dans l'autre
    # magasin.
    (magasin,) = [e for e in etapes if e.get("name") == MAGASIN_RUNNER]
    assert etapes.index(magasin) == 1
    assert etapes[0]["uses"].startswith("actions/checkout@")
    assert etapes.index(magasin) < etapes.index(rendre)
    # L'épreuve du ménage des images (#19), sur le vrai Docker du job, après la construction.
    (epreuve,) = [e for e in etapes if "epreuve-menage" in e.get("run", "")]
    assert epreuve["run"] == "bash tests/modele/epreuve-menage.sh rendu"
    assert etapes.index(construire) < etapes.index(epreuve)
    # L'épreuve des données (#64), la chaîne à deux dépôts, sur l'image construite.
    (donnees,) = [e for e in etapes if "epreuve-donnees.sh" in e.get("run", "")]
    assert donnees["run"] == "bash tests/modele/epreuve-donnees.sh rendu"
    assert etapes.index(construire) < etapes.index(donnees)
    # Le registre et les conteneurs des épreuves sont retirés quoi qu'il arrive, puis la fausse app :
    # ce dernier retrait ferme le job.
    (menage,) = [e for e in etapes if "epreuve-registre" in e.get("run", "")]
    assert menage["if"] == "always()"
    assert "docker rm -f -v epreuve-registre epreuve-conteneur" in menage["run"]
    # le relais du staging (lot 19), que l'épreuve des données lance au point 6
    for nom in (
        "epreuve-donnees-registre",
        "fausse-app-app-1",
        "fausse-app-staging-app-1",
        "fausse-app-staging-marque-1",
    ):
        assert nom in menage["run"], nom
    assert etapes.index(epreuve) < etapes.index(menage)
    assert etapes.index(donnees) < etapes.index(menage)
    assert etapes[-1]["if"] == "always()"
    assert etapes[-1]["run"] == "docker rm -f -v fausse-app"
    assert etapes.index(menage) < len(etapes) - 1


DOCKER_CIBLE_ENV = RACINE / "tests/modele/docker-cible.env"
LANCER_CIBLE = "Lancer le Docker de la cible"
VERIFIER_CIBLE = "Vérifier que le Docker est la cible"
INSTALLER_OUTILS = "Installer les outils de l'épreuve"
EPREUVE_CIBLE = "Épreuve du ménage dans le Docker de la cible"
RETIRER_CIBLE = "Retirer le Docker de la cible"


def lire_docker_cible():
    """Les réglages de `tests/modele/docker-cible.env` : une ligne `CLE=valeur` par réglage, sans
    les commentaires ni les lignes vides."""
    lignes = DOCKER_CIBLE_ENV.read_text(encoding="utf-8").splitlines()
    return dict(
        ligne.split("=", 1) for ligne in lignes if ligne.strip() and not ligne.startswith("#")
    )


def test_menage_cible():
    """LE-41 : l'épreuve du ménage tourne aussi dans le Docker de la cible, que déclare
    `tests/modele/docker-cible.env` : une image `docker:<version>-dind` épinglée par son empreinte
    d'index, lancée privilégiée, le magasin containerd coupé par un `daemon.json` monté. L'épreuve
    y passe par `docker exec`, avec le client du conteneur : LE-28 venait du client. L'étiquette
    égale `DOCKER_CIBLE` : rien ne monte cette image tout seul, ni Dependabot, qui ne voit pas une
    image lancée par `docker run` ; elle suit la cible, pas la dernière version de Docker. Le projet
    est rendu comme dans `fausse-app`, sans la fausse app ni son image, que l'épreuve n'utilise
    pas. La vérification précède l'épreuve, et ni l'une ni l'autre n'a d'échappatoire (LE-62).
    `docker exec` ne transmet pas l'environnement du job : sans `-e GITHUB_ACTIONS=true`,
    l'épreuve n'arrêterait pas sur un magasin containerd, elle avertirait."""
    cible = lire_docker_cible()
    assert set(cible) == {
        "DOCKER_CIBLE",
        "DOCKER_CIBLE_MAGASIN",
        "DOCKER_CIBLE_RELEVE",
        "COMPOSE_CIBLE",
        "COMPOSE_CIBLE_EMPREINTE",
        "COMPOSE_CIBLE_RELEVE",
    }
    assert re.fullmatch(r"\d+\.\d+\.\d+", cible["DOCKER_CIBLE"]), cible
    # Le job n'éprouve que le magasin classique : le `daemon.json` le pose, la vérification l'exige.
    assert cible["DOCKER_CIBLE_MAGASIN"] == "classique"
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", cible["DOCKER_CIBLE_RELEVE"]), cible
    # Le Compose de la cible (lot 19), que le job `fausse-app` installe : la version amont de la
    # construction de sa distribution, l'empreinte du binaire de sa publication, la date du relevé.
    assert cible["COMPOSE_CIBLE"] == "2.26.1"
    assert re.fullmatch(r"[0-9a-f]{64}", cible["COMPOSE_CIBLE_EMPREINTE"]), cible
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", cible["COMPOSE_CIBLE_RELEVE"]), cible

    jobs = yaml.safe_load(CI.read_text(encoding="utf-8"))["jobs"]
    job = jobs["menage-cible"]
    assert job["name"] == "menage-cible"
    assert job["runs-on"] == "ubuntu-latest"
    etapes = job["steps"]

    def etape(nom):
        (trouvee,) = [e for e in etapes if e.get("name") == nom]
        return trouvee

    # Le rendu : la seule commande `copier copy` de `fausse-app`, sans la fausse app ni son image.
    (rendre,) = [e for e in etapes if "copier copy" in e.get("run", "")]
    (rendre_fausse_app,) = [
        e for e in jobs["fausse-app"]["steps"] if "copier copy" in e.get("run", "")
    ]
    assert rendre["run"].strip() == rendre_fausse_app["run"].split(" . rendu\n", 1)[0] + " . rendu"
    for e in etapes:
        assert "cp -R" not in e.get("run", ""), e.get("name")
        assert "modele-image" not in e.get("uses", ""), e.get("uses")

    # Le Docker de la cible : l'image épinglée, à la version de la cible, le magasin containerd
    # coupé par le `daemon.json` écrit puis monté, l'espace de travail sur /w.
    lancer = etape(LANCER_CIBLE)
    (lancement,) = [e for e in etapes if "docker run -d --privileged" in e.get("run", "")]
    assert lancement is lancer
    images = re.findall(r"docker:(\S+)-dind@sha256:([0-9a-f]{64})", lancer["run"])
    assert len(images) == 1, lancer["run"]
    assert images[0][0] == cible["DOCKER_CIBLE"]
    for fragment in (
        '{"features":{"containerd-snapshotter":false}}',
        '> "$RUNNER_TEMP/daemon.json"',
        '-v "$RUNNER_TEMP/daemon.json:/etc/docker/daemon.json:ro"',
        '-v "$GITHUB_WORKSPACE:/w"',
        "--name menage-cible",
        # l'attente du démon, jusqu'à 60 s
        "docker exec menage-cible docker info",
    ):
        assert fragment in lancer["run"], fragment

    assert "tests/modele/docker-cible.env" in etape(VERIFIER_CIBLE)["run"]
    assert etape(INSTALLER_OUTILS)["run"] == (
        "docker exec menage-cible apk add --no-cache bash util-linux coreutils grep sed findutils"
    )
    # `-e GITHUB_ACTIONS=true`, puis l'épreuve de `fausse-app`, sur le même rendu.
    assert etape(EPREUVE_CIBLE)["run"] == (
        "docker exec -e GITHUB_ACTIONS=true -w /w menage-cible "
        "bash tests/modele/epreuve-menage.sh rendu"
    )
    retirer = etape(RETIRER_CIBLE)
    assert retirer["if"] == "always()"
    assert retirer["run"] == "docker rm -f -v menage-cible"

    rangs = [
        etapes.index(e)
        for e in (
            rendre,
            lancer,
            etape(VERIFIER_CIBLE),
            etape(INSTALLER_OUTILS),
            etape(EPREUVE_CIBLE),
            retirer,
        )
    ]
    assert rangs == sorted(rangs), rangs
    sans_echappatoire(job, VERIFIER_CIBLE, EPREUVE_CIBLE)
    # Le retrait et la durée ont `if: always()`, et c'est leur seule condition ; aucune autre étape
    # n'en a.
    for e in etapes:
        if e.get("name") not in (RETIRER_CIBLE, DUREE_JOB):
            for cle in ("if", "continue-on-error"):
                assert cle not in e, (e.get("name"), cle)


# Le double de `docker` de la vérification : il ne répond qu'aux trois questions posées au client du
# conteneur, d'après trois variables, et refuse toute autre commande. La lecture que nomme `ECHEC`
# (`versions`, `pilote` ou `statut`) échoue sans rien rendre, comme un client qui ne joint pas son
# moteur.
FAUX_DOCKER = """docker() {
  local lecture valeur
  case "$*" in
    "exec menage-cible docker version --format {{.Client.Version}} {{.Server.Version}}")
      lecture=versions valeur=$VERSIONS ;;
    "exec menage-cible docker info --format {{.Driver}}") lecture=pilote valeur=$PILOTE ;;
    "exec menage-cible docker info --format {{json .DriverStatus}}")
      lecture=statut valeur=$STATUT ;;
    *) echo "docker inattendu : $*" >&2; return 99 ;;
  esac
  if [ "$lecture" = "${ECHEC:-}" ]; then
    echo "Error response from daemon: $lecture" >&2
    return 1
  fi
  echo "$valeur"
}
"""


def test_verification_de_la_cible_refuse_un_autre_docker(tmp_path):
    """LE-41, LE-55 : avant l'épreuve, la vérification refuse tout autre Docker que la cible. Elle
    lit `DOCKER_CIBLE` dans `tests/modele/docker-cible.env`, puis demande au client du conteneur sa
    version et celle du moteur, le pilote et le `DriverStatus`. Lancée comme le runner lance un
    `run` sans `shell:` sur `ubuntu-latest` (`bash -e {0}`, sans `pipefail`), puis sans `-e`, un
    double de `docker` en tête : un autre moteur, un autre client, un autre pilote, le magasin
    containerd, une autre cible dans le fichier, le fichier absent ou sans `DOCKER_CIBLE`, ou une
    lecture du Docker en échec, chacun refuse et le dit par `::error::`. Une épreuve sur un autre
    Docker que la cible serait un contrôle passé à vide."""
    workflow = yaml.safe_load(CI.read_text(encoding="utf-8"))
    job = workflow["jobs"]["menage-cible"]
    (verification,) = [e for e in job["steps"] if e.get("name") == VERIFIER_CIBLE]
    # `bash -e {0}` n'est la commande du runner que sans `shell:`, ni sur l'étape, ni dans un
    # `defaults` du job ou du workflow : `shell: bash` y ajouterait `pipefail`.
    assert "shell" not in verification
    assert "defaults" not in job
    assert "defaults" not in workflow
    script = tmp_path / "verification.sh"
    script.write_text(FAUX_DOCKER + verification["run"], encoding="utf-8", newline="\n")
    c = lire_docker_cible()["DOCKER_CIBLE"]

    def fichier_de_cible(nom, texte):
        dossier = tmp_path / nom
        (dossier / "tests/modele").mkdir(parents=True)
        (dossier / "tests/modele/docker-cible.env").write_text(
            texte, encoding="utf-8", newline="\n"
        )
        return dossier

    autre_cible = fichier_de_cible(
        "autre-cible",
        "DOCKER_CIBLE=0.0.1\nDOCKER_CIBLE_MAGASIN=classique\nDOCKER_CIBLE_RELEVE=2026-11-07\n",
    )
    sans_cle = fichier_de_cible(
        "sans-cle", "DOCKER_CIBLE_MAGASIN=classique\nDOCKER_CIBLE_RELEVE=2026-11-07\n"
    )
    sans_fichier = tmp_path / "sans-fichier"
    sans_fichier.mkdir()
    reel = '[["Backing Filesystem","extfs"],["Supports d_type","true"],["userxattr","false"]]'
    containerd = '[["driver-type","io.containerd.snapshotter.v1"]]'
    cible = f"{c} {c}"
    # (cas, dossier, « client moteur », pilote, DriverStatus, lecture en échec, fragment du refus,
    # ou None) ; chaque branche de refus a son cas, et son fragment ne se lit que sur elle.
    table = (
        ("la cible", RACINE, cible, "overlay2", "[]", "", None),
        ("la cible, DriverStatus réel", RACINE, cible, "overlay2", reel, "", None),
        ("un autre moteur", RACINE, f"{c} 28.0.4", "overlay2", "[]", "", "le moteur est en 28.0.4"),
        ("un autre client", RACINE, f"28.0.4 {c}", "overlay2", "[]", "", "le client est en 28.0.4"),
        ("un autre pilote", RACINE, cible, "overlayfs", "[]", "", "le pilote est overlayfs"),
        ("le magasin containerd", RACINE, cible, "overlay2", containerd, "", "magasin containerd"),
        ("une autre cible", autre_cible, cible, "overlay2", "[]", "", "la cible en 0.0.1"),
        ("sans le fichier", sans_fichier, cible, "overlay2", "[]", "",
         "docker-cible.env illisible"),
        ("sans DOCKER_CIBLE", sans_cle, cible, "overlay2", "[]", "", "DOCKER_CIBLE absent"),
        ("versions illisibles", RACINE, cible, "overlay2", "[]", "versions", "versions illisibles"),
        ("pilote illisible", RACINE, cible, "overlay2", "[]", "pilote", "pilote illisible"),
        ("DriverStatus illisible", RACINE, cible, "overlay2", "[]", "statut",
         "DriverStatus illisible"),
    )
    env = {k: v for k, v in os.environ.items() if not k.startswith("DOCKER_CIBLE")}
    # Comme le runner, `bash -e`, sans `pipefail`, puis sans `-e` : un refus ne doit rien à `-e`.
    for options in (["-e"], []):
        for nom, dossier, versions, pilote, statut, echec, refus in table:
            cas = (nom, options)
            r = subprocess.run(
                [trouver_bash(), *options, str(script)],
                cwd=dossier,
                env={
                    **env,
                    "VERSIONS": versions,
                    "PILOTE": pilote,
                    "STATUT": statut,
                    "ECHEC": echec,
                },
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=False,
            )
            assert "docker inattendu" not in r.stderr, (cas, r.stderr)
            if refus is None:
                assert r.returncode == 0, (cas, r.stdout + r.stderr)
                assert "::error::" not in r.stdout, (cas, r.stdout)
                # le journal dit les deux versions, que la PR relit sur le runner
                assert f"client {c}, moteur {c}, pilote overlay2" in r.stdout, (cas, r.stdout)
            else:
                assert r.returncode == 1, (cas, r.stdout + r.stderr)
                erreurs = [ligne for ligne in r.stdout.splitlines() if "::error::" in ligne]
                assert any(refus in ligne for ligne in erreurs), (cas, r.stdout)


MAGASIN_RUNNER = "Le Docker du runner en magasin classique"
DAEMON_CLASSIQUE = RACINE / "tests/modele/daemon_classique.py"

# Les doubles de `sudo`, de `docker` et de `sleep` pour l'étape du magasin du runner : `sudo` note
# sa commande sans rien lancer, et échoue sur celle que nomme ECHEC_SUDO ; `docker` répond par
# MOTEUR, PILOTE et STATUT, et échoue sur la lecture que nomme ECHEC (`repond` : le démon ne
# répond jamais).
FAUX_RUNNER = """sudo() {
  echo "$*" >> "$JOURNAL_SUDO"
  case "$*" in
    "python3 -I tests/modele/daemon_classique.py /etc/docker/daemon.json")
      [ "${ECHEC_SUDO:-}" != daemon ] ;;
    "systemctl restart docker") [ "${ECHEC_SUDO:-}" != restart ] ;;
    *) echo "sudo inattendu : $*" >&2; return 99 ;;
  esac
}
sleep() { :; }
docker() {
  local lecture valeur
  case "$*" in
    info) lecture=repond valeur= ;;
    "version --format {{.Server.Version}}") lecture=repond valeur=$MOTEUR ;;
    "info --format {{.Driver}}") lecture=pilote valeur=$PILOTE ;;
    "info --format {{json .DriverStatus}}") lecture=statut valeur=$STATUT ;;
    *) echo "docker inattendu : $*" >&2; return 99 ;;
  esac
  if [ "$lecture" = "${ECHEC:-}" ]; then
    echo "Cannot connect to the Docker daemon" >&2
    return 1
  fi
  echo "$valeur"
}
"""


def test_fausse_app_coupe_le_magasin_containerd_du_runner(tmp_path):
    """LE-41 : depuis le passage d'`ubuntu-latest` à Ubuntu 26.04, le Docker du runner est un 29 en
    magasin containerd, et l'épreuve du ménage s'y arrête. L'étape réécrit le `daemon.json` du
    runner par `tests/modele/daemon_classique.py`, sous `sudo`, redémarre le démon, attend qu'il
    réponde, puis vérifie le pilote `overlay2` et l'absence du magasin containerd. Lancée comme le
    runner (`bash -e {0}`), puis sans `-e`, les doubles en tête : chaque échec refuse et le dit par
    `::error::`, sans rien devoir à `-e`."""
    workflow = yaml.safe_load(CI.read_text(encoding="utf-8"))
    job = workflow["jobs"]["fausse-app"]
    (etape,) = [e for e in job["steps"] if e.get("name") == MAGASIN_RUNNER]
    assert "shell" not in etape
    assert "defaults" not in job
    assert "defaults" not in workflow
    script = tmp_path / "magasin.sh"
    script.write_text(FAUX_RUNNER + etape["run"], encoding="utf-8", newline="\n")
    containerd = '[["driver-type","io.containerd.snapshotter.v1"]]'
    reel = '[["Backing Filesystem","extfs"],["Supports d_type","true"],["userxattr","false"]]'
    # (cas, pilote, DriverStatus, lecture en échec, commande de sudo en échec, fragment du refus,
    # ou None) ; chaque branche de refus a son cas.
    table = (
        ("le magasin classique", "overlay2", reel, "", "", None),
        ("DriverStatus vide", "overlay2", "[]", "", "", None),
        ("containerd encore actif", "overlay2", containerd, "", "", "magasin containerd"),
        ("un autre pilote", "overlayfs", "[]", "", "", "le pilote est overlayfs"),
        ("daemon.json non réécrit", "overlay2", "[]", "", "daemon", "daemon.json non réécrit"),
        ("redémarrage en échec", "overlay2", "[]", "", "restart", "ne redémarre pas"),
        ("le démon ne répond pas", "overlay2", "[]", "repond", "", "ne répond pas"),
        ("pilote illisible", "overlay2", "[]", "pilote", "", "pilote illisible"),
        ("DriverStatus illisible", "overlay2", "[]", "statut", "", "DriverStatus illisible"),
    )
    for options in (["-e"], []):
        for numero, (nom, pilote, statut, echec, echec_sudo, refus) in enumerate(table):
            cas = (nom, options)
            journal = tmp_path / f"sudo-{len(options)}-{numero}.log"
            r = subprocess.run(
                [trouver_bash(), *options, str(script)],
                cwd=RACINE,
                env={
                    **os.environ,
                    "JOURNAL_SUDO": str(journal),
                    "MOTEUR": "29.4.2",
                    "PILOTE": pilote,
                    "STATUT": statut,
                    "ECHEC": echec,
                    "ECHEC_SUDO": echec_sudo,
                },
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=False,
            )
            assert "inattendu" not in r.stderr, (cas, r.stderr)
            if refus is None:
                assert r.returncode == 0, (cas, r.stdout + r.stderr)
                assert "::error::" not in r.stdout, (cas, r.stdout)
                assert "moteur 29.4.2, pilote overlay2" in r.stdout, (cas, r.stdout)
                # le daemon.json réécrit, puis le démon redémarré, dans cet ordre
                assert journal.read_text(encoding="utf-8").splitlines() == [
                    "python3 -I tests/modele/daemon_classique.py /etc/docker/daemon.json",
                    "systemctl restart docker",
                ], cas
            else:
                assert r.returncode == 1, (cas, r.stdout + r.stderr)
                erreurs = [ligne for ligne in r.stdout.splitlines() if "::error::" in ligne]
                assert any(refus in ligne for ligne in erreurs), (cas, r.stdout)


RUNNER_DAEMON = {"exec-opts": ["native.cgroupdriver=cgroupfs"], "cgroup-parent": "/actions_job"}


def lancer_daemon_classique(*arguments):
    """Comme le job le lance, sous `-I` ; `-X utf8` pour Windows, où `-I` écrirait en cp1252."""
    return subprocess.run(
        [sys.executable, "-X", "utf8", "-I", str(DAEMON_CLASSIQUE), *arguments],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )


@pytest.mark.parametrize(
    ("cas", "avant", "apres"),
    [
        ("absent", None, {"features": {"containerd-snapshotter": False}}),
        ("vide", "", {"features": {"containerd-snapshotter": False}}),
        ("blanc", " \n", {"features": {"containerd-snapshotter": False}}),
        (
            "les réglages d'un runner gardés",
            json.dumps(RUNNER_DAEMON),
            {**RUNNER_DAEMON, "features": {"containerd-snapshotter": False}},
        ),
        (
            "les autres features gardées",
            '{"features": {"buildkit": true}}',
            {"features": {"buildkit": True, "containerd-snapshotter": False}},
        ),
        (
            "containerd demandé",
            '{"features": {"containerd-snapshotter": true}}',
            {"features": {"containerd-snapshotter": False}},
        ),
    ],
)
def test_daemon_classique_coupe_containerd_sans_perdre_les_reglages(tmp_path, cas, avant, apres):
    """LE-41 : le script coupe le magasin containerd dans un `daemon.json`, qu'il soit absent, vide,
    ou qu'il porte déjà les réglages du runner ou d'autres `features`, sans rien en perdre."""
    daemon = tmp_path / "docker" / "daemon.json"
    if avant is not None:
        daemon.parent.mkdir()
        daemon.write_text(avant, encoding="utf-8")
    r = lancer_daemon_classique(str(daemon))
    assert r.returncode == 0, (cas, r.stdout + r.stderr)
    assert json.loads(daemon.read_text(encoding="utf-8")) == apres, cas


@pytest.mark.parametrize(
    ("cas", "avant", "fragment"),
    [
        ("JSON illisible", "{", "daemon.json illisible"),
        ("pas un objet", "[]", "n'est pas un objet"),
        ("features pas un objet", '{"features": "oui"}', "« features » n'est pas un objet"),
    ],
)
def test_daemon_classique_refuse_sans_toucher_au_fichier(tmp_path, cas, avant, fragment):
    """Un `daemon.json` que le script ne sait pas lire ne se réécrit pas : le refus le dit, le
    fichier reste tel quel, et l'étape du job échoue avant de redémarrer Docker."""
    daemon = tmp_path / "daemon.json"
    daemon.write_text(avant, encoding="utf-8")
    r = lancer_daemon_classique(str(daemon))
    assert r.returncode == 1, (cas, r.stdout + r.stderr)
    assert fragment in r.stderr, (cas, r.stderr)
    assert daemon.read_text(encoding="utf-8") == avant, cas


def test_daemon_classique_sans_chemin():
    r = lancer_daemon_classique()
    assert r.returncode == 64, r.stdout + r.stderr
    assert "usage" in r.stderr


COMPOSE_CIBLE_ETAPE = "Le Compose de la cible"
INSTALLER_COMPOSE = RACINE / "tests/modele/installer_compose.py"
ADRESSE_COMPOSE = "https://github.com/docker/compose/releases/download/v{}/docker-compose-linux-x86_64"
CLI_PLUGINS = "/usr/local/lib/docker/cli-plugins/docker-compose"

# Les doubles de l'étape du Compose de la cible. `sudo` note sa commande, puis la lance, sous
# SOUS_SUDO ; `python3` n'accepte que l'installeur, sous `sudo`, et échoue quand ECHEC vaut
# `installation` ; `mktemp` échoue quand ECHEC vaut `mktemp`. `docker` ne répond qu'à
# `compose version --short` : VERSION_SANS sans DOCKER_CONFIG, VERSION_VIDE sous un DOCKER_CONFIG
# qui est un dossier vide, et refuse tout autre DOCKER_CONFIG ; la lecture que nomme ECHEC (`sans`
# ou `vide`) échoue sans rien rendre, comme un client sans le greffon.
FAUX_COMPOSE = """sudo() {
  echo "$*" >> "$JOURNAL_SUDO"
  SOUS_SUDO=1 "$@"
}
python3() {
  [ "${SOUS_SUDO:-}" = 1 ] || { echo "python3 inattendu hors de sudo : $*" >&2; return 99; }
  case "$1 $2" in
    "-I tests/modele/installer_compose.py") ;;
    *) echo "python3 inattendu : $*" >&2; return 99 ;;
  esac
  if [ "${ECHEC:-}" = installation ]; then
    echo "installer_compose : empreinte fausse ; rien n'est écrit" >&2
    return 1
  fi
}
mktemp() {
  if [ "${ECHEC:-}" = mktemp ]; then
    echo "mktemp: failed to create directory" >&2
    return 1
  fi
  command mktemp "$@"
}
docker() {
  local lecture valeur
  [ "$*" = "compose version --short" ] || { echo "docker inattendu : $*" >&2; return 99; }
  if [ -z "${DOCKER_CONFIG+posee}" ]; then
    lecture=sans valeur=$VERSION_SANS
  elif [ -d "$DOCKER_CONFIG" ] && [ -z "$(ls -A "$DOCKER_CONFIG")" ]; then
    lecture=vide valeur=$VERSION_VIDE
  else
    echo "docker inattendu : DOCKER_CONFIG=$DOCKER_CONFIG n'est pas un dossier vide" >&2
    return 99
  fi
  if [ "$lecture" = "${ECHEC:-}" ]; then
    echo "docker: 'compose' is not a docker command." >&2
    return 1
  fi
  echo "$valeur"
}
"""


def test_compose_cible(tmp_path):
    """Lot 19 : la cible a Compose 2.26.1, dans une construction de sa distribution, et le runner
    une version plus récente. Comme `menage-cible` pour le moteur (LE-41), le job `fausse-app` fait
    tourner ses épreuves sous la version de la cible, celle du binaire amont : son étape, avant les
    épreuves, lit `COMPOSE_CIBLE` et `COMPOSE_CIBLE_EMPREINTE` dans `tests/modele/docker-cible.env`,
    installe le binaire de la publication par `sudo python3 -I tests/modele/installer_compose.py`
    dans `/usr/local/lib/docker/cli-plugins`, que le client lit avant le dossier du paquet, même
    sous un `DOCKER_CONFIG` posé, comme celui de `charger_env`. Elle vérifie que
    `docker compose version --short` rend la version de la cible sans puis avec un `DOCKER_CONFIG`
    vide, et l'écrit au résumé du job. Lancée comme le runner (`bash -e {0}`), puis sans `-e`, les
    doubles en tête : chaque échec refuse et le dit par `::error::`, sans rien devoir à `-e`."""
    workflow = yaml.safe_load(CI.read_text(encoding="utf-8"))
    job = workflow["jobs"]["fausse-app"]
    etapes = job["steps"]
    (etape,) = [e for e in etapes if e.get("name") == COMPOSE_CIBLE_ETAPE]
    assert "shell" not in etape
    assert "defaults" not in job
    assert "defaults" not in workflow
    sans_echappatoire(job, COMPOSE_CIBLE_ETAPE)
    # Après le magasin du runner, avant la construction et les deux épreuves, qui prennent Compose.
    (magasin,) = [e for e in etapes if e.get("name") == MAGASIN_RUNNER]
    (construire,) = [e for e in etapes if "modele-image" in e.get("uses", "")]
    epreuves = [e for e in etapes if "tests/modele/epreuve-" in e.get("run", "")]
    assert len(epreuves) == 2
    assert etapes.index(magasin) < etapes.index(etape) < etapes.index(construire)
    assert all(etapes.index(etape) < etapes.index(e) for e in epreuves)

    script = tmp_path / "compose.sh"
    script.write_text(FAUX_COMPOSE + etape["run"], encoding="utf-8", newline="\n")
    cible = lire_docker_cible()
    c, empreinte = cible["COMPOSE_CIBLE"], cible["COMPOSE_CIBLE_EMPREINTE"]

    def fichier_de_cible(nom, texte):
        dossier = tmp_path / nom
        (dossier / "tests/modele").mkdir(parents=True)
        (dossier / "tests/modele/docker-cible.env").write_text(
            texte, encoding="utf-8", newline="\n"
        )
        return dossier

    sans_version = fichier_de_cible(
        "sans-version", f"COMPOSE_CIBLE_EMPREINTE={empreinte}\nCOMPOSE_CIBLE_RELEVE=2026-11-18\n"
    )
    sans_empreinte = fichier_de_cible(
        "sans-empreinte", f"COMPOSE_CIBLE={c}\nCOMPOSE_CIBLE_RELEVE=2026-11-18\n"
    )
    sans_fichier = tmp_path / "sans-fichier"
    sans_fichier.mkdir()
    autre = "2.40.3"
    # (cas, dossier, version sans DOCKER_CONFIG, version sous un DOCKER_CONFIG vide, lecture en
    # échec, fragment du refus, ou None) ; chaque branche de refus a son cas.
    table = (
        ("la cible", RACINE, c, c, "", None),
        ("installation en échec", RACINE, c, c, "installation", f"Compose {c} non installé"),
        ("une autre version", RACINE, autre, c, "", f"docker compose est en {autre}, la cible"),
        (
            "une autre version sous un DOCKER_CONFIG vide",
            RACINE,
            c,
            autre,
            "",
            f"sous un DOCKER_CONFIG vide, docker compose est en {autre}",
        ),
        ("version illisible", RACINE, c, c, "sans", "version de docker compose illisible"),
        (
            "version illisible sous un DOCKER_CONFIG vide",
            RACINE,
            c,
            c,
            "vide",
            "illisible sous un DOCKER_CONFIG vide",
        ),
        ("mktemp en échec", RACINE, c, c, "mktemp", "DOCKER_CONFIG vide impossible"),
        ("sans le fichier", sans_fichier, c, c, "", "docker-cible.env illisible"),
        ("sans COMPOSE_CIBLE", sans_version, c, c, "", "COMPOSE_CIBLE absent"),
        ("sans l'empreinte", sans_empreinte, c, c, "", "COMPOSE_CIBLE_EMPREINTE absent"),
    )
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(("COMPOSE_CIBLE", "DOCKER_CIBLE"))
        and k not in ("DOCKER_CONFIG", "GITHUB_STEP_SUMMARY")
    }
    commande = (
        f"python3 -I tests/modele/installer_compose.py --source {ADRESSE_COMPOSE.format(c)} "
        f"--empreinte {empreinte} --destination {CLI_PLUGINS}"
    )
    for options in (["-e"], []):
        for numero, (nom, dossier, sans, vide, echec, refus) in enumerate(table):
            cas = (nom, options)
            journal = tmp_path / f"sudo-{len(options)}-{numero}.log"
            resume = tmp_path / f"resume-{len(options)}-{numero}.md"
            r = subprocess.run(
                [trouver_bash(), *options, str(script)],
                cwd=dossier,
                env={
                    **env,
                    "JOURNAL_SUDO": str(journal),
                    "GITHUB_STEP_SUMMARY": str(resume),
                    "VERSION_SANS": sans,
                    "VERSION_VIDE": vide,
                    "ECHEC": echec,
                },
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=False,
            )
            assert "inattendu" not in r.stderr, (cas, r.stderr)
            if refus is None:
                assert r.returncode == 0, (cas, r.stdout + r.stderr)
                assert "::error::" not in r.stdout, (cas, r.stdout)
                # l'installeur, sous sudo, vers le dossier des greffons, avec l'empreinte du fichier
                assert journal.read_text(encoding="utf-8").splitlines() == [commande], cas
                # la version au résumé du job, que la PR relit
                assert f"Compose {c}, la cible {c}" in resume.read_text(encoding="utf-8"), cas
            else:
                assert r.returncode == 1, (cas, r.stdout + r.stderr)
                erreurs = [ligne for ligne in r.stdout.splitlines() if "::error::" in ligne]
                assert any(refus in ligne for ligne in erreurs), (cas, r.stdout)
                assert not resume.exists(), cas


def lancer_installer_compose(*arguments):
    """Comme le job le lance, sous `-I` ; `-X utf8` pour Windows, où `-I` écrirait en cp1252.
    Sous POSIX, un umask de 077 : le script pose lui-même le 755 du binaire et des dossiers."""
    return subprocess.run(
        [sys.executable, "-X", "utf8", "-I", str(INSTALLER_COMPOSE), *arguments],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
        **({"umask": 0o077} if os.name == "posix" else {}),
    )


def test_installer_compose(tmp_path):
    """Le binaire de la source s'écrit à la destination, en 755, par un fichier temporaire renommé,
    dans un dossier créé au besoin, en 755 : `/usr/local/lib/docker/cli-plugins` peut manquer sur
    le runner. Une empreinte fausse rend 1 et n'écrit rien, pas même le dossier ; une source
    absente aussi."""
    binaire = b"\x7fELF un faux docker-compose\n" * 4096
    source = tmp_path / "docker-compose-linux-x86_64"
    source.write_bytes(binaire)
    empreinte = hashlib.sha256(binaire).hexdigest()
    racine = tmp_path / "usr"
    destination = racine / "local/lib/docker/cli-plugins/docker-compose"

    def installer(depuis, attendue):
        return lancer_installer_compose(
            "--source", str(depuis), "--empreinte", attendue, "--destination", str(destination)
        )

    fausse = hashlib.sha256(b"un autre binaire").hexdigest()
    r = installer(source, fausse)
    assert r.returncode == 1, r.stdout + r.stderr
    assert f"{empreinte}, attendue {fausse}" in r.stderr, r.stderr
    assert "rien n'est écrit" in r.stderr, r.stderr
    assert not racine.exists()

    r = installer(tmp_path / "absente", empreinte)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "source illisible" in r.stderr, r.stderr
    assert not racine.exists()

    r = installer(source, empreinte)
    assert r.returncode == 0, r.stdout + r.stderr
    assert destination.read_bytes() == binaire
    # le fichier temporaire, renommé, ne reste pas
    assert [p.name for p in destination.parent.iterdir()] == ["docker-compose"]
    if os.name == "posix":
        assert stat.S_IMODE(destination.stat().st_mode) == 0o755
        dossier = destination.parent
        while dossier != tmp_path:
            assert stat.S_IMODE(dossier.stat().st_mode) == 0o755, dossier
            dossier = dossier.parent

    # un binaire déjà là est remplacé
    destination.write_bytes(b"un ancien docker-compose")
    r = installer(source, empreinte)
    assert r.returncode == 0, r.stdout + r.stderr
    assert destination.read_bytes() == binaire
    assert [p.name for p in destination.parent.iterdir()] == ["docker-compose"]


def test_installer_compose_par_http(tmp_path):
    """Le job donne une adresse : le script la lit par `urllib`. Ici, une publication servie sur la
    boucle locale ; une adresse absente (404) rend 1 et n'écrit rien."""
    binaire = b"\x7fELF un faux docker-compose servi\n" * 2048
    publication = tmp_path / "publication"
    publication.mkdir()
    (publication / "docker-compose-linux-x86_64").write_bytes(binaire)
    empreinte = hashlib.sha256(binaire).hexdigest()
    destination = tmp_path / "cli-plugins/docker-compose"

    class Silencieux(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *args):
            pass

    gestionnaire = functools.partial(Silencieux, directory=str(publication))
    serveur = http.server.ThreadingHTTPServer(("127.0.0.1", 0), gestionnaire)
    fil = threading.Thread(target=serveur.serve_forever, daemon=True)
    fil.start()
    try:
        base = f"http://127.0.0.1:{serveur.server_port}"
        r = lancer_installer_compose(
            "--source", f"{base}/absent", "--empreinte", empreinte,
            "--destination", str(destination),
        )
        assert r.returncode == 1, r.stdout + r.stderr
        assert "source illisible" in r.stderr, r.stderr
        assert not destination.parent.exists()
        r = lancer_installer_compose(
            "--source", f"{base}/docker-compose-linux-x86_64", "--empreinte", empreinte,
            "--destination", str(destination),
        )
        assert r.returncode == 0, r.stdout + r.stderr
        assert destination.read_bytes() == binaire
    finally:
        serveur.shutdown()
        serveur.server_close()
        fil.join(timeout=10)


@pytest.mark.parametrize(
    "arguments",
    [
        [],
        ["--source", "binaire", "--empreinte", "0" * 64],
        ["--source", "binaire", "--empreinte", "A" * 64, "--destination", "x"],
        ["--source", "binaire", "--empreinte", "0" * 63, "--destination", "x"],
        ["--source", "binaire", "--empreinte", "0" * 64, "--destination", "x", "en-trop"],
    ],
)
def test_installer_compose_usage(arguments):
    """Un argument manquant, en trop, ou une empreinte qui n'a pas 64 caractères hexadécimaux en
    minuscules : 64, et rien n'est lu ni écrit."""
    r = lancer_installer_compose(*arguments)
    assert r.returncode == 64, r.stdout + r.stderr
    assert "usage" in r.stderr


EPREUVE_DONNEES = RACINE / "tests/modele/epreuve-donnees.sh"


def test_l_epreuve_des_donnees_epingle_sops():
    """sops vient de sa publication, à une version épinglée, et son empreinte est vérifiée avant
    usage ; age vient d'apt. Aucune clé ni aucun secret n'est écrit dans l'épreuve : ils naissent
    au moment où elle tourne."""
    texte = EPREUVE_DONNEES.read_text(encoding="utf-8")
    assert re.search(r"^SOPS_VERSION=\d+\.\d+\.\d+$", texte, re.MULTILINE)
    assert re.search(r"^SOPS_EMPREINTE=[0-9a-f]{64}$", texte, re.MULTILINE)
    # Dans cet ordre : le téléchargement, le contrôle de l'empreinte, puis seulement le bit
    # d'exécution et l'entrée dans le PATH, avant le premier appel de sops.
    telechargement = texte.index("https://github.com/getsops/sops/releases/download/")
    controle = texte.index("sha256sum -c")
    executable = texte.index('chmod +x "$OUTILS/sops"')
    chemin = texte.index('export PATH="$OUTILS:$PATH"')
    premier_appel = min(m.start() for m in re.finditer(r"\bsops (?:encrypt|--version)\b", texte))
    assert telechargement < controle < executable < premier_appel
    assert controle < chemin < premier_appel
    assert "apt-get install -y -qq age" in texte
    assert "age-keygen -o" in texte
    assert not re.search(r"age1[0-9a-z]{58}", texte)
    assert "AGE-SECRET-KEY" not in texte


def test_l_epreuve_des_donnees_part_d_un_dossier_vide():
    """Sur le serveur, le dossier de données de l'hôte est vide au premier déploiement, et cache le
    /donnees de l'image. L'épreuve ne le sème donc pas : elle constate qu'il est vide avant le
    premier déploiement de chaque environnement, et que l'app y a semé MARQUE après."""
    texte = EPREUVE_DONNEES.read_text(encoding="utf-8")
    assert '/MARQUE"' not in texte.split('echo "== 1.', 1)[0]
    assert not re.search(r"printf '[^']*' >\"\$TRAVAIL/donnees/", texte)
    for env in ("prod", "staging"):
        assert (
            f'verifier "le dossier de données de {env} est vide avant le premier déploiement"'
            in texte
        )
        assert f'verifier "MARQUE semée par l\'app dans le dossier de données de {env}"' in texte
    # le constat suit le déploiement de chaque environnement
    for point, env in (("1", "prod"), ("6", "staging")):
        bloc = texte.split(f'echo "== {point}.', 1)[1].split("fin_du_point", 1)[0]
        avant = bloc.index(f'vide avant le premier déploiement" vide "$DONNEES_{env.upper()}"')
        deploiement = bloc.index(f"deployer {point} {env} ")
        apres = bloc.index(f"MARQUE semée par l'app dans le dossier de données de {env}")
        assert avant < deploiement < apres, env


def test_sops_a_le_meme_epinglage_dans_l_epreuve_et_dans_le_job_tests():
    """L'épinglage de sops est écrit deux fois : l'épreuve des données et le job tests de la CI. Les
    deux disent la même version et la même empreinte du binaire linux amd64."""
    texte = EPREUVE_DONNEES.read_text(encoding="utf-8")
    version = re.search(r"^SOPS_VERSION=(\S+)$", texte, re.MULTILINE).group(1)
    empreinte = re.search(r"^SOPS_EMPREINTE=(\S+)$", texte, re.MULTILINE).group(1)
    jobs = yaml.safe_load(CI.read_text(encoding="utf-8"))["jobs"]
    (installer,) = [e for e in jobs["tests"]["steps"] if e.get("name") == "Installer sops et age"]
    base = re.search(
        r"^SOPS_BASE=https://github\.com/getsops/sops/releases/download/v(\S+)$",
        installer["run"],
        re.MULTILINE,
    )
    assert base and base.group(1) == version
    assert f'"$SOPS_BASE/sops-v{version}.linux.amd64"' in installer["run"]
    assert re.findall(r"^\s*([0-9a-f]{64})  sops$", installer["run"], re.MULTILINE) == [empreinte]


def test_claude_md_du_depot_modele():
    entree = (RACINE / "CLAUDE.md").read_text(encoding="utf-8").splitlines()
    assert entree == ["@template/docs/modele/essentiel.md", "@AGENTS.md"]
    texte = (RACINE / "AGENTS.md").read_text(encoding="utf-8")
    # L'invariant 4 étend la règle de Jinja à l'essentiel ; « Ce qui fait foi » le dit à côté de
    # la méthode.
    (quatre,) = re.findall(r"^4\. (.*?)(?=^\d+\. |\Z)", texte, re.MULTILINE | re.DOTALL)
    assert "essentiel.md" in " ".join(quatre.split())
    foi = texte.split("\n## Ce qui fait foi\n", 1)[1].split("\n## ", 1)[0]
    assert "template/docs/modele/essentiel.md" in foi
    assert "template/docs/modele/methode.md" in foi


def _commandes_de_claude_md():
    """La section « Commandes » du `CLAUDE.md` du dépôt, aplatie."""
    texte = (RACINE / "AGENTS.md").read_text(encoding="utf-8")
    return " ".join(texte.split("\n## Commandes\n", 1)[1].split("\n## ", 1)[0].split())


def test_claude_md_dit_la_commande_des_plans():
    """Les plans du modèle vivent hors du dépôt, où l'étape « Les plans » de la CI ne les voit
    pas : « Commandes » donne la commande qui les vérifie, avec le clone voisin de `serveur`, dans
    un bloc `sh`, sur une seule ligne, qui se copie telle quelle (revue finale du lot 17), puis les
    deux conventions que la spec du lot 17 fixe aux plans du modèle."""
    commandes = _commandes_de_claude_md()
    # un chemin relatif, sans barre oblique inverse, que Git Bash ne coupe pas, lancé depuis le
    # clone principal, voisin de celui de `serveur` (revue finale du lot 15)
    section = (RACINE / "AGENTS.md").read_text(encoding="utf-8").split("\n## Commandes\n", 1)[1]
    bloc = _bloc_sh(section, "- `python -B template/scripts/modele/plan.py` :")
    commande = (
        "python -B template/scripts/modele/plan.py --racine . --depot serveur=../serveur --neuf "
        '--cloture cadrage --cloture "À relire" --cloture pistes --cloture relevé <plan>'
    )
    assert [ligne for ligne in bloc if ligne.strip()] == [commande], bloc
    # plus de code en ligne coupé sur deux lignes, qui donnerait deux commandes copié tel quel
    assert "`python -B template/scripts/modele/plan.py --racine" not in commandes
    # les deux conventions des plans du modèle (spec du lot 17, § 2.4 et § 3.3)
    assert (
        "Dans ce dépôt, une ligne d'« Effets cherchés » dont le lieu est un projet cite le relevé "
        "(`poste/releve.py`) dans son troisième morceau."
    ) in commandes
    assert (
        "La clôture d'un plan du modèle ne supprime aucun plan, et le dit (« le plan, hors du "
        "dépôt, n'est pas supprimé : son en-tête est mis à jour ») : le geste « le plan supprimé » "
        "y trouve le mot qu'il cherche."
    ) in commandes
    # lot 17 : un `--depot` par dépôt cité, et un plan accepté se revérifie sans `--neuf`
    assert "une option `--depot <dépôt>=../<dépôt>` par dépôt que le plan cite" in commandes
    assert "un plan accepté se revérifie sans `--neuf`" in commandes
    assert "ses trois sections" not in commandes
    assert "La session lance cette commande depuis le clone principal" in commandes
    assert "serveur=C:" not in commandes
    assert "`Documents\\00-boite-de-reception\\`" in commandes
    assert "avant de soumettre un plan à Edouard et après chaque correction" in commandes


def test_claude_md_dit_la_commande_du_releve():
    """Le relevé des projets lit des dépôts privés : il tourne sur le poste, par la session.
    « Commandes » donne sa commande, ses deux rôles, ses trois moments, ce qu'une PR en cite, et
    ce qu'il ne compte pas comme à lire."""
    commandes = _commandes_de_claude_md()
    # un chemin relatif à la racine du clone, que Git Bash ne coupe pas
    assert "`python -B poste/releve.py [--depuis <étiquette>] [--prs N]`" in commandes
    assert "depuis la racine du clone, sous Git Bash, `gh` connecté" in commandes
    for texte in (
        # ses deux rôles
        "l'inventaire, avant une spec ou un plan",
        "la mesure de l'effet de ce que la tête change",
        # ses trois moments
        "avant de soumettre une spec ou un plan, pour en écrire les « Effets cherchés »",
        "à la revue finale, dont il est une lentille",
        "à la clôture, dont la PR cite sa sortie",
        # ce qu'une PR en cite
        (
            "Une PR n'en cite que des comptes et des noms de dépôts publics, après la porte de "
            "confidentialité : ni les noms des plans ni les numéros de PR des dépôts privés"
        ),
        # ce qui n'est pas à lire
        (
            "Les plans en cours qui « refuseraient s'ils étaient neufs » sont une information : "
            "ils ne rendent pas le code 1"
        ),
        "seuls les chemins exclus des formateurs sont comparés",
        # aucun projet relevé est une information, et rend 0 (spec du lot 17, § 5.4) ; `gh` jamais
        # connecté sort par 4, et rend 64 (revue finale du lot 17, puis la relecture de ses
        # corrections)
        "le dossier temporaire non retiré), 0 sinon",
        (
            "ils ne rendent pas le code 1, comme les contrôles propres d'une règle, et comme la "
            "ligne « aucun projet né du modèle relevé », d'un relevé qui n'en trouve aucun, par "
            "exemple sous un `--compte` qui n'est pas celui de `gh` : il rend alors 0."
        ),
        "`gh` absent ou sans accès (un 401, ou `gh` qui sort par 4, jamais connecté)",
        # `--depuis` ouvre l'intervalle, sans comparer ce que le modèle n'a pas changé depuis
        # (revue finale du lot 17)
        (
            "`--depuis <ancienne étiquette>` ouvre cet intervalle pour tous les projets, chacun "
            "comparé au modèle à sa version : il compare les fichiers gérés que le modèle a "
            "changés depuis cette étiquette, et un fichier géré que le modèle n'a pas changé "
            "depuis elle n'est pas comparé, quelle que soit l'étiquette. Ce n'est donc pas un "
            "inventaire complet des fichiers gérés."
        ),
        "un projet à la version de la tête n'en montre aucun",
    ):
        assert texte in commandes, texte
    assert "L'inventaire complet des fichiers gérés demande" not in commandes
    # aucun projet relevé ne compte plus parmi ce qui n'est pas relevé
    assert "aucun projet relevé, comme sous" not in commandes
    assert (RACINE / "poste/releve.py").is_file()


def test_claude_md_dit_la_commande_de_la_consommation():
    """La consommation des sessions de Claude Code se mesure sur le poste, par la session :
    « Commandes » donne la commande, ce qu'elle lit et n'affiche jamais, ses codes, son cache, et
    dit que ses rapports ne vont pas dans ce dépôt public (lot 21). Seule la puce de l'outil est
    lue, jusqu'à la puce suivante."""
    commandes = _commandes_de_claude_md()
    debut = "- `python -B poste/consommation.py [--jours N]` :"
    assert debut in commandes
    puce = commandes.split(debut, 1)[1].split(" - `", 1)[0]
    for texte in (
        "en lecture seule",
        "sous Git Bash",
        "sans appeler aucun modèle",
        "n'affiche jamais le contenu d'un message",
        "Il rend 0 sans alerte, 1 avec, 64 pour une erreur d'usage",
        "hors de tout dépôt",
        "une approximation",
        "ni ses chiffres ni les noms de ses sessions",
    ):
        assert texte in puce, texte
    assert (RACINE / "poste/consommation.py").is_file()


def test_readme_dit_la_commande_de_la_consommation():
    """Le README montre la commande de la consommation dans un bloc `sh`, et renvoie à « Commandes »
    pour ses options (lot 21). Seule sa sous-section est lue, jusqu'au titre suivant."""
    readme = (RACINE / "README.md").read_text(encoding="utf-8")
    titre = "### Mesurer la consommation des sessions\n"
    assert readme.count(titre) == 1
    section = readme.split(titre, 1)[1].split("\n#", 1)[0]
    bloc = section.split("```sh\n", 1)[1].split("```", 1)[0]
    assert "python -B poste/consommation.py" in bloc
    assert "(AGENTS.md#commandes)" in section


def _bloc_sh(texte, apres):
    """Le premier bloc `sh` qui suit `apres`, ses lignes sans le retrait de la puce qui le
    porte."""
    brut = texte.split(apres, 1)[1].split("```sh\n", 1)[1].split("```", 1)[0]
    return [ligne.removeprefix("  ") for ligne in brut.split("\n")]


def test_claude_md_dit_la_commande_du_texte_de_la_pr():
    """Ce dépôt n'a pas de `scripts/` à sa racine : « Commandes » donne la variante, pour lui, du
    bloc de `methode.md` qui éprouve en local le texte d'une PR, avec
    `template/scripts/modele/texte_pr.py`, et dit d'où la lancer (revue finale du lot 16). Le
    bloc égale celui de la méthode, au chemin près : il ne dérive pas sans bruit."""
    commandes = _commandes_de_claude_md()
    assert (
        '`python -B template/scripts/modele/texte_pr.py --fermetures "$fermetures"` : le contrôle '
        "du texte d'une PR avant de l'ouvrir"
    ) in commandes
    assert (
        "le bloc de la méthode s'y lance avec ce chemin, depuis la racine du clone ou du worktree, "
        "sous Git Bash"
    ) in commandes
    # aucun chemin de `texte_pr.py` sans `template/`, que la racine de ce dépôt n'a pas
    assert re.search(r"(?<!template/)scripts/modele/texte_pr\.py", commandes) is None
    section = (RACINE / "AGENTS.md").read_text(encoding="utf-8").split("\n## Commandes\n", 1)[1]
    variante = _bloc_sh(section, "`python -B template/scripts/modele/texte_pr.py")
    methode = _bloc_sh(
        (RACINE / "template/docs/modele/methode.md").read_text(encoding="utf-8"),
        "**Éprouver le texte avant d'ouvrir la PR.**",
    )
    assert variante[0] == "corps='<fichier du corps>'", variante[0]
    assert variante == [
        ligne.replace("python -B scripts/", "python -B template/scripts/") for ligne in methode
    ]


def test_claude_md_dit_la_relance_et_les_avertissements_de_duree():
    """LE-40 : « Commandes » dit comment relancer le seul job coupé à son délai, et que la revue
    finale de chaque lot relève les avertissements de durée : personne d'autre ne lit un
    avertissement sur une exécution verte. `--failed` relancerait tous les jobs en échec de
    l'exécution, une vraie faute comprise : la relance nomme le job, par le `databaseId` que
    demande `gh run rerun --help`, sauf quand tous les jobs en échec le sont par la panne d'un
    service tiers, l'exception que la revue finale du lot 15 a fait écrire. Elle a fait écrire
    aussi la lecture de chaque tentative : sans `--attempt`, `gh run view` ne montre que les
    annotations de la dernière."""
    commandes = _commandes_de_claude_md()
    for fragment in (
        "`gh run rerun <id> --job <databaseId>`",
        "relancer le seul job de la CI coupé à son délai",
        "le `databaseId` lu par `gh run view <id> --json jobs`",
        "le numéro de l'URL du job ne convient pas",
        "que l'étape coupée est « cancelled », et non en échec",
        "Jamais pour `texte-pr`",
        "la revue finale de chaque lot relève les avertissements de durée des exécutions du lot",
        "annotations",
        # la panne d'un service tiers : l'échec lu, sa cause hors du dépôt, le service revenu
        (
            "Une exception à « un échec ne se relance pas », la panne d'un service tiers : l'échec "
            "est lu dans le journal, sa cause est hors du dépôt (un 504 ou un 503 de GitHub "
            "Releases, au lot 15), et le service répond de nouveau (la même adresse rend 200 "
            "depuis le poste) ; on relance alors le seul job par `--job`, ou `--failed` quand tous "
            "les jobs en échec de l'exécution ont cette cause. Jamais pour `texte-pr`"
        ),
        # chaque tentative, et non la seule dernière
        "`gh run view <id> --attempt <n>`",
        (
            "dans les annotations de chaque tentative, n allant de 1 au champ `attempt` de "
            "l'exécution (`gh run view <id> --json attempt`). Sans `--attempt`, `gh run view` ne "
            "montre que celles de la dernière tentative"
        ),
    ):
        assert fragment in commandes, fragment
    # `--failed` n'est admis que dans l'exception de la panne
    assert commandes.count("--failed") == 1
    assert "`gh run view <id>` :" not in commandes


def test_claude_md_dit_la_duree_mesuree_des_tests():
    """LE-40 : la durée de la suite, dans « Commandes », est celle que la CI a mesurée (sur la
    PR #118, 7 min 48 s puis 6 min 4 s sous Ubuntu, 32 min 39 s puis 20 min 2 s sous Windows),
    et non « environ 5 minutes », qui ne l'avait jamais été."""
    commandes = _commandes_de_claude_md()
    assert "environ 6 à 8 minutes sous Ubuntu et 20 à 33 sous Windows" in commandes
    assert "environ 5 minutes" not in (RACINE / "CLAUDE.md").read_text(encoding="utf-8")


def test_hooks_du_depot_modele():
    hooks = sorted((RACINE / ".githooks").iterdir())
    assert {h.name for h in hooks} == {"pre-commit", "commit-msg", "pre-push"}
    for hook in hooks:
        assert "template/scripts/modele/" in hook.read_text(encoding="utf-8"), hook.name
    pre_commit = (RACINE / ".githooks/pre-commit").read_text(encoding="utf-8")
    assert "template/scripts/modele/masques.py" in pre_commit
    assert pre_commit.index("masques.py") < pre_commit.index("confidentialite.py")
    assert "--branche main" in (RACINE / ".githooks/pre-push").read_text(encoding="utf-8")


def test_depot_modele_passe_sa_porte(env_isole):
    """Le dépôt modèle est un dépôt de code : son arbre entier passe sa propre porte, règle des
    chemins de l'instance et clé publique `age` comprises, sans exception (M-0006, § 3)."""
    suivis = subprocess.run(
        ["git", "-c", "core.quotepath=false", "ls-files", "-z"],
        cwd=RACINE,
        capture_output=True,
        check=True,
    ).stdout.decode("utf-8")
    chemins = [c for c in suivis.split("\0") if c]
    assert "template/scripts/modele/confidentialite.py" in chemins
    r = subprocess.run(
        [sys.executable, str(RACINE / "template/scripts/modele/confidentialite.py")]
        + ["--fichiers", *chemins],
        cwd=RACINE,
        env=env_isole(),
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert r.returncode == 0, r.stderr


def test_documentation_du_depot_modele(env_isole):
    """La licence et la carte passent sur ce dépôt, lancées comme en CI, depuis la racine : son
    README lie `CLAUDE.md` et `CHANGELOG.md`, les seuls autres `.md` de sa racine, et son `LICENSE`
    est là. Un `CLAUDE.local.md` posé dans un clone du modèle (par `/memory`) n'y est pas compté :
    le `.gitignore` de ce dépôt l'exclut, comme celui des projets, sans l'ignore global du poste."""
    ignores = (RACINE / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert "CLAUDE.local.md" in ignores
    git = subprocess.run(
        ["git", "check-ignore", "-q", "CLAUDE.local.md"], cwd=RACINE, env=env_isole(), check=False
    )
    assert git.returncode == 0, "git n'ignore pas CLAUDE.local.md à la racine du modèle"
    r = subprocess.run(
        [sys.executable, str(RACINE / "template/scripts/modele/documentation.py")],
        cwd=RACINE,
        env=env_isole(),
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert r.returncode == 0, r.stdout + r.stderr
    assert r.stdout.splitlines() == [
        "documentation : licence : LICENSE présent (nature code)",
        "documentation : carte : 3 fichiers .md à la racine, tous liés",
    ]


VERSIONS_DU_MODELE = [
    (0, 1, 0), (0, 1, 1), (0, 2, 0), (0, 2, 1), (0, 2, 2), (0, 2, 3), (0, 3, 0), (0, 4, 0),
    (0, 5, 0), (0, 6, 0), (0, 7, 0), (0, 7, 1), (0, 7, 2), (0, 8, 0), (0, 8, 1), (0, 9, 0),
    (0, 10, 0), (0, 11, 0), (0, 11, 1), (0, 12, 0), (0, 13, 0), (0, 14, 0),
]  # fmt: skip


def test_changelog_forme():
    """Le journal des versions : son titre, une entrée `## [X.Y.Z] — AAAA-MM-JJ` par version, de la
    plus récente à la plus ancienne, sans doublon, chacune avec sa définition vers sa publication
    et chaque définition avec son entrée (le texte brut : les paragraphes citent des `<!--`, que
    `visible` prendrait pour un commentaire jamais fermé) ; les 22 versions de `0.1.0` à `0.14.0` y
    sont (la clôture d'un lot en ajoute une) ; le fichier est en LF, comme le veut
    `.gitattributes`."""
    brut = (RACINE / "CHANGELOG.md").read_bytes()
    assert b"\r" not in brut
    texte = brut.decode("utf-8")
    assert texte.splitlines()[0] == "# Journal des versions"
    titres = re.findall(r"^## .*$", texte, flags=re.MULTILINE)
    entrees = []
    for titre in titres:
        m = re.fullmatch(r"## \[(\d+)\.(\d+)\.(\d+)\] — (\d{4}-\d{2}-\d{2})", titre)
        assert m, titre
        entrees.append(tuple(int(n) for n in m.groups()[:3]))
    assert entrees == sorted(set(entrees), reverse=True), entrees
    definitions = re.findall(r"^\[(\d+\.\d+\.\d+)\]: (\S+)$", texte, flags=re.MULTILINE)
    assert [tuple(int(n) for n in v.split(".")) for v, _ in definitions] == entrees
    for version, url in definitions:
        base = "https://github.com/EdouardZemb/modele-projet/releases/tag"
        assert url == f"{base}/v{version}", (version, url)
    assert set(VERSIONS_DU_MODELE) <= set(entrees), set(VERSIONS_DU_MODELE) - set(entrees)


def test_changelog_lie():
    """`CHANGELOG.md` est un `.md` de la racine : la carte exige qu'un lien le mène, et le README
    comme « Ce qui fait foi » de `CLAUDE.md` le lient (§ 5.7 de la spec du lot 20)."""
    readme = documentation.liens((RACINE / "README.md").read_text(encoding="utf-8"))
    assert "CHANGELOG.md" in {documentation.cible_locale(lien, RACINE) for lien in readme}, readme
    claude = (RACINE / "AGENTS.md").read_text(encoding="utf-8")
    fait_foi = claude.split("\n## Ce qui fait foi\n", 1)[1].split("\n## ", 1)[0]
    cibles = {documentation.cible_locale(lien, RACINE) for lien in documentation.liens(fait_foi)}
    assert "CHANGELOG.md" in cibles, cibles


def test_memoire_du_depot_modele(env_isole):
    """La mémoire du modèle tient dans le budget, lancée comme en CI, depuis la racine : une seule
    ligne, celle du total, et le code 0. L'essentiel en fait partie ; la méthode complète, non."""
    env = {cle: v for cle, v in env_isole().items() if cle != "GITHUB_ACTIONS"}
    r = subprocess.run(
        [sys.executable, "-B", str(RACINE / "template/scripts/modele/documentation.py"), "--memoire"],
        cwd=RACINE,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert r.returncode == 0, r.stdout + r.stderr
    total, codex = r.stdout.splitlines()
    assert "mémoire Codex" in codex and "AGENTS.md " in codex
    assert total.startswith("documentation : mémoire : "), total
    assert ", budget 22000 : CLAUDE.md " in total, total
    assert "template/docs/modele/essentiel.md" in total, total
    assert "template/docs/modele/methode.md" not in total, total


def test_avertissements_du_depot_modele():
    """Le démarrage d'une session du modèle ne montre aucun avertissement de la documentation :
    son « État » tient en 40 lignes non vides et le README ne copie rien qui se périme."""
    assert documentation.avertissements(RACINE) == []


def test_licence_du_depot_modele(rendre):
    """Le `LICENSE` de ce dépôt est celui d'un rendu par défaut, à l'octet près. Par empreinte,
    pour qu'un échec n'imprime pas les deux textes."""
    depot = hashlib.sha256((RACINE / "LICENSE").read_bytes()).hexdigest()
    rendu = hashlib.sha256((rendre() / "LICENSE").read_bytes()).hexdigest()
    assert depot == rendu


COMMENTAIRE_HTML = re.compile(r"<!--.*?-->|<pre\b.*?</pre>", re.DOTALL | re.IGNORECASE)


def visible(texte: str) -> str:
    """Un texte Markdown sans ce que GitHub n'y affiche pas comme du texte : ses blocs de code
    clôturés, ses commentaires HTML et ses blocs `<pre>`."""
    return COMMENTAIRE_HTML.sub("", CLOTURE.sub("", texte))


def sections(texte: str) -> dict[str, str]:
    """Le corps de chaque titre `##` d'un texte, jusqu'au titre `##` suivant ; sous `""`, ce qui
    précède le premier."""
    morceaux = re.split(r"^## (.+)\n", texte, flags=re.MULTILINE)
    return {"": morceaux[0], **dict(zip(morceaux[1::2], morceaux[2::2], strict=True))}


def test_readme_nomme_chaque_reponse_a_choix():
    """Le README nomme chaque réponse à choix de `copier.yml` et chacun de ses choix, entre accents
    graves, sous « Démarrer », dans un élément de liste de premier niveau, ouvert en colonne 0
    comme l'écrit le README (une puce indentée peut être imbriquée sous une autre), d'une seule
    ligne, qu'ouvre sa question. Les choix se lisent dans `copier.yml`, la liste ou les valeurs du
    dictionnaire (pas ses libellés). Entre accents graves et sur la ligne de la question : une
    recherche nue passerait à vide, « code » ou « serveur » paraissant partout ; une puce qui
    nommerait plusieurs questions, ou une question nommée dans la puce d'une autre, ne rattacherait
    pas ses choix à leur question. Une liste dans un bloc de code, indenté ou clôturé, dans un bloc
    `<pre>` ou dans un commentaire HTML ne compte pas : GitHub ne l'affiche pas comme une liste."""
    a_choix = {
        nom: question["choices"]
        for nom, question in COPIER.items()
        if isinstance(question, dict) and "choices" in question
    }
    assert sorted(a_choix) == ["cible", "cible_code", "fusion", "nature"]
    demarrer = sections(visible((RACINE / "README.md").read_text(encoding="utf-8")))
    lignes = demarrer.get("Démarrer", "").splitlines()
    for nom, choix in a_choix.items():
        valeurs = list(choix.values()) if isinstance(choix, dict) else list(choix)
        assert valeurs, nom
        tete = rf"[-*+] `{re.escape(nom)}`"
        propres = [ligne for ligne in lignes if re.match(tete, ligne)]
        assert any(all(f"`{valeur}`" in ligne for valeur in valeurs) for ligne in propres), (
            nom,
            valeurs,
        )


def test_readme_du_depot_modele():
    """Le README de ce dépôt a la forme de la variante « code » : une phrase d'ouverture ; ses
    titres, dans l'ordre, ceux de « Démarrer » compris ; « Pourquoi » qui renvoie à l'état de
    `CLAUDE.md` et aux publications ; la colonne « À lire quand » ; la phrase de « Contribuer » ;
    `[MIT](LICENSE)` ; rien qui se périme ; il lie `CLAUDE.md`, `docs/aligner.md` et `LICENSE`, et
    chaque lien relatif (une ancre seule comprise) et chaque ancre mènent à un fichier et à un titre
    de ce dépôt, à la casse près, comme sur GitHub. Les titres se lisent dans ce que GitHub affiche,
    hors des blocs de code et des commentaires HTML."""
    texte = (RACINE / "README.md").read_text(encoding="utf-8")
    titres = re.findall(r"^## (.+)$", visible(texte), flags=re.MULTILINE)
    assert titres == ["Pourquoi", "Démarrer", "Où lire quoi", "Contribuer", "Licence"]
    corps = sections(visible(texte))
    ouverture = re.sub(r"^# .*$", "", corps[""], flags=re.MULTILINE).strip()
    assert ouverture.endswith("."), "pas de phrase d'ouverture avant « Pourquoi »"
    # Ce qu'est le modèle, et pour qui.
    assert "d'où naissent les projets d'Edouard" in " ".join(ouverture.split()), ouverture
    assert re.search(r"\bpour\b", ouverture), ouverture
    pourquoi = documentation.liens(corps["Pourquoi"], texte)
    assert "AGENTS.md#état" in pourquoi, pourquoi
    assert "https://github.com/EdouardZemb/modele-projet/releases" in pourquoi, pourquoi
    assert re.findall(r"^### (.+)$", corps["Démarrer"], flags=re.MULTILINE) == [
        "Mesurer la consommation des sessions",
        "Créer un projet",
        "Mettre à jour un projet",
        "Aligner un projet existant",
    ]
    # En début de ligne : un bloc indenté, que GitHub rend en code, ne compte pas.
    entete = r"^ {0,3}\| Document \| À lire quand \|$"
    assert re.search(entete, corps["Où lire quoi"], re.MULTILINE)
    contribuer = r"^ {0,3}Projet personnel : aucune contribution n'est attendue\.$"
    assert re.search(contribuer, corps["Contribuer"], re.MULTILINE)
    assert re.search(r"^ {0,3}\[MIT\]\(LICENSE\)$", corps["Licence"], re.MULTILINE)
    perime = PERIMES.search(texte)
    assert perime is None, perime
    liens = documentation.liens(texte)
    relatifs = [lien for lien in liens if not SCHEMA.match(lien)]
    locaux = {documentation.cible_locale(lien, RACINE) for lien in relatifs}
    assert {"CLAUDE.md", "CHANGELOG.md", "docs/aligner.md", "LICENSE"} <= locaux, locaux
    assert any("#" in lien for lien in relatifs), relatifs
    casses = [lien for lien in relatifs if lien_casse(RACINE, "README.md", lien)]
    assert not casses, casses


def test_readme_dit_qu_un_seme_absent_revient():
    """« Mettre à jour un projet » dit, comme la méthode, qu'un semé absent revient à la mise à
    jour, et d'indexer le `LICENSE` qu'elle crée."""
    corps = sections(visible((RACINE / "README.md").read_text(encoding="utf-8")))
    maj = corps["Démarrer"].split("### Mettre à jour un projet", 1)[1].split("\n### ", 1)[0]
    plat = " ".join(maj.split())
    assert (
        "un semé présent n'est pas touché, mais un semé absent, retiré ou nouveau dans le modèle "
        "comme `LICENSE`, est semé à neuf"
    ) in plat
    assert "(`git add LICENSE`)" in plat
    assert "les fichiers semés ne sont pas touchés" not in plat


def test_aides_de_copier_yml():
    """Les aides de `description` et de `cible` valent celles que pose la spec du lot 14 :
    `description` dit ce qu'attend la première phrase du README ; `cible` ne promet aucune cible à
    venir, ni par un lot, ni par la cible statique (des mots entiers : « pilote » n'est pas un
    lot)."""
    assert COPIER["description"]["help"] == "Le projet en une phrase : ce que c'est, et pour qui"
    aide = COPIER["cible"]["help"]
    assert aide == "Ce que le modèle rend (aucune, serveur, ou donnees pour un dépôt de données)"
    assert re.search(r"\b(lots?|statiques?)\b", aide, flags=re.IGNORECASE) is None, aide


def test_exemples_de_description_suivent_l_aide():
    """Les exemples de `-Description`, dans ce README et dans l'aide du script du poste, disent
    comme l'aide de `description` ce qu'est le projet, et pour qui, et non ce qu'il fait. Un
    exemple sans un mot (`"..."`, `"<…>"`) ne compte pas ; chaque fichier en a au moins un."""
    for chemin in ("README.md", "poste/Nouveau-Projet.ps1"):
        texte = (RACINE / chemin).read_text(encoding="utf-8-sig")
        exemples = [e for e in re.findall(r'-Description "([^"]*)"', texte) if re.search(r"\w", e)]
        assert exemples, chemin
        assert all(
            "pour qui" in e and re.search(r"\bce qu'est\b", e, re.IGNORECASE) for e in exemples
        ), (chemin, exemples)


def test_settings_du_depot_modele():
    reglage = json.loads((RACINE / ".claude/settings.json").read_text(encoding="utf-8"))
    crochet = reglage["hooks"]["PreToolUse"][0]
    assert crochet["matcher"] == "Bash|PowerShell|Monitor|mcp__.*"
    assert "template/scripts/modele/garde_claude.py" in crochet["hooks"][0]["command"]
    assert "--branche main --fusion session" in crochet["hooks"][0]["command"]
    (groupe,) = reglage["hooks"]["SessionStart"]
    assert groupe["matcher"] == "startup|resume"
    (signaux,) = groupe["hooks"]
    assert signaux["timeout"] == 30
    assert "template/scripts/modele/signaux.py" in signaux["command"]
    assert signaux["command"].endswith("--branche main")


def test_dependabot_du_depot_modele():
    """Les épinglages du dépôt et des workflows gérés (revue finale, I6) montent dans la même PR.

    Une PR par dossier ne peut pas passer : test_ci_du_depot_modele_suit_le_socle exige les mêmes
    étapes des deux côtés.
    """
    doc = yaml.safe_load((RACINE / ".github/dependabot.yml").read_text(encoding="utf-8"))
    actions = [u for u in doc["updates"] if u["package-ecosystem"] == "github-actions"]
    assert len(actions) == 1
    assert actions[0]["directories"] == ["/", "/template/.github/workflows"]
    assert "directory" not in actions[0]
    groupes = actions[0]["groups"]
    assert [g["group-by"] for g in groupes.values()] == ["dependency-name"]
    assert list((RACINE / "template/.github/workflows").glob("*.yml"))
    # L'image de la fausse app, épinglée par empreinte, suit aussi ses versions (V8), sans majeure.
    (docker,) = [u for u in doc["updates"] if u["package-ecosystem"] == "docker"]
    assert docker["directory"] == "/tests/modele/fausse-app"
    assert (RACINE / "tests/modele/fausse-app/Dockerfile").is_file()
    for cle in ("schedule", "cooldown", "commit-message"):
        assert docker[cle] == actions[0][cle]
    assert docker["ignore"] == [
        {"dependency-name": "*", "update-types": ["version-update:semver-major"]}
    ]


def test_historique_du_depot_modele():
    """Les étapes du workflow du dépôt modèle sont celles du modèle, chemins préfixés."""
    modele = yaml.safe_load(
        (RACINE / "template/.github/workflows/modele-historique.yml").read_text(encoding="utf-8")
    )
    racine = yaml.safe_load(
        (RACINE / ".github/workflows/historique.yml").read_text(encoding="utf-8")
    )
    attendues = [
        {**e, "run": e["run"].replace("scripts/modele/", "template/scripts/modele/")}
        if "run" in e
        else e
        for e in modele["jobs"]["historique"]["steps"]
    ]
    assert racine["jobs"]["historique"]["steps"] == attendues
    assert any("template/scripts/modele/confidentialite.py" in e.get("run", "") for e in attendues)
    for cle in ("on", True, "permissions", "name"):
        assert racine.get(cle) == modele.get(cle)


def test_texte_pr_du_depot_modele():
    """Le dépôt modèle applique le workflow géré du texte de la PR : mêmes déclencheurs,
    permissions, concurrence, nom et job, chaque `run` préfixé de `template/`."""
    modele = yaml.safe_load(
        (RACINE / "template/.github/workflows/modele-texte-pr.yml").read_text(encoding="utf-8")
    )
    racine = yaml.safe_load(TEXTE_PR.read_text(encoding="utf-8"))
    attendues = [
        {**e, "run": e["run"].replace("scripts/modele/", "template/scripts/modele/")}
        if "run" in e
        else e
        for e in modele["jobs"]["texte-pr"]["steps"]
    ]
    assert racine["jobs"] == {"texte-pr": {**modele["jobs"]["texte-pr"], "steps": attendues}}
    assert any("template/scripts/modele/texte_pr.py" in e.get("run", "") for e in attendues)
    for cle in ("on", True, "permissions", "concurrency", "name"):
        assert racine.get(cle) == modele.get(cle), cle
    # l'en-tête aussi, après sa première ligne (« Géré par le modèle »), que la copie remplace par
    # deux lignes qui disent d'où elle vient
    gere = RACINE / "template/.github/workflows/modele-texte-pr.yml"
    entetes = [
        [ligne for ligne in chemin.read_text(encoding="utf-8").splitlines() if ligne[:1] == "#"]
        for chemin in (TEXTE_PR, gere)
    ]
    assert entetes[0][2:] == entetes[1][1:]


def test_ci_ne_revoit_plus_une_pr_modifiee(rendre):
    """Seul `texte-pr` écoute `edited` (AM-2) : une retouche du titre ou du corps d'une PR ne
    relance plus toute la CI, ni ici, ni dans un projet à naître. Aucun job du socle ne lit plus le
    corps de la PR."""
    rendus = [
        rendre() / ".github/workflows/ci.yml",
        rendre(cible="serveur") / ".github/workflows/ci.yml",
        rendre(nom="essai-donnees", cible="donnees") / ".github/workflows/ci.yml",
    ]
    for chemin in (CI, *rendus):
        doc = yaml.safe_load(chemin.read_text(encoding="utf-8"))
        on = doc.get("on", doc.get(True))
        assert on["pull_request"]["types"] == ["opened", "synchronize", "reopened"], chemin
    for chemin in (CI, RACINE / "template/.github/workflows/modele-socle.yml"):
        assert "github.event.pull_request.body" not in chemin.read_text(encoding="utf-8"), chemin


def test_ci_du_depot_modele_suit_le_socle():
    """Les étapes du job confidentialite du dépôt modèle sont celles du socle, chemins préfixés."""
    socle = yaml.safe_load(
        (RACINE / "template/.github/workflows/modele-socle.yml").read_text(encoding="utf-8")
    )
    racine = yaml.safe_load(CI.read_text(encoding="utf-8"))
    attendues = [
        {**e, "run": e["run"].replace("scripts/modele/", "template/scripts/modele/")}
        if "run" in e
        else e
        for e in socle["jobs"]["confidentialite"]["steps"]
    ]
    assert racine["jobs"]["confidentialite"]["steps"] == attendues
    # La mémoire de `CLAUDE.md` en est la dernière, par le script du modèle.
    assert racine["jobs"]["confidentialite"]["steps"][-1] == {
        "name": "La mémoire de CLAUDE.md (budget)",
        "run": "python template/scripts/modele/documentation.py --memoire",
    }


def _blocs_sh(case):
    """Les blocs ```sh d'une case de `docs/aligner.md`, chacun en ses lignes, sans le retrait de
    deux espaces qui les range dans la case."""
    return [
        [ligne.removeprefix("  ") for ligne in bloc.split("\n")]
        for bloc in re.findall(r"^  ```sh\n(.*?)\n  ```$", case, re.MULTILINE | re.DOTALL)
    ]


def test_liste_d_alignement():
    texte = (RACINE / "docs/aligner.md").read_text(encoding="utf-8")
    assert texte.splitlines()[0] == "# Aligner un projet existant sur le modèle"
    # la ligne 1 de `CLAUDE.md` n'importe plus la méthode complète
    assert "@docs/modele/methode.md" not in texte
    for fragment in (
        "copier copy --defaults --vcs-ref",
        "git diff --name-only",
        "@docs/modele/essentiel.md",
        "--memoire",
        # lot 14 : le README à la forme de sa variante, et la licence d'un dépôt de code
        "docs/modele/documentation.md",
        "`LICENSE`",
        "needs:",
        "edited",
        # lot 15 : `edited` se retire, `texte-pr` l'écoute seul ; la règle existante se met à jour
        "retirer `edited`",
        "texte-pr",
        "PUT",
        "`.claude/settings.local.json`, `CLAUDE.local.md` et `__pycache__/`",
        # Le remède de la porte des masqués, ancré (#95, ronde 2).
        "le remède que donne la porte, des lignes ancrées qui n'admettent que ce qu'elle examine",
        # Un semé sous un ancêtre levé reste masqué : la porte ne l'examine pas (#95, ronde 3).
        "Un semé (`docs/cadrage.md`, `.github/workflows/ci.yml`…) sous un dossier exclu",
        # Le chemin tel que git le montre : un dossier se lève tout entier (#95, ronde 4).
        "que `git status --short --ignored` le montre : un dossier (`docs/decisions/`) se lève ainsi",
        "`.githooks` et `scripts/modele`",
        "excluent les chemins",
        "extensions.worktreeConfig",
        "--app dependabot",
        "squash_merge_commit_title=PR_TITLE -f squash_merge_commit_message=PR_BODY",
        "ruleset-main.json",
        "gh workflow run modele-historique.yml",
        "en avance rapide",
        "--dry-run",
        "aucune PR",
        "## Passer un dépôt en public",
        "--data nature=<code|donnees>",
        "la scission (M-0006, § 7)",
        "gh run list --branch",
        "--exiger-prives --index",
        ".gitleaksignore",
        # passer en cible serveur (lot 2)
        "## Passer en cible `serveur`",
        "--data cible=serveur",
        "modele-image-construire",
        "modele-version.yml",
        "se fusionne à la main",
        "--data fusion=<session|edouard>",
        "que le modèle ne sème pas",
        # V10 : les fichiers semés que le projet a déjà ne reçoivent rien de copier update
        "les deux blocs `package-ecosystem: docker` de `.github/dependabot.yml`",
        "a déjà un `docs/exploitation.md`",
        # I3 : activer les sauvegardes sur un projet en service
        "### Activer les sauvegardes sur un projet en service",
        "--data sauvegardes=true",
        "`SAUVEGARDER=<mots>` et `VERIFIER=<mots>`",
        "`HC_TEST_RESTAURATION`",
        "`TEST_RESTAURATION` à `projets/<nom>.env`",
        "Le premier déploiement ne prend pas d'instantané",
        # C0 : un état qu'une restauration ne doit pas défaire
        "déclare `REPORTER` et `REPORTER_SECTION` dans `deploiement/projet.env`",
        # revue finale du lot 2 (M6) : le tunnel d'un projet, ses instantanés d'avant l'alignement
        "**Un projet qui a déjà son propre tunnel**",
        "`--remove-orphans`",
        "« Faire passer une route d'un tunnel à un autre »",
        "**Les instantanés d'avant l'alignement**",
        # tout l'ancien deploiement/ : l'ancien restaurer.sh charge sa lib.sh à côté de lui
        "archive <commit> deploiement | tar -x -C <dossier temporaire>",
        # lot 12 : la porte par chemins, ce qui nomme l'instance selon la nature, l'instance lue
        "`instance/`, `config/` ou `contenu/` à la racine",
        "**Ce qui nomme l'instance dépend de la nature**",
        "`--data domaine=<domaine> --data bloc_ports=<bloc>`",
        "**Ses clés publiques ne servent qu'au premier rendu**",
        "sans entrer dans `.copier-answers.yml`",
        "**Une application qui lit son instance**",
        "`instance/config/` et `instance/contenu/`",
        "**La règle des paires**",
    ):
        assert fragment in texte, fragment
    a_plat = " ".join(texte.split())
    for regle in (
        # lot 20 : l'« État » de `AGENTS.md` se réécrit au présent, en 40 lignes
        (
            "L'« État » au présent, 40 lignes non vides au plus : le passé va aux publications ou "
            "au journal des versions (`docs/modele/documentation.md`, « L'« État » et le journal »)."
        ),
        # la CI du code exige l'exemple de chaque commande déclarée
        "La CI du code y lance la commande, et refuse une commande déclarée sans son exemple",
        # à deux dépôts, la CI des données clone le code sans jeton : il est public avant elle
        (
            "sa CI clone le dépôt de code sans jeton et tire son image `:main` : le dépôt de code "
            "est donc public, et son image publiée et publique, avant elle"
        ),
        # à un dépôt, la CI du code vérifie instance/ comme le fera le déploiement
        (
            "La CI du code vérifie `instance/` comme le fera le déploiement : la règle des paires, "
            "puis chaque commande déclarée sur son dossier ; le déploiement revérifie"
        ),
        # lot 14 : la PR d'alignement d'un dépôt privé de données est jugée en régime code en CI
        (
            "Dans un dépôt privé de nature `donnees`, la PR d'alignement est jugée en régime "
            "`code` en CI, puisque sa branche par défaut ne porte pas encore `NATURE` : l'étape "
            "« La documentation de la racine » y refuse la licence, et 👤 Edouard fusionne cette "
            "PR, comme celle qui apporte `fusion`."
        ),
        (
            "Dans un dépôt privé de nature `donnees`, `socle / confidentialite` y est rouge, par "
            "la licence"
        ),
        # une licence sous un autre nom, que Copier doublerait
        (
            "Une licence déjà présente sous un autre nom (`LICENSE.md`, `COPYING`…) se renomme en "
            "`LICENSE` avant le `copier copy`, sinon Copier en pose une seconde, MIT. La section "
            "« Licence » du README nomme la licence du fichier."
        ),
        # le lancement local ne dit ce que dira la CI qu'une fois tout indexé et validé
        "dit ce que la CI dira, LICENSE indexé, README, `AGENTS.md` et `CLAUDE.md` validés",
    ):
        assert regle in a_plat, regle
    assert "ne lit pas `instance/`" not in a_plat
    # un --data d'une question que le projet ne se voit pas poser n'entre pas dans ses réponses :
    # le bloc de ports ne s'ajoute qu'aux dépôts qui portent leur instance (lot 12)
    assert "--data cible=serveur --data bloc_ports=<bloc>" not in texte
    # le seul script ne suffit pas, il lui faut son arbre (revue des corrections du lot 2, I2)
    assert ":deploiement/restaurer.sh` dans un fichier temporaire" not in texte
    # avant le commit, --diff compare <base>...HEAD et n'examine rien (LE-15)
    assert "--exiger-prives --diff" not in texte
    # la liste suit la méthode, qui n'indexe que par chemins explicites
    for tout_indexer in ("git add -A", "git add ."):
        assert tout_indexer not in texte, tout_indexer
    assert "git add -- <chemins>" in texte
    # revue finale du lot 15 : les plans existants, que l'étape « Les plans » du socle refuserait
    # sans leurs trois sections, se relèvent dans les reports à la main (§ 3)
    trois = " ".join(texte.split("\n## 3. ", 1)[1].split("\n## ", 1)[0].split())
    assert (
        "**Les plans de `.claude/plans/`**, s'il y en a : les relever ; retirer ceux des lots clos, "
        "puisque la méthode supprime le plan à la clôture ; donner à chaque plan en cours ses "
        "trois sections d'avant le lot 17, « Mécanismes annoncés », « Outils et cas limites » et "
        "« Revues » (`methode.md`, « Les outils »), jamais « Effets cherchés » après coup."
    ) in trois
    # « les trois premières » de `methode.md` comprennent « Effets cherchés » : les trois sections
    # d'avant le lot 17 se nomment (revue finale du lot 17)
    assert "trois premières sections" not in trois
    # lot 17 : un plan renommé compte pour neuf, et la CI le vérifie par `--neuf`
    assert "un plan renommé compte pour neuf, et la CI le vérifie par `--neuf`" in trois
    assert "reste `--sans-lieux`, sans `--neuf`" in trois
    assert "`python -B scripts/modele/plan.py --racine . --sans-lieux <plan>`" in trois
    # `texte-pr` est requis en cible `serveur` comme ailleurs
    assert (
        "- [ ] `gh pr checks` entièrement vert : `socle`, `texte-pr`, `verifier`, `deploiement` et "
        "`image`."
    ) in texte.split("\n## Passer en cible `serveur`", 1)[1].split("\n## ", 1)[0]
    # lot 15 : une règle qui existe déjà se met à jour après la fusion (§ 7), jamais avant la PR
    # (§ 6), puis les PR de Dependabot ouvertes se relancent
    six = texte.split("\n## 6. ", 1)[1].split("\n## ", 1)[0]
    sept = texte.split("\n## 7. ", 1)[1].split("\n## ", 1)[0]
    assert "PUT" not in six
    # lot 16 : chaque ligne d'un bloc 👤 se lance par `!`, seule dans son message ; le `POST` de
    # la règle est un geste d'Edouard
    avant_cases = " ".join(six.split("\n- [ ] ", 1)[0].split())
    assert "Chaque ligne d'un bloc 👤 se lance par `!`, seule dans son message" in avant_cases
    (creation,) = [c for c in six.split("\n- [ ] ")[1:] if "gh api -X POST" in c]
    assert creation.startswith("👤 ")
    assert "`!`" in creation
    assert (
        "depuis une session ouverte dans le worktree d'alignement, où le fichier est rendu"
        in " ".join(creation.split())
    )
    assert "le `!` en tout premier caractère" in avant_cases
    secret = six.split("\n- [ ] ")[1]
    secret = " ".join(secret.split())
    assert "dont la redirection transmet les octets tels quels" in secret
    assert "jamais par `cmd /c`" in secret
    assert "`cmd /c`, dont la redirection" not in secret
    put = sept.index("gh api -X PUT repos/<dépôt>/rulesets/<id>")
    assert sept.index("Fusion en squash") < put < sept.index("@dependabot rebase")
    # la mise à jour est à Edouard (👤) ; la relecture de la règle et la relance des PR de
    # Dependabot, à la session, dans la case qui suit, sans 👤 (ronde 3)
    cases = sept.split("\n- [ ] ")[1:]
    (mise_a_jour,) = [case for case in cases if "gh api -X PUT" in case]
    assert mise_a_jour.startswith("👤 ")
    assert "@dependabot rebase" not in mise_a_jour
    # lot 16 : la session prépare `avant.txt` et `regle.json` dans son dossier (sans 👤) ; Edouard
    # ne lance que la ligne du PUT, par `!`
    preparation = cases[cases.index(mise_a_jour) - 1]
    assert "👤" not in preparation
    suivante = cases[cases.index(mise_a_jour) + 1]
    assert "👤" not in suivante
    for fragment in ("gh api repos/<dépôt>/rulesets/<id>", "`texte-pr`", "@dependabot rebase"):
        assert fragment in suivante, fragment
    # revue finale du lot 15 : le corps de la mise à jour part de la règle en service, lue avant le
    # geste, à laquelle `texte-pr` s'ajoute une fois ; le fichier géré seul retirerait à `pupitre`
    # ses contrôles propres, dont `mutants`. La relecture vérifie chaque contrôle d'avant.
    lecture = (
        (
            "gh api repos/<dépôt>/rulesets/<id> --jq '.rules[] | select(.type == "
            '"required_status_checks")'
        ),
        "  | .parameters.required_status_checks[].context' > {}",
    )
    assert _blocs_sh(preparation) == [
        [
            *(ligne.format("avant.txt") for ligne in lecture),
            (
                "gh api repos/<dépôt>/rulesets/<id> --jq '{name, target, enforcement, "
                "bypass_actors, conditions,"
            ),
            '  rules: [.rules[] | if .type == "required_status_checks"',
            (
                "    then .parameters.required_status_checks |= (if any(.[]; .context == "
                '"texte-pr") then .'
            ),
            '      else . + [{context: "texte-pr"}] end)',
            "    else . end]}' > regle.json",
        ]
    ]
    assert _blocs_sh(mise_a_jour) == [
        ["gh api -X PUT repos/<dépôt>/rulesets/<id> --input regle.json"]
    ]
    assert _blocs_sh(suivante) == [
        [
            *(ligne.format("apres.txt") for ligne in lecture),
            "grep -vxFf apres.txt avant.txt",
            "grep -x texte-pr apres.txt",
        ]
    ]
    preparation = " ".join(preparation.split())
    for fragment in (
        "Avant le geste, lire les contrôles requis en service, dans `avant.txt`.",
        "Le corps de la mise à jour part de la règle en service, à laquelle on ajoute `texte-pr`",
        "Jamais du seul fichier géré quand la règle en service requiert des contrôles qu'il n'a pas",
        (
            "Le fichier géré ne s'emploie tel quel (`--input .github/modele/ruleset-main.json`, "
            "depuis une session ouverte dans le clone à jour de la branche principale du dépôt, "
            "par le geste qui suit) que si la règle en service ne requiert que les contrôles du "
            "socle."
        ),
        "Sous Windows, ces commandes se lancent dans Git Bash",
    ):
        assert fragment in preparation, fragment
    mise_a_jour = " ".join(mise_a_jour.split())
    for fragment in (
        "`!`",
        "seule dans son message",
        "le dépôt et l'identifiant remplacés",
        "--input .github/modele/ruleset-main.json",
        "le 12/11/2026",
        "le `!` en tout premier caractère",
        "Le garde refuse cette écriture à une session",
        "Aucune autre PR n'est fusionnée",
        "lancée depuis une session ouverte dans le clone à jour de la branche principale du dépôt",
    ):
        assert fragment in mise_a_jour, fragment
    suivante = " ".join(suivante.split())
    assert "chaque contrôle requis avant le geste l'est toujours, et `texte-pr` aussi" in suivante
    assert "y est (`texte-pr`)" not in texte
    sept = " ".join(sept.split())
    assert "Un `POST` crée une règle ; il ne met pas à jour celle qui existe." in sept
    assert "en créerait une seconde" not in texte
    # le modèle de PR que propose GitHub vient de la branche par défaut, encore sans la section
    assert (
        "le modèle de PR que propose GitHub est celui de la branche par défaut, encore sans la "
        "section « Écarts à la spec » : l'écrire à la main dans le corps, `## Écarts à la spec` "
        "puis « Aucun. », ou les écarts"
    ) in sept
    for lien in ("AGENTS.md", "README.md"):
        assert "docs/aligner.md" in (RACINE / lien).read_text(encoding="utf-8"), lien


def test_aucun_passage_planifie_ne_lit_le_contexte_du_depot():
    """Sur un déclenchement `schedule`, `github.event.repository` peut manquer : la visibilité
    se lit par l'API, pas par ce contexte."""
    planifies = []
    for dossier in (RACINE / "template/.github/workflows", RACINE / ".github/workflows"):
        for chemin in dossier.iterdir():
            texte = chemin.read_text(encoding="utf-8")
            if re.search(r"^\s+schedule:", texte, re.MULTILINE):
                planifies.append(chemin)
                assert "github.event.repository" not in texte, chemin.name
    assert len(planifies) >= 2


# `docker`, ses options globales éventuelles, puis `logs` ou `container logs`. `docker compose logs`
# n'en est pas : Compose réunit les deux sorties du conteneur sur sa sortie standard.
_DOCKER_LOGS = re.compile(
    r"(?<![\w.-])docker"
    r"(?:\s+(?:(?:-H|--host|-c|--context|--config|-l|--log-level|--tlscacert|--tlscert|--tlskey)"
    r"(?:=|\s+)\S+|-[Hcl][^\s=]\S*|(?:-D|--debug|--tls|--tlsverify)(?:=\S+)?))*"
    r"\s+(?:container\s+)?logs\b"
)
# Une expression de Jinja, rendue avant que le shell ne lise la ligne : masquée d'abord.
_JINJA = re.compile(r"\{\{.*?\}\}")
# Ce qui, juste avant le guillemet d'une commande citée, la lance : `ssh` sans lettre, chiffre, `_`,
# `.` ni `-` juste avant (`/usr/bin/ssh`), suivi des mots de la même commande ; ou un shell (`sh`,
# `bash`, `dash`, `ksh`, `zsh`) sans lettre, chiffre ni `_` juste avant, dont le dernier mot est un
# groupe d'options qui contient `c`, au besoin suivi de `--` (`sh -c`, `bash -euc`, `bash -c --`).
_LANCEUR = re.compile(
    r"(?:(?<![\w.-])ssh(?:\s+[^\s|;&]+)*"
    r"|\b(?:ba|da|k|z)?sh(?:\s+[^\s|;&]+)*?\s+-[A-Za-z]*c[A-Za-z]*(?:\s+--)?)\s*$"
)


def _piles(ligne: str) -> list[tuple[tuple[str, int], ...]]:
    """Pour chaque caractère de la ligne, les segments ouverts qui le contiennent, du plus large au
    plus étroit, chacun (genre, position de son ouverture) : `'…'`, `"…"`, `` `…` `` et `$(…)`.
    Les délimiteurs d'un segment sont au niveau de ce qui l'entoure. Un délimiteur sans partenaire
    plus loin sur la ligne n'ouvre rien, et une apostrophe qui suit une lettre, un chiffre ou `_`
    (`l'app`) non plus. Rien ne s'ouvre dans `'…'` ; dans `"…"`, seuls `$(` et l'accent grave."""
    pile: list[tuple[str, int]] = []
    piles = []
    i = 0
    while i < len(ligne):
        haut = pile[-1][0] if pile else ""
        c = ligne[i]
        if (c == haut and haut != "$(") or (c == ")" and haut == "$("):
            pile.pop()
            piles.append(tuple(pile))
            i += 1
            continue
        genre = ""
        lettre_avant = i > 0 and (ligne[i - 1].isalnum() or ligne[i - 1] == "_")
        if haut != "'":
            if ligne.startswith("$(", i) and ")" in ligne[i + 2 :]:
                genre = "$("
            elif c == "`" and "`" in ligne[i + 1 :]:
                genre = "`"
            elif haut != '"' and c == '"' and '"' in ligne[i + 1 :]:
                genre = '"'
            elif haut != '"' and c == "'" and "'" in ligne[i + 1 :] and not lettre_avant:
                genre = "'"
        piles.extend([tuple(pile)] * len(genre or c))
        if genre:
            pile.append((genre, i))
        i += len(genre or c)
    return piles


def _ligne_fautive(ligne: str) -> bool:
    if not _DOCKER_LOGS.search(ligne):
        return False
    ligne = _JINJA.sub(lambda m: "_" * len(m.group()), ligne)
    piles = _piles(ligne)
    for m in _DOCKER_LOGS.finditer(ligne):
        niveau = piles[m.start()]
        vu = execute = False
        j = m.end()
        while j < len(ligne):
            pile = piles[j]
            if len(pile) > len(niveau):
                j += 1  # dans un segment plus étroit : masqué
                continue
            if len(pile) < len(niveau):
                # le délimiteur qui ferme le segment de l'occurrence
                genre, ouverture = niveau[-1]
                if genre == "$(":
                    execute = True
                elif not execute:
                    avant = "".join(
                        c if len(piles[k]) <= len(pile) else "_"
                        for k, c in enumerate(ligne[:ouverture])
                    )
                    if not _LANCEUR.search(avant):
                        break  # l'argument d'une autre commande : `grep 'docker logs' | wc -l`
                niveau = pile
                j += 1
                continue
            if ligne.startswith(("2>&1", "|&"), j):
                vu = True
                j += 2
                continue
            if ligne[j] == ";" or ligne.startswith(("&&", "||"), j):
                if not niveau:
                    break
                # dans un segment, la commande finit, mais la sortie du segment peut continuer
                # après lui : la lecture saute à sa fermeture, qui décide
                while j < len(ligne) and len(piles[j]) >= len(niveau):
                    j += 1
                continue
            if ligne[j] == "|":
                if not vu:
                    return True
                break
            j += 1
    return False


def commandes_sans_2_et_1(texte: str) -> list[int]:
    """Les numéros des lignes où un `docker logs` alimente un tube sans `2>&1` avant lui.

    La règle cherche `docker`, ses options globales éventuelles (`-H hôte`, `-Hhôte`,
    `--context x`, `--host=…`, `-D`, `--debug=true`…), puis `logs` ou `container logs`, n'importe
    où sur la ligne, quel que soit ce qui le précède (une affectation, `sudo`, `timeout`,
    `ssh hôte`, `xargs`, une puce, une invite). Les expressions de Jinja (`{{ … }}`) sont d'abord
    masquées, chacune seule. La ligne se lit ensuite par segments (`_piles`) : `'…'`, `"…"`,
    `` `…` `` et `$(…)` ; un délimiteur sans partenaire plus loin sur la ligne n'ouvre rien, ni une
    apostrophe qui suit une lettre, un chiffre ou `_` (`l'app`). À partir de l'occurrence, la règle
    lit sa commande au niveau du segment où elle est, en sautant les segments plus étroits : un
    séparateur, un tube ou un `2>&1` cités ou dans une substitution ne comptent pas. La ligne est
    fautive quand un tube (un `|` qui n'est ni `||` ni `|&`) vient avant la fin de la commande
    (`;`, `&&`, `||` ou la fin de la ligne) sans `2>&1` ni `|&` avant lui. Un `;`, un `&&` ou un
    `||` finit la commande ; dans un segment, la lecture saute alors à sa fermeture, sans plus rien
    voir dedans. Quand le segment de l'occurrence se ferme :
    - un segment cité est l'argument d'une autre commande, et l'occurrence est écartée
      (`grep 'docker logs' | wc -l`), sauf si ce qui précède son ouverture la lance : `ssh`, sans
      lettre, chiffre, `_`, `.` ni `-` juste avant (`/usr/bin/ssh`), suivi des mots de la même
      commande ; ou un shell (`sh`, `bash`, `dash`, `ksh`, `zsh`), sans lettre, chiffre ni `_`
      juste avant, dont le dernier mot avant le guillemet est un groupe d'options qui contient
      `c`, au besoin suivi de `--` (`sh -c`, `bash -euc`, `bash -c --`). La commande continue alors
      après le segment, et un `2>&1` écrit dedans avant la fin de la commande compte :
      `ssh h 'docker logs app' | grep x` et `ssh h 'docker logs app; uptime' | grep x` sont
      fautifs, `ssh h 'docker logs app 2>&1; uptime' | grep x` ne l'est pas ;
    - une substitution `$(…)` passe sa sortie à la commande qui l'entoure : la lecture continue
      après elle, sans plus écarter de segment cité (`echo "$(docker logs app)" | grep x` est
      fautif, comme `echo "$(docker logs app; date)" | grep x`).
    Une ligne finie par `\\` se lit jointe à la suivante, la faute nommant la première ligne de la
    suite, et chaque ligne de la suite se lit aussi seule : la faute d'une ligne qui suit un `\\`
    de texte, ou la seconde faute d'une suite, nomme sa propre ligne. `docker compose logs` reste
    hors de la règle : Compose réunit les deux sorties du conteneur sur sa sortie standard.

    Ses limites connues, sans que la liste soit close. Elle ne voit pas : une commande construite à
    l'exécution (`$DOCKER logs`, `"${cmd[@]}"`, une fonction, un alias), qu'aucune lecture du
    texte ne voit ; une commande citée que lance un autre outil que `ssh` ou un shell `-c` (`eval`,
    `su -c`, `printf '…' | sh`) ; un groupe `{ … }` ou `( … )` dont la sortie va au tube, quand un
    séparateur y finit la commande (`{ docker logs app; docker ps; } | grep x`) ; un accent grave,
    lu comme un code en ligne de Markdown et non comme une substitution
    (`` echo `docker logs app` | grep x ``) ; un délimiteur échappé (`\\"`, `\\'`), lu comme un
    délimiteur, et un `\\;` lu comme la fin de la commande (`find … -exec docker logs {} \\; |
    grep x`) ; une commande citée ou un document en ligne (`<<EOF`) sur plusieurs lignes sans
    `\\` ; `docker.exe`. Elle échoue du côté sûr quand un `&` seul sépare deux commandes, quand
    `2>&1` est posé avant `docker`, quand `ssh` précède un argument cité d'une autre commande
    (`ssh h grep 'docker logs' f | wc -l`), quand un séparateur est cité dans une citation
    imbriquée qu'elle n'ouvre pas, ce qui lui cache le `2>&1` qui suit
    (`ssh h 'docker logs "a;b" app 2>&1' | grep x`), et sur de la prose qui nomme `docker logs`
    avant un `|` : une faute à relire.
    """
    lignes = texte.splitlines()
    fautes: set[int] = set()
    i = 0
    while i < len(lignes):
        debut = i
        ligne = lignes[i]
        while ligne.rstrip().endswith("\\") and i + 1 < len(lignes):
            i += 1
            ligne = ligne.rstrip()[:-1] + " " + lignes[i]
        if _ligne_fautive(ligne):
            fautes.add(debut + 1)
        if i > debut:
            fautes.update(k + 1 for k in range(debut, i + 1) if _ligne_fautive(lignes[k]))
        i += 1
    return sorted(fautes)


def test_docker_logs_filtre_porte_2_et_1():
    fautifs = [
        "docker logs app | grep x",
        "docker logs app | grep x 2>&1",
        "sudo docker logs app | grep x",
        "vrai || docker logs app | grep x",
        "then docker logs app | grep x",
        "( docker logs app | grep x )",
        "- run: docker logs app | grep x",
        "docker logs --tail 5 \\\n  app | grep x",
        "docker container logs app | grep x",
        "docker  logs app | grep x",
        "$ docker logs app | grep x",
        "x=`docker logs app | grep x`",
        "x=$(docker logs app | grep x)",
        "vrai; docker logs app | grep x",
        "vrai && docker logs app | grep x",
        "vrai | docker logs app | grep x",
        "{ docker logs app | grep x; }",
        "do docker logs app | grep x",
        'if docker logs "$id" | grep -q x; then',
        "elif docker logs app | grep -q x; then",
        "while docker logs app | grep -q x; do",
        "until docker logs app | grep -q x; do",
        "else docker logs app | grep x",
        "! docker logs app | grep -q x",
        # n'importe où sur la ligne, quel que soit ce qui précède
        "NOM=1 docker logs app | grep x",
        "timeout 5 docker logs app | grep x",
        "env A=1 docker logs app | grep x",
        "sudo -u u docker logs app | grep x",
        "ssh hote docker logs app | grep x",
        "nohup docker logs app | grep x",
        "time docker logs app | grep x",
        "exec docker logs app | grep x",
        "xargs docker logs | grep x",
        "vrai & docker logs app | grep x",
        "- docker logs app | grep x",
        "$  docker logs app | grep x",
        # les options globales de docker
        "docker -H h logs app | grep x",
        "docker --context x logs app | grep x",
        "docker --host=tcp://h:2375 container logs app | grep x",
        "docker -D logs app | grep x",
        "docker --debug=true logs app | grep x",
        "docker --tls=true logs app | grep x",
        "docker -Hh logs app | grep x",
        # un guillemet qui ne se referme qu'après le tube n'écarte rien
        'bash -c "docker logs x | grep y"',
        "run bash -c 'docker logs app | grep x'",
        # un séparateur, un tube ou un `2>&1` cités ou dans une substitution ne comptent pas
        "docker logs --since 'a;b' app | grep x",
        'docker logs "$(x 2>&1 | head -1)" | grep x',
        "docker logs $(x 2>&1 | head -1) | grep x",
        # l'apostrophe du français n'ouvre pas de segment cité
        "docker logs l'app | grep l'erreur",
        # une commande citée que lance ssh ou sh -c : sa sortie d'erreur ne va pas au tube
        "ssh h 'docker logs app' | grep x",
        'ssh h "docker logs app" | grep x',
        'ssh h "docker logs app" | grep "x"',
        "bash -c 'docker logs app' | grep x",
        'sh -c "docker logs app" | grep x',
        "bash -euc 'docker logs app' | grep x",
        "timeout 5 sh -c 'docker logs app' | grep x",
        "sudo -u u bash -c 'docker logs app' | grep x",
        'bash -c "cd / && docker logs app" | grep "x"',
        "bash -c \"ssh h 'docker logs app'\" | grep x",
        "/usr/bin/ssh h 'docker logs app' | grep x",
        "ssh -p 22 h 'docker logs app' | grep x",
        "ssh -o 'a|b' h 'docker logs app' | grep x",
        "bash -c -- 'docker logs app' | grep x",
        # un séparateur dans la commande lancée la finit, mais sa sortie va au tube
        "ssh h 'docker logs app || true' | grep x",
        "ssh h 'docker logs app; uptime' | grep x",
        "bash -c 'docker logs app; echo fin' | grep x",
        # la sortie d'une substitution part dans l'argument d'une autre commande, sans l'erreur
        'echo "$(docker logs app)" | grep x',
        'echo "$(docker logs app; date)" | grep x',
        # un délimiteur sans partenaire plus loin n'ouvre rien, ni une apostrophe après `_`
        'docker logs l"app | grep x',
        "docker logs l`app | grep x",
        "docker logs 'app | grep x",
        "docker logs a$( | grep x",
        "docker logs a_'pp | grep _'x",
        # chaque expression de Jinja est masquée seule
        "docker logs {{ a }} | grep {{ b }}",
    ]
    for ligne in fautifs:
        assert commandes_sans_2_et_1(ligne) == [1], ligne
    sains = [
        "docker logs app 2>&1 | grep x",
        "docker logs app |& grep x",
        "docker logs app || true",
        "grep 'docker logs' | wc -l",
        'echo "docker logs" | wc -l',
        "`docker logs app` | main|X.Y.Z",
        "docker container logs app 2>&1 | grep x",
        "docker  logs app 2>&1 | grep x",
        'if docker logs "$id" 2>&1 | grep -q x; then',
        "docker -H h logs app 2>&1 | grep x",
        # la commande finit avant le tube
        "docker logs app; ls | wc -l",
        "docker logs app && ls | wc -l",
        "{ docker logs app; } 2>&1 | grep x",
        # compose réunit les deux sorties sur sa sortie standard
        "docker compose logs app | grep x",
        # `|&` avant le premier tube vaut `2>&1`
        "docker logs app |& grep x | wc -l",
        "docker logs app |& tee f | grep x",
        # un tube dans une substitution ou un filtre de Jinja n'est pas le tube de la commande
        'docker logs "$(cat f | head -1)" 2>&1 | grep x',
        "docker logs $(cat f | head -1) 2>&1 | grep x",
        "docker logs {{ nom | lower }}-app-1 2>&1 | grep x",
        "`docker logs {{ nom | lower }}-app-1 2>&1 | grep …`",
        # ssh avec `2>&1` dans la commande citée ou après elle ; un argument cité d'un autre outil
        "ssh h 'docker logs app 2>&1' | grep x",
        "ssh h 'docker logs app' 2>&1 | grep x",
        "ssh h 'docker logs app 2>&1; uptime' | grep x",
        "ssh h 'docker logs app; uptime' 2>&1 | grep x",
        "grep -c 'docker logs' f | wc -l",
        "grep 'voir docker logs' | wc -l",
        "grep -c 'docker logs; uptime' f | wc -l",
        "ls ~/.ssh 'docker logs' | wc -l",
    ]
    for ligne in sains:
        assert commandes_sans_2_et_1(ligne) == [], ligne
    # chaque numéro une seule fois, dans l'ordre
    assert commandes_sans_2_et_1("docker logs a | b; docker logs c | d\nx\ndocker logs e | f") == [1, 3]
    # une ligne finie par « \ » se lit jointe à la suivante et seule : la faute d'une ligne qui
    # suit un « \ » de texte la nomme, et celle de la seconde ligne d'une suite fautive aussi
    assert commandes_sans_2_et_1("Texte \\\ndocker logs app | grep x") == [1, 2]
    assert commandes_sans_2_et_1("# note \\\ndocker logs app | grep x") == [1, 2]
    assert commandes_sans_2_et_1("docker logs a | b \\\ndocker logs c | d") == [1, 2]
    assert commandes_sans_2_et_1("docker logs --tail 5 \\\n  app | grep x") == [1]
    assert commandes_sans_2_et_1('liste="$(A="$a" \\\n    docker logs app | grep x)"') == [1, 2]
    assert commandes_sans_2_et_1("docker logs app \\\n  2>&1 | grep x") == []
    suivis = subprocess.run(
        ["git", "ls-files", "-z", "template/"], cwd=RACINE, capture_output=True, check=True
    ).stdout.split(b"\0")
    for nom in filter(None, suivis):
        octets = (RACINE / nom.decode("utf-8")).read_bytes()
        if b"\0" in octets:
            continue
        texte = octets.decode("utf-8", errors="replace")
        assert commandes_sans_2_et_1(texte) == [], nom.decode("utf-8")


def test_docker_logs_options_en_temps_borne():
    """Une option que deux branches de `_DOCKER_LOGS` lisaient rendait la recherche exponentielle :
    40 options `-H=x` sans `logs` se lisent en moins d'une seconde, dans un processus à part que
    la limite arrête."""
    code = (
        "import re, sys, time\n"
        "motif = re.compile(sys.argv[1])\n"
        "debut = time.perf_counter()\n"
        "motif.search(sys.argv[2])\n"
        "print(time.perf_counter() - debut)\n"
    )
    sortie = subprocess.run(
        [sys.executable, "-B", "-c", code, _DOCKER_LOGS.pattern, "docker" + " -H=x" * 40],
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    )
    assert float(sortie.stdout) < 1, sortie.stdout


# --- le hook de Codex du dépôt modèle ------------------------------------------------------------


def test_hook_codex_du_depot_modele():
    """Le jumeau du hook livré : les mêmes commandes, vers `template/scripts/modele/`, avec la
    branche et le mode que ce dépôt donne au garde, faute de `reglages.py` rendu. Comme les deux
    `.claude/settings.json`."""
    matcher, crochet = hook_codex(RACINE)
    matcher_livre, livre = hook_codex(RACINE / "template")
    assert matcher == matcher_livre
    attendu = dict(livre)
    for champ, barre in (("command", "/"), ("commandWindows", chr(92))):
        attendu[champ] = (
            livre[champ]
            .replace(f"scripts{barre}modele", f"template{barre}scripts{barre}modele")
            .replace(" --codex", " --branche main --fusion session --codex")
        )
        assert attendu[champ].count(f"template{barre}scripts{barre}modele{barre}") == 2, champ
        assert attendu[champ].count("--branche main --fusion session --codex") == 1, champ
    assert crochet == attendu


@pytest.mark.skipif(not (RACINE / ".git").exists(), reason="pas de dépôt git autour du modèle")
def test_m0_d11_la_commande_du_hook_de_codex_du_modele_trouve_le_garde(tmp_path, env_isole):
    """D11, depuis ce dépôt : lancée comme Codex la lance, depuis un sous-dossier, la commande du
    hook de la racine du modèle trouve le garde sous `template/`, qui refuse la commande témoin
    sans appeler `gh`, et admet le reste."""
    env, faux = env_du_temoin(tmp_path, env_isole())
    _, crochet = hook_codex(RACINE)
    for cwd in (RACINE / "tests", RACINE):
        code, erreur = lancer_hook_codex(crochet, TEMOIN_DU_GARDE, cwd, env)
        assert code == 2, (cwd, erreur)
        assert erreur.startswith("modele-projet : refusé — " + MOTIF_DU_TEMOIN), (cwd, erreur)
        assert temoin_vide(faux), cwd
        assert lancer_hook_codex(crochet, "git status", cwd, env) == (0, ""), cwd


def test_etape_du_garde_de_codex_passe_a_la_racine():
    """L'étape de la CI, celle du socle au dossier des scripts près, trouve le garde branché dans
    ce dépôt."""
    etapes = yaml.safe_load(CI.read_text(encoding="utf-8"))["jobs"]["confidentialite"]["steps"]
    (etape,) = [e for e in etapes if e.get("name") == "Le garde de Codex est branché"]
    script = etape["run"].split(chr(10), 1)[1].rsplit("FIN", 1)[0]
    r = subprocess.run(
        [sys.executable, "-"], input=script, cwd=RACINE, capture_output=True, text=True, check=False
    )
    assert r.returncode == 0, r.stderr
    # la même, à une ligne près, le dossier des scripts : ce que les tests du socle éprouvent
    # vaut pour celle-ci
    socle = yaml.safe_load(
        (RACINE / "template/.github/workflows/modele-socle.yml").read_text(encoding="utf-8")
    )
    (du_socle,) = [
        e
        for job in socle["jobs"].values()
        for e in job["steps"]
        if e.get("name") == "Le garde de Codex est branché"
    ]
    ici, la_bas = 'SCRIPTS = "template/scripts/modele/"', 'SCRIPTS = "scripts/modele/"'
    assert etape["run"].count(ici) == 1 and du_socle["run"].count(la_bas) == 1
    assert etape["run"] == du_socle["run"].replace(la_bas, ici)
