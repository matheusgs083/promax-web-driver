from __future__ import annotations

import json

import cli
import pytest
from core.execution.execution_result import ExecutionStatus
from entrypoints.processes import nota_fiscal_diversas as entrada


SOLICITACAO = {
    "unidade": "2210003",
    "operacao": "9",
    "finalidade_emissao": "1",
    "cliente": "3007",
    "perfil_vendas": "05",
    "item": "104195",
    "quantidade": "20,00",
    "impressora": "302",
    "confirmacao": "EMITIR",
}


def _arquivo(tmp_path, **alteracoes):
    caminho = tmp_path / "nota.json"
    caminho.write_text(json.dumps({**SOLICITACAO, **alteracoes}), encoding="utf-8")
    return str(caminho)


def _sucesso(args, resultado):
    resultado.update(
        {
            "status": "emissao_confirmada",
            "rastro": "C:/logs/nf",
            "opcao_50_enviada": True,
            "emissao": {
                "status": "SUCESSO",
                "mensagem": "Nota Fiscal gerada eletronicamente.",
                "dados": {"nota_fiscal": "244601/003", "numero": "244601", "serie": "003", "mapa": "097760"},
            },
            "campos_finais": {"totalNF": "00000000440,00"},
        }
    )
    return resultado


def test_cli_registra_comando_controlado_de_nota():
    args = cli.build_parser().parse_args(
        ["nota-fiscal-diversas", "--arquivo", "x.json", "--unidade", "2210003", "--job-id", "job-1"]
    )

    assert (args.arquivo, args.unidade, args.job_id) == ("x.json", "2210003", "job-1")


def test_carregar_solicitacao_normaliza_quantidade(tmp_path):
    solicitacao = entrada.carregar_solicitacao(_arquivo(tmp_path, quantidade="20"), unidade="2210003")

    assert solicitacao["quantidade"] == "20,00"
    assert solicitacao["perfil_vendas"] == "05"


@pytest.mark.parametrize(
    ("campo", "valor", "trecho"),
    [
        ("confirmacao", "emitir", "EMITIR"),
        ("finalidade_emissao", "2", "Normal"),
        ("quantidade", "0", "maior que zero"),
        ("quantidade", "1.000,00", "formato"),
        ("cliente", "30A7", "cliente"),
    ],
)
def test_carregar_solicitacao_bloqueia_dados_invalidos(tmp_path, campo, valor, trecho):
    with pytest.raises(ValueError, match=trecho):
        entrada.carregar_solicitacao(_arquivo(tmp_path, **{campo: valor}))


def test_carregar_solicitacao_recusa_unidade_divergente(tmp_path):
    with pytest.raises(ValueError, match="Unidade"):
        entrada.carregar_solicitacao(_arquivo(tmp_path), unidade="0640001")


def test_main_emite_e_devolve_contrato_compacto(tmp_path, monkeypatch):
    chamadas = []

    def falso_mapear(args, resultado):
        chamadas.append(args)
        return _sucesso(args, resultado)

    monkeypatch.setattr(entrada.fluxo, "mapear", falso_mapear)

    resultado = entrada.main(arquivo=_arquivo(tmp_path), unidade="2210003", job_id="job-1")

    assert resultado.status == ExecutionStatus.SUCCESS
    assert resultado.retry is False
    assert chamadas[0].emitir is True and chamadas[0].confirmacao == "EMITIR"
    assert resultado.metadata["nota_fiscal"] == "244601/003"
    assert resultado.metadata["serie"] == "003"
    assert resultado.metadata["mapa"] == "097760"
    assert resultado.metadata["valor_total"] == "440,00"
    assert resultado.metadata["revisao_humana"] is False
    assert "campos_finais" not in resultado.metadata


def test_opcao_50_sem_nf_serie_mapa_vira_falha_para_revisao(tmp_path, monkeypatch):
    def sem_confirmacao(args, resultado):
        resultado.update(
            {
                "status": "emissao_nao_confirmada",
                "rastro": "C:/logs/nf",
                "opcao_50_enviada": True,
                "emissao": {"status": "FALHA_NEGOCIO", "mensagem": "Emissão não confirmada pelo Promax.", "dados": {}},
            }
        )
        return resultado

    monkeypatch.setattr(entrada.fluxo, "mapear", sem_confirmacao)

    resultado = entrada.main(arquivo=_arquivo(tmp_path))

    assert resultado.status == ExecutionStatus.BUSINESS_FAILURE
    assert resultado.retry is False
    assert resultado.metadata["revisao_humana"] is True
    assert resultado.metadata["rastro"] == "C:/logs/nf"
    assert "Confira no Promax" in resultado.message


def test_queda_depois_da_opcao_50_exige_revisao_humana(tmp_path, monkeypatch):
    def cai_na_resposta(args, resultado):
        resultado.update({"status": "iniciado", "rastro": "C:/logs/nf", "opcao_50_enviada": True})
        raise TimeoutError("timed out")

    monkeypatch.setattr(entrada.fluxo, "mapear", cai_na_resposta)

    resultado = entrada.main(arquivo=_arquivo(tmp_path))

    assert resultado.status == ExecutionStatus.BUSINESS_FAILURE
    assert resultado.metadata["revisao_humana"] is True
    assert resultado.metadata["status"] == "FALHA_TECNICA"


def test_queda_antes_da_opcao_50_e_falha_tecnica_sem_revisao(tmp_path, monkeypatch):
    def cai_no_login(args, resultado):
        resultado.update({"status": "iniciado", "rastro": "C:/logs/nf", "opcao_50_enviada": False})
        raise ConnectionError("Promax fora do ar")

    monkeypatch.setattr(entrada.fluxo, "mapear", cai_no_login)

    resultado = entrada.main(arquivo=_arquivo(tmp_path))

    assert resultado.status == ExecutionStatus.TECHNICAL_FAILURE
    assert resultado.retry is False
    assert resultado.metadata["revisao_humana"] is False
    assert "Promax fora do ar" in resultado.message


def test_excecao_apos_confirmacao_mantem_nota_emitida(tmp_path, monkeypatch):
    def confirma_e_cai(args, resultado):
        _sucesso(args, resultado)
        raise OSError("disco cheio ao gravar resultado.json")

    monkeypatch.setattr(entrada.fluxo, "mapear", confirma_e_cai)

    resultado = entrada.main(arquivo=_arquivo(tmp_path))

    assert resultado.status == ExecutionStatus.SUCCESS
    assert resultado.metadata["nota_fiscal"] == "244601/003"


def test_main_recusa_arquivo_invalido_sem_abrir_promax(tmp_path, monkeypatch):
    monkeypatch.setattr(entrada.fluxo, "mapear", lambda *_a: pytest.fail("não pode abrir o Promax"))

    resultado = entrada.main(arquivo=_arquivo(tmp_path, confirmacao="nao"))

    assert resultado.status == ExecutionStatus.BUSINESS_FAILURE
    assert resultado.metadata["evento"] == "nota_fiscal_diversas_resultado"
    assert resultado.metadata["opcao_50_enviada"] is False
    assert resultado.metadata["revisao_humana"] is False


def test_perfil_de_um_digito_vira_dois(tmp_path):
    solicitacao = entrada.carregar_solicitacao(_arquivo(tmp_path, perfil_vendas="5"))

    assert solicitacao["perfil_vendas"] == "05"


def test_pedido_expirado_nao_abre_o_promax(tmp_path, monkeypatch):
    monkeypatch.setattr(entrada.fluxo, "mapear", lambda *_a: pytest.fail("não pode abrir o Promax"))

    resultado = entrada.main(arquivo=_arquivo(tmp_path, expira_em="2020-01-01T00:00:00+00:00"))

    assert resultado.status == ExecutionStatus.BUSINESS_FAILURE
    assert "expirou" in resultado.message
    assert resultado.metadata["revisao_humana"] is False


def test_pedido_dentro_da_validade_segue(tmp_path):
    solicitacao = entrada.carregar_solicitacao(_arquivo(tmp_path, expira_em="2999-01-01T00:00:00Z"))

    assert solicitacao["unidade"] == "2210003"


def test_bloqueio_antes_da_opcao_50_nao_pede_revisao(tmp_path, monkeypatch):
    def bloqueado(args, resultado):
        resultado.update(
            {
                "status": "bloqueado_antes_da_emissao",
                "rastro": "C:/logs/nf",
                "opcao_50_enviada": False,
                "emissao": {"status": "FALHA_NEGOCIO", "mensagem": "Emissão não enviada ao Promax: cliente: Cliente bloqueado", "dados": {}},
            }
        )
        return resultado

    monkeypatch.setattr(entrada.fluxo, "mapear", bloqueado)

    resultado = entrada.main(arquivo=_arquivo(tmp_path))

    assert resultado.status == ExecutionStatus.BUSINESS_FAILURE
    assert resultado.metadata["revisao_humana"] is False
    assert "Cliente bloqueado" in resultado.metadata["mensagem"]


def _arquivo_itens(tmp_path, itens, **alteracoes):
    dados = {k: v for k, v in SOLICITACAO.items() if k not in ("item", "quantidade")}
    caminho = tmp_path / "nota.json"
    caminho.write_text(json.dumps({**dados, "itens": itens, **alteracoes}), encoding="utf-8")
    return str(caminho)


def test_carregar_solicitacao_com_varios_itens(tmp_path):
    solicitacao = entrada.carregar_solicitacao(
        _arquivo_itens(tmp_path, [{"item": "104195", "quantidade": "20"}, {"item": "9092", "quantidade": "5,5"}])
    )

    assert solicitacao["itens"] == [{"item": "104195", "quantidade": "20,00"}, {"item": "9092", "quantidade": "5,50"}]
    args = entrada._argumentos(solicitacao)
    assert args.itens == [("104195", "20,00"), ("9092", "5,50")]


@pytest.mark.parametrize(
    "itens,extra,trecho",
    [
        ([], {}, "lista de 1 a"),
        ([{"item": "1", "quantidade": "1"}, {"item": "1", "quantidade": "2"}], {}, "repetido"),
        ([{"item": "1", "quantidade": "1", "preco": "2"}], {}, "só item e quantidade"),
        ([{"item": "1", "quantidade": "0"}], {}, "maior que zero"),
        ([{"item": "1", "quantidade": "1"}, {"item": "2", "quantidade": "1"}], {"item": "1", "quantidade": "1"}, "divergem"),
    ],
)
def test_lista_de_itens_invalida_nao_abre_o_promax(tmp_path, itens, extra, trecho):
    with pytest.raises(ValueError, match=trecho):
        entrada.carregar_solicitacao(_arquivo_itens(tmp_path, itens, **extra))


def test_main_com_varios_itens_passa_todos_para_o_fluxo(tmp_path, monkeypatch):
    recebidos = {}

    def _fluxo(args, resultado):
        recebidos["itens"] = args.itens
        return _sucesso(args, resultado)

    monkeypatch.setattr(entrada.fluxo, "mapear", _fluxo)
    retorno = entrada.main(
        arquivo=_arquivo_itens(tmp_path, [{"item": "104195", "quantidade": "20"}, {"item": "9092", "quantidade": "5"}])
    )

    assert retorno.status == ExecutionStatus.SUCCESS
    assert recebidos["itens"] == [("104195", "20,00"), ("9092", "5,00")]
    assert [linha["item"] for linha in retorno.metadata["itens"]] == ["104195", "9092"]

