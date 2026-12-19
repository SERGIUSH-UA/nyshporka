"""Стеля кількості рядків у сегментації Kraken — керована й помітна.

`kraken.lib.segmentation.vectorize_lines(max_endpoints=400)` — захист від
O(n²) MCP-шляхів між кінцями скелета. Кожен baseline дає 2 кінці, тож стеля
насправді читається як **200 рядків на сторінку**. При перевищенні kraken
сортує скелетні компоненти за розміром і викидає найдрібніші, поки бюджет не
вичерпано, — тобто губиться саме дрібне: номери актів, дати, короткі рядки на
кінцях граф.

🔴 Найгірше в цьому — мовчазність. Помилки в лозі немає, декод виглядає повним,
а в меті лишається рівне `lines: 200` серед сусідів 190-199. На ДАЖО 178-51-418
(шлюбна метрика 1839, розворот 3 графи × 2 сторінки) у стелю впирається 141 з
244 сторінок; підняття до 1600 дає +20 рядків на сторінку за +1.6 с.

Тому тут дві речі, яких немає в самому kraken:

1. **Стеля — параметр прогону** (`--max-endpoints`), а не константа бібліотеки.
2. **Спрацювання стелі видно**: `hit(n_lines)` каже, чи сторінка вперлась у
   стелю, і раннер за цим сам перепускає її з піднятою стелею. Детектор —
   кількість рядків на самій межі.
3. **Слід входу у фільтр** (`take_filtered`) — з логу kraken `Filtered …`.
   Ним кеш сегментації позначає нарізку (`ceiling_hit`): без входу у фільтр
   вона побітово та сама за будь-якої вищої стелі.

🔴 Доти лог kraken числився «точним» детектором і для перепуску, але слухач
сидів не на тому логері (`kraken.lib.segmentation`; kraken 7.1.1 пише логером
`kraken`) і не спрацював жодного разу: перепуск завжди тримався на рядках
(19.12.2026). Слід входу на перепуск свідомо не пущено: це змінило б, які
сторінки читаються двічі, — окреме рішення з заміром.

Прикладати після `gpu_sato`/`fast_geom` не обов'язково — патчі незалежні:
ці підміняють `skimage.filters.sato` і геометрію, цей — саму `vectorize_lines`.
"""
from __future__ import annotations

import logging

DEFAULT_CEILING = 400

_STATE: dict = {
    "ceiling": DEFAULT_CEILING,
    # вхід у блок фільтра `vectorize_lines` з останнього `take_filtered` — лише
    # для кешу сегментації (`ceiling_hit`), на перепуск стелі не впливає
    "entered": False,
    # вхід у фільтр будь-де на ЦІЙ сторінці (усі її сегментації, зокрема з
    # кешу); `reset` знімає його перед сторінкою. Читає лише `hit`, і лише коли
    # увімкнено `precise`
    "page_entered": False,
    # перепуск і за входом у фільтр, а не лише за рядками (`set_precise`)
    "precise": False,
    "orig": None,
    "installed": False,
}


class _FilterWatcher(logging.Handler):
    """Ловить `Filtered N endpoints from M skeleton components` з kraken.

    Kraken 7.1.1 пише це при КОЖНОМУ вході в блок фільтра `vectorize_lines`
    (`len(line_extrema) > max_endpoints`), навіть `Filtered 0`. Рівень логера
    піднімаємо до INFO, але записи нікуди не виводяться: root за замовчуванням
    без хендлерів, а `lastResort` показує лише WARNING+.
    """

    def emit(self, record: logging.LogRecord) -> None:
        try:
            if record.getMessage().lstrip().startswith("Filtered"):
                _STATE["entered"] = True
                _STATE["page_entered"] = True
        except Exception:
            pass


def install(max_endpoints: int = DEFAULT_CEILING, verbose: bool = True) -> int:
    """Підмінити `vectorize_lines` версією з керованою стелею. Ідемпотентно."""
    from kraken.lib import segmentation as kseg

    _STATE["ceiling"] = int(max_endpoints)

    if not _STATE["installed"]:
        _STATE["orig"] = kseg.vectorize_lines

        def patched(im, threshold: float = 0.17, min_length=5,
                    text_direction: str = "horizontal",
                    max_endpoints: int = DEFAULT_CEILING):
            # стеля береться зі стану модуля, а не з аргументу: kraken кличе
            # функцію без нього, і підміна дефолту і є весь патч
            return _STATE["orig"](im, threshold, min_length, text_direction,
                                  _STATE["ceiling"])

        kseg.vectorize_lines = patched
        # blla імпортував ім'я напряму (`from ... import vectorize_lines`),
        # тож підміни лише в модулі-джерелі мало — вона б його не зачепила
        try:
            import kraken.blla as blla
            blla.vectorize_lines = patched
        except Exception:
            pass

        # 🔴 Логер — той, яким пише САМ модуль (`kseg.logger`), а не ім'я модуля.
        # У kraken 7.1.1 це `logging.getLogger('kraken')`: доти слухач сидів на
        # `kraken.lib.segmentation`, повідомлення `Filtered …` до нього не
        # доходило ніколи, і стелю ловив лише запасний детектор за рядками
        # (виявлено 19.12.2026 приймачем кешу під нижчою стелею).
        log = getattr(kseg, "logger", None) or logging.getLogger("kraken.lib.segmentation")
        if log.level > logging.INFO or log.level == logging.NOTSET:
            log.setLevel(logging.INFO)
        log.addHandler(_FilterWatcher())

        _STATE["installed"] = True

    if verbose:
        print(f"[seg-ceiling] стеля рядків {_STATE['ceiling'] // 2} "
              f"(max_endpoints={_STATE['ceiling']})", flush=True)
    return _STATE["ceiling"]


def set_ceiling(max_endpoints: int) -> None:
    """Змінити стелю на льоту — для перепуску однієї сторінки."""
    _STATE["ceiling"] = int(max_endpoints)


def ceiling() -> int:
    return _STATE["ceiling"]


def reset() -> None:
    """Забути слід входу у фільтр. Кликати перед кожною сторінкою."""
    _STATE["entered"] = False
    _STATE["page_entered"] = False


def set_precise(on: bool) -> None:
    """Перепуск і за входом у фільтр (`--ceiling-retry-precise`).

    Без цього сторінка, що зайшла у фільтр і віддала рядків менше за
    `стеля/2 − 2`, не перепускається, хоч компоненти з понад 10 кінцями на ній
    викинуто (див. шапку модуля). Увімкнення міняє текст саме на таких
    сторінках і ціну (вони читаються двічі), тож типово вимкнено.
    """
    _STATE["precise"] = bool(on)


def mark_page_entered() -> None:
    """Сторінка зайшла у фільтр — для нарізки, взятої з кешу (`ceiling_hit`)."""
    _STATE["page_entered"] = True


def watching() -> bool:
    """Чи стоїть детектор фільтра (`install` уже був). Без нього слід входу
    завжди False, і «фільтр не заходив» було б неправдою."""
    return bool(_STATE["installed"])


def take_filtered() -> bool:
    """Чи заходив kraken у блок фільтра з останнього виклику — і забути це.

    На перепуск стелі (`hit`) цей слід не впливає (див. шапку модуля).

    Лише точний детектор (лог `Filtered …`), без запасного за кількістю рядків.
    Kraken 7.1.1 вживає `max_endpoints` у `vectorize_lines` рівно в одній умові,
    `if len(line_extrema) > max_endpoints:`, і пише `Filtered N …` при КОЖНОМУ
    вході в неї (навіть `Filtered 0`). Тож нарізка, де входу не було, побітово
    та сама за будь-якої вищої стелі. Навпаки — ні: увійшовши в блок, kraken
    викидає всі компоненти з понад 10 кінцями, навіть коли бюджет влазить, тому
    рядків «на межі» для такого висновку мало.
    """
    was = bool(_STATE["entered"])
    _STATE["entered"] = False
    return was


def hit(n_lines: int | None = None) -> bool:
    """Чи вперлась сторінка в стелю — за кількістю рядків `n_lines`; з `precise` —
    ще й якщо на сторінці був вхід у фільтр.

    Кожна проста лінія дає 2 кінці, тож сторінка, яка вперлась, віддає рівно
    `ceiling // 2` рядків (буває на 1-2 менше, коли якась компонента має
    непарне число кінців) — звідси допуск.
    """
    if _STATE["precise"] and _STATE["page_entered"]:
        return True
    if n_lines is None:
        return False
    return n_lines >= (_STATE["ceiling"] // 2) - 2
