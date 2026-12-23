# Întrebări frecvente

## Scanări și spațiu pe disc

### Trebuie să descarc toate scanările pe calculator?

Da. Ca să citească o filă, modelul o taie în rânduri și trece prin fiecare —
sunt zeci de accesări ale fișierului pentru o singură pagină; „din zbor” de pe
site-ul arhivei nu se poate citi așa.

### Dacă șterg apoi scanările — se pierd informațiile?

Nu toate. **Rămân** textul citit, evidența celor consultate, descoperirile și
notițele: ele sunt în directorul de lucru Nyshporka, nu în directorul cu
scanări, iar căutarea în text funcționează în continuare. **Dispar**
decupajele și posibilitatea de a verifica un candidat cu ochiul sau de a
reciti dosarul cu alt model.

Așa că, înainte de a elibera spațiu, duceți dosarul până la capăt. Mai ieftin
— mutați directorul pe un disc extern și spuneți-i asistentului
(`nysh roots add "E:\скани"`): dosarul nu va dispărea din liste.

### Cât spațiu este necesar?

Aplicația cu modelele de citire — aproximativ 3 GB. Scanările — câte sunt (o
filă de registru metric are 2–8 MB). Textul citit — câțiva MB pe dosar.

### Arhiva a dat un PDF, nu pagini separate

Nu trebuie desfăcut nimic: PDF-ul se poate pune în directorul dosarului așa
cum este, paginile se desfac singure în imagini înainte de citire, și se
numără paginile, nu fișierele. Imaginile separate se iau în formatele `jpg`,
`png`, `tif`, `webp`. O carte tipărită cu strat de text (de exemplu, din
Чтиво) nu are nevoie de model: textul există deja.

### Dosarul a fost deja citit de cineva în Supriaha. Îl citesc a doua oară?

Nu: textul gata făcut se ia din [Supriaha](share.md) (`nysh share pull`), iar
căutarea în el funcționează imediat. Dar pentru decupajele din scanare sunt
necesare imaginile dumneavoastră: de aceea Nyshporka verifică dacă textul
străin se potrivește peste ele, iar dosarele fără imagini le numește într-o
listă „puneți imaginile — și acceptați din nou”. Ca să se ia doar ce va avea
decupaje, există `nysh share setup --accept-min exact`.

## Arhive

### Se poate lucra cu scanările oricărei arhive?

Da, imediat: codurile tuturor arhivelor regionale și centrale ale Ucrainei
sunt deja în ghid, așa că cota `ДАКО 13-1-1` este acceptată fără setări. În
ghid sunt și arhive și biblioteci poloneze, lituaniene, letone, belaruse și
ungare. Diferența este doar dacă Nyshporka știe să parcurgă singură catalogul
arhivei: ea caută și descarcă dosare în ARCHIUM (ДАХмО, ЦДІАК, ЦДАВО, ЦДАГОУ,
ЦДАМЛМ, arhivele din Kiev, Kropivnițki, Liov, Poltava și altele), pe site-urile
arhivelor regionale (Odesa, Dnipropetrovsk, Harkov, Mîkolaiiv, Herson, Lugansk,
Rivne, Sumî), în Wikimedia Commons și în «Бабин Яр». Ce poate face fiecare
sursă și unde sunt limitele ei — `nysh sources`; pentru o arhivă fără catalog
gata făcut cereți-i asistentului.

### Descarcă Nyshporka dosare de pe FamilySearch?

Nu, și nu va descărca: asta cere o sesiune activă în browser, iar descărcarea
în masă contravine regulilor serviciului. În schimb există **indexul
microfilmelor**: ce sat pe ce imagini ale cărui microfilm se află. El răspunde
la „unde sunt registrele metrice ale satului meu” fără descărcare, dar
deocamdată acoperă doar Moldova.

Dacă imaginile microfilmului sunt deja pe discul dumneavoastră, ele pot fi
luate în evidență ca dosar: `nysh case <тека> --shifra "<архів фонд-опис-справа>" --dgs <номер
групи зображень>`. Numărul va intra în pașaport ca sursă a scanărilor.

## Citire

### Este nevoie de placă video?

Nu. Fără ea, citirea depinde de procesor, iar viteza depinde de el și de
câte rânduri are pagina: de la ~20 de secunde la câteva minute pe pagină. Cu
placă video — ~10–15 secunde. Un dosar mare poate fi
citit pe un [calculator închiriat](cloud.md).

### Cum citesc mai multe dosare la rând fără să stau lângă calculator?

Puneți-le la coadă: `nysh queue add <справи>`, apoi `nysh queue run`. Coada
duce dosarele unul după altul; dacă vreunul nu poate merge mai departe
(lipsește cota, sursa nu dă imaginile), el așteaptă decizia dumneavoastră, iar
coada îl ia pe următorul. `nysh queue` arată ce se află în ce etapă și cât a
mai rămas. Oprire după dosarul curent — `nysh queue stop`; după oprire sau
după ce calculatorul a fost închis, `nysh queue run` continuă din același loc.

### Textul iese cu greșeli — este o defecțiune?

Nu, este plafonul tehnologiei pe un asemenea material. În cursiva din
secolele XVIII–XIX, calculatorul încurcă între un sfert și o treime din
litere: «Franciszka Lubkowskiego» devine «Francisrha Lubhoustrio90». Textul
este necesar ca să **căutați** în el — căutarea este aproximativă și găsește
și numele de familie stâlcit — iar ce s-a găsit se verifică pe scanare.

### De ce două modele pentru chirilică?

Diak (noua generație se numește Diak-Litopysets) citește aceleași rânduri ca Pysar, dar greșește **altfel**: se ține mai
aproape de trăsăturile scrisului acolo unde Pysar pune un cuvânt plauzibil.
Împreună găsesc mai mult decât fiecare separat.

### Citește Nyshporka cărți poloneze, latină, secolul XX?

Modelele sunt antrenate pe cursiva din secolele XVIII–XIX din arhive
ucrainene, moldovenești și poloneze. Alfabetul latin (acte notariale, registre
ale bisericilor catolice) îl citește Skryba. Pe un scris pe care modelul nu
l-a văzut, greșelile sunt mai multe — la Skryba, pe mâini străine, cam fiecare a
șaptea literă. Pentru căutarea unui nume de familie de obicei este suficient,
pentru o citare cuvânt cu cuvânt — nu, așa că primul dosar dintr-un material
nou merită verificat cu ochiul. Antrenarea suplimentară a modelului pe
scrisul dumneavoastră — [este posibilă](train.md). Pentru scrierile înguste
există [specialiști](specialists.md): de exemplu, Logofet citește chirilica
românească (moldovenească) a Basarabiei.

### Citește Nyshporka cifrele corect?

Cifrele din textul citit nu sunt un fapt. Începând cu versiunea 0.53, o
celulă îngustă de tabel cu un număr (an, vârstă, număr, sumă) este văzută de
motor întreagă, nu tăiată pe laterale, iar rulările noi citesc mai bine
asemenea numere. Rulările vechi au rămas cum erau: un dosar cu tabele poate fi
recitit. Un număr cu mai multe cifre verificați-l oricum pe scanare: mașina
greșește în el la fel de sigur ca într-un cuvânt.

## Asistentul

### Se poate fără asistent?

Lucrurile simple — da: în aplicația din browser puteți consulta ghidurile,
textul citit și ce s-a găsit. Dar de la „unde să caut” la „iată strămoșul
dumneavoastră” Nyshporka este gândită să meargă împreună cu asistentul: el
face zeci de pași care manual ar dura zile.

### Există un server MCP sau un plugin pentru asistentul meu?

Nu există server MCP: a fost scos, pentru că asistentului îi ajunge linia de
comandă. El lucrează cu Nyshporka prin comenzile `nysh` și prin **skilluri** —
ordini de lucru gata făcute (cum se citește un dosar, cum se caută un nume de
familie, unde să sapi), pe care pachetul le instalează singur:
`nysh skills install --user` (pentru Codex și alții — `--target <тека>`, vezi
[instalarea](install.md#inshi-pomichnyky)). Se potrivesc Claude Desktop, Claude
Code, Codex și orice asistent care citește skilluri în formatul SKILL.md. Dacă
Nyshporka a fost vreodată conectată ca server MCP, scoateți-l din setările
asistentului (`claude mcp remove nyshporka`); `nysh migrate` va arăta unde mai
este înscris.

### Ce face asistentul și ce face Nyshporka?

Citirea manuscrisului și căutarea le face Nyshporka pe calculatorul
dumneavoastră — nu costă nimic, doar timp. Asistentul decide ce urmează,
pornește pașii, triază potrivirile găsite și explică rezultatul. Cu ochii
citește doar decupajele locurilor selectate, iar integral — numai la
**analiza actelor pe câmpuri** (date, nume, roluri): asta înseamnă
aproximativ 84 de mii de tokenuri pe scanare, adică pentru o carte de două
sute de file — milioane de tokenuri, iar trecerile necesare sunt două. Tot
lanțul — [„Cum funcționează”](how-it-works.md) (în ucraineană).

## Supriaha

### Cum găsesc rapid un nume de familie în toate cărțile din Supriaha?

Pentru asta există **Cheile**: asistentul întreabă Supriaha în ce cărți apare
numele de familie și, la nevoie, arată rândurile cu mențiunile. Dați numele de
familie în toate grafiile. Accesul la Chei — pe tarif sau pentru contribuții în
Supriaha de la 50 000 de pagini. Ordinea de lucru — în
[secțiunea „Cheile”](share.md#kliuchi).

Căutarea în ce ați citit dumneavoastră nu depinde de Chei: `nysh text find`
caută în tot ce se află pe calculatorul dumneavoastră, inclusiv în ce a fost
primit din Supriaha.

## Bani și confidențialitate

### Cât costă?

Nyshporka, Supriaha și modelele de citire sunt gratuite, codul este liber
(AGPL-3.0). Plătiți doar pentru asistent (abonamentul lui) și, dacă doriți,
pentru închirierea unui calculator pentru citire — costul se vede **înainte**
de închiriere. Proiectul se poate sprijini voluntar prin pictograma inimii din
partea de sus a ferestrei aplicației: serverul, stocarea și dezvoltarea sunt
plătite din contribuțiile celor care sprijină. Nu există memento-uri sau
ferestre pop-up.

### Pot lua bani pentru cercetarea făcută cu Nyshporka?

Da, dacă cercetați dumneavoastră înșivă. Ponderile modelelor lansate începând
cu versiunea 0.37 au licența CC BY-NC-SA 4.0 cu o permisiune suplimentară: o
persoană fizică le poate folosi pentru cercetări genealogice plătite, pe care
le execută ea însăși, inclusiv la comanda clienților. Permisiunea nu se extinde
la organizații (persoane juridice) și nu dă dreptul de a încorpora ponderile în
produsul, serviciul sau API-ul altcuiva, de a oferi unor terți accesul la
recunoaștere cu ele ca serviciu sau de a le distribui în cadrul unui produs
comercial. Pentru aceasta este nevoie de permisiunea scrisă a autorului sau de
o licență comercială (contactul — în licența de mai jos). Ponderile lansate
înainte de 0.37 rămân sub CC BY-SA 4.0 și, în condițiile ei, sunt potrivite și
pentru uz comercial. Condițiile exacte — în
[`LICENSE-MODELS.md`](https://github.com/SERGIUSH-UA/nyshporka/blob/main/LICENSE-MODELS.md).

### Scanările mele sunt trimise undeva?

Nu. Nu există telemetrie, nu este nevoie de cont pentru lucru. Scanările,
textul citit și notițele stau într-un director de pe discul dumneavoastră. În
rețea Nyshporka iese doar atunci când ați cerut: căutare în cataloage,
descărcarea unui dosar, instalarea modelelor, actualizare. Lista completă —
[politica de confidențialitate](https://github.com/SERGIUSH-UA/nyshporka/blob/main/PRIVACY.md).
Se numără doar descărcările ponderilor modelelor: ce model și ce versiune, prima
instalare sau actualizare, sistemul de operare; adresa IP nu se păstrează.

Puteți împărtăși textul citit în [Supriaha](share.md) doar după conectare
(`nysh share login`) și doar cu acordul dumneavoastră: se oferă textul citit
automat și descrierea dosarului. Scanările dosarului și notițele nu intră
niciodată în pachet. Ce anume va pleca se vede înainte de încărcare:
`nysh share push --dry-run` nu oferă nimic. Întrebarea băncii comune înaintea fiecărei citiri și oferirea automată
a textului citit — ambele moduri sunt dezactivate implicit, le activați
dumneavoastră (`nysh share setup`).

### Se poate muta cercetarea pe alt calculator?

Da. Pe calculatorul vechi închideți fereastra Nyshporka și rulați
`nysh workspace export <director pe un disc>`: copia este verificată fișier cu
fișier, iar o nouă rulare în același director copiază doar ce s-a schimbat.
`--with-roots` adaugă directoarele cu scanări aflate în afara spațiului de
lucru, `--with-data` — cataloagele și ponderile modelelor pentru un calculator
fără internet. Pe calculatorul nou instalați Nyshporka și rulați
`nysh workspace import <directorul copiei>`: spațiul este refăcut, directoarele
cu scanări ajung în noile locuri, iar comanda spune ce a mai rămas de făcut
(motoarele de citire, autentificarea în Supriaha). Descrierea fiecărui dosar se
află în directorul dosarului însuși, așa că un singur dosar poate fi dat în
continuare unui coleg printr-o simplă copie a directorului.

## Actualizare și dezinstalare { #onovlennia }

### Cum actualizez?

Cereți-i asistentului sau rulați `nysh update --check` — comanda vă spune dacă
există o versiune mai nouă și cu ce rând să actualizați exact pe calculatorul
dumneavoastră. Pe Windows cel mai simplu este să descărcați noul program de
instalare și să-l rulați peste cel vechi: cercetarea, modelele și ghidurile
rămân la locul lor. Altfel — `nysh update` (închideți mai întâi aplicația) sau
butonul „Оновити зараз” (Actualizează acum) de pe ecranul „Оновлення”
(Actualizări) (meniul „Сервіс”): consola se va închide pentru un minut-două și
se va deschide din nou, iar dacă actualizarea nu reușește, rămân versiunea
anterioară și jurnalul. `nysh update` actualizează și catalogul ghidurilor
(biserici, parohii romano-catolice, registre ale grodurilor, inventare ale
fondurilor) — chiar și când nu există o versiune nouă a programului; doar
ghidurile — `nysh catalog update`.

### Ce fac după actualizare?

Rulați `nysh migrate` sau cereți-i asistentului. Nyshporka vă amintește singură:
după actualizare, comenzile tipăresc rândul „Нишпорку оновлено … —
nysh migrate”. Migrarea actualizează cunoștințele asistentului (sfaturile și
skillurile depășite) și spune ce e de făcut anume în spațiul dumneavoastră. De
obicei sunt `nysh models get` (modele noi), `nysh skills install` (skilluri
noi) și `nysh text index` (reconstruirea stocului de căutare, când s-a schimbat
formatul lui). `nysh migrate --scan` caută teze depășite în memoria și în
notițele asistentului.

### Cum urmăresc actualizările?

Implicit, Nyshporka nu amintește de versiunile noi și nu iese singură în
rețea: așa promite politica de confidențialitate. Ce a apărut se poate afla
astfel:

* pagina [„Ce e nou”](whats-new.md): ce a devenit posibil cu fiecare versiune,
  în limbaj simplu; jurnalul tehnic complet al
  [modificărilor](https://github.com/SERGIUSH-UA/nyshporka/blob/main/CHANGELOG.md);
* ecranul „Оновлення” (Actualizări) din aplicație: ce este instalat, ce a apărut,
  notele versiunii, modelele noi de citire cu butonul „Завантажити”
  (Descarcă), butonul „Перевірити зараз” (Verifică acum);
* clopoțelul din partea de sus a ferestrei: se aprinde când a apărut o versiune
  nouă sau există modele pe care nu le aveți încă. Pentru aceasta activați
  verificarea în „Налаштування → Мережа” (Setări → Rețea): atunci o dată pe zi,
  cât timp consola este deschisă, sunt întrebate pypi.org (numărul versiunii) și
  site-ul Nyshporka (notele). Fără aceasta — doar la buton.

### Cum dezinstalez Nyshporka?

`nysh uninstall` arată ce va fi dezinstalat, `nysh uninstall --yes --all`
dezinstalează totul, împreună cu modelele. Pe Windows se poate și ca un
program obișnuit — „Programe și caracteristici”. **Directorul de lucru cu
cercetarea dumneavoastră nu se șterge niciodată.**

## Când căutarea nu a găsit nimic { #nichogo-ne-znaishlos }

Un rezultat gol este cel mai scump răspuns în genealogie, pentru că „nu
există” închide o direcție pentru mult timp. Înainte să-l credeți, întrebați-vă
(sau întrebați asistentul) patru lucruri:

1. **Este textul lizibil?** Consultați dosarul în răsfoitor. Zgomot continuu —
   atunci un rezultat gol vorbește despre calitatea citirii, nu despre
   prezența numelui de familie.
2. **Câte file au fost căutate de fapt?** „Nu s-a găsit în 180 de file din
   300” și „nu s-a găsit” sunt răspunsuri diferite.
3. **Găsește căutarea ceea ce sigur se află aici?** Căutați un nume de familie
   pe care l-ați văzut deja pe scanare cu ochii dumneavoastră. Nu s-a găsit —
   problema este la căutare.
4. **S-a căutat în sursele potrivite?** Cereți-i asistentului planul: ce surse
   au fost parcurse, cât a consultat fiecare și ce urmează.

Asistentul mai știe două căi ocolitoare: să caute neamul după **prenume și
patronimice**, pe care modelul le stâlcește mai puțin decât un nume de familie
lung, și **autoverificarea** — dacă vede căutarea filele unde numele de
familie l-ați notat deja dumneavoastră.

## Ce nu există încă { #chogo-shche-nemaie }

Cinstit, fără nimic ascuns:

* **Scanările le aduceți dumneavoastră** — un program de descărcare de pe
  FamilySearch nu există și nu va exista.
* **Analiza actelor pe câmpuri o face asistentul pe costul dumneavoastră.**
  Nyshporka pregătește fila și verifică dacă este completă, dar nu analizează
  ea însăși actele: un serviciu plătit încorporat v-ar cheltui banii fără
  acordul dumneavoastră.
* **Tipul paginii** (registru metric, copertă, index) îl stabilește omul sau
  asistentul — Nyshporka însăși nu îl recunoaște.
* **O filă decolorată s-ar putea să nu o salveze nimic** — nici mărirea, nici
  recitirea. O asemenea parte a dosarului se refotografiază sau se acceptă
  incompletă.
* **Modelele de citire sunt bune pe materialul pe care au învățat**; pe altul,
  un text prost arată la fel de sigur ca unul bun.
* **Inventare nu există pentru toate fondurile** — doar acolo unde inventarul
  este publicat pe site-uri pe care Nyshporka știe să le citească sau a fost
  deja adunat în Supriaha (`nysh registry remote` arată ce fonduri există).
* **Indexul microfilmelor acoperă doar Moldova.**

Detaliile tehnice ale limitelor — în [ghidul posibilităților](agents/features.md#mezhi-chogo-shche-nemaie).

## Dacă ceva nu merge

| ce vedeți | ce să faceți |
|---|---|
| „comanda `nysh` nu a fost găsită” | Închideți și redeschideți asistentul (Claude — complet, prin pictograma de lângă ceas) sau fereastra terminalului |
| „Windows v-a protejat PC-ul” | „Mai multe informații” → „Executare oricum”. Verificați fișierul — după `.sha256` din [versiune](https://github.com/SERGIUSH-UA/nyshporka/releases/latest) |
| programul de instalare s-a încheiat cu „cod 1” | Uitați-vă la ultimele rânduri ale ieșirii: cel mai des — o descărcare întreruptă, lipsă de spațiu sau un antivirus. Detalii — [instalare](install.md#yakshcho-shchos-ne-tak) |
| fereastra aplicației este goală | O fereastră goală scrie mereu ce lipsește. Cel mai des dosarul nu a fost încă înregistrat sau catalogul nu a fost construit — întrebați asistentul |
| asistentul recomandă o comandă care nu mai există sau scrie despre ceva depășit | După actualizare nu s-a făcut migrarea: `nysh migrate` ([ce este](#onovlennia)) |
| jumătate din ferestre lipsesc | Părți ale aplicației se pot dezactiva: ⚙ → «Частини застосунку» (Părțile aplicației). Setul `catalog` nu are citirea manuscrisului |
