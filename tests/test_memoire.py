"""La porte de la mémoire de `CLAUDE.md` : ce que Claude Code charge au démarrage (`CLAUDE.md`,
`.claude/CLAUDE.md`, `.claude/rules/` et les fichiers qu'ils importent par `@chemin`), son poids en
octets, et ses lignes. Un avertissement : la porte ne refuse que si `MEMOIRE_REFUSE` est vrai."""

import os
import sys
from pathlib import Path

import documentation as d
import pytest

MARQUEUR = "Zorglub-5e1d08"


@pytest.fixture(autouse=True)
def sans_github_actions(monkeypatch):
    """`GITHUB_ACTIONS` vaut `true` dans le job `tests` de la CI : seul le test de l'annotation le
    pose."""
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)


def ecrire(racine, chemin, texte_ou_octets):
    """Écrit un fichier sous `racine`, ses dossiers créés, en LF ; des octets tels quels."""
    cible = Path(racine) / chemin
    cible.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(texte_ou_octets, bytes):
        cible.write_bytes(texte_ou_octets)
    else:
        cible.write_bytes(texte_ou_octets.encode("utf-8"))
    return cible


def parcourir(racine):
    return d.memoire(d.lecteur(racine), d.departs_du_disque(racine))


def noms(m):
    return [chemin for chemin, _ in m.fichiers]


# --- ce qui est un import ----------------------------------------------------------------------


def test_imports_forme():
    assert d.imports("@docs/a.md\n") == ["docs/a.md"]
    assert d.imports("voir @docs/a.md") == ["docs/a.md"]
    assert d.imports("voir @./a.md") == ["./a.md"]
    assert d.imports("@~/a.md et @/x/a.md") == ["~/a.md", "/x/a.md"]
    assert d.imports("@docs/a.md#titre") == ["docs/a.md"]
    assert d.imports(r"@mon\ fichier.md") == ["mon fichier.md"]
    assert d.imports("@un.md puis @deux.md") == ["un.md", "deux.md"]
    assert d.imports("@a.md\n\n@b.md\n@a.md") == ["a.md", "b.md"]
    for rien in ("a@b.md", "é@b.md", "@@x", "@#x", "@*x", "@", "@/", "x @ y"):
        assert d.imports(rien) == [], rien


def test_imports_apres_une_ponctuation():
    assert d.imports("**@a.md**") == ["a.md"]
    assert d.imports("_@b.md_") == ["b.md"]
    assert d.imports("[@c.md](u)") == ["c.md"]
    assert d.imports("<b>@d.md</b>") == ["d.md"]
    assert d.imports("\\*@e.md") == ["e.md"]


def test_imports_blancs_de_javascript():
    assert d.imports("@a.md\ufeffb") == ["a.md"]
    assert d.imports("@a.md\x1cb") == ["a.md\x1cb"]
    assert d.imports("@a.md\x85b") == ["a.md\x85b"]


def test_imports_hors_du_code():
    assert d.imports("```\n@docs/a.md\n```\n") == []
    assert d.imports("~~~\n@docs/a.md\n~~~\n") == []
    assert d.imports("`@docs/a.md`") == []
    assert d.imports("<!-- @docs/a.md -->") == []
    assert d.imports("<!--\n@docs/a.md\n-->\n") == []
    assert d.imports("voir `x` @docs/a.md") == ["docs/a.md"]


def test_memoire_compte_au_moins_claude_code():
    """Ce que Claude Code ne charge pas, la porte le compte : mieux vaut un constat de trop."""
    assert d.imports("<div>\n@a.md\n</div>\n") == ["a.md"]
    assert d.imports("texte\n\n    @b.md\n") == ["b.md"]
    assert d.imports("<!-- jamais fermé\n@c.md\n") == ["c.md"]


# --- les départs, le parcours et le chemin -----------------------------------------------------


def test_memoire_compte_chaque_fichier_une_fois(tmp_path):
    ecrire(tmp_path, "CLAUDE.md", "@a.md\n@b.md\n" + "x" * 10)
    ecrire(tmp_path, "a.md", "@b.md\n" + "y" * 10)
    ecrire(tmp_path, "b.md", "@CLAUDE.md\n")
    appels = []
    lire = d.lecteur(tmp_path)

    def compte(chemin):
        appels.append(chemin)
        if len(appels) > 100:
            raise AssertionError("un fichier lu sans fin")
        return lire(chemin)

    m = d.memoire(compte, d.departs_du_disque(tmp_path))
    assert noms(m) == ["CLAUDE.md", "a.md", "b.md"]
    assert m.total == sum(taille for _, taille in m.fichiers)
    assert m.total == len(b"@a.md\n@b.md\n" + b"x" * 10) + len(b"@b.md\n" + b"y" * 10) + len(
        b"@CLAUDE.md\n"
    )


def test_memoire_imports_d_imports(tmp_path):
    for i in range(7):
        ecrire(tmp_path, "CLAUDE.md" if i == 0 else f"f{i}.md", f"@f{i + 1}.md\n")
    ecrire(tmp_path, "f7.md", "fin\n")
    m = parcourir(tmp_path)
    assert noms(m) == ["CLAUDE.md", "f1.md", "f2.md", "f3.md", "f4.md", "f5.md", "f6.md", "f7.md"]


def test_memoire_departs_de_claude_code(tmp_path):
    ecrire(tmp_path, "CLAUDE.md", "racine\n")
    ecrire(tmp_path, ".claude/rules/sous/b.md", "b\n")
    ecrire(tmp_path, ".claude/rules/a.md", "a\n")
    ecrire(tmp_path, ".claude/rules/note.txt", "pas du markdown\n")
    ecrire(tmp_path, ".claude/CLAUDE.md", "dans .claude\n")
    ecrire(tmp_path, ".claude/autre.md", "ni départ ni importé\n")
    assert noms(parcourir(tmp_path)) == [
        "CLAUDE.md",
        ".claude/CLAUDE.md",
        ".claude/rules/a.md",
        ".claude/rules/sous/b.md",
    ]
    seul = tmp_path / "seul"
    ecrire(seul, "CLAUDE.md", "racine\n")
    assert noms(parcourir(seul)) == ["CLAUDE.md"]


def test_departs_de_la_liste_des_chemins():
    assert d.departs(["README.md"]) == ["CLAUDE.md"]
    assert d.departs(
        [".claude/rules/z.md", ".claude/rules/a.txt", ".claude/CLAUDE.md", ".claude/rules/a/b.md"]
    ) == ["CLAUDE.md", ".claude/CLAUDE.md", ".claude/rules/a/b.md", ".claude/rules/z.md"]


def test_memoire_relatif_au_fichier(tmp_path):
    ecrire(tmp_path, "CLAUDE.md", "@docs/a.md\n")
    ecrire(tmp_path, "docs/a.md", "@b.md\n")
    ecrire(tmp_path, "docs/b.md", "b\n")
    ecrire(tmp_path, "b.md", "pas celui-là\n")
    assert noms(parcourir(tmp_path)) == ["CLAUDE.md", "docs/a.md", "docs/b.md"]


def test_memoire_import_absent(tmp_path):
    ecrire(tmp_path, "CLAUDE.md", "@docs/absent.md\n")
    m = parcourir(tmp_path)
    assert m.absents == [("docs/absent.md", "CLAUDE.md")]
    assert m.dehors == []
    assert m.total == len(b"@docs/absent.md\n")


def test_memoire_hors_du_depot(tmp_path):
    racine = tmp_path / "depot"
    racine.mkdir()
    ecrire(tmp_path, "x.md", f"{MARQUEUR}\n")
    ecrire(
        racine,
        "CLAUDE.md",
        "@~/x.md @/x.md @../x.md @docs/../../x.md @C:x.md @./\n@docs/a.md\n",
    )
    ecrire(racine, "docs/a.md", "@~/x.md @../../x.md\n")
    m = parcourir(racine)
    assert noms(m) == ["CLAUDE.md", "docs/a.md"]
    assert m.absents == []
    assert m.dehors == [
        ("~/x.md", "CLAUDE.md"),
        ("/x.md", "CLAUDE.md"),
        ("../x.md", "CLAUDE.md"),
        ("docs/../../x.md", "CLAUDE.md"),
        ("C:x.md", "CLAUDE.md"),
        ("./", "CLAUDE.md"),
        ("~/x.md", "docs/a.md"),
        ("../../x.md", "docs/a.md"),
    ]
    assert m.total == sum(taille for _, taille in m.fichiers)


def test_memoire_dossier(tmp_path):
    ecrire(tmp_path, "CLAUDE.md", "@docs\n")
    ecrire(tmp_path, "docs/a.md", "a\n")
    m = parcourir(tmp_path)
    assert m.absents == [("docs", "CLAUDE.md")]
    assert noms(m) == ["CLAUDE.md"]


def test_memoire_casse(tmp_path):
    """Windows ouvrirait `Docs/A.md` : la porte juge sur la liste du dossier, comme Linux."""
    ecrire(tmp_path, "CLAUDE.md", "@Docs/A.md\n")
    ecrire(tmp_path, "docs/a.md", "a\n")
    m = parcourir(tmp_path)
    assert m.absents == [("Docs/A.md", "CLAUDE.md")]
    assert noms(m) == ["CLAUDE.md"]


def test_memoire_point_final(tmp_path):
    ecrire(tmp_path, "CLAUDE.md", "@docs/a.md.\n@docs/a.md\\ \n")
    ecrire(tmp_path, "docs/a.md", "a\n")
    m = parcourir(tmp_path)
    assert sorted(m.absents) == [
        ("docs/a.md ", "CLAUDE.md"),
        ("docs/a.md.", "CLAUDE.md"),
    ]
    assert noms(m) == ["CLAUDE.md"]


def test_memoire_lien_symbolique(tmp_path):
    racine = tmp_path / "depot"
    ecrire(tmp_path, "dehors.md", f"{MARQUEUR}\n")
    ecrire(racine, "CLAUDE.md", "@docs/l.md\n")
    (racine / "docs").mkdir()
    try:
        os.symlink(tmp_path / "dehors.md", racine / "docs/l.md")
    except (OSError, NotImplementedError):
        pytest.skip("le lien symbolique ne se crée pas ici")
    m = parcourir(racine)
    assert m.dehors == [("docs/l.md", "CLAUDE.md")]
    assert noms(m) == ["CLAUDE.md"]


@pytest.mark.skipif(sys.platform != "win32", reason="une jonction n'existe que sous Windows")
def test_memoire_jonction(tmp_path):
    import _winapi

    racine = tmp_path / "depot"
    ecrire(tmp_path, "cible/x.md", f"{MARQUEUR}\n")
    ecrire(racine, "CLAUDE.md", "@docs/j/x.md\n")
    (racine / "docs").mkdir()
    try:
        _winapi.CreateJunction(str(tmp_path / "cible"), str(racine / "docs/j"))
    except OSError:
        pytest.skip("la jonction ne se crée pas ici")
    m = parcourir(racine)
    assert m.dehors == [("docs/j/x.md", "CLAUDE.md")]
    assert noms(m) == ["CLAUDE.md"]


@pytest.mark.skipif(sys.platform != "win32", reason="une jonction n'existe que sous Windows")
def test_departs_jonction_sous_les_regles(tmp_path):
    """Un dossier lié sous `.claude/rules/` n'est pas parcouru : ses `.md` ne sont pas des départs."""
    import _winapi

    ecrire(tmp_path, "cible/x.md", f"{MARQUEUR}\n")
    ecrire(tmp_path, ".claude/rules/propre.md", "# Règle\n")
    try:
        _winapi.CreateJunction(str(tmp_path / "cible"), str(tmp_path / ".claude/rules/j"))
    except OSError:
        pytest.skip("la jonction ne se crée pas ici")
    assert d.departs_du_disque(tmp_path) == ["CLAUDE.md", ".claude/rules/propre.md"]


@pytest.mark.skipif(sys.platform != "win32", reason="une jonction n'existe que sous Windows")
def test_memoire_jonction_vers_l_interieur(tmp_path):
    """Un segment lié n'est jamais suivi, même vers un dossier de la racine : le contrôle des
    segments tient seul, sans le chemin réel."""
    import _winapi

    ecrire(tmp_path, "CLAUDE.md", "@docs/j/x.md\n")
    ecrire(tmp_path, "autre/x.md", f"{MARQUEUR}\n")
    (tmp_path / "docs").mkdir()
    try:
        _winapi.CreateJunction(str(tmp_path / "autre"), str(tmp_path / "docs/j"))
    except OSError:
        pytest.skip("la jonction ne se crée pas ici")
    m = parcourir(tmp_path)
    assert m.dehors == [("docs/j/x.md", "CLAUDE.md")]
    assert noms(m) == ["CLAUDE.md"]


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="pas de FIFO ici")
def test_memoire_fichier_special(tmp_path):
    ecrire(tmp_path, "CLAUDE.md", "@f\n")
    os.mkfifo(tmp_path / "f")
    m = parcourir(tmp_path)
    assert m.absents == [("f", "CLAUDE.md")]
    assert noms(m) == ["CLAUDE.md"]


# --- les lignes et le code ---------------------------------------------------------------------


def remplir(octets, entete=""):
    """Un texte de `octets` octets exactement, qui n'importe rien."""
    return entete + "x" * (octets - len(entete.encode("utf-8")))


def lancer_memoire(tmp_path, capsys, *options):
    code = d.main(["--memoire", "--racine", str(tmp_path), *options])
    return code, capsys.readouterr().out.splitlines()


def test_memoire_sous_le_budget(tmp_path, capsys):
    ecrire(tmp_path, "CLAUDE.md", remplir(10_000, "@a.md\n"))
    ecrire(tmp_path, "a.md", "y" * 12_000)
    code, sortie = lancer_memoire(tmp_path, capsys)
    assert sortie == ["documentation : mémoire : 22000 octets, budget 22000 : CLAUDE.md 10000, a.md 12000"]
    assert code == 0


def test_budget_franchi_avertit(tmp_path, capsys):
    ecrire(tmp_path, "CLAUDE.md", remplir(10_000, "@a.md\n"))
    ecrire(tmp_path, "a.md", "y" * 12_001)
    code, sortie = lancer_memoire(tmp_path, capsys)
    assert sortie == [
        "documentation : mémoire : 22001 octets, budget 22000 : CLAUDE.md 10000, a.md 12001",
        "documentation : mémoire : au-delà du budget de 22000 octets, de 1",
        (
            "documentation : mémoire : avertissement seulement : la porte refusera ce dépassement"
            " à la version suivante du modèle"
        ),
    ]
    assert code == 0


def test_memoire_constats_avertissent(tmp_path, capsys):
    ecrire(tmp_path, "CLAUDE.md", "@docs/absent.md @~/x.md\n")
    code, sortie = lancer_memoire(tmp_path, capsys)
    assert sortie[1:] == [
        "documentation : mémoire : import absent : docs/absent.md (depuis CLAUDE.md)",
        "documentation : mémoire : import hors du dépôt : ~/x.md (depuis CLAUDE.md)",
    ]
    assert sortie[0].startswith("documentation : mémoire : 24 octets, budget 22000 : ")
    assert code == 0


def test_memoire_refuse_quand_reglee(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(d, "MEMOIRE_REFUSE", True)
    ecrire(tmp_path, "CLAUDE.md", remplir(22_001))
    code, sortie = lancer_memoire(tmp_path, capsys)
    assert sortie[-1] == "documentation : mémoire : refus"
    assert code == 1
    ecrire(tmp_path, "CLAUDE.md", "@absent.md\n")
    code, sortie = lancer_memoire(tmp_path, capsys)
    assert "documentation : mémoire : import absent : absent.md (depuis CLAUDE.md)" in sortie
    assert code == 0


def test_memoire_sans_claude_md(tmp_path, capsys):
    code, sortie = lancer_memoire(tmp_path, capsys)
    assert sortie == ["documentation : mémoire : CLAUDE.md absent"]
    assert code == 0


def test_memoire_annotation(tmp_path, capsys, monkeypatch):
    ecrire(tmp_path, "CLAUDE.md", "@a%b.md\n")
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    code, sortie = lancer_memoire(tmp_path, capsys)
    annotations = [ligne for ligne in sortie if ligne.startswith("::")]
    assert len(annotations) == 1
    assert annotations[0].startswith("::warning title=Mémoire de CLAUDE.md::")
    assert "a%25b.md" in annotations[0]
    assert "\r" not in annotations[0]
    assert code == 0
    monkeypatch.delenv("GITHUB_ACTIONS")
    code, sortie = lancer_memoire(tmp_path, capsys)
    assert not [ligne for ligne in sortie if ligne.startswith("::")]


def test_memoire_option_exclusive(tmp_path, capsys):
    ecrire(tmp_path, "CLAUDE.md", "@absent.md\n")
    assert d.main(["--memoire", "--avertissements", "--racine", str(tmp_path)]) == 64
    capsys.readouterr()
    assert d.main(["--racine", str(tmp_path)]) == 1
    assert "mémoire" not in capsys.readouterr().out


def test_memoire_sortie_sans_contenu(tmp_path, capsys):
    ecrire(tmp_path, "CLAUDE.md", f"{MARQUEUR}\n@a.md\n")
    ecrire(tmp_path, "a.md", f"{MARQUEUR} et la suite\n")
    code, sortie = lancer_memoire(tmp_path, capsys)
    assert code == 0
    assert MARQUEUR not in "\n".join(sortie)


def test_memoire_erreur_avertit(tmp_path, capsys, monkeypatch):
    """Une erreur inattendue de la porte n'est pas un rouge : elle avertit, et rend 0."""

    def casse(*_):
        raise RuntimeError("boum")

    ecrire(tmp_path, "CLAUDE.md", "x\n")
    monkeypatch.setattr(d, "memoire", casse)
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    code, sortie = lancer_memoire(tmp_path, capsys)
    assert code == 0
    assert sortie == [
        "documentation : mémoire : non lue (erreur)",
        "::warning title=Mémoire de CLAUDE.md::mémoire : non lue (erreur)",
    ]


# --- l'avertissement du démarrage ----------------------------------------------------------------


def constats_memoire(racine):
    return [c for c in d.avertissements(racine) if c.startswith("mémoire :")]


def test_avertissement_memoire(tmp_path):
    ecrire(tmp_path, "README.md", "# Projet\n")
    # Sous le budget : rien de la mémoire.
    ecrire(tmp_path, "CLAUDE.md", remplir(22_000))
    assert constats_memoire(tmp_path) == []
    # Un `CLAUDE.md` seul, d'un octet de trop.
    ecrire(tmp_path, "CLAUDE.md", remplir(22_001))
    assert constats_memoire(tmp_path) == [
        "mémoire : 22001 octets, au-delà du budget de 22000 : CLAUDE.md 22001"
    ]
    # Un import absent, sous le budget.
    ecrire(tmp_path, "CLAUDE.md", "@docs/x.md\n")
    assert constats_memoire(tmp_path) == ["mémoire : import absent : docs/x.md (depuis CLAUDE.md)"]
    # Un import hors du dépôt.
    ecrire(tmp_path, "CLAUDE.md", "@~/x.md\n")
    assert constats_memoire(tmp_path) == [
        "mémoire : import hors du dépôt : ~/x.md (depuis CLAUDE.md)"
    ]
    # Sans `CLAUDE.md`, aucun constat de mémoire : la carte le refuse déjà.
    (tmp_path / "CLAUDE.md").unlink()
    assert constats_memoire(tmp_path) == []


def test_avertissement_memoire_en_erreur(tmp_path, monkeypatch):
    ecrire(tmp_path, "CLAUDE.md", "# C\n\n## État\n\nUne ligne.\n" + "\n".join(f"l{i}" for i in range(50)))

    def explose(*_):
        raise RuntimeError("boum")

    monkeypatch.setattr(d, "memoire", explose)
    constats = d.avertissements(tmp_path)
    assert "mémoire : non lue (erreur)" in constats
    assert constats.count("mémoire : non lue (erreur)") == 1
    # Les autres avertissements restent : l'« État » de plus de 40 lignes.
    assert any(c.startswith("CLAUDE.md : « État »") for c in constats), constats


def test_budget_distinct_des_deux_entrees(tmp_path):
    ecrire(tmp_path, "CLAUDE.md", "@docs/modele/essentiel.md\n@AGENTS.md\n")
    ecrire(tmp_path, "AGENTS.md", remplir(21_000, "[l’essentiel](docs/modele/essentiel.md)\n"))
    ecrire(tmp_path, "docs/modele/essentiel.md", remplir(1_000))
    lignes, refus = d.controle_memoire(tmp_path)
    assert not refus
    assert any("mémoire Codex : 22000 octets" in ligne for ligne in lignes)
    assert any("au-delà du budget" in ligne for ligne in lignes)
    ecrire(tmp_path, "AGENTS.md", remplir(21_001, "[l’essentiel](docs/modele/essentiel.md)\n"))
    assert any("Codex" in c and "22001 octets" in c for c in d.avertissement_memoire(tmp_path))


def test_codex_compte_les_regles_et_signale_un_essentiel_absent(tmp_path):
    ecrire(tmp_path, "CLAUDE.md", "@AGENTS.md\n")
    ecrire(tmp_path, "AGENTS.md", "Lire [l’essentiel](docs/modele/essentiel.md).\n")
    ecrire(tmp_path, ".claude/CLAUDE.md", "@locale.md\n")
    ecrire(tmp_path, ".claude/locale.md", "Locale.")
    ecrire(tmp_path, ".claude/rules/exemple.md", "Règle.")
    lignes, refus = d.controle_memoire(tmp_path)
    assert not refus
    total, absent = [ligne for ligne in lignes if ligne.startswith("mémoire Codex")]
    assert ".claude/locale.md " in total and ".claude/rules/exemple.md " in total
    assert absent == "mémoire Codex : import absent : docs/modele/essentiel.md (depuis AGENTS.md)"
