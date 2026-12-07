<#
    Tester-Nouveau-Projet.ps1 — tests de Nouveau-Projet.ps1.
    Ne crée rien de réel : l'index est une copie temporaire, -ABlanc ne fait que lire.
    Usage : powershell -NoProfile -ExecutionPolicy Bypass -File .\Tester-Nouveau-Projet.ps1

    -SansPoste : pour la CI et les machines sans le poste d'Edouard. Saute ce qui lit gh, la liste
    privée ou l'index réel (les lancements à blanc dans un enfant), prend un index factice et rend
    le modèle depuis -SourceModele (un dépôt local) à -Version (HEAD par défaut) au lieu de v0.7.0.
    Sans -SansPoste, un -SourceModele local sans -Version rend aussi sa tête (HEAD) : v0.7.0 n'est
    la version par défaut que du modèle sur GitHub.
#>
[CmdletBinding()]
param(
    [switch] $SansPoste,
    [string] $SourceModele = 'gh:EdouardZemb/modele-projet',
    [string] $Version
)
$ErrorActionPreference = 'Stop'
$ici     = Split-Path -Parent $MyInvocation.MyCommand.Path
$script  = Join-Path $ici 'Nouveau-Projet.ps1'
$indexReel = Join-Path $HOME 'Documents\INDEX-PROJETS.md'
$echecs  = 0
# Les paramètres du test sont recopiés : le point-source du script écrase $Version et $SourceModele.
$versionTest = $Version
$sourceTest  = $SourceModele
$sansPoste   = [bool] $SansPoste
if ($SansPoste) {
    Write-Host 'Mode -SansPoste : pas de lancement à blanc, index factice' -ForegroundColor Yellow
    if (-not $versionTest) { $versionTest = 'HEAD' }
}
if (-not $versionTest -and $sourceTest -notlike 'gh:*') { $versionTest = 'HEAD' }
$reussis = 0

function Verifier([string] $Nom, [bool] $Condition, [string] $Detail = '') {
    if ($Condition) { $script:reussis++; Write-Host "  ok    $Nom" -ForegroundColor Green }
    else { $script:echecs++; Write-Host "  ECHEC $Nom  $Detail" -ForegroundColor Red }
}

function Lancer-Enfant([string[]] $Arguments) {
    # Exécute le script dans un PowerShell enfant ; rend sortie standard et d'erreur mêlées.
    $ea = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    $sortie = & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $script @Arguments 2>&1 | Out-String
    $ErrorActionPreference = $ea
    return $sortie
}

function Fabriquer-Cle {
    # Une clé age de test, tirée au hasard à chaque lancement : jamais une vraie, jamais écrite ici.
    $alphabet = '0123456789abcdefghijklmnopqrstuvwxyz'
    return 'age1' + (-join (1..58 | ForEach-Object { $alphabet[(Get-Random -Maximum 36)] }))
}

function Lire-HorsContexte([object[]] $Liste) {
    # Une action ne voit que le contexte de son étape, recopié par Import-Ctx : toute variable
    # qu'elle lit sans l'affecter elle-même doit y figurer (le 17/10, « mdl » manquait : copier a reçu « gh: »).
    $automatiques = @('true', 'false', 'null', 'HOME', 'Matches', '_', 'LASTEXITCODE')
    $absentes = @()
    for ($n = 0; $n -lt $Liste.Count; $n++) {
        $ast = $Liste[$n].Action.Ast
        $affectees = @($ast.FindAll({ $args[0] -is [System.Management.Automation.Language.AssignmentStatementAst] }, $true) |
            Where-Object { $_.Left -is [System.Management.Automation.Language.VariableExpressionAst] } |
            ForEach-Object { $_.Left.VariablePath.UserPath })
        $affectees += @($ast.FindAll({ $args[0] -is [System.Management.Automation.Language.ForEachStatementAst] }, $true) |
            ForEach-Object { $_.Variable.VariablePath.UserPath })
        $lues = @($ast.FindAll({ $args[0] -is [System.Management.Automation.Language.VariableExpressionAst] }, $true) |
            ForEach-Object { $_.VariablePath.UserPath } | Sort-Object -Unique)
        $ctxEtape = $Liste[$n].Ctx
        foreach ($v in $lues) {
            if ($v -notin $affectees -and $v -notin $automatiques -and -not ($ctxEtape -and $ctxEtape.ContainsKey($v))) {
                $absentes += "étape $($n + 1) : `$$v"
            }
        }
    }
    return $absentes
}

function Lire-Commande([string] $Commande) {
    # Ce que PowerShell ferait de la commande collée, sans l'exécuter : ses erreurs d'analyse, ses
    # chaînes entre guillemets doubles (qui interpoleraient $ et `), ses parenthèses (qu'il
    # exécuterait : un commentaire entre parenthèses devient une commande) et la valeur de chaque
    # élément.
    $jetons = $null; $erreurs = $null
    $ast = [System.Management.Automation.Language.Parser]::ParseInput($Commande, [ref] $jetons, [ref] $erreurs)
    $doubles = @($ast.FindAll({
        $args[0] -is [System.Management.Automation.Language.ExpandableStringExpressionAst] -or
        ($args[0] -is [System.Management.Automation.Language.StringConstantExpressionAst] -and
         $args[0].StringConstantType -ne 'SingleQuoted' -and $args[0].StringConstantType -ne 'BareWord') }, $true))
    $parentheses = @($ast.FindAll({
        $args[0] -is [System.Management.Automation.Language.ParenExpressionAst] -or
        $args[0] -is [System.Management.Automation.Language.SubExpressionAst] }, $true))
    $valeurs = @($ast.FindAll({ $args[0] -is [System.Management.Automation.Language.CommandAst] }, $true) |
        ForEach-Object { $_.CommandElements } |
        ForEach-Object { if ($_ -is [System.Management.Automation.Language.StringConstantExpressionAst]) { $_.Value } else { $_.Extent.Text } })
    return [pscustomobject]@{ Erreurs = @($erreurs).Count; Doubles = $doubles.Count; Parentheses = $parentheses.Count; Valeurs = $valeurs }
}

function Git-Essai([string[]] $Arguments) {
    # git pour les faux clones de serveur, avec une identité d'essai. Un échec arrête le test.
    $ea = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    $sortie = & git -c user.name=Essai -c user.email=essai@example.com @Arguments 2>&1 | Out-String
    $code = $LASTEXITCODE
    $ErrorActionPreference = $ea
    if ($code -ne 0) { throw "git $($Arguments -join ' ') a échoué : $sortie" }
}

function New-FauxServeur([string] $Racine, [string] $Nom, [object[]] $Projets) {
    # Un faux serveur dans $Racine : une origine nue (<nom>.git), née d'une graine dont main porte
    # projets/<nom>.env pour chaque projet (Nom, Bloc), et son clone (<nom>), à jour. Rend le clone.
    $graine  = Join-Path $Racine "$Nom-graine"
    $origine = Join-Path $Racine "$Nom.git"
    $clone   = Join-Path $Racine $Nom
    New-Item -ItemType Directory -Path (Join-Path $graine 'projets') -Force | Out-Null
    foreach ($p in $Projets) { [IO.File]::WriteAllText((Join-Path $graine "projets\$($p.Nom).env"), "NOM=$($p.Nom)`nBLOC_PORTS=$($p.Bloc)`n") }
    Git-Essai @('init', '--quiet', '-b', 'main', $graine)
    Git-Essai @('-C', $graine, 'add', '-A')
    Git-Essai @('-C', $graine, 'commit', '--quiet', '-m', 'projets')
    Git-Essai @('clone', '--quiet', '--bare', $graine, $origine)
    Git-Essai @('clone', '--quiet', $origine, $clone)
    return $clone
}

function Indice([object[]] $Liste, [string] $Motif, [switch] $Dernier) {
    # L'indice de la première (ou de la dernière) étape dont la description commence par le motif.
    $trouve = -1
    for ($n = 0; $n -lt $Liste.Count; $n++) {
        if ($Liste[$n].Description.StartsWith($Motif, [StringComparison]::Ordinal)) {
            $trouve = $n
            if (-not $Dernier) { break }
        }
    }
    return $trouve
}

# ------------------------------------------------------------ encodage du script
Write-Host 'Encodage'
$octets = if (Test-Path $script) { [IO.File]::ReadAllBytes($script) } else { @() }
Verifier 'Nouveau-Projet.ps1 commence par EF BB BF' ($octets.Length -ge 3 -and $octets[0] -eq 0xEF -and $octets[1] -eq 0xBB -and $octets[2] -eq 0xBF)

# ------------------------------------------------------------ nom invalide
Write-Host 'Nom invalide'
$sortie = Lancer-Enfant @('-Nom', 'Mauvais_Nom', '-Description', 'x', '-ABlanc')
Verifier 'le message contient « minuscules »' ($sortie -match 'minuscules') $sortie
Verifier 'aucune étape n''a commencé' ($sortie -notmatch 'préalables') $sortie
# Le nom d'un dépôt de données est celui que le script donne lui-même au second dépôt.
$sortie = Lancer-Enfant @('-Nom', 'essai-donnees', '-Description', 'x', '-Version', 'v0.7.0', '-ABlanc')
# Le message d'erreur est coupé à la largeur de la console : on compare sur des blancs réduits.
Verifier 'nom en -donnees : refus' (($sortie -replace '\s+', ' ') -match 'r.serv. au d.p.t de donn.es') $sortie
Verifier 'nom en -donnees : aucune étape n''a commencé' ($sortie -notmatch '\[1/\d+\]') $sortie
# Le sous-domaine des données reprend le nom : copier refuse qu'il finisse par un tiret.
$sortie = Lancer-Enfant @('-Nom', 'essai-', '-Description', 'x', '-Version', 'v0.7.0', '-ABlanc')
Verifier 'nom qui finit par - : refus' (($sortie -replace '\s+', ' ') -match 'finir par un tiret') $sortie
Verifier 'nom qui finit par - : aucune étape n''a commencé' ($sortie -notmatch '\[1/\d+\]') $sortie

# ------------------------------------------------------------ à blanc et fusion
# Ces lancements exécutent l'étape 1 pour de vrai (gh, liste privée) : le poste seulement.
if (-not $sansPoste) {
Write-Host 'A blanc'
$cible = 'C:\src\github.com\EdouardZemb\essai-a-blanc'
$sortie = Lancer-Enfant @('-Nom', 'essai-a-blanc', '-Description', 'Essai à blanc', '-Version', 'v0.7.0', '-ABlanc')
$attendu = @('préalables', 'copier copy', 'git init', 'premier commit',
             'gh repo create EdouardZemb/essai-a-blanc --public', 'réglages de fusion',
             'secret MOTIFS_INTERDITS', 'premier envoi', 'règle de protection', 'dossier .worktrees', "ligne d'index")
$position = -1; $ordreOk = $true; $manquant = ''
foreach ($e in $attendu) {
    $p = $sortie.IndexOf($e, $position + 1, [StringComparison]::Ordinal)
    if ($p -lt 0) { $ordreOk = $false; $manquant = $e; break }
    $position = $p
}
Verifier 'les onze étapes apparaissent dans l''ordre' $ordreOk "manquante ou dans le désordre : $manquant`n$sortie"
Verifier 'le dossier cible n''existe pas après' (-not (Test-Path $cible))
Verifier 'le récapitulatif nomme la fusion (session par défaut)' ($sortie -match 'fusion session') $sortie
Verifier 'la commande copier porte --data fusion=session' ($sortie -match '--data fusion=session') $sortie

# ------------------------------------------------------------ fusion
Write-Host 'Fusion'
$sortieEdouard = Lancer-Enfant @('-Nom', 'essai-a-blanc', '-Description', 'Essai à blanc', '-Version', 'v0.7.0', '-Fusion', 'edouard', '-ABlanc')
Verifier 'à blanc -Fusion edouard : le récapitulatif nomme la fusion' ($sortieEdouard -match 'fusion edouard') $sortieEdouard
Verifier 'à blanc -Fusion edouard : la commande copier porte --data fusion=edouard' ($sortieEdouard -match '--data fusion=edouard') $sortieEdouard
$sortieAutre = Lancer-Enfant @('-Nom', 'essai-a-blanc', '-Description', 'Essai à blanc', '-Version', 'v0.7.0', '-Fusion', 'autre', '-ABlanc')
Verifier '-Fusion autre est refusé (ValidateSet)' ($sortieAutre -match 'Fusion' -and $sortieAutre -match 'session' -and $sortieAutre -match 'edouard') $sortieAutre
Verifier '-Fusion autre : aucune étape n''a commencé' ($sortieAutre -notmatch 'préalables' -and $sortieAutre -notmatch 'copier copy') $sortieAutre
}

# ------------------------------------------------------------ fonctions, par point-source
Write-Host 'Fonctions'
. $script -Nom 'essai-fonctions' -Description 'Essai' -Version 'v0.7.0'
Verifier 'Get-LigneIndex est chargée' ($null -ne (Get-Command Get-LigneIndex -ErrorAction SilentlyContinue))
Verifier 'Add-LigneIndex est chargée' ($null -ne (Get-Command Add-LigneIndex -ErrorAction SilentlyContinue))
Verifier 'Get-Etapes est chargée'     ($null -ne (Get-Command Get-Etapes -ErrorAction SilentlyContinue))
Verifier 'Get-BlocLibre est chargée'  ($null -ne (Get-Command Get-BlocLibre -ErrorAction SilentlyContinue))
Verifier 'Invoke-Etapes est chargée'  ($null -ne (Get-Command Invoke-Etapes -ErrorAction SilentlyContinue))
Verifier 'Assert-Parametres est chargée' ($null -ne (Get-Command Assert-Parametres -ErrorAction SilentlyContinue))

if ((Get-Command Get-LigneIndex -ErrorAction SilentlyContinue) -and (Get-Command Add-LigneIndex -ErrorAction SilentlyContinue)) {
    $ligne = Get-LigneIndex -Nom 'essai-fonctions' -Version 'v0.1.0' -Visibilite 'public' -Date '2026-10-16'
    Verifier 'ligne publique : gabarit' ($ligne -eq '| essai-fonctions | code | `C:\src\github.com\EdouardZemb\essai-fonctions` — né de modele-projet v0.1.0 le 2026-10-16 | EdouardZemb/essai-fonctions | OUI | 2026-10-16 |') $ligne
    $lignePrive = Get-LigneIndex -Nom 'essai-fonctions' -Version 'v0.1.0' -Visibilite 'prive' -Date '2026-10-16'
    Verifier 'ligne privée : mention (privé)' ($lignePrive -match '\(privé\)') $lignePrive
    $ligneDonnees = $null
    try { $ligneDonnees = Get-LigneIndex -Nom 'essai-fonctions-donnees' -Version 'v0.1.0' -Visibilite 'prive' -Date '2026-10-16' -Type donnees } catch { $ligneDonnees = "$_" }
    Verifier 'ligne de données : gabarit, de type données' ($ligneDonnees -eq '| essai-fonctions-donnees | données | `C:\src\github.com\EdouardZemb\essai-fonctions-donnees` — né de modele-projet v0.1.0 le 2026-10-16 | EdouardZemb/essai-fonctions-donnees (privé) | OUI | 2026-10-16 |') $ligneDonnees
    $ligneAilleurs = Get-LigneIndex -Nom 'essai-fonctions' -Version 'v0.1.0' -Visibilite 'public' -Date '2026-10-16' -RacineCode 'D:\code\'
    Verifier 'ligne : le chemin suit -RacineCode' ($ligneAilleurs.Contains('`D:\code\github.com\EdouardZemb\essai-fonctions`')) $ligneAilleurs

    # Index fixe et octets attendus, écrits à la main : l'oracle ne recopie pas l'algorithme.
    $fixe = Join-Path ([IO.Path]::GetTempPath()) ("index-fixe-{0}.md" -f [guid]::NewGuid())
    try {
        $texteFixe = "# Dépôts`n`n| Projet | Type | Chemin |`n|---|---|---|`n| a | code | ``x`` |`n| b | doc | ``y`` |`n`nUn paragraphe.`n`n| Dossier | Raison |`n|---|---|`n| z | é |`n"
        [IO.File]::WriteAllText($fixe, $texteFixe, [Text.UTF8Encoding]::new($false))
        Add-LigneIndex -Index $fixe -Ligne '| c | code | né |'
        $attenduFixe = [byte[]](
            0x23, 0x20, 0x44, 0xC3, 0xA9, 0x70, 0xC3, 0xB4, 0x74, 0x73, 0x0A,                    # « # Dépôts »
            0x0A,
            0x7C, 0x20, 0x50, 0x72, 0x6F, 0x6A, 0x65, 0x74, 0x20, 0x7C, 0x20, 0x54, 0x79, 0x70,   # « | Projet | Typ
            0x65, 0x20, 0x7C, 0x20, 0x43, 0x68, 0x65, 0x6D, 0x69, 0x6E, 0x20, 0x7C, 0x0A,         #   e | Chemin | »
            0x7C, 0x2D, 0x2D, 0x2D, 0x7C, 0x2D, 0x2D, 0x2D, 0x7C, 0x2D, 0x2D, 0x2D, 0x7C, 0x0A,   # « |---|---|---| »
            0x7C, 0x20, 0x61, 0x20, 0x7C, 0x20, 0x63, 0x6F, 0x64, 0x65, 0x20, 0x7C, 0x20, 0x60,   # « | a | code | `
            0x78, 0x60, 0x20, 0x7C, 0x0A,                                                        #   x` | »
            0x7C, 0x20, 0x62, 0x20, 0x7C, 0x20, 0x64, 0x6F, 0x63, 0x20, 0x7C, 0x20, 0x60, 0x79,   # « | b | doc | `y
            0x60, 0x20, 0x7C, 0x0A,                                                              #   ` | »
            0x7C, 0x20, 0x63, 0x20, 0x7C, 0x20, 0x63, 0x6F, 0x64, 0x65, 0x20, 0x7C, 0x20, 0x6E,   # « | c | code | n
            0xC3, 0xA9, 0x20, 0x7C, 0x0A,                                                        #   é | » : la ligne ajoutée
            0x0A,
            0x55, 0x6E, 0x20, 0x70, 0x61, 0x72, 0x61, 0x67, 0x72, 0x61, 0x70, 0x68, 0x65, 0x2E,   # « Un paragraphe. »
            0x0A,
            0x0A,
            0x7C, 0x20, 0x44, 0x6F, 0x73, 0x73, 0x69, 0x65, 0x72, 0x20, 0x7C, 0x20, 0x52, 0x61,   # « | Dossier | Ra
            0x69, 0x73, 0x6F, 0x6E, 0x20, 0x7C, 0x0A,                                            #   ison | »
            0x7C, 0x2D, 0x2D, 0x2D, 0x7C, 0x2D, 0x2D, 0x2D, 0x7C, 0x0A,                         # « |---|---| »
            0x7C, 0x20, 0x7A, 0x20, 0x7C, 0x20, 0xC3, 0xA9, 0x20, 0x7C, 0x0A                    # « | z | é | », saut final
        )
        $obtenuFixe = [IO.File]::ReadAllBytes($fixe)
        $egalFixe = ($obtenuFixe.Length -eq $attenduFixe.Length)
        if ($egalFixe) { for ($i = 0; $i -lt $obtenuFixe.Length; $i++) { if ($obtenuFixe[$i] -ne $attenduFixe[$i]) { $egalFixe = $false; break } } }
        Verifier 'index fixe : octets écrits à la main, ligne après le premier tableau, saut final gardé' $egalFixe "attendu $($attenduFixe.Length) octets, obtenu $($obtenuFixe.Length)"
    } finally {
        Remove-Item $fixe -ErrorAction SilentlyContinue
    }

    $tmp = Join-Path ([IO.Path]::GetTempPath()) ("index-test-{0}.md" -f [guid]::NewGuid())
    try {
        if ($sansPoste) {
            # Index factice : deux tableaux, un paragraphe, pas de donnée réelle.
            $factice = "# Dépôts`n`n| Projet | Type | Chemin |`n|---|---|---|`n| a | code | ``x`` |`n`nUn paragraphe.`n`n| Dossier | Raison |`n|---|---|`n| z | é |`n"
            [IO.File]::WriteAllText($tmp, $factice, [Text.UTF8Encoding]::new($false))
        } else {
            Copy-Item $indexReel $tmp
        }
        $avant = [IO.File]::ReadAllBytes($tmp)
        $texteAvant = [IO.File]::ReadAllText($tmp, [Text.UTF8Encoding]::new($false))
        Add-LigneIndex -Index $tmp -Ligne $ligne
        $apres = [IO.File]::ReadAllBytes($tmp)

        # attendu : la ligne insérée après la dernière ligne du premier tableau
        $lignes = $texteAvant -split "`n"
        $debut = -1
        for ($i = 0; $i -lt $lignes.Count; $i++) { if ($lignes[$i].StartsWith('| Projet | Type | Chemin |')) { $debut = $i; break } }
        $fin = $debut
        while (($fin + 1) -lt $lignes.Count -and $lignes[$fin + 1].StartsWith('|')) { $fin++ }
        $liste = New-Object System.Collections.Generic.List[string]
        $liste.AddRange([string[]]$lignes)
        $liste.Insert($fin + 1, $ligne)
        $attenduOctets = [Text.UTF8Encoding]::new($false).GetBytes(($liste -join "`n"))

        $egal = ($attenduOctets.Length -eq $apres.Length)
        if ($egal) { for ($i = 0; $i -lt $apres.Length; $i++) { if ($apres[$i] -ne $attenduOctets[$i]) { $egal = $false; break } } }
        Verifier 'octets = original + la ligne après le premier tableau, rien d''autre' $egal "attendu $($attenduOctets.Length) octets, obtenu $($apres.Length)"
        Verifier 'pas de BOM' (-not ($apres.Length -ge 3 -and $apres[0] -eq 0xEF -and $apres[1] -eq 0xBB -and $apres[2] -eq 0xBF))
        Verifier 'aucun 0x0D' (($apres | Where-Object { $_ -eq 0x0D }).Count -eq 0)
        Verifier 'l''original n''avait pas de BOM ni de CR (témoin)' (-not ($avant[0] -eq 0xEF) -and (($avant | Where-Object { $_ -eq 0x0D }).Count -eq 0))

        $erreur = $null
        try { Add-LigneIndex -Index $tmp -Ligne $ligne } catch { $erreur = $_ }
        Verifier 'une seconde insertion du même nom lève une erreur' ($null -ne $erreur)
        $apres2 = [IO.File]::ReadAllBytes($tmp)
        Verifier 'et ne modifie rien' ($apres2.Length -eq $apres.Length)

        # en-tête introuvable
        $tmp2 = Join-Path ([IO.Path]::GetTempPath()) ("index-test-{0}.md" -f [guid]::NewGuid())
        [IO.File]::WriteAllText($tmp2, "# rien`n`n| A | B |`n|---|---|`n", [Text.UTF8Encoding]::new($false))
        $erreur2 = $null
        try { Add-LigneIndex -Index $tmp2 -Ligne $ligne } catch { $erreur2 = $_ }
        Verifier 'en-tête introuvable : erreur' ($null -ne $erreur2)
        Remove-Item $tmp2 -ErrorAction SilentlyContinue
    } finally {
        Remove-Item $tmp -ErrorAction SilentlyContinue
    }
}

# ------------------------------------------------------------ les étapes, en trois formes
# Un faux clone de serveur, dans un dossier temporaire : un vrai clone git, à jour de son origine
# nue, où deux projets prennent 4310 et 4320 ; un second, un simple dossier, prend tous les blocs.
# Le vrai clone n'est jamais lu ici.
$racineFaux  = Join-Path ([IO.Path]::GetTempPath()) ("faux-serveur-{0}" -f [guid]::NewGuid())
$fauxPlein   = Join-Path $racineFaux 'plein'
$cleTest1 = Fabriquer-Cle
$cleTest2 = Fabriquer-Cle
try {
    $fauxServeur = New-FauxServeur -Racine $racineFaux -Nom 'serveur' -Projets @(@{ Nom = 'a'; Bloc = 4310 }, @{ Nom = 'b'; Bloc = 4320 })
    New-Item -ItemType Directory -Path (Join-Path $fauxPlein 'projets') -Force | Out-Null
    [IO.File]::WriteAllText((Join-Path $fauxPlein 'projets\tous.env'), ((0..68 | ForEach-Object { "BLOC_PORTS=$(4310 + 10 * $_)" }) -join "`n"))
    $argsServeur = @{ Cible = 'serveur'; Domaine = 'exemple.org'; CleServeur = $cleTest1; CleHorsLigne = $cleTest2; RacineServeur = $fauxServeur }
    $etapesA = @(); $etapesB = @(); $etapesS = @()

    # -- aucune : le dépôt de code seul, les onze étapes d'aujourd'hui
    Write-Host 'Etapes : aucune'
    try { . $script -Nom 'essai-fonctions' -Description 'Essai' -Version 'v0.7.0' } catch { Write-Host "  point-source : $_" -ForegroundColor Red }
    try { $etapesA = @(Get-Etapes) } catch { Write-Host "  Get-Etapes : $_" -ForegroundColor Red }
    $refusA = $null
    try { Assert-Parametres } catch { $refusA = $_.Exception.Message }
    Verifier 'aucune sans paramètre de serveur : les paramètres passent' ($null -eq $refusA) "$refusA"
    $ordreA = @('préalables', 'copier copy', 'git init', 'premier commit', 'gh repo create EdouardZemb/essai-fonctions --public',
                'réglages de fusion', 'secret MOTIFS_INTERDITS', 'premier envoi', 'règle de protection', 'dossier .worktrees', "ligne d'index")
    $ordreOkA = ($etapesA.Count -eq $ordreA.Count)
    if ($ordreOkA) { for ($n = 0; $n -lt $ordreA.Count; $n++) { if (-not $etapesA[$n].Description.StartsWith($ordreA[$n], [StringComparison]::Ordinal)) { $ordreOkA = $false } } }
    Verifier 'aucune : onze étapes, dans l''ordre d''aujourd''hui' $ordreOkA (($etapesA | ForEach-Object { $_.Description }) -join "`n")
    $copierA = if ($etapesA.Count -gt 1) { $etapesA[1].Commande } else { '' }
    Verifier 'la commande copier ne porte plus visibilite' ($copierA -and $copierA -notmatch 'visibilite') $copierA
    Verifier 'la commande copier porte nature=code' ($copierA -match '--data nature=code ') $copierA
    Verifier 'la commande copier part de gh:EdouardZemb/modele-projet par défaut' ($copierA -match ' gh:EdouardZemb/modele-projet ') $copierA
    $ghA = (@($etapesA | ForEach-Object { $_.GitHub -eq $true }) -join ',')
    Verifier 'aucune : les étapes GitHub sont de la 5e à la 9e' ($ghA -eq 'False,False,False,False,True,True,True,True,True,False,False') $ghA

    # -- aucune -Donnees : deux dépôts, les données en cible donnees
    Write-Host 'Etapes : aucune -Donnees'
    try { . $script -Nom 'essai' -Description 'Essai' -Version 'v0.7.0' -Donnees -Fusion edouard } catch { Write-Host "  point-source : $_" -ForegroundColor Red }
    try { $etapesB = @(Get-Etapes) } catch { Write-Host "  Get-Etapes : $_" -ForegroundColor Red }
    Verifier 'aucune -Donnees : 21 étapes' ($etapesB.Count -eq 21) "$($etapesB.Count)"
    $creationsB = @($etapesB | Where-Object { $_.Description -like 'gh repo create*' })
    Verifier 'aucune -Donnees : deux dépôts, le code public, les données privées' ($creationsB.Count -eq 2 -and $creationsB[0].Commande -match 'EdouardZemb/essai --public ' -and $creationsB[1].Commande -match 'EdouardZemb/essai-donnees --private ') (($creationsB | ForEach-Object { $_.Commande }) -join "`n")
    $copiesB = @($etapesB | Where-Object { $_.Description -like 'copier copy*' })
    $codeB    = if ($copiesB.Count -eq 2) { $copiesB[0].Commande } else { '' }
    $donneesB = if ($copiesB.Count -eq 2) { $copiesB[1].Commande } else { '' }
    Verifier 'aucune -Donnees : deux dépôts ; les données en cible donnees, cible_code aucune, fusion session' ($donneesB -match '--data nom=essai-donnees ' -and $donneesB -match '--data cible=donnees ' -and $donneesB -match '--data cible_code=aucune ' -and $donneesB -match '--data fusion=session ' -and $donneesB.Contains("--data 'description=Données de essai'")) $donneesB
    Verifier 'aucune -Donnees : le code garde sa fusion (edouard), cible aucune, nature code' ($codeB -match '--data fusion=edouard ' -and $codeB -match '--data cible=aucune ' -and $codeB -match '--data nature=code ') $codeB
    Verifier 'aucune -Donnees : les données sans instance (ni domaine, ni bloc, ni clé)' ($donneesB -and $donneesB -notmatch 'domaine=|bloc_ports|cle_serveur|cle_hors_ligne') $donneesB

    # -- serveur : toujours les deux dépôts ; les données portent l'instance
    Write-Host 'Etapes : serveur'
    try { . $script -Nom 'essai' -Description 'Essai' -Version 'v0.7.0' @argsServeur } catch { Write-Host "  point-source : $_" -ForegroundColor Red }
    $refusS = $null
    try { Assert-Parametres } catch { $refusS = $_.Exception.Message }
    Verifier 'serveur : les paramètres passent, le bloc est le premier libre (4330)' ($null -eq $refusS -and $BlocPorts -eq 4330) "$refusS / bloc $BlocPorts"
    try { $etapesS = @(Get-Etapes) } catch { Write-Host "  Get-Etapes : $_" -ForegroundColor Red }
    Verifier 'serveur : 21 étapes' ($etapesS.Count -eq 21) "$($etapesS.Count)"
    $premierGH = -1
    for ($n = 0; $n -lt $etapesS.Count; $n++) { if ($etapesS[$n].GitHub -eq $true) { $premierGH = $n; break } }
    $dernierCommit    = Indice $etapesS 'premier commit' -Dernier
    $premiereCreation = Indice $etapesS 'gh repo create'
    Verifier 'serveur : aucune étape GitHub avant le dernier premier commit' ($dernierCommit -ge 0 -and $premiereCreation -gt $dernierCommit -and $premierGH -eq $premiereCreation) "dernier premier commit $dernierCommit, première gh repo create $premiereCreation, première étape GitHub $premierGH"
    $pre = if ($etapesS.Count) { $etapesS[0].Ctx } else { @{} }
    Verifier 'serveur : les préalables cherchent essai et essai-donnees sur GitHub et sur le disque' (@($pre.distants) -contains 'EdouardZemb/essai' -and @($pre.distants) -contains 'EdouardZemb/essai-donnees' -and @($pre.chemins) -contains "$script:Chemin" -and @($pre.chemins) -contains "$script:CheminDonnees") "distants : $(@($pre.distants) -join ', ') ; chemins : $(@($pre.chemins) -join ', ')"
    Verifier 'serveur : les préalables vérifient l''index pour les deux lignes' (@($pre.lignes).Count -eq 2 -and "$(@($pre.lignes)[1])".StartsWith('| essai-donnees | données |')) (@($pre.lignes) -join "`n")
    $copiesS = @($etapesS | Where-Object { $_.Description -like 'copier copy*' })
    $codeS    = if ($copiesS.Count -eq 2) { $copiesS[0].Commande } else { '' }
    $donneesS = if ($copiesS.Count -eq 2) { $copiesS[1].Commande } else { '' }
    Verifier 'serveur : le code porte nature=code et cible=serveur' ($codeS -match '--data nature=code ' -and $codeS -match '--data cible=serveur ' -and $codeS -match '--data port_app=3000 ' -and $codeS -match '--data chemin_sante=/api/sante ' -and $codeS -match '--data sauvegardes=true ' -and $codeS -notmatch 'domaine|bloc_ports|cle_|visibilite') $codeS
    Verifier 'serveur : les données portent cible_code=serveur, domaine, bloc_ports, les deux clés et fusion=session' ($donneesS -match '--data cible=donnees ' -and $donneesS -match '--data cible_code=serveur ' -and $donneesS -match '--data domaine=exemple\.org ' -and $donneesS -match '--data sous_domaine=essai ' -and $donneesS -match '--data bloc_ports=4330 ' -and $donneesS.Contains("--data cle_serveur=$cleTest1 ") -and $donneesS.Contains("--data cle_hors_ligne=$cleTest2 ") -and $donneesS -match '--data fusion=session ' -and $donneesS -notmatch 'port_app|chemin_sante|sauvegardes|nature') $donneesS
    $reglesS = @($etapesS | Where-Object { $_.Description -like 'règle de protection*' })
    Verifier 'serveur : la règle de protection pour le code public, sans objet pour les données' ($reglesS.Count -eq 2 -and $reglesS[0].Commande -match 'repos/EdouardZemb/essai/rulesets' -and $reglesS[1].Description -match 'sans objet') (($reglesS | ForEach-Object { "$($_.Description) > $($_.Commande)" }) -join "`n")
    $lignesS = @($etapesS | Where-Object { $_.Description -like "ligne d'index*" })
    Verifier 'serveur : deux lignes d''index, la seconde de type données' ($lignesS.Count -eq 2 -and $lignesS[0].Commande.Contains('| essai | code |') -and $lignesS[1].Commande.Contains('| essai-donnees | données |') -and $lignesS[1].Commande.Contains('EdouardZemb/essai-donnees (privé)')) (($lignesS | ForEach-Object { $_.Commande }) -join "`n")
    $ghFaux = @($etapesS | Where-Object { ($_.GitHub -eq $true) -ne [bool]($_.Description -match '^(gh repo create|réglages de fusion|secret MOTIFS_INTERDITS|premier envoi|règle de protection)') })
    Verifier 'serveur : GitHub vrai pour la création, la fusion, le secret, l''envoi et la règle, seulement' ($etapesS.Count -gt 0 -and $ghFaux.Count -eq 0) (($ghFaux | ForEach-Object { $_.Description }) -join "`n")
    $sansNom = @($etapesS | Select-Object -Skip 1 | Where-Object { $_.Description -notmatch '\((essai|essai-donnees)\) : ' })
    $deDonnees = @($etapesS | Where-Object { $_.Description -match '\(essai-donnees\) : ' })
    Verifier 'serveur : chaque description nomme son dépôt (dix pour les données)' ($etapesS.Count -gt 0 -and $sansNom.Count -eq 0 -and $deDonnees.Count -eq 10) (($sansNom | ForEach-Object { $_.Description }) -join "`n")
    $sansSauv = ''
    try {
        . $script -Nom 'essai' -Description 'Essai' -Version 'v0.7.0' -SansSauvegardes -BlocPorts 4330 @argsServeur
        $sansSauv = @(Get-Etapes | Where-Object { $_.Description -like 'copier copy*' })[0].Commande
    } catch { $sansSauv = "$_" }
    Verifier 'serveur -SansSauvegardes : sauvegardes=false' ($sansSauv -match '--data sauvegardes=false ') $sansSauv

    # -- les trois formes
    foreach ($forme in @(@{ Nom = 'aucune'; Etapes = $etapesA }, @{ Nom = 'aucune -Donnees'; Etapes = $etapesB }, @{ Nom = 'serveur'; Etapes = $etapesS })) {
        $liste = @($forme.Etapes)
        Verifier "$($forme.Nom) : chaque étape a Description, Commande, Action, Ctx et GitHub" ($liste.Count -gt 0 -and @($liste | Where-Object { $_.Description -and $_.Commande -and $_.Action -and ($_.Ctx -is [hashtable]) -and ($_.GitHub -is [bool]) }).Count -eq $liste.Count)
        $hors = @(Lire-HorsContexte $liste)
        Verifier "chaque variable lue par une action est dans le contexte ($($forme.Nom))" ($liste.Count -gt 0 -and $hors.Count -eq 0) ($hors -join ', ')
    }

    # -- les commandes affichées se collent telles quelles dans PowerShell (« Reste à faire »)
    Write-Host 'Commandes à coller'
    # PowerShell lit aussi ’ ‘ ‚ ‛ comme des apostrophes : écrites par leur code, pour que ce fichier
    # n'ait pas à les doubler lui-même.
    $typographiques = [string] [char] 0x2019 + [char] 0x2018 + [char] 0x201A + [char] 0x201B
    $descSpeciale = 'Un $HOME, une apostrophe inverse ` , l''apostrophe, l' + [char] 0x2019 + 'outil, ' + $typographiques + ' et des "guillemets"'
    $etapesC = @()
    try { . $script -Nom 'essai' -Description $descSpeciale -Version 'v0.7.0' -BlocPorts 4330 @argsServeur } catch { Write-Host "  point-source : $_" -ForegroundColor Red }
    try { $etapesC = @(Get-Etapes) } catch { Write-Host "  Get-Etapes : $_" -ForegroundColor Red }
    # Les préalables compris : leur commande se colle aussi, sans commentaire entre parenthèses.
    $malCollees = @()
    foreach ($e in @($etapesC | Where-Object { $_.Commande -ne '(aucune)' -and -not $_.Description.StartsWith("ligne d'index") })) {
        $lu = Lire-Commande $e.Commande
        if ($lu.Erreurs -or $lu.Doubles -or $lu.Parentheses) { $malCollees += "$($e.Description) > $($e.Commande)" }
    }
    Verifier 'chaque commande affichée se colle telle quelle (apostrophes simples, rien d''interpolé, aucune parenthèse)' ($etapesC.Count -eq 21 -and $malCollees.Count -eq 0) ($malCollees -join "`n")
    $erreurTypo = $null
    try { $erreurTypo = (Lire-Commande ('Write-Output ' + (Format-Argument ('l' + $typographiques + 'outil')))).Valeurs } catch { $erreurTypo = "$_" }
    Verifier 'Format-Argument : chaque apostrophe typographique est doublée, la valeur collée est entière' (@($erreurTypo).Count -eq 2 -and @($erreurTypo)[1] -ceq ('l' + $typographiques + 'outil')) (@($erreurTypo) -join ' | ')
    $descPassee = $descSpeciale -replace '"', '\"'
    $creationC = @($etapesC | Where-Object { $_.Description -like 'gh repo create*' }) | Select-Object -First 1
    $valeursGh = if ($creationC) { @((Lire-Commande $creationC.Commande).Valeurs) } else { @() }
    $iDesc = [array]::IndexOf($valeursGh, '--description')
    Verifier 'gh repo create : la description collée est celle que passe l''action' ($iDesc -ge 0 -and $valeursGh[$iDesc + 1] -ceq $descPassee) ($valeursGh -join ' | ')
    $copieC = @($etapesC | Where-Object { $_.Description -like 'copier copy*' }) | Select-Object -First 1
    $valeursCopier = if ($copieC) { @((Lire-Commande $copieC.Commande).Valeurs) } else { @() }
    $argsAction = if ($copieC) { @('copier') + @($copieC.Ctx.argsCopier) } else { @('?') }
    Verifier 'copier copy : la commande collée passe les arguments de l''action' ((($valeursCopier -join "`n") -ceq ($argsAction -join "`n")) -and $valeursCopier -ccontains "description=$descPassee") "collée : $($valeursCopier -join ' | ')`naction : $($argsAction -join ' | ')"
    $indexC = @($etapesC | Where-Object { $_.Description.StartsWith("ligne d'index") }) | Select-Object -First 1
    Verifier 'ligne d''index : la commande montre la ligne à ajouter, sans fonction du script' ($indexC -and $indexC.Commande -notmatch 'Add-LigneIndex' -and $indexC.Commande.Contains($indexC.Ctx.ligne)) "$($indexC.Commande)"

    # -- aucune : les paramètres de serveur sont refusés, -Cible serveur manque
    Write-Host 'Paramètres de serveur hors cible'
    $acceptes = @()
    foreach ($p in @(@{ Domaine = 'exemple.org' }, @{ CleServeur = $cleTest1 }, @{ CleHorsLigne = $cleTest2 }, @{ BlocPorts = 4330 },
                     @{ PortApp = 8080 }, @{ CheminSante = '/sante' }, @{ SansSauvegardes = $true })) {
        $nomP = @($p.Keys)[0]
        $refusP = $null
        try { . $script -Nom 'essai' -Description 'Essai' -Version 'v0.7.0' -Donnees @p; Assert-Parametres } catch { $refusP = $_.Exception.Message }
        if (-not ($refusP -and $refusP.Contains("-$nomP") -and $refusP.Contains('Ajouter -Cible serveur'))) { $acceptes += "-$nomP : $refusP" }
    }
    Verifier 'aucune : chaque paramètre de serveur est refusé (Ajouter -Cible serveur)' ($acceptes.Count -eq 0) ($acceptes -join "`n")

    # -- Assert-Index, sur des index factices
    Write-Host 'Assert-Index'
    $idxBon = Join-Path $racineFaux 'index-bon.md'
    $idxSans = Join-Path $racineFaux 'index-sans.md'
    [IO.File]::WriteAllText($idxBon, "# Dépôts`n`n| Projet | Type | Chemin |`n|---|---|---|`n| a | code | x |`n", [Text.UTF8Encoding]::new($false))
    [IO.File]::WriteAllText($idxSans, "# rien`n`n| A | B |`n|---|---|`n", [Text.UTF8Encoding]::new($false))
    $erreurBon = $null
    try { Assert-Index -Index $idxBon -Lignes @('| b | code | y |', '| b-donnees | données | z |') } catch { $erreurBon = "$_" }
    Verifier 'Assert-Index : un index avec l''en-tête et sans les lignes passe' ($null -eq $erreurBon) "$erreurBon"
    $erreurSans = $null
    try { Assert-Index -Index $idxSans -Lignes @('| b | code | y |') } catch { $erreurSans = "$_" }
    Verifier 'Assert-Index : sans en-tête, une erreur' ($erreurSans -match 'Projet \| Type \| Chemin') "$erreurSans"
    $erreurDeja = $null
    try { Assert-Index -Index $idxBon -Lignes @('| b | code | y |', '| a | code | autre |') } catch { $erreurDeja = "$_" }
    Verifier 'Assert-Index : une ligne déjà là, une erreur' ($erreurDeja -match '\| a \|') "$erreurDeja"

    # -- les refus, avant toute étape : dans un enfant, à blanc, sur le faux clone
    Write-Host 'Refus avant toute étape'
    $baseEnfant = @('-Nom', 'essai', '-Description', 'Essai', '-Version', 'v0.7.0', '-Cible', 'serveur',
                    '-RacineCode', (Join-Path $racineFaux 'code'), '-RacineServeur', $fauxServeur, '-ABlanc')
    foreach ($cas in @(
            @{ Nom = 'serveur sans -Domaine';      Args = @('-CleServeur', $cleTest1, '-CleHorsLigne', $cleTest2);                          Attendu = '-Domaine est obligatoire' },
            @{ Nom = 'serveur sans -CleServeur';   Args = @('-Domaine', 'exemple.org', '-CleHorsLigne', $cleTest2);                         Attendu = '-CleServeur est obligatoire' },
            @{ Nom = 'serveur sans -CleHorsLigne'; Args = @('-Domaine', 'exemple.org', '-CleServeur', $cleTest1);                           Attendu = '-CleHorsLigne est obligatoire' },
            @{ Nom = 'une clé mal formée';         Args = @('-Domaine', 'exemple.org', '-CleServeur', 'age1-pas-une-cle', '-CleHorsLigne', $cleTest2); Attendu = '-CleServeur mal form' },
            @{ Nom = 'un domaine mal formé';       Args = @('-Domaine', 'Exemple.ORG', '-CleServeur', $cleTest1, '-CleHorsLigne', $cleTest2); Attendu = 'un nom de domaine en minuscules' },
            @{ Nom = 'un -BlocPorts déjà pris';    Args = @('-Domaine', 'exemple.org', '-CleServeur', $cleTest1, '-CleHorsLigne', $cleTest2, '-BlocPorts', '4320'); Attendu = 'bloc de ports 4320' })) {
        $sortie = Lancer-Enfant ($baseEnfant + $cas.Args)
        Verifier "$($cas.Nom) : refus avant toute étape" (($sortie -replace '\s+', ' ') -match [regex]::Escape($cas.Attendu) -and $sortie -notmatch '\[1/\d+\]') $sortie
    }
    # Un code privé en cible serveur : la chaîne à deux dépôts suppose un dépôt de code public.
    $sortie = Lancer-Enfant ($baseEnfant + @('-Domaine', 'exemple.org', '-CleServeur', $cleTest1, '-CleHorsLigne', $cleTest2, '-Visibilite', 'prive'))
    Verifier 'serveur -Visibilite prive : refus avant toute étape (la chaîne suppose un code public)' (($sortie -replace '\s+', ' ') -match 'code public' -and $sortie -notmatch '\[1/\d+\]') $sortie
    $sortie = Lancer-Enfant @('-Nom', 'essai', '-Description', 'Essai', '-Version', 'v0.7.0', '-Domaine', 'exemple.org',
                              '-RacineCode', (Join-Path $racineFaux 'code'), '-ABlanc')
    Verifier 'aucune avec -Domaine : refus avant toute étape' (($sortie -replace '\s+', ' ') -match 'Ajouter -Cible serveur' -and $sortie -notmatch '\[1/\d+\]') $sortie
    # Le script passe nature, cible_code et les réponses de l'instance : v0.7.0 au moins.
    $sortie = Lancer-Enfant @('-Nom', 'essai', '-Description', 'Essai', '-Version', 'v0.6.0', '-RacineCode', (Join-Path $racineFaux 'code'), '-ABlanc')
    Verifier '-Version v0.6.0 : refus avant toute étape' (($sortie -replace '\s+', ' ') -match 'v0\.7\.0 ou plus' -and $sortie -notmatch '\[1/\d+\]') $sortie
    # Un nom que la déclaration de serveur refuserait, une fois les deux dépôts nés.
    $sortie = Lancer-Enfant @('-Nom', 'serveur-essai', '-Description', 'Essai', '-Version', 'v0.7.0', '-Cible', 'serveur', '-Domaine', 'exemple.org',
                              '-CleServeur', $cleTest1, '-CleHorsLigne', $cleTest2, '-RacineCode', (Join-Path $racineFaux 'code'), '-RacineServeur', $fauxServeur, '-ABlanc')
    Verifier 'serveur-essai en cible serveur : refus avant toute étape' (($sortie -replace '\s+', ' ') -match 'serveur-essai.{1,6}refus' -and $sortie -notmatch '\[1/\d+\]') $sortie

    # -- Assert-Version
    Write-Host 'Assert-Version'
    $versionsRefusees = @()
    foreach ($v in @('v0.7.0', 'v0.7.2', 'v0.10.0', 'v1.0.0', 'HEAD', '3b6a71a')) {
        try { Assert-Version $v } catch { $versionsRefusees += "$v : $($_.Exception.Message)" }
    }
    Verifier 'Assert-Version : v0.7.0 et après passent, une autre forme aussi (HEAD, un SHA)' ($versionsRefusees.Count -eq 0) ($versionsRefusees -join "`n")
    $versionsAcceptees = @()
    foreach ($v in @('v0.6.9', 'v0.2.0', 'v0.1.0')) {
        $refusV = $null
        try { Assert-Version $v } catch { $refusV = $_.Exception.Message }
        if (-not ($refusV -and $refusV.Contains('v0.7.0'))) { $versionsAcceptees += $v }
    }
    Verifier 'Assert-Version : avant v0.7.0, un refus qui dit v0.7.0' ($versionsAcceptees.Count -eq 0) ($versionsAcceptees -join ', ')

    # -- une session de Claude Code (CLAUDECODE posé) ne lance le script qu'à blanc
    # Le testeur ne lance jamais d'enfant sans -ABlanc, sauf ici : -Domaine hors cible serveur, un
    # index et une liste absents feraient refuser l'enfant avant toute étape, même sans ce garde.
    Write-Host 'Session de Claude Code'
    $claudeAvant = [Environment]::GetEnvironmentVariable('CLAUDECODE', 'Process')
    $argsSession = @('-Nom', 'essai', '-Description', 'Essai', '-Version', 'v0.7.0', '-Domaine', 'exemple.org',
                     '-RacineCode', (Join-Path $racineFaux 'code'), '-Index', (Join-Path $racineFaux 'index-absent.md'),
                     '-Motifs', (Join-Path $racineFaux 'motifs-absents.txt'))
    try {
        [Environment]::SetEnvironmentVariable('CLAUDECODE', '1', 'Process')
        $sortieReelle = Lancer-Enfant $argsSession
        $sortieABlanc = Lancer-Enfant ($argsSession + '-ABlanc')
    } finally {
        [Environment]::SetEnvironmentVariable('CLAUDECODE', $claudeAvant, 'Process')
    }
    Verifier 'CLAUDECODE sans -ABlanc : refus avant toute étape, le lancement réel est à Edouard' (($sortieReelle -replace '\s+', ' ') -match 'lancement r.el est . Edouard' -and $sortieReelle -notmatch 'Ajouter -Cible serveur' -and $sortieReelle -notmatch '\[1/\d+\]') $sortieReelle
    Verifier 'CLAUDECODE avec -ABlanc : le garde laisse passer (refus plus loin, par les paramètres)' (($sortieABlanc -replace '\s+', ' ') -match 'Ajouter -Cible serveur' -and $sortieABlanc -notmatch 'lancement r.el') $sortieABlanc

    # -- Get-BlocLibre, sur le faux clone
    Write-Host 'Get-BlocLibre'
    $blocLibre = $null
    try { $blocLibre = Get-BlocLibre $fauxServeur } catch { $blocLibre = "$_" }
    Verifier 'Get-BlocLibre : 4310 et 4320 pris donnent 4330' ($blocLibre -is [int] -and $blocLibre -eq 4330) "$blocLibre"
    $erreurPlein = $null
    try { $null = Get-BlocLibre $fauxPlein } catch { $erreurPlein = $_ }
    Verifier 'Get-BlocLibre : tout pris, une erreur' ($null -ne $erreurPlein -and "$erreurPlein" -match '4990') "$erreurPlein"
    $erreurAbsent = $null
    try { $null = Get-BlocLibre (Join-Path $racineFaux 'absent') } catch { $erreurAbsent = $_ }
    Verifier 'Get-BlocLibre : un clone illisible, une erreur' ($null -ne $erreurAbsent -and "$erreurAbsent" -match 'serveur') "$erreurAbsent"

    # -- les blocs et les noms pris : origin/main après un fetch, l'arbre de travail, les voisins
    # Un clone en retard d'une déclaration fusionnée (c-long, 4330), une déclaration en cours dans
    # son arbre de travail (d, 4350), un dépôt de données voisin né mais pas encore déclaré (4340).
    Write-Host 'Blocs et noms pris'
    $racineVoisins = Join-Path $racineFaux 'voisins'
    $fauxRetard = New-FauxServeur -Racine $racineVoisins -Nom 'serveur' -Projets @(@{ Nom = 'a'; Bloc = 4310 }, @{ Nom = 'b'; Bloc = 4320 })
    $fauxHorsLigne = Join-Path $racineVoisins 'hors-ligne'
    Git-Essai @('clone', '--quiet', (Join-Path $racineVoisins 'serveur.git'), $fauxHorsLigne)
    $poussoir = Join-Path $racineVoisins 'poussoir'
    Git-Essai @('clone', '--quiet', (Join-Path $racineVoisins 'serveur.git'), $poussoir)
    [IO.File]::WriteAllText((Join-Path $poussoir 'projets\c-long.env'), "NOM=c-long`nBLOC_PORTS=4330`n")
    Git-Essai @('-C', $poussoir, 'add', '-A')
    Git-Essai @('-C', $poussoir, 'commit', '--quiet', '-m', 'c-long')
    Git-Essai @('-C', $poussoir, 'push', '--quiet', 'origin', 'main')
    [IO.File]::WriteAllText((Join-Path $fauxRetard 'projets\d.env'), "NOM=d`nBLOC_PORTS=4350`n")
    New-Item -ItemType Directory -Path (Join-Path $racineVoisins 'e-donnees') -Force | Out-Null
    [IO.File]::WriteAllText((Join-Path $racineVoisins 'e-donnees\.copier-answers.yml'), "cible: donnees`ncible_code: serveur`nbloc_ports: 4340`nnom: e-donnees`n")
    # Sans réseau : l'origine du clone est introuvable, son origin/main est celle de son clonage.
    Git-Essai @('-C', $fauxHorsLigne, 'remote', 'set-url', 'origin', (Join-Path $racineVoisins 'absente.git'))

    $flux = @()
    try { $flux = @(Get-BlocLibre $fauxRetard 6>&1) } catch { $flux = @("$_") }
    $blocRetard = @($flux | Where-Object { $_ -is [int] })
    Verifier 'Get-BlocLibre : les blocs de origin/main (après un fetch), de l''arbre de travail et des données voisines sont pris (4360)' ($blocRetard.Count -eq 1 -and $blocRetard[0] -eq 4360) (@($flux | ForEach-Object { "$_" }) -join "`n")
    Verifier 'le fetch ne touche pas l''arbre de travail du clone (témoin)' (-not (Test-Path -LiteralPath (Join-Path $fauxRetard 'projets\c-long.env')))
    foreach ($cas in @(@{ Bloc = 4330; Quoi = 'déclaré sur GitHub seulement' }, @{ Bloc = 4340; Quoi = 'd''un dépôt de données voisin' }, @{ Bloc = 4350; Quoi = 'déclaré dans l''arbre de travail seulement' })) {
        $refusB = $null
        try { Assert-BlocLibre -RacineServeur $fauxRetard -Bloc $cas.Bloc } catch { $refusB = $_.Exception.Message }
        Verifier "Assert-BlocLibre : un bloc $($cas.Quoi) est refusé ($($cas.Bloc))" ($refusB -and $refusB.Contains("$($cas.Bloc)")) "$refusB"
    }
    $flux = @()
    try { $flux = @(Get-BlocLibre $fauxHorsLigne 6>&1) } catch { $flux = @("$_") }
    $blocHorsLigne = @($flux | Where-Object { $_ -is [int] })
    $texteHorsLigne = (@($flux | Where-Object { $_ -isnot [int] } | ForEach-Object { "$_" }) -join "`n")
    Verifier 'fetch impossible : un avertissement, et l''origin/main du dernier fetch est lue (4330)' ($blocHorsLigne.Count -eq 1 -and $blocHorsLigne[0] -eq 4330 -and $texteHorsLigne -match 'Avertissement' -and $texteHorsLigne -match 'fetch') (@($flux | ForEach-Object { "$_" }) -join "`n")

    # Les noms que la déclaration de serveur refuserait (sonde/projets.py) : serveur et serveur-…,
    # un projet déjà déclaré, un préfixe ou un prolongement d'un projet déclaré, suivi d'un tiret.
    $nomsAcceptes = @()
    foreach ($cas in @(@{ Nom = 'serveur'; Quoi = 'serveur' }, @{ Nom = 'serveur-x'; Quoi = 'serveur-' }, @{ Nom = 'b'; Quoi = 'b' },
                       @{ Nom = 'a-mobile'; Quoi = 'a' }, @{ Nom = 'c'; Quoi = 'c-long' }, @{ Nom = 'd-x'; Quoi = 'd' })) {
        $refusN = $null
        try { Assert-NomServeur -Nom $cas.Nom -RacineServeur $fauxRetard } catch { $refusN = $_.Exception.Message }
        if (-not ($refusN -and $refusN.Contains($cas.Nom) -and $refusN.Contains($cas.Quoi))) { $nomsAcceptes += "$($cas.Nom) : $refusN" }
    }
    Verifier 'Assert-NomServeur : serveur, serveur-x, un projet déclaré, un préfixe (sur GitHub seulement) ou un prolongement sont refusés' ($nomsAcceptes.Count -eq 0) ($nomsAcceptes -join "`n")
    $refusCc = $null
    try { Assert-NomServeur -Nom 'cc' -RacineServeur $fauxRetard } catch { $refusCc = $_.Exception.Message }
    Verifier 'Assert-NomServeur : un nom sans chevauchement passe (cc)' ($null -eq $refusCc) "$refusCc"

    # -- Invoke-Etapes, sur de fausses étapes
    Write-Host 'Invoke-Etapes'
    $script:troisJouee = $false
    $fausses = @(
        [pscustomobject]@{ Description = 'fausse un';    Commande = 'commande-un';    Action = { };                             Ctx = @{}; GitHub = $true },
        [pscustomobject]@{ Description = 'fausse deux';  Commande = 'commande-deux';  Action = { throw 'boum' };                Ctx = @{}; GitHub = $true },
        [pscustomobject]@{ Description = 'fausse trois'; Commande = 'commande-trois'; Action = { $script:troisJouee = $true }; Ctx = @{}; GitHub = $false })
    $flux = @()
    try { $flux = @(Invoke-Etapes -Etapes $fausses 6>&1) } catch { $flux = @("$_") }
    $codeInv  = @($flux | Where-Object { $_ -is [int] })
    $texteInv = (@($flux | Where-Object { $_ -isnot [int] } | ForEach-Object { "$_" }) -join "`n")
    Verifier 'Invoke-Etapes : un échec affiche les commandes restantes' ($texteInv.Contains('Reste à faire') -and $texteInv.Contains('commande-trois') -and $texteInv.Contains('Fait :') -and $texteInv.Contains('fausse un')) $texteInv
    Verifier 'Invoke-Etapes : l''échec dit que ses commandes sont pour PowerShell, jamais pour !' ($texteInv.Contains('écrites pour PowerShell') -and $texteInv.Contains("jamais par '!'")) $texteInv
    Verifier 'Invoke-Etapes : l''échec rend 1 et arrête tout' ($codeInv.Count -eq 1 -and $codeInv[0] -eq 1 -and -not $script:troisJouee) "code $($codeInv -join ',') ; trois jouée : $script:troisJouee"
    $locales = @(
        [pscustomobject]@{ Description = 'locale'; Commande = 'commande-locale'; Action = { throw 'boum' }; Ctx = @{}; GitHub = $false },
        [pscustomobject]@{ Description = 'distante'; Commande = 'commande-distante'; Action = { }; Ctx = @{}; GitHub = $true })
    $flux = @()
    try { $flux = @(Invoke-Etapes -Etapes $locales 6>&1) } catch { $flux = @("$_") }
    $texteInv = (@($flux | Where-Object { $_ -isnot [int] } | ForEach-Object { "$_" }) -join "`n")
    Verifier 'Invoke-Etapes : un échec avant toute étape GitHub n''affiche pas de reste' ($texteInv.Contains('ECHEC') -and -not $texteInv.Contains('Reste à faire')) $texteInv
    # Un échec local après un rendu : les dossiers rendus restent, et une relance les refuserait aux
    # préalables. La sortie les nomme, avec la commande qui les supprime.
    $renduA = Join-Path $racineFaux 'rendu-a'
    $renduB = Join-Path $racineFaux 'rendu-b'
    $apresRendu = @(
        [pscustomobject]@{ Description = 'préalables'; Commande = 'commande-pre'; Action = { }; Ctx = @{ chemins = @($renduA, $renduB) }; GitHub = $false },
        [pscustomobject]@{ Description = 'rendu a'; Commande = 'commande-a'; Action = { New-Item -ItemType Directory -Path $script:Ctx.chemin -Force | Out-Null }; Ctx = @{ chemin = $renduA }; GitHub = $false },
        [pscustomobject]@{ Description = 'rendu b'; Commande = 'commande-b'; Action = { New-Item -ItemType Directory -Path $script:Ctx.chemin -Force | Out-Null; throw 'boum' }; Ctx = @{ chemin = $renduB }; GitHub = $false },
        [pscustomobject]@{ Description = 'distante'; Commande = 'commande-distante'; Action = { }; Ctx = @{ chemin = $renduA }; GitHub = $true })
    $flux = @()
    try { $flux = @(Invoke-Etapes -Etapes $apresRendu 6>&1) } catch { $flux = @("$_") }
    $texteInv = (@($flux | Where-Object { $_ -isnot [int] } | ForEach-Object { "$_" }) -join "`n")
    $suppressions = @($renduA, $renduB | ForEach-Object { "Remove-Item -LiteralPath $(Format-Argument $_) -Recurse -Force" })
    Verifier 'Invoke-Etapes : un échec local nomme les dossiers rendus, et la commande qui supprime chacun' ($texteInv.Contains($suppressions[0]) -and $texteInv.Contains($suppressions[1]) -and $texteInv.Contains("Rien n'est sur GitHub") -and $texteInv.Contains('relancer') -and -not $texteInv.Contains('Reste à faire')) $texteInv
    # Un refus des préalables : le dossier qui existait avant le lancement n'est pas à supprimer.
    $refusPrealables = @(
        [pscustomobject]@{ Description = 'préalables'; Commande = 'commande-pre'; Action = { throw 'Le dossier cible existe déjà' }; Ctx = @{ chemins = @($renduA) }; GitHub = $false })
    $flux = @()
    try { $flux = @(Invoke-Etapes -Etapes $refusPrealables 6>&1) } catch { $flux = @("$_") }
    $texteInv = (@($flux | Where-Object { $_ -isnot [int] } | ForEach-Object { "$_" }) -join "`n")
    Verifier 'Invoke-Etapes : un refus des préalables ne fait supprimer aucun dossier' ($texteInv.Contains('ECHEC') -and (Test-Path -LiteralPath $renduA) -and -not $texteInv.Contains('Remove-Item')) $texteInv

    # -- rendu réel, cible serveur : le local des deux dépôts (rendu, git init, premier commit, avec
    # les hooks du projet rendu), dans un dossier temporaire ; aucune étape GitHub n'est jouée.
    # Le script passe nature (v0.6.0) et les réponses du dépôt de données d'un projet serveur
    # (v0.7.0) : sans -SansPoste, on rend v0.7.0, la première version qui les a, du modèle sur
    # GitHub ; un -SourceModele local rend sa tête.
    $versionRenduServeur = if ($versionTest) { $versionTest } else { 'v0.7.0' }
    Write-Host "Rendu serveur (le local seulement, modèle $versionRenduServeur, dossier temporaire)"
    $racineRenduServeur = Join-Path $racineFaux 'rendu'
    # Une liste privée d'essai, hors du chemin par défaut : elle refuse la description du code. Une
    # autre liste dans MOTIFS_INTERDITS : la porte du premier commit doit lire celle de -Motifs.
    $motifsEssai = Join-Path $racineFaux 'motifs-essai.txt'
    [IO.File]::WriteAllText($motifsEssai, "# liste d'essai`ntémoinprivé`n", [Text.UTF8Encoding]::new($false))
    $envRendu = [ordered]@{ GIT_AUTHOR_NAME = 'Essai'; GIT_AUTHOR_EMAIL = 'essai@example.com'; GIT_COMMITTER_NAME = 'Essai'; GIT_COMMITTER_EMAIL = 'essai@example.com'; MOTIFS_INTERDITS = 'sentinelle-du-testeur' }
    $envAvant = @{}
    foreach ($k in $envRendu.Keys) { $envAvant[$k] = [Environment]::GetEnvironmentVariable($k, 'Process') }
    $erreurRendu = $null; $texteRefus = ''; $codeRefus = @(); $sentinelleApresRefus = $null; $erreurCommits = $null
    $etapesLocales = @()
    try {
        foreach ($k in $envRendu.Keys) { [Environment]::SetEnvironmentVariable($k, $envRendu[$k], 'Process') }
        . $script -Nom 'essai' -Description 'Essai du Témoinprivé' -Version $versionRenduServeur -SourceModele $sourceTest -RacineCode $racineRenduServeur -Motifs $motifsEssai @argsServeur
        Assert-Parametres
        $etapesR = @(Get-Etapes)
        $dernierLocal = Indice $etapesR 'premier commit' -Dernier
        if ($dernierLocal -gt 0) { $etapesLocales = @($etapesR[1..$dernierLocal]) }
        # Garde-fou du test : six étapes locales, aucune sur GitHub.
        if ($etapesLocales.Count -ne 6 -or @($etapesLocales | Where-Object { $_.GitHub }).Count) { throw "étapes locales inattendues : $(@($etapesLocales | ForEach-Object { $_.Description }) -join ' / ')" }
        $flux = @(Invoke-Etapes -Etapes $etapesLocales 6>&1)
        $codeRefus  = @($flux | Where-Object { $_ -is [int] })
        $texteRefus = (@($flux | Where-Object { $_ -isnot [int] } | ForEach-Object { "$_" }) -join "`n")
        $sentinelleApresRefus = [Environment]::GetEnvironmentVariable('MOTIFS_INTERDITS', 'Process')
    } catch { $erreurRendu = $_.Exception.Message }
    $dossierCode    = "$script:Chemin"
    $dossierDonnees = "$script:CheminDonnees"
    Verifier 'rendu serveur : la porte du premier commit lit la liste de -Motifs, hors du chemin par défaut (refus)' ($codeRefus.Count -eq 1 -and $codeRefus[0] -eq 1 -and $texteRefus.Contains('ECHEC') -and $texteRefus.Contains('premier commit (essai)')) "$erreurRendu`n$texteRefus"
    Verifier 'rendu serveur : MOTIFS_INTERDITS est rendue telle quelle après le premier commit' ($sentinelleApresRefus -ceq 'sentinelle-du-testeur') "$sentinelleApresRefus"
    $suppressionsR = @($dossierCode, $dossierDonnees | ForEach-Object { "Remove-Item -LiteralPath $(Format-Argument $_) -Recurse -Force" })
    Verifier 'rendu serveur : l''échec local nomme les deux dossiers rendus, à supprimer avant de relancer' ($texteRefus.Contains($suppressionsR[0]) -and $texteRefus.Contains($suppressionsR[1]) -and $texteRefus.Contains("Rien n'est sur GitHub")) $texteRefus
    # La liste corrigée, le premier commit des deux dépôts passe : les modes y sont ceux du modèle.
    try {
        [IO.File]::WriteAllText($motifsEssai, "# liste d'essai`nmotif-temoin-absent`n", [Text.UTF8Encoding]::new($false))
        $premier = Indice $etapesLocales 'premier commit'
        if ($premier -lt 0) { throw 'premier commit introuvable' }
        foreach ($e in @($etapesLocales[$premier..($etapesLocales.Count - 1)])) {
            $script:Ctx = $e.Ctx
            $null = & $e.Action
        }
    } catch { $erreurCommits = $_.Exception.Message }
    Verifier 'rendu serveur : avec une liste qui ne refuse rien, le premier commit des deux dépôts passe' ($null -eq $erreurCommits) "$erreurCommits"
    $modes = @{}
    foreach ($d in @($dossierCode, $dossierDonnees)) {
        $modes[$d] = @()
        if ($d -and (Test-Path -LiteralPath (Join-Path $d '.git'))) {
            $modes[$d] = @(& git -C $d ls-files -s | Where-Object { $_ -match '^100755 ' } | ForEach-Object { ($_ -split "`t", 2)[1] } | Sort-Object)
        }
    }
    $attendusCode = @(); $attendusDonnees = @()
    try { $attendusCode = @(Get-Executables -Cible serveur -Sauvegardes $true | Sort-Object); $attendusDonnees = @(Get-Executables -Cible donnees -Sauvegardes $false | Sort-Object) } catch { }
    Verifier 'rendu serveur : le code enregistre en 100755 les chemins que le modèle y porte' ($attendusCode.Count -gt 3 -and (($modes[$dossierCode] -join "`n") -ceq ($attendusCode -join "`n"))) "obtenus : $($modes[$dossierCode] -join ', ')`nattendus : $($attendusCode -join ', ')"
    Verifier 'rendu serveur : les données n''enregistrent en 100755 que les hooks' (($modes[$dossierDonnees] -join "`n") -ceq ($attendusDonnees -join "`n") -and $attendusDonnees.Count -eq 3) "obtenus : $($modes[$dossierDonnees] -join ', ')"
    foreach ($k in $envAvant.Keys) { [Environment]::SetEnvironmentVariable($k, $envAvant[$k], 'Process') }
    $erreurVide = $null
    $motifsVide = Join-Path $racineFaux 'motifs-vide.txt'
    [IO.File]::WriteAllText($motifsVide, " `n", [Text.UTF8Encoding]::new($false))
    try { $null = Invoke-PremierCommit -Chemin $dossierCode -Message 'chore: essai' -Motifs $motifsVide } catch { $erreurVide = $_.Exception.Message }
    Verifier 'Invoke-PremierCommit : une liste vide est refusée (la porte en lirait une autre)' ($erreurVide -match 'vide') "$erreurVide"
    $reponsesCode    = if ($dossierCode)    { Join-Path $dossierCode '.copier-answers.yml' } else { '' }
    $reponsesDonnees = if ($dossierDonnees) { Join-Path $dossierDonnees '.copier-answers.yml' } else { '' }
    $texteCode    = if ($reponsesCode -and (Test-Path -LiteralPath $reponsesCode)) { [IO.File]::ReadAllText($reponsesCode) } else { '' }
    $texteDonnees = if ($reponsesDonnees -and (Test-Path -LiteralPath $reponsesDonnees)) { [IO.File]::ReadAllText($reponsesDonnees) } else { '' }
    Verifier 'rendu serveur : le code dit nature: code, cible: serveur, et n''a pas domaine' ($texteCode -match '(?m)^nature: code\s*$' -and $texteCode -match '(?m)^cible: serveur\s*$' -and $texteCode -notmatch '(?m)^domaine:') "$erreurRendu`n$texteCode"
    Verifier 'rendu serveur : les données disent cible: donnees, cible_code: serveur, bloc_ports: 4330, domaine: exemple.org' ($texteDonnees -match '(?m)^cible: donnees\s*$' -and $texteDonnees -match '(?m)^cible_code: serveur\s*$' -and $texteDonnees -match '(?m)^bloc_ports: 4330\s*$' -and $texteDonnees -match '(?m)^domaine: exemple\.org\s*$') "$erreurRendu`n$texteDonnees"
    Verifier 'rendu serveur : les données ont env/prod.env' ($dossierDonnees -and (Test-Path -LiteralPath (Join-Path $dossierDonnees 'env\prod.env'))) "$erreurRendu"
} finally {
    if (Test-Path -LiteralPath $racineFaux) { Remove-Item -LiteralPath $racineFaux -Recurse -Force -ErrorAction SilentlyContinue }
}

# ------------------------------------------------------------ rendu réel de la fusion
# Seule l'étape « copier copy » est exécutée, dans un dossier temporaire ; rien ne part sur GitHub.
# Le script refuse une version antérieure à v0.7.0 : on rend v0.7.0, comme pour la cible serveur.
$versionRendu = if ($versionTest) { $versionTest } else { 'v0.7.0' }
Write-Host "Rendu de la fusion (copier copy seul, modèle $versionRendu, dossier temporaire)"
$racineRendu = Join-Path ([IO.Path]::GetTempPath()) ("rendu-fusion-{0}" -f [guid]::NewGuid())
try {
    foreach ($cas in @(@{ Nom = 'essai-fusion-edouard'; Args = @{ Fusion = 'edouard' }; Attendu = 'edouard' },
                       @{ Nom = 'essai-fusion-defaut';  Args = @{};                    Attendu = 'session' })) {
        $argsCas = $cas.Args
        . $script -Nom $cas.Nom -Description 'Essai' -Version $versionRendu -SourceModele $sourceTest -RacineCode $racineRendu @argsCas
        $etapesRendu = @(Get-Etapes)
        $erreurRendu = $null
        try { $script:Ctx = $etapesRendu[1].Ctx; $null = & $etapesRendu[1].Action } catch { $erreurRendu = $_.Exception.Message }
        $reponses = Join-Path $script:Chemin '.copier-answers.yml'
        $texteRendu = if (Test-Path -LiteralPath $reponses) { [IO.File]::ReadAllText($reponses) } else { '' }
        Verifier "rendu $($cas.Nom) : .copier-answers.yml porte fusion: $($cas.Attendu)" ($texteRendu -match "(?m)^fusion: $($cas.Attendu)\s*$") "$erreurRendu`n$texteRendu"
    }
} finally {
    if (Test-Path -LiteralPath $racineRendu) { Remove-Item -LiteralPath $racineRendu -Recurse -Force -ErrorAction SilentlyContinue }
}

# ------------------------------------------------------------ le lancement réel demande Edouard
# Tout tourne sur des doubles, sans réseau ni identifiant réel : un faux gh en tête du PATH, qui
# note chaque appel dans un témoin, ne lit jamais son entrée et n'affiche rien ; le modèle rendu
# depuis un dossier local, vérifié avant tout lancement ; git sous une configuration d'essai, sans
# celle du poste ni celle du système, et sans autre transport que les dossiers locaux ; pour dépôts
# distants, des dépôts git nus du dossier temporaire, que le faux gh crée à « repo create ». Les
# vérifications ne gardent de la sortie du script que les champs qu'elles attendent : un échec
# n'affiche jamais cette sortie. De chaque enfant, elles relèvent aussi le code de sortie.
Write-Host 'Lancement réel (sur doubles : faux gh, source locale, dépôts distants locaux)'
$racineReel   = Join-Path ([IO.Path]::GetTempPath()) ("reel-{0}" -f ([guid]::NewGuid().ToString('N').Substring(0, 8)))
$fauxGh       = Join-Path $racineReel 'faux-gh'
$temoinGh     = Join-Path $fauxGh 'appels'
$distantsReel = Join-Path $fauxGh 'distants'
$codeReel     = Join-Path $racineReel 'code'
$indexEssai   = Join-Path $racineReel 'index.md'
$motifsReel   = Join-Path $racineReel 'motifs.txt'
$gitEssai     = Join-Path $racineReel 'gitconfig-essai'

function Resolve-SourceLocale([string] $Source) {
    # Le dossier local d'un modèle, résolu, ou $null : ni adresse (gh:, https://, file://, git@…),
    # ni partage du réseau, ni dossier absent, ni dossier sans copier.yml. Une adresse est écartée
    # sur son texte, avant toute lecture : aucune requête ne part.
    if (-not $Source) { return $null }
    if ($Source -match '^[A-Za-z][A-Za-z0-9+.-]+:' -or $Source -match '^[^\\/:]+@' -or $Source -match '^[\\/]{2}') { return $null }
    try { $chemin = (Resolve-Path -LiteralPath $Source -ErrorAction Stop).ProviderPath } catch { return $null }
    if (-not (Test-Path -LiteralPath (Join-Path $chemin 'copier.yml') -PathType Leaf)) { return $null }
    return $chemin
}

# Une source locale, toujours : le dépôt donné par -SourceModele, ou le clone qui porte ce testeur.
$sourceDonnee = Resolve-SourceLocale $sourceTest
$sourceReel   = if ($sourceDonnee) { $sourceDonnee } else { Resolve-SourceLocale (Split-Path -Parent $ici) }
$versionReel  = if ($versionTest -and $sourceDonnee) { $versionTest } else { 'HEAD' }
$texteIndex   = "# Dépôts`n`n| Projet | Type | Chemin |`n|---|---|---|`n| a | code | x |`n"
$variablesCodexEssai = @('CODEX_THREAD_ID', 'CODEX_SESSION_ID', 'CODEX_TOOL_CALL_ID', 'CODEX_SANDBOX', 'CODEX_SANDBOX_NETWORK_DISABLED')
# L'environnement du banc : l'identité des commits d'essai ; aucune marque de session ; la
# configuration de git remplacée par un fichier d'essai, celle du système écartée, les transports
# réduits aux dossiers locaux, aucune question posée ; aucun identifiant de gh.
$envReel = [ordered]@{
    GIT_AUTHOR_NAME = 'Essai'; GIT_AUTHOR_EMAIL = 'essai@example.com'; GIT_COMMITTER_NAME = 'Essai'; GIT_COMMITTER_EMAIL = 'essai@example.com'
    CLAUDECODE = $null
    GIT_CONFIG_GLOBAL = $gitEssai; GIT_CONFIG_NOSYSTEM = '1'; GIT_ALLOW_PROTOCOL = 'file'; GIT_TERMINAL_PROMPT = '0'
    GH_TOKEN = $null; GITHUB_TOKEN = $null; GH_ENTERPRISE_TOKEN = $null; GITHUB_ENTERPRISE_TOKEN = $null; GH_HOST = $null; GH_CONFIG_DIR = $null
}
foreach ($v in $variablesCodexEssai) { $envReel[$v] = $null }
$envReelAvant = @{}
foreach ($k in $envReel.Keys) { $envReelAvant[$k] = [Environment]::GetEnvironmentVariable($k, 'Process') }
$pathAvant = $env:PATH

function Lire-Temoin {
    # Les appels reçus par le faux gh, un par ligne.
    if (Test-Path -LiteralPath $temoinGh) { return @([IO.File]::ReadAllLines($temoinGh)) }
    return @()
}

function Vider-Temoin {
    if (Test-Path -LiteralPath $temoinGh) { Remove-Item -LiteralPath $temoinGh -Force }
}

function Test-RienEcrit {
    # Ni dossier de code, ni dépôt distant, et l'index tel qu'il était.
    return (-not (Test-Path -LiteralPath $codeReel)) -and (-not (Test-Path -LiteralPath $distantsReel)) -and
        ([IO.File]::ReadAllText($indexEssai) -ceq $texteIndex)
}

# Une pseudo-console (ConPTY) : l'enfant y tient une vraie console, où le testeur tape. C'est
# l'entrée normale du script, celle d'Edouard, sans fenêtre ni clavier.
$sourcePseudoConsole = @'
using System;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading.Tasks;
using Microsoft.Win32.SafeHandles;

public static class PseudoConsoleEssai
{
    [StructLayout(LayoutKind.Sequential)]
    struct COORD { public short X; public short Y; }

    [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
    struct STARTUPINFO
    {
        public int cb; public string lpReserved; public string lpDesktop; public string lpTitle;
        public int dwX; public int dwY; public int dwXSize; public int dwYSize;
        public int dwXCountChars; public int dwYCountChars; public int dwFillAttribute; public int dwFlags;
        public short wShowWindow; public short cbReserved2;
        public IntPtr lpReserved2; public IntPtr hStdInput; public IntPtr hStdOutput; public IntPtr hStdError;
    }

    [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
    struct STARTUPINFOEX { public STARTUPINFO StartupInfo; public IntPtr lpAttributeList; }

    [StructLayout(LayoutKind.Sequential)]
    struct PROCESS_INFORMATION { public IntPtr hProcess; public IntPtr hThread; public int dwProcessId; public int dwThreadId; }

    [DllImport("kernel32.dll", SetLastError = true)]
    static extern bool CreatePipe(out SafeFileHandle hReadPipe, out SafeFileHandle hWritePipe, IntPtr lpPipeAttributes, int nSize);
    [DllImport("kernel32.dll", SetLastError = true)]
    static extern int CreatePseudoConsole(COORD size, SafeFileHandle hInput, SafeFileHandle hOutput, uint dwFlags, out IntPtr phPC);
    [DllImport("kernel32.dll")]
    static extern void ClosePseudoConsole(IntPtr hPC);
    [DllImport("kernel32.dll", SetLastError = true)]
    static extern bool InitializeProcThreadAttributeList(IntPtr lpAttributeList, int dwAttributeCount, int dwFlags, ref IntPtr lpSize);
    [DllImport("kernel32.dll", SetLastError = true)]
    static extern bool UpdateProcThreadAttribute(IntPtr lpAttributeList, uint dwFlags, IntPtr attribute, IntPtr lpValue, IntPtr cbSize, IntPtr lpPreviousValue, IntPtr lpReturnSize);
    [DllImport("kernel32.dll")]
    static extern void DeleteProcThreadAttributeList(IntPtr lpAttributeList);
    [DllImport("kernel32.dll", SetLastError = true, CharSet = CharSet.Unicode)]
    static extern bool CreateProcessW(string lpApplicationName, StringBuilder lpCommandLine, IntPtr lpProcessAttributes, IntPtr lpThreadAttributes, bool bInheritHandles, uint dwCreationFlags, IntPtr lpEnvironment, string lpCurrentDirectory, ref STARTUPINFOEX lpStartupInfo, out PROCESS_INFORMATION lpProcessInformation);
    [DllImport("kernel32.dll", SetLastError = true)]
    static extern uint WaitForSingleObject(IntPtr hHandle, uint dwMilliseconds);
    [DllImport("kernel32.dll", SetLastError = true)]
    static extern bool GetExitCodeProcess(IntPtr hProcess, out uint lpExitCode);
    [DllImport("kernel32.dll", SetLastError = true)]
    static extern bool TerminateProcess(IntPtr hProcess, uint uExitCode);
    [DllImport("kernel32.dll", SetLastError = true)]
    static extern bool CloseHandle(IntPtr hObject);

    // Lance `ligne` sous une pseudo-console, y tape `saisie`, attend la fin au plus `delaiMs`.
    // Rend le code de sortie (-1 : le delai est passe, l'enfant est arrete), et dans `sortie` ce
    // que la console a affiche.
    public static int Lancer(string ligne, string saisie, int delaiMs, out string sortie)
    {
        SafeFileHandle entreeLue, entreeEcrite, sortieLue, sortieEcrite;
        if (!CreatePipe(out entreeLue, out entreeEcrite, IntPtr.Zero, 0)) throw new InvalidOperationException("CreatePipe " + Marshal.GetLastWin32Error());
        if (!CreatePipe(out sortieLue, out sortieEcrite, IntPtr.Zero, 0)) throw new InvalidOperationException("CreatePipe " + Marshal.GetLastWin32Error());
        IntPtr console;
        COORD taille = new COORD { X = 500, Y = 60 };
        int hr = CreatePseudoConsole(taille, entreeLue, sortieEcrite, 0, out console);
        if (hr != 0) throw new InvalidOperationException("CreatePseudoConsole 0x" + hr.ToString("x"));
        entreeLue.Dispose();
        sortieEcrite.Dispose();

        IntPtr tailleListe = IntPtr.Zero;
        InitializeProcThreadAttributeList(IntPtr.Zero, 1, 0, ref tailleListe);
        IntPtr liste = Marshal.AllocHGlobal(tailleListe);
        PROCESS_INFORMATION pi = new PROCESS_INFORMATION();
        MemoryStream recu = new MemoryStream();
        FileStream lecteur = new FileStream(sortieLue, FileAccess.Read);
        Task lecture = Task.Run(() =>
        {
            byte[] tampon = new byte[4096];
            try { int n; while ((n = lecteur.Read(tampon, 0, tampon.Length)) > 0) { lock (recu) { recu.Write(tampon, 0, n); } } }
            catch (IOException) { }
            catch (ObjectDisposedException) { }
        });
        int code = -1;
        try
        {
            if (!InitializeProcThreadAttributeList(liste, 1, 0, ref tailleListe)) throw new InvalidOperationException("InitializeProcThreadAttributeList " + Marshal.GetLastWin32Error());
            // PROC_THREAD_ATTRIBUTE_PSEUDOCONSOLE
            if (!UpdateProcThreadAttribute(liste, 0, (IntPtr)0x00020016, console, (IntPtr)IntPtr.Size, IntPtr.Zero, IntPtr.Zero)) throw new InvalidOperationException("UpdateProcThreadAttribute " + Marshal.GetLastWin32Error());
            STARTUPINFOEX si = new STARTUPINFOEX();
            si.StartupInfo.cb = Marshal.SizeOf(typeof(STARTUPINFOEX));
            // STARTF_USESTDHANDLES, les trois poignees nulles : l'enfant prend celles de la
            // pseudo-console, et non les tubes dont le testeur herite.
            si.StartupInfo.dwFlags = 0x00000100;
            si.lpAttributeList = liste;
            // EXTENDED_STARTUPINFO_PRESENT
            if (!CreateProcessW(null, new StringBuilder(ligne), IntPtr.Zero, IntPtr.Zero, false, 0x00080000, IntPtr.Zero, null, ref si, out pi)) throw new InvalidOperationException("CreateProcess " + Marshal.GetLastWin32Error());
            using (FileStream clavier = new FileStream(entreeEcrite, FileAccess.Write))
            {
                if (!string.IsNullOrEmpty(saisie))
                {
                    byte[] octets = Encoding.UTF8.GetBytes(saisie);
                    clavier.Write(octets, 0, octets.Length);
                    clavier.Flush();
                }
                if (WaitForSingleObject(pi.hProcess, (uint)delaiMs) != 0) { TerminateProcess(pi.hProcess, 1); WaitForSingleObject(pi.hProcess, 5000); }
                else { uint lu; if (GetExitCodeProcess(pi.hProcess, out lu)) code = unchecked((int)lu); }
            }
        }
        finally
        {
            ClosePseudoConsole(console);
            lecture.Wait(10000);
            lecteur.Dispose();
            if (pi.hThread != IntPtr.Zero) CloseHandle(pi.hThread);
            if (pi.hProcess != IntPtr.Zero) CloseHandle(pi.hProcess);
            DeleteProcThreadAttributeList(liste);
            Marshal.FreeHGlobal(liste);
        }
        lock (recu) { sortie = Encoding.UTF8.GetString(recu.ToArray()); }
        return code;
    }
}
'@

function Lancer-SousConsole([string] $Ligne, [string] $Saisie, [int] $DelaiMs) {
    # `Ligne` sous une pseudo-console, où `Saisie` est tapée. Rend le code de sortie (-1 : l'enfant
    # attendait encore à la fin du délai) et la sortie, sans ses séquences d'écran.
    $brut = ''
    $code = [PseudoConsoleEssai]::Lancer($Ligne, $Saisie, $DelaiMs, [ref] $brut)
    $net = [regex]::Replace("$brut", "\x1b\][^\x07]*\x07|\x1b\[[0-9;?]*[ -/]*[@-~]", '')
    return [pscustomobject]@{ Code = $code; Sortie = $net }
}

function Lancer-Reel([string] $Mode, [string[]] $Arguments, [string] $Pose = '', [string] $Saisie = '', [int] $DelaiMs = 120000) {
    # Le script dans un PowerShell enfant. Les états où le lancement réel est refusé : « tube »
    # (l'entrée redirigée, qui porte le nom exact du projet), « noninteractive », « sans-console »
    # (un processus créé sans console), et « marque » (la variable d'une session, `Pose`, posée).
    # « console » : sous une pseudo-console, où `Saisie` est tapée. Rend le code de sortie, et la
    # sortie, où l'appelant ne cherche que ses champs.
    $base = @('-NoProfile', '-ExecutionPolicy', 'Bypass')
    $code = $null
    $ea = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    try {
        if ($Pose) { [Environment]::SetEnvironmentVariable($Pose, 'essai', 'Process') }
        switch ($Mode) {
            'tube'           { $sortie = 'essai-reel' | & powershell.exe @base -File $script @Arguments 2>&1 | Out-String; $code = $LASTEXITCODE }
            'noninteractive' { $sortie = & powershell.exe @base -NonInteractive -File $script @Arguments 2>&1 | Out-String; $code = $LASTEXITCODE }
            'sans-console'   {
                $info = New-Object System.Diagnostics.ProcessStartInfo
                $info.FileName = 'powershell.exe'
                $info.Arguments = (@($base + @('-File', $script) + $Arguments) | ForEach-Object { '"' + $_ + '"' }) -join ' '
                $info.UseShellExecute = $false
                $info.CreateNoWindow = $true
                $info.RedirectStandardOutput = $true
                $info.RedirectStandardError = $true
                $enfant = [System.Diagnostics.Process]::Start($info)
                $erreurs = $enfant.StandardError.ReadToEndAsync()
                $sortie = $enfant.StandardOutput.ReadToEnd()
                $enfant.WaitForExit()
                $sortie += $erreurs.Result
                $code = $enfant.ExitCode
            }
            'console'        {
                $ligne = 'powershell.exe ' + ((@($base + @('-File', $script) + $Arguments) | ForEach-Object { '"' + $_ + '"' }) -join ' ')
                $r = Lancer-SousConsole $ligne $Saisie $DelaiMs
                $sortie = $r.Sortie; $code = $r.Code
            }
            default          { $sortie = & powershell.exe @base -File $script @Arguments 2>&1 | Out-String; $code = $LASTEXITCODE }
        }
    } finally {
        if ($Pose) { [Environment]::SetEnvironmentVariable($Pose, $null, 'Process') }
        $ErrorActionPreference = $ea
    }
    return [pscustomobject]@{ Code = $code; Sortie = "$sortie" }
}

try {
    New-Item -ItemType Directory -Path $fauxGh -Force | Out-Null
    [IO.File]::WriteAllText($indexEssai, $texteIndex, [Text.UTF8Encoding]::new($false))
    [IO.File]::WriteAllText($motifsReel, "# liste d'essai`nmotif-temoin-absent`n", [Text.UTF8Encoding]::new($false))
    # Le faux gh : il note ses arguments, répond « absent » à « repo view » (« présent », tant que
    # le fichier `depot-existe` est à côté de lui), et, à « repo create », crée un dépôt git nu du
    # dossier temporaire, dont il fait l'origine du dossier rendu.
    $corpsFauxGh = @'
[IO.File]::AppendAllText((Join-Path $PSScriptRoot 'appels'), (($args -join ' ') + "`n"))
if ($args.Count -ge 2 -and $args[0] -eq 'repo' -and $args[1] -eq 'view') {
    if (Test-Path -LiteralPath (Join-Path $PSScriptRoot 'depot-existe')) { exit 0 }
    exit 1
}
if ($args.Count -ge 3 -and $args[0] -eq 'repo' -and $args[1] -eq 'create') {
    $source = $args[[array]::IndexOf($args, '--source') + 1]
    $nu = Join-Path $PSScriptRoot ('distants\' + ($args[2] -replace '/', '--') + '.git')
    & git init --quiet --bare $nu | Out-Null
    & git -C $source remote add origin $nu | Out-Null
}
exit 0
'@
    [IO.File]::WriteAllText((Join-Path $fauxGh 'faux-gh.ps1'), $corpsFauxGh, [Text.UTF8Encoding]::new($true))
    [IO.File]::WriteAllText((Join-Path $fauxGh 'gh.cmd'), "@echo off`r`npowershell.exe -NoProfile -ExecutionPolicy Bypass -File `"%~dp0faux-gh.ps1`" %*`r`nexit /b %errorlevel%`r`n", [Text.ASCIIEncoding]::new())
    # La configuration de git du banc : une marque, que les vérifications relisent, et la source
    # du modèle tenue pour sûre quel que soit son propriétaire.
    $sourceSure = if ($sourceReel) { "[safe]`n`tdirectory = $($sourceReel -replace '\\', '/')`n" } else { '' }
    [IO.File]::WriteAllText($gitEssai, "[essai]`n`tbanc = oui`n$sourceSure", [Text.UTF8Encoding]::new($false))
    foreach ($k in $envReel.Keys) { [Environment]::SetEnvironmentVariable($k, $envReel[$k], 'Process') }
    $env:PATH = "$fauxGh;$pathAvant"

    # -- le banc est isolé, avant tout lancement : la source est un dossier local, gh est le
    # double, git ne lit que la configuration d'essai et ne parle qu'aux dossiers locaux.
    foreach ($cas in @('gh:EdouardZemb/modele-projet', 'https://example.invalid/modele.git', 'ssh://example.invalid/modele.git',
                       'file:///C:/modele', 'git@example.invalid:modele.git', '\\example.invalid\partage\modele', '//example.invalid/partage/modele',
                       (Join-Path $racineReel 'absent'), $racineReel)) {
        $resolue = 'non lu'
        try { $resolue = Resolve-SourceLocale $cas } catch { $resolue = 'une exception' }
        Verifier "banc : la source « $($cas -replace [regex]::Escape($racineReel), '<essai>') » n'est pas un modèle local : refusée, sans requête" ($null -eq $resolue) "résolue : $resolue"
    }
    Verifier 'banc : la source du lancement est un dossier local, qui porte copier.yml' ([bool] $sourceReel -and [IO.Path]::IsPathRooted("$sourceReel") -and (Test-Path -LiteralPath (Join-Path "$sourceReel" 'copier.yml') -PathType Leaf)) ''
    $ghResolu = @(Get-Command gh -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1)
    $ghEstLeDouble = ($ghResolu.Count -eq 1 -and "$($ghResolu[0].Source)" -ieq (Join-Path $fauxGh 'gh.cmd'))
    Verifier 'banc : le gh que le PATH résout est le double' $ghEstLeDouble ''
    $ea = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    try {
        $portees = @(& git config --list --show-scope 2>$null)
        $marqueGit = "$(& git config --global --get essai.banc 2>$null)".Trim()
        $refusTransport = (& git ls-remote 'https://example.invalid/modele.git' 2>&1 | Out-String)
        $codeTransport = $LASTEXITCODE
    } finally { $ErrorActionPreference = $ea }
    $duSysteme = @($portees | Where-Object { "$_" -match '^system\s' })
    $globales  = @($portees | Where-Object { "$_" -match '^global\s' })
    $attenduesGlobales = if ($sourceSure) { 2 } else { 1 }
    Verifier 'banc : git ne lit que la configuration d''essai (ni celle du poste, ni celle du système)' ($marqueGit -ceq 'oui' -and $duSysteme.Count -eq 0 -and $globales.Count -eq $attenduesGlobales) "marque : $marqueGit ; du système : $($duSysteme.Count) ; globales : $($globales.Count)"
    Verifier 'banc : git refuse un transport hors des dossiers locaux, avant toute requête' ($codeTransport -ne 0 -and $refusTransport -match "'https'") "code : $codeTransport"
    $bancIsole = [bool] $sourceReel -and $ghEstLeDouble -and $marqueGit -ceq 'oui' -and $duSysteme.Count -eq 0 -and $codeTransport -ne 0
    if (-not $bancIsole) { throw 'le banc du lancement réel n''est pas isolé : rien n''est lancé.' }

    $argsReel = @('-Nom', 'essai-reel', '-Description', 'Essai du lancement', '-Version', $versionReel, '-SourceModele', $sourceReel,
                  '-RacineCode', $codeReel, '-Index', $indexEssai, '-Motifs', $motifsReel)
    $etatsRefuses = @(
        @{ Mode = 'tube';           Pose = '';                Nom = "l'entrée redirigée, le nom exact dans le tube"; Attendu = 'redirig' },
        @{ Mode = 'noninteractive'; Pose = '';                Nom = '-NonInteractive';                              Attendu = '-NonInteractive' },
        @{ Mode = 'sans-console';   Pose = '';                Nom = 'sans console';                                 Attendu = 'demande une console' },
        @{ Mode = 'marque';         Pose = 'CLAUDECODE';      Nom = 'CLAUDECODE posé';                              Attendu = 'Claude Code' },
        @{ Mode = 'marque';         Pose = 'CODEX_THREAD_ID'; Nom = 'CODEX_THREAD_ID posé';                         Attendu = 'Codex (CODEX_THREAD_ID)' })

    # -- à blanc, dans chacun de ces états : le script passe, et ne fait que lire. Ces lancements
    # établissent aussi que le faux gh note ses appels : sans cela, un témoin vide ne prouverait rien.
    foreach ($cas in $etatsRefuses) {
        Vider-Temoin
        $r = Lancer-Reel $cas.Mode ($argsReel + '-ABlanc') $cas.Pose
        $sortie = $r.Sortie
        $appels = @(Lire-Temoin)
        $autres = @($appels | Where-Object { $_ -ne 'auth status' -and $_ -ne 'repo view EdouardZemb/essai-reel' })
        $champs = "code : $($r.Code) ; terminé : $($sortie -match 'A blanc termin') ; étapes : $($sortie -match '\[1/\d+\]') ; appels : $($appels.Count), dont autres que des lectures : $($autres.Count) ; rien d'écrit : $(Test-RienEcrit)"
        Verifier "à blanc, $($cas.Nom) : le script passe (code 0), ne fait que lire, et rien n'est créé" ($r.Code -eq 0 -and $sortie -match 'A blanc termin' -and $sortie -match '\[1/\d+\]' -and $appels.Count -eq 2 -and $autres.Count -eq 0 -and (Test-RienEcrit)) $champs
    }

    # -- à blanc, un préalable en échec (le dépôt existe déjà, dit le faux gh) : l'échec d'une
    # étape sort par 1, par l'entrée normale du script, et le dit.
    Vider-Temoin
    $marqueExiste = Join-Path $fauxGh 'depot-existe'
    [IO.File]::WriteAllText($marqueExiste, '')
    try { $r = Lancer-Reel 'tube' ($argsReel + '-ABlanc') } finally { Remove-Item -LiteralPath $marqueExiste -Force }
    $sortie = $r.Sortie
    $appels = @(Lire-Temoin)
    $champs = "code : $($r.Code) ; échec dit : $($sortie -match 'ECHEC') ; terminé : $($sortie -match 'A blanc termin') ; appels : $($appels.Count) ; rien d'écrit : $(Test-RienEcrit)"
    Verifier 'à blanc, un préalable en échec (le dépôt existe déjà) : le script sort par 1, le dit, et rien n''est créé' ($r.Code -eq 1 -and $sortie -match 'ECHEC' -and $sortie -notmatch 'A blanc termin' -and $appels.Count -eq 2 -and (Test-RienEcrit)) $champs

    # -- le lancement réel, dans chacun de ces états, et sous chaque marque de Codex, seule : un
    # refus (code 1) avant toute étape.
    $autresMarques = @($variablesCodexEssai | Where-Object { $_ -ne 'CODEX_THREAD_ID' } |
        ForEach-Object { @{ Mode = 'marque'; Pose = $_; Nom = "$_ posé"; Attendu = "Codex ($_)" } })
    foreach ($cas in @($etatsRefuses + $autresMarques)) {
        Vider-Temoin
        $r = Lancer-Reel $cas.Mode $argsReel $cas.Pose
        $sortie = $r.Sortie
        $plat = $sortie -replace '\s+', ' '
        $appels = @(Lire-Temoin)
        $champs = "code : $($r.Code) ; refus : $($plat -match 'Refus') ; motif attendu : $($plat.Contains($cas.Attendu)) ; aucune étape : $($sortie -notmatch '\[1/\d+\]') ; appels : $($appels.Count) ; rien d'écrit : $(Test-RienEcrit)"
        Verifier "lancement réel, $($cas.Nom) : refus (code 1) avant toute étape, aucun appel à gh, rien d'écrit" ($r.Code -eq 1 -and $plat -match 'Refus' -and $plat.Contains($cas.Attendu) -and $sortie -notmatch '\[1/\d+\]' -and $appels.Count -eq 0 -and (Test-RienEcrit)) $champs
    }

    # -- un argument du projet n'est pas une option de PowerShell : une description qui commence
    # comme -NonInteractive ne fait pas dire au refus que l'option est posée.
    $argsDescription = @($argsReel)
    $argsDescription[[array]::IndexOf($argsDescription, '-Description') + 1] = '/noninteractive-documentation'
    Vider-Temoin
    $r = Lancer-Reel 'tube' $argsDescription
    $plat = $r.Sortie -replace '\s+', ' '
    Verifier 'lancement réel, une description « /noninteractive-documentation » : le refus ne nomme que l''entrée redirigée' ($r.Code -eq 1 -and $plat.Contains('redirig') -and -not $plat.Contains('-NonInteractive') -and @(Lire-Temoin).Count -eq 0 -and (Test-RienEcrit)) "code : $($r.Code) ; redirigée : $($plat.Contains('redirig')) ; -NonInteractive : $($plat.Contains('-NonInteractive'))"

    # -- la confirmation, ses lectures du processus : chaque marque est lue, seule, par le lecteur
    # réel de l'environnement ; -NonInteractive ne se lit que parmi les options de l'hôte.
    . $script -Nom 'essai-reel' -Description 'Essai du lancement' -Version $versionReel -SourceModele $sourceReel -RacineCode $codeReel -Index $indexEssai -Motifs $motifsReel
    foreach ($marque in @('CLAUDECODE') + $variablesCodexEssai) {
        $etatLu = $null; $erreurEtat = $null
        try {
            [Environment]::SetEnvironmentVariable($marque, 'essai', 'Process')
            $etatLu = Get-EtatLancement
        } catch { $erreurEtat = $_.Exception.Message } finally {
            [Environment]::SetEnvironmentVariable($marque, $null, 'Process')
        }
        $attenduClaude = ($marque -ceq 'CLAUDECODE')
        $attenduCodex  = if ($attenduClaude) { '' } else { $marque }
        Verifier "Get-EtatLancement lit $marque, seule, dans le processus" ($etatLu -and [bool] $etatLu.Claude -eq $attenduClaude -and (@($etatLu.Codex) -join ',') -ceq $attenduCodex) "$erreurEtat"
    }
    $etatSain = $null; $erreurEtat = $null
    try { $etatSain = Get-EtatLancement } catch { $erreurEtat = $_.Exception.Message }
    Verifier 'Get-EtatLancement : sans ces variables, ni Claude Code ni Codex' ($etatSain -and -not $etatSain.Claude -and @($etatSain.Codex).Count -eq 0) "$erreurEtat"

    foreach ($cas in @(
            # l'option, entière ou abrégée (« noni » au plus court), par un tiret ou une barre
            @{ Ligne = @('-NonInteractive', '-File', 'x.ps1');                              Attendu = $true },
            @{ Ligne = @('-NoProfile', '-noni', '-File', 'x.ps1');                          Attendu = $true },
            @{ Ligne = @('-NONI', '-Command', 'x');                                         Attendu = $true },
            @{ Ligne = @('/NonInteractive', '-File', 'x.ps1');                              Attendu = $true },
            @{ Ligne = @('-nonint', 'x.ps1');                                               Attendu = $true },
            @{ Ligne = @('-NoProfile', '-NonInteractive');                                  Attendu = $true },
            # derrière la valeur d'une option qui en prend une, entière ou abrégée
            @{ Ligne = @('-ExecutionPolicy', 'Bypass', '-noni', '-File', 'x.ps1');          Attendu = $true },
            @{ Ligne = @('-ex', 'Bypass', '-noni', '-File', 'x.ps1');                       Attendu = $true },
            @{ Ligne = @('-ep', 'Bypass', '-noni', '-File', 'x.ps1');                       Attendu = $true },
            @{ Ligne = @('-WindowStyle', 'Hidden', '-noni', '-File', 'x.ps1');              Attendu = $true },
            @{ Ligne = @('-w', 'Hidden', '-noni', '-File', 'x.ps1');                        Attendu = $true },
            @{ Ligne = @('-Version', '5.1', '-noni', '-File', 'x.ps1');                     Attendu = $true },
            @{ Ligne = @('-v', '5.1', '-noni', '-File', 'x.ps1');                           Attendu = $true },
            @{ Ligne = @('-PSConsoleFile', 'c.psc1', '-noni', '-File', 'x.ps1');            Attendu = $true },
            @{ Ligne = @('-psc', 'c.psc1', '-noni', '-File', 'x.ps1');                      Attendu = $true },
            @{ Ligne = @('-InputFormat', 'Text', '-noni', '-File', 'x.ps1');                Attendu = $true },
            @{ Ligne = @('-i', 'Text', '-noni', '-File', 'x.ps1');                          Attendu = $true },
            @{ Ligne = @('-if', 'Text', '-noni', '-File', 'x.ps1');                         Attendu = $true },
            @{ Ligne = @('-OutputFormat', 'Text', '-noni', '-File', 'x.ps1');               Attendu = $true },
            @{ Ligne = @('-o', 'Text', '-noni', '-File', 'x.ps1');                          Attendu = $true },
            @{ Ligne = @('-of', 'Text', '-noni', '-File', 'x.ps1');                         Attendu = $true },
            @{ Ligne = @('-ConfigurationName', 'c', '-noni', '-File', 'x.ps1');             Attendu = $true },
            @{ Ligne = @('-config', 'c', '-noni', '-File', 'x.ps1');                        Attendu = $true },
            @{ Ligne = @('-EncodedArguments', 'eA==', '-noni', '-File', 'x.ps1');           Attendu = $true },
            @{ Ligne = @('-encodeda', 'eA==', '-noni', '-File', 'x.ps1');                   Attendu = $true },
            @{ Ligne = @('-ea', 'eA==', '-noni', '-File', 'x.ps1');                         Attendu = $true },
            # la valeur d'une option n'est pas une option
            @{ Ligne = @('-WindowStyle', '-noni', '-File', 'x.ps1');                        Attendu = $false },
            # ni trop court, ni un autre mot
            @{ Ligne = @('-non', '-File', 'x.ps1');                                         Attendu = $false },
            @{ Ligne = @('-nonix', '-File', 'x.ps1');                                       Attendu = $false },
            @{ Ligne = @('-NoProfile', '-NoLogo', '-File', 'x.ps1');                        Attendu = $false },
            @{ Ligne = @();                                                                 Attendu = $false },
            # ce qui suit le script ou la commande est à eux, sous chaque forme de l'option
            @{ Ligne = @('-File', 'x.ps1', '-NonInteractive');                              Attendu = $false },
            @{ Ligne = @('-f', 'x.ps1', '-noni');                                           Attendu = $false },
            @{ Ligne = @('-File', 'x.ps1', '-Description', '/noninteractive-documentation'); Attendu = $false },
            @{ Ligne = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', 'x.ps1', '-Description', '-noninteractive'); Attendu = $false },
            @{ Ligne = @('-Command', 'x', '-noni');                                         Attendu = $false },
            @{ Ligne = @('-c', 'x', '-noni');                                               Attendu = $false },
            @{ Ligne = @('-EncodedCommand', 'eA==', '-noni');                               Attendu = $false },
            @{ Ligne = @('-e', 'eA==', '-noni');                                            Attendu = $false },
            @{ Ligne = @('-ec', 'eA==', '-noni');                                           Attendu = $false },
            @{ Ligne = @('-enc', 'eA==', '-noni');                                          Attendu = $false },
            # même quand le script ou la commande commencent comme une option
            @{ Ligne = @('-File', '/x.ps1', '-NonInteractive');                             Attendu = $false },
            @{ Ligne = @('-Command', '-noninteractive');                                    Attendu = $false },
            @{ Ligne = @('-e', '/noninteractive');                                          Attendu = $false },
            @{ Ligne = @('-ec', '/noninteractive');                                         Attendu = $false },
            # un premier mot sans tiret est déjà la commande
            @{ Ligne = @('x.ps1', '-noni');                                                 Attendu = $false },
            @{ Ligne = @('-NoProfile', 'x.ps1', '/noninteractive');                         Attendu = $false })) {
        $lu = $null; $erreurLigne = $null
        try { $lu = Test-HoteNonInteractif -Arguments $cas.Ligne } catch { $erreurLigne = $_.Exception.Message }
        Verifier "options de l'hôte « $($cas.Ligne -join ' ') » : -NonInteractive $(if ($cas.Attendu) { 'lu' } else { 'absent' })" ($lu -is [bool] -and $lu -eq $cas.Attendu) "lu : $lu ; $erreurLigne"
    }

    # -- la confirmation, ses lectures du processus remplacées : chaque état refuse à lui seul, et
    # le nom retapé doit être celui du projet, à la lettre.
    $consoleTenue = @{ Claude = $false; Codex = @(); Interactif = $true; NonInteractive = $false; Redirigee = $false }
    $script:etatEssai = $null; $script:retapeEssai = $null; $script:lecturesEssai = 0; $script:lectureEchoue = $false
    function Get-EtatLancement { return $script:etatEssai }
    function Read-NomRetape {
        param([string] $Invite)
        $script:lecturesEssai++
        if ($script:lectureEchoue) { throw 'lecture impossible' }
        return $script:retapeEssai
    }
    foreach ($cas in @(
            @{ Nom = 'une session non interactive (sans console)'; Etat = @{ Interactif = $false };          Retape = 'essai-reel';   Attendu = 'demande une console'; Lectures = 0 },
            @{ Nom = "l'entrée redirigée";                         Etat = @{ Redirigee = $true };            Retape = 'essai-reel';   Attendu = 'redirig';             Lectures = 0 },
            @{ Nom = '-NonInteractive';                            Etat = @{ NonInteractive = $true };       Retape = 'essai-reel';   Attendu = '-NonInteractive';     Lectures = 0 },
            @{ Nom = 'CLAUDECODE posé';                            Etat = @{ Claude = $true };               Retape = 'essai-reel';   Attendu = 'Claude Code';         Lectures = 0 },
            @{ Nom = 'une variable de Codex posée';                Etat = @{ Codex = @('CODEX_THREAD_ID') }; Retape = 'essai-reel';   Attendu = 'Codex';               Lectures = 0 },
            @{ Nom = 'le nom retapé différent';                    Etat = @{};                               Retape = 'essai-reelle'; Attendu = 'nom retapé';          Lectures = 1 },
            @{ Nom = 'le nom retapé à la casse près';              Etat = @{};                               Retape = 'Essai-Reel';   Attendu = 'nom retapé';          Lectures = 1 },
            @{ Nom = 'le nom retapé suivi d''un blanc';            Etat = @{};                               Retape = 'essai-reel ';  Attendu = 'nom retapé';          Lectures = 1 },
            @{ Nom = 'rien de retapé';                             Etat = @{};                               Retape = '';             Attendu = 'nom retapé';          Lectures = 1 },
            @{ Nom = 'la lecture de la console échoue';            Etat = @{};                               Retape = 'essai-reel';   Attendu = 'console';             Lectures = 1; Echoue = $true })) {
        $script:etatEssai = $consoleTenue.Clone()
        foreach ($k in $cas.Etat.Keys) { $script:etatEssai[$k] = $cas.Etat[$k] }
        $script:retapeEssai = $cas.Retape; $script:lecturesEssai = 0; $script:lectureEchoue = [bool] $cas.Echoue
        $refus = $null; $erreurRefus = $null
        try { $refus = Get-RefusLancementReel -Nom 'essai-reel' } catch { $erreurRefus = $_.Exception.Message }
        Verifier "confirmation, $($cas.Nom) : refus" ($refus -and "$refus".Contains($cas.Attendu) -and $script:lecturesEssai -eq $cas.Lectures) "refus : $refus ; lectures : $($script:lecturesEssai) ; $erreurRefus"
    }

    # -- par l'entrée normale du script, une console tenue : le testeur tape dans une
    # pseudo-console, comme Edouard dans sa fenêtre. Là où la session du testeur ne peut pas tenir
    # de console (pas de pseudo-console, ou une session non interactive), le parcours positif passe
    # par les fonctions du script, et le testeur le dit.
    $parConsole = $false
    try {
        Add-Type -TypeDefinition $sourcePseudoConsole -Language CSharp
        $sonde = Lancer-SousConsole 'powershell.exe -NoProfile -Command "if ([Environment]::UserInteractive -and -not [Console]::IsInputRedirected) { exit 42 } exit 43"' '' 60000
        $parConsole = ($sonde.Code -eq 42)
    } catch { $parConsole = $false }
    $codesReel = @(); $echecsReel = ''; $erreurReel = $null
    if ($parConsole) {
        Write-Host '  entrée normale : pseudo-console tenue' -ForegroundColor Yellow

        # à blanc, rien n'est tapé : le script finit sans attendre. Il ne lit donc jamais le nom.
        Vider-Temoin
        $r = Lancer-Reel 'console' ($argsReel + '-ABlanc')
        $appels = @(Lire-Temoin)
        $autres = @($appels | Where-Object { $_ -ne 'auth status' -and $_ -ne 'repo view EdouardZemb/essai-reel' })
        Verifier 'à blanc, une console où rien n''est tapé : le script finit (code 0) sans lire le nom, et ne fait que lire' ($r.Code -eq 0 -and $r.Sortie -match 'A blanc termin' -and $r.Sortie -notmatch 'retaper le nom' -and $appels.Count -eq 2 -and $autres.Count -eq 0 -and (Test-RienEcrit)) "code : $($r.Code) ; terminé : $($r.Sortie -match 'A blanc termin') ; appels : $($appels.Count) ; rien d'écrit : $(Test-RienEcrit)"

        # le mauvais nom, tapé : la console est acceptée, le nom est lu, et le refus tombe avant
        # toute étape. Le premier cas porte aussi la description qui commence comme l'option.
        foreach ($cas in @(
                @{ Nom = 'un autre nom, et une description « /noninteractive-documentation »'; Saisie = "essai-reelle`r"; Args = $argsDescription },
                @{ Nom = 'le nom à la casse près';                                             Saisie = "Essai-Reel`r";   Args = $argsReel },
                @{ Nom = 'le nom suivi d''un blanc';                                           Saisie = "essai-reel `r";  Args = $argsReel },
                @{ Nom = 'rien, puis Entrée';                                                  Saisie = "`r";             Args = $argsReel })) {
            Vider-Temoin
            $r = Lancer-Reel 'console' $cas.Args '' $cas.Saisie
            $plat = $r.Sortie -replace '\s+', ' '
            $appels = @(Lire-Temoin)
            $champs = "code : $($r.Code) ; question posée : $($plat -match 'retaper le nom') ; refus du nom : $($plat -match 'nom retap') ; aucune étape : $($r.Sortie -notmatch '\[1/\d+\]') ; appels : $($appels.Count) ; rien d'écrit : $(Test-RienEcrit)"
            Verifier "lancement réel, une console, $($cas.Nom) : refus (code 1) après la question, avant toute étape" ($r.Code -eq 1 -and $plat -match 'retaper le nom' -and $plat -match 'nom retap' -and $r.Sortie -notmatch '\[1/\d+\]' -and $appels.Count -eq 0 -and (Test-RienEcrit)) $champs
        }

        # le nom exact, tapé : la confirmation passe, et les étapes partent, toutes, contre le faux gh.
        Vider-Temoin
        $r = Lancer-Reel 'console' $argsReel '' "essai-reel`r" 900000
        $plat = $r.Sortie -replace '\s+', ' '
        $codesReel = @($r.Code)
        $echecsReel = if ($plat -match 'ECHEC . l..tape \d+') { $Matches[0] } else { '' }
        Verifier 'lancement réel, une console et le nom exact : la question est posée, et le script finit par « Projet créé » (code 0)' ($r.Code -eq 0 -and $plat -match 'retaper le nom' -and $plat -match 'Projet cr') "code : $($r.Code) ; question posée : $($plat -match 'retaper le nom') ; $echecsReel"
    } else {
        Write-Host '  entrée normale : repli sans pseudo-console (les fonctions du script, lectures remplacées)' -ForegroundColor Yellow
        $script:etatEssai = $consoleTenue.Clone(); $script:retapeEssai = 'essai-reel'; $script:lecturesEssai = 0; $script:lectureEchoue = $false
        $refus = 'non lu'
        Vider-Temoin
        try {
            $refus = Get-RefusLancementReel -Nom $Nom
            if ($null -eq $refus) {
                Assert-Parametres
                $etapesReel = @(Get-Etapes)
                $flux = @(Invoke-Etapes -Etapes $etapesReel 6>&1)
                $codesReel = @($flux | Where-Object { $_ -is [int] })
                # De la sortie, la seule ligne « ECHEC à l'étape … », qui nomme l'étape : jamais la suite.
                $echecsReel = (@($flux | Where-Object { $_ -isnot [int] } | ForEach-Object { "$_" } | Where-Object { $_ -match '^ECHEC ' }) -join ' / ')
            }
        } catch { $erreurReel = 'une exception hors des étapes' }
        Verifier 'lancement réel, une console et le nom exact : la confirmation passe, après une lecture' ($null -eq $refus -and $script:lecturesEssai -eq 1) "refus : $refus ; lectures : $($script:lecturesEssai)"
    }
    Verifier 'lancement réel : toutes les étapes passent' ($codesReel.Count -eq 1 -and $codesReel[0] -eq 0 -and -not $erreurReel) "codes : $($codesReel -join ',') ; $echecsReel ; $erreurReel"
    $appels = @(Lire-Temoin)
    $depotReel = 'EdouardZemb/essai-reel'
    $attendus = @('auth status', "repo view $depotReel", "repo create $depotReel --public ", "repo edit $depotReel --enable-squash-merge ",
                  "api -X PATCH repos/$depotReel -f squash_merge_commit_title=PR_TITLE ", "secret set MOTIFS_INTERDITS --repo $depotReel",
                  "secret set MOTIFS_INTERDITS --repo $depotReel --app dependabot", "api -X POST repos/$depotReel/rulesets --input ")
    $ordre = ($appels.Count -eq $attendus.Count)
    for ($n = 0; $ordre -and $n -lt $attendus.Count; $n++) {
        # Les deux poses du secret : la ligne entière ; les autres : leur début.
        $ordre = if ($attendus[$n].EndsWith(' ') ) { $appels[$n].StartsWith($attendus[$n], [StringComparison]::Ordinal) } else { $appels[$n] -ceq $attendus[$n] }
    }
    $debuts = (@($appels | ForEach-Object { (($_ -split ' ') | Select-Object -First 2) -join ' ' }) -join ' / ')
    Verifier 'lancement réel : le témoin du faux gh montre les étapes GitHub, dans l''ordre' $ordre $debuts
    Verifier 'lancement réel : le témoin ne porte pas la liste privée (le faux gh ne lit pas son entrée)' (-not (($appels -join "`n").Contains('motif-temoin-absent'))) ''
    $nuReel = Join-Path $distantsReel 'EdouardZemb--essai-reel.git'
    $teteLocale = ''; $teteDistante = ''
    if ((Test-Path -LiteralPath $nuReel) -and (Test-Path -LiteralPath (Join-Path $script:Chemin '.git'))) {
        $teteLocale   = "$(& git -C $script:Chemin rev-parse HEAD)".Trim()
        $teteDistante = "$(& git -C $nuReel rev-parse refs/heads/main)".Trim()
    }
    Verifier 'lancement réel : le premier envoi arrive dans le dépôt distant local' ($teteLocale -match '^[0-9a-f]{40}$' -and $teteLocale -ceq $teteDistante) "locale : $teteLocale ; distante : $teteDistante"
    Verifier 'lancement réel : le dossier .worktrees et la ligne d''index sont là' ((Test-Path -LiteralPath "$script:Chemin.worktrees") -and ([IO.File]::ReadAllText($indexEssai)).Contains('| essai-reel |')) ''
} catch {
    # Le banc n'a pas pu tourner : un échec, qui dit où, jamais la sortie d'une commande.
    $ou = if ("$($_.Exception.Message)" -like 'le banc *') { "$($_.Exception.Message)" } else { "une exception, ligne $($_.InvocationInfo.ScriptLineNumber)" }
    Verifier 'lancement réel : le banc tourne jusqu''au bout' $false $ou
} finally {
    $env:PATH = $pathAvant
    foreach ($k in $envReelAvant.Keys) { [Environment]::SetEnvironmentVariable($k, $envReelAvant[$k], 'Process') }
    if (Test-Path -LiteralPath $racineReel) { Remove-Item -LiteralPath $racineReel -Recurse -Force -ErrorAction SilentlyContinue }
}

Write-Host ''
Write-Host "$reussis réussis, $echecs échecs" -ForegroundColor $(if ($echecs -eq 0) { 'Green' } else { 'Red' })
if ($echecs -gt 0) { exit 1 }
