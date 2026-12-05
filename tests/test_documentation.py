"""La documentation de la racine : la licence et la carte, qui refusent en CI, et les quatre
avertissements du `SessionStart` : le gabarit resté vide, l'« État » trop long, la copie dans le
README et l'issue citée."""

import itertools
import os
import re
import shutil
import subprocess
import sys
import time
import unicodedata
from pathlib import PureWindowsPath

import documentation as d
import pytest
from conftest import SCRIPTS, git

SCRIPT = SCRIPTS / "documentation.py"

README = "# Essai\n\nAvant d'y travailler : [CLAUDE.md](CLAUDE.md).\n"
CLAUDE = "# Essai\n\n## Ce qui fait foi\n\n- Le comportement, c'est le code.\n"
NON_LIE = "n'est lié ni par README.md ni par « Ce qui fait foi » de CLAUDE.md"


def ecrire(racine, **fichiers):
    """Écrit les fichiers nommés (`_` pour `.`), en LF, sauf un texte déjà en CRLF."""
    for nom, texte in fichiers.items():
        (racine / nom.replace("_", ".")).write_text(texte, encoding="utf-8", newline="")
    return racine


def lancer(*args, env=None, cwd=None, script=SCRIPT):
    return subprocess.run(
        [sys.executable, str(script), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
        env=env,
        cwd=cwd,
    )


# --- la licence ------------------------------------------------------------------------------


def test_licence_presente(tmp_path):
    ecrire(tmp_path, LICENSE="MIT License\n")
    assert d.licence(tmp_path, "code") == (["licence : LICENSE présent (nature code)"], False)


@pytest.mark.parametrize("cas", ["absent", "vide", "espaces seuls", "minuscules", "dossier"])
def test_licence_absente_ou_vide_refuse(tmp_path, cas):
    if cas == "vide":
        ecrire(tmp_path, LICENSE="")
    elif cas == "espaces seuls":
        ecrire(tmp_path, LICENSE=" \n\t\n")
    elif cas == "minuscules":  # GitHub, et la CI sous Linux, lisent la casse
        (tmp_path / "license").write_text("MIT License\n", encoding="utf-8")
    elif cas == "dossier":
        (tmp_path / "LICENSE").mkdir()
    assert d.licence(tmp_path, "code") == (
        ["licence : LICENSE absent ou vide, exigé en nature code"],
        True,
    )


def test_licence_non_exigee_en_donnees(tmp_path):
    assert d.licence(tmp_path, "donnees") == (["licence : non exigée (nature donnees)"], False)


def test_licence_non_suivie_refuse(tmp_path, env_isole):
    """À la racine d'un dépôt git, la licence ne compte qu'un `LICENSE` que git suit, comme la CI,
    qui lit le commit : celui qu'un `copier update` vient de créer refuse tant qu'il n'est pas
    indexé. Absent ou vide, il garde sa ligne."""
    env = env_isole()
    racine = tmp_path / "depot"
    racine.mkdir()
    git(racine, env, "init", "-q", "-b", "main")
    absent = (["licence : LICENSE absent ou vide, exigé en nature code"], True)
    assert d.licence(racine, "code") == absent
    ecrire(racine, LICENSE="MIT License\n")
    assert d.licence(racine, "code") == (
        ["licence : LICENSE présent mais non suivi par git, exigé en nature code"],
        True,
    )
    git(racine, env, "add", "LICENSE")
    assert d.licence(racine, "code") == (["licence : LICENSE présent (nature code)"], False)
    ecrire(racine, LICENSE=" \n")
    assert d.licence(racine, "code") == absent


# --- la carte --------------------------------------------------------------------------------


def test_carte_tout_lie(tmp_path):
    ecrire(tmp_path, README_md=README, CLAUDE_md=CLAUDE)
    assert d.carte(tmp_path) == (["carte : 1 fichier .md à la racine, lié"], False)
    ecrire(
        tmp_path,
        CLAUDE_md="# Essai\n\n## Ce qui fait foi\n\n- La notice : [la notice](NOTICE.md).\n",
        NOTICE_md="# Notice\n",
    )
    assert d.carte(tmp_path) == (["carte : 2 fichiers .md à la racine, tous liés"], False)


def test_carte_claude_non_lie_par_le_readme(tmp_path):
    ecrire(
        tmp_path,
        README_md="# Essai\n\nRien d'autre.\n",
        CLAUDE_md="# Essai\n\n## Ce qui fait foi\n\n- [Ce fichier](CLAUDE.md).\n",
    )
    assert d.carte(tmp_path) == (
        [
            "carte : 1 fichier .md à la racine, 1 non lié",
            "carte : CLAUDE.md n'est pas lié par README.md",
        ],
        True,
    )


def test_carte_fichier_non_lie(tmp_path):
    ecrire(
        tmp_path,
        README_md=README + "\nLa notice est dans `NOTICE.md`.\n",
        CLAUDE_md=CLAUDE + "- La notice : `NOTICE.md`.\n",
        NOTICE_md="# Notice\n",
    )
    lignes, refus = d.carte(tmp_path)
    assert refus
    assert lignes[0] == "carte : 2 fichiers .md à la racine, 1 non lié"
    assert lignes[-1] == f"carte : NOTICE.md {NON_LIE}"
    (tmp_path / "NOTICE.md").unlink()
    ecrire(tmp_path, REGISTRE_md="# Registre\n")
    lignes, refus = d.carte(tmp_path)
    assert refus
    assert lignes[-1] == f"carte : REGISTRE.md {NON_LIE}"


def test_carte_lien_hors_de_ce_qui_fait_foi(tmp_path):
    ecrire(
        tmp_path,
        README_md=README,
        CLAUDE_md=CLAUDE + "\n## Invariants\n\n- [La notice](NOTICE.md).\n",
        NOTICE_md="# Notice\n",
    )
    lignes, refus = d.carte(tmp_path)
    assert refus
    assert lignes[-1] == f"carte : NOTICE.md {NON_LIE}"
    # Un titre d'un niveau supérieur ferme aussi la section.
    ecrire(tmp_path, CLAUDE_md=CLAUDE + "\n# Annexe\n\n- [La notice](NOTICE.md).\n")
    lignes, refus = d.carte(tmp_path)
    assert refus
    assert lignes[-1] == f"carte : NOTICE.md {NON_LIE}"
    # Un sous-titre reste dans la section ; le titre suivant de même niveau la ferme.
    ecrire(tmp_path, CLAUDE_md=CLAUDE + "\n### Détail\n\n- [La notice](NOTICE.md).\n")
    assert d.carte(tmp_path) == (["carte : 2 fichiers .md à la racine, tous liés"], False)


def test_carte_suffixe_sans_casse_et_fichiers_seuls(tmp_path):
    ecrire(tmp_path, README_md=README, CLAUDE_md=CLAUDE)
    (tmp_path / "NOTICE.MD").write_text("# N\n", encoding="utf-8")
    (tmp_path / "docs.md").mkdir()
    assert d.carte(tmp_path) == (
        ["carte : 2 fichiers .md à la racine, 1 non lié", f"carte : NOTICE.MD {NON_LIE}"],
        True,
    )


def test_carte_ne_voit_pas_ce_que_git_ignore(tmp_path, env_isole, monkeypatch):
    """À la racine d'un dépôt git, la carte lit ce que git suit ou suivrait, comme la CI : un
    `CLAUDE.local.md` ignoré n'est pas compté, un fichier non suivi et non ignoré l'est."""
    env = env_isole()
    racine = tmp_path / "depot"
    racine.mkdir()
    git(racine, env, "init", "-q", "-b", "main")
    ecrire(
        racine,
        README_md=README,
        CLAUDE_md=CLAUDE,
        CLAUDE_local_md="# Local\n",
        _gitignore="/CLAUDE.local.md\n",
    )
    # Une variable `GIT_` de la session (un hook en pose) ne détourne pas git vers un autre dépôt.
    monkeypatch.setenv("GIT_DIR", str(tmp_path / "absent"))
    assert d.carte(racine) == (["carte : 1 fichier .md à la racine, lié"], False)
    ecrire(racine, NOTICE_md="# Notice\n")
    assert d.carte(racine) == (
        ["carte : 2 fichiers .md à la racine, 1 non lié", f"carte : NOTICE.md {NON_LIE}"],
        True,
    )
    (racine / "NOTICE.md").unlink()
    git(racine, env, "add", "-f", "CLAUDE.local.md")  # suivi malgré la règle : la CI le verrait
    lignes, refus = d.carte(racine)
    assert refus
    assert lignes[-1] == f"carte : CLAUDE.local.md {NON_LIE}"


def test_carte_quand_git_echoue(tmp_path):
    """Un `.git` que git ne sait pas lire : la carte et la licence lisent tout le dossier, au lieu
    de ne rien voir."""
    racine = tmp_path / "depot"
    racine.mkdir()
    (racine / ".git").write_text("gitdir: ../absent\n", encoding="utf-8")
    ecrire(racine, README_md=README, CLAUDE_md=CLAUDE, LICENSE="MIT License\n")
    assert d.carte(racine) == (["carte : 1 fichier .md à la racine, lié"], False)
    assert d.licence(racine, "code") == (["licence : LICENSE présent (nature code)"], False)


@pytest.mark.skipif(sys.platform == "win32", reason="Windows ne nomme un fichier qu'en Unicode")
def test_carte_nom_non_utf8_suivi_par_git(tmp_path, env_isole):
    """Sous Linux, un nom qui n'est pas de l'UTF-8, que git liste tel quel, est vu et affiché."""
    env = env_isole()
    racine = tmp_path / "depot"
    racine.mkdir()
    git(racine, env, "init", "-q", "-b", "main")
    ecrire(racine, README_md=README, CLAUDE_md=CLAUDE)
    nom = os.fsdecode(b"\xff.md")
    (racine / nom).write_text("# N\n", encoding="utf-8")
    git(racine, env, "add", "--", nom)
    lignes, refus = d.carte(racine)
    assert refus
    assert lignes[-1] == f"carte : ?.md {NON_LIE}"


def test_carte_deux_sections_ce_qui_fait_foi(tmp_path):
    """Deux sections « Ce qui fait foi » ne se collent pas : une définition seule qui ouvre la
    seconde, juste après la première, ne coupe pas un paragraphe, et ne lie rien."""
    ecrire(
        tmp_path,
        README_md=README,
        CLAUDE_md="# E\n\n## Ce qui fait foi\n\n- Texte\n## Ce qui fait foi\n[n]: NOTICE.md\n",
        NOTICE_md="# N\n",
    )
    lignes, refus = d.carte(tmp_path)
    assert refus
    assert lignes[-1] == f"carte : NOTICE.md {NON_LIE}"


def test_carte_section_dans_un_commentaire(tmp_path):
    """Un titre « Ce qui fait foi » écrit dans un commentaire HTML n'ouvre pas de section : GitHub
    ne l'affiche pas, et un lien qui le suit dans le commentaire ne lie rien. Un « Ce qui fait foi »
    ordinaire, après lui, lie encore."""
    commente = "# Essai\n\n<!--\n## Ce qui fait foi\n\n- [La notice](NOTICE.md).\n-->\n"
    ecrire(tmp_path, README_md=README, CLAUDE_md=commente, NOTICE_md="# N\n")
    lignes, refus = d.carte(tmp_path)
    assert refus
    assert lignes[-1] == f"carte : NOTICE.md {NON_LIE}"
    ecrire(tmp_path, CLAUDE_md=commente + "\n## Ce qui fait foi\n\n- [La notice](NOTICE.md).\n")
    assert d.carte(tmp_path) == (["carte : 2 fichiers .md à la racine, tous liés"], False)


@pytest.mark.parametrize(
    ("claude", "lie"),
    [
        # un commentaire en ligne après le titre : GitHub rend le titre, sans le commentaire
        ("# C\n\n## Ce qui fait foi <!-- note -->\n\n- [N](NOTICE.md)\n", True),
        # un `<!--` ouvert dans un paragraphe : le titre ATX coupe le paragraphe, et le `<!--`
        # reste du texte ; le titre et son lien sont rendus
        ("# C\n\nUn <!-- ouvert\n## Ce qui fait foi\n\n- [N](NOTICE.md)\n\n-->\n", True),
        # `<!-->` et `<!--->` en tête de ligne se ferment sur leur propre ligne
        ("# C\n\n<!-->\n## Ce qui fait foi\n\n- [N](NOTICE.md)\n", True),
        ("# C\n\n<!--->\n## Ce qui fait foi\n\n- [N](NOTICE.md)\n", True),
        # un accent grave isolé avant un bloc de commentaire : la structure des blocs passe avant
        # le code en ligne, et le bloc cache le titre
        (
            "# C\n\nUn accent ` seul.\n<!--\n## Ce qui fait foi\n- [N](NOTICE.md)\n-->\nEt ` x.\n",
            False,
        ),
        # un bloc de commentaire qui ne se ferme jamais court jusqu'à la fin
        ("# C\n\n<!--\n## Ce qui fait foi\n- [N](NOTICE.md)\n", False),
        # un bloc ouvert après une puce, un numéro ou `>` cache aussi le titre qui suit ; dans l2,
        # GitHub rend le lien de la puce suivante, mais pas le titre
        ("# C\n\n- <!--\n  ## Ce qui fait foi\n  - [N](NOTICE.md)\n  -->\n", False),
        ("# C\n\n- <!--\n  ## Ce qui fait foi\n  -->\n- [N](NOTICE.md)\n", False),
        ("# C\n\n- <!--\n## Ce qui fait foi\n- [N](NOTICE.md)\n-->\n", False),
        ("# C\n\n> <!--\n## Ce qui fait foi\n- [N](NOTICE.md)\n-->\n", False),
        ("# C\n\n1. <!--\n## Ce qui fait foi\n\n- [N](NOTICE.md)\n\n-->\n", False),
        # `<!-->` et `<!--->` après le titre sont des commentaires complets : retirés du titre
        ("# C\n\n## Ce qui fait foi <!-->\n\n- [N](NOTICE.md)\n", True),
        ("# C\n\n## Ce qui fait foi <!--->\n\n- [N](NOTICE.md)\n", True),
    ],
)
def test_carte_section_et_commentaire_comme_sur_github(tmp_path, claude, lie):
    """Seul un bloc de commentaire cache un titre : ouvert par `<!--` en tête de ligne, ou après
    une puce, un numéro ou `>`, il court jusqu'à la fin de la ligne qui porte `-->`. Un commentaire
    en ligne, `<!-->` et `<!--->` compris, est retiré du titre. Chaque cas est rendu ainsi par
    GitHub (`gh api markdown`, le 07/11/2026)."""
    ecrire(tmp_path, README_md=README, CLAUDE_md=claude, NOTICE_md="# N\n")
    if lie:
        assert d.carte(tmp_path) == (["carte : 2 fichiers .md à la racine, tous liés"], False)
    else:
        assert d.carte(tmp_path) == (
            ["carte : 2 fichiers .md à la racine, 1 non lié", f"carte : NOTICE.md {NON_LIE}"],
            True,
        )


def test_carte_reference_comme_sur_github(tmp_path):
    """Un lien de référence compte par son emploi ; sa définition peut être n'importe où dans le
    fichier, hors de « Ce qui fait foi » comprise. Une définition seule, ou qui coupe un paragraphe,
    ne se rend pas : elle ne lie rien."""
    for readme in (
        "# Essai\n\n[claude]: CLAUDE.md\n",
        "# Essai\n\nVoir le fichier\n[claude]: CLAUDE.md\n",
    ):
        ecrire(tmp_path, README_md=readme, CLAUDE_md=CLAUDE)
        lignes, refus = d.carte(tmp_path)
        assert refus, readme
        assert lignes[-1] == "carte : CLAUDE.md n'est pas lié par README.md", readme
    ecrire(
        tmp_path,
        README_md=README,
        CLAUDE_md=(
            "# Essai\n\n## Ce qui fait foi\n\n- La [notice][n].\n\n## Invariants\n\n- Rien.\n\n"
            "[n]: NOTICE.md\n"
        ),
        NOTICE_md="# Notice\n",
    )
    assert d.carte(tmp_path) == (["carte : 2 fichiers .md à la racine, tous liés"], False)
    ecrire(
        tmp_path,
        CLAUDE_md=(
            "# Essai\n\n## Ce qui fait foi\n\n[n]: NOTICE.md\n\n"
            "## Invariants\n\n- La [notice][n].\n"
        ),
    )
    lignes, refus = d.carte(tmp_path)
    assert refus
    assert lignes[-1] == f"carte : NOTICE.md {NON_LIE}"


def test_carte_lit_un_texte_avec_bom(tmp_path):
    """PowerShell 5.1 écrit l'UTF-8 avec un BOM : il ne cache ni un titre ni une définition."""
    (tmp_path / "README.md").write_bytes(
        b"\xef\xbb\xbf[claude]: CLAUDE.md\n\nVoir [le fichier][claude].\n"
    )
    (tmp_path / "CLAUDE.md").write_bytes(
        "\ufeff## Ce qui fait foi\n\n- [La notice](NOTICE.md).\n".encode()
    )
    ecrire(tmp_path, NOTICE_md="# Notice\n")
    assert d.carte(tmp_path) == (["carte : 2 fichiers .md à la racine, tous liés"], False)


def test_carte_sans_readme(tmp_path):
    ecrire(tmp_path, CLAUDE_md=CLAUDE)
    lignes, refus = d.carte(tmp_path)
    assert refus
    assert lignes[0] == "carte : 1 fichier .md à la racine, 1 non lié"
    assert "carte : README.md absent" in lignes


def test_carte_sans_claude(tmp_path):
    ecrire(tmp_path, README_md=README)
    lignes, refus = d.carte(tmp_path)
    assert refus
    assert lignes[0] == "carte : 0 fichier .md à la racine"
    assert "carte : CLAUDE.md absent" in lignes


@pytest.mark.parametrize(
    "lien",
    [
        "[`CLAUDE.md`](CLAUDE.md)",
        '[CLAUDE.md](CLAUDE.md "le titre")',
        "[CLAUDE.md](<CLAUDE.md>)",
        "[CLAUDE.md](./CLAUDE.md)",
        "[l'état](CLAUDE.md#état)",
        "[CLAUDE.md](/CLAUDE.md)",
    ],
)
def test_carte_admet_les_formes_de_lien(tmp_path, lien):
    ecrire(tmp_path, README_md=f"# Essai\n\nAvant d'y travailler : {lien}.\n", CLAUDE_md=CLAUDE)
    assert d.carte(tmp_path) == (["carte : 1 fichier .md à la racine, lié"], False)


def test_carte_lit_un_texte_en_crlf(tmp_path):
    ecrire(
        tmp_path,
        README_md="# Essai\r\n\r\nAvant d'y travailler, [le fichier\r\nCLAUDE.md](CLAUDE.md).\r\n",
        CLAUDE_md=(
            "# Essai\r\n\r\n## Ce qui fait foi ##\r\n\r\n- [La notice](NOTICE.md).\r\n"
            "\r\n## Invariants\r\n\r\n- [Le registre](REGISTRE.md).\r\n"
        ),
        NOTICE_md="# Notice\r\n",
        REGISTRE_md="# Registre\r\n",
    )
    assert d.carte(tmp_path) == (
        ["carte : 3 fichiers .md à la racine, 1 non lié", f"carte : REGISTRE.md {NON_LIE}"],
        True,
    )


def test_carte_bloc_de_code_et_reference(tmp_path):
    for bloc in ("```\n[CLAUDE.md](CLAUDE.md)\n```\n", "~~~~ md\n[c][r]\n\n[r]: CLAUDE.md\n~~~~\n"):
        ecrire(tmp_path, README_md=f"# Essai\n\n{bloc}", CLAUDE_md=CLAUDE)
        lignes, refus = d.carte(tmp_path)
        assert refus, bloc
        assert lignes[-1] == "carte : CLAUDE.md n'est pas lié par README.md", bloc
    ecrire(tmp_path, README_md="# Essai\n\nVoir [le fichier][claude].\n\n[claude]: CLAUDE.md\n")
    assert d.carte(tmp_path) == (["carte : 1 fichier .md à la racine, lié"], False)


def test_carte_casse_exacte(tmp_path):
    ecrire(tmp_path, README_md="# Essai\n\n[CLAUDE.md](claude.md)\n", CLAUDE_md=CLAUDE)
    lignes, refus = d.carte(tmp_path)
    assert refus
    assert lignes[-1] == "carte : CLAUDE.md n'est pas lié par README.md"


def test_carte_lien_sur_deux_lignes_et_code_en_ligne(tmp_path):
    ecrire(
        tmp_path,
        README_md="# Essai\n\nLes commandes sont dans [les\ncommandes](CLAUDE.md#commandes).\n",
        CLAUDE_md=CLAUDE,
    )
    assert d.carte(tmp_path) == (["carte : 1 fichier .md à la racine, lié"], False)
    ecrire(tmp_path, README_md=README + "\nUn exemple : `[x](NOTICE.md)`.\n", NOTICE_md="# N\n")
    lignes, refus = d.carte(tmp_path)
    assert refus
    assert lignes[-1] == f"carte : NOTICE.md {NON_LIE}"


def test_carte_lien_html_ne_compte_pas(tmp_path):
    """Un lien HTML, que GitHub rend, ne compte pas : la carte demande un lien Markdown."""
    ecrire(
        tmp_path,
        README_md=README + '\n<a href="NOTICE.md">la notice</a>\n',
        CLAUDE_md=CLAUDE,
        NOTICE_md="# N\n",
    )
    lignes, refus = d.carte(tmp_path)
    assert refus
    assert lignes[-1] == f"carte : NOTICE.md {NON_LIE}"


def test_liens_apres_un_commentaire_court():
    """`<!-->` et `<!--->` sont des commentaires complets : le lien qui les suit est rendu par
    GitHub (`gh api markdown`, le 07/11/2026), et compte, même avant un `-->` plus loin."""
    assert d.liens("Voir <!--> [N](NOTICE.md) -->\n") == ["NOTICE.md"]
    assert d.liens("Voir <!---> [N](NOTICE.md) -->\n") == ["NOTICE.md"]
    assert d.liens("Voir <!-- [N](NOTICE.md) -->\n") == []


def test_ecart_connu_un_bloc_dans_une_citation():
    """Un écart connu, dans la liste des faux passages de `docs/modele/documentation.md` (« Les
    écarts connus au rendu de GitHub ») : un bloc clôturé dans une citation n'est pas vu comme du
    code, et son lien compte, alors que GitHub n'en rend aucun."""
    assert d.liens("> ~~~\n> [n](N.md)\n> ~~~\n") == ["N.md"]


def test_ecart_connu_un_commentaire_ferme_par_trois_tirets():
    """Un écart connu, dans la liste des faux refus de `docs/modele/documentation.md` : un
    commentaire fermé par `--->` dans un paragraphe n'en est pas un pour GitHub, qui rend le lien
    qu'il contient (`gh api markdown`, le 07/11/2026) ; la carte ne le compte pas."""
    assert d.liens("Voir <!-- a - [n](NOTICE.md) --->\n") == []


def test_carte_lit_un_fichier_mal_encode(tmp_path):
    (tmp_path / "README.md").write_bytes(b"# \xff\xfe\x80\n\n[CLAUDE.md](CLAUDE.md)\n")
    (tmp_path / "CLAUDE.md").write_bytes(b"# \x80\n\n## Ce qui fait foi\n\n- [N](NOTICE.md)\n")
    (tmp_path / "NOTICE.md").write_bytes(b"\xff")
    assert d.carte(tmp_path) == (["carte : 2 fichiers .md à la racine, tous liés"], False)


def test_affichable_remplace_les_caracteres_de_controle():
    assert d._affichable("a\x1b[31mb\nc\x7f.md") == "a?[31mb?c?.md"
    assert d._affichable("état — ok.md") == "état — ok.md"
    # Sous Linux, un nom qui n'est pas de l'UTF-8 arrive avec un « surrogate », que stdout, en
    # UTF-8 strict, refuserait d'écrire.
    assert d._affichable("\udcff.md") == "?.md"
    assert d._affichable("a\x01b\nc\x7fd") == "a?b?c?d"
    # Les séparateurs de ligne et de paragraphe coupent aussi une ligne (`splitlines`).
    assert d._affichable(f"a{chr(0x2028)}b{chr(0x2029)}c") == "a?b?c"


def test_carte_affiche_un_nom_a_caractere_de_controle(tmp_path, monkeypatch):
    """Windows refuse ces noms : `os.listdir` et `is_file` sont simulés pour eux."""
    ecrire(tmp_path, README_md=README, CLAUDE_md=CLAUDE)
    noms = ["README.md", "CLAUDE.md", "a\x1bb.md", "\udcff.md"]
    monkeypatch.setattr(d.os, "listdir", lambda racine: list(noms))
    vrai = d.Path.is_file
    monkeypatch.setattr(d.Path, "is_file", lambda self: self.name in noms[2:] or vrai(self))
    assert d.carte(tmp_path) == (
        [
            "carte : 3 fichiers .md à la racine, 2 non liés",
            f"carte : a?b.md {NON_LIE}",
            f"carte : ?.md {NON_LIE}",
        ],
        True,
    )


@pytest.mark.skipif(sys.platform == "win32", reason="Windows refuse un saut de ligne dans un nom")
def test_carte_nom_reel_a_caractere_de_controle(tmp_path):
    ecrire(tmp_path, README_md=README, CLAUDE_md=CLAUDE)
    (tmp_path / "a\nb.md").write_text("# N\n", encoding="utf-8")
    lignes, refus = d.carte(tmp_path)
    assert refus
    assert lignes[-1] == f"carte : a?b.md {NON_LIE}"


def test_liens_et_cible_locale(tmp_path):
    texte = (
        "[a](un.md) ![i](deux.png)\n"
        '[t](trois.md "titre") [c](<quatre et cinq.md>)\n'
        "[![badge](six.png)](sept.md)\n"
        "[a [b] c](huit.md)\n"
        "[a [b](neuf.md) c](non1.md)\n"
        "[sur deux\nlignes](dix.md#ancre)\n"
        "`[code](non2.md)` et ``[x](non3.md)``\n"
        "<!-- [commentaire](non4.md) -->\n"
        "```\n[bloc](non5.md)\n```\n"
        "~~~~\n[bloc](non6.md)\n~~~~\n"
        "```\n~~~\n[bloc](non7.md)\n```\n"
        "```bash```\n[après](onze.md)\n"
        "\\[échappé](non8.md)\n"
        "[texte\n\ncoupé par un paragraphe](non9.md)\n"
        "[voir][ref] et [ref2][]\n"
        "\n"
        "[ref]: douze.md\n"
        "[ref2]:\n  <treize.md>\n"
        "\n"
        "[^1]: une note, pas un lien\n"
    )
    assert d.liens(texte) == [
        "un.md",
        "deux.png",
        "trois.md",
        "quatre et cinq.md",
        "six.png",
        "sept.md",
        "huit.md",
        "neuf.md",
        "dix.md#ancre",
        "onze.md",
        "douze.md",
        "treize.md",
    ]
    assert d.liens(texte.replace("\n", "\r\n")) == d.liens(texte)
    # L'ordre est celui où les liens paraissent, celui d'une référence étant celui de son emploi.
    assert d.liens("[b][r] puis [a](un.md)\n\n[r]: zero.md\n") == ["zero.md", "un.md"]
    for cible in (
        "https://x", "mailto:a", "#état", "../hors.md", "docs/../../hors.md", "", "//CLAUDE.md",
    ):
        assert d.cible_locale(cible, tmp_path) is None, cible
    assert d.cible_locale("./CLAUDE.md#état", tmp_path) == "CLAUDE.md"
    assert d.cible_locale("docs/a%20b.md", tmp_path) == "docs/a b.md"
    assert d.cible_locale("/docs/", tmp_path) == "docs"
    assert d.cible_locale("docs/a.md?plain=1#l1", tmp_path) == "docs/a.md"
    assert d.cible_locale("docs/../CLAUDE.md", tmp_path) == "CLAUDE.md"
    assert d.cible_locale("%C3%A9tat.md", tmp_path) == "état.md"
    assert d.cible_locale("CLAUDE\\.md", tmp_path) == "CLAUDE.md"


def test_liens_de_reference():
    """Un lien de référence, `[texte][x]`, `[x][]` ou `[x]`, compte par son emploi, quand une
    définition `[x]: cible` de son étiquette (sans égard à la casse ni aux blancs) est dans le
    texte ; la première définition l'emporte. Une définition seule n'est pas un lien, ni une
    définition qui coupe un paragraphe, ni une définition dans un bloc de code."""
    texte = (
        "[plein][Note] [note][] [NOTE]\n"
        "[sur\ndeux] et ![image][sur deux]\n"
        "[a][absente](suite.md)\n"
        "[^1] et [jamais] et [bloc]\n"
        "\n"
        "[note]: notice.md\n"
        "[NOTE]: autre.md\n"
        "[sur deux]: <deux.md> \"titre\"\n"
        "[seule]: seule.md\n"
        "\n"
        "Une ligne de prose\n"
        "[jamais]: coupe.md\n"
        "\n"
        "```\n[bloc]: bloc.md\n```\n"
    )
    assert d.liens(texte) == [
        "notice.md", "notice.md", "notice.md", "deux.md", "deux.md", "suite.md",
    ]
    # Une définition peut suivre un titre ; son titre peut tenir sur la ligne suivante, et une
    # autre définition la suivre ; un reste sur sa ligne en fait du texte (CommonMark).
    assert d.liens("# Titre\n[t]: titre.md\n\n[voir][t]\n") == ["titre.md"]
    # Une ligne de blancs sépare comme une ligne vide : la définition qui la suit en est une.
    assert d.liens("texte\n   \n[r]: r.md\n\n[voir][r]\n") == ["r.md"]
    assert d.liens('[a][a] [b][b]\n\n[a]: a.md\n  "titre"\n[b]: b.md\n') == ["a.md", "b.md"]
    assert d.liens("[voir][r]\n\n[r]: r.md suite\n") == []
    assert d.liens('[voir][r]\n\n[r]: r.md "titre" suite\n') == []
    # Un lien dans le texte d'une référence pleine l'emporte, et son étiquette reste un lien
    # (CommonMark, `[foo [bar](/uri)][ref]`).
    assert d.liens("[a [b](c.md) d][r]\n\n[r]: r.md\n") == ["c.md", "r.md"]
    # Une étiquette blanche, ou de plus de 999 caractères, n'en est pas une.
    assert d.liens("[t][ ]\n\n[ ]: blanc.md\n") == []
    for n, attendu in ((999, ["long.md"]), (1000, [])):
        assert d.liens(f"[t][{'a' * n}]\n\n[{'a' * n}]: long.md\n") == attendu, n
    # Les définitions peuvent se lire dans un autre texte, le fichier entier d'une section.
    section = "- La [notice][n].\n"
    assert d.liens(section) == []
    assert d.liens(section, document="# T\n\n" + section + "\n# U\n\n[n]: NOTICE.md\n") == [
        "NOTICE.md"
    ]
    assert d.liens("[n]: NOTICE.md\n", document="[voir][n]\n\n[n]: NOTICE.md\n") == []


def lien_de_dossier(lien, cible):
    """Un lien symbolique vers un dossier ; sous Windows sans le droit d'en créer, une jonction."""
    try:
        lien.symlink_to(cible, target_is_directory=True)
    except OSError:
        if sys.platform != "win32":
            raise
        subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(lien), str(cible)], check=True, capture_output=True
        )


def test_cible_locale_refuse_une_sortie_par_un_lien(tmp_path):
    racine = tmp_path / "racine"
    (racine / "docs").mkdir(parents=True)
    dehors = tmp_path / "dehors"
    dehors.mkdir()
    lien_de_dossier(racine / "lien", dehors)
    assert d.cible_locale("lien/x.md", racine) is None
    assert d.cible_locale("docs/x.md", racine) == "docs/x.md"


def test_cible_locale_sans_reseau(tmp_path, monkeypatch):
    """Une barre oblique inverse restée après les échappements n'est jamais un chemin du dépôt, et
    `resolve` ne la voit pas : sous Windows, deux en tête nomment un partage réseau, que `resolve`
    ouvrirait au `SessionStart`, au-delà du délai du hook. L'espion n'ouvre jamais rien : rouge, ce
    test ne touche pas le réseau."""
    vus = []
    resolve = d.Path.resolve

    def espion(self, *args, **kwargs):
        if "hote.exemple.org" in str(self):
            vus.append(str(self))
            raise OSError("pas de réseau dans un test")
        return resolve(self, *args, **kwargs)

    monkeypatch.setattr(d.Path, "resolve", espion)
    b = chr(92)  # les outils décodent les barres obliques inverses écrites en clair
    partage = f"{b * 4}hote.exemple.org{b * 2}p{b * 2}x.md"  # deux en tête, une fois lues
    readme = (
        f"# E\n\n[CLAUDE.md](CLAUDE.md) [p]({partage}) [q](</{partage}>)\n"
        "[r](%5C%5Chote.exemple.org%5Cx.md)\n"
    )
    arbre(tmp_path, {"README.md": readme, "CLAUDE.md": "# C\n\nDu texte.\n"})
    assert d.gabarits_vides(tmp_path) == []
    assert vus == []
    # Le même lien, sous Linux, ne nomme pas un sous-dossier : GitHub ne lit pas `\` comme un
    # séparateur, et la cible n'est locale nulle part.
    arbre(tmp_path, {"docs/x.md": ""})
    assert d.cible_locale(f"docs{b}x.md", tmp_path) is None


def test_cible_locale_sans_lecteur(tmp_path, monkeypatch):
    """Sous Windows, une cible qui porte un deux-points n'est pas locale, et rien ne touche le
    lecteur qu'il nomme : un chemin qui nomme un lecteur (`Z:`) est un chemin absolu, que `resolve`
    ouvrirait au `SessionStart` (un lecteur réseau injoignable attendrait au-delà du délai du hook).
    - En tête, le schéma ne le voit pas, puisqu'il ne lit que la cible brute : `./Z:/x.md`,
      `/Z:/x.md`, `%5A:/x.md` ou `./Q:x.md`.
    - Plus loin (`docs/Z:x.md`), Windows le lit encore : en mode non strict, `resolve` remonte
      jusqu'à un dossier qui existe, y joint `Z:x.md`, qui repart du lecteur, puis lit l'état de ce
      chemin.
    Un nom de fichier Windows ne porte jamais de deux-points : la cible est refusée avant
    `resolve`, `docs/a:b.md` comprise. Sous Linux, un deux-points est un caractère comme un autre,
    sans lecteur : la cible reste locale, en tête comme plus loin, et un fichier `C:notes.md` de la
    racine peut être lié (`./C:notes.md`).
    Les espions lisent `resolve`, et l'état d'un chemin (`os.stat`), là où se fait l'accès. Ils
    n'ouvrent jamais un lecteur : rouge, ce test ne touche pas le réseau."""
    vus, lecteurs = [], []
    resolve, stat = d.Path.resolve, os.stat

    def espion_resolve(self, *args, **kwargs):
        vus.append(str(self))
        return resolve(self, *args, **kwargs)

    def espion_stat(chemin, *args, **kwargs):
        if isinstance(chemin, (str, os.PathLike)):
            lecteur = PureWindowsPath(os.fspath(chemin)).drive.upper()
            if lecteur.endswith(("Z:", "Q:")):
                lecteurs.append(os.fspath(chemin))
                raise OSError("aucun lecteur ouvert dans un test")
        return stat(chemin, *args, **kwargs)

    (tmp_path / "docs").mkdir()
    monkeypatch.setattr(d.Path, "resolve", espion_resolve)
    monkeypatch.setattr(os, "stat", espion_stat)
    cibles = {
        "./Z:/x.md": "Z:/x.md",
        "/Z:/x.md": "Z:/x.md",
        "%5A:/x.md": "Z:/x.md",
        "./Q:x.md": "Q:x.md",
        "./C:notes.md": "C:notes.md",
        "docs/Z:x.md": "docs/Z:x.md",
        "docs/%5A:x.md": "docs/Z:x.md",
        "docs/Z:/x.md": "docs/Z:/x.md",
        "docs/a:b.md": "docs/a:b.md",
    }
    for cible, attendu in cibles.items():
        vus.clear()
        local = d.cible_locale(cible, tmp_path)
        if sys.platform == "win32":
            assert (local, vus) == (None, []), cible
        else:
            assert local == attendu, cible
    assert lecteurs == []


# --- une section, et un texte sans blocs ni commentaires, que lisent d'autres scripts ---------


def test_section_niveau():
    """Avec `niveau`, seul un titre de ce niveau compte ; sans lui, tous les niveaux."""
    texte = "# T\n\n### Écarts à la spec\n\n- trois\n\n## Écarts à la spec\n\n- deux\n"
    assert d.section(texte, "Écarts à la spec", niveau=2) == "\n- deux\n"
    assert d.section("### Écarts à la spec\n\n- x\n", "Écarts à la spec", niveau=2) is None
    assert d.section(texte, "Écarts à la spec", niveau=3) == "\n- trois\n"
    assert d.section(texte, "Écarts à la spec") == "\n- trois\n\n\n\n- deux\n"


def test_section_absente_ou_vide():
    assert d.section("# T\n\nx\n", "Écarts à la spec") is None
    assert d.section("", "Écarts à la spec") is None
    assert d.section("## Écarts à la spec\n## Suite\n", "Écarts à la spec") == ""
    # un titre dans un bloc de code ou dans un bloc de commentaire n'ouvre rien
    assert d.section("```\n## Écarts à la spec\n```\n", "Écarts à la spec") is None
    assert d.section("<!--\n## Écarts à la spec\n-->\n", "Écarts à la spec") is None


def test_section_nfd_et_casse():
    """Le titre se compare en NFC, sans égard à la casse ; les lignes rendues sont celles d'origine,
    en LF : un corps en NFD est rendu en NFD."""
    nfd = unicodedata.normalize("NFD", "## Écarts à la spec\n\nDéjà vu.\n")
    rendu = d.section(nfd, "écarts à la spec")
    assert rendu == unicodedata.normalize("NFD", "\nDéjà vu.\n")
    assert rendu != "\nDéjà vu.\n"
    assert d.section("## ÉCARTS À LA SPEC\n\nx\n", "Écarts à la spec") == "\nx\n"
    titre_nfd = unicodedata.normalize("NFD", "Écarts à la spec")
    assert d.section("## Écarts à la spec\n\nx\n", titre_nfd) == "\nx\n"
    assert d.section("## Écarts à la spec\r\n\r\nx\r\n", "Écarts à la spec") == "\nx\n"


def test_section_bornee():
    """Sans `bornee`, une section court jusqu'au titre suivant de même niveau ou d'un niveau
    supérieur ; avec, jusqu'au premier titre, quel que soit son niveau, ou au premier séparateur.
    Un séparateur dans un bloc de code ne borne rien."""
    texte = "## A\n\n- x\n\n---\n\n### Task 1: y\n- z\n"
    assert "### Task 1: y" in d.section(texte, "a")
    assert d.section(texte, "a", bornee=True) == "\n- x\n"
    assert d.section("## A\n\n- x\n### B\n- z\n", "a", bornee=True) == "\n- x"
    for separateur in ("***", "___", " - - -"):
        assert d.section(f"## A\n\n- x\n{separateur}\n- z\n", "a", bornee=True) == "\n- x"
    assert d.section("## A\n\n```\n---\n```\n- x\n", "a", bornee=True) == "\n```\n---\n```\n- x\n"
    assert d.section("## A\n\n- x\n\n## B\n", "a", niveau=2, bornee=True) == "\n- x\n"


def test_sections_une_par_titre():
    """`sections` rend chaque section du titre à part, dans l'ordre ; `section` les joint, ou rend
    `None` quand il n'y en a aucune."""
    texte = "## A\n\n- x\n\n## B\n\n## A\n\n- y\n"
    assert d.sections(texte, "a", niveau=2, bornee=True) == ["\n- x\n", "\n- y\n"]
    assert d.section(texte, "a", niveau=2, bornee=True) == "\n- x\n\n\n\n- y\n"
    assert d.sections("## B\n", "a") == []
    assert d.section("## B\n", "a") is None


def test_debut_de_bloc():
    """Ce qui peut précéder, sur sa ligne, un `<!--` qui ouvre un bloc de commentaire : au plus
    trois espaces, une puce, un numéro ou `>` ; pas un texte."""
    ouverture = re.compile(d.DEBUT_DE_BLOC + "<!--", re.MULTILINE)
    for ligne in ("<!-- x", "   <!-- x", "- <!-- x", "1. <!-- x", "> <!-- x"):
        assert ouverture.search("a\n\n" + ligne), ligne
    for ligne in ("texte <!-- x", "    <!-- x", "- [ ] case <!-- x"):
        assert not ouverture.search("a\n\n" + ligne), ligne


# Le motif d'avant, ambigu : l'espace qui suit un `>` se prenait par `[ \t]?` ou par le ` {0,3}` du
# tour suivant, celles qui suivent une puce par `[ \t]+` ou par ce même ` {0,3}`. Il recule de façon
# exponentielle : il ne sert ici que de référence, sur des chaînes courtes.
DEBUT_DE_BLOC_AMBIGU = r"^(?: {0,3}(?:>[ \t]?|(?:[-*+]|\d{1,9}[.)])[ \t]+))* {0,3}"
# Des lignes sans `<!--` qui font reculer un motif ambigu à chaque niveau.
LIGNES_SANS_COMMENTAIRE = "> " * 40 + "\n\n" + "-  " * 40 + "\n"


def test_debut_de_bloc_reconnait_ce_que_reconnaissait_l_ancien():
    """Réécrit sans ambiguïté, le motif reconnaît exactement ce que reconnaissait l'ancien : toute
    chaîne de six caractères au plus, sur un alphabet qui couvre chaque branche, suivie de `<!--`."""
    neuf = re.compile(d.DEBUT_DE_BLOC + "<!--")
    ancien = re.compile(DEBUT_DE_BLOC_AMBIGU + "<!--")
    for longueur in range(7):
        for lettres in itertools.product((" ", "\t", ">", "-", "1", ")", "a"), repeat=longueur):
            chaine = "".join(lettres) + "<!--"
            assert bool(neuf.fullmatch(chaine)) == bool(ancien.fullmatch(chaine)), repr(chaine)


def test_quarante_citations_sans_commentaire_se_lisent_vite(tmp_path, env_isole):
    """Une ligne de 40 `> `, puis une de 40 puces suivies de deux espaces, sans `<!--` : la licence
    et la carte se lisent en moins de 2 s. Le README les porte, et CLAUDE.md aussi, dont la carte lit
    « Ce qui fait foi » par `section`. Le contrôle tourne dans un sous-processus tué au bout de
    30 s : un recul ne fige pas la suite."""
    ecrire(
        tmp_path,
        README_md=README + "\n" + LIGNES_SANS_COMMENTAIRE,
        CLAUDE_md=CLAUDE + "\n" + LIGNES_SANS_COMMENTAIRE,
        LICENSE="MIT License\n",
    )
    mesure = (
        "import sys, time\n"
        "import documentation\n"
        "debut = time.perf_counter()\n"
        "code = documentation.main(['--racine', sys.argv[1]])\n"
        "print('mesure', code, time.perf_counter() - debut)\n"
    )
    try:
        r = subprocess.run(
            [sys.executable, "-B", "-c", mesure, str(tmp_path)],
            cwd=SCRIPTS,
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
            env=env_isole(),
            timeout=30,
        )
    except subprocess.TimeoutExpired:
        pytest.fail("la lecture ne finit pas en 30 s : le motif recule")
    mesures = [ligne.split() for ligne in r.stdout.splitlines() if ligne.startswith("mesure ")]
    assert mesures, r.stdout + r.stderr
    _, code, duree = mesures[-1]
    assert code == "0", r.stdout + r.stderr
    assert float(duree) < 2, r.stdout


def test_sans_bloc_ni_commentaire():
    """Les blocs de code clôturés vidés et les commentaires fermés retirés, leurs fins de ligne
    gardées ; le code en ligne reste, et protège le `<!--` qu'il contient. Le texte en LF."""
    texte = "a\n<!-- x\ny -->\n```\nz\n```\n`<!-- k -->` b\n"
    assert d.sans_bloc_ni_commentaire(texte) == "a\n\n\n\n\n\n`<!-- k -->` b\n"
    assert d.sans_bloc_ni_commentaire("a\r\n<!-- x -->b\r\n") == "a\nb\n"


# --- le gabarit resté vide -------------------------------------------------------------------

MARQUEUR = "garde le marqueur *AAAA-MM-JJ* du gabarit"
VIDE = "corps vide (titres et consignes seulement)"
DOSSIER = "dossier sans autre fichier que README.md"
AUCUN = "le README ne lie aucun document du dépôt"


def arbre(racine, fichiers):
    """Écrit les fichiers, nommés par leur chemin relatif en `/`, leurs dossiers créés ; un texte
    tel quel (en CRLF s'il l'est), des octets bruts."""
    for chemin, contenu in fichiers.items():
        f = racine / chemin
        f.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(contenu, bytes):
            f.write_bytes(contenu)
        else:
            f.write_text(contenu, encoding="utf-8", newline="")
    return racine


def test_marqueur(tmp_path):
    arbre(
        tmp_path,
        {
            "README.md": "# E\n\nLe [cadrage](docs/cadrage.md).\n",
            "docs/cadrage.md": "# Cadrage\n\n- **Date** : *AAAA-MM-JJ*\n\nUn texte.\n",
        },
    )
    assert d.gabarits_vides(tmp_path) == [f"docs/cadrage.md : {MARQUEUR}"]
    # Un constat par chemin, la première règle qui touche : le marqueur avant le corps vide.
    arbre(tmp_path, {"docs/cadrage.md": "# Cadrage\n\n*AAAA-MM-JJ*\n"})
    assert d.gabarits_vides(tmp_path) == [f"docs/cadrage.md : {MARQUEUR}"]
    # Cité dans un bloc de code ou entre accents graves, le marqueur ne compte pas.
    for cite in (
        "```\n- **Date** : *AAAA-MM-JJ*\n```\n",
        "Le marqueur `*AAAA-MM-JJ*` se remplace par la date.\n",
    ):
        arbre(tmp_path, {"docs/cadrage.md": f"# Cadrage\n\n{cite}"})
        assert d.gabarits_vides(tmp_path) == [], cite
    # Seul le marqueur en italique compte : nu, c'est un nom de dossier ou de fichier daté.
    arbre(tmp_path, {"docs/cadrage.md": "# Cadrage\n\nLes dossiers AAAA-MM-JJ-nom/ par lot.\n"})
    assert d.gabarits_vides(tmp_path) == []


def test_corps_vide(tmp_path):
    vide = (
        "# Un\n## Deux\n### Trois\n#### Quatre\n##### Cinq\n###### Six\n\n"
        "<!-- Une consigne\n     sur trois\n     lignes. -->\n"
        "*Une consigne en italique.*\n"
        "_Une autre consigne._\n"
        "\n"
    )
    arbre(tmp_path, {"README.md": "# E\n\nLe [brief](docs/brief.md).\n", "docs/brief.md": vide})
    assert d.gabarits_vides(tmp_path) == [f"docs/brief.md : {VIDE}"]
    arbre(tmp_path, {"docs/brief.md": ""})
    assert d.gabarits_vides(tmp_path) == [f"docs/brief.md : {VIDE}"]
    # Un document se reconnaît à son suffixe, sans égard à la casse.
    arbre(tmp_path, {"README.md": "# E\n\nLa [note](docs/NOTE.MD).\n", "docs/NOTE.MD": vide})
    assert d.gabarits_vides(tmp_path) == [f"docs/NOTE.MD : {VIDE}"]
    arbre(tmp_path, {"README.md": "# E\n\nLe [brief](docs/brief.md).\n"})
    for corps in (
        "Une ligne ordinaire.\n",
        "```\n# Une ligne dans un bloc de code\n```\n",
        "*Une consigne* et *une autre*\n",
        "####### Sept dièses ne font pas un titre.\n",
    ):
        arbre(tmp_path, {"docs/brief.md": vide + corps})
        assert d.gabarits_vides(tmp_path) == [], corps


def test_dossier(tmp_path):
    arbre(
        tmp_path,
        {
            "README.md": "# E\n\nLes [décisions](docs/decisions/), [ici aussi](docs/decisions).\n",
            "docs/decisions/README.md": "# Décisions\n\nUne par fichier.\n",
        },
    )
    assert d.gabarits_vides(tmp_path) == [f"docs/decisions/ : {DOSSIER}"]
    arbre(tmp_path, {"docs/decisions/.gitkeep": ""})
    assert d.gabarits_vides(tmp_path) == [f"docs/decisions/ : {DOSSIER}"]
    arbre(tmp_path, {"docs/decisions/0001-un-choix.md": ""})
    assert d.gabarits_vides(tmp_path) == []
    (tmp_path / "docs/decisions/0001-un-choix.md").unlink()
    (tmp_path / "docs/decisions/anciennes").mkdir()
    assert d.gabarits_vides(tmp_path) == []


def test_mis_de_cote(tmp_path):
    """Le registre, les plans et les fichiers d'ADR ne sont pas lus ; le `README.md` du dossier des
    ADR, si."""
    arbre(
        tmp_path,
        {
            "README.md": (
                "# E\n\n[r](docs/registre.md) [R](REGISTRE.md) [p](.claude/plans/2026-11-06-x.md)\n"
                "[a](docs/decisions/0001-x.md) [b](docs/adr/0002-y.md)\n"
            ),
            "docs/registre.md": "",
            "REGISTRE.md": "",
            ".claude/plans/2026-11-06-x.md": "",
            "docs/decisions/0001-x.md": "# Un choix\n\n- **Date** : *AAAA-MM-JJ*\n",
            "docs/adr/0002-y.md": "",
        },
    )
    assert d.gabarits_vides(tmp_path) == []
    arbre(tmp_path, {"README.md": "# E\n\n[Les décisions](docs/decisions/README.md)\n"})
    arbre(tmp_path, {"docs/decisions/README.md": "# Décisions\n"})
    assert d.gabarits_vides(tmp_path) == [f"docs/decisions/README.md : {VIDE}"]
    arbre(tmp_path, {"README.md": "# E\n\n[Les ADR](docs/adr/README.md)\n"})
    arbre(tmp_path, {"docs/adr/README.md": "# ADR\n"})
    assert d.gabarits_vides(tmp_path) == [f"docs/adr/README.md : {VIDE}"]
    # Le dossier des plans échappe aussi à la règle du dossier : la clôture d'un lot supprime son
    # plan, et le dossier reste, vide ou réduit à `.gitkeep`.
    (tmp_path / ".claude/plans/2026-11-06-x.md").unlink()
    arbre(tmp_path, {"README.md": "# E\n\n[Les plans](.claude/plans/)\n"})
    arbre(tmp_path, {".claude/plans/.gitkeep": ""})
    assert d.gabarits_vides(tmp_path) == []


def test_readme_ne_lie_rien(tmp_path):
    arbre(tmp_path, {"README.md": "# E\n\nLe [site](https://exemple.org/a.md), [ici](#e).\n"})
    assert d.gabarits_vides(tmp_path) == [AUCUN]
    arbre(
        tmp_path,
        {
            "README.md": "# E\n\n[CLAUDE.md](CLAUDE.md), [la doc](docs/).\n",
            "CLAUDE.md": "# C\n\nDu texte.\n",
            "docs/a.md": "Du texte.\n",
        },
    )
    assert d.gabarits_vides(tmp_path) == []
    (tmp_path / "README.md").unlink()
    assert d.gabarits_vides(tmp_path) == ["pas de README.md"]
    arbre(tmp_path, {"readme.md": "# E\n\n[CLAUDE.md](CLAUDE.md)\n"})  # la casse compte
    assert d.gabarits_vides(tmp_path) == ["pas de README.md"]


def test_ignores(tmp_path):
    arbre(
        tmp_path,
        {
            "README.md": (
                "# E\n\n![capture](docs/capture.png) [script](scripts/vide.py)\n"
                "[site](https://exemple.org/vide.md) [absent](docs/absent.md) [mal](docs/mal.md)\n"
            ),
            "docs/capture.png": b"\x89PNG\r\n",
            "scripts/vide.py": "",
            "docs/mal.md": b"\xff\xfe\x00",
        },
    )
    assert d.gabarits_vides(tmp_path) == []
    arbre(tmp_path, {"README.md": "# E\n\n![capture](docs/capture.png)\n"})
    assert d.gabarits_vides(tmp_path) == [AUCUN]


def test_gabarits_vides_sans_sous_processus(tmp_path, monkeypatch):
    """Le contrôle tourne au `SessionStart`, hors du budget des lectures de gh : aucun
    sous-processus, même à la racine d'un dépôt git."""

    def interdit(*_, **__):
        raise AssertionError("sous-processus")

    monkeypatch.setattr(d.subprocess, "run", interdit)
    monkeypatch.setattr(d.subprocess, "Popen", interdit)
    (tmp_path / ".git").mkdir()
    arbre(tmp_path, {"README.md": "# E\n\n[a](docs/a.md)\n", "docs/a.md": ""})
    assert d.gabarits_vides(tmp_path) == [f"docs/a.md : {VIDE}"]


def test_gabarits_vides_ordre_et_doublons(tmp_path):
    """Les constats suivent l'ordre des liens du README, un par chemin."""
    arbre(
        tmp_path,
        {
            "README.md": "# E\n\n[b](docs/b.md) [a](docs/a.md) [b encore](./docs/b.md#titre)\n",
            "docs/a.md": "",
            "docs/b.md": "# B\n\n*AAAA-MM-JJ*\n",
        },
    )
    assert d.gabarits_vides(tmp_path) == [f"docs/b.md : {MARQUEUR}", f"docs/a.md : {VIDE}"]


def test_gabarits_vides_lit_un_texte_en_crlf(tmp_path):
    arbre(
        tmp_path,
        {
            "README.md": (
                "# E\r\n\r\nLe [brief](docs/brief.md), le\r\n[cadrage](docs/cadrage.md).\r\n"
            ),
            "docs/brief.md": "# Brief\r\n\r\n<!-- Une\r\nconsigne. -->\r\n*En italique.*\r\n",
            "docs/cadrage.md": (
                "# Cadrage\r\n\r\n```\r\nUn bloc.\r\n```\r\n- **Date** : *AAAA-MM-JJ*\r\n"
            ),
        },
    )
    assert d.gabarits_vides(tmp_path) == [
        f"docs/brief.md : {VIDE}",
        f"docs/cadrage.md : {MARQUEUR}",
    ]


def test_gabarits_vides_chemins_pieges(tmp_path):
    racine = tmp_path / "racine"
    arbre(tmp_path, {"hors.md": ""})
    arbre(
        racine,
        {
            "README.md": "# E\n\n[Dehors](../hors.md), les [décisions](docs/d%C3%A9cisions/).\n",
            "docs/décisions/README.md": "# Décisions\n\nUne par fichier.\n",
        },
    )
    assert d.gabarits_vides(racine) == [f"docs/décisions/ : {DOSSIER}"]


@pytest.mark.skipif(sys.platform == "win32", reason="Windows refuse un saut de ligne dans un nom")
def test_gabarits_vides_nom_a_caractere_de_controle(tmp_path):
    arbre(tmp_path, {"README.md": "# E\n\n[Vide](docs/a%0Ab.md)\n", "docs/a\nb.md": ""})
    assert d.gabarits_vides(tmp_path) == [f"docs/a?b.md : {VIDE}"]


def test_gabarits_vides_en_ligne_de_commande(tmp_path, capsys, monkeypatch):
    """`--gabarits-vides` imprime un constat par ligne et rend toujours 0, une erreur comprise."""
    arbre(
        tmp_path,
        {
            "README.md": "# E\n\n[a](docs/a.md) [b](docs/b.md)\n",
            "docs/a.md": "",
            "docs/b.md": "# B\n\n*AAAA-MM-JJ*\n",
        },
    )
    assert d.main(["--racine", str(tmp_path), "--gabarits-vides"]) == 0
    assert capsys.readouterr().out.splitlines() == [
        f"documentation : docs/a.md : {VIDE}",
        f"documentation : docs/b.md : {MARQUEUR}",
    ]
    arbre(tmp_path, {"docs/a.md": "Du texte.\n", "docs/b.md": "Du texte.\n"})
    assert d.main(["--racine", str(tmp_path), "--gabarits-vides"]) == 0
    assert capsys.readouterr().out == ""

    def explose(racine):
        raise RuntimeError("boum")

    monkeypatch.setattr(d, "gabarits_vides", explose, raising=False)
    assert d.main(["--racine", str(tmp_path), "--gabarits-vides"]) == 0
    assert capsys.readouterr().out.splitlines() == [
        "documentation : gabarit resté vide : non lu (erreur)"
    ]


# --- les avertissements ----------------------------------------------------------------------

ETAT_41 = (
    "CLAUDE.md : « État » de 41 lignes, au-delà de 40 "
    "(le passé va au journal des versions ou aux publications)"
)
C_VERSION = "une version recopiée"
C_HEURE = "une heure recopiée"
C_ARBRE = "un arbre de fichiers"
C_MOT = "un mot qui date l'état, ou un lot au futur"
C_ISSUE = "une issue ou une PR citée"


def etat(n, titre="## État", apres=""):
    """Un `CLAUDE.md` dont la section « État » a `n` lignes non vides, séparées de lignes vides."""
    return "# E\n\n" + titre + "\n\n" + "\n\n".join(f"ligne {i}" for i in range(n)) + "\n" + apres


def readme(racine, cas):
    """Un `README.md` dont `cas` occupe la ligne 3."""
    return ecrire(racine, README_md="# E\n\n" + cas + "\n")


def test_etat_quarante_lignes_rien(tmp_path):
    ecrire(tmp_path, CLAUDE_md=etat(40))
    assert d.etat_trop_long(tmp_path) == []


def test_etat_quarante_et_une_lignes(tmp_path):
    ecrire(tmp_path, CLAUDE_md=etat(41))
    assert d.etat_trop_long(tmp_path) == [ETAT_41]


def test_etat_compte_titres_code_et_commentaires(tmp_path):
    corps = (
        "\n".join(f"ligne {i}" for i in range(35))
        + "\n### Sous-titre\n```\nun bloc\n```\n<!-- note -->\n"
    )
    ecrire(tmp_path, CLAUDE_md="# E\n\n## État\n\n" + corps)
    assert d.etat_trop_long(tmp_path) == []
    ecrire(tmp_path, CLAUDE_md="# E\n\n## État\n\n" + corps + "une de plus\n")
    assert d.etat_trop_long(tmp_path) == [ETAT_41]


@pytest.mark.parametrize("titre", ["## Commandes", "# Autre"])
def test_etat_s_arrete_au_titre_suivant(tmp_path, titre):
    suite = "\n" + titre + "\n\n" + "\n".join(f"suite {i}" for i in range(30)) + "\n"
    ecrire(tmp_path, CLAUDE_md=etat(30, apres=suite))
    assert d.etat_trop_long(tmp_path) == []


def test_etat_titre_en_minuscules(tmp_path):
    ecrire(tmp_path, CLAUDE_md=etat(41, titre="## état"))
    assert d.etat_trop_long(tmp_path) == [ETAT_41]


def test_etat_deux_sections_s_additionnent(tmp_path):
    texte = etat(21) + "\n## Autre\n\nrien\n\n" + etat(21).removeprefix("# E\n\n")
    ecrire(tmp_path, CLAUDE_md=texte)
    assert d.etat_trop_long(tmp_path) == [ETAT_41.replace("41", "42")]


def test_etat_sans_section(tmp_path):
    assert d.etat_trop_long(tmp_path) == []
    ecrire(tmp_path, CLAUDE_md="# E\n\n## Commandes\n\n" + "x\n" * 50)
    assert d.etat_trop_long(tmp_path) == []
    ecrire(tmp_path, CLAUDE_md=etat(50, titre="### État"))
    assert d.etat_trop_long(tmp_path) == []
    ecrire(tmp_path, CLAUDE_md=etat(50, titre="## Etat"))
    assert d.etat_trop_long(tmp_path) == []


def test_etat_crlf_et_bom(tmp_path):
    texte = "\ufeff" + etat(41).replace("\n", "\r\n")
    ecrire(tmp_path, CLAUDE_md=texte)
    assert d.etat_trop_long(tmp_path) == [ETAT_41]


def test_etat_ligne_d_espaces_vide(tmp_path):
    ecrire(tmp_path, CLAUDE_md=etat(40, apres="    \n"))
    assert d.etat_trop_long(tmp_path) == []


def test_claude_md_en_minuscules(tmp_path):
    ecrire(tmp_path, claude_md=etat(41))
    assert d.etat_trop_long(tmp_path) == []


def test_etat_dans_un_bloc_n_est_pas_une_section(tmp_path):
    ecrire(tmp_path, CLAUDE_md="# E\n\n```\n## État\n```\n\n" + "x\n" * 50)
    assert d.etat_trop_long(tmp_path) == []


COPIES = [
    (C_VERSION, "v1.2.3"),
    (C_VERSION, "1.2.3"),
    (C_VERSION, "Node 20.11.1"),
    (C_VERSION, "1.2.3-rc.1"),
    (C_VERSION, "2026.11.21"),
    (C_VERSION, "voir 1.2.3."),
    (C_HEURE, "7h15"),
    (C_HEURE, "7 h 15"),
    (C_HEURE, "19h00"),
    (C_HEURE, "07:15"),
    (C_HEURE, "12:30:45"),
    (C_HEURE, "1h30"),
    (C_HEURE, "7H15"),
    (C_ARBRE, "├── src"),
    (C_ARBRE, "└── x"),
    (C_ARBRE, "│   y"),
    (C_MOT, "actuellement"),
    (C_MOT, "Bientôt"),
    (C_MOT, "prochainement"),
    (C_MOT, "pour l'instant"),
    (C_MOT, "pour l’instant"),
    (C_MOT, "pour le moment"),
    (C_MOT, "à venir"),
    (C_MOT, "À terme"),
    (C_MOT, "prochain lot"),
    (C_MOT, "lot suivant"),
    (C_MOT, "prochaine version"),
    (C_MOT, "le lot 3 ajoutera"),
    (C_MOT, "lot #11 : les tests seront"),
    (C_MOT, "Sahara du lot 3"),
]


@pytest.mark.parametrize(("libelle", "cas"), COPIES)
def test_copie_exemples(tmp_path, libelle, cas):
    readme(tmp_path, cas)
    assert d.copies_du_readme(tmp_path) == [f"README.md, l. 3 : {libelle}"]


@pytest.mark.parametrize(
    "cas",
    [
        "127.0.0.1",
        "2026.11.21.1",
        "3.12",
        "v1.2",
        "1.2.3a",
        "x1.2.3",
        "a.1.2.3",
        "127.0.0.1:8000",
        "0.0.0.0:80",
        "fe80::1:23",
        "x:12:30",
        "localhost:3000",
        "16:9",
        "123:45",
        "2h",
        "|-- src",
        "actuellements",
        "le pilot suivant",
        "le lot 3 est fait",
        "il ajoutera",
        "lots suivants",
        "le slot 3 seront",
        "lot 3 : era",
    ],
)
def test_copie_contre_exemples(tmp_path, cas):
    readme(tmp_path, cas)
    assert d.copies_du_readme(tmp_path) == []


def test_copie_lignes_et_compte(tmp_path):
    arbre_de_fichiers = "\n".join(f"├── f{i}" for i in range(12))
    ecrire(tmp_path, README_md="# E\n\n\n\n```\n" + arbre_de_fichiers + "\n```\n")
    assert d.copies_du_readme(tmp_path) == [f"README.md, l. 6 : {C_ARBRE} (et 11 autres lignes)"]
    ecrire(tmp_path, README_md="# E\n\n├── a\ntexte\n├── b\n")
    assert d.copies_du_readme(tmp_path) == [f"README.md, l. 3 : {C_ARBRE} (et 1 autre ligne)"]


def test_copie_ordre_des_sortes(tmp_path):
    ecrire(tmp_path, README_md="# E\n\nprochainement\n├── src\n7h15\nv1.2.3\n")
    assert d.copies_du_readme(tmp_path) == [
        f"README.md, l. 6 : {C_VERSION}",
        f"README.md, l. 5 : {C_HEURE}",
        f"README.md, l. 4 : {C_ARBRE}",
        f"README.md, l. 3 : {C_MOT}",
    ]


def test_copie_commentaires(tmp_path):
    ecrire(tmp_path, README_md="# E\n\n<!-- un\ncommentaire\nde v0.0.1 -->\nv1.2.3\n")
    assert d.copies_du_readme(tmp_path) == [f"README.md, l. 6 : {C_VERSION}"]
    readme(tmp_path, "<!-- v1.2.3 -->")
    assert d.copies_du_readme(tmp_path) == []
    ecrire(tmp_path, README_md="# E\n\n```\n<!-- 7h15 -->\n```\n")
    assert d.copies_du_readme(tmp_path) == [f"README.md, l. 4 : {C_HEURE}"]
    ecrire(tmp_path, README_md="# E\n\n`<!--`\n4.5.6\n")
    assert d.copies_du_readme(tmp_path) == [f"README.md, l. 4 : {C_VERSION}"]
    ecrire(tmp_path, README_md="# E\n\n<!-- jamais fermé\n7.8.9\n")
    assert d.copies_du_readme(tmp_path) == []


def test_copie_code_en_ligne_et_commentaires(tmp_path):
    """Un code en ligne reste, et protège le `<!--` qu'il porte, dans la zone des commentaires
    (avant le dernier `-->`) comme après."""
    ecrire(tmp_path, README_md="# E\n\n`npm i x@1.2.3`\n\n<!-- note -->\n")
    assert d.copies_du_readme(tmp_path) == [f"README.md, l. 3 : {C_VERSION}"]
    ecrire(tmp_path, README_md="# E\n\nTexte `<!--` ici\n4.5.6\n<!-- fin -->\n")
    assert d.copies_du_readme(tmp_path) == [f"README.md, l. 4 : {C_VERSION}"]


def test_copie_et_issue_apres_un_commentaire_en_tete_de_ligne_pris_pour_du_code(tmp_path):
    """Limite connue, gardée exprès : un `<!--` en tête de ligne qu'un accent grave ouvert plus haut
    paraît mettre en code est lu comme du code, donc ne cache rien. GitHub, lui, cache la suite."""
    ecrire(tmp_path, README_md="# E\n\nUn `code\n<!-- jamais fermé` y\nv1.2.3\n")
    assert d.copies_du_readme(tmp_path) == [f"README.md, l. 5 : {C_VERSION}"]
    ecrire(tmp_path, README_md="# E\n\nUn `code\n<!-- jamais fermé` y\n#12\n")
    assert d.issues_citees(tmp_path) == [f"README.md, l. 5 : {C_ISSUE}"]


def test_zone_des_commentaires_des_avertissements(tmp_path):
    """Garde la zone des commentaires de la copie et de l'issue citée : le bloc qui suit un `<!--`
    jamais fermé en tête de ligne est caché ; une ligne qui cite deux fois une issue compte une
    fois ; et les deux limites écrites, un commentaire fermé qui enjambe un bloc laisse lire le
    bloc, et un `<!--` en tête de ligne fermé seulement dans un bloc cache la suite. Garde aussi
    la limite gardée exprès : un `<!--` ouvert au milieu d'une ligne et fermé plus bas, au-delà de
    son paragraphe, cache ce qui le sépare de sa fermeture, que GitHub montre."""
    ecrire(tmp_path, README_md="# E\n\n<!-- jamais fermé\n\n```\nv1.2.3\n```\n")
    assert d.copies_du_readme(tmp_path) == []
    ecrire(tmp_path, README_md="# E\n\nvoir #12 et https://github.com/o/d/issues/13\n")
    assert d.issues_citees(tmp_path) == ["README.md, l. 3 : une issue ou une PR citée"]
    ecrire(tmp_path, README_md="# E\n\n<!--\n```\nv1.2.3\n```\n-->\n")
    assert d.copies_du_readme(tmp_path) == ["README.md, l. 5 : une version recopiée"]
    ecrire(tmp_path, README_md="# E\n\n<!-- x\n```\n-->\n```\nv1.2.3\n")
    assert d.copies_du_readme(tmp_path) == []
    ecrire(tmp_path, README_md="# E\n\nTexte <!-- note\n\nv1.2.3 et #12\n\n<!-- consigne -->\n")
    assert d.copies_du_readme(tmp_path) == []
    assert d.issues_citees(tmp_path) == []


def test_copie_version_dans_un_bloc_de_code(tmp_path):
    ecrire(tmp_path, README_md="# E\n\n```\nnpm i x@1.2.3\n```\n")
    assert d.copies_du_readme(tmp_path) == [f"README.md, l. 4 : {C_VERSION}"]


def test_copie_readme_en_crlf(tmp_path):
    ecrire(tmp_path, README_md="# E\r\n\r\nUn.\r\n\r\nDeux.\r\n\r\n" + "x 1.2.3\r\n")
    assert d.copies_du_readme(tmp_path) == [f"README.md, l. 7 : {C_VERSION}"]


def test_bloc_jamais_ferme(tmp_path):
    ecrire(tmp_path, README_md="# E\n\n```\nv1.2.3\n#12\n")
    assert d.copies_du_readme(tmp_path) == [f"README.md, l. 4 : {C_VERSION}"]
    assert d.issues_citees(tmp_path) == []


def test_copie_separateur_unicode(tmp_path):
    ecrire(tmp_path, README_md="# E\n\nune ligne\u2028coupée\nv1.2.3\n")
    assert d.copies_du_readme(tmp_path) == [f"README.md, l. 4 : {C_VERSION}"]


def test_copie_lettre_accentuee_voisine(tmp_path):
    readme(tmp_path, "é1.2.3")
    assert d.copies_du_readme(tmp_path) == []
    readme(tmp_path, "lot 3 créera")
    assert d.copies_du_readme(tmp_path) == [f"README.md, l. 3 : {C_MOT}"]


def test_copie_commentaire_jamais_ferme_en_ligne(tmp_path):
    ecrire(tmp_path, README_md="# E\n\nTexte <!-- note\n\nv1.2.3\n")
    assert d.copies_du_readme(tmp_path) == [f"README.md, l. 5 : {C_VERSION}"]


def test_readme_mal_encode(tmp_path):
    arbre(tmp_path, {"README.md": b"# E\n\xff\nv1.2.3\n"})
    assert d.copies_du_readme(tmp_path) == [f"README.md, l. 3 : {C_VERSION}"]


@pytest.mark.parametrize(
    "cas",
    [
        "#12",
        "(#12)",
        "voir #12.",
        "compte/depot#55",
        "[i](https://github.com/o/d/issues/12)",
        "[p](../../issues/12)",
        "https://github.com/o/d/pull/3",
    ],
)
def test_issue_exemples(tmp_path, cas):
    readme(tmp_path, cas)
    assert d.issues_citees(tmp_path) == [f"README.md, l. 3 : {C_ISSUE}"]


@pytest.mark.parametrize(
    "cas",
    [
        "CLAUDE.md#12-intro",
        "[1. Intro](#1-intro)",
        "&#123;",
        "C#7",
        "#12a",
        "# 12",
        "[x](CLAUDE.md#12-intro)",
        "[x](#12)",
        "a/b/#12",
        "x.#12",
        "[r]: #12",
        "[r]: docs/a.md#12",
        "voir #12-intro",
        "##12",
        "x/o/d#12",
        "o/d#12-x",
    ],
)
def test_issue_contre_exemples(tmp_path, cas):
    readme(tmp_path, cas)
    assert d.issues_citees(tmp_path) == []


def test_issue_hors_du_code_et_des_commentaires(tmp_path):
    ecrire(tmp_path, README_md="# E\n\n```\n#000000\n```\n\n`#12`\n\n<!-- #12 -->\n")
    assert d.issues_citees(tmp_path) == []


def test_issue_url_nue_et_ancre_de_document(tmp_path):
    ecrire(
        tmp_path,
        README_md="# E\n\nhttps://github.com/o/d/issues/12\n\n[a](docs/a.md#12)\n",
    )
    assert d.issues_citees(tmp_path) == [f"README.md, l. 3 : {C_ISSUE}"]


def test_issue_compte_des_lignes(tmp_path):
    ecrire(tmp_path, README_md="# E\n\n#1\n#2\n#3\n")
    assert d.issues_citees(tmp_path) == [f"README.md, l. 3 : {C_ISSUE} (et 2 autres lignes)"]


def test_issue_casefold_et_cibles(tmp_path):
    readme(tmp_path, "ẞẞẞẞ [x](docs/a.md#12)")
    assert d.issues_citees(tmp_path) == []


def avertir(racine):
    """Une racine qui donne un constat de chaque sorte, dans le README et dans `CLAUDE.md`."""
    arbre(
        racine,
        {
            "README.md": "# E\n\n[v](docs/vide.md)\n\nv9.8.7\n#4242\n",
            "docs/vide.md": "",
            "CLAUDE.md": etat(41),
        },
    )
    return racine


GABARIT = f"docs/vide.md : {VIDE}"
VERSION_5 = f"README.md, l. 5 : {C_VERSION}"
ISSUE_6 = f"README.md, l. 6 : {C_ISSUE}"


def test_avertissements_ordre(tmp_path):
    avertir(tmp_path)
    assert d.avertissements(tmp_path) == [GABARIT, ETAT_41, VERSION_5, ISSUE_6]


def test_avertissements_ne_citent_aucun_texte(tmp_path):
    ecrire(
        tmp_path,
        README_md="# E\n\nv9.8.7\n23h41\nprochainement\n├──\n#4242\no/d#4343\n",
    )
    sortie = "\n".join(d.avertissements(tmp_path))
    assert "README.md, l. 3" in sortie
    for texte in ("9.8.7", "23h41", "prochainement", "├", "4242", "4343"):
        assert texte not in sortie


ERREURS = {
    "gabarits_vides": "gabarit resté vide : non lu (erreur)",
    "etat_trop_long": "« État » : non lu (erreur)",
    "copies_du_readme": "copie dans le README : non lue (erreur)",
    "issues_citees": "issue citée : non lue (erreur)",
}


@pytest.mark.parametrize("nom", list(ERREURS))
def test_avertissements_gardes(tmp_path, monkeypatch, nom):
    avertir(tmp_path)

    def explose(racine):
        raise RuntimeError("boum")

    monkeypatch.setattr(d, nom, explose)
    attendu = {
        "gabarits_vides": GABARIT,
        "etat_trop_long": ETAT_41,
        "copies_du_readme": VERSION_5,
        "issues_citees": ISSUE_6,
    }
    attendu[nom] = ERREURS[nom]
    assert d.avertissements(tmp_path) == list(attendu.values())


def test_avertissements_sans_sous_processus(tmp_path, monkeypatch):
    def interdit(*_, **__):
        raise AssertionError("sous-processus")

    monkeypatch.setattr(d.subprocess, "run", interdit)
    monkeypatch.setattr(d.subprocess, "Popen", interdit)
    (tmp_path / ".git").mkdir()
    avertir(tmp_path)
    assert d.avertissements(tmp_path) == [GABARIT, ETAT_41, VERSION_5, ISSUE_6]


def test_avertissements_en_nfd(tmp_path):
    ecrire(
        tmp_path,
        README_md="# E\n\n[CLAUDE.md](CLAUDE.md)\n\n"
        + unicodedata.normalize("NFD", "À venir")
        + "\n",
        CLAUDE_md=etat(41, titre=unicodedata.normalize("NFD", "## État")),
    )
    assert d.avertissements(tmp_path) == [ETAT_41, f"README.md, l. 5 : {C_MOT}"]


def test_readme_en_minuscules(tmp_path):
    ecrire(tmp_path, readme_md="# E\n\nv1.2.3\n#12\n")
    assert d.copies_du_readme(tmp_path) == []
    assert d.issues_citees(tmp_path) == []


def test_avertissements_temps(tmp_path):
    paragraphe = (
        "v1.2.3 à 7h15, actuellement\n"
        "`code` #12 voir o/d#3 https://github.com/o/d/issues/4\n"
        "│   ├── src\n"
        "<!-- une note -->\n"
        "```\n"
        "1.2.3 dans un bloc\n"
        "```\n"
        "le lot 3 ajoutera\n"
        "[x](#1-intro) &#123; C#7 ` seul\n"
        "texte ordinaire\n\n"
    )
    texte = (
        "# E\n\n"
        + paragraphe * 1000
        + "`"
        + "\n".join(f"ligne {i}" for i in range(300))
        + "\n\n"
        + "\n".join(f"<!-- note {i}" for i in range(1000))
        + "\n"
    )
    arbre(tmp_path, {"README.md": texte, "CLAUDE.md": etat(2000)})
    debut = time.process_time()
    constats = d.avertissements(tmp_path)
    duree = time.process_time() - debut
    print(f"avertissements : {duree:.2f} s")
    assert duree < 2.0, f"{duree:.2f} s"
    assert ETAT_41.replace("41", "2000") in constats


COMMENTAIRES_JAMAIS_FERMES = 2000


def test_avertissements_temps_commentaires_jamais_fermes(tmp_path):
    """La borne de la zone des commentaires : sans elle, chaque `<!--` jamais fermé relit tout le
    reste du texte, et le coût devient quadratique. Tout ce qui suit le premier est caché."""
    n = COMMENTAIRES_JAMAIS_FERMES
    texte = (
        "# E\n"
        + "".join(f"<!-- note {i}\n" for i in range(n))
        + "".join(f"texte {i} v1.2.3 et #12\n" for i in range(10_000 - 1 - n))
    )
    arbre(tmp_path, {"README.md": texte})
    debut = time.process_time()
    copies = d.copies_du_readme(tmp_path)
    issues = d.issues_citees(tmp_path)
    duree = time.process_time() - debut
    print(f"jamais fermés : {duree:.2f} s")
    assert duree < 2.0, f"{duree:.2f} s"
    assert (copies, issues) == ([], [])


def test_avertissements_en_ligne_de_commande(tmp_path, capsys, monkeypatch):
    avertir(tmp_path)
    attendu = [f"documentation : {c}" for c in (GABARIT, ETAT_41, VERSION_5, ISSUE_6)]
    for options in (
        ["--avertissements"],
        ["--gabarits-vides"],
        ["--avertissements", "--gabarits-vides"],
    ):
        assert d.main(["--racine", str(tmp_path), *options]) == 0
        assert capsys.readouterr().out.splitlines() == attendu

    def explose(racine):
        raise RuntimeError("boum")

    monkeypatch.setattr(d, "avertissements", explose)
    assert d.main(["--racine", str(tmp_path), "--avertissements"]) == 0
    assert capsys.readouterr().out.splitlines() == ["documentation : non lue (erreur)"]


# --- la ligne de commande --------------------------------------------------------------------


def test_main_codes(tmp_path, env_isole):
    env = env_isole()
    conforme = tmp_path / "conforme"
    conforme.mkdir()
    ecrire(conforme, README_md=README, CLAUDE_md=CLAUDE, LICENSE="MIT License\n")
    r = lancer("--racine", str(conforme), env=env)
    assert r.returncode == 0, r.stdout + r.stderr
    assert r.stdout.splitlines() == [
        "documentation : licence : LICENSE présent (nature code)",
        "documentation : carte : 1 fichier .md à la racine, lié",
    ]
    (conforme / "LICENSE").unlink()
    r = lancer("--racine", str(conforme), env=env)
    assert r.returncode == 1, r.stdout + r.stderr
    assert r.stdout.splitlines()[-1] == "documentation : refus"
    r = lancer("--racine", str(tmp_path / "absente-SENTINELLE"), env=env)
    assert r.returncode == 64, r.stdout + r.stderr
    assert "SENTINELLE" not in r.stdout + r.stderr
    r = lancer("--inconnue-SENTINELLE", env=env)
    assert r.returncode == 64, r.stdout + r.stderr
    assert "SENTINELLE" not in r.stdout + r.stderr
    r = lancer(env=env, cwd=conforme)  # sans --racine, le dossier courant
    assert r.returncode == 1, r.stdout + r.stderr
    assert d.main(["--help"]) == 0


def test_main_ne_cite_aucun_contenu(tmp_path, env_isole):
    ecrire(
        tmp_path,
        README_md="# SENTINELLE\n\nSENTINELLE [SENTINELLE](CLAUDE.md \"SENTINELLE\")\n",
        CLAUDE_md="# SENTINELLE\n\n## Ce qui fait foi\n\n- SENTINELLE `NOTICE.md`\n",
        NOTICE_md="SENTINELLE\n",
        LICENSE="SENTINELLE\n",
    )
    r = lancer("--racine", str(tmp_path), env=env_isole())
    assert r.returncode == 1, r.stdout + r.stderr
    assert "NOTICE.md" in r.stdout
    assert "SENTINELLE" not in r.stdout + r.stderr


def clone_de_nature(tmp_path, env, sur_la_branche, dans_la_copie):
    """Un clone dont `origin/main` porte `sur_la_branche` et la copie `dans_la_copie`, avec les deux
    scripts, un README et un CLAUDE.md conformes, sans LICENSE."""
    origine = tmp_path / "origine.git"
    origine.mkdir(parents=True)
    git(origine, env, "init", "-q", "--bare", "-b", "main")
    clone = tmp_path / "clone"
    clone.mkdir(parents=True)
    git(clone, env, "init", "-q", "-b", "main")
    git(clone, env, "config", "core.autocrlf", "false")
    dossier = clone / "scripts/modele"
    dossier.mkdir(parents=True)
    shutil.copy(SCRIPTS / "confidentialite.py", dossier / "confidentialite.py")
    shutil.copy(SCRIPT, dossier / "documentation.py")
    reglages = dossier / "reglages.py"
    reglages.write_text(f'NATURE = "{sur_la_branche}"\n', encoding="utf-8")
    ecrire(clone, README_md=README, CLAUDE_md=CLAUDE)
    git(clone, env, "add", "scripts/modele", "README.md", "CLAUDE.md")
    git(clone, env, "commit", "-q", "-m", "chore: base")
    git(clone, env, "remote", "add", "origin", str(origine))
    git(clone, env, "push", "-q", "origin", "main")
    reglages.write_text(f'NATURE = "{dans_la_copie}"\n', encoding="utf-8")
    return clone


def test_main_nature_lue_sur_la_branche_par_defaut(tmp_path, env_isole):
    """En CI, une PR qui écrit `NATURE = "donnees"` n'échappe pas à la licence : la nature se lit
    sur la branche par défaut, comme la lit la porte de confidentialité."""
    env = env_isole()
    clone = clone_de_nature(tmp_path / "a", env, "code", "donnees")
    script = clone / "scripts/modele/documentation.py"
    en_ci = {**env, "DEPOT_PRIVE": "true", "BRANCHE_DEFAUT": "main"}
    r = lancer(env=en_ci, cwd=clone, script=script)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "documentation : licence : LICENSE absent ou vide, exigé en nature code" in r.stdout
    r = lancer(env={**en_ci, "DEPOT_PRIVE": "false"}, cwd=clone, script=script)
    assert r.returncode == 1, r.stdout + r.stderr
    r = lancer(env=env, cwd=clone, script=script)  # hors CI, la copie fait foi
    assert r.returncode == 0, r.stdout + r.stderr
    assert "documentation : licence : non exigée (nature donnees)" in r.stdout

    clone = clone_de_nature(tmp_path / "b", env, "donnees", "code")
    script = clone / "scripts/modele/documentation.py"
    r = lancer(env=en_ci, cwd=clone, script=script)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "documentation : licence : non exigée (nature donnees)" in r.stdout
    # Un dépôt public est de code, quoi que dise sa branche par défaut.
    r = lancer(env={**en_ci, "DEPOT_PRIVE": "false"}, cwd=clone, script=script)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "documentation : licence : LICENSE absent ou vide, exigé en nature code" in r.stdout


def test_racine_ne_change_pas_la_nature(tmp_path, monkeypatch, capsys):
    """`--racine` change les fichiers lus, pas la nature : hors CI, c'est celle du `reglages.py`
    voisin du script. Ici, celui de `template/scripts/modele`, qui n'en a pas : `code`, même sur une
    racine dont le `reglages.py` dit `donnees`. L'aide et l'usage le disent."""
    monkeypatch.delenv("DEPOT_PRIVE", raising=False)
    monkeypatch.setattr(sys, "dont_write_bytecode", sys.dont_write_bytecode)  # rendu après
    racine = tmp_path / "racine"
    (racine / "scripts/modele").mkdir(parents=True)
    (racine / "scripts/modele/reglages.py").write_text('NATURE = "donnees"\n', encoding="utf-8")
    ecrire(racine, README_md=README, CLAUDE_md=CLAUDE)
    assert d.main(["--racine", str(racine)]) == 1
    assert capsys.readouterr().out.splitlines() == [
        "documentation : licence : LICENSE absent ou vide, exigé en nature code",
        "documentation : carte : 1 fichier .md à la racine, lié",
        "documentation : refus",
    ]
    # La phrase entière, ses deux régimes compris, sans les accents graves que l'aide n'écrit pas.
    entiere = (
        "change les fichiers lus, pas la nature : hors CI, c'est celle du reglages.py voisin du "
        "script ; en CI, celle de la branche par défaut, lue dans le dossier courant"
    )
    assert d.main(["--help"]) == 0
    assert entiere in " ".join(capsys.readouterr().out.split()).replace("`", "")
    assert entiere in " ".join(d.__doc__.split()).replace("`", "")


def test_lancement_sans_b_n_ecrit_aucun_cache(tmp_path, env_isole):
    """Lancé sans `-B`, comme le lance la CI, le script n'écrit aucun `__pycache__` à côté de lui
    en important la porte : `lancer.sh` promet qu'il n'y en a aucun dans le projet, et le garde du
    projet refuse de l'effacer."""
    copie = tmp_path / "modele"
    shutil.copytree(SCRIPTS, copie, ignore=shutil.ignore_patterns("__pycache__"))
    racine = tmp_path / "racine"
    racine.mkdir()
    ecrire(racine, README_md=README, CLAUDE_md=CLAUDE, LICENSE="MIT License\n")
    env = env_isole()
    env.pop("PYTHONDONTWRITEBYTECODE", None)
    env.pop("PYTHONPYCACHEPREFIX", None)
    r = lancer("--racine", str(racine), env=env, script=copie / "documentation.py")
    assert r.returncode == 0, r.stdout + r.stderr
    assert [p.name for p in copie.rglob("__pycache__")] == []


def test_confidentialite_importee_a_l_appel_seulement():
    """`documentation` n'importe `confidentialite` que dans `_nature()` : le `SessionStart`, qui ne
    lance que les avertissements, ne paie pas cet import, et une erreur d'import de la porte ne
    fait pas taire l'avertissement."""
    code = "import sys, documentation; print('confidentialite' in sys.modules)"
    r = subprocess.run(
        [sys.executable, "-B", "-c", code],
        cwd=SCRIPTS,
        capture_output=True,
        text=True,
        check=True,
    )
    assert r.stdout.strip() == "False", r.stdout + r.stderr


def test_carte_migree_et_etat(tmp_path):
    ecrire(tmp_path, README_md=README + "[projet](AGENTS.md)\n", CLAUDE_md="@AGENTS.md\n",
           AGENTS_md=etat(41) + "\n## Ce qui fait foi\n\n[Notice](NOTICE.md)\n",
           NOTICE_md="# Notice\n")
    assert not d.carte(tmp_path)[1]
    assert d.etat_trop_long(tmp_path)[0].startswith("AGENTS.md : « État » de 41")
    (tmp_path / "AGENTS.md").unlink()
    assert "carte : AGENTS.md absent" in d.carte(tmp_path)[0]


def test_carte_signale_la_migration_oubliee(tmp_path):
    ecrire(tmp_path, README_md=README + "[agents](AGENTS.md)\n", CLAUDE_md=CLAUDE,
           AGENTS_md="Lire [l’essentiel](docs/modele/essentiel.md) avant de travailler.\n")
    lignes, refus = d.carte(tmp_path)
    assert refus and any("migrer_agents.py" in ligne for ligne in lignes)
