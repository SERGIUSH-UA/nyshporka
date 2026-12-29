# Share what you have read (Supriaha)

Today the same archival book gets recognised by everyone separately. A reading does not cost
much, but it costs **every time**: a file of three thousand folios means hours
of machine time, and everyone who gets to it pays for them. Yet the text is
the same, and someone already has it ready.

Supriaha (`nyshporka.online`) is a shared bank of files that have been read. What travels is the text,
not the images: a file of 3772 folios weighs **3–4 megabytes** in a package.

!!! note "Images never go into the package"
    The package carries the machine's text and a passport of how it was obtained. The scans
    themselves stay with whoever downloaded them, and the package only names the source —
    so the recipient can get them from the same place and on the same terms.

## The shortest way

```sh
nysh share login                                  # один раз: браузер, одна кнопка
nysh share setup --as "ваше імʼя"                 # один раз: профіль
nysh share pack "ДАХмО 315-1-1234"                # спакувати справу
nysh share publish data/share/outbox/DAHMO_315-1-1234.nyshtext
```

On the other end:

```sh
nysh share pull "ДАХмО 315-1-1234" --take         # знайти в пулі й прийняти
nysh share pull --repo RGIA --fond 592 --opys 25 --take   # уся серія одним викликом
```

Accepted readings go to the same place as your own, and go straight into
the text store, so `nysh text find`, `grep` and `ctx` see them without a separate
`text index`. You can search a series the same way as a file:
`nysh text find <прізвище> --case "RGIA 592-25"`; for several files, repeat
`--case`.

!!! tip "If you share through the assistant"
    The `share-case` skill takes the assistant along this same path and guards the places that
    break silently: it checks the reference code in a dry run before uploading, does not take the
    FamilySearch catalogue years, and carries the catalogue entry set with `share card` through to the pool
    by uploading again. It is installed together with the other skills: `nysh skills install`.

## Signing in

`nysh share login` opens the nyshporka.online page: sign in with email or
Google, or anonymously. The key comes to Nyshporka by itself and goes into the system's
key store — there is nothing to copy. To remove the key from the machine:
`nysh share logout`. On a server without a browser the key goes into the
`NYSHPORKA_SUPRIAHA_TOKEN` variable, and it is issued in My account.

The pool lets you search, take and share packages only with a key. If you do not have one
yet, `pull`, `sync` and `publish` will offer to connect by themselves.

## Profile

`nysh share setup` with no flags asks one question after another; with any flag it
only records what was given and asks nothing (for scripts and the installer).

| field | flag | default |
|---|---|---|
| pseudonym in the catalogue | `--as` | no name |
| contact (public) | `--contact`, to remove — `--contact -` | none |
| text licence | not chosen | `CC-BY-NC-SA-4.0`; account without a confirmed email — `CC0-1.0` |
| when to share | `--consent nikoly \| pytaty \| zavzhdy` | `pytaty` — keep a list and remind |
| ask the pool before reading | `--lookup / --no-lookup` | **no** |
| line positions | `--geometry / --no-geometry` | yes |
| the weakest match of someone else's package to accept | `--accept-min exact \| by-name \| by-position \| text-only` | not set |

!!! warning "Your contact is public data"
    It goes into every package of yours and is visible to everyone who accepts it. It is never
    filled in by itself (neither from `git config` nor from the system user name) —
    only from the profile you have filled in, or from `--contact`. For a single package
    without a contact — `--contact -`.

**Ask the pool before reading** (`--lookup`) means: before every `nysh read`
Nyshporka sends the file's reference code and the number of frames to the server and, if the text already exists,
prints one line. The server then sees which file you are about to read
— that is why it is off by default.

## The catalogue entry: title, years, places, genre

The packer puts the catalogue entry together itself — from the folder's passport, the fond inventory register and
the file library. The passport's working marks (a check date in brackets, “FS-тег: …”,
“⚠ …”, priority marks) do not go into the entry. When that is not enough — a file with no
name, a working title instead of the real one — the entry is set by whoever uploads:

```sh
nysh share card "ДАХмО 315-1-1234" --title "Сповідні розписи парафії …" \
  --years 1795-1797 --place "Слобідка" --place "Вербівка" --genre confession
```

The same can be done right when packing: `nysh share pack … --title … --years …`. What you set
**is remembered** (`data/share/cards.json`) and applies to every later
packing of this file — `pack`, `suggest --all`, automatic sharing. To look at it —
`nysh share card <шифра>`, to clear a field — `--title ""`, the whole entry — `--clear`.

Genres: `birth`, `marriage`, `death`, `confession`, `revision`, `clergy_list`,
`gazette`, `finding_aid`, `other` (you can also use a label: «сповідні»).

Two more fields of the entry help to find the book in the pool:

- `--selo "Село, Район р-н"` — the file's village on the Supriaha map, when the name could not
  be matched by itself. The district in the entry tells apart villages with the same name. A book of
  several villages: repeat `--selo`, up to 200 times; the first is the main place, the rest go on the
  map next to it; `--selo ""` clears the whole list. A composite book may have up to 200 places
  (`--place`).
- `--konfesiia <код>` (`--denomination`) — the book's denomination: `pravoslavna`,
  `rymo_katolytska`, `hreko_katolytska`, `yudeiska`, `tsyvilna` or a label
  («римо-католицька»); `-` — unknown, `""` — clear. Without it the denomination is
  determined by the catalogue from the file's title and description.

**A placeholder title.** A file whose title is a register placeholder («Церковні записи (за
каталогом FamilySearch)») or only a place («Подільська губ.») is not packed.
Set a real title: `nysh share card <шифра> --title …`. If sharing
a file with such a title is a deliberate decision, use `--stub-title-ok "чому"` in `pack` or
`push`; the reason travels with the package. In the `suggest` list such files have the status
“no title”, and `push --ready` does not take them.

**Where the frames are.** When a file has been read from a private photography set — a researcher's collection,
bought or commissioned — the recipient will not find it on FamilySearch or Commons.
The catalogue entry names who holds the frames:

```sh
nysh share card "ДАХмО 230-1-1234" --scans "Колекція дослідника=https://…"
```

The link goes first among the package's links, marked `role: scans`, and in
the pool it sits next to the text: that is exactly where a person will go for the images. Like the rest of
the entry, it is remembered; to clear it — `--scans ""`.

## What has been read but not shared yet

```sh
nysh share suggest                   # перелік зі статусами
nysh share push --ready              # спакувати й віддати все готове
nysh share suggest --skip "ДАХмО 315-1-1234" --why "платна зйомка"
```

Statuses: **ready**, **in the pool without frames**, **incomplete** (less than 80 % of
the frames read — shared only with `--partial`), **no frames**. What is already in the pool
is decided by the pool snapshot (`nysh share sync`); files the snapshot does not cover — by
the packing log. A refusal is remembered file by file: you will not be asked again about a file you
decided not to share.

## Many files in one go

`nysh share push` packs and uploads each file, several at once, and prints
one line per file. `--jobs` files are packed at once (4 by default, at most 8),
and no more than three go into the pool at a time: that is how many unfinished
uploads the pool allows per person.

```sh
nysh share push --ready                          # усе, що suggest --ready показує готовим
nysh share push "ДАХмО 315-1-1234" "ДАХмО 315-1-1235"
nysh share push --from perelik.txt --jobs 6      # перелік із файлу
nysh share push --ready --notes                  # і нотатник кожної справи (note push)
nysh share push --ready --wait                   # на стелі пулу дочекатись і віддати решту
nysh share push --ready --dry-run                # лише картки партії: без запису й заливки
```

`--dry-run` shows the catalogue entry of each file (reference code, title, years,
frames, voices, the gate result, inventory hints) in one process: twenty files in
a minute or two instead of a separate `pack --dry-run` for each. This is how a batch is
checked before sharing.

Other batch flags: `--private-ok` also shares a file marked `private` in the
passport (without it such a file does not leave the machine; it applies only to files you name — the `--ready` selection never takes private ones), `--stub-title-ok "чому"` —
a file with a placeholder title, `--replace-own --why "чому"` — the re-read text replaces
your current contribution to the same file instead of sitting next to it.

In the list file each line is either a file's reference code or a JSON object with the same
fields that `pack` accepts: this is how an incomplete file is shared with a reason, and an
extra voice is left at home.

```
ДАХмО 315-1-1234
{"case": "ДАХмО 315-1-1235", "partial": "прочитано 290 із 408 кадрів"}
{"case": "ДАХмО 315-1-1236", "skip_run": ["315-1-1236-diak_v7"]}
```

A file that failed to pack or upload does not stop the rest: the reason is visible in
its line and in the summary. The pool's answer “finish the previous uploads” is waited out by the
batch itself. A ceiling that does not pass within a few minutes (an hour, a day) stops
the batch, and the summary says when it can be continued. With `--wait` the batch sleeps
until that time by itself (the pool names it in every such refusal, up to a day) and shares
the rest: this is how hundreds of files are uploaded overnight unattended. The same command can
be repeated: the pool recognises what has already been shared by the content hash and will not create it twice.

While the batch sleeps, every ten minutes it writes until what time it is waiting, how
many files have been shared and how many are left. These lines go to stderr; the `--json`
answer does not contain them. The start of each pause with the same numbers, and every step
of every upload (the request, the response code, how long the pool asked to wait), are kept in
`data/derived/share/upload-steps.jsonl`: it shows exactly which request was refused.
The file is only for troubleshooting, and its oldest lines are dropped.

For dozens of files this is several times faster than `pack` and `publish` one by one. There
each step starts Nyshporka anew, and the files go strictly one after another.

## A film with several files

One FamilySearch film holds several files, and one file can be on two
films. A film that has been read whole is split into files by frame
boundaries before sharing; the frames are neither copied nor moved:

```sh
nysh share rozklasty <тека> --dry-run     # які справи вийдуть із забраної плівки
nysh cases split <тека> --part "<справа>=<перший файл>..<останній файл>"
nysh cases split <тека> --undo            # зняти розкладку
```

A film taken through `share zabraty` is split by itself if the server named the
file boundaries. A run of the film itself does not go into the pool as a file: files are shared.

When a film has been re-read with a newer model and the file has already been read with an older one:

```sh
nysh cases split <плівка> --add-part "<справа>=<перший>..<останній>"   # нове читання — частиною справи
nysh cases split <плівка> --undo-part <ключ справи>                    # зняти лише додану частину
nysh cases refresh                                                       # план: які частини додати
nysh cases refresh --apply                                               # додати
```

Nothing is erased: the older reading is hidden, not deleted. A file that is
too large for one package is packed in segments; more in the
[separate instruction for the agent](agents/share-special.md).

## A printed edition

A year of a newspaper, reference book or book with a ready text layer is shared as a pool
book: `nysh share pack-print <тека зі сторінками NNNN.txt> --vydannia PEV --year 1880
--title "…" --ocr-by "<звідки текстовий шар>"`, then the same `share publish`.
To take an edition from the pool: `nysh share pull --vydannia PEV --take` (all years) or with
`--years 1862-1905`.

## Withdrawing your contribution

```sh
nysh share withdraw <номер внеску> --why "чому"
```

For a contribution that is not needed in the pool: the wrong file, a wrong reference code, sharing
was not allowed. While nobody has used the contribution, it is removed at once. If
it has already been verified or there are others' notes on the file, a moderation request goes out, and the decision
comes as a notification. A wrong reference code is then corrected by an ordinary
`share publish` under the right one.

## What is inside a package

```
manifest.json    шифра, картка, джерело сканів, знаменник, ваші поля
frames.jsonl     перелік кадрів справи
runs/<прогін>/   NNNN.txt — сторінка, рядок у рядок; плюс паспорт прогону
README.md        пояснення для того, хто відкриє пакет без Нишпорки
```

Line positions (`*.lines.json`) travel in a **separate** file,
`….geom.nyshtext`: they weigh ×10 the text and are needed only by someone who has
the same frames.

### Which readings travel

The voices in a package are readings of the file, not everything that happens to lie nearby. These stay
at home, and `pack` names each one with the reason:

- measurement readings (the `control_run` mark in the reading's passport);
- trials: a reading all of whose pages are in a fuller reading by **the same
  model** (parts of a file read by one model both travel);
- readings of another file with a similar name;
- other people's accepted readings — their author shares them, not you;
- those you name: `--skip-run <прогін>`.

### The denominator is the key field

The manifest says **how many frames the file has and how many of them have been read**, by which
model, and whether the orientation was checked. Without this, someone else's decode wholesale gives a false
“nothing found”: a person greps three pages taken for three thousand, does not find
the surname — and honestly closes that line of enquiry, having done everything right.

That is why a package with an incomplete decode or without the model's name simply will not be built.
If you read a part on purpose, say why:

```sh
nysh share pack "ДАХмО 315-1-1234" --partial "лише аркуші з нашим селом"
nysh share pack "ДАХмО 315-1-1234" --frames 408        # число кадрів справи, якщо пакувальник його не знайшов
```

## Your fields

```sh
nysh share pack "ДАХмО 315-1-1234" \
  --as "sergiy" --contact "t.me/…" \
  --note "читав Дяком, останні аркуші підмокли" \
  --link "звідки скани=https://…" \
  --extra "plivka=105208823"
```

- `--note` — free text; it reaches the reader and goes into the package's README.
- `--link` — “label=address” or just the link; most useful is one that leads to
  the scans. An address with `=` inside it (a FamilySearch link) is parsed whole.
- `--extra` — “key=value” pairs that the format will carry untouched. A pair
  without `=`, with an empty key or given twice is refused, not silently
  skipped.

## What does not go into a package

The packer takes **only** the text pages and the reading's passport — and from the passport
only the fields the recipient needs: the model, the reading engine, the script, how many pages have been
done. What does not travel: paths on your disk, working notes (`*_note`, explanations of
measurements, merge history), rescue crops, logs, quarantine, the page store,
verdicts, the canon.

You can see exactly what will travel before building:

```sh
nysh share pack "ДАХмО 315-1-1234" --dry-run
```

## The file notebook

Besides the text, something else is often known about a file that is useful to anyone who
opens it: what the book really contains, where the archive's inventory got the title or the years wrong, where
a copy is kept. A line the machine read crookedly and you checked against the
scan also goes here. All of this is the file notebook. It sits next to the folios you have looked through
and goes to Supriaha **separately from the text**: you can add to it even for a book that
someone else shared.

```sh
nysh note add "ДАХмО 315-1-1234" --kind about --text "Метрична книга Покровської церкви, 1834–1836" --share
nysh note add "ДАХмО 315-1-1234" --kind catalog-error --field years --archive-says 1834 --actually "1834–1836" --share
nysh note add "ДАХмО 315-1-1234" --kind copy --other "ДАВіО 904-24-55" --text "копія в консисторії" --share
nysh note read "ДАХмО 315-1-1234" 0031 --line 153 --text "урожденная Прухницкая" --share

nysh note push "ДАХмО 315-1-1234" --dry-run   # що поїде
nysh note push "ДАХмО 315-1-1234"             # віддати
nysh note pull "ДАХмО 315-1-1234"             # що дописали інші
```

Only what is marked `--share` goes to Supriaha, plus the list of folios you looked through without
your comments. Family matters — “my grandfather is recorded here” — write as
`--kind note`: such an entry never travels, and an entry with family words the pool
will not accept even if it is marked. On the book's page the notebook is shown separately from the
text, and it does not count towards the number of pages read: what was checked by eye is
selected lines, not a file that has been read.

A checked line goes to Supriaha together with a crop — a cut-out of that line from the
scan, a grey JPEG, if the file's scan is on your computer (without it the line
travels as text only). **By sharing checked lines, you agree that the owner of
Nyshporka may use them to train recognition models.** Crops are not given to other
users and are not shown on the book's page; the text of the check is visible to everyone. A retracted entry (`nysh note retract` and `note push`)
removes the crop from the pool as well.

## Accept someone else's package

!!! tip "If you take it through the assistant"
    The `pull-case` skill takes the assistant from `pull` to searching what was accepted and reads
    the match label out loud: what of the other person's text will fit your frames, and what is only
    for searching.

```sh
nysh share inspect <файл або адреса>     # подивитись, нічого не розкладаючи
nysh share import <файл або адреса>      # прийняти
nysh share geometry <….geom.nyshtext>    # докласти рамки рядків
```

To not take packages with a weak match to your frames (the labels are in the section below)
for a single acceptance: `--require exact|by-name|by-position|text-only`, and
permanently — the profile field `--accept-min`. A package weaker than the requirement is set aside,
`--force` does not lift this check; a batch does not count such packages as a failure and in the summary
says how many were taken without `exact`.

What was accepted can be removed: `nysh share drop <справа|шифра|прогін>` without `--confirm`
only shows what will be taken away. Only runs marked “from the pool” are removed
(the command never touches your own): the text in the store, the index, crops, manual
bindings, run folders. The evidence package in `data/share/inbox` stays, because
citations may rest on it; to remove it — `--drop-inbox`.

A file helped you? Thank its author with an iron heart:

```sh
nysh share thanks "ДАХмО 315-1-1234"
nysh share thanks "ДАХмО 315-1-1234" --za predok --confirm
nysh share thanks
```

The first command shows whom you thank and what for, the second gives the heart, the third lists the
hearts you gave and received. An iron heart is only for a file you took from Supriaha with your own key,
once per file, up to 10 a day. A few words to the author (`--note`) are optional; they are shown after
a check. The author is not told your name.

A package comes from a person you do not know, and the receiver does not take its
word for anything:

- **the gates measure the content, not the claim**: pages, lines and the text hash
  are counted from the package itself, and a package that claims more than it contains does not
  get through;
- **a fault in the package means refusal before anything is written**: a path outside `runs/<прогін>/<файл>`,
  a name not allowed on Windows, a link, an oversized file — and nothing goes onto the
  disk;
- only the readings named in the manifest are unpacked, and only the text with its passport;
  the passport is cleaned with the same allow list;
- **your own reading is never overwritten** — not even with `--force`. A reading
  with the same name (regardless of case) is refused. `--force` replaces
  only a package accepted earlier;
- a package from an address in the catalogue is checked against its sha256 (`share pull --take`
  does this by itself; for `import` and `geometry` from an address — `--sha256`): a file
  swapped in the storage after the pool accepted it is not accepted.

## How well someone else's text fits your frames

The file key will not do for this: it is built from the folder name and your
archive reference list, so the same book gets different keys for two people. That is why
the package carries a list of frames and a fingerprint of the photography, and Nyshporka **measures** the match and
says it out loud:

| label | what it means | what works |
|---|---|---|
| `exact` | all frames match (hash or FamilySearch identifier) or the photography fingerprint matches on at least three frames | everything, including crops and the other person's line positions |
| `by-name` | names and count match | everything except the other person's line positions |
| `by-position` | only the count or some of the frames match | the page yes, the crop is doubtful |
| `text-only` | there are no frames or they are different | search, page, reference code |

Someone else's line positions are applied only to the text of **the same
contribution** and only with `exact`; otherwise you get a refusal with an explanation (`--force`, if you are sure).

`text-only` is not a defeat but the most common way it helps: you find
a surname in someone else's text, you see the file and the folio number — and you go to look at the
scan itself at the source.

!!! danger "Matching file names do not mean the same frame"
    Flat staging renumbers the pages, so two photography sets of one book
    easily end up with the same names and different content. That is exactly why the label is never
    raised by guesswork.

## “Nothing found” in your own text and in someone else's weighs differently

Accepted readings are marked, and the search says so:

```
знаменник: кадрів 3772 · прочитано 3770 · у сторі прогонів 2 із 2 …
з них чужий декод: прогонів 2 із 2 · сторінок 3770 · від oksana
```

Someone else's text was read by another model, nobody here answers for its completeness, and
it can only be re-read by asking whoever gave it. If nothing is found in it, that weighs
less than an empty result in your own reading — and that has to
be visible.

## The pool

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

The catalogue is the API at `https://api.nyshporka.online/v1`. Your own mirror or a test
server is set with the `NYSHPORKA_TOLOKA` variable or the `--base` flag; the Supriaha
key **does not go** to such an address — neither from the key store nor from
`NYSHPORKA_SUPRIAHA_TOKEN`. Your own server has to be named explicitly:
`NYSHPORKA_SUPRIAHA_TRUST=https://хост[:порт]` — HTTPS only and only an exact
address match; then the Supriaha key goes to it.
This machine's loopback (`127.0.0.1`, `localhost`) is trusted anyway.

In the `--z-fayla` file each line is a file's reference code («ЦДІАК 127-1012-8») or a
series («ЦДІАК 57-2», «ЦДІАК 57»); `#` starts a comment. This is faster than a separate call
for each file.

The pool hands out packages by a quota. When it is used up, the command prints the pool's text and the time
after which to repeat; a batch stops at the first such refusal and does not keep hitting
it with every file. Repeat the same command later.

`sync` with `--repo`/`--fond` adds a snapshot of one fond to the existing one; for fonds
the snapshot does not cover, the “pool” column says “don't know”, not “none”.

Nyshporka prints a refusal from the pool (gates, daily limit) in the server's own words. When the same
text is already in the pool, `publish` says whether it was accepted, rejected at some point,
or not finished yet — “already in Supriaha” means only the first.

## Operations on the server

Some operations the pool carries out on the server: you can start one, follow it and collect the files.
The names, descriptions and hints come from the server.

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

Marks on result lines are set by a person who has looked at the scan: `shum` — the scan has a different word,
the engine made a mistake (such a mark helps everyone searching for the same thing); `skhovaty` — the word
is real, but not the one you are looking for (it hides only from your own list); `znyaty` — remove the mark.
Which operations accept marks is decided by the server.

What is waiting for you and how to collect it all together:

```sh
nysh share hotove                               # готове до забору й те, що ще йде
nysh share zabraty --usi --do <тека>            # усе готове, кожен виклик у свою підтеку
nysh share zabraty --usi --do <тека> --stezhyty # і далі чекати, доки не закінчиться все
nysh share vyklyk-pochaty 123                   # згода почати виклик, що чекав на перегляд
```

The client remembers the numbers of your unfinished calls on this machine. At the start of a session the assistant sees
only their count, without a network request; what is ready it asks the server with the `share hotove` command.
Likewise, after the first successful `share dovidka` each new session reminds it of this command, and in the
existing agent's folder a short skill `supriaha-operatsii` is placed: when to call and what to ask. It is provided by the
server, updated by every `dovidka`, and removed by a final refusal from the server.

Without `--kliuch` the command creates an idempotency key itself; running it again with the same
key returns the same call.

`zabraty` downloads the archives, checks each file against the server's list (sha256) and puts into
the folder only those that match. Only then does the server hear “collected” and remove the archive. A file
that does not match is neither placed nor confirmed: a second run will take it
again, and what is already placed will not be downloaded twice. The server's passport lies in
the folder's `_supriaha_vyklyk.json`; the person is shown only the hint from it, if there is one.

What the command does not do:
- **does not overwrite what is not yours.** A file already in the folder with different content stays, and
  the command names it a conflict;
- **does not accept dangerous names.** A name with folders, a drive (`C:…`), a Windows device
  (`NUL`, `CON`) or a service folder name is not placed at all;
- **does not unpack compressed archives and does not take files over 200 MB.**

If not everything was collected (a mismatch or a conflict), the command ends with an error. An archive's
address lives for an hour: the command replaces an expired one with a fresh one itself. With `--stezhyty` it
sits out the server's short failures, and an archive that fails to match three times in a row is left until
the next run.

## Kliuchi: a surname in all of Supriaha's books {#kliuchi}

Kliuchi (Keys) search for one surname in the text of all the pool's books and answer which
books it occurs in. The search runs on the server over normalised spellings,
without a language model. Your own read files are still searched by `nysh text find`.

Kliuchi are available by a tariff or for contributions to Supriaha of 50,000 pages or more.
What is open to you in particular is shown by `nysh share vyklyky`.

The server does not add spellings by itself: what is not named was not searched for. So the query
lists the cases, the feminine form, the old orthography, the Latin and Polish
transliteration, the scribe's usual mistakes. Up to 20 spellings, one surname per call.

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

What is worth knowing about the result:

- The village and region are needed: a full call reads up to 60 books or 120 MB of text, in
  the order “the village with the surname, then the region, then the rest”. Books beyond the limit
  stay in the list marked `ne_prochytano`: that is “not read by this call”,
  not “none”.
- The result has a denominator: how many books are in the pool, how many have each spelling, why
  a book got into the list. Look at it before concluding “the surname is not there”.
- The place «Біла» also finds «Біла Церква»; check the book's places.
- A mention is a hint, not a fact: the line and page are checked against the scan. Kliuchi
  are built from machine text, and the engine mangles the middle of a word, so a book
  of a village without mentions is worth taking whole (`nysh share pull "<шифра>" --take`) and
  searching with `nysh text find`.
- The same parameters within a week return the same call: save
  the response in the search folder instead of calling again.

The `kliuchi` skill leads the agent along this same path.

## The Dzerkalo and the junk filter {#dzerkalo}

The Dzerkalo (Mirror) is one of the operations on the server: it gathers groups of a word's mentions from
the pool's books. Among the mentions there is a lot of junk: a volost, a first name, a formula, a fragment of a word,
not a person's surname. The filter gives each group a score “the word stands as a surname”
and puts together a file ordered by the score: at the top the likeliest genuine mentions,
at the bottom the likeliest junk.

```sh
nysh share vyklyk-rezultat 123 --param view=groups --vse --do mirror.jsonl
nysh share filtr mirror.jsonl --napysannia "Гнатюк" --napysannia "Hnatiuk"
```

The result is `mirror.jsonl.filtr.jsonl` (another place — `--do`). The filter removes nothing
and has no threshold: a low score means “look last”, not “not
it”. The decision about a line is made by a person, and the mark goes with the `vyklyk-dia` command.
The filter is experimental. On the Dzerkalo benchmark it removed 51 % of the junk without losing
genuine mentions; the “no losses” point was measured on one surname, so in the package
it is not a threshold, only an order.

Nyshporka itself computes it on your processor, without a graphics card: about 26 ms per group
on two threads, so a result of tens of thousands of groups takes up to an hour. For this you
need the `filtr` add-on (`nysh update` keeps it) and weights of about
470 MB, which are downloaded on the first call or with the command
`nysh share filtr --vahy`.

## A fond inventory register from Supriaha

An inventory register is a list of all the files of a fond with the title, years and where the scan is online.
A register uploaded to Supriaha can be taken ready-made, without gathering it yourself:

```sh
nysh registry remote                          # які фонди є в Супрязі і станом на коли
nysh registry pull --repo DAHMO --fond 315    # взяти фонд
nysh registry pull                            # дотягнути всі взяті, лише змінене
```

Your own register on disk is stronger than a pulled one. For inventories that Supriaha searches by
file titles, see the page [Zasiky](zasiky.md).

## The exchange trail

`data/share/journal.jsonl` remembers what came from where and what went where, and
accepted packages stay in `data/share/inbox`. This is not record-keeping for its own sake:
a fact taken from someone else's decode and entered into the canon has to rest on a
permanent file — otherwise the citation will hang in the air as soon as you clear away the download.

```sh
nysh share list          # журнал
nysh share stats         # скільки віддано, скільки прийнято, від кого
```

## Licence

The package states on what terms the text is shared, and separately the terms of the scan
source (`--source-terms`), if there are any. New contributions have a single text licence,
`CC-BY-NC-SA-4.0`; the pool accepts no other, and `--license` with another name is refused.
A profile that held another licence is switched by Nyshporka itself, which says so once.
Contributions already shared keep their own licence, including CC0-1.0.

An account without a confirmed email shares files only under `CC0-1.0`: the pool names
the licence for such an account, and the profile switches by itself. Before sharing, the
pool must have your own answer "I agree" to the
[Supriaha terms](https://nyshporka.online/en/supriaha/umovy). If it is missing, Nyshporka
packs and uploads nothing and names the terms page: open it, sign in with the same account,
read the terms and press "I agree", then repeat the command. The same button also accepts
the Zasiky terms. An agent does not accept the terms for you.
