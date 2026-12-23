# Installer et connecter l'assistant

La voie principale se passe de toute commande : trois programmes dans le bon
ordre et une demande toute prête. Comptez 30–40 minutes, surtout du
téléchargement.

!!! note "Pourquoi pas le chat sur le site"

    Vous pouvez chercher dans les livres déjà lus directement dans le chat de
    claude.ai ou de chatgpt.com : [connectez-y Nyshporka](https://nyshporka.online/fr/connector).
    Mais le chat ne peut pas lire vos propres numérisations : il n'a pas accès
    à votre disque. Pour cela, il faut un **programme-assistant**, qui converse
    comme le chat, mais exécute lui-même les actions sur l'ordinateur et
    demande la permission avant chacune.

!!! tip "La même chose en vidéo"

    Les leçons 3 à 5 de la [série vidéo](https://nyshporka.online/fr/uroky)
    montrent l'installation sous Windows pas à pas. L'assistant de la vidéo
    est Codex (voir « Autres assistants » plus bas) ; avec Claude Desktop
    l'ordre est le même : Git, Nyshporka, l'assistant, le dossier de travail,
    la demande toute prête. Les leçons sont en ukrainien, avec des sous-titres
    que YouTube traduit dans votre langue.

## Ce qu'il faut

* Windows 10 ou 11, macOS ou Linux.
* Environ 5 Go d'espace libre : les modèles de lecture et tout ce qu'il leur faut — 2.5 Go.
* Un abonnement **Claude Pro ou Max** — pour Claude Desktop
  ([offres](https://claude.com/pricing)). Ou un abonnement ChatGPT — pour Codex.
  Nyshporka elle-même est gratuite : vous ne payez que l'assistant.

## Étape 1. Git for Windows

Téléchargez [Git for Windows](https://git-scm.com/downloads/win) et installez-le
en cliquant partout sur « Next ». Sans lui, l'onglet Code de Claude Desktop ne
s'ouvre pas, et Nyshporka en a besoin pour installer les modèles de lecture. Sur
macOS, Git est généralement déjà présent.

## Étape 2. Installer Nyshporka

Nyshporka s'installe **après Git** : sans lui, le moteur de lecture des
manuscrits ne s'installe pas. L'assistant en dernier (pourquoi — à l'étape 3).

=== "Windows"

    1. [:material-download: Téléchargez l'installateur](https://github.com/SERGIUSH-UA/nyshporka/releases/latest/download/nyshporka-setup.exe){ .md-button .md-button--primary }
       et lancez-le.
    2. Si Windows affiche **« Windows a protégé votre ordinateur »** —
       « Informations complémentaires » → « Exécuter quand même ». C'est ainsi
       que Windows accueille tout programme encore peu téléchargé. Si en
       revanche un antivirus qualifie l'installateur de cheval de Troie et
       supprime le fichier, voir [« L'antivirus a qualifié l'installateur de cheval de Troie »](#defender).

       Si la fenêtre indique plutôt que **Smart App Control** (Contrôle
       intelligent des applications) a bloqué une partie de cette application,
       il n'y a pas de bouton « Exécuter », et l'installateur ne démarrera pas
       tant que cette fonction est activée : il n'a pas encore de signature
       numérique. Pour la désactiver : « Sécurité Windows » → « Contrôle des
       applications et du navigateur » → paramètres de Smart App Control →
       « Désactivé », puis relancez l'installateur. Sur certaines versions de
       Windows 11, elle ne peut être réactivée qu'en réinstallant le système.
    3. Sur la page « Де жити Нишпорці » (Où vivra Nyshporka), choisissez un
       répertoire sur un disque avec beaucoup de place (environ 10 Go
       nécessaires), par exemple `D:\Genealogy\Nyshporka`. Ce seul répertoire
       contiendra tout : le programme, les moteurs de lecture et votre recherche.
    4. À la question « Що ставимо » (Que faut-il installer), laissez
       **« Усе (рекомендовано) »** (Tout, recommandé). Le jeu léger ne contient
       que les catalogues d'archives, sans lecture des manuscrits ni recherche
       de lignée.
    5. À la fin, laissez les deux cases cochées : « Запустити Нишпорку » (Lancer
       Nyshporka) ouvre l'application dans le navigateur (c'est votre
       ordinateur, pas un site : elle fonctionne aussi sans internet), et la
       seconde ouvre ce guide à l'étape suivante.

=== "macOS et Linux"

    Ouvrez le « Terminal », collez une ligne et appuyez sur Entrée :

    ```sh
    curl -LsSf https://raw.githubusercontent.com/SERGIUSH-UA/nyshporka/main/install/unix.sh | sh
    ```

    Quand le script a terminé, fermez la fenêtre du terminal.

## Étape 3. Claude Desktop { #pomichnyk }

1. Téléchargez l'application :
   [Windows](https://claude.ai/api/desktop/win32/x64/setup/latest/redirect),
   [macOS](https://claude.ai/api/desktop/darwin/universal/dmg/latest/redirect).
2. Lancez-la et connectez-vous à votre compte.
3. Cliquez sur l'onglet **Code**, en haut au centre.

!!! warning "Si Claude était déjà installé sur l'ordinateur"

    Fermez-le **complètement** — clic droit sur l'icône près de l'horloge →
    « Quitter » (Quit) — puis rouvrez-le. Le programme mémorise où chercher les
    commandes au moment de son lancement : il ignore donc la Nyshporka que vous
    venez d'installer. Symptôme : l'assistant écrit que la commande `nysh` est
    introuvable.

## Étape 4. Ouvrir le répertoire de travail

Dans l'onglet Code, avant d'écrire quoi que ce soit :

1. Choisissez **Local** — l'assistant travaillera sur votre ordinateur.
2. **Select folder** → le répertoire choisi dans l'installateur sur la page
   « Де жити Нишпорці » (Où vivra Nyshporka), par défaut `Документи\Нишпорка`
   (Documents\Nyshporka). C'est là que vivront les scans, le texte lu et les
   notes. Si vous avez oublié où il se trouve, le chemin est écrit en bas de la
   page d'accueil de l'application.
3. Mode d'autorisation — **Manual** : l'assistant demandera avant chaque action,
   et vous voyez exactement ce qu'il fait.

## Étape 5. Coller la demande toute prête

Copiez le texte en entier dans le champ de saisie et appuyez sur Entrée :

```text
Lis https://raw.githubusercontent.com/SERGIUSH-UA/nyshporka/main/AGENTS.md
D'abord, dis-moi brièvement ce qu'est Nyshporka et ce que nous allons faire maintenant.
Ensuite, fais tout selon les instructions pour que Nyshporka soit prête sur cet ordinateur : vérifie
la machine, installe si besoin les moteurs de lecture et les modèles, et installe les skills pour tous
les projets. Explique-moi chaque étape avec des mots simples.
Quand tout est vert, demande-moi quel nom de famille je cherche et sous quelles graphies.
```

L'assistant lira les instructions écrites pour lui et, en demandant chaque fois
la permission :

* vérifiera la machine (`nysh doctor`) ;
* installera les modèles de lecture (`nysh htr install`, `nysh models get`) —
  c'est l'étape la plus longue, environ 2.5 Go ;
* installera les skills — des méthodes de travail toutes prêtes
  (`nysh skills install --user`) ;
* demandera quel nom de famille on cherche.

C'est prêt quand l'assistant dit que la vérification ne montre aucune ligne
rouge et demande le nom de famille. Ensuite — [« Comment travailler »](start.md).

## Autres assistants { #inshi-pomichnyky }

**Codex** (OpenAI, abonnement ChatGPT) :
[l'application](https://learn.chatgpt.com/docs/quickstart) ou
[la version pour terminal](https://learn.chatgpt.com/docs/cli). Les étapes 1 et
2 sont les mêmes ; à l'étape 4, ouvrez le répertoire `Документи\Нишпорка` ; dans
la demande, au lieu de « installe les skills pour tous les projets », écrivez
« installe les skills dans le répertoire `~/.agents/skills` ».

**Claude Code dans le terminal** — une ligne et un lancement suffisent :

```powershell
nysh skills install --user   # скіли для всіх проєктів
claude
```

**Les autres** — tout assistant qui lit les skills au format `SKILL.md`
(Agent Skills), notamment OpenClaw. Pour les placer dans son répertoire :
`nysh skills install --target <тека>`.

## Mettre à jour ce qui est installé { #onovyty }

Sous Windows, le plus simple est de télécharger le nouvel installateur et de le
lancer par-dessus : la recherche, les modèles et les ouvrages de référence restent
en place. Autrement — `nysh update` (fermez d'abord l'application) ou le bouton
« Оновити зараз » (Mettre à jour maintenant) sur l'écran « Оновлення » (Mises à
jour) de l'application. Ensuite, dites à l'assistant « fais la migration » ou
lancez `nysh migrate` : il mettra à jour les connaissances de l'assistant et
indiquera s'il faut `nysh models get`, `nysh skills install` ou `nysh text index`.
Ce qui est sorti — sur la page [« Nouveautés »](whats-new.md) ; plus de détails
sur la mise à jour — [dans les questions fréquentes](faq.md#onovlennia).

## Si quelque chose ne va pas { #yakshcho-shchos-ne-tak }

| ce que vous voyez | que faire |
|---|---|
| l'assistant : « commande `nysh` introuvable » | Fermer complètement Claude (icône près de l'horloge → Quitter) et le rouvrir. Dans le terminal — ouvrir une nouvelle fenêtre ; si cela ne suffit pas — redémarrer l'ordinateur |
| l'onglet Code propose de changer d'offre | Il faut un abonnement Claude Pro ou Max |
| l'assistant : « l'environnement des moteurs n'est pas prêt » | Dites-lui : « installe les moteurs de lecture et les modèles » |
| l'assistant : « torch ne se charge pas », « Visual C++ manque » | Dites-lui : « installe les moteurs de lecture ». Nyshporka installera le composant Microsoft Visual C++ — Windows demandera l'autorisation d'administrateur, acceptez |
| l'assistant ne voit pas le répertoire des scans | Le répertoire se trouve hors du répertoire de travail ; l'assistant doit demander la permission de le prendre en compte (`nysh roots add`). Les fichiers ne sont déplacés nulle part |
| l'installateur s'est terminé avec « code 1 » | Regardez les dernières lignes de la sortie. Le plus souvent : un téléchargement interrompu, un manque de place ou un antivirus |
| autre chose | [Écrire à l'auteur](https://github.com/SERGIUSH-UA/nyshporka/issues), en ajoutant mot pour mot ce qu'a écrit l'assistant |

### L'antivirus a qualifié l'installateur de cheval de Troie { #defender }

Microsoft Defender signale parfois `nyshporka-setup.exe` comme cheval de Troie,
le plus souvent sous un nom comme `Trojan:Win32/Bearfoos.B!ml`. Le suffixe
`!ml` signifie qu'un modèle automatique a soupçonné le programme d'après des
traits généraux ; aucun virus connu n'y a été trouvé. Cela arrive aux
programmes sans signature numérique encore peu téléchargés.

Avant d'autoriser le fichier, vérifiez qu'il est authentique :

1. L'installateur doit avoir été téléchargé avec le bouton de cette page ou
   depuis la [page des versions](https://github.com/SERGIUSH-UA/nyshporka/releases) sur GitHub. Un fichier obtenu
   autrement (messagerie, site de partage, site tiers) : supprimez-le et
   téléchargez-le à nouveau.
2. Restaurez le fichier depuis la quarantaine : « Sécurité Windows » →
   « Protection contre les virus et menaces » → « Historique de protection » →
   l'entrée du fichier → « Actions » → « Restaurer ». Ne le lancez pas encore.
3. Ouvrez PowerShell (Démarrer → tapez `PowerShell`) et collez trois lignes.
   Si le fichier n'est pas dans « Téléchargements », changez le chemin dans la
   première ligne :

    ```powershell
    $f = "$env:USERPROFILE\Downloads\nyshporka-setup.exe"
    $r = Invoke-RestMethod https://api.github.com/repos/SERGIUSH-UA/nyshporka/releases/latest
    ($r.assets | Where-Object name -eq 'nyshporka-setup.exe').digest -eq ('sha256:' + (Get-FileHash $f).Hash.ToLower())
    ```

- **`True`** : le fichier correspond à la dernière version sur GitHub, la
  détection est fausse. Lancez l'installateur. Si Defender le supprime de
  nouveau, choisissez « Autoriser sur l'appareil » dans l'« Historique de
  protection ».
- **`False`** : ce n'est pas le bon fichier, ou une nouvelle version est sortie
  depuis. Ne le lancez pas : supprimez-le et téléchargez-le à nouveau avec le
  bouton de l'étape 2. Si le nouveau fichier donne aussi `False`,
  [écrivez à l'auteur](https://github.com/SERGIUSH-UA/nyshporka/issues).

## Sans assistant ou avec Python

Si Python ou `uv` est déjà installé, le paquet s'installe depuis PyPI :

```bash
uv tool install "nyshporka[app,archives,htr]"   # або: pip install "nyshporka[app,archives,htr]"
nysh init                      # створити робочу теку
nysh doctor                    # перевірити машину
nysh serve                     # відкрити застосунок у браузері
nysh htr install               # середовище для моделей читання, разово
nysh models get                # моделі читання, разово
```

L'installateur en une ligne pour Windows sans Python — dans PowerShell :

```powershell
irm https://raw.githubusercontent.com/SERGIUSH-UA/nyshporka/main/install/windows.ps1 -OutFile "$env:TEMP\nysh-install.ps1"
powershell -ExecutionPolicy Bypass -File "$env:TEMP\nysh-install.ps1"
```

??? note "Pour les utilisateurs avancés : ensembles, options de l'installateur, emplacement de la recherche"

    **Ensembles.** `nysh init` demande ce que vous allez utiliser ; on peut le
    changer à tout moment avec `nysh sections`, sans réinstaller.

    | ensemble | ce qu'il contient |
    |---|---|
    | `catalog` | catalogues, index géographique, inventaires des fonds — sans modèles de lecture, économise ~2.5 Go |
    | `amateur` | + lecture des manuscrits et visionneuse |
    | `researcher` (par défaut) | + recherche dans le texte lu, suivi, export |
    | `lab` | + annotation des lignes et affinage des modèles (`nysh train`) |

    **Options.** Les mêmes pour les scripts et le `.exe` :

    | ce qu'on règle | `windows.ps1` | `unix.sh` | `.exe` |
    |---|---|---|---|
    | ensemble | `-Preset catalog` | `NYSH_PRESET=catalog` | `/PRESET=catalog` |
    | composition complète du paquet | `-Source 'nyshporka[app,archives]'` | `NYSH_SOURCE=…` | — |
    | version précise | `-Version X.Y.Z` | via `NYSH_SOURCE` | intégrée au fichier |
    | un seul répertoire pour tout | `-Workspace D:\Genealogy\Nyshporka -Home_ D:\Genealogy\Nyshporka\.program` | — | `/WORKSPACE=D:\Genealogy\Nyshporka` |
    | déplacer une installation existante | `nysh relocate D:\Genealogy\Nyshporka` | idem | idem |
    | sans questions | — | — | `/VERYSILENT` |
    | sans le paquet de références | `-NoCatalog` | `NYSH_NO_CATALOG=1` | — |
    | journal | — | — | `/LOG=setup.log` |
    | emplacement de la recherche | `NYSHPORKA_WORKSPACE` | `NYSHPORKA_WORKSPACE` | `NYSHPORKA_WORKSPACE` |

    ⚠ `irm … | iex` ne fonctionne pas pour le script Windows (le fichier a un BOM
    UTF-8) — d'abord `-OutFile`, puis `-File`.

    **Machine de développeur.** L'installateur ne réinstalle rien : `uv` et son
    propre Python 3.12 vont dans le répertoire de l'application ; `pyenv`,
    `conda` et les builds pour CUDA restent tels quels. En dehors de ses propres
    répertoires, il ne fait qu'un ajout au PATH. `sh -s -- --dry-run` montre les
    changements sans rien faire, `NYSH_NO_MODIFY_PATH=1` ne touche pas au PATH.
    La liste des changements est enregistrée dans `install-trace.txt`.

    **Où se trouve la recherche.** Le répertoire de travail (dans les commandes —
    l'espace de travail) :

    ```bash
    nysh init D:/Дослідження                      # обрати місце при створенні
    export NYSHPORKA_WORKSPACE=D:/Дослідження     # закріпити для всіх команд
    nysh --workspace D:/Дослідження doctor        # разово
    ```

    Sans la variable, les commandes cherchent `nyshporka.toml` en remontant depuis
    le répertoire courant. Où l'application regarde en ce moment — `nysh doctor`,
    ligne « Робочий простір » (espace de travail).

    **Mac à processeur Intel.** L'installation est la même qu'ailleurs ;
    `nysh htr install` prend Python et torch sur conda-forge, car PyPI n'a pas
    pour lui de wheels torch plus récentes que la 2.2.2.

    **Mac sur Apple Silicon (M1–M5).** Il lit de lui-même avec la carte intégrée
    de la puce — rien à activer : `nysh doctor` affichera, à la ligne
    « Прискорення (GPU) » (Accélération (GPU)), « карта Apple (MPS) ». Une page à
    deux voix prend ~5–8 s au lieu de ~1 min sur processeur, et le texte est
    identique au caractère près. `nysh read <тека> --workers 2` apporte encore
    ~1.7× (au-delà de deux, presque rien de plus). Forcer le processeur :
    `NYSH_HTR_DEVICE=cpu`.

    **Pas besoin de carte graphique.** Sans elle, une page se lit en ~20 s – quelques minutes
    (selon le processeur et le nombre de lignes sur la page), avec une carte — en
    ~10–15 s. L'accélération par carte graphique est une étape à part ;
    `nysh doctor` la suggérera.
