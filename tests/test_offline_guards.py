"""Заборона мережі (`NYSHPORKA_NO_NETWORK`) на шляхах, що йдуть повз `sources.http`.

Прапорець ставить `conftest` для кожного тесту. Шляхи пулу (заливка, Засіки,
Звід, Ключі) уже впираються в нього через `share.catalog._fetcher`; тут —
решта: Commons, провайдер нормалізації назв, SSH до машини, сховище хмари.
Кожен мусить відмовити вголос, а не піти в мережу.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from nyshporka.cloud import transfer as T
from nyshporka.cloud.base import CloudError
from nyshporka.commons_zalyv import api as A
from nyshporka.opysy import norm_api as NA


def test_commons_real_client_refused() -> None:
    with pytest.raises(A.ZalyvError, match="NYSHPORKA_NO_NETWORK"):
        A.Commons()


@pytest.mark.parametrize("name", ["anthropic", "openai"])
def test_norm_provider_refused(name: str) -> None:
    with pytest.raises(NA.ApiError, match="NYSHPORKA_NO_NETWORK"):
        NA.provider(name, "ключ-не-потрібен")


def test_ssh_connect_refused() -> None:
    from nyshporka.cloud.ssh import SshBackend

    with pytest.raises(CloudError, match="NYSHPORKA_NO_NETWORK"):
        SshBackend().connect(object())  # type: ignore[arg-type]


def test_storage_calls_refused(tmp_path: Path) -> None:
    st = object()  # до сховища справа не доходить
    with pytest.raises(T.TransferError, match="NYSHPORKA_NO_NETWORK"):
        T.upload(st, tmp_path / "x.tar", "k")  # type: ignore[arg-type]
    with pytest.raises(T.TransferError, match="NYSHPORKA_NO_NETWORK"):
        T.download(st, "k", tmp_path / "y.tar")  # type: ignore[arg-type]
    with pytest.raises(T.TransferError, match="NYSHPORKA_NO_NETWORK"):
        T.list_keys(st, "p/")  # type: ignore[arg-type]


def test_pool_path_already_refused() -> None:
    """Заливка, Засіки, Звід і Ключі йдуть через `_request` → `_fetcher`."""
    from nyshporka.share import upload as U

    with pytest.raises(U.UploadError, match="NYSHPORKA_NO_NETWORK"):
        U._request("GET", "https://api.nyshporka.online/v1/health")
