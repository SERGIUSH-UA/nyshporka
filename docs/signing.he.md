# רישיונות, חתימה ופרטיות

## מדיניות חתימת הקוד

נחתם **קובץ אחד בלבד** — תוכנת ההתקנה ל-Windows,
`nyshporka-<version>-setup.exe`, מ[עמוד הגרסאות][rel]. חבילת ה-wheel
וה-`sdist` ב-PyPI לא נחתמות ב-Authenticode: שם את השלמות מבטיחים האינדקס עצמו
ו-[Trusted Publishing][tp] דרך OIDC, בלי טוקנים ארוכי טווח.

**מה נחתם ובידי מי.** הקובץ נבנה אך ורק ב-GitHub Actions
(`.github/workflows/release.yml`, job `windows-setup`), מתוך תג `v*`, אחרי שערי
האיכות והבדיקה שאין בו נתונים פרטיים. אין בשרשרת שום בנייה ידנית במחשב של
מישהו. את הפרויקט מנהל אדם אחד, ולכן התפקידים Author, Reviewer ו-Approver
מתלכדים; כל חתימה מאושרת בנפרד, ידנית.

**איך אפשר לבדוק:**

```powershell
(Get-AuthenticodeSignature .\nyshporka-setup.exe).Status   # Valid
```

ליד תוכנת ההתקנה, בעמוד הגרסה, נמצא קובץ `.sha256` — בעזרתו אפשר לאמת את מה
שהורדתם, בלי תלות בחתימה.

> Free code signing provided by [SignPath.io](https://about.signpath.io),
> certificate by [SignPath Foundation](https://signpath.org)

⚠ **נכון לעכשיו הבקשה הוגשה, והגרסאות עדיין לא חתומות.** עד אז Windows
מציגה ״Windows protected your PC״ — זה צפוי בתוכנה שעדיין מעטים הורידו.
החתימה תסיר את הכיתוב ״Unknown publisher״, אבל האזהרה עצמה תיעלם רק כשייצבר
מוניטין: Microsoft ביטלה את האמון המיידי בתעודות, כולל תעודות EV.

[rel]: https://github.com/SERGIUSH-UA/nyshporka/releases
[tp]: https://docs.pypi.org/trusted-publishers/

## פרטיות

נישפורקה היא תוכנה מקומית: אין טלמטריה, חשבון דרוש רק לסופריאהה, והמחקר לא
נשלח לשום מקום, מלבד מה שמוסרים מרצון: טקסטים שנקראו — לסופריאהה, סריקות —
למחשב שכור או ל-Commons. התוכנה מתחברת לרשת כשמבקשים ממנה; שתי הבדיקות
בקונסולה (גרסאות חדשות והתראות מסופריאהה) כבויות כברירת מחדל. הרשימה המלאה,
לאן ולשם מה —
[`PRIVACY.md`](https://github.com/SERGIUSH-UA/nyshporka/blob/main/PRIVACY.md).

## רישיון

[AGPL-3.0-or-later](https://github.com/SERGIUSH-UA/nyshporka/blob/main/LICENSE).

הקופילפט כאן הוא לא עניין של טעם אלא דרישה של עץ התלויות: `Unidecode` —
תלות ליבה (נרמול שמות, `utils/text.py`) — מופץ תחת **GPL-2.0-or-later**.
AGPL-3.0 תואם לו ומחמיר ממנו, והתוכנה פועלת דרך הדפדפן, כלומר זה בדיוק
המקרה ש-AGPL מכסה.

⚠ החבילה `strhub` כוללת את תת-המודול `models/abinet` ברישיון לא מסחרי של
USTC. נישפורקה משתמשת מתוכה **רק ב-PARSeq** (Apache-2.0).

**משקלי המודלים — בנפרד, תחת [CC BY-SA 4.0 ו-CC BY-NC-SA 4.0](https://github.com/SERGIUSH-UA/nyshporka/blob/main/LICENSE-MODELS.md).** הם לא
בתוך החבילה אלא מגיעים בגרסאות נפרדות, ול-AGPL אין עבור משקלים בינאריים
״קוד מקור תואם״ מוגדר — כלומר הוא לא היה מגן על דבר.
משקלים שיצאו לפני 0.37.0 נשארים תחת CC BY-SA 4.0: שימוש חופשי, גם מסחרי, עם
ייחוס, ומשקלים שעברו אימון נוסף נשארים פתוחים. משקלים שיצאו
החל מ-0.37.0 — תחת CC BY-NC-SA 4.0 עם היתר נוסף: אדם פרטי רשאי להשתמש בהם
במחקר גנאלוגי בתשלום שהוא מבצע בעצמו, גם בהזמנת לקוחות. לשלב אותם במוצר,
בשירות או ב-API של אחרים מותר רק בהיתר בכתב (info@nyshporka.online).
