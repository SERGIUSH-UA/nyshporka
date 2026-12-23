# התקנה וחיבור של עוזר

הדרך הראשית לא דורשת אף פקודה: שלוש תוכנות בסדר הנכון ובקשה אחת מוכנה
מראש. זה נמשך 30 עד 40 דקות, ורוב הזמן הולך על הורדות.

!!! note "למה לא צ׳אט באתר"

    בספרים שכבר נקראו אפשר לחפש ישר בצ׳אט, ב-claude.ai או ב-chatgpt.com:
    [חברו אליו את נישפורקה](https://nyshporka.online/he/connector).
    אבל את הסריקות שלכם הצ׳אט לא יכול לקרוא: אין לו גישה לדיסק שלכם. לשם כך
    צריך **תוכנת עוזר**, שמשוחחת בדיוק כמו צ׳אט, אבל מבצעת בעצמה פעולות
    במחשב ומבקשת רשות לפני כל אחת מהן.

!!! tip "אותו הדבר בווידאו"

    שיעורים 3 עד 5 ב[סדרת סרטוני ההדרכה](https://nyshporka.online/he/uroky)
    מראים את ההתקנה ב-Windows צעד אחר צעד. העוזר בסרטונים הוא Codex (ראו
    ״עוזרים אחרים״ בהמשך); עם Claude Desktop הסדר זהה: Git, נישפורקה, העוזר,
    תיקיית העבודה, הבקשה המוכנה. השיעורים באוקראינית, עם כתוביות ש-YouTube
    יכול לתרגם לעברית.

## מה צריך

* Windows 10 או 11, macOS או Linux.
* כ-5 GB פנויים: מודלי הקריאה וכל מה שדרוש להם תופסים 2.5 GB.
* מינוי **Claude Pro או Max** — בשביל Claude Desktop
  ([המסלולים](https://claude.com/pricing)). או מינוי ChatGPT — בשביל Codex.
  נישפורקה עצמה בחינם: משלמים רק על העוזר.

## שלב 1. Git for Windows

הורידו את [Git for Windows](https://git-scm.com/downloads/win) והתקינו אותו
בלחיצה על ״Next״ בכל המסכים. בלעדיו הלשונית Code ב-Claude Desktop לא נפתחת,
ונישפורקה צריכה אותו כדי להתקין את מודלי הקריאה. ב-macOS בדרך כלל Git כבר
מותקן.

## שלב 2. התקנת נישפורקה

את נישפורקה מתקינים **אחרי Git**: בלעדיו התוכנה שקוראת כתבי יד לא תותקן.
את העוזר מתקינים אחרון (ההסבר — בשלב 3).

=== "Windows"

    1. [:material-download: הורידו את תוכנת ההתקנה](https://github.com/SERGIUSH-UA/nyshporka/releases/latest/download/nyshporka-setup.exe){ .md-button .md-button--primary }
       והפעילו אותה.
    2. אם Windows מציגה **״Windows protected your PC״** — ״More info״ ←
       ״Run anyway״. כך Windows מגיבה לכל תוכנה שעדיין מעטים הורידו. ואם
       האנטי-וירוס קורא לתוכנת ההתקנה ״סוס טרויאני״ ומסלק את הקובץ, ראו
       [״האנטי-וירוס זיהה את תוכנת ההתקנה כסוס טרויאני״](#defender).

       אם בחלון כתוב **״Smart App Control blocked part of this app״** —
       אין שם כפתור ״Run״, ותוכנת ההתקנה לא תיפתח כל
       עוד התכונה הזאת פועלת: עדיין אין לה חתימה דיגיטלית. לכיבוי:
       ״Windows Security״ ← ״App & browser control״ ← ״Smart App Control
       settings״ ← ״Off״, ואז מפעילים שוב את תוכנת ההתקנה. בחלק מהגרסאות של
       Windows 11 אפשר להפעיל את התכונה מחדש רק בהתקנה מחדש של המערכת.
    3. במסך **״היכן תגור נישפורקה״** בחרו תיקייה בכונן עם די מקום
       (דרושים כ-10 GB), למשל `D:\Genealogy\Nyshporka`. בתיקייה האחת הזאת
       יהיה הכול: התוכנה, מנועי הקריאה והמחקר שלכם.
    4. בשאלה ״מה מתקינים״ השאירו **״הכול (מומלץ)״**. הערכה הקלה כוללת רק
       קטלוגים של ארכיונים, בלי קריאת כתבי יד ובלי חיפוש המשפחה.
    5. בסוף השאירו את שתי תיבות הסימון מסומנות: ״הפעל נישפורקה״ תפתח את
       התוכנה בדפדפן (זה המחשב שלכם, לא אתר: היא עובדת גם בלי אינטרנט),
       והשנייה — את המדריך הזה, מהשלב הבא.

=== "macOS ו-Linux"

    פתחו את ״Terminal״, הדביקו שורה אחת ולחצו Enter:

    ```sh
    curl -LsSf https://raw.githubusercontent.com/SERGIUSH-UA/nyshporka/main/install/unix.sh | sh
    ```

    כשהסקריפט מסיים, סגרו את חלון הטרמינל.

## שלב 3. Claude Desktop { #pomichnyk }

1. הורידו את האפליקציה:
   [Windows](https://claude.ai/api/desktop/win32/x64/setup/latest/redirect),
   [macOS](https://claude.ai/api/desktop/darwin/universal/dmg/latest/redirect).
2. הפעילו אותה והיכנסו לחשבון שלכם.
3. לחצו על הלשונית **Code** למעלה, במרכז.

!!! warning "אם Claude כבר היה מותקן במחשב"

    סגרו אותו **לגמרי** — לחיצה ימנית על הסמל ליד השעון ← ״Quit״ — ופתחו
    שוב. התוכנה זוכרת היכן לחפש פקודות מרגע ההפעלה שלה, ולכן היא לא מכירה
    את נישפורקה שהותקנה זה עתה. הסימן לכך: העוזר כותב שהפקודה `nysh` לא
    נמצאה.

## שלב 4. פתיחת תיקיית העבודה

בלשונית Code, לפני שכותבים משהו:

1. בחרו **Local** — העוזר יעבוד במחשב שלכם.
2. **Select folder** ← התיקייה שבחרתם בתוכנת ההתקנה במסך ״היכן תגור
   נישפורקה״ (ברירת המחדל: `Documents\Нишпорка`). שם יהיו הסריקות,
   הטקסטים שנקראו וההערות. שכחתם איפה היא? הנתיב כתוב בתחתית העמוד הראשי
   של התוכנה.
3. מצב ההרשאות — **Manual**: העוזר יבקש רשות לפני כל פעולה, ותראו בדיוק
   מה הוא עושה.

## שלב 5. הדבקת הבקשה המוכנה

העתיקו את כל הטקסט לשדה הכתיבה ולחצו Enter:

```text
נא לקרוא את https://raw.githubusercontent.com/SERGIUSH-UA/nyshporka/main/AGENTS.md
קודם כול נא להסביר לי בקצרה מהי נישפורקה ומה נעשה עכשיו.
אחר כך נא לבצע לפי ההוראות את כל מה שדרוש כדי שנישפורקה תהיה מוכנה במחשב הזה: לבדוק
את המחשב, להתקין לפי הצורך את מנועי הקריאה ואת המודלים, ולהתקין את המיומנויות (skills)
לכל הפרויקטים. נא להסביר לי כל צעד במילים פשוטות.
כשהכול ירוק — נא לשאול אותי איזה שם משפחה מחפשים ובאילו צורות כתיב.
```

העוזר יקרא את ההוראות שנכתבו בשבילו, ובכל פעם, אחרי בקשת רשות:

* יבדוק את המחשב (`nysh doctor`);
* יתקין את מודלי הקריאה (`nysh htr install`, `nysh models get`) — זה השלב
  הארוך ביותר, כ-2.5 GB;
* יתקין את המיומנויות — נהלי עבודה מוכנים (`nysh skills install --user`);
* ישאל איזה שם משפחה מחפשים.

סיימתם כשהעוזר אומר שאין בבדיקה שורות אדומות ושואל מה שם המשפחה. הלאה —
[״איך עובדים״](start.md).

## עוזרים אחרים { #inshi-pomichnyky }

**Codex** (של OpenAI, במינוי ChatGPT):
[האפליקציה](https://learn.chatgpt.com/docs/quickstart) או
[הגרסה לטרמינל](https://learn.chatgpt.com/docs/cli). שלבים 1 ו-2 זהים;
בשלב 4 פתחו את התיקייה `Documents\Нишпорка`; ובבקשה, במקום ״להתקין את
המיומנויות (skills) לכל הפרויקטים״, כתבו ״להתקין את המיומנויות (skills)
בתיקייה `~/.agents/skills`״.

**Claude Code בטרמינל** — מספיקות שורה אחת והפעלה:

```powershell
nysh skills install --user   # מיומנויות לכל הפרויקטים
claude
```

**אחרים** — כל עוזר שקורא מיומנויות בפורמט `SKILL.md`
(Agent Skills), כולל OpenClaw. כדי להתקין אותן בתיקייה שלו:
`nysh skills install --target <folder>`.

## עדכון של נישפורקה מותקנת { #onovyty }

ב-Windows הכי פשוט להוריד תוכנת התקנה חדשה ולהפעיל אותה מעל הקיימת:
המחקר, המודלים ומאגרי העזר נשארים במקומם. דרך אחרת — `nysh update`
(קודם סגרו את התוכנה) או הכפתור ״לעדכן עכשיו״ במסך ״עדכונים״ בתוכנה.
אחר כך כתבו לעוזר ״נא לבצע את המיגרציה״ או הריצו `nysh migrate`: הפקודה
תעדכן את הידע של העוזר ותגיד אם צריך להריץ `nysh models get`,
`nysh skills install` או `nysh text index`. מה יצא — בעמוד
[״מה חדש״](whats-new.md); עוד על עדכונים —
[בשאלות הנפוצות](faq.md#onovlennia).

## אם משהו לא בסדר { #yakshcho-shchos-ne-tak }

| מה רואים | מה עושים |
|---|---|
| העוזר: ״הפקודה `nysh` לא נמצאה״ | סוגרים את Claude לגמרי (הסמל ליד השעון ← Quit) ופותחים שוב. בטרמינל — פותחים חלון חדש; אם זה לא עזר — מפעילים מחדש את המחשב |
| הלשונית Code מציעה לשדרג את המסלול | דרוש מינוי Claude Pro או Max |
| העוזר: ״סביבת המנועים לא מוכנה״ | כתבו לו: ״נא להתקין את מנועי הקריאה ואת המודלים״ |
| העוזר: ״torch לא נטען״, ״חסר Visual C++״ | כתבו לו: ״נא להתקין את מנועי הקריאה״. נישפורקה תתקין את הרכיב Microsoft Visual C++ — Windows תבקש הרשאת מנהל, אשרו אותה |
| העוזר לא רואה את התיקייה עם הסריקות | התיקייה נמצאת מחוץ לתיקיית העבודה; העוזר אמור לבקש רשות להוסיף אותה לרישום (`nysh roots add`). הקבצים לא מועברים לשום מקום |
| תוכנת ההתקנה הסתיימה ב״קוד 1״ | בדקו את השורות האחרונות של הפלט. לרוב זו הורדה שנקטעה, מחסור במקום או אנטי-וירוס |
| משהו אחר | [כתבו לנו](https://github.com/SERGIUSH-UA/nyshporka/issues) וצרפו מילה במילה מה שכתב העוזר |

### האנטי-וירוס זיהה את תוכנת ההתקנה כסוס טרויאני { #defender }

Microsoft Defender מסמן לפעמים את `nyshporka-setup.exe` כסוס טרויאני, לרוב
בשם כמו `Trojan:Win32/Bearfoos.B!ml`. הסיומת `!ml` פירושה שמודל אוטומטי חשד
בתוכנה לפי מאפיינים כלליים, ולא שנמצא בה וירוס מוכר. זה קורה לתוכנות בלי
חתימה דיגיטלית שעדיין מעטים הורידו.

לפני שמאשרים את הקובץ, ודאו שהוא אמיתי:

1. תוכנת ההתקנה צריכה להיות מהכפתור שבעמוד הזה או
   מ[עמוד הגרסאות](https://github.com/SERGIUSH-UA/nyshporka/releases)
   ב-GitHub. קובץ שהגיע בדרך אחרת (מסנג׳ר, אתר לשיתוף קבצים, אתר זר) —
   מחקו והורידו מחדש.
2. החזירו את הקובץ מההסגר: ״Windows Security״ ← ״Virus & threat
   protection״ ← ״Protection history״ ← הרשומה על הקובץ ← ״Actions״ ←
   ״Restore״. בינתיים אל תפעילו אותו.
3. פתחו את PowerShell (Start ← הקלידו `PowerShell`) והדביקו שלוש שורות.
   אם הקובץ לא נמצא ב-Downloads, שנו את הנתיב בשורה הראשונה:

    ```powershell
    $f = "$env:USERPROFILE\Downloads\nyshporka-setup.exe"
    $r = Invoke-RestMethod https://api.github.com/repos/SERGIUSH-UA/nyshporka/releases/latest
    ($r.assets | Where-Object name -eq 'nyshporka-setup.exe').digest -eq ('sha256:' + (Get-FileHash $f).Hash.ToLower())
    ```

- **`True`**: הקובץ זהה לגרסה האחרונה ב-GitHub, וזו אזעקת שווא. הפעילו את
  תוכנת ההתקנה. אם Defender מסלק אותה שוב, בחרו ב-״Protection history״
  באפשרות ״Allow on device״.
- **`False`**: זה לא הקובץ הנכון, או שמאז יצאה גרסה חדשה. אל תפעילו אותו:
  מחקו והורידו מחדש בכפתור שבשלב 2. אם גם הקובץ החדש נותן
  `False`, [כתבו לנו](https://github.com/SERGIUSH-UA/nyshporka/issues).

## בלי עוזר, או עם Python

אם כבר יש לכם Python או `uv`, החבילה מותקנת מ-PyPI:

```bash
uv tool install "nyshporka[app,archives,htr]"   # או: pip install "nyshporka[app,archives,htr]"
nysh init                      # יצירת תיקיית העבודה
nysh doctor                    # בדיקת המחשב
nysh serve                     # פתיחת התוכנה בדפדפן
nysh htr install               # סביבה למודלי הקריאה, פעם אחת
nysh models get                # מודלי הקריאה, פעם אחת
```

התקנה בפקודה ל-Windows בלי Python — ב-PowerShell:

```powershell
irm https://raw.githubusercontent.com/SERGIUSH-UA/nyshporka/main/install/windows.ps1 -OutFile "$env:TEMP\nysh-install.ps1"
powershell -ExecutionPolicy Bypass -File "$env:TEMP\nysh-install.ps1"
```

??? note "למנוסים: ערכות, אפשרויות של תוכנת ההתקנה, היכן נמצא המחקר"

    **ערכות.** `nysh init` שואלת במה תשתמשו; אפשר לשנות בכל עת עם
    `nysh sections`, בלי התקנה מחדש.

    | ערכה | מה כלול |
    |---|---|
    | `catalog` | קטלוגים, גזטיר, אינוונטרים של פונדים — בלי מודלי קריאה, חוסך כ-2.5 GB |
    | `amateur` | + קריאת כתבי יד וצפיין |
    | `researcher` (ברירת המחדל) | + חיפוש במה שנקרא, רישום, ייצוא |
    | `lab` | + סימון שורות ואימון נוסף של המודלים (`nysh train`) |

    **אפשרויות.** זהות לסקריפטים ול-`.exe`:

    | מה קובעים | `windows.ps1` | `unix.sh` | `.exe` |
    |---|---|---|---|
    | ערכה | `-Preset catalog` | `NYSH_PRESET=catalog` | `/PRESET=catalog` |
    | הרכב החבילה כולו | `-Source 'nyshporka[app,archives]'` | `NYSH_SOURCE=…` | — |
    | גרסה מסוימת | `-Version X.Y.Z` | דרך `NYSH_SOURCE` | מוטמעת בקובץ |
    | תיקייה אחת להכול | `-Workspace D:\Genealogy\Nyshporka -Home_ D:\Genealogy\Nyshporka\.program` | — | `/WORKSPACE=D:\Genealogy\Nyshporka` |
    | העברה של התקנה קיימת | `nysh relocate D:\Genealogy\Nyshporka` | אותו הדבר | אותו הדבר |
    | בלי שאלות | — | — | `/VERYSILENT` |
    | בלי חבילת מאגרי העזר | `-NoCatalog` | `NYSH_NO_CATALOG=1` | — |
    | יומן | — | — | `/LOG=setup.log` |
    | היכן יישמר המחקר | `NYSHPORKA_WORKSPACE` | `NYSHPORKA_WORKSPACE` | `NYSHPORKA_WORKSPACE` |

    ⚠ `irm … | iex` לא עובד עם הסקריפט ל-Windows (בקובץ יש UTF-8 BOM) —
    קודם `-OutFile`, אחר כך `-File`.

    **מחשב של מפתחים.** תוכנת ההתקנה לא מחליפה שום דבר: `uv` ו-Python 3.12
    משלה נכנסים לתיקיית התוכנה, ו-`pyenv`, `conda` וגרסאות CUDA נשארים כפי
    שהיו. מחוץ לתיקיות שלה היא רק מוסיפה שורה ל-PATH.
    `sh -s -- --dry-run` מציג את השינויים ולא עושה דבר,
    `NYSH_NO_MODIFY_PATH=1` לא נוגע ב-PATH. רשימת השינויים נשמרת
    ב-`install-trace.txt`.

    **היכן נמצא המחקר.** תיקיית העבודה (בפקודות — workspace, מרחב העבודה):

    ```bash
    nysh init D:/Research                      # בחירת המקום בעת היצירה
    export NYSHPORKA_WORKSPACE=D:/Research     # קיבוע לכל הפקודות
    nysh --workspace D:/Research doctor        # לפעם אחת
    ```

    בלי המשתנה הפקודות מחפשות את `nyshporka.toml` מהתיקייה הנוכחית ומעלה.
    לאן התוכנה מסתכלת עכשיו — `nysh doctor`, השורה ״מרחב העבודה״.

    **Mac עם מעבד Intel.** ההתקנה כמו בכל מחשב; `nysh htr install` לוקחת את
    Python ואת torch מ-conda-forge, כי ב-PyPI אין בשבילו חבילות wheel של
    torch חדשות מ-2.2.2.

    **Mac עם Apple Silicon (M1–M5).** קורא מעצמו בעזרת המעבד הגרפי המובנה
    בשבב — לא צריך להפעיל כלום: `nysh doctor` תציג בשורה ״האצה (GPU)״ את
    ״כרטיס Apple (MPS)״. עמוד עם שני קולות נקרא ב-5 עד 8 שניות בערך במקום
    כדקה במעבד הרגיל, והטקסט זהה עד התו האחרון. `nysh read <folder>
    --workers 2` מוסיפה האצה של פי 1.7 בערך (יותר משניים כמעט לא מוסיף דבר).
    לכפות שימוש במעבד: `NYSH_HTR_DEVICE=cpu`.

    **אין צורך בכרטיס מסך.** בלעדיו עמוד נקרא ב-20 שניות בערך עד כמה דקות
    (תלוי במעבד ובמספר השורות בעמוד), ועם כרטיס —
    ב-10 עד 15 שניות בערך. האצה בעזרת כרטיס היא שלב נפרד,
    ו-`nysh doctor` תציע אותו.


## AMD GPU (ROCm): מצב ניסיוני ב-Linux

PyTorch ל-ROCm משתמש ב-API של `torch.cuda`, אבל הליבות החישוביות שלו שונות
מאלה של NVIDIA. ב-Radeon RX 7900 XT נמצאו הבדלים בחלוקה לשורות ובטקסט של
דיאק, ולכן במצב אוטומטי הקריאה נשארת ב-CPU. אל תתייחסו לתוצאות הניסיוניות
כבדוקות בלי השוואה ל-CPU.

1. ודאו שהכרטיס, ההפצה ומנהל ההתקן שלכם נתמכים ב-ROCm, לפי
   [טבלת התאימות של AMD](https://rocm.docs.amd.com/en/latest/compatibility/compatibility-matrix.html).
   דרושה גרסה של PyTorch/torchvision שהמניפסט של המנועים מתיר;
   את התג של האינדקס בחרו ב[אתר PyTorch](https://pytorch.org/get-started/locally/).
2. במרחב עבודה נפרד לניסויים הריצו `nysh htr install --cuda rocmX.Y`,
   ובמקום `rocmX.Y` כתבו את התג התואם האמיתי (תוכנת ההתקנה לא מנחשת גרסה).
   אם דרושות חבילות wheel של AMD, או שאין אינדקס מתאים, התקינו ידנית
   torch/torchvision תואמים בסביבת המנועים, לא ב-Python של התוכנה.
3. באותו טרמינל הגדירו `export NYSH_HTR_DEVICE=rocm` והריצו
   `nysh doctor`. האבחון צריך לציין ROCm ולאשר את בדיקת הליבה.
   התחילו עם worker אחד ועם כמה עמודים במרחב העבודה לניסויים.
4. השוו את הפוליגונים של השורות ואת הטקסט של כל קול לקריאה נפרדת ב-CPU
   (`NYSH_HTR_DEVICE=cpu`). המטמון של החלוקה לשורות ב-ROCm נפרד מזה של CUDA/CPU;
   האצת CLAHE ו-fp16 אוטומטי כבויים ב-AMD עד לסיום ההשוואה.

ב-ROCm ה-runner מקצה כברירת מחדל לאצווה של PP-OCRv6 עד 4096 MiB לכל worker,
אבל לא יותר ממחצית הזיכרון של הכרטיס. זו הערכה לצורך קיבוץ השורות. בכרטיס עם
4 GiB התקציב הוא 2048 MiB. אפשר לשנות אותו בפרמטר של ה-runner
`--pp-vram-mb`. הרכב האצווה עשוי להשפיע על הטקסט של דיאק.

Windows, תמונות Docker של ROCm, שכירת מחשב בענן ואימון מודלים לא נבדקו במצב
הזה. אל תחליפו סביבת CUDA פעילה במחשב הראשי שלכם לשם הניסוי.
