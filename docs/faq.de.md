# Häufige Fragen

## Scans und Speicherplatz

### Muss ich alle Scans auf den Computer herunterladen?

Ja. Um ein Blatt zu lesen, zerlegt das Modell es in Zeilen und geht jede
durch — das sind Dutzende Zugriffe auf die Datei pro Seite, „im Flug“ von
einer Archivwebsite liest man so nicht.

### Wenn ich die Scans später lösche — geht die Information verloren?

Nicht alle. **Erhalten bleiben** der gelesene Text, die Buchführung über das
Durchgesehene, Funde und Notizen: Sie liegen im Arbeitsordner von Nyshporka,
nicht im Ordner mit den Scans, und die Suche im Text funktioniert weiter.
**Verloren gehen** die Ausschnitte und die Möglichkeit, einen Kandidaten mit
eigenen Augen anzusehen oder die Akte mit einem anderen Modell neu zu lesen.

Bringen Sie die Akte also zu Ende, bevor Sie Platz freigeben. Günstiger ist
es, den Ordner auf eine externe Festplatte zu verschieben und das dem
Assistenten zu sagen (`nysh roots add "E:\скани"`): Die Akte verschwindet
nicht aus den Listen.

### Wie viel Platz wird gebraucht?

Die Anwendung mit den Lesemodellen — etwa 3 GB. Die Scans — so viel, wie sie
eben sind (ein Blatt eines Kirchenbuchs wiegt 2–8 MB). Der gelesene Text —
ein paar MB pro Akte.

### Das Archiv hat ein PDF geliefert, keine einzelnen Seiten

Nichts muss zerlegt werden: Ein PDF kann unverändert in den Ordner der Akte
gelegt werden, die Seiten werden vor dem Lesen von selbst zu Aufnahmen
entfaltet, und gezählt werden Seiten, nicht Dateien. Einzelne Aufnahmen nehmen
die Formate `jpg`, `png`, `tif`, `webp`. Ein gedrucktes Buch mit Textebene
(zum Beispiel aus Чтиво) braucht kein Modell: Der Text ist schon da.

### Jemand hat die Akte schon in Supriaha gelesen. Noch einmal lesen?

Nein: Der fertige Text wird aus [Supriaha](share.md) geholt (`nysh share pull`),
und die Suche darin funktioniert sofort. Für Ausschnitte aus dem Scan
braucht es aber Ihre Aufnahmen: Deshalb prüft Nyshporka, ob der fremde Text auf
sie passt, und Akten ohne Aufnahmen nennt sie in einer Liste „Aufnahmen
ablegen — und erneut übernehmen“. Um nur das zu übernehmen, wozu es
Ausschnitte geben wird, gibt es `nysh share setup --accept-min exact`.

## Archive

### Kann ich mit Scans aus jedem Archiv arbeiten?

Ja, sofort: Die Kürzel aller Gebiets- und Zentralarchive der Ukraine stehen
schon im Nachschlagewerk, sodass die Signatur `ДАКО 13-1-1` ohne Einrichtung
angenommen wird. Im Nachschlagewerk stehen außerdem polnische, litauische,
lettische, belarussische und ungarische Archive und Bibliotheken. Der
Unterschied liegt nur darin, ob Nyshporka den Katalog des Archivs selbst
durchgehen kann: Sie sucht und lädt Akten in ARCHIUM (ДАХмО, ЦДІАК, ЦДАВО,
ЦДАГОУ, ЦДАМЛМ, das Kiewer, das Kropywnyzkyj, das Lwiwer, das Poltawaer und
andere Archive), auf den Websites der Gebietsarchive (Odessa, Dnipropetrowsk,
Charkiw, Mykolajiw, Cherson, Luhansk, Riwne, Sumy), in Wikimedia Commons und
in „Babyn Jar“. Was jede Quelle kann und wo ihre Grenzen liegen — `nysh sources`;
für ein Archiv ohne fertigen Katalog bitten Sie den Assistenten.

### Lädt Nyshporka Akten von FamilySearch herunter?

Nein, und das wird sie auch nicht: Das erfordert eine aktive Sitzung im
Browser, und massenhaftes Herunterladen widerspricht den Regeln des Dienstes.
Stattdessen gibt es ein **Filmregister**: welches Dorf auf welchen Aufnahmen
welches Films steht. Es beantwortet „wo sind die Kirchenbücher meines Dorfes“
ohne Download, deckt aber vorerst nur Moldau ab.

Liegen die Aufnahmen eines Films schon auf Ihrer Festplatte, kann man sie als
Akte in die Buchführung aufnehmen: `nysh case <тека> --shifra "<архів
фонд-опис-справа>" --dgs <номер групи зображень>`. Die Nummer wird als Quelle
der Scans in den Aktenpass eingetragen.

## Lesen

### Brauche ich eine Grafikkarte?

Nein. Ohne sie hängt das Lesen am Prozessor, und die Geschwindigkeit hängt
von ihm ab und davon, wie viele Zeilen auf der Seite stehen: von ~20 Sekunden
bis zu einigen Minuten pro Seite. Mit Grafikkarte — ~10–15 Sekunden. Eine
große Akte kann man auf einem [gemieteten Rechner](cloud.md) lesen.

### Wie lese ich mehrere Akten nacheinander, ohne daneben zu sitzen?

Stellen Sie sie in die Warteschlange: `nysh queue add <справи>`, dann
`nysh queue run`. Die Warteschlange arbeitet die Akten nacheinander ab; kommt
eine nicht weiter (die Signatur fehlt, die Quelle liefert die Aufnahmen
nicht), wartet sie auf Ihre Entscheidung, und die Warteschlange nimmt die
nächste. `nysh queue` zeigt, was in welchem Schritt ist und wie viel noch
bleibt. Nach der aktuellen Akte anhalten — `nysh queue stop`; nach einem
Anhalten oder einem ausgeschalteten Computer setzt `nysh queue run` an
derselben Stelle fort.

### Der Text kommt mit Fehlern heraus — ist das ein Defekt?

Nein, das ist die Grenze der Technik bei solchem Material. Bei Kursivschrift
des 18.–19. Jh. verwechselt die Maschine ein Viertel bis ein Drittel der
Buchstaben: „Franciszka Lubkowskiego“ wird zu „Francisrha Lubhoustrio90“. Der
Text ist dazu da, darin zu **suchen** — die Suche ist unscharf und findet
auch einen verstümmelten Nachnamen —, und das Gefundene sieht man sich auf dem
Scan an.

### Wozu zwei Modelle für Kyrillisch?

Diak (die neue Generation heißt Diak-Litopysets) liest dieselben Zeilen wie Pysar, irrt sich aber **anders**: Er hält sich
näher an die Striche selbst, wo Pysar ein plausibles Wort einsetzt. Zusammen
finden sie mehr als jedes für sich.

### Liest Nyshporka polnische Bücher, Latein, das 20. Jahrhundert?

Die Modelle sind an Kursivschrift des 18.–19. Jh. aus ukrainischen,
moldauischen und polnischen Archiven trainiert. Lateinschrift (Notariat,
katholische Kirchenbücher) liest Skryba. Bei einer Schrift, die das Modell
nicht gesehen hat, gibt es mehr Fehler — bei Skryba auf fremden Handschriften
etwa jeder siebte Buchstabe. Für die Nachnamensuche reicht das meist, für ein
wörtliches Zitat nicht, daher lohnt es sich, die erste Akte aus neuem
Material mit eigenen Augen abzugleichen. Ein Modell auf der eigenen
Handschrift nachtrainieren — [ist möglich](train.md). Für enge Schriften gibt
es [Spezialisten](specialists.md): Zum Beispiel liest Logofet die rumänische
(moldauische) Kyrillica Bessarabiens.

### Liest Nyshporka Zahlen genau?

Zahlen aus dem Gelesenen sind keine Tatsache. Seit Version 0.53 sieht die
Engine eine schmale Tabellenzelle mit einer Zahl (Jahr, Alter, Nummer, Summe)
ganz und nicht an den Seiten abgeschnitten, und neue Durchgänge lesen solche
Zahlen besser. Alte Durchgänge blieben, wie sie waren: Eine Akte mit Tabellen
kann man neu lesen. Eine mehrstellige Zahl gleichen Sie trotzdem mit dem Scan
ab: Die Maschine irrt sich darin genauso selbstsicher wie bei einem Wort.

## Assistent

### Geht es auch ohne Assistenten?

Einfache Dinge — ja: In der Anwendung im Browser kann man Nachschlagewerke,
Gelesenes und Gefundenes ansehen. Aber den Weg von „wo suchen“ bis „hier ist
Ihr Vorfahr“ ist Nyshporka darauf ausgelegt, zusammen mit dem Assistenten zu
gehen: Er macht Dutzende Schritte, die von Hand Tage dauern würden.

### Gibt es einen MCP-Server oder ein Plugin für meinen Assistenten?

Einen MCP-Server gibt es nicht: Er wurde entfernt, weil dem Assistenten die
Kommandozeile genügt. Er arbeitet mit Nyshporka über `nysh`-Befehle und
**Skills** — fertige Arbeitsabläufe (wie man eine Akte liest, wie man einen
Nachnamen sucht, wo man weitergräbt), die das Paket selbst installiert:
`nysh skills install --user` (für Codex und andere — `--target <тека>`, siehe
[Installation](install.md#inshi-pomichnyky)). Geeignet sind Claude Desktop,
Claude Code, Codex und jeder Assistent, der Skills im Format SKILL.md liest.
Wenn Nyshporka früher als MCP-Server angebunden war, entfernen Sie ihn aus den
Einstellungen des Assistenten (`claude mcp remove nyshporka`); `nysh migrate`
zeigt, wo er noch eingetragen ist.

### Was macht der Assistent und was Nyshporka?

Das Lesen der Handschrift und die Suche erledigt Nyshporka auf Ihrem Computer
— das kostet nichts außer Zeit. Der Assistent entscheidet, was als Nächstes
zu tun ist, startet die Schritte, sichtet die gefundenen Treffer und erklärt
das Ergebnis. Mit eigenen Augen liest er nur Ausschnitte der ausgewählten
Stellen, vollständig nur bei der **Auswertung von Akten in Felder**
(Daten, Namen, Rollen): Das sind etwa 84 Tausend Tokens pro Scan, also bei
einem Buch mit zweihundert Blättern Millionen Tokens, und es braucht zwei
Durchgänge. Die ganze Kette — [„Wie es funktioniert“](how-it-works.md)
(auf Ukrainisch).

## Supriaha

### Wie finde ich schnell einen Nachnamen in allen Büchern von Supriaha?

Dafür gibt es die **Schlüssel**: Der Assistent fragt Supriaha, in welchen
Büchern der Nachname vorkommt, und zeigt bei Bedarf die Zeilen der Erwähnungen
selbst. Geben Sie den Nachnamen in allen Schreibweisen an. Zugang zu den
Schlüsseln — per Tarif oder für Beiträge zu Supriaha ab 50 000 Seiten. Der
Ablauf — im [Abschnitt „Schlüssel“](share.md#kliuchi).

Die Suche im eigenen Gelesenen hängt nicht von den Schlüsseln ab: `nysh text find`
sucht in allem, was auf Ihrem Computer liegt, auch im aus Supriaha
Übernommenen.

## Geld und Privatsphäre

### Was kostet das?

Nyshporka, Supriaha und die Lesemodelle sind kostenlos, der Code ist frei
(AGPL-3.0). Sie zahlen nur für den Assistenten (sein Abo) und, wenn Sie
möchten, für die Miete eines Rechners zum Lesen — die Kosten sieht man **vor**
der Miete. Das Projekt freiwillig unterstützen kann man über das Herz-Symbol
oben im Anwendungsfenster: Server, Speicher und Entwicklung werden von den
Beiträgen derer bezahlt, die es unterstützen. Erinnerungen und Pop-ups gibt es
nicht.

### Darf ich für Forschung, die mit Nyshporka gemacht wurde, Geld nehmen?

Ja, wenn Sie selbst forschen. Modellgewichte, die ab Version 0.37 erschienen
sind, stehen unter CC BY-NC-SA 4.0 mit einer zusätzlichen Erlaubnis: Eine
natürliche Person darf sie für bezahlte genealogische Forschung verwenden, die
sie selbst durchführt, auch im Auftrag von Kunden. Die Erlaubnis gilt nicht
für Organisationen (juristische Personen) und gibt kein Recht, die Gewichte in
ein fremdes Produkt, einen Dienst oder eine API einzubauen, Dritten den Zugang
zur Erkennung mit ihnen als Dienstleistung zu geben oder sie als Teil eines
kommerziellen Produkts zu verbreiten. Dafür braucht es eine schriftliche
Erlaubnis des Autors oder eine kommerzielle Lizenz (Kontakt — in der Lizenz
unten). Gewichte, die vor 0.37 erschienen sind, bleiben unter CC BY-SA 4.0 und
sind nach deren Bedingungen auch für kommerzielle Nutzung geeignet. Die genauen
Bedingungen — in
[`LICENSE-MODELS.md`](https://github.com/SERGIUSH-UA/nyshporka/blob/main/LICENSE-MODELS.md).

### Werden meine Scans irgendwohin geschickt?

Nein. Es gibt keine Telemetrie, für die Arbeit braucht man kein Konto. Scans,
Gelesenes und Notizen liegen in einem Ordner auf Ihrer Festplatte. Ins Netz
geht Nyshporka nur, wenn Sie darum gebeten haben: Suche in Katalogen,
Herunterladen einer Akte, Installation von Modellen, Updates. Die
vollständige Liste —
[Datenschutzerklärung](https://github.com/SERGIUSH-UA/nyshporka/blob/main/PRIVACY.md).
Gezählt werden nur Downloads der Modellgewichte: welches Modell und welche Version,
Erstinstallation oder Update, Betriebssystem; die IP-Adresse wird nicht gespeichert.

Gelesenes mit [Supriaha](share.md) teilen kann man nur nach der Anmeldung
(`nysh share login`) und nur mit Ihrer Zustimmung: Weitergegeben werden der
Text, den die Maschine gelesen hat, und die Beschreibung der Akte. Scans der
Akte und Notizen gehen nie ins Paket. Was genau hinausgeht, sieht man vor dem Hochladen:
`nysh share push --dry-run` gibt nichts weiter. Vor jedem Lesedurchgang in der Sammlung
nachfragen und Gelesenes automatisch teilen — beide Modi sind standardmäßig
ausgeschaltet, Sie schalten sie ein (`nysh share setup`).

### Kann ich die Forschung auf einen anderen Computer übertragen?

Ja. Schließen Sie auf dem alten Rechner das Nyshporka-Fenster und führen Sie
`nysh workspace export <Ordner auf einem Laufwerk>` aus: Die Kopie wird Datei
für Datei geprüft, und ein erneuter Lauf in denselben Ordner kopiert nur das
Geänderte. `--with-roots` nimmt Scan-Ordner außerhalb des Arbeitsordners mit,
`--with-data` Verzeichnisse und Modellgewichte für einen Rechner ohne Internet.
Auf dem neuen Rechner installieren Sie Nyshporka und führen
`nysh workspace import <Ordner der Kopie>` aus: Der Arbeitsordner wird
wiederhergestellt, Scan-Ordner kommen an ihre neuen Orte, und der Befehl nennt,
was noch zu tun ist (Lese-Engines, Anmeldung bei Supriaha). Die Beschreibung
jeder Akte liegt im Ordner der Akte selbst, eine einzelne Akte lässt sich also
weiterhin als einfache Ordnerkopie an Kolleginnen und Kollegen weitergeben.

## Updates und Deinstallation { #onovlennia }

### Wie aktualisiere ich?

Bitten Sie den Assistenten oder führen Sie `nysh update --check` aus — der
Befehl sagt, ob es eine neuere Version gibt und mit welcher Zeile Sie gerade
auf Ihrem Rechner aktualisieren. Unter Windows ist es am einfachsten, das
neue Installationsprogramm herunterzuladen und darüber zu installieren:
Forschung, Modelle und Nachschlagewerke bleiben an ihrem Platz. Sonst —
`nysh update` (die Anwendung zuvor schließen) oder die Schaltfläche „Jetzt
aktualisieren“ auf dem Bildschirm „Aktualisierungen“ (Menü „Service“): Die
Konsole schließt sich für ein, zwei Minuten und öffnet sich wieder, und wenn
das Update nicht gelang, bleiben die vorherige Version und das Protokoll.
`nysh update` aktualisiert auch den Katalog der Nachschlagewerke (Kirchen,
RK-Pfarreien, Grodbücher, Findbücher der Bestände) — auch wenn es keine neue
Programmversion gibt; nur die Nachschlagewerke — `nysh catalog update`.

### Was ist nach dem Update zu tun?

`nysh migrate` ausführen oder den Assistenten darum bitten. Nyshporka erinnert
selbst daran: Nach dem Update drucken die Befehle die Zeile „Нишпорку оновлено
… — nysh migrate“ (Nyshporka wurde aktualisiert). Die Migration aktualisiert das Wissen des
Assistenten (veraltete Ratschläge und Skills) und sagt, was in Ihrem Arbeitsbereich zu tun
ist. Meist sind das `nysh models get` (neue Modelle), `nysh skills install`
(neue Skills) und `nysh text index` (den Suchspeicher neu aufbauen, wenn sich
sein Format geändert hat). `nysh migrate --scan` sucht veraltete Aussagen im
Gedächtnis und in den Notizen des Assistenten.

### Wie behalte ich Updates im Blick?

Standardmäßig erinnert Nyshporka nicht an neue Versionen und geht selbst nicht
ins Netz: Das verspricht die Datenschutzerklärung. Was erschienen ist, erfahren
Sie so:

* Die Seite [„Was ist neu“](whats-new.md): was mit jeder Version möglich
  wurde, in einfacher Sprache; das vollständige technische
  [Änderungsprotokoll](https://github.com/SERGIUSH-UA/nyshporka/blob/main/CHANGELOG.md);
* der Bildschirm „Aktualisierungen“ in der Anwendung: was installiert ist, was
  erschienen ist, Hinweise zur Version, neue Lesemodelle mit der Schaltfläche
  „Herunterladen“, die Schaltfläche „Jetzt prüfen“;
* das Glöckchen oben im Fenster: Es leuchtet, wenn eine neue Version erschienen
  ist oder es Modelle gibt, die Sie noch nicht haben. Dazu schalten Sie die
  Prüfung unter „Einstellungen → Netzwerk“ ein: Dann fragen einmal am Tag, solange die
  Konsole offen ist, pypi.org (Versionsnummer) und die Website von Nyshporka
  (Hinweise) an. Ohne das — nur per Schaltfläche.

### Wie deinstalliere ich Nyshporka?

`nysh uninstall` zeigt, was entfernt wird, `nysh uninstall --yes --all`
entfernt alles samt den Modellen. Unter Windows geht es auch wie bei einem
gewöhnlichen Programm — „Programme und Features“. **Der Arbeitsordner mit
Ihrer Forschung wird niemals entfernt.**

## Wenn die Suche nichts gefunden hat { #nichogo-ne-znaishlos }

Ein leeres Ergebnis ist die teuerste Antwort in der Genealogie, weil „gibt es
nicht“ eine Richtung für lange Zeit schließt. Bevor Sie es glauben, fragen
Sie sich (oder den Assistenten) vier Dinge:

1. **Ist der Text lesbar?** Sehen Sie sich die Akte im Betrachter an. Ist
   alles nur Rauschen, sagt dann ein leeres Ergebnis etwas über die Qualität des
   Lesens, nicht über das Vorkommen des Nachnamens.
2. **Wie viele Blätter wurden tatsächlich durchsucht?** „In 180 von 300
   Blättern nicht gefunden“ und „nicht gefunden“ sind verschiedene Antworten.
3. **Findet die Suche, was hier sicher steht?** Suchen Sie einen Nachnamen,
   den Sie schon mit eigenen Augen auf dem Scan gesehen haben. Nicht gefunden
   — dann liegt es an der Suche.
4. **Wurde in den richtigen Quellen gesucht?** Bitten Sie den Assistenten um
   einen Plan: welche Quellen durchgegangen wurden, wie viel jede
   durchgesehen hat und was als Nächstes kommt.

Der Assistent kennt noch zwei Umwege: die Familie über **Vornamen und
Vatersnamen** suchen, die das Modell weniger verstümmelt als einen langen
Nachnamen, und die **Selbstprüfung** — ob die Suche die Blätter sieht, auf
denen Sie den Nachnamen schon herausgeschrieben haben.

## Was es noch nicht gibt { #chogo-shche-nemaie }

Ehrlich, ohne etwas zu verschweigen:

* **Die Scans bringen Sie selbst mit** — einen Downloader für FamilySearch
  gibt es nicht und wird es nicht geben.
* **Die Auswertung von Akten in Felder macht der Assistent auf Ihre Kosten.**
  Nyshporka bereitet das Blatt vor und prüft die Vollständigkeit, wertet die
  Akten aber nicht selbst aus: Ein eingebauter kostenpflichtiger Dienst würde
  Ihr Geld ohne Ihr Wort ausgeben.
* **Die Art der Seite** (Kirchenbuch, Einband, Register) bestimmt ein Mensch
  oder der Assistent — Nyshporka selbst erkennt das nicht.
* **Ein verblasstes Blatt kann nichts retten** — weder Zoom noch erneutes
  Lesen. Einen solchen Teil der Akte nimmt man neu auf oder akzeptiert ihn
  unvollständig.
* **Die Lesemodelle sind gut bei dem Material, an dem sie gelernt haben**;
  bei anderem sieht schlechter Text genauso selbstsicher aus wie guter.
* **Findbücher gibt es nicht für alle Bestände** — nur dort, wo das Findbuch
  auf Websites veröffentlicht ist, die Nyshporka lesen kann, oder schon in
  Supriaha gesammelt wurde (`nysh registry remote` zeigt, welche Bestände es
  gibt).
* **Das Filmregister deckt nur Moldau ab.**

Technische Einzelheiten der Grenzen — im [Nachschlagewerk der Funktionen](agents/features.md#mezhi-chogo-shche-nemaie).

## Wenn etwas nicht stimmt

| Was Sie sehen | Was zu tun ist |
|---|---|
| „Befehl `nysh` nicht gefunden“ | Den Assistenten (Claude vollständig, über das Symbol neben der Uhr) oder das Terminalfenster schließen und erneut öffnen |
| „Der Computer wurde durch Windows geschützt“ | „Weitere Informationen“ → „Trotzdem ausführen“. Die Datei prüfen — anhand der `.sha256` im [Release](https://github.com/SERGIUSH-UA/nyshporka/releases/latest) |
| Das Installationsprogramm endete mit „Code 1“ | Sehen Sie sich die letzten Zeilen der Ausgabe an: meist ein abgebrochener Download, zu wenig Platz oder ein Virenschutz. Mehr dazu — [Installation](install.md#yakshcho-shchos-ne-tak) |
| Das Fenster der Anwendung ist leer | Ein leeres Fenster schreibt immer, was fehlt. Meist ist die Akte noch nicht angelegt oder der Katalog nicht gesammelt — fragen Sie den Assistenten |
| Der Assistent rät zu einem Befehl, den es nicht mehr gibt, oder schreibt über Veraltetes | Nach dem Update wurde die Migration nicht durchlaufen: `nysh migrate` ([was das ist](#onovlennia)) |
| Die Hälfte der Fenster fehlt | Teile der Anwendung lassen sich ausschalten: ⚙ → «Частини застосунку» (Teile der Anwendung). Das Paket `catalog` enthält kein Lesen von Handschrift |
