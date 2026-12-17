"""🗂 Реєстр джерел: вбудовані + сторонні через entry points.

Архівів більше, ніж ми колись реалізуємо, і половина з них цікава рівно одному
досліднику. Тому джерело — плагін: сторонній пакет оголошує
`nyshporka.sources` у своїх entry points, і його архів з'являється в застосунку
без жодної правки тут.

🔴 Збій одного плагіна не має гасити решту. Сторонній пакет може бути зламаний,
несумісний або просто недописаний; якби реєстр падав на першому такому, один
чужий архів забирав би з собою всі решта — разом із локальною текою, тобто
головним шляхом користувача.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import cast

from nyshporka.sources.base import Capability, Source, supports
from nyshporka.sources.local import LocalSource

ENTRY_POINT_GROUP = "nyshporka.sources"


@dataclass
class Registry:
    sources: dict[str, Source] = field(default_factory=dict)
    #: Плагіни, які не завантажились: (ім'я, причина). Ховати їх не можна —
    #: «мого архіву немає в списку» інакше не має пояснення.
    broken: list[tuple[str, str]] = field(default_factory=list)

    def get(self, source_id: str) -> Source | None:
        return self.sources.get(source_id)

    def all(self) -> list[Source]:
        return [self.sources[k] for k in sorted(self.sources)]

    def with_cap(self, cap: Capability) -> list[Source]:
        return [s for s in self.all() if supports(s, cap)]


def _builtin(workspace: Path | None = None) -> list[Source]:
    """Вбудовані джерела. Мережеві потребують простору — для кешів і каталогів.

    🔴 Простір передається, а не резолвиться всередині джерела. Джерело, яке
    саме шукає простір, стає другим резолвером поруч із головним — і вони
    розходяться тихо: каталог кладеться в один корінь, а шукається в іншому,
    після чого пошук чесно віддає нуль.
    """
    from nyshporka.archives import active
    from nyshporka.sources.agad import AgadMetrykiSource, AgadOsobySource
    from nyshporka.sources.archium import ArchiumSource
    from nyshporka.sources.arolsen import ArolsenSource
    from nyshporka.sources.babynyar import BabynYarSource
    from nyshporka.sources.catagrafii import CatagrafiiSource
    from nyshporka.sources.chtyvo import ChtyvoSource
    from nyshporka.sources.commons import CommonsSource
    from nyshporka.sources.duck import DuckSource
    from nyshporka.sources.fsfilm import FilmMirrorSource
    from nyshporka.sources.ia import IaSource
    from nyshporka.sources.inventarium import InventariumSource
    from nyshporka.sources.martyrolog import MartyrologSource
    from nyshporka.sources.opysy import OpysySource
    from nyshporka.sources.reabilitovani import ReabilitovaniSource
    from nyshporka.sources.skanoteka import SkanotekaSource
    from nyshporka.sources.sks import SksPersonsSource, SksPlacesSource
    from nyshporka.sources.szukaj import SzukajSource
    from nyshporka.sources.ushmm import UshmmSource
    from nyshporka.sources.volok import VolokSource

    out: list[Source] = [LocalSource()]
    # 🏛 ARCHIUM — один рушій на кілька архівів, тож джерел стільки, скільки
    # майданчиків описано в паку. Окремими id, а не одним із параметром: `id`
    # їде в «де шукали» кожної відповіді, і спільне ім'я на два різні архіви
    # зробило б знаменник пошуку неправдивим.
    sites = active().sites("archium")
    if sites:
        out += [ArchiumSource(workspace, site=site, repo=repo) for repo, site in sites]
    else:
        out.append(ArchiumSource(workspace))   # пак без майданчиків — старий шлях
    # 🗂 Сайти обласних архівів зі своїми сторінками «оцифровані справи» —
    # по джерелу на майданчик `cases` у паку (ДАОО, ДАДнО, ДАХО, ДАМО, ДАХеО, ДАЛуО, ДАРО, ДАСО).
    from nyshporka.sources.sitecases import sources_from_pack

    out += list(sources_from_pack(workspace))
    out.append(CommonsSource(workspace))
    out.append(FilmMirrorSource(workspace))
    # 🦆 Зведений покажчик. Єдине джерело, яке шукає без попереднього обходу і
    # бачить справу незалежно від того, чи її оцифровано, — тобто відповідає
    # там, де решта віддає нуль на голій установці.
    out.append(cast("Source", DuckSource(workspace)))
    # 🕯 Онлайн-архів «Бабин Яр»: 21 архів України однією адресою, і майже все
    # там — те, чого самі архіви онлайн не показують (зокрема книги РАЦС
    # 1921-1946, закриті 75-річним обмеженням). Пошуку майданчик не має взагалі,
    # тож джерело працює по каталогу, зібраному `nysh crawl babynyar`.
    out.append(cast("Source", BabynYarSource(workspace)))
    # 📖 Чтиво — друковане, а не архівне: краєзнавство, збірники документів,
    # словники говірок. Єдине джерело, яке шукає в ТЕКСТІ книг (перші 100 тис.
    # знаків кожного PDF), тож відповідає «де моє село згадане в літературі»
    # без жодного завантаження — а нуль по довгій книзі перевіряє завантаження.
    out.append(ChtyvoSource(workspace))
    # 📷 Фотоархів О. Волока: тисячі альбомів зйомки з архівів і бібліотек, а
    # пошуку по них Flickr не дає. Шукає по вкладеному списку назв, у мережу не
    # ходить.
    out.append(cast("Source", VolokSource(workspace)))
    # 🗃 Internet Archive: газети діаспори, єпархіальні відомості, пам'ятні
    # книжки — і пошук по їхньому ТЕКСТУ з листом і кропом кожного збігу.
    # Шукає лише точне слово, тож на зірку й OR відмовляє, а не віддає нуль.
    out.append(IaSource(workspace))
    # 🏚 Інвентаріум: волонтерський розпис маєткових інвентарів за селом — з
    # номером сторінки всередині книги. Шукає по знімку `nysh crawl inventarium`.
    out.append(cast("Source", InventariumSource(workspace)))
    # 📜 Катаграфії Бессарабії: волонтерський покажчик до ANRM ф.134 оп.2 —
    # село → справа й аркуші → плівка FS і кадри справи на ній. Плівки фонду
    # лежать на дзеркалі `fsfilm`, тож за номером плівки справа береться без
    # сесії FS. Шукає по знімку `nysh crawl catagrafii`.
    out.append(cast("Source", CatagrafiiSource(workspace)))
    # 📚 Сканотека ПТГ: повні скани судових і нотаріальних книг (зокрема ЦДІАК
    # ф.2 — київських гродських), яких немає ні на Commons, ні в ARCHIUM.
    # Кадр — розворот, тож джерело ріже його по згину й пише карту сканів: без
    # неї сторінку декоду не повернути до номера скана в джерелі.
    out.append(cast("Source", SkanotekaSource(workspace)))
    # 🇵🇱 Szukaj w Archiwach: портал державних архівів Польщі (гродські книги
    # Холмщини, Перемишль, Люблін). З українських IP закритий — тому кеш
    # маніфесту в просторі й розклад zip, скачаного в браузері.
    out.append(cast("Source", SzukajSource(workspace)))
    # 🏛 USHMM: мікрофільми музею — копії частини фондів обласних архівів
    # (метрики єврейських громад). Кадри за маніфестом IIIF; частину файлів
    # сервер віддає з 4 КБ чужого JPEG попереду, і джерело їх відрізає.
    out.append(cast("Source", UshmmSource(workspace)))
    # 🕯 «Український мартиролог ХХ ст.» (ДАС): іменна база репресованих
    # 1920–1950-х із шифрою архівно-слідчої справи. База ОСІБ, тож загальний
    # пошук по каталогах її не питає — лише `--source martyrolog`.
    out.append(cast("Source", MartyrologSource(workspace)))
    # 🕯 «Реабілітовані історією»: статті на репресованих із томів серії на
    # Internet Archive (OCR) — місце, арешт, вирок, номер справи, том і лист.
    # Теж база ОСІБ: лише `--source reabilitovani`.
    out.append(cast("Source", ReabilitovaniSource(workspace)))
    # 📜 «Staropolskie Księgi Sądowe»: покажчики осіб і місць гродських книг
    # XVII–XVIII ст. (ЦДІАК ф.44, ф.40 і загублені книги KAC) з адресою акта.
    # Шукає по паку `courtbooks`; особи — лише `--source sks-osoby`.
    # 📑 Описи фондів у PDF зі сторінки-каталогу архіву (ЦДІАЛ): шифра «фонд +
    # опис» розв'язується через сторінку, а не складається з імені. Хост за
    # Akamai — HTTP-шар вдає TLS Chrome (`sites.opysy.shield: tls`, `curl_cffi`).
    out += [cast("Source", OpysySource(workspace, site=site, repo=repo))
            for repo, site in active().sites("opysy")]
    # 🇵🇱 AGAD: метричні книги парафій з-за Бугу — покажчик місцевостей 19
    # зесполів (які книги села є і за які роки, з примітками інвентаря) та
    # іменні покажчики парафій зесп. 301 (особи — лише `--source agad-osoby`).
    out.append(cast("Source", AgadMetrykiSource(workspace)))
    out.append(cast("Source", AgadOsobySource(workspace)))
    # 🕯 Arolsen Archives: особи в документах примусової праці, таборів, DP і
    # еміграції — дата й місце народження, родич, господар. База ОСІБ:
    # лише `--source arolsen`.
    out.append(cast("Source", ArolsenSource(workspace)))
    out.append(cast("Source", SksPlacesSource(workspace)))
    out.append(cast("Source", SksPersonsSource(workspace)))
    return out


def _from_entry_points() -> tuple[list[Source], list[tuple[str, str]]]:
    out: list[Source] = []
    broken: list[tuple[str, str]] = []
    try:
        from importlib.metadata import entry_points
    except ImportError:  # pragma: no cover — Python без importlib.metadata
        return out, broken
    try:
        eps = entry_points(group=ENTRY_POINT_GROUP)
    except Exception as exc:
        return out, [("<entry_points>", f"{type(exc).__name__}: {exc}")]
    for ep in eps:
        try:
            factory = ep.load()
            src = factory() if callable(factory) else factory
            if not getattr(src, "id", ""):
                raise ValueError("джерело не має `id`")
            out.append(src)
        except Exception as exc:
            broken.append((ep.name, f"{type(exc).__name__}: {exc}"))
    return out, broken


def load(workspace: Path | None = None) -> Registry:
    """Зібрати реєстр. Вбудовані джерела не перекриваються плагінами.

    Плагін із тим самим `id` відкидається, а не заміщає вбудоване: інакше
    сторонній пакет міг би мовчки підмінити локальну теку — шлях, яким
    користувач кладе свої скани.
    """
    reg = Registry()
    for src in _builtin(workspace):
        reg.sources[src.id] = src
    plugins, broken = _from_entry_points()
    reg.broken.extend(broken)
    for src in plugins:
        if src.id in reg.sources:
            reg.broken.append((src.id, "збігається з іменем вбудованого джерела"))
            continue
        reg.sources[src.id] = src
    return reg
