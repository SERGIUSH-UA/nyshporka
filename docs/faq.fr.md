# Questions fréquentes

## Scans et espace disque

### Faut-il télécharger tous les scans sur l'ordinateur ?

Oui. Pour lire un feuillet, le modèle le découpe en lignes et parcourt chacune
d'elles — ce sont des dizaines d'accès au fichier pour une seule page ; on ne lit
pas ainsi « à la volée » depuis le site d'une archive.

### Si je supprime ensuite les scans, les informations seront-elles effacées ?

Pas toutes. **Restent** le texte lu, le suivi de ce qui a été examiné, les
trouvailles et les notes : ils se trouvent dans le répertoire de travail de
Nyshporka, et non dans le répertoire des scans, et la recherche dans le texte
continue de fonctionner. **Disparaissent** les extraits et la possibilité de
regarder un candidat à l'œil ou de relire le dossier avec un autre modèle.

Avant de libérer de la place, menez donc le dossier à son terme. Moins coûteux :
déplacer le répertoire sur un disque externe et le signaler à l'assistant
(`nysh roots add "E:\скани"`) : le dossier ne disparaîtra pas des listes.

### Combien de place faut-il ?

L'application avec les modèles de lecture — environ 3 Go. Les scans — autant
qu'il y en a (un feuillet de registre paroissial pèse 2–8 Mo). Le texte lu —
quelques Mo par dossier.

### Les archives ont fourni un PDF, et non des pages séparées

Il n'y a rien à découper : on peut placer le PDF tel quel dans le répertoire du
dossier, les pages sont converties en images avant la lecture, et ce sont les
pages qui sont comptées, non les fichiers. Les images isolées sont acceptées aux
formats `jpg`, `png`, `tif`, `webp`. Un livre imprimé avec une couche de texte
(par exemple, depuis Чтиво) n'a pas besoin de modèle : le texte est déjà là.

### Quelqu'un a déjà lu le dossier dans Supriaha. Faut-il le relire ?

Non : le texte tout prêt se prend dans [Supriaha](share.md) (`nysh share pull`),
et la recherche y fonctionne aussitôt. Mais les extraits du scan exigent vos
images : c'est pourquoi Nyshporka vérifie si le texte d'autrui s'y superpose, et
nomme les dossiers sans images dans une liste « placez les images — et acceptez
de nouveau ». Pour ne prendre que ce pour quoi des extraits seront possibles, il
y a `nysh share setup --accept-min exact`.

## Archives

### Peut-on travailler avec les scans de n'importe quelles archives ?

Oui, tout de suite : les codes de toutes les archives régionales et centrales
d'Ukraine figurent déjà dans le référentiel, si bien que la cote `ДАКО 13-1-1`
est acceptée sans réglage. Le référentiel contient aussi des archives et des
bibliothèques polonaises, lituaniennes, lettones, biélorusses et hongroises. La
seule différence est de savoir si Nyshporka sait parcourir elle-même le
catalogue des archives : elle cherche et télécharge des dossiers dans ARCHIUM
(ДАХмО, ЦДІАК, ЦДАВО, ЦДАГОУ, ЦДАМЛМ, Kiev, Kropyvnytskyï, Lviv, Poltava et
d'autres archives), sur les sites des archives régionales (Odessa,
Dnipropetrovsk, Kharkiv, Mykolaïv, Kherson, Louhansk, Rivne, Soumy), dans
Wikimedia Commons et à « Babyn Yar ». Ce que sait faire chaque source et où sont
ses limites — `nysh sources` ; pour une archive sans catalogue prêt, demandez à
l'assistant.

### Nyshporka télécharge-t-elle des dossiers depuis FamilySearch ?

Non, et elle ne le fera pas : cela exige une session active dans le navigateur,
et le téléchargement en masse est contraire aux règles du service. À la place,
il existe un **index des microfilms** : quel village se trouve sur quelles
images de quel microfilm. Il répond à « où sont les registres paroissiaux de mon
village » sans téléchargement, mais pour l'instant il ne couvre que la Moldavie.

Si les images d'un microfilm se trouvent déjà sur votre disque, on peut les
prendre en compte comme un dossier :
`nysh case <тека> --shifra "<архів фонд-опис-справа>" --dgs <номер
групи зображень>`. Le numéro sera inscrit dans le passeport comme source des
scans.

## Lecture

### Faut-il une carte graphique ?

Non. Sans elle, la lecture dépend du processeur, et la vitesse dépend de lui et
du nombre de lignes sur la page : de ~20 secondes à quelques minutes par page.
Avec une carte graphique — ~10–15 secondes. Un gros dossier peut être lu sur une
[machine louée](cloud.md).

### Comment lire plusieurs dossiers d'affilée sans rester à côté ?

Les mettre en file d'attente : `nysh queue add <справи>`, puis `nysh queue run`.
La file traite les dossiers l'un après l'autre ; si l'un d'eux ne peut pas
avancer (cote manquante, source qui ne fournit pas les images), il attend votre
décision, et la file passe au suivant. `nysh queue` montre où en est chaque
dossier et combien il en reste. Pour arrêter après le dossier en cours :
`nysh queue stop` ; après un arrêt ou un ordinateur éteint, `nysh queue run`
reprend au même endroit.

### Le texte sort avec des erreurs — c'est une panne ?

Non, c'est la limite de la technologie sur ce type de matériau. Sur la cursive
des XVIIIe–XIXe siècles, la machine confond un quart à un tiers des lettres :
« Franciszka Lubkowskiego » devient « Francisrha Lubhoustrio90 ». Le texte sert à
**chercher** — la recherche est approximative et trouve un nom estropié —, et ce
qu'on a trouvé, on le regarde sur le scan.

### Pourquoi deux modèles pour le cyrillique ?

Diak (la nouvelle génération s'appelle Diak-Litopysets) lit les mêmes lignes que Pysar, mais se trompe **autrement** : il s'en tient
davantage aux traits eux-mêmes là où Pysar substitue un mot vraisemblable.
Ensemble, ils trouvent plus que chacun séparément.

### Nyshporka lit-elle les registres polonais, le latin, le XXe siècle ?

Les modèles sont entraînés sur la cursive des XVIIIe–XIXe siècles d'archives
ukrainiennes, moldaves et polonaises. L'écriture latine (notariat, registres
catholiques) est lue par Skryba. Sur une écriture que le modèle n'a pas vue, les
erreurs sont plus nombreuses — chez Skryba, sur des mains inconnues, environ une lettre
sur sept. Pour chercher un nom de famille, cela suffit le plus souvent ; pour
une citation littérale, non : il vaut donc la peine de vérifier à l'œil le
premier dossier d'un nouveau type de matériau. Affiner le modèle sur votre
écriture — [c'est possible](train.md). Pour les écritures étroites, il existe des
[spécialistes](specialists.md) : par exemple, Lohofet lit le cyrillique roumain
(moldave) de la Bessarabie.

### Nyshporka lit-elle bien les chiffres ?

Les chiffres du texte lu ne sont pas des faits. Depuis la version 0.53, le moteur
voit entière, et non rognée sur les côtés, une cellule étroite de tableau
contenant un nombre (année, âge, numéro, somme), et les nouvelles lectures lisent
mieux ces nombres. Les anciennes lectures sont restées telles quelles : un
dossier avec des tableaux peut être relu. Un nombre à plusieurs chiffres,
vérifiez-le quand même sur le scan : la machine s'y trompe avec autant
d'assurance que sur un mot.

## Assistant

### Peut-on se passer d'assistant ?

Pour les choses simples, oui : dans l'application du navigateur, on peut
consulter les ouvrages de référence, le texte lu et ce qui a été trouvé. Mais
pour aller de « où chercher » à « voici votre ancêtre », Nyshporka est conçue
pour travailler avec un assistant : il fait des dizaines d'étapes qui, à la
main, prendraient des jours.

### Existe-t-il un serveur MCP ou un plugin pour mon assistant ?

Il n'y a pas de serveur MCP : il a été retiré, car la ligne de commande suffit à
l'assistant. Il travaille avec Nyshporka par les commandes `nysh` et par des
**skills** — des méthodes de travail toutes prêtes (comment lire un dossier,
comment chercher un nom, où creuser) que le paquet installe lui-même :
`nysh skills install --user` (pour Codex et les autres — `--target <тека>`, voir
[l'installation](install.md#inshi-pomichnyky)). Conviennent Claude Desktop,
Claude Code, Codex et tout assistant qui lit les skills au format SKILL.md. Si
Nyshporka a un jour été connectée comme serveur MCP, retirez-la des réglages de
l'assistant (`claude mcp remove nyshporka`) ; `nysh migrate` indiquera où elle est
encore inscrite.

### Que fait l'assistant, et que fait Nyshporka ?

La lecture du manuscrit et la recherche, c'est Nyshporka qui les fait sur votre
ordinateur — cela ne coûte rien, seulement du temps. L'assistant décide de la
suite, lance les étapes, trie les occurrences trouvées et explique le résultat.
Des yeux, il ne lit que les extraits des passages retenus ; en entier,
seulement lors du **dépouillement des actes en champs** (dates, noms,
rôles) : environ 84 mille tokens par scan, soit, pour un registre de deux cents
feuillets, des millions de tokens — et il faut deux passages. Toute la chaîne —
[« Comment ça marche »](how-it-works.md) (en ukrainien).

## Supriaha

### Comment trouver vite un nom de famille dans tous les registres de Supriaha ?

Il y a pour cela les **Clés** (Kliuchi) : l'assistant demande à Supriaha dans
quels registres figure le nom de famille et, si besoin, montre les lignes des
mentions elles-mêmes. Indiquez le nom de famille dans toutes ses graphies.
L'accès aux Clés se fait selon un tarif ou en échange de contributions à
Supriaha à partir de 50 000 pages. Le mode opératoire figure dans la
[section « Clés »](share.md#kliuchi).

La recherche dans votre propre texte lu ne dépend pas des Clés : `nysh text find`
cherche dans tout ce qui se trouve sur votre ordinateur, y compris ce qui a été
pris dans Supriaha.

## Argent et confidentialité

### Combien ça coûte ?

Nyshporka, Supriaha et les modèles de lecture sont gratuits, le code est libre
(AGPL-3.0). Vous ne payez que l'assistant (son abonnement) et, si vous le
souhaitez, la location d'une machine pour la lecture — le coût est affiché
**avant** la location. On peut soutenir le projet volontairement par l'icône en
forme de cœur en haut de la fenêtre de l'application : le serveur, le stockage
et le développement sont payés par les contributions de ceux qui le soutiennent.
Il n'y a ni rappels ni fenêtres surgissantes.

### Peut-on se faire payer pour une recherche faite avec Nyshporka ?

Oui, si c'est vous-même qui faites la recherche. Les poids des modèles publiés
depuis la version 0.37 sont sous licence CC BY-NC-SA 4.0 avec une autorisation
supplémentaire : une personne physique peut les utiliser pour des recherches
généalogiques payantes qu'elle effectue elle-même, y compris à la demande de
clients. L'autorisation ne s'étend pas aux organisations (personnes morales) et
ne donne pas le droit d'intégrer les poids dans le produit, le service ou l'API
d'un tiers, de donner à des tiers un accès à la reconnaissance comme service, ni
de les diffuser au sein d'un produit commercial. Il faut pour cela une
autorisation écrite de l'auteur ou une licence commerciale (contact — dans la
licence ci-dessous). Les poids publiés avant la 0.37 restent sous CC BY-SA 4.0
et, à ses conditions, conviennent aussi à un usage commercial. Les conditions
exactes — dans
[`LICENSE-MODELS.md`](https://github.com/SERGIUSH-UA/nyshporka/blob/main/LICENSE-MODELS.md).

### Mes scans sont-ils envoyés quelque part ?

Non. Il n'y a pas de télémétrie, et aucun compte n'est nécessaire pour
travailler. Les scans, le texte lu et les notes se trouvent dans un répertoire
sur votre disque. Nyshporka ne va sur le réseau que quand vous le lui demandez :
recherche dans les catalogues, téléchargement d'un dossier, installation des
modèles, mise à jour. La liste complète —
[politique de confidentialité](https://github.com/SERGIUSH-UA/nyshporka/blob/main/PRIVACY.md).
Seuls les téléchargements des poids de modèles sont comptés : quel modèle et quelle
version, première installation ou mise à jour, système ; l'adresse IP n'est pas conservée.

On ne peut partager ce qui a été lu dans [Supriaha](share.md) qu'après s'être
connecté (`nysh share login`) et uniquement avec votre accord : ce qui part,
c'est le texte lu par la machine et la description du dossier. Les scans du
dossier et les notes ne vont jamais dans le paquet. Ce qui partira est visible
avant l'envoi : `nysh share push --dry-run` ne verse rien. Consulter la banque avant chaque lecture et verser
automatiquement ce qui a été lu — ces deux modes sont désactivés par défaut,
c'est vous qui les activez (`nysh share setup`).

### Peut-on transférer une recherche sur un autre ordinateur ?

Oui. Sur l'ancienne machine, fermez la fenêtre de Nyshporka et lancez
`nysh workspace export <répertoire sur un disque>` : la copie est vérifiée
fichier par fichier, et un nouveau lancement vers le même répertoire ne copie
que ce qui a changé. `--with-roots` ajoute les répertoires de scans situés hors
de l'espace de travail, `--with-data` les référentiels et les poids des modèles
pour une machine sans Internet. Sur la nouvelle machine, installez Nyshporka et
lancez `nysh workspace import <répertoire de la copie>` : l'espace est restauré,
les répertoires de scans rejoignent leurs nouveaux emplacements, et la commande
indique ce qu'il reste à faire (moteurs de lecture, connexion à Supriaha). La
description de chaque dossier se trouve dans le répertoire du dossier lui-même :
un dossier isolé peut toujours être transmis à un collègue par simple copie.

## Mise à jour et suppression { #onovlennia }

### Comment mettre à jour ?

Demandez à l'assistant ou lancez `nysh update --check` — la commande dira s'il
existe une version plus récente et avec quelle ligne mettre à jour sur votre
machine précisément. Sous Windows, le plus simple est de télécharger le nouvel
installateur et de le lancer par-dessus : la recherche, les modèles et les
ouvrages de référence restent en place. Autrement — `nysh update` (fermez
d'abord l'application) ou le bouton « Оновити зараз » (Mettre à jour maintenant)
sur l'écran « Оновлення » (Mises à jour) (menu « Сервіс ») : la console se
fermera pour une minute ou deux et se rouvrira, et si la mise à jour échoue,
l'ancienne version et le journal restent. `nysh update` met aussi à jour le
catalogue des ouvrages de référence (églises, paroisses catholiques romaines,
registres des tribunaux de bourg, inventaires des fonds) — même lorsqu'il n'y a
pas de nouvelle version du programme ; seulement les ouvrages de référence —
`nysh catalog update`.

### Que faire après la mise à jour ?

Lancer `nysh migrate` ou le demander à l'assistant. Nyshporka le rappelle
d'elle-même : après la mise à jour, les commandes impriment la ligne
« Нишпорку оновлено … — nysh migrate » (Nyshporka a été mise à jour … —
nysh migrate). La migration met à jour les connaissances de l'assistant
(conseils et skills périmés) et dit ce qu'il faut faire dans votre espace.
Généralement, ce sont `nysh models get` (nouveaux modèles), `nysh skills
install` (nouveaux skills) et `nysh text index` (reconstruire le stockage de
recherche quand son format a changé). `nysh migrate --scan` cherche les
affirmations périmées dans la mémoire et les notes de l'assistant.

### Comment suivre les mises à jour ?

Par défaut, Nyshporka ne signale pas les nouvelles versions et ne va pas d'elle-même
sur le réseau : c'est ce que promet la politique de confidentialité. On peut
apprendre ce qui est sorti ainsi :

* la page [« Nouveautés »](whats-new.md) : ce que chaque version permet de faire
  en plus, en langage simple ; et le
  [journal des modifications](https://github.com/SERGIUSH-UA/nyshporka/blob/main/CHANGELOG.md)
  technique complet ;
* l'écran « Оновлення » (Mises à jour) de l'application : ce qui est installé, ce
  qui est sorti, les notes de version, les nouveaux modèles de lecture avec un
  bouton « Завантажити » (Télécharger), le bouton « Перевірити зараз »
  (Vérifier maintenant) ;
* la clochette en haut de la fenêtre : elle s'allume quand une nouvelle version
  est sortie ou qu'il y a des modèles que vous n'avez pas encore. Pour cela,
  activez la vérification dans « Налаштування → Мережа » (Réglages → Réseau) :
  alors, une fois par jour, tant que la console est ouverte, pypi.org (numéro de
  version) et le site de Nyshporka (notes) sont interrogés. Sans cela — seulement
  par le bouton.

### Comment désinstaller Nyshporka ?

`nysh uninstall` montre ce qui sera supprimé, `nysh uninstall --yes --all`
supprime tout, modèles compris. Sous Windows, on peut aussi la désinstaller
comme un programme ordinaire — « Programmes et fonctionnalités ». **Le
répertoire de travail avec votre recherche n'est jamais supprimé.**

## Quand la recherche n'a rien trouvé { #nichogo-ne-znaishlos }

Un résultat vide est la réponse la plus lourde de conséquences en généalogie,
car « rien » ferme une piste pour longtemps. Avant d'y croire, posez-vous (ou
posez à l'assistant) quatre questions :

1. **Le texte est-il lisible ?** Regardez le dossier dans la visionneuse. Si ce
   n'est que du bruit, un résultat vide parle de la qualité de la lecture, et non
   de la présence du nom.
2. **Combien de feuillets ont réellement été examinés ?** « Rien trouvé dans 180
   feuillets sur 300 » et « rien trouvé » sont deux réponses différentes.
3. **La recherche trouve-t-elle ce qui est sûrement là ?** Cherchez un nom que
   vous avez déjà vu de vos yeux sur le scan. S'il n'est pas trouvé, le problème
   vient de la recherche.
4. **A-t-on cherché dans les bonnes sources ?** Demandez à l'assistant le plan :
   quelles sources ont été passées en revue, combien chacune a examiné et
   laquelle vient ensuite.

L'assistant connaît encore deux contournements : chercher la famille par les
**prénoms et patronymes**, que le modèle estropie moins qu'un long nom de
famille, et l'**auto-vérification** — la recherche voit-elle les feuillets où
vous avez déjà relevé le nom vous-même.

## Ce qui manque encore { #chogo-shche-nemaie }

Honnêtement, sans rien passer sous silence :

* **Les scans, c'est vous qui les apportez** — il n'y a pas et il n'y aura pas
  de téléchargeur depuis FamilySearch.
* **Le dépouillement des actes en champs est fait par l'assistant, à vos
  frais.** Nyshporka prépare le feuillet et vérifie l'exhaustivité, mais ne
  dépouille pas elle-même les actes : un service payant intégré dépenserait
  votre argent sans votre accord.
* **Le type de page** (acte paroissial, couverture, index) est déterminé par une
  personne ou par l'assistant — Nyshporka ne le reconnaît pas elle-même.
* **Rien ne peut parfois sauver un feuillet délavé** — ni le zoom, ni une
  nouvelle lecture. Cette partie du dossier est alors rephotographiée ou
  acceptée incomplète.
* **Les modèles de lecture sont bons sur le matériau sur lequel ils ont
  appris** ; sur un autre, un mauvais texte a l'air aussi sûr de lui qu'un bon.
* **Il n'y a pas d'inventaires pour tous les fonds** — seulement là où
  l'inventaire est publié sur des sites que Nyshporka sait lire, ou déjà réuni
  dans Supriaha (`nysh registry remote` montre quels fonds s'y trouvent).
* **L'index des microfilms ne couvre que la Moldavie.**

Les détails techniques des limites — dans la [référence des fonctionnalités](agents/features.md#mezhi-chogo-shche-nemaie).

## Si quelque chose ne va pas

| ce que vous voyez | que faire |
|---|---|
| « commande `nysh` introuvable » | Fermer et rouvrir l'assistant (Claude — complètement, par l'icône près de l'horloge) ou la fenêtre du terminal |
| « Windows a protégé votre ordinateur » | « Informations complémentaires » → « Exécuter quand même ». Pour vérifier le fichier — avec le `.sha256` de la [version publiée](https://github.com/SERGIUSH-UA/nyshporka/releases/latest) |
| l'installateur s'est terminé avec « code 1 » | Regardez les dernières lignes de la sortie : le plus souvent un téléchargement interrompu, un manque de place ou un antivirus. En détail — [installation](install.md#yakshcho-shchos-ne-tak) |
| la fenêtre de l'application est vide | Une fenêtre vide indique toujours ce qui manque. Le plus souvent, le dossier n'est pas encore enregistré ou le catalogue n'est pas collecté — demandez à l'assistant |
| l'assistant conseille une commande qui n'existe plus ou parle de choses périmées | La migration n'a pas été faite après la mise à jour : `nysh migrate` ([de quoi il s'agit](#onovlennia)) |
| la moitié des fenêtres manque | Des parties de l'application se désactivent : ⚙ → « Частини застосунку » (Parties de l'application). L'ensemble `catalog` n'a pas la lecture des manuscrits |
