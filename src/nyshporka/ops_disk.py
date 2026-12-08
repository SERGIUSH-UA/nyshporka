"""💽 Операції місця на диску: звіт, чистка відтворюваного, зняття кадрів справи.

Агент на питання «що видалити» мусить кликати це, а не перелічувати теки з
розмірами: незамінне від відтворюваного за назвою теки не відрізнити.
"""
from __future__ import annotations

from collections.abc import Callable

from pydantic import BaseModel, Field

from nyshporka.core.envelope import Envelope, fail, ok
from nyshporka.core.ops import op


class DiskReportArgs(BaseModel):
    full: bool = Field(default=False, description="рахувати й розмір прочитаного "
                                                  "(reports/htr) — обхід мільйонів файлів, "
                                                  "десятки хвилин")


@op("disk.report", summary="Місце простору: що лишити, що відтворюване, з яких справ "
                           "можна зняти кадри",
    args=DiskReportArgs,
    next_hints=(("disk.clean", "прибрати відтворюване"),
                ("disk.offload", "зняти кадри прочитаної й відданої справи"),
                ("disk.compact", "стиснути рамки рядків старих прогонів")),
    when="місце на диску: скільки зайнято, що відтворюване, що можна зняти")
def disk_report(a: DiskReportArgs) -> Envelope:
    from nyshporka import disk as D

    env = ok(D.report(full=a.full))
    if env.data["live_runs"] is None:
        env.warn("live_runs", "стан хмарних заходів не прочитався — хмарні теки чистка "
                 "не чіпатиме")
    elif env.data["live_runs"]:
        env.warn("live_runs", "живі хмарні заходи: " + ", ".join(env.data["live_runs"][:5])
                 + " — хмарні теки чистка не чіпатиме, доки їх не заберуть")
    return env


class DiskCleanArgs(BaseModel):
    apply: bool = Field(default=False, description="справді видалити; без цього — лише "
                                                   "перелік того, що піде")


@op("disk.clean", summary="Прибрати відтворюване: стиснуті кадри й асети хмари, "
                          "тимчасове, власні пакети outbox",
    args=DiskCleanArgs, mutates=True,
    when="бракує місця — прибрати відтворюване: стиснуті кадри, тимчасове")
def disk_clean(a: DiskCleanArgs) -> Envelope:
    from nyshporka import disk as D

    env = ok(D.clean(apply=a.apply))
    for k in env.data["kept"]:
        env.warn("kept", f"{k['path']}: {k['why']}")
    for e in env.data["errors"]:
        env.warn("not_removed", f"{e['path']}: {e['error']}")
    if not a.apply and env.data["remove"]:
        env.suggest("disk.clean", "те саме з apply — справді видалити")
    return env


class DiskOffloadArgs(BaseModel):
    case: str = Field(description="тека справи (або шифра, якщо тека в неї одна)")
    restore: str = Field(description="де лежить копія кадрів: «зовнішній диск X, тека …», "
                                     "посилання на FamilySearch тощо")
    apply: bool = Field(default=False, description="справді зняти; без цього — лише "
                                                   "що й скільки")
    z_dzherela: bool = Field(default=False, description="копія — саме джерело: restore "
                             "перекачає кадри з FS, архіву чи Commons. Лише тоді знімається й "
                             "тека за лінком (data/raw → архівний диск)")


@op("disk.offload", summary="Зняти з диска прочитані кадри справи: паспорт і адреса "
                            "копії лишаються",
    args=DiskOffloadArgs, mutates=True,
    when="зняти з диска кадри прочитаної справи; паспорт і адреса копії лишаються")
def disk_offload(a: DiskOffloadArgs) -> Envelope:
    from nyshporka import disk as D

    try:
        got = D.offload(a.case, restore=a.restore, apply=a.apply, z_dzherela=a.z_dzherela)
    except D.DiskError as exc:
        return fail(str(exc))
    env = ok(got)
    if got["unread_kept_n"]:
        env.warn("unread_kept", f"{got['unread_kept_n']} кадрів не прочитано власним прогоном "
                 f"цієї теки — вони лишаються: {', '.join(got['unread_kept'][:5])}")
    if got["changed_after_read"]:
        env.warn("changed_after_read", "кадри змінено після прочитання — лишаються, їх варто "
                 "перечитати: " + ", ".join(got["changed_after_read"][:5]))
    for e in got["errors"]:
        env.warn("not_removed", f"{e['path']}: {e['error']}")
    if not a.apply:
        env.suggest("disk.offload", "те саме з apply — справді зняти")
    return env


class DiskCompactArgs(BaseModel):
    case: list[str] = Field(default_factory=list,
                            description="справа, шифра чи прогін; можна кілька; порожньо — "
                                        "увесь простір")
    apply: bool = Field(default=False, description="справді стиснути; без цього — лише "
                                                   "скільки файлів і скільки звільнить")
    limit: int = Field(default=0, ge=0, description="стиснути не більше стількох прогонів "
                                                    "за раз (0 — усі)")
    workers: int = Field(default=0, ge=0, description="скільки процесів стискає теки "
                                                      "паралельно (0 — за числом ядер)")


def _compact_progress() -> Callable[[int, int, str], None]:
    """Рядок у stderr раз на 30 с: захід на мільйон файлів інакше мовчить годинами."""
    import sys
    import time

    last = [time.monotonic()]

    def tick(i: int, total: int, name: str) -> None:
        t = time.monotonic()
        if t - last[0] >= 30 or i == total:
            last[0] = t
            print(f"[compact] {i}/{total} прогонів · {name}", file=sys.stderr, flush=True)
    return tick


@op("disk.compact", summary="Стиснути геометрію рядків старих прогонів "
                            "(`.lines.json` → `.lines.json.gz`), вміст той самий",
    args=DiskCompactArgs, mutates=True,
    when="прочитане (reports/htr) займає забагато місця — стиснути рамки рядків")
def disk_compact(a: DiskCompactArgs) -> Envelope:
    from nyshporka.disk import compact as C

    try:
        rep = C.compact(case=a.case, apply=a.apply, limit=a.limit,
                        workers=a.workers, progress=_compact_progress())
    except C.CompactError as exc:
        return fail(str(exc))
    env = ok(rep.as_json())
    for s in env.data["skipped"][:20]:
        env.warn("skipped", f"{s['run']}: {s['why']}")
    for e in env.data["errors"][:20]:
        env.warn("not_compacted", e)
    if not a.apply and env.data["files"]:
        env.suggest("disk.compact", "те саме з apply — справді стиснути")
    return env
