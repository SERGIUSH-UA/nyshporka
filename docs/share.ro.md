# Împărtășiți textul citit (Supriaha)

Aceeași carte de arhivă o recunoaște astăzi fiecare separat. O citire nu
costă mult, dar costă **de fiecare dată**: un dosar de trei mii de file
înseamnă ore de lucru al calculatorului, iar pentru ele plătește oricine a
ajuns la el. Textul este însă același, iar la cineva el se află deja gata.

Supriaha (`nyshporka.online`) este banca comună de dosare citite. Pleacă
tocmai textul, nu imaginile: un dosar de 3772 de file ocupă în pachet
**3–4 megaocteți**.

!!! note "Imaginile nu intră niciodată în pachet"
    Pachetul poartă textul citit automat și pașaportul felului în care a fost
    obținut. Scanările înseși rămân la cel care le-a descărcat, iar pachetul
    doar numește sursa — ca destinatarul să le poată lua din același loc și
    în aceleași condiții.

## Calea cea mai scurtă

```sh
nysh share login                                  # один раз: браузер, одна кнопка
nysh share setup --as "ваше імʼя"                 # один раз: профіль
nysh share pack "ДАХмО 315-1-1234"                # спакувати справу
nysh share publish data/share/outbox/DAHMO_315-1-1234.nyshtext
```

De partea cealaltă:

```sh
nysh share pull "ДАХмО 315-1-1234" --take         # знайти в пулі й прийняти
nysh share pull --repo RGIA --fond 592 --opys 25 --take   # уся серія одним викликом
```

Citirile primite ajung în același loc cu textul citit propriu și intră imediat
în depozitul de text, așa că `nysh text find`, `grep` și `ctx` le văd fără un
`text index` separat. Se poate căuta într-o serie la fel ca într-un dosar:
`nysh text find <прізвище> --case "RGIA 592-25"`; pentru mai multe dosare —
repetați `--case`.

!!! tip "Dacă împărtășiți prin agent"
    Skill-ul `share-case` îl duce pe agent pe aceeași cale și păzește locurile
    care se strică pe tăcute: cota o verifică în dry-run înainte de încărcare,
    anii din catalogul FamilySearch nu îi ia, iar fișa setată cu `share card`
    o duce până în banca comună printr-o nouă încărcare. Se instalează
    împreună cu celelalte skill-uri: `nysh skills install`.

## Conectare

`nysh share login` deschide pagina nyshporka.online: vă conectați prin e-mail
sau Google ori anonim. Cheia ajunge singură în Nyshporka și se pune în
depozitul de chei al sistemului — nu trebuie copiat nimic. Ca să ștergeți
cheia de pe calculator: `nysh share logout`. Pe un server fără browser, cheia
se pune în variabila `NYSHPORKA_SUPRIAHA_TOKEN`, iar ea se emite în Contul meu.

Căutarea, preluarea și oferirea pachetelor banca comună le permite doar cu
cheie. Dacă încă nu o aveți, `pull`, `sync` și `publish` vă vor propune singure
să vă conectați.

## Profilul

`nysh share setup` fără opțiuni întreabă pe rând; cu orice opțiune — doar
salvează ce s-a numit și nu întreabă nimic (pentru scripturi și programul de
instalare).

| câmp | opțiune | implicit |
|---|---|---|
| pseudonim în catalog | `--as` | fără nume |
| contact (public) | `--contact`, ștergere — `--contact -` | nu există |
| licența textului | nu se alege | `CC-BY-NC-SA-4.0`; cont fără adresă de e-mail confirmată — `CC0-1.0` |
| când se oferă | `--consent nikoly \| pytaty \| zavzhdy` | `pytaty` — ține lista și amintește |
| întreabă banca comună înaintea citirii | `--lookup / --no-lookup` | **nu** |
| contururile rândurilor | `--geometry / --no-geometry` | da |
| cea mai slabă potrivire a unui pachet străin care se acceptă | `--accept-min exact \| by-name \| by-position \| text-only` | nu este stabilit |

!!! warning "Contactul este o dată publică"
    El pleacă în fiecare pachet al dumneavoastră și este vizibil pentru toți
    cei care îl vor primi. Nu se completează niciodată singur (nici din
    `git config`, nici din numele utilizatorului sistemului) — doar din
    profilul pe care l-ați completat sau din `--contact`. Pentru un singur
    pachet fără contact — `--contact -`.

**Întrebarea băncii comune înaintea citirii** (`--lookup`) înseamnă: înaintea
fiecărui `nysh read`, Nyshporka trimite la server cota dosarului și numărul de
imagini și, dacă textul există deja, afișează un rând. Serverul vede astfel ce
dosar urmează să citiți — de aceea implicit este dezactivat.

## Fișa dosarului: titlu, ani, locuri, gen

Programul de împachetare alcătuiește fișa singur — din pașaportul
directorului, din registrul inventarului fondului și din biblioteca de
dosare. Notațiile de lucru ale pașaportului (data verificării în paranteze,
„FS-тег: …”, „⚠ …”, notațiile de prioritate) nu intră în fișă. Când asta nu
ajunge — dosar fără nume, titlu de lucru în loc de cel adevărat — fișa o
stabilește cel care încarcă:

```sh
nysh share card "ДАХмО 315-1-1234" --title "Сповідні розписи парафії …" \
  --years 1795-1797 --place "Слобідка" --place "Вербівка" --genre confession
```

Același lucru direct la împachetare: `nysh share pack … --title … --years …`.
Ce s-a stabilit **se reține** (`data/share/cards.json`) și se aplică la
fiecare împachetare următoare a acestui dosar — `pack`, `suggest --all`,
oferirea automată. Ca să vedeți — `nysh share card <шифра>`, ca să ștergeți un
câmp — `--title ""`, toată fișa — `--clear`.

Genuri: `birth`, `marriage`, `death`, `confession`, `revision`, `clergy_list`,
`gazette`, `finding_aid`, `other` (se poate și cu denumirea: «сповідні»).

Încă două câmpuri ale fișei ajută la găsirea cărții în banca comună:

- `--selo "Село, Район р-н"` — satul dosarului pe harta Supriaha, când numele
  nu a putut fi potrivit singur. Raionul din înregistrare distinge satele cu
  același nume. O carte cu mai multe sate: repetați `--selo`, până la 200 de
  ori; primul este locul principal, celelalte apar alături pe hartă;
  `--selo ""` șterge toată lista. O carte colectivă poate avea până la 200 de
  locuri (`--place`).
- `--konfesiia <код>` (`--denomination`) — confesiunea cărții: `pravoslavna`,
  `rymo_katolytska`, `hreko_katolytska`, `yudeiska`, `tsyvilna` sau denumirea
  („римо-католицька”); `-` — necunoscută, `""` — se șterge. Fără ea,
  confesiunea o stabilește catalogul după titlul și descrierea dosarului.

**Titlu-înlocuitor.** Un dosar al cărui titlu este un înlocuitor al registrului
(«Церковні записи (за каталогом FamilySearch)») sau doar un loc («Подільська
губ.») nu se împachetează. Dați titlul adevărat:
`nysh share card <шифра> --title …`. Dacă oferirea dosarului cu un asemenea
titlu este o decizie conștientă — `--stub-title-ok "чому"` la `pack` sau
`push`; motivul pleacă cu pachetul. În lista `suggest` asemenea dosare au
starea „fără titlu”, iar `push --ready` nu le ia.

**Unde sunt imaginile.** Când dosarul a fost citit dintr-o fotografiere
privată — colecția cercetătorului, cumpărată sau comandată — destinatarul nu o
va găsi pe FamilySearch și Commons. Fișa numește cine deține imaginile:

```sh
nysh share card "ДАХмО 230-1-1234" --scans "Колекція дослідника=https://…"
```

Linkul pleacă primul dintre linkurile pachetului, cu marcajul `role: scans`,
și în banca comună stă lângă text: după imagini omul va merge tocmai acolo. La
fel ca restul fișei, el se reține; ștergere — `--scans ""`.

## Ce s-a citit, dar nu s-a oferit încă

```sh
nysh share suggest                   # перелік зі статусами
nysh share push --ready              # спакувати й віддати все готове
nysh share suggest --skip "ДАХмО 315-1-1234" --why "платна зйомка"
```

Stări: **gata**, **în banca comună fără chenare**, **incomplet** (s-a citit
mai puțin de 80 % din imagini — se oferă doar cu `--partial`), **fără
imagini**. Ce se află deja în banca comună hotărăște instantaneul băncii
comune (`nysh share sync`); dosarele pe care instantaneul nu le cuprinde —
după jurnalul împachetărilor. Refuzul se reține pentru fiecare dosar în
parte: despre un dosar pe care ați decis să nu-l oferiți nu vi se mai cere.

## Mai multe dosare dintr-o dată

`nysh share push` împachetează și încarcă fiecare dosar, mai multe deodată, și
afișează un rând pe dosar. Se împachetează `--jobs` dosare odată (implicit 4,
cel mult 8), iar în banca comună merg simultan cel mult trei: atâtea încărcări
neterminate ține banca comună pe om.

```sh
nysh share push --ready                          # усе, що suggest --ready показує готовим
nysh share push "ДАХмО 315-1-1234" "ДАХмО 315-1-1235"
nysh share push --from perelik.txt --jobs 6      # перелік із файлу
nysh share push --ready --notes                  # і нотатник кожної справи (note push)
nysh share push --ready --wait                   # на стелі пулу дочекатись і віддати решту
nysh share push --ready --dry-run                # лише картки партії: без запису й заливки
```

`--dry-run` arată fișa fiecărui dosar (cota, titlul, anii, imaginile, vocile,
rezultatul verificărilor, indiciile inventarului) dintr-un singur proces:
douăzeci de dosare într-un minut-două, în loc de un `pack --dry-run` separat
pentru fiecare. Astfel se verifică lotul înainte de oferire.

Alte opțiuni ale lotului: `--private-ok` oferă și un dosar cu marcajul
`private` în pașaport (fără ea, un asemenea dosar nu pleacă de pe calculator; se aplică doar dosarelor numite — selecția `--ready` nu ia dosare private),
`--stub-title-ok "чому"` — un dosar cu titlu-înlocuitor, `--replace-own --why
"чому"` — ce s-a recitit ia locul contribuției dumneavoastră în vigoare din
același dosar, în loc să stea alături.

În fișierul cu lista, pe un rând — cota dosarului sau un obiect JSON cu aceleași
câmpuri pe care le primește `pack`: așa se oferă un dosar incomplet, cu motiv,
iar o voce în plus rămâne acasă.

```
ДАХмО 315-1-1234
{"case": "ДАХмО 315-1-1235", "partial": "прочитано 290 із 408 кадрів"}
{"case": "ДАХмО 315-1-1236", "skip_run": ["315-1-1236-diak_v7"]}
```

Un dosar care nu s-a împachetat sau nu s-a încărcat nu oprește restul: motivul
se vede în rândul lui și în sumar. Răspunsul băncii comune „terminați
încărcările anterioare” lotul îl așteaptă singur. Un plafon care nu trece în
câteva minute (o oră, o zi) oprește lotul, iar sumarul spune când se poate
continua. Cu `--wait` lotul doarme singur până la acea oră (banca comună o
numește în fiecare asemenea refuz, până la o zi) și oferă restul: așa se
încarcă sute de dosare într-o noapte, fără supraveghere. Aceeași comandă se
poate repeta: ce s-a oferit deja banca comună recunoaște după hash-ul
conținutului și nu îl înregistrează a doua oară.

Cât timp doarme, lotul scrie la fiecare zece minute până la ce oră așteaptă, câte
dosare s-au oferit și câte au rămas. Aceste rânduri merg în stderr; în răspunsul
`--json` nu apar. Începutul fiecărei pauze, cu aceleași cifre, și fiecare pas al
fiecărei încărcări (cererea, codul de răspuns, cât a cerut banca comună să se
aștepte) se află în `data/derived/share/upload-steps.jsonl`: acolo se vede
exact ce cerere a fost refuzată. Fișierul servește doar la depanare, iar cele mai
vechi rânduri dispar din el.

Pentru zeci de dosare este de multe ori mai rapid decât `pack` și `publish` unul
câte unul. Acolo fiecare pas pornește Nyshporka din nou, iar dosarele merg
strict unul după altul.

## Filmul pe care sunt mai multe dosare

Pe un singur film FamilySearch se află mai multe dosare, iar un dosar poate fi
pe două filme. Filmul citit întreg se desface în dosare înainte de oferire,
după limitele imaginilor; imaginile nu se copiază și nu se mișcă:

```sh
nysh share rozklasty <тека> --dry-run     # які справи вийдуть із забраної плівки
nysh cases split <тека> --part "<справа>=<перший файл>..<останній файл>"
nysh cases split <тека> --undo            # зняти розкладку
```

Filmul luat prin `share zabraty` se desface singur dacă serverul a numit
limitele dosarelor. Citirea filmului însuși, ca dosar, nu merge în banca
comună: se oferă dosarele.

Când filmul a fost recitit cu un model mai nou, iar dosarul era deja citit cu
unul mai vechi:

```sh
nysh cases split <плівка> --add-part "<справа>=<перший>..<останній>"   # нове читання — частиною справи
nysh cases split <плівка> --undo-part <ключ справи>                    # зняти лише додану частину
nysh cases refresh                                                       # план: які частини додати
nysh cases refresh --apply                                               # додати
```

Nu se șterge nimic: citirea mai veche se ascunde, nu se elimină. Un dosar prea
mare pentru un singur pachet se împachetează pe segmente; mai multe — în
[instrucțiunea separată pentru agent](agents/share-special.md).

## Ediția tipărită

Anul unui ziar, al unui anuar sau al unei cărți cu strat de text gata făcut se
oferă ca o carte a băncii comune: `nysh share pack-print <тека зі сторінками NNNN.txt> --vydannia PEV --year 1880
--title "…" --ocr-by "<звідки текстовий шар>"`, apoi același `share publish`.
Ediția se ia din banca comună cu `nysh share pull --vydannia PEV --take` (toți
anii) sau cu `--years 1862-1905`.

## Retrageți-vă contribuția

```sh
nysh share withdraw <номер внеску> --why "чому"
```

Pentru o contribuție care nu este necesară în banca comună: dosar greșit, cotă
greșită, nu era voie să fie oferită. Cât timp nu a folosit-o nimeni, ea se
retrage imediat. Dacă este deja verificată sau dosarul are notițe ale altora,
pleacă o cerere către moderare, iar decizia vine ca notificare. Cota greșită o
corectează apoi un `share publish` obișnuit, sub cota corectă.

## Ce se află în pachet

```
manifest.json    шифра, картка, джерело сканів, знаменник, ваші поля
frames.jsonl     перелік кадрів справи
runs/<прогін>/   NNNN.txt — сторінка, рядок у рядок; плюс паспорт прогону
README.md        пояснення для того, хто відкриє пакет без Нишпорки
```

Contururile rândurilor (`*.lines.json`) pleacă într-un fișier **separat**
`….geom.nyshtext`: ele cântăresc de ×10 cât textul și sunt necesare doar
celui care are aceleași imagini.

### Ce citiri pleacă

Vocile pachetului sunt citirile dosarului, nu tot ce se află alături. Rămân
acasă, iar `pack` o numește pe fiecare, cu motivul:

- citirile de măsurare (marcajul `control_run` în pașaportul citirii);
- probele: o citire ale cărei pagini se află toate într-o citire mai completă
  **a aceluiași model** (părțile dosarului citite de un singur model pleacă
  amândouă);
- citirile altui dosar cu nume asemănător;
- citirile străine primite — le oferă autorul, nu dumneavoastră;
- cele numite de dumneavoastră: `--skip-run <прогін>`.

### Numitorul — câmpul principal

Manifestul spune **câte imagini are dosarul și câte dintre ele au fost
citite**, cu ce model și dacă s-a verificat orientarea. Fără asta, o citire
străină dă în masă un „nu s-a găsit nimic” fals: omul caută în trei pagini
luate drept trei mii, nu găsește numele de familie — și închide cinstit direcția, după ce
a făcut totul corect.

De aceea un pachet cu citire incompletă sau fără numele modelului pur și
simplu nu se va asambla. Ați citit o bucată intenționat — spuneți de ce:

```sh
nysh share pack "ДАХмО 315-1-1234" --partial "лише аркуші з нашим селом"
nysh share pack "ДАХмО 315-1-1234" --frames 408        # число кадрів справи, якщо пакувальник його не знайшов
```

## Câmpurile dumneavoastră

```sh
nysh share pack "ДАХмО 315-1-1234" \
  --as "sergiy" --contact "t.me/…" \
  --note "читав Дяком, останні аркуші підмокли" \
  --link "звідки скани=https://…" \
  --extra "plivka=105208823"
```

- `--note` — text liber; ajunge la cititor și intră în README-ul pachetului.
- `--link` — „denumire=adresă” sau doar linkul; cel mai util este cel care
  duce la scanări. O adresă cu `=` înăuntru (linkurile FamilySearch) este
  tratată întreagă.
- `--extra` — perechi „cheie=valoare”, pe care formatul le va purta
  neatinse. O pereche fără `=`, cu cheie goală sau numită de două ori —
  refuz, nu omitere tăcută.

## Ce nu intră în pachet

Programul de împachetare ia **doar** paginile de text și pașaportul citirii
— iar din pașaport doar câmpurile necesare destinatarului: modelul, motorul,
scrierea, câte pagini s-au făcut. Nu pleacă căile de pe discul
dumneavoastră, notițele de lucru (`*_note`, explicațiile măsurătorilor,
istoricul unificării), decupajele de salvare, jurnalele, carantina, depozitul
de pagini, verdictele, canonul.

Puteți vedea ce anume va pleca înainte de asamblare:

```sh
nysh share pack "ДАХмО 315-1-1234" --dry-run
```

## Carnetul dosarului

Pe lângă text, despre un dosar se știe adesea și altceva, util oricui îl va
deschide: ce conține de fapt cartea, unde inventarul arhivei a greșit titlul
sau anii, unde se află o copie. Tot aici — un rând pe care calculatorul l-a
citit strâmb, iar dumneavoastră l-ați verificat pe scanare. Toate acestea
formează carnetul dosarului. El stă lângă filele consultate și pleacă în
Supriaha **separat de text**: îl puteți completa și pentru o carte oferită de
altcineva.

```sh
nysh note add "ДАХмО 315-1-1234" --kind about --text "Метрична книга Покровської церкви, 1834–1836" --share
nysh note add "ДАХмО 315-1-1234" --kind catalog-error --field years --archive-says 1834 --actually "1834–1836" --share
nysh note add "ДАХмО 315-1-1234" --kind copy --other "ДАВіО 904-24-55" --text "копія в консисторії" --share
nysh note read "ДАХмО 315-1-1234" 0031 --line 153 --text "урожденная Прухницкая" --share

nysh note push "ДАХмО 315-1-1234" --dry-run   # що поїде
nysh note push "ДАХмО 315-1-1234"             # віддати
nysh note pull "ДАХмО 315-1-1234"             # що дописали інші
```

În Supriaha pleacă doar ce este marcat cu `--share` și lista filelor
consultate, fără comentariile dumneavoastră. Ce ține de familie — „aici este
înregistrat bunicul meu” — scrieți ca `--kind note`: o asemenea însemnare nu
pleacă niciodată, iar o însemnare cu cuvinte de familie banca comună nu o va
primi, nici dacă este marcată. Pe pagina cărții carnetul se vede separat de
text și nu intră în numărul paginilor citite: verificat cu ochiul înseamnă
rânduri alese, nu un dosar citit.

Rândul verificat pleacă în Supriaha împreună cu decupajul — fragmentul acestui
rând din scanare, un JPEG gri, dacă scanarea dosarului se află pe calculatorul
dumneavoastră (fără ea rândul pleacă doar ca text). **Împărtășind rândurile
verificate, sunteți de acord ca proprietarul Nyshporka să le poată folosi
pentru antrenarea modelelor de recunoaștere.** Altor utilizatori decupajele
nu li se dau și nu se afișează pe pagina cărții; textul verificării îl văd
toți. O însemnare retrasă (`nysh note retract` și `note push`) ia din banca
comună și decupajul.

## Primiți pachetul altcuiva

!!! tip "Dacă îl luați prin agent"
    Skill-ul `pull-case` îl duce pe agent de la `pull` până la căutarea în
    textul primit și citește cu voce tare marcajul de corespondență: ce din
    textul străin se va așeza pe imaginile dumneavoastră și ce — doar pentru
    căutare.

```sh
nysh share inspect <файл або адреса>     # подивитись, нічого не розкладаючи
nysh share import <файл або адреса>      # прийняти
nysh share geometry <….geom.nyshtext>    # докласти рамки рядків
```

Pachetele cu o legătură slabă de imaginile dumneavoastră (marcajele — în
secțiunea de mai jos) se pot refuza pentru o singură primire:
`--require exact|by-name|by-position|text-only`, iar permanent — cu câmpul de
profil `--accept-min`. Un pachet mai slab decât cerința se amână, `--force` nu
ridică această verificare; seria nu socotește asemenea pachete eșec și în
total spune câte s-au luat fără `exact`.

Ce s-a primit se poate scoate: `nysh share drop <справа|шифра|прогін>` fără
`--confirm` doar arată ce va fi îndepărtat. Se scot doar citirile cu marcajul
„din banca comună” (pe cele proprii comanda nu le atinge niciodată): textul din
depozit, indexul, decupajele, legăturile manuale, directoarele citirilor.
Pachetul-dovadă din `data/share/inbox` rămâne, pentru că pe el se pot sprijini
citări; ca să-l îndepărtați — `--drop-inbox`.

Un dosar v-a ajutat? Mulțumiți autorului cu o inimă de fier:

```sh
nysh share thanks "ДАХмО 315-1-1234"
nysh share thanks "ДАХмО 315-1-1234" --za predok --confirm
nysh share thanks
```

Prima comandă arată cui și pentru ce puteți mulțumi, a doua dă inima, a treia enumeră inimile date și
primite. Inima de fier se dă doar pentru un dosar luat din Supriaha cu cheia dumneavoastră, o dată pentru
un dosar, până la 10 pe zi. Câteva cuvinte pentru autor (`--note`) sunt opționale; le vede după
verificare. Numele dumneavoastră nu îi este arătat.

Pachetul vine de la un om pe care nu îl cunoașteți, iar receptorul nu îl
crede pe cuvânt:

- **verificările măsoară conținutul, nu declarația**: paginile, rândurile și
  hash-ul textului se numără din pachetul însuși, iar un pachet care declară
  mai mult decât conține nu trece;
- **un defect al pachetului înseamnă refuz înainte de scriere**: o cale în
  afara `runs/<прогін>/<файл>`, un nume nepermis pe Windows, o legătură
  simbolică, un fișier prea mare — și pe disc nu se scrie nimic;
- se desfac doar citirile numite în manifest și doar textul cu pașaportul;
  pașaportul se curăță cu aceeași listă albă;
- **citirea dumneavoastră nu se suprascrie niciodată** — nici cu `--force`. O
  citire cu același nume (indiferent de majuscule) — refuz. `--force`
  înlocuiește doar un pachet primit anterior;
- pachetul de la o adresă din catalog se verifică după sha256-ul lui
  (`share pull --take` face asta singur; pentru `import` și `geometry` după
  adresă — `--sha256`): un fișier înlocuit în depozit după ce banca comună l-a
  primit nu este acceptat.

## Cât de bine se va așeza textul străin pe imaginile dumneavoastră

Cheia dosarului nu este potrivită pentru asta: ea se alcătuiește din numele
directorului și din ghidul dumneavoastră al arhivelor, așa că la doi oameni
aceeași carte primește chei diferite. De aceea pachetul poartă lista
imaginilor și amprenta fotografierii, iar Nyshporka **măsoară** potrivirea și
o spune cu voce tare:

| marcaj | ce înseamnă | ce funcționează |
|---|---|---|
| `exact` | s-au potrivit toate imaginile (hash sau identificator FamilySearch) sau amprenta fotografierii pe cel puțin trei imagini | totul, inclusiv decupajele și contururile străine |
| `by-name` | s-au potrivit numele și numărul | totul, în afară de contururile străine |
| `by-position` | s-a potrivit doar numărul sau o parte din imagini | pagina da, decupajul este îndoielnic |
| `text-only` | imaginile lipsesc sau sunt altele | căutarea, pagina, cota |

Contururile străine se așază doar pe textul **aceleiași contribuții** și doar
la `exact`; altfel — refuz cu explicație (`--force`, dacă sunteți sigur).

`text-only` nu este o înfrângere, ci scenariul cel mai frecvent de folos:
găsiți numele de familie în textul altcuiva, vedeți dosarul și numărul filei —
și mergeți să vedeți scanarea însăși la sursă.

!!! danger "Potrivirea numelui de fișier nu înseamnă aceeași imagine"
    Așezarea plată renumerotează paginile, așa că două fotografieri ale
    aceleiași cărți dau ușor nume identice la conținut diferit. Tocmai de
    aceea marcajul nu se ridică niciodată prin presupunere.

## „Nu s-a găsit nimic” în textul propriu și în cel străin cântărește diferit

Citirile primite sunt marcate, iar căutarea o spune:

```
знаменник: кадрів 3772 · прочитано 3770 · у сторі прогонів 2 із 2 …
з них чужий декод: прогонів 2 із 2 · сторінок 3770 · від oksana
```

Textul străin a fost citit de alt model, pentru completitudinea lui nimeni
de aici nu răspunde, iar recitit poate fi doar cerându-l celui care l-a dat.
Dacă în el nu s-a găsit nimic, asta cântărește mai puțin decât un rezultat gol
în ce ați citit dumneavoastră — și acest lucru trebuie să se vadă.

## Banca comună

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

Catalogul — API `https://api.nyshporka.online/v1`. O oglindă proprie sau un
server de test se setează cu variabila `NYSHPORKA_TOLOKA` sau cu opțiunea
`--base`; cheia Supriaha **nu pleacă** la o asemenea adresă — nici din
depozitul de chei, nici din `NYSHPORKA_SUPRIAHA_TOKEN`. Serverul propriu
trebuie numit explicit: `NYSHPORKA_SUPRIAHA_TRUST=https://хост[:порт]` —
doar HTTPS și doar potrivire exactă a adresei; atunci cheia Supriaha pleacă
spre el. Bucla acestui calculator (`127.0.0.1`, `localhost`) este oricum de
încredere.

În fișierul `--z-fayla`, pe un rând — cota unui dosar («ЦДІАК 127-1012-8») sau
o serie («ЦДІАК 57-2», «ЦДІАК 57»); `#` începe un comentariu. Este mai rapid
decât un apel separat pentru fiecare dosar.

Banca comună dă pachetele după o normă. Când norma s-a epuizat, comanda
tipărește textul băncii comune și ora după care să repetați; seria se oprește la
prima asemenea refuz, nu se lovește de ea cu fiecare dosar. Repetați aceeași
comandă mai târziu.

`sync` cu `--repo`/`--fond` adaugă instantaneul unui singur fond la cel
existent; despre fondurile pe care instantaneul nu le cuprinde, coloana
«пул» (banca comună) spune „nu știm”, nu „nu există”.

Refuzul băncii comune (verificări, norma zilnică) Nyshporka îl afișează cu
cuvintele serverului. Când același text se află deja în banca comună,
`publish` spune dacă a fost acceptat, respins cândva sau încă neterminat —
„deja în Supriaha” înseamnă doar primul caz.

## Operații pe server

Unele operații banca comună le execută pe server: se pot porni, urmări și se
pot lua fișierele. Denumirile, descrierile și indiciile le dă serverul.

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

Marcajele rândurilor rezultatului le pune omul, după ce s-a uitat pe scanare:
`shum` — pe scanare este alt cuvânt, motorul a greșit (un asemenea marcaj îi
ajută pe toți cei care caută același lucru); `skhovaty` — cuvântul este real,
dar nu cel pe care îl căutați (ascunde doar din lista dumneavoastră); `znyaty`
— scoate marcajul. Ce apeluri primesc marcaje hotărăște serverul.

Ce vă așteaptă și cum se ia totul deodată:

```sh
nysh share hotove                               # готове до забору й те, що ще йде
nysh share zabraty --usi --do <тека>            # усе готове, кожен виклик у свою підтеку
nysh share zabraty --usi --do <тека> --stezhyty # і далі чекати, доки не закінчиться все
nysh share vyklyk-pochaty 123                   # згода почати виклик, що чекав на перегляд
```

Numerele apelurilor dumneavoastră neînchise clientul le ține minte pe acest
calculator. La începutul sesiunii asistentul vede doar numărul lor, fără
interogare în rețea; ce este gata, întreabă serverul deja cu comanda
`share hotove`. La fel, după prima `share dovidka` reușită, fiecare sesiune nouă
îi amintește de această comandă, iar în directorul agentului existent se așază
un skill scurt `supriaha-operatsii`: când să fie chemat și ce să întrebe. Îl dă
serverul, îl actualizează fiecare `dovidka`, iar refuzul definitiv al
serverului îl îndepărtează.

Fără `--kliuch`, comanda creează singură o cheie de repetabilitate; o repornire
cu aceeași cheie întoarce același apel.

`zabraty` descarcă arhivele, verifică fiecare fișier după lista serverului
(sha256) și pune în director doar pe cele care s-au potrivit. Abia atunci
serverul aude „luat” și îndepărtează arhiva. Un fișier care nu s-a potrivit nu
se pune și nu se confirmă: o repornire îl va lua din nou, iar ce s-a pus deja nu
se descarcă a doua oară. Pașaportul de la server se află în
`_supriaha_vyklyk.json` din director; omului i se afișează doar indiciul din el,
dacă există.

Ce nu face comanda:
- **nu suprascrie ce e străin.** Un fișier care se află deja în director cu alt
  conținut rămâne, iar comanda îl numește conflict;
- **nu ia nume periculoase.** Un nume cu directoare, cu disc (`C:…`), cu un
  dispozitiv Windows (`NUL`, `CON`) sau un nume de serviciu al directorului nu
  se pune deloc;
- **nu desface arhive comprimate și nu ia fișiere de peste 200 MB.**

S-a luat doar o parte (nepotrivire sau conflict) — comanda se termină cu eroare.
Adresa arhivei trăiește o oră: pe cea expirată comanda o înlocuiește singură cu
una nouă. Cu `--stezhyty` ea așteaptă defecțiunile scurte ale serverului, iar o
arhivă care de trei ori la rând nu s-a potrivit o lasă până la următoarea
pornire.

## Cheile: numele de familie în toate cărțile Supriahei {#kliuchi}

Cheile caută un nume de familie în textul tuturor cărților băncii comune și
răspund în ce cărți apare. Căutarea se face pe server, după grafii normalizate,
fără model de limbaj. Dosarele citite de dumneavoastră le caută, ca și până
acum, `nysh text find`.

Cheile sunt accesibile pe tarif sau pentru contribuții în Supriaha de la
50 000 de pagini. Ce vi s-a deschis anume dumneavoastră arată
`nysh share vyklyky`.

Serverul nu adaugă grafii singur: ce nu a fost numit, nu s-a căutat. De aceea
în cerere se enumeră cazurile, forma feminină, ortografia veche, transcrierea
latină și poloneză, greșelile obișnuite ale scribului. Până la 20 de grafii, un
nume de familie pe apel.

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

Ce merită știut despre rezultat:

- Satul și regiunea sunt necesare: un apel complet citește până la 60 de cărți
  sau 120 MB de text, în ordinea „satul cu numele de familie, apoi ținutul,
  apoi restul”. Cărțile peste limită rămân în listă cu mențiunea
  `ne_prochytano`: asta înseamnă „nu a fost citit de acest apel”, nu „nu
  există”.
- Rezultatul are un numitor: câte cărți sunt în banca comună, câte cu fiecare
  grafie, de ce a intrat o carte în listă. Înainte de concluzia „numele de
  familie nu există” uitați-vă la el.
- Locul „Біла” îl găsește și pe „Біла Церква”; verificați locurile cărții.
- O mențiune este un indiciu, nu un fapt: rândul și pagina se verifică pe
  scanare. Cheile se construiesc din text automat, iar motorul stâlcește
  mijlocul cuvântului, așa că cartea unui sat fără mențiuni merită luată
  întreagă (`nysh share pull "<шифра>" --take`) și căutată cu
  `nysh text find`.
- Aceiași parametri întorc în decurs de o săptămână același apel: păstrați
  răspunsul în directorul căutării, nu apelați din nou.

Skill-ul `kliuchi` duce agentul pe aceeași cale.

## Oglinda și filtrul de gunoi {#dzerkalo}

Oglinda este una dintre operațiile de pe server: ea adună grupuri de mențiuni
ale unui cuvânt din cărțile băncii comune. Printre mențiuni este mult gunoi:
volost, un prenume, o formulă, un fragment de cuvânt, nu numele de familie al
unui om. Filtrul dă fiecărui grup un scor „cuvântul stă ca nume de familie” și
alcătuiește un fișier ordonat după scor: sus — cele mai probabile mențiuni
adevărate, jos — cel mai probabil gunoi.

```sh
nysh share vyklyk-rezultat 123 --param view=groups --vse --do mirror.jsonl
nysh share filtr mirror.jsonl --napysannia "Гнатюк" --napysannia "Hnatiuk"
```

Rezultatul — `mirror.jsonl.filtr.jsonl` (alt loc — `--do`). Filtrul nu scoate
nimic și nu are prag: un scor mic înseamnă „uitați-vă ultimul”, nu „nu este
cel”. Decizia despre un rând o ia omul, iar marcajul se dă cu comanda
`vyklyk-dia`. Filtrul este experimental. Pe etalonul Oglinzii el a scos 51 %
din gunoi fără pierderea mențiunilor adevărate; punctul „fără pierderi” a fost
măsurat pe un singur nume de familie, de aceea în pachet el nu este prag, ci
doar ordine de parcurgere.

Calculează Nyshporka însăși, pe procesorul dumneavoastră, fără placă video:
aproximativ 26 ms pe grup în două fire, deci un rezultat de zeci de mii de
grupuri durează până la o oră. Pentru aceasta este necesar suplimentul `filtr`
(`nysh update` îl păstrează) și ponderile de circa 470 MB, care se descarcă la
primul apel sau cu comanda `nysh share filtr --vahy`.

## Registrul inventarului fondului din Supriaha

Registrul inventarului este lista tuturor dosarelor unui fond, cu titlu, ani și
locul unde scanarea este online. Un registru încărcat în Supriaha se poate lua
gata făcut, fără a-l aduna singur:

```sh
nysh registry remote                          # які фонди є в Супрязі і станом на коли
nysh registry pull --repo DAHMO --fond 315    # взяти фонд
nysh registry pull                            # дотягнути всі взяті, лише змінене
```

Registrul propriu de pe disc este mai tare decât cel luat. Inventarele pe care
Supriaha le caută după titlurile dosarelor — vedeți pagina [Засіки](zasiky.md).

## Urma schimbului

`data/share/journal.jsonl` ține minte ce a venit de unde și ce a plecat unde,
iar pachetele primite rămân în `data/share/inbox`. Aceasta nu este evidență de
dragul evidenței: un fapt luat dintr-o citire străină și trecut în canon
trebuie să se sprijine pe un fișier permanent — altfel citarea va rămâne în
aer de îndată ce veți șterge descărcarea.

```sh
nysh share list          # журнал
nysh share stats         # скільки віддано, скільки прийнято, від кого
```

## Licență

Pachetul numește condițiile în care se oferă textul și, separat, condițiile sursei
scanărilor (`--source-terms`), dacă există. Licența textului pentru contribuțiile noi este
una singură — `CC-BY-NC-SA-4.0`; fondul nu primește alta, iar `--license` cu alt nume este
refuzat. Profilul în care era trecută altă licență este schimbat de Nyshporka, care o spune
o singură dată.
Contribuțiile deja date rămân sub licența lor, inclusiv CC0-1.0.

Un cont fără adresă de e-mail confirmată predă dosare numai sub `CC0-1.0`: licența unui
astfel de cont o numește fondul, iar profilul se schimbă singur. Înainte de predare, fondul
trebuie să aibă răspunsul dumneavoastră propriu „Sunt de acord” la
[condițiile Supriaha](https://nyshporka.online/ro/supriaha/umovy). Dacă lipsește, Nyshporka
nu împachetează și nu încarcă nimic și numește pagina condițiilor: deschideți-o, intrați cu
același cont, citiți condițiile și apăsați „Sunt de acord”, apoi repetați comanda. Același
buton acceptă și condițiile Zasiky. Un agent nu acceptă condițiile în locul dumneavoastră.
