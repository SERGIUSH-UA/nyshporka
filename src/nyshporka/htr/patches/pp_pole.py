"""Поле трену для PP-OCRv6: читання бачить стільки ж порожнього праворуч, скільки трен, — без ціни широкого входу.

Навіщо. Трен kraken доповнює КОЖЕН рядок порожнім до сталої ширини (`kraken/train/ppocr.py`,
`collate_static_width`; `max_width` = 2560 px у масштабі моделі), а читання — лише до найширшого рядка
пачки. Раннер складає пачки за шириною, тож порожнього майже немає. Блоки SE основи усереднюють ознаки
по всій ширині разом із порожнім, і короткий рядок дає мережі не ті середні, на яких вона вчилась:
вузькі графи й числа читаються найгірше. Більше ніде доповнення не діє — шия маскує його за `seq_lens`.

Що робиться. До рядка додається короткий порожній хвіст `TAIL`. Ознаки порожнього беруться з його
середини, а середнє в SE рахується так, ніби порожнього стільки, скільки бракує до ширини трену.

Чому хвіст 128 px, а не менше. До останнього SE рядок проходить 13 згорток 3×3 із кроком 4 px і стовбур
(до 6 px), тобто сусід впливає не далі ніж на 58 px. Середина хвоста мусить бути далі за це і від рядка, і
від правого краю: 2 × 58 = 116 → 128. Коротший не «трохи гірший», а хибний: на 60 рядках Дяка з хвостом
64 px похибка 38 % проти 17 %.

Замір 23.12.2026 (GTX 1650, fp32): Дяк v18, Регент v7, Скриба PPv7, по 60 рядків — текст дослівно той
самий, що зі справжнім полем 2560 px (180 зі 180); час рядка +12…15 % проти читання без поля, а
справжнє поле — +126…267 %.
"""
from __future__ import annotations

import torch
import torch.nn.functional as F
from torch import nn

#: Порожній хвіст, px у масштабі моделі. Менше не можна — див. докстрінг.
TAIL = 128


def padded_width(w: float, width: int) -> float:
    """Ширина, яку справді рахує мережа для рядка `w` з шириною трену `width` (0 — поля немає)."""
    if not width or w >= width:
        return w
    return min(float(width), w + TAIL)


def enable_train_width(rec: nn.Module, step: int = 32) -> nn.Module:
    """Навчити мережу (`task.net.nn`) поля трену; саму ширину задає `rec._nysh_pole["width"]`.

    Ширина — стан, а не аргумент: у черзі одна завантажена модель читає і нові справи, і дочитує почату
    без поля. 0 — читати, як було. `step` — крок ширини входу: з кошиками форм — їхній, щоб кошик не
    додавав порожнього поверх порахованого.
    """
    if getattr(rec, "_nysh_pole", None) is not None:
        return rec
    from kraken.lib.ppocr.backbone import SELayer

    st = {"width": 0, "k": 1.0, "w": 0}

    def se(self, x):  # type: ignore[no-untyped-def]
        m = x.mean(dim=(2, 3), keepdim=True)
        if st["k"] < 1.0:
            c = x.shape[3] * (TAIL // 2) // st["w"]             # середина хвоста, у колонках ознак від правого краю
            blank = x[:, :, :, -c - 1:-c].mean(dim=2, keepdim=True)
            m = m * st["k"] + blank * (1.0 - st["k"])
        return x * self.hardsigmoid(self.conv2(self.relu(self.conv1(m))))

    n_se = 0
    for mod in rec.modules():
        if isinstance(mod, SELayer):
            mod.forward = se.__get__(mod)
            n_se += 1
    if not n_se:
        raise RuntimeError("в основі моделі немає блоків SE: поле трену для неї не описане")
    inner = rec.forward

    def forward(x, seq_lens=None, *a, **k):  # type: ignore[no-untyped-def]
        n, _c, _h, w = x.shape
        width = int(st["width"])
        if not width or w >= width:
            return inner(x, seq_lens, *a, **k)
        if seq_lens is None:
            seq_lens = torch.full((n,), w, dtype=torch.long, device=x.device)
        w2 = -(-(w + TAIL) // step) * step
        if w2 >= width:                                         # бракує менше за хвіст — справжнє поле
            return inner(F.pad(x, (0, width - w)), seq_lens, *a, **k)
        st["k"], st["w"] = w2 / width, w2
        try:
            return inner(F.pad(x, (0, w2 - w)), seq_lens, *a, **k)
        finally:
            st["k"] = 1.0

    rec.forward = forward
    rec._nysh_pole = st
    return rec
