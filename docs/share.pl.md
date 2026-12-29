# Udostępnij odczytany tekst (Supriaha)

Tę samą księgę archiwalną dziś każdy rozpoznaje osobno. Przebieg odczytu
kosztuje niewiele, ale kosztuje **za każdym razem**: jednostka z trzema
tysiącami kart to godziny pracy maszyny, a płaci za nie każdy, kto do niej
dotarł. Tekst przy tym jest taki sam i u kogoś leży już gotowy.

Supriaha (`nyshporka.online`) to wspólny bank odczytanych jednostek. Przesyłany
jest sam tekst, nie obrazy: jednostka z 3772 kartami waży w pakiecie
**3–4 megabajty**.

!!! note "Obrazy nigdy nie wchodzą do pakietu"
    Pakiet niesie tekst z maszyny i paszport tego, jak go uzyskano. Same skany
    zostają u tego, kto je pobrał, a pakiet tylko wskazuje źródło —
    żeby odbiorca mógł wziąć je tam samo i na tych samych warunkach.

## Najkrótsza droga

```sh
nysh share login                                  # один раз: браузер, одна кнопка
nysh share setup --as "ваше імʼя"                 # один раз: профіль
nysh share pack "ДАХмО 315-1-1234"                # спакувати справу
nysh share publish data/share/outbox/DAHMO_315-1-1234.nyshtext
```

Po drugiej stronie:

```sh
nysh share pull "ДАХмО 315-1-1234" --take         # знайти в пулі й прийняти
nysh share pull --repo RGIA --fond 592 --opys 25 --take   # уся серія одним викликом
```

Przyjęte przebiegi trafiają tam, gdzie Twój własny odczytany tekst, i od razu
idą do magazynu tekstów, więc `nysh text find`, `grep` i `ctx` widzą je bez
osobnego `text index`. Szukać można w serii tak samo jak w jednostce:
`nysh text find <прізвище> --case "RGIA 592-25"`; kilka jednostek — powtórz
`--case`.

!!! tip "Jeśli udostępniasz przez agenta"
    Skill `share-case` prowadzi agenta tą samą drogą i pilnuje miejsc, które
    psują się po cichu: sygnaturę sprawdza w dry-run przed przesłaniem, lat z
    katalogu FamilySearch nie bierze, a kartę ustawioną przez `share card`
    doprowadza do puli ponownym przesłaniem. Instaluje się razem z pozostałymi
    skillami: `nysh skills install`.

## Logowanie

`nysh share login` otwiera stronę nyshporka.online: zalogować się e-mailem,
przez Google albo anonimowo. Klucz sam trafia do Nyshporki i do systemowego
magazynu kluczy — niczego nie trzeba kopiować. Usunąć klucz z komputera:
`nysh share logout`. Na serwerze bez przeglądarki klucz umieszcza się w
zmiennej `NYSHPORKA_SUPRIAHA_TOKEN`, a wydaje się go w kabinecie.

Szukać, pobierać i przekazywać pakiety pula pozwala tylko z kluczem. Jeśli go
jeszcze nie ma, `pull`, `sync` i `publish` same zaproponują podłączenie.

## Profil

`nysh share setup` bez flag pyta po kolei; z dowolną flagą — tylko zapisuje
podane i o nic nie pyta (dla skryptów i instalatora).

| pole | flaga | domyślnie |
|---|---|---|
| pseudonim w katalogu | `--as` | bez imienia |
| kontakt (publiczny) | `--contact`, usunąć — `--contact -` | brak |
| licencja tekstu | bez wyboru | `CC-BY-NC-SA-4.0`; konto bez potwierdzonego adresu e-mail — `CC0-1.0` |
| kiedy przekazywać | `--consent nikoly \| pytaty \| zavzhdy` | `pytaty` — prowadzić listę i przypominać |
| pytać pulę przed odczytem | `--lookup / --no-lookup` | **nie** |
| geometria wierszy | `--geometry / --no-geometry` | tak |
| najsłabsze dopasowanie cudzego pakietu, jakie przyjmować | `--accept-min exact \| by-name \| by-position \| text-only` | nie ustawiono |

!!! warning "Kontakt to dane publiczne"
    Trafia do każdego Twojego pakietu i widzi go każdy, kto pakiet przyjmie.
    Nigdy nie wstawia się sam (ani z `git config`, ani z nazwy użytkownika
    systemu) — tylko z wypełnionego przez Ciebie profilu albo z `--contact`. Dla
    jednego pakietu bez kontaktu — `--contact -`.

**Pytać pulę przed odczytem** (`--lookup`) oznacza: przed każdym `nysh read`
Nyshporka wysyła na serwer sygnaturę jednostki i liczbę skanów i, jeśli tekst
już jest, drukuje jeden wiersz. Serwer widzi przy tym, którą jednostkę
zamierzasz czytać — dlatego domyślnie jest to wyłączone.

## Karta jednostki: tytuł, lata, miejscowości, rodzaj

Pakowacz składa kartę sam — z paszportu folderu, rejestru inwentarza zespołu i
biblioteki jednostek. Robocze oznaczenia paszportu (data sprawdzenia w
nawiasach, „FS-тег: …”, „⚠ …”, oznaczenia priorytetu) do karty nie trafiają.
Gdy to za mało — jednostka bez tytułu, robocza nazwa zamiast prawdziwej — kartę
ustawia ten, kto przesyła:

```sh
nysh share card "ДАХмО 315-1-1234" --title "Сповідні розписи парафії …" \
  --years 1795-1797 --place "Слобідка" --place "Вербівка" --genre confession
```

To samo bezpośrednio przy pakowaniu: `nysh share pack … --title … --years …`.
Ustawione **jest zapamiętywane** (`data/share/cards.json`) i działa przy każdym
kolejnym pakowaniu tej jednostki — `pack`, `suggest --all`, automatyczne
przekazywanie. Obejrzeć — `nysh share card <шифра>`, skasować pole —
`--title ""`, całą kartę — `--clear`.

Rodzaje: `birth`, `marriage`, `death`, `confession`, `revision`, `clergy_list`,
`gazette`, `finding_aid`, `other` (można też opisem: «сповідні»).

Dwa dalsze pola karty pomagają znaleźć księgę w puli:

- `--selo "Село, Район р-н"` — wieś jednostki na mapie Supriahi, gdy nazwy nie
  udało się dopasować samej. Powiat w zapisie odróżnia wsie o tej samej nazwie.
  Księga kilku wsi: `--selo` kilka razy, do 200; pierwsze to miejsce główne,
  pozostałe trafiają na mapę obok; `--selo ""` czyści całą listę. Księga
  zbiorcza może mieć do 200 miejsc (`--place`).
- `--konfesiia <код>` (`--denomination`) — wyznanie księgi: `pravoslavna`,
  `rymo_katolytska`, `hreko_katolytska`, `yudeiska`, `tsyvilna` albo opis
  („rzymskokatolickie”); `-` — nieznane, `""` — skasować. Bez tego wyznanie
  określa katalog według nazwy i opisu jednostki.

**Tytuł-zaślepka.** Jednostka, której tytuł to zaślepka rejestru („Церковні
записи (за каталогом FamilySearch)”) albo samo miejsce („Подільська губ.”), nie
jest pakowana. Ustaw prawdziwy tytuł: `nysh share card <шифра> --title …`. Jeśli
przekazanie jednostki z takim tytułem jest świadomą decyzją — `--stub-title-ok
"чому"` w `pack` lub `push`; powód jedzie z pakietem. Na liście `suggest` takie
jednostki mają status „bez tytułu”, a `push --ready` ich nie bierze.

**Gdzie są skany.** Gdy jednostkę odczytano z prywatnego zestawu skanów —
kolekcji badacza, kupionej lub zamówionej — w FamilySearch i Commons odbiorca
jej nie znajdzie. Karta wskazuje, kto ma skany:

```sh
nysh share card "ДАХмО 230-1-1234" --scans "Колекція дослідника=https://…"
```

Odnośnik idzie pierwszy wśród odnośników pakietu, z oznaczeniem `role: scans`,
i w puli stoi obok tekstu: po obrazy człowiek pójdzie właśnie tam. Jak reszta
karty jest zapamiętywany; skasować — `--scans ""`.

## Co odczytano, ale jeszcze nie przekazano

```sh
nysh share suggest                   # перелік зі статусами
nysh share push --ready              # спакувати й віддати все готове
nysh share suggest --skip "ДАХмО 315-1-1234" --why "платна зйомка"
```

Statusy: **gotowa**, **w puli bez ramek**, **niepełna** (odczytano mniej niż
80 % skanów — przekazuje się tylko z `--partial`), **bez skanów**. Co już jest
w puli, rozstrzyga przekrój puli (`nysh share sync`); jednostki, których
przekrój nie obejmuje, — dziennik pakowań. Odmowa jest zapamiętywana dla każdej
jednostki osobno: o jednostkę, której nie chcesz przekazywać, już się nie
pyta.

## Przekazanie wielu jednostek naraz

`nysh share push` pakuje i przesyła każdą jednostkę, kilka jednocześnie, i
drukuje wiersz na jednostkę. Pakowanych jest naraz `--jobs` jednostek (domyślnie
4, nie więcej niż 8), a do puli jednocześnie idą nie więcej niż trzy: tyle
nieukończonych przesłań pula trzyma na osobę.

```sh
nysh share push --ready                          # усе, що suggest --ready показує готовим
nysh share push "ДАХмО 315-1-1234" "ДАХмО 315-1-1235"
nysh share push --from perelik.txt --jobs 6      # перелік із файлу
nysh share push --ready --notes                  # і нотатник кожної справи (note push)
nysh share push --ready --wait                   # на стелі пулу дочекатись і віддати решту
nysh share push --ready --dry-run                # лише картки партії: без запису й заливки
```

`--dry-run` pokazuje kartę każdej jednostki (sygnatura, tytuł, lata, skany,
głosy, wynik bramek, podpowiedzi inwentarza) jednym procesem: dwadzieścia
jednostek w minutę lub dwie zamiast osobnego `pack --dry-run` dla każdej. Tak
sprawdza się partię przed przekazaniem.

Inne flagi paczki: `--private-ok` przekazuje także jednostkę z oznaczeniem
`private` w paszporcie (bez niego taka jednostka z komputera nie wychodzi; działa tylko na wymienione jednostki — wybór `--ready` prywatnych nie bierze),
`--stub-title-ok "чому"` — jednostkę z tytułem-zaślepką, `--replace-own --why
"чому"` — odczytane ponownie zastępuje Twój obowiązujący wkład w tej samej
jednostce, a nie staje obok.

W pliku listy w wierszu stoi sygnatura jednostki albo obiekt JSON z tymi samymi
polami, które przyjmuje `pack`: tak jednostkę niepełną przekazuje się z podaniem
przyczyny, a zbędny głos zostawia w domu.

```
ДАХмО 315-1-1234
{"case": "ДАХмО 315-1-1235", "partial": "прочитано 290 із 408 кадрів"}
{"case": "ДАХмО 315-1-1236", "skip_run": ["315-1-1236-diak_v7"]}
```

Jednostka, która się nie spakowała lub nie przesłała, reszty nie zatrzymuje:
przyczynę widać w jej wierszu i w podsumowaniu. Odpowiedź puli „dokończ
poprzednie przesłania” paczka przeczekuje sama. Limit, który nie mija w kilka
minut (godzina, doba), paczkę zatrzymuje, a podsumowanie mówi, kiedy można
kontynuować. Z `--wait` paczka sama czeka do tego czasu (pula podaje go w każdej
takiej odmowie, do doby) i przekazuje resztę: tak setki jednostek przesyła się
w nocy bez nadzoru. To samo polecenie można powtórzyć: to, co już przekazane,
pula rozpoznaje po hashu zawartości i nie założy drugi raz.

Kiedy paczka czeka, co dziesięć minut pisze, do której godziny, ile jednostek
przekazano i ile zostało. Te wiersze idą do stderr, w odpowiedzi `--json` ich nie
ma. Początek każdej przerwy z tymi samymi liczbami i każdy krok każdego przesłania
(zapytanie, kod odpowiedzi, czas, o który prosiła pula) są w
`data/derived/share/upload-steps.jsonl`: widać tam, które dokładnie zapytanie
odrzucono. Plik służy tylko do szukania przyczyny awarii, najstarsze wiersze z
niego znikają.

Dla dziesiątek jednostek jest to wielokrotnie szybsze niż `pack` i `publish` po
jednej. Tam każdy krok uruchamia Nyshporkę od nowa, a jednostki idą ściśle jedna
po drugiej.

## Mikrofilm, na którym jest kilka jednostek

Na jednym mikrofilmie FamilySearch leży kilka jednostek, a jedna jednostka bywa
na dwóch mikrofilmach. Mikrofilm odczytany w całości przed przekazaniem
rozkłada się na jednostki według granic skanów; skany przy tym nie są
kopiowane ani przesuwane:

```sh
nysh share rozklasty <тека> --dry-run     # які справи вийдуть із забраної плівки
nysh cases split <тека> --part "<справа>=<перший файл>..<останній файл>"
nysh cases split <тека> --undo            # зняти розкладку
```

Mikrofilm pobrany przez `share zabraty` rozkłada się sam, jeśli serwer podał
granice jednostek. Odczyt samego mikrofilmu jako jednostki do puli nie idzie:
przekazuje się jednostki.

Gdy mikrofilm odczytano nowszym modelem, a jednostka jest już odczytana starszym:

```sh
nysh cases split <плівка> --add-part "<справа>=<перший>..<останній>"   # нове читання — частиною справи
nysh cases split <плівка> --undo-part <ключ справи>                    # зняти лише додану частину
nysh cases refresh                                                       # план: які частини додати
nysh cases refresh --apply                                               # додати
```

Nic nie jest kasowane: starszy odczyt się chowa, a nie usuwa. Jednostkę zbyt
dużą na jeden pakiet pakuje się segmentami; więcej — w
[osobnej instrukcji dla agenta](agents/share-special.md).

## Wydanie drukowane

Rok gazety, informatora czy książki z gotową warstwą tekstową przekazuje się
jako księgę puli: `nysh share pack-print <тека зі сторінками NNNN.txt> --vydannia PEV --year 1880
--title "…" --ocr-by "<звідки текстовий шар>"`, dalej to samo `share publish`.
Wziąć wydanie z puli: `nysh share pull --vydannia PEV --take` (wszystkie lata)
albo z `--years 1862-1905`.

## Wycofać swój wkład

```sh
nysh share withdraw <номер внеску> --why "чому"
```

Dla wkładu, który w puli nie jest potrzebny: nie ta jednostka, błędna
sygnatura, przekazywać nie było wolno. Dopóki nikt z wkładu nie skorzystał,
jest zdejmowany od razu. Jeśli jest już sprawdzony albo do jednostki są notatki
innych, idzie wniosek do moderacji, a decyzja przychodzi powiadomieniem. Błędną
sygnaturę po tym poprawia zwykłe `share publish` pod właściwą.

## Co jest w pakiecie

```
manifest.json    шифра, картка, джерело сканів, знаменник, ваші поля
frames.jsonl     перелік кадрів справи
runs/<прогін>/   NNNN.txt — сторінка, рядок у рядок; плюс паспорт прогону
README.md        пояснення для того, хто відкриє пакет без Нишпорки
```

Geometria wierszy (`*.lines.json`) idzie **osobnym** plikiem
`….geom.nyshtext`: waży ×10 więcej niż tekst i jest potrzebna tylko temu, kto
ma te same skany.

### Które przebiegi jadą

Głosy pakietu to odczyty jednostki, a nie wszystko, co leży obok. Zostają w
domu, a `pack` wymienia każdy z przyczyną:

- przebiegi pomiarowe (oznaczenie `control_run` w paszporcie przebiegu);
- próby: przebieg, którego wszystkie strony są w pełniejszym przebiegu **tego
  samego modelu** (części jednostki odczytane jednym modelem jadą obie);
- przebiegi innej jednostki o podobnej nazwie;
- cudze przyjęte przebiegi — przekazuje je autor, nie Ty;
- wskazane przez Ciebie: `--skip-run <прогін>`.

### Mianownik — najważniejsze pole

Manifest mówi, **ile skanów ma jednostka i ile z nich odczytano**, jakim
modelem i czy sprawdzano orientację. Bez tego cudzy odczyt hurtowo daje
fałszywe „nic nie znaleziono”: ktoś przegrepuje trzy strony, wzięte za trzy tysiące, nie
znajdzie nazwiska — i uczciwie zamknie kierunek, robiąc wszystko poprawnie.

Dlatego pakiet z niepełnym odczytem albo bez nazwy modelu po prostu się nie
złoży. Odczytano fragment celowo — powiedz dlaczego:

```sh
nysh share pack "ДАХмО 315-1-1234" --partial "лише аркуші з нашим селом"
nysh share pack "ДАХмО 315-1-1234" --frames 408        # число кадрів справи, якщо пакувальник його не знайшов
```

## Twoje pola

```sh
nysh share pack "ДАХмО 315-1-1234" \
  --as "sergiy" --contact "t.me/…" \
  --note "читав Дяком, останні аркуші підмокли" \
  --link "звідки скани=https://…" \
  --extra "plivka=105208823"
```

- `--note` — dowolny tekst, dociera do czytelnika i trafia do README pakietu.
- `--link` — „podpis=adres” albo sam odnośnik; najprzydatniejszy jest ten, który
  prowadzi do skanów. Adres z `=` w środku (odnośnik FamilySearch) jest
  rozpoznawany w całości.
- `--extra` — pary „klucz=wartość”, które format przeniesie nietknięte. Para
  bez `=`, z pustym kluczem albo podana dwa razy — odmowa, a nie ciche
  pominięcie.

## Co nie trafia do pakietu

Pakowacz bierze **tylko** strony tekstu i paszport przebiegu — a z paszportu
tylko pola potrzebne odbiorcy: model, silnik, pismo, ile stron zrobiono. Nie
jadą ścieżki Twojego dysku, robocze notatki (`*_note`, objaśnienia pomiarów,
historia scalania), wycinki ratunkowe, dzienniki, kwarantanna, magazyn stron,
werdykty, kanon.

Zobaczyć, co dokładnie pojedzie, można przed złożeniem:

```sh
nysh share pack "ДАХмО 315-1-1234" --dry-run
```

## Notatnik jednostki

Oprócz tekstu o jednostce często wiadomo coś jeszcze, co przyda się każdemu,
kto ją otworzy: co naprawdę jest w księdze, gdzie inwentarz archiwum pomylił
się w tytule lub latach, gdzie leży kopia. Tu też należy wiersz, który maszyna
odczytała krzywo, a Ty sprawdzasz ze skanem. Wszystko to jest notatnikiem
jednostki. Leży obok przejrzanych kart i idzie do Supriahy **osobno od
tekstu**: dopisać go można także do księgi, którą przekazał ktoś inny.

```sh
nysh note add "ДАХмО 315-1-1234" --kind about --text "Метрична книга Покровської церкви, 1834–1836" --share
nysh note add "ДАХмО 315-1-1234" --kind catalog-error --field years --archive-says 1834 --actually "1834–1836" --share
nysh note add "ДАХмО 315-1-1234" --kind copy --other "ДАВіО 904-24-55" --text "копія в консисторії" --share
nysh note read "ДАХмО 315-1-1234" 0031 --line 153 --text "урожденная Прухницкая" --share

nysh note push "ДАХмО 315-1-1234" --dry-run   # що поїде
nysh note push "ДАХмО 315-1-1234"             # віддати
nysh note pull "ДАХмО 315-1-1234"             # що дописали інші
```

Do Supriahy jedzie tylko to, co oznaczono `--share`, oraz lista przejrzanych
kart bez Twoich komentarzy. Sprawy rodzinne — „tu zapisany jest mój dziadek” —
zapisuj jako `--kind note`: taki wpis nie jedzie nigdy, a wpisu ze słowami
rodzinnymi pula nie przyjmie, nawet oznaczonego. Na stronie księgi notatnik
widać osobno od tekstu i nie wchodzi on do liczby odczytanych stron: sprawdzone
wzrokiem to wybrane wiersze, a nie odczytana jednostka.

Sprawdzony wiersz jedzie do Supriahy razem z wycinkiem tego wiersza ze skanu,
szarym JPEG, jeśli skan jednostki jest na Twoim komputerze (bez niego wiersz
jedzie tylko jako tekst). **Udostępniając sprawdzone wiersze, zgadzasz się, że
właściciel Nyshporki może je wykorzystać do trenowania modeli rozpoznawania.**
Innym użytkownikom wycinki nie są przekazywane i nie pokazuje się ich na stronie
księgi; tekst sprawdzenia widzą wszyscy. Wycofany wpis (`nysh note retract` i
`note push`) zabiera z puli także wycinek.

## Przyjęcie cudzego pakietu

!!! tip "Jeśli pobierasz przez agenta"
    Skill `pull-case` prowadzi agenta od `pull` do wyszukiwania w przyjętym
    tekście i odczytuje na głos etykietę dopasowania: co z cudzego tekstu
    nałoży się na Twoje skany, a co — tylko do wyszukiwania.

```sh
nysh share inspect <файл або адреса>     # подивитись, нічого не розкладаючи
nysh share import <файл або адреса>      # прийняти
nysh share geometry <….geom.nyshtext>    # докласти рамки рядків
```

Nie brać pakietów ze słabym dopasowaniem do Twoich skanów (etykiety — w
rozdziale niżej) można na jedno przyjęcie: `--require
exact|by-name|by-position|text-only`, a na stałe — polem profilu `--accept-min`.
Pakiet słabszy niż wymóg jest odkładany, `--force` tego sprawdzenia nie zdejmuje;
seria takich pakietów nie uważa za awarię, a w podsumowaniu mówi, ile wzięto
bez `exact`.

Przyjęte można zdjąć: `nysh share drop <справа|шифра|прогін>` bez `--confirm`
tylko pokazuje, co zostanie usunięte. Zdejmowane są tylko przebiegi z
oznaczeniem „z puli” (własnych polecenie nie rusza nigdy): tekst w magazynie,
indeks, wycinki, ręczne powiązania, foldery przebiegów. Pakiet-dowód w
`data/share/inbox` zostaje, bo mogą na nim opierać się cytaty; usunąć go —
`--drop-inbox`.

Jednostka Ci pomogła? Podziękuj jej autorowi żelaznym sercem:

```sh
nysh share thanks "ДАХмО 315-1-1234"
nysh share thanks "ДАХмО 315-1-1234" --za predok --confirm
nysh share thanks
```

Pierwsze polecenie pokazuje, komu i za co można podziękować, drugie daje serce, trzecie wypisuje serca
dane i otrzymane. Żelazne serce daje się tylko za jednostkę pobraną z Supriahy własnym kluczem, raz za
jednostkę, do 10 na dobę. Kilka słów do autora (`--note`) — jeśli chcesz; zobaczy je po sprawdzeniu.
Twojego imienia autor nie widzi.

Pakiet przychodzi od osoby, której nie znasz, i odbiornik nie wierzy mu na
słowo:

- **bramki mierzą zawartość, a nie deklarację**: strony, wiersze i hash tekstu
  liczy się z samego pakietu, a pakiet, który deklaruje więcej, niż w nim jest,
  nie przechodzi;
- **wada pakietu — odmowa przed zapisem**: ścieżka poza
  `runs/<прогін>/<файл>`, nazwa niedopuszczalna w Windows, dowiązanie, zbyt
  duży plik — i na dysk nie trafia nic;
- rozkładane są tylko przebiegi wymienione w manifeście i tylko tekst z
  paszportem; paszport czyści się tą samą białą listą;
- **Twój odczyt nigdy nie jest nadpisywany** — nawet z `--force`. Przebieg o
  tej samej nazwie (bez względu na wielkość liter) — odmowa. `--force`
  zastępuje tylko pakiet przyjęty wcześniej;
- pakiet spod adresu z katalogu jest sprawdzany z jego sha256
  (`share pull --take` robi to sam; dla `import` i `geometry` spod adresu — `--sha256`):
  plik podmieniony w magazynie już po tym, jak pula go przyjęła, nie jest
  przyjmowany.

## Na ile cudzy tekst nałoży się na Twoje skany

Klucz jednostki się do tego nie nadaje: składa się go z nazwy folderu i Twojego
informatora archiwów, więc u dwóch osób ta sama księga dostaje różne klucze.
Dlatego pakiet niesie listę skanów i odcisk zestawu skanów, a Nyshporka
**mierzy** zgodność i mówi na głos:

| etykieta | co oznacza | co działa |
|---|---|---|
| `exact` | zgodziły się wszystkie skany (hash lub identyfikator FamilySearch) albo odcisk zestawu skanów na co najmniej trzech skanach | wszystko, łącznie z wycinkami i cudzą geometrią |
| `by-name` | zgodziły się nazwy i liczba | wszystko oprócz cudzej geometrii |
| `by-position` | zgodziła się tylko liczba lub część skanów | strona tak, wycinek pod znakiem zapytania |
| `text-only` | skanów nie ma albo są inne | wyszukiwanie, strona, sygnatura |

Cudza geometria nakłada się tylko na tekst **tego samego wkładu** i tylko przy
`exact`; w innym razie — odmowa z wyjaśnieniem (`--force`, jeśli masz pewność).

`text-only` to nie porażka, lecz najczęstszy scenariusz pożytku: znajdujesz
nazwisko w cudzym tekście, widzisz jednostkę i numer karty — i idziesz obejrzeć
sam skan w źródle.

!!! danger "Zgodność nazwy pliku nie oznacza tego samego skanu"
    Płaski staging przenumerowuje strony, więc dwa zestawy skanów jednej księgi
    łatwo dają jednakowe nazwy przy różnej zawartości. Właśnie dlatego etykieta
    nigdy nie jest podwyższana na podstawie domysłu.

## „Nic nie znaleziono” we własnym i w cudzym tekście znaczy co innego

Przyjęte przebiegi są oznaczone, a wyszukiwanie to nazywa:

```
знаменник: кадрів 3772 · прочитано 3770 · у сторі прогонів 2 із 2 …
з них чужий декод: прогонів 2 із 2 · сторінок 3770 · від oksana
```

Cudzy tekst czytał inny model, za jego kompletność nikt tu nie odpowiada, a
odczytać go ponownie można tylko, prosząc tego, kto go dał. Jeśli nic w nim nie
znaleziono, waży to mniej niż pusty wynik we własnym odczytanym — i musi to być
widać.

## Pula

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

Katalog — API `https://api.nyshporka.online/v1`. Własne lustro lub serwer
testowy ustawia się zmienną `NYSHPORKA_TOLOKA` albo flagą `--base`; klucz
Supriahy na taki adres **nie jedzie** — ani z magazynu kluczy, ani z
`NYSHPORKA_SUPRIAHA_TOKEN`. Własny serwer trzeba wskazać wprost:
`NYSHPORKA_SUPRIAHA_TRUST=https://хост[:порт]` — tylko HTTPS i tylko dokładna
zgodność adresu; wtedy jedzie na niego klucz Supriahy.
Pętla zwrotna tego komputera (`127.0.0.1`, `localhost`) i tak jest zaufana.

W pliku `--z-fayla` w wierszu stoi sygnatura jednostki („ЦДІАК 127-1012-8”)
albo seria („ЦДІАК 57-2”, „ЦДІАК 57”); `#` zaczyna komentarz. To szybsze niż
osobne wywołanie dla każdej jednostki.

Pula wydaje pakiety według normy. Gdy ją wyczerpano, polecenie drukuje tekst
puli i czas, po którym powtórzyć; seria na pierwszej takiej odmowie się
zatrzymuje, a nie uderza w nią każdą jednostką. Powtórz to samo polecenie
później.

`sync` z `--repo`/`--fond` dopisuje przekrój jednego zespołu do istniejącego; o
zespołach, których przekrój nie obejmuje, kolumna «пул» (pula) mówi «не знаємо»
(nie wiemy), a nie «немає» (brak).

Odmowę puli (bramki, dzienny limit) Nyshporka drukuje słowami serwera, a przy
limicie — także czas, po którym powtórzyć. Gdy ten
sam tekst już jest w puli, `publish` mówi, czy został przyjęty, kiedyś
odrzucony, czy jeszcze nie zakończony — «уже в Супрязі» (już w serwisie
Supriaha) oznacza tylko pierwsze.

## Operacje na serwerze

Niektóre operacje pula wykonuje na serwerze: można je uruchomić, śledzić i
pobrać pliki. Nazwy, opisy i podpowiedzi podaje serwer.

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

Oznaczenia wierszy wyniku stawia człowiek, obejrzawszy skan: `shum` — na skanie
jest inne słowo, silnik się pomylił (takie oznaczenie pomaga wszystkim, którzy
szukają tego samego); `skhovaty` — słowo prawdziwe, ale nie to, którego szukasz
(chowa tylko z Twojej listy); `znyaty` — zdjąć oznaczenie. Które wywołania
przyjmują oznaczenia, rozstrzyga serwer.

Co na Ciebie czeka i jak pobrać wszystko razem:

```sh
nysh share hotove                               # готове до забору й те, що ще йде
nysh share zabraty --usi --do <тека>            # усе готове, кожен виклик у свою підтеку
nysh share zabraty --usi --do <тека> --stezhyty # і далі чекати, доки не закінчиться все
nysh share vyklyk-pochaty 123                   # згода почати виклик, що чекав на перегляд
```

Numery swoich niezamkniętych wywołań klient pamięta na tym komputerze. Na starcie
sesji asystent widzi tylko ich liczbę, bez zapytania do sieci; co jest gotowe,
pyta serwer już poleceniem `share hotove`. Tak samo po pierwszym udanym
`share dovidka` każda nowa sesja przypomina mu o tym poleceniu, a w folderze
istniejącego agenta ląduje krótki skill `supriaha-operatsii`: kiedy wywoływać i
o co pytać. Daje go serwer, aktualizuje każda `dovidka`, a usuwa ostateczna
odmowa serwera.

Bez `--kliuch` polecenie samo tworzy klucz powtarzalności; ponowne uruchomienie z
tym samym kluczem zwraca to samo wywołanie.

`zabraty` pobiera archiwa, sprawdza każdy plik z listą serwera (sha256) i kładzie
do folderu tylko te, które się zgodziły. Dopiero wtedy serwer słyszy „pobrano” i
usuwa archiwum. Plik, który się nie zgodził, nie jest kładziony ani
potwierdzany: ponowne uruchomienie weźmie go znowu, a już położonego nie będzie
pobierać drugi raz. Paszport od serwera leży w `_supriaha_vyklyk.json` folderu;
człowiekowi drukuje się tylko podpowiedź z niego, jeśli jest.

Czego polecenie nie robi:
- **nie nadpisuje cudzego.** Plik, który już leży w folderze z inną zawartością,
  zostaje, a polecenie nazywa go konfliktem;
- **nie bierze niebezpiecznych nazw.** Nazwa z folderami, dyskiem (`C:…`),
  urządzeniem Windows (`NUL`, `CON`) lub nazwą służbową folderu nie jest
  kładziona wcale;
- **nie rozpakowuje skompresowanych archiwów i nie bierze plików powyżej 200 MB.**

Pobrano nie wszystko (rozbieżność lub konflikt) — polecenie kończy się błędem.
Adres archiwum żyje godzinę: przeterminowany polecenie samo zastępuje świeżym. Z
`--stezhyty` przeczekuje krótkie awarie serwera, a archiwum, które trzykrotnie z
rzędu się nie zgodziło, porzuca do następnego uruchomienia.

## Klucze: nazwisko we wszystkich księgach Supriahi {#kliuchi}

Klucze szukają jednego nazwiska w tekście wszystkich ksiąg puli i odpowiadają,
w których księgach się ono pojawia. Wyszukiwanie idzie na serwerze według
znormalizowanych zapisów, bez modelu językowego. Własne odczytane jednostki, jak
dotąd, szuka `nysh text find`.

Klucze są dostępne według taryfy albo za wkład do Supriahi od 50 000 stron. Co
otwarto właśnie Tobie, pokazuje `nysh share vyklyky`.

Zapisów serwer sam nie dodaje: czego nie wymieniono, tego nie szukano. Dlatego w
zapytaniu wymienia się przypadki, formę żeńską, dawną ortografię, łacińską i
polską transkrypcję, zwykłe błędy pisarza. Do 20 zapisów, jedno nazwisko na
wywołanie.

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

Co warto wiedzieć o wyniku:

- Wieś i obwód są potrzebne: pełne wywołanie czyta do 60 ksiąg albo 120 MB
  tekstu, w kolejności „wieś z nazwiskiem, potem okolica, potem reszta”. Księgi
  ponad granicę zostają na liście z oznaczeniem `ne_prochytano`: to „nie
  czytane tym wywołaniem”, a nie „nie ma”.
- Wynik ma mianownik: ile ksiąg jest w puli, ile z każdym zapisem, dlaczego
  księga trafiła na listę. Przed wnioskiem „nazwiska nie ma” patrz na niego.
- Miejsce „Біла” znajduje także „Біла Церква”; sprawdzaj miejsca księgi.
- Wzmianka to podpowiedź, a nie fakt: wiersz i stronę sprawdza się ze skanem.
  Klucze budowane są z tekstu maszynowego, a silnik kaleczy środek słowa, więc
  księgę wsi bez wzmianek warto wziąć w całości (`nysh share pull "<шифра>"
  --take`) i przeszukać `nysh text find`.
- Te same parametry w ciągu tygodnia zwracają to samo wywołanie: zapisz
  odpowiedź w folderze wyszukiwania, a nie wywołuj ponownie.

Skill `kliuchi` prowadzi agenta tą samą drogą.

## Lustro i filtr śmieci {#dzerkalo}

Lustro to jedna z operacji na serwerze: zbiera grupy wzmianek słowa z ksiąg
puli. Wśród wzmianek jest dużo śmieci: wołost, imię, formuła, urywek słowa, a nie
nazwisko człowieka. Filtr daje każdej grupie ocenę „słowo stoi jako nazwisko” i
składa plik uporządkowany według oceny: u góry najbardziej prawdopodobne
prawdziwe wzmianki, na dole najbardziej prawdopodobne śmieci.

```sh
nysh share vyklyk-rezultat 123 --param view=groups --vse --do mirror.jsonl
nysh share filtr mirror.jsonl --napysannia "Гнатюк" --napysannia "Hnatiuk"
```

Wynik — `mirror.jsonl.filtr.jsonl` (inne miejsce — `--do`). Filtr niczego nie
usuwa i progu nie ma: niska ocena oznacza „patrzeć na końcu”, a nie „nie to”.
Decyzję o wierszu podejmuje człowiek, a oznaczenie idzie poleceniem
`vyklyk-dia`. Filtr jest eksperymentalny. Na mierniku Lustra zdjął 51 % śmieci
bez straty prawdziwych wzmianek; punkt „bez strat” mierzono na jednym nazwisku,
dlatego w pakiecie jest on nie progiem, lecz tylko kolejnością.

Liczy sama Nyshporka na Twoim procesorze, bez karty graficznej: około 26 ms na
grupę w dwóch wątkach, więc wynik na dziesiątki tysięcy grup zajmuje do godziny.
Potrzebny jest do tego dodatek `filtr` (`nysh update` go zachowuje) i wagi około
470 MB, które pobierają się przy pierwszym wywołaniu albo poleceniem
`nysh share filtr --vahy`.

## Rejestr inwentarza zespołu z Supriahi

Rejestr inwentarza to lista wszystkich jednostek zespołu z tytułem, latami i
tym, gdzie skan jest online. Rejestr wgrany do Supriahi można wziąć gotowy, nie
zbierając go samemu:

```sh
nysh registry remote                          # які фонди є в Супрязі і станом на коли
nysh registry pull --repo DAHMO --fond 315    # взяти фонд
nysh registry pull                            # дотягнути всі взяті, лише змінене
```

Własny rejestr na dysku jest ważniejszy niż wzięty. Inwentarze, które Supriaha
szuka według tytułów jednostek, zob. na stronie [Zasiki](zasiky.md).

## Ślad wymiany

`data/share/journal.jsonl` pamięta, co skąd przyszło i co dokąd poszło, a
przyjęte pakiety zostają w `data/share/inbox`. To nie ewidencja dla samej
ewidencji: fakt wzięty z cudzego odczytu i wpisany do kanonu musi opierać się
na stałym pliku — inaczej cytat zawiśnie w próżni, gdy tylko usuniesz
pobrane.

```sh
nysh share list          # журнал
nysh share stats         # скільки віддано, скільки прийнято, від кого
```

## Licencja

Pakiet mówi, na jakich warunkach przekazywany jest tekst, i osobno — warunki źródła
skanów (`--source-terms`), jeśli istnieją. Licencja tekstu nowych wkładów jest jedna —
`CC-BY-NC-SA-4.0`; innej pula nie przyjmuje, a `--license` z inną nazwą kończy się odmową.
Profil, w którym stała inna licencja, Nyshporka przestawia sama i mówi o tym raz.
Wkłady już przekazane pozostają na swojej licencji, w tym CC0-1.0.

Konto bez potwierdzonego adresu e-mail przekazuje jednostki tylko na licencji `CC0-1.0`:
licencję takiego konta wskazuje pula, a profil przestawia się sam. Przed przekazaniem pula
musi mieć Państwa własną odpowiedź „Zgadzam się” na
[warunki Supriahy](https://nyshporka.online/pl/supriaha/umovy). Jeśli jej nie ma, Nyshporka
niczego nie pakuje ani nie wysyła i podaje stronę warunków: proszę ją otworzyć, zalogować
się tym samym kontem, przeczytać warunki i nacisnąć „Zgadzam się”, a potem powtórzyć
polecenie. Ten sam przycisk przyjmuje także warunki Zasiky. Agent nie przyjmuje warunków
za Państwa.
