# Partager ce qui a été lu (Supriaha)

Aujourd'hui, chacun fait reconnaître séparément le même registre d'archives. Une
lecture ne coûte pas cher, mais elle coûte **à chaque fois** : un dossier de trois
mille feuillets, ce sont des heures de calcul, et chacun de ceux qui y arrivent les
paie. Pourtant le texte est le même, et quelqu'un l'a déjà tout prêt.

Supriaha (`nyshporka.online`) est la banque commune des dossiers lus. C'est le
texte qui voyage, pas les images : un dossier de 3772 feuillets pèse
**3–4 mégaoctets** dans un paquet.

!!! note "Les images n'entrent jamais dans le paquet"
    Le paquet contient le texte de la machine et le passeport de la façon dont il a
    été obtenu. Les scans eux-mêmes restent chez celui qui les a téléchargés, et le
    paquet ne fait que nommer la source — pour que le destinataire puisse les
    obtenir au même endroit et aux mêmes conditions.

## Le chemin le plus court

```sh
nysh share login                                  # один раз: браузер, одна кнопка
nysh share setup --as "ваше імʼя"                 # один раз: профіль
nysh share pack "ДАХмО 315-1-1234"                # спакувати справу
nysh share publish data/share/outbox/DAHMO_315-1-1234.nyshtext
```

De l'autre côté :

```sh
nysh share pull "ДАХмО 315-1-1234" --take         # знайти в пулі й прийняти
nysh share pull --repo RGIA --fond 592 --opys 25 --take   # уся серія одним викликом
```

Les lectures reçues se rangent au même endroit que vos propres textes lus et
entrent aussitôt dans le stockage de texte : `nysh text find`, `grep` et `ctx` les
voient sans `text index` séparé. On peut chercher dans une série comme dans un
dossier : `nysh text find <прізвище> --case "RGIA 592-25"` ; pour plusieurs
dossiers, répétez `--case`.

!!! tip "Si vous partagez par l'intermédiaire d'un agent"
    La skill `share-case` conduit l'agent par ce même chemin et surveille les
    endroits qui cassent sans bruit : elle vérifie la cote en dry-run avant le
    versement, n'utilise pas les années du catalogue FamilySearch, et fait
    parvenir à la banque la fiche définie par `share card` en versant à nouveau.
    Elle s'installe avec les autres skills : `nysh skills install`.

## Connexion

`nysh share login` ouvre une page de nyshporka.online : se connecter par e-mail,
avec Google ou anonymement. La clé arrive d'elle-même dans Nyshporka et se range
dans le trousseau de clés du système — il n'y a rien à copier. Pour retirer la
clé de la machine : `nysh share logout`. Sur un serveur sans navigateur, la clé se
place dans la variable `NYSHPORKA_SUPRIAHA_TOKEN` ; elle est délivrée dans Mon
compte.

La banque ne permet de chercher, de prendre et de verser des paquets qu'avec une
clé. Si vous n'en avez pas encore, `pull`, `sync` et `publish` proposeront
d'eux-mêmes de vous connecter.

## Profil

`nysh share setup` sans options pose les questions une à une ; avec n'importe
quelle option, il enregistre seulement ce qui est indiqué et ne demande rien
(pour les scripts et l'installateur).

| champ | option | par défaut |
|---|---|---|
| pseudonyme au catalogue | `--as` | sans nom |
| contact (public) | `--contact`, pour le retirer — `--contact -` | aucun |
| licence du texte | sans choix | `CC-BY-NC-SA-4.0` ; compte sans adresse e-mail confirmée — `CC0-1.0` |
| quand verser | `--consent nikoly \| pytaty \| zavzhdy` | `pytaty` — tenir une liste et le rappeler |
| consulter la banque avant une lecture | `--lookup / --no-lookup` | **non** |
| géométrie des lignes | `--geometry / --no-geometry` | oui |
| le niveau le plus faible de correspondance d'un paquet d'autrui à accepter | `--accept-min exact \| by-name \| by-position \| text-only` | non défini |

!!! warning "Le contact est une donnée publique"
    Il part dans chacun de vos paquets et est visible par tous ceux qui le
    reçoivent. Il n'est jamais rempli automatiquement (ni depuis `git config`, ni
    depuis le nom d'utilisateur du système) — seulement depuis le profil que vous
    avez rempli, ou depuis `--contact`. Pour un seul paquet sans contact —
    `--contact -`.

**Consulter la banque avant une lecture** (`--lookup`) signifie : avant chaque
`nysh read`, Nyshporka envoie au serveur la cote du dossier et le nombre d'images
et, si le texte existe déjà, affiche une ligne. Le serveur voit alors quel dossier
vous vous apprêtez à lire — c'est pourquoi c'est désactivé par défaut.

## Fiche du dossier : titre, années, lieux, genre

L'empaqueteur compose la fiche lui-même — à partir du passeport du répertoire, du
relevé de l'inventaire du fonds et de la bibliothèque des dossiers. Les mentions
de travail du passeport (date de vérification entre parenthèses, « FS-тег: … »,
« ⚠ … », marques de priorité) n'entrent pas dans la fiche. Quand c'est
insuffisant — dossier sans nom, titre de travail au lieu du vrai —, c'est celui
qui verse qui définit la fiche :

```sh
nysh share card "ДАХмО 315-1-1234" --title "Сповідні розписи парафії …" \
  --years 1795-1797 --place "Слобідка" --place "Вербівка" --genre confession
```

La même chose directement à l'empaquetage : `nysh share pack … --title … --years …`.
Ce qui est défini est **mémorisé** (`data/share/cards.json`) et s'applique à chaque
empaquetage suivant de ce dossier — `pack`, `suggest --all`, le versement
automatique. Pour consulter — `nysh share card <шифра>`, pour effacer un champ —
`--title ""`, toute la fiche — `--clear`.

Genres : `birth`, `marriage`, `death`, `confession`, `revision`, `clergy_list`,
`gazette`, `finding_aid`, `other` (on peut aussi les donner par leur libellé :
« сповідні »).

Deux autres champs de la fiche aident à trouver le registre dans la banque :

- `--selo "Село, Район р-н"` — le village du dossier sur la carte de Supriaha,
  quand le nom n'a pas pu être rapproché de lui-même. Le district dans la mention
  distingue les villages homonymes. Un registre de plusieurs villages : répétez
  `--selo`, jusqu'à 200 fois ; le premier est le lieu principal, les autres sont
  placés à côté sur la carte ; `--selo ""` efface toute la liste. Un registre
  collectif peut avoir jusqu'à 200 lieux (`--place`).
- `--konfesiia <код>` (`--denomination`) — la confession du registre :
  `pravoslavna`, `rymo_katolytska`, `hreko_katolytska`, `yudeiska`, `tsyvilna`
  ou un libellé (« римо-католицька ») ; `-` — inconnue, `""` — effacer. Sans elle,
  la confession est déterminée par le catalogue d'après le nom et la description
  du dossier.

**Titre de substitution.** Un dossier dont le titre est un texte de remplissage
du registre (« Церковні записи (за каталогом FamilySearch) ») ou seulement un
lieu (« Подільська губ. ») n'est pas empaqueté. Donnez un vrai titre :
`nysh share card <шифра> --title …`. Si verser un dossier portant un tel titre
est une décision délibérée, `--stub-title-ok "pourquoi"` dans `pack` ou `push` ;
la raison part avec le paquet. Dans la liste de `suggest`, de tels dossiers ont le
statut « sans titre », et `push --ready` ne les prend pas.

**Où sont les images.** Quand un dossier a été lu à partir d'une prise de vue
privée — collection d'un chercheur, achetée ou commandée —, le destinataire ne la
trouvera ni sur FamilySearch ni sur Commons. La fiche indique qui détient les
images :

```sh
nysh share card "ДАХмО 230-1-1234" --scans "Колекція дослідника=https://…"
```

Le lien part en premier parmi les liens du paquet, avec la marque `role: scans`,
et dans la banque il figure à côté du texte : c'est là que la personne ira
chercher les images. Comme le reste de la fiche, il est mémorisé ; pour l'effacer —
`--scans ""`.

## Ce qui est lu mais pas encore versé

```sh
nysh share suggest                   # перелік зі статусами
nysh share push --ready              # спакувати й віддати все готове
nysh share suggest --skip "ДАХмО 315-1-1234" --why "платна зйомка"
```

Statuts : **prêt**, **dans la banque sans position des lignes**, **incomplet**
(moins de 80 % des images lues — versé seulement avec `--partial`), **sans
images**. Ce qui est déjà dans la banque est déterminé par l'instantané de la
banque (`nysh share sync`) ; pour les dossiers que l'instantané ne couvre pas —
par le journal des empaquetages. Un refus est mémorisé dossier par dossier : on ne
vous redemandera plus rien sur un dossier que vous avez décidé de ne pas verser.

## Plusieurs dossiers en une fois

`nysh share push` empaquette et verse chaque dossier, plusieurs à la fois, et
affiche une ligne par dossier. `--jobs` dossiers sont empaquetés simultanément (4
par défaut, 8 au maximum), et pas plus de trois partent en même temps vers la
banque : c'est le nombre de versements inachevés que la banque tolère par
personne.

```sh
nysh share push --ready                          # усе, що suggest --ready показує готовим
nysh share push "ДАХмО 315-1-1234" "ДАХмО 315-1-1235"
nysh share push --from perelik.txt --jobs 6      # перелік із файлу
nysh share push --ready --notes                  # і нотатник кожної справи (note push)
nysh share push --ready --wait                   # на стелі пулу дочекатись і віддати решту
nysh share push --ready --dry-run                # лише картки партії: без запису й заливки
```

`--dry-run` montre la fiche de chaque dossier (cote, titre, années, images, voix,
résultat des contrôles, indications de l'inventaire) en un seul processus : vingt
dossiers en une minute ou deux, au lieu d'un `pack --dry-run` séparé pour chacun.
C'est ainsi qu'on vérifie un lot avant de le verser.

Autres options du lot : `--private-ok` verse aussi un dossier marqué `private`
dans le passeport (sans elle, un tel dossier ne quitte pas la machine ; elle ne vaut que pour les dossiers nommés — la sélection `--ready` ne prend pas les dossiers privés),
`--stub-title-ok "pourquoi"` — un dossier au titre de substitution,
`--replace-own --why "pourquoi"` — ce qui a été relu remplace votre contribution
en vigueur sur le même dossier, au lieu de se placer à côté.

Dans le fichier de liste, une ligne = la cote d'un dossier ou un objet JSON des
mêmes champs que ceux qu'accepte `pack` : c'est ainsi qu'on verse un dossier
incomplet avec la raison, et qu'on laisse à la maison une voix superflue.

```
ДАХмО 315-1-1234
{"case": "ДАХмО 315-1-1235", "partial": "прочитано 290 із 408 кадрів"}
{"case": "ДАХмО 315-1-1236", "skip_run": ["315-1-1236-diak_v7"]}
```

Un dossier qui n'a pas pu être empaqueté ou versé n'arrête pas les autres : la
raison se voit sur sa ligne et dans le bilan. À la réponse de la banque
« terminez les versements précédents », le lot patiente de lui-même. Un plafond
qui ne passe pas en quelques minutes (une heure, un jour) arrête le lot, et le
bilan dit quand on peut reprendre. Avec `--wait`, le lot dort lui-même jusqu'à
cette heure (la banque la nomme dans chaque refus de ce genre, jusqu'à un jour)
et verse le reste : ainsi des centaines de dossiers sont versés pendant la nuit
sans surveillance. On peut relancer la même commande : ce qui est déjà versé, la
banque le reconnaît par le hachage du contenu et ne le crée pas une seconde fois.

Pendant qu'il dort, le lot écrit toutes les dix minutes jusqu'à quelle heure il
attend, combien de dossiers sont versés et combien il en reste. Ces lignes vont
dans stderr ; la réponse `--json` ne les contient pas. Le début de chaque pause,
avec les mêmes chiffres, et chaque étape de chaque versement (la requête, le code
de réponse, l'attente demandée par la banque) sont conservés dans
`data/derived/share/upload-steps.jsonl` : on y voit quelle requête a été
refusée. Ce fichier ne sert qu'au dépannage, ses lignes les plus anciennes
disparaissent.

Pour des dizaines de dossiers, c'est plusieurs fois plus rapide que `pack` et
`publish` un par un. Là, chaque étape relance Nyshporka, et les dossiers vont
strictement l'un après l'autre.

## Un microfilm contenant plusieurs dossiers

Sur un microfilm de FamilySearch se trouvent plusieurs dossiers, et un dossier
peut se trouver sur deux microfilms. Un microfilm lu en entier est, avant le
versement, réparti en dossiers selon les limites des images ; les images ne sont
alors ni copiées ni déplacées :

```sh
nysh share rozklasty <тека> --dry-run     # які справи вийдуть із забраної плівки
nysh cases split <тека> --part "<справа>=<перший файл>..<останній файл>"
nysh cases split <тека> --undo            # зняти розкладку
```

Un microfilm récupéré par `share zabraty` est réparti de lui-même si le serveur a
indiqué les limites des dossiers. La lecture du microfilm lui-même n'entre pas
dans la banque en tant que dossier : ce sont les dossiers qui sont versés.

Quand un microfilm a été relu avec un modèle plus récent, et que le dossier est
déjà lu par un plus ancien :

```sh
nysh cases split <плівка> --add-part "<справа>=<перший>..<останній>"   # нове читання — частиною справи
nysh cases split <плівка> --undo-part <ключ справи>                    # зняти лише додану частину
nysh cases refresh                                                       # план: які частини додати
nysh cases refresh --apply                                               # додати
```

Rien n'est effacé : la lecture plus ancienne est masquée, et non supprimée. Un
dossier trop gros pour un seul paquet s'empaquette par segments ; plus de détails
— dans l'[instruction séparée pour l'agent](agents/share-special.md).

## Édition imprimée

L'année d'un journal, d'un annuaire ou d'un livre avec une couche de texte toute
prête est versée comme livre de la banque : `nysh share pack-print <тека зі
сторінками NNNN.txt> --vydannia PEV --year 1880 --title "…" --ocr-by "<звідки
текстовий шар>"`, puis le même `share publish`. Prendre l'édition dans la banque :
`nysh share pull --vydannia PEV --take` (toutes les années) ou avec
`--years 1862-1905`.

## Retirer sa contribution

```sh
nysh share withdraw <номер внеску> --why "чому"
```

Pour une contribution dont la banque n'a pas besoin : mauvais dossier, cote
erronée, versement qui n'aurait pas dû avoir lieu. Tant que personne ne s'en est
servi, elle est retirée aussitôt. Si elle est déjà vérifiée ou s'il y a sur le
dossier des notes d'autres personnes, une demande part à la modération, et la
décision arrive par notification. Une cote erronée est ensuite corrigée par un
`share publish` ordinaire sous la bonne.

## Ce qu'il y a dans un paquet

```
manifest.json    шифра, картка, джерело сканів, знаменник, ваші поля
frames.jsonl     перелік кадрів справи
runs/<прогін>/   NNNN.txt — сторінка, рядок у рядок; плюс паспорт прогону
README.md        пояснення для того, хто відкриє пакет без Нишпорки
```

La géométrie des lignes (`*.lines.json`) part dans un fichier **séparé**,
`….geom.nyshtext` : elle pèse ×10 le texte et n'est utile qu'à celui qui a les
mêmes images.

### Quelles lectures partent

Les voix d'un paquet sont des lectures du dossier, et non tout ce qui se trouve à
côté. Restent à la maison, et `pack` nomme chacune avec la raison :

- les lectures de mesure (marque `control_run` dans le passeport de la lecture) ;
- les essais : une lecture dont toutes les pages figurent dans une lecture plus
  complète **du même modèle** (des parties d'un dossier lues par un même modèle
  partent toutes les deux) ;
- les lectures d'un autre dossier au nom semblable ;
- les lectures reçues d'autrui — c'est leur auteur qui les verse, pas vous ;
- celles que vous nommez : `--skip-run <прогін>`.

### Le dénominateur — le champ principal

Le manifeste indique **combien d'images compte le dossier et combien ont été
lues**, avec quel modèle, et si l'orientation a été vérifiée. Sans cela, le décodage d'autrui donne en masse de faux « rien trouvé » : quelqu'un fait un grep sur trois
pages prises pour trois mille, ne trouve pas le nom — et ferme honnêtement la
piste, en ayant tout fait correctement.

C'est pourquoi un paquet avec un décodage incomplet ou sans nom de modèle ne se
construit tout simplement pas. Si vous avez lu une partie exprès, dites pourquoi :

```sh
nysh share pack "ДАХмО 315-1-1234" --partial "лише аркуші з нашим селом"
nysh share pack "ДАХмО 315-1-1234" --frames 408        # число кадрів справи, якщо пакувальник його не знайшов
```

## Vos champs

```sh
nysh share pack "ДАХмО 315-1-1234" \
  --as "sergiy" --contact "t.me/…" \
  --note "читав Дяком, останні аркуші підмокли" \
  --link "звідки скани=https://…" \
  --extra "plivka=105208823"
```

- `--note` — texte libre ; il parvient au lecteur et figure dans le README du
  paquet.
- `--link` — « libellé=adresse » ou simplement le lien ; le plus utile est celui
  qui mène aux scans. Une adresse contenant `=` (lien FamilySearch) est prise en
  entier.
- `--extra` — des paires « clé=valeur » que le format transportera intactes. Une
  paire sans `=`, avec une clé vide ou nommée deux fois — c'est un refus, et non
  une omission silencieuse.

## Ce qui n'entre pas dans le paquet

L'empaqueteur prend **seulement** les pages de texte et le passeport de la lecture
— et, du passeport, seulement les champs utiles au destinataire : modèle, moteur,
écriture, nombre de pages traitées. Ne partent pas : les chemins de votre disque,
les notes de travail (`*_note`, explications des mesures, historique des
fusions), les extraits de sauvetage, les journaux, la quarantaine, le stockage des
pages, les verdicts, le canon.

On peut voir exactement ce qui partira avant la construction :

```sh
nysh share pack "ДАХмО 315-1-1234" --dry-run
```

## Carnet du dossier

Outre le texte, on sait souvent sur un dossier autre chose, utile à quiconque
l'ouvrira : ce que contient vraiment le registre, où l'inventaire des archives
s'est trompé dans le titre ou les années, où se trouve une copie. S'y ajoute aussi
une ligne que la machine a lue de travers et que vous avez vérifiée sur le scan.
Tout cela, c'est le carnet du dossier. Il se trouve à côté des feuillets examinés
et part dans Supriaha **séparément du texte** : on peut aussi l'ajouter à un
registre versé par quelqu'un d'autre.

```sh
nysh note add "ДАХмО 315-1-1234" --kind about --text "Метрична книга Покровської церкви, 1834–1836" --share
nysh note add "ДАХмО 315-1-1234" --kind catalog-error --field years --archive-says 1834 --actually "1834–1836" --share
nysh note add "ДАХмО 315-1-1234" --kind copy --other "ДАВіО 904-24-55" --text "копія в консисторії" --share
nysh note read "ДАХмО 315-1-1234" 0031 --line 153 --text "урожденная Прухницкая" --share

nysh note push "ДАХмО 315-1-1234" --dry-run   # що поїде
nysh note push "ДАХмО 315-1-1234"             # віддати
nysh note pull "ДАХмО 315-1-1234"             # що дописали інші
```

Dans Supriaha ne part que ce qui est marqué `--share`, ainsi que la liste des
feuillets examinés, sans vos commentaires. Le familial — « mon grand-père est
inscrit ici » — écrivez-le en `--kind note` : une telle entrée ne part jamais, et
la banque n'acceptera pas une entrée contenant des mots familiaux, même marquée.
Sur la page du registre, le carnet est affiché séparément du texte et n'entre pas
dans le nombre de pages lues : ce qui est vérifié à l'œil, ce sont des lignes
choisies, et non un dossier lu.

Une ligne vérifiée part dans Supriaha avec son extrait — la découpe de cette ligne
dans le scan, en JPEG gris, si le scan du dossier se trouve sur votre ordinateur
(sans lui, la ligne part seulement en texte). **En partageant des lignes
vérifiées, vous acceptez que le propriétaire de Nyshporka les utilise pour
entraîner les modèles de reconnaissance.** Les extraits ne sont pas transmis aux
autres utilisateurs et ne sont pas affichés sur la page du registre ; le texte de
la vérification est visible par tous. Une entrée retirée (`nysh note retract` puis
`note push`) retire aussi l'extrait de la banque.

## Recevoir le paquet de quelqu'un d'autre

!!! tip "Si vous passez par un agent"
    La skill `pull-case` conduit l'agent de `pull` jusqu'à la recherche dans ce
    qui a été reçu et énonce à voix haute le niveau de correspondance : ce qui,
    dans le texte d'autrui, se placera sur vos images, et ce qui ne servira qu'à
    la recherche.

```sh
nysh share inspect <файл або адреса>     # подивитись, нічого не розкладаючи
nysh share import <файл або адреса>      # прийняти
nysh share geometry <….geom.nyshtext>    # докласти рамки рядків
```

On peut ne pas prendre les paquets à faible correspondance avec vos images (les
niveaux — dans la section ci-dessous) pour une seule réception :
`--require exact|by-name|by-position|text-only`, et de façon permanente — par le
champ de profil `--accept-min`. Un paquet plus faible que l'exigence est mis de
côté, `--force` ne lève pas cette vérification ; une série ne tient pas de tels
paquets pour un échec et indique dans le bilan combien ont été pris sans `exact`.

Ce qui a été reçu peut être retiré : `nysh share drop <справа|шифра|прогін>` sans
`--confirm` montre seulement ce qui sera supprimé. Ne sont retirées que les
lectures marquées « з пулу » (de la banque) (les vôtres, la commande ne les
touche jamais) : le texte dans le stockage, l'index, les extraits, les liaisons
manuelles, les répertoires des lectures. Le paquet-preuve dans `data/share/inbox`
reste, car des citations peuvent s'y appuyer ; pour le supprimer — `--drop-inbox`.

Un dossier vous a aidé ? Remerciez son auteur par un cœur de fer :

```sh
nysh share thanks "ДАХмО 315-1-1234"
nysh share thanks "ДАХмО 315-1-1234" --za predok --confirm
nysh share thanks
```

La première commande montre qui vous remerciez et pour quoi, la deuxième donne le cœur, la troisième
liste les cœurs donnés et reçus. Un cœur de fer se donne seulement pour un dossier pris dans Supriaha
avec votre clé, une fois par dossier, jusqu'à 10 par jour. Quelques mots à l'auteur (`--note`) sont
facultatifs ; il les voit après vérification. Votre nom ne lui est pas montré.

Le paquet vient d'une personne que vous ne connaissez pas, et le récepteur ne le
croit pas sur parole :

- **les contrôles mesurent le contenu, et non la déclaration** : pages, lignes et
  empreinte du texte sont calculées à partir du paquet lui-même, et un paquet qui
  déclare plus qu'il ne contient ne passe pas ;
- **un défaut du paquet entraîne un refus avant toute écriture** : un chemin hors
  de `runs/<прогін>/<файл>`, un nom interdit sous Windows, un lien, un fichier trop
  gros — et rien n'est écrit sur le disque ;
- seules les lectures nommées dans le manifeste sont déployées, et seulement le
  texte avec son passeport ; le passeport est nettoyé selon la même liste
  blanche ;
- **votre propre lecture n'est jamais écrasée** — même avec `--force`. Une lecture
  portant le même nom (sans tenir compte de la casse) — c'est un refus. `--force`
  ne remplace qu'un paquet reçu auparavant ;
- un paquet récupéré à une adresse du catalogue est vérifié avec son sha256
  (`share pull --take` le fait lui-même ; pour `import` et `geometry` par adresse —
  `--sha256`) : un fichier substitué dans le stockage après que la banque l'a
  accepté n'est pas reçu.

## Dans quelle mesure le texte d'autrui se place sur vos images

La clé du dossier ne convient pas pour cela : elle est formée à partir du nom du
répertoire et de votre référentiel d'archives, si bien que chez deux personnes le
même registre obtient des clés différentes. C'est pourquoi le paquet contient la
liste des images et l'empreinte de la prise de vue, et Nyshporka **mesure** la
correspondance et l'annonce clairement :

| niveau | ce que cela signifie | ce qui fonctionne |
|---|---|---|
| `exact` | toutes les images concordent (empreinte ou identifiant FamilySearch), ou l'empreinte de la prise de vue sur au moins trois images | tout, y compris les extraits et la géométrie d'autrui |
| `by-name` | les noms et le nombre concordent | tout, sauf la géométrie d'autrui |
| `by-position` | seul le nombre, ou une partie des images, concorde | la page oui, l'extrait est douteux |
| `text-only` | pas d'images, ou des images différentes | recherche, page, cote |

La géométrie d'autrui ne se place que sur le texte de **la même contribution** et
seulement avec `exact` ; sinon — refus avec explication (`--force`, si vous êtes
sûr de vous).

`text-only` n'est pas un échec, mais le cas d'usage le plus fréquent : vous trouvez
le nom dans le texte d'autrui, vous voyez le dossier et le numéro du feuillet — et
vous allez regarder le scan lui-même à la source.

!!! danger "Un même nom de fichier ne signifie pas la même image"
    Un staging à plat renumérote les pages : deux prises de vue d'un même registre
    donnent facilement les mêmes noms pour un contenu différent. C'est justement
    pourquoi le niveau n'est jamais relevé sur une supposition.

## « Rien trouvé » dans votre texte et dans celui d'autrui ne pèse pas pareil

Les lectures reçues sont marquées, et la recherche le dit :

```
знаменник: кадрів 3772 · прочитано 3770 · у сторі прогонів 2 із 2 …
з них чужий декод: прогонів 2 із 2 · сторінок 3770 · від oksana
```

Le texte d'autrui a été lu par un autre modèle, personne ici ne répond de son
exhaustivité, et on ne peut le faire relire qu'en le demandant à celui qui l'a
donné. Si rien n'y a été trouvé, cela pèse moins qu'un résultat vide dans votre
propre texte lu — et cela doit se voir.

## La banque

```sh
nysh share pull                     # огляд пулу: архів · фонд · опис, справ і сторінок
nysh share pull "Слобідка"          # що є в каталозі
nysh share pull "ДАХмО 315-1-1234" --take
nysh share pull --repo RGIA --fond 592           # серія: що в ній є
nysh share pull --repo RGIA --fond 592 --take    # і прийняти всю
nysh share pull --z-fayla perelik.txt --take     # список шифр і серій з різних фондів одним процесом
nysh share stats --catalog          # хто скільки вніс
nysh share sync --repo DAHMO --fond 315   # зріз для колонки «пул» у `cases fond`
```

Le catalogue est l'API `https://api.nyshporka.online/v1`. Un miroir à vous ou un
serveur de test se définit par la variable `NYSHPORKA_TOLOKA` ou l'option
`--base` ; la clé de Supriaha **ne part pas** vers une telle adresse — ni depuis le
trousseau, ni depuis `NYSHPORKA_SUPRIAHA_TOKEN`. Votre propre serveur doit être
nommé explicitement : `NYSHPORKA_SUPRIAHA_TRUST=https://хост[:порт]` — HTTPS
uniquement et correspondance exacte de l'adresse ; la clé de Supriaha part alors
vers lui. La boucle locale de cette machine (`127.0.0.1`, `localhost`) est de
toute façon considérée comme sûre.

Dans le fichier `--z-fayla`, une ligne = la cote d'un dossier (« ЦДІАК 127-1012-8 »)
ou une série (« ЦДІАК 57-2 », « ЦДІАК 57 ») ; `#` commence un commentaire. C'est
plus rapide qu'un appel séparé pour chaque dossier.

La banque délivre les paquets selon une norme. Quand elle est épuisée, la commande
affiche le texte de la banque et l'heure après laquelle recommencer ; la série
s'arrête au premier refus de ce genre, au lieu de s'y heurter à chaque dossier.
Relancez la même commande plus tard.

`sync` avec `--repo`/`--fond` ajoute l'instantané d'un seul fonds à celui qui
existe ; pour les fonds que l'instantané ne couvre pas, la colonne « пул »
(banque) indique « on ne sait pas », et non « absent ».

Un refus de la banque (contrôles, quota journalier), Nyshporka l'affiche avec les
mots du serveur et, en cas de plafond, aussi l'heure après laquelle recommencer.
Quand le même texte est déjà dans la banque, `publish` indique
s'il a été accepté, refusé autrefois ou s'il n'est pas encore terminé — « déjà
dans Supriaha » ne signifie que le premier cas.

## Opérations sur le serveur

La banque exécute certaines opérations sur le serveur : on peut les lancer, les
suivre et récupérer les fichiers. Les noms, descriptions et indications viennent
du serveur.

```sh
nysh share vyklyky                              # перелік від сервера
nysh share vyklyk <код> --param ключ=значення   # запустити; друкує номер виклику
nysh share vyklyk <код> --stezhyty --do <тека>  # дочекатись кінця й забрати файли
nysh share vyklyk-stan 123                      # стан виклику
nysh share vyklyk-skasuvaty 123                 # скасувати
nysh share vyklyk-rezultat 123                  # повний результат готового виклику
nysh share vyklyk-rezultat 123 --vse --do файл.jsonl   # усі сторінки великої видачі — у файл
nysh share kartky файл.jsonl --do <тека>        # картки текстом, порціями; з позначкою, чи справу вже знає канон
nysh share vyklyk-dia 123 --hrupa 41 --vyrok shum      # позначити рядок результату
nysh share vyklyk-dia 123 --zakryty             # закрити виклик, що ведеться щодня
nysh share dovidka                              # інструкція від сервера для агента
nysh share zabraty 123 --do <тека> --stezhyty   # забрати результат виклику
```

Les marques des lignes de résultat sont posées par la personne, après avoir
regardé le scan : `shum` — sur le scan il y a un autre mot, le moteur s'est trompé
(une telle marque aide tous ceux qui cherchent la même chose) ; `skhovaty` — le
mot est authentique, mais n'est pas celui que vous cherchez (il ne masque que
dans votre liste) ; `znyaty` — retirer la marque. Quels appels acceptent des
marques, c'est le serveur qui le décide.

Ce qui vous attend et comment tout récupérer d'un coup :

```sh
nysh share hotove                               # готове до забору й те, що ще йде
nysh share zabraty --usi --do <тека>            # усе готове, кожен виклик у свою підтеку
nysh share zabraty --usi --do <тека> --stezhyty # і далі чекати, доки не закінчиться все
nysh share vyklyk-pochaty 123                   # згода почати виклик, що чекав на перегляд
```

Le client mémorise sur cette machine les numéros de vos appels non clos. Au début
d'une session, l'assistant n'en voit que le nombre, sans requête réseau ; ce qui
est prêt, il le demande au serveur par la commande `share hotove`. De même, après
le premier `share dovidka` réussi, chaque nouvelle session lui rappelle cette
commande, et dans le répertoire de l'agent existant se place une courte skill
`supriaha-operatsii` : quand l'appeler et quoi demander. C'est le serveur qui la
fournit, chaque `dovidka` la met à jour, et un refus définitif du serveur la retire.

Sans `--kliuch`, la commande crée elle-même une clé d'idempotence ; une nouvelle
exécution avec la même clé renvoie le même appel.

`zabraty` télécharge les archives, vérifie chaque fichier d'après la liste du
serveur (sha256) et ne place dans le répertoire que ceux qui concordent. Ce n'est
qu'alors que le serveur entend « récupéré » et supprime l'archive. Un fichier qui
ne concorde pas n'est ni placé ni confirmé : une nouvelle exécution le reprendra, et
ce qui est déjà en place ne sera pas retéléchargé. Le passeport fourni par le
serveur se trouve dans `_supriaha_vyklyk.json` du répertoire ; la personne ne voit
affichée que l'indication qui s'y trouve, s'il y en a une.

Ce que la commande ne fait pas :
- **elle n'écrase pas ce qui appartient à autrui.** Un fichier déjà présent dans le
  répertoire avec un autre contenu reste en place, et la commande le signale comme
  conflit ;
- **elle n'accepte pas les noms dangereux.** Un nom avec des répertoires, un
  disque (`C:…`), un périphérique Windows (`NUL`, `CON`) ou un nom de répertoire
  réservé n'est pas placé du tout ;
- **elle ne décompresse pas les archives compressées et ne prend pas de fichiers
  de plus de 200 Mo.**

Si tout n'a pas été récupéré (écart ou conflit), la commande se termine par une
erreur. L'adresse de l'archive vit une heure : la commande remplace d'elle-même une
adresse périmée par une neuve. Avec `--stezhyty`, elle patiente pendant les brèves
pannes du serveur, et abandonne jusqu'à la prochaine exécution une archive qui
n'a pas concordé trois fois de suite.

## Clés : un nom de famille dans tous les registres de Supriaha {#kliuchi}

Les Clés cherchent un nom de famille dans le texte de tous les registres de la
banque et répondent dans quels registres il figure. La recherche se fait sur le
serveur d'après des graphies normalisées, sans modèle de langue. Vos propres
dossiers lus, comme avant, se cherchent avec `nysh text find`.

Les Clés sont accessibles selon un tarif ou en échange de contributions à Supriaha
à partir de 50 000 pages. Ce qui vous est ouvert, `nysh share vyklyky` le montre.

Le serveur n'ajoute pas de graphies de lui-même : ce qui n'est pas nommé n'a pas
été cherché. C'est pourquoi la requête énumère les cas, la forme féminine,
l'ancienne orthographe, la transcription latine et polonaise, les fautes
habituelles du scribe. Jusqu'à 20 graphies, un seul nom de famille par appel.

```sh
# які книги: відповідь одразу
nysh share vyklyk poshuk.kliuchi --param prizvyshche="Гнатюк,Гнатюка,Гнатюкъ,Hnatiuk" \
    --param misce="Струсів" --param oblast="Тернопільська"
nysh share vyklyk-rezultat <номер> --vse --do kliuchi.jsonl

# ще й згадки з рядками: іде у фоні, зазвичай 1–3 хвилини
nysh share vyklyk poshuk.riadky --param prizvyshche="Гнатюк,Гнатюка,Гнатюкъ,Hnatiuk" \
    --param misce="Струсів" --param oblast="Тернопільська"
nysh share vyklyk-stan <номер>
nysh share vyklyk-rezultat <номер> --vse --do zghadky.jsonl
```

Ce qu'il faut savoir sur le résultat :

- Le village et la région sont nécessaires : un appel complet lit jusqu'à 60
  registres ou 120 Mo de texte, dans l'ordre « village avec le nom de famille,
  puis la région, puis le reste ». Les registres au-delà de la limite restent dans
  la liste avec la mention `ne_prochytano` : cela veut dire « non lu par cet
  appel », et non « absent ».
- Le résultat a un dénominateur : combien de registres dans la banque, combien avec
  chaque graphie, pourquoi un registre est entré dans la liste. Avant de conclure
  « le nom n'y est pas », regardez-le.
- Le lieu « Біла » trouve aussi « Біла Церква » ; vérifiez les lieux du registre.
- Une mention est une indication, et non un fait : la ligne et la page se vérifient
  sur le scan. Les Clés sont construites à partir du texte de la machine, et le
  moteur estropie le milieu du mot ; un registre de village sans mentions vaut donc
  la peine d'être pris en entier (`nysh share pull "<шифра>" --take`) et fouillé
  avec `nysh text find`.
- Les mêmes paramètres renvoient, pendant une semaine, le même appel : conservez
  la réponse dans le répertoire de la recherche, au lieu de la redemander.

La skill `kliuchi` conduit l'agent par ce même chemin.

## Miroir et filtre de rebut {#dzerkalo}

Le Miroir est l'une des opérations sur le serveur : il assemble des groupes de
mentions d'un mot dans les registres de la banque. Parmi les mentions, il y a
beaucoup de rebut : un volost, un prénom, une formule, un bout de mot, et non le
nom de famille d'une personne. Le filtre donne à chaque groupe une note « le mot
est employé comme nom de famille » et compose un fichier ordonné par note : en
haut, les mentions authentiques les plus probables, en bas, le rebut le plus
probable.

```sh
nysh share vyklyk-rezultat 123 --param view=groups --vse --do mirror.jsonl
nysh share filtr mirror.jsonl --napysannia "Гнатюк" --napysannia "Hnatiuk"
```

Le résultat est `mirror.jsonl.filtr.jsonl` (un autre emplacement — `--do`). Le
filtre ne retire rien et n'a pas de seuil : une note basse veut dire « à regarder
en dernier », et non « ce n'est pas lui ». La décision sur une ligne est prise par
la personne, et la marque se pose par la commande `vyklyk-dia`. Le filtre est
expérimental. Sur la référence du Miroir, il a écarté 51 % du rebut sans perdre de
mentions authentiques ; le point « sans perte » a été mesuré sur un seul nom de
famille, c'est pourquoi dans le paquet il n'est pas un seuil, mais seulement un
ordre de passage.

Le calcul est fait par Nyshporka elle-même sur votre processeur, sans carte
graphique : environ 26 ms par groupe sur deux fils, de sorte qu'un résultat de
dizaines de milliers de groupes prend jusqu'à une heure. Cela demande le
complément `filtr` (`nysh update` le conserve) et des poids d'environ 470 Mo, qui
se téléchargent au premier appel ou par la commande `nysh share filtr --vahy`.

## Inventaire d'un fonds depuis Supriaha

L'inventaire d'un fonds est la liste de tous les dossiers du fonds avec le titre,
les années et l'endroit où le scan est en ligne. Un inventaire versé dans
Supriaha peut être pris tout prêt, sans le collecter soi-même :

```sh
nysh registry remote                          # які фонди є в Супрязі і станом на коли
nysh registry pull --repo DAHMO --fond 315    # взяти фонд
nysh registry pull                            # дотягнути всі взяті, лише змінене
```

Votre inventaire sur le disque l'emporte sur celui qui a été pris. Pour les
inventaires que Supriaha cherche d'après les titres des dossiers, voir la page
[Zasiky](zasiky.md).

## La trace des échanges

`data/share/journal.jsonl` garde la mémoire de ce qui est arrivé d'où et de ce qui
est parti où, et les paquets reçus restent dans `data/share/inbox`. Ce n'est pas
du suivi pour le suivi : un fait tiré du décodage d'autrui et inscrit dans le canon
doit s'appuyer sur un fichier permanent — sinon la citation reste en l'air dès que
vous supprimez le téléchargement.

```sh
nysh share list          # журнал
nysh share stats         # скільки віддано, скільки прийнято, від кого
```

## Licence

Le paquet indique à quelles conditions le texte est versé et, à part, les conditions de
la source des scans (`--source-terms`), s'il y en a. Les nouvelles contributions ont une seule
licence de texte, `CC-BY-NC-SA-4.0` ; le fonds n'en accepte pas d'autre, et `--license` avec un
autre nom est refusé. Un profil qui portait une autre licence est basculé par Nyshporka, qui le
dit une fois.
Les contributions déjà versées gardent leur licence, notamment CC0-1.0.

Un compte sans adresse e-mail confirmée ne transmet des dossiers que sous `CC0-1.0` : la
licence d'un tel compte est indiquée par le fonds, et le profil bascule de lui-même. Avant
la transmission, le fonds doit avoir votre propre réponse « J'accepte » aux
[conditions de Supriaha](https://nyshporka.online/fr/supriaha/umovy). Si elle manque,
Nyshporka n'empaquette et n'envoie rien et indique la page des conditions : ouvrez-la,
connectez-vous avec le même compte, lisez les conditions et appuyez sur « J'accepte », puis
relancez la commande. Le même bouton accepte aussi les conditions de Zasiky. Un agent
n'accepte pas les conditions à votre place.
