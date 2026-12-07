"""Les fichiers gérés de la méthode : méthode, ADR hérités, /consigner, modèles."""

import ast
import os
import re
import subprocess
import sys
from pathlib import Path

import garde_claude
import pytest
import yaml
from conftest import (
    ABSENTE,
    ILLISIBLES,
    RACINE,
    REGISTRE_ENTETE,
    RENVOI_AU_PLAN,
    REPONSES_DONNEES_SERVEUR,
    REPONSES_SERVEUR,
    REPONSES_SERVEUR_CODE,
    SH,
    git,
    rendre_modele,
)

TEMPLATE = RACINE / "template"
METHODE = TEMPLATE / "docs/modele/methode.md"
DECISIONS = TEMPLATE / "docs/modele/decisions"

SECTIONS = [
    "## Le cycle d'un lot",
    "## Les outils",
    "## Les worktrees",
    "## « Fini »",
    "## Les commits",
    "## Les questions groupées",
    "## Les invariants communs",
    "## Les garde-fous",
    "## Les fichiers gérés par le modèle",
    "## Le registre",
    "## Les familles de garde-fous de l'écosystème",
]


def lire(chemin):
    return chemin.read_text(encoding="utf-8")


def test_methode_sections():
    lignes = lire(METHODE).splitlines()
    assert lignes[0] == "# La méthode des projets nés du modèle"
    assert [ligne for ligne in lignes if ligne.startswith("## ")] == SECTIONS


def test_methode_sans_jinja():
    texte = lire(METHODE)
    assert "{{" not in texte
    assert "{%" not in texte


def test_invariants_communs():
    texte = lire(METHODE)
    section = texte.split("## Les invariants communs", 1)[1].split("\n## ", 1)[0]
    assert len(re.findall(r"^\d+\. ", section, flags=re.MULTILINE)) == 5
    # L'invariant 3, au mot près de la spec (§5.2) : il vaut pour tous, Edouard compris, sauf ses
    # gestes 👤 écrits à l'avance (clôture du lot 2).
    assert (
        "3. Personne n'écrit sur le serveur après son amorçage : tout y arrive par git. "
        "Une session y lit, elle n'y écrit jamais." in " ".join(section.split())
    )
    assert (
        "Seule exception : les gestes 👤 écrits à l'avance, qu'Edouard lance lui-même"
        in " ".join(section.split())
    )


def test_fusion_dans_un_autre_depot():
    """Le garde ne lit le mode et les contrôles que du dépôt de la session (LE-22)."""
    texte = " ".join(lire(METHODE).split())
    assert "Le garde ne fusionne que dans le dépôt de la session." in texte
    assert "fusion dans un autre dépôt : contrôles invérifiables ici" in texte
    assert "Un plan qui touche plusieurs dépôts dit, pour chaque PR, qui la fusionne" in texte
    # Tout dépôt nommé est refusé, même celui de la session : on fusionne depuis le clone. GIT_DIR
    # aussi, où gh lit ses remotes (revue de la PR du lot 13, tour 1).
    assert (
        "toute fusion qui nomme un dépôt (`-R`, `--repo`, `GH_REPO`, `GIT_DIR`, une adresse de PR)"
        in texte
    )
    assert "`gh pr merge <n>`, depuis le clone" in texte
    assert "en mode `edouard`, toute fusion est refusée de toute façon" in texte
    # Revue finale du lot 13 (garde-5) : le mode et les contrôles se lisent dans le dossier de la
    # session, jamais dans celui d'un `cd`, et une fusion qui suit un changement de dossier est
    # refusée.
    assert "que du dossier de la session (le `cwd` du hook)" in texte
    assert "que du dépôt du dossier courant" not in texte
    assert "ou qui suit, dans la même commande, un changement de dossier" in texte
    formes = texte.split("ou qui suit, dans la même commande", 1)[1][:300]
    for forme in ("`cd`", "`popd`", "`Set-Location`", "`env -C`", "`Start-Process -WorkingDirectory`"):
        assert forme in formes, forme
    assert "« fusion après un changement de dossier »" in texte
    assert "`gh pr merge <n>`, depuis le clone, sans `cd`" in texte


# Les ADR hérités selon la cible : M-0003 et M-0004 pour `serveur`, M-0005 avec les sauvegardes.
# M-0006 (le code et les données) vaut pour toutes les cibles.
ADR_SOCLE = [
    "M-0001-ecosysteme-des-applications-personnelles.md",
    "M-0002-garde-fous-et-confidentialite.md",
]
ADR_SERVEUR = ["M-0003-contrat-de-l-image.md", "M-0004-chaine-de-livraison.md"]
ADR_SAUVEGARDES = ["M-0005-sauvegardes-et-restauration.md"]
ADR_SEPARATION = ["M-0006-code-et-donnees.md"]
DATES_ADR = {**dict.fromkeys(ADR_SOCLE, "2026-10-16"), "M-0006-code-et-donnees.md": "2026-10-29"}


@pytest.fixture(scope="module")
def rendus_adr(tmp_path_factory):
    """Donne rendus_adr(**reponses) -> Path : un rendu du modèle, fait une seule fois par jeu de
    réponses pour tout le module. Les tests des ADR ne font que le lire."""
    rendus = {}

    def _rendus(**reponses):
        cle = repr(sorted(reponses.items()))
        if cle not in rendus:
            dossier = tmp_path_factory.mktemp("adr") / "rendu"
            rendus[cle] = rendre_modele(dossier, **reponses)
        return rendus[cle]

    return _rendus


@pytest.mark.parametrize(
    ("reponses", "attendus"),
    [
        ({}, ADR_SOCLE + ADR_SEPARATION),
        ({**REPONSES_SERVEUR, "sauvegardes": False}, ADR_SOCLE + ADR_SERVEUR + ADR_SEPARATION),
        (REPONSES_SERVEUR, ADR_SOCLE + ADR_SERVEUR + ADR_SAUVEGARDES + ADR_SEPARATION),
    ],
    ids=["aucune", "serveur-sans-sauvegardes", "serveur-avec-sauvegardes"],
)
def test_adr_herites_format(rendus_adr, reponses, attendus):
    adr = sorted((rendus_adr(**reponses) / "docs/modele/decisions").iterdir())
    assert [a.name for a in adr] == attendus
    for chemin in adr:
        lignes = lire(chemin).splitlines()
        assert re.match(rf"^# {chemin.name[:6]} — .+ : .+$", lignes[0]), chemin.name
        date = DATES_ADR.get(chemin.name, "2026-10-18")
        assert f"- **Statut** : accepté le {date}" in lignes, chemin.name
        for titre in (
            "## Contexte",
            "## Décision",
            "## Conséquences",
            "## Confirmation",
            "## Révision",
        ):
            assert titre in lignes, (chemin.name, titre)
        # La confirmation vient après les conséquences et avant la révision.
        assert (
            lignes.index("## Conséquences")
            < lignes.index("## Confirmation")
            < lignes.index("## Révision")
        ), chemin.name


# Les quatre rendus où les ADR hérités paraissent : le socle seul, `serveur` en dépôt de code (avec
# les sauvegardes, où paraît M-0005), le dépôt de données sans code, et celui d'un projet `serveur`.
RENDUS_ADR = {
    "aucune": {},
    "serveur": REPONSES_SERVEUR_CODE,
    "donnees": {"nom": "essai-donnees", "cible": "donnees"},
    "donnees-serveur": REPONSES_DONNEES_SERVEUR,
}
# Les marques de cible d'un chemin de « Confirmation », et les rendus où le chemin existe.
MARQUES_ADR = {
    None: None,
    "cible `serveur`": {"serveur"},
    "cible `donnees`, avec `cible_code: serveur`": {"donnees-serveur"},
    "hors cible `donnees`": {"aucune", "serveur"},
}
# Les trois ADR dont la « Confirmation » dit ce qu'aucun contrôle ne tient.
ADR_AVEC_AUCUN = [ADR_SOCLE[0], ADR_SERVEUR[0], ADR_SAUVEGARDES[0]]
PUCE_ADR = re.compile(
    r"^- `(?P<chemin>[^`]+)`(?: \((?P<marque>cible `serveur`"
    r"|cible `donnees`, avec `cible_code: serveur`|hors cible `donnees`)\))? : \S"
)


MOTIF_AMENDEMENT_CONFIRMATION = re.compile(
    r"^- \*\*Amendé\*\* le \d{4}-\d{2}-\d{2}, avec le lot 20 : la section « Confirmation »$",
    re.MULTILINE,
)


def controler_forme_adr(nom, texte):
    """La largeur du texte neuf : la section « Confirmation » et la ligne d'amendement du lot 20
    tiennent en 100 caractères ; la ligne d'amendement est celle du § 5.5 de la spec, seule, sans
    ligne de suite."""
    section = texte.split("\n## Confirmation\n", 1)[1].split("\n## Révision\n", 1)[0]
    for ligne in section.splitlines():
        assert len(ligne) <= 100, (nom, ligne)
    lignes = texte.split("\n## Contexte\n", 1)[0].splitlines()
    (debut,) = [i for i, ligne in enumerate(lignes) if MOTIF_AMENDEMENT_CONFIRMATION.match(ligne)]
    assert len(lignes[debut]) <= 100, (nom, lignes[debut])
    assert not lignes[debut + 1].startswith(" "), (nom, lignes[debut + 1])


def listes_confirmation(texte):
    """La section « Confirmation » : (chemins du projet, chemins du modèle, paragraphes du projet),
    chaque chemin avec sa marque. Une puce commence par un code en ligne, sa marque juste après."""
    section = texte.split("\n## Confirmation\n", 1)[1].split("\n## Révision\n", 1)[0]
    for ligne in section.splitlines():
        # Une seule forme de puce, `- `, jamais imbriquée : le test ne lit que celle-là.
        assert not re.match(r"[*+] |\s+[-*+] ", ligne), ligne
    ici, modele = section.split("\nDans `modele-projet` :\n", 1)
    assert ici.lstrip("\n").startswith("Dans le projet :\n"), ici
    listes = []
    for liste in (ici, modele):
        puces = [ligne for ligne in liste.splitlines() if ligne.startswith("- ")]
        assert puces, liste
        trouvees = []
        for puce in puces:
            m = PUCE_ADR.match(puce)
            assert m, puce
            trouvees.append((m["chemin"], m["marque"]))
        listes.append(trouvees)
    paragraphes = [
        " ".join(bloc.split())
        for bloc in ici.split("\n\n")
        if bloc.strip() and not bloc.lstrip().startswith(("- ", "Dans le projet :"))
    ]
    return (*listes, paragraphes)


def test_adr_confirmation_chemins(rendus_adr):
    """Chaque chemin de « Confirmation » existe : dans le projet, dans les rendus de sa marque et
    dans eux seuls (parmi ceux où son ADR paraît), dans `modele-projet` sous la racine."""
    paraissent = {}
    for rendu, reponses in RENDUS_ADR.items():
        racine = rendus_adr(**reponses)
        for adr in (racine / "docs/modele/decisions").iterdir():
            paraissent.setdefault(adr.name, {})[rendu] = racine
    assert sorted(paraissent) == sorted(ADR_SOCLE + ADR_SERVEUR + ADR_SAUVEGARDES + ADR_SEPARATION)
    marques_vues = set()
    for nom, rendus in paraissent.items():
        racine = next(iter(rendus.values()))
        texte = lire(racine / "docs/modele/decisions" / nom)
        controler_forme_adr(nom, texte)
        ici, modele, paragraphes = listes_confirmation(texte)
        for chemin, marque in ici:
            marques_vues.add(marque)
            attendus = set(rendus) if marque is None else MARQUES_ADR[marque] & set(rendus)
            assert attendus, (nom, chemin, marque)
            portent = {r for r in rendus if (rendus[r] / chemin).is_file()}
            assert portent == attendus, (nom, chemin, marque, portent)
        for chemin, marque in modele:
            assert marque is None, (nom, chemin)
            assert (RACINE / chemin).is_file(), (nom, chemin)
        # Les paragraphes « Aucun contrôle ne tient » : M-0001, M-0003 et M-0005, et eux seuls.
        aucun = [p for p in paragraphes if p.startswith("Aucun contrôle ne tient")]
        assert bool(aucun) == (nom in ADR_AVEC_AUCUN), (nom, paragraphes)
        if nom == ADR_SOCLE[0]:
            (paragraphe,) = aucun
            assert "Aucun ne tient non plus la mutation" in paragraphe
            assert "le test d'isolation des chemins de données" in paragraphe
    # Le test ne passe pas à vide : chaque marque paraît dans au moins un ADR.
    assert marques_vues == set(MARQUES_ADR), marques_vues


def test_adr_amendes_par_le_lot_20():
    """Chacun des six ADR dit, dans son en-tête, qu'il a reçu sa section « Confirmation »."""
    adr = sorted(p for p in DECISIONS.iterdir() if re.search(r"M-000[1-6]", p.name))
    assert len(adr) == 6
    for chemin in adr:
        texte = lire(chemin)
        entete = texte.split("\n## Contexte\n", 1)[0]
        assert len(MOTIF_AMENDEMENT_CONFIRMATION.findall(entete)) == 1, chemin.name
        controler_forme_adr(chemin.name, texte)


def test_m0006_fixe_le_contrat_de_l_app():
    """Les noms du contrat sur lesquels les projets bâtissent avant la chaîne à deux dépôts."""
    texte = " ".join(lire(DECISIONS / "M-0006-code-et-donnees.md").split())
    for attendu in (
        "La réponse `nature` (`code` ou `donnees`) remplace la réponse `visibilite`.",
        "Il est toujours privé et se nomme `<nom>-donnees`.",
        "configuration d'exemple (`exemple/`)",
        "Elle lit sa configuration réelle dans `/config`** et son contenu dans `/contenu`",
        "**Le repli sur l'exemple n'existe pas en prod.**",
        "un champ `configuration`, qui vaut `exemple` ou `montee`",
        "**`VERIFIER_CONFIG <dossier>`**",
        "**`VERIFIER_CONTENU <dossier> [<en service>]`**",
        "elle rend 0 si la configuration est conforme, 2 si elle ne l'est pas, 64 en cas d'erreur d'usage",
        "**Le staging ne monte jamais `/config`.**",
        "Une nature absente ou illisible vaut `code`, la plus stricte.",
        "**L'état déployé est un couple**",
        (
            "- **Amendé** le 2026-10-29, avec le lot 11 : la liste des constats acceptés nomme un "
            "constat par son commit et son chemin, le motif en commentaire ; le numéro d'un motif "
            "change quand la liste privée se réordonne."
        ),
        "nomme chaque constat accepté par son commit et son chemin, le motif en commentaire",
        # la relecture hebdomadaire telle que modele-historique.yml la lance
        (
            "`--exiger-prives --historique --acceptes .github/constats-acceptes.txt`, qui relit "
            "tout l'historique (`git log --all -p`)"
        ),
    ):
        assert attendu in texte, attendu
    assert "`--exiger-prives --public` sur tout l'historique exporté" not in texte


def test_skill_consigner():
    texte = lire(
        TEMPLATE / ".claude/skills/{% if cible != 'donnees' %}consigner{% endif %}/SKILL.md"
    )
    _, entete, corps = texte.split("---", 2)
    meta = yaml.safe_load(entete)
    assert meta["name"] == "consigner"
    assert str(meta["description"]).strip()
    assert meta["argument-hint"] == "[constat en une phrase]"
    assert REGISTRE_ENTETE in corps
    assert "$ARGUMENTS" in corps


def test_formulaire_lot():
    formulaire = yaml.safe_load(
        lire(TEMPLATE / ".github/{% if cible != 'donnees' %}ISSUE_TEMPLATE{% endif %}/lot.yml")
    )
    assert formulaire["name"] == "Lot"
    champs = {c["id"]: c for c in formulaire["body"] if c["type"] == "textarea"}
    assert set(champs) == {"objectif", "criteres", "hors-perimetre"}
    for champ in champs.values():
        assert champ["validations"]["required"] is True


def test_modele_de_pr():
    texte = lire(TEMPLATE / ".github/pull_request_template.md")
    lignes = texte.splitlines()
    for titre in (
        "## Ce que fait cette PR",
        "## Écarts à la spec",
        "## Vérifications",
        "## Reste ouvert",
        "## Registre",
        "## Pour un fix : cause racine et prévention",
    ):
        assert titre in lignes, titre
    # La section des écarts dit « Aucun. » par défaut : sa première ligne qui n'est ni vide ni un
    # commentaire (lot 15, LE-37).
    apres = lignes[lignes.index("## Écarts à la spec") + 1 :]
    (premiere, *_) = [ligne for ligne in apres if ligne.strip() and not ligne.startswith("<!--")]
    assert premiere == "Aucun."


def test_modele_de_pr_a_la_case_du_readme():
    """La case du README relu, une ligne entière, après les trois cases d'aujourd'hui : elle paraît
    sur toute PR, et son libellé dit quand elle compte (lot 14). Elle nomme aussi les leçons du lot
    au registre, un geste de la clôture (lot 17)."""
    lignes = lire(TEMPLATE / ".github/pull_request_template.md").splitlines()
    cases = [ligne for ligne in lignes if ligne.startswith("- [ ] ")]
    assert cases == [
        "- [ ] Tests verts",
        "- [ ] CI verte",
        "- [ ] `AGENTS.md` et ADR à jour si la PR change une règle ou une décision",
        (
            "- [ ] README relu, et les leçons du lot au registre, à la clôture d'un lot "
            "(`docs/modele/documentation.md`)"
        ),
    ]


def test_modele_de_pr_ferme_l_issue():
    # GitHub ne ferme l'issue à la fusion que sur un mot-clé anglais (LE-30). Seule la PR de
    # clôture d'un lot le porte ; les autres nomment l'issue sans mot-clé (lot 15, LE-55).
    texte = lire(TEMPLATE / ".github/pull_request_template.md")
    assert "« Closes #n »" in texte
    assert "« Partie de #n »" in texte
    assert "Dans la seule PR de clôture du lot : « Closes #n »" in texte
    assert "Ferme #" not in texte
    # la tête relue : une ligne, pas une case, après les cases de « Vérifications »
    lignes = texte.splitlines()
    (rang,) = [i for i, ligne in enumerate(lignes) if ligne.rstrip() == "Tête relue :"]
    assert rang > max(i for i, ligne in enumerate(lignes) if ligne.startswith("- [ ] "))
    a_plat = " ".join(texte.split())
    assert "le SHA complet de la tête qu'a lue la dernière relecture" in a_plat
    # la règle avant les cas : toute PR qui ferme une issue porte la ligne, comme l'exige
    # `texte_pr.py`, qui compte les fermetures par l'API, quel que soit le mot-clé ; puis la PR de
    # clôture d'un lot, et, hors des lots, un correctif ou toute autre PR qui ferme son issue
    # (revue finale du lot 15)
    commentaire = next(ligne for ligne in lignes[rang + 1 :] if ligne.strip())
    assert commentaire == (
        "<!-- Toute PR qui ferme une issue porte cette ligne, quel que soit le mot-clé : le SHA "
        "complet de la tête qu'a lue la dernière relecture. Dans un lot, c'est la seule PR de "
        "clôture ; hors des lots, un correctif par `Fixes #N`, ou toute autre PR qui ferme son "
        "issue. Une PR qui ne ferme aucune issue laisse la ligne vide, ou la retire : elle n'est "
        "lue qu'avec une fermeture. -->"
    ), commentaire
    assert "Dans la PR de clôture, ou dans un correctif hors des lots" not in a_plat


def test_modele_de_pr_renvoie_un_depot_de_donnees_au_registre_du_code():
    """Seul un dépôt de la cible `donnees` n'a pas de registre à lui : `serveur` et
    `pupitre-donnees`, de nature `donnees` en cible `aucune`, ont le leur (revue finale du lot 17)."""
    texte = " ".join(lire(TEMPLATE / ".github/pull_request_template.md").split())
    assert (
        "ou « aucun constat ». Dans un dépôt de la cible `donnees`, le registre est celui du dépôt "
        "de code." in texte
    )
    assert "Dans un dépôt de données, le registre" not in texte


# --- revue finale du lot 1 ---

CHEMINS_GERES = (
    "`.githooks/`",
    "`scripts/modele/`",
    "`docs/modele/`",
    "`.github/modele/`",
    "`.github/workflows/modele-*.yml`",
    "`.claude/skills/consigner/`",
    "`.codex/hooks.json`",
)


def test_chemins_geres_exclus_des_formateurs():
    texte = lire(METHODE)
    section = texte.split("## Les fichiers gérés par le modèle", 1)[1].split("\n## ", 1)[0]
    assert "exclus des formateurs et des linters" in section
    for chemin in CHEMINS_GERES:
        assert chemin in section, chemin


def test_garde_fous_a_jour():
    section = lire(METHODE).split("## Les garde-fous", 1)[1].split("\n## ", 1)[0]
    for fragment in (
        "`Monitor`",
        "tout outil MCP",
        "sauf la réparation `git config core.hooksPath .githooks`",
        "tout l'historique chaque semaine et à la demande (`modele-historique.yml`)",
        "des messages de commit",
        "| Dependabot |",
        "un envoi direct de cette tête est accepté et marque la PR fusionnée, sans squash",
        "avertit sur ce qui identifie et refuse toujours les secrets",
        "`DEPOT_PRIVE`",
        "`git commit -F <fichier>`",
        "`gh pr create --body-file <fichier>`",
        # revue finale du lot 13 (garde-5) : les enveloppes à option, lues elles aussi
        "`nice -n`",
        "`env -C`",
        "`Start-Process -WorkingDirectory`",
        "la branche courante est illisible",
        # revue de la PR du lot 13 (tour 1) : les blocs et les affectations de PowerShell
        "les blocs PowerShell (`try { … }`, `& { … }`, `% { … }`) et ses affectations (`$x = …`)",
        # lot 14 : la licence et la carte de la racine refusent en CI
        "la licence et la carte de la racine",
    ):
        assert fragment in section, fragment
    (ci,) = [ligne for ligne in section.splitlines() if ligne.startswith("| CI de base |")]
    assert "la licence et la carte de la racine (`scripts/modele/documentation.py`)" in ci
    assert "gitleaks sur tout l'historique ;" not in section
    assert "quatre étapes obligatoires" not in section
    assert "VISIBILITE" not in lire(METHODE)
    assert "(voir plus bas)" in section
    assert "(voir plus haut)" not in section
    assert "visibilite" not in lire(METHODE)


def test_methode_dit_le_texte_de_la_pr():
    """Le workflow `texte-pr` (lot 15) : la section des écarts et sa règle (LE-37), la tête relue
    lue par l'API (LE-55), leurs limites, et le garde qui lit tous les contrôles."""
    section = lire(METHODE).split("## Les garde-fous", 1)[1].split("\n## ", 1)[0]
    texte = " ".join(section.split())
    for fragment in (
        "`## Écarts à la spec`",
        "« Aucun. »",
        "`dependabot[bot]`",
        "ni que l'accord est réel, ni qu'un écart n'a pas été tu",
        "jamais contre l'ancien comportement",
        "ni contre le seul mécanisme principal",
        "l'accord d'Edouard porte sur cette promesse, citée",
        "`Tête relue : <SHA>`",
        "`closingIssuesReferences`",
        "force à nommer une tête, pas à la relire",
        "la PR de revue finale n'est pas visée",
        "hors des lots, un correctif qui ferme une issue par `Fixes #N` nomme aussi la tête relue",
        "aucun type d'événement documenté ne suit ce lien",
        # les écarts du rendu : deux connus, et leur portée (revue finale du lot 15, et sa
        # relecture : un `<?` cache tout jusqu'au premier `>`, même plus bas, et seul un `<!`
        # suivi d'une majuscule ouvre un bloc) ; une liste non close, les autres formes en une
        # phrase, et tous bornés par le SHA (sa ronde 3)
        (
            "La ligne se cherche telle que GitHub la montre, à des écarts près, dont deux connus : "
            "un `<!--` jamais fermé, ouvert dans un élément de liste après quatre espaces ou plus "
            "(une puce imbriquée, ou une ligne qui continue la puce), cache sur GitHub tout ce qui "
            "le suit, et un `<?`, un `<!` suivi d'une majuscule (`<!DOCTYPE`) ou un `<![CDATA[` "
            "ouvert en tête de ligne, tout ce qui le suit jusqu'au premier `>`, même plusieurs "
            "lignes plus bas, ou jusqu'à la fin sans lui ; le contrôle lit encore ces lignes, la "
            "ligne `Tête relue` comme la section des écarts. D'autres formes HTML cachent aussi "
            "sur GitHub ce que le contrôle lit : un `<?` ou un `<!DOCTYPE` après une puce, ou en "
            "ligne et fermé plus bas ; un `<!--` jamais fermé dans une ligne de bloc HTML, comme "
            "`<div><!-- note</div>` ; un attribut ou un titre de lien sur plusieurs lignes. Tous "
            "sont bornés : le SHA de cette ligne doit toujours égaler la tête de la PR."
        ),
        "la branche par défaut",
        "seul à écouter `edited`",
        "le garde lit tous les contrôles, `texte-pr` compris",
        # la revue de la tâche (ronde 2) : la forme stricte, ses refus et ses bornes
        (
            "La section s'arrête au premier titre, quel que soit son niveau, ou à la première ligne de "
            "séparation (`---`) : un écart écrit après n'est pas lu"
        ),
        (
            "dans cet ordre : l'écart, qui peut contenir un séparateur, puis la promesse, qui n'en "
            "contient pas, puis l'accord, dont la date termine la ligne"
        ),
        (
            "Une ligne indentée qui commence par une puce ou un numéro (`-`, `*`, `+`, `1.`) est une "
            "sous-liste, et ne continue pas l'écart"
        ),
        "une section absente, vide ou en double",
        "avec un texte après la date, ou hors de cet ordre",
        # le rang n'est promis qu'aux refus d'une ligne : les refus de la section n'en portent pas
        # (revue finale du lot 15)
        (
            "Le contrôle refuse, sans nommer de ligne : une section absente, vide ou en double ; "
            "« Aucun. » à côté d'un écart ; un commentaire HTML jamais fermé, qui cacherait la "
            "suite. Il refuse, en nommant la ligne par son rang dans la section : une ligne qui "
            "n'est ni « Aucun. » ni un écart, une sous-liste comprise ; un écart vide, sans "
            "« promesse : » suivi d'un texte, sans « accord : » ni « accord d'Edouard : » suivi "
            "d'une date valide `JJ/MM/AAAA`, avec un texte après la date, ou hors de cet ordre."
        ),
        "`- <écart> — promesse : <§ de la spec, ou de l'issue> — accord : JJ/MM/AAAA`",
        "l'ancienne forme, `— accord d'Edouard : JJ/MM/AAAA`, reste admise",
        "**Éprouver le texte avant d'ouvrir la PR.**",
        "n'éprouve ni le format du titre ni la confidentialité",
        "sans `MSYS_NO_PATHCONV` ni `MSYS2_ARG_CONV_EXCL`",
        "Le corps est dans un fichier UTF-8 sans BOM, hors du dépôt",
        (
            "sur un fichier UTF-16, comme ceux qu'écrit PowerShell 5.1, `$(cat …)` retire les "
            "octets nuls, et le contrôle ne lit pas le corps que GitHub recevra : il peut passer "
            "comme refuser"
        ),
        "Un commentaire fermé ou un bloc clôturé ne compte pas",
        (
            "Un bloc indenté de quatre espaces n'est pas écarté : après une puce, il continue l'écart ; "
            "sans puce avant lui, il refuse"
        ),
        "dès que le `ci.yml` du projet n'écoute plus `edited`",
        # le workflow est géré : c'est le `ci.yml` du projet qui est semé (ronde 3)
        (
            "Le `ci.yml` d'un projet est semé : à sa mise à jour, un projet déjà né en retire "
            "`edited` lui-même"
        ),
        (
            "En mode `edouard`, le garde refuse toute fusion de la session : Edouard fusionne, et rien "
            "ne lit les contrôles à sa place"
        ),
        "la CI (le socle et `texte-pr`) le seul filet",
        # une ligne qui commence par un commentaire refuse, et le rendu de GitHub dit pourquoi
        # (ronde 3) : sous une puce, indentée comme son texte, elle paraît dans la puce
        (
            "Une ligne qui commence par un commentaire, après au plus trois espaces, et porte un texte "
            "après lui refuse, comme une "
            "ligne qui n'est ni « Aucun. » ni un écart : GitHub la rend en bloc HTML, son texte tel "
            "quel, sans Markdown, jamais en puce ; sous une puce, il ne la montre dans la puce que si "
            "elle est indentée au moins autant que le texte de la puce"
        ),
        # l'épreuve de la relance (LE-56) : elle rejoue l'événement d'origine, et l'ancien corps
        (
            "Une relance, par `gh run rerun` ou depuis l'interface de GitHub, rejoue l'événement "
            "d'origine : elle relit le titre et le corps de ce moment-là, pas ceux de la PR telle "
            "qu'elle est."
        ),
        "**Ne jamais relancer `texte-pr`.**",
        "Éprouvé dans le dépôt modèle le 07/11/2026",
        (
            "la relance de la première exécution par `gh run rerun` a relu le corps d'avant et est "
            "passée, et `gh pr checks` a montré `texte-pr` vert sur un corps qui refusait"
        ),
        (
            "Pour relire le texte, on retouche le titre ou le corps : la retouche relance "
            "`texte-pr` sur le texte en cours."
        ),
    ):
        assert fragment in texte, fragment
    for perime in (
        "un bloc de code ne compte pas",
        "rien ne bloque côté agent",
        "Ce fichier est semé",
        "GitHub la rend hors de toute liste",
        # la liste des écarts du rendu n'est plus close (relecture de la revue finale du lot 15,
        # ronde 3)
        "à deux écarts près",
        "Les deux écarts sont bornés",
    ):
        assert perime not in texte, perime
    lignes = section.splitlines()
    (ci,) = [ligne for ligne in lignes if ligne.startswith("| CI de base |")]
    assert "du texte de la PR" not in ci
    (rang,) = [i for i, ligne in enumerate(lignes) if ligne.startswith("| workflow `texte-pr` |")]
    assert lignes[rang - 1] == ci
    # le job n'est requis que par la règle d'un dépôt public ; un dépôt privé n'en a pas, et le
    # garde le lit avant une fusion en mode `session` (revue finale du lot 15)
    assert lignes[rang].endswith(
        " Son job, `texte-pr`, est un contrôle requis par la règle de protection d'un dépôt "
        "public ; dans un dépôt privé, qui n'a pas de règle, le garde le lit avant une fusion en "
        "mode `session` |"
    ), lignes[rang]
    assert "**Le texte de la PR.**" in texte
    # Le cycle : seule la PR de clôture ferme l'issue, et elle nomme la tête relue.
    cycle = lire(METHODE).split("## Le cycle d'un lot", 1)[1].split("\n## ", 1)[0]
    (point,) = [b for b in blocs(cycle) if b[0].startswith("5. ")]
    point = " ".join(" ".join(point).split())
    assert "« Closes #N »" in point
    assert "tête relue" in point


def test_methode_dit_l_ordre_du_passage_en_public():
    """GitHub refuse une règle de protection sur un dépôt privé d'un compte gratuit : la
    visibilité d'abord, la règle ensuite (M-0002)."""
    texte = " ".join(lire(METHODE).split())
    assert (
        "d'abord, 👤, Edouard change la visibilité ; ensuite seulement, 👤, la règle de protection"
    ) in texte
    assert "Le changement de visibilité est ensuite à Edouard" not in texte
    aligner = " ".join(lire(RACINE / "docs/aligner.md").split())
    assert (
        "d'abord, 👤, le changement de visibilité ; ensuite seulement, 👤, la règle de protection, "
        "par la ligne du § 6"
    ) in aligner
    assert "une ligne par couple (commit, chemin)" in texte
    assert "une ligne par constat, `<commit> <chemin>`" not in texte


def test_methode_dit_la_nature_des_depots():
    texte = " ".join(lire(METHODE).split())
    for fragment in (
        "**Dépôt de code, dépôt de données.**",
        (
            "La nature est une réponse du modèle (`nature` dans `.copier-answers.yml`, `NATURE` dans "
            "`scripts/modele/reglages.py`)."
        ),
        "Dans un dépôt de code, tout constat refuse, quelle que soit sa visibilité.",
        (
            "En CI, un dépôt public est toujours un dépôt de code, et un dépôt privé prend la nature "
            "écrite sur sa branche par défaut, jamais celle de la PR."
        ),
        (
            "**Un dépôt de code né après M-0006 passe en public sans travail préalable** : il ne lui "
            "faut que sa règle de protection."
        ),
        "**Un dépôt d'avant M-0006 ne passe pas en public** : il se scinde (M-0006, § 7).",
        "la porte relit aussi l'historique d'un dépôt de code chaque semaine (`modele-historique.yml`)",
        "`.github/constats-acceptes.txt`",
        "le message d'un commit compte comme un chemin, `message`",
        "le modèle outille en partie seulement « aucune donnée réelle dans le dépôt »",
        "**Le test d'isolation des chemins de données reste une obligation du projet**",
        # seul un dépôt de la cible `donnees` n'a pas de registre (revue finale du lot 17)
        "Un dépôt de la cible `donnees` n'a pas de registre à lui",
        "Arbitrage du 16/10 : le modèle outille **quatre** familles",
    ):
        assert fragment in texte, fragment
    assert "Avant de passer un dépôt privé en public" not in texte
    assert "Un dépôt de données n'a pas de registre" not in texte


def test_garde_fous_dit_la_porte_des_masques():
    """La ligne `pre-commit` cite la porte des fichiers masqués (LE-23)."""
    section = " ".join(lire(METHODE).split("## Les garde-fous", 1)[1].split("\n## ", 1)[0].split())
    ligne = section.split("| hook git `pre-commit` |", 1)[1].split("| hook git `commit-msg`", 1)[0]
    assert "`.copier-answers.yml`" in ligne
    # Correctif #94 : la porte examine aussi les secrets chiffrés, selon la cible, et en cible
    # `serveur`, à un dépôt seulement (M-0002, amendement du 2026-11-04 ; #95, ronde 3).
    assert (
        "refus d'un fichier du modèle, ou d'un secret chiffré que la chaîne lit (en cible "
        "`donnees`, sauf `cible_code: aucune`, `secrets/*.env.enc` ; en cible `serveur` à un "
        "dépôt, de nature `donnees`, `deploiement/secrets/*.env.enc`), que le `.gitignore` du "
        "projet masque"
    ) in ligne
    assert "dans un dépôt de données, d'un secret chiffré" not in ligne
    # Le principe du remède, et ses trois formes, sans la liste des cas d'avant (#95, ronde 2).
    for fragment in (
        "un dossier du modèle exclu se lève par `!/<dossier>/`",
        (
            "un dossier mixte, où un fichier local peut vivre à côté d'un fichier examiné, se lève, "
            "en exclut le contenu, puis n'admet que ce qu'elle y examine (`!/cles/`, `/cles/*` puis "
            "`!/cles/*.pub`), et un ancêtre exclu, de même, suivi des lignes de ses dossiers"
        ),
        "sous un `.gitignore` imbriqué, ces lignes partent de son dossier",
        # Ce qui reste masqué, sans promettre plus que le code (#95, ronde 3).
        (
            "Ce que la porte n'examine pas reste masqué, sans refus : dans un dossier mixte, un "
            "secret en clair, une clé privée ou un fichier local ; sous un ancêtre levé, un semé du "
            "projet (`docs/cadrage.md` sous `docs/`). Sous un dossier du modèle, tout fichier est "
            "du modèle, sauf un dossier de secrets ou de clés imbriqué, ou un cache Python : un "
            "autre fichier local posé là, même un `.env`, est refusé comme fichier du modèle"
        ),
    ):
        assert fragment in ligne, fragment
    for ancien in (
        "Exclu, ce dossier se lève par",
        "un dossier exclu qui en contient un",
        "`!secrets/`",
        "Un secret en clair, une clé privée ou un fichier local restent ainsi masqués",
    ):
        assert ancien not in ligne, ancien
    # La phrase des masqués vient après celle de la confidentialité : placée avant, elle se lirait
    # comme si la porte des masqués n'avertissait que dans un dépôt privé et tournait en CI.
    assert ligne.index("au hook comme en CI") < ligne.index("Au commit d'un alignement")


def adr_rendu(rendre, nom, **reponses):
    rendu = rendre(**{**REPONSES_SERVEUR, **reponses})
    return " ".join(lire(rendu / "docs/modele/decisions" / nom).split())


def test_m0003_dit_ce_que_la_ci_ne_prouve_pas(rendre):
    """R23 : la CI lance les deux commandes par `docker exec`, qui contourne l'`ENTRYPOINT`."""
    texte = adr_rendu(rendre, "M-0003-contrat-de-l-image.md")
    assert "Le contrat se vérifie à chaque PR" not in texte
    assert "`SAUVEGARDER` et `VERIFIER` dans le conteneur, par `docker exec`" in texte
    assert "La CI ne prouve pas la clause de l'`ENTRYPOINT`" in texte
    assert "le test de restauration" in texte
    # R24 : la mécanique ne pose que deux variables en CI, le projet peut en ajouter
    assert "la mécanique ne pose que `ESSAI_ENV=ci` et `ESSAI_URL_PUBLIQUE`" in texte


@pytest.mark.parametrize("sauvegardes", [True, False])
def test_m0003_et_m0005_disent_le_report(rendre, sauvegardes):
    """C0 : la commande facultative `REPORTER`, son contrat, et la restauration qui la lance."""
    m3 = adr_rendu(rendre, "M-0003-contrat-de-l-image.md", sauvegardes=sauvegardes)
    assert ("REPORTER" in m3) is sauvegardes
    if not sauvegardes:
        return
    for fragment in (
        "une troisième, facultative (`REPORTER=…`)",
        "**`REPORTER /actuel /donnees`, facultative**",
        "`/actuel` est une copie jetable des données en service, montée en écriture",
        # V9 : le rapport est un seul objet JSON, comme le contrôle de restaurer.sh l'exige
        "sa sortie standard étant alors un seul objet JSON",
        "une sortie qui n'est pas un seul objet JSON aussi",
        "64 en cas d'erreur d'usage, ce que rend une image qui ne connaît pas la commande",
        "aucune donnée personnelle",
        # revue C0, mineur 3 : sur un code 0, seul le rapport va au journal
        "seule sa sortie standard, le rapport, va au journal ; sur un échec, ses deux sorties y vont",
        "`REPORTER_SECTION`",
        "**Rien ne lance `REPORTER` avant une vraie restauration**",
    ):
        assert fragment in m3, fragment
    m5 = adr_rendu(rendre, "M-0005-sauvegardes-et-restauration.md")
    for fragment in (
        "[--cle <identité age>] [--sans-report]`",
        "**Le report.**",
        "`~/backups/<nom>/report-<horodatage>/`, en 700",
        "Les données en service ne sont jamais montées",
        "**La copie jetable contient des données personnelles.**",
        "Le projet garantit qu'elles ne portent aucune donnée personnelle",
        "**Tout échec abandonne la restauration, rien n'a changé**",
        "sur un code 0, la sortie standard est un seul objet JSON, le rapport",
        "une sortie qui n'est pas un seul objet JSON",
        # R63 : la copie recontrôlée après le report, sans second VERIFIER ; jq exigé
        "la forme exigée de l'instantané (non vide, rien que des fichiers et des dossiers)",
        "`VERIFIER` ne tourne pas une seconde fois",
        "une restauration où le report doit jouer est refusée avant tout effet",
        # R67 : le reste d'une restauration tuée de force a sa rétention
        "celle qu'un arrêt brutal laisse, la sauvegarde de la nuit la retire, sous le même verrou",
        "**`--sans-report`** est le choix explicite de l'opérateur",
        "`tester-restauration.sh` ne le lance pas",
    ):
        assert fragment in m5, fragment


@pytest.mark.parametrize("sauvegardes", [True, False])
def test_m0004_ne_renvoie_a_m0005_qu_avec_sauvegardes(rendre, sauvegardes):
    """R24 : sans sauvegardes, M-0005 n'est pas rendu, et M-0004 n'y renvoie pas. L'instantané
    des données, celui que la chaîne monte sur /config et /contenu, existe dans les deux cas ;
    seul celui de /donnees suit les sauvegardes."""
    texte = adr_rendu(rendre, "M-0004-chaine-de-livraison.md", sauvegardes=sauvegardes)
    assert ("M-0005" in texte) is sauvegardes
    assert ("instantané de `/donnees`" in texte) is sauvegardes
    assert "**L'instantané des données.** Pour un couple qui a un commit" in texte


def test_m0002_amende():
    texte = lire(DECISIONS / "M-0002-garde-fous-et-confidentialite.md")
    assert "le contrôle de dérive en tient compte" not in texte
    assert "le garde de Claude est alors la seule serrure côté agent" in texte
    # lot 15 : le texte de la PR sort du socle, vers `texte-pr`, qui fait partie du filet
    assert "la CI (le socle et `texte-pr`) le seul filet" in " ".join(texte.split())
    assert "CI du socle le seul filet" not in " ".join(texte.split())
    # le dépôt privé n'a pas que la CI de base : `texte-pr` en fait partie (revue finale du lot 15)
    assert (
        "- Un dépôt **privé** reste possible. Il n'a alors que les hooks et la CI (le socle et "
        "`texte-pr`)."
    ) in texte
    assert "que les hooks, et la CI de base" not in texte
    assert "avertit sur ce qui identifie" in texte
    assert "refuse toujours les secrets" in texte
    assert "gitleaks n'est pas concerné" not in texte
    assert "github.event.repository.private" in texte
    assert "quatre étapes obligatoires" not in texte
    assert "visibilite=public" not in texte
    assert "`VISIBILITE`" not in texte
    assert "la porte suit la nature du dépôt, de code ou de données (M-0006)" in texte
    assert "amendement du 2026-10-17" in texte
    assert "`Monitor`" in texte
    assert "PR obligatoire" not in texte
    # amendement du 18/10 : qui fusionne (`fusion`), et les étiquettes réservées à Edouard
    assert "- **Amendé** le 2026-10-18" in texte
    assert "`fusion`" in texte
    assert "étiquette" in texte
    # les amendements, dans l'ordre chronologique
    dates = re.findall(r"^- \*\*Amendé\*\* le (\S+),", texte, flags=re.MULTILINE)
    assert dates == [
        "2026-10-17",
        "2026-10-18",
        "2026-10-27",
        "2026-10-29",
        "2026-10-29",
        "2026-11-04",
        "2026-11-06",
        "2026-11-22",
        "2026-11-22",
        "2026-11-30",
    ]
    assert (
        "- **Amendé** le 2026-10-29, avec le lot 11 : la porte suit la nature du dépôt, de code ou "
        "de données (M-0006)"
    ) in texte
    # le remède des masqués, tel que masques.py le prescrit : des lignes ancrées (#95, ronde 2)
    texte = " ".join(texte.split())
    assert "ou `!<dossier>/` quand un dossier parent est exclu" not in texte
    assert (
        "`!/<chemin>`, ou les lignes du plus haut dossier exclu, car git ne regarde pas dans un "
        "dossier exclu"
    ) in texte
    # Correctif #94 : un secret chiffré entre ; seul le masque d'un secret en clair ne se lève pas.
    assert "le masque d'un fichier de secrets ne se lève jamais" not in texte
    assert "le masque d'un secret en clair ne se lève jamais" in texte
    # Sous un dossier du modèle, seul un cache Python s'en sort (#95, ronde 4).
    assert "un fichier local s'en sort" not in texte
    assert (
        "ou un cache Python : un autre fichier local posé là, même un `.env`, est refusé comme "
        "fichier du modèle. Ailleurs, le masque d'un secret en clair ne se lève jamais"
    ) in texte


def test_m0002_amende_par_le_correctif_94():
    """La porte des masqués examine l'instance d'un dépôt de données, secrets chiffrés compris, et
    leur remède ne laisse pas entrer un secret en clair (masques.py, `remede`)."""
    brut = lire(DECISIONS / "M-0002-garde-fous-et-confidentialite.md")
    texte = " ".join(brut.split())
    # La porte suit la cible, comme `chemins_examines`, et, en cible `serveur`, la nature.
    assert (
        "- **Amendé** le 2026-11-04, avec le correctif modele-projet#94 : en cible `donnees`, la "
        "porte des fichiers masqués examine aussi l'instance"
    ) in texte
    for fragment in (
        "En cible `donnees`, elle examine aussi `config/README.md` et `contenu/README.md`",
        (
            "sauf `cible_code: aucune`, l'instance : `.sops.yaml`, `env/prod.env`, "
            "`env/staging.env`, `cles/*.pub` et les secrets chiffrés `secrets/*.env.enc`, que la "
            "chaîne lit (amendement du 2026-11-04)"
        ),
        # Le principe du remède, une fois, sans la liste des cas d'avant (#95, ronde 2).
        "un dossier du modèle se lève par `!/<dossier>/`",
        (
            "un dossier mixte, où un fichier local peut vivre à côté d'un fichier examiné, se lève, "
            "en exclut le contenu, puis n'admet que ce qu'elle y examine, et un ancêtre exclu, de "
            "même, suivi des lignes de ses dossiers"
        ),
        "Sous un `.gitignore` imbriqué, ces lignes partent de son dossier",
        # En cible `serveur`, ce que le modèle écrit, et l'instance à un dépôt (#95, ronde 3).
        (
            "En cible `serveur`, elle n'examine sous `deploiement/` que ce que le modèle y écrit, "
            "ses fichiers de premier niveau par leur nom, et l'instance et ses secrets chiffrés "
            "qu'à un dépôt, en nature `donnees` : un dépôt de code a les siens dans "
            "`<nom>-donnees`"
        ),
        (
            "Ce que la porte n'examine pas reste masqué, sans refus, un semé du projet sous un "
            "ancêtre levé compris, que la vérification de `docs/aligner.md` voit"
        ),
    ):
        assert fragment in texte, fragment
    assert "Dans un dépôt de données, elle examine aussi" not in texte
    for ancien in (
        "Exclu, ce dossier se lève par",
        "un dossier exclu qui en contient un",
        "`!secrets/`",
        "lève leur masque sans celui des secrets en clair",
    ):
        assert ancien not in texte, ancien
    # Relecture de la reprise : une ligne de la puce dépassait 100 caractères.
    (puce,) = [
        b for b in blocs(brut) if b[0].startswith("- **Un fichier du modèle que le `.gitignore`")
    ]
    (amendement,) = [
        b for b in blocs(brut) if b[0].startswith("- **Amendé** le 2026-11-04, avec le correctif")
    ]
    longues = [ligne for ligne in (*puce, *amendement) if len(ligne) > 100]
    assert not longues, longues


def test_m0006_dit_ce_que_la_scission_refait():
    """La scission ne fait pas que déplacer : `env/` et `cles/` sont rendus à neuf, et
    `.sops.yaml`, resté à la racine, se refait pour le nouveau chemin des secrets (#94)."""
    brut = lire(DECISIONS / "M-0006-code-et-donnees.md")
    assert "- **Amendé** le 2026-11-04, avec le correctif modele-projet#94 : à la scission," in brut
    texte = " ".join(brut.split())
    assert "ne fait ensuite que déplacer ces dossiers, avec `deploiement/env/`" not in texte
    for fragment in (
        "La scission déplace ensuite ces dossiers et les secrets chiffrés vers le dépôt de données",
        "Le modèle y rend `env/` et `cles/` à la place de `deploiement/env/` et de `deploiement/cles/`",
        "`.sops.yaml` s'y refait pour le nouveau chemin des secrets (amendement du 2026-11-04)",
        "Le contrat de l'application ne change pas (M-0004, § 8)",
    ):
        assert fragment in texte, fragment
    puce = brut.split("- **Un projet né avant M-0006 garde la chaîne à un dépôt", 1)[1]
    puce = puce.split("\n\n", 1)[0]
    longues = [ligne for ligne in puce.splitlines() if len(ligne) > 100]
    assert not longues, longues


# m3 : ce qui est garanti, exactement. Le mode lui-même se lit par l'API de GitHub ; la branche de
# `ref=` vient des réglages locaux, et `--fusion` posé dans un `settings.json` local l'emporte.
@pytest.mark.parametrize("chemin", [METHODE, DECISIONS / "M-0002-garde-fous-et-confidentialite.md"])
def test_lecture_du_mode_de_fusion_exacte(chemin):
    texte = " ".join(lire(chemin).split())
    assert "jamais dans la copie locale" not in texte
    assert "pas dans la copie locale" not in texte
    assert "Le mode lui-même se lit sur GitHub, par l'API (`gh api`)" in texte
    assert "Deux entrées restent locales" in texte
    assert "`BRANCHE_PRINCIPALE`" in texte
    assert "`ref=`" in texte
    assert "`--fusion" in texte
    assert "dans un `settings.json` de la copie" in texte


def test_methode_ligne_signaux():
    texte = lire(METHODE)
    assert "| hook Claude `SessionStart`" in texte
    assert "le garde de Claude **et les signaux** toujours branchés" in texte
    # lot 14, puis lot 20 : le gabarit resté vide, puis les trois avertissements neufs, après
    # « Il ne bloque jamais. », avant les phrases des forks
    (ligne,) = [lig for lig in texte.splitlines() if lig.startswith("| hook Claude `SessionStart`")]
    assert ligne.startswith(
        "| hook Claude `SessionStart` (au démarrage et à la reprise) | affiche ce qui est rouge sur "
        "GitHub : les exécutions de la branche principale, les PR ouvertes et les workflows "
        "désactivés. Il ne bloque jamais. Il signale aussi un gabarit resté vide que le README lie, "
        "un README qui ne lie aucun document du dépôt, un « État » de `AGENTS.md` de plus de 40 "
        "lignes, une mémoire au-delà du budget, un import absent ou hors du dépôt, et, dans le "
        "README, une copie qui se périme (une version, une heure, un arbre de "
        "fichiers, un lot au futur) ou une issue citée. Ce que n'importe qui écrit depuis un fork "
        "n'entre pas dans le contexte de Claude : "
    )
    for phrase in (
        "les exécutions de PR (`pull_request…`) sont écartées",
        "une PR ou un workflow venus d'ailleurs que le dépôt s'affichent sans le texte qu'ils portent",
        (
            "Une PR d'un fork paraît ainsi sans titre ni nom de contrôle, un workflow absent de la "
            "copie, sans son nom |"
        ),
    ):
        assert phrase in ligne, phrase
    texte = lire(DECISIONS / "M-0002-garde-fous-et-confidentialite.md")
    assert "`SessionStart`" in texte
    assert "signaux.py" in texte


@pytest.mark.parametrize("chemin", [METHODE, DECISIONS / "M-0002-garde-fous-et-confidentialite.md"])
def test_signaux_n_affichent_pas_ce_qu_un_fork_ecrit(chemin):
    """Revue finale du lot 8 : les exécutions de PR écartées, et rien du texte d'un fork."""
    texte = " ".join(lire(chemin).split())
    assert "les exécutions de PR (`pull_request…`) sont écartées" in texte
    assert (
        "une PR ou un workflow venus d'ailleurs que le dépôt s'affichent sans le texte qu'ils portent"
        in texte
    )
    assert (
        "Une PR d'un fork paraît ainsi sans titre ni nom de contrôle, un workflow absent de la "
        "copie, sans son nom" in texte
    )
    assert "que tout le monde peut écrire" not in texte
    assert "que n'importe qui peut écrire sur un dépôt public" not in texte


# --- lot 12 : le contrat de /config et la chaîne à deux dépôts (M-0006, §§ 4 à 6) ---

AMENDE_LOT_12 = "- **Amendé** le 2026-10-29, avec le lot 12 :"


@pytest.mark.parametrize("sauvegardes", [True, False])
def test_m0003_dit_le_contrat_de_l_instance(rendre, sauvegardes):
    """M-0003, amendé : /config, /contenu, les deux commandes, le champ configuration, la règle
    des paires et l'exemple, tels que lib.sh, deployer.sh et ci/verifier-image.sh les font."""
    texte = adr_rendu(rendre, "M-0003-contrat-de-l-image.md", sauvegardes=sauvegardes)
    assert AMENDE_LOT_12 in texte
    for fragment in (
        "### 6. L'instance : `/config` et `/contenu`",
        "`VERIFIER_CONFIG=<mots>` : lancée en `<mots> /config`",
        "`<mots> /contenu /en-service`",
        "Codes : 0 conforme, 2 non conforme, 64 usage ; tout autre code refuse.",
        "sans réseau (`--network none`)",
        "**Ils vont par paires**",
        "au moins un fichier autre que le `README.md` de sa racine",
        "**La santé dit quelle configuration sert**",
        "`exemple` en staging et `montee` en prod",
        "**Le staging ne monte jamais `/config`**",
        "**La prod ne se replie pas sur l'exemple**",
        "vers un couple précédent sans commit de données",
        # la prod sert sans /config dans deux cas : les deux retours vers une version d'avant
        "Deux exceptions, où la prod sert sans `/config`",
        "l'échec de la première version qui déclare `VERIFIER_CONFIG`",
        "une commande déclarée sans son dossier d'exemple refuse",
        "un dossier d'exemple sans sa commande n'est pas vérifié, et le journal le dit",
        "Un projet à un dépôt porte lui aussi son exemple, à côté d'`instance/`",
        "**Un projet qui ne déclare ni l'une ni l'autre ne voit aucun changement**",
        # à un dépôt, la CI du code vérifie instance/ comme le fera le déploiement
        (
            "À un dépôt, la CI du code vérifie `instance/` comme le fera le déploiement, dès qu'une "
            "commande est déclarée"
        ),
        "et le déploiement revérifie",
    ):
        assert fragment in texte, fragment
    assert "la CI ne lit pas `instance/`" not in texte
    assert "Une seule exception" not in texte
    # La route de santé du § 2 annonce le champ, et la CI prouve la clause de l'ENTRYPOINT pour
    # les deux commandes de l'instance, qu'elle lance par docker run.
    assert "pour un projet qui lit son instance (amendement du 2026-10-29) : `exemple` ou" in texte
    assert (
        "**La CI prouve la clause de l'`ENTRYPOINT` pour `VERIFIER_CONFIG` et `VERIFIER_CONTENU`**"
        in texte
    )
    assert not RENVOI_AU_PLAN.search(texte)


@pytest.mark.parametrize(
    ("reponses", "mode"),
    [(REPONSES_SERVEUR, "un"), (REPONSES_SERVEUR_CODE, "deux")],
    ids=["un-depot", "deux-depots"],
)
def test_m0004_dit_le_couple_et_les_deux_modes(rendre, reponses, mode):
    """M-0004, amendé : les deux modes, le couple, l'instantané monté, les étiquettes de données,
    les déclencheurs et le retour arrière, avec les limites que la sonde et deployer.sh tiennent."""
    texte = " ".join(
        (rendre(**reponses) / "docs/modele/decisions/M-0004-chaine-de-livraison.md")
        .read_text(encoding="utf-8")
        .split()
    )
    assert AMENDE_LOT_12 in texte
    for fragment in (
        "### 8. Le couple et les deux modes",
        "| | À deux dépôts | À un dépôt |",
        "`deploye` et `precedent` portent `<image@sha256:…> <version> <commit>`",
        "`echec` porte `<image@sha256:…> <commit>`",
        "`read -r image version _`",
        "`donnees-AAAA.MM.JJ.n`",
        # le mode un : le commit du couple est la révision de l'image
        "la révision de l'image visée",
        "le commit que la `vX.Y.Z` désigne",
        # la déclaration qui compte : celle de la version du code visée
        "la déclaration de la version du code visée, jamais celle qu'on quitte",
        # un projet sans commande, et la limite de l'env et des secrets
        "qu'avant l'appel de `deployer.sh`",
        "**La limite d'un projet sans commande.**",
        # l'attente d'une étiquette de données
        "« aucune version des données »",
        "son signal ok dit « <version> attend une version des données »",
        # le staging suit la branche que nomme BRANCHE_DONNEES, pas forcément la principale
        "la tête de la branche que nomme `ESSAI_BRANCHE_DONNEES`",
        # une commande ajoutée ou retirée
        "Dans l'intervalle, la CI des données refuse",
        # le retour arrière et ses deux cas de transition
        "ne monte ni ne vérifie rien, même si `projet.env` déclare une commande",
        "pas de retour arrière après une version qui retire ses commandes",
        # le cas général : --retour vérifie precedent avec la déclaration de la version quittée
        (
            "`--retour` vérifie le couple de `precedent` avec la déclaration de la version qu'il "
            "quitte, le `projet.env` du clone en service. Après une version qui ajoute ou retire "
            "une commande, le retour peut donc être refusé : par la règle des paires, ou par le "
            "code 64 de l'ancienne image, qui ne connaît pas la commande. Le refus ne change rien. "
            "Le remède est une étiquette (§ 2), qui remet en service un couple vérifié."
        ),
        "forme un couple nouveau : l'ancienne image et le commit de données en service",
        # les clones des données
        "« clone des données absent »",
        "seule l'absence du signal ok avertit",
        "« clone des données modifié »",
        "« mise à jour du clone des données impossible »",
        # le ménage des instantanés, au § 8 : ce qu'il garde
        "**Le ménage des instantanés.**",
        "plus les 3 plus récents des autres, et retire les autres, ainsi que tout `.partiel`",
        # l'instantané, puis son montage, en deux paragraphes
        "**Le montage de l'instantané.**",
    ):
        assert fragment in texte, fragment
    assert "la tête de la branche principale des données" not in texte
    assert "la tête de sa branche principale" not in texte
    # Les clés du parc se lisent dans le clone des données, selon le mode.
    assert "`deploiement/cles/serveur.pub` et `hors-ligne.pub`" not in texte
    assert "`cles/` à deux dépôts, `deploiement/cles/` à un dépôt" in texte
    # Ce projet-ci : son mode, dit en une phrase.
    phrase = {"un": "Ce projet est à un dépôt", "deux": "Ce projet est à deux dépôts"}
    assert phrase[mode] in texte
    autre = "deux" if mode == "un" else "un"
    assert phrase[autre] not in texte
    assert not RENVOI_AU_PLAN.search(texte)


def test_m0005_dit_le_couple_de_l_instantane(rendre):
    """M-0005, amendé : le .couple voisin, son chiffrement, son envoi, et la restauration qui le
    dit ; la clé hors ligne se lit dans le clone des données."""
    texte = adr_rendu(rendre, "M-0005-sauvegardes-et-restauration.md")
    assert AMENDE_LOT_12 in texte
    for fragment in (
        "**Le couple de l'instantané.**",
        "`<nom>-<horodatage>.couple`",
        "celui de `deploye` à cet instant",
        "pour `pre-deploiement/`, le couple que le déploiement quitte",
        "`<nom>-<horodatage>.couple.age`",
        "l'archive part quand même, et la nuit est en échec",
        "« couple de l'instantané inconnu »",
        "Le couple ne décide de rien",
        "demande la phrase deux fois",
        # au premier déploiement, sans deploye, pas de .couple
        "Sans `deploye`, ou s'il ne se lit pas, il n'y a pas de `.couple`",
        # la restauration lit le couple avec la source, et le dit après VERIFIER
        "Avec la source, la restauration lit le couple dans le fichier voisin",
        "Après `VERIFIER`, elle le dit quand il diffère du couple déployé",
    ):
        assert fragment in texte, fragment
    assert "Après `VERIFIER`, la restauration lit le couple" not in texte
    assert "deploiement/cles/" not in texte
    assert "en 4e position" not in texte
    assert not RENVOI_AU_PLAN.search(texte)


def test_m0002_amende_par_le_lot_12():
    """La porte d'un dépôt de code suit le premier segment du chemin, et le motif age ; le garde
    refuse l'envoi d'une étiquette de données."""
    texte = " ".join(lire(DECISIONS / "M-0002-garde-fous-et-confidentialite.md").split())
    assert AMENDE_LOT_12 in texte
    for fragment in (
        "**Dans un dépôt de code, la porte suit aussi les chemins**",
        "un fichier dont le premier segment du chemin est `instance/`, `config/` ou `contenu/`",
        "un `src/config/` reste du code",
        (
            "un fichier nommé `*.enc` ou `.sops.yaml`, et un `*.pub` dans un dossier `cles/`, "
            "à toute profondeur"
        ),
        "une clé publique `age` (`age1…`), où qu'elle soit écrite",
        # l'exception du gabarit ne vaut que pour les noms : config/x.jinja refuse
        "sauf un gabarit `….jinja`, qui n'est pas le fichier qu'il rend",
        "`instance/`, `config/` ou `contenu/`, gabarit compris",
        "`.github/constats-acceptes.txt`",
        "`donnees-AAAA.MM.JJ.n`",
    ):
        assert fragment in texte, fragment
    assert "où qu'elle soit écrite. Un gabarit" not in texte
    assert not RENVOI_AU_PLAN.search(texte)


def test_m0006_dit_le_choix_des_deux_modes():
    """M-0006 : son § 6 dit le choix fait (les deux modes sont gardés) ; son § 3 dit la règle des
    chemins telle que la porte la tient (le premier segment)."""
    texte = " ".join(lire(DECISIONS / "M-0006-code-et-donnees.md").split())
    assert AMENDE_LOT_12 in texte
    assert "Le lot de la chaîne a gardé les deux modes" in texte
    assert "passe aux versions suivantes du modèle sans attendre sa scission" in texte
    assert "`instance/config/` et `instance/contenu/`" in texte
    assert "tout `contenu/`, à n'importe quelle profondeur" not in texte
    assert (
        "tout fichier sous un dossier de premier niveau `instance/`, `config/` ou `contenu/`"
        in texte
    )
    assert not RENVOI_AU_PLAN.search(texte)


def test_m0006_dit_ou_vit_le_script():
    """M-0006, § 7 : le script de création des deux dépôts est nommé, avec son dépôt."""
    texte = " ".join(lire(DECISIONS / "M-0006-code-et-donnees.md").split())
    assert "`poste/Nouveau-Projet.ps1`" in texte
    assert "`modele-projet`" in texte


def test_methode_dit_les_deux_modes_et_les_etiquettes_de_donnees():
    """La méthode : les étiquettes de données sont à Edouard (la table du garde), la porte d'un
    dépôt de code suit les chemins, et les deux modes de la chaîne, avec le contrôle des secrets
    d'un dépôt de données."""
    texte = " ".join(lire(METHODE).split())

    def ligne_de_la_table(debut, suivante):
        return texte.split(debut, 1)[1].split(suivante, 1)[0]

    garde = ligne_de_la_table("| hook Claude `PreToolUse`", "| hook Claude `SessionStart`")
    assert "un refspec `refs/tags/…`, `v1.2.3` ou `donnees-…`" in garde
    # chaque famille d'écriture par l'API que le garde refuse est nommée, avec son motif
    familles = (
        ("les fusions (`…/merge`)", ("/merge",)),
        ("les références de git (`git/refs`)", ("git/refs",)),
        ("les contenus (`…/contents/`)", ("/contents/",)),
        (
            "les règles et protections de branche (`…/rulesets`, `…/protection`)",
            ("/rulesets", "/protection"),
        ),
        (
            "les objets de git (`git/commits`, `git/trees`, `git/tags`)",
            ("git/(commits|trees|tags)",),
        ),
        ("la mise à jour d'une branche (`…/update-branch`)", ("/update-branch",)),
        ("les publications (`…/releases`)", ("/releases",)),
    )
    for nom, motifs in familles:
        assert nom in garde, nom
        for motif in motifs:
            assert motif in garde_claude.API_ECRITURE.pattern, motif
    # et dans l'autre sens : le motif du garde n'a pas d'alternative que la ligne du tableau ne
    # nomme pas (la liste exacte, le motif ayant un groupe)
    alternatives = "|".join(motif for _, motifs in familles for motif in motifs)
    assert garde_claude.API_ECRITURE.pattern == alternatives, (
        "une écriture par l'API a changé dans `API_ECRITURE` : aligner la ligne du garde dans "
        "`methode.md` et cette table"
    )
    assert "les lectures passent" in garde
    pre_commit = ligne_de_la_table("| hook git `pre-commit` |", "| hook git `commit-msg`")
    instance = "les fichiers de l'instance, lus sur leur chemin, et toute clé publique `age`"
    assert instance in pre_commit
    for fragment in (
        "Les étiquettes de données `donnees-AAAA.MM.JJ.n` sont à Edouard, comme les `vX.Y.Z`",
        "**La porte d'un dépôt de code suit aussi les chemins.**",
        "tout fichier dont le premier segment du chemin est `instance/`, `config/` ou `contenu/`",
        "sauf un gabarit `….jinja`, qui n'est pas le fichier qu'il rend",
        "`instance/`, `config/` ou `contenu/`, gabarit compris",
        "**Les deux modes de la chaîne.**",
        "la branche des données que nomme `env/staging.env` (`…_BRANCHE_DONNEES`)",
        "**À deux dépôts**",
        "**À un dépôt**",
        "la plus haute `vX.Y.Z` du code et la plus haute étiquette de données",
        "la prod prend le commit de la plus haute `vX.Y.Z`",
        "sont contrôlés par `modele-donnees.yml`, contre le `.cles` du dépôt de code",
        "`secrets.ps1 refaire` y prend le `.cles` du clone voisin du dépôt de code",
    ):
        assert fragment in texte, fragment
    assert not RENVOI_AU_PLAN.search(texte)


def blocs(texte):
    """Les paragraphes et les éléments de liste du Markdown, chacun en ses lignes."""
    resultat, courant = [], []
    for ligne in texte.splitlines():
        if not ligne.strip() or re.match(r"\s*(?:[-*] |\d+\. |#)", ligne):
            if courant:
                resultat.append(courant)
            courant = [ligne] if ligne.strip() else []
        else:
            courant.append(ligne)
    if courant:
        resultat.append(courant)
    return resultat


def test_les_phrases_recoupees_tiennent_en_100_caracteres():
    """La revue finale du lot de la chaîne : trois phrases dépassaient 100 caractères, ou étaient
    coupées par un retour à la ligne au milieu de leur élément. Chaque élément qui les porte tient
    en 100 caractères par ligne, et seule sa dernière ligne est courte."""
    (m0005,) = DECISIONS.glob("*M-0005-sauvegardes-et-restauration.md*")
    cas = (
        (m0005, "**Le couple ne décide de rien**"),
        (METHODE, "`secrets.ps1 refaire` y prend le `.cles` du clone voisin du dépôt de code"),
        (DECISIONS / "M-0006-code-et-donnees.md", "La prod y prend le commit de la plus haute"),
    )
    for chemin, phrase in cas:
        trouves = [b for b in blocs(lire(chemin)) if phrase in " ".join(" ".join(b).split())]
        assert len(trouves) == 1, phrase
        (bloc,) = trouves
        assert max(len(ligne) for ligne in bloc) <= 100, phrase
        assert min(len(ligne) for ligne in bloc[:-1]) >= 70, phrase


def test_changer_de_cible_dit_ce_que_fait_copier():
    """« Changer de cible » disait que les semés de l'ancienne cible restaient : Copier en retire
    une partie, même retouchés, et garde l'ancien contenu des autres (#94). Le passage d'un projet
    à un dépôt en dépôt de données, qu'éprouve `tests/test_mise_a_jour.py`, y est nommé."""
    (bloc,) = [b for b in blocs(lire(METHODE)) if b[0].startswith("- Changer de cible,")]
    texte = " ".join(" ".join(bloc).split())
    assert "Les fichiers semés de l'ancienne cible restent" not in texte
    for fragment in (
        (
            "Les fichiers semés de l'ancienne cible que la nouvelle ne rend pas disparaissent "
            "aussi, même retouchés, sans conflit ni `.rej`"
        ),
        "Les semés que les deux cibles rendent gardent leur contenu d'avant",
        "Copier sème à neuf un semé absent du projet",
        "Une question nouvelle prend son défaut sous `--defaults`",
        "`--data cible_code=serveur` est obligatoire",
        # Revue de #95 : `.gitignore` porte les règles du projet, et son retrait salit l'arbre.
        "Sauf `.gitignore`, qui ne se retire jamais",
        "ce que Copier refuse comme un arbre sale",
        # Relecture de la reprise : sous `*secret*`, `secrets/` reste exclu sans `!/secrets/`, et la
        # porte des masqués ne le voit pas, puisque le secret chiffré déplacé est suivi. Ces lignes
        # sont celles de son remède pour ce dossier mixte (#95, ronde 2).
        (
            "pour un dépôt de données, `!/secrets/`, `/secrets/*` puis `!/secrets/*.env.enc`, à la "
            "fin du fichier : les lignes que la porte des masqués donne pour ce dossier mixte, et "
            "qu'elle ne demande pas, puisqu'elle ne voit pas un secret chiffré déjà suivi"
        ),
        # Copier ne déplace rien de ce qu'il ne connaît pas.
        "Ce que le modèle ne connaît pas reste où il est",
        "se déplacent par `git mv`",
    ):
        assert fragment in texte, fragment
    assert max(len(ligne) for ligne in bloc) <= 100
    assert min(len(ligne) for ligne in bloc[:-1]) >= 70


# Le principe du remède de la porte des masqués (#95, ronde 2 après relecture) : chaque texte le dit
# une fois, au lieu d'énumérer des cas, et `tests/test_masques.py` le prouve par une matrice.
PRINCIPE_DU_REMEDE = "n'admet que ce que la porte examine, toujours par des lignes ancrées"


def _aplati(texte):
    return " ".join(texte.split())


def _docstring_des_masques():
    return _aplati(ast.get_docstring(ast.parse(lire(TEMPLATE / "scripts/modele/masques.py"))))


def _ligne_pre_commit():
    section = _aplati(lire(METHODE).split("## Les garde-fous", 1)[1].split("\n## ", 1)[0])
    return section.split("| hook git `pre-commit` |", 1)[1].split("| hook git `commit-msg`", 1)[0]


def _changer_de_cible():
    (bloc,) = [b for b in blocs(lire(METHODE)) if b[0].startswith("- Changer de cible,")]
    return _aplati(" ".join(bloc))


def _puce_des_masques_de_m0002():
    brut = lire(DECISIONS / "M-0002-garde-fous-et-confidentialite.md")
    (puce,) = [
        b for b in blocs(brut) if b[0].startswith("- **Un fichier du modèle que le `.gitignore`")
    ]
    return _aplati(" ".join(puce))


def _correctif_dans_le_journal():
    brut = lire(RACINE / "CHANGELOG.md")
    return _aplati(brut.split("Correctif du 04/11 : la scission", 1)[1].split("\n\n", 1)[0])


@pytest.mark.parametrize(
    ("texte", "fragment", "anciens"),
    [
        (
            _docstring_des_masques,
            f"Le principe du remède : il {PRINCIPE_DU_REMEDE}.",
            ("Un dossier de secrets exclu ne se lève jamais seul",),
        ),
        (_ligne_pre_commit, f"Le remède {PRINCIPE_DU_REMEDE}", ("Exclu, ce dossier se lève",)),
        (
            _changer_de_cible,
            "les lignes que la porte des masqués donne pour ce dossier mixte",
            ("puisque la porte des masqués ne voit pas un secret chiffré déjà suivi, et",),
        ),
        (
            _puce_des_masques_de_m0002,
            f"Le remède {PRINCIPE_DU_REMEDE}",
            ("Exclu, ce dossier se lève", "un dossier exclu qui en contient un"),
        ),
        (
            _correctif_dans_le_journal,
            f"le remède {PRINCIPE_DU_REMEDE}",
            ("et de même après l'exception d'un dossier exclu qui le contient",),
        ),
    ],
    ids=["docstring", "pre-commit", "changer-de-cible", "m0002", "journal"],
)
def test_le_principe_du_remede_dit_une_fois(texte, fragment, anciens):
    lu = texte()
    assert lu.count(fragment) == 1, fragment
    for ancien in anciens:
        assert ancien not in lu, ancien


# --- lot 14 : le README des projets ---

DOCUMENTATION = TEMPLATE / "docs/modele/documentation.md"
M0002 = DECISIONS / "M-0002-garde-fous-et-confidentialite.md"
# Un bloc de code clôturé, de sa clôture d'ouverture à sa clôture de fermeture.
CLOTURE = re.compile(r"^ {0,3}(`{3,}|~{3,})[^\n]*\n.*?^ {0,3}\1[ \t]*$", re.MULTILINE | re.DOTALL)
TITRES_DOCUMENTATION = [
    "## Le README",
    "## Ce qui n'y va jamais",
    "## Sur un téléphone",
    "## Un fait une fois",
    "## L'« État » et le journal",
    "## Les textes d'un projet",
    "## Les ADR",
    "## Retirer un texte",
    "## Les contrôles",
]
# Ce que le texte géré et la docstring de `documentation.py` disent dans les mêmes mots : ce que
# la carte ne compte pas, ce qu'un lancement local dit de la CI, et les écarts connus à GitHub.
# Le remède des écarts connus vaut aussi pour la clôture d'un plan et pour la casse, et reste vrai
# des liens (relecture des corrections de la revue finale du lot 17).
REMEDE_DES_ECARTS = (
    "Le remède, chaque fois : écrire le lien sous une forme ordinaire, hors de ces blocs ; dans un "
    "plan, écrire de même les gestes de la clôture et les titres du plan sous la forme que GitHub "
    "rend, hors d'un commentaire et d'une définition, chaque titre en `#`, seul sur sa ligne ; "
    "écrire un chemin dans la casse du fichier."
)
DOCUMENTATION_ET_DOCSTRING = (
    "`CLAUDE.local.md`, que le `.gitignore` semé exclut ; un projet né plus tôt l'y ajoute",
    "un `.md` de la racine non suivi compte en local, et la CI ne le voit pas",
    "le README et `CLAUDE.md` se lisent tels qu'ils sont dans la copie, validés ou non",
    (
        "la nature se lit dans la copie, alors qu'en CI un dépôt privé prend celle de sa branche "
        "par défaut"
    ),
    "ne compte en local qu'un `LICENSE` suivi, comme la CI",
    (
        'Un lien HTML (`<a href="…">`) ne compte pas : la carte demande un lien Markdown, et le '
        "remède est la forme `[texte](cible)`"
    ),
    (
        "dans un bloc clôturé à l'intérieur d'une citation, ou d'un élément de liste indenté de "
        "quatre colonnes ou plus, s'il s'ouvre par des tildes ou qu'une ligne vide le coupe"
    ),
    "dans une citation ou un élément de liste, dans un bloc ouvert par `<!--`",
    "un lien dont le texte porte un `|` dans une cellule de tableau",
    "Un `<!--` jamais fermé qui ouvre une ligne, hors du code, cache la suite, comme sur GitHub",
    # revue finale du lot 20 : la limite de la copie, puis celle de l'issue citée
    (
        "que GitHub cache ; un `<!--` ouvert au milieu d'une ligne et fermé plus bas, au-delà de "
        "son paragraphe, cache ce qui le sépare de sa fermeture, que GitHub montre"
    ),
    (
        "paraît mettre en code ; un `<!--` ouvert au milieu d'une ligne et fermé plus bas, "
        "au-delà de son paragraphe, cache ce qui le sépare de sa fermeture, que GitHub montre"
    ),
    # les limites des trois avertissements neufs, dans les mêmes mots que la docstring
    (
        "Ses limites : un titre « Etat », sans accent, ou « L'état du projet » n'est pas lu, ni un "
        "« État » de niveau 3."
    ),
    (
        "Ses limites, dont la liste n'est pas close : un futur dit autrement (« va ajouter », "
        "« est prévu ») ; un mot qui date absent de la liste ; une version à deux nombres "
        "(`v1.2`) ; un arbre dessiné en ASCII (`|--`) ; un nombre recopié (de tests, de lignes), "
        "qu'aucune "
        "recherche ne sépare d'un nombre utile ; une phrase de prose devenue fausse. Une recherche "
        "peut aussi donner un constat de trop : un mot fini par « ra » ou « ront » près d'un lot "
        "(« Sahara » près d'un « lot 3 », « le front du lot 3 »), une correspondance de ports "
        "(`80:80`) ou un rapport (`16:10`) lus comme une heure, un numéro de section à trois "
        "nombres (`4.3.1`) lu comme une version, un dessin en traits (`│ boîte │`) lu comme un "
        "arbre. Un commentaire fermé qui enjambe un bloc de code laisse lire le bloc, que GitHub "
        "cache ; un `<!--` en tête de ligne, fermé seulement dans un bloc de code, cache la suite, "
        "que GitHub montre. Un code en ligne qui porte le dernier `-->` du texte cache ce qu'il "
        "porte entre `<!--` et `-->`, que GitHub montre ; un `<!--` en tête de ligne qu'un accent "
        "grave ouvert plus haut paraît mettre en code laisse lire ce qu'il ouvre, que GitHub "
        "cache ; un `<!--` ouvert au milieu d'une ligne et fermé plus bas, au-delà de son "
        "paragraphe, cache ce qui le sépare de sa fermeture, que GitHub montre. Seul le README est "
        "lu : un texte vers lequel il aiguille ne l'est pas."
    ),
    (
        "Ses limites, dont la liste n'est pas close : `GH-12`, que GitHub lie aussi ; une "
        "référence dans un bloc HTML que le texte ne retire pas ; une couleur en chiffres seuls "
        "(`#000000`) hors du code ; un chemin suivi d'une ancre en chiffres hors d'un lien "
        "(`docs/a.md#12`), lu comme `<compte>/<dépôt>#N` ; un chemin `…/issues/12` en prose ; une "
        "référence dans un bloc de code indenté, ou dans une cible de lien qui porte une "
        "parenthèse ; une référence après un `<!--` en tête de ligne qu'un accent grave ouvert "
        "plus haut paraît mettre en code ; un `<!--` ouvert au milieu d'une ligne et fermé plus "
        "bas, au-delà de son paragraphe, cache ce qui le sépare de sa fermeture, que GitHub "
        "montre."
    ),
    # les liens seulement : un titre qui suit coupe le paragraphe, et reste lu, comme sur GitHub
    "un commentaire HTML ouvert dans un paragraphe cache les liens jusqu'à sa fermeture, plus loin",
    (
        "et d'autres formes rares des conteneurs et des commentaires (un bloc clôturé non fermé "
        "dans un élément de liste, un code en ligne qui franchit une ligne `>` vide, un texte de "
        "lien à plus de trois niveaux de crochets, une définition après un titre souligné, un "
        "commentaire fermé par `--->` dans un paragraphe)"
    ),
    # un commentaire jamais fermé dans un élément de liste, que `DEBUT_DE_BLOC` ne suit pas, et sa
    # portée (revue finale du lot 15)
    (
        "un `<!--` jamais fermé, ouvert dans un élément de liste après quatre espaces ou plus (une "
        "puce imbriquée, ou une ligne qui continue la puce), cache sur GitHub tout ce qui le suit, "
        "mais les contrôles lisent encore la suite : un titre, et donc la section « Ce qui fait "
        "foi », la section des écarts à la spec, les sections d'un plan, ses titres de tâche ou "
        "de tranche, le texte de son unité de clôture et ses lignes « Plan maître : » et « Hors "
        "lot : », et la ligne « Tête relue », qui doit toujours nommer la tête de la PR"
    ),
    # un bloc `<?`, `<!DOCTYPE` ou `<![CDATA[`, qui cache tout jusqu'au premier `>`, même plus bas,
    # et que `texte_pr.py` et `plan.py` ne cherchent pas (relecture de la revue finale du lot 15)
    (
        "qui doit toujours nommer la tête de la PR ; un bloc ouvert en tête de ligne par `<?`, "
        "par `<!` suivi d'une majuscule (`<!DOCTYPE`) ou par `<![CDATA[` cache de même sur "
        "GitHub tout ce qui le suit jusqu'au premier `>`, même plusieurs lignes plus bas, ou "
        "jusqu'à la fin sans lui, mais `texte_pr.py` et `plan.py`, qui ne cherchent que `<!--`, "
        "lisent encore la ligne « Tête relue », la section des écarts, les sections d'un plan, "
        "ses titres de tâche ou de tranche, le texte de son unité de clôture et ses lignes « Plan "
        "maître : » et « Hors lot : »."
    ),
    # une liste non close : deux écarts connus, puis les autres formes en une phrase (relecture de
    # la revue finale du lot 15, ronde 3)
    (
        "D'autres laissent passer à tort ce que GitHub cache, et touchent aussi `texte_pr.py` et "
        "`plan.py`"
    ),
    "; deux sont connus : un `<!--` jamais fermé, ouvert dans un élément de liste",
    (
        "ses lignes « Plan maître : » et « Hors lot : ». D'autres formes HTML cachent aussi sur "
        "GitHub ce que les contrôles lisent : un `<?` ou un `<!DOCTYPE` après une puce, ou en "
        "ligne et "
        "fermé plus bas ; un `<!--` jamais fermé dans une ligne de bloc HTML, comme "
        "`<div><!-- note</div>` ; un attribut ou un titre de lien sur plusieurs lignes."
    ),
    # sous Windows, la casse touche aussi les lieux de `plan.py` et la cible de « Plan maître : »
    # (revue finale du lot 17) ; « Un autre », dans une liste qui n'est pas close, et ce que le
    # contrôle du gabarit resté vide lit, et où (relecture de ses corrections)
    "Un autre tient à Windows, où l'existence d'un chemin se lit sans égard à la casse.",
    (
        "Sous Windows, le contrôle du gabarit resté vide trouve le fichier `docs/cadrage.md` "
        "derrière un lien `docs/Cadrage.md` du README, et peut avertir si ce fichier n'a que son "
        "gabarit, alors que GitHub casse ce lien ; sous Linux, il ne trouve pas ce fichier, et ne "
        "dit rien."
    ),
    (
        "Dans `plan.py`, lancé sous Windows, un lieu de « Mécanismes annoncés » ou la cible d'une "
        "ligne « Plan maître : » écrits dans une autre casse que le fichier passent, alors que la "
        "CI, sous Linux, les refuse (« fichier absent », « plan maître absent ») : la vérification "
        "locale passe là où la CI refuse."
    ),
    REMEDE_DES_ECARTS,
)
# Les écarts de la clôture d'un plan au rendu de GitHub, dans le texte géré et la docstring : quatre
# formes qui la laissent passer, et une liste qui n'est pas close (revue finale du lot 17).
ECARTS_DE_LA_CLOTURE = (
    (
        "La clôture d'un plan en a quatre de plus, qui ne touchent que `plan.py` et laissent "
        "passer une clôture que GitHub rend autrement"
    ),
    (
        "un titre souligné (une ligne de `===` ou de `---` sous une ligne) après l'unité de "
        "clôture ne la borne pas, et un geste nommé après lui compte"
    ),
    "une définition `[//]: # (…)`, que GitHub n'affiche pas, compte",
    (
        "un `-->` suivi de `###` en tête de ligne, qui ferme un commentaire ouvert dans un "
        "paragraphe, fait un titre d'unité, alors que GitHub rend la ligne en paragraphe"
    ),
    (
        "un `<!--` ouvert dans un paragraphe et fermé plus bas cache à `plan.py` un titre de "
        "clôture que GitHub montre, et `plan.py` vérifie l'unité de clôture suivante"
    ),
    (
        "Ces deux derniers, des commentaires ouverts dans un paragraphe, laissent passer la "
        "clôture, alors qu'un tel commentaire fait refuser à tort un lien."
    ),
    (
        "cache les liens jusqu'à sa fermeture, plus loin (pour la clôture d'un plan, il laisse "
        "passer : voir plus bas)"
    ),
    (
        "La liste des écarts connus n'est pas close : d'autres formes rares peuvent encore séparer "
        "ce que lisent les contrôles de ce que rend GitHub."
    ),
)


def test_documentation_md(tmp_path, env_isole):
    """Le texte géré de la documentation (spec du lot 14, § 4) : sans Jinja ni renvoi au plan, ses
    sections, la règle du semé, les sorties des contrôles telles que `documentation.py` les
    écrit, et la ligne des décisions dans un bloc de code : hors de lui, elle serait un lien mort
    depuis `docs/modele/`."""
    import documentation

    texte = lire(DOCUMENTATION)
    assert "{{" not in texte
    assert "{%" not in texte
    assert not RENVOI_AU_PLAN.search(texte)
    assert texte.splitlines()[0] == "# Documenter un projet né du modèle"
    hors_du_code = CLOTURE.sub("", texte)
    assert [ligne for ligne in hors_du_code.splitlines() if ligne.startswith("## ")] == (
        TITRES_DOCUMENTATION
    )
    plat = " ".join(texte.split())
    for fragment in (
        "semé se vide ou se réécrit, il ne se supprime pas",
        "fichier de la racine se cite par un lien",
        "`python -B scripts/modele/documentation.py --avertissements`",
        "`--gabarits-vides` en reste le synonyme",
        "La documentation de la racine (licence, carte)",
        # un lancement local, et ce qu'il dit de la CI : trois écarts, la licence comme en CI
        "`python -B scripts/modele/documentation.py`, lancé depuis la racine",
        "La PR qui pose ou change la nature d'un dépôt privé y est donc jugée sous l'ancienne",
        "Un `LICENSE` qu'un `copier update` vient de créer n'est pas suivi : il s'indexe",
        # les sorties, telles que le script les écrit
        "<chemin> : garde le marqueur *AAAA-MM-JJ* du gabarit",
        "<chemin> : corps vide (titres et consignes seulement)",
        "<chemin>/ : dossier sans autre fichier que README.md",
        "le README ne lie aucun document du dépôt",
        "pas de README.md",
        "licence : non exigée (nature donnees)",
        "licence : LICENSE absent ou vide, exigé en nature code",
        "carte : CLAUDE.md n'est pas lié par README.md",
        f"carte : <nom> {documentation.NON_LIE}",
        "`refus`, en dernière ligne",
        "la première ligne, quand un fichier n'est pas lié",
        "refusent quelle que soit la première ligne",
        "documentation : non lue (erreur)",
        "le titre `documentation :` puis une ligne `- <constat>` chacun",
        (
            "imprime chaque constat sur sa ligne, après `documentation : `, et rend toujours 0, "
            "hors d'une erreur d'usage (64)"
        ),
        # ce que les avertissements ont de commun
        "le hook les lit sans sous-processus ni réseau",
        "seul son délai de 30 s les borne",
        "aucun ne refuse ; la CI n'en lance aucun, et mesure la mémoire à sa propre étape",
        "chacun tourne sous sa garde, et son erreur donne son constat",
        "Un constat donne la ligne `documentation : <constat>`",
        "20 au plus",
        "`README.md` et `CLAUDE.md` se lisent sous ce nom exact, à la racine",
        "Quand le script ne s'importe pas, la ligne est `documentation : non lue (erreur)`",
        # comment répondre aux avertissements neufs
        (
            "Y répondre en déplaçant le passé vers le journal des versions, ou vers les notes "
            "de la "
            "publication"
        ),
        "Y répondre en retirant la copie, ou en renvoyant à la source qui la tient",
        "Y répondre en retirant la référence : la feuille de route est dans les issues",
        # comment répondre à chaque sortie
        "À `carte : README.md absent` ou `carte : CLAUDE.md absent`, rendre le fichier",
        "À `pas de README.md`, de même",
        # ce qui n'est pas local
        "porte un deux-points sous Windows, qui y nomme un lecteur (`Z:`, en tête comme plus loin",
        # les écarts connus au rendu de GitHub, repris de la docstring du script
        "dans un bloc de code indenté",
        "trouve le fichier `docs/cadrage.md` derrière un lien `docs/Cadrage.md` du README",
        "un avertissement de trop, jamais un refus",
        *DOCUMENTATION_ET_DOCSTRING,
        # seul un dépôt de la cible `donnees` n'a pas de registre à lui (revue finale du lot 17)
        (
            "Dans un dépôt de la cible `donnees`, `AGENTS.md` dit ce que le dépôt porte, et ses "
            "leçons vont au registre du dépôt de code."
        ),
        (
            "Un dépôt de la cible `donnees` n'a ni registre, ni pistes, ni ADR à lui ; un lot "
            "qu'il conduit suit la méthode, et ses leçons vont au registre du dépôt de code."
        ),
        # lot 20 : le README ne dit plus les versions, ni un brief « figé »
        "Le registre de la machine",
        "`docs/fonctionnement.md`",
        "les publications la disent toujours juste",
        "par une recherche dans le texte qui ne voit pas tout",
        "une issue ou une PR citée",
        "l'histoire dans les publications",
        (
            "Le brief et le cadrage ne sont pas dans le README : ils disent le départ du projet, "
            "et n'aiguillent pas un visiteur"
        ),
        "Il ne signale pas un nombre recopié.",
        (
            "Y répondre en déplaçant le passé vers le journal des versions, ou vers les notes de "
            "la publication, qu'écrit Edouard, et en réécrivant l'« État » au présent "
            "(voir « L'« État » et le journal »)."
        ),
        (
            "| journal des versions (`CHANGELOG.md`) | référence | une session, Edouard | la "
            "session | à chaque étiquette ou clôture |"
        ),
    ):
        assert fragment in plat, fragment
    # Le README naît sans le lien des publications : l'esquisse ne le porte pas, et un bloc plus
    # loin porte la ligne de la première étiquette.
    blocs = [bloc.group(0) for bloc in CLOTURE.finditer(texte)]
    assert "/releases" not in blocs[0]
    assert "L'état du projet est dans [AGENTS.md](AGENTS.md#état)." in blocs[0]
    premiere_etiquette = (
        "L'état du projet est dans [AGENTS.md](AGENTS.md#état), les versions dans "
        "[les publications](https://github.com/<compte>/<nom>/releases)."
    )
    assert any(premiere_etiquette in bloc for bloc in blocs[1:])
    assert "à sa première étiquette, le projet complète la ligne de l'état" in plat.lower()
    for ancien in (
        "trois contrôles avertissent",
        "Les trois contrôles",
        "donne les mêmes lignes que la CI",
        "comme `CLAUDE.local.md`, n'est pas compté",
        "Quatre laissent passer",
        "Un autre laisse passer à tort ce que GitHub cache",
        "Deux autres laissent passer",
        "Un dernier ne touche que le gabarit resté vide",
        "Un dépôt de données n'a ni registre",
        "ni plans, ni ADR à lui",
        "figés depuis la phase 0",
        "le lien vers les publications la dit toujours juste",
        "les versions dans les publications",
        "ne se supprime ni ne se réécrit",
        "Dans un dépôt de données, `CLAUDE.md` dit",
        # « Un dernier » dans une liste qui n'est pas close, un lien lu « dans le gabarit », et le
        # remède des seuls liens (relecture des corrections de la revue finale du lot 17)
        "Un dernier tient à Windows",
        "y est lu, et peut avertir",
        "écrire le lien sous une forme ordinaire, hors de ces blocs.",
    ):
        assert ancien not in plat, ancien
    # Les lignes de la licence et de la carte, telles que le script les écrit sur une racine, sont
    # chacune dans la liste de leur contrôle.
    section = texte.split("### La licence", 1)[1].split(
        "### Les avertissements au démarrage d'une session", 1
    )[0]
    listes = " ".join(ligne for ligne in section.splitlines() if ligne.startswith("- `"))
    racine = tmp_path / "racine"
    racine.mkdir()
    # Une racine vide : la licence absente, la tête à 0 fichier, README.md et CLAUDE.md absents.
    sorties = [*documentation.licence(racine, "code")[0], *documentation.carte(racine)[0]]
    (racine / "LICENSE").write_text("MIT\n", encoding="utf-8")
    (racine / "README.md").write_text("[c](CLAUDE.md)\n", encoding="utf-8")
    (racine / "CLAUDE.md").write_text("# C\n", encoding="utf-8")
    # README.md et CLAUDE.md seuls : la tête au singulier, sans nombre à remplacer.
    sorties.append(documentation.carte(racine)[0][0])
    (racine / "NOTICE.md").write_text("# N\n", encoding="utf-8")
    # Un `.md` non lié : la tête d'un refus, ses deux nombres en place.
    sorties.append(
        documentation.carte(racine)[0][0].replace(" 2 ", " <n> ", 1).replace(" 1 ", " <k> ", 1)
    )
    (racine / "README.md").write_text("[c](CLAUDE.md) [n](NOTICE.md)\n", encoding="utf-8")
    # Une racine en ordre : la licence présente, et la tête de la carte, son nombre en place.
    sorties += documentation.licence(racine, "code")[0]
    sorties.append(documentation.carte(racine)[0][0].replace(" 2 ", " <n> ", 1))
    # À la racine d'un dépôt git, un LICENSE que git ne suit pas.
    depot = tmp_path / "depot"
    depot.mkdir()
    git(depot, env_isole(), "init", "-q", "-b", "main")
    (depot / "LICENSE").write_text("MIT\n", encoding="utf-8")
    sorties += documentation.licence(depot, "code")[0]
    assert len(sorties) == 9, sorties
    assert len(set(sorties)) == 9, sorties
    for ligne in sorties:
        assert f"`{ligne}`" in listes, ligne
    decisions = "| [Les décisions](docs/decisions/) |"
    assert any(decisions in bloc.group(0) for bloc in CLOTURE.finditer(texte))
    assert decisions not in hors_du_code
    # Le gabarit se montre par ses places, jamais par sa syntaxe.
    assert any("# <nom>" in bloc.group(0) for bloc in CLOTURE.finditer(texte))
    # Aucun lien hors du code : depuis `docs/modele/`, un chemin de la racine mènerait nulle part.
    assert documentation.liens(texte) == []
    # Lié par un README, le texte ne se signale pas lui-même : il ne cite le marqueur qu'en code.
    assert documentation.MARQUEUR in texte
    (tmp_path / "docs/modele").mkdir(parents=True)
    (tmp_path / "docs/modele/documentation.md").write_text(texte, encoding="utf-8")
    (tmp_path / "README.md").write_text("[d](docs/modele/documentation.md)\n", encoding="utf-8")
    assert documentation.avertissements(tmp_path) == []


def _section_de_documentation(titre):
    """Le texte d'une section de niveau 2 de `documentation.md`, hors des blocs de code, aux
    blancs réduits."""
    hors_du_code = CLOTURE.sub("", lire(DOCUMENTATION))
    section = hors_du_code.split(f"\n## {titre}\n", 1)[1].split("\n## ", 1)[0]
    return " ".join(section.split())


def test_documentation_md_l_etat_et_le_journal():
    """L'« État » dit le présent et tient en 40 lignes ; le passé va aux publications ou au journal
    des versions, `CHANGELOG.md`, dont la forme est dite ; « Un fait une fois » y renvoie."""
    plat = _section_de_documentation("L'« État » et le journal")
    for fragment in (
        "40 lignes non vides au plus",
        "le passé va aux publications",
        "`CHANGELOG.md` à la racine, lié depuis « Ce qui fait foi »",
        "`## Lot 3 — AAAA-MM-JJ`",
        "la plus récente d'abord",
        "tel quel",
    ):
        assert fragment in plat, fragment
    fait = _section_de_documentation("Un fait une fois")
    for ligne in (
        "| l'histoire et les versions | les publications de GitHub, ou le journal des versions |",
        "| où en est le projet | `AGENTS.md`, « État », au présent |",
    ):
        assert ligne in fait, ligne
    assert "| les versions |" not in fait


def test_documentation_md_les_adr():
    """La règle commune des ADR : ni suppression, ni réécriture muette ; l'amendement en place ou
    par un nouvel ADR, le remplacement ; la section « Confirmation » entre « Conséquences » et
    « Révision » ; « Retirer un texte » y renvoie."""
    plat = _section_de_documentation("Les ADR")
    for fragment in (
        "Un ADR ne se supprime pas.",
        "`- **Amendé** le AAAA-MM-JJ : <ce qui change>`",
        "amendé par ADR-NNNN le AAAA-MM-JJ",
        "remplacé par ADR-NNNN",
        "ou « Aucun », avec sa raison",
        "Un ADR écrit avant la `v0.15.0` n'a pas à recevoir sa section",
        "`NNNN-titre.md`",
    ):
        assert fragment in plat, fragment
    positions = [
        plat.index(f"**{section}**")
        for section in (
            "Contexte",
            "Options",
            "Décision",
            "Conséquences",
            "Confirmation",
            "Révision",
        )
    ]
    assert positions == sorted(positions), positions
    # La règle entière, d'un seul tenant : un fragment seul laisserait passer la perte de sa
    # dernière phrase.
    regle = (
        "**Un ADR ne se supprime pas.** Il s'amende en place : une ligne "
        "`- **Amendé** le AAAA-MM-JJ : <ce qui change>` dans son en-tête, et son corps dit ce qui "
        "est en vigueur. Ou un nouvel ADR l'amende, et le dit en tête de son contexte : l'ancien "
        "garde son texte, et son en-tête le nomme (« amendé par ADR-NNNN le AAAA-MM-JJ »). Quand "
        "la décision change de direction, un nouvel ADR la remplace : l'ancien ne change que de "
        "statut, « remplacé par ADR-NNNN »."
    )
    assert regle in plat
    retirer = _section_de_documentation("Retirer un texte")
    assert "la règle de « Les ADR »" in retirer
    assert "ne se supprime ni ne se réécrit" not in retirer


def test_methode_point_5_au_present():
    """Le point 5 du cycle fait reporter dans `CLAUDE.md` ce qui doit survivre, au présent."""
    plat = " ".join(lire(METHODE).split())
    assert "reporte dans `AGENTS.md`, au présent, ou dans un ADR ce qui doit survivre" in plat


def test_documentation_md_avant_de_reecrire_un_readme():
    """Trois gestes avant de réécrire un README, relevés par les projets à leur passage à la
    `v0.9.0` : une ancre de l'ancien README citée ailleurs, un brief figé compris ; un fait que seul
    le README portait ; la section « Licence », dont le lien attend le `LICENSE` de la mise à jour.
    Sous le titre « Réécrire un README », que la piste des pièges d'une scission cite par son nom,
    dans la section « Le README », avant le titre suivant, hors des blocs de code."""
    hors_du_code = CLOTURE.sub("", lire(DOCUMENTATION))
    section = hors_du_code.split("\n## Le README\n", 1)[1].split("\n## ", 1)[0]
    titre = "\n### Réécrire un README\n"
    assert titre in section, titre.strip()
    sous_titre = section.split(titre, 1)[1]
    sous_titre = re.split(r"^#{1,6}[ \t]", sous_titre, maxsplit=1, flags=re.MULTILINE)[0]
    plat = " ".join(sous_titre.split())
    for phrase in (
        (
            "Avant de réécrire un README, chercher dans tout le dépôt `README.md#` et tout renvoi "
            "au README, ceux d'un texte figé compris."
        ),
        "Ce que seul le README porte se déplace ailleurs avant d'en être retiré.",
        (
            "Un projet de code né avant la `v0.9.0` met la section « Licence » dans la PR de mise "
            "à jour, qui apporte `LICENSE`."
        ),
    ):
        assert phrase in plat, phrase


def test_documentation_md_dit_les_avertissements(tmp_path, monkeypatch):
    """Chaque constat des trois avertissements neufs, tel que `documentation.py` l'écrit sur une
    racine qui donne chaque sorte, ses nombres remplacés, est dans la section « Les avertissements
    au démarrage d'une session », comme les quatre constats « non lu(e) (erreur) » et les titres de
    niveau 4. Le texte suit le code."""
    import documentation

    hors_du_code = CLOTURE.sub("", lire(DOCUMENTATION))
    section = hors_du_code.split("\n### Les avertissements au démarrage d'une session\n", 1)[1]
    section = section.split("\n### ", 1)[0]
    plat = " ".join(section.split())
    assert [ligne for ligne in section.splitlines() if ligne.startswith("#### ")] == [
        "#### Le gabarit resté vide",
        "#### L'« État » trop long",
        "#### La copie dans le README",
        "#### L'issue ou la PR citée",
        "#### La mémoire de CLAUDE.md",
    ]
    racine = tmp_path / "racine"
    racine.mkdir()
    etat = "".join(f"ligne {i}\n" for i in range(41))
    (racine / "CLAUDE.md").write_text("# C\n\n## État\n\n" + etat, encoding="utf-8")
    (racine / "README.md").write_text(
        "# R\n"
        + "".join(f"v{i}.2.3\n" for i in range(3))
        + "".join(f"à {i}h15\n" for i in range(2))
        + "├ a\n├ b\n├ c\n"
        + "actuellement\nbientôt\nprochainement\n"
        + "voir #12\nvoir #13\nvoir #14\n",
        encoding="utf-8",
    )
    constats = [
        *documentation.etat_trop_long(racine),
        *documentation.copies_du_readme(racine),
        *documentation.issues_citees(racine),
    ]
    assert len(constats) == 6, constats
    assert len(set(constats)) == 6, constats
    for constat in constats:
        nombres = re.sub(r"l\. \d+", "l. <n>", constat)
        nombres = re.sub(r"de \d+ lignes", "de <n> lignes", nombres)
        nombres = re.sub(r" \(et \d+ autres? lignes?\)", "", nombres)
        assert f"`{nombres}`" in plat, nombres
    # Le suffixe, que ces constats portent tous : `(et 1 autre ligne)` et `(et <k> autres lignes)`.
    # Les deux formes du suffixe viennent du code : une sorte sur 2 lignes, les autres sur 3.
    suffixes = set()
    for constat in constats[1:]:
        suffixes.add(re.search(r" \(et \d+ autres? lignes?\)$", constat).group(0).strip())
    assert len(suffixes) == 2, suffixes
    for suffixe in suffixes:
        montre = re.sub(r"(?<=et )[2-9]", "<k>", suffixe)
        assert "`" + montre + "`" in plat, suffixe
    # Les trois constats de la mémoire, tels que le code les écrit, leurs nombres, chemins et
    # textes remplacés : chacun est dans la section.
    memoire = tmp_path / "memoire"
    memoire.mkdir()
    entete = "@absent.md @~/dehors.md\n"
    (memoire / "CLAUDE.md").write_bytes((entete + "x" * 22_000).encode("utf-8"))
    ecrits = [c for c in documentation.avertissements(memoire) if c.startswith("mémoire")]
    assert len(ecrits) == 3, ecrits
    total = 22_000 + len(entete)
    budget = f"mémoire : {total} octets, au-delà du budget de 22000 : CLAUDE.md {total}"
    assert ecrits[0] == budget, ecrits[0]
    modeles = [
        "mémoire : <total> octets, au-delà du budget de 22000 : <chemin> <taille>, …",
        ecrits[1].replace("absent.md", "<chemin>").replace("CLAUDE.md)", "<fichier>)"),
        ecrits[2].replace("~/dehors.md", "<texte>").replace("CLAUDE.md)", "<fichier>)"),
    ]
    assert modeles == [
        "mémoire : <total> octets, au-delà du budget de 22000 : <chemin> <taille>, …",
        "mémoire : import absent : <chemin> (depuis <fichier>)",
        "mémoire : import hors du dépôt : <texte> (depuis <fichier>)",
    ], modeles
    for modele in modeles:
        assert f"`{modele}`" in plat, modele
    # Les quatre constats de garde viennent du code : chaque contrôle lève.
    def leve(*_):
        raise RuntimeError("essai")

    for nom in ("gabarits_vides", "etat_trop_long", "copies_du_readme", "issues_citees", "memoire"):
        monkeypatch.setattr(documentation, nom, leve)
    gardes = documentation.avertissements(racine)
    assert len(gardes) == 5, gardes
    for constat in gardes:
        assert f"`{constat}`" in plat, constat


def test_docstring_suit_documentation_md():
    """La docstring de `documentation.py` dit ce que dit le texte géré, dans les mêmes mots, sans
    l'ancien décompte des écarts ni la promesse d'un lancement local identique à la CI."""
    import documentation

    docstring = " ".join(documentation.__doc__.split())
    for fragment in DOCUMENTATION_ET_DOCSTRING:
        assert fragment in docstring, fragment
    for ancien in (
        "Quatre laissent passer",
        "comme en CI : un fichier qu'il ignore",
        "Un autre laisse passer à tort ce que GitHub cache",
        "Deux autres laissent passer",
        "Un dernier ne touche que le gabarit resté vide",
        # relecture des corrections de la revue finale du lot 17
        "Un dernier tient à Windows",
        "y est lu, et peut avertir",
    ):
        assert ancien not in docstring, ancien


def test_renvoi_au_plan_sait_mordre():
    """Le garde des renvois au plan voit les décisions du plan jusqu'à P19, et une tâche ou un
    constat en tête de phrase : un motif cassé laisserait passer les textes à vide."""
    for renvoi in (
        "P1", "P8", "P9", "P13", "P19", "tâche 3", "Tâche 3", "constat 2", "Constat 2",
        "Ruling 4", "ruling 4", "décision 2 du lot", "Review Focus",
    ):
        assert RENVOI_AU_PLAN.search(f"x {renvoi} y"), renvoi
    for sain in ("PR 12", "P20", "PR", "les tâches", "un constat", "M-0006", "LE-41", "P1a"):
        assert not RENVOI_AU_PLAN.search(f"x {sain} y"), sain


def test_methode_dit_qu_un_seme_absent_revient():
    """`copier update` sème à neuf un semé absent, retiré ou nouveau dans le modèle comme
    `LICENSE` : la méthode ne dit plus qu'il ne touche jamais un semé, et dit quoi faire du fichier
    non suivi qu'il laisse."""
    section = lire(METHODE).split("## Les fichiers gérés par le modèle", 1)[1].split("\n## ", 1)[0]
    plat = " ".join(section.split())
    assert (
        "Les fichiers **semés** sont créés une fois, puis appartiennent au projet : "
        "`copier update` ne touche plus un semé présent, mais sème à neuf un semé absent, qu'il "
        "ait été retiré ou qu'il soit nouveau dans le modèle, comme `LICENSE`. Un fichier non "
        "suivi (`??`) après la mise à jour s'indexe, ou se retire."
    ) in plat
    assert "`copier update` ne les touche plus" not in plat


def test_methode_nomme_documentation_md():
    section = lire(METHODE).split("## Le cycle d'un lot", 1)[1].split("\n## ", 1)[0]
    (point,) = [b for b in blocs(section) if b[0].startswith("5. ")]
    assert "`docs/modele/documentation.md`" in " ".join(point)
    assert "relit le README" in " ".join(" ".join(point).split())


def test_methode_dit_les_plans():
    """Le contrôle des plans (LE-53, LE-55, LE-56) : les quatre sections d'un plan et la forme de
    leurs lignes, la revue du plan, les revues comme tâches du plan, le cas limite d'un outil, le
    mutant, et ce que la CI vérifie d'un plan ajouté ou modifié, à la PR et au push. Le tableau des
    garde-fous nomme le script ; le point 2 du cycle renvoie aux quatre sections et à la revue du
    plan. « Effets cherchés » et `--neuf` sont dits avec leur limite, la revue du plan relit la
    section, et la CI passe `--neuf` à un plan ajouté, renommé compris."""
    texte = _aplati(lire(METHODE))
    for fragment in (
        # la règle de la place est séparée du contrôle, qui ne la vérifie pas (revue finale du
        # lot 15)
        (
            "un plan porte quatre sections de niveau 2, que `scripts/modele/plan.py` vérifie. On "
            "les écrit avant ses tâches ; le script n'en vérifie pas la place."
        ),
        # les puces que `plan.py` admet, et le refus d'une section en double
        "n'admet que des puces `-` ou `*`",
        "deux sections du même titre refusent, et aucune des deux n'est lue",
        # une sous-liste, ou une ligne ouverte par un commentaire, ne continue pas la puce : elle
        # refuse, comme dans la section des écarts (revue finale du lot 15)
        (
            "Une ligne indentée qui commence par une puce ou un numéro (`-`, `*`, `+`, `1.`) est "
            "une sous-liste, et refuse : elle ne continue pas la puce d'avant. Une ligne qui "
            "commence par un commentaire, après au plus trois espaces, et porte un texte après lui "
            "refuse aussi : GitHub la rend en bloc HTML, jamais en puce."
        ),
        # la tête qui part, relue dans la PR de clôture, n'est pas un temps de « Revues »
        (
            "La relecture de la tête qui part, dans la PR de clôture, ne s'écrit pas dans "
            "« Revues » : c'est la ligne `Tête relue` de cette PR qui la porte"
        ),
        # l'étape ne passe pas `--depot` : un lieu d'un autre dépôt n'y est pas ouvert
        "chaque fichier du dépôt qu'il cite ouvert",
        "un lieu préfixé par un autre dépôt y reste « non vérifié », sans refus",
        # ce lieu se vérifie hors de la CI, par `--depot`, que la session passe elle-même
        "une session vérifie ce lieu en lançant `plan.py` avec `--depot <dépôt>=<clone>`",
        "`## Mécanismes annoncés`",
        "`## Outils et cas limites`",
        "`## Effets cherchés`",
        "`## Revues`",
        "`` - `<chemin>:<ligne>` — `<extrait>` — <comportement annoncé> ``",
        "`<chemin>:<ligne>-<fin>`",
        "`<dépôt>:<chemin>:<ligne>`",
        "`--depot <dépôt>=<clone>`",
        "`- <outil> — <cas limite que l'outil traite autrement> — <test qui l'exerce>`",
        "`- <décision> — <où elle arrive> — <comment c'est vérifié>`",
        # les trois sortes de lieux, en exemples, sans qu'aucune soit imposée (lot 17)
        (
            "un projet né du modèle (sa règle de protection, ses plans, ses textes, les règles de "
            "son `AGENTS.md`) ; un autre chemin d'exécution (un retour arrière, un geste à la "
            "main, un envoi direct) ; un autre environnement (un autre shell : PowerShell, Git "
            "Bash lancé par `!`, le `dash` du runner ; la CI ou le poste ; Windows ou Linux)"
        ),
        "« Aucun. » ne s'écrit que si le plan ne change rien qu'un autre lieu reçoive",
        # l'option `--neuf`, distincte de `--sans-lieux`, et la limite de la section retirée
        (
            "distincte de `--sans-lieux`, qui ne dit que de ne pas ouvrir les fichiers cités"
        ),
        "sans `--neuf`, retirer la section entière d'un plan qui la portait n'est pas vu",
        "« Aucun. » admis dans les trois premières",
        "et les quatre sections dites plus bas",
        "Avec `--neuf`, la section absente refuse",
        "Sans lui, son absence ne refuse pas ; présente, elle se vérifie dans tous les modes",
        "Un plan ajouté se vérifie en entier, par `--neuf`, chaque fichier du dépôt qu'il cite",
        "un plan modifié se vérifie sans ouvrir les fichiers cités (`--sans-lieux`), sans `--neuf`",
        # un plan modifié qui porte « Effets cherchés » est tenu à sa clôture (revue finale du
        # lot 17)
        (
            "ses sections, la forme de chaque ligne et ses revues, et, s'il porte « Effets "
            "cherchés », sa clôture, ou la ligne qui l'en dispense (voir « La clôture d'un plan »)."
        ),
        "Il reçoit `--neuf` comme à la PR",
        (
            "elle relit dans le code chaque ligne de « Mécanismes annoncés », et chaque ligne "
            "d'« Effets cherchés » là où l'effet arrive, et juge un « Aucun. » contre ce que le "
            "plan décrit"
        ),
        "Un plan renommé compte pour un ajout (`git diff --no-renames`) : il reçoit `--neuf`",
        (
            "La session lance aussi `python scripts/modele/plan.py --neuf <plan>` avant de "
            "soumettre son plan à Edouard, et après chaque correction, tant qu'il n'est pas "
            "accepté ; ensuite, sans `--neuf`"
        ),
        "`- <revue> : Tâche N`",
        "`- <revue> : Tâche N`, ou `Tranche N` dans un plan maître",
        "`Tâche N` ou `Task N`",
        "`### Tranche N`",
        "le plan maître",
        "un plan qui mêle des tâches et des tranches refuse",
        (
            "la revue finale du lot et la relecture de ses corrections, dans une tranche à "
            "elles, avant celle de la clôture"
        ),
        (
            "la clôture d'une tranche, dans son plan, ne supprime pas ce plan et ne ferme pas "
            "l'issue"
        ),
        "le mot « tranche » suivi d'un nombre cite une tranche dans un plan maître",
        (
            "même quand c'est le verbe (« qui tranche 2 questions ») ; « trancher 2 », "
            "« Tranches » et « Tâches » ne citent rien"
        ),
        "(dans un lot en tranches, le plan maître et les plans de tranche)",
        (
            "la PR de clôture du lot supprime le plan maître et les plans de tranche, porte "
            "« Closes #N »"
        ),
        "« Tranches » et « Tâches » ne citent rien",
        "`### Tranche 2.1` est la tranche 2",
        "qui cite au moins une unité du plan",
        (
            "La clôture est la première unité dont le titre dit « clôture » ou « closure » : "
            "chaque unité citée la précède"
        ),
        "comme la PR de clôture, qui supprime les plans du lot",
        "Plans ajoutés : N, modifiés : M, supprimés : S.",
        "la revue du plan",
        (
            "chaque temps d'une revue est une tâche du plan, ou une tranche d'un plan maître, "
            "avant la clôture"
        ),
        (
            "sa relecture est une tâche du plan, ou une tranche d'un plan maître, et la PR de "
            "clôture relit ensuite la tête qui part"
        ),
        "une correction cherche aussi la même croyance dans le reste du plan et dans la spec",
        "une revue se juge sur la tête qui part",
        "le cas limite que cet outil traite autrement",
        "hors du plan",
        "est éprouvé par un mutant",
        "un plan modifié se vérifie sans ouvrir les fichiers cités",
        # au push sur la branche principale, un plan ajouté ne rouvre pas ses lieux, vérifiés à la
        # PR (revue finale du lot 15)
        (
            "Le socle tourne aussi au push sur la branche principale, sur les plans que ce push "
            "ajoute ou modifie : un plan ajouté s'y vérifie aussi sans ouvrir les fichiers cités, "
            "puisque ses lieux l'ont été à la PR, et qu'une autre PR, fusionnée entre-temps, a pu "
            "décaler une ligne citée."
        ),
    ):
        assert fragment in texte, fragment
    assert "chaque fichier cité ouvert" not in texte
    assert "seule la revue du plan le relit" not in texte
    assert "avant ses tâches, trois sections de niveau 2, que" not in texte
    assert not RENVOI_AU_PLAN.search(texte)
    section = lire(METHODE).split("## Les garde-fous", 1)[1].split("\n## ", 1)[0]
    (ligne,) = [ligne for ligne in section.splitlines() if "`scripts/modele/plan.py`" in ligne]
    assert ligne.startswith("| ") and ligne.endswith(" |"), ligne
    assert "un lieu d'un autre dépôt restant « non vérifié », sans refus" in ligne, ligne
    au_push = (
        "Au push sur la branche principale, un plan ajouté se vérifie aussi sans ouvrir les "
        "fichiers cités, ses lieux vérifiés à la PR, lui aussi par `--neuf`."
    )
    assert au_push in ligne, ligne
    assert "vérifie les quatre sections" in ligne, ligne
    assert "un plan ajouté, renommé compris, en entier, par `--neuf`, chaque fichier" in ligne, ligne
    cycle = lire(METHODE).split("## Le cycle d'un lot", 1)[1].split("\n## ", 1)[0]
    (point,) = [b for b in blocs(cycle) if b[0].startswith("2. ")]
    point = _aplati(" ".join(point))
    assert "quatre sections" in point, point
    assert "trois sections" not in point, point
    assert "la revue du plan" in point, point


def test_methode_dit_la_cloture_d_un_plan():
    """La clôture d'un plan (lot 17) : le point 5 du cycle porte les leçons au registre, celui du
    dépôt de code pour un dépôt de la cible `donnees` ; un lot en tranches dit la ligne `Plan maître :` et les
    gestes de la clôture du lot ; « La clôture d'un plan » dit l'unité, son texte, ses gestes et
    leurs expressions, `--cloture`, le refus, ce que la porte ne voit pas, le plan de tranche et le
    plan hors lot ; le tableau des garde-fous dit la clôture."""
    texte = _aplati(lire(METHODE))
    for fragment in (
        # le point 5 du cycle
        (
            "relit le README d'après `docs/modele/documentation.md`, et porte au registre du dépôt "
            "les leçons du lot encore sans ligne ; un dépôt de la cible `donnees`, qui n'a pas de "
            "registre à lui, les porte au registre de son dépôt de code (voir « Le registre »)."
        ),
        "L'unité de clôture du plan nomme ces gestes (voir « La clôture d'un plan »).",
        # un lot en tranches
        (
            "- Le plan d'une tranche porte, avant sa première unité, la ligne `` Plan maître : "
            "`.claude/plans/<fichier>.md` ``, qui nomme le plan maître du lot : il n'est tenu ni à "
            "une unité de clôture ni à ses gestes (voir « La clôture d'un plan »)."
        ),
        (
            "Comme toute PR de clôture, elle porte aussi au registre les leçons du lot, relit le "
            "README et reporte dans `AGENTS.md` ou dans un ADR ce qui doit survivre : la tranche "
            "de clôture du plan maître nomme ces gestes."
        ),
        # la clôture d'un plan
        (
            "**La clôture d'un plan.** Un plan neuf, vérifié par `--neuf`, ou qui porte « Effets "
            "cherchés », même vérifié sans `--neuf`, a une unité de clôture : celle que lit "
            "« Revues », la première dont le titre dit « clôture » ou « closure »."
        ),
        (
            "Un titre d'unité qui dit « clôture » avant la vraie clôture en devient l'unité, et se "
            "renomme."
        ),
        (
            "Le texte de l'unité va de son titre à la ligne qui précède le titre suivant de "
            "niveau 1 à 3, ou à la fin du plan ; ces titres se lisent hors des blocs de code "
            "clôturés et des blocs de commentaire, et un `# commentaire` dans un bloc de code ne "
            "coupe pas l'unité."
        ),
        (
            "Il se prend sur les lignes d'origine : les commentaires s'en retirent comme GitHub "
            "les cache, les blocs de code restent, puisqu'une commande nomme aussi un geste, et un "
            "`<!--` dans un bloc de code ne retire rien ; un `<!--` jamais fermé dans l'unité "
            "refuse."
        ),
        (
            "Tout le texte, code compris, se lit en NFC, apostrophes droites, espaces insécables "
            "devenues des espaces, sans égard à la casse. Il nomme ces gestes, chacun reconnu à "
            "son expression, dans l'ordre où le refus les nomme :"
        ),
        (
            "- le plan supprimé : un mot qui commence par `supprim` ou `suppress` (supprime, "
            "supprimé, suppression) ;"
        ),
        "- `AGENTS.md` ou un ADR : `AGENTS.md` (anciennement `CLAUDE.md`), point compris, ou le mot `ADR` ;",
        "- le README : le mot `README` ;",
        "- les leçons du lot : le mot `leçon`, `leçons`, `constat` ou `constats` ;",
        "- la fermeture de l'issue : le mot `Closes`, le mot `Fixes`, ou `ferme l'issue` ;",
        "- la tête relue : `Tête relue`.",
        (
            # `\w` compte `_` : l'emphase par soulignés cache le mot (revue finale du lot 17)
            "Un mot se cherche sans lettre, chiffre ni `_` juste avant ni juste après lui : un `_` "
            "collé au mot, comme l'emphase `_README_`, le cache, et `**README**` le laisse lire ; "
            "`supprim` et `suppress` n'ont cette limite qu'avant eux. Entre deux mots d'une suite, "
            "tout blanc compte, retour à la ligne et indentation compris : une clôture coupée à 100 "
            "colonnes coupe aussi « Tête relue ». « retire » ne vaut pas « supprime », ni « se "
            "ferme » « ferme l'issue »."
        ),
        (
            "L'option `--cloture MOT` de `plan.py`, à répéter, ajoute un mot ou une suite de mots, "
            "lus comme le texte et cherchés de même ; une valeur vide est une erreur d'usage (64)."
        ),
        (
            "Le refus nomme l'unité et les gestes qui manquent, dans l'ordre de la liste puis des "
            "options, jamais le texte du plan : « clôture (Tâche N) : gestes non nommés : le "
            "README, les leçons du lot » ; un mot de `--cloture` y paraît entre guillemets."
        ),
        (
            "La porte voit un geste que la clôture ne nomme pas ; elle ne voit pas un geste nommé, "
            "mais fait à moitié."
        ),
        "- **Sans unité de clôture**, un tel plan refuse : « aucune unité de clôture : un titre",
        (
            "Le plan de tranche et le plan hors lot ne sont tenus ni à une unité de clôture ni aux "
            "gestes."
        ),
        (
            "- **Le plan de tranche** porte, avant sa première unité, hors des blocs de code et "
            "des commentaires, jusqu'à trois espaces en tête, la ligne `` Plan maître : "
            "`.claude/plans/<fichier>.md` ``. `Plan maître` s'écrit sans égard à la casse, le gras "
            "admis autour du nom, deux-points compris ou non (`**Plan maître :**`, "
            "`**Plan maître** :`), une espace ou aucune avant les deux-points."
        ),
        (
            "Le chemin est un code en ligne, seul après les deux-points : un texte après lui, même "
            "un point final, donne « ligne « Plan maître : » sans chemin ». Il est sous "
            "`.claude/plans/`, fini par `.md` ; un chemin absolu, `..`, une barre oblique inverse "
            "ou un deux-points refusent avant toute lecture, comme pour un mécanisme."
        ),
        (
            "Lieux ouverts, le fichier existe sous la racine et c'est un plan maître, qui a des "
            "tranches et aucune tâche ; sinon, « plan maître absent : <chemin> », ou « <chemin> "
            "n'est pas un plan maître ». Par `--sans-lieux`, la forme, le double et la ligne dans "
            "un plan maître se vérifient, sans ouvrir de fichier."
        ),
        (
            "- **Le plan hors lot** (un plan court, une hypothèse, un correctif) porte de même une "
            "ligne `Hors lot : <raison>`, la raison non vide."
        ),
        (
            "- Deux lignes de la même sorte refusent, un plan qui porte les deux aussi, et un plan "
            "maître qui en porte une, puisqu'il est tenu à sa clôture."
        ),
    ):
        assert fragment in texte, fragment
    assert "ce qui doit survivre, et relit le README" not in texte
    assert "sans lettre ni chiffre" not in texte
    assert not RENVOI_AU_PLAN.search(texte)
    section = lire(METHODE).split("## Les garde-fous", 1)[1].split("\n## ", 1)[0]
    (ligne,) = [ligne for ligne in section.splitlines() if "`scripts/modele/plan.py`" in ligne]
    assert (
        "vérifie les quatre sections (voir « Les outils »), puis, d'un plan neuf ou qui porte "
        "« Effets cherchés », l'unité de clôture et ses gestes, ou la ligne `Plan maître :` ou "
        "`Hors lot :` qui l'en dispense (voir « La clôture d'un plan ») : un plan ajouté,"
    ) in ligne, ligne


def test_ecarts_connus_nomment_la_cloture():
    """La liste des écarts connus au rendu de GitHub, dans `documentation.md` et dans la docstring
    de `documentation.py`, nomme aussi le texte de l'unité de clôture et les lignes déclarées d'un
    plan, que lisent les mêmes fonctions (lot 17), et plus l'ancienne énumération. Elle nomme les
    quatre formes qui laissent passer une clôture que GitHub rend autrement, range parmi elles le
    commentaire ouvert dans un paragraphe, et se dit non close (revue finale du lot 17)."""
    import documentation

    for nom, texte in (
        ("documentation.md", lire(TEMPLATE / "docs/modele/documentation.md")),
        ("documentation.py", documentation.__doc__),
    ):
        plat = _aplati(texte)
        assert plat.count(
            "ses titres de tâche ou de tranche, le texte de son unité de clôture et ses lignes "
            "« Plan maître : » et « Hors lot : »"
        ) == 2, nom
        assert "les sections d'un plan et ses titres de tâche ou de tranche" not in plat, nom
        for fragment in ECARTS_DE_LA_CLOTURE:
            assert fragment in plat, (nom, fragment)
        # la liste se dit non close à la fin du passage : après le cas de Windows et le remède,
        # jamais avant un « dernier » (relecture des corrections de la revue finale du lot 17)
        non_close = plat.index("La liste des écarts connus n'est pas close")
        assert plat.index("La clôture d'un plan en a quatre de plus") < non_close, nom
        assert plat.index("Un autre tient à Windows") < non_close, nom
        assert plat.index(REMEDE_DES_ECARTS) < non_close, nom
        assert "Un dernier" not in plat, nom


def test_methode_dit_le_budget_du_garde():
    """À court de temps, le garde ne range plus le délai parmi les cas « edouard » : il refuse en
    disant que le mode, ou les contrôles de la PR (le cas de LE-52), n'ont pas été lus, et qu'il
    faut relancer. Le budget se lit dans le garde : changé là, il fait réécrire `methode.md`."""
    texte = _aplati(lire(METHODE))
    budget = f"budget de {garde_claude.BUDGET:g} s épuisé"
    assert (
        f"à court de temps, le garde refuse en disant « {budget} : mode non lu, relancer »"
    ) in texte
    assert (
        f", et « {budget} : contrôles non lus, relancer » quand ce sont les contrôles de la PR "
        "qu'il n'a pas pu lire."
    ) in texte
    assert "délai dépassé, ligne absente" not in texte


def test_m0002_amende_par_le_lot_14():
    """La CI refuse la licence et la carte de la racine ; le `SessionStart` signale le gabarit
    resté vide. L'amendement est daté, sans numéro du plan."""
    brut = lire(M0002)
    texte = " ".join(brut.split())
    assert "- **Amendé** le 2026-11-06, avec le lot 14 :" in texte
    corps = " ".join(brut.split("## Décision", 1)[1].split("## Conséquences", 1)[0].split())
    assert "la licence et la carte de la racine" in corps
    assert "gabarit resté vide" in corps
    # Le hook lance `gh` : seuls les avertissements de la documentation se passent de
    # sous-processus.
    assert "Ce contrôle avertit, sans jamais refuser, et lit la copie sans lancer" in corps
    assert "Il avertit, sans jamais refuser" not in corps
    # La carte, comme le script la tient.
    assert "chaque fichier `.md` de la racine, sauf `README.md`, est lié" in corps
    assert "`README.md` et `CLAUDE.md` doivent exister" in corps
    assert not RENVOI_AU_PLAN.search(texte)
    (amendement,) = [
        b for b in blocs(brut) if b[0].startswith("- **Amendé** le 2026-11-06, avec le lot 14")
    ]
    longues = [ligne for ligne in amendement if len(ligne) > 100]
    assert not longues, longues


def test_m0002_amende_par_le_lot_20():
    """Le hook `SessionStart` signale aussi un « État » trop long, et la copie ou l'issue citée du
    README ; la « Décision » le dit à la suite du gabarit resté vide, sans toucher la phrase de
    l'amendement du lot 14. L'amendement est daté, sans numéro du plan, coupé à 100 colonnes."""
    brut = lire(M0002)
    en_tete = [
        b
        for b in blocs(brut)
        if re.match(
            r"- \*\*Amendé\*\* le \d{4}-\d{2}-\d{2}, avec le lot 20 : le hook `SessionStart`", b[0]
        )
    ]
    assert len(en_tete) == 1, en_tete
    amendement = " ".join(" ".join(en_tete[0]).split())
    assert re.fullmatch(
        r"- \*\*Amendé\*\* le \d{4}-\d{2}-\d{2}, avec le lot 20 : le hook `SessionStart` signale "
        r"aussi un « État » trop long, et la copie ou l'issue citée du README",
        amendement,
    ), amendement
    assert [ligne for ligne in en_tete[0] if len(ligne) > 100] == []
    assert all(ligne.startswith("  ") for ligne in en_tete[0][1:])
    corps = " ".join(brut.split("## Décision", 1)[1].split("## Conséquences", 1)[0].split())
    assert re.search(
        r"lit la copie sans lancer de sous-processus\. Il signale encore un « État » de "
        r"`CLAUDE\.md` de plus de 40 lignes, et, dans le README, une copie qui se périme \(une "
        r"version, une heure, un arbre de fichiers, un lot au futur\) ou une issue citée "
        r"\(amendement du \d{4}-\d{2}-\d{2}\) : des recherches dans le texte, qui avertissent de "
        r"même et ne lisent pas le réseau\.",
        corps,
    )
    # La date de la phrase de la « Décision » est celle de l'en-tête.
    date_en_tete = re.search(r"le (\d{4}-\d{2}-\d{2}), avec le lot 20", amendement).group(1)
    assert f"(amendement du {date_en_tete})" in corps
    assert not RENVOI_AU_PLAN.search(" ".join(brut.split()))


@pytest.mark.skipif(SH is None, reason="aucun sh trouvé")
def test_methode_eprouve_le_texte_en_local(rendre, env_isole, tmp_path):
    """La commande de `methode.md` lance `texte_pr.py` sur un corps, depuis un projet rendu, sans
    `TMPDIR` : elle passe sur un corps conforme, refuse un corps sans la section, refuse sans
    tête relue dans sa variante qui ferme une issue, et sort en 64 quand `gh` ne rend pas
    d'auteur."""
    apres = lire(METHODE).split("**Éprouver le texte avant d'ouvrir la PR.**", 1)[1]
    brut = apres.split("```sh\n", 1)[1].split("```", 1)[0]
    lignes = [ligne.removeprefix("  ") for ligne in brut.split("\n")]
    bloc = "\n".join(lignes)
    assert lignes[0] == "corps='<fichier du corps>'", lignes[0]
    assert 'fermetures="$(mktemp)"' in lignes
    assert '"totalCount":0' in lignes[2]

    dossier_python = Path(sys.executable).parent
    if not any((dossier_python / nom).exists() for nom in ("python", "python.exe")):
        pytest.skip(f"aucun `python` dans {dossier_python}, que la commande lance par son nom")
    projet = rendre()
    env = env_isole()
    git(projet, env, "init", "-q", "-b", "main")
    git(projet, env, "config", "core.autocrlf", "false")
    git(projet, env, "add", "-A")
    git(projet, env, "commit", "-q", "-m", "feat: base")

    def faux_gh(nom, corps):
        """Un script `sh` sans extension, rendu exécutable : sans ce droit, `sh` le passerait sous
        Linux et lancerait le vrai `gh` du runner."""
        dossier = tmp_path / nom
        dossier.mkdir()
        faux = dossier / "gh"
        faux.write_text("#!/bin/sh\n" + corps + "\n", encoding="utf-8", newline="\n")
        faux.chmod(0o755)
        return dossier

    bon = faux_gh("gh-bon", "echo exemple-auteur")
    mauvais = faux_gh("gh-mauvais", "exit 1")

    def lancer(section, dossier_gh=bon, variante=False, relue=None, **autre):
        corps = "## Ce que fait cette PR\n\nx\n"
        if section is not None:
            corps += "\n## Écarts à la spec\n\n" + section + "\n"
        corps += "\n## Vérifications\n"
        if relue is not None:
            corps += "\nTête relue : " + relue + "\n"
        fichier = tmp_path / "corps.md"
        fichier.write_bytes(corps.replace("\n", "\r\n").encode("utf-8"))
        script = bloc.replace("<fichier du corps>", fichier.as_posix())
        if variante:
            script = script.replace('"totalCount":0', '"totalCount":1')
        env_sh = dict(env)
        env_sh.pop("TMPDIR", None)
        env_sh.pop("MSYS_NO_PATHCONV", None)
        env_sh.pop("MSYS2_ARG_CONV_EXCL", None)
        env_sh.update(autre)
        env_sh["PATH"] = os.pathsep.join(
            [str(dossier_gh), str(dossier_python), env["PATH"]]
        )
        r = subprocess.run(
            [SH, "-c", script],
            check=False,
            cwd=projet,
            env=env_sh,
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        return r.returncode, r.stdout + r.stderr

    code, sortie = lancer("Aucun.")
    assert code == 0, sortie
    assert "écarts à la spec : aucun" in sortie, sortie
    code, sortie = lancer(None)
    assert code == 1, sortie
    assert "texte de la PR : refus" in sortie, sortie
    code, sortie = lancer("Aucun.", variante=True)
    assert code == 1, sortie
    assert ABSENTE in sortie, sortie
    tete = git(projet, env, "rev-parse", "HEAD").strip()
    code, sortie = lancer("Aucun.", variante=True, relue=tete)
    assert code == 0, sortie
    assert "tête relue égale à la tête" in sortie, sortie
    code, sortie = lancer("Aucun.", dossier_gh=mauvais)
    assert code == 64, sortie
    if sys.platform == "win32":
        code, sortie = lancer("Aucun.", MSYS_NO_PATHCONV="1")
        assert code == 1, sortie
        assert ILLISIBLES in sortie, sortie


# --- lot 22 : l'essentiel de la méthode, importé à la place de la méthode entière ---

ESSENTIEL = TEMPLATE / "docs/modele/essentiel.md"
CHANGELOG = RACINE / "CHANGELOG.md"


def _plat(texte):
    """Les blancs repliés en une espace, et aucun guillemet « » : une fin de ligne et l'indentation
    valent une espace."""
    return " ".join(texte.replace("«", "").replace("»", "").split())


def _section(texte, titre):
    """Le texte d'une section de niveau 2, jusqu'au titre de niveau 2 suivant ou à la fin."""
    return texte.split(f"\n## {titre}\n", 1)[1].split("\n## ", 1)[0]


def _citations(section):
    """Les textes entre « et », appariés : une paire dans une autre n'est pas une citation de plus
    (« L'« État » et le journal » est une seule citation)."""
    citations, profondeur, debut = [], 0, 0
    for rang, car in enumerate(section):
        if car == "«":
            if profondeur == 0:
                debut = rang + 1
            profondeur += 1
        elif car == "»":
            profondeur -= 1
            assert profondeur >= 0, "un » sans «"
            if profondeur == 0:
                citations.append(_plat(section[debut:rang]))
    assert profondeur == 0, "un « jamais fermé"
    return citations


# Un texte en gras qui ouvre un paragraphe ou une puce.
GRAS_EN_TETE = re.compile(r"^[ \t]*(?:[-*][ \t]+)?\*\*(.+?)\*\*", re.MULTILINE | re.DOTALL)


def _titres_de(texte):
    """Les titres de tous niveaux d'un texte, hors des blocs de code clôturés."""
    return [_plat(m) for m in re.findall(r"^#{1,6} (.+)$", CLOTURE.sub("", texte), re.MULTILINE)]


def test_essentiel_sans_jinja():
    texte = lire(ESSENTIEL)
    for syntaxe in ("{{", "{%", "{#"):
        assert syntaxe not in texte, syntaxe
    assert not RENVOI_AU_PLAN.search(texte)
    assert texte.splitlines()[0] == "# L'essentiel de la méthode"
    assert b"\r" not in ESSENTIEL.read_bytes()


def test_essentiel_tient_en_7000_octets():
    assert len(ESSENTIEL.read_bytes()) <= 7000


def test_essentiel_invariants_identiques():
    """La section « Les invariants communs » de l'essentiel est celle de `methode.md`, au caractère
    près, jusqu'au titre suivant."""
    assert _section(lire(ESSENTIEL), "Les invariants communs") == _section(
        lire(METHODE), "Les invariants communs"
    )


def test_essentiel_sommaire_couvre_la_methode():
    """« Quand lire quoi » nomme chaque section `##` de `methode.md`, et ne cite que ce qui existe :
    un titre `##` de `methode.md`, un texte en gras qui ouvre un paragraphe ou une puce de
    `methode.md`, ou un titre de `documentation.md`."""
    citations = _citations(_section(lire(ESSENTIEL), "Quand lire quoi"))
    methode = lire(METHODE)
    titres = [_plat(ligne[3:]) for ligne in methode.splitlines() if ligne.startswith("## ")]
    assert titres, "aucune section dans methode.md"
    for titre in titres:
        assert titre in citations, f"section sans entrée au sommaire : {titre}"
    gras = {_plat(m).removesuffix(".") for m in GRAS_EN_TETE.findall(methode)}
    connus = set(titres) | gras | set(_titres_de(lire(DOCUMENTATION)))
    for citation in citations:
        assert citation in connus, f"citation sans section : {citation}"


def test_essentiel_regles_sans_porte():
    section = " ".join(_section(lire(ESSENTIEL), "Ce qu'aucune porte ne garde").split())
    for fragment in (
        "core.hooksPath .githooks",
        "git add",
        "en français",
        "mutant",
        "cas limite",
        "relancer `texte-pr`",
        "formateurs",
        "isolation",
        "en faveur du modèle",
        "un seul bloc",
        ".worktrees",
        "squash",
        "Fini",
        "constats-acceptes.txt",
        "Android",
    ):
        assert fragment in section, fragment


def test_essentiel_nomme_les_portes():
    section = " ".join(_section(lire(ESSENTIEL), "Ce que les portes gardent").split())
    for fragment in (
        "pre-commit",
        "commit-msg",
        "pre-push",
        "garde de Claude",
        "--body-file",
        "texte-pr",
        "mémoire de `CLAUDE.md`",
        "refusera",
        "--no-verify",
    ):
        assert fragment in section, fragment


def test_methode_dit_l_essentiel():
    texte = lire(METHODE)
    plat = " ".join(texte.split())
    assert (
        "on ne le modifie pas dans le projet. `CLAUDE.md` n'importe pas ce fichier, mais son "
        "essentiel, `docs/modele/essentiel.md`, qui dit à quelle étape lire quelle section : "
        "celui-ci se lit à la demande. Un défaut se corrige dans `modele-projet`"
    ) in plat
    (ci,) = [ligne for ligne in texte.splitlines() if ligne.startswith("| CI de base |")]
    assert (
        "la mémoire de `CLAUDE.md` (lui, `.claude/CLAUDE.md`, `.claude/rules/` et ce qu'ils "
        "importent) dans un budget en octets (`scripts/modele/documentation.py --memoire`), qui "
        "avertit, puis refusera le dépassement"
    ) in ci
    (signaux,) = [ligne for ligne in texte.splitlines() if ligne.startswith("| hook Claude `SessionStart`")]
    assert "une mémoire au-delà du budget, un import absent ou hors du dépôt" in signaux
    assert "L'étape précède celle de la licence et de la carte de la racine" in plat
    assert "L'étape précède la dernière" not in plat


def test_documentation_dit_la_memoire():
    texte = lire(DOCUMENTATION)
    hors_du_code = CLOTURE.sub("", texte)
    plat = " ".join(texte.split())
    assert "### La mémoire de CLAUDE.md (avertit en CI)" in hors_du_code.splitlines()
    sous_section = hors_du_code.split("\n### La mémoire de CLAUDE.md (avertit en CI)\n", 1)[1]
    sous_section = " ".join(sous_section.split("\n### ", 1)[0].split())
    for fragment in (
        "--memoire",
        "22 000 octets",
        ".claude/rules/",
        "CLAUDE.local.md",
        "refusera",
    ):
        assert fragment in sous_section, fragment
    # Elle suit « La carte de la racine », et précède les avertissements.
    titres = [ligne for ligne in hors_du_code.splitlines() if ligne.startswith("### ")]
    assert titres.index("### La mémoire de CLAUDE.md (avertit en CI)") == (
        titres.index("### La carte de la racine (refuse en CI)") + 1
    )
    assert "deux contrôles qui refusent en CI" not in plat
    assert "trois contrôles en CI" in plat
    assert "cinq avertissements" in plat
    assert "Cinq contrôles avertissent" in plat
    assert "Quatre contrôles avertissent" not in plat
    assert "aucun ne refuse ; la CI n'en lance aucun, et mesure la mémoire à sa propre étape" in plat
    assert "`mémoire : non lue (erreur)`" in plat
    assert (
        "| `docs/modele/essentiel.md` | guide et référence | une session | le modèle | à chaque lot "
        "du modèle |"
    ) in plat
    assert "## L'« État » et le journal" in texte
    etat = texte.split("\n## L'« État » et le journal\n", 1)[1].split("\n## ", 1)[0]
    assert "compte dans le budget de la mémoire" in " ".join(etat.split())


def test_m0002_amende_par_le_lot_22():
    texte = lire(M0002)
    plat = " ".join(texte.split())
    amendement = (
        "- **Amendé** le 2026-11-30, avec le lot 22 : la CI mesure la mémoire de `CLAUDE.md` à une "
        "étape à elle, la dernière, et avertit au-delà du budget ; elle refusera le dépassement "
        "à la version suivante du modèle"
    )
    assert amendement in plat
    # En tête, comme les autres amendements : avant la section « Contexte ».
    assert texte.index("avec le lot 22 : la CI mesure") < texte.index("\n## Contexte\n")
    assert "(amendement du 2026-11-30)" in plat
    assert "à l'avant-dernière étape du job `confidentialite` du socle" in plat
    # La ligne qui disait la documentation « à la dernière étape » est amendée de même.
    assert "à la dernière étape du job `confidentialite` du socle, déjà" not in plat


def test_la_porte_refuse_apres_la_v0_17_0():
    """À la première entrée du journal des versions qui dépasse la `0.17.0`, la porte de la mémoire
    refuse le dépassement du budget : le jour de la mise à jour, rien ne refuse."""
    import documentation

    entrees = re.findall(r"^## \[(\d+)\.(\d+)\.(\d+)\]", lire(CHANGELOG), re.MULTILINE)
    assert entrees, "aucune entrée dans le journal des versions"
    premiere = tuple(int(n) for n in entrees[0])
    if premiere > (0, 17, 0):
        assert documentation.MEMOIRE_REFUSE is True


def test_methode_dit_le_garde_dans_codex():
    """Lot 23 : « Les garde-fous » dit le garde dans Codex (l'approbation par Edouard, la
    vérification par la commande témoin, le retour, ce que le hook ne garde pas, les épreuves
    qu'une correction du garde périme) et les deux refus de plus. Le témoin, son motif et le délai
    sont ceux des tests et du hook livré."""
    import json

    from conftest import MOTIF_DU_TEMOIN, TEMOIN_DU_GARDE

    section = " ".join(lire(METHODE).split("## Les garde-fous", 1)[1].split("\n## ", 1)[0].split())
    for fragment in (
        "| hook Codex `PreToolUse` (`.codex/hooks.json` : l'outil `Bash`, et tout outil MCP) |",
        "(voir plus bas, « Le garde dans Codex »)",
        "**Le garde dans Codex.**",
        "Il le lance avec `--codex`",
        "refuse, par le code 2 et un motif",
        "là où Claude Code reçoit le code 1, Codex reçoit un refus",
        # tests/test_mise_a_jour.py : Copier laisse un conflit en ligne, sans choisir
        (
            "Un projet qui portait déjà son `.codex/hooks.json` reçoit un conflit à la mise à "
            "jour : il se résout en faveur du modèle, et la CI refuse le fichier tant que le "
            "conflit y reste"
        ),
        (
            "tape `/hooks`, relit la commande, qui est celle de `.codex/hooks.json`, et "
            "l'approuve : un geste, un seul"
        ),
        "Un hook neuf ou changé est ignoré jusque-là",
        # le refus de ce garde, parmi ceux que Codex lit (relecture, remarque 11)
        "Le code 2 suivi d'un motif sur la sortie d'erreur est le refus que ce garde emploie",
        "un outil `Bash` sans commande",
        # d'où vient la déclaration, d'où part sa commande (relecture, constat 1)
        "**D'où vient le hook.**",
        "Dans un worktree, il lit celle du **clone principal**, pas celle du worktree",
        "seulement si le worktree porte lui-même un dossier `.codex/`",
        "cherche le garde à la racine de ce dossier (`git rev-parse --show-toplevel`)",
        "la déclaration est celle du clone principal, et le garde lancé celui du worktree",
        (
            "Un worktree n'a donc pas de garde tant que le clone principal ne porte pas le "
            "fichier, et rien ne le dit"
        ),
        "on met le clone principal à jour avant d'ouvrir Codex dans un worktree",
        "Une branche ne change pas le hook que Codex lance depuis un worktree",
        # où vivent l'approbation et l'activation
        "dans `~/.codex/config.toml` (`[hooks.state]`)",
        "sous une clé faite du chemin du fichier lu",
        "Elle vaut pour ce clone et pour ses worktrees, sur ce poste",
        "Une remise en forme du fichier ne la périme pas",
        # le témoin positif d'abord (relecture, constat 10)
        "Par un témoin qui a d'abord fonctionné",
        "un double de `gh`",
        "montre que c'est lui que le shell trouve",
        f"Avant l'approbation, la commande témoin `{TEMOIN_DU_GARDE}`",
        "le double est atteint, et rien ne garde encore",
        (
            f"est refusée par le motif du garde (« {MOTIF_DU_TEMOIN} »), et le fichier n'a pas "
            "une ligne de plus"
        ),
        "Il faut les deux",
        "Le témoin ne se lance jamais contre le vrai `gh`",
        "`/hooks` désactive un hook : Codex ne le lance plus",
        "désactiver n'écrit que l'activation (`enabled`), sans retirer l'approbation",
        (
            "Un hook absent (une branche d'avant lui, ou un clone principal en retard sur son "
            "worktree), non approuvé, désactivé, ou changé depuis son approbation"
        ),
        "une session qui modifie `.codex/hooks.json` travaille sans garde",
        # ce que la CI lit, et ce qu'elle ne voit pas (relecture, constat 5)
        "La CI ne lit que le fichier du dépôt",
        "écarte `apply_patch`, que Codex présente aussi sous les noms `Edit` et `Write`",
        "Elle ne voit ni l'approbation ni l'activation, qui sont sur le poste",
        "`--dangerously-bypass-hook-trust`, qui lance un hook activé sans approbation",
        "une option `-c` qui porte l'état d'un hook (`hooks.state`)",
        "son shell ne démarrant pas",
        "un lanceur ou un garde absent refuse, par la commande du hook elle-même",
        "Un outil MCP dont l'entrée n'est pas une commande, `apply_patch`",
        "toute intégration qui agit sur GitHub sans passer par un outil local",
        "un hook d'outil est un garde-fou utile, pas une frontière",
        (
            "Après une correction du garde, elle se redéroule depuis chaque outil, même si la "
            "déclaration du hook n'a pas changé"
        ),
        "**Créer un dépôt et changer de compte sont à Edouard**, dans les deux modes",
        "`gh repo` hors `view`, `list` et `clone`",
        "`gh auth` hors `status`",
        "`GH_TOKEN`, `GITHUB_TOKEN`, `GH_CONFIG_DIR` ou `GH_HOST`",
        "C'est une recherche dans le texte, à la place où une commande pose une variable",
        "la nommer ailleurs (`grep GH_TOKEN`, `echo GH_HOST=x`, le message d'un commit) passe",
        "une variable posée derrière un programme qu'il ne relit pas (`find -exec`)",
        # relecture, constat 2 : le verdict ne dépend plus du mode
        "Une requête GraphQL qu'il ne peut pas lire",
        "est refusée dans les deux modes : elle peut créer un dépôt comme fusionner",
        "Le garde ne retire aucun droit sur GitHub",
    ):
        assert fragment in section, fragment
    # relecture, constat 10 : le vrai `gh` n'est plus le témoin, et rien n'est dit sans effet
    assert "La commande n'a aucun effet, avec ou sans garde" not in section
    assert "Si c'est `gh` qui répond ne pas la connaître" not in section

    # Les limites que la méthode nomme sont celles du garde : ce qu'elle dit refusé l'est, ce
    # qu'elle dit admis ou échappé passe.
    def lu(commande):
        return garde_claude.motif_de_refus(
            commande, "main", lambda chemin: "lot-1/x", lambda pr: True, fusion=lambda d: "session"
        )

    en_clair = (
        "gh api graphql -f query='query($n:Int!){ viewer { repositories(first:$n)"
        "{ totalCount } } }' -F n=3"
    )
    for commande in (
        "grep GH_TOKEN fichier",
        "echo GH_HOST=x",
        'git commit -m "docs: GH_TOKEN=x"',
        "find . -name x -exec env GH_HOST=exemple.test gh pr list ;",
        en_clair,
    ):
        assert lu(commande) is None, commande
    for commande in (
        "GH_HOST=exemple.test gh pr list",
        "export GH_HOST=exemple.test",
        "set GH_TOKEN=x",
        "setx GH_TOKEN x",
        "$env:GH_TOKEN = 'x'",
        "Set-Item Env:GH_TOKEN x",
    ):
        assert lu(commande) == garde_claude.REFUS_COMPTE, commande
    for commande in (
        "gh api graphql --input requete.json",
        "gh api graphql -f query=@requete.graphql",
        'gh api graphql -f query="$REQUETE"',
    ):
        assert lu(commande) == garde_claude.REFUS_GRAPHQL_ILLISIBLE, commande
    for hooks in (TEMPLATE / ".codex/hooks.json", RACINE / ".codex/hooks.json"):
        ((groupe,),) = json.loads(lire(hooks))["hooks"].values()
        (crochet,) = groupe["hooks"]
        assert f"qui dépasse son délai de {crochet['timeout']} secondes" in section, hooks
    # Le refus du garde nomme ce que la méthode nomme.
    for motif in (garde_claude.REFUS_DEPOT, garde_claude.REFUS_COMPTE):
        assert "à Edouard" in motif
    essentiel = " ".join(lire(TEMPLATE / "docs/modele/essentiel.md").split())
    assert (
        "Le garde de Claude, que Codex lance aussi, son hook approuvé par Edouard : ni envoi ni "
        "force-push vers la branche principale ; ni étiquette, ni publication, ni dépôt créé, ni "
        "changement de compte, qui sont à Edouard"
    ) in essentiel
