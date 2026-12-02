"""Préparer les consignes dans le projet avant sa mise à jour Copier depuis v0.17.0."""

import sys
from pathlib import Path
from tempfile import NamedTemporaryFile

ESSENTIEL = "docs/modele/essentiel.md"
ENTREE = f"@{ESSENTIEL}\n@AGENTS.md\n".encode()
CONSIGNE = (
    "Lire [l’essentiel](docs/modele/essentiel.md) avant de travailler. "
    "Lire aussi les fichiers indiqués par un import relatif dans les consignes, "
    "depuis le dossier du fichier qui les cite. Appliquer les règles de "
    "`.claude/CLAUDE.md` et de `.claude/rules/` lorsqu’elles existent, "
    "dans le périmètre que chacune indique.\n"
).encode()
COLLISION = "## Consignes de l’ancien CLAUDE.md à réconcilier\n\n".encode()


def preparer(claude: bytes, agents: bytes | None) -> bytes:
    """Réunir les sources à la racine pour conserver la base de leurs liens et imports."""
    if claude.splitlines() == ENTREE.splitlines():
        if agents is None:
            raise ValueError("CLAUDE.md importe AGENTS.md, qui manque.")
        return agents
    if b"@AGENTS.md" in claude.splitlines():
        raise ValueError("CLAUDE.md importe déjà AGENTS.md : réconcilier ses ajouts dans la PR.")
    premiere, _, suite = claude.removeprefix(b"\xef\xbb\xbf").partition(b"\n")
    corps = suite if premiere.rstrip(b"\r") in (
        f"@{ESSENTIEL}".encode(), b"@docs/modele/methode.md"
    ) else claude
    if agents is None:
        return CONSIGNE + b"\n" + corps
    # Une interruption peut avoir déjà écrit AGENTS.md, avant le remplacement du point d’entrée.
    if agents == CONSIGNE + b"\n" + corps or (
        agents.startswith(CONSIGNE) and agents.endswith(COLLISION + corps)
    ):
        return agents
    return CONSIGNE + b"\n" + agents + b"\n\n" + COLLISION + corps


def remplacer(chemin: Path, contenu: bytes) -> None:
    if chemin.exists() and chemin.read_bytes() == contenu:
        return
    with NamedTemporaryFile(dir=chemin.parent, delete=False) as fichier:
        temporaire = Path(fichier.name)
        fichier.write(contenu)
    try:
        temporaire.replace(chemin)
    finally:
        temporaire.unlink(missing_ok=True)


def migrer(racine: Path) -> None:
    if not (racine / ".copier-answers.yml").is_file():
        raise ValueError("Lancer depuis la racine du projet Copier.")
    claude, agents, readme = (racine / nom for nom in ("CLAUDE.md", "AGENTS.md", "README.md"))
    for chemin in (claude, agents, readme):
        if chemin.is_symlink() or (chemin.exists() and not chemin.is_file()):
            raise ValueError(f"{chemin.name} doit être un fichier ordinaire.")
    ancien = claude.read_bytes()
    existant = agents.read_bytes() if agents.exists() else None
    commun = preparer(ancien, existant)
    if ancien.splitlines() == ENTREE.splitlines():
        return
    notice = readme.read_bytes()
    notice = notice.replace(b"[CLAUDE.md](CLAUDE.md#", b"[AGENTS.md](AGENTS.md#")
    notice = notice.replace(b"(CLAUDE.md#", b"(AGENTS.md#")
    for nom in (b"CLAUDE.md", b"AGENTS.md"):
        if b"(" + nom + b")" not in notice:
            notice += b"\n[" + nom + b"](" + nom + b")\n"
    remplacer(agents, commun)
    remplacer(readme, notice)
    remplacer(claude, ENTREE)
    if existant is not None:
        print("AGENTS.md préexistant : réconcilier les deux textes dans la PR du projet.")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        migrer(Path.cwd())
    except (OSError, ValueError) as erreur:
        raise SystemExit(str(erreur)) from erreur
