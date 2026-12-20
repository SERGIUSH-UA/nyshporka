"""🏛 Пак архівів — знання про фонди як дані.

Правила, які залежать від конкретного архіву чи фонду, довго жили словниками в
коді: скорочення архіву, опис за замовчуванням для сканованих тек, фонди де
опис обов'язково входить у ключ справи, губернія за визначенням фонду, теки що
справами не є. Наслідок — новий архів можна було додати лише правкою коду, і
чужий дослідник із власним фондом упирався в це першим.

Основа — `data/archives.yaml`. Підписане доповнення з новими установами
читається локально перед накладками користувача. Мережевих запитів тут немає.

🔴 Що не переїхало в дані й чому. Розбір конкретних каталогів (TSV краулу
ARCHIUM, курованих `CATALOG.md`, покажчика опису ф.315) лишається кодом: це
формат, а не знання. У пак іде декларація «такий каталог існує й лежить отут»,
а як його читати — вирішує парсер. Спроба описати ще й формат перетворила б
YAML на мову програмування.

Пак розширюваний: користувач може підкласти свій файл поверх вбудованого
(`NYSHPORKA_ARCHIVES_PACK` або `<простір>/config/archives.yaml`), і його записи
переб'ють вбудовані по ключу. Саме так додається архів, якого ми не знаємо.
"""
from __future__ import annotations

import contextlib
import json
import os
import re
from collections.abc import Iterator
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

from nyshporka.utils import text as T


def _norm_word(word: str | None) -> str:
    """Написання архіву → ключ словника. Одна функція на індекс і на запит.

    🔴 Саме одна: доти індекс будувався `casefold()`, а запит —
    `strip().rstrip(".").casefold()`, тож два боки порівняння готувались
    по-різному, і розбіжність жила б доти, доки хтось не набере крапку.
    Невидимі символи знімаються тут-таки: копіювання з вебсторінки приносить
    їх регулярно, а на вигляд слова вони не впливають узагалі.
    """
    return T.strip_invisible(str(word or "")).strip().rstrip(".").casefold()


#: Вбудований пак — їде разом із кодом.
BUILTIN = Path(__file__).resolve().parent / "data" / "archives.yaml"
#: Ескейп-хетч: шлях до власного паку.
ENV_PACK = "NYSHPORKA_ARCHIVES_PACK"
#: Ім'я файлу, який шукається в конфігу робочого простору.
WORKSPACE_PACK = "archives.yaml"

#: Верхньорівневий блок архівів у накладці — у всіх написаннях, які YAML
#: дозволяє: `repositories:`, `repositories :`, `repositories:  # коментар`.
_REPOS_KEY = re.compile(r"^repositories\s*:\s*(#.*)?$")


@dataclass(frozen=True)
class Site:
    """Майданчик архіву: де саме лежить його переглядач.

    🔴 Адреса — знання про архів, а не формат, тому їй місце в паку. Рушій
    переглядача (`archium`) спільний для кількох архівів, а хости різні; доки
    хост був константою модуля, джерело вміло рівно один архів, і другий
    додавався тільки правкою коду.
    """

    engine: str                     # який парсер це читає: "archium"
    url: str
    source_id: str = ""             # id джерела; порожньо — рахується з коду архіву
    fond_groups: bool = True        # чи є в цього майданчика дерево груп фондів
    groups: tuple[tuple[str, str], ...] = ()   # (id, назва) — лише якщо є
    bundled: str = ""               # ім'я вкладеного зрізу каталогу, якщо він є
    #: Як з цим хостом говорити: `tls` — він ріже клієнта по TLS-відбитку
    #: (Akamai), тож потрібен `curl_cffi` (`nyshporka[cfshield]`). Порожньо —
    #: звичайний `httpx`. 🔴 Вказується явно: гадати «це Akamai» по кожній 403
    #: означало б вмикати обхід там, де 403 — справжня відмова.
    shield: str = ""
    #: Сторінка-каталог на хості (відносно `url`), якщо джерело читає її: `index5.html`.
    page: str = ""
    #: Інші хости того самого переглядача (голий IP, старе ім'я). Посилання на
    #: такий хост веде в це ж джерело, а не в тимчасовий майданчик. Без цього
    #: справа ДАКрО, скопійована з Качки як `185.250.20.62/file-viewer/…`, лягла
    #: б у теку з чужим id джерела.
    aliases: tuple[str, ...] = ()
    #: Чим розбирати сторінки сайту (`cases`): ім'я з `sitecases_parsers.CRAWLERS`.
    #: Рушій тут — не програма сайту, а сам сайт: кожен архів викладає справи
    #: по-своєму, тож розбір обирається явно, а не вгадується за хостом.
    parser: str = ""


@dataclass(frozen=True)
class Repository:
    code: str
    label: str
    name: str = ""
    country: str = ""
    note: str = ""
    #: Майданчики за рушієм переглядача.
    sites: dict[str, Site] = field(default_factory=dict)
    #: Як цей архів зветься в чужих системах. Списком, бо буває кілька написань:
    #: файли ДАВіО лежать на Commons і під «ДАВіО», і під «ДАВО», і пошук лише за
    #: одним написанням мовчки втрачає половину.
    codes: dict[str, tuple[str, ...]] = field(default_factory=dict)
    #: Як архів пишуть ЛЮДИ, коли набирають шифру: «ДАХмО», «ДАХмельнО»,
    #: «ЦДІАУК». Не те саме, що `codes` (там — чужі системи): сюди йдуть
    #: написання, які мусить прийняти розбір шифри, і саме звідси беруться
    #: словники розпізнавання. Сам код і `label` додаються самі, їх не дублювати.
    aliases: tuple[str, ...] = ()
    #: Код того самого архіву, під яким він теж трапляється в обліку.
    #: 🔴 Знання про це вже було — примітою для людини, — і саме тому «на диску»
    #: рахувалось лише за номером фонду: розділити архіви машина не вміла.
    #: Наслідок мовчазний в обидва боки: одеська справа ф.904 позначала наявною
    #: вінницьку, а десять вінницьких під другим кодом випали б із обліку, якби
    #: код звіряли строго.
    same_as: str = ""


@dataclass(frozen=True)
class OpysBound:
    """Останній номер справи в описі — знаменник покриття фонду.

    🔴 Саме число тут неповне без `basis`. «1515, звірено з офіційним переліком
    архіву» і «231, максимум того, що встигли транскрибувати» — різні за силою
    твердження: друге є нижньою оцінкою, тож покриття по ньому завищене й
    зростатиме лише вниз. Доки підстава жила в коментарі коду, обидві межі
    подавались однаково впевнено, і читач не мав як їх розрізнити.
    """

    opys: str
    last: int
    basis: str = ""      # official | guide | header | transcript | manual | ""
    note: str = ""

    @property
    def is_lower_estimate(self) -> bool:
        """Межа з транскрипції — покриття по ній завищене."""
        return self.basis in ("", "transcript")


@dataclass(frozen=True)
class Fond:
    repo: str
    fond: str
    name: str = ""
    guberniya: str = ""
    default_opys: str | None = None
    note: str = ""
    #: Межі описів — знання про конкретний фонд конкретного архіву, тому тут, а
    #: не в коді: номери фондів між архівами колізують, і ключ `(repo, fond)`
    #: знімає це за побудовою.
    opys_last: dict[str, OpysBound] = field(default_factory=dict)
    #: Од.зб. за офіційним путівником архіву — для звірки з розрахунком.
    guide_total: int | None = None
    #: Внутрішній номер фонду на сайті ARCHIUM і номери його описів.
    #:
    #: 🔴 Сайт архіву адресує фонд ВЛАСНИМ номером, не пов'язаним з архівним:
    #: ЦДІАК ф.224 значиться там фондом 198. Дізнатись його можна лише з адреси
    #: якоїсь справи цього фонду, тобто кожен користувач мусив шукати те саме
    #: число заново — при тому, що воно однакове для всіх і не є нашим знанням,
    #: а фактом про сайт. Тому воно тут, поруч із межами описів.
    #:
    #: ⚠ Знання про САЙТ, а не про архів: якщо переглядач перебудують, номери
    #: зміняться, і сайдкар простору (`archium_fond.json`) переб'є пак.
    archium_fond: str = ""
    archium_opys: dict[str, str] = field(default_factory=dict)

    @property
    def key(self) -> tuple[str, str]:
        return (self.repo, self.fond)


@dataclass(frozen=True)
class ArchivesPack:
    repositories: dict[str, Repository] = field(default_factory=dict)
    fonds: dict[tuple[str, str], Fond] = field(default_factory=dict)
    skip_slugs: frozenset[str] = frozenset()
    record_type_labels: dict[str, str] = field(default_factory=dict)
    sources: tuple[Path, ...] = ()
    conflicts: tuple[str, ...] = ()

    def sites(self, engine: str) -> tuple[tuple[str, Site], ...]:
        """Усі майданчики цього рушія: `(код архіву, майданчик)`."""
        return tuple((code, r.sites[engine]) for code, r in
                     sorted(self.repositories.items()) if engine in r.sites)

    def site(self, repo: str | None, engine: str) -> Site | None:
        r = self.repositories.get(str(repo or "").upper())
        return r.sites.get(engine) if r else None

    def opys_bounds(self, repo: str | None, fond: str | None) -> dict[str, OpysBound]:
        """Межі описів фонду. Порожньо — знаменника немає.

        🔴 І це не те саме, що «нуль». Покриття без знаменника не рахується
        взагалі: частка була б вигадана, а «0/0 · немає 0» читається як «усе на
        місці». Порожній словник тут мусить звучати як прогалина.
        """
        f = self.fonds.get((str(repo or "").upper(), str(fond or "")))
        return dict(f.opys_last) if f else {}

    def guide_total(self, repo: str | None, fond: str | None) -> int | None:
        f = self.fonds.get((str(repo or "").upper(), str(fond or "")))
        return f.guide_total if f else None

    def canon_repo(self, repo: str | None) -> str:
        """Код архіву, зведений до канонічного: `DAVO` → `DAVIO`.

        Невідомий код повертається як є — здогадуватись тут нема з чого, а
        порожній рядок зробив би з невідомого архіву «будь-який».
        """
        code = str(repo or "").upper()
        r = self.repositories.get(code)
        return r.same_as if r and r.same_as else code

    def same_archive(self, a: str | None, b: str | None) -> bool:
        """Чи це той самий архів, хай і під різними кодами."""
        return self.canon_repo(a) == self.canon_repo(b)

    def codes_for(self, repo: str | None, system: str) -> tuple[str, ...]:
        """Як архів зветься в чужій системі (`duck`, `commons`).

        Порожньо означає «не знаємо» — і це чесніше за здогад: код, вигаданий
        за нашим власним, дав би запит про архів, якого в тій системі немає, а
        нуль у відповідь читався б як «там нічого немає».
        """
        r = self.repositories.get(str(repo or "").upper())
        return r.codes.get(system, ()) if r else ()

    def repos_in(self, system: str) -> tuple[str, ...]:
        """Наші архіви, що мають код у чужій системі (`babynyar`, `duck`).

        ⚠ Це те, що ЗНАЄ пак, а не те, що накриває система: архів, чий код ще
        не вписали, сюди не потрапить. Читати як нижню межу покриття.
        """
        return tuple(code for code, r in sorted(self.repositories.items())
                     if r.codes.get(system))

    def repo_for_code(self, system: str, code: str) -> str:
        """Зворотне до `codes_for`: як НАШ архів зветься під чужим кодом.

        🔴 Потрібне тому, хто читає відповідь чужої системи. Покажчик повертає
        шифру «ДАХмО-230-1-2» власним кодом архіву, і без цього перекладу
        знахідка не склеюється з нашим фондом: той самий архів виглядав би
        двома різними, а «чи є цей фонд у нас» не мало б відповіді.

        Невідомий код повертається порожнім рядком — саме порожнім, а не самим
        кодом: чужий код, підставлений замість нашого, тихо створив би архів,
        якого в паку немає, і подальші звірки порівнювали б його сам із собою.
        """
        want = str(code or "").strip().casefold()
        if not want:
            return ""
        for our, r in sorted(self.repositories.items()):
            if any(want == str(c).strip().casefold()
                   for c in r.codes.get(system, ())):
                return our
        return ""

    # ── те, чим користується решта коду ──────────────────────────────────────
    def repo_label(self, repo: str | None) -> str:
        """Скорочення архіву; невідомий код повертається як є.

        Повертати код замість порожнього рядка тут принципово: у шифрі справи
        краще побачити «XYZ 315-1-8433», ніж « 315-1-8433» і гадати, чий він.
        """
        code = str(repo or "")
        r = self.repositories.get(code.upper())
        return r.label if r else code

    def repo_labels(self) -> dict[str, str]:
        """Усі архіви паку як `код → скорочення`.

        🔴 Єдиний склад архівів на застосунок. Доти скорочення жили ще й
        словником у `library`, і два читачі розійшлись мовчки: `nysh archive`
        показував голий код там, де бібліотека показувала «ДАЧкО».
        """
        return {code: r.label for code, r in self.repositories.items()}

    def resolve_code(self, word: str | None) -> str:
        """Як людина написала архів → наш код. Невідоме — порожньо.

        Приймає сам код (`dahmo`), скорочення (`ДАХмО`) і будь-яке написання зі
        списку `aliases`. Порожньо, а не здогад: вигаданий код тихо завів би
        архів, якого в паку немає, і подальші звірки порівнювали б його сам
        із собою.

        🔴 Мішане письмо приймається теж. «ДАКО» з латинською «K» на екрані не
        відрізнити від кириличного, а шифри копіюють із сайтів архівів і з
        Word — тож слово, яке людина ввела правильно, не знаходилось у
        словнику, і відмова цитувала його ж (звіт 29.08.2026: справа не
        заводилась узагалі). Зведення пробується ЛИШЕ після невдалого точного
        збігу й лише на мішаному слові: на чистій латинці воно зруйнувало б
        справжні латинські коди, які в словнику є самі по собі.
        """
        want = _norm_word(word)
        if not want:
            return ""
        idx = self.word_index()
        hit = idx.get(want, "")
        if hit or not T.is_mixed_script(want):
            return hit
        return idx.get(T.fold_homoglyphs(want), "")

    def word_index(self) -> dict[str, str]:
        """Кожне написання архіву → його код: сам код, мітка, псевдоніми.

        Потрібне тим, хто будує власний розпізнавач із паку, а не питає по
        одному слову: інакше перелік написань доводилось би тримати копією.
        """
        # 🔴 Пам'ять на сам пак, а не `lru_cache`: frozen-датаклас із полями-
        # словниками нехешований. Без пам'яті словник будувався на КОЖЕН розбір
        # шифри — 39 тис. разів за один перелік прогонів, 44 с із 111 (замір
        # 20.10.2026). Пак незмінний, а новий пак (інший штамп файлів) — інший
        # об'єкт, тож свіжість від цього не страждає. Віддається копія:
        # викликачі будують із неї свої словники й можуть її міняти.
        got = _WORD_INDEX.get(id(self))
        if got is None or got[0] is not self:
            out: dict[str, str] = {}
            for code, r in self.repositories.items():
                for word in (code, r.label, *r.aliases):
                    key = _norm_word(word)
                    if key:
                        out.setdefault(key, code)
            if len(_WORD_INDEX) > 8:
                _WORD_INDEX.clear()
            got = _WORD_INDEX[id(self)] = (self, out)
        return dict(got[1])

    def canon_word_index(self) -> dict[str, str]:
        """Кожне написання архіву → його КАНОНІЧНИЙ код (`canon_repo`).

        Один словник на пак для всіх, хто розбирає шифру (`library`,
        `cases.register`, сховище сторінок): кожен будував його сам на кожен
        виклик, і перелік прогонів платив за це десятки секунд (20.10.2026).
        """
        got = _CANON_INDEX.get(id(self))
        if got is None or got[0] is not self:
            out = {w: self.canon_repo(c) for w, c in self.word_index().items()}
            if len(_CANON_INDEX) > 8:
                _CANON_INDEX.clear()
            got = _CANON_INDEX[id(self)] = (self, out)
        return dict(got[1])

    def neodnoznachni(self, word: str | None) -> list[str]:
        """Голе скорочення, яким пишуть кілька архівів одразу → їхні коди.

        🔴 Обласні архіви, чиї області починаються з тієї самої літери, різнить
        мала літера В СЕРЕДИНІ скорочення (ДАДнО/ДАДоО, ДАЗкО/ДАЗпО). Без неї
        «ДАДО» однаково означає і Дніпропетровський, і Донецький. 25.11.2026
        автор завів собі в накладці архів «DADO» для Донецька, і 86 його справ
        жили окремим вигаданим архівом, поки сервер не переписав їх на DADOO.

        Тому невпізнане слово звіряється з голими скороченнями довідника:
        мітка без малих літер («ДАДнО» → «ДАДО») і її латинка («DADO»). Перелік
        обчислюється з довідника, а не пишеться руками: нова пара областей
        дістає підказку сама.

        Порожньо, коли слово пак упізнав: у «ДАХО», «ДАЧО», «ДАЛО», «ДАКО» є
        власний архів, а «ДАВО» — давнє написання Вінницького.
        """
        want = _norm_word(word)
        if not want or self.resolve_code(word):
            return []
        got = _HOLI_INDEX.get(id(self))
        if got is None or got[0] is not self:
            out: dict[str, list[str]] = {}
            for code, r in self.repositories.items():
                label = r.label or ""
                if not _KYRYLYTSIA.fullmatch(label):
                    continue
                hole = "".join(ch for ch in label if not ch.islower())
                if hole == label:
                    continue
                canon = self.canon_repo(code)
                for key in {_norm_word(hole), _norm_word(_latynka(hole))}:
                    if key and canon not in out.setdefault(key, []):
                        out[key].append(canon)
            if len(_HOLI_INDEX) > 8:
                _HOLI_INDEX.clear()
            got = _HOLI_INDEX[id(self)] = (self, out)
        return sorted(got[1].get(want, []))

    def default_opys(self, repo: str | None, fond: str | None) -> str | None:
        """Опис, який мають скановані теки фонду, коли їхнє ім'я його не несе."""
        f = self.fonds.get((str(repo or "").upper(), str(fond or "")))
        return f.default_opys if f else None

    def guberniya(self, repo: str | None, fond: str | None) -> str:
        """Губернія, задана самим фондом. Порожньо, якщо фонд не з відомих.

        Запасний варіант: розбір тексту опису сильніший і йде першим. Потрібно
        там, де поле місця порожнє за побудовою — напр. сповідки консисторії
        описані переліком сіл, і зріз «по губернії» без цього недораховує.
        """
        f = self.fonds.get((str(repo or "").upper(), str(fond or "")))
        return f.guberniya if f else ""

    def rtype_label(self, rtype: str | None) -> str:
        return self.record_type_labels.get(str(rtype or ""), str(rtype or ""))

    def is_skipped_slug(self, slug: str) -> bool:
        return slug in self.skip_slugs


# ── читання ──────────────────────────────────────────────────────────────────
def _merge(base: dict[str, Any], over: dict[str, Any]) -> dict[str, Any]:
    """Верхній пак перебиває нижній по ключу, а не заміщає секцію цілком.

    Інакше користувач, який додав один свій архів, мовчки втратив би всі
    вбудовані — і це виглядало б як «програма забула половину фондів».
    """
    out = dict(base)
    # 🔴 Репозиторії зливаються вглиб, а не цілим записом. Інакше людина, що
    # дописала архіву одну назву в чужій системі, мовчки втратила б його
    # майданчики — тобто той самий клас вади, від якого захищає злиття по
    # ключу, лише поверхом нижче.
    merged_repos = dict(base.get("repositories") or {})
    for code, body in (over.get("repositories") or {}).items():
        old_body = merged_repos.get(code) or {}
        add = body or {}
        new_body = dict(old_body, **add)
        for nested in ("sites", "codes"):
            was, now = old_body.get(nested) or {}, add.get(nested) or {}
            if was or now:
                new_body[nested] = {**was, **now}
        merged_repos[code] = new_body
    out["repositories"] = merged_repos
    out["record_type_labels"] = {**(base.get("record_type_labels") or {}),
                                 **(over.get("record_type_labels") or {})}
    # 🔴 Записи фонду зливаються вглиб, як і репозиторії. Доки в них була сама
    # губернія, ціна заміщення була низька; щойно туди їдуть знаменники
    # покриття, вона стає такою: дослідник, що дописав своєму фонду межу одного
    # опису, мовчки втрачає `default_opys` — і кожна сканована тека дістає чужий
    # опис у ключі справи.
    by_key = {(str(f.get("repo", "")).upper(), str(f.get("fond", ""))): f
              for f in (base.get("fonds") or [])}
    for f in over.get("fonds") or []:
        k = (str(f.get("repo", "")).upper(), str(f.get("fond", "")))
        was = by_key.get(k) or {}
        merged = dict(was, **f)
        # Межі описів — по номеру опису: додати одну межу можна, не
        # переписуючи решту.
        old_b, new_b = was.get("opys_last") or {}, f.get("opys_last") or {}
        if old_b or new_b:
            merged["opys_last"] = {**old_b, **new_b}
        by_key[k] = merged
    out["fonds"] = list(by_key.values())
    out["skip_slugs"] = sorted({*(base.get("skip_slugs") or []),
                                *(over.get("skip_slugs") or [])})
    return out


def _read(path: Path) -> dict[str, Any]:
    try:
        return yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError):
        return {}


def _overlay_paths() -> list[Path]:
    """Де шукати пак користувача, від найявнішого."""
    out: list[Path] = []
    env = os.environ.get(ENV_PACK)
    if env:
        out.append(Path(env))
    try:
        from nyshporka.core.workspace import workspace
        ws = workspace()
        # Пак Майстерні — спільний для всіх проєктів; проєкт може мати свій
        # поверх нього (найявніший — першим).
        with contextlib.suppress(Exception):  # чиста Майстерня: проєктного шару немає
            out.append(ws.config / WORKSPACE_PACK)
        out.append(ws.hub_config / WORKSPACE_PACK)
    except Exception:  # простір ще не визначено — це не привід падати
        pass
    # Корінь старого типу: шар проєкту й Майстерні — той самий файл.
    return [p for p in dict.fromkeys(out) if p.is_file()]


def _build(raw: dict[str, Any], sources: tuple[Path, ...]) -> ArchivesPack:
    repos = {}
    for code, body in (raw.get("repositories") or {}).items():
        b = body or {}
        sites = {}
        for engine, sb in (b.get("sites") or {}).items():
            sb = sb or {}
            sites[str(engine)] = Site(
                engine=str(engine), url=str(sb.get("url") or "").rstrip("/"),
                source_id=str(sb.get("source_id") or ""),
                fond_groups=bool(sb.get("fond_groups", True)),
                groups=tuple((str(g.get("id")), str(g.get("label") or ""))
                             for g in (sb.get("groups") or [])),
                bundled=str(sb.get("bundled") or ""),
                shield=str(sb.get("shield") or ""), page=str(sb.get("page") or ""),
                aliases=tuple(str(h).strip().lower() for h in (sb.get("aliases") or [])
                              if str(h).strip()),
                parser=str(sb.get("parser") or ""))
        codes = {}
        for system, val in (b.get("codes") or {}).items():
            listed = val if isinstance(val, list) else [val]
            codes[str(system)] = tuple(str(v) for v in listed if v)
        repos[str(code).upper()] = Repository(
            code=str(code).upper(), label=str(b.get("label") or code),
            name=str(b.get("name") or ""), country=str(b.get("country") or ""),
            note=str(b.get("note") or ""), sites=sites, codes=codes,
            same_as=str(b.get("same_as") or "").upper(),
            aliases=tuple(str(a) for a in (b.get("aliases") or []) if a))
    fonds = {}
    for body in raw.get("fonds") or []:
        b = body or {}
        bounds: dict[str, OpysBound] = {}
        # 🔴 Порядок ключів зберігається як у файлі: покриття пишеться в порядку
        # ітерації описів, тож перестановка міняє байти `coverage.json`.
        for opys, val in (b.get("opys_last") or {}).items():
            body = val if isinstance(val, dict) else {"last": val}
            raw_last = body.get("last")
            if not str(raw_last or "").strip().isdigit():
                continue
            last = int(str(raw_last).strip())
            bounds[str(opys)] = OpysBound(
                opys=str(opys), last=last, basis=str(body.get("basis") or ""),
                note=str(body.get("note") or ""))
        guide = b.get("guide_total")
        f = Fond(
            repo=str(b.get("repo") or "").upper(), fond=str(b.get("fond") or ""),
            name=str(b.get("name") or ""), guberniya=str(b.get("guberniya") or ""),
            default_opys=(str(b["default_opys"]) if b.get("default_opys") is not None
                          else None),
            note=str(b.get("note") or ""),
            opys_last=bounds,
            guide_total=int(str(guide)) if str(guide or "").isdigit() else None,
            archium_fond=str(b.get("archium_fond") or ""),
            archium_opys={str(k): str(v)
                          for k, v in (b.get("archium_opys") or {}).items()})
        fonds[f.key] = f
    return ArchivesPack(
        repositories=repos, fonds=fonds,
        skip_slugs=frozenset(str(s) for s in (raw.get("skip_slugs") or [])),
        record_type_labels={str(k): str(v) for k, v in
                            (raw.get("record_type_labels") or {}).items()},
        sources=sources,
    )


def load(extra: Path | None = None) -> ArchivesPack:
    """Вбудований пак + накладки користувача (без кешу — для тестів)."""
    raw = _read(BUILTIN)
    from nyshporka.archives import release

    overlays = [*_overlay_paths(), *([extra] if extra else [])]
    target = release.path()
    current = None
    if target and (target.is_file() or release.previous(target).is_file()):
        current = release.available(target, _build(raw, (BUILTIN,)))
    for p in overlays:
        raw = _merge(raw, _read(p))
    local = _build(raw, (BUILTIN, *overlays))
    if current is None:
        return local

    # Спільний файл не змінюємо. Лише в цьому просторі пропускаємо установи,
    # код або написання яких уже належить локальному запису.
    source, _, signed = current
    accepted = {}
    conflicts = []
    for code, entry in signed.repositories.items():
        if any(local.resolve_code(word) for word in (code, entry.label, *entry.aliases)):
            conflicts.append(code)
        else:
            accepted[code] = entry.model_dump()
    merged = _merge(raw, {"repositories": accepted})
    return replace(_build(merged, (BUILTIN, source, *overlays)), conflicts=tuple(conflicts))


def _pack_stamp() -> tuple[tuple[Any, ...], ...]:
    """Штамп усіх джерел паку: (шлях, mtime_ns, розмір). Відсутність — теж стан.

    Раз на виклик операції читання (`core.scope`): «Віддати» питало його на кожну справу.
    """
    from nyshporka.core.scope import once
    return once("archives.pack_stamp", _pack_stamp_now)


def _pack_stamp_now() -> tuple[tuple[Any, ...], ...]:
    out: list[tuple[Any, ...]] = []
    from nyshporka.archives import release

    target = release.path()
    files = [target, release.previous(target)] if target else []
    for p in [BUILTIN, *files, *_overlay_paths()]:
        try:
            st = p.stat()
            out.append((str(p), st.st_mtime_ns, st.st_size))
        except OSError:
            out.append((str(p), -1, -1))
    return tuple(out)


@lru_cache(maxsize=4)
def _active_for(stamp: tuple[tuple[Any, ...], ...]) -> ArchivesPack:
    return load()


def active() -> ArchivesPack:
    """Зібраний пак; memo за штампом файлів, як у `fonds.registry`.

    🔴 Було `@lru_cache(maxsize=1)` без єдиного виклику `reset()` в усьому
    пакеті — тобто в живому демоні пак застигав назавжди. Ціна не косметична:
    пак несе `opys_bounds`, а це знаменник покриття фонду. Дослідник дописував
    межі опису у свою накладку, тиснув «злити фонд» — і покриття рахувалось або
    по старих межах, або з `blind: no_denominator`, причому в `coverage.json`
    це виглядало як відповідь. Лікувалось лише рестартом, про який ніщо не
    повідомляло. Штамп коштує один `stat()` на джерело й протухає сам.
    """
    pk = _PINNED.get()
    if pk is not None:
        return pk
    return _active_for(_pack_stamp())


#: Пак, закріплений на час одного проходу (`pinned`).
_PINNED: ContextVar[ArchivesPack | None] = ContextVar("archives_pack_pinned", default=None)
#: id пака → (пак, словник написань); пак тримається, щоб id не перейшов до іншого.
_WORD_INDEX: dict[int, tuple[ArchivesPack, dict[str, str]]] = {}
_CANON_INDEX: dict[int, tuple[ArchivesPack, dict[str, str]]] = {}
_HOLI_INDEX: dict[int, tuple[ArchivesPack, dict[str, list[str]]]] = {}

#: Мітка з самої кирилиці — лише такі обласні скорочення мають «голу» форму.
_KYRYLYTSIA = re.compile(r"[А-ЯІЇЄҐа-яіїєґ]+")
#: Латинка голого скорочення так, як її пишуть коди довідника (DAHO, DAZHO, DACHO).
_LATYNKA = {
    "А": "A", "Б": "B", "В": "V", "Г": "H", "Ґ": "G", "Д": "D", "Е": "E", "Є": "YE",
    "Ж": "ZH", "З": "Z", "И": "Y", "І": "I", "Ї": "YI", "Й": "Y", "К": "K", "Л": "L",
    "М": "M", "Н": "N", "О": "O", "П": "P", "Р": "R", "С": "S", "Т": "T", "У": "U",
    "Ф": "F", "Х": "H", "Ц": "TS", "Ч": "CH", "Ш": "SH", "Щ": "SHCH", "Ю": "YU", "Я": "YA",
}


def _latynka(slovo: str) -> str:
    return "".join(_LATYNKA.get(ch, ch) for ch in slovo.upper())


@contextlib.contextmanager
def pinned() -> Iterator[ArchivesPack]:
    """Один пак на весь прохід: `active()` усередині не перевіряє файли щоразу.

    🔴 Перелік прогонів розбирає шифру кожного з 15 тис. прогонів, і кожен
    розбір питав `active()` — 58 тис. разів, тобто стільки ж `stat()` накладок
    і резолвів простору: 15 с із 111 (замір 20.10.2026). Прохід триває секунди,
    і пак, змінений посеред нього, однаково підхопиться наступним.
    """
    pk = active()
    tok = _PINNED.set(pk)
    try:
        yield pk
    finally:
        _PINNED.reset(tok)


def reset() -> None:
    _active_for.cache_clear()


# ── дописати архів ───────────────────────────────────────────────────────────
class PackError(RuntimeError):
    """Архів не додати — з поясненням, чого бракує."""


def overlay_path() -> Path:
    """Файл накладки простору. Може не існувати — це нормальний стан."""
    from nyshporka.core.workspace import workspace

    return workspace().hub_config / WORKSPACE_PACK


def add_repository(code: str, label: str, name: str = "",
                   country: str = "UA") -> Path:
    """Дописати архів у накладку простору. Повертає шлях файла.

    🔴 Досі новий архів додавався ЛИШЕ правкою файла руками, і це був глухий
    кут: дослідник із польським чи білоруським архівом не заводив справу через
    інтерфейс узагалі, а відмова радила «додайте його назву», не кажучи куди.

    🔴 Вставка ТЕКСТОВА, рядком під `repositories:`, а не перезапис через
    `yaml.safe_dump`. Накладку пишуть руками, і в ній живуть коментарі з
    підставами — дамп їх не переносить, тобто кнопка «додати архів» мовчки
    з'їдала б чуже знання. Той самий принцип, що й у `core.profile._patch`.
    """
    code = str(code or "").strip().upper()
    label = strip_invisible_word(label)
    if not code.isascii() or not code.isalnum() or not code:
        raise PackError(
            "код архіву — латинські літери й цифри без пробілів (DAKO, CDIAL). "
            "Це внутрішня адреса: під ним лежатимуть теки й ключі справ, тож "
            "кирилиця й пробіли в ньому обернулись би непридатними іменами.")
    if not label:
        raise PackError("скорочення обов'язкове: саме його люди пишуть у шифрі")
    pk = active()
    if code in pk.repositories:
        raise PackError(
            f"архів «{code}» уже відомий — це {pk.repositories[code].label}. "
            f"Щоб додати йому ще одне написання, впишіть його в `aliases`.")
    for slovo in (code, label):
        kandydaty = pk.neodnoznachni(slovo)
        if kandydaty:
            raise PackError(
                f"«{slovo}» не заводиться окремим архівом: так скорочують "
                + " і ".join(f"{pk.repo_label(c)} ({pk.repositories[c].name or c})"
                             for c in kandydaty)
                + ". Пишіть шифру з потрібним скороченням — інакше справи цього "
                  "архіву житимуть під вигаданим кодом окремо від решти.")
    clash = pk.resolve_code(label)
    if clash:
        raise PackError(
            f"скорочення «{label}» уже належить архіву «{clash}» "
            f"({pk.repositories[clash].name or clash}). Два архіви під одним "
            f"написанням злипнуться в обліку тихо.")

    # 🔴🔴 Значення екрануються, а не підставляються як є.
    #
    # Голе `name: Archiwum Główne Akt Dawnych, Warszawa` робить YAML
    # нечитабельним — а `_read` на помилці розбору віддає ПОРОЖНЬО, тобто пак
    # стає порожнім увесь, і після цього не заводиться ЖОДНА шифра, включно з
    # вбудованими архівами. Кома в назві архіву не екзотика, і ціна їй була б
    # рівно та вада, проти якої написана вся ця правка, лише запущена власною
    # кнопкою. YAML 1.2 — надмножина JSON, тож `json.dumps` дає коректний і
    # екранований скаляр.
    def q(v: str) -> str:
        return json.dumps(str(v), ensure_ascii=False)

    entry = (f"  {code}: {{label: {q(label)}, name: {q(name or label)}, "
             f"country: {q(country or 'UA')}}}\n")
    path = overlay_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    #: Що було до нас — щоб було куди повернутись. `None`: файла не було.
    before = path.read_text(encoding="utf-8") if path.is_file() else None
    if not path.is_file():
        path.write_text(
            "# 🏛 Накладка на вбудований пак архівів.\n"
            "# Записи звідси перебивають вбудовані по ключу; решта лишається.\n"
            "# Файл ваш: коментарі тут переживуть кнопку «додати архів».\n"
            "version: 1\n\nrepositories:\n" + entry, encoding="utf-8")
        reset()
        return path

    text = path.read_text(encoding="utf-8")
    lines = text.splitlines(keepends=True)
    # 🔴 Якір шукається регуляркою, а не точним рядком. `repositories :`,
    # `repositories:  # мої архіви` — усе це валідний YAML, і на кожному з них
    # точне порівняння давало «не знайшов», після чого дописувався ДРУГИЙ
    # верхньорівневий `repositories:`. PyYAML дублікат ключа приймає й лишає
    # ОСТАННІЙ — тобто файл далі читався, приймач нижче був задоволений (наш
    # архів на місці), а всі раніше дописані архіви зникали мовчки.
    at = next((k for k, ln in enumerate(lines) if _REPOS_KEY.match(ln)), None)
    if at is None:
        # ⚠ Ключ у файлі може БУТИ, але не рядком, який ми впізнаємо (плаский
        # запис `repositories: {…}`, чужий відступ). Дописати другий означало б
        # стерти чужу роботу; чесніше відмовитись і сказати, що вписати руками.
        if isinstance(_read(path).get("repositories"), dict):
            raise PackError(
                f"у {path} уже є блок `repositories`, але записаний так, що "
                f"дописати в нього рядком не виходить. Додайте архів туди "
                f"руками: {entry.strip()}")
        text = text if text.endswith("\n") else text + "\n"
        path.write_text(text + "\nrepositories:\n" + entry, encoding="utf-8")
    else:
        # ⚠ Якщо блок — останній рядок файла без переводу, вставка склеїлась би
        # з ним в один рядок і зробила б YAML нечитабельним.
        if not lines[at].endswith("\n"):
            lines[at] += "\n"
        lines.insert(at + 1, entry)
        path.write_text("".join(lines), encoding="utf-8")
    # ⚠ Приймач тут-таки: якщо вставка зробила файл нечитабельним, пак мовчки
    # повернувся б до вбудованого, і архів «додався» б у нікуди.
    reset()
    if code not in active().repositories:
        # 🔴 Відкат, а не сама лише скарга. Накладка, зіпсована НАШИМ записом,
        # знеструмлює ВЕСЬ пак: `_read` на помилці розбору віддає порожньо, і
        # після цього не заводиться жодна шифра — навіть тих архівів, що
        # вбудовані. Лишити людину з таким файлом і порадою «перевірте текстом»
        # означало б зламати їй застосунок власною кнопкою.
        if before is None:
            path.unlink(missing_ok=True)
        else:
            path.write_text(before, encoding="utf-8")
        reset()
        raise PackError(
            f"запис не дописався: {path} став би нечитабельним, тож файл "
            f"повернуто як був. Найімовірніша причина — незвичні символи в "
            f"назві архіву.")
    return path


def strip_invisible_word(value: str) -> str:
    """Скорочення без невидимих символів і зайвих пробілів по краях."""
    return T.strip_invisible(str(value or "")).strip()
