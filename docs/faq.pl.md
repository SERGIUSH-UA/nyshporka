# Częste pytania

## Skany i miejsce na dysku

### Trzeba pobrać wszystkie skany na komputer?

Tak. Aby odczytać kartę, model tnie ją na wiersze i przechodzi przez każdy — to
dziesiątki odwołań do pliku na jedną stronę, „w locie” ze strony archiwum tak
się nie czyta.

### Jeśli potem usunę skany — informacje się skasują?

Nie wszystkie. **Zostają** odczytany tekst, ewidencja przejrzanego, znaleziska i
notatki: są w folderze roboczym Nyshporki, a nie w folderze ze skanami, i
wyszukiwanie w tekście działa dalej. **Znikają** wycinki i możliwość obejrzenia
kandydata na własne oczy czy ponownego odczytu jednostki innym modelem.

Dlatego zanim zwolnisz miejsce, doprowadź jednostkę do końca. Taniej —
przenieść folder na dysk zewnętrzny i powiedzieć o tym asystentowi
(`nysh roots add "E:\скани"`): jednostka nie zniknie z list.

### Ile miejsca potrzeba?

Aplikacja z modelami odczytu — około 3 GB. Skany — tyle, ile ich jest (karta
księgi metrykalnej waży 2–8 MB). Odczytany tekst — kilka MB na jednostkę.

### Archiwum dało PDF, a nie osobne strony

Niczego rozkładać nie trzeba: PDF można wkładać do folderu jednostki jak jest,
strony same rozłożą się na skany przed odczytem, a liczone są właśnie strony, nie
pliki. Pojedyncze skany przyjmują formaty `jpg`, `png`, `tif`, `webp`. Drukowana
książka z warstwą tekstową (na przykład z „Chtyva”) nie potrzebuje modelu: tekst
już jest.

### Jednostkę już ktoś czytał w Supriasze. Czytać drugi raz?

Nie: gotowy tekst bierze się z [Supriahi](share.md) (`nysh share pull`), a
wyszukiwanie w nim działa od razu. Ale do wycinków ze skanu potrzebne są Twoje
skany: dlatego Nyshporka sprawdza, czy cudzy tekst na nie pasuje, a jednostki
bez skanów podaje listą „połóż skany — i przyjmij ponownie”. Żeby brać tylko to,
do czego będą wycinki, jest `nysh share setup --accept-min exact`.

## Archiwa

### Czy można pracować ze skanami z dowolnego archiwum?

Tak, od razu: kody wszystkich obwodowych i centralnych archiwów Ukrainy są już
w informatorze, więc sygnatura `ДАКО 13-1-1` jest przyjmowana bez ustawień. W
informatorze są także archiwa i biblioteki polskie, litewskie, łotewskie,
białoruskie i węgierskie. Różnica polega tylko na tym, czy Nyshporka potrafi sama
chodzić po katalogu archiwum: szuka i pobiera jednostki w ARCHIUM (ДАХмО, ЦДІАК,
ЦДАВО, ЦДАГОУ, ЦДАМЛМ, kijowskie, kropywnyckie, lwowskie, połtawskie i inne
archiwa), na stronach archiwów obwodowych (odeskiego, dniepropetrowskiego,
charkowskiego, mikołajowskiego, chersońskiego, ługańskiego, równieńskiego,
sumskiego), w Wikimedia Commons i w „Babim Jarze”. Co potrafi każde źródło i
gdzie są jego granice — `nysh sources`; dla archiwum bez gotowego katalogu poproś
asystenta.

### Czy Nyshporka pobiera jednostki z FamilySearch?

Nie i nie będzie: wymaga to aktywnej sesji w przeglądarce, a masowe pobieranie
narusza zasady serwisu. Zamiast tego jest **indeks mikrofilmów**: która wieś na
których skanach którego mikrofilmu. Odpowiada on na pytanie „gdzie są metryki
mojej wsi” bez pobierania, ale na razie obejmuje tylko Mołdawię.

Jeśli skany mikrofilmu masz już na dysku, można je wziąć do ewidencji jako
jednostkę: `nysh case <тека> --shifra "<архів фонд-опис-справа>" --dgs <номер
групи зображень>`. Numer trafi do paszportu jako źródło skanów.

## Odczyt

### Czy potrzebna jest karta graficzna?

Nie. Bez niej odczyt opiera się na procesorze, a szybkość zależy właśnie od
niego i od tego, ile na stronie jest wierszy: od ~20 sekund do kilku minut na
stronę. Z kartą graficzną — ~10–15 sekund. Dużą jednostkę można odczytać na
[wynajętym komputerze](cloud.md).

### Jak odczytać kilka jednostek po kolei i nie siedzieć obok?

Ustawić je w kolejce: `nysh queue add <справи>`, potem `nysh queue run`.
Kolejka prowadzi jednostki jedną po drugiej; jeśli któraś nie może iść dalej
(brakuje sygnatury, źródło nie oddaje skanów), czeka na Twoją decyzję, a
kolejka bierze następną. `nysh queue` pokazuje, co jest na jakim etapie i ile
zostało. Zatrzymać po bieżącej jednostce — `nysh queue stop`; po zatrzymaniu
lub wyłączeniu komputera `nysh queue run` kontynuuje od tego samego miejsca.

### Tekst wychodzi z błędami — to usterka?

Nie, to granica możliwości technologii na takim materiale. W kursywie z
XVIII–XIX w. maszyna myli od jednej czwartej do jednej trzeciej liter:
„Franciszka Lubkowskiego” staje się „Francisrha Lubhoustrio90”. Tekst jest
potrzebny, żeby w nim **szukać** — wyszukiwanie jest przybliżone i znajduje
przekręcone nazwisko — a znaleziska ogląda się na skanie.

### Po co dwa modele do cyrylicy?

Diak (nowa generacja nazywa się Diak-Litopysiec) czyta te same wiersze co Pysar, ale myli się **inaczej**: trzyma się
bliżej samych kresek tam, gdzie Pysar podstawia prawdopodobne słowo. Razem
znajdują więcej niż każdy z osobna.

### Czy Nyshporka czyta księgi polskie, łacinę, XX wiek?

Modele wytrenowano na kursywie z XVIII–XIX w. z archiwów ukraińskich,
mołdawskich i polskich. Alfabet łaciński (akta notarialne, księgi
rzymskokatolickie) czyta Skryba. W piśmie, którego model nie widział, błędów
jest więcej — u Skryby przy obcych charakterach pisma mniej więcej co siódma litera. Do
wyszukania nazwiska zwykle to wystarcza, do dosłownego cytatu — nie, więc
pierwszą jednostkę z nowego materiału warto sprawdzić wzrokiem. Douczyć model
na własnym piśmie — [można](train.md). Dla wąskich pism są
[specjaliści](specialists.md): na przykład Logofet czyta rumuńską (mołdawską)
cyrylicę Besarabii.

### Czy Nyshporka dokładnie czyta cyfry?

Cyfry z odczytu to nie fakt. Od wersji 0.53 wąską komórkę tabeli z liczbą (rok,
wiek, numer, suma) silnik widzi w całości, a nie obciętą z boków, i nowe odczyty
czytają takie liczby lepiej. Stare odczyty zostały, jakie były: jednostkę z
tabelami można odczytać ponownie. Liczbę wielocyfrową i tak sprawdzaj ze
skanem: maszyna myli się w niej równie pewnie jak w słowie.

## Asystent

### Czy można bez asystenta?

Proste rzeczy — tak: w aplikacji w przeglądarce można przejrzeć informatory,
odczytany tekst i znaleziska. Ale drogę od „gdzie szukać” do „oto Twój
przodek” Nyshporka ma przechodzić razem z asystentem: wykonuje on dziesiątki
kroków, które ręcznie zajęłyby dni.

### Czy jest serwer MCP albo wtyczka dla mojego asystenta?

Serwera MCP nie ma: usunięto go, bo asystentowi wystarcza wiersz poleceń.
Pracuje on z Nyshporką poleceniami `nysh` i **skillami** — gotowymi schematami
pracy (jak odczytać jednostkę, jak szukać nazwiska, gdzie kopać), które pakiet
instaluje sam: `nysh skills install --user` (dla Codex i innych — `--target
<тека>`, zob. [instalacja](install.md#inshi-pomichnyky)). Pasuje Claude Desktop,
Claude Code, Codex i każdy asystent czytający skille w formacie SKILL.md. Jeśli
Nyshporkę kiedyś podłączano jako serwer MCP, usuń go z ustawień asystenta
(`claude mcp remove nyshporka`); `nysh migrate` podpowie, gdzie jeszcze jest
wpisany.

### Co robi asystent, a co Nyshporka?

Odczyt rękopisu i wyszukiwanie wykonuje Nyshporka na Twoim komputerze — to nic
nie kosztuje, poza czasem. Asystent decyduje, co robić dalej, uruchamia kroki,
przesiewa znalezione trafienia i objaśnia wynik. Oczami czyta tylko wycinki
wybranych miejsc, a w całości — wyłącznie przy **opracowaniu aktów w pola**
(daty, imiona, role): to około 84 tysięcy tokenów na skan, czyli na księgę z
dwustu kart — miliony tokenów, a przejścia potrzebne są dwa. Cały łańcuch —
[„Jak to działa”](how-it-works.md) (po ukraińsku).

## Supriaha

### Jak szybko znaleźć nazwisko we wszystkich księgach Supriahi?

Do tego są **Klucze**: asystent pyta Supriahę, w których księgach jest
nazwisko, i w razie potrzeby pokazuje same wiersze wzmianek. Nazwisko podawaj we
wszystkich zapisach. Dostęp do Kluczy — według taryfy albo za wkład do Supriahi
od 50 000 stron. Tryb pracy — w [rozdziale „Klucze”](share.md#kliuchi).

Wyszukiwanie we własnym odczytanym od Kluczy nie zależy: `nysh text find` szuka
we wszystkim, co jest na Twoim komputerze, także w przyjętym z Supriahi.

## Pieniądze i prywatność

### Ile to kosztuje?

Nyshporka, Supriaha i modele odczytu są bezpłatne, kod jest wolny (AGPL-3.0).
Płacisz tylko za asystenta (jego subskrypcję) i, jeśli zechcesz, za wynajem
komputera do odczytu — koszt widać **przed** wynajmem. Wesprzeć projekt
dobrowolnie można przez ikonę serca u góry okna aplikacji: serwer, magazyn i
rozwój opłacają wpłaty tych, którzy wspierają. Przypomnień i wyskakujących okien
nie ma.

### Czy można brać pieniądze za badania wykonane z Nyshporką?

Tak, jeśli badasz sam. Wagi modeli wydane od wersji 0.37 mają licencję
CC BY-NC-SA 4.0 z dodatkowym zezwoleniem: osoba fizyczna może używać ich do
płatnych badań genealogicznych, które wykonuje sama, w tym na zlecenie klientów.
Zezwolenie nie obejmuje organizacji (osób prawnych) i nie daje prawa do
wbudowywania wag w cudzy produkt, serwis czy API, udostępniania osobom trzecim
rozpoznawania nimi jako usługi ani rozpowszechniania ich w składzie produktu
komercyjnego. Do tego potrzebna jest pisemna zgoda autora albo licencja
komercyjna (kontakt — w licencji poniżej). Wagi wydane przed 0.37 pozostają na
CC BY-SA 4.0 i na jej warunkach nadają się także do użytku komercyjnego. Dokładne
warunki — w [`LICENSE-MODELS.md`](https://github.com/SERGIUSH-UA/nyshporka/blob/main/LICENSE-MODELS.md).

### Czy moje skany są gdzieś wysyłane?

Nie. Nie ma telemetrii, konto do pracy nie jest potrzebne. Skany, odczytany
tekst i notatki leżą w folderze na Twoim dysku. Z siecią Nyshporka łączy się
tylko wtedy, gdy o to poprosisz: wyszukiwanie w katalogach, pobieranie
jednostki, instalacja modeli, aktualizacja. Pełna lista —
[polityka prywatności](https://github.com/SERGIUSH-UA/nyshporka/blob/main/PRIVACY.md).
Liczone są tylko pobrania wag modeli: który model i wersja, pierwsza instalacja
czy aktualizacja, system; adres IP nie jest zapisywany.

Podzielić się odczytanym tekstem w serwisie [Supriaha](share.md) można tylko po
zalogowaniu (`nysh share login`) i tylko za Twoją zgodą: przekazywany jest
tekst odczytany przez maszynę i opis jednostki. Skany jednostki i notatki do
pakietu nie trafiają nigdy. Co dokładnie pojedzie, widać przed wysłaniem:
`nysh share push --dry-run` niczego nie przekazuje. Pytanie puli przed każdym
odczytem i automatyczne przekazywanie odczytanego tekstu — oba tryby są
domyślnie wyłączone, włączasz je Ty (`nysh share setup`).

### Czy można przenieść badania na inny komputer?

Tak. Na starym komputerze zamknij okno Nyshporki i uruchom
`nysh workspace export <folder na dysku>`: kopia jest sprawdzana plik po pliku,
a ponowne uruchomienie do tego samego folderu dokopiowuje tylko zmiany.
`--with-roots` dołącza foldery ze skanami spoza przestrzeni roboczej,
`--with-data` — słowniki i wagi modeli dla komputera bez internetu. Na nowym
komputerze zainstaluj Nyshporkę i uruchom `nysh workspace import <folder kopii>`:
przestrzeń zostanie odtworzona, foldery ze skanami trafią na nowe miejsca, a
polecenie wymieni, co jeszcze trzeba zrobić (silniki odczytu, logowanie do
Supriahi). Opis każdej jednostki leży w samym folderze jednostki, więc pojedynczą
jednostkę nadal można przekazać koledze zwykłą kopią folderu.

## Aktualizacja i usuwanie { #onovlennia }

### Jak zaktualizować?

Poproś asystenta albo wykonaj `nysh update --check` — polecenie powie, czy jest
nowsza wersja i jakim wierszem zaktualizować akurat na Twoim komputerze. Na
Windows najprościej pobrać nowy instalator i uruchomić go na istniejącej
instalacji: badania, modele i informatory zostają na miejscu. Inaczej — `nysh
update` (najpierw zamknij aplikację) albo przycisk „Zaktualizuj teraz” na ekranie
„Aktualizacja” (menu „Serwis”): konsola zamknie się na minutę lub dwie i otworzy
ponownie, a jeśli aktualizacja się nie uda, zostanie poprzednia wersja i
dziennik. `nysh update` aktualizuje też katalog informatorów (cerkwie, parafie
rzymskokatolickie, księgi grodzkie, inwentarze zespołów) — nawet gdy nowej
wersji programu nie ma; tylko informatory — `nysh catalog update`.

### Co robić po aktualizacji?

Uruchomić `nysh migrate` albo poprosić o to asystenta. Nyshporka sama
przypomni: po aktualizacji polecenia drukują wiersz „Nyshporkę zaktualizowano …
— nysh migrate”. Migracja aktualizuje wiedzę asystenta (przestarzałe porady i
skille) i mówi, co zrobić właśnie w Twojej przestrzeni. Zwykle to `nysh models
get` (nowe modele), `nysh skills install` (nowe skille) i `nysh text index`
(przebudować magazyn wyszukiwania, gdy zmienił się jego format). `nysh migrate
--scan` szuka przestarzałych tez w pamięci i notatkach asystenta.

### Jak śledzić aktualizacje?

Domyślnie Nyshporka o nowych wersjach nie przypomina i sama do sieci nie
chodzi: tak obiecuje polityka prywatności. Dowiedzieć się, co wyszło, można tak:

* strona [„Co nowego”](whats-new.md): co z każdą wersją stało się możliwe,
  prostym językiem; pełny techniczny
  [dziennik zmian](https://github.com/SERGIUSH-UA/nyshporka/blob/main/CHANGELOG.md);
* ekran „Aktualizacja” w aplikacji: co jest zainstalowane, co wyszło, uwagi do
  wersji, nowe modele odczytu z przyciskiem „Pobierz”, przycisk „Sprawdź
  teraz”;
* dzwonek u góry okna: świeci, gdy wyszła nowa wersja albo są modele, których
  jeszcze nie masz. Włącz w tym celu sprawdzanie w „Ustawienia → Sieć”: wtedy
  raz na dobę, dopóki konsola jest otwarta, pytane są pypi.org (numer wersji) i
  strona Nyshporki (uwagi). Bez tego — tylko przyciskiem.

### Jak odinstalować Nyshporkę?

`nysh uninstall` pokazuje, co zostanie usunięte, `nysh uninstall --yes --all`
usuwa wszystko razem z modelami. Na Windows można też jak zwykły program —
„Programy i funkcje”. **Folder roboczy z Twoimi badaniami nigdy nie jest
usuwany.**

## Gdy wyszukiwanie nic nie znalazło { #nichogo-ne-znaishlos }

Pusty wynik to najdroższa odpowiedź w genealogii, bo „nie ma” zamyka kierunek
na długo. Zanim w to uwierzysz, zadaj sobie (albo asystentowi) cztery pytania:

1. **Czy tekst jest czytelny?** Obejrzyj jednostkę w przeglądarce skanów. Jeśli
   to jednolity szum — wtedy pusty wynik mówi o jakości odczytu, a nie o
   obecności nazwiska.
2. **Ile kart naprawdę przeszukano?** „Nie znalazło się w 180 kartach z 300” i
   „nie znalazło się” to różne odpowiedzi.
3. **Czy wyszukiwanie znajduje to, co tu na pewno jest?** Poszukaj nazwiska,
   które na skanie widać już na własne oczy. Nie znalazło się — problem
   jest w wyszukiwaniu.
4. **Czy szukano we właściwych źródłach?** Poproś asystenta o plan: które
   źródła przeszukano, ile każde przejrzało i co jest następne.

Asystent zna jeszcze dwie drogi obejścia: szukać rodu po **imionach i
patronimikach**, które model przekręca mniej niż długie nazwisko, oraz
**samosprawdzenie** — czy wyszukiwanie widzi te karty, na których nazwisko
zostało już wypisane przez Ciebie.

## Czego jeszcze nie ma { #chogo-shche-nemaie }

Uczciwie, bez przemilczeń:

* **Skany przynosisz samodzielnie** — narzędzia do pobierania z FamilySearch
  nie ma i nie będzie.
* **Opracowanie aktów w pola wykonuje asystent na Twój koszt.** Nyshporka
  przygotowuje kartę i sprawdza kompletność, ale sama aktów nie opracowuje:
  wbudowana płatna usługa wydawałaby Twoje pieniądze bez Twojej zgody.
* **Typ strony** (metryka, okładka, indeks) określa człowiek albo asystent —
  sama Nyshporka tego nie rozpoznaje.
* **Wyblakłej karty może nie uratować nic** — ani powiększenie, ani ponowny
  odczyt. Taką część jednostki skanuje się ponownie albo przyjmuje jako
  niekompletną.
* **Modele odczytu są dobre na materiale, na którym się uczyły**; na innym zły
  tekst wygląda równie pewnie jak dobry.
* **Inwentarze są nie dla wszystkich zespołów** — tylko tam, gdzie inwentarz
  zamieszczono na stronach, które Nyshporka potrafi czytać, albo został już
  zebrany w Supriasze (`nysh registry remote` pokazuje, które zespoły są).
* **Indeks mikrofilmów obejmuje tylko Mołdawię.**

Techniczne szczegóły ograniczeń — w [przewodniku po możliwościach](agents/features.md#mezhi-chogo-shche-nemaie).

## Jeśli coś jest nie tak

| co widzisz | co robić |
|---|---|
| „polecenia `nysh` nie znaleziono” | Zamknij i ponownie otwórz asystenta (Claude — całkowicie, przez ikonę przy zegarze) lub okno terminala |
| „System Windows ochronił ten komputer” | „Więcej informacji” → „Uruchom mimo to”. Sprawdzić plik można według `.sha256` w [wydaniu](https://github.com/SERGIUSH-UA/nyshporka/releases/latest) |
| instalator zakończył się „kod 1” | Zobacz ostatnie wiersze wyniku: najczęściej przerwane pobieranie, brak miejsca albo antywirus. Więcej — [instalacja](install.md#yakshcho-shchos-ne-tak) |
| okno aplikacji jest puste | Puste okno zawsze pisze, czego brakuje. Najczęściej jednostki jeszcze nie założono albo katalogu nie zebrano — zapytaj asystenta |
| asystent radzi polecenie, którego już nie ma, albo pisze o przestarzałym | Po aktualizacji nie przeprowadzono migracji: `nysh migrate` ([co to](#onovlennia)) |
| brakuje połowy okien | Części aplikacji można wyłączać: ⚙ → «Частини застосунку» (Części aplikacji). Zestaw `catalog` nie ma odczytu rękopisu |
