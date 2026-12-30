"""La cible `serveur` : questions, arborescence de départ, secrets exigés."""

import importlib.util
import itertools
import re
import subprocess
import warnings

import copier
import pytest
import yaml
from conftest import (
    CLE_HORS_LIGNE_DE_TEST,
    CLE_SERVEUR_DE_TEST,
    RACINE,
    RENVOI_AU_PLAN,
    REPONSES_DONNEES_SERVEUR,
    REPONSES_SERVEUR,
    REPONSES_SERVEUR_CODE,
    fichiers_texte,
    trouver_bash,
)

# La forme d'une clé publique age : aucun rendu d'un dépôt de code n'en porte (M-0006, § 9).
CLE_AGE = re.compile(r"age1[0-9a-z]{58}")
QUESTIONS_DE_L_INSTANCE = ("domaine", "sous_domaine", "bloc_ports", "cle_serveur", "cle_hors_ligne")


def lire(rendu, chemin):
    return (rendu / chemin).read_text(encoding="utf-8")


def test_questions_serveur_enregistrees(rendre):
    rendu = rendre(**REPONSES_SERVEUR)
    reponses = yaml.safe_load(lire(rendu, ".copier-answers.yml"))
    assert reponses["cible"] == "serveur"
    assert reponses["domaine"] == "exemple.org"
    assert reponses["sous_domaine"] == "essai"
    assert reponses["port_app"] == 3000
    assert reponses["chemin_sante"] == "/api/sante"
    assert reponses["bloc_ports"] == 4310
    assert reponses["sauvegardes"] is True
    assert reponses["cle_serveur"] == CLE_SERVEUR_DE_TEST
    assert reponses["cle_hors_ligne"] == CLE_HORS_LIGNE_DE_TEST
    assert "prefixe" not in reponses
    assert "cible_code" not in reponses


def test_questions_absentes_en_cible_aucune(rendre):
    reponses = yaml.safe_load(lire(rendre(), ".copier-answers.yml"))
    for question in (
        "domaine",
        "sous_domaine",
        "port_app",
        "chemin_sante",
        "bloc_ports",
        "sauvegardes",
        "prefixe",
        "cible_code",
        "cle_serveur",
        "cle_hors_ligne",
    ):
        assert question not in reponses


# Lot 12 (M-0006, § 4 et 9) : un dépôt de code `serveur` ne porte rien de l'instance. Ses tests et
# ses scripts gérés sont rendus avec des valeurs d'exemple, qui n'entrent pas dans ses réponses ;
# des clés passées par erreur n'y entrent pas non plus, ni dans aucun fichier.
@pytest.mark.parametrize("sauvegardes", [True, False])
def test_depot_de_code_serveur_sans_instance(rendre, sauvegardes):
    rendu = rendre(
        **{
            **REPONSES_SERVEUR_CODE,
            "sauvegardes": sauvegardes,
            "cle_serveur": CLE_SERVEUR_DE_TEST,
            "cle_hors_ligne": CLE_HORS_LIGNE_DE_TEST,
        }
    )
    reponses = yaml.safe_load(lire(rendu, ".copier-answers.yml"))
    assert reponses["nature"] == "code"
    for question in (*QUESTIONS_DE_L_INSTANCE, "cible_code", "prefixe"):
        assert question not in reponses, question
    for chemin in ("deploiement/env", ".sops.yaml", "deploiement/cles"):
        assert not (rendu / chemin).exists(), chemin
    assert (rendu / "deploiement/lib.sh").is_file()
    assert re.findall(r"^MODE_DONNEES=.*$", lire(rendu, "deploiement/lib.sh"), re.MULTILINE) == [
        'MODE_DONNEES="deux"'
    ]
    # Les valeurs d'exemple du rendu : le domaine, le sous-domaine et le bloc de ports.
    banc = lire(rendu, "tests/deploiement/lib.bats")
    assert "https://essai.exemple.org" in banc
    assert '"4310"' in banc
    porteurs = [
        chemin.relative_to(rendu).as_posix()
        for chemin in fichiers_texte(rendu)
        if CLE_AGE.search(chemin.read_bytes().decode("utf-8", errors="replace"))
    ]
    assert porteurs == []


# Le mode à un dépôt : un projet de nature `donnees` garde son instance, rendue depuis ses réponses.
def test_depot_a_un_depot_garde_son_instance(rendre):
    rendu = rendre(**REPONSES_SERVEUR)
    assert lire(rendu, "deploiement/env/prod.env").splitlines() == [
        "ESSAI_ENV=prod",
        "ESSAI_PROJET=essai",
        "ESSAI_PORT=4310",
        "ESSAI_URL_PUBLIQUE=https://essai.exemple.org",
        "ESSAI_CANAL=etiquette",
    ]
    assert "ESSAI_PORT=4311" in lire(rendu, "deploiement/env/staging.env").splitlines()
    assert lire(rendu, "deploiement/cles/serveur.pub") == CLE_SERVEUR_DE_TEST + "\n"
    assert lire(rendu, "deploiement/cles/hors-ligne.pub") == CLE_HORS_LIGNE_DE_TEST + "\n"
    assert CLE_AGE.findall(lire(rendu, ".sops.yaml")) == [
        CLE_SERVEUR_DE_TEST,
        CLE_HORS_LIGNE_DE_TEST,
    ]
    assert re.findall(r"^MODE_DONNEES=.*$", lire(rendu, "deploiement/lib.sh"), re.MULTILINE) == [
        'MODE_DONNEES="un"'
    ]


# Les clés du parc d'un projet à un dépôt : une clé publique age, ou rien (le projet garde alors les
# siennes, semées). Une autre forme est refusée.
@pytest.mark.parametrize("question", ["cle_serveur", "cle_hors_ligne"])
@pytest.mark.parametrize(
    "cle", ["age1abc", "AGE1" + "q" * 58, "age1" + "q" * 59, "ssh-ed25519 AAAA"]
)
def test_cle_du_parc_invalide_refusee(rendre, question, cle):
    with pytest.raises(Exception, match="clé publique age"):
        rendre(**{**REPONSES_SERVEUR, question: cle})


def test_cles_du_parc_vides_permises_a_un_depot(rendre):
    rendu = rendre(**{**REPONSES_SERVEUR, "cle_serveur": "", "cle_hors_ligne": ""})
    reponses = yaml.safe_load(lire(rendu, ".copier-answers.yml"))
    assert reponses["cle_serveur"] == "" and reponses["cle_hors_ligne"] == ""
    assert (rendu / ".sops.yaml").is_file()
    assert (rendu / "deploiement/cles/serveur.pub").is_file()


# Le test de restauration lit le port de la prod dans son env : un dépôt de code le rend sans bloc.
def test_test_de_restauration_sans_bloc_rendu(rendre):
    script = lire(rendre(**REPONSES_SERVEUR_CODE), "deploiement/tester-restauration.sh")
    assert "4310" not in script
    assert "4319" not in script
    gabarit = RACINE / (
        "template/{% if cible == 'serveur' %}deploiement{% endif %}"
        "/{% if sauvegardes %}tester-restauration.sh{% endif %}.jinja"
    )
    assert "bloc_ports" not in gabarit.read_text(encoding="utf-8")


@pytest.mark.parametrize("bloc", [4300, 4315, 5000])
def test_bloc_ports_invalide_refuse(rendre, bloc):
    with pytest.raises(Exception, match="bloc"):
        rendre(**{**REPONSES_SERVEUR, "bloc_ports": bloc})


# chemin_sante est interpolé entre guillemets dans lib.sh et dans les motifs de `case` du faux
# curl : un `$`, un `"`, un accent grave ou un `;` y serait du shell.
@pytest.mark.parametrize("chemin", ["/a$b", '/a"b', "/a`b", "/a;b", "/a b", "sante", ""])
def test_chemin_sante_invalide_refuse(rendre, chemin):
    with pytest.raises(Exception, match="chemin"):
        rendre(**{**REPONSES_SERVEUR, "chemin_sante": chemin})


@pytest.mark.parametrize("chemin", ["/api/sante", "/sante-1.2", "/a_b/C9"])
def test_chemin_sante_admis(rendre, chemin):
    rendu = rendre(**{**REPONSES_SERVEUR, "chemin_sante": chemin})
    assert yaml.safe_load(lire(rendu, ".copier-answers.yml"))["chemin_sante"] == chemin


def test_sous_domaine_vide_refuse(rendre):
    with pytest.raises(Exception, match="sous-domaine"):
        rendre(**{**REPONSES_SERVEUR, "sous_domaine": ""})


@pytest.mark.parametrize("sauvegardes", [True, False])
def test_arborescence(rendre, sauvegardes):
    rendu = rendre(**{**REPONSES_SERVEUR, "sauvegardes": sauvegardes})
    assert (rendu / ".sops.yaml").is_file()
    for chemin in (
        "cles/serveur.pub",
        "cles/hors-ligne.pub",
        "env/prod.env",
        "env/staging.env",
        "compose.yml",
        "projet.env",
        "compose.projet.yml",
        "secrets/prod.cles",
        "secrets/staging.cles",
    ):
        assert (rendu / "deploiement" / chemin).is_file(), chemin
    assert lire(rendu, "deploiement/cles/hors-ligne.pub").strip() == CLE_HORS_LIGNE_DE_TEST


def test_pas_de_deploiement_en_cible_aucune(rendre):
    rendu = rendre()
    assert not (rendu / "deploiement").exists()
    assert not (rendu / ".sops.yaml").exists()
    assert not (rendu / "docs/exploitation.md").exists()


def cles(rendu, chemin):
    lignes = lire(rendu, chemin).splitlines()
    return [ligne for ligne in lignes if ligne and not ligne.startswith("#")]


def test_cles_seme(rendre):
    avec = rendre(**REPONSES_SERVEUR)
    assert cles(avec, "deploiement/secrets/prod.cles") == ["HC_SONDE", "HC_SAUVEGARDE", "HC_TEST_RESTAURATION"]
    assert cles(avec, "deploiement/secrets/staging.cles") == ["HC_SONDE"]
    sans = rendre(**{**REPONSES_SERVEUR, "sauvegardes": False})
    assert cles(sans, "deploiement/secrets/prod.cles") == ["HC_SONDE"]
    assert cles(sans, "deploiement/secrets/staging.cles") == ["HC_SONDE"]


def test_projet_env(rendre):
    avec = lire(rendre(**REPONSES_SERVEUR), "deploiement/projet.env")
    assert "SAUVEGARDER=sauvegarder\n" in avec
    assert "VERIFIER=verifier\n" in avec
    # C0 : les deux clés du report sont facultatives : en commentaire, avec un exemple
    assert "#REPORTER=reporter\n" in avec
    assert "#REPORTER_SECTION=Reporter à la main\n" in avec
    # le comptage du test hebdomadaire l'est aussi, avec la forme de sa sortie
    assert "#COMPTER=compter\n" in avec
    assert '{"identite":"b1f0","nombres":{"comptes":3,"reponses":1200}}' in avec
    assert not re.search(r"^(REPORTER|COMPTER)", avec, flags=re.MULTILINE)
    sans = lire(rendre(**{**REPONSES_SERVEUR, "sauvegardes": False}), "deploiement/projet.env")
    assert "SAUVEGARDER" not in sans
    assert not re.search(r"^#?VERIFIER=", sans, flags=re.MULTILINE)
    assert "REPORTER" not in sans
    assert "COMPTER" not in sans


# Lot 12 (M-0006, § 5) : les deux commandes de l'instance, en commentaire, avec leur contrat et le
# dossier qui va avec chacune, dans chaque mode, avec ou sans sauvegardes.
@pytest.mark.parametrize("sauvegardes", [True, False])
@pytest.mark.parametrize(
    "reponses, config, contenu",
    [
        (REPONSES_SERVEUR_CODE, "`config/`", "`contenu/`"),
        (REPONSES_SERVEUR, "`instance/config/`", "`instance/contenu/`"),
    ],
    ids=["deux-depots", "un-depot"],
)
def test_projet_env_dit_les_commandes_de_l_instance(rendre, reponses, config, contenu, sauvegardes):
    texte = lire(rendre(**{**reponses, "sauvegardes": sauvegardes}), "deploiement/projet.env")
    assert "#VERIFIER_CONFIG=verifier-config\n" in texte
    assert "#VERIFIER_CONTENU=verifier-contenu\n" in texte
    assert "#STAGING_CONFIG=montee\n" in texte
    assert not re.search(r"^(VERIFIER_CON|STAGING_)", texte, flags=re.MULTILINE)
    plat = a_plat(" ".join(ligne.lstrip("#") for ligne in texte.splitlines()))
    for fragment in (
        config,
        contenu,
        "`<VERIFIER_CONFIG…> /config`",
        "en staging, avec STAGING_CONFIG seulement",
        "le staging sert l'exemple, sauf avec cette ligne",
        "`<VERIFIER_CONTENU…> /contenu`",
        "/en-service",
        "sans réseau",
        "lecture seule",
        "0 conforme, 2 non conforme, 64 usage, tout autre code refuse",
        # la règle des paires, comme M-0003 § 6 la dit
        (
            "Dès que le projet déclare une commande, un dossier présent sans sa commande, ou une "
            "commande sans son dossier, refuse le déploiement."
        ),
        "Sans aucune commande, le déploiement ne lit pas les dossiers.",
        "Un dossier qui ne porte que son README.md compte comme absent",
    ):
        assert fragment in plat, fragment
    assert "Un dossier sans sa commande" not in plat


# C0 : le crochet de restauration reste générique. Ni la base d'un projet, ni un projet, ni son
# registre dans la mécanique : seuls les exemples des docs parlent d'un registre de suppressions.
def test_crochet_reporter_generique(rendre):
    rendu = rendre(**REPONSES_SERVEUR)
    for chemin in (
        "deploiement/restaurer.sh",
        "deploiement/tester-restauration.sh",
        "deploiement/lib.sh",
        "deploiement/projet.env",
        "tests/deploiement/sauvegarde.bats",
        "tests/deploiement/doubles/docker",
    ):
        texte = lire(rendu, chemin)
        assert "REPORTER" in texte or chemin == "deploiement/lib.sh", chemin
        assert not re.search(r"sqlite|\bregistre\b|ancrage", texte, flags=re.IGNORECASE), chemin


def test_compose_projet(rendre):
    texte = lire(rendre(**REPONSES_SERVEUR), "deploiement/compose.projet.yml")
    assert yaml.safe_load(texte) == {"services": {"app": {}}}
    assert "mem_limit" in texte


def test_env_prod_et_staging(rendre):
    rendu = rendre(**{**REPONSES_SERVEUR, "bloc_ports": 4330})
    assert lire(rendu, "deploiement/env/prod.env").splitlines() == [
        "ESSAI_ENV=prod",
        "ESSAI_PROJET=essai",
        "ESSAI_PORT=4330",
        "ESSAI_URL_PUBLIQUE=https://essai.exemple.org",
        "ESSAI_CANAL=etiquette",
    ]
    assert lire(rendu, "deploiement/env/staging.env").splitlines() == [
        "ESSAI_ENV=staging",
        "ESSAI_PROJET=essai-staging",
        "ESSAI_PORT=4331",
        "ESSAI_URL_PUBLIQUE=https://essai-staging.exemple.org",
        "ESSAI_CANAL=main",
    ]


def test_prefixe_avec_tirets(rendre):
    rendu = rendre(**{**REPONSES_SERVEUR, "nom": "mon-projet", "sous_domaine": "mon-projet"})
    assert "MON_PROJET_ENV=prod" in lire(rendu, "deploiement/env/prod.env")


def test_reseau_du_tunnel(rendre):
    doc = yaml.safe_load(lire(rendre(**REPONSES_SERVEUR), "deploiement/compose.yml"))
    assert doc["networks"]["tunnel"] == {"external": True, "name": "tunnel-essai-${ESSAI_ENV}"}
    reseaux = doc["services"]["app"]["networks"]
    assert reseaux["tunnel"]["aliases"] == ["essai-${ESSAI_ENV}"]
    assert "default" in reseaux


@pytest.mark.parametrize("sauvegardes", [True, False])
def test_compose_app(rendre, sauvegardes):
    rendu = rendre(**{**REPONSES_SERVEUR, "sauvegardes": sauvegardes, "port_app": 8080})
    doc = yaml.safe_load(lire(rendu, "deploiement/compose.yml"))
    app = doc["services"]["app"]
    assert list(doc["services"]) == ["app"]
    assert app["image"] == "${ESSAI_IMAGE:?}"
    assert app["ports"] == ["127.0.0.1:${ESSAI_PORT:?}:8080"]
    assert ("${ESSAI_SAUVEGARDES:?}:/sauvegardes" in app["volumes"]) is sauvegardes
    assert "${ESSAI_DONNEES:?}:/donnees" in app["volumes"]


def test_en_tete_du_compose_decrit_l_appel_de_dc(rendre):
    # L'en-tête donne l'appel que fait `dc` (lib.sh) : les deux fichiers, et le compose.env écrit
    # par le déploiement, pas un fichier de deploiement/env/.
    texte = lire(rendre(**REPONSES_SERVEUR), "deploiement/compose.yml")
    commentaires = itertools.takewhile(lambda ligne: ligne.startswith("#"), texte.splitlines())
    # Sans les « # » ni les « \ » de fin de ligne : l'appel peut tenir sur plusieurs lignes.
    entete = a_plat(" ".join(ligne.lstrip("#").rstrip("\\ ") for ligne in commentaires))
    appel = (
        "docker compose -p <projet> -f <clone>/deploiement/compose.yml"
        " -f <clone>/deploiement/compose.projet.yml --env-file <état>/compose.env"
    )
    assert appel in entete, entete
    assert "~/.local/state/essai/<env>" in entete
    assert "--env-file deploiement/env/" not in entete
    # Lot 12 : les montages de l'instantané, que `dc` ajoute d'après compose.env.
    assert "`dc` ajoute après eux -f <clone>/deploiement/compose.config.yml" in entete, entete
    assert "-f <clone>/deploiement/compose.contenu.yml" in entete, entete
    # Lot 19 : le relais de la marque du staging, sur la seule ligne que le staging écrit.
    assert (
        "quand compose.env porte ESSAI_RELAIS (en staging seulement),"
        " -f <clone>/deploiement/compose.marque.yml : le relais de la marque du staging"
    ) in entete, entete


# Lot 12 (M-0006, § 5) : les montages de l'instantané, gérés, chacun en lecture seule sur son point
# de montage, d'après le chemin que compose.env leur donne.
@pytest.mark.parametrize(
    "reponses", [REPONSES_SERVEUR_CODE, REPONSES_SERVEUR], ids=["deux-depots", "un-depot"]
)
def test_compose_de_montage(rendre, reponses):
    rendu = rendre(**reponses)
    for nom in ("config", "contenu"):
        doc = yaml.safe_load(lire(rendu, f"deploiement/compose.{nom}.yml"))
        assert doc == {"services": {"app": {"volumes": [f"${{ESSAI_{nom.upper()}:?}}:/{nom}:ro"]}}}
    copier_yml = yaml.safe_load((RACINE / "copier.yml").read_text(encoding="utf-8"))
    for nom in ("config", "contenu"):
        assert f"deploiement/compose.{nom}.yml" not in copier_yml["_skip_if_exists"]


class ChargeurCompose(yaml.SafeLoader):
    """Le YAML de Compose : `!reset` et `!override` (Compose 2.24.4) se lisent en
    `(étiquette, valeur)`, pour que le test voie l'étiquette, et pas seulement la valeur."""


def _etiquetee(chargeur, noeud):
    if isinstance(noeud, yaml.SequenceNode):
        valeur = chargeur.construct_sequence(noeud, deep=True)
    elif isinstance(noeud, yaml.MappingNode):
        valeur = chargeur.construct_mapping(noeud, deep=True)
    else:
        valeur = chargeur.construct_scalar(noeud)
    return (noeud.tag, valeur)


for _etiquette in ("!reset", "!override"):
    ChargeurCompose.add_constructor(_etiquette, _etiquetee)


# Lot 19 (§ 3.1, § 3.6, § 3.8) : le relais de la marque du staging, entre le tunnel et `app`. `dc`
# n'ajoute ce fichier, géré, que quand compose.env porte ESSAI_RELAIS. Chaque clé se lit sur l'arbre
# YAML, et non sur le texte. Le préfixe est celui des réponses de test ; le port, celui de
# l'application, par défaut (3000) ou un autre (8123), pour qu'un port écrit en dur se voie.
@pytest.mark.parametrize("port", [None, 8123], ids=["port-par-defaut", "port-8123"])
def test_compose_marque_rendu(rendre, port):
    reponses = {**REPONSES_SERVEUR} if port is None else {**REPONSES_SERVEUR, "port_app": port}
    port = port or 3000
    rendu = rendre(**reponses)
    texte = lire(rendu, "deploiement/compose.marque.yml")
    doc = yaml.load(texte, Loader=ChargeurCompose)
    assert list(doc) == ["services"]
    assert list(doc["services"]) == ["app", "marque"]
    # `app` perd son port publié et le réseau du tunnel, son alias avec lui.
    assert doc["services"]["app"] == {
        "ports": ("!reset", []),
        "networks": ("!override", {"default": {}}),
    }
    marque = doc["services"]["marque"]
    # Ces clés, exactement : ni `privileged`, ni `network_mode`, ni rien d'autre.
    assert set(marque) == {
        "image",
        "command",
        "init",
        "environment",
        "labels",
        "volumes",
        "depends_on",
        "ports",
        "networks",
        "healthcheck",
        "read_only",
        "tmpfs",
        "cap_drop",
        "security_opt",
        "user",
        "mem_limit",
        "restart",
        "logging",
    }
    assert marque["image"] == (
        "python:3.12-alpine@sha256:c5ba3deef00c7758561a0f03c26f44f10589263d40e732b8748e0d1f38f6dd89"
    )
    assert marque["command"] == ["python", "-B", "-I", "/marque/marque.py"]
    assert marque["init"] is True
    assert marque["environment"] == {
        "MARQUE_ENV": "${ESSAI_ENV:?}",
        "MARQUE_AMONT": f"http://app:{port}",
        "MARQUE_PORT": f"{port}",
    }
    # L'empreinte du script : un script changé recrée le relais au `up` suivant.
    assert marque["labels"] == {"modele.marque.empreinte": "${ESSAI_RELAIS:?}"}
    assert marque["volumes"] == [
        {
            "type": "bind",
            "source": "../scripts/modele/marque.py",
            "target": "/marque/marque.py",
            "read_only": True,
            "bind": {"create_host_path": False},
        }
    ]
    assert marque["depends_on"] == ["app"]
    assert marque["ports"] == [f"127.0.0.1:${{ESSAI_PORT:?}}:{port}"]
    assert marque["networks"] == {"default": {}, "tunnel": {"aliases": ["essai-${ESSAI_ENV}"]}}
    assert marque["healthcheck"] == {
        "test": [
            "CMD",
            "python",
            "-c",
            (
                "import urllib.request; urllib.request.urlopen("
                f"'http://127.0.0.1:{port}/.marque/sante', timeout=3)"
            ),
        ],
        "interval": "5s",
        "timeout": "3s",
        "retries": 3,
        "start_period": "10s",
        "start_interval": "1s",
    }
    # Les protections d'`app` (compose.yml), et 128 Mo de mémoire.
    assert marque["read_only"] is True
    assert marque["tmpfs"] == ["/tmp"]
    assert marque["cap_drop"] == ["ALL"]
    assert marque["security_opt"] == ["no-new-privileges:true"]
    assert marque["user"] == "1000:1000"
    assert marque["mem_limit"] == "128m"
    assert marque["restart"] == "unless-stopped"
    assert marque["logging"] == {
        "driver": "json-file",
        "options": {"max-size": "5m", "max-file": "3"},
    }
    app = yaml.safe_load(lire(rendu, "deploiement/compose.yml"))["services"]["app"]
    for cle in ("read_only", "tmpfs", "cap_drop", "security_opt", "user", "restart", "logging"):
        assert marque[cle] == app[cle], cle
    copier_yml = yaml.safe_load((RACINE / "copier.yml").read_text(encoding="utf-8"))
    assert "deploiement/compose.marque.yml" not in copier_yml["_skip_if_exists"]
    # Sous un autre port, le défaut ne paraît nulle part.
    if port != 3000:
        assert "3000" not in texte


# Lot 19 (§ 3.8) : l'image du relais est épinglée par l'empreinte de son index.
def test_image_du_relais_epinglee(rendre):
    texte = lire(rendre(**REPONSES_SERVEUR), "deploiement/compose.marque.yml")
    images = re.findall(r"^\s*image: (.*)$", texte, flags=re.MULTILINE)
    assert len(images) == 1, images
    assert re.fullmatch(r"python:3\.12-alpine@sha256:[0-9a-f]{64}", images[0]), images[0]


# Lot 19 (§ 3.8) : le relais, sans Jinja, n'est rendu qu'en cible `serveur`, tel quel.
def test_relais_rendu_en_cible_serveur_seulement(rendre):
    modele = RACINE / "template/scripts/modele/{% if cible == 'serveur' %}marque.py{% endif %}"
    for reponses in (REPONSES_SERVEUR, REPONSES_SERVEUR_CODE):
        rendu = rendre(**reponses)
        assert (rendu / "scripts/modele/marque.py").read_bytes() == modele.read_bytes()
    for reponses in ({}, REPONSES_DONNEES_SERVEUR):
        rendu = rendre(**reponses)
        assert not (rendu / "scripts/modele/marque.py").exists()
        assert not (rendu / "deploiement/compose.marque.yml").exists()


# Lot 12 (M-0006, § 6) : les chemins de l'instance sont définis dans lib.sh seulement, d'après le
# mode ; aucun script n'écrit en dur un chemin de l'env, des secrets, des clés ou de l'instance. La
# sauvegarde lit la clé hors ligne dans le clone des données.
@pytest.mark.parametrize(
    "reponses", [REPONSES_SERVEUR_CODE, REPONSES_SERVEUR], ids=["deux-depots", "un-depot"]
)
def test_chemins_de_l_instance_dans_lib_seulement(rendre, reponses):
    rendu = rendre(**reponses)
    definition = re.compile(r"^\s*(SOUS_DOSSIER_[A-Z]+)=", re.MULTILINE)
    en_dur = re.compile(r"CLONE(?:_DONNEES)?\}?/(?:deploiement/(?:env|secrets|cles)|instance)\b")
    noms = {f"SOUS_DOSSIER_{n}" for n in ("ENV", "SECRETS", "CLES", "CONFIG", "CONTENU")}
    for chemin in sorted((rendu / "deploiement").rglob("*.sh")):
        texte = chemin.read_text(encoding="utf-8")
        assert not en_dur.search(texte), chemin
        attendus = noms if chemin.name == "lib.sh" else set()
        assert set(definition.findall(texte)) == attendus, chemin
    sauvegarde = lire(rendu, "deploiement/sauvegarder.sh")
    assert 'local cle="$ESSAI_CLONE_DONNEES/$SOUS_DOSSIER_CLES/hors-ligne.pub"' in sauvegarde


def test_sonde_suit_la_branche_principale(rendre):
    """R22 : le canal `main` du staging suit la branche principale ; l'image reste `:main`."""
    rendu = rendre(**{**REPONSES_SERVEUR, "branche_principale": "principal"})
    sonde = lire(rendu, "deploiement/sonder.sh")
    assert 'git -C "$clone" fetch origin principal 9>&-' in sonde
    assert 'git -C "$clone" merge --ff-only origin/principal' in sonde
    assert 'anomalie "git fetch origin principal impossible"' in sonde
    assert 'anomalie "git merge --ff-only origin/principal impossible"' in sonde
    assert "`git fetch origin principal`, `git merge --ff-only origin/principal`" in sonde
    assert "origin/main" not in sonde
    assert "origin main" not in sonde
    # le canal et l'étiquette d'image ne changent pas : la CI publie toujours :main
    assert lire(rendu, "deploiement/env/staging.env").splitlines()[-1] == "ESSAI_CANAL=main"
    assert "    main)\n" in sonde
    assert "image :main" in sonde
    # le banc bats du rendu attend les appels sur cette branche
    bats = lire(rendu, "tests/deploiement/sonder.bats")
    assert '"git -C $CLONE fetch origin principal"' in bats
    assert '"git -C $CLONE merge --ff-only origin/principal"' in bats


# Lot 9 : le dépôt GHCR du projet est défini une seule fois, dans lib.sh, et la sonde comme le
# ménage des images s'en servent. Seule une ligne qui commence par `DEPOT_IMAGE=` le définit :
# l'usage et les commentaires citent la variable de test, `ESSAI_DEPOT_IMAGE=…`.
def test_depot_image_defini_une_seule_fois(rendre):
    rendu = rendre(**REPONSES_SERVEUR)
    definition = re.compile(r"^DEPOT_IMAGE=.*$", re.MULTILINE)
    assert definition.findall(lire(rendu, "deploiement/lib.sh")) == ["DEPOT_IMAGE=ghcr.io/edouardzemb/essai"]
    for chemin in ("deploiement/sonder.sh", "deploiement/nettoyer-images.sh"):
        texte = lire(rendu, chemin)
        assert not definition.search(texte), chemin
        assert "$DEPOT_IMAGE" in texte, chemin
    for chemin in sorted((rendu / "deploiement").rglob("*.sh")):
        if chemin.name != "lib.sh":
            assert not definition.search(chemin.read_text(encoding="utf-8")), chemin


# Lot 9 (R13) : la forme de l'état et sa lecture sont définies une seule fois, dans lib.sh.
# deployer.sh, qui écrit l'état, nettoyer-images.sh et lire_deploye, qui le relisent, s'en
# servent : une forme nouvelle que deployer.sh accepterait vaudrait aussi pour le ménage, qui ne
# s'annulerait pas, en silence, à chaque passage. Ni copie des motifs, ni motif en ligne.
@pytest.mark.parametrize("sauvegardes", [True, False])
def test_motifs_de_l_etat_definis_une_seule_fois(rendre, sauvegardes):
    rendu = rendre(**{**REPONSES_SERVEUR, "sauvegardes": sauvegardes})
    definitions = {
        "MOTIF_REFERENCE": re.compile(r"^MOTIF_REFERENCE=", re.MULTILINE),
        "MOTIF_VERSION": re.compile(r"^MOTIF_VERSION=", re.MULTILINE),
        "MOTIF_COMMIT": re.compile(r"^MOTIF_COMMIT=", re.MULTILINE),
        "MOTIF_SHA": re.compile(r"^MOTIF_SHA=", re.MULTILINE),
        "lire_version": re.compile(r"^\s*(?:function\s+)?lire_version\s*\(\)", re.MULTILINE),
        # le motif de la référence en toutes lettres, en ligne comme dans une définition
        "motif en ligne": re.compile(re.escape("[a-z0-9][a-z0-9._/:-]*@sha256:[0-9a-f]{64}")),
    }
    # Le sha de 40 caractères en toutes lettres : dans MOTIF_COMMIT et MOTIF_SHA seulement.
    sha_en_ligne = re.compile(re.escape("[0-9a-f]{40}"))
    trouvees = {nom: [] for nom in definitions}
    shas = []
    for chemin in sorted((rendu / "deploiement").rglob("*.sh")):
        texte = chemin.read_text(encoding="utf-8")
        for nom, motif in definitions.items():
            trouvees[nom] += [chemin.name] * len(motif.findall(texte))
        shas += [chemin.name] * len(sha_en_ligne.findall(texte))
    assert trouvees == {nom: ["lib.sh"] for nom in definitions}
    assert shas == ["lib.sh", "lib.sh"]
    lib = lire(rendu, "deploiement/lib.sh")
    assert '[[ "$DEPLOYE_IMAGE" =~ $MOTIF_REFERENCE ]]' in lib
    assert "MOTIF_COMMIT='^([0-9a-f]{40}|-)$'" in lib
    assert "MOTIF_SHA='^[0-9a-f]{40}$'" in lib
    for chemin, attendu in (
        ("deploiement/deployer.sh", '[[ "${reste%%/*}" =~ $MOTIF_SHA ]]'),
        ("deploiement/sonder.sh", '[[ "$commit" =~ $MOTIF_SHA ]]'),
        ("deploiement/ci/verifier-image.sh", '[[ "$revision" =~ $MOTIF_SHA ]]'),
    ):
        assert attendu in lire(rendu, chemin), chemin
    for chemin in ("deploiement/deployer.sh", "deploiement/nettoyer-images.sh"):
        texte = lire(rendu, chemin)
        assert "$MOTIF_REFERENCE" in texte, chemin
        assert re.search(r"^\s*(?:if )?lire_version ", texte, re.MULTILINE), chemin
    assert "$MOTIF_VERSION" in lire(rendu, "deploiement/deployer.sh")


def commentaire_de(texte, fonction):
    """Le commentaire qui précède `<fonction>() {`, ses lignes sans « # », mises à plat."""
    lignes = texte.split(f"\n{fonction}() {{", 1)[0].splitlines()
    bloc = []
    for ligne in reversed(lignes):
        if not ligne.startswith("#"):
            break
        bloc.insert(0, ligne.lstrip("#").strip())
    return " ".join(" ".join(bloc).split())


# Le ménage des images lit l'état en couple : le commentaire de lire_etat dit la forme qu'écrit
# deployer.sh (M-0004, § 8), et que seule l'image compte.
def test_lire_etat_du_menage_dit_le_couple(rendre):
    commentaire = commentaire_de(
        lire(rendre(**REPONSES_SERVEUR_CODE), "deploiement/nettoyer-images.sh"), "lire_etat"
    )
    for fragment in (
        "deploye et precedent (« <image@sha256:…> <version> <commit|-> », par lire_version",
        "echec (« <image@sha256:…> <commit|-> », dont seul le premier champ est lu)",
        "Seule l'image compte : la version et le commit de données ne gardent aucune image.",
    ):
        assert fragment in commentaire, fragment
    assert '("<image@sha256:…> <version>"' not in commentaire


# Review Focus 2 du lot 12 (M-0004, amendé) : un retour par une étiquette du code vers une version
# d'avant la v0.7.0 relit l'état que la v0.7.0 écrit. deploye et precedent y ont un troisième champ,
# le commit de données, et echec un second : les scripts de la v0.6.0 n'en lisent que les premiers,
# lib.sh (lire_version, lire_deploye), sonder.sh (deploye, echec) et nettoyer-images.sh (lire_etat).
# Le rendu de la v0.6.0 porte de vraies clés publiques : aucun de ses fichiers n'est imprimé ni
# comparé comme du texte ; seule la sortie des lectures, faite des valeurs du test, l'est.
LECTURE_D_ECHEC = re.compile(
    r'^\s*(\{ read -r en_echec _ \|\| true; \} <"\$etat/echec")$', re.MULTILINE
)
LECTURE_DE_DEPLOYE = re.compile(
    r'^\s*(\{ read -r deployee version_deployee _ \|\| true; \} <"\$etat/deploye")$',
    re.MULTILINE,
)
# nettoyer-images.sh lit deploye et precedent par lire_version, echec par `read -r image _`.
LIRE_ETAT = re.compile(r"^(lire_etat\(\) \{\n.*?\n\})$", re.MULTILINE | re.DOTALL)


def test_un_couple_se_lit_par_les_scripts_de_la_v0_6_0(tmp_path):
    reponses = {
        cle: valeur for cle, valeur in REPONSES_SERVEUR.items() if not cle.startswith("cle_")
    }
    rendu = tmp_path / "v0.6.0"
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", category=copier.errors.DirtyLocalWarning)
        copier.run_copy(
            str(RACINE), rendu, data=reponses, vcs_ref="v0.6.0", defaults=True, quiet=True
        )
    image = "ghcr.io/exemple/essai@sha256:" + "1" * 64
    precedente = "ghcr.io/exemple/essai@sha256:" + "2" * 64
    commit = "0123456789abcdef0123456789abcdef01234567"
    etat = tmp_path / "etat"
    etat.mkdir()
    for nom, ligne in (
        ("deploye", f"{image} 0.2.0 {commit}"),
        ("precedent", f"{precedente} 0.1.0 -"),
        ("echec", f"{image} {commit}"),
    ):
        (etat / nom).write_text(ligne + "\n", encoding="utf-8", newline="\n")
    sonder = (rendu / "deploiement/sonder.sh").read_text(encoding="utf-8")
    lecture = LECTURE_D_ECHEC.search(sonder)
    assert lecture is not None, "sonder.sh de la v0.6.0 ne lit plus echec par read -r en_echec _"
    lecture_deploye = LECTURE_DE_DEPLOYE.search(sonder)
    assert lecture_deploye is not None, "sonder.sh de la v0.6.0 ne lit plus deploye par read -r"
    nettoyer = (rendu / "deploiement/nettoyer-images.sh").read_text(encoding="utf-8")
    lire_etat = LIRE_ETAT.search(nettoyer)
    assert lire_etat is not None, "nettoyer-images.sh de la v0.6.0 n'a plus lire_etat"
    script = "\n".join(
        (
            "set -euo pipefail",
            ". deploiement/lib.sh",
            'ESSAI_ETAT="$1"',
            'lire_version "$ESSAI_ETAT/deploye"',
            'echo "deploye $IMAGE_LUE $VERSION_LUE"',
            'lire_version "$ESSAI_ETAT/precedent"',
            'echo "precedent $IMAGE_LUE $VERSION_LUE"',
            "lire_deploye",
            'echo "lire_deploye $DEPLOYE_IMAGE $DEPLOYE_VERSION"',
            'etat="$ESSAI_ETAT" en_echec=""',
            lecture.group(1),
            'echo "echec $en_echec"',
            'deployee="" version_deployee=""',
            lecture_deploye.group(1),
            'echo "sonder $deployee $version_deployee"',
            "declare -A NOMMEE=()",
            'annuler() { echo "annuler $*"; exit 1; }',
            lire_etat.group(1),
            'lire_etat "$ESSAI_ETAT"',
            'printf "nettoyer %s\\n" "${!NOMMEE[@]}" | sort',
        )
    )
    r = subprocess.run(
        [trouver_bash(), "--noprofile", "--norc", "-c", script, "bash", etat.as_posix()],
        cwd=rendu,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert r.returncode == 0, r.stderr
    assert r.stdout.splitlines() == [
        f"deploye {image} 0.2.0",
        f"precedent {precedente} 0.1.0",
        f"lire_deploye {image} 0.2.0",
        f"echec {image}",
        f"sonder {image} 0.2.0",
        f"nettoyer {image}",
        f"nettoyer {precedente}",
    ]


# Lot 12 (M-0006, § 6) : l'en-tête et les messages de deployer.sh disent où est l'env de
# l'environnement dans chaque mode, et son usage dit le couple, l'option --commit-donnees.
@pytest.mark.parametrize(
    "reponses, env",
    [
        (REPONSES_SERVEUR_CODE, "env/<env>.env du clone des données"),
        (REPONSES_SERVEUR, "deploiement/env/<env>.env"),
    ],
    ids=["deux-depots", "un-depot"],
)
def test_deployer_dit_l_env_de_son_mode_et_le_couple(rendre, reponses, env):
    texte = lire(rendre(**reponses), "deploiement/deployer.sh")
    entete = "\n".join(en_tete(texte))
    assert env in entete
    if reponses["nature"] == "code":
        assert "deploiement/env/" not in texte
    synopsis = "bash deploiement/deployer.sh <prod|staging> <image@sha256:…> <version>"
    options = "[--commit-donnees <sha>] [--donnees-neuves]"
    assert f"#   {synopsis} {options}" in entete
    assert f'"usage : {synopsis} {options} | ' in texte


# La copie du journal (modele-projet#133) nomme chaque copie par la version du conteneur, lue dans
# son environnement, qui porte aussi les secrets que compose.projet.yml lui passe : le format de
# l'inspection n'en extrait que la variable <préfixe>VERSION. Dans le gabarit, il s'écrit sous
# {% raw %}, le préfixe hors du bloc : le rendu porte le format entier, avec le préfixe du projet,
# sans les balises, et aucune forme qui lirait tout l'environnement.
@pytest.mark.parametrize(
    "reponses, prefixe",
    [
        (REPONSES_SERVEUR, "ESSAI_"),
        ({**REPONSES_SERVEUR_CODE, "nom": "mon-essai"}, "MON_ESSAI_"),
    ],
    ids=["un-depot", "deux-depots"],
)
def test_deployer_lit_la_seule_version(rendre, reponses, prefixe):
    texte = lire(rendre(**reponses), "deploiement/deployer.sh")
    format_version = (
        f'{{{{range .Config.Env}}}}{{{{if eq (index (split . "=") 0) "{prefixe}VERSION"}}}}'
        '{{index (split . "=") 1}}{{end}}{{end}}'
    )
    assert f"FORMAT_VERSION='{format_version}'" in texte
    assert "{{range .Config.Env}}" in texte
    assert f'"{prefixe}VERSION"' in texte
    assert 'docker container inspect --format "$FORMAT_VERSION" "$1" 2>/dev/null' in texte
    for interdit in (
        "{% raw %}",
        "{% endraw %}",
        "{{json .Config}}",
        "{{.Config.Env}}",
        "{{json .Config.Env}}",
    ):
        assert interdit not in texte, interdit


# Les scripts de deploiement/ sont enregistrés exécutables (100755), comme deployer.sh : un projet
# né du modèle les reçoit ainsi, quel que soit le poste qui l'a créé.
def test_scripts_de_deploiement_executables_dans_l_index():
    dossier = "template/{% if cible == 'serveur' %}deploiement{% endif %}"
    sortie = subprocess.run(
        ["git", "ls-files", "-s", "-z", "--", dossier],
        cwd=RACINE,
        capture_output=True,
        check=True,
    ).stdout.decode("utf-8")
    modes = {}
    for entree in filter(None, sortie.split("\0")):
        infos, chemin = entree.split("\t", 1)
        nom = re.sub(r"\{%.*?%\}", "", chemin.rsplit("/", 1)[-1])
        if nom.endswith(".sh.jinja"):
            modes[nom] = infos.split()[0]
    assert {"deployer.sh.jinja", "lib.sh.jinja", "nettoyer-images.sh.jinja"} <= set(modes), modes
    assert {nom: mode for nom, mode in modes.items() if mode != "100755"} == {}


def test_pas_de_cloudflared(rendre):
    rendu = rendre(**REPONSES_SERVEUR)
    for chemin in fichiers_texte(rendu):
        texte = chemin.read_text(encoding="utf-8")
        assert "cloudflared" not in texte, chemin
        assert "TUNNEL_TOKEN" not in texte, chemin


def test_sops_yaml_destinataires(rendre):
    rendu = rendre(**REPONSES_SERVEUR)
    texte = lire(rendu, ".sops.yaml")
    cles_pub = {lire(rendu, f"deploiement/cles/{n}.pub").strip() for n in ("serveur", "hors-ligne")}
    assert cles_pub == {CLE_SERVEUR_DE_TEST, CLE_HORS_LIGNE_DE_TEST}
    assert set(re.findall(r"age1[0-9a-z]{58}", texte)) == cles_pub
    (regle,) = yaml.safe_load(texte)["creation_rules"]
    assert regle["path_regex"] == r"^deploiement[\\/]secrets[\\/][a-z]+\.env\.enc$"
    assert re.search(regle["path_regex"], "deploiement/secrets/prod.env.enc")
    assert re.search(regle["path_regex"], "deploiement\\secrets\\prod.env.enc")
    assert not re.search(regle["path_regex"], "deploiement/secrets/x/prod.env.enc")
    assert r"[\\/]" in texte.split("creation_rules")[0], "le commentaire doit dire pourquoi [\\/]"


def charger_reglages(rendu):
    spec = importlib.util.spec_from_file_location("reglages_rendu", rendu / "scripts/modele/reglages.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_secrets_exiges_rendus(rendre):
    avec = charger_reglages(rendre(**REPONSES_SERVEUR))
    assert avec.SECRETS_EXIGES == {
        "deploiement/secrets/prod.cles": ["HC_SONDE", "HC_SAUVEGARDE", "HC_TEST_RESTAURATION"],
        "deploiement/secrets/staging.cles": ["HC_SONDE"],
    }
    sans = charger_reglages(rendre(**{**REPONSES_SERVEUR, "sauvegardes": False}))
    assert sans.SECRETS_EXIGES == {
        "deploiement/secrets/prod.cles": ["HC_SONDE"],
        "deploiement/secrets/staging.cles": ["HC_SONDE"],
    }
    assert charger_reglages(rendre()).SECRETS_EXIGES == {}


# Le runbook (semé) : les sections génériques de celui d'`ancrage`. Sans sauvegardes, il n'y a
# rien à restaurer ni d'exercice trimestriel. « Débloquer un déploiement » est toujours là : les
# données d'un couple peuvent bloquer un déploiement, avec ou sans sauvegardes (lot 12).
SECTIONS_EXPLOITATION = [
    "Ce qui tourne",
    "La marque du staging",
    "La mise en service",
    "Mettre en ligne",
    "Revenir en arrière",
    "Les images",
    "Débloquer un déploiement",
    "Restaurer",
    "Exercice trimestriel",
    "Secrets",
    "Échéances",
    "Unités",
    "Tout arrêter",
]
SECTIONS_DES_SAUVEGARDES = ("Restaurer", "Exercice trimestriel")


def section(texte, titre):
    return texte.split(f"\n## {titre}\n", 1)[1].split("\n## ", 1)[0]


@pytest.mark.parametrize("sauvegardes", [True, False])
def test_exploitation_dit_le_menage(rendre, sauvegardes):
    rendu = rendre(**{**REPONSES_SERVEUR, "sauvegardes": sauvegardes})
    images = section(lire(rendu, "docs/exploitation.md"), "Les images")
    assert "bash ~/essai/deploiement/nettoyer-images.sh prod" in images
    assert "les 3 plus récentes" in images
    # R5 : le retrait des images à plusieurs étiquettes, sans jamais -f
    assert "docker image rm <dépôt>:<étiquette>" in images
    assert "jamais `-f`" in images
    m0004 = lire(rendu, "docs/modele/decisions/M-0004-chaine-de-livraison.md")
    assert "nettoyer-images.sh" in m0004
    # Sauté dès que l'autre environnement tient son verrou : sa sonde à chaque passage, et la
    # sauvegarde ou la restauration de la prod, dans le seul rendu qui en a.
    plat = a_plat(images)
    assert "un passage de sa sonde" in plat
    assert ("une sauvegarde ou une restauration" in plat) is sauvegardes
    # Où lire un ménage sauté, annulé ou en échec : le journal de l'unité de la sonde, et le bilan.
    assert "journalctl --user -u essai-sonde-prod" in plat
    assert "`essai-sonde-staging`" in plat
    assert "`ménage des images : <n> retirées, <n> gardées (…)`" in plat
    assert "`ménage des images sauté : …`" in plat
    # R15 : le ménage suppose le magasin d'images classique ; containerd n'est pas vérifié.
    assert "magasin classique" in plat
    assert "Son comportement avec le magasin containerd n'est pas vérifié." in plat


@pytest.mark.parametrize("sauvegardes", [True, False])
def test_exploitation_dit_les_copies_du_journal(rendre, sauvegardes):
    texte = lire(rendre(**{**REPONSES_SERVEUR, "sauvegardes": sauvegardes}), "docs/exploitation.md")
    plat = a_plat(texte)
    for fragment in (
        "journal du conteneur en service",
        "15 Mo",
        "plafond du compose géré ; en staging, `essai-staging-app-1`",
        "`ls ~/.local/state/essai/prod/journaux/` liste les 5 dernières copies",
        (
            "en échec, il en fait deux quand une version était en service : celle de l'ancien"
            " conteneur, puis celle de la version en échec, ou une deuxième copie de l'ancien si le"
            " `up` ne l'a pas remplacé (aucune quand les deux tombent dans la même seconde : le nom"
            " est pris)"
        ),
        (
            "Un premier déploiement en échec ne copie pas son propre conteneur : celui qu'il a pu"
            " créer reste arrêté, `docker logs` le lit encore, et le déploiement suivant le copie"
        ),
        "Chaque copie, ou la cause d'une copie manquée, est dite au journal du déploiement",
        "celui de l'unité de la sonde",
        "Aucune durée n'est garantie",
        "2>&1 | grep",
    ):
        assert fragment in plat, fragment
    assert "sans copie" in a_plat(section(texte, "Tout arrêter"))


def test_methode_dit_la_marque_du_staging():
    texte = (RACINE / "template/docs/modele/methode.md").read_text(encoding="utf-8")
    plat = a_plat(texte)
    for fragment in (
        "**La marque du staging.**",
        "scripts/modele/marque.py",
        "deploiement/compose.marque.yml",
        "Un projet ne fournit rien",
        "de 1024 px au plus",
        ("Une politique de sécurité du contenu qui n'admet pas une feuille de la même origine"
        " (`style-src 'self'`) bloque le bandeau, sans un mot : celle du projet doit l'admettre"),
        "/.marque/",
        "la santé du staging passe par lui",
        # B-1 : ce que le relais retire au projet, et le nom réservé.
        ("`compose.marque.yml` retire à `app` tout port et tout réseau que le projet lui ajoute,"
        " alias compris, et un service `marque` du projet se fond avec le relais : le nom `marque`"
        " est donc réservé"),
    ):
        assert fragment in plat, fragment
    # Le paragraphe neuf tient en 100 colonnes (d'autres lignes de la méthode, tableaux compris, non).
    paragraphe = texte.split("**La marque du staging.**", 1)[1].split(chr(10) * 2, 1)[0]
    assert [l for l in paragraphe.splitlines() if len(l) > 100] == []


@pytest.mark.parametrize("sauvegardes", [True, False])
def test_exploitation_dit_la_marque_du_staging(rendre, sauvegardes):
    texte = lire(rendre(**{**REPONSES_SERVEUR, "sauvegardes": sauvegardes}), "docs/exploitation.md")
    marque = a_plat(section(texte, "La marque du staging"))
    for fragment in (
        "La prod n'en porte jamais aucun",
        "ESSAI_RELAIS",
        "docker logs essai-staging-marque-1",
        ("garde sa page en cache : effacer les données du site du staging. Accepter la mise à jour"
        " qu'elle propose ne suffit pas toujours : un précache ne retélécharge que ce dont la"
        " révision change, souvent pas le manifeste ni les icônes"),
        # K-1 : l'effacement peut toucher la prod, sous le même domaine.
        ("Chrome peut effacer avec elles celles de la prod, sous le même domaine : faire d'abord"
        " synchroniser ce que la prod garde hors ligne, et ne pas confirmer si l'écran"
        " d'effacement nomme le domaine commun ou la prod"),
        "la retirer, puis la réinstaller",
        "répond 501",
        "reçoit 400 en staging",
        "n'est éprouvé par aucun test",
        # C-6 : la politique de sécurité du contenu et le cache d'avant le relais.
        ("une politique de sécurité du contenu qui n'admet pas une feuille de la même origine"
        " (`'self'`, dans `style-src` ou, à défaut, dans `default-src`) bloque la feuille du"
        " bandeau, sans un mot"),
        ("une page ou un manifeste mis en cache avant le relais, et encore frais, se montre sans"
        " marque jusqu'à son expiration"),
        # S-4 : les autres limites sont dans la docstring du relais.
        "les autres limites, plus techniques, sont dans la docstring de `scripts/modele/marque.py`",
        # S-5 : la version et l'échec que désigne le retour automatique.
        ("si le premier déploiement du staging par le `deployer.sh` de la `v0.14.0` du modèle"
        " échoue, le retour automatique qui le suit sert le staging sans marque"),
        # S-6 et B-2 : l'image du relais, Docker Hub, le couple en échec, le ménage.
        "L'image du relais, `python:3.12-alpine`, vient de Docker Hub",
        ("si ce tirage échoue, le `up` échoue, le couple est mis en échec et la sonde ne le"
        " retente pas. Le couple se rejoue à la main (« Débloquer un déploiement », « Un couple en"
        " échec ne se rejoue qu'à la main »), ou la fusion suivante fait un couple neuf, que la sonde"
        " déploie : son `up` tire de nouveau l'image, et efface la marque d'échec s'il réussit"),
        ("une cible qui ne commence pas par une seule `/`, `//…` compris, ou qui porte un octet hors"
        " de 0x21-0x7E : une espace, un contrôle, un caractère non ASCII) reçoit 400 en staging"),
        "Le ménage des images ne la retire jamais",
        # B-1 : ce que le relais retire au projet.
        ("`compose.marque.yml` retire à `app` tout port et tout réseau que `compose.projet.yml` lui"
        " ajoute, alias compris"),
        "un service `marque` de `compose.projet.yml` se fond avec le relais",
        # B-4 : le journal du relais.
        ("Le relais est recréé avec `app`, à chaque déploiement d'un couple neuf et à chaque retour :"
        " il perd alors ce journal, et les copies du journal (« Copies du journal », dans « Ce qui"
        " tourne ») ne gardent que celui d'`app`"),
    ):
        assert fragment in marque, fragment
    # T-1 : le fichier est semé, il ne renvoie à aucun lot du modèle.
    assert "lot 18" not in marque
    tableau = a_plat(section(texte, "Ce qui tourne"))
    assert "| Marque | aucune | le relais `essai-staging-marque-1` (« La marque du staging ») |" in (
        tableau
    )
    assert "staging/compose.env down --remove-orphans" in section(texte, "Tout arrêter")
    # Le geste de l'environnement bloqué n'existe que dans le rendu qui a des sauvegardes.
    debloquer = a_plat(section(texte, "Débloquer un déploiement"))
    assert ("quand `compose.env` porte `ESSAI_RELAIS`, en staging" in debloquer) is sauvegardes
    assert ("compose.marque.yml" in debloquer) is sauvegardes
    # S-3 et B-5 : le refus du script du relais, après le verrou, `--retour` compris, et le geste.
    for fragment in (
        ("En staging, après le verrou et sans rien changer, `deployer.sh` refuse tout déploiement,"
        " `--retour` compris, quand `scripts/modele/marque.py` est absent, illisible ou non lisible"
        " par tous"),
        "chmod a+r ~/essai-staging/scripts/modele/marque.py",
        "git -C ~/essai-staging checkout -- scripts/modele/marque.py",
    ):
        assert fragment in debloquer, fragment
    retour = a_plat(section(texte, "Revenir en arrière"))
    assert (
        "refuse comme tout déploiement du staging quand `scripts/modele/marque.py` est absent ou"
        " non lisible par tous (« Débloquer un déploiement »)"
    ) in retour
    # S-9 : « la marque » d'un couple en échec n'est pas celle du staging.
    assert "qui efface la marque d'échec s'il réussit" in retour
    assert "👤 un déploiement qui efface la marque d'échec s'il réussit" in debloquer


def test_adr_disent_le_relais_du_staging(rendre):
    rendu = rendre(**REPONSES_SERVEUR)
    for adr in ("M-0003-contrat-de-l-image.md", "M-0004-chaine-de-livraison.md"):
        plat = a_plat(lire(rendu, f"docs/modele/decisions/{adr}"))
        assert "en staging, le relais" in plat, adr
        assert "compose.marque.yml" in plat, adr
    m3 = a_plat(lire(rendu, "docs/modele/decisions/M-0003-contrat-de-l-image.md"))
    assert (
        "et le tunnel commun l'atteint par le réseau du projet. En staging, le relais de la marque"
        " (`compose.marque.yml`, lot 19) fait l'un et l'autre à la place d'`app`"
    ) in m3
    m4 = a_plat(lire(rendu, "docs/modele/decisions/M-0004-chaine-de-livraison.md"))
    # S-6 : l'exception à « le serveur ne garde que les images utiles ».
    assert (
        "**Le serveur ne garde que les images utiles**, l'image du relais de la marque exceptée"
        " (`python:3.12-alpine`, tirée de Docker Hub, que le ménage ne retire jamais)"
    ) in m4
    # S-8 : la boucle locale est dans M-0003, et les routes ne suivent pas le seul staging.
    assert "(§ 5 ; la boucle locale, M-0003 § 1)" in m4
    # T-2 : l'amendement nomme le § 3, l'image du relais jamais retirée par le ménage.
    assert "et le ménage ne retire jamais l'image du relais (§ 3)" in m4
    assert (
        "l'app y porte l'alias `<nom>-<env>` en prod. En staging, le relais de la marque"
        " (`compose.marque.yml`, lot 19) le porte à sa place. Les routes de Cloudflare visent"
    ) in m4


# Lot 19 (S-7) : l'en-tête de compose.yml dit ce que compose.marque.yml retire à `app` en staging.
def test_compose_dit_ce_que_le_relais_retire_a_app(rendre):
    texte = lire(rendre(**REPONSES_SERVEUR), "deploiement/compose.yml")
    # les commentaires d'en-tête, sans leur « # » de tête de ligne
    entete = a_plat(" ".join(l.lstrip("# ") for l in texte.split("services:", 1)[0].splitlines()))
    assert (
        "qui retire alors à `app` son port publié et tout réseau autre que `default`, le tunnel et"
        " son alias compris"
    ) in entete


@pytest.mark.parametrize("sauvegardes", [True, False])
def test_exploitation_dit_la_garde_des_donnees(rendre, sauvegardes):
    rendu = rendre(**{**REPONSES_SERVEUR, "sauvegardes": sauvegardes})
    runbook = lire(rendu, "docs/exploitation.md")
    geste = "bash ~/essai/deploiement/deployer.sh prod <image@sha256:…> <X.Y.Z> --donnees-neuves"
    geste_staging = (
        "bash ~/essai-staging/deploiement/deployer.sh staging <image@sha256:…> main"
        " --donnees-neuves"
    )
    # Aucun gabarit de préfixe : le rendu nomme la variable du projet.
    assert "<PREFIXE>" not in runbook
    if not sauvegardes:
        assert "--donnees-neuves" not in runbook
        return
    plat = a_plat(section(runbook, "Débloquer un déploiement"))
    assert geste in plat
    assert geste_staging in plat
    assert "dossier de données vide" in plat
    assert "dossier de données changé" in plat
    # La limite du § 2.6 : une racine de l'état déplacée passe pour un premier déploiement.
    assert "racine de l'état" in plat
    assert "journalctl --user -u essai-sonde-<env>" in plat
    # Des données vraiment perdues se restaurent : la restauration ne passe pas par la garde.
    assert "« Restaurer »" in plat
    m0005 = a_plat(lire(rendu, "docs/modele/decisions/M-0005-sauvegardes-et-restauration.md"))
    assert "--donnees-neuves" in m0005
    assert "racine de l'état" in m0005
    # La référence est le chemin canonique du dernier succès : un lien repointé est vu.
    assert "canonique" in m0005


@pytest.mark.parametrize("sauvegardes", [True, False])
def test_exploitation_sections(rendre, sauvegardes):
    copier_yml = yaml.safe_load((RACINE / "copier.yml").read_text(encoding="utf-8"))
    assert "docs/exploitation.md" in copier_yml["_skip_if_exists"]
    rendu = rendre(**{**REPONSES_SERVEUR, "sauvegardes": sauvegardes})
    texte = lire(rendu, "docs/exploitation.md")
    assert texte.splitlines()[0] == "# Exploitation"
    attendues = [
        s for s in SECTIONS_EXPLOITATION if sauvegardes or s not in SECTIONS_DES_SAUVEGARDES
    ]
    assert re.findall(r"^## (.+)$", texte, flags=re.MULTILINE) == attendues

    # Le rendu nomme le projet, ses ports et ses unités ; jamais un serveur.
    for fragment in (
        "~/essai/deploiement/",
        "127.0.0.1:4310",
        "127.0.0.1:4311",
        "essai-sonde-prod",
    ):
        assert fragment in texte, fragment
    assert ("essai-sauvegarde" in texte) is sauvegardes
    assert set(re.findall(r"\bssh (\S+ \S+)", texte)) <= {"<le serveur>"}

    # La mise en service : les six étapes, l'étape du paquet GHCR pour un dépôt public.
    mise_en_service = section(texte, "La mise en service")
    assert re.findall(r"^\| (\d) \|", mise_en_service, flags=re.MULTILINE) == list("123456")
    assert "Change visibility" in mise_en_service
    assert "clé de déploiement" in mise_en_service

    # Revenir en arrière : par étiquette d'abord, `--retour` en secours.
    retour = section(texte, "Revenir en arrière")
    assert retour.index("git tag -a") < retour.index("deployer.sh prod --retour")

    # R23 : avec sauvegardes, la mise en service lance une fois le test de restauration, seul à
    # prouver la clause de l'ENTRYPOINT (M-0003).
    assert ("~/essai/deploiement/tester-restauration.sh prod" in mise_en_service) is sauvegardes
    # R24 : l'instantané d'avant déploiement du staging, où il vit et ce qui le purge
    pre_staging = "~/.local/share/essai/staging/sauvegardes/pre-deploiement/"
    assert (pre_staging in texte) is sauvegardes
    # R24 : l'archive rapatriée se retire après usage ; rien ne prétend qu'aucun fichier n'est posé
    assert "aucune n'y pose de fichier" not in texte
    if sauvegardes:
        assert "rm ~/backups/essai/essai-<horodatage>.tar.age" in section(texte, "Restaurer")

    secrets = section(texte, "Secrets")
    assert "scripts/modele/secrets.ps1 refaire" in secrets
    assert "KeePassXC" in secrets


# I1 : un projet né sous Windows enregistre ses scripts sans bit d'exécution (100644). Un geste qui
# lance `~/<nom>/deploiement/<script>` directement répond « Permission denied », au moment d'un
# secours. Le runbook, les en-têtes et les usages des scripts les lancent donc par `bash`, comme les
# unités et la CI.
CHEMIN_DE_SCRIPT = re.compile(r"[^\s'\"`(]*deploiement/(?:ci/)?[a-z][a-z-]*\.sh\b")
NOM_DE_SCRIPT = re.compile(r"[^\s'\"`(]*\b[a-z][a-z-]*\.sh\b")
# La ligne de synopsis d'un en-tête : « #   <script>.sh <arguments> ».
SYNOPSIS = re.compile(r"#   [\w~./<>-]*\.sh(?: |$)")
USAGES = re.compile(r'USAGE="((?:[^"\\]|\\.)*)"|"(usage : (?:[^"\\]|\\.)*)"', re.DOTALL)


def sans_bash(texte, motif):
    """Les appels de script (le motif) que `bash ` ne précède pas, le chemin entre guillemets ou non."""
    return [
        m.group(0)
        for m in motif.finditer(texte)
        if not texte[: m.start()].rstrip("\"'").endswith("bash ")
    ]


def en_tete(script):
    """Les lignes de commentaire du début d'un script, après le shebang."""
    return list(itertools.takewhile(lambda ligne: ligne.startswith("#"), script.splitlines()[1:]))


def a_plat(texte):
    """Le texte sur une ligne, les blancs réduits à une espace : les retours à la ligne du
    Markdown ne comptent pas."""
    return " ".join(texte.split())


@pytest.mark.parametrize("sauvegardes", [True, False])
def test_scripts_lances_par_bash(rendre, sauvegardes):
    rendu = rendre(**{**REPONSES_SERVEUR, "sauvegardes": sauvegardes})
    runbook = lire(rendu, "docs/exploitation.md")
    fautes = [f"docs/exploitation.md : {a}" for a in sans_bash(runbook, CHEMIN_DE_SCRIPT)]
    scripts = sorted((rendu / "deploiement").rglob("*.sh"))
    assert len(scripts) >= 6, scripts
    for chemin in scripts:
        nom = chemin.relative_to(rendu).as_posix()
        texte = chemin.read_text(encoding="utf-8")
        # tout chemin de script, dans un commentaire comme dans un message, hors directive shellcheck
        code = "\n".join(
            ligne for ligne in texte.splitlines() if not ligne.startswith("# shellcheck source=")
        )
        fautes += [f"{nom} : {a}" for a in sans_bash(code, CHEMIN_DE_SCRIPT)]
        # le synopsis de l'en-tête
        synopsis = [ligne for ligne in en_tete(texte) if SYNOPSIS.match(ligne)]
        fautes += [f"{nom} : en-tête « {ligne} »" for ligne in synopsis]
        # les usages, chaque forme comprise
        for m in USAGES.finditer(texte):
            usage = m.group(1) or m.group(2)
            fautes += [f"{nom} : usage {a}" for a in sans_bash(usage, NOM_DE_SCRIPT)]
    assert not fautes, "\n".join(fautes)


# m1 : l'en-tête et l'usage de restaurer.sh donnent la forme du runbook, la clé hors ligne collée
# dans `read -rs` puis passée par l'entrée standard, jamais un fichier en clair du poste.
def test_restaurer_ne_garde_pas_la_cle_hors_ligne_dans_un_fichier(rendre):
    texte = lire(rendre(**REPONSES_SERVEUR), "deploiement/restaurer.sh")
    usage = USAGES.search(texte).group(1)
    for partie in ("\n".join(en_tete(texte)), usage):
        assert "hors-ligne.txt" not in partie
        assert "read -rs CLE" in partie
        assert "| ssh <le serveur> 'bash ~/essai/deploiement/restaurer.sh prod " in partie
        assert "--cle /dev/stdin" in partie
        assert "unset CLE" in partie


# I4 (R30) : un instantané impossible (une app qui redémarre en boucle) bloque tout déploiement,
# retour compris, puisque tous deux le prennent d'abord. Le runbook donne le geste : arrêter l'app,
# avec les fichiers, le fichier d'environnement et le projet que compose `dc` (lib.sh) ; la sonde
# suivante déploie sans instantané. Sans sauvegardes, pas d'instantané de /donnees : la section ne
# garde que les données du couple (lot 12).
@pytest.mark.parametrize("sauvegardes", [True, False])
def test_exploitation_debloquer_un_deploiement(rendre, sauvegardes):
    texte = lire(rendre(**{**REPONSES_SERVEUR, "sauvegardes": sauvegardes}), "docs/exploitation.md")
    debloquer = a_plat(section(texte, "Débloquer un déploiement"))
    assert ("stop app" in debloquer) is sauvegardes
    assert ("L'instantané de `/donnees` est impossible." in debloquer) is sauvegardes
    if not sauvegardes:
        return
    environnements = (("prod", "essai", "~/essai"), ("staging", "essai-staging", "~/essai-staging"))
    for env, projet, clone in environnements:
        geste = (
            f"docker compose -p {projet} -f {clone}/deploiement/compose.yml"
            f" -f {clone}/deploiement/compose.projet.yml"
            f" --env-file ~/.local/state/essai/{env}/compose.env stop app"
        )
        assert geste in debloquer, geste
    assert "pas d'instantané" in debloquer
    assert "la nuit" in debloquer
    assert "bash ~/essai/deploiement/deployer.sh prod --retour" in debloquer
    # renvoyée par l'instantané qui échoue, et par le retour en arrière
    renvoi = "« Débloquer un déploiement »"
    mettre_en_ligne = a_plat(section(texte, "Mettre en ligne"))
    assert renvoi in mettre_en_ligne.split("S'il échoue, rien ne change", 1)[1]
    assert renvoi in a_plat(section(texte, "Revenir en arrière"))


# m11 : après `--retour`, la sonde attend une nouvelle image. Une étiquette neuve sur le même commit
# donne la même image, à la même empreinte, toujours en échec : la sonde attendrait en silence.
def test_exploitation_le_retour_attend_une_nouvelle_image(rendre):
    texte = lire(rendre(**REPONSES_SERVEUR), "docs/exploitation.md")
    retour = a_plat(section(texte, "Revenir en arrière"))
    assert "attend une nouvelle étiquette" not in retour
    # Lot 12 : l'échec se note sur le couple ; à un dépôt, un nouveau couple est une nouvelle image.
    assert "attend un nouveau couple" in retour
    assert "même empreinte" in retour
    assert "un nouveau commit" in retour
    # le seul geste des scripts qui efface la marque : un déploiement réussi de cette image
    assert "bash ~/essai/deploiement/deployer.sh prod <image@sha256:…> <X.Y.Z>" in retour
    assert "~/.local/state/essai/prod/echec" in retour


# m12 : l'ancien contenu des données est déplacé par la restauration, et effacé par la rétention
# après 30 jours. C'est parfois la seule copie de ce qui a changé depuis la dernière nuit.
def test_exploitation_avant_restauration(rendre):
    restaurer = a_plat(section(lire(rendre(**REPONSES_SERVEUR), "docs/exploitation.md"), "Restaurer"))
    assert "jamais supprimé, et la sauvegarde l'efface" not in restaurer
    assert "avant-restauration-<horodatage>/" in restaurer
    assert "30 jours" in restaurer
    assert "seule copie" in restaurer


# R61 (I1 de la revue de la partie B) : la sonde de `serveur` ne réinstalle que des unités absentes
# ou différentes de leur rendu ; une surcharge ou une unité masquée est une anomalie, et elle ne
# supprime jamais rien. La sonde de prod, elle, alerte sur tout écart, et la version suivante
# réinstalle.
@pytest.mark.parametrize("sauvegardes", [True, False])
def test_exploitation_unites_et_sonde_de_serveur(rendre, sauvegardes):
    texte = lire(rendre(**{**REPONSES_SERVEUR, "sauvegardes": sauvegardes}), "docs/exploitation.md")
    unites = a_plat(section(texte, "Unités"))
    for fragment in (
        "alerte au moindre écart (« unités divergentes »)",
        "ne réinstalle que des unités absentes ou différentes de leur rendu",
        "des heures changées dans `projets/essai.env`",
        "**Une surcharge `systemctl --user edit`** (un dossier `essai-<unité>.d`) ou une unité masquée",
        "elle la signale en anomalie à chaque passage, sans rien réinstaller",
        "La version suivante du projet, elle, la défait",
        "relance toutes les minuteries du projet (`enable --now`)",
    ):
        assert fragment in unites, fragment
    arreter = a_plat(section(texte, "Tout arrêter"))
    assert "La sonde de `serveur` ne supprime jamais rien" in arreter
    assert "comme sur une surcharge d'unité (« Unités »)" in arreter


# C0 : le runbook dit le report, sa copie jetable, l'option qui s'en passe et le rappel. Sans
# sauvegardes, il n'y a pas de section « Restaurer », ni de report.
@pytest.mark.parametrize("sauvegardes", [True, False])
def test_exploitation_le_report(rendre, sauvegardes):
    texte = lire(rendre(**{**REPONSES_SERVEUR, "sauvegardes": sauvegardes}), "docs/exploitation.md")
    assert ("REPORTER" in texte) is sauvegardes
    if not sauvegardes:
        return
    restaurer = a_plat(section(texte, "Restaurer"))
    for fragment in (
        "si `deploiement/projet.env` déclare `REPORTER`",
        "~/backups/essai/report-<horodatage>/",
        "S'il échoue, rien n'a changé",
        "relancer avec `--sans-report`",
        "`REPORTER_SECTION`",
        "« attention : le report n'a pas eu lieu »",
        # R67 : la sauvegarde de la nuit retire ce qu'une restauration tuée a laissé
        "restauration**, la sauvegarde de la nuit retire ce qu'elle a laissé",
    ):
        assert fragment in restaurer, fragment


# Le runbook dit quoi faire de chaque échec du test hebdomadaire, dans les mots du script ; et
# l'exercice du trimestre lit une archive compressée ou non, ce que tar ne fait pas dans un tube.
@pytest.mark.parametrize("sauvegardes", [True, False])
def test_exploitation_le_test_hebdomadaire(rendre, sauvegardes):
    rendu = rendre(**{**REPONSES_SERVEUR, "sauvegardes": sauvegardes})
    texte = lire(rendu, "docs/exploitation.md")
    assert ("COMPTER" in texte) is sauvegardes
    if not sauvegardes:
        return
    restaurer = a_plat(section(texte, "Restaurer"))
    script = lire(rendu, "deploiement/tester-restauration.sh")
    for message in (
        "a plus de deux jours",
        "a perdu plus de la moitié de son contenu depuis",
        "ne vient pas de la même base que",
    ):
        assert message in restaurer, message
        assert message in script, message
    exercice = section(texte, "Exercice trimestriel")
    assert "tar -xf /tmp/a.tar -C /w" in exercice
    assert "| tar" not in exercice


# V10 : la mise en service dit l'uid de l'utilisateur de déploiement, et ce que fait la première
# sauvegarde lancée à la main : un vrai envoi, un signal, le verrou.
@pytest.mark.parametrize("sauvegardes", [True, False])
def test_exploitation_mise_en_service_uid_et_premiere_sauvegarde(rendre, sauvegardes):
    texte = lire(rendre(**{**REPONSES_SERVEUR, "sauvegardes": sauvegardes}), "docs/exploitation.md")
    mise_en_service = a_plat(section(texte, "La mise en service"))
    assert "Un préalable : l'utilisateur de déploiement du serveur a l'uid 1000, celui du conteneur" in mise_en_service
    premiere = (
        "C'est une vraie sauvegarde, comme celle de la nuit : elle prend le verrou du projet"
        " (600 s d'attente au plus), envoie l'archive chiffrée au distant et signale `essai-sauvegarde`"
    )
    assert (premiere in mise_en_service) is sauvegardes


# V10 : le test de restauration lance l'image nue ; le contrat le dit.
@pytest.mark.parametrize("sauvegardes", [True, False])
def test_m0003_l_image_demarre_sans_son_environnement(rendre, sauvegardes):
    rendu = rendre(**{**REPONSES_SERVEUR, "sauvegardes": sauvegardes})
    m3 = a_plat(lire(rendu, "docs/modele/decisions/M-0003-contrat-de-l-image.md"))
    temoin = (
        "**démarre aussi sans son environnement** : le test de restauration la lance nue"
        " (`tester-restauration.sh`, `docker run` sans `-e`), sans `ESSAI_ENV`, `ESSAI_VERSION` ni"
        " `ESSAI_URL_PUBLIQUE`, et sans les secrets ni les variables de `compose.projet.yml`"
    )
    assert (temoin in m3) is sauvegardes


# Revue des corrections du lot 2 : les en-têtes disent ce que fait le code (m1, m6).
def test_en_tetes_du_report_et_du_compose(rendre):
    rendu = rendre(**REPONSES_SERVEUR)
    for chemin in ("deploiement/restaurer.sh", "tests/deploiement/sauvegarde.bats"):
        texte = lire(rendu, chemin)
        assert "document JSON" not in texte, chemin
        assert "un seul objet JSON" in texte, chemin
    compose = lire(rendu, "deploiement/compose.yml")
    assert "Toujours lancé par" not in compose
    assert "ou à la main avec les mêmes arguments" in compose


# Lot 12 : le compte GitHub est une réponse du modèle. Sans elle, le défaut est celui d'Edouard ; avec
# elle, l'image, la CI, la doc et les tests rendus suivent, en minuscules comme GHCR.
def test_compte_par_defaut(rendre):
    rendu = rendre(**REPONSES_SERVEUR)
    assert "DEPOT_IMAGE=ghcr.io/edouardzemb/essai" in lire(rendu, "deploiement/lib.sh")


def test_compte_rendu_partout(rendre):
    rendu = rendre(**REPONSES_SERVEUR, compte="Autre-Compte")
    for chemin in (
        "deploiement/lib.sh",
        ".github/workflows/modele-version.yml",
        ".github/actions/modele-image-publier/action.yml",
        "docs/exploitation.md",
    ):
        assert "ghcr.io/autre-compte/essai" in lire(rendu, chemin), chemin
    for chemin in fichiers_texte(rendu):
        texte = chemin.read_bytes().decode("utf-8", errors="replace")
        assert "ghcr.io/edouardzemb" not in texte, chemin
        assert "/edouardzemb/" not in texte, chemin


# Les numéros du plan d'un lot ne vivent que dans le plan, qui disparaît à la clôture : aucun
# fichier rendu de la chaîne (scripts, bancs bats, doubles, documents), ni les épreuves du modèle,
# ne les citent (RENVOI_AU_PLAN, dans conftest). Les quatre rendus du banc de la mécanique, et le
# dépôt de données d'un projet `serveur`.
# Aucun renvoi nu non plus (RENVOI_NU, le motif d'`ancrage`) : un fichier rendu vit dans un autre
# dépôt que le modèle, où `#94` nommerait une issue du projet. Un renvoi au modèle s'écrit
# `modele-projet#94`. Ce n'est pas une porte des projets : dans un projet, `#12` nomme à bon droit
# sa propre issue.
# Le code en ligne est exempté : GitHub n'y lie aucune référence, et les exemples de l'avertissement
# « l'issue ou la PR citée » (`#12`, `lot #11`) ne peuvent pas s'écrire sans `#N`.
RENDUS_DE_LA_CHAINE = {
    "un-depot-avec-sauvegardes": REPONSES_SERVEUR,
    "un-depot-sans-sauvegardes": {**REPONSES_SERVEUR, "sauvegardes": False},
    "deux-depots-avec-sauvegardes": REPONSES_SERVEUR_CODE,
    "deux-depots-sans-sauvegardes": {**REPONSES_SERVEUR_CODE, "sauvegardes": False},
    "depot-de-donnees": REPONSES_DONNEES_SERVEUR,
}


def renvois_au_plan(racine):
    """Les lignes des fichiers texte de `racine` qui citent un numéro du plan."""
    return [
        f"{chemin.relative_to(racine).as_posix()}:{numero}: {ligne.strip()}"
        for chemin in fichiers_texte(racine)
        for numero, ligne in enumerate(
            chemin.read_bytes().decode("utf-8", errors="replace").splitlines(), start=1
        )
        if RENVOI_AU_PLAN.search(ligne)
    ]


RENVOI_NU = re.compile(r"(^|[^\w&#/-])#\d{1,5}\b(?!;)")
# Une suite d'accents graves, le texte, la même suite qui ferme, sur la même ligne : un accent grave
# seul, jamais fermé, ne retire rien.
CODE_EN_LIGNE_DU_TEST = re.compile(r"(?<!`)(`+)(?!`)(.+?)(?<!`)\1(?!`)")


def renvois_nus(racine):
    """Les lignes des fichiers texte de `racine` qui portent un renvoi nu à une issue (`#94`).

    Le renvoi se cherche hors du code en ligne, que la ligne d'origine garde dans le message.
    """
    return [
        f"{chemin.relative_to(racine).as_posix()}:{numero}: {ligne.strip()}"
        for chemin in fichiers_texte(racine)
        for numero, ligne in enumerate(
            chemin.read_bytes().decode("utf-8", errors="replace").splitlines(), start=1
        )
        if RENVOI_NU.search(CODE_EN_LIGNE_DU_TEST.sub(" ", ligne))
    ]


def test_renvois_nus_hors_du_code_en_ligne(tmp_path):
    cas = {
        "pris-nu.md": ("voir #94", True),
        "code.md": ("voir `#12`", False),
        "apres-code.md": ("le `code` puis #94", True),
        "double.md": ("une ``#12`` double", False),
        "seul.md": ("voir `#94", True),
    }
    for nom, (texte, _) in cas.items():
        (tmp_path / nom).write_text(texte + "\n", encoding="utf-8", newline="\n")
    pris = {ligne.split(":", 1)[0] for ligne in renvois_nus(tmp_path)}
    assert pris == {"pris-nu.md", "apres-code.md", "seul.md"}


@pytest.mark.parametrize("reponses", RENDUS_DE_LA_CHAINE.values(), ids=RENDUS_DE_LA_CHAINE.keys())
def test_aucun_renvoi_au_plan_dans_un_rendu(rendre, reponses):
    racine = rendre(**reponses)
    assert renvois_au_plan(racine) == []
    assert renvois_nus(racine) == []


def test_aucun_renvoi_au_plan_dans_les_epreuves():
    assert renvois_au_plan(RACINE / "tests/modele") == []


# Lot 12 : le runbook dit le couple, l'étiquette de données, l'instantané monté, les données
# refusées et les anomalies du clone des données, chacun dans le mode où il joue. Les numéros du
# plan n'entrent pas dans un fichier rendu (RENVOI_AU_PLAN, dans conftest).


@pytest.mark.parametrize("sauvegardes", [True, False])
@pytest.mark.parametrize("mode", ["un", "deux"])
def test_exploitation_dit_le_couple_et_les_deux_modes(rendre, mode, sauvegardes):
    reponses = REPONSES_SERVEUR if mode == "un" else REPONSES_SERVEUR_CODE
    texte = lire(rendre(**{**reponses, "sauvegardes": sauvegardes}), "docs/exploitation.md")
    deux = mode == "deux"
    assert re.findall(r"^## (.+)$", texte, flags=re.MULTILINE) == [
        s for s in SECTIONS_EXPLOITATION if sauvegardes or s not in SECTIONS_DES_SAUVEGARDES
    ]
    assert not RENVOI_AU_PLAN.search(texte)
    assert not sans_bash(texte, CHEMIN_DE_SCRIPT)

    # Ce qui tourne : le mode, les clones des données, les instantanés, l'état en couple.
    tourne = a_plat(section(texte, "Ce qui tourne"))
    clones = "| Clone des données | `~/essai-donnees` | `~/essai-donnees-staging` |"
    assert (clones in tourne) is deux
    assert ("la plus haute étiquette de données `donnees-AAAA.MM.JJ.n`" in tourne) is deux
    assert ("la branche des données que nomme `ESSAI_BRANCHE_DONNEES`" in tourne) is deux
    # le terme, défini une fois
    commande = "Une commande de l'instance est `VERIFIER_CONFIG` ou `VERIFIER_CONTENU`"
    assert f"{commande}, déclarée dans `deploiement/projet.env`" in tourne
    assert "`~/.local/state/essai/prod/instantanes/`" in tourne
    journaux = (
        "| Copies du journal | `~/.local/state/essai/prod/journaux/` (les 5 dernières) |"
        " `~/.local/state/essai/staging/journaux/` (les 5 dernières) |"
    )
    assert journaux in tourne
    assert "donne l'image, la version et le commit de données du couple en service" in tourne
    assert "`echec` nomme un couple, son image et son commit" in tourne
    # Un dépôt de code n'a ni domaine, ni sous-domaine, ni bloc de ports : le rendu ne donne pas les
    # valeurs d'exemple de copier.yml pour celles du projet (4310 est un bloc pris), il les nomme.
    assert "sont ceux de l'exemple" not in tourne
    noms = "ce fichier les écrit `<domaine>`, `<sous_domaine>` et `<bloc>`"
    assert (noms in tourne) is deux
    assert ("`bloc_ports` de son `.copier-answers.yml`" in tourne) is deux
    assert ("4310" in texte) is not deux
    assert ("exemple.org" in texte) is not deux
    sante = "| Santé locale | `127.0.0.1:<bloc>` | `127.0.0.1:<bloc>+1` |"
    assert (sante in tourne) is deux
    adresse = "| Adresse | `https://<sous_domaine>.<domaine>` | `https://<sous_domaine>-staging.<domaine>` |"
    assert (adresse in tourne) is deux
    assert ("`instance/config/` et `instance/contenu/`" in tourne) is not deux

    # La mise en service : à deux dépôts, la CI des données tire l'image publique du code.
    mise_en_service = a_plat(section(texte, "La mise en service"))
    assert ("une PR du dépôt de données `essai-donnees`" in mise_en_service) is deux
    assert ("tire l'image `:main`, sans jeton" in mise_en_service) is deux
    assert ("Cette fusion publie la première image" in mise_en_service) is not deux
    # le dépôt de code est public dès l'étape 3 : le chemin d'un dépôt privé ne vaut qu'à un dépôt
    assert ("Le dépôt de code est public avant cette étape" in mise_en_service) is deux
    prive = "s'il est privé, elle crée d'abord une clé de déploiement"
    assert (prive in mise_en_service) is not deux
    # à deux dépôts, une première étiquette de données dans tous les cas : sans elle, la prod ne
    # prend aucun env ni secret du dépôt de données après le clonage
    assert ("une première étiquette de données, dans tous les cas" in mise_en_service) is deux
    sans_elle = "la prod ne prend aucun env ni secret du dépôt de données après son clonage"
    assert (sans_elle in mise_en_service) is deux
    # à deux dépôts, la déclaration dit `DONNEES=oui` et l'étape 4 dit la clé des données ; les
    # messages de la sonde de `serveur` sont cités tels qu'elle les écrit, sans apostrophes inverses
    # autour des noms, pour se chercher tels quels dans le journal
    for fragment in (
        "`DONNEES=oui`",
        "`~/.ssh/depot-essai-donnees`",
        "`en attente de la clé du dépôt de données essai-donnees : <clé publique>`",
        "`en attente des clones des données de essai`",
        "ne s'installent qu'une fois ces clones faits",
    ):
        assert (fragment in mise_en_service) is deux, fragment
    assert "données `essai-donnees` »" not in mise_en_service
    assert ("en attente des clones des données" in texte) is deux
    # l'étape 1 donne le bloc des réponses du dépôt de données, pas celui de l'exemple
    (etape_1,) = re.findall(r"^\| 1 \|.*$", section(texte, "La mise en service"), re.MULTILINE)
    bloc = "le bloc de ports des réponses de `essai-donnees` (`bloc_ports` de son `.copier-answers.yml`)"
    assert (bloc in etape_1) is deux
    assert ("bloc de ports `4310`" in etape_1) is not deux
    # l'étape 3 : le paquet GHCR naît public, hérité du dépôt de code public ; une vérification
    assert ("privé par défaut" in mise_en_service) is not deux
    herite = "Publié depuis un dépôt public, le paquet en prend la visibilité : il naît public"
    assert (herite in mise_en_service) is deux
    verification = (
        "`gh api users/EdouardZemb/packages/container/essai --jq .visibility` rend `public`"
    )
    assert (verification in mise_en_service) is deux
    # à la naissance, la CI de la branche principale est rouge dans les deux dépôts : c'est attendu
    rouge = "**À la naissance, la CI de la branche principale est rouge dans les deux dépôts**"
    assert (rouge in mise_en_service) is deux
    assert ("gh run rerun <id> --failed" in mise_en_service) is deux
    assert ("`Dockerfile`, jusqu'à la première PR de l'application" in mise_en_service) is deux

    # Mettre en ligne : l'étiquette de données (👤), ou son absence à un dépôt.
    en_ligne = a_plat(section(texte, "Mettre en ligne"))
    assert ("git tag -a donnees-AAAA.MM.JJ.n" in en_ligne) is deux
    assert ("git push origin donnees-AAAA.MM.JJ.n" in en_ligne) is deux
    assert ("« aucune version des données »" in en_ligne) is deux
    # sans commande, un env ou un secret n'entre en prod qu'avec deux gestes 👤
    deux_gestes = "une étiquette de données sur le commit qui le porte, puis une étiquette du code"
    assert (deux_gestes in en_ligne) is deux
    assert ("Dans l'intervalle, la CI du dépôt de données refuse" in en_ligne) is deux
    assert ("Il n'y a pas d'étiquette de données" in en_ligne) is not deux
    # à un dépôt, la CI du code vérifie l'instance comme le fera le déploiement, qui la revérifie
    ci_instance = "La CI du code les vérifie comme le fera le déploiement, qui les revérifie"
    assert (ci_instance in en_ligne) is not deux
    assert "**Un couple dont la santé échoue**" in en_ligne
    # une étiquette de données forme un couple avec la plus haute `vX.Y.Z`, qui n'est l'image en
    # service que hors d'un retour arrière par `--retour`
    assert "redéploie l'image en service avec lui" not in texte
    plus_haute = "la sonde de prod le déploie avec la plus haute `vX.Y.Z`, après ses vérifications"
    assert (plus_haute in en_ligne) is deux
    assert ("C'est l'image en service, sauf après un `--retour` qui l'a quittée" in en_ligne) is deux
    # un --retour ne quitte pas toujours l'image : il peut ne quitter que le commit de données
    assert "sauf après un `--retour`, qui l'a quittée" not in texte
    # en staging de même : un commit de données se déploie avec `:main`, l'image quittée après un
    # --retour qui l'a quittée
    assert "redéploie la même image avec lui" not in texte
    staging = (
        "la sonde le déploie avec l'image `:main`, après ses vérifications. C'est l'image en "
        "service, sauf après un `--retour` qui l'a quittée"
    )
    assert (staging in en_ligne) is deux

    # Revenir en arrière : le couple entier, et les deux cas de transition.
    retour = a_plat(section(texte, "Revenir en arrière"))
    assert "Il revient au couple de `~/.local/state/essai/prod/precedent`" in retour
    assert "suivi de `--commit-donnees <sha>` quand `echec` nomme un commit de données" in retour
    assert "Un `precedent` dont le commit est `-`" in retour
    assert "est refusé (code 64) quand `deploiement/projet.env` ne déclare plus rien" in retour
    # le cas général : --retour vérifie precedent avec la déclaration de la version quittée
    general = (
        "**Après une version qui ajoute ou retire une commande**, `--retour` vérifie le couple de "
        "`precedent` avec la déclaration de la version qu'il quitte, le `deploiement/projet.env` "
        "du clone en service. Le retour peut donc être refusé : par la règle des paires, ou par le "
        "code 64 de l'ancienne image, qui ne connaît pas la commande. Le refus ne change rien. Le "
        "remède est une étiquette, qui remet en service un couple vérifié"
    )
    assert general in retour
    assert ("l'ancienne image et le commit de données en service" in retour) is deux
    assert ("**Revenir à une configuration antérieure**" in retour) is deux
    assert ("ramène ensemble l'image et l'instance de ce commit" in retour) is not deux
    # Après un `--retour`, seul le couple quitté est en échec, et la sonde déploie tout couple neuf :
    # un geste qui ne change qu'une moitié de la cible ramène l'autre moitié du couple quitté. Ce
    # qui passe d'abord dépend de ce que le retour a quitté : l'image, le commit de données, ou les
    # deux.
    assert "ou un nouveau commit de données" not in retour
    assert "une `vX.Y.Z` d'abord, puis seulement une étiquette de données" not in retour
    for fragment in (
        ("**Après un `--retour`, changer une moitié de la cible peut ramener l'autre moitié du "
        "couple quitté.**"),
        ("**l'image**, pour une autre version : une étiquette de données fait un couple neuf avec la "
        "version quittée"),
        "Poser d'abord une `vX.Y.Z` plus haute sur le commit de la version gardée",
        ("**le commit de données**, sous la même image : une `vX.Y.Z` sur un nouveau commit fait un "
        "couple neuf avec les données quittées"),
        "Poser d'abord une étiquette de données sur un commit corrigé",
        ("**les deux** : chacun des deux gestes ramène une moitié du couple quitté. Le premier "
        "remplace la moitié en cause"),
        "une fusion dans le dépôt de données redéploie la `:main` quittée",
        "une fusion dans le code redéploie les données quittées",
        "la plus haute `vX.Y.Z`, l'image en service hors d'un `--retour` qui l'a quittée",
    ):
        assert (fragment in retour) is deux, fragment

    # Les images, et à côté le ménage des instantanés des données.
    images = a_plat(section(texte, "Les images"))
    for fragment in (
        "**Les instantanés des données.**",
        "`~/.local/state/essai/<env>/instantanes/<commit>/`",
        "les 3 plus récents des autres",
        "tout `<commit>.partiel` de plus d'un jour",
        "`ménage des instantanés annulé, rien n'est retiré : <raison>`",
        "`ménage des instantanés : <n> retirés, <n> gardés (…)`",
    ):
        assert fragment in images, fragment
    assert ("leurs `.couple`" in images) is sauvegardes

    # Débloquer : les données refusées, la vérification impossible, et le clone des données.
    debloquer = a_plat(section(texte, "Débloquer un déploiement"))
    for fragment in (
        "**Des données refusées.**",
        "`données non conformes avant <version>, couple marqué en échec (voir le journal)`",
        "`configuration non conforme (VERIFIER_CONFIG : code 2) : …`",
        "**La vérification n'a pas eu lieu.**",
        "`<dossier> sans <commande> (commit de données <sha>)`",
        "l'image ne connaît pas la commande",
        # les lignes du journal, telles que lib.sh les écrit
        "<CLÉ> de projet.env : <sortie>`",
        "`vérification impossible (<CLÉ> : code <n>) : <sortie>`",
        "bash ~/essai/deploiement/deployer.sh prod <image@sha256:…> <X.Y.Z> --commit-donnees <sha>",
        # le participe se rapporte au déploiement
        "Quand la sonde lance le déploiement, chaque refus s'écrit",
    ):
        assert fragment in debloquer, fragment
    assert "Un autre code donne la même ligne" not in debloquer
    for fragment in (
        "**Le clone des données.**",
        "**« clone des données absent »**",
        "seule l'absence du signal ok avertit",
        "**« clone des données modifié »**",
        "**« mise à jour du clone des données impossible »**",
        "`ESSAI_BRANCHE_DONNEES`",
        # la sonde n'avance le clone que par `merge --ff-only`, sur la branche du clonage : une
        # autre branche des données n'est pas un réglage
        "**Changer de branche n'est pas pris en charge à ce jour**",
        "Une autre branche ne se suit que si elle descend de la tête du clone",
        "fusionnée par squash",
    ):
        assert (fragment in debloquer) is deux, fragment
    assert ("la principale, écrite à la création, et qui ne se change pas" in tourne) is deux
    if sauvegardes:
        geste = "Le couple du geste est marqué en échec : la sonde attend un nouveau couple"
        assert geste in debloquer
        assert "ajouter `--commit-donnees <sha>`, celui de `deploye`" in debloquer

        # Restaurer : le couple de l'archive se rapatrie avec elle, et la restauration le dit.
        restaurer = a_plat(section(texte, "Restaurer"))
        couple = "essai-<horodatage>.couple.age"
        assert f"rclone copy sauvegardes:essai-sauvegardes/{couple} ~/backups/essai/" in restaurer
        assert f"~/backups/essai/{couple}" in restaurer.split("retirer l'archive", 1)[1]
        assert "« couple de l'instantané inconnu »" in restaurer

    # Secrets : où ils vivent selon le mode, et quand une valeur entre en service.
    secrets = a_plat(section(texte, "Secrets"))
    assert ("secrets.ps1 refaire secrets/<env>.env.enc" in secrets) is deux
    assert ("secrets.ps1 refaire deploiement/secrets/<env>.env.enc" in secrets) is not deux
    assert ("`modele-donnees.yml`" in secrets) is deux
    deux_gestes = "une étiquette de données sur le commit qui la porte, puis une étiquette du code"
    assert (deux_gestes in secrets) is deux
    correctif = "Une rotation urgente se publie par une étiquette de correctif"
    assert (correctif in secrets) is not deux
    apres_retour = (
        "Après un `--retour` qui a quitté l'image, l'un et l'autre remettraient en service l'image "
        "quittée"
    )
    assert (apres_retour in secrets) is deux

    # Unités : la sonde suit un couple.
    unites = a_plat(section(texte, "Unités"))
    assert "déploie tout nouveau couple" in unites
    # le port du test de restauration : le bloc + 9, nommé à deux dépôts
    assert ("sur le port local `<bloc>+9`" in unites) is (deux and sauvegardes)
    assert ("sur le port local 4319" in unites) is (not deux and sauvegardes)


# Le test de restauration tourne chaque semaine, au jour et à l'heure `TEST_RESTAURATION` que
# déclare `serveur` : aucun fichier rendu ne le situe un dimanche, ni les documents de la chaîne,
# ni M-0005, ni le script, ni le commentaire d'une valeur d'essai de ses tests (essai-11).
@pytest.mark.parametrize("reponses", [REPONSES_SERVEUR, REPONSES_SERVEUR_CODE], ids=["un", "deux"])
def test_le_test_de_restauration_suit_son_jour(rendre, reponses):
    rendu = rendre(**reponses)
    fichiers = fichiers_texte(rendu)
    for chemin in (
        "deploiement/tester-restauration.sh",
        "docs/modele/decisions/M-0005-sauvegardes-et-restauration.md",
        "tests/deploiement/unites.bats",
    ):
        assert rendu / chemin in fichiers, f"{chemin} : le test passerait à vide"
    porteurs = [
        chemin.relative_to(rendu).as_posix()
        for chemin in fichiers
        if "dimanche" in chemin.read_bytes().decode("utf-8", errors="replace").lower()
    ]
    assert porteurs == []
    formule = "chaque semaine, au jour et à l'heure `TEST_RESTAURATION` que déclare `serveur`"
    # Le commentaire de tête du script, sans ses dièses.
    script = lire(rendu, "deploiement/tester-restauration.sh")
    script = a_plat(re.sub(r"^#", "", script, flags=re.MULTILINE))
    assert f"Lancé par essai-test-restauration.timer, {formule}" in script
    m5 = lire(rendu, "docs/modele/decisions/M-0005-sauvegardes-et-restauration.md")
    assert "\n### 5. Chaque semaine, `tester-restauration.sh prod`\n" in m5
    paragraphe_5 = a_plat(m5.split("\n### 5. ", 1)[1].split("\n### ", 1)[0])
    assert f"Lancé par `<nom>-test-restauration.timer`, {formule}" in paragraphe_5
    mise_en_service = a_plat(section(lire(rendu, "docs/exploitation.md"), "La mise en service"))
    assert (
        "attendrait le premier test de la semaine, au jour de `TEST_RESTAURATION`"
        in mise_en_service
    )
    m3 = a_plat(lire(rendu, "docs/modele/decisions/M-0003-contrat-de-l-image.md"))
    assert "puis il tourne chaque semaine, au jour et à l'heure `TEST_RESTAURATION`" in m3


# Les deux rendus ci-dessus ne prennent pas toutes les branches du gabarit : sans sauvegardes, la
# cible `donnees`, un commentaire Jinja. Le gabarit lui-même ne dit « dimanche » nulle part.
def test_le_gabarit_ne_situe_pas_le_test_de_restauration_un_dimanche():
    gabarit = RACINE / "template"
    fichiers = fichiers_texte(gabarit)
    script = "{% if sauvegardes %}tester-restauration.sh{% endif %}.jinja"
    assert any(chemin.name == script for chemin in fichiers), "le test passerait à vide"
    porteurs = [
        chemin.relative_to(gabarit).as_posix()
        for chemin in fichiers
        if "dimanche" in chemin.read_bytes().decode("utf-8", errors="replace").lower()
    ]
    assert porteurs == []


# « Tout arrêter » ne décrit plus le retrait définitif : il renvoie à la procédure de la notice de
# `serveur`, qui nomme chaque chose en entier. Un motif comme `<nom>-*` prendrait aussi les fichiers
# d'un projet `<nom>-…`.
@pytest.mark.parametrize("reponses", [REPONSES_SERVEUR, REPONSES_SERVEUR_CODE], ids=["un", "deux"])
def test_tout_arreter_renvoie_au_retrait_d_un_projet(rendre, reponses):
    arreter = a_plat(section(lire(rendre(**reponses), "docs/exploitation.md"), "Tout arrêter"))
    assert "systemd/user/essai-*" not in arreter
    assert "essai-*" not in arreter
    renvoi = (
        "**Le retrait définitif suit la notice du dépôt `serveur`** (« Gestes d'exploitation »,"
        " « Retirer un projet »)"
    )
    assert renvoi in arreter
    deux = reponses["nature"] == "code"
    assert ("les clones du code et des données" in arreter) is deux


# Sur le serveur, /donnees est le dossier de l'hôte, vide au premier déploiement : il cache celui de
# l'image, que seuls la CI et son volume anonyme voient. Le contrat le dit.
def test_m0003_le_dossier_de_l_hote_cache_celui_de_l_image(rendre):
    m3 = a_plat(
        lire(rendre(**REPONSES_SERVEUR_CODE), "docs/modele/decisions/M-0003-contrat-de-l-image.md")
    )
    cache = (
        "vide au premier déploiement, il cache le `/donnees` de l'image : l'app crée au démarrage"
        " ce qu'il lui faut"
    )
    assert cache in m3


# La branche des données du staging n'est pas un réglage : la sonde avance le clone par
# `merge --ff-only`, sur la branche du clonage.
def test_m0004_la_branche_des_donnees_ne_se_change_pas(rendre):
    m4 = a_plat(
        lire(rendre(**REPONSES_SERVEUR_CODE), "docs/modele/decisions/M-0004-chaine-de-livraison.md")
    )
    for fragment in (
        "La sonde ne change jamais la branche du clone",
        "Une autre branche ne se suit donc que si elle descend de la tête du clone",
        "changer de branche n'est pas pris en charge à ce jour",
    ):
        assert fragment in m4, fragment


# Un commit de données seul se déploie avec l'image visée, qui n'est l'image en service que hors
# d'un `--retour` qui l'a quittée ; après un `--retour`, seul le couple quitté attend (M-0006, § 6).
@pytest.mark.parametrize("reponses", [REPONSES_SERVEUR, REPONSES_SERVEUR_CODE], ids=["un", "deux"])
def test_m0004_dit_ce_qu_un_geste_ramene_apres_un_retour(rendre, reponses):
    m4 = a_plat(lire(rendre(**reponses), "docs/modele/decisions/M-0004-chaine-de-livraison.md"))
    assert "Un commit de données seul redéploie la même image" not in m4
    for fragment in (
        ("Un commit de données seul redéploie l'image visée, la même hors d'un `--retour` qui l'a "
        "quittée (§ 2)"),
        ("À deux dépôts, seul ce couple attend : un geste qui ne change qu'une moitié de la cible, une "
        "étiquette de données ou une `vX.Y.Z`, peut ramener l'autre moitié du couple quitté "
        "(M-0006, § 6)"),
    ):
        assert fragment in m4, fragment


M0006 = RACINE / "template/docs/modele/decisions/M-0006-code-et-donnees.md"


# Le lot 13 amende M-0006 (§ 6 et § 7) : son en-tête le dit, comme pour les lots 11 et 12, et le
# § 7 garde la prose coupée à 100 caractères.
def test_m0006_dit_l_amendement_du_lot_13():
    texte = M0006.read_text(encoding="utf-8")
    plat = a_plat(texte)
    assert "- **Amendé** le 2026-11-03, avec le lot 13 :" in texte
    assert "le script de création du poste vit dans `modele-projet`, sous `poste/` (§ 7)" in plat
    paragraphe_7 = texte.split("### 7. La naissance et la scission\n", 1)[1].split("\n## ", 1)[0]
    longues = [ligne for ligne in paragraphe_7.splitlines() if len(ligne) > 100]
    assert not longues, longues


# Après un retour arrière par `--retour`, à deux dépôts, une étiquette de données forme un couple avec
# la plus haute `vX.Y.Z`, celle que le retour a quittée : M-0006 le dit, et ce qui le prévient.
def test_m0006_dit_l_etiquette_de_donnees_apres_un_retour():
    plat = a_plat(M0006.read_text(encoding="utf-8"))
    assert "Une modification du dépôt de données redéploie la même image" not in plat
    # un --retour ne quitte pas toujours l'image : il peut ne quitter que le commit de données
    assert "sauf après un retour arrière par `--retour`, qui l'a quittée" not in plat
    for fragment in (
        "Un nouveau commit de données forme un couple avec l'image visée, la plus haute `vX.Y.Z` en prod",
        "c'est l'image en service, sauf après un retour arrière par `--retour` qui l'a quittée",
        "un geste qui ne change qu'une moitié de la cible ramène l'autre moitié de ce couple",
        ("Quand le retour a quitté l'image, une étiquette de données remettrait donc en service la "
        "version quittée"),
        "il faut d'abord une `vX.Y.Z` plus haute sur le commit de la version gardée",
        ("Quand il a quitté le commit de données, une `vX.Y.Z` sur un nouveau commit remettrait en "
        "service les données quittées : il faut d'abord une étiquette de données sur un commit "
        "corrigé"),
        "Quand il a quitté les deux, le premier geste remplace la moitié en cause",
        # l'en-tête du lot 13 le résume
        ("après un retour arrière par `--retour`, un geste qui ne change qu'une moitié de la cible "
        "ramène l'autre moitié du couple quitté (§ 6)"),
    ):
        assert fragment in plat, fragment


# Décision du lot 13, acceptée par Edouard : en cible `serveur`, le dépôt de code est
# public, puisque la chaîne à deux dépôts le suppose. La CI du dépôt de données le clone sans jeton
# et tire ses images en anonyme.
def test_m0006_en_cible_serveur_le_depot_de_code_est_public():
    texte = M0006.read_text(encoding="utf-8")
    paragraphe_1 = a_plat(texte.split("### 1. Deux natures de dépôt\n", 1)[1].split("\n### ", 1)[0])
    for fragment in (
        (
            "En cible `serveur`, ce choix est fait : il est public, puisque la chaîne à deux dépôts le"
            " suppose"
        ),
        "La CI du dépôt de données le clone sans jeton et tire ses images en anonyme (§ 6)",
    ):
        assert fragment in paragraphe_1, fragment
    assert "en cible `serveur`, le dépôt de code est public (§ 1)" in a_plat(texte)
