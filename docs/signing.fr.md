# Licences, signature et confidentialité

## Politique de signature du code

**Un seul artefact** est signé — l'installateur pour Windows
`nyshporka-<версія>-setup.exe` de la [page des versions publiées][rel]. La wheel et
le `sdist` sur PyPI ne sont pas signés avec Authenticode : leur intégrité est
garantie par l'index lui-même et par [Trusted Publishing][tp] via OIDC, sans jetons
de longue durée.

**Ce qui est signé et par qui.** Le fichier est construit exclusivement dans GitHub
Actions (`.github/workflows/release.yml`, job `windows-setup`), à partir d'un tag
`v*`, après les contrôles de qualité et la vérification des données privées. La
chaîne ne comporte aucune construction manuelle sur la machine de qui que ce soit.
Le projet est mené par une seule personne, si bien que les rôles d'Author, de
Reviewer et d'Approver se confondent ; chaque signature est confirmée séparément,
à la main.

**Comment vérifier vous-même :**

```powershell
(Get-AuthenticodeSignature .\nyshporka-setup.exe).Status   # Valid
```

À côté de l'installateur, la version publiée contient un `.sha256` — il permet de
vérifier le fichier téléchargé indépendamment de la signature.

> Free code signing provided by [SignPath.io](https://about.signpath.io),
> certificate by [SignPath Foundation](https://signpath.org)

⚠ **À ce jour, la demande a été déposée, et les versions ne sont pas encore
signées.** D'ici là, Windows affiche « Windows a protégé votre ordinateur » — c'est
attendu pour un programme encore peu téléchargé. La signature fera disparaître la
mention « Éditeur inconnu », mais l'avertissement lui-même ne disparaîtra que
lorsque la réputation se sera constituée : Microsoft a supprimé la confiance
immédiate accordée aux certificats, y compris EV.

[rel]: https://github.com/SERGIUSH-UA/nyshporka/releases
[tp]: https://docs.pypi.org/trusted-publishers/

## Confidentialité

Nyshporka est une application locale : pas de télémétrie, un compte n'est
nécessaire que pour Supriaha, et la recherche n'est envoyée nulle part, sauf ce
que la personne verse elle-même : le texte lu vers Supriaha, les scans vers une
machine louée ou vers Commons. L'application va sur le réseau quand on le lui
demande ; deux vérifications dans la console (nouvelles versions et notifications
de Supriaha) sont désactivées par défaut. La liste complète des destinations et
des raisons —
[`PRIVACY.md`](https://github.com/SERGIUSH-UA/nyshporka/blob/main/PRIVACY.md).

## Licence

[AGPL-3.0-or-later](https://github.com/SERGIUSH-UA/nyshporka/blob/main/LICENSE).

Le copyleft n'est pas ici une affaire d'humeur, mais une exigence de l'arbre des
dépendances : `Unidecode` — dépendance centrale (normalisation des noms,
`utils/text.py`) — est sous **GPL-2.0-or-later**. L'AGPL-3.0 est compatible avec
elle et plus stricte, et l'application fonctionne via le navigateur, c'est-à-dire
précisément le cas que couvre l'AGPL.

⚠ Le paquet `strhub` contient le sous-module `models/abinet` sous une licence non
commerciale de l'USTC. Nyshporka n'en utilise **que PARSeq** (Apache-2.0).

**Les poids des modèles — à part, sous [CC BY-SA 4.0 et CC BY-NC-SA 4.0](https://github.com/SERGIUSH-UA/nyshporka/blob/main/LICENSE-MODELS.md).** Ils ne
sont pas dans le paquet, ils arrivent par des versions publiées séparées, et l'AGPL ne
définit pas de « code source correspondant » pour des poids binaires — elle ne
protégerait donc rien. Les poids publiés avant la 0.37.0 restent sous
CC BY-SA 4.0 : libre, y compris commercialement, avec attribution, et les poids
affinés restent ouverts. Les poids publiés à partir de la 0.37.0 sont sous
CC BY-NC-SA 4.0 avec une autorisation supplémentaire : une personne physique peut
les utiliser pour des recherches généalogiques rémunérées qu'elle mène
elle-même, y compris pour des clients. Les intégrer dans le produit, le service
ou l'API d'autrui exige une autorisation écrite (info@nyshporka.online).
