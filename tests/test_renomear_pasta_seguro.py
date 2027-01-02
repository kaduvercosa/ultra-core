"""Renomeio seguro único: aninhado (ancestral/descendente) e raiz.

Classe do qobuz #176 centralizada: destino ancestral/descendente da
origem troca via temporária irmã só com a cadeia limpa, conteúdo
alheio recusa sem tocar, raiz da biblioteca nunca renomeia e falha
no meio restaura a origem (ou devolve a temporária nomeada).
"""

import os

from ultra_core.biblioteca import nomes, renomear_pasta_seguro


def _pasta(base, *partes, arquivo="01.flac"):
    caminho = base.joinpath(*partes)
    caminho.mkdir(parents=True)
    (caminho / arquivo).write_bytes(b"fLaC")
    return caminho


def test_ancestral_album_misto(tmp_path):
    origem = _pasta(tmp_path, "Disco", "FLAC")
    destino = tmp_path / "Disco"
    assert renomear_pasta_seguro(str(origem), str(destino)) == str(destino)
    assert (destino / "01.flac").is_file()
    assert not (destino / "FLAC").exists()


def test_ancestral_com_conteudo_alheio_recusa(tmp_path):
    origem = _pasta(tmp_path, "Disco", "FLAC")
    _pasta(tmp_path, "Disco", "OutraEdicao", arquivo="alheia.flac")
    avisos = []
    destino = tmp_path / "Disco"
    resultado = renomear_pasta_seguro(str(origem), str(destino), avisar=avisos.append)
    assert resultado == str(origem)
    assert (origem / "01.flac").is_file()
    assert (destino / "OutraEdicao" / "alheia.flac").is_file()
    assert avisos and "não foi sobrescrita" in avisos[0]


def test_descendente_bit_depth(tmp_path):
    origem = _pasta(tmp_path, "Disco")
    destino = origem / "24"
    assert renomear_pasta_seguro(str(origem), str(destino)) == str(destino)
    assert (destino / "01.flac").is_file()


def test_descendente_ocupado_recusa_sem_varrer_alheio(tmp_path):
    origem = _pasta(tmp_path, "Disco")
    _pasta(tmp_path, "Disco", "[FLAC 16]", arquivo="alheia.flac")
    destino = origem / "[FLAC 16]"
    assert renomear_pasta_seguro(str(origem), str(destino)) == str(origem)
    assert (origem / "01.flac").is_file()
    assert (destino / "alheia.flac").is_file()


def test_raiz_nunca_renomeia(tmp_path):
    raiz = _pasta(tmp_path, "Biblioteca")
    _pasta(tmp_path, "Biblioteca", "OutroAlbum", arquivo="outro.flac")
    avisos = []
    destino = tmp_path / "Biblioteca [FLAC]"
    resultado = renomear_pasta_seguro(str(raiz), str(destino), raiz=str(raiz), avisar=avisos.append)
    assert resultado == str(raiz)
    assert (raiz / "OutroAlbum" / "outro.flac").is_file()
    assert not destino.exists()
    assert avisos and "raiz da biblioteca" in avisos[0]
    # Destino igual à raiz também recusa.
    origem = _pasta(tmp_path, "Biblioteca", "Disco")
    assert renomear_pasta_seguro(str(origem), str(raiz), raiz=str(raiz)) == str(origem)


def test_irmao_ocupado_recusa_e_vazio_renomeia(tmp_path):
    origem = _pasta(tmp_path, "Disco [FLAC]")
    destino = _pasta(tmp_path, "Disco [FLAC 24]", arquivo="alheia.flac")
    assert renomear_pasta_seguro(str(origem), str(destino)) == str(origem)
    assert (destino / "alheia.flac").is_file()
    vazio = tmp_path / "Disco [FLAC 96]"
    vazio.mkdir()
    assert renomear_pasta_seguro(str(origem), str(vazio)) == str(vazio)
    assert (vazio / "01.flac").is_file()


def test_ancestral_falha_restaura_origem(tmp_path, monkeypatch):
    origem = _pasta(tmp_path, "Disco", "FLAC")
    destino = tmp_path / "Disco"
    rename_real = os.rename
    chamadas = {"n": 0}

    def rename_falho(src, dst):
        chamadas["n"] += 1
        if chamadas["n"] == 2:  # temporária -> destino
            raise OSError("falha simulada")
        return rename_real(src, dst)

    monkeypatch.setattr(nomes.os, "rename", rename_falho)
    assert renomear_pasta_seguro(str(origem), str(destino)) == str(origem)
    assert (origem / "01.flac").is_file()


def test_descendente_falha_restaura_origem(tmp_path, monkeypatch):
    origem = _pasta(tmp_path, "Disco")
    destino = origem / "24"
    rename_real = os.rename
    chamadas = {"n": 0}

    def rename_falho(src, dst):
        chamadas["n"] += 1
        if chamadas["n"] == 2:
            raise OSError("falha simulada")
        return rename_real(src, dst)

    monkeypatch.setattr(nomes.os, "rename", rename_falho)
    assert renomear_pasta_seguro(str(origem), str(destino)) == str(origem)
    assert (origem / "01.flac").is_file()
    assert not destino.exists()


def test_ancestral_nome_longo(tmp_path):
    nome = "D" * 200
    origem = _pasta(tmp_path, nome, "FLAC")
    destino = tmp_path / nome
    assert renomear_pasta_seguro(str(origem), str(destino)) == str(destino)
    assert (destino / "01.flac").is_file()


def test_raiz_por_caminho_symlink_nunca_renomeia(tmp_path):
    # Raiz configurada via pai symlink, origem pelo caminho real:
    # mesma pasta, guarda por identidade (Devin #138).
    real = tmp_path / "ssd"
    raiz = _pasta(real, "Musica")
    _pasta(real, "Musica", "OutroAlbum", arquivo="outro.flac")
    disco = tmp_path / "disco"
    disco.symlink_to(real, target_is_directory=True)
    destino = real / "Musica [FLAC]"
    resultado = renomear_pasta_seguro(str(raiz), str(destino), raiz=str(disco / "Musica"))
    assert resultado == str(raiz)
    assert (raiz / "OutroAlbum" / "outro.flac").is_file()
    assert not destino.exists()


def test_descendente_com_subpasta_alheia_recusa(tmp_path):
    origem = _pasta(tmp_path, "Disco")
    _pasta(tmp_path, "Disco", "OutraEdicao", arquivo="alheia.flac")
    destino = origem / "24"
    assert renomear_pasta_seguro(str(origem), str(destino)) == str(origem)
    assert (origem / "01.flac").is_file()
    assert (origem / "OutraEdicao" / "alheia.flac").is_file()
    assert not destino.exists()


def test_descendente_com_subpasta_de_disco_renomeia(tmp_path):
    # Mesmo conjunto do scan da biblioteca: CD 01, CD-02 e DVD 01.
    for nome in ("CD 01", "CD-02", "DVD 01"):
        origem = _pasta(tmp_path, nome.replace(" ", "_"), "Disco", nome)
        destino = origem.parent / "24"
        assert renomear_pasta_seguro(str(origem.parent), str(destino)) == str(destino)
        assert (destino / nome / "01.flac").is_file()


def test_descendente_rotulo_disco_com_texto_recusa(tmp_path):
    # "DVD 1 - Ao vivo" é coleção independente, não disco do álbum:
    # o scan agrupa por prefixo, o renomeio exige rótulo estrito.
    origem = _pasta(tmp_path, "Disco")
    _pasta(tmp_path, "Disco", "DVD 1 - Ao vivo", arquivo="video.mp4")
    destino = origem / "24"
    assert renomear_pasta_seguro(str(origem), str(destino)) == str(origem)
    assert (origem / "DVD 1 - Ao vivo" / "video.mp4").is_file()
    assert not destino.exists()


def test_aninhado_com_symlink_no_ultimo_componente_recusa(tmp_path):
    # Origem symlink p/ dentro do destino: trocar no alvo real
    # quebraria o link; recusa sem tocar em nada.
    destino = tmp_path / "Album" / "16"
    alvo = _pasta(destino, "Faixas")
    origem = tmp_path / "Album" / "24"
    origem.symlink_to(alvo, target_is_directory=True)
    assert renomear_pasta_seguro(str(origem), str(destino)) == str(origem)
    assert origem.is_symlink()
    assert (alvo / "01.flac").is_file()


def test_descendente_makedirs_falho_restaura_origem(tmp_path, monkeypatch):
    origem = _pasta(tmp_path, "Disco")
    destino = origem / "24" / "FLAC"
    makedirs_real = os.makedirs

    def makedirs_falho(caminho, exist_ok=False):
        # Cria só o primeiro nível recriado e falha no resto: a
        # recuperação não pode travar no nível inexistente.
        if os.path.basename(str(caminho)) == "24":
            makedirs_real(os.path.dirname(str(caminho)), exist_ok=True)
            raise OSError("falha simulada")
        return makedirs_real(caminho, exist_ok=exist_ok)

    monkeypatch.setattr(nomes.os, "makedirs", makedirs_falho)
    assert renomear_pasta_seguro(str(origem), str(destino)) == str(origem)
    assert (origem / "01.flac").is_file()


def test_destino_irmao_de_ancestral_nao_deixa_cadeia_vazia(tmp_path):
    origem = _pasta(tmp_path, "Disco", "24")
    destino = tmp_path / "[INCOMPLETE] Disco"
    assert renomear_pasta_seguro(str(origem), str(destino)) == str(destino)
    assert (destino / "01.flac").is_file()
    assert not (tmp_path / "Disco").exists()
