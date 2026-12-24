<#
    Нишпорка — установлення на Windows без адміністратора й без Python.

    🔴 Python СИСТЕМНИЙ не використовується взагалі. Не з педантизму: на
    робочих машинах його або немає, або він 3.9 з магазину, або він уже
    зайнятий чужим проєктом і має несумісні пакети. Кожен із цих випадків дає
    поломку, яку генеалог зі сканами діагностувати не може. Тому інсталятор
    приносить `uv`, а `uv` приносить власний інтерпретатор.

    🔴 Усе кладеться в профіль користувача (%LOCALAPPDATA%). Права
    адміністратора не потрібні й не просяться: застосунок працює з файлами
    однієї людини і нічого системного не чіпає.

    Запуск із клону репозиторію:
        powershell -ExecutionPolicy Bypass -File install\windows.ps1

    Запуск без клону — завантажити файл і запустити (саме це дають агентові):
        irm https://raw.githubusercontent.com/SERGIUSH-UA/nyshporka/main/install/windows.ps1 -OutFile "$env:TEMP\nysh-install.ps1"
        powershell -ExecutionPolicy Bypass -File "$env:TEMP\nysh-install.ps1" -Preset catalog
    Пак довідників за замовчуванням береться з останнього релізу catalog-*
    (звірений sha256); не ставити його зовсім — `-NoCatalog`.

    🔴 Через конвеєр (`irm … | iex`) цей файл НЕ запускається, і відмова
    виглядає як десяток помилок розбору в шапці. Причина — BOM: він тут
    обов'язковий (див. коментар про UTF-8 нижче), `Invoke-RestMethod` віддає
    його як перший символ рядка, і ні `iex`, ні `[scriptblock]::Create` після
    цього вміст не розбирають. Перевірено на 5.1: без BOM той самий текст
    розбирається, з BOM — ні, незалежно від того, що стоїть у першому рядку.
#>
[CmdletBinding()]
param(
    [string]$Home_ = "$env:LOCALAPPDATA\Nyshporka",
    [string]$Source = "",
    # Які частини застосунку ставимо (`nysh sections`).
    # 🔴 Від цього залежить НЕ лише вигляд шапки, а й вага встановлення:
    # читання рукопису тягне torch (~2.5 ГБ), і той, хто прийшов подивитись
    # каталог справ, платити за нього гігабайтами не повинен. Змінити набір
    # можна будь-коли — але доставити рушії тоді доведеться окремим кроком.
    [ValidateSet('catalog', 'amateur', 'researcher', 'lab')]
    [string]$Preset = 'researcher',
    # Пін версії пакета. Порожньо — остання з PyPI (так зручніше тому, хто
    # запускає скрипт руками й хоче свіже).
    # 🔴 Майстер `.exe` передає сюди СВОЮ версію, і це не педантизм: файл
    # називається `nyshporka-0.6.2-setup.exe`, показує 0.6.2 у «Програмах і
    # засобах» — і мусить поставити 0.6.2, а не те, що лежить на PyPI сьогодні.
    # Та сама вада, проти якої в релізі вже стоїть приймач «версія колеса ==
    # тег»: реліз, усередині якого інша версія, читається як зламаний pip.
    [string]$Version = "",
    [switch]$NoLauncher,
    # Показати, що буде зроблено, і вийти. Симетрія з `--dry-run` в
    # `install/unix.sh`: людина має право подивитись, що чіпатимуть на її
    # машині, ДО того, як щось завантажилось.
    [switch]$DryRun,
    # Не брати пак довідників з останнього релізу `catalog-*`, коли його немає
    # поруч (офлайн-машина; свій пак поставлять окремо `nysh catalog install
    # --from`). Те саме робить змінна `NYSH_NO_CATALOG=1`, як в `unix.sh`.
    [switch]$NoCatalog,
    # Не доставляти рушії читання й моделі письма (`nysh htr install`,
    # `nysh models get`) — для того, хто поставить їх пізніше сам. Набір
    # `catalog` їх не ставить і без цього прапорця.
    [switch]$NoEngines,
    # Куди uv ставить керовані інтерпретатори. Порожньо — `<Home_>\python`.
    # 🔴 Не типовий `%APPDATA%\uv\python`: там uv робить junction на мінорну
    # версію, і Windows з перенаправленим AppData / OneDrive відмовляється його
    # проходити — os error 448 (14.10.2026, astral-sh/uv#19622, #19616). Якщо
    # 448 і в теці профілю — вказати теку поза ним: `-PythonDir D:\Nyshporka\python`.
    [string]$PythonDir = "",
    # Простір дослідження, тобто тека, яку людина обрала в майстрі (`.exe`).
    # 🔴 Задано — розкладка «одна тека» (з 0.32): `$Home_` = `<простір>\.program`,
    # і туди ж лягають середовище застосунку, команда, кеш uv, довідники й ваги.
    # Доти середовище й кеш uv мовчки йшли в профіль на C:, простір — у
    # «Документи», і C: закінчився посеред встановлення (відеоурок, 16.10.2026).
    # Порожньо — як досі: простір назве `nysh init`, uv — свої типові теки.
    [string]$Workspace = "",
    # Запуск із майстра `.exe`: консоль зникає разом зі скриптом, тож помилку
    # треба показати вікном, яке переживе консоль.
    [switch]$Wizard,
    # Мова виводу: uk | en | pl | ro | fr | de | it | es | ru. Порожньо — мова Windows.
    [string]$Lang = ''
)

# ── мова виводу ──────────────────────────────────────────────────────────────
# 🌐 Ті самі мови, що на порталі й у консолі. Майстер `.exe` передає свою
# (`-Lang`); запуск руками бере мову інтерфейсу Windows. Вимкнена мова
# (`$LangsOff`, дзеркало `VYMKNENI` порталу) сама не вибирається, лише явно.
# Мова, якої тут немає, — українська: так само, як у консолі.
# ⚠ Тексти — для `-f`: підстановки `{0}`, `{1}`; інших фігурних дужок у них
# бути не може (ловить `test_windows_ps1_messages_complete`).
$Langs = @('uk', 'en', 'pl', 'ro', 'fr', 'de', 'it', 'es', 'he', 'ru')
$LangsOff = @('ru')
if (-not $Lang) {
    try { $Lang = (Get-UICulture).TwoLetterISOLanguageName } catch { $Lang = 'uk' }
    if ($LangsOff -contains $Lang) { $Lang = 'uk' }
}
$Lang = "$Lang".ToLowerInvariant()
if ($Langs -notcontains $Lang) { $Lang = 'uk' }

$Msg = @{
    uk = @{
        'brand.tag' = 'Читає рукопис. Приносить знайдене.'
        'hdr.dir' = '  тека: {0}'
        'dry.uv.have' = 'uv                 уже є: {0}'
        'dry.uv.get' = 'uv                 буде завантажено в {0}'
        'dry.python' = 'Python 3.12        керований, у {0}; ні в PATH, ні в реєстрі його не буде'
        'dry.app' = 'Нишпорка           {0}'
        'dry.preset' = 'набір {0}'
        'dry.app2' = '                   в ізольованому середовищі інструмента uv'
        'dry.cmd' = 'команда nysh       {0}'
        'dry.trace' = 'слід інсталятора   {0}'
        'dry.space' = 'простір досліджень тека, яку назве «nysh init»'
        'dry.space.at' = 'простір досліджень {0}'
        'dry.one' = 'середовище, кеш uv, довідники й ваги — у {0}'
        'dry.eng1' = 'рушії читання      nysh htr install — torch під відеокарту NVIDIA, якщо драйвер її'
        'dry.eng2' = '                   показує, інакше під процесор (~2.5–4 ГБ, у теці простору)'
        'dry.models' = 'моделі письма      nysh models get (~215 МБ, sha256 звіряється)'
        'dry.why.own' = 'свої, NYSHPORKA_HTR_VENV={0}'
        'dry.eng.no' = 'рушії читання      не ставляться ({0})'
        'dry.cat.no' = 'довідники          не ставляться (-NoCatalog / NYSH_NO_CATALOG=1)'
        'dry.cat' = 'довідники          з останнього релізу catalog-* (звірка sha256), якщо немає поруч'
        'dry.path.no' = 'PATH користувача   не чіпається (NYSH_NO_MODIFY_PATH=1)'
        'dry.path' = 'PATH користувача   один допис «{0}», якщо теки там ще немає'
        'dry.done' = 'Нічого не зроблено — це -DryRun.'
        'admin.1' = '  ⚠ Запуск із правами адміністратора. Усе стане в профіль користувача'
        'admin.3' = '    Якщо працювати буде інший користувач — йому команда nysh і ярлики'
        'admin.4' = '    не дістануться; встановлюйте з-під його облікового запису.'
        'preflight' = 'Передперевірка: програми з профілю користувача ({0}) на цій машині НЕ ЗАПУСКАЮТЬСЯ — схоже на політику AppLocker/SRP або правило ASR. Нишпорка ставиться в профіль без прав адміністратора, тож тут вона не працюватиме. Варіанти: запустити інсталятор правою кнопкою миші → «Запустити від імені адміністратора» (тоді все стане в профіль адміністратора), або попросити ІТ дозволити запуск із {0} і {1}.'
        'uv.have' = '✓ uv уже є: {0}'
        'err.uv' = 'uv не встановився у {0}'
        'err.uvsum' = 'uv {0}: контрольна сума архіву не збіглася — завантаження пошкоджене або підмінене'
        'err.python' = 'не вдалося встановити Python 3.12 (uv повернув {0})'
        'py.mirror' = '  uv не докачав архів Python — качаю його засобами Windows і ставлю з диска'
        'app.get' = '⬇ Нишпорка ({0})…'
        'err.app' = 'не вдалося встановити {0} (uv повернув {1})'
        'app.ok' = '✓ Нишпорка'
        'nocmd.1' = '✗ пакет установлено, але команди немає: {0}'
        'nocmd.2' = '  надішліть, будь ласка, вивід `uv tool list` — це вада інсталятора,'
        'nocmd.3' = '  а не вашої машини'
        'err.nocmd' = 'nysh не знайдено після встановлення'
        'info.fail' = '⚠ не вдалося записати {0} — ярлики доведеться створити вручну'
        'err.init' = 'не вдалося створити робочий простір (nysh повернув {0})'
        'eng.get' = '⬇ рушії читання (torch під вашу карту, ~2.5–4 ГБ — кілька хвилин)…'
        'eng.fail' = '⚠ рушії читання не зібрались (nysh повернув {0}) — повторити: nysh htr install'
        'models.get' = '⬇ моделі письма…'
        'models.fail' = '⚠ моделі письма не завантажились (nysh повернув {0}) — повторити: nysh models get'
        'eng.err' = '⚠ рушії читання не доставлено: {0}'
        'eng.retry' = '  повторити: nysh htr install, потім nysh models get'
        'eng.foreign' = 'ℹ рушії читання вказано змінною NYSHPORKA_HTR_VENV — не чіпаю: {0}'
        'eng.ok' = '✓ рушії читання й моделі письма'
        'cat.list' = '⚠ не вдалось прочитати перелік релізів GitHub — мережа чи ліміт API'
        'cat.none' = '⚠ жодного релізу catalog-* не знайдено'
        'cat.nosum' = '⚠ реліз {0}: асет без контрольної суми sha256 — качати без звірки не можна'
        'cat.nourl' = '⚠ реліз {0}: не знайдено посилання на завантаження'
        'cat.dl' = '⚠ не вдалось завантажити пак довідників ({0})'
        'cat.sum' = '⚠ контрольна сума пака довідників ({0}) не збіглася — не встановлюю'
        'cat.ok' = '✓ пак довідників {0}: встановлено (sha256 звірено)'
        'cat.same' = '✓ пак довідників {0}: уже стоїть, не качаю'
        'cat.refused' = '⚠ «nysh catalog install» відмовив на паку {0}'
        'cat.err' = '⚠ пак довідників з релізу не поставлено: {0}'
        'cat.skip' = 'ℹ довідники не ставляться (-NoCatalog / NYSH_NO_CATALOG=1)'
        'cat.missing' = '⚠ довідників поруч немає — пошук по каталогах архівів буде недоступний'
        'cat.take' = '  взяти: {0}'
        'cat.next' = '  далі:  nysh catalog install --from <завантажений zip>'
        'desk.ok' = '✓ ярлик на робочому столі'
        'trace.fail' = '⚠ не вдалося записати {0} — «nysh uninstall» питатиме шляхи'
        'sum.title' = 'Змінено на цій машині:'
        'sum.dir' = '  тека        {0}'
        'sum.bin' = '  команда     {0}'
        'sum.file' = '  файл        {0}'
        'sum.path' = '  PATH        допис «{0}» у змінні середовища користувача'
        'sum.space' = '  простір досліджень — тека, яку щойно назвав «nysh init»'
        'sum.undo' = '  зняти все це: nysh uninstall'
        'done' = 'Готово.'
        'reopen.1' = '  ⚠ Закрийте це вікно й відкрийте нове — команди нижче працюють там.'
        'reopen.2' = '    У вікнах, відкритих до встановлення, «nysh» не знайдеться.'
        'reopen.3' = '    Якщо й у новому не знайдеться — перезапустіть комп''ютер.'
        'next' = 'Далі:'
        'next.serve' = '  nysh serve            відкрити застосунок у браузері'
        'next.look' = '  nysh look <тека>      подивитись, що за скани'
        'next.htr' = '  nysh htr install      зібрати рушії читання (torch під вашу карту)'
        'next.models' = '  nysh models get       завантажити моделі письма'
        'next.doctor' = '  nysh doctor           перевірити те, що ламається тихо'
        'trap.error' = 'Помилка: {0}'
        'trap.line' = '   (рядок {0} інсталятора)'
        'trap.tail' = 'Останні рядки виводу:'
        'trap.log' = 'Повний журнал: {0}'
        'trap.title' = 'Нишпорка: установлення не завершилось'
        'brand.name' = 'Нишпорка'
        'lnk.desc' = 'Читання рукописних архівних справ'
        'lnk.site' = 'Сайт родини'
        'lnk.site.desc' = 'Сайт роду з канону Нишпорки'
        'err.448' = 'Windows не довіряє теці, куди uv ставить Python (os error 448: перенаправлений AppData чи OneDrive). Поставте Нишпорку наново з текою інтерпретаторів поза профілем: windows.ps1 -PythonDir D:\Nyshporka\python'
    }
    en = @{
        'brand.tag' = 'Reads handwriting. Brings back what it finds.'
        'hdr.dir' = '  folder: {0}'
        'dry.uv.have' = 'uv                 already installed: {0}'
        'dry.uv.get' = 'uv                 will be downloaded to {0}'
        'dry.python' = 'Python 3.12        managed, in {0}; it will not be in PATH or the registry'
        'dry.app' = 'Nyshporka          {0}'
        'dry.preset' = 'preset {0}'
        'dry.app2' = '                   in uv''s isolated tool environment'
        'dry.cmd' = 'nysh command       {0}'
        'dry.trace' = 'installer trace    {0}'
        'dry.space' = 'research space     folder named by “nysh init”'
        'dry.space.at' = 'research space     {0}'
        'dry.one' = 'environment, uv cache, catalogs and weights in {0}'
        'dry.eng1' = 'reading engines    nysh htr install — torch for an NVIDIA graphics card if the driver'
        'dry.eng2' = '                   shows one, otherwise for the CPU (~2.5–4 GB, in the space folder)'
        'dry.models' = 'handwriting models nysh models get (~215 MB, sha256 verified)'
        'dry.why.own' = 'own, NYSHPORKA_HTR_VENV={0}'
        'dry.eng.no' = 'reading engines    not installed ({0})'
        'dry.cat.no' = 'catalogs           not installed (-NoCatalog / NYSH_NO_CATALOG=1)'
        'dry.cat' = 'catalogs           from the latest catalog-* release (sha256 verified), if none nearby'
        'dry.path.no' = 'user PATH          left untouched (NYSH_NO_MODIFY_PATH=1)'
        'dry.path' = 'user PATH          one entry “{0}”, if the folder is not there yet'
        'dry.done' = 'Nothing was done — this is -DryRun.'
        'admin.1' = '  ⚠ Running as administrator. Everything will go into the user profile'
        'admin.3' = '    If another user will work here, they will not get the nysh command or the'
        'admin.4' = '    shortcuts; install from their own account.'
        'preflight' = 'Pre-check: programs from the user profile ({0}) CANNOT RUN on this machine — it looks like an AppLocker/SRP policy or an ASR rule. Nyshporka installs into the profile without administrator rights, so it will not work here. Options: start the installer with a right click → “Run as administrator” (everything then goes into the administrator''s profile), or ask IT to allow running from {0} and {1}.'
        'uv.have' = '✓ uv already installed: {0}'
        'err.uv' = 'uv did not install into {0}'
        'err.uvsum' = 'uv {0}: archive checksum mismatch — the download is damaged or tampered with'
        'err.python' = 'could not install Python 3.12 (uv returned {0})'
        'py.mirror' = '  uv could not download the Python archive — fetching it with Windows and installing from disk'
        'app.get' = '⬇ Nyshporka ({0})…'
        'err.app' = 'could not install {0} (uv returned {1})'
        'app.ok' = '✓ Nyshporka'
        'nocmd.1' = '✗ the package is installed, but the command is missing: {0}'
        'nocmd.2' = '  please send the output of `uv tool list` — this is an installer bug,'
        'nocmd.3' = '  not a problem with your machine'
        'err.nocmd' = 'nysh not found after installation'
        'info.fail' = '⚠ could not write {0} — shortcuts will have to be created by hand'
        'err.init' = 'could not create the workspace (nysh returned {0})'
        'eng.get' = '⬇ reading engines (torch for your card, ~2.5–4 GB — a few minutes)…'
        'eng.fail' = '⚠ reading engines were not built (nysh returned {0}) — retry: nysh htr install'
        'models.get' = '⬇ handwriting models…'
        'models.fail' = '⚠ handwriting models were not downloaded (nysh returned {0}) — retry: nysh models get'
        'eng.err' = '⚠ reading engines were not installed: {0}'
        'eng.retry' = '  retry: nysh htr install, then nysh models get'
        'eng.foreign' = 'ℹ reading engines are set by NYSHPORKA_HTR_VENV — leaving them alone: {0}'
        'eng.ok' = '✓ reading engines and handwriting models'
        'cat.list' = '⚠ could not read the GitHub release list — network or API limit'
        'cat.none' = '⚠ no catalog-* release found'
        'cat.nosum' = '⚠ release {0}: asset has no sha256 checksum — will not download unverified'
        'cat.nourl' = '⚠ release {0}: download link not found'
        'cat.dl' = '⚠ could not download the catalog pack ({0})'
        'cat.sum' = '⚠ checksum of the catalog pack ({0}) does not match — not installing'
        'cat.ok' = '✓ catalog pack {0}: installed (sha256 verified)'
        'cat.same' = '✓ catalog pack {0}: already installed, not downloading'
        'cat.refused' = '⚠ “nysh catalog install” rejected pack {0}'
        'cat.err' = '⚠ catalog pack from the release was not installed: {0}'
        'cat.skip' = 'ℹ catalogs are not installed (-NoCatalog / NYSH_NO_CATALOG=1)'
        'cat.missing' = '⚠ no catalogs nearby — searching the archive catalogs will be unavailable'
        'cat.take' = '  get it: {0}'
        'cat.next' = '  then:   nysh catalog install --from <downloaded zip>'
        'desk.ok' = '✓ desktop shortcut'
        'trace.fail' = '⚠ could not write {0} — “nysh uninstall” will ask for the paths'
        'sum.title' = 'Changed on this machine:'
        'sum.dir' = '  folder      {0}'
        'sum.bin' = '  command     {0}'
        'sum.file' = '  file        {0}'
        'sum.path' = '  PATH        entry “{0}” in the user''s environment variables'
        'sum.space' = '  research space — the folder “nysh init” just named'
        'sum.undo' = '  to undo all of this: nysh uninstall'
        'done' = 'Done.'
        'reopen.1' = '  ⚠ Close this window and open a new one — the commands below work there.'
        'reopen.2' = '    In windows opened before the installation, “nysh” will not be found.'
        'reopen.3' = '    If it is not found in the new one either, restart the computer.'
        'next' = 'Next:'
        'next.serve' = '  nysh serve            open the app in the browser'
        'next.look' = '  nysh look <folder>    see what the scans are'
        'next.htr' = '  nysh htr install      build the reading engines (torch for your card)'
        'next.models' = '  nysh models get       download the handwriting models'
        'next.doctor' = '  nysh doctor           check what breaks silently'
        'trap.error' = 'Error: {0}'
        'trap.line' = '   (installer line {0})'
        'trap.tail' = 'Last lines of output:'
        'trap.log' = 'Full log: {0}'
        'trap.title' = 'Nyshporka: installation did not finish'
        'brand.name' = 'Nyshporka'
        'lnk.desc' = 'Reading handwritten archival records'
        'lnk.site' = 'Family site'
        'lnk.site.desc' = 'The family site built from the Nyshporka canon'
        'err.448' = 'Windows does not trust the folder where uv puts Python (os error 448: redirected AppData or OneDrive). Reinstall Nyshporka with the interpreter folder outside the profile: windows.ps1 -PythonDir D:\Nyshporka\python'
    }
    pl = @{
        'brand.tag' = 'Czyta rękopisy. Przynosi to, co znajdzie.'
        'hdr.dir' = '  folder: {0}'
        'dry.uv.have' = 'uv                 już jest: {0}'
        'dry.uv.get' = 'uv                 zostanie pobrany do {0}'
        'dry.python' = 'Python 3.12        zarządzany, w {0}; nie trafi do PATH ani do rejestru'
        'dry.app' = 'Nyshporka          {0}'
        'dry.preset' = 'zestaw {0}'
        'dry.app2' = '                   w izolowanym środowisku narzędzia uv'
        'dry.cmd' = 'polecenie nysh     {0}'
        'dry.trace' = 'ślad instalatora   {0}'
        'dry.space' = 'przestrzeń badań   folder wskazany przez „nysh init”'
        'dry.space.at' = 'przestrzeń badań   {0}'
        'dry.one' = 'środowisko, pamięć podręczna uv, katalogi i wagi — w {0}'
        'dry.eng1' = 'silniki odczytu    nysh htr install — torch pod kartę NVIDIA, jeśli sterownik'
        'dry.eng2' = '                   ją widzi, w przeciwnym razie pod procesor (~2,5–4 GB, w folderze przestrzeni)'
        'dry.models' = 'modele pisma       nysh models get (~215 MB, sha256 sprawdzany)'
        'dry.why.own' = 'własne, NYSHPORKA_HTR_VENV={0}'
        'dry.eng.no' = 'silniki odczytu    nie są instalowane ({0})'
        'dry.cat.no' = 'katalogi           nie są instalowane (-NoCatalog / NYSH_NO_CATALOG=1)'
        'dry.cat' = 'katalogi           z najnowszego wydania catalog-* (sha256 sprawdzany), jeśli nie ma obok'
        'dry.path.no' = 'PATH użytkownika   bez zmian (NYSH_NO_MODIFY_PATH=1)'
        'dry.path' = 'PATH użytkownika   jeden wpis „{0}”, jeśli folderu jeszcze tam nie ma'
        'dry.done' = 'Nic nie zrobiono — to jest -DryRun.'
        'admin.1' = '  ⚠ Uruchomiono jako administrator. Wszystko trafi do profilu użytkownika'
        'admin.3' = '    Jeśli będzie tu pracować inny użytkownik, nie dostanie polecenia nysh ani'
        'admin.4' = '    skrótów; zainstaluj z jego konta.'
        'preflight' = 'Kontrola wstępna: programy z profilu użytkownika ({0}) NIE URUCHAMIAJĄ SIĘ na tym komputerze — wygląda to na zasadę AppLocker/SRP lub regułę ASR. Nyshporka instaluje się w profilu bez uprawnień administratora, więc tu nie zadziała. Do wyboru: uruchom instalator prawym przyciskiem myszy → „Uruchom jako administrator” (wtedy wszystko trafi do profilu administratora) albo poproś dział IT o zezwolenie na uruchamianie z {0} i {1}.'
        'uv.have' = '✓ uv już jest: {0}'
        'err.uv' = 'uv nie zainstalował się w {0}'
        'err.uvsum' = 'uv {0}: suma kontrolna archiwum się nie zgadza — pobranie jest uszkodzone lub podmienione'
        'err.python' = 'nie udało się zainstalować Python 3.12 (uv zwrócił {0})'
        'py.mirror' = '  uv nie pobrał archiwum Pythona — pobieram je narzędziami Windows i instaluję z dysku'
        'app.get' = '⬇ Nyshporka ({0})…'
        'err.app' = 'nie udało się zainstalować {0} (uv zwrócił {1})'
        'app.ok' = '✓ Nyshporka'
        'nocmd.1' = '✗ pakiet zainstalowany, ale brak polecenia: {0}'
        'nocmd.2' = '  prześlij proszę wynik `uv tool list` — to błąd instalatora,'
        'nocmd.3' = '  a nie Twojego komputera'
        'err.nocmd' = 'nie znaleziono nysh po instalacji'
        'info.fail' = '⚠ nie udało się zapisać {0} — skróty trzeba będzie utworzyć ręcznie'
        'err.init' = 'nie udało się utworzyć przestrzeni roboczej (nysh zwrócił {0})'
        'eng.get' = '⬇ silniki odczytu (torch pod Twoją kartę, ~2,5–4 GB — kilka minut)…'
        'eng.fail' = '⚠ silniki odczytu nie zostały zbudowane (nysh zwrócił {0}) — ponów: nysh htr install'
        'models.get' = '⬇ modele pisma…'
        'models.fail' = '⚠ modele pisma nie zostały pobrane (nysh zwrócił {0}) — ponów: nysh models get'
        'eng.err' = '⚠ silniki odczytu nie zostały dostarczone: {0}'
        'eng.retry' = '  ponów: nysh htr install, potem nysh models get'
        'eng.foreign' = 'ℹ silniki odczytu wskazuje zmienna NYSHPORKA_HTR_VENV — nie ruszam: {0}'
        'eng.ok' = '✓ silniki odczytu i modele pisma'
        'cat.list' = '⚠ nie udało się odczytać listy wydań GitHub — sieć lub limit API'
        'cat.none' = '⚠ nie znaleziono żadnego wydania catalog-*'
        'cat.nosum' = '⚠ wydanie {0}: zasób bez sumy kontrolnej sha256 — nie wolno pobierać bez weryfikacji'
        'cat.nourl' = '⚠ wydanie {0}: nie znaleziono linku do pobrania'
        'cat.dl' = '⚠ nie udało się pobrać paczki katalogów ({0})'
        'cat.sum' = '⚠ suma kontrolna paczki katalogów ({0}) się nie zgadza — nie instaluję'
        'cat.ok' = '✓ paczka katalogów {0}: zainstalowana (sha256 sprawdzony)'
        'cat.same' = '✓ paczka katalogów {0}: już zainstalowana, nie pobieram'
        'cat.refused' = '⚠ „nysh catalog install” odrzucił paczkę {0}'
        'cat.err' = '⚠ paczka katalogów z wydania nie została zainstalowana: {0}'
        'cat.skip' = 'ℹ katalogi nie są instalowane (-NoCatalog / NYSH_NO_CATALOG=1)'
        'cat.missing' = '⚠ brak katalogów obok — wyszukiwanie w katalogach archiwów będzie niedostępne'
        'cat.take' = '  pobierz: {0}'
        'cat.next' = '  potem:  nysh catalog install --from <pobrany zip>'
        'desk.ok' = '✓ skrót na pulpicie'
        'trace.fail' = '⚠ nie udało się zapisać {0} — „nysh uninstall” zapyta o ścieżki'
        'sum.title' = 'Zmieniono na tym komputerze:'
        'sum.dir' = '  folder      {0}'
        'sum.bin' = '  polecenie   {0}'
        'sum.file' = '  plik        {0}'
        'sum.path' = '  PATH        wpis „{0}” w zmiennych środowiskowych użytkownika'
        'sum.space' = '  przestrzeń badań — folder, który przed chwilą wskazał „nysh init”'
        'sum.undo' = '  cofnąć to wszystko: nysh uninstall'
        'done' = 'Gotowe.'
        'reopen.1' = '  ⚠ Zamknij to okno i otwórz nowe — polecenia poniżej działają tam.'
        'reopen.2' = '    W oknach otwartych przed instalacją „nysh” nie zostanie znalezione.'
        'reopen.3' = '    Jeśli w nowym też nie, uruchom komputer ponownie.'
        'next' = 'Dalej:'
        'next.serve' = '  nysh serve            otwórz aplikację w przeglądarce'
        'next.look' = '  nysh look <folder>    zobacz, co to za skany'
        'next.htr' = '  nysh htr install      zbuduj silniki odczytu (torch pod Twoją kartę)'
        'next.models' = '  nysh models get       pobierz modele pisma'
        'next.doctor' = '  nysh doctor           sprawdź to, co psuje się po cichu'
        'trap.error' = 'Błąd: {0}'
        'trap.line' = '   (wiersz {0} instalatora)'
        'trap.tail' = 'Ostatnie wiersze wyniku:'
        'trap.log' = 'Pełny dziennik: {0}'
        'trap.title' = 'Nyshporka: instalacja nie została ukończona'
        'brand.name' = 'Nyshporka'
        'lnk.desc' = 'Odczyt rękopiśmiennych dokumentów archiwalnych'
        'lnk.site' = 'Strona rodziny'
        'lnk.site.desc' = 'Strona rodu z kanonu Nyszporki'
        'err.448' = 'Windows nie ufa folderowi, w którym uv instaluje Pythona (os error 448: przekierowany AppData lub OneDrive). Zainstaluj Nyshporkę ponownie z folderem interpreterów poza profilem: windows.ps1 -PythonDir D:\Nyshporka\python'
    }
    ro = @{
        'brand.tag' = 'Citește manuscrise. Aduce ce găsește.'
        'hdr.dir' = '  dosar: {0}'
        'dry.uv.have' = 'uv                 există deja: {0}'
        'dry.uv.get' = 'uv                 va fi descărcat în {0}'
        'dry.python' = 'Python 3.12        gestionat, în {0}; nu va fi nici în PATH, nici în registru'
        'dry.app' = 'Nyshporka          {0}'
        'dry.preset' = 'setul {0}'
        'dry.app2' = '                   în mediul izolat al instrumentului uv'
        'dry.cmd' = 'comanda nysh       {0}'
        'dry.trace' = 'urma instalării    {0}'
        'dry.space' = 'spațiu cercetare   folderul indicat de „nysh init”'
        'dry.space.at' = 'spațiu cercetare   {0}'
        'dry.one' = 'mediul, cache-ul uv, cataloagele și ponderile — în {0}'
        'dry.eng1' = 'motoare de citire  nysh htr install — torch pentru placa NVIDIA, dacă driverul'
        'dry.eng2' = '                   o vede, altfel pentru procesor (~2,5–4 GB, în folderul spațiului)'
        'dry.models' = 'modele de scris    nysh models get (~215 MB, sha256 verificat)'
        'dry.why.own' = 'proprii, NYSHPORKA_HTR_VENV={0}'
        'dry.eng.no' = 'motoare de citire  nu se instalează ({0})'
        'dry.cat.no' = 'cataloage          nu se instalează (-NoCatalog / NYSH_NO_CATALOG=1)'
        'dry.cat' = 'cataloage          din ultima versiune catalog-* (sha256 verificat), dacă nu există alături'
        'dry.path.no' = 'PATH utilizator    nu se modifică (NYSH_NO_MODIFY_PATH=1)'
        'dry.path' = 'PATH utilizator    o singură intrare „{0}”, dacă folderul nu e încă acolo'
        'dry.done' = 'Nu s-a făcut nimic — este -DryRun.'
        'admin.1' = '  ⚠ Rulare ca administrator. Totul va merge în profilul utilizatorului'
        'admin.3' = '    Dacă va lucra alt utilizator, nu va primi comanda nysh și scurtăturile;'
        'admin.4' = '    instalați din contul lui.'
        'preflight' = 'Verificare preliminară: programele din profilul utilizatorului ({0}) NU POT RULA pe acest calculator — pare o politică AppLocker/SRP sau o regulă ASR. Nyshporka se instalează în profil fără drepturi de administrator, deci aici nu va funcționa. Variante: porniți programul de instalare cu clic dreapta → „Executare ca administrator” (atunci totul va merge în profilul administratorului) sau cereți departamentului IT să permită rularea din {0} și {1}.'
        'uv.have' = '✓ uv există deja: {0}'
        'err.uv' = 'uv nu s-a instalat în {0}'
        'err.uvsum' = 'uv {0}: suma de control a arhivei nu corespunde — descărcarea este deteriorată sau înlocuită'
        'err.python' = 'nu s-a putut instala Python 3.12 (uv a returnat {0})'
        'py.mirror' = '  uv nu a putut descărca arhiva Python — o descarc prin Windows și o instalez de pe disc'
        'app.get' = '⬇ Nyshporka ({0})…'
        'err.app' = 'nu s-a putut instala {0} (uv a returnat {1})'
        'app.ok' = '✓ Nyshporka'
        'nocmd.1' = '✗ pachetul este instalat, dar comanda lipsește: {0}'
        'nocmd.2' = '  trimiteți, vă rugăm, rezultatul comenzii `uv tool list` — este o defecțiune a'
        'nocmd.3' = '  programului de instalare, nu a calculatorului dumneavoastră'
        'err.nocmd' = 'nysh nu a fost găsit după instalare'
        'info.fail' = '⚠ nu s-a putut scrie {0} — scurtăturile trebuie create manual'
        'err.init' = 'nu s-a putut crea spațiul de lucru (nysh a returnat {0})'
        'eng.get' = '⬇ motoare de citire (torch pentru placa dumneavoastră, ~2,5–4 GB — câteva minute)…'
        'eng.fail' = '⚠ motoarele de citire nu s-au construit (nysh a returnat {0}) — reîncercați: nysh htr install'
        'models.get' = '⬇ modele de scris…'
        'models.fail' = '⚠ modelele de scris nu s-au descărcat (nysh a returnat {0}) — reîncercați: nysh models get'
        'eng.err' = '⚠ motoarele de citire nu au fost livrate: {0}'
        'eng.retry' = '  reîncercați: nysh htr install, apoi nysh models get'
        'eng.foreign' = 'ℹ motoarele de citire sunt indicate de variabila NYSHPORKA_HTR_VENV — nu le ating: {0}'
        'eng.ok' = '✓ motoare de citire și modele de scris'
        'cat.list' = '⚠ nu s-a putut citi lista versiunilor GitHub — rețea sau limită API'
        'cat.none' = '⚠ nu s-a găsit nicio versiune catalog-*'
        'cat.nosum' = '⚠ versiunea {0}: fișier fără sumă de control sha256 — nu se poate descărca fără verificare'
        'cat.nourl' = '⚠ versiunea {0}: nu s-a găsit linkul de descărcare'
        'cat.dl' = '⚠ nu s-a putut descărca pachetul de cataloage ({0})'
        'cat.sum' = '⚠ suma de control a pachetului de cataloage ({0}) nu corespunde — nu instalez'
        'cat.ok' = '✓ pachet de cataloage {0}: instalat (sha256 verificat)'
        'cat.same' = '✓ pachet de cataloage {0}: deja instalat, nu descarc'
        'cat.refused' = '⚠ „nysh catalog install” a refuzat pachetul {0}'
        'cat.err' = '⚠ pachetul de cataloage din versiune nu a fost instalat: {0}'
        'cat.skip' = 'ℹ cataloagele nu se instalează (-NoCatalog / NYSH_NO_CATALOG=1)'
        'cat.missing' = '⚠ nu există cataloage alături — căutarea în cataloagele arhivelor nu va fi disponibilă'
        'cat.take' = '  luați: {0}'
        'cat.next' = '  apoi:  nysh catalog install --from <zip descărcat>'
        'desk.ok' = '✓ scurtătură pe desktop'
        'trace.fail' = '⚠ nu s-a putut scrie {0} — „nysh uninstall” va cere căile'
        'sum.title' = 'Modificat pe acest calculator:'
        'sum.dir' = '  folder      {0}'
        'sum.bin' = '  comandă     {0}'
        'sum.file' = '  fișier      {0}'
        'sum.path' = '  PATH        intrarea „{0}” în variabilele de mediu ale utilizatorului'
        'sum.space' = '  spațiu de cercetare — folderul indicat adineauri de „nysh init”'
        'sum.undo' = '  anulați toate acestea: nysh uninstall'
        'done' = 'Gata.'
        'reopen.1' = '  ⚠ Închideți această fereastră și deschideți una nouă — comenzile de mai jos funcționează acolo.'
        'reopen.2' = '    În ferestrele deschise înainte de instalare, „nysh” nu va fi găsit.'
        'reopen.3' = '    Dacă nici în cea nouă nu e găsit, reporniți calculatorul.'
        'next' = 'Mai departe:'
        'next.serve' = '  nysh serve            deschide aplicația în browser'
        'next.look' = '  nysh look <folder>    vezi ce scanări sunt'
        'next.htr' = '  nysh htr install      construiește motoarele de citire (torch pentru placa dvs.)'
        'next.models' = '  nysh models get       descarcă modelele de scris'
        'next.doctor' = '  nysh doctor           verifică ce se strică pe tăcute'
        'trap.error' = 'Eroare: {0}'
        'trap.line' = '   (linia {0} a programului de instalare)'
        'trap.tail' = 'Ultimele linii ale rezultatului:'
        'trap.log' = 'Jurnal complet: {0}'
        'trap.title' = 'Nyshporka: instalarea nu s-a încheiat'
        'brand.name' = 'Nyshporka'
        'lnk.desc' = 'Citirea dosarelor de arhivă scrise de mână'
        'lnk.site' = 'Site-ul familiei'
        'lnk.site.desc' = 'Site-ul neamului din canonul Nyshporka'
        'err.448' = 'Windows nu are încredere în folderul în care uv instalează Python (os error 448: AppData sau OneDrive redirecționat). Reinstalați Nyshporka cu folderul interpretoarelor în afara profilului: windows.ps1 -PythonDir D:\Nyshporka\python'
    }
    fr = @{
        'brand.tag' = 'Lit les manuscrits. Rapporte ce qu''elle trouve.'
        'hdr.dir' = '  dossier : {0}'
        'dry.uv.have' = 'uv                 déjà présent : {0}'
        'dry.uv.get' = 'uv                 sera téléchargé dans {0}'
        'dry.python' = 'Python 3.12        géré, dans {0} ; absent du PATH et du registre'
        'dry.app' = 'Nyshporka          {0}'
        'dry.preset' = 'profil {0}'
        'dry.app2' = '                   dans l''environnement isolé de l''outil uv'
        'dry.cmd' = 'commande nysh      {0}'
        'dry.trace' = 'trace installeur   {0}'
        'dry.space' = 'espace recherche   dossier indiqué par « nysh init »'
        'dry.space.at' = 'espace recherche   {0}'
        'dry.one' = 'environnement, cache uv, catalogues et poids — dans {0}'
        'dry.eng1' = 'moteurs de lecture nysh htr install — torch pour carte NVIDIA si le pilote'
        'dry.eng2' = '                   en signale une, sinon pour le processeur (~2,5–4 Go, dans l''espace)'
        'dry.models' = 'modèles d''écriture nysh models get (~215 Mo, sha256 vérifié)'
        'dry.why.own' = 'les vôtres, NYSHPORKA_HTR_VENV={0}'
        'dry.eng.no' = 'moteurs de lecture non installés ({0})'
        'dry.cat.no' = 'catalogues         non installés (-NoCatalog / NYSH_NO_CATALOG=1)'
        'dry.cat' = 'catalogues         depuis la dernière version catalog-* (sha256 vérifié), si absents'
        'dry.path.no' = 'PATH utilisateur   inchangé (NYSH_NO_MODIFY_PATH=1)'
        'dry.path' = 'PATH utilisateur   une seule entrée « {0} », si le dossier n''y est pas encore'
        'dry.done' = 'Rien n''a été fait — c''est -DryRun.'
        'admin.1' = '  ⚠ Exécution en administrateur. Tout ira dans le profil de l''utilisateur'
        'admin.3' = '    Si un autre utilisateur travaille ici, il n''aura ni la commande nysh ni'
        'admin.4' = '    les raccourcis ; installez depuis son propre compte.'
        'preflight' = 'Contrôle préalable : les programmes du profil utilisateur ({0}) NE S''EXÉCUTENT PAS sur cette machine — on dirait une stratégie AppLocker/SRP ou une règle ASR. Nyshporka s''installe dans le profil sans droits d''administrateur, elle ne fonctionnera donc pas ici. Options : lancer l''installeur par clic droit → « Exécuter en tant qu''administrateur » (tout ira alors dans le profil de l''administrateur), ou demander au service informatique d''autoriser l''exécution depuis {0} et {1}.'
        'uv.have' = '✓ uv déjà présent : {0}'
        'err.uv' = 'uv ne s''est pas installé dans {0}'
        'err.uvsum' = 'uv {0} : la somme de contrôle de l''archive ne correspond pas — téléchargement endommagé ou falsifié'
        'err.python' = 'impossible d''installer Python 3.12 (uv a renvoyé {0})'
        'py.mirror' = '  uv n''a pas pu télécharger l''archive Python — téléchargement par Windows, installation depuis le disque'
        'app.get' = '⬇ Nyshporka ({0})…'
        'err.app' = 'impossible d''installer {0} (uv a renvoyé {1})'
        'app.ok' = '✓ Nyshporka'
        'nocmd.1' = '✗ le paquet est installé, mais la commande est introuvable : {0}'
        'nocmd.2' = '  envoyez-nous, s''il vous plaît, la sortie de `uv tool list` — c''est un défaut'
        'nocmd.3' = '  de l''installeur, pas de votre machine'
        'err.nocmd' = 'nysh introuvable après l''installation'
        'info.fail' = '⚠ impossible d''écrire {0} — il faudra créer les raccourcis à la main'
        'err.init' = 'impossible de créer l''espace de travail (nysh a renvoyé {0})'
        'eng.get' = '⬇ moteurs de lecture (torch pour votre carte, ~2,5–4 Go — quelques minutes)…'
        'eng.fail' = '⚠ les moteurs de lecture n''ont pas été construits (nysh a renvoyé {0}) — relancer : nysh htr install'
        'models.get' = '⬇ modèles d''écriture…'
        'models.fail' = '⚠ les modèles d''écriture n''ont pas été téléchargés (nysh a renvoyé {0}) — relancer : nysh models get'
        'eng.err' = '⚠ les moteurs de lecture n''ont pas été livrés : {0}'
        'eng.retry' = '  relancer : nysh htr install, puis nysh models get'
        'eng.foreign' = 'ℹ les moteurs de lecture sont indiqués par NYSHPORKA_HTR_VENV — je n''y touche pas : {0}'
        'eng.ok' = '✓ moteurs de lecture et modèles d''écriture'
        'cat.list' = '⚠ impossible de lire la liste des versions GitHub — réseau ou limite d''API'
        'cat.none' = '⚠ aucune version catalog-* trouvée'
        'cat.nosum' = '⚠ version {0} : fichier sans somme de contrôle sha256 — téléchargement sans vérification impossible'
        'cat.nourl' = '⚠ version {0} : lien de téléchargement introuvable'
        'cat.dl' = '⚠ impossible de télécharger le pack de catalogues ({0})'
        'cat.sum' = '⚠ la somme de contrôle du pack de catalogues ({0}) ne correspond pas — pas d''installation'
        'cat.ok' = '✓ pack de catalogues {0} : installé (sha256 vérifié)'
        'cat.same' = '✓ pack de catalogues {0} : déjà installé, pas de téléchargement'
        'cat.refused' = '⚠ « nysh catalog install » a refusé le pack {0}'
        'cat.err' = '⚠ le pack de catalogues de la version n''a pas été installé : {0}'
        'cat.skip' = 'ℹ catalogues non installés (-NoCatalog / NYSH_NO_CATALOG=1)'
        'cat.missing' = '⚠ pas de catalogues à proximité — la recherche dans les catalogues d''archives sera indisponible'
        'cat.take' = '  à prendre : {0}'
        'cat.next' = '  ensuite :  nysh catalog install --from <zip téléchargé>'
        'desk.ok' = '✓ raccourci sur le bureau'
        'trace.fail' = '⚠ impossible d''écrire {0} — « nysh uninstall » demandera les chemins'
        'sum.title' = 'Modifié sur cette machine :'
        'sum.dir' = '  dossier     {0}'
        'sum.bin' = '  commande    {0}'
        'sum.file' = '  fichier     {0}'
        'sum.path' = '  PATH        entrée « {0} » dans les variables d''environnement de l''utilisateur'
        'sum.space' = '  espace de recherche — le dossier que « nysh init » vient d''indiquer'
        'sum.undo' = '  tout annuler : nysh uninstall'
        'done' = 'Terminé.'
        'reopen.1' = '  ⚠ Fermez cette fenêtre et ouvrez-en une nouvelle — les commandes ci-dessous y fonctionnent.'
        'reopen.2' = '    Dans les fenêtres ouvertes avant l''installation, « nysh » restera introuvable.'
        'reopen.3' = '    Si c''est encore le cas dans la nouvelle, redémarrez l''ordinateur.'
        'next' = 'Ensuite :'
        'next.serve' = '  nysh serve            ouvrir l''application dans le navigateur'
        'next.look' = '  nysh look <dossier>   voir de quels scans il s''agit'
        'next.htr' = '  nysh htr install      construire les moteurs de lecture (torch pour votre carte)'
        'next.models' = '  nysh models get       télécharger les modèles d''écriture'
        'next.doctor' = '  nysh doctor           vérifier ce qui casse en silence'
        'trap.error' = 'Erreur : {0}'
        'trap.line' = '   (ligne {0} de l''installeur)'
        'trap.tail' = 'Dernières lignes de la sortie :'
        'trap.log' = 'Journal complet : {0}'
        'trap.title' = 'Nyshporka : l''installation ne s''est pas terminée'
        'brand.name' = 'Nyshporka'
        'lnk.desc' = 'Lecture de dossiers d''archives manuscrits'
        'lnk.site' = 'Site de famille'
        'lnk.site.desc' = 'Le site de famille tiré du canon Nyshporka'
        'err.448' = 'Windows ne fait pas confiance au dossier où uv installe Python (os error 448 : AppData ou OneDrive redirigé). Réinstallez Nyshporka avec le dossier des interpréteurs hors du profil : windows.ps1 -PythonDir D:\Nyshporka\python'
    }
    de = @{
        'brand.tag' = 'Liest Handschriften. Bringt mit, was sie findet.'
        'hdr.dir' = '  Ordner: {0}'
        'dry.uv.have' = 'uv                 schon vorhanden: {0}'
        'dry.uv.get' = 'uv                 wird nach {0} heruntergeladen'
        'dry.python' = 'Python 3.12        verwaltet, in {0}; weder in PATH noch in der Registrierung'
        'dry.app' = 'Nyshporka          {0}'
        'dry.preset' = 'Set {0}'
        'dry.app2' = '                   in der isolierten Umgebung des Tools uv'
        'dry.cmd' = 'Befehl nysh        {0}'
        'dry.trace' = 'Installer-Spur     {0}'
        'dry.space' = 'Forschungsraum     Ordner, den „nysh init“ nennt'
        'dry.space.at' = 'Forschungsraum     {0}'
        'dry.one' = 'Umgebung, uv-Cache, Kataloge und Gewichte — in {0}'
        'dry.eng1' = 'Leseengines        nysh htr install — torch für NVIDIA-Grafikkarte, wenn der Treiber'
        'dry.eng2' = '                   eine meldet, sonst für den Prozessor (~2,5–4 GB, im Raum-Ordner)'
        'dry.models' = 'Schriftmodelle     nysh models get (~215 MB, sha256 wird geprüft)'
        'dry.why.own' = 'eigene, NYSHPORKA_HTR_VENV={0}'
        'dry.eng.no' = 'Leseengines        werden nicht installiert ({0})'
        'dry.cat.no' = 'Kataloge           werden nicht installiert (-NoCatalog / NYSH_NO_CATALOG=1)'
        'dry.cat' = 'Kataloge           aus dem letzten Release catalog-* (sha256 geprüft), falls nicht vorhanden'
        'dry.path.no' = 'Benutzer-PATH      bleibt unberührt (NYSH_NO_MODIFY_PATH=1)'
        'dry.path' = 'Benutzer-PATH      ein Eintrag „{0}“, falls der Ordner dort noch fehlt'
        'dry.done' = 'Es wurde nichts getan — das ist -DryRun.'
        'admin.1' = '  ⚠ Start mit Administratorrechten. Alles landet im Benutzerprofil'
        'admin.3' = '    Wenn jemand anderes hier arbeitet, bekommt er weder den Befehl nysh noch'
        'admin.4' = '    die Verknüpfungen; installieren Sie unter seinem Konto.'
        'preflight' = 'Vorabprüfung: Programme aus dem Benutzerprofil ({0}) LASSEN SICH auf diesem Rechner NICHT STARTEN — vermutlich eine AppLocker/SRP-Richtlinie oder eine ASR-Regel. Nyshporka wird ohne Administratorrechte ins Profil installiert und würde hier nicht laufen. Möglichkeiten: den Installer per Rechtsklick → „Als Administrator ausführen“ starten (dann landet alles im Profil des Administrators) oder die IT bitten, das Ausführen aus {0} und {1} zu erlauben.'
        'uv.have' = '✓ uv schon vorhanden: {0}'
        'err.uv' = 'uv wurde nicht nach {0} installiert'
        'err.uvsum' = 'uv {0}: Prüfsumme des Archivs stimmt nicht — der Download ist beschädigt oder manipuliert'
        'err.python' = 'Python 3.12 konnte nicht installiert werden (uv gab {0} zurück)'
        'py.mirror' = '  uv konnte das Python-Archiv nicht laden — Download über Windows, Installation von der Festplatte'
        'app.get' = '⬇ Nyshporka ({0})…'
        'err.app' = '{0} konnte nicht installiert werden (uv gab {1} zurück)'
        'app.ok' = '✓ Nyshporka'
        'nocmd.1' = '✗ Paket installiert, aber der Befehl fehlt: {0}'
        'nocmd.2' = '  bitte senden Sie die Ausgabe von `uv tool list` — das ist ein Fehler des Installers,'
        'nocmd.3' = '  nicht Ihres Rechners'
        'err.nocmd' = 'nysh nach der Installation nicht gefunden'
        'info.fail' = '⚠ {0} konnte nicht geschrieben werden — Verknüpfungen müssen von Hand angelegt werden'
        'err.init' = 'Arbeitsbereich konnte nicht angelegt werden (nysh gab {0} zurück)'
        'eng.get' = '⬇ Leseengines (torch für Ihre Karte, ~2,5–4 GB — einige Minuten)…'
        'eng.fail' = '⚠ Leseengines wurden nicht gebaut (nysh gab {0} zurück) — erneut: nysh htr install'
        'models.get' = '⬇ Schriftmodelle…'
        'models.fail' = '⚠ Schriftmodelle wurden nicht geladen (nysh gab {0} zurück) — erneut: nysh models get'
        'eng.err' = '⚠ Leseengines wurden nicht bereitgestellt: {0}'
        'eng.retry' = '  erneut: nysh htr install, danach nysh models get'
        'eng.foreign' = 'ℹ Leseengines sind per NYSHPORKA_HTR_VENV festgelegt — ich fasse sie nicht an: {0}'
        'eng.ok' = '✓ Leseengines und Schriftmodelle'
        'cat.list' = '⚠ GitHub-Release-Liste konnte nicht gelesen werden — Netzwerk oder API-Limit'
        'cat.none' = '⚠ kein Release catalog-* gefunden'
        'cat.nosum' = '⚠ Release {0}: Datei ohne sha256-Prüfsumme — Download ohne Prüfung nicht erlaubt'
        'cat.nourl' = '⚠ Release {0}: Download-Link nicht gefunden'
        'cat.dl' = '⚠ Katalogpaket konnte nicht heruntergeladen werden ({0})'
        'cat.sum' = '⚠ Prüfsumme des Katalogpakets ({0}) stimmt nicht — keine Installation'
        'cat.ok' = '✓ Katalogpaket {0}: installiert (sha256 geprüft)'
        'cat.same' = '✓ Katalogpaket {0}: bereits installiert, kein Download'
        'cat.refused' = '⚠ „nysh catalog install“ hat das Paket {0} abgelehnt'
        'cat.err' = '⚠ Katalogpaket aus dem Release wurde nicht installiert: {0}'
        'cat.skip' = 'ℹ Kataloge werden nicht installiert (-NoCatalog / NYSH_NO_CATALOG=1)'
        'cat.missing' = '⚠ keine Kataloge in der Nähe — die Suche in den Archivkatalogen ist nicht verfügbar'
        'cat.take' = '  holen: {0}'
        'cat.next' = '  danach:  nysh catalog install --from <heruntergeladene zip>'
        'desk.ok' = '✓ Desktop-Verknüpfung'
        'trace.fail' = '⚠ {0} konnte nicht geschrieben werden — „nysh uninstall“ fragt dann nach den Pfaden'
        'sum.title' = 'Auf diesem Rechner geändert:'
        'sum.dir' = '  Ordner      {0}'
        'sum.bin' = '  Befehl      {0}'
        'sum.file' = '  Datei       {0}'
        'sum.path' = '  PATH        Eintrag „{0}“ in den Umgebungsvariablen des Benutzers'
        'sum.space' = '  Forschungsraum — der Ordner, den „nysh init“ eben genannt hat'
        'sum.undo' = '  alles rückgängig machen: nysh uninstall'
        'done' = 'Fertig.'
        'reopen.1' = '  ⚠ Schließen Sie dieses Fenster und öffnen Sie ein neues — die Befehle unten funktionieren dort.'
        'reopen.2' = '    In Fenstern, die vor der Installation geöffnet wurden, wird „nysh“ nicht gefunden.'
        'reopen.3' = '    Wird es auch im neuen nicht gefunden, starten Sie den Computer neu.'
        'next' = 'Weiter:'
        'next.serve' = '  nysh serve            die App im Browser öffnen'
        'next.look' = '  nysh look <Ordner>    ansehen, was das für Scans sind'
        'next.htr' = '  nysh htr install      Leseengines bauen (torch für Ihre Karte)'
        'next.models' = '  nysh models get       Schriftmodelle herunterladen'
        'next.doctor' = '  nysh doctor           prüfen, was still kaputtgeht'
        'trap.error' = 'Fehler: {0}'
        'trap.line' = '   (Zeile {0} des Installers)'
        'trap.tail' = 'Letzte Ausgabezeilen:'
        'trap.log' = 'Vollständiges Protokoll: {0}'
        'trap.title' = 'Nyshporka: Installation nicht abgeschlossen'
        'brand.name' = 'Nyshporka'
        'lnk.desc' = 'Lesen handschriftlicher Archivakten'
        'lnk.site' = 'Familienseite'
        'lnk.site.desc' = 'Die Familienseite aus dem Nyshporka-Kanon'
        'err.448' = 'Windows vertraut dem Ordner nicht, in den uv Python installiert (os error 448: umgeleitetes AppData oder OneDrive). Installieren Sie Nyshporka neu, mit dem Interpreter-Ordner außerhalb des Profils: windows.ps1 -PythonDir D:\Nyshporka\python'
    }
    it = @{
        'brand.tag' = 'Legge i manoscritti e mostra ciò che trova.'
        'hdr.dir' = '  cartella: {0}'
        'dry.uv.have' = 'uv già installato: {0}'
        'dry.uv.get' = 'uv verrà scaricato in {0}'
        'dry.python' = 'Python 3.12 gestito in {0}, fuori dal PATH e dal registro'
        'dry.app' = 'Nyshporka          {0}'
        'dry.preset' = 'profilo {0}'
        'dry.app2' = '  nell''ambiente isolato degli strumenti di uv'
        'dry.cmd' = 'comando nysh       {0}'
        'dry.trace' = 'registro di installazione {0}'
        'dry.space' = 'spazio di ricerca indicato da «nysh init»'
        'dry.space.at' = 'spazio di ricerca {0}'
        'dry.one' = 'ambiente, cache uv, cataloghi e pesi in {0}'
        'dry.eng1' = 'lettura: nysh htr install — torch per GPU NVIDIA se il driver'
        'dry.eng2' = '  la rileva, altrimenti per CPU (~2,5–4 GB nella cartella di lavoro)'
        'dry.models' = 'modelli: nysh models get (~215 MB, verifica sha256)'
        'dry.why.own' = 'personalizzati, NYSHPORKA_HTR_VENV={0}'
        'dry.eng.no' = 'motori di lettura non installati ({0})'
        'dry.cat.no' = 'cataloghi non installati (-NoCatalog / NYSH_NO_CATALOG=1)'
        'dry.cat' = 'cataloghi dall''ultima versione catalog-* (verifica sha256) se assenti in locale'
        'dry.path.no' = 'PATH utente invariato (NYSH_NO_MODIFY_PATH=1)'
        'dry.path' = 'PATH utente: aggiunta di «{0}» se assente'
        'dry.done' = 'Nessuna modifica. Simulazione con -DryRun.'
        'admin.1' = '  ⚠ Esecuzione come amministratore. Tutto andrà nel profilo di questo utente.'
        'admin.3' = '    Gli altri utenti non avranno il comando nysh né i collegamenti.'
        'admin.4' = '    Installa dal profilo di chi userà il programma.'
        'preflight' = 'Controllo preliminare: questo computer blocca i programmi nel profilo utente ({0}), forse per AppLocker, SRP o ASR. Nyshporka si installa nel profilo senza privilegi di amministratore e qui non funzionerà. Avvia con il tasto destro → Esegui come amministratore (tutto andrà nel profilo amministratore) o chiedi al reparto IT di consentire l''esecuzione da {0} e {1}.'
        'uv.have' = '✓ uv già installato: {0}'
        'err.uv' = 'Impossibile installare uv in {0}'
        'err.uvsum' = 'uv {0}: la somma di controllo non coincide. Archivio danneggiato o alterato'
        'err.python' = 'Impossibile installare Python 3.12 (codice uv {0})'
        'py.mirror' = '  uv non ha scaricato Python. Scarico con Windows e installo da disco'
        'app.get' = '⬇ Nyshporka ({0})…'
        'err.app' = 'Impossibile installare {0} (codice uv {1})'
        'app.ok' = '✓ Nyshporka'
        'nocmd.1' = '✗ Pacchetto installato, ma manca il comando {0}'
        'nocmd.2' = '  Invia il risultato di «uv tool list». È un errore del programma di installazione,'
        'nocmd.3' = '  il computer non ha problemi'
        'err.nocmd' = 'nysh non trovato dopo l''installazione'
        'info.fail' = '⚠ Impossibile scrivere {0}. Crea i collegamenti a mano'
        'err.init' = 'Impossibile creare lo spazio di lavoro (codice nysh {0})'
        'eng.get' = '⬇ Motori di lettura (torch per la scheda grafica, ~2,5–4 GB, alcuni minuti)…'
        'eng.fail' = '⚠ Motori non configurati (codice nysh {0}). Riprova con nysh htr install'
        'models.get' = '⬇ Modelli di scrittura…'
        'models.fail' = '⚠ Modelli non scaricati (codice nysh {0}). Riprova con nysh models get'
        'eng.err' = '⚠ Motori di lettura non installati: {0}'
        'eng.retry' = '  Riprova con nysh htr install, poi nysh models get'
        'eng.foreign' = 'ℹ Motori definiti in NYSHPORKA_HTR_VENV, lasciati invariati: {0}'
        'eng.ok' = '✓ Motori di lettura e modelli di scrittura'
        'cat.list' = '⚠ Impossibile leggere le versioni su GitHub. Problema di rete o limite API'
        'cat.none' = '⚠ Nessuna versione catalog-* trovata'
        'cat.nosum' = '⚠ Versione {0} senza somma sha256. Download annullato'
        'cat.nourl' = '⚠ Versione {0}: link per il download non trovato'
        'cat.dl' = '⚠ Impossibile scaricare il pacchetto dei cataloghi ({0})'
        'cat.sum' = '⚠ Somma di controllo errata per i cataloghi ({0}). Installazione annullata'
        'cat.ok' = '✓ Cataloghi {0} installati (sha256 verificato)'
        'cat.same' = '✓ Cataloghi {0} già installati, download non necessario'
        'cat.refused' = '⚠ «nysh catalog install» ha rifiutato il pacchetto {0}'
        'cat.err' = '⚠ Pacchetto dei cataloghi non installato: {0}'
        'cat.skip' = 'ℹ Cataloghi non installati (-NoCatalog / NYSH_NO_CATALOG=1)'
        'cat.missing' = '⚠ Nessun catalogo locale. Ricerca nei cataloghi non disponibile'
        'cat.take' = '  Scarica: {0}'
        'cat.next' = '  Poi: nysh catalog install --from <zip scaricato>'
        'desk.ok' = '✓ Collegamento sul desktop'
        'trace.fail' = '⚠ Impossibile scrivere {0}. «nysh uninstall» chiederà i percorsi'
        'sum.title' = 'Modifiche su questo computer:'
        'sum.dir' = '  cartella     {0}'
        'sum.bin' = '  comando      {0}'
        'sum.file' = '  file         {0}'
        'sum.path' = '  PATH         voce «{0}» nelle variabili d''ambiente utente'
        'sum.space' = '  spazio di ricerca nella cartella indicata da «nysh init»'
        'sum.undo' = '  Per annullare tutto: nysh uninstall'
        'done' = 'Fatto.'
        'reopen.1' = '  ⚠ Chiudi questa finestra e aprine un''altra per usare i comandi seguenti.'
        'reopen.2' = '    Le finestre aperte prima dell''installazione non troveranno «nysh».'
        'reopen.3' = '    Se manca anche nella nuova finestra, riavvia il computer.'
        'next' = 'Prossimi passi:'
        'next.serve' = '  nysh serve            apri l''app nel browser'
        'next.look' = '  nysh look <cartella>  esamina le scansioni'
        'next.htr' = '  nysh htr install      configura i motori (torch per la scheda grafica)'
        'next.models' = '  nysh models get       scarica i modelli di scrittura'
        'next.doctor' = '  nysh doctor           cerca problemi nascosti'
        'trap.error' = 'Errore: {0}'
        'trap.line' = '   (riga {0} del programma di installazione)'
        'trap.tail' = 'Ultime righe del risultato:'
        'trap.log' = 'Registro completo: {0}'
        'trap.title' = 'Nyshporka: installazione non completata'
        'brand.name' = 'Nyshporka'
        'lnk.desc' = 'Lettura di manoscritti d''archivio'
        'lnk.site' = 'Sito di famiglia'
        'lnk.site.desc' = 'Sito di famiglia creato dal canone di Nyshporka'
        'err.448' = 'Windows non considera attendibile la cartella di Python scelta da uv (errore 448, AppData reindirizzato o OneDrive). Reinstalla Nyshporka con l''interprete fuori dal profilo: windows.ps1 -PythonDir D:\Nyshporka\python'
    }
    es = @{
        'brand.tag' = 'Lee manuscritos y muestra lo que encuentra.'
        'hdr.dir' = '  carpeta: {0}'
        'dry.uv.have' = 'uv ya instalado: {0}'
        'dry.uv.get' = 'uv se descargará en {0}'
        'dry.python' = 'Python 3.12 administrado en {0}, fuera de PATH y del registro'
        'dry.app' = 'Nyshporka          {0}'
        'dry.preset' = 'perfil {0}'
        'dry.app2' = '  en el entorno aislado de herramientas de uv'
        'dry.cmd' = 'comando nysh       {0}'
        'dry.trace' = 'registro de instalación {0}'
        'dry.space' = 'espacio de investigación indicado por «nysh init»'
        'dry.space.at' = 'espacio de investigación {0}'
        'dry.one' = 'entorno, caché de uv, catálogos y pesos en {0}'
        'dry.eng1' = 'lectura: nysh htr install — torch para GPU NVIDIA si el controlador'
        'dry.eng2' = '  la detecta, si no para CPU (~2,5–4 GB en la carpeta de trabajo)'
        'dry.models' = 'modelos: nysh models get (~215 MB, verificación sha256)'
        'dry.why.own' = 'personalizados, NYSHPORKA_HTR_VENV={0}'
        'dry.eng.no' = 'motores de lectura sin instalar ({0})'
        'dry.cat.no' = 'catálogos sin instalar (-NoCatalog / NYSH_NO_CATALOG=1)'
        'dry.cat' = 'catálogos de la última versión catalog-* (verificación sha256) si faltan en la computadora'
        'dry.path.no' = 'PATH de usuario sin cambios (NYSH_NO_MODIFY_PATH=1)'
        'dry.path' = 'PATH de usuario: añadir «{0}» si falta'
        'dry.done' = 'Sin cambios. Simulación con -DryRun.'
        'admin.1' = '  ⚠ Ejecución como administrador. Todo se guardará en el perfil de este usuario.'
        'admin.3' = '    Otros usuarios no tendrán el comando nysh ni los accesos directos.'
        'admin.4' = '    Instala desde la cuenta de quien usará el programa.'
        'preflight' = 'Comprobación previa: esta computadora bloquea los programas del perfil de usuario ({0}), posiblemente por AppLocker, SRP o ASR. Nyshporka se instala en el perfil sin permisos de administrador y aquí no funcionará. Haz clic derecho → Ejecutar como administrador (todo irá al perfil de administrador) o pide al equipo de informática que permita ejecutar desde {0} y {1}.'
        'uv.have' = '✓ uv ya instalado: {0}'
        'err.uv' = 'No se pudo instalar uv en {0}'
        'err.uvsum' = 'uv {0}: la suma de verificación no coincide. Archivo dañado o alterado'
        'err.python' = 'No se pudo instalar Python 3.12 (código de uv {0})'
        'py.mirror' = '  uv no pudo descargar Python. Se descargará con Windows y se instalará desde el disco'
        'app.get' = '⬇ Nyshporka ({0})…'
        'err.app' = 'No se pudo instalar {0} (código de uv {1})'
        'app.ok' = '✓ Nyshporka'
        'nocmd.1' = '✗ Paquete instalado, pero falta el comando {0}'
        'nocmd.2' = '  Envía el resultado de «uv tool list». Es un error del instalador,'
        'nocmd.3' = '  tu computadora funciona correctamente'
        'err.nocmd' = 'No se encontró nysh tras la instalación'
        'info.fail' = '⚠ No se pudo escribir {0}. Crea los accesos directos manualmente'
        'err.init' = 'No se pudo crear el espacio de trabajo (código de nysh {0})'
        'eng.get' = '⬇ Motores de lectura (torch para la tarjeta gráfica, ~2,5–4 GB, unos minutos)…'
        'eng.fail' = '⚠ Motores sin configurar (código de nysh {0}). Reintenta con nysh htr install'
        'models.get' = '⬇ Modelos de escritura…'
        'models.fail' = '⚠ Modelos sin descargar (código de nysh {0}). Reintenta con nysh models get'
        'eng.err' = '⚠ Motores de lectura sin instalar: {0}'
        'eng.retry' = '  Reintenta con nysh htr install y luego nysh models get'
        'eng.foreign' = 'ℹ Motores definidos en NYSHPORKA_HTR_VENV, sin cambios: {0}'
        'eng.ok' = '✓ Motores de lectura y modelos de escritura'
        'cat.list' = '⚠ No se pudieron leer las versiones de GitHub. Problema de red o límite de la API'
        'cat.none' = '⚠ No se encontró ninguna versión catalog-*'
        'cat.nosum' = '⚠ Versión {0} sin suma sha256. Descarga cancelada'
        'cat.nourl' = '⚠ Versión {0}: no se encontró el enlace de descarga'
        'cat.dl' = '⚠ No se pudo descargar el paquete de catálogos ({0})'
        'cat.sum' = '⚠ Suma incorrecta para los catálogos ({0}). Instalación cancelada'
        'cat.ok' = '✓ Catálogos {0} instalados (sha256 verificado)'
        'cat.same' = '✓ Catálogos {0} ya instalados, no hace falta descargarlos'
        'cat.refused' = '⚠ «nysh catalog install» rechazó el paquete {0}'
        'cat.err' = '⚠ Paquete de catálogos sin instalar: {0}'
        'cat.skip' = 'ℹ Catálogos sin instalar (-NoCatalog / NYSH_NO_CATALOG=1)'
        'cat.missing' = '⚠ No hay catálogos locales. La búsqueda en catálogos no está disponible'
        'cat.take' = '  Descarga: {0}'
        'cat.next' = '  Luego: nysh catalog install --from <zip descargado>'
        'desk.ok' = '✓ Acceso directo en el escritorio'
        'trace.fail' = '⚠ No se pudo escribir {0}. «nysh uninstall» pedirá las rutas'
        'sum.title' = 'Cambios en esta computadora:'
        'sum.dir' = '  carpeta     {0}'
        'sum.bin' = '  comando     {0}'
        'sum.file' = '  archivo     {0}'
        'sum.path' = '  PATH        entrada «{0}» en las variables de entorno del usuario'
        'sum.space' = '  espacio de investigación en la carpeta indicada por «nysh init»'
        'sum.undo' = '  Para deshacer todo: nysh uninstall'
        'done' = 'Listo.'
        'reopen.1' = '  ⚠ Cierra esta ventana y abre otra para usar los siguientes comandos.'
        'reopen.2' = '    Las ventanas abiertas antes de la instalación no encontrarán «nysh».'
        'reopen.3' = '    Si tampoco aparece en la ventana nueva, reinicia la computadora.'
        'next' = 'Siguientes pasos:'
        'next.serve' = '  nysh serve            abre la aplicación en el navegador'
        'next.look' = '  nysh look <carpeta>   examina los escaneos'
        'next.htr' = '  nysh htr install      configura los motores (torch para la tarjeta gráfica)'
        'next.models' = '  nysh models get       descarga los modelos de escritura'
        'next.doctor' = '  nysh doctor           busca problemas ocultos'
        'trap.error' = 'Error: {0}'
        'trap.line' = '   (línea {0} del instalador)'
        'trap.tail' = 'Últimas líneas del resultado:'
        'trap.log' = 'Registro completo: {0}'
        'trap.title' = 'Nyshporka: instalación incompleta'
        'brand.name' = 'Nyshporka'
        'lnk.desc' = 'Lectura de manuscritos de archivo'
        'lnk.site' = 'Sitio familiar'
        'lnk.site.desc' = 'Sitio familiar creado con el canon de Nyshporka'
        'err.448' = 'Windows no confía en la carpeta de Python elegida por uv (error 448, AppData redirigido o OneDrive). Reinstala Nyshporka con el intérprete fuera del perfil: windows.ps1 -PythonDir D:\Nyshporka\python'
    }
    he = @{
        'brand.tag' = 'קוראת כתבי יד. מביאה את מה שמצאה.'
        'hdr.dir' = '  תיקייה: {0}'
        'dry.uv.have' = 'uv                 כבר מותקן: {0}'
        'dry.uv.get' = 'uv                 יורד אל {0}'
        'dry.python' = 'Python 3.12        בניהול uv, ב-{0}; לא יתווסף ל-PATH ולא לרישום של Windows'
        'dry.app' = 'נישפורקה           {0}'
        'dry.preset' = 'ערכה {0}'
        'dry.app2' = '                   בסביבה מבודדת של הכלי uv'
        'dry.cmd' = 'הפקודה nysh        {0}'
        'dry.trace' = 'תיעוד ההתקנה       {0}'
        'dry.space' = 'מרחב העבודה        התיקייה שתיקבע ב-״nysh init״'
        'dry.space.at' = 'מרחב העבודה        {0}'
        'dry.one' = 'הסביבה, המטמון של uv, מאגרי העזר ומשקלי המודלים — ב-{0}'
        'dry.eng1' = 'מנועי הקריאה       nysh htr install — torch לכרטיס מסך של NVIDIA, אם מנהל ההתקן'
        'dry.eng2' = '                   מזהה אותו, אחרת למעבד (כ-2.5–4 GB, בתיקיית מרחב העבודה)'
        'dry.models' = 'מודלים לכתב יד     nysh models get (כ-215 MB, עם אימות sha256)'
        'dry.why.own' = 'מנועים משלכם, NYSHPORKA_HTR_VENV={0}'
        'dry.eng.no' = 'מנועי הקריאה       לא יותקנו ({0})'
        'dry.cat.no' = 'מאגרי עזר          לא יותקנו (-NoCatalog / NYSH_NO_CATALOG=1)'
        'dry.cat' = 'מאגרי עזר          מגרסת catalog-* האחרונה (עם אימות sha256), אם אינם ליד תוכנת ההתקנה'
        'dry.path.no' = 'PATH של המשתמש     נשאר ללא שינוי (NYSH_NO_MODIFY_PATH=1)'
        'dry.path' = 'PATH של המשתמש     תוספת אחת, ״{0}״, אם התיקייה עדיין לא רשומה שם'
        'dry.done' = 'לא בוצע שום שינוי — זו הרצה עם -DryRun.'
        'admin.1' = '  ⚠ ההתקנה פועלת עם הרשאות מנהל. הכול יותקן בפרופיל המשתמש'
        'admin.3' = '    אם יעבדו כאן מחשבון משתמש אחר, הפקודה nysh וקיצורי הדרך'
        'admin.4' = '    לא יהיו זמינים בו; התקינו מתוך אותו חשבון.'
        'preflight' = 'בדיקה מקדימה: תוכנות מפרופיל המשתמש ({0}) לא יכולות לפעול במחשב הזה — כנראה בגלל מדיניות AppLocker/SRP או כלל ASR. נישפורקה מותקנת בפרופיל בלי הרשאות מנהל, ולכן לא תעבוד כאן. האפשרויות: להפעיל את תוכנת ההתקנה בלחיצה ימנית ← ״הפעל כמנהל מערכת״ (ואז הכול יותקן בפרופיל של המנהל), או לבקש ממחלקת המחשוב לאפשר הפעלה מ-{0} ומ-{1}.'
        'uv.have' = '✓ uv כבר מותקן: {0}'
        'err.uv' = 'התקנת uv ב-{0} נכשלה'
        'err.uvsum' = 'uv {0}: סכום הביקורת של קובץ הארכיון לא תואם — הקובץ שהורד פגום או הוחלף'
        'err.python' = 'התקנת Python 3.12 נכשלה (uv החזיר {0})'
        'py.mirror' = '  uv לא הצליח להוריד את קובץ הארכיון של Python — הוא יורד באמצעות Windows ומותקן מהכונן'
        'app.get' = '⬇ נישפורקה ({0})…'
        'err.app' = 'התקנת {0} נכשלה (uv החזיר {1})'
        'app.ok' = '✓ נישפורקה'
        'nocmd.1' = '✗ החבילה הותקנה, אבל הפקודה חסרה: {0}'
        'nocmd.2' = '  שלחו לנו, בבקשה, את הפלט של `uv tool list` — זו תקלה בתוכנת ההתקנה,'
        'nocmd.3' = '  לא במחשב שלכם'
        'err.nocmd' = 'הפקודה nysh לא נמצאה אחרי ההתקנה'
        'info.fail' = '⚠ לא ניתן לכתוב את {0} — יהיה צורך ליצור את קיצורי הדרך ידנית'
        'err.init' = 'יצירת מרחב העבודה נכשלה (nysh החזיר {0})'
        'eng.get' = '⬇ מנועי הקריאה (torch לכרטיס המסך שלכם, כ-2.5–4 GB — כמה דקות)…'
        'eng.fail' = '⚠ מנועי הקריאה לא נבנו (nysh החזיר {0}) — לניסיון נוסף: nysh htr install'
        'models.get' = '⬇ מודלים לכתב יד…'
        'models.fail' = '⚠ המודלים לכתב יד לא ירדו (nysh החזיר {0}) — לניסיון נוסף: nysh models get'
        'eng.err' = '⚠ מנועי הקריאה לא הותקנו: {0}'
        'eng.retry' = '  לניסיון נוסף: nysh htr install, ואחר כך nysh models get'
        'eng.foreign' = 'ℹ מנועי הקריאה מוגדרים במשתנה NYSHPORKA_HTR_VENV — נשארים ללא שינוי: {0}'
        'eng.ok' = '✓ מנועי הקריאה והמודלים לכתב יד'
        'cat.list' = '⚠ לא ניתן לקרוא את רשימת הגרסאות ב-GitHub — בעיית רשת או מגבלת API'
        'cat.none' = '⚠ לא נמצאה אף גרסת catalog-*'
        'cat.nosum' = '⚠ גרסה {0}: לקובץ אין סכום ביקורת sha256 — אי אפשר להוריד בלי אימות'
        'cat.nourl' = '⚠ גרסה {0}: לא נמצא קישור להורדה'
        'cat.dl' = '⚠ הורדת חבילת מאגרי העזר נכשלה ({0})'
        'cat.sum' = '⚠ סכום הביקורת של חבילת מאגרי העזר ({0}) לא תואם — החבילה לא תותקן'
        'cat.ok' = '✓ חבילת מאגרי העזר {0}: הותקנה (sha256 אומת)'
        'cat.same' = '✓ חבילת מאגרי העזר {0}: כבר מותקנת, אין צורך להוריד'
        'cat.refused' = '⚠ ״nysh catalog install״ דחתה את החבילה {0}'
        'cat.err' = '⚠ חבילת מאגרי העזר מ-GitHub לא הותקנה: {0}'
        'cat.skip' = 'ℹ מאגרי העזר לא יותקנו (-NoCatalog / NYSH_NO_CATALOG=1)'
        'cat.missing' = '⚠ אין מאגרי עזר ליד תוכנת ההתקנה — החיפוש בקטלוגים של הארכיונים לא יהיה זמין'
        'cat.take' = '  להורדה: {0}'
        'cat.next' = '  אחר כך: nysh catalog install --from <קובץ ה-zip שהורד>'
        'desk.ok' = '✓ קיצור דרך בשולחן העבודה'
        'trace.fail' = '⚠ לא ניתן לכתוב את {0} — ״nysh uninstall״ תשאל על הנתיבים'
        'sum.title' = 'מה השתנה במחשב הזה:'
        'sum.dir' = '  תיקייה      {0}'
        'sum.bin' = '  פקודה       {0}'
        'sum.file' = '  קובץ        {0}'
        'sum.path' = '  PATH        נוסף ״{0}״ למשתני הסביבה של המשתמש'
        'sum.space' = '  מרחב העבודה — התיקייה שנקבעה עכשיו ב-״nysh init״'
        'sum.undo' = '  להסרת כל אלה: nysh uninstall'
        'done' = 'הכול מוכן.'
        'reopen.1' = '  ⚠ סגרו את החלון הזה ופתחו חדש — הפקודות שלמטה יפעלו שם.'
        'reopen.2' = '    בחלונות שנפתחו לפני ההתקנה הפקודה ״nysh״ לא תימצא.'
        'reopen.3' = '    אם היא לא נמצאת גם בחלון החדש — הפעילו מחדש את המחשב.'
        'next' = 'הצעדים הבאים:'
        'next.serve' = '  nysh serve            פתיחת התוכנה בדפדפן'
        'next.look' = '  nysh look <תיקייה>    לראות מה יש בסריקות'
        'next.htr' = '  nysh htr install      בניית מנועי הקריאה (torch לכרטיס המסך שלכם)'
        'next.models' = '  nysh models get       הורדת המודלים לכתב יד'
        'next.doctor' = '  nysh doctor           בדיקה של תקלות שלא מורגשות מעצמן'
        'trap.error' = 'שגיאה: {0}'
        'trap.line' = '   (שורה {0} בתוכנת ההתקנה)'
        'trap.tail' = 'שורות הפלט האחרונות:'
        'trap.log' = 'היומן המלא: {0}'
        'trap.title' = 'נישפורקה: ההתקנה לא הושלמה'
        'brand.name' = 'נישפורקה'
        'lnk.desc' = 'קריאת תיקי ארכיון בכתב יד'
        'lnk.site' = 'אתר משפחתי'
        'lnk.site.desc' = 'אתר המשפחה שנבנה מהקנון של נישפורקה'
        'err.448' = 'Windows לא סומכת על התיקייה שבה uv מתקין את Python (os error 448: תיקיית AppData מופנית למיקום אחר או ל-OneDrive). התקינו את נישפורקה מחדש עם תיקיית אינטרפרטרים מחוץ לפרופיל: windows.ps1 -PythonDir D:\Nyshporka\python'
    }
    ru = @{
        'brand.tag' = 'Читает рукописи. Приносит найденное.'
        'hdr.dir' = '  папка: {0}'
        'dry.uv.have' = 'uv                 уже есть: {0}'
        'dry.uv.get' = 'uv                 будет скачан в {0}'
        'dry.python' = 'Python 3.12        управляемый, в {0}; ни в PATH, ни в реестре его не будет'
        'dry.app' = 'Нышпорка           {0}'
        'dry.preset' = 'набор {0}'
        'dry.app2' = '                   в изолированной среде инструмента uv'
        'dry.cmd' = 'команда nysh       {0}'
        'dry.trace' = 'след установщика   {0}'
        'dry.space' = 'папка исследований папка, которую назовёт «nysh init»'
        'dry.space.at' = 'папка исследований {0}'
        'dry.one' = 'среда, кэш uv, справочники и веса — в {0}'
        'dry.eng1' = 'движки чтения      nysh htr install — torch под видеокарту NVIDIA, если драйвер её'
        'dry.eng2' = '                   показывает, иначе под процессор (~2.5–4 ГБ, в папке пространства)'
        'dry.models' = 'модели письма      nysh models get (~215 МБ, sha256 сверяется)'
        'dry.why.own' = 'свои, NYSHPORKA_HTR_VENV={0}'
        'dry.eng.no' = 'движки чтения      не ставятся ({0})'
        'dry.cat.no' = 'справочники        не ставятся (-NoCatalog / NYSH_NO_CATALOG=1)'
        'dry.cat' = 'справочники        из последнего релиза catalog-* (сверка sha256), если рядом нет'
        'dry.path.no' = 'PATH пользователя  не трогается (NYSH_NO_MODIFY_PATH=1)'
        'dry.path' = 'PATH пользователя  одна запись «{0}», если папки там ещё нет'
        'dry.done' = 'Ничего не сделано — это -DryRun.'
        'admin.1' = '  ⚠ Запуск с правами администратора. Всё встанет в профиль пользователя'
        'admin.3' = '    Если работать будет другой пользователь, ему команда nysh и ярлыки'
        'admin.4' = '    не достанутся; устанавливайте из-под его учётной записи.'
        'preflight' = 'Предпроверка: программы из профиля пользователя ({0}) на этом компьютере НЕ ЗАПУСКАЮТСЯ — похоже на политику AppLocker/SRP или правило ASR. Нышпорка ставится в профиль без прав администратора, поэтому здесь она работать не будет. Варианты: запустить установщик правой кнопкой мыши → «Запуск от имени администратора» (тогда всё встанет в профиль администратора) или попросить ИТ разрешить запуск из {0} и {1}.'
        'uv.have' = '✓ uv уже есть: {0}'
        'err.uv' = 'uv не установился в {0}'
        'err.uvsum' = 'uv {0}: контрольная сумма архива не совпала — загрузка повреждена или подменена'
        'err.python' = 'не удалось установить Python 3.12 (uv вернул {0})'
        'py.mirror' = '  uv не докачал архив Python — качаю его средствами Windows и ставлю с диска'
        'app.get' = '⬇ Нышпорка ({0})…'
        'err.app' = 'не удалось установить {0} (uv вернул {1})'
        'app.ok' = '✓ Нышпорка'
        'nocmd.1' = '✗ пакет установлен, но команды нет: {0}'
        'nocmd.2' = '  пришлите, пожалуйста, вывод `uv tool list` — это ошибка установщика,'
        'nocmd.3' = '  а не вашего компьютера'
        'err.nocmd' = 'nysh не найден после установки'
        'info.fail' = '⚠ не удалось записать {0} — ярлыки придётся создать вручную'
        'err.init' = 'не удалось создать рабочее пространство (nysh вернул {0})'
        'eng.get' = '⬇ движки чтения (torch под вашу карту, ~2.5–4 ГБ — несколько минут)…'
        'eng.fail' = '⚠ движки чтения не собрались (nysh вернул {0}) — повторить: nysh htr install'
        'models.get' = '⬇ модели письма…'
        'models.fail' = '⚠ модели письма не загрузились (nysh вернул {0}) — повторить: nysh models get'
        'eng.err' = '⚠ движки чтения не доставлены: {0}'
        'eng.retry' = '  повторить: nysh htr install, затем nysh models get'
        'eng.foreign' = 'ℹ движки чтения заданы переменной NYSHPORKA_HTR_VENV — не трогаю: {0}'
        'eng.ok' = '✓ движки чтения и модели письма'
        'cat.list' = '⚠ не удалось прочитать список релизов GitHub — сеть или лимит API'
        'cat.none' = '⚠ ни одного релиза catalog-* не найдено'
        'cat.nosum' = '⚠ релиз {0}: файл без контрольной суммы sha256 — скачивать без сверки нельзя'
        'cat.nourl' = '⚠ релиз {0}: не найдена ссылка для скачивания'
        'cat.dl' = '⚠ не удалось скачать пакет справочников ({0})'
        'cat.sum' = '⚠ контрольная сумма пакета справочников ({0}) не совпала — не устанавливаю'
        'cat.ok' = '✓ пакет справочников {0}: установлен (sha256 сверен)'
        'cat.same' = '✓ пакет справочников {0}: уже установлен, не скачиваю'
        'cat.refused' = '⚠ «nysh catalog install» отклонил пакет {0}'
        'cat.err' = '⚠ пакет справочников из релиза не установлен: {0}'
        'cat.skip' = 'ℹ справочники не ставятся (-NoCatalog / NYSH_NO_CATALOG=1)'
        'cat.missing' = '⚠ справочников рядом нет — поиск по каталогам архивов будет недоступен'
        'cat.take' = '  взять: {0}'
        'cat.next' = '  далее:  nysh catalog install --from <скачанный zip>'
        'desk.ok' = '✓ ярлык на рабочем столе'
        'trace.fail' = '⚠ не удалось записать {0} — «nysh uninstall» будет спрашивать пути'
        'sum.title' = 'Изменено на этом компьютере:'
        'sum.dir' = '  папка       {0}'
        'sum.bin' = '  команда     {0}'
        'sum.file' = '  файл        {0}'
        'sum.path' = '  PATH        запись «{0}» в переменных среды пользователя'
        'sum.space' = '  папка исследований — папка, которую только что назвал «nysh init»'
        'sum.undo' = '  отменить всё это: nysh uninstall'
        'done' = 'Готово.'
        'reopen.1' = '  ⚠ Закройте это окно и откройте новое — команды ниже работают там.'
        'reopen.2' = '    В окнах, открытых до установки, «nysh» не найдётся.'
        'reopen.3' = '    Если и в новом не найдётся — перезагрузите компьютер.'
        'next' = 'Дальше:'
        'next.serve' = '  nysh serve            открыть приложение в браузере'
        'next.look' = '  nysh look <папка>     посмотреть, что за сканы'
        'next.htr' = '  nysh htr install      собрать движки чтения (torch под вашу карту)'
        'next.models' = '  nysh models get       скачать модели письма'
        'next.doctor' = '  nysh doctor           проверить то, что ломается тихо'
        'trap.error' = 'Ошибка: {0}'
        'trap.line' = '   (строка {0} установщика)'
        'trap.tail' = 'Последние строки вывода:'
        'trap.log' = 'Полный журнал: {0}'
        'trap.title' = 'Нышпорка: установка не завершилась'
        'brand.name' = 'Нышпорка'
        'lnk.desc' = 'Чтение рукописных архивных дел'
        'lnk.site' = 'Сайт семьи'
        'lnk.site.desc' = 'Сайт рода из канона Нышпорки'
        'err.448' = 'Windows не доверяет папке, куда uv ставит Python (os error 448: перенаправленный AppData или OneDrive). Установите Нышпорку заново с папкой интерпретаторов вне профиля: windows.ps1 -PythonDir D:\Nyshporka\python'
    }
}

# Повідомлення поточною мовою; якщо ключа бракує — українською.
function M {
    param([Parameter(Mandatory)][string] $Key,
          [Parameter(ValueFromRemainingArguments)] [object[]] $Rest)
    $text = $Msg[$Lang][$Key]
    if (-not $text) { $text = $Msg['uk'][$Key] }
    if ($Rest) { $text -f $Rest } else { $text }
}

# Звідки брати пак довідників, якщо його немає поруч. Та сама адреса, що її
# друкує `nysh catalog list` на порожньому каталозі (`catalog.store.RELEASES_URL`).
$CatalogUrl = 'https://github.com/SERGIUSH-UA/nyshporka/releases'
# Той самий пак, але звідки його бере САМ інсталятор: перелік релізів API.
# `per_page=100` — розмір СТОРІНКИ, не стеля пошуку: `catalog-*` виходить
# рідко, звичайні релізи — щотижня, тож він з часом зсувається за першу сотню.
$CatalogApi = 'https://api.github.com/repos/SERGIUSH-UA/nyshporka/releases?per_page=100'
if ($env:NYSH_NO_CATALOG -eq '1') { $NoCatalog = [switch]$true }
if (-not $PythonDir) { $PythonDir = Join-Path $Home_ 'python' }
$OneFolder = [bool]$Workspace
if ($OneFolder) {
    $ToolDir  = Join-Path $Home_ 'tools'
    $BinDir   = Join-Path $Home_ 'bin'
    $CacheDir = Join-Path $Home_ 'cache'
    $DataDir  = Join-Path $Home_ 'data'
}
# Дослівно той самий текст, що `UNTRUSTED_MOUNT_HINT` у `setup/update.py`:
# інсталятор і `nysh htr install` при 448 радять одне.
$Untrusted448 = 'Windows не довіряє теці, куди uv ставить Python (os error 448: перенаправлений AppData чи OneDrive). Поставте Нишпорку наново з текою інтерпретаторів поза профілем: windows.ps1 -PythonDir D:\Nyshporka\python'
if ($Lang -ne 'uk') { $Untrusted448 = M 'err.448' }

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'

# ── слід відмови ─────────────────────────────────────────────────────────────
# 🔴 Текст помилки мусить пережити консоль. Майстер `.exe` запускає цей скрипт
# у власному вікні PowerShell, і те вікно закривається разом зі скриптом — а
# майстер показував лише «код 1» і радив читати вікно, якого вже немає (звіт
# користувача 06.09.2026). Тому будь-яка відмова: (1) лягає у `install.log`
# разом з усім виводом, (2) коротко — в `install-error.txt`, який майстер
# вставляє у своє повідомлення, (3) під майстром ще й показується вікном.
$LogFile   = Join-Path $Home_ 'install.log'
$ErrorFile = Join-Path $Home_ 'install-error.txt'
Remove-Item -LiteralPath $ErrorFile -Force -ErrorAction SilentlyContinue

trap {
    $failure = $_
    $lines = @((M 'trap.error' $failure.Exception.Message))
    if ($failure.InvocationInfo -and $failure.InvocationInfo.ScriptLineNumber) {
        $lines += (M 'trap.line' $failure.InvocationInfo.ScriptLineNumber)
    }
    try { Stop-Transcript | Out-Null } catch {}
    # Справжня причина — те, що написав uv або nysh перед «не вдалося». Береться
    # з буфера `Invoke-Logged`; транскрипт тут не годиться — він не бачить
    # виводу exe в консоль, а його заголовок з'їв би весь хвіст.
    $tail = @($script:NativeTail | Where-Object { $_ -and $_.Trim() } | Select-Object -Last 15)
    if ($tail.Count) { $lines += ''; $lines += (M 'trap.tail'); $lines += $tail }
    if ($script:PreflightNote) { $lines += ''; $lines += $script:PreflightNote }
    $lines += ''
    $lines += (M 'trap.log' $LogFile)
    $text = $lines -join [Environment]::NewLine
    Write-Host ''
    Write-Host $text -ForegroundColor Red
    # ⚠ Кодування ANSI навмисно: майстер читає файл як AnsiString і переводить у
    # Unicode системною кодовою сторінкою — саме тією, якою .NET тут пише.
    try { [IO.File]::WriteAllText($ErrorFile, $text, [Text.Encoding]::Default) } catch {}
    if ($Wizard) {
        try {
            (New-Object -ComObject WScript.Shell).Popup(
                $text, 0, (M 'trap.title'), 16) | Out-Null
        } catch {}
    }
    exit 1
}

# Extras під обраний набір. Явно заданий -Source перебиває: хто вписав склад
# руками, знає, чого хоче.
# ⚠ Перелік дублює `core.sections.EXTRAS` — інакше інсталятор мусив би спершу
# поставити пакет, щоб спитати в нього, що ставити. Розбіжність ловить
# `test_installer_extras_match_the_sections`.
$ExtrasByPreset = @{ catalog    = 'nyshporka[app,archives]'
                     researcher = 'nyshporka[app,archives,htr,site]'
                     lab        = 'nyshporka[app,archives,htr,site,train]' }
if (-not $Source) {
    $Source = if ($ExtrasByPreset[$Preset]) { $ExtrasByPreset[$Preset] }
              else { 'nyshporka[app,archives,htr]' }
    # ⚠ Пін чіпляється ЛИШЕ до обчисленого складу. Хто задав `-Source` руками,
    # уже сказав, що саме ставить — дописати туди `==` означало б зіпсувати
    # його специфікацію, а то й видати `nyshporka[app]==1.0==0.6.2`.
    if ($Version) { $Source = "$Source==$Version" }
}

function Say($text, $colour = 'White') { Write-Host $text -ForegroundColor $colour }

# Рушії читання потрібні кожному набору з розділом «Читання» (`core.sections`:
# усі, крім `catalog`).
$WantEngines = (-not $NoEngines) -and ($Preset -ne 'catalog')
# 🔴 Середовище рушіїв, вказане змінною, — чуже: людина зібрала його сама й
# могла тримати там свій torch. `nysh htr install` доставив би туди бракуюче й
# переставив би CPU-torch на CUDA, тож інсталятор його не чіпає взагалі.
$EnginesForeign = [bool]$env:NYSHPORKA_HTR_VENV
if ($EnginesForeign) { $WantEngines = $false }

# Слід, який лишається на машині. Накопичується ПО ХОДУ, а не вгадується
# потім: тека інструментів налаштовується (`UV_TOOL_BIN_DIR`, `XDG_BIN_HOME`),
# і здогад про типове місце збігається лише з типовим випадком. З цього
# переліку `nysh uninstall` знімає РІВНО поставлене.
$Trace = New-Object System.Collections.ArrayList
function Trace($kind, $path) { $null = $Trace.Add("$kind $path") }

# 🔴 Рідну команду НЕ можна глушити через `2>&1` чи `2>$null`.
# Windows PowerShell 5.1 обгортає КОЖЕН рядок, який exe написав у stderr, у
# ErrorRecord `NativeCommandError` — байдуже, що там звичайне інформаційне
# повідомлення, — а `$ErrorActionPreference = 'Stop'` вище робить той
# ErrorRecord ТЕРМІНАЛЬНИМ. Інсталятор помирав рівно на цьому:
# `uv tool update-shell` друкує «Updated PATH to include executable
# directory …» у stderr, і повідомлення про УСПІХ обривало установлення перед
# `nysh init`, `doctor` і ярликом (звіт користувача 28.08.2026 — червона стіна
# там, де насправді все завантажилось).
# ⚠ `2>$null` не рятує: гасне ВИВІД, а не ErrorRecord. Рятує лише тимчасово
# послаблена преференція — тому перенаправлення живе тільки тут.
function Invoke-Muted {
    param([Parameter(Mandatory)][string] $Exe,
          [Parameter(ValueFromRemainingArguments)] [object[]] $Arguments)
    $prev = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try     { & $Exe @Arguments 2>&1 | Out-Null }
    finally { $ErrorActionPreference = $prev }
}

# 🔴 Рідна команда, чий вивід мусить ДІЙТИ до повідомлення про помилку.
# Транскрипт PowerShell не бачить того, що exe пише прямо в консоль (перевірено
# на 5.1: у `install.log` після «⬇ Нишпорка…» ішов одразу кінець транскрипту,
# а причина від uv лишалась у вікні, яке зникло). Тому обидва потоки йдуть
# через `Write-Host` — його транскрипт бачить — і в буфер, з якого trap бере
# останні рядки. Код виходу повертається значенням: `$LASTEXITCODE` читається
# тут же, у тій самій області, де його виставила команда.
$script:NativeTail = New-Object System.Collections.Generic.List[string]
function Invoke-Logged {
    param([Parameter(Mandatory)][string] $Exe,
          [Parameter(ValueFromRemainingArguments)] [object[]] $Arguments)
    $prev = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        & $Exe @Arguments 2>&1 | ForEach-Object {
            $line = "$_"
            Write-Host $line
            $script:NativeTail.Add($line)
        }
        return $LASTEXITCODE
    } finally { $ErrorActionPreference = $prev }
}

# 🔴 `uv python install` падає на ОСТАННЬОМУ кроці — junction мінорної версії
# (`cpython-3.12-…` → `cpython-3.12.15-…`), коли інтерпретатор уже розпакований.
# 15.10.2026: os error 448 повторилась і в `{app}\python`, тобто тека тут ні до
# чого — Windows не дає робити junction узагалі. Junction потрібен uv лише для
# тихих патч-оновлень, тож беремо `python.exe` точної версії напряму, якщо він
# є й запускається. `$null` — це справжня відмова (завантаження тощо).
# Те саме робить пакет (`setup/update.py: ensure_python`) для venv рушіїв.
function Resolve-ExtractedPython([string] $Tail, [string] $Dir, [string] $Version) {
    if ($Tail -notmatch 'Failed to create Python minor version link directory|Missing expected target directory for Python minor version link') { return $null }
    if (-not (Test-Path -LiteralPath $Dir -PathType Container)) { return $null }
    # Лише x64 ($PyReq): на ARM-ноутбуці 23.10.2026 поруч лишився ARM64 3.12.15
    # тієї самої версії, і обхід узяв би його знову — а під нього пакети
    # (cryptography) збираються з сирців.
    $pat = '^cpython-' + [regex]::Escape($Version) + '\.(\d+)-windows-x86_64-none$'
    $best = Get-ChildItem -LiteralPath $Dir -Directory -ErrorAction SilentlyContinue |
        Where-Object { $_.Name -match $pat -and (Test-Path -LiteralPath (Join-Path $_.FullName 'python.exe')) } |
        Sort-Object { [int]([regex]::Match($_.Name, $pat).Groups[1].Value) } -Descending |
        Select-Object -First 1
    if (-not $best) { return $null }
    $exe = Join-Path $best.FullName 'python.exe'
    $prev = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try { $got = & $exe -c "import sys; print('%d.%d' % sys.version_info[:2])" 2>$null } catch { $got = $null }
    finally { $ErrorActionPreference = $prev }
    if ("$got".Trim() -ne $Version) { return $null }
    # Недоробок junction — лише сам junction чи порожня тека: Directory.Delete
    # без рекурсії не йде за junction і не знімає теку з вмістом.
    Get-ChildItem -LiteralPath $Dir -Force -ErrorAction SilentlyContinue |
        Where-Object { $_.Name -match ('^cpython-' + [regex]::Escape($Version) + '-windows-[^-]+-none$') } |
        ForEach-Object { try { [IO.Directory]::Delete($_.FullName, $false) } catch {} }
    return $exe
}

# 🔴 Архів Python повз мережевий стек uv (06.11.2026). У людини `uv python
# install` чотири рази поспіль обривав архів інтерпретатора на тому самому
# місці (~16,7 із 21 МБ): «error reading a body from connection: message
# buffer full». Це відмова TLS-бібліотеки uv (rustls), а не обрив зв'язку,
# тож власні повтори uv її не лікують. Той самий архів качаємо засобами
# Windows (`Invoke-WebRequest`, інший TLS-стек) у теку `$Mirror` і далі
# даємо uv як дзеркало `file://`. Адресу й ім'я файла називає сам uv, а хеш
# архіву він звіряє з власним переліком: підмінений чи недокачаний файл не
# стане (перевірено на uv 0.13.5). Розкладка теки — як у дзеркала:
# `<реліз>/<файл>`. Повертає '' (дзеркало готове) або причину відмови.
function Save-PythonMirror([string] $Uv, [string] $Request, [string] $Mirror) {
    $url = $null
    $prev = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        $json = (& $Uv python list $Request --only-downloads --output-format json 2>$null) -join ''
        $list = $json | ConvertFrom-Json
        foreach ($d in $list) { if ($d.url) { $url = [string]$d.url; break } }
    } catch { $url = $null }
    finally { $ErrorActionPreference = $prev }
    if (-not $url) { return "uv python list ${Request}: адреси архіву немає" }
    $parts = $url -split '/'
    $file = $parts[-1]
    $dir = Join-Path $Mirror $parts[-2]
    $out = Join-Path $dir ([Uri]::UnescapeDataString($file))
    $why = @()
    # Спершу адреса від uv (дзеркало Astral), потім першоджерело на GitHub.
    $github = "https://github.com/astral-sh/python-build-standalone/releases/download/$($parts[-2])/$file"
    foreach ($u in (@($url, $github) | Select-Object -Unique)) {
        try {
            New-Item -ItemType Directory -Force -Path $dir | Out-Null
            Invoke-WebRequest -UseBasicParsing -TimeoutSec 600 -OutFile $out -Uri $u
            return ''
        } catch {
            $why += "$u — $($_.Exception.Message)"
            Remove-Item -LiteralPath $out -Force -ErrorAction SilentlyContinue
        }
    }
    return ($why -join "`n")
}

# Останній рядок stdout рідної команди; stderr і будь-яка відмова — у тишу.
# Для запитань на кшталт «а куди ти кладеш команди»: відповідь або є, або
# лишається порожньою, і викликач бере запасний варіант.
function Get-NativeLine {
    param([Parameter(Mandatory)][string] $Exe,
          [Parameter(ValueFromRemainingArguments)] [object[]] $Arguments)
    $prev = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try     { $out = & $Exe @Arguments 2>$null } catch { $out = $null }
    finally { $ErrorActionPreference = $prev }
    if ($out) { ($out | Select-Object -Last 1).ToString().Trim() } else { '' }
}

# 🔴 Вивід у UTF-8. Без цього кирилиця в консолі перетворюється на кракозябри:
# Windows PowerShell 5.1 бере кодування консолі з системної кодової сторінки, а
# саме на цій поверхні людина читає перше, що каже їй застосунок.
# ⚠ Сам ФАЙЛ мусить лежати з BOM — інакше 5.1 читає його як ANSI, і мова
# ламається ще до першого рядка виводу. Приймач — `test_installer_is_utf8_bom`.
try { [Console]::OutputEncoding = [Text.UTF8Encoding]::new($false) } catch {}
# 🔴 І те саме кодування — з того боку пайпа. `Invoke-Logged` читає вивід
# `nysh` як UTF-8 (рядок вище), а Python під пайпом пише в ANSI-сторінці
# системи: кирилиця приходила кракозябрами, а `✅` у cp1251 немає зовсім —
# `nysh init` падав `UnicodeEncodeError` на повідомленні про успіх (звіт
# користувача 20.09.2026). Змінна живе лише в цьому процесі й дочірніх.
$env:PYTHONIOENCODING = 'utf-8'

# 🐾 Знак ТОЙ САМИЙ, що друкує `nysh info` і старт застосунку — побайтово,
# і це звіряє тест. Інсталятор — найперша поверхня, яку бачить людина, і
# власна лапка тут означала б, що бренд розходиться з першого ж екрана.
Say "  ● ● ● ●" DarkYellow
Say ("  ╭─ ◍ ─╮   " + (M 'brand.name')) DarkYellow
Say ("  ╰─────╯   " + (M 'brand.tag')) DarkGray
Say ""
Say (M 'hdr.dir' $Home_) DarkGray

if ($DryRun) {
    $uvNow = (Get-Command uv -ErrorAction SilentlyContinue).Source
    $binGuess = if ($uvNow) { Get-NativeLine $uvNow tool dir --bin } else { $null }
    if (-not $binGuess) { $binGuess = Join-Path $env:USERPROFILE '.local\bin' }
    if ($OneFolder) { $binGuess = $BinDir }
    Say ""
    if ($uvNow) { Say (M 'dry.uv.have' $uvNow) }
    else         { Say (M 'dry.uv.get' (Join-Path $Home_ 'uv')) }
    Say (M 'dry.python' $PythonDir)
    Say (M 'dry.app' $(if ($Source) { $Source } else { M 'dry.preset' $Preset }))
    Say (M 'dry.app2')
    Say (M 'dry.cmd' (Join-Path $binGuess 'nysh.exe'))
    Say (M 'dry.trace' (Join-Path $Home_ 'install-info.ini'))
    Say "                   $(Join-Path $Home_ 'install-trace.txt')"
    if ($OneFolder) {
        Say (M 'dry.space.at' $Workspace)
        Say (M 'dry.one' $Home_)
    } else { Say (M 'dry.space') }
    if ($WantEngines) {
        Say (M 'dry.eng1')
        Say (M 'dry.eng2')
        Say (M 'dry.models')
    } else {
        $why = if ($EnginesForeign) { M 'dry.why.own' $env:NYSHPORKA_HTR_VENV }
               elseif ($NoEngines) { '-NoEngines' } else { M 'dry.preset' $Preset }
        Say (M 'dry.eng.no' $why)
    }
    if ($NoCatalog) {
        Say (M 'dry.cat.no')
    } else {
        Say (M 'dry.cat')
    }
    if ($env:NYSH_NO_MODIFY_PATH -eq '1') {
        Say (M 'dry.path.no')
    } else {
        Say (M 'dry.path' $binGuess)
    }
    Say ""
    Say (M 'dry.done') Cyan
    exit 0
}

New-Item -ItemType Directory -Force -Path $Home_ | Out-Null
# Журнал усього виводу — і для хвоста в повідомленні про помилку, і для того,
# щоб людині було що надіслати в issue. Без транскрипту цей вивід живе рівно
# стільки, скільки вікно консолі.
try { Start-Transcript -LiteralPath $LogFile -Force | Out-Null } catch {}

# ── 0. передперевірка ────────────────────────────────────────────────────────
# 🔴 Звіт 06.09.2026: установлення падало з кодом 1 у звичайного користувача і
# проходило «від імені адміністратора». Жоден крок нижче прав не потребує —
# усе лягає в профіль, — тож різниця була або в ПОЛІТИЦІ ВИКОНАННЯ (AppLocker,
# SRP, правила ASR: адміністраторам усе, решті лише Program Files і Windows —
# і uv.exe з профілю просто не запускається), або в ІНШОМУ ПРОФІЛІ (інший
# обліковий запис = інші %LOCALAPPDATA%, %TEMP%, домівка). Обидва випадки
# дешево впізнати за секунду, до того як качати гігабайти, і назвати прямо.
$script:PreflightNote = ''

# Підвищення: усе ляже в профіль ЦЬОГО облікового запису. Якщо майстер
# запустили від імені іншого, адміністраторського, — команди `nysh`, PATH і
# ярлики дістануться йому, а не тому, хто працюватиме.
$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$elevated = ([Security.Principal.WindowsPrincipal]$identity).IsInRole(
    [Security.Principal.WindowsBuiltInRole]::Administrator)
if ($elevated) {
    Say ""
    Say (M 'admin.1') Yellow
    Say "    $($identity.Name) ($env:USERPROFILE)." Yellow
    Say (M 'admin.3') DarkGray
    Say (M 'admin.4') DarkGray
}

# Чи запускаються програми з профілю взагалі. Проба — підписаний системний exe,
# скопійований у теку встановлення: правила за шляхом (типові для AppLocker і
# SRP) заблокують саме копію, а не оригінал. Відмова проби НЕ зупиняє
# встановлення (хибне спрацювання коштувало б людині всієї установки), а
# лишає пояснення, яке trap додасть до першої ж справжньої відмови.
# ⚠ Саме `cmd /c echo`, а не `where /?`: той пише довідку в stderr, і проба
# спрацьовувала хибно на цілком здоровій машині (перевірено 06.09.2026).
$probeSrc = Join-Path $env:SystemRoot 'System32\cmd.exe'
$probe = Join-Path $Home_ '_probe.exe'
if (Test-Path -LiteralPath $probeSrc) {
    try {
        Copy-Item -LiteralPath $probeSrc -Destination $probe -Force
        $seen = Get-NativeLine $probe /c echo nysh-probe-ok
        if ($seen -ne 'nysh-probe-ok') {
            $script:PreflightNote = M 'preflight' $Home_ "$env:LOCALAPPDATA\uv"
            Say ""
            Say "  ⚠ $($script:PreflightNote)" Yellow
        }
    } catch {
        # проба не вдалась сама по собі (антивірус, права на копіювання) — це
        # не вирок машині, мовчки йдемо далі
    } finally {
        Remove-Item -LiteralPath $probe -Force -ErrorAction SilentlyContinue
    }
}

$uvDir = Join-Path $Home_ 'uv'
$uv    = Join-Path $uvDir 'uv.exe'

# ── 1. uv ────────────────────────────────────────────────────────────────────
# Спершу дивимось, чи він уже є в системі: тягнути другий екземпляр заради
# 15 МБ немає сенсу, а два різні uv у PATH — джерело плутанини.
if (-not (Test-Path $uv)) {
    $existing = (Get-Command uv -ErrorAction SilentlyContinue).Source
    if ($existing) {
        Say (M 'uv.have' $existing) Green
        $uv = $existing
    } else {
        Say "⬇ uv…" DarkGray
        New-Item -ItemType Directory -Force -Path $uvDir | Out-Null
        # 🔴 Архів фіксованої версії з релізу GitHub, звірений за SHA256, а не
        # `irm https://astral.sh/uv/install.ps1 | iex`. Конвеєр «завантажити й
        # одразу виконати» — шаблон дропера: Defender через нього позначав
        # `nyshporka-setup.exe` трояном (`Bearfoos.B!ml`, 23.10.2026). До того ж
        # чужий скрипт виконувався неперевіреним. Інсталятор uv нам і не
        # потрібен: у PATH і профілі ми нічого не пишемо, uv кличемо повним
        # шляхом із `$uvDir`. Збірка x86_64 і на ARM64 — так само, як і сам
        # `.exe` (`ArchitecturesAllowed=x64compatible`).
        # Оновити: `gh api repos/astral-sh/uv/releases/tags/<версія> --jq
        # '.assets[]|select(.name=="uv-x86_64-pc-windows-msvc.zip")|.digest'`.
        $uvVersion = '0.13.5'
        $uvSha256  = 'a38b8d1902b7cfbc76b423ba1bb456f623f42064cdc72628b6075b89afd1019a'
        $uvZip = Join-Path $Home_ '_uv.zip'
        try {
            Invoke-WebRequest -UseBasicParsing -TimeoutSec 300 -OutFile $uvZip `
                -Uri "https://github.com/astral-sh/uv/releases/download/$uvVersion/uv-x86_64-pc-windows-msvc.zip"
            # ⚠ .NET, а не `Get-FileHash` і `Expand-Archive`: див. пак довідників нижче.
            $sha = [Security.Cryptography.SHA256]::Create()
            $stream = [IO.File]::OpenRead($uvZip)
            try     { $got = [BitConverter]::ToString($sha.ComputeHash($stream)) -replace '-', '' }
            finally { $stream.Dispose(); $sha.Dispose() }
            if ($got -ne $uvSha256) { throw (M 'err.uvsum' $uvVersion) }
            Add-Type -AssemblyName System.IO.Compression.FileSystem
            $zip = [IO.Compression.ZipFile]::OpenRead($uvZip)
            try {
                foreach ($e in $zip.Entries) {
                    if (-not $e.Name) { continue }   # запис теки
                    [IO.Compression.ZipFileExtensions]::ExtractToFile(
                        $e, (Join-Path $uvDir $e.Name), $true)
                }
            } finally { $zip.Dispose() }
        } finally {
            Remove-Item -LiteralPath $uvZip -Force -ErrorAction SilentlyContinue
        }
        if (-not (Test-Path $uv)) { throw (M 'err.uv' $uvDir) }
        Trace 'dir' $uvDir
        Say "✓ uv" Green
    }
}

# ── 2. інтерпретатор ─────────────────────────────────────────────────────────
Say "⬇ Python 3.12…" DarkGray
# 🔴 Дві змінні, і обидві — щоб керований інтерпретатор лишався деталлю
# Нишпорки, а не ставав системним Python 3.12 цієї машини.
# `UV_PYTHON_INSTALL_BIN=0` не кладе виконуваний `python3.12` у теку команд:
# на Unix такий файл ставав першим `python3.12` у PATH раніше за pyenv і
# conda, і за ним їхало все, що зібране під конкретний інтерпретатор
# (скарга розробника 07.09.2026). `UV_PYTHON_INSTALL_REGISTRY=0` не пише
# його в реєстр Windows (PEP 514) — інакше він з'являється в `py`-лаунчері
# та в списках інтерпретаторів чужих IDE, і людина обирає його не знаючи.
# ⚠ Змінними, а не прапорцями: гілка вище могла взяти ЧУЖИЙ uv, старіший за
# 0.8, і невідомий прапорець завалив би встановлення на другому кроці.
$env:UV_PYTHON_INSTALL_BIN = '0'
$env:UV_PYTHON_INSTALL_REGISTRY = '0'
# 🔴 Тека інтерпретаторів — наша, неромінгова (див. `-PythonDir`). Змінна
# процесу, а не постійна змінна користувача: постійна перенаправила б усі
# `uv python install` людини в теку Нишпорки, а `nysh uninstall` зносив би
# чужі інтерпретатори. Подальші виклики uv цього скрипта (`uv tool install`,
# `nysh htr install`) успадковують її звідси, а сама Нишпорка після
# встановлення бере теку з `python_dir=` в `install-info.ini`.
# ⚠ Гілка «uv уже є» могла взяти чужий uv будь-якої версії; змінна старша за
# junction мінорної версії, який і дає 448, тож uv, що його робить, її знає.
$env:UV_PYTHON_INSTALL_DIR = $PythonDir
# 🔴 Саме x64 CPython і лише керований uv (23.10.2026). Голе `3.12` брало й
# системний Python людини — 32-бітний чи ARM64, — і старший uv на ARM-машині
# теж ставив ARM64. Під такий інтерпретатор у `cryptography` (через
# pdfplumber) коліс немає, uv збирав її з сирців Rust-ом і падав на cargo.
# x64 працює й на Windows ARM (емуляція), і під нього є колеса всього стека.
# Те саме просить і `nysh update` (`setup.update.python_request`).
$PyReq = 'cpython-3.12-windows-x86_64-none'
$env:UV_PYTHON_PREFERENCE = 'only-managed'
# 🔴 Розкладка «одна тека»: середовище застосунку, його команда й кеш uv (torch —
# гігабайти) — під обраною текою, а не в профілі. Так само змінні процесу, і з
# тієї самої причини; після встановлення Нишпорка бере їх з `install-info.ini`
# (`setup.update.uv_python_env`), а теку даних — звідти ж (`core.appdirs`).
if ($OneFolder) {
    $env:UV_TOOL_DIR = $ToolDir
    $env:UV_TOOL_BIN_DIR = $BinDir
    $env:UV_CACHE_DIR = $CacheDir
    $env:NYSHPORKA_DATA_DIR = $DataDir
}
$script:NativeTail.Clear()
$rc = Invoke-Logged $uv python install $PyReq
# Що передавати в `--python` далі: запит, або — після збою junction — шлях.
$PythonArg = $PyReq
if ($rc -ne 0) {
    $tail = $script:NativeTail -join "`n"
    $exe = Resolve-ExtractedPython $tail $PythonDir '3.12'
    # Не 448 і не junction — отже, uv не взяв сам архів: ще одна спроба з
    # архівом, скачаним засобами Windows (`Save-PythonMirror`). Змінна дзеркала
    # живе лише на цей виклик: інакше `nysh htr install` шукав би в неіснуючій
    # теці інший Python, якщо попросить.
    if (-not $exe -and $tail -notmatch 'os error 448') {
        Say (M 'py.mirror') DarkGray
        $mirror = Join-Path $Home_ '_python-mirror'
        $hadMirror = $env:UV_PYTHON_INSTALL_MIRROR
        try {
            $why = Save-PythonMirror $uv $PyReq $mirror
            if ($why) { $script:NativeTail.Add($why) }
            else {
                $env:UV_PYTHON_INSTALL_MIRROR = ([Uri]$mirror).AbsoluteUri
                $rc = Invoke-Logged $uv python install $PyReq
                $tail = $script:NativeTail -join "`n"
                if ($rc -ne 0) { $exe = Resolve-ExtractedPython $tail $PythonDir '3.12' }
            }
        } finally {
            $env:UV_PYTHON_INSTALL_MIRROR = $hadMirror
            Remove-Item -LiteralPath $mirror -Recurse -Force -ErrorAction SilentlyContinue
        }
    }
    if ($rc -ne 0) {
        if ($exe) {
            Say "  python.exe → $exe" DarkGray
            $PythonArg = $exe
        } elseif ($tail -match 'os error 448') { throw $Untrusted448 }
        else { throw (M 'err.python' $rc) }
    }
}
Say "✓ Python" Green

# ── 3. застосунок ────────────────────────────────────────────────────────────
# `uv tool install` кладе застосунок у власне ізольоване середовище й дає
# консольну команду. Це саме те, що треба: жодних конфліктів із чужими пакетами.
Say (M 'app.get' $Source) DarkGray
$script:NativeTail.Clear()
$rc = Invoke-Logged $uv tool install --python $PythonArg --force $Source
if ($rc -ne 0) {
    if (($script:NativeTail -join "`n") -match 'os error 448') { throw $Untrusted448 }
    throw (M 'err.app' $Source $rc)
}
Say (M 'app.ok') Green

# ── 3½. де команда й чи можна її набрати ─────────────────────────────────────
# 🔴 PATH тут лагодиться ДВІЧІ, і це дві РІЗНІ речі.
# `uv tool install` кладе `nysh.exe` у власну теку, і на чистій машині її в
# PATH немає. `uv tool update-shell` дописує теку в PATH КОРИСТУВАЧА — тобто
# у вікна, які відкриють ПІСЛЯ; поточне вікно про це не дізнається ніколи. А
# читає «Готово. Далі: nysh serve» і одразу це набирає людина саме в
# ПОТОЧНОМУ вікні — і отримує «nysh не розпізнано як імʼя командлета».
# Тому: теку питаємо в самого uv, дописуємо в PATH ПРОЦЕСУ (щоб працювало
# зараз) і кличемо `update-shell` (щоб працювало в наступних вікнах).
# ⚠ Теку саме питаємо, а не вгадуємо: вона налаштовується (`UV_TOOL_BIN_DIR`,
# `XDG_BIN_HOME`), і здогад `%USERPROFILE%\.local\bin` збігається лише з
# типовим випадком.
$binDir = Get-NativeLine $uv tool dir --bin
if (-not $binDir -or -not (Test-Path $binDir)) {
    $binDir = Join-Path $env:USERPROFILE '.local\bin'   # старий uv без `--bin`
}
$pathWasMissing = -not (($env:PATH -split ';' | Where-Object { $_ } |
                         ForEach-Object { $_.TrimEnd('\') }) -contains $binDir.TrimEnd('\'))
# 🔴 Запис у PATH КОРИСТУВАЧА — єдина зміна в чужому середовищі за все
# встановлення, тож у неї є вимикач і вона потрапляє у звіт. Хто веде PATH
# сам, ставить `NYSH_NO_MODIFY_PATH=1` і отримує рядок для вставки руками.
$keepPath = ($env:NYSH_NO_MODIFY_PATH -eq '1')
if ($pathWasMissing) {
    $env:PATH = "$binDir;$env:PATH"
    if (-not $keepPath) {
        # Знімок ДО й ПІСЛЯ — щоб звіт назвав зміну, якої справді не було
        # раніше: `update-shell` на вже дописаному PATH нічого не робить.
        $userPath = [Environment]::GetEnvironmentVariable('PATH', 'User')
        Invoke-Muted $uv tool update-shell
        if ([Environment]::GetEnvironmentVariable('PATH', 'User') -ne $userPath) {
            Trace 'path' $binDir
        }
    }
}

$nysh = (Get-Command nysh -ErrorAction SilentlyContinue).Source
if (-not $nysh) { $nysh = Join-Path $binDir 'nysh.exe' }
# 🔴 Перевіряємо ПЕРЕД першим викликом. Інакше далі йде `& $nysh init` з
# вигаданим шляхом, і людина читає помилку про конвеєр замість того, що
# застосунок не знайшовся там, де мав лежати.
if (-not (Test-Path $nysh)) {
    Say ''
    Say (M 'nocmd.1' $nysh) Red
    Say (M 'nocmd.2') DarkGray
    Say (M 'nocmd.3') DarkGray
    throw (M 'err.nocmd')
}
Trace 'bin' $nysh

# ── 3¾. слід для майстра ─────────────────────────────────────────────────────
# 🪟 `.exe`-майстер (`install\nyshporka.iss`) кладе ярлики, а при деінсталяції
# знімає застосунок — і для обох дій мусить знати, КУДИ uv поклав команди. Сам
# він цього не з'ясує: `uv` у нього в PATH немає, а тека налаштовується
# (`UV_TOOL_BIN_DIR`, `XDG_BIN_HOME`). Тому шлях лишає той, хто його щойно
# вирахував, — тут.
# ⚠ Кодування UTF-16LE навмисно: майстер читає файл через `GetPrivateProfileString`,
# а той розуміє Unicode лише за BOM UTF-16. Якщо в імені профілю є кирилиця,
# однобайтове кодування дало б шлях, якого не існує, — і ярлик мовчки вказував
# би в нікуди.
# ⚠ Файл службовий: без нього ламаються ярлики, а не сама Нишпорка. Тому
# помилка запису не валить встановлення.
$info = Join-Path $Home_ 'install-info.ini'
try {
    $lines = @('[nyshporka]', "nysh=$nysh", "uv=$uv", "preset=$Preset", "python_dir=$PythonDir")
    if ($OneFolder) {
        $lines += @("tool_dir=$ToolDir", "bin_dir=$BinDir", "cache_dir=$CacheDir",
                    "data_dir=$DataDir", "workspace=$Workspace")
    }
    $lines | Set-Content -LiteralPath $info -Encoding Unicode
} catch {
    Say (M 'info.fail' $info) Yellow
}
Trace 'file' $info

# ── 4. робочий простір ───────────────────────────────────────────────────────
# 🔴 Мовчки не створюємо: тека, що з'явилась сама, — це дослідження, яке потім
# не можуть знайти. `--yes` виправданий тим, що майстер бере шлях із
# драбини джерел (змінна · маркер · типове місце) і ДРУКУЄ, звідки він
# узявся, — тобто мовчазного вибору тут немає.
# ⚠ Не плутати з `$Home_` вище: то тека ВСТАНОВЛЕННЯ, а не простір.
Say ""
# 🔴 Майстер передає теку, яку людина обрала, — тоді простір лягає саме туди,
# а не в «Документи» на C:.
if ($OneFolder) { $rc = Invoke-Logged $nysh init --yes --preset $Preset $Workspace }
else            { $rc = Invoke-Logged $nysh init --yes --preset $Preset }
# 🔴 Простір мусить постати. Без нього застосунок не має де жити, і мовчазний
# провал тут дав би «встановлено» на порожньому місці.
if ($rc -ne 0) { throw (M 'err.init' $rc) }

# ── 4½. рушії читання й моделі письма ────────────────────────────────────────
# 🔴 Доти інсталятор лишав їх людині рядком «Далі: nysh models get», а torch під
# карту — команді `nysh htr install`, про яку треба було знати. Звіт у чаті
# 02.10.2026: людина з GTX 1050 Ti пішла в Docker, бо не знала, що нативна
# установка сама підбирає колесо під карту, — і вечір пішов на образ у 12 ГБ і
# сумісність Docker Desktop з драйвером. Тепер карту питає `nvidia-smi` тут же.
# 🔴 Жоден збій тут не валить установлення: застосунок уже стоїть, каталоги
# працюють, а рушії можна доставити пізніше тією самою командою. Тому все під
# try, відповідь — $true/$false, і функція не пише в конвеєр нічого іншого.
function Install-Engines {
    param([Parameter(Mandatory)][string] $Nysh)
    $ok = $true
    try {
        Say ""
        Say (M 'eng.get') DarkGray
        $rc = Invoke-Logged $Nysh htr install
        if ($rc -ne 0) {
            Say (M 'eng.fail' $rc) Yellow
            $ok = $false
        }
        # Ваги — незалежно від рушіїв: вони спільні на машину й знадобляться,
        # щойно рушії доставлять.
        Say (M 'models.get') DarkGray
        $rc = Invoke-Logged $Nysh models get
        if ($rc -ne 0) {
            Say (M 'models.fail' $rc) Yellow
            $ok = $false
        }
    } catch {
        Say (M 'eng.err' $_.Exception.Message) Yellow
        Say (M 'eng.retry') DarkGray
        $ok = $false
    }
    return $ok
}

$EnginesOk = $false
if ($EnginesForeign) {
    Say ""
    Say (M 'eng.foreign' $env:NYSHPORKA_HTR_VENV) DarkGray
}
if ($WantEngines) {
    $EnginesOk = Install-Engines -Nysh $nysh
    if ($EnginesOk) { Say (M 'eng.ok') Green }
}

# ⚠ А ось код виходу `doctor` навмисно НЕ перевіряється — рівно як `|| true` в
# `unix.sh`. Він віддає 1 на будь-якому `fail`, а `fail` — це, зокрема, «менше
# 5 ГБ вільного місця» (`setup/doctor.py`). Тобто на ноутбуці з повним диском
# цілком успішне встановлення виглядало б як провал — і саме в тієї аудиторії,
# що возить скани на зовнішніх дисках. Doctor тут світить лампочки, а не судить
# установлення.
$null = Invoke-Logged $nysh doctor

# ── 5. довідники ─────────────────────────────────────────────────────────────
# 🗂 Газетир і реєстри описів їдуть В КОМПЛЕКТІ — саме тому, що без них перше
# питання («де метрики мого села») лишається без відповіді, а людина не знає, що
# саме треба доставити. У КОЛЕСІ їх немає навмисно: каталог оновлюється, коли
# архів виклав новий опис, а код — коли полагодили ваду; це різні годинники, і
# `pip install --upgrade` заміщає дерево разом із тим, що користувач наклав.
# ⚠ `$PSScriptRoot` порожній, коли скрипт запустили віддалено (`irm | iex`):
# у пам'яті немає теки, «поруч» із якою можна щось шукати. Порожній `-Path`
# зараз мовчки не дає нічого, і поведінка виходить правильна — але випадково.
# Умова робить її навмисною й переживе будь-яку зміну в PowerShell.
#
# 🔴🔴 Пака поруч немає — беремо його з останнього релізу `catalog-РРРР-ММ-ДД`.
# Майстер `.exe` везе пак із собою, а запуск без клону (`irm … -OutFile`, як
# велить шапка) — ні, і `nysh find` по каталогах архівів мовчав би завжди.
# Той самий порядок, що в `unix.sh`: найновіший недрафтовий `catalog-*` з
# асетом `nyshporka-catalog-*.zip` → sha256 проти поля `digest`, яке рахує
# сам GitHub → `nysh catalog install --from`. Суми немає чи не збіглась — НЕ
# ставимо: обірваний файл виглядає як пак і навіть розпаковується, а вада
# вилазить аж нулем у пошуку, який ніхто не відрізнить від чесного.
# 🔴 Жоден збій тут не сміє звалити встановлення: каталог необов'язковий, а
# `$ErrorActionPreference = 'Stop'` зробив би будь-яку мережеву відмову
# термінальною — і trap показав би «установлення не завершилось» людині, в
# якої застосунок уже стоїть. Тому все під try, відповідь — $true/$false.
# ⚠ Функція не сміє нічого писати в конвеєр, крім відповіді: зайвий об'єкт
# перетворить `$false` на масив, а непорожній масив для `if` — істина.
function Install-CatalogFromRelease {
    param([Parameter(Mandatory)][string] $Nysh)
    # `GetTempPath()`, а не `$env:TEMP`: на Windows це та сама тека, а
    # приймач проганяє функцію й під pwsh на Linux, де `$env:TEMP` немає.
    $tmp = Join-Path ([IO.Path]::GetTempPath()) ('nysh-catalog-' + [guid]::NewGuid().ToString('N'))
    try {
        $releases = @()
        for ($page = 1; $page -le 10; $page++) {
            try {
                # ⚠ 5.1 віддає JSON-масив ОДНИМ об'єктом, а не елементами;
                # `ForEach-Object` розгортає його. 7.x розгортає сам — результат
                # той самий.
                $batch = @(Invoke-RestMethod -Uri "$CatalogApi&page=$page" `
                               -TimeoutSec 20 -UseBasicParsing | ForEach-Object { $_ })
            } catch {
                # Мережа впала не на першій сторінці — уже прочитане чесніше
                # за повну відмову: найновіший `catalog-*` може бути серед нього.
                if ($page -gt 1) { break }
                Say (M 'cat.list') Yellow
                return $false
            }
            if ($batch.Count -eq 0) { break }     # порожня сторінка — кінець списку
            $releases += $batch
        }
        # Дати ISO сортуються рядком правильно — порівняння рядків навмисне.
        $best = $releases |
            Where-Object { -not $_.draft -and "$($_.tag_name)" -match '^catalog-\d{4}-\d{2}-\d{2}$' } |
            ForEach-Object {
                $asset = @($_.assets) |
                    Where-Object { "$($_.name)" -like 'nyshporka-catalog-*.zip' } |
                    Select-Object -First 1
                if ($asset) { [pscustomobject]@{ Tag = "$($_.tag_name)"; Asset = $asset } }
            } |
            Sort-Object Tag -Descending | Select-Object -First 1
        if (-not $best) {
            Say (M 'cat.none') Yellow
            return $false
        }
        $tag = $best.Tag
        # 🔴 Той самий зріз уже стоїть — не качаємо й не перезаписуємо: доти
        # кожне оновлення тягнуло ті самі ~50 МБ наново.
        $name = "$($best.Asset.name)"
        # ⚠ Прямо, а не `Get-NativeLine`: функцію приймач бере з файла саму.
        $have = ''
        $prev = $ErrorActionPreference
        $ErrorActionPreference = 'Continue'
        try { $have = "$(& $Nysh catalog origin | Select-Object -Last 1)".Trim() } catch {}
        finally { $ErrorActionPreference = $prev }
        if ($name -and $have -eq $name) {
            Say (M 'cat.same' $tag) DarkGray
            return $true
        }
        # `digest` — це `sha256:<64 hex>`; форма звіряється ДО завантаження,
        # щоб не тягнути мегабайти заради асета, який однаково не звірити.
        if (-not ("$($best.Asset.digest)" -match '^sha256:([0-9a-fA-F]{64})$')) {
            Say (M 'cat.nosum' $tag) Yellow
            return $false
        }
        $want = $Matches[1]
        $url = "$($best.Asset.browser_download_url)"
        if (-not $url) {
            Say (M 'cat.nourl' $tag) Yellow
            return $false
        }

        New-Item -ItemType Directory -Force -Path $tmp | Out-Null
        $zip = Join-Path $tmp 'pack.zip'
        try {
            Invoke-WebRequest -Uri $url -OutFile $zip -TimeoutSec 120 -UseBasicParsing
        } catch {
            Say (M 'cat.dl' $tag) Yellow
            return $false
        }
        # ⚠ .NET, а не `Get-FileHash`: 5.1, запущений із вікна PowerShell 7,
        # успадковує його `PSModulePath`, бере чужий `Microsoft.PowerShell.Utility`
        # і `Get-FileHash` просто не знаходить (відтворено 18.09.2026).
        $sha = [Security.Cryptography.SHA256]::Create()
        $stream = [IO.File]::OpenRead($zip)
        try     { $got = [BitConverter]::ToString($sha.ComputeHash($stream)) -replace '-', '' }
        finally { $stream.Dispose(); $sha.Dispose() }
        # `-ne` у PowerShell байдужий до регістру: .NET дає ВЕЛИКІ літери,
        # GitHub — малі.
        if ($got -ne $want) {
            Say (M 'cat.sum' $tag) Yellow
            return $false
        }
        $pack = Join-Path $tmp 'pack'
        # ⚠ .NET, а не `Expand-Archive`, з тієї ж причини, що й хеш вище: 5.1 з
        # вікна PowerShell 7 бере його модуль Archive і падає на «Cannot find an
        # overload for ExtractToDirectory» (14.11.2026). Тека нова, тож -Force
        # не потрібен.
        Add-Type -AssemblyName System.IO.Compression.FileSystem
        [IO.Compression.ZipFile]::ExtractToDirectory($zip, $pack)
        $rc = Invoke-Logged $Nysh catalog install --from $pack --origin $name
        if ($rc -eq 0) {
            Say (M 'cat.ok' $tag) Green
            return $true
        }
        Say (M 'cat.refused' $tag) Yellow
        return $false
    } catch {
        Say (M 'cat.err' $_.Exception.Message) Yellow
        return $false
    } finally {
        Remove-Item -LiteralPath $tmp -Recurse -Force -ErrorAction SilentlyContinue
    }
}

$seed = if ($PSScriptRoot) {
    Get-ChildItem -Path $PSScriptRoot -Filter 'nyshporka-catalog-*.zip' `
        -ErrorAction SilentlyContinue | Select-Object -First 1
} else { $null }
if ($seed -and (Get-NativeLine $nysh catalog origin) -eq $seed.Name) {
    # Пак у комплекті `.exe` — той самий, що вже стоїть: не розпаковуємо.
    Say (M 'cat.same' $seed.Name) DarkGray
} elseif ($seed) {
    $tmp = Join-Path $env:TEMP ('nysh-catalog-' + [guid]::NewGuid().ToString('N'))
    # ⚠ .NET, а не `Expand-Archive`: див. `Install-CatalogFromRelease` вище.
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    [IO.Compression.ZipFile]::ExtractToDirectory($seed.FullName, $tmp)
    $null = Invoke-Logged $nysh catalog install --from $tmp --origin $seed.Name
    Remove-Item -Recurse -Force $tmp -ErrorAction SilentlyContinue
} elseif ($NoCatalog) {
    Say (M 'cat.skip') DarkGray
} elseif (Install-CatalogFromRelease -Nysh $nysh) {
    # встановлено — рядок «✓» уже надрукувала сама функція
} else {
    # 🔴 Порада мусить казати, ЗВІДКИ взяти. Пак довідників лежить окремим
    # релізом (він оновлюється, коли архів виклав новий опис, а не коли
    # полагодили ваду), тож поруч із інсталятором його не буває НІКОЛИ, якщо
    # людина не зібрала комплект сама. Без адреси цей рядок читався як «щось
    # загубилось при встановленні», а `nysh find` мовчки лишався без каталогів.
    Say (M 'cat.missing') Yellow
    Say (M 'cat.take' $CatalogUrl) DarkGray
    Say (M 'cat.next')
}

# ── 6. ярлик ─────────────────────────────────────────────────────────────────
if (-not $NoLauncher) {
    $lnk = Join-Path ([Environment]::GetFolderPath('Desktop')) 'Нишпорка.lnk'
    $sh = New-Object -ComObject WScript.Shell
    $s = $sh.CreateShortcut($lnk)
    $s.TargetPath = $nysh
    $s.Arguments = 'serve'
    # Із простору: `nysh serve` знаходить його за маркером, а не вгадує.
    $s.WorkingDirectory = $(if ($OneFolder) { $Workspace } else { $Home_ })
    $s.Description = M 'lnk.desc'
    $s.Save()
    Trace 'file' $lnk
    # Другий ярлик — одразу сайт роду: той самий застосунок, але вкладка
    # відкривається на /site/. Уже запущена Нишпорка лише відкриває вкладку.
    $site = Join-Path ([Environment]::GetFolderPath('Desktop')) ((M 'lnk.site') + '.lnk')
    $s2 = $sh.CreateShortcut($site)
    $s2.TargetPath = $nysh
    $s2.Arguments = 'serve --page site'
    $s2.WorkingDirectory = $s.WorkingDirectory
    $s2.Description = M 'lnk.site.desc'
    $s2.Save()
    Trace 'file' $site
    Say (M 'desk.ok') Green
}

# ── 7. що змінилось на цій машині ────────────────────────────────────────────
# 🔴 Перелік і друкується, і лягає на диск. Друкується — бо людина має право
# знати, що з нею зробили, не читаючи скрипта; лягає на диск — бо саме з
# нього `nysh uninstall` знімає РІВНО поставлене, а не те, що здається
# типовим. Скарга розробника 07.09.2026 була про обидві половини: змінили
# мовчки і зняти не було чим.
$traceFile = Join-Path $Home_ 'install-trace.txt'
Trace 'file' $traceFile
try {
    # 🔴 ДОПИСУЄМО до сліду попередніх запусків, а не затираємо його. Повторний
    # запуск — це й оновлення новим `.exe` поверх старого — бачить uv у теці
    # застосунку й теку команд уже в PATH, тож сам не записує ні `dir`, ні
    # `path`. Перезапис лишав у файлі лише `bin` і `file`, і допис у PATH,
    # зроблений ПЕРШИМ запуском, `nysh uninstall` більше не знімав. Друкуємо
    # нижче лише зміни цього запуску — на диск лягає їхнє об'єднання.
    $kept = @()
    if (Test-Path -LiteralPath $traceFile) {
        $kept = @(Get-Content -LiteralPath $traceFile -Encoding UTF8 |
                  Where-Object { $_ -and $_.Trim() -and -not $Trace.Contains($_) })
    }
    (@($kept) + @($Trace)) | Set-Content -LiteralPath $traceFile -Encoding UTF8
} catch {
    Say (M 'trace.fail' $traceFile) Yellow
}

Say ""
Say (M 'sum.title') Cyan
foreach ($line in $Trace) {
    $kind, $path = $line -split ' ', 2
    switch ($kind) {
        'dir'  { Say (M 'sum.dir' $path) DarkGray }
        'bin'  { Say (M 'sum.bin' $path) DarkGray }
        'file' { Say (M 'sum.file' $path) DarkGray }
        'path' { Say (M 'sum.path' $path) DarkGray }
        default { Say "  $kind $path" DarkGray }
    }
}
Say (M 'sum.space') DarkGray
Say (M 'sum.undo') DarkGray

Say ""
Say (M 'done') Cyan

# 🔴 Підказка стоїть ПЕРЕД переліком команд і сказана однією фразою, без слова
# «PATH». Відгук користувача 28.08.2026: «Побачив єдине знайоме слово
# "перезапустити" і надіслав комп'ютер перезапускатися. Ніби допомогло». Тобто
# пояснення механіки тут не читається взагалі — читається дія. Перезапуск вікна
# дешевший за перезапуск машини, тому названий першим; машина — як запасний
# варіант, а не як порада за замовчуванням.
if ($pathWasMissing) {
    Say ""
    Say (M 'reopen.1') Yellow
    Say (M 'reopen.2') DarkGray
    Say (M 'reopen.3') DarkGray
}

Say ""
Say (M 'next') Cyan
Say (M 'next.serve')
Say (M 'next.look')
if ($Preset -ne 'catalog' -and -not $EnginesOk -and -not $EnginesForeign) {
    Say (M 'next.htr')
    Say (M 'next.models')
}
Say (M 'next.doctor')

# 🔴 Успіх кажемо ЯВНО. `powershell -File` коду виходу останньої рідної команди
# назовні не віддає (перевірено на 5.1), тож нуль тут виходив би випадково — а
# на випадковість спирається `.exe`-майстер: саме за цим кодом він вирішує,
# показати «готово» чи сторінку помилки. Заразом це означає, що кожна рідна
# команда, дописана нижче, мусить перевірятись явно — тихо просочитись назовні
# її відмова більше не зможе.
try { Stop-Transcript | Out-Null } catch {}
exit 0
