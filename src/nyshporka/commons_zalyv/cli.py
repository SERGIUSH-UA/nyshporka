"""`nysh commons` — віддати справу власної зйомки на Wikimedia Commons своїм обліковим записом.

🔴 Згода й вхід — лише людина у своєму терміналі: файл стає публічним назавжди, під її іменем.
Агентові доступне `--sukhyi`: усі перевірки, назва файла й сторінка опису, без заливки.
"""
from __future__ import annotations

import sys
from pathlib import Path

import typer

from nyshporka import brand
from nyshporka.cli_emit import untrusted as _e
from nyshporka.core.routes import route

app = typer.Typer(help="Wikimedia Commons: віддати справу власної зйомки своїм обліковим записом.",
                  no_args_is_help=True)
console = brand.console()

_BOTPASSWORDS = "https://commons.wikimedia.org/wiki/Special:BotPasswords"


def _terminal() -> bool:
    return sys.stdin.isatty() and sys.stdout.isatty()


def _mb(n: int) -> str:
    return f"{n / 1048576:.1f} МБ" if n < 2 << 30 else f"{n / (1 << 30):.2f} ГБ"


@app.command("login")
@route("commons login", skill="share-case", mutates=True, tier="rare",
       when="людина заводить свій обліковий запис Commons (ботпароль) для заливки справ")
def login_cmd() -> None:
    """Ботпароль Commons — у сховище паролів системи. Лише людина у своєму терміналі."""
    import getpass

    from nyshporka.commons_zalyv import oblik
    from nyshporka.commons_zalyv.api import Commons, ZalyvError

    if not _terminal():
        console.print("[warn]![/warn] обліковий запис Commons заводить лише людина у своєму "
                      "терміналі: заливки підуть під її іменем. Попросіть людину набрати "
                      "`nysh commons login` самій.")
        raise typer.Exit(code=1)
    console.print("Потрібен [bold]ботпароль[/bold], а не пароль акаунта:")
    console.print(f"  1. увійдіть на Commons і відкрийте {_BOTPASSWORDS}")
    console.print("  2. назва бота, напр. [bold]nyshporka[/bold]; права — «Basic rights» і "
                  "«Upload new files»; створити")
    console.print("  3. нижче — ім'я «Акаунт@nyshporka» і показаний пароль")
    try:
        user = input("Ім'я ботпароля: ").strip()
        password = getpass.getpass("Ботпароль (не видно): ").strip()
    except (KeyboardInterrupt, EOFError):
        console.print("скасовано")
        raise typer.Exit(code=1) from None
    if "@" not in user or not password:
        console.print("[warn]![/warn] ім'я має вигляд «Акаунт@НазваБота», пароль — непорожній")
        raise typer.Exit(code=1)
    try:
        with Commons() as c:
            akaunt = c.uviity(user, password)
            try:
                c.perevirka_prav()
                prava = ""
            except ZalyvError as exc:
                prava = str(exc)
    except ZalyvError as exc:
        console.print(f"[warn]![/warn] {_e(exc)}")
        raise typer.Exit(code=1) from None
    oblik.zberehty(user, password)
    if prava:
        console.print(f"[warn]⚠[/warn] {_e(prava)}")
    console.print(f"✅ вхід на Commons: [bold]{_e(akaunt)}[/bold]; ботпароль — у сховищі паролів "
                  f"системи. Відкликати: {_BOTPASSWORDS} або `nysh commons logout`")


@app.command("logout")
@route("commons logout", skill="share-case", mutates=True, tier="rare",
       when="прибрати обліковий запис Commons із цієї машини")
def logout_cmd() -> None:
    """Прибрати ботпароль Commons зі сховища паролів системи."""
    from nyshporka.commons_zalyv import oblik

    bulo = oblik.zabuty()
    console.print(f"прибрано: {_e(bulo)}" if bulo else "обліку Commons тут і не було")


@app.command("stan")
@route("commons stan", skill="share-case", tier="rare",
       when="чи заведено обліковий запис Commons на цій машині")
def stan_cmd() -> None:
    """Яким обліковим записом Commons заливатиме ця машина."""
    from nyshporka.commons_zalyv import oblik

    imia = oblik.imia()
    console.print(f"Commons: [bold]{_e(imia)}[/bold]" if imia
                  else "обліку Commons немає — людина заводить: `nysh commons login`")


@app.command("sprava")
@route("commons sprava", skill="share-case", mutates=True, tier="rare",
       when="віддати справу власної чи купленої зйомки на Wikimedia Commons (згода людини)")
def sprava_cmd(
    teka: str = typer.Argument(..., help="тека справи з кадрами й паспортом"),
    sukhyi: bool = typer.Option(False, "--sukhyi",
                                help="лише перевірки, назва й сторінка опису — нічого не заливати"),
) -> None:
    """Справа власної чи купленої зйомки → PDF без перестискання → Commons → адреса в паспорт.

    Лише людина у своєму терміналі: файл стає публічним назавжди під її обліковим записом.
    Агентові — `--sukhyi`."""
    import tempfile

    from nyshporka.commons_zalyv import oblik
    from nyshporka.commons_zalyv import pdf as P
    from nyshporka.commons_zalyv import sprava as S
    from nyshporka.commons_zalyv.api import Commons, ZalyvError, sha1_faila

    try:
        s = S.pereviryty(Path(teka))
    except ZalyvError as exc:
        console.print(f"[warn]![/warn] {_e(exc)}")
        raise typer.Exit(code=1) from None
    console.print(f"справа: [bold]{_e(s.shyfra)}[/bold] · {_e(s.roky)} · кадрів {len(s.kadry)} "
                  f"· ~{_mb(s.baitiv)}")
    console.print(f"назва на Commons: [bold]{_e(s.nazva_failu)}[/bold]")
    if sukhyi:
        console.print("сторінка опису:")
        console.print(_e(s.storinka()), markup=False, highlight=False)
        console.print("[dim]нічого не залито (--sukhyi)[/dim]")
        return
    if not _terminal():
        console.print("[warn]![/warn] віддати справу на Commons може лише людина у своєму "
                      "терміналі: файл стане публічним назавжди під її іменем. Попросіть людину "
                      f"набрати `nysh commons sprava {_e(teka)}` самій; перевірити — `--sukhyi`.")
        raise typer.Exit(code=1)
    try:
        ob = oblik.vziaty()
    except oblik.OblikError as exc:
        console.print(f"[warn]![/warn] {_e(exc)}")
        raise typer.Exit(code=1) from None
    console.print(f"Обліковий запис Commons: [bold]{_e(ob.user.split('@', 1)[0])}[/bold].")
    console.print("Скан справи стане [bold]публічним для всіх і назавжди[/bold]: видалити файл із "
                  "Commons можна лише через обговорення спільноти.")
    console.print("Під вашим іменем на Commons стоятиме твердження, що документ — суспільне "
                  "надбання за законом України ({{PD-Ukraine}}: офіційний документ органу влади), "
                  "а ваше фото — його точне відтворення без нових авторських прав.", markup=False)
    console.print("Віддавайте лише зйомку, яку зробили чи купили самі, і лише якщо згодні з "
                  "публікацією.")
    try:
        vidpovid = input("Віддати справу на Commons? Напишіть «так»: ")
    except (KeyboardInterrupt, EOFError):
        vidpovid = ""
    if vidpovid.strip().lower() != "так":
        console.print("скасовано — нічого не залито")
        raise typer.Exit(code=1)

    with tempfile.TemporaryDirectory(prefix="nysh-commons-") as tmp:
        fail = Path(tmp) / "sprava.pdf"
        try:
            with Commons() as c:
                c.uviity(ob.user, ob.password)
                c.perevirka_prav()  # до збирання PDF: свіжий акаунт фільтр Commons не пустить
                storinok = P.zibraty(s.kadry, fail)
                sha1 = sha1_faila(fail)
                console.print(f"PDF: {storinok} стор. · {_mb(fail.stat().st_size)}")
                vzhe = c.za_sha1(sha1)
                if vzhe:
                    zapys = c.fail(vzhe[0])
                    if zapys is None:
                        raise ZalyvError(f"Commons назвав {vzhe[0]}, але файла не видно")
                    console.print(f"такий самий файл на Commons уже є: {_e(zapys.nazva)} — не "
                                  "заливаю, записую його адресу")
                else:
                    krok = {"v": -1}

                    def _hid(zrobleno: int, usoho: int) -> None:
                        v = zrobleno * 10 // max(usoho, 1)
                        if v != krok["v"]:
                            krok["v"] = v
                            console.print(f"  … {zrobleno * 100 // max(usoho, 1)} %")

                    zapys = c.zalyty(fail, s.nazva_failu, s.storinka(),
                                     "Nyshporka: справа власної зйомки, згода автора",
                                     sha1=sha1, on_chunk=_hid)
        except ZalyvError as exc:
            console.print(f"[warn]![/warn] {_e(exc)}")
            raise typer.Exit(code=1) from None
    S.zapysaty(s, zapys.nazva, zapys.url, user=ob.user.split("@", 1)[0], sha1=zapys.sha1,
               storinok=storinok)
    console.print(f"✅ {_e(zapys.nazva)}\n   {_e(zapys.url)}")
    console.print("адресу записано в паспорт справи; далі: [bold]nysh cases build[/bold], і "
                  "наступний [bold]nysh share push[/bold] повезе посилання в Супрягу")
