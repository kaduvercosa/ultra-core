from concurrent.futures import ThreadPoolExecutor

import pytest

from ultra_core.auxiliares.destinos import (
    DownloadDirectoryUnavailableError,
    ensure_writable_directory,
    prepare_download_directory,
)

pytestmark = pytest.mark.unit


def test_destino_inexistente_mas_criavel_e_usado(tmp_path):
    preferred = tmp_path / "Musicas" / "Preferida"
    fallback = tmp_path / "Fallback"

    result = prepare_download_directory(preferred, fallback)

    assert result.path == str(preferred)
    assert result.fallback_used is False
    assert result.reason is None
    assert preferred.is_dir()
    assert not fallback.exists()
    assert not list(preferred.glob(".ultra-core-write-probe-*"))


def test_destino_invalido_usa_fallback_e_preserva_motivo(tmp_path):
    blocker = tmp_path / "arquivo"
    blocker.write_text("não é diretório", encoding="utf-8")
    preferred = blocker / "Musicas"
    fallback = tmp_path / "Documents" / "Musicas"

    result = prepare_download_directory(preferred, fallback)

    assert result.path == str(fallback)
    assert result.fallback_used is True
    assert result.reason
    assert str(preferred) in result.reason
    assert fallback.is_dir()
    assert not preferred.exists()


def test_falha_de_resolucao_do_preferido_usa_fallback(tmp_path):
    fallback = tmp_path / "Downloads"
    error = ValueError("atalho icloud indisponível")

    result = prepare_download_directory(None, fallback, preferred_error=error)

    assert result.path == str(fallback)
    assert result.fallback_used is True
    assert result.reason == str(error)


def test_preferido_vazio_usa_fallback(tmp_path):
    fallback = tmp_path / "Downloads"

    result = prepare_download_directory("", fallback)

    assert result.path == str(fallback)
    assert result.fallback_used is True
    assert "vazio" in result.reason


def test_falha_de_preferido_e_fallback_expoe_as_duas_causas(tmp_path):
    preferred_blocker = tmp_path / "preferido"
    fallback_blocker = tmp_path / "fallback"
    preferred_blocker.write_text("arquivo", encoding="utf-8")
    fallback_blocker.write_text("arquivo", encoding="utf-8")

    with pytest.raises(DownloadDirectoryUnavailableError) as caught:
        prepare_download_directory(
            preferred_blocker / "musica",
            fallback_blocker / "musica",
        )

    error = caught.value
    assert str(preferred_blocker) in str(error)
    assert str(fallback_blocker) in str(error)
    assert isinstance(error.preferred_error, NotADirectoryError)
    assert isinstance(error.fallback_error, NotADirectoryError)


def test_preferido_e_fallback_iguais_sao_testados_uma_vez(tmp_path):
    blocker = tmp_path / "arquivo"
    blocker.write_text("arquivo", encoding="utf-8")
    unavailable = blocker / "musica"

    with pytest.raises(DownloadDirectoryUnavailableError) as caught:
        prepare_download_directory(unavailable, unavailable)

    assert caught.value.preferred == caught.value.fallback
    assert caught.value.preferred_error is caught.value.fallback_error


def test_ensure_writable_directory_aceita_pathlike(tmp_path):
    target = tmp_path / "externo"

    result = ensure_writable_directory(target)

    assert result == str(target)
    assert target.is_dir()
    assert not list(target.glob(".ultra-core-write-probe-*"))


def test_preflight_concorrente_na_mesma_pasta_nao_colide(tmp_path):
    target = tmp_path / "simultaneos"

    with ThreadPoolExecutor(max_workers=12) as pool:
        results = list(pool.map(ensure_writable_directory, [target] * 48))

    assert results == [str(target)] * 48
    assert target.is_dir()
    assert not list(target.glob(".ultra-core-write-probe-*"))
