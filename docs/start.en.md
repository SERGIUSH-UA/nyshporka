# How to work

<p align="center" markdown>
![Nyshporka reading a manuscript with a magnifying glass](assets/maskot-pratsiuie.webp){ width="220" height="206" }
</p>

Nyshporka is installed and the assistant is connected ([if not](install.md)). From
here on you talk to the assistant in ordinary language, and look at what has been
found yourself.

!!! tip "The same on video"

    From lesson 6 on, the [video series](https://nyshporka.online/en/uroky)
    shows the work live: a first research, searching and checking finds
    against the scan, evidence with clippings and a family website. The
    lessons are in Ukrainian, with subtitles YouTube can translate into your
    language.

## What you can ask for

A few examples — phrase them however you like:

* “What is there about the village of Lypovenke? Where are its parish registers, and what is worth ordering from the archive?”
* “Here is the folder `D:\скани\ДАКО 13-1-1`, set it up as a file. It is a parish register,
  1850–1855.”
* “Read this file.” (A book of 300 folios without a graphics card takes a night;
  the computer must not go to sleep.)
* “Find the Kovalskyis here and show me the lines on the scan.”
* “Record that I have looked through folios 12–40: our man is not there.”
* “Make a table of all the marriages in this book in the 1820s.”
* “Has anyone in Supriaha already read this book? Take the ready text.”
* “Search for the Kovalskyis again, only in what has been read since 1 December.”
* “In which Supriaha books is there the surname Kovalskyi?” ([Kliuchi](share.md#kliuchi);
  access is by a tariff or for contributions to Supriaha of 50,000 pages or more.)
* “Nothing found — where should I dig next?”

The assistant knows the order of work by itself: for this it has skills — ready-made
routines for how to read a file, how to search for a surname, where to dig, how to record
what has been looked through.

## You bring the scans yourself

Nyshporka does not download files from FamilySearch or from archive accounts that you have to
sign in to with your own login. You save the pages from the archive's
viewer to your disk, as you would without it. The requirements for the folder are simple and strict:

| rule | why |
|---|---|
| one folder = one file | the reference code, the records and the discoveries are attached to the folder |
| images sit directly in the folder | reading does not go into subfolders |
| `jpg`, `png`, `tif`, `webp` | other formats do not count as frames |
| a PDF can go in as it is | its pages will be unfolded into frames by themselves before reading |

From open websites (ARCHIUM, regional archives' websites, Wikimedia Commons,
«Бабин Яр» (Babyn Yar), Internet Archive) the assistant downloads files itself. And if a file
has already been read by someone else, its ready text is taken from
[Supriaha](share.md) instead of reading it yourself. Crops from the scan for such
text need your frames: the assistant will say whether someone else's text lays onto them, and
will name the files that lack frames.

The folder can be anywhere — an external drive, the desktop, a network. No files
are moved anywhere; the assistant will ask permission to take the folder into its records. In the
app this is done in the **📥 Нові теки** (New folders) window → «Описати» (Describe): for a folder outside
your research, a tick box «Показувати цю теку в переліках там, де
вона лежить» (Show this folder in the lists where it lies) will appear there.

## How to check what has been found

The assistant shows candidates, and you decide. For this there is the **app in the
browser** — the “Nyshporka” shortcut on the desktop or `nysh serve`, address
`127.0.0.1:8788`.

* **📄 Гортач** (Page viewer) — the scan and the read text side by side. Click a line and you will see
  the clipping of the folio it was read from.
* **🔎 Пошук** (Search) — all candidates with a match, each with its clipping. It searches with the same
  command as the assistant, and under the results it says where and with what the search was made.
* **👁 Облік** (Records) — what has already been looked through by eye, even blank folios.

Search does not quietly take the slow path: if the fast index refused (the query
is too broad or memory is short), the assistant will come back with the reason and advice on
how to narrow the query, and switches on the slow pass only at your word. Old letters
in the read text (ꙋ, ѿ, ѧ and the like) are reduced by the search to modern ones: «Руденко»
finds «Рꙋденко».

If the assistant says “found”, ask for the clipping. If it says “not there”, ask
how many folios were checked.

## Three rules

* **“Not there” without a number is not an answer.** The right way to put it is: “180
  folios out of 300 searched, no matches in the read text”. A false “not there” closes a line of
  search for good.
* **The machine finds, you decide.** The read text contains mistakes — in
  18th–19th-century cursive, every third or fourth letter. You search in it, and
  look at what you find on the scan. Do not reject a candidate because the root of the
  word does not look similar: the model mangles precisely the middle of a surname.
* **Check numbers against the scan.** The machine confuses years, ages and entry numbers more often
  than words, and it looks just as confident. Since version 0.53 the engine sees a narrow
  table cell with a number (year, age, number, sum) whole, so numbers in
  new runs are read better; old runs stay as they were. Checking against the
  scan is still necessary.

## The app's windows { #vikna-zastosunku }

Each window answers one question, and “not there” means something different in each.

| window | question |
|---|---|
| 🐾 Огляд (Overview) | where I stand: what I already have, what has been read, what is not finished, the machine check |
| 🔎 Пошук (Search) | where in the read text my surname, village or any word appears — in the whole library, a fond or a file |
| 🎯 Рід (Family) | whose surname we are looking for and in which spellings — the only thing you specify |
| 🤝 Супряга (Supriaha) | what to give to the shared pool, what to take from it, what has already been given |
| 📥 Нові теки (New folders) | what on the disk has not yet become a file: describe it with a reference code or set it aside as “not a file” |
| 🗺 Газетир (Gazetteer) | where my village's documents are |
| 🔎 Каталоги (Catalogues) | what is in the archive guides and on the archives' websites; a website's catalogue is gathered with a button |
| 🏛 Описи фондів (Fond inventories) | what exists in the archive at all, even if not digitised |
| 📚 Бібліотека (Library) | what I have on my disk |
| 🖋 Читання · 📜 Прогони (Reading · Reading runs) | read a file · with what and how well it was read, what is left to finish |
| 📄 Гортач · 🔍 Розбір · 👁 Облік (Page viewer · Review · Records) | the read text next to the scan · candidates with clippings · what I have already seen by eye |
| 🔔 Оновлення (Updates; the “Service” menu) | what is installed, what has been released and what is new, whether there are new models |

A detailed guide to the windows — [“Screen map”](agents/screens.md).

## Try it without your own scans

In the app: **🐾 Огляд** (Overview) → «Перевірити цю машину» (Check this machine) → «Розгорнути
зразок» (Unpack the sample) (or `nysh sample`). These are three already read folios of the file
**ДАХмО 315-1-159** (1821–1822): on them you can see the page viewer, the clippings and search even before
you bring your own scans.

## What else Nyshporka can do

* **A gazetteer and reference guides** straight after installation: the consolidated catalogue of the ЦДІАК
  (Central State Historical Archive of Ukraine in Kyiv; 4566 settlements), the catalogue of the ДАХмО, the index of FamilySearch films for Moldova,
  churches around 1772.
* **Catalogues of archive websites** — ARCHIUM (ДАХмО, ЦДІАК, ЦДАВО and other archives),
  regional archives' websites, «Бабин Яр» (Babyn Yar), Wikimedia Commons, Duck Inspector,
  Чтиво (Chtyvo), Internet Archive.
* **Name databases and indexes** — Arolsen Archives (forced labour, camps, displaced
  persons), parish registers and indexes of AGAD (Warsaw), grodzki books, «Реабілітовані
  історією» (Rehabilitated by History): `nysh find "<прізвище>" --source …`.
  These are indexes, not checked text: before entering a name into a family tree,
  look at the scan.
* **A village's registers without a network, and old maps** — which parishes the village belonged to and
  which books survive from them (`nysh parish metrics`), whether it stood on the
  handwritten map of 1790 and how it is labelled (`nysh map find`).
* **Parsing entries into a table** — dates, names, roles, status, age — and exporting to
  Excel. The assistant does the parsing itself, that is, at the cost of your subscription.
* **Supriaha** — a shared pool of read files: take a ready text,
  give your own, find a file by village or reference code, view fond inventories
  (the «Засіки» (Zasiky) section, [for an observer](zasiky.md), in beta testing).
  [More](share.md).
* **Specialists** — models for one narrow script, for example the Romanian
  Cyrillic of Bessarabia; switched on separately — [more](specialists.md).
* **Fine-tune the model** on your own handwriting — [more](train.md).
* **Read a large file on a rented machine** in an hour instead of
  a week — [more](cloud.md).

The full technical list with commands — [feature reference](agents/features.md).

## Updates

By default Nyshporka does not go online by itself and does not remind you about new versions. To
find out what has been released:

* ask the assistant to check, or run `nysh update --check`;
* open the **“Updates”** screen in the application (the “Service” menu): what is installed, what has
  been released, release notes, new reading models with a “Download” button and the
  “Update now” button. For the bell at the top to light up by itself, switch on the
  check in “Settings → Network”; it is off by default;
* read [“What's new”](whats-new.md): what became possible with each version,
  in plain language.

After `nysh update` the assistant knows the old things about Nyshporka: the commands it recommends
may have changed. Nyshporka will warn you with the line “Nyshporka updated …
`nysh migrate`”, and the assistant will go through the migration: update its instructions and say
what to do in your workspace (usually `nysh models get`, `nysh skills install`
and `nysh text index`). More — in the [FAQ](faq.md#onovlennia).
