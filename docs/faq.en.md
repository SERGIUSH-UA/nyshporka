# Frequently asked questions

## Scans and disk space

### Do I need to download all the scans to my computer?

Yes. To read a folio, the model cuts it into lines and goes through each one — that is
dozens of accesses to the file for a single page; nobody reads like that “on the fly” from an
archive's website.

### If I delete the scans afterwards, will the information be wiped?

Not all of it. **What stays:** the read text, the record of what has been looked through, findings and
notes: they live in Nyshporka's working folder, not in the folder with the scans, and searching the
text keeps working. **What goes:** the crops, and the ability to look at a candidate
by eye or to re-read the file with another model.

So before freeing up space, finish the file. A cheaper option is to
move the folder to an external drive and tell the assistant
(`nysh roots add "E:\скани"`): the file will not disappear from the lists.

### How much space do I need?

The application with the reading models takes about 3 GB. Scans take as much as they take (a folio
of a parish register weighs 2–8 MB). The read text is a few MB per file.

### The archive gave me a PDF, not separate pages

There is nothing to split: a PDF can be put into the file's folder as it is, the pages
unfold into frames by themselves before reading, and it is pages that are counted, not files.
Separate frames are accepted in the formats `jpg`, `png`, `tif`, `webp`. A printed book with
a text layer (for example, from Chtyvo) does not need the model: the text is already there.

### Someone has already read the file in Supriaha. Do I read it again?

No: the ready text is taken from [Supriaha](share.md) (`nysh share pull`), and
searching it works straight away. But crops from a scan need your frames:
so Nyshporka checks whether someone else's text lays onto them, and calls the files without frames
a list “put the frames in place — and accept again”. To take only what
crops will exist for, there is `nysh share setup --accept-min exact`.

## Archives

### Can I work with scans from any archive?

Yes, straight away: the codes of all regional and central archives of Ukraine are already in the reference list,
so the reference code `ДАКО 13-1-1` is accepted without any setup. The reference list also has Polish,
Lithuanian, Latvian, Belarusian and Hungarian archives and libraries. The only difference is whether
Nyshporka can browse the archive's catalogue by itself: it searches for and
downloads files in ARCHIUM (ДАХмО, ЦДІАК, ЦДАВО, ЦДАГОУ, ЦДАМЛМ, the Kyiv, Kropyvnytskyi,
Lviv, Poltava and other archives), on the websites of regional archives (Odesa, Dnipropetrovsk,
Kharkiv, Mykolaiv, Kherson, Luhansk, Rivne, Sumy), in Wikimedia Commons and in
“Babyn Yar”. What each source can do and where its limits are — `nysh sources`; for an
archive without a ready-made catalogue ask the assistant.

### Does Nyshporka download files from FamilySearch?

No, and it will not: that needs a live browser session, and bulk downloading
breaks the service's rules. Instead there is a **film index**: which village is on which
frames of which film. It answers “where are my village's parish registers” without downloading anything, but
for now it covers only Moldova.

If the film frames are already on your disk, you can take them into your records as a
file: `nysh case <тека> --shifra "<архів фонд-опис-справа>" --dgs <номер
групи зображень>`. The number goes into the file's passport as the source of the scans.

## Reading

### Do I need a graphics card?

No. Without one, reading is limited by the processor, and the speed depends on
the processor and on how many lines there are on a page: from ~20 seconds to a few minutes
per page. With a graphics card — ~10–15 seconds. A large file can be
read on a [rented machine](cloud.md).

### How do I read several files in a row without sitting next to the computer?

Put them in a queue: `nysh queue add <справи>`, then `nysh queue run`.
The queue takes the files one after another; if one cannot go further (the reference code is missing,
the source will not give the frames), it waits for your decision while the queue moves on to the next.
`nysh queue` shows what is at which stage and how much is left. To stop after
the current file — `nysh queue stop`; after a stop or a switched-off computer
`nysh queue run` carries on from the same place.

### The text comes out full of mistakes — is something broken?

No, that is the ceiling of the technology on this kind of material. On 18th–19th-century cursive the machine
mixes up a quarter to a third of the letters: “Franciszka Lubkowskiego” turns into
“Francisrha Lubhoustrio90”. The text is there so you can **search** it — the search is
fuzzy and finds a mangled surname — and what is found is then checked on the scan.

### Why two models for Cyrillic?

Diak (the new generation is called Diak-Litopysets) reads the same lines as Pysar, but makes **different** mistakes: it sticks closer
to the strokes themselves where Pysar substitutes a plausible word. Together
they find more than either one alone.

### Does Nyshporka read Polish books, Latin, the 20th century?

The models are trained on 18th–19th-century cursive from Ukrainian, Moldovan and Polish
archives. Latin script (notarial records, Catholic church books) is read by Skryba. On handwriting the
model has never seen there are more mistakes — Skryba gets about every seventh letter wrong in unfamiliar hands.
For finding a surname that is mostly enough, for a word-for-word quotation it is not, so
it is worth checking your first file of new material by eye. You [can](train.md) fine-tune the model
on your own handwriting. For narrow scripts there are
[specialists](specialists.md): for example, Logofet reads the Romanian (Moldovan)
Cyrillic of Bessarabia.

### Does Nyshporka read numbers accurately?

Numbers from what has been read are not fact. Since version 0.53 the engine sees a narrow table cell
with a number (year, age, number, sum) whole, not cropped at the sides, and new
runs read such numbers better. Old runs stay as they were: a file with
tables can be re-read. A multi-digit number should still be checked against the scan:
the machine gets it wrong just as confidently as it gets a word wrong.

## The assistant

### Can I do without the assistant?

Simple things — yes: in the application in the browser you can look at the reference lists,
what has been read and what has been found. But from “where to look” to “here is your ancestor” Nyshporka
is designed to go together with the assistant: it takes dozens of steps that would
take days by hand.

### Is there an MCP server or a plugin for my assistant?

There is no MCP server: it was removed, because the command line is enough for the assistant. It
works with Nyshporka through `nysh` commands and **skills** — ready-made procedures
(how to read a file, how to search for a surname, where to dig) that the package installs itself:
`nysh skills install --user` (for Codex and others — `--target <тека>`, see
[installation](install.md#inshi-pomichnyky)). Claude Desktop, Claude
Code, Codex and any assistant that reads skills in the SKILL.md format will do. If
Nyshporka was ever connected as an MCP server, remove it from the assistant's
settings (`claude mcp remove nyshporka`); `nysh migrate` will tell you where it is still
registered.

### What does the assistant do, and what does Nyshporka do?

Reading the manuscript and searching are done by Nyshporka on your computer — that costs
nothing but time. The assistant decides what to do next, runs the steps, sifts through the
hits found and explains the result. With its own eyes it reads only crops of the
selected places, and reads in bulk only when **breaking records down into fields**
(dates, names, roles): that is about 84 thousand tokens per scan, so for a book of
two hundred folios it is millions of tokens, and two passes are needed. The whole
chain — [“How it works”](how-it-works.md) (in Ukrainian).

## Supriaha

### How do I quickly find a surname in all of Supriaha's books?

For this there are **Kliuchi** (Keys): the assistant asks Supriaha which books contain the surname and,
if needed, shows the lines of the mentions themselves. Give the surname in all its spellings. Access
to Kliuchi is by a tariff or for contributions to Supriaha of 50,000 pages or more. The procedure
is in the [“Kliuchi” section](share.md#kliuchi).

Searching your own read text does not depend on Kliuchi: `nysh text find` searches
everything that is on your computer, including what was accepted from Supriaha.

## Money and privacy

### How much does it cost?

Nyshporka, Supriaha and the reading models are free, the code is free (AGPL-3.0). You only pay
for the assistant (its subscription) and, if you wish, for renting a machine for
reading — the cost is shown **before** you rent. You can support the project voluntarily with
the heart icon at the top of the application window: the server, storage and development are paid for by the
contributions of those who support it. There are no reminders or pop-up windows.

### Can I charge money for research done with Nyshporka?

Yes, if you do the research yourself. Model weights released since version 0.37 are
licensed under CC BY-NC-SA 4.0 with an additional permission: an individual may
use them for paid genealogical research that they carry out themselves,
including on commission from clients. The permission does not extend to organisations (legal
entities) and does not give the right to embed the weights in someone else's product, service or API, to give
third parties access to recognition through them as a service, or to distribute them as part of a
commercial product. For that a written permission from the author or a
commercial licence is needed (the contact is in the licence below). Weights released before 0.37 remain under
CC BY-SA 4.0 and on its terms are also suitable for commercial use. The exact terms are in
[`LICENSE-MODELS.md`](https://github.com/SERGIUSH-UA/nyshporka/blob/main/LICENSE-MODELS.md).

### Are my scans sent anywhere?

No. There is no telemetry, and you do not need an account to work. Scans,
what has been read and your notes stay in a folder on your disk. Nyshporka goes online
only when you have asked it to: searching catalogues, downloading a file,
installing models, updating. The full list is in the
[privacy policy](https://github.com/SERGIUSH-UA/nyshporka/blob/main/PRIVACY.md).
The only thing counted is model weight downloads: which model and version, first
install or update, OS; the IP address is not stored.

You can share what you have read in [Supriaha](share.md) only after signing in
(`nysh share login`) and only with your consent: what is shared is the text the
machine has read and the file's description. The file's scans and notes never go into the package. What exactly will go is visible before uploading:
`nysh share push --dry-run` hands over nothing. Asking the pool before
each reading and sharing what has been read automatically — both modes are off by default,
you switch them on (`nysh share setup`).

### Can I move my research to another computer?

Yes. On the old machine close the Nyshporka window and run
`nysh workspace export <folder on a disk>`: the copy is verified file by file, and running it
again into the same folder copies only what changed. `--with-roots` adds scan folders kept
outside the workspace, `--with-data` adds reference packs and model weights for a machine
without internet. On the new machine install Nyshporka and run
`nysh workspace import <copy folder>`: the workspace is restored, scan folders move to their
new places, and the command lists what is left to do (reading engines, signing in to
Supriaha). The description of each file lives in that file's own folder, so a single file
can still be handed to a colleague as a plain folder copy.

## Updating and uninstalling { #onovlennia }

### How do I update?

Ask the assistant or run `nysh update --check` — the command will tell you whether there is
a newer version and which line to run to update on your particular machine. On Windows
the simplest way is to download the new installer and run it over the old one: your research,
models and reference lists stay in place. Otherwise — `nysh update` (close the
application first) or the “Update now” button on the “Updates” screen (the “Service” menu):
the console will close for a minute or two and open again, and if the update
fails, the previous version and the log stay. `nysh update` also updates the catalogue of
reference lists (churches, Roman Catholic parishes, grodzki books, fond inventories) — even when
there is no new version of the program; only the reference lists — `nysh catalog update`.

### What should I do after updating?

Run `nysh migrate` or ask the assistant to. Nyshporka will remind you itself:
after an update the commands print the line “Nyshporka updated … —
nysh migrate”. The migration updates the assistant's knowledge (outdated advice and skills) and
says what to do in your particular workspace. Usually that is `nysh models get` (new
models), `nysh skills install` (new skills) and `nysh text index` (rebuild the
search store when its format has changed). `nysh migrate --scan` looks for
outdated claims in the assistant's memory and notes.

### How do I keep track of updates?

By default Nyshporka does not remind you about new versions and does not go online by itself: that is what
the privacy policy promises. You can find out what has been released like this:

* the page [“What's new”](whats-new.md): what became possible with each version,
  in plain language; and the full technical
  [changelog](https://github.com/SERGIUSH-UA/nyshporka/blob/main/CHANGELOG.md);
* the “Updates” screen in the application: what is installed, what has been released, release notes,
  new reading models with a “Download” button, the “Check now” button;
* the bell at the top of the window: it lights up when a new version has been released or there are models
  you do not have yet. For this, switch on the check in “Settings → Network”:
  then once a day, while the console is open, pypi.org (the version number) and the
  Nyshporka website (the notes) are asked. Without it — only by the button.

### How do I uninstall Nyshporka?

`nysh uninstall` shows what will be removed, `nysh uninstall --yes --all` removes
everything, models included. On Windows you can also do it like any other program — “Programs and
Features”. **The working folder with your research is never removed.**

## When the search found nothing { #nichogo-ne-znaishlos }

An empty result is the most expensive answer in genealogy, because “not there” closes a
line of enquiry for a long time. Before you believe it, ask yourself (or the assistant) four things:

1. **Is the text readable?** Look at the file in the viewer. If it is solid noise,
   then an empty result is about the quality of the reading, not about whether the surname is there.
2. **How many folios were actually searched?** “Not found in 180 folios out of
   300” and “not found” are different answers.
3. **Does the search find what is definitely there?** Search for a surname you have already
   seen on a scan with your own eyes. If it is not found, the problem is the search.
4. **Were the right sources searched?** Ask the assistant for a plan: which sources
   have been read, how much each one covered and what comes next.

The assistant knows two more workarounds: searching for a family by **first names and patronymics**,
which the model mangles less than a long surname, and a **self-check** — whether
the search sees the folios where you have already written out the surname yourself.

## What is not there yet { #chogo-shche-nemaie }

Honestly, with nothing left out:

* **You bring the scans yourself** — there is no FamilySearch downloader and there will not be one.
* **Breaking records down into fields is done by the assistant at your expense.** Nyshporka prepares the folio and
  checks completeness, but does not break records down itself: a built-in paid service
  would spend your money without your say.
* **The page type** (register entry, cover, index) is determined by a person or
  the assistant — Nyshporka does not recognise it by itself.
* **Nothing may save a faded folio** — neither zoom nor a second reading.
  That part of the file is either re-photographed or accepted as incomplete.
* **The reading models are good on the material they learned from**; on other material
  bad text looks just as confident as good text.
* **Inventories are not available for all fonds** — only where the inventory is published on websites
  Nyshporka can read, or has already been collected in Supriaha (`nysh registry remote`
  shows which fonds are there).
* **The film index covers only Moldova.**

Technical details of the limits are in the [features reference](agents/features.md#mezhi-chogo-shche-nemaie).

## If something goes wrong

| what you see | what to do |
|---|---|
| “`nysh` command not found” | Close and reopen the assistant (Claude — fully, via the icon next to the clock) or the terminal window |
| “Windows protected your PC” | “More info” → “Run anyway”. To verify the file, use the `.sha256` in the [release](https://github.com/SERGIUSH-UA/nyshporka/releases/latest) |
| the installer finished with “code 1” | Look at the last lines of the output: most often an interrupted download, lack of space or an antivirus. More detail — [installation](install.md#yakshcho-shchos-ne-tak) |
| the application window is empty | An empty window always says what is missing. Most often the file has not been set up yet or the catalogue has not been built — ask the assistant |
| the assistant recommends a command that no longer exists, or writes about something outdated | The migration was not done after updating: `nysh migrate` ([what it is](#onovlennia)) |
| half the windows are missing | Parts of the application can be switched off: ⚙ → “Parts of the application”. The `catalog` set has no manuscript reading |
