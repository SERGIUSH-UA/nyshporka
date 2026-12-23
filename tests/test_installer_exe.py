"""🪟 Майстер `.exe`: те, що ламається тихо й помічається вже в користувача.

Три скарги з першого дня публічного доступу були про установлення, і жодна —
про застосунок. Третя не мала вади взагалі: «користувач має скачати файл,
натиснути встановити і отримати застосунок». `install/nyshporka.iss` — відповідь
на неї, і саме тому він накритий приймачами: помилка тут не падає в CI, вона
доходить до людини у вигляді майстра, який щось не те зробив.

🔴 Головне правило файла: **`.iss` не дублює логіку встановлення.** Усе, що
справді ставить Нишпорку, живе у `windows.ps1` — оплачене трьома скаргами й
накрите приймачами в `test_sections.py`. Друга копія на Pascal розійшлася б із
першою на найближчому виправленні, і розійшлася б мовчки.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
ISS = ROOT / "install" / "nyshporka.iss"
PS1 = ROOT / "install" / "windows.ps1"


def iss_text() -> str:
    return ISS.read_text(encoding="utf-8")


def test_iss_offers_only_presets_that_exist() -> None:
    """🔴 Друкарська помилка в назві набору спрацьовує на ОСТАННЬОМУ кроці.

    Майстер передає вибір у `-Preset`, а розбирає його вже `nysh init` — після
    того, як завантажено інтерпретатор і пакети. «resercher» замість
    «researcher» дасть відмову через двадцять хвилин чекання, коли все вже на
    диску, і виглядатиме вона як зламане встановлення.

    ⚠ Чому `.iss` НЕ додано в `test_installer_extras_match_the_sections`: той
    приймач вимагає, щоб згадувався КОЖЕН набір, а майстер навмисно пропонує
    два з чотирьох — чотири радіокнопки з майже однаковими підписами це рівно
    те «розбирання», по яке прийшла скарга. `amateur` і `lab` лишаються
    доступні через `-Preset` у самому скрипті.
    """
    from nyshporka.core import sections as S

    known = set(S.preset_names())
    text = iss_text()
    # Два місця, де набір названий рядком: що майстер ПОВЕРТАЄ і що він
    # ПРИЙМАЄ у тихому режимі (`/PRESET=`). Друге не менш важливе: білий
    # список, який розійшовся з `core.sections`, або відкине правильне ім'я,
    # або пропустить неправильне далі — у `nysh init`, на останній крок.
    # Лише функція набору: `Result :=` є й у `LangCode()` — там коди мов.
    fn = text[text.index("function SelectedPreset"):]
    fn = fn[:fn.index("\nend;")]
    used = set(re.findall(r"Result\s*:=\s*'([a-z]+)'", fn))
    used |= set(re.findall(r"Quiet\s*<>\s*'([a-z]+)'", text))
    assert used, "у майстрі не знайдено жодного набору — розбір зламався"
    assert used <= known, (
        f"майстер пропонує набір, якого немає в `core.sections`: {used - known}")


def test_iss_passes_only_flags_the_script_declares() -> None:
    """🔴 Перейменований параметр скрипта лишає майстер зі старим іменем.

    PowerShell тоді каже «A parameter cannot be found that matches parameter
    name 'Preset'» — у вікні, яке людина сприймає як технічний шум, після чого
    установлення падає з ненульовим кодом. Тут це ловиться текстом.
    """
    declared = set(re.findall(r"\[string\]\$(\w+)|\[switch\]\$(\w+)",
                              PS1.read_text(encoding="utf-8-sig")))
    names = {a or b for a, b in declared}
    assert names, "не вдалось розібрати param() у windows.ps1"

    # Прапорці, які майстер справді передає: беремо з рядка складання Params.
    passed = set(re.findall(r"' -(\w+)|\s-(\w+) '", iss_text()))
    used = {a or b for a, b in passed} & (names | {"NoProfile", "ExecutionPolicy", "File"})
    ours = used - {"NoProfile", "ExecutionPolicy", "File"}
    assert ours, "майстер не передає жодного параметра скрипта — розбір зламався"
    assert ours <= names, (
        f"майстер передає те, чого `windows.ps1` не оголошує: {ours - names}")


def test_the_installer_pins_the_version_it_is_named_after() -> None:
    """🔴 Файл, названий однією версією, ставив іншу.

    `nyshporka-0.6.0-setup.exe` показує 0.6.0 у «Програмах і засобах» — і доти
    ставив те, що лежало на PyPI того дня. Це рівно та вада, проти якої в
    релізному воркфлоу вже стоїть приймач «версія колеса == тег» із докстрінгом
    «реліз v0.2.0, всередині якого 0.1.0: pip поставить друге, а людина
    шукатиме перше й вирішить, що зламався pip». `.exe` відтворював її на
    поверхню вище, де людина навіть не має чим перевірити.

    Перевірено наскрізно: зібраний із `/DAppVersion=0.6.0` інсталятор ставить
    саме 0.6.0, хоча на PyPI вже 0.6.2.

    ⚠ Пін чіпляється лише до ОБЧИСЛЕНОГО складу. Хто задав `-Source` руками,
    уже сказав, що саме ставить; дописати туди `==` означало б зіпсувати чужу
    специфікацію.
    """
    assert "-Version {#AppVersion}" in iss_text(), (
        "майстер не передає свою версію — `.exe` знову ставитиме «останню»")
    ps1 = PS1.read_text(encoding="utf-8-sig")
    assert '$Source = "$Source==$Version"' in ps1, (
        "`windows.ps1` більше не застосовує пін")
    head = ps1[:ps1.index("$Source = \"$Source==$Version\"")]
    assert head.rstrip().endswith("else { 'nyshporka[app,archives,htr]' }") or         "if (-not $Source)" in head[-400:], (
        "пін виїхав за межі гілки обчисленого складу — він зіпсує явний -Source")


def test_iss_never_makes_a_second_desktop_shortcut() -> None:
    """🔴 Без `-NoLauncher` на столі опиняються ДВА ярлики.

    `windows.ps1` кладе свій `Нишпорка.lnk` сам; майстер кладе власний, бо
    інакше не зміг би прибрати його при деінсталяції. Обидва разом дають
    другий ярлик, який після видалення застосунку лишається вести в нікуди.
    """
    assert "-NoLauncher" in iss_text(), (
        "майстер не глушить ярлик, який кладе сам скрипт")


def test_iss_uninstall_never_touches_the_research() -> None:
    """🔴🔴 У робочому просторі лежить робота людини, а не дані застосунку.

    Скани, прочитане, транскрибовані описи — і середовище рушіїв на кілька
    гігабайтів, яке `setup/doctor.py` створює ПРЯМО В ПРОСТОРІ. Деінсталятор
    знімає рівно те, що поставив; усе інше лишається, навіть якщо виглядає як
    сміття.

    Окремо забороняється рекурсивне видалення `{app}`: тека встановлення
    сусідить із `user_data_dir`, і одна необережна `filesandordirs` змила б
    довідники з вагами.
    """
    # ⚠ Дивимось лише на те, що ВИДАЛЯЄ: секцію `[UninstallDelete]` і код
    # деінсталяції. Сторінка «Де жити Нишпорці» законно називає «Документи» як
    # типову теку простору — це вибір місця, а не видалення.
    full = iss_text()
    text = (full[full.index("[UninstallDelete]"):full.index("[Code]")]
            + full[full.index("procedure CurUninstallStepChanged"):])
    for trap in ("{userdocs}", "{localappdata}\\Nyshporka\"",
                 "filesandordirs; Name: \"{app}\""):
        assert trap not in text, (
            f"деінсталятор дотягується до чужого: «{trap}»")


def test_iss_uninstall_takes_what_the_script_put() -> None:
    """🔴 Деінсталятор знімає все, що `windows.ps1` клав у `{app}`.

    Перелік того, що скрипт кладе в теку встановлення, уже записаний один раз —
    `HOME_OWNED` у `setup/uninstall.py`, з якого знімає `nysh uninstall`. Майстер
    знав лише три файли з п'яти: після «Видалити» в `Programs\\Nyshporka`
    лишались `install-trace.txt` і власний uv, і тека не спорожнювалась.
    """
    from nyshporka.setup.uninstall import HOME_OWNED

    text = iss_text()
    section = text[text.index("[UninstallDelete]"):text.index("[Code]")]
    for name in HOME_OWNED:
        assert f'Name: "{{app}}\\{name}' in section, (
            f"майстер при деінсталяції лишає «{name}» у теці встановлення")


def test_iss_is_utf8_without_bom() -> None:
    """⚠ Дзеркало `test_windows_installer_is_utf8_with_bom`, і навмисно НАВПАКИ.

    У `windows.ps1` BOM обов'язковий: без нього PowerShell 5.1 читає файл як
    ANSI. Тут — протилежне: Inno Setup з 6.3 читає `.iss` у UTF-8 без BOM, і
    саме без BOM файл лежить. Два сусідні файли з протилежною вимогою — рівно
    те місце, де наступний агент «вирівняє» їх і зламає один із двох, тож
    вимога записана приймачем, а не лише коментарем.
    """
    raw = ISS.read_bytes()
    assert not raw.startswith(b"\xef\xbb\xbf"), (
        "у `.iss` з'явився BOM — на Inno < 6.3 це кракозябри в усьому майстрі")
    raw.decode("utf-8")  # кине UnicodeDecodeError, якщо кодування зіпсували


def test_iss_names_the_minimum_inno_version() -> None:
    """⚠ Стара збірка Inno ламає МОВУ, а не збірку.

    До 6.3 `.iss` без BOM читається як ANSI, до 6.5 немає `Ukrainian.isl` —
    і те, і те помітно лише тому, хто завантажив готовий `.exe`. Тому версія
    вимагається директивою `#if VER`, яка падає на компіляції.
    """
    assert "EncodeVer(6,5,0)" in iss_text(), (
        "з `.iss` зникла вимога мінімальної версії Inno Setup")


def test_a_failed_install_leaves_its_reason_for_the_wizard() -> None:
    """🔴 Текст помилки мусить пережити вікно PowerShell.

    Майстер запускає скрипт у власній консолі, яка закривається разом із ним;
    звіт користувача 06.09.2026: «установлення не завершилось, код 1, текст
    помилки лишився в повершелі» — тобто ніде. Контракт: скрипт при відмові
    пише `install-error.txt` (і повний `install.log`), майстер читає файл у
    своє повідомлення і передає `-Wizard`, щоб скрипт ще й показав вікно.
    """
    ps1 = PS1.read_text(encoding="utf-8-sig")
    iss = iss_text()
    assert re.search(r"^\s*trap\s*\{", ps1, re.M), "у windows.ps1 немає trap на відмову"
    assert "install-error.txt" in ps1 and "Start-Transcript" in ps1
    assert "[switch]$Wizard" in ps1 and "' -Wizard'" in iss
    assert "LoadStringFromFile(ExpandConstant('{app}\\install-error.txt')" in iss, (
        "майстер не читає текст помилки зі скрипта")
    assert "лишився у вікні PowerShell" not in iss, (
        "майстер знову відсилає до вікна, якого вже немає")
    # Успішний шлях закриває журнал явно — інакше він обривається на `exit 0`.
    assert ps1.rstrip().endswith("exit 0") and "Stop-Transcript" in ps1
    # Передперевірка запуску з профілю стоїть ДО першого завантаження, а
    # порада «від імені адміністратора» в майстрі — лише без підвищення.
    assert ps1.index("_probe.exe") < ps1.index("uv-x86_64-pc-windows-msvc.zip")
    assert "if not IsAdmin then" in iss


def test_iss_compiles() -> None:
    """🔴 Головний приймач: `.iss` мусить збиратись.

    Лінтера для Inno Setup не існує, тож єдиний спосіб дізнатись, що файл
    працездатний, — покликати компілятор. Він ловить цілий клас вад, який
    текстові перевірки не бачать: невідома директива, поламана секція, помилка
    Pascal у `[Code]`, посилання на `{code:X}` неоголошеної функції.

    ⚠ Пак довідників при цьому не потрібен: `skipifsourcedoesntexist` у `.iss`
    навмисно дозволяє збірку без нього, інакше приймач не міг би працювати в
    того, хто не має `gh auth`.
    """
    if os.name != "nt":
        pytest.skip("Inno Setup — інструмент Windows")
    iscc = None
    for base in (os.environ.get("PROGRAMFILES(X86)"), os.environ.get("PROGRAMFILES"),
                 str(Path(os.environ.get("LOCALAPPDATA", "")) / "Programs")):
        if not base:
            continue
        candidate = Path(base) / "Inno Setup 6" / "ISCC.exe"
        if candidate.exists():
            iscc = candidate
            break
    if iscc is None:
        iscc = shutil.which("ISCC")
    if iscc is None:
        pytest.skip("Inno Setup недоступний")

    out = Path(os.environ.get("TEMP", ".")) / "nysh-iss-check"
    out.mkdir(parents=True, exist_ok=True)
    try:
        r = subprocess.run(
            [str(iscc), "/DAppVersion=0.0.0", f"/O{out}", str(ISS)],
            capture_output=True, text=True, encoding="utf-8", errors="replace")
        assert r.returncode == 0, f"`.iss` не збирається:\n{r.stdout}\n{r.stderr}"
        # 🌐 Мовний файл без частини повідомлень Inno не валить, а лише
        # попереджає й показує ті рядки англійською посеред румунського майстра.
        warns = [ln for ln in (r.stdout + r.stderr).splitlines() if ln.startswith("Warning")]
        assert not warns, "компілятор попереджає:\n" + "\n".join(warns[:20])
    finally:
        shutil.rmtree(out, ignore_errors=True)


# ── 🌐 мови майстра й скрипта ───────────────────────────────────────────────
#: Ті самі мови, що на порталі й у консолі (`core/strings.js`, `LANGS`).
LANGS = ("uk", "en", "pl", "ro", "fr", "de", "it", "es", "he", "ru")


def _iss_languages() -> list[str]:
    """Імена мов `[Languages]` — і ввімкнених, і під `#ifdef WITH_RU`."""
    text = iss_text()
    section = text[text.index("[Languages]"):text.index("[CustomMessages]")]
    return re.findall(r'^Name: "(\w+)"', section, re.M)


def test_iss_has_every_portal_language() -> None:
    """Майстер говорить тими самими мовами, що портал і консоль.

    `LangCode()` переводить ім'я мови Inno в код для `windows.ps1 -Lang`:
    мова без цього рядка дала б вікно PowerShell українською посеред,
    скажімо, польського майстра.
    """
    names = _iss_languages()
    assert len(names) == len(LANGS), f"мов у майстрі {names}, а треба {LANGS}"
    text = iss_text()
    codes = set(re.findall(r"ActiveLanguage = '\w+' then Result := '(\w+)'", text))
    assert codes | {"uk"} == set(LANGS), f"LangCode() знає лише {sorted(codes)}"
    assert "Romanian.isl" in text and (ROOT / "install" / "lang" / "Romanian.isl").exists(), (
        "румунського файла мов немає серед офіційних Inno — він має лежати поруч")


def test_iss_custom_messages_exist_in_every_language() -> None:
    """Повідомлення без перекладу Inno показує порожнім рядком, а не українським."""
    text = iss_text()
    section = text[text.index("[CustomMessages]"):text.index("[Files]")]
    keys: dict[str, set[str]] = {}
    for lang, key in re.findall(r"^(\w+)\.(\w+)=", section, re.M):
        keys.setdefault(lang, set()).add(key)
    assert set(keys) == set(_iss_languages()), f"мови в [CustomMessages]: {sorted(keys)}"
    base = keys["ukrainian"]
    for lang, ks in keys.items():
        assert ks == base, f"{lang}: різниця з українською {sorted(ks ^ base)}"
    used = set(re.findall(r"CustomMessage\('(\w+)'\)|\{cm:(\w+)", text))
    used = {a or b for a, b in used} - {"CreateDesktopIcon", "AdditionalIcons",
                                        "UninstallProgram", "LaunchProgram"}
    assert used <= base, f"ужито без запису в [CustomMessages]: {sorted(used - base)}"


def test_iss_has_no_untranslated_literals() -> None:
    """Напис, вписаний у секцію чи `[Code]` прямо, лишиться українським у всіх мовах.

    Дозволено: коментарі, директиви препроцесора (бачить лише той, хто збирає),
    `[CustomMessages]` і назва застосунку (бренд, пише себе кирилицею).
    """
    cyr = re.compile(r"[а-яіїєґА-ЯІЇЄҐ]")
    text = iss_text()
    text = text[:text.index("[CustomMessages]")] + text[text.index("[Files]"):]
    bad = []
    for n, line in enumerate(text.splitlines(), 1):
        s = line.strip()
        if not s or s.startswith((";", "//", "#")) or s.startswith("VersionInfoDescription="):
            continue
        code = s.split("//")[0]
        if cyr.search(code):
            bad.append(f"{n}: {s[:100]}")
    assert not bad, "неперекладений напис у майстрі:\n" + "\n".join(bad)


def _ps1_tables() -> dict[str, dict[str, str]]:
    text = PS1.read_text(encoding="utf-8-sig")
    block = text[text.index("$Msg = @{"):text.index("function M {")]
    out: dict[str, dict[str, str]] = {}
    for lang, body in re.findall(r"^    (\w+) = @\{\r?\n(.*?)^    \}", block, re.M | re.S):
        out[lang] = {k.replace("''", "'"): v.replace("''", "'") for k, v in
                     re.findall(r"^        '((?:[^']|'')*)' = '((?:[^']|'')*)'\r?$", body, re.M)}
    return out


def test_windows_ps1_messages_complete() -> None:
    """Кожна мова скрипта має всі ключі української, з тими самими `{0}`.

    🔴 Зайва фігурна дужка в тексті — не косметика: `-f` на ній кидає
    FormatException, і установлення падає на рядку, що мав лише щось сказати.
    """
    tables = _ps1_tables()
    assert set(tables) == set(LANGS), f"мови скрипта: {sorted(tables)}"
    uk = tables["uk"]
    assert len(uk) > 50, "таблицю повідомлень не розібрано"
    for lang, d in tables.items():
        assert set(d) == set(uk), f"{lang}: різниця {sorted(set(d) ^ set(uk))}"
        for k, v in d.items():
            assert sorted(re.findall(r"\{\d\}", v)) == sorted(re.findall(r"\{\d\}", uk[k])), (
                f"{lang} {k}: підстановки не збігаються — {v}")
            rest = re.sub(r"\{\d\}", "", v)
            assert "{" not in rest and "}" not in rest, f"{lang} {k}: дужка зламає -f"
    text = PS1.read_text(encoding="utf-8-sig")
    used = set(re.findall(r"\bM '([\w.]+)'", text))
    assert used and used <= set(uk), f"ужито без запису: {sorted(used - set(uk))}"
    assert set(uk) - used == set(), f"записано, але не вжито: {sorted(set(uk) - used)}"


def test_windows_ps1_says_nothing_in_ukrainian_directly() -> None:
    """Кожен `Say`/`throw` іде через `M` — інакше рядок лишиться українським."""
    cyr = re.compile(r"[а-яіїєґА-ЯІЇЄҐ]")
    text = PS1.read_text(encoding="utf-8-sig")
    body = text[text.index("function M {"):]
    bad = [line.strip() for line in body.splitlines()
           if re.match(r"\s*(Say|throw|Write-Host)\b", line) and cyr.search(line)]
    assert not bad, "напис поза таблицею:\n" + "\n".join(bad)


def test_iss_defaults_to_the_full_set_and_one_folder() -> None:
    """🔴 Рішення дослідника 16.10.2026: типово ставиться ВСЕ, а легкий набір —
    свідомий вибір; і все лягає в одну обрану теку, а не в профіль на C:."""
    text = iss_text()
    assert "PresetPage.SelectedValueIndex := PRESET_RESEARCHER" in text
    assert "Result := 'researcher';" in text
    # 🔴 оновлення не перепитує набір: береться з попередньої установки,
    # інакше типове «Усе» перевело б легкий набір на гігабайти рушіїв
    assert "PrevPreset := Lowercase(GetIniString('nyshporka', 'preset'" in text
    assert "((PageID = PresetPage.ID) and (PrevPreset <> ''))" in text
    # обрана тека доходить до скрипта, а простір — це вона ж
    assert "WorkspaceFlag()" in text and "' -Workspace \"'" in text
    assert "AddBackslash(SpaceDir) + '.program'" in text
