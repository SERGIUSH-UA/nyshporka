# Gelesenes teilen (Supriaha)

Ein und dasselbe Archivbuch lässt heute jeder für sich erkennen. Ein
Lesedurchgang kostet nicht viel, aber er kostet **jedes Mal**: Eine Akte mit
dreitausend Blättern bedeutet Stunden Rechenzeit, und dafür zahlt jeder, der
bei ihr angekommen ist. Der Text ist dabei derselbe, und bei jemandem liegt
er schon fertig da.

Supriaha (`nyshporka.online`) ist eine gemeinsame Sammlung gelesener Akten.
Geteilt wird der Text, nicht die Bilder: Eine Akte mit 3772 Blättern wiegt
im Paket **3–4 Megabyte**.

!!! note "Bilder kommen niemals ins Paket"
    Das Paket enthält den Text der Lese-Engine und einen Pass darüber, wie er
    entstanden ist. Die Scans selbst bleiben bei dem, der sie heruntergeladen
    hat, und das Paket nennt nur die Quelle — damit der Empfänger sie dort
    und zu denselben Bedingungen beziehen kann.

## Der kürzeste Weg

```sh
nysh share login                                  # один раз: браузер, одна кнопка
nysh share setup --as "ваше імʼя"                 # один раз: профіль
nysh share pack "ДАХмО 315-1-1234"                # спакувати справу
nysh share publish data/share/outbox/DAHMO_315-1-1234.nyshtext
```

Auf der anderen Seite:

```sh
nysh share pull "ДАХмО 315-1-1234" --take         # знайти в пулі й прийняти
nysh share pull --repo RGIA --fond 592 --opys 25 --take   # уся серія одним викликом
```

Übernommene Lesedurchgänge landen dort, wo auch Ihr eigenes Gelesenes liegt,
und gehen sofort in den Textspeicher, sodass `nysh text find`, `grep` und
`ctx` sie ohne gesonderten `text index` sehen. Suchen kann man in einer Serie
genauso wie in einer Akte: `nysh text find <прізвище> --case "RGIA 592-25"`;
für mehrere Akten `--case` wiederholen.

!!! tip "Wenn Sie über den Agenten teilen"
    Der Skill `share-case` führt den Agenten genau diesen Weg und bewacht die
    Stellen, die still kaputtgehen: Die Signatur prüft er vor dem Hochladen
    im Dry-Run, Jahre aus dem Katalog von FamilySearch übernimmt er nicht,
    und eine mit `share card` festgelegte Karteikarte bringt er durch
    erneutes Hochladen in den Pool. Installiert wird er mit den übrigen
    Skills: `nysh skills install`.

## Anmeldung

`nysh share login` öffnet die Seite nyshporka.online: Anmeldung per E-Mail
oder Google oder anonym. Der Schlüssel kommt von selbst in Nyshporka an und
landet im Schlüsselspeicher des Systems — kopieren müssen Sie nichts. Den
Schlüssel vom Rechner entfernen: `nysh share logout`. Auf einem Server ohne
Browser kommt der Schlüssel in die Variable `NYSHPORKA_SUPRIAHA_TOKEN`,
ausgegeben wird er unter „Mein Konto“.

Suchen, Übernehmen und Teilen von Paketen erlaubt der Pool nur mit
Schlüssel. Gibt es noch keinen, schlagen `pull`, `sync` und `publish` von
selbst vor, sich zu verbinden.

## Profil

`nysh share setup` ohne Optionen fragt der Reihe nach; mit einer beliebigen
Option schreibt es nur das Genannte und fragt nichts (für Skripte und das
Installationsprogramm).

| Feld | Option | Standard |
|---|---|---|
| Pseudonym im Katalog | `--as` | ohne Namen |
| Kontakt (öffentlich) | `--contact`, entfernen — `--contact -` | keiner |
| Lizenz des Textes | keine Wahl | `CC-BY-NC-SA-4.0`; Konto ohne bestätigte E-Mail-Adresse — `CC0-1.0` |
| wann teilen | `--consent nikoly \| pytaty \| zavzhdy` | `pytaty` — Liste führen und erinnern |
| vor dem Lesen im Pool nachfragen | `--lookup / --no-lookup` | **nein** |
| Zeilenpositionen | `--geometry / --no-geometry` | ja |
| schwächste Zuordnung eines fremden Pakets, die angenommen wird | `--accept-min exact \| by-name \| by-position \| text-only` | nicht gesetzt |

!!! warning "Der Kontakt ist öffentlich"
    Er geht in jedes Ihrer Pakete mit und ist für alle sichtbar, die es
    übernehmen. Er wird nie von selbst eingesetzt (weder aus `git config`
    noch aus dem Benutzernamen des Systems) — nur aus dem Profil, das Sie
    ausgefüllt haben, oder aus `--contact`. Für ein einzelnes Paket ohne
    Kontakt — `--contact -`.

**Vor dem Lesen im Pool nachfragen** (`--lookup`) bedeutet: Vor jedem
`nysh read` schickt Nyshporka die Signatur der Akte und die Zahl der
Aufnahmen an den Server und gibt, wenn der Text schon da ist, eine Zeile aus.
Der Server sieht dabei, welche Akte Sie lesen wollen — deshalb ist es
standardmäßig ausgeschaltet.

## Karteikarte der Akte: Titel, Jahre, Orte, Quellenart

Der Packer stellt die Karteikarte selbst zusammen — aus dem Pass des
Ordners, dem Register des Findbuchs und der Aktenbibliothek. Arbeitsvermerke
des Passes (Prüfdatum in Klammern, „FS-тег: …“, „⚠ …“, Prioritätsvermerke)
kommen nicht auf die Karteikarte. Reicht das nicht — eine namenlose Akte, ein
Arbeitstitel statt des echten —, legt die Karteikarte fest, wer hochlädt:

```sh
nysh share card "ДАХмО 315-1-1234" --title "Сповідні розписи парафії …" \
  --years 1795-1797 --place "Слобідка" --place "Вербівка" --genre confession
```

Dasselbe direkt beim Verpacken: `nysh share pack … --title … --years …`. Das
Festgelegte wird **gespeichert** (`data/share/cards.json`) und gilt für jedes
weitere Verpacken dieser Akte — `pack`, `suggest --all`, automatisches
Teilen. Ansehen — `nysh share card <шифра>`, ein Feld löschen —
`--title ""`, die ganze Karteikarte — `--clear`.

Quellenarten: `birth`, `marriage`, `death`, `confession`, `revision`,
`clergy_list`, `gazette`, `finding_aid`, `other` (auch als Bezeichnung
möglich: «сповідні»).

Zwei weitere Felder der Karteikarte helfen, das Buch im Pool zu finden:

- `--selo "Село, Район р-н"` — das Dorf der Akte auf der Karte von Supriaha,
  wenn sich der Name nicht selbst zuordnen ließ. Der Rajon im Eintrag
  unterscheidet gleichnamige Dörfer. Ein Band mehrerer Dörfer: `--selo`
  mehrfach angeben, bis zu 200; das erste ist der Hauptort, die übrigen kommen
  daneben auf die Karte; `--selo ""` löscht die ganze Liste. Ein Sammelband
  kann bis zu 200 Orte haben (`--place`).
- `--konfesiia <код>` (`--denomination`) — die Konfession des Buches:
  `pravoslavna`, `rymo_katolytska`, `hreko_katolytska`, `yudeiska`, `tsyvilna`
  oder eine Bezeichnung («римо-католицька»); `-` — unbekannt, `""` — löschen.
  Ohne sie bestimmt der Katalog die Konfession nach Titel und Beschreibung der
  Akte.

**Platzhaltertitel.** Eine Akte, deren Titel ein Platzhalter des Registers ist
(«Церковні записи (за каталогом FamilySearch)») oder nur ein Ort
(«Подільська губ.»), wird nicht verpackt. Legen Sie einen echten Titel fest:
`nysh share card <шифра> --title …`. Ist es eine bewusste Entscheidung, die
Akte mit einem solchen Titel zu teilen, dann `--stub-title-ok "чому"` bei
`pack` oder `push`; der Grund geht mit dem Paket mit. In der Liste von
`suggest` haben solche Akten den Status „ohne Titel“, und `push --ready`
nimmt sie nicht.

**Wo die Aufnahmen sind.** Wurde die Akte aus privaten Aufnahmen gelesen —
der Sammlung eines Forschers, gekauft oder bestellt —, findet der Empfänger
sie weder bei FamilySearch noch auf Commons. Die Karteikarte nennt, wer die
Aufnahmen hat:

```sh
nysh share card "ДАХмО 230-1-1234" --scans "Колекція дослідника=https://…"
```

Der Link steht unter den Links des Pakets an erster Stelle, mit dem Vermerk
`role: scans`, und im Pool steht er neben dem Text: Für die Bilder geht man
genau dorthin. Wie der Rest der Karteikarte wird er gespeichert; löschen —
`--scans ""`.

## Was gelesen, aber noch nicht geteilt ist

```sh
nysh share suggest                   # перелік зі статусами
nysh share push --ready              # спакувати й віддати все готове
nysh share suggest --skip "ДАХмО 315-1-1234" --why "платна зйомка"
```

Status: **bereit**, **im Pool ohne Rahmen**, **unvollständig** (weniger als
80 % der Aufnahmen gelesen — wird nur mit `--partial` geteilt), **ohne
Aufnahmen**. Was schon im Pool ist, entscheidet der Stand des Pools
(`nysh share sync`); Akten, die der Stand nicht abdeckt, nach dem Protokoll
der Verpackungen. Eine Ablehnung wird einzeln gespeichert: Zu einer Akte,
die Sie nicht teilen wollten, wird nicht mehr nachgefragt.

## Viele Akten in einem Durchgang

`nysh share push` verpackt und lädt jede Akte hoch, mehrere gleichzeitig, und
gibt eine Zeile pro Akte aus. Verpackt werden `--jobs` Akten auf einmal
(standardmäßig 4, höchstens 8), und in den Pool gehen gleichzeitig nicht mehr
als drei: So viele unfertige Uploads hält der Pool pro Mensch.

```sh
nysh share push --ready                          # усе, що suggest --ready показує готовим
nysh share push "ДАХмО 315-1-1234" "ДАХмО 315-1-1235"
nysh share push --from perelik.txt --jobs 6      # перелік із файлу
nysh share push --ready --notes                  # і нотатник кожної справи (note push)
nysh share push --ready --wait                   # на стелі пулу дочекатись і віддати решту
nysh share push --ready --dry-run                # лише картки партії: без запису й заливки
```

`--dry-run` zeigt die Karteikarte jeder Akte (Signatur, Titel, Jahre,
Aufnahmen, Stimmen, Ergebnis der Prüftore, Hinweise des Findbuchs) in einem
Prozess: zwanzig Akten in ein bis zwei Minuten statt eines einzelnen
`pack --dry-run` pro Akte. So prüft man den Stapel vor dem Teilen.

Weitere Optionen des Stapels: `--private-ok` teilt auch eine Akte mit dem
Vermerk `private` im Pass (ohne sie verlässt eine solche Akte den Rechner
nicht; gilt nur für genannte Akten — die Auswahl von `--ready` nimmt keine privaten), `--stub-title-ok "чому"` — eine Akte mit Platzhaltertitel,
`--replace-own --why "чому"` — das neu Gelesene ersetzt Ihren geltenden
Beitrag zur selben Akte, statt daneben zu stehen.

In der Listendatei steht pro Zeile die Signatur einer Akte oder ein
JSON-Objekt mit denselben Feldern, die `pack` annimmt: So teilt man eine
unvollständige Akte mit Begründung und lässt eine überzählige Stimme zu
Hause.

```
ДАХмО 315-1-1234
{"case": "ДАХмО 315-1-1235", "partial": "прочитано 290 із 408 кадрів"}
{"case": "ДАХмО 315-1-1236", "skip_run": ["315-1-1236-diak_v7"]}
```

Eine Akte, die nicht verpackt oder nicht hochgeladen werden konnte, hält die
übrigen nicht auf: Der Grund steht in ihrer Zeile und in der Summe. Die
Antwort des Pools „schließen Sie die früheren Uploads ab“ wartet der Stapel
selbst ab. Eine Obergrenze, die nicht binnen weniger Minuten vergeht (eine
Stunde, ein Tag), hält den Stapel an, und die Summe nennt, wann man
weitermachen kann. Mit `--wait` schläft der Stapel selbst bis zu dieser Zeit
(der Pool nennt sie bei jeder solchen Ablehnung, bis zu einem Tag) und teilt
den Rest: So werden Hunderte Akten über Nacht ohne Aufsicht hochgeladen.
Derselbe Befehl lässt sich wiederholen: Schon Geteiltes erkennt der Pool am
Hash des Inhalts und legt es nicht ein zweites Mal an.

Solange der Stapel schläft, schreibt er alle zehn Minuten, bis wann er wartet,
wie viele Akten geteilt sind und wie viele noch fehlen. Diese Zeilen gehen nach
stderr, in der Antwort von `--json` stehen sie nicht. Der Beginn jeder Pause mit
denselben Zahlen und jeder Schritt jedes Uploads (Anfrage, Antwortcode, vom Pool
verlangte Wartezeit) liegen in `data/derived/share/upload-steps.jsonl`:
Dort sieht man, welche Anfrage genau abgelehnt wurde. Die Datei dient nur der
Fehlersuche, ihre ältesten Zeilen fallen weg.

Bei Dutzenden Akten ist das um ein Vielfaches schneller als `pack` und
`publish` einzeln. Dort startet jeder Schritt Nyshporka neu, und die Akten
gehen strikt eine nach der anderen.

## Film mit mehreren Akten

Auf einem Film von FamilySearch liegen mehrere Akten, und eine Akte kann auf
zwei Filmen liegen. Ein ganz gelesener Film wird vor dem Teilen in Akten
zerlegt, anhand der Grenzen der Aufnahmen; die Aufnahmen werden dabei weder
kopiert noch verschoben:

```sh
nysh share rozklasty <тека> --dry-run     # які справи вийдуть із забраної плівки
nysh cases split <тека> --part "<справа>=<перший файл>..<останній файл>"
nysh cases split <тека> --undo            # зняти розкладку
```

Ein Film, der über `share zabraty` geholt wurde, wird von selbst zerlegt, wenn
der Server die Grenzen der Akten genannt hat. Der Durchgang des Films selbst
geht nicht als Akte in den Pool: Geteilt werden die Akten.

Wenn der Film mit einem neueren Modell neu gelesen wurde und die Akte schon mit
einem älteren gelesen ist:

```sh
nysh cases split <плівка> --add-part "<справа>=<перший>..<останній>"   # нове читання — частиною справи
nysh cases split <плівка> --undo-part <ключ справи>                    # зняти лише додану частину
nysh cases refresh                                                       # план: які частини додати
nysh cases refresh --apply                                               # додати
```

Nichts wird gelöscht: Die ältere Lesung wird versteckt, nicht entfernt. Eine
Akte, die für ein Paket zu groß ist, wird in Segmenten verpackt; mehr dazu in
der [gesonderten Anleitung für den Agenten](agents/share-special.md).

## Gedruckte Ausgabe

Ein Jahrgang einer Zeitung, eines Verzeichnisses oder eines Buches mit fertiger
Textebene wird als Buch des Pools geteilt: `nysh share pack-print <тека зі сторінками NNNN.txt> --vydannia PEV --year 1880
--title "…" --ocr-by "<звідки текстовий шар>"`, danach dasselbe `share publish`.
Eine Ausgabe aus dem Pool holen: `nysh share pull --vydannia PEV --take` (alle
Jahre) oder mit `--years 1862-1905`.

## Den eigenen Beitrag zurückziehen

```sh
nysh share withdraw <номер внеску> --why "чому"
```

Für einen Beitrag, der im Pool nicht gebraucht wird: falsche Akte, falsche
Signatur, es hätte nicht geteilt werden dürfen. Solange ihn niemand benutzt
hat, wird er sofort entfernt. Ist er schon geprüft oder gibt es Notizen anderer
zur Akte, geht eine Anfrage an die Moderation, und die Entscheidung kommt als
Benachrichtigung. Eine falsche Signatur korrigiert danach ein gewöhnliches
`share publish` unter der richtigen.

## Was im Paket steckt

```
manifest.json    шифра, картка, джерело сканів, знаменник, ваші поля
frames.jsonl     перелік кадрів справи
runs/<прогін>/   NNNN.txt — сторінка, рядок у рядок; плюс паспорт прогону
README.md        пояснення для того, хто відкриє пакет без Нишпорки
```

Die Zeilenpositionen (`*.lines.json`) gehen als **gesonderte** Datei
`….geom.nyshtext` mit: Sie wiegen das Zehnfache des Textes und werden nur
von dem gebraucht, der dieselben Aufnahmen hat.

### Welche Lesedurchgänge mitgehen

Die Stimmen des Pakets sind Lesungen der Akte, nicht alles, was daneben
liegt. Zu Hause bleiben, und `pack` nennt jeden mit Grund:

- Messdurchgänge (Vermerk `control_run` im Pass des Durchgangs);
- Proben: ein Durchgang, dessen Seiten alle in einem vollständigeren
  Durchgang **desselben Modells** enthalten sind (Teile einer Akte, die mit
  einem Modell gelesen wurden, gehen beide mit);
- Durchgänge einer anderen Akte mit ähnlichem Namen;
- fremde übernommene Durchgänge — die teilt der Autor, nicht Sie;
- von Ihnen genannte: `--skip-run <прогін>`.

### Der Nenner — das wichtigste Feld

Das Manifest sagt, **wie viele Aufnahmen die Akte hat und wie viele davon
gelesen sind**, mit welchem Modell und ob die Ausrichtung geprüft wurde. Ohne
liefert eine fremde Lesung massenhaft ein falsches „nichts gefunden“: Jemand durchsucht
drei Seiten, die er für dreitausend hält, findet den Nachnamen nicht — und
schließt die Richtung ehrlich, obwohl er alles richtig gemacht hat.

Deshalb lässt sich ein Paket mit unvollständiger Lesung oder ohne
Modellnamen gar nicht erst zusammenstellen. Haben Sie absichtlich nur ein
Stück gelesen, sagen Sie, warum:

```sh
nysh share pack "ДАХмО 315-1-1234" --partial "лише аркуші з нашим селом"
nysh share pack "ДАХмО 315-1-1234" --frames 408        # число кадрів справи, якщо пакувальник його не знайшов
```

## Ihre Felder

```sh
nysh share pack "ДАХмО 315-1-1234" \
  --as "sergiy" --contact "t.me/…" \
  --note "читав Дяком, останні аркуші підмокли" \
  --link "звідки скани=https://…" \
  --extra "plivka=105208823"
```

- `--note` — freier Text, er kommt beim Leser an und landet in der README
  des Pakets.
- `--link` — „Bezeichnung=Adresse“ oder nur der Link; am nützlichsten ist,
  was zu den Scans führt. Eine Adresse mit `=` darin (FamilySearch-Links)
  wird als Ganzes erkannt.
- `--extra` — Paare „Schlüssel=Wert“, die das Format unangetastet
  mitnimmt. Ein Paar ohne `=`, mit leerem Schlüssel oder doppelt genannt —
  das ist eine Ablehnung, kein stilles Überspringen.

## Was nicht ins Paket kommt

Der Packer nimmt **nur** die Textseiten und den Pass des Durchgangs — und aus
dem Pass nur die Felder, die der Empfänger braucht: Modell, Engine, Schrift,
wie viele Seiten fertig sind. Nicht mit gehen Pfade Ihrer Festplatte,
Arbeitsnotizen (`*_note`, Erläuterungen zu Messungen, Verlauf von
Zusammenführungen), Rettungsausschnitte, Protokolle, Quarantäne,
Seitenspeicher, Urteile, Kanon.

Was genau mitgeht, kann man vor dem Zusammenstellen ansehen:

```sh
nysh share pack "ДАХмО 315-1-1234" --dry-run
```

## Notizbuch der Akte

Außer dem Text weiß man über eine Akte oft noch etwas, das jedem nützt, der
sie öffnet: was wirklich im Buch steht, wo das Findbuch des Archivs sich im
Titel oder bei den Jahren geirrt hat, wo eine Abschrift liegt. Hierher gehört
auch eine Zeile, die die Lese-Engine schief gelesen und Sie mit dem Scan
abgeglichen haben. All das ist das Notizbuch der Akte. Es liegt neben den
durchgesehenen Blättern und geht **getrennt vom Text** an Supriaha: Ergänzen
kann man es auch zu einem Buch, das jemand anderes geteilt hat.

```sh
nysh note add "ДАХмО 315-1-1234" --kind about --text "Метрична книга Покровської церкви, 1834–1836" --share
nysh note add "ДАХмО 315-1-1234" --kind catalog-error --field years --archive-says 1834 --actually "1834–1836" --share
nysh note add "ДАХмО 315-1-1234" --kind copy --other "ДАВіО 904-24-55" --text "копія в консисторії" --share
nysh note read "ДАХмО 315-1-1234" 0031 --line 153 --text "урожденная Прухницкая" --share

nysh note push "ДАХмО 315-1-1234" --dry-run   # що поїде
nysh note push "ДАХмО 315-1-1234"             # віддати
nysh note pull "ДАХмО 315-1-1234"             # що дописали інші
```

An Supriaha geht nur das mit `--share` Markierte und die Liste der
durchgesehenen Blätter ohne Ihre Kommentare. Familiäres — „hier ist mein
Großvater eingetragen“ — schreiben Sie als `--kind note`: Ein solcher Eintrag
geht niemals mit, und einen Eintrag mit familiären Wörtern nimmt der Pool
nicht an, selbst wenn er markiert ist. Auf der Seite des Buches ist das
Notizbuch getrennt vom Text zu sehen und zählt nicht zu den gelesenen Seiten:
Von Hand Geprüftes sind ausgewählte Zeilen, keine gelesene Akte.

Eine geprüfte Zeile geht zusammen mit einem Ausschnitt an Supriaha — einem
Ausschnitt dieser Zeile aus dem Scan als graues JPEG, wenn der Scan der Akte
auf Ihrem Computer liegt (ohne ihn geht die Zeile nur als Text). **Indem Sie
geprüfte Zeilen teilen, erklären Sie sich einverstanden, dass der Betreiber
von Nyshporka sie für das Training von Erkennungsmodellen verwenden kann.**
Anderen Nutzern werden die Ausschnitte nicht weitergegeben und auf der Seite
des Buches nicht gezeigt; der Text der Prüfung ist für alle sichtbar. Ein
zurückgezogener Eintrag (`nysh note retract` und `note push`) nimmt auch den
Ausschnitt aus dem Pool.

## Ein fremdes Paket übernehmen

!!! tip "Wenn Sie über den Agenten übernehmen"
    Der Skill `pull-case` führt den Agenten von `pull` bis zur Suche im
    Übernommenen und liest die Zuordnungsmarke laut vor: Was vom fremden Text
    auf Ihre Aufnahmen passt und was nur für die Suche taugt.

```sh
nysh share inspect <файл або адреса>     # подивитись, нічого не розкладаючи
nysh share import <файл або адреса>      # прийняти
nysh share geometry <….geom.nyshtext>    # докласти рамки рядків
```

Pakete mit schwacher Zuordnung zu Ihren Aufnahmen (die Marken — im Abschnitt
unten) nicht zu übernehmen, ist für einen Durchgang möglich:
`--require exact|by-name|by-position|text-only`, und dauerhaft — mit dem
Profilfeld `--accept-min`. Ein Paket, das schwächer ist als die Anforderung,
wird zurückgestellt, `--force` hebt diese Prüfung nicht auf; eine Serie
betrachtet solche Pakete nicht als Fehler und sagt in der Summe, wie viele
ohne `exact` übernommen wurden.

Das Übernommene lässt sich entfernen: `nysh share drop <справа|шифра|прогін>`
zeigt ohne `--confirm` nur, was entfernt würde. Entfernt werden nur Durchgänge
mit der Marke „aus dem Pool“ (eigene fasst der Befehl nie an): der Text im
Speicher, der Index, Ausschnitte, manuelle Zuordnungen, die Ordner der
Durchgänge. Das Beweispaket in `data/share/inbox` bleibt, weil sich Zitate auf
es stützen können; es zu entfernen — `--drop-inbox`.

Eine Akte hat Ihnen geholfen? Danken Sie dem Autor mit einem eisernen Herzen:

```sh
nysh share thanks "ДАХмО 315-1-1234"
nysh share thanks "ДАХмО 315-1-1234" --za predok --confirm
nysh share thanks
```

Der erste Befehl zeigt, wem und wofür Sie danken können, der zweite vergibt das Herz, der dritte
listet Ihre vergebenen und erhaltenen Herzen auf. Ein eisernes Herz gibt es nur für eine Akte, die Sie
mit Ihrem Schlüssel aus Supriaha geholt haben, einmal pro Akte, bis zu 10 am Tag. Ein paar Worte an den
Autor (`--note`) sind freiwillig; er sieht sie nach einer Prüfung. Ihr Name wird ihm nicht gezeigt.

Das Paket kommt von einem Menschen, den Sie nicht kennen, und der Empfänger
glaubt ihm nicht aufs Wort:

- **die Prüftore messen den Inhalt, nicht die Angabe**: Seiten, Zeilen und
  der Hash des Textes werden aus dem Paket selbst gezählt, und ein Paket, das
  mehr angibt, als es enthält, kommt nicht durch;
- **ein Fehler im Paket ist eine Ablehnung vor dem Schreiben**: ein Pfad
  außerhalb von `runs/<прогін>/<файл>`, ein unter Windows unzulässiger Name,
  ein Verweis, eine zu große Datei — und auf die Festplatte kommt nichts;
- entpackt werden nur die im Manifest genannten Durchgänge und nur Text mit
  Pass; der Pass wird mit derselben Positivliste bereinigt;
- **Ihre eigene Lesung wird niemals überschrieben** — auch nicht mit
  `--force`. Ein Durchgang mit demselben Namen (ohne Rücksicht auf Groß- und
  Kleinschreibung) — Ablehnung. `--force` ersetzt nur ein früher übernommenes
  Paket;
- ein Paket unter einer Adresse aus dem Katalog wird mit seiner sha256
  abgeglichen (`share pull --take` macht das selbst; für `import` und
  `geometry` per Adresse — `--sha256`): Eine Datei, die im Speicher
  ausgetauscht wurde, nachdem der Pool sie angenommen hatte, wird nicht
  übernommen.

## Wie gut ein fremder Text auf Ihre Aufnahmen passt

Der Schlüssel der Akte taugt dafür nicht: Er wird aus dem Ordnernamen und
Ihrem Archivverzeichnis gebildet, sodass dasselbe Buch bei zwei Menschen
verschiedene Schlüssel erhält. Deshalb trägt das Paket eine Liste der
Aufnahmen und einen Fingerabdruck der Aufnahmeserie, und Nyshporka **misst**
die Übereinstimmung und sagt sie laut:

| Marke | Was sie bedeutet | Was funktioniert |
|---|---|---|
| `exact` | alle Aufnahmen stimmen überein (Hash oder FamilySearch-Kennung) oder der Fingerabdruck der Aufnahmeserie auf mindestens drei Aufnahmen | alles, einschließlich Ausschnitten und fremder Zeilenpositionen |
| `by-name` | Namen und Anzahl stimmen überein | alles außer fremden Zeilenpositionen |
| `by-position` | nur die Anzahl oder ein Teil der Aufnahmen stimmt überein | Seite ja, Ausschnitt fraglich |
| `text-only` | keine Aufnahmen oder andere | Suche, Seite, Signatur |

Fremde Zeilenpositionen passen nur zum Text **desselben Beitrags** und nur
bei `exact`; sonst — Ablehnung mit Erklärung (`--force`, wenn Sie sicher
sind).

`text-only` ist keine Niederlage, sondern der häufigste nützliche Fall: Sie
finden den Nachnamen im fremden Text, sehen Akte und Blattnummer — und gehen
den Scan selbst in der Quelle ansehen.

!!! danger "Ein gleicher Dateiname bedeutet nicht dieselbe Aufnahme"
    Flaches Staging nummeriert die Seiten neu, sodass zwei Aufnahmeserien
    desselben Buches leicht gleiche Namen bei verschiedenem Inhalt ergeben.
    Genau deshalb wird die Marke niemals durch Vermutung heraufgesetzt.

## „Nichts gefunden“ im eigenen und im fremden Text wiegt verschieden

Übernommene Durchgänge sind markiert, und die Suche nennt das:

```
знаменник: кадрів 3772 · прочитано 3770 · у сторі прогонів 2 із 2 …
з них чужий декод: прогонів 2 із 2 · сторінок 3770 · від oksana
```

Den fremden Text hat ein anderes Modell gelesen, für seine Vollständigkeit
steht hier niemand ein, und neu lesen lässt er sich nur, wenn man den bittet,
der ihn gegeben hat. Wird darin nichts gefunden, wiegt das weniger als ein
leeres Ergebnis im eigenen Gelesenen — und das muss sichtbar sein.

## Pool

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

Der Katalog ist die API `https://api.nyshporka.online/v1`. Ein eigener
Spiegel oder ein Testserver wird mit der Variablen `NYSHPORKA_TOLOKA` oder der
Option `--base` festgelegt; der Schlüssel von Supriaha geht an eine solche
Adresse **nicht** mit — weder aus dem Schlüsselspeicher noch aus
`NYSHPORKA_SUPRIAHA_TOKEN`. Einen eigenen Server muss man ausdrücklich
nennen: `NYSHPORKA_SUPRIAHA_TRUST=https://хост[:порт]` — nur HTTPS und nur
bei exakter Übereinstimmung der Adresse; dann geht der Schlüssel von Supriaha
an ihn. Die Loopback-Adresse dieses Rechners (`127.0.0.1`, `localhost`) ist
ohnehin vertrauenswürdig.

In der Datei für `--z-fayla` steht pro Zeile eine Signatur («ЦДІАК 127-1012-8»)
oder eine Serie («ЦДІАК 57-2», «ЦДІАК 57»); `#` beginnt einen Kommentar. Das
geht schneller als ein eigener Aufruf pro Akte.

Der Pool gibt Pakete nach einer Norm aus. Ist sie ausgeschöpft, druckt der
Befehl den Text des Pools und die Zeit, nach der man es wiederholen kann; eine
Serie hält bei der ersten solchen Ablehnung an, statt bei jeder Akte dagegen
anzurennen. Wiederholen Sie später denselben Befehl.

`sync` mit `--repo`/`--fond` ergänzt den vorhandenen Stand um den Stand eines
Bestands; zu Beständen, die der Stand nicht abdeckt, sagt die Spalte „Pool“
„unbekannt“, nicht „gibt es nicht“.

Eine Ablehnung durch den Pool (Prüftore, Tageskontingent) gibt Nyshporka mit
den Worten des Servers aus, bei einer Obergrenze auch mit der Zeit, nach der
man es wiederholen kann. Liegt derselbe Text schon im Pool, sagt
`publish`, ob er angenommen, irgendwann abgelehnt oder noch nicht
abgeschlossen ist — „schon in Supriaha“ bedeutet nur das Erste.

## Operationen auf dem Server

Manche Operationen führt der Pool auf dem Server aus: Man kann sie starten,
verfolgen und die Dateien abholen. Namen, Beschreibungen und Hinweise liefert
der Server.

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

Markierungen für Zeilen des Ergebnisses setzt ein Mensch, nachdem er den Scan
angesehen hat: `shum` — auf dem Scan steht ein anderes Wort, die Engine hat
sich geirrt (eine solche Markierung hilft allen, die dasselbe suchen);
`skhovaty` — das Wort ist echt, aber nicht das, was Sie suchen (versteckt nur
aus Ihrer Liste); `znyaty` — die Markierung aufheben. Welche Aufrufe
Markierungen annehmen, entscheidet der Server.

Was auf Sie wartet und wie man alles zusammen abholt:

```sh
nysh share hotove                               # готове до забору й те, що ще йде
nysh share zabraty --usi --do <тека>            # усе готове, кожен виклик у свою підтеку
nysh share zabraty --usi --do <тека> --stezhyty # і далі чекати, доки не закінчиться все
nysh share vyklyk-pochaty 123                   # згода почати виклик, що чекав на перегляд
```

Die Nummern Ihrer nicht abgeschlossenen Aufrufe merkt sich der Client auf
diesem Rechner. Zu Beginn einer Sitzung sieht der Assistent nur ihre Anzahl,
ohne Anfrage ins Netz; was fertig ist, fragt er den Server dann mit dem Befehl
`share hotove`. Ebenso erinnert nach dem ersten erfolgreichen `share dovidka`
jede neue Sitzung ihn an diesen Befehl, und im Ordner des vorhandenen Agenten
liegt ein kurzer Skill `supriaha-operatsii`: wann man aufruft und was man
fragt. Ihn liefert der Server, jede Auskunft aktualisiert ihn, und eine
endgültige Ablehnung des Servers entfernt ihn.

Ohne `--kliuch` erzeugt der Befehl selbst einen Wiederholungsschlüssel; ein
erneuter Start mit demselben Schlüssel gibt denselben Aufruf zurück.

`zabraty` lädt die Archive herunter, gleicht jede Datei mit der Liste des
Servers ab (sha256) und legt nur die in den Ordner, die übereingestimmt haben.
Erst dann hört der Server „abgeholt“ und entfernt das Archiv. Eine Datei, die
nicht übereinstimmt, wird weder abgelegt noch bestätigt: Ein erneuter Start
holt sie wieder, und schon Abgelegtes wird nicht zum zweiten Mal geladen. Der
Pass vom Server liegt in `_supriaha_vyklyk.json` im Ordner; dem Menschen wird
nur der Hinweis daraus ausgegeben, falls es einen gibt.

Was der Befehl nicht tut:
- **er überschreibt nichts Fremdes.** Eine Datei, die schon mit anderem Inhalt
  im Ordner liegt, bleibt, und der Befehl nennt sie einen Konflikt;
- **er nimmt keine gefährlichen Namen.** Ein Name mit Ordnern, mit Laufwerk
  (`C:…`), mit einem Windows-Gerät (`NUL`, `CON`) oder ein reservierter
  Ordnername wird gar nicht abgelegt;
- **er entpackt keine komprimierten Archive und nimmt keine Dateien über
  200 MB.**

Wurde nicht alles abgeholt (Abweichung oder Konflikt), endet der Befehl mit
einem Fehler. Die Adresse des Archivs lebt eine Stunde: Eine abgelaufene
ersetzt der Befehl selbst durch eine frische. Mit `--stezhyty` übersteht er
kurze Ausfälle des Servers, und ein Archiv, das dreimal hintereinander nicht
übereinstimmt, lässt er bis zum nächsten Start liegen.

## Schlüssel: ein Nachname in allen Büchern von Supriaha {#kliuchi}

Die Schlüssel suchen einen Nachnamen im Text aller Bücher des Pools und
antworten, in welchen Büchern er vorkommt. Die Suche läuft auf dem Server
über normalisierte Schreibweisen, ohne Sprachmodell. Die eigenen gelesenen
Akten durchsucht wie bisher `nysh text find`.

Die Schlüssel sind per Tarif oder für Beiträge zu Supriaha ab 50 000 Seiten
zugänglich. Was Ihnen konkret offensteht, zeigt `nysh share vyklyky`.

Schreibweisen fügt der Server nicht von selbst hinzu: Was nicht genannt ist,
wurde nicht gesucht. Deshalb zählt man in der Anfrage Fälle, die weibliche
Form, alte Orthographie, lateinische und polnische Wiedergabe und übliche
Fehler des Schreibers auf. Bis zu 20 Schreibweisen, ein Nachname pro Aufruf.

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

Was man über die Ausgabe wissen sollte:

- Dorf und Gebiet sind nötig: Ein vollständiger Aufruf liest bis zu 60 Bücher
  oder 120 MB Text, in der Reihenfolge „Dorf mit dem Nachnamen, dann die
  Gegend, dann der Rest“. Bücher über der Grenze bleiben in der Liste mit dem
  Vermerk `ne_prochytano`: Das heißt „von diesem Aufruf nicht gelesen“, nicht
  „gibt es nicht“.
- Die Ausgabe hat einen Nenner: wie viele Bücher im Pool sind, wie viele mit
  jeder Schreibweise, warum ein Buch in die Liste kam. Sehen Sie sich ihn an,
  bevor Sie schließen „den Nachnamen gibt es nicht“.
- Der Ort „Біла“ findet auch „Біла Церква“; gleichen Sie die Orte des Buches
  ab.
- Eine Erwähnung ist ein Hinweis, keine Tatsache: Zeile und Seite werden mit
  dem Scan abgeglichen. Die Schlüssel werden aus maschinellem Text gebaut, und
  die Engine verstümmelt die Wortmitte; ein Buch eines Dorfes ohne Erwähnungen
  sollte man also ganz holen (`nysh share pull "<шифра>" --take`) und mit
  `nysh text find` durchsuchen.
- Dieselben Parameter geben innerhalb einer Woche denselben Aufruf zurück:
  Speichern Sie die Antwort im Ordner der Suche, statt neu aufzurufen.

Der Skill `kliuchi` führt den Agenten auf genau diesem Weg.

## Spiegel und Filter für Ausschuss {#dzerkalo}

Der Spiegel ist eine der Operationen auf dem Server: Er sammelt Gruppen von
Erwähnungen eines Wortes aus den Büchern des Pools. Unter den Erwähnungen ist
viel Ausschuss: eine Wolost, ein Vorname, eine Formel, ein Wortrest — nicht der
Nachname eines Menschen. Der Filter gibt jeder Gruppe eine Punktzahl „das Wort
steht als Nachname“ und legt eine nach der Punktzahl geordnete Datei an: oben
die wahrscheinlichsten echten Erwähnungen, unten der wahrscheinlichste
Ausschuss.

```sh
nysh share vyklyk-rezultat 123 --param view=groups --vse --do mirror.jsonl
nysh share filtr mirror.jsonl --napysannia "Гнатюк" --napysannia "Hnatiuk"
```

Das Ergebnis ist `mirror.jsonl.filtr.jsonl` (ein anderer Ort — `--do`). Der
Filter entfernt nichts und hat keine Schwelle: Eine niedrige Punktzahl heißt
„zuletzt ansehen“, nicht „nicht der“. Über eine Zeile entscheidet ein Mensch,
und die Markierung geht mit dem Befehl `vyklyk-dia`. Der Filter ist
experimentell. Am Maßstab des Spiegels hat er 51 % des Ausschusses entfernt,
ohne echte Erwähnungen zu verlieren; der Punkt „ohne Verluste“ wurde an einem
Nachnamen gemessen, deshalb ist er im Paket keine Schwelle, sondern nur eine
Reihenfolge.

Gerechnet wird von Nyshporka selbst auf Ihrem Prozessor, ohne Grafikkarte:
etwa 26 ms pro Gruppe in zwei Threads, eine Ausgabe mit Zehntausenden Gruppen
braucht also bis zu einer Stunde. Dafür braucht es das Zusatzpaket `filtr`
(`nysh update` bewahrt es) und Gewichte von etwa 470 MB, die beim ersten Aufruf
oder mit `nysh share filtr --vahy` geladen werden.

## Verzeichnis eines Bestands aus Supriaha

Das Verzeichnis eines Findbuchs ist eine Liste aller Akten eines Bestands mit
Titel, Jahren und der Angabe, wo der Scan online liegt. Ein in Supriaha
hochgeladenes Verzeichnis kann man fertig holen, ohne es selbst zu sammeln:

```sh
nysh registry remote                          # які фонди є в Супрязі і станом на коли
nysh registry pull --repo DAHMO --fond 315    # взяти фонд
nysh registry pull                            # дотягнути всі взяті, лише змінене
```

Das eigene Verzeichnis auf der Festplatte ist stärker als ein geholtes.
Findbücher, die Supriaha anhand der Aktentitel sucht, siehe auf der Seite
[Засіки](zasiky.md).

## Spur des Austauschs

`data/share/journal.jsonl` merkt sich, was woher gekommen und was wohin
gegangen ist, und übernommene Pakete bleiben in `data/share/inbox`. Das ist
keine Buchführung um der Buchführung willen: Eine Tatsache, die aus einer
fremden Lesung stammt und in den Kanon eingetragen wurde, muss sich auf eine
dauerhafte Datei stützen — sonst hängt das Zitat in der Luft, sobald Sie den
Download entfernen.

```sh
nysh share list          # журнал
nysh share stats         # скільки віддано, скільки прийнято, від кого
```

## Lizenz

Das Paket nennt, zu welchen Bedingungen der Text geteilt wird, und gesondert die
Bedingungen der Scanquelle (`--source-terms`), falls es welche gibt. Für neue Beiträge gilt
eine einzige Textlizenz, `CC-BY-NC-SA-4.0`; eine andere nimmt der Pool nicht an, und
`--license` mit einem anderen Namen wird abgelehnt. Ein Profil, in dem eine andere Lizenz
stand, stellt Nyshporka selbst um und sagt es einmal.
Bereits geteilte Beiträge bleiben unter ihrer Lizenz, darunter CC0-1.0.

Ein Konto ohne bestätigte E-Mail-Adresse gibt Akten nur unter `CC0-1.0` ab: Die Lizenz
eines solchen Kontos nennt der Pool, und das Profil stellt sich selbst um. Vor der Abgabe
muss dem Pool Ihre eigene Antwort „Ich stimme zu“ auf die
[Supriaha-Bedingungen](https://nyshporka.online/de/supriaha/umovy) vorliegen. Fehlt sie,
packt und lädt Nyshporka nichts und nennt die Seite mit den Bedingungen: Öffnen Sie sie,
melden Sie sich mit demselben Konto an, lesen Sie die Bedingungen und drücken Sie „Ich
stimme zu“, dann wiederholen Sie den Befehl. Dieselbe Schaltfläche akzeptiert auch die
Zasiky-Bedingungen. Ein Agent akzeptiert die Bedingungen nicht für Sie.
