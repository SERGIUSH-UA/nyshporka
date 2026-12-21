"""⚙️ Профіль Супряги: хто ви й на що згодні.

Заповнюється один раз (`nysh share setup`) і більше не питається. Причина в
тому, як люди читають справи: прогін триває годинами, і питання «віддати?»
після кожного дратує на третій раз, а на пʼятий його клацають не читаючи —
тобто згода перестає бути згодою.

🔴 Типово — НЕ ділитись. Серед аудиторії є люди, які платили за зйомку, і
автоматична роздача відштовхнула б їх назавжди. Режим `zavzhdy` вмикає
людина сама й свідомо.

Де лежить і чому саме там
-------------------------

Профіль — у `config/supriaha.yaml`, тобто ЇДЕ РАЗОМ ІЗ ПРОСТОРОМ. Це
навмисно: спакував простір на інший свій компʼютер — псевдонім, контакт і
режим згоди поїхали з ним.

🔴 Токен тут НЕ лежить і лежати не буде (`upload.py` пояснює докладно):
простір пересилають одне одному, і токен поїхав би разом із ним.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

#: Ліцензія тексту НОВИХ внесків у Супрягу — одна (рішення власника 20.12.2026).
#: До того вкладник міг назвати іншу (`--license`, профіль); вибір прибрано, бо
#: під CC0 і CC BY текст комерційно використовує будь-хто. Наявні внески лишаються
#: під тією ліцензією, з якою їх віддано: вона записана в маніфесті пакета.
DEFAULT_LICENSE = "CC-BY-NC-SA-4.0"
#: Ліцензія внесків акаунта без підтвердженої пошти (рішення власника 21.12.2026):
#: підписати Умови Супряги такий акаунт не може, тож сервер бере його справи лише
#: під вільною ліцензією. Чи акаунт такий, каже сервер (`share.umovy`), не людина.
ANON_LICENSE = "CC0-1.0"
#: З чого починається назва вільної ліцензії — той самий перелік, що на сервері Супряги
#: (`VILNI_LITSENZII`): пакет анонімного акаунта під будь-якою з них сервер бере.
FREE_PREFIXES = ("CC0", "CC-BY-4.0", "CC BY 4.0", "Public Domain")


def free_license(named: str) -> bool:
    """Чи названа ліцензія вільна (дозволяє комерційне використання будь-кому)."""
    n = named.strip().lower()
    return bool(n) and any(n.startswith(p.lower()) for p in FREE_PREFIXES)
#: Колишня типова. До 0.37.0 профіль записував її у файл і тоді, коли людина
#: нічого не обирала, тож без позначки `license_chosen` вона означає «не обрано»
#: і переходить на нову типову (рішення дослідника 23.10.2026).
OLD_DEFAULT_LICENSE = "CC0-1.0"

#: Ім'я файлу в теці конфігів простору.
CONFIG_NAME = "supriaha.yaml"

#: Режими згоди.
NIKOLY = "nikoly"      # мовчати назавжди
ZAVZHDY = "zavzhdy"    # пакувати й віддавати самому
PYTATY = "pytaty"      # вести список і нагадувати раз на тиждень
CONSENT = (NIKOLY, ZAVZHDY, PYTATY)

CONSENT_TEXT = {
    NIKOLY: "ніколи не ділитись",
    ZAVZHDY: "віддавати одразу після прогону",
    PYTATY: "вести список і нагадувати",
}

HEADER = """\
# Профіль Супряги — спільного банку прочитаних архівних справ.
#
# Заповнюється командою `nysh share setup`. Правити руками можна, але
# коментарі при наступному записі команди не збережуться.
#
# 🔴 Токена тут немає й не буде: простір пересилають одне одному, і токен
# поїхав би разом із ним. Він живе в NYSHPORKA_SUPRIAHA_TOKEN або в сховищі
# ключів операційної системи.
"""


@dataclass
class Profile:
    """Те, що людина сказала про себе один раз."""

    #: Псевдонім у каталозі. Порожній — «без імені»; це законний вибір.
    handle: str = ""
    #: Як зв'язатись. 🔴 Публічні дані, тож лише на явну згоду.
    contact: str = ""
    site: str = ""
    #: Ліцензія тексту. З 20.12.2026 людина її не обирає: `load` віддає
    #: `DEFAULT_LICENSE`, а для акаунта без пошти (`anonymous`) — `ANON_LICENSE`.
    license: str = DEFAULT_LICENSE
    #: Акаунт Супряги без підтвердженої пошти. Ставить `share.umovy` з відповіді
    #: сервера перед віддачею; руками не правити — сервер однаково звірить.
    anonymous: bool = False
    #: Спадок: до 20.12.2026 позначала, що людина назвала ліцензію сама. Поле
    #: лишилось, щоб старий профіль читався й писався без втрат.
    license_chosen: bool = False
    #: Умови джерела сканів — окремим полем від ліцензії тексту.
    source_terms: str = ""
    #: `nikoly` | `zavzhdy` | `pytaty`
    consent: str = PYTATY
    #: Питати пул перед прогоном, чи справу вже прочитали.
    #:
    #: 🔴 Типово — НІ. Запит несе шифру й ключ, тобто сервер бачить, яку
    #: справу читає ця людина; `PRIVACY.md` обіцяє, що фонових запитів немає,
    #: доки людина сама їх не ввімкнула (`nysh share setup --lookup`).
    lookup: bool = False
    #: Геометрія рядків — в ОБИДВА боки одним перемикачем.
    #:
    #: Тягнути її, коли прив'язка дала `exact`, і віддавати разом зі своїм
    #: текстом у режимі «завжди». Два окремі поля тут були б удаваним
    #: вибором: людина, яка не хоче мати справи з рамками, не хоче її ні
    #: качати, ні розсилати, а важить геометрія ×10 від тексту — тобто
    #: автоматична віддача без перемикача клала б цю ціну на того, хто
    #: вмикав зовсім інше.
    geometry: bool = True
    #: Найслабша прив'язка пакета, яку приймати (`exact` | `by-name` |
    #: `by-position`); порожньо — будь-яку, як досі. Відгук №42: пакети
    #: `text-only` не дають жодного кропу, а без кропів хіти ніхто не розбирає.
    accept_min: str = ""
    #: Поля, яких ця версія не знає, — зберігаються недоторканими.
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def shares(self) -> bool:
        return self.consent != NIKOLY

    @property
    def auto(self) -> bool:
        return self.consent == ZAVZHDY

    def as_json(self) -> dict[str, Any]:
        out = {k: v for k, v in asdict(self).items() if k != "extra"}
        out.update(self.extra)
        return out


def config_path() -> Any:
    from nyshporka.core.workspace import workspace

    return workspace().hub_config / CONFIG_NAME


def load() -> Profile:
    """Профіль або типовий, якщо його ще не заповнювали.

    Ніколи не кидає: побитий файл — це привід узяти дефолти й дати людині
    працювати далі, а не зупинити прогін через конфіг, у який вона, може,
    і не заглядала.
    """
    import yaml

    path = config_path()
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except Exception:
        # 🔴 Саме `Exception`, а не `ValueError`: `yaml` кидає власну
        # ієрархію (`YAMLError`), яка від `ValueError` не походить, і
        # вузький перехоплювач пропустив би падіння на биту кому в конфігу.
        # Вартість помилки несиметрична: тут це зупинений прогін, а плата
        # за широкий перехоплювач — дефолтний профіль.
        return Profile()
    if not isinstance(raw, dict):
        return Profile()

    known = {f for f in Profile.__dataclass_fields__ if f != "extra"}
    got = Profile(**{k: v for k, v in raw.items() if k in known and v is not None})
    got.extra = {k: v for k, v in raw.items() if k not in known}
    if got.consent not in CONSENT:
        got.consent = PYTATY
    from nyshporka.share import align as _A

    if got.accept_min not in _A.RANK or got.accept_min == _A.TEXT_ONLY:
        got.accept_min = ""
    got.anonymous = got.anonymous is True
    got.license = ANON_LICENSE if got.anonymous else DEFAULT_LICENSE
    return got


def license_refusal(named: str) -> str:
    """Чому названу ліцензію не взяти; порожньо — годиться (чи не названо).

    Ліцензія нових внесків одна, і пул пакет з іншою не реєструє. Відмова тут,
    до пакування, а не від сервера після нього.
    """
    named = str(named or "").strip()
    odna = load().license
    if not named or named == odna:
        return ""
    if odna == ANON_LICENSE:
        return (f"акаунт без підтвердженої пошти віддає справи в Супрягу лише під {odna}; "
                f"«{named}» пул не приймає. Прапорець --license можна не називати")
    return (f"ліцензія тексту нових внесків у Супрягу одна — {odna}; "
            f"«{named}» пул не приймає. Прапорець --license можна не називати")


def license_switched() -> str:
    """Ліцензія, яку людина сама назвала в профілі до переходу на одну.

    Каже один раз: одразу переписує профіль, і наступний виклик поверне порожньо.
    Колишня типова CC0-1.0 без позначки вибору — не вибір (вона перейшла ще в
    0.37.0), про неї не кажемо. Ніколи не кидає: це лише рядок для людини.
    """
    import yaml

    try:
        raw = yaml.safe_load(config_path().read_text(encoding="utf-8")) or {}
        stored = str(raw.get("license") or "").strip() if isinstance(raw, dict) else ""
        if not stored or stored == load().license:
            return ""
        chosen = bool(raw.get("license_chosen"))
        save(load())
    except Exception:
        return ""
    return "" if stored == OLD_DEFAULT_LICENSE and not chosen else stored


def license_notice() -> str:
    """Рядок людині про перехід профілю на одну ліцензію; порожньо — казати нічого."""
    was = license_switched()
    if not was:
        return ""
    return (f"ліцензія нових внесків у Супрягу тепер одна — {DEFAULT_LICENSE}. У профілі "
            f"стояла «{was}»: профіль переведено, цей і наступні пакети підуть під "
            f"{DEFAULT_LICENSE}. Уже віддані справи лишаються під своєю ліцензією")


def save(profile: Profile) -> Any:
    """Записати профіль. Повертає шлях.

    ⚠️ Коментарі, дописані рукою, не переживають запис: `yaml.safe_dump`
    їх не бачить. Для цього файлу це прийнятно — він короткий і машинний, —
    а от профіль дослідника (`core/profile.py`) саме через це пишеться
    інакше: там у коментарях записані заміри.
    """
    import yaml

    from nyshporka.utils.atomic import atomic_write_text

    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    body = yaml.safe_dump(profile.as_json(), allow_unicode=True, sort_keys=False)
    atomic_write_text(path, HEADER + body)
    return path


def pack_defaults(profile: Profile | None = None) -> dict[str, str]:
    """Значення для `share.pack`, узяті з профілю.

    Доти ліцензія була захардкоджена у двох місцях — у CLI й в описі
    операції, — і розійтись вони могли мовчки.
    """
    p = profile or load()
    return {
        "publisher": p.handle,
        "contact": p.contact,
        "site": p.site,
        "license": p.license,
        "source_terms": p.source_terms,
    }
