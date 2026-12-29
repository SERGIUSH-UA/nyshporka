"""⚙️ Доступ до реєстру операцій.

Окремий модуль від `core.ops` навмисно: там механізм, тут — гарантія, що
вбудовані операції зареєстровані. Інакше споживач, який імпортував лише
механізм, отримував би порожній реєстр і вважав, що операцій немає.
"""
from __future__ import annotations

from collections.abc import Iterable
from typing import Any

# Імпорт наповнює реєстр (декоратори виконуються при завантаженні модуля).
from nyshporka import ops_builtin as _builtin  # noqa: F401  (потрібен саме побічний ефект)
from nyshporka import ops_canon as _canon  # noqa: F401  (те саме: реєстрація)
from nyshporka import ops_case as _case  # noqa: F401  (те саме: реєстрація)
from nyshporka import ops_catalog as _catalog  # noqa: F401  (те саме: реєстрація)
from nyshporka import ops_disk as _disk  # noqa: F401  (те саме: реєстрація)
from nyshporka import ops_feedback as _feedback  # noqa: F401  (те саме: реєстрація)
from nyshporka import ops_form as _form  # noqa: F401  (те саме: реєстрація)
from nyshporka import ops_history as _history  # noqa: F401  (те саме: реєстрація)
from nyshporka import ops_library as _library  # noqa: F401  (те саме: реєстрація)
from nyshporka import ops_migrate as _migrate  # noqa: F401  (те саме: реєстрація)
from nyshporka import ops_notebook as _notebook  # noqa: F401  (те саме: реєстрація)
from nyshporka import ops_notices as _notices  # noqa: F401  (реєстрація)
from nyshporka import ops_pick as _pick  # noqa: F401  (те саме: реєстрація)
from nyshporka import ops_print as _print  # noqa: F401  (те саме: реєстрація)
from nyshporka import ops_project as _project  # noqa: F401  (те саме: реєстрація)
from nyshporka import ops_queue as _queue  # noqa: F401  (те саме: реєстрація)
from nyshporka import ops_reading as _reading  # noqa: F401  (те саме: реєстрація)
from nyshporka import ops_records as _records  # noqa: F401  (те саме: реєстрація)
from nyshporka import ops_share as _share  # noqa: F401  (те саме: реєстрація)
from nyshporka import ops_site as _site  # noqa: F401  (те саме: реєстрація)
from nyshporka import ops_text as _text  # noqa: F401  (те саме: реєстрація)
from nyshporka import ops_thanks as _thanks  # noqa: F401  (те саме: реєстрація)
from nyshporka import ops_train as _train  # noqa: F401  (те саме: реєстрація)
from nyshporka import ops_train_run as _train_run  # noqa: F401  (те саме: реєстрація)
from nyshporka import ops_zvid as _zvid  # noqa: F401  (те саме: реєстрація)
from nyshporka.cloud import ops as _cloud  # noqa: F401  (те саме: реєстрація)
from nyshporka.core.envelope import Envelope
from nyshporka.core.ops import REGISTRY, Op, Registry
from nyshporka.features import opysy as _opysy_on

# 📑 Описи фондів — лише з флагом `NYSH_OPYSY`: без нього операцій `opysy.*`
# немає ні в `nysh ops`, ні в MCP, ні в браузері (функція їде в реліз вимкненою).
if _opysy_on():
    from nyshporka import ops_opysy as _opysy  # noqa: F401  (реєстрація)

__all__ = ["REGISTRY", "Op", "Registry", "all_ops", "call", "for_agent",
           "for_sections", "get", "sections_in_use"]


def call(name: str, payload: dict[str, Any] | None = None) -> Envelope:
    return REGISTRY.call(name, payload)


def get(name: str) -> Op | None:
    return REGISTRY.get(name)


def all_ops() -> list[Op]:
    return REGISTRY.all()


def for_agent() -> list[Op]:
    return REGISTRY.for_agent()


def for_sections(active: Iterable[str]) -> list[Op]:
    return REGISTRY.for_sections(active)


def sections_in_use() -> frozenset[str]:
    return REGISTRY.sections_in_use()
