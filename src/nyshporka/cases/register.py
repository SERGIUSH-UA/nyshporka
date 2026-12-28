"""🗂 Завести справу руками: «ця тека — ДАХмО 315-1-8433, метрична книга, 1858».

Досі опис справи міг з'явитись лише двома шляхами: з каталогу архіву або з
сайдкара, який писали скрипти дослідницького конвеєра. Для людини зі сканами на
диску це означало, що її тека лишається безіменною назавжди — бібліотека бачить
кадри, але не знає ні шифри, ні назви, ні років. А без шифри справа не має
ключа, тобто не має ні обліку прочитаного, ні місця в реєстрі, ні можливості
процитувати знахідку.

🔴 Опис пишеться В теку справи (`_source.json`), а не в окрему базу. Причина
конкретна: тека переїжджає між дисками, копіюється на резервний носій і
приїжджає до колеги — і опис мусить їхати з нею. Зовнішня база лишила б після
такого переїзду теку без імені, а базу з посиланням у нікуди.

🔴 Своє не затирається. Сайдкар, написаний завантажувачем архіву, несе
провенанс (звідки качали, коли, яким запитом); правка людини має його доповнити,
а не стерти — інакше перший же ручний коментар знищив би доказ походження.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from nyshporka import library as L
from nyshporka.cases import opys_numbering as ON
from nyshporka.core import casekey
from nyshporka.utils import text as T

SIDECAR = "_source.json"

#: «315-1-8433», «ДАХмО 315-1-8433», «ф.315 оп.1 спр.8433», «Ф. 211 Оп. 3 Д. 140»,
#: «ДАВіО Р-6129-24-5» (радянський фонд), «ЦДІАЛ 201-4б-15» (літера в описі).
#:
#: 🔴 Номер фонду й опису описують ЦЕГЛИНИ З `library`, а не власні шаблони. Цей
#: розбір і той, що шукає шифру в тексті, різні за призначенням — тут людський
#: запис із «ф./оп./спр.», там пошук у прозі, — і зводити їх в один не можна. А
#: от відповідь на питання «що таке номер фонду» мусить бути одна: доти кожен
#: ніс власну, і вони розійшлись — бібліотека навчилась читати «Р-6129», а
#: `nysh case` на тій самій шифрі казав «не розібрав».
#:
#: ⚠ Літерний префікс фонду захоплюється лише разом із ДЕФІСОМ, інакше хвіст
#: назви архіву («ДАВіО ») поїхав би в номер фонду.
#: Польські літери — бо сигнатура архіву буває з ними («APŁ» — Лодзь).
_REPO_LITERY = "[A-Za-zА-Яа-яІЇЄҐіїєґĄĆĘŁŃÓŚŹŻąćęłńóśźż']"
_SHIFRA_RE = re.compile(
    # ⚠ Негативний перегляд уперед відрізає ПОЗНАЧКИ ПОЛІВ. Дозволивши крапку
    # після назви архіву («ДАКО. 705-1-1»), ми заразом дозволили групі covered
    # проковтнути «ф.» — і «ф. 315-1-8433», форма, яку цей самий докстрінг
    # називає прийнятною, відповідала «архів «ф» невідомий», тобто радила
    # завести архів на ім'я «ф».
    # Позначки полів — спільні цеглини (`core.casekey`), ті самі, що в
    # `library.parse_address`, через яку справу резолвить і сервер Супряги.
    # 🔴 Скорочення архіву може мати дефіс («ANK-NS» — відділ краківського
    # архіву в Новому Сончі, заведений накладкою). Без дефіса в класі пошук
    # знаходив шифру з середини слова й відмовляв «архів «NS» невідомий», а
    # маніфест заливки їхав без архіву й номерів (відгук 12.11.2026). Дефіс —
    # лише МІЖ літерами: «Р-6129-24-5» архівом «Р» не стає, бо далі цифра.
    rf"(?:(?!{L.FIELD_LABEL_WORD}\.?\s)"
    rf"(?P<repo>{_REPO_LITERY}+(?:-{_REPO_LITERY}+)*)\.?\s+)?"
    rf"(?:{L.FOND_LABEL})?(?P<fond>{L.FOND_TOKEN})\s*[-–/\s]\s*"
    # Том опису з пробілами («оп. 18, т. 2, спр. 5», #85) — лише після позначки
    # «оп.» і перед позначкою справи: інакше «…-18 т. 2» після справи (том
    # СПРАВИ) читалось би як том опису.
    rf"(?:(?:{L.OPYS_LABEL})(?P<opys_vol>{casekey.OPYS_VOL_LOOSE})\s*,?\s*(?=(?:{L.SPR_LABEL}))"
    rf"|(?:{L.OPYS_LABEL})?(?P<opys>{L.OPYS_TOKEN}|_)\s*[-–/\s]\s*)"
    # Зв'язка з пробілами («687-1а-8 св. 38») — частина номера справи: без неї
    # пошук брав «8» і мовчки зливав різні книги зв'язок (відгук порталу №37).
    # Лише коли за нею кінець чи розділовий знак: «…-12 св. 40 мучеників» — назва.
    rf"(?:{L.SPR_LABEL})?(?P<spr>{L.SPR_ZV_LOOSE}(?=\s*(?:$|[,;.()—–-]))|[\w@]+)",
    re.IGNORECASE)

#: «св. 38» одразу після номера справи — можлива зв'язка (див. `casekey.SPR_TOKEN`).
_ZV_AFTER_RE = re.compile(r"^\s*,?\s*(?:св|sv)\.?\s*\d+", re.IGNORECASE)

#: Людські назви архівів → код репозиторію.
#:
#: 🔴 Свідомо НЕ літерал. Доти це була третя копія того самого переліку — і
#: розходилась вона з рештою не гіпотетично: `nysh case` не знав ДАЧО й ДАЧвО,
#: які `library` уже знала, тож той самий архів резолвився по-різному залежно
#: від того, якою командою заводили справу. Перелік один і живе в паку, звідки
#: його розширює й накладка користувача.
#: 🔴 Код зводиться до канонічного (`DAVO` → `DAVIO`), і це не косметика:
#: звідси він їде в `_source.json`, а звідти — у ключ справи. Один архів під
#: двома кодами роздвоює облік, і роздвоює тихо: половина вінницьких справ
#: лягла б під другий код, а «на диску» рахувалось би окремо для кожного.
def _repo_words() -> dict[str, str]:
    from nyshporka.archives.pack import active

    pk = active()
    return pk.canon_word_index()


def _repo_of_word(word: str) -> str:
    """Слово перед номерами → канонічний код архіву, або порожньо.

    Питає пак, а не власну копію словника: там живе і зведення мішаного письма
    («ДАКО» з латинською «K»), і знання про псевдоніми. Копія тут була б
    четвертою й розійшлась би першою.
    """
    from nyshporka.archives.pack import active

    pk = active()
    code = pk.resolve_code(word)
    return pk.canon_repo(code) if code else ""


class RegisterError(RuntimeError):
    """Справу не завести — з поясненням, чого бракує."""


@dataclass(frozen=True)
class Shifra:
    repo: str
    fond: str
    opys: str
    spr: str

    def as_text(self) -> str:
        """Шифра, як її пише ЛЮДИНА: скороченням архіву, а не нашим кодом.

        🔴 Цей рядок їде в `_source.json`, тобто в теку, яка переїжджає між
        дисками й потрапляє до колег. `DAHMO 315-1-8433` там означало б, що
        паспорт справи навчає писати шифру кодом, якого не існує в жодному
        архівному описі, — і далі цією ж формою людина підпише виписку. Той
        самий різновид витоку, що й `DAVO` замість «ДАВіО» в переліках.
        ⚠ Розбір від цього не страждає: `parse_shifra` приймає і код, і
        скорочення, і псевдоніми.
        """
        from nyshporka.archives.pack import active

        return f"{active().repo_label(self.repo)} {self.fond}-{self.opys}-{self.spr}"

    # ⚠ Тут була властивість `key`, і вона складала ключ сама: `repo/fond/spr`,
    # без опису й завжди. Для фондів, де опис входить у ключ, це схлопувало
    # «211-1-140» (с. Парково) і «211-3-140» (Кишинівський собор) в одну
    # адресу — тобто аркуші однієї книги мовчки дописувались би в іншу.
    # Викликачів вона не мала жодного, тож була зарядженою міною, а не вадою:
    # ключ у пакеті складає лише `library._mk_key`, який знає про описи.
    # Форматні ворота (`tests/test_case_key_builder.py`) її не бачили — `self.`
    # у f-рядку не підпадав під їхню регулярку.


def _no_repo_why(raw: str, word: str) -> str:
    """Чому архів не впізнано — з НАЗВАНОЮ причиною, а не описом стану.

    🔴 Доти повідомлення радило дві речі, і обидві були нездійсненні: «додайте
    назву» там, де назва вже стояла, і «вкажіть окремо» — про параметр, якого
    не було ні у формі, ні в схемі операції, ні в CLI. А головне, воно не
    називало справжню причину: мішане письмо на екрані не видно, тож людина
    читала відмову впізнати рівно те слово, яке щойно ввела правильно.
    """
    from nyshporka.utils import text as T

    if not word:
        return (f"з «{raw}» не видно архіву: перед номерами немає його назви. "
                f"Приклад: «ДАХмО 315-1-8433». Архів можна й вибрати окремим "
                f"полем — тоді шифра лишається як є.")
    from nyshporka.archives.pack import active

    pk = active()
    kandydaty = pk.neodnoznachni(word)
    if kandydaty:
        # Голе скорочення двох областей: «додайте свій архів» тут була б порада
        # завести вигаданий третій (так 25.11.2026 з'явився «DADO»).
        return (f"«{word}» — так скорочують кілька архівів: "
                + " або ".join(f"{pk.repo_label(c)} ({pk.repositories[c].name or c})"
                               for c in kandydaty)
                + ". Напишіть шифру з потрібним скороченням — області розрізняє "
                  "мала літера всередині.")
    why = (f"архів «{word}» невідомий. Виберіть його зі списку — або додайте, "
           f"якщо вашого архіву там немає: назв архівів застосунок сам не "
           f"вигадує, інакше та сама шифра в двох архівах злиється в одну "
           f"справу.")
    # ⚠ Мішане письмо саме собою вже не причина відмови: зведення до кирилиці
    # пробується ДО цього тексту (`pack.resolve_code`). Якщо ми тут, слово
    # невідоме й у зведеному вигляді — але назвати підміну все одно варто, бо
    # вона могла зіпсувати саме ту літеру, якою слово відрізняється.
    if T.is_mixed_script(word):
        lat = ", ".join(T.latin_letters_in(word))
        why += (f" До того ж літери {lat} тут латинські, а решта кирилиця — на "
                f"екрані це не видно; наберіть назву одним письмом.")
    return why


#: Том після шифри: «… 2719 т. 3», «…, том 3», «… vol. 3» (відгук порталу №43).
_VOLUME_TAIL_RE = re.compile(r"^\s*[,;]?\s*(?:т\.|том|vol\.?|tom)\s*(\d{1,3})(?!\d)",
                             re.IGNORECASE)
#: Справа «т», «ч», «vol» — недорозібраний том опису («оп.18 т.2 спр.5», «vol. 2», «т. II»).
_VOL_WORD = r"(?:том|tom|vol|част(?:ина|ь)?|т|ч|t)"
_VOL_WORD_RE = re.compile(_VOL_WORD, re.IGNORECASE)
_VOL_NUMBER_RE = re.compile(r"\s*\.?\s*(?:\d|[IVXІХ]+\b)", re.IGNORECASE)
#: «Р-7720-18-т2-5»: том окремим відрізком, а за ним справа.
_VOL_PIECE_RE = re.compile(rf"{_VOL_WORD}\d+", re.IGNORECASE)
#: «ч. 2» після номера справи — частина, якої розбір не розуміє (#85).
_PART_TAIL_RE = re.compile(r"^\s*[,;]?\s*(?:ч\.|част\.|частина)\s*\d", re.IGNORECASE)
#: «-N» одразу після номера справи, що не є діапазоном («2719-3»).
_DASH_TAIL_RE = re.compile(r"^\s*[-–]\s*(\d+)(?![\d-])")


def volume_of_shifra(text: str) -> int | None:
    """Номер тому, дописаний після шифри («ДАХмО 226-79-2719 т. 3»); немає — None."""
    raw = T.strip_invisible(text or "").strip()
    m = _SHIFRA_RE.search(raw)
    if not m:
        return None
    v = _VOLUME_TAIL_RE.match(raw[m.end():])
    return int(v.group(1)) if v else None


def parse_shifra(text: str, *, repo_hint: str = "", typed: bool = False) -> Shifra:
    """Людський запис шифри → розібрана шифра, або зрозуміла відмова.

    Приймає всі форми, якими люди справді пишуть: «315-1-8433»,
    «ДАХмО 315-1-8433», «ф.315 оп.1 спр.8433», «Ф. 211 Оп. 3 Д. 140».

    `typed` — шифру справи щойно вписує людина (`nysh case`, частина в `cases
    split`, `--shifra` у `cases join`). Лише тут питається позначка нумерації
    опису (`opys_numbering`) і відмовляє «ч. N» після номера справи.

    🔴 Без `typed` шифра читається, як написана: вона вже є в паспорті, у пулі чи в
    запиті, тож ключ у неї є. Доти відмова стояла за замовчуванням, і людина без
    позначки не могла взяти з Супряги справу «ДАСО Р-7720-18т2-5» — `share pull`
    відповідав, що такої немає.
    """
    # 🔴 Невидиме знімається ДО регулярки, а не діагностується після неї.
    # Символ нульової ширини не входить у клас літер, тож група `repo` просто
    # не збиралась, і відмова казала «перед номерами немає назви архіву» під
    # написом, де назва стоїть. Копіювання з вебсторінки приносить такі символи
    # регулярно, а на вигляд рядка вони не впливають узагалі.
    raw = T.strip_invisible(text or "").strip()
    if not raw:
        raise RegisterError(
            "шифра порожня. Це не формальність: без неї справа не має ключа, "
            "тобто ні обліку прочитаного, ні місця в реєстрі, ні можливості "
            "послатись на знахідку. Приклад: «ДАХмО 315-1-8433».")
    m = _SHIFRA_RE.search(raw)
    if not m:
        raise RegisterError(
            f"шифру «{raw}» не розібрано. Підходить: «ДАХмО 315-1-8433», "
            f"«315-1-8433», «ф.315 оп.1 спр.8433», «Ф. 211 Оп. 3 Д. 140»; "
            f"опис невідомий — «ДАЧкО 931-_-40».")
    if casekey.glued_word(m.group("spr")):
        # «ДАХмО 227-1-261Справа про…» — номер злитий зі словом назви. Взяти
        # його ключем означало б завести справу `261sprava`, якої немає.
        raise RegisterError(
            f"після номера справи йде слово: «{m.group('spr')}». Відокремте шифру "
            f"від назви пробілом (напр. «… 261 Справа про …»). Літерний індекс "
            f"справи — одна літера: «ДАХмО 230-1-2а».")
    if not casekey.split_zv(casekey.norm_part(m.group("spr")))[1] and _ZV_AFTER_RE.match(raw[m.end():]):
        # «687-1а-8 св. 38 Ревизские…»: зв'язка це чи назва («св. 40 мучеників»),
        # з рядка не видно, а вгадана справа «8» злила б книги різних зв'язок.
        raise RegisterError(
            f"після номера справи «{m.group('spr')}» стоїть «св.» з числом, а далі текст. "
            f"Якщо це зв'язка, напишіть її злито: «{m.group('spr')}св<номер>» "
            f"(«ГААО 687-1а-8св38»); якщо назва — відокремте шифру від назви.")
    dash = _DASH_TAIL_RE.match(raw[m.end():])
    if dash and m.group("spr").isdigit() and int(dash.group(1)) <= int(m.group("spr")):
        # 🔴 «226-79-2719-3» доти мовчки ставало справою 2719: хвіст губився, і
        # том 3 лягав у ключ тому 1 (відгук порталу №43). Діапазон справ
        # («592-25-926-929») сюди не йде: там друге число більше.
        n = dash.group(1)
        raise RegisterError(
            f"після номера справи «{m.group('spr')}» стоїть «-{n}» — це не діапазон "
            f"справ. Якщо це том, напишіть «… {m.group('spr')} т. {n}»: томи однієї "
            f"справи — одна справа, і їх кладуть в одну теку. Якщо це інша справа — "
            f"шифру без хвоста.")
    word = (m.group("repo") or "").strip()
    repo = _repo_of_word(word) or _repo_of_word(repo_hint)
    if not repo:
        raise RegisterError(_no_repo_why(raw, word))
    # 🔴 Фонд зводиться до канону ТІЄЮ САМОЮ функцією, що й у бібліотеці:
    # «Р-6129» кирилицею і «R-6129» латинкою — один фонд. Інакше та сама справа
    # заходила б у облік двома ключами залежно від того, яким письмом її набрали.
    spr = str(m.group("spr")).lstrip("0") or "0"
    if casekey.split_zv(casekey.norm_part(spr))[1]:
        # Зв'язку — злито й кирилицею («8св38»): шифра їде в паспорт, а розбір
        # прози (`library._SHIFRA_RE`) із «8 св. 38» узяв би справу «8».
        spr = casekey.show_part(casekey.norm_part(spr))
    if ((_VOL_WORD_RE.fullmatch(m.group("spr")) and _VOL_NUMBER_RE.match(raw[m.end():]))
            or (_VOL_PIECE_RE.fullmatch(m.group("spr")) and re.match(r"\s*[-–/]\s*\d", raw[m.end():]))):
        # «оп.18 т.2 спр.5», не розкладене на том опису, доти давало справу «т»,
        # а «2» і «спр.5» зникали (#85). Справи «т» чи «ч» не буває.
        raise RegisterError(
            f"у шифрі «{raw}» після номера опису стоїть «{m.group('spr')}», і "
            f"розібрати її не вдалося. Том опису пишіть «ф.Р-7720 оп.18 т.2 спр.5» "
            f"або злито — «Р-7720-18т2-5».")
    if typed and _PART_TAIL_RE.match(raw[m.end():]):
        # «… спр.18 ч.2» доти мовчки ставало справою 18: частина зникала, і друга
        # книга лягала в ключ першої. Чи це том справи, чи том опису, з рядка
        # не видно — вирішує людина.
        raise RegisterError(
            f"після номера справи «{m.group('spr')}» стоїть «ч.» з числом. Частини справи — "
            f"одна справа з однією шифрою: напишіть її без «ч.», а кадри частин зведіть "
            f"`nysh cases join`. Якщо це том опису, у якому справи нумеруються наново, він "
            f"пишеться після опису: «оп. 18, т. N, спр. {m.group('spr')}».")
    fond = str(L._norm_fond(m.group("fond")))
    opys_raw = m.group("opys") or m.group("opys_vol") or ""
    try:
        opys = (ON.apply(repo, fond, opys_raw, shown=raw) if typed
                else ON.as_written(opys_raw))
    except ON.OpysNumberingError as exc:
        raise RegisterError(str(exc)) from None
    return Shifra(repo=repo, fond=fond, opys=opys, spr=spr)


def _ta_sama(shifra: str, stara: str, repo_hint: str = "") -> bool:
    """Чи шифра — та, що вже в паспорті. «… ч. 2» після номера справи — завжди нова."""
    raw = T.strip_invisible(shifra or "").strip()
    m = _SHIFRA_RE.search(raw)
    if not stara or m is None or _PART_TAIL_RE.match(raw[m.end():]):
        return False
    try:
        return parse_shifra(raw, repo_hint=repo_hint) == parse_shifra(stara, repo_hint=repo_hint)
    except RegisterError:
        return False


def read_sidecar(case_dir: Path, *, strict: bool = False) -> dict[str, Any]:
    """Наявний опис теки — або порожньо. Помилка читання = порожньо, не виняток.

    Кадри в підтеці `pages/` (так кладе `cases take` з ARCHIUM) — опис лежить
    на рівень вище, поруч із нею.

    `strict` — для того, хто за прочитаним ПИШЕ паспорт (`describe`): наявний,
    але побитий сайдкар — `RegisterError` з назвою файла. Без цього битий
    `_source.json` мовчки пропускався, і новий паспорт лягав поверх нього з
    самих аргументів команди: DGS, походження й `private` зникали
    (рецензія 13.12.2026, B1). Читачі без запису лишаються терплячими, а файл
    називає реєстр (`unreadable`).
    """
    d = Path(case_dir)
    dirs = [d, d.parent] if d.name == "pages" else [d]
    for f in (x / name for x in dirs for name in (SIDECAR, "meta.json")):
        if not f.is_file():
            continue
        try:
            raw = f.read_text(encoding="utf-8")
            if not raw.strip():
                # Порожній файл = паспорта немає (як `utils.atomic.read_json`):
                # втрачати нічого, тож `describe` пише паспорт, а не відмовляє.
                continue
            data = json.loads(raw)
        except (OSError, ValueError) as exc:
            if strict:
                raise RegisterError(_corrupt_reason(f, exc)) from None
            continue
        if isinstance(data, dict):
            return data
        if strict:
            raise RegisterError(_corrupt_reason(f, "у корені не об'єкт"))
    return {}


def _corrupt_reason(f: Path, why: object) -> str:
    return (f"паспорт {f} не читається ({why}), тож поверх нього нічого не пишу. "
            f"Полагодьте файл руками (або поверніть з копії) і повторіть команду; "
            f"видалити його — значить втратити шифру, DGS і позначку private")


def passport_refusal(exc: Any) -> str:
    """Відмова на побитому паспорті (`CorruptFileError`) — однаковими словами
    для `nysh case`, розкладки й склейки: полагодити, а не відсунути вбік."""
    return _corrupt_reason(exc.path, getattr(exc, "why", exc))


def case_path(case_dir: str | Path) -> Path:
    """Тека справи як абсолютний шлях.

    🔴 Реєстр справ зберігає шляхи відносними до простору — щоб простір можна
    було перенести на інший диск чи віддати колезі. Через це `Path(...)` від
    такого рядка резолвиться від поточної теки процесу, а вона в демона й у
    командному рядку різна: та сама справа, натиснута кнопкою, «зникала» б, а
    з-під `cd` у корені простору знаходилась. Тому відносний шлях завжди
    добудовується коренем простору, і лише абсолютний береться як є.
    """
    import os

    p = Path(case_dir).expanduser()
    if not p.is_absolute():
        from nyshporka.core.workspace import workspace

        p = workspace().hub / p
    # 🔴 `abspath`, а не `resolve()`: той розкриває junction, і тека
    # `data/raw/bev_pdh/spr-1` ставала `D:\архів\…` — «поза простором», хоча
    # бібліотека її бачить (див. `library._junctions`).
    return Path(os.path.abspath(p))


def reachable(case_dir: Path) -> bool:
    """Чи побачить цю теку збірка бібліотеки.

    🔴 Сканується лише `<простір>/data/raw` (та оголошені корені справ). Тека
    на робочому столі чи на флешці лишається невидимою — а саме туди й показує
    людина, яка щойно поставила застосунок.

    Питання не косметичне: без нього заведення справи проходило з ✅, опис
    писався в теку — і на цьому все закінчувалось. Реєстр лишався порожній,
    облік прочитаного не мав куди лягти, пошук нічого не знаходив, вивантаження
    відмовляло. Кожен наступний крок падав з окремої причини, і жодна з них не
    називала справжню.
    """
    import os

    from nyshporka.core.workspace import workspace

    for root in workspace().case_roots():
        try:
            # без `resolve()` з тієї самої причини, що й у `case_path`
            Path(os.path.abspath(case_dir)).relative_to(os.path.abspath(root))
        except ValueError:
            continue
        return True
    return False


def key_mismatch(case_dir: Path, sidecar: dict[str, Any]) -> str:
    """Порожньо, якщо бібліотека дасть теці ключ паспорта; інакше — пояснення.

    🔴 Ключ справи бібліотека складає з ІМЕНІ теки й лише тоді, коли ім'я
    мовчить, питає паспорт. Тож паспорт і ключ можуть розійтись: тека
    `скани/ДАХмО 315-1-8433` лягала під `СКАНИ/315/8433`, а реєстрація, яка
    щойно записала поруч «ДАХмО», відповідала `ok` без жодного слова (issue #19).
    Облік прочитаних аркушів ляже за ключем, тож розбіжність треба назвати
    одразу, а не тоді, коли облік на старому ключі виявиться порожнім.
    """
    import os

    from nyshporka.core.workspace import workspace

    if not sidecar.get("shifra"):
        return ""
    want = L._mk_key(sidecar.get("repo"), sidecar.get("fond"), sidecar.get("spr"),
                     sidecar.get("opys"))
    if not want:
        return ""
    try:
        rel = Path(os.path.abspath(case_dir)).relative_to(
            os.path.abspath(workspace().hub)).as_posix()
    except ValueError:
        rel = Path(case_dir).as_posix()
    L._sidecar_case.cache_clear()       # паспорт щойно переписано
    parsed = L.parse_case_path(rel)
    ck = casekey.parse(want)
    if not parsed or ck is None:
        return ""
    repo, fond, opys, spr = parsed
    if (repo, fond, spr) == (ck.repo, ck.fond, ck.spr) and \
            (not opys or casekey.norm_opys(opys) == ck.opys):
        return ""
    got = L._mk_key(repo, fond, spr, opys or L.default_opys(repo, fond))
    return (f"бібліотека покладе теку під ключ «{got}» (зібраний з імені теки), "
            f"а паспорт каже «{want}» ({sidecar.get('shifra')}). Облік прочитаного "
            f"ляже за першим. Перейменуйте теку або перенесіть її в "
            f"`data/raw/<архів>_<фонд>/op<опис>-spr-<справа>`.")


def _rel_to_root(case_dir: Path) -> str:
    import os

    from nyshporka.core.workspace import workspace

    try:
        return Path(os.path.abspath(case_dir)).relative_to(
            os.path.abspath(workspace().hub)).as_posix()
    except ValueError:
        return Path(case_dir).as_posix()


#: Чим людина каже «зітри це поле».
#:
#: 🔴 Порожнє поле лишає попереднє значення — і це правильно: правка одного
#: заголовка не має стирати роки, які хтось уже уточнив. Але зворотної дії не
#: було ЖОДНОЇ: помилково введена назва чи рік лишались назавжди, а підказка у
#: формі чесно радила «стерти опис можна лише правкою файлу `_source.json` у
#: теці» — тобто єдиний вихід із застосунку вів у текстовий редактор.
#: ⚠ Тире, а не порожній рядок: порожнє поле означає «не чіпай» і мусить далі
#: означати саме це, інакше кожне збереження форми стирало б усе, чого людина
#: не переписала.
ERASE = ("-", "—", "–")


def _erase(val: object) -> bool:
    """Чи це прохання стерти поле, а не нове значення."""
    return isinstance(val, str) and val.strip() in ERASE


def _no_dir_reason(case_dir: str | Path, resolved: Path) -> str:
    """Чому теки немає — і чи людина взагалі теку називала.

    🔴 «теки немає: <поточна тека>/ДАХмО 315-1-8433» — відповідь про стан
    диска, якого не існує: команда мовчки склеїла ШИФРУ з поточною текою і
    видала результат за факт. Ціна заміряна на живому читачі — побачивши той
    рядок, він спитав, чому тека архіву лежить не на місці; насправді матеріал
    лежав рівно там, де мав, а шлях вигадала команда.

    🔴 Резолвити адресу в теку автоматично не можна: `describe` ПИШЕ
    `_source.json`, і помилка на один номер видала б паспорт чужій теці —
    найдорожчий рід помилки в обліку. Тому шлях приходить очима, а команда
    лише називає той, що знає.
    """
    from nyshporka.library import find_by_address, parse_address

    addr = parse_address(str(case_dir))
    if addr is None:
        return f"теки немає: {resolved}"
    where = ""
    try:
        found = find_by_address(addr)
    except Exception:      # бібліотека не зібрана — підказка не критична
        found = []
    if len(found) == 1 and found[0].get("path"):
        where = (f" На диску вона лежить у «{found[0]['path']}» — описуйте цю теку: "
                 f"nysh case \"{found[0]['path']}\" --shifra \"{addr.as_text()}\".")
    return (f"«{case_dir}» — це адреса справи, а не тека зі сканами. "
            f"`nysh case` описує ТЕКУ: перший аргумент — шлях до неї, а шифра "
            f"йде в --shifra.{where} Що вже відомо про справу за цією адресою — "
            f"nysh pages status \"{case_dir}\".")


#: DGS FamilySearch — рівно стільки цифр, із нулями попереду (`007816443`).
DGS_DIGITS = 9


def dgs_why(dgs: str) -> str:
    """Чому це не DGS FamilySearch (порожньо — номер годиться).

    🔴 Коротке число нулями само не доповнюється: сім цифр має і DGS без нулів, і
    номер мікрофільму, а доповнений мікрофільм — це вже чужа група зображень, і пул
    склеїв би за ним дві різні зйомки. Котре з двох — знає людина, що його вписує.
    """
    if not dgs.isdigit():
        return (f"«{dgs}» не номер групи зображень FamilySearch: потрібні лише цифри "
                f"(DGS, з адреси …/film/<номер>). Номер мікрофільму — це `--film`.")
    if len(dgs) == DGS_DIGITS:
        return ""
    pad = (f" Якщо це DGS без початкових нулів — передайте `{dgs.zfill(DGS_DIGITS)}`."
           if len(dgs) < DGS_DIGITS else "")
    return (f"«{dgs}» не {DGS_DIGITS}-значний DGS FamilySearch.{pad} "
            f"Номер мікрофільму — це `--film`.")


def describe(case_dir: str | Path, *, shifra: str = "", title: str = "",
             doc_type: str = "", year_from: int | str | None = None,
             year_to: int | str | None = None, place: str = "", note: str = "",
             repo_hint: str = "", film: str = "", dgs: str = "",
             one_case: bool = False, private: bool | None = None,
             typed: bool = False) -> dict[str, Any]:
    """Записати або доповнити опис справи в її теці. Повертає готовий сайдкар.

    Порожнє поле не затирає наявне: правка одного заголовка не має стирати
    роки, які хтось уже уточнив. А щоб СТЕРТИ поле — тире («-»): доти зворотної
    дії не було зовсім, і помилково введена назва лишалась назавжди.

    🔴 `film` робить виразимим стан «матеріал є, шифра ще ні». Він трапляється
    щоразу, коли справу знайдено за селом у дзеркалі плівок: номер плівки
    відомий, а фонд і опис — ще ні. Доти вибір був недобрий: вигадати шифру (і
    потім розгрібати неправду в обліку) або відкласти роботу. Тепер тека
    описується тим, що про неї справді відомо.

    ⚠ Ключа справи цей стан НЕ отримує, і це навмисно. Провізорний ключ виглядав
    би як архівна шифра, розтікся б по обліку сторінок, реєстру й меті прогонів
    — а в мить, коли шифра встановиться, усе це довелось би переносити. Тут же
    достатньо вписати шифру в цей самий паспорт: наступний `cases build`
    перекладе теку на нормальний ключ сам, і переносити нема чого.

    `private` — позначка «нікуди з машини» (`cases.privacy`): `True` ставить,
    `False` знімає, `None` лишає як є. Новий паспорт у проєкті з
    `private_default = true` (замовлення) позначається сам.
    """
    d = case_path(case_dir)
    if not d.is_dir():
        raise RegisterError(_no_dir_reason(case_dir, d))

    old = read_sidecar(d, strict=True)
    sh: Shifra | None = None
    # Шифра, що вже стоїть у паспорті, не «щойно вписана»: форма вікна надсилає її з кожною
    # правкою назви чи років, а позначку нумерації тому тоді вже не питають (#85).
    if typed and shifra and _ta_sama(shifra, str(old.get("shifra") or ""), repo_hint):
        typed = False
    if shifra:
        sh = parse_shifra(shifra, repo_hint=repo_hint, typed=typed)
    elif old.get("shifra"):
        sh = parse_shifra(str(old["shifra"]), repo_hint=repo_hint)
    film = " ".join((film or "").split())
    dgs = " ".join((dgs or "").split())
    if (dgs and not _erase(dgs) and dgs != str(old.get("dgs") or "")
            and (why := dgs_why(dgs))):
        raise RegisterError(why)
    if sh is None and not (film or old.get("film")):
        raise RegisterError(
            "у теці ще немає опису, тож потрібна шифра: саме вона робить теку "
            "справою, а не купою файлів. Якщо шифру ще не встановлено, назвіть "
            "плівку — `--film <номер>`: тоді тека опишеться тим, що про неї "
            "відомо, і не вигадуватиме шифри.")

    out: dict[str, Any] = dict(old)
    if film:
        out["film"] = film
    # 🔴 DGS і номер мікрофільму — різні числа FamilySearch, і в паспорті вони
    # окремими полями: за DGS пул склеює зйомки однієї книги, і номер плівки,
    # записаний на його місце, приписав би теці чужу зйомку.
    if _erase(dgs):
        out.pop("dgs", None)
    elif dgs:
        out["dgs"] = dgs
    if sh is None:
        # Стан заявлений, а не пропущений: без цього поля наступна сесія читає
        # теку без шифри як «забули описати» й описує її навмання.
        out["unidentified"] = True
        out.pop("shifra", None)
    else:
        out.pop("unidentified", None)
        out["shifra"] = sh.as_text()
        out["repo"] = sh.repo
        out["fond"] = sh.fond
        out["opys"] = sh.opys
        out["spr"] = sh.spr
        if shifra:
            # 🔴 «592-25-926-929» зводиться до шифри першої справи, і хвіст
            # діапазону доти просто зникав: тека чотирьох справ ставала
            # справою 926 без жодного сліду. Тепер він лягає окремим полем.
            from nyshporka.cases import span as SP

            got = SP.in_shifra(T.strip_invisible(shifra))
            if got is not None and not one_case:
                out[SP.SPR_TO] = str(got.spr_to)
            else:
                out.pop(SP.SPR_TO, None)
            # Том — окремим полем, а не частиною ключа: томи однієї справи ділять
            # ключ і лежать в одній теці (`cases take`, кілька PDF нумеруються
            # наскрізно). Доти «т. 3» просто зникав (відгук порталу №43).
            vol = volume_of_shifra(shifra)
            if vol is not None:
                out["volumes"] = sorted({*[int(v) for v in out.get("volumes") or []
                                           if str(v).isdigit()], vol})
    if one_case:
        from nyshporka.cases import span as SP

        out[SP.ONE_CASE] = True
        out.pop(SP.SPR_TO, None)
    for key, val in (("title", title), ("doc_type", doc_type), ("place", place),
                     ("note", note)):
        if _erase(val):
            out.pop(key, None)
        elif val:
            out[key] = val
    for key, year in (("year_from", year_from), ("year_to", year_to)):
        if _erase(year):
            out.pop(key, None)
        elif year is not None and str(year).strip():
            try:
                out[key] = int(str(year).strip())
            except ValueError:
                raise RegisterError(
                    f"«{year}» не рік. Потрібне число (1858) або тире, щоб "
                    f"стерти.") from None
    # 🔴 Слід ручної правки лишається назавжди. Опис, узятий із каталогу архіву,
    # і опис, набраний людиною, мають різну вагу — і не розрізнити їх пізніше
    # означає не знати, чому назва саме така.
    out["desc_source"] = "hand" if not old else out.get("desc_source", "hand")
    out["edited_by_hand"] = True
    from nyshporka.cases import privacy

    if private is None and not old:
        private = privacy.project_default() or None
    if private:
        out[privacy.FIELD] = True
    elif private is False:
        out.pop(privacy.FIELD, None)

    # 🔴 Не спільний `_source.json.tmp` і не голий `replace`: дві паралельні
    # `nysh case` (сесія й агент) перетирали tmp одна одній, а на Windows заміна
    # падала PermissionError, поки паспорт читав в'ювер (рецензія 13.12.2026, B7).
    from nyshporka.utils.atomic import atomic_write_text

    atomic_write_text(d / SIDECAR, json.dumps(out, ensure_ascii=False, indent=1))
    _passport_changed()
    if any((old or {}).get(k) != out.get(k) for k in _OWNER_FIELDS):
        _owners_touch(d, "nysh case")
    return out


#: Поля паспорта, від яких залежить облік власників кадрів (`cases.owners`):
#: ідентичність котушки, шифра (ключ склейки) і заяви.
_OWNER_FIELDS = ("dgs", "film", "fetched_ref", "shifra", "split_from", "join_from",
                 "joined_into", "split_into", "joined_parts", "spr_to", "film_shift")


def _owners_touch(d: Path, why: str) -> None:
    """Нова епоха власників для однієї теки (журнал індексу, без обходу)."""
    try:
        from nyshporka.cases import owners as OW

        OW.touch(why, folders=[d])
    except Exception:  # облік власників не умова опису справи
        pass


def _passport_changed() -> None:
    """Паспорт переписано: розбір паспортів кешується на процес, і застосунок
    інакше збирав би бібліотеку за паспортом, яким той був (опис, виправлений
    тут, у ключ справи не потрапляв)."""
    from nyshporka import library as L

    L._sidecar_case.cache_clear()
    L._sidecar_village.cache_clear()


def forget(case_dir: str | Path) -> bool:
    """Прибрати ручний опис. Повертає True, якщо було що прибирати.

    ⚠ Прибирає рівно сайдкар, нічого більше: скани й прочитане лишаються. Без
    опису тека просто повертається в стан «матеріал без шифри».
    """
    f = case_path(case_dir) / SIDECAR
    if not f.is_file():
        return False
    f.unlink()
    _passport_changed()
    _owners_touch(f.parent, "register.forget")
    return True
