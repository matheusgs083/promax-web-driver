from datetime import datetime

from promax_http.mapear_nota_fiscal_diversas import (
    campos_para_carregar_classificacao_ibs_cbs,
    campos_para_emitir,
    campos_para_totais,
    passos_mapeamento,
    resumo_para_worker,
    serializar_item_para_totais,
)


def test_passos_de_mapeamento_parametrizam_a_tela_sem_emitir_nota():
    passos = passos_mapeamento(
        operacao="9",
        cliente="3007",
        perfil_vendas="05",
        item="104195",
    )

    assert [(passo["opcao"], passo["nome"]) for passo in passos] == [
        ("2", "operacao"),
        ("23", "finalidade"),
        ("6", "cliente"),
        ("9", "perfil_vendas_primeira_tentativa"),
        ("9", "perfil_vendas_confirmacao"),
        ("10", "item"),
    ]
    assert passos[-1]["campos"] == {"codigoLista": "104195"}
    assert "50" not in {passo["opcao"] for passo in passos}


def test_serializa_item_no_formato_fixo_da_tela_de_totais():
    item = {
        "codigoLista": "104195",
        "unidadeLista": "pc 1",
        "nomeLista": "PALLET PBR1",
        "quantidadeLista": "20,00",
        "precoUnitLista": "00000022,00000",
        "aliqIpiLista": "000,00",
        "unitAdicFinanLista": "000000000,00",
        "origemLista": "0",
        "ipiTotalIcmsLista": "000000000,00",
        "unitDesctoLista": "000000000,000000",
        "tribIcmsLista": "41",
        "ipiUnitLista": "0000000,000000",
        "tabIcmsLista": "002",
        "classFiscalLista": "00044152000",
        "codigoIcmsLista": "1",
        "tabelaIcmsLista": "002",
        "tipoIcmsLista": "0",
        "codigoUnidadeLista": "004",
        "redIcmsLista": "000,0000",
        "prDiferimentoIcmsLista": "000,0000",
        "aliqIcmsLista": "012,00",
        "aliqIcmsStLista": "012,00",
        "fatorConversaoLista": "001",
        "siglaUnidadeLista": "pc",
        "cdCstIbsEstadual": "410",
        "cdClasTribIbsEst": "410999",
    }

    serializado = serializar_item_para_totais(item)

    assert serializado.startswith("0104195pc 1 PALLET PBR1")
    assert "0002000" in serializado
    assert serializado.endswith("000000000000000000")
    assert len(serializado) > 500


def test_serializa_item_usa_n_para_destinatario_sem_icms_desonerado():
    item = {"codigoLista": "104195", "unidadeLista": "pc 1", "nomeLista": "PALLET PBR1"}

    sem_marcador = serializar_item_para_totais(item)
    marcado_como_nao = serializar_item_para_totais({**item, "idDestICMSDesonLista": "N"})

    assert sem_marcador == marcado_como_nao


def test_campos_para_totais_transporta_item_e_nunca_emite():
    campos = campos_para_totais(
        {"codigoLista": "104195", "unidadeLista": "pc 1", "nomeLista": "PALLET PBR1"},
        codigo_item="104195",
        quantidade="20,00",
    )

    assert campos["numeroItens"] == "1"
    assert campos["qtdLinhasTabProduto"] == "1"
    assert campos["itensLista"].startswith("0104195pc 1 PALLET PBR1")
    assert "opcao" not in campos


def test_campos_para_carregar_classificacao_ibs_cbs_replica_a_etapa_27_da_tela():
    campos = campos_para_carregar_classificacao_ibs_cbs(
        {"cdCstIbsEstadual": "410", "cdClasTribIbsEst": "410999"}
    )

    assert campos == {
        "idCarregarDado": "S",
        "cdCstIbsEstadual": "",
        "cdClasTribIbsEst": "",
        "cdCstCbs": "410",
        "cdClasTribCbs": "410999",
    }


def test_campos_para_emitir_exige_confirmacao_exata_e_define_impressora():
    try:
        campos_para_emitir({"totalNF": "00000000440,00"}, impressora="302", confirmacao="emitir")
    except ValueError as erro:
        assert "EMITIR" in str(erro)
    else:
        raise AssertionError("A emissão não pode prosseguir sem a confirmação exata")

    campos = campos_para_emitir(
        {"totalNF": "00000000440,00"},
        impressora="302",
        confirmacao="EMITIR",
        agora=datetime(2026, 12, 8, 10, 45),
    )

    assert campos == {
        "totalNF": "00000000440,00",
        "cdImpressora": "302",
        "dataEmissao": "08/12/2026",
        "dataSaida": "08/12/2026",
        "horaSaida": "10:45",
        "dataMovimentoI": "20261208",
        "dataEmissaoI": "20261208",
    }


def test_resumo_para_worker_nao_vaza_campos_internos_da_tela():
    resumo = resumo_para_worker(
        {
            "status": "emissao_confirmada",
            "rastro": "C:/logs/execucao",
            "emissao": {
                "status": "SUCESSO",
                "mensagem": "Nota Fiscal gerada eletronicamente.",
                "dados": {"nota_fiscal": "244601/003", "numero": "244601", "serie": "003", "mapa": "097760"},
            },
            "campos_finais": {"totalNF": "00000000440,00", "itensLista": "nao deve aparecer"},
        },
        operacao="9",
        cliente="3007",
        item="104195",
        quantidade="20,00",
        impressora="302",
    )

    assert resumo == {
        "evento": "nota_fiscal_diversas_resultado",
        "status": "SUCESSO",
        "sucesso": True,
        "mensagem": "Nota Fiscal gerada eletronicamente.",
        "nota_fiscal": "244601/003",
        "numero": "244601",
        "serie": "003",
        "mapa": "097760",
        "valor_total": "440,00",
        "operacao": "9",
        "cliente": "3007",
        "item": "104195",
        "quantidade": "20,00",
        "itens": [{"item": "104195", "quantidade": "20,00"}],
        "impressora": "302",
        "rastro": "C:/logs/execucao",
    }


def test_resumo_para_worker_retorna_falha_tecnica_de_forma_consumivel():
    resumo = resumo_para_worker(
        {"status": "falha_tecnica", "emissao": {"status": "FALHA_TECNICA", "mensagem": "Servidor indisponível"}},
        operacao="9",
        cliente="3007",
        item="104195",
        quantidade="20,00",
        impressora="302",
    )

    assert resumo["status"] == "FALHA_TECNICA"
    assert resumo["sucesso"] is False
    assert resumo["mensagem"] == "Servidor indisponível"


class _RespostaFalsa:
    def __init__(self, texto: str) -> None:
        self.texto = texto
        self.status = 200


class _ClienteFalso:
    """Simula a PW02072C sem rede; registra as opções enviadas."""

    def __init__(
        self,
        *_args,
        alerta_50: str = "",
        falha_logoff: bool = False,
        alertas: dict[str, str] | None = None,
        total: str = "00000000440,00",
        itens_inexistentes: tuple[str, ...] = (),
        **_kwargs,
    ) -> None:
        self.opcoes: list[str] = []
        self.enviados: list[dict[str, object]] = []
        self.itens_inexistentes = itens_inexistentes
        self.alerta_50 = alerta_50
        self.falha_logoff = falha_logoff
        self.alertas = alertas or {}
        self.total = total

    def login(self, *_args, **_kwargs) -> None:
        return None

    def abrir_rotina(self, _rotina):
        total = self.total

        class _Rotina:
            class form:
                campos: dict[str, str] = {"totalNF": total}

        return _Rotina()

    def _enviar_frame9(self, _rotina, campos):
        self.opcoes.append(str(campos["opcao"]))
        if campos["opcao"] == "50":
            return _RespostaFalsa(f"<script>alert('{self.alerta_50}')</script>")
        self.enviados.append(dict(campos))
        alerta = self.alertas.get(str(campos["opcao"]))
        corpo = f"alert('{alerta}');" if alerta else ""
        if campos["opcao"] == "10" and str(campos.get("codigoLista")) not in self.itens_inexistentes:
            corpo += f"document.all.nomeLista.value = 'MERCADORIA {campos.get('codigoLista')}';"
        return _RespostaFalsa(f"<script>{corpo}</script>" if corpo else "<html></html>")

    def fechar_rotina(self, _rotina) -> None:
        return None

    def logoff(self) -> None:
        if self.falha_logoff:
            raise ConnectionError("logoff caiu")


def _args_emissao():
    import argparse

    return argparse.Namespace(
        unidade="2210003",
        operacao="9",
        cliente="3007",
        perfil_vendas="05",
        item="104195",
        quantidade="20,00",
        impressora="302",
        totais=True,
        emitir=True,
        confirmacao="EMITIR",
    )


def test_mapear_marca_opcao_50_e_logoff_com_falha_nao_esconde_nota(tmp_path, monkeypatch):
    from promax_http import mapear_nota_fiscal_diversas as fluxo

    cliente = _ClienteFalso(alerta_50="NF: 244601/003   Mapa: 097760", falha_logoff=True)
    monkeypatch.setattr(fluxo, "LOGS_DIR", tmp_path)
    monkeypatch.setattr(fluxo, "ClientePromax", lambda *args, **kwargs: cliente)
    monkeypatch.setattr(fluxo, "Transporte", lambda **_kwargs: None)

    resultado: dict[str, object] = {}
    retorno = fluxo.mapear(_args_emissao(), resultado)

    assert retorno is resultado
    assert cliente.opcoes == ["2", "23", "6", "9", "9", "10", "27", "12", "50"]
    assert resultado["opcao_50_enviada"] is True
    assert resultado["status"] == "emissao_confirmada"
    assert resultado["emissao"]["dados"]["mapa"] == "097760"


def test_mapear_sem_emitir_nunca_envia_opcao_50(tmp_path, monkeypatch):
    from promax_http import mapear_nota_fiscal_diversas as fluxo

    cliente = _ClienteFalso()
    monkeypatch.setattr(fluxo, "LOGS_DIR", tmp_path)
    monkeypatch.setattr(fluxo, "ClientePromax", lambda *args, **kwargs: cliente)
    monkeypatch.setattr(fluxo, "Transporte", lambda **_kwargs: None)
    args = _args_emissao()
    args.emitir = False
    args.confirmacao = ""

    resultado = fluxo.mapear(args)

    assert "50" not in cliente.opcoes
    assert resultado["opcao_50_enviada"] is False
    assert resultado["status"] == "mapeado_sem_emissao"


def _mapear_com(cliente, tmp_path, monkeypatch):
    from promax_http import mapear_nota_fiscal_diversas as fluxo

    monkeypatch.setattr(fluxo, "LOGS_DIR", tmp_path)
    monkeypatch.setattr(fluxo, "ClientePromax", lambda *args, **kwargs: cliente)
    monkeypatch.setattr(fluxo, "Transporte", lambda **_kwargs: None)
    return fluxo.mapear(_args_emissao())


def test_aviso_esperado_de_setor_sem_grade_nao_bloqueia_emissao(tmp_path, monkeypatch):
    cliente = _ClienteFalso(
        alerta_50="NF: 244601/003   Mapa: 097760",
        alertas={"6": "Setor sem grade de estoque (armazém). Favor informar outro Grupo Perfil de Vendas"},
    )

    resultado = _mapear_com(cliente, tmp_path, monkeypatch)

    assert "50" in cliente.opcoes
    assert resultado["status"] == "emissao_confirmada"


def test_aviso_inesperado_bloqueia_antes_da_opcao_50(tmp_path, monkeypatch):
    cliente = _ClienteFalso(alertas={"10": "Código fiscal não cadastrado"})

    resultado = _mapear_com(cliente, tmp_path, monkeypatch)

    assert "50" not in cliente.opcoes
    assert resultado["opcao_50_enviada"] is False
    assert resultado["status"] == "bloqueado_antes_da_emissao"
    assert resultado["emissao"]["status"] == "FALHA_NEGOCIO"
    assert "item: Código fiscal não cadastrado" in resultado["emissao"]["mensagem"]


def test_total_zerado_bloqueia_antes_da_opcao_50(tmp_path, monkeypatch):
    cliente = _ClienteFalso(total="00000000000,00")

    resultado = _mapear_com(cliente, tmp_path, monkeypatch)

    assert "50" not in cliente.opcoes
    assert resultado["status"] == "bloqueado_antes_da_emissao"
    assert "valor total" in resultado["emissao"]["mensagem"]


def _args_varios_itens():
    args = _args_emissao()
    args.itens = [("104195", "20,00"), ("9092", "5,00"), ("10175", "1,00")]
    return args


def test_varios_itens_carregam_um_a_um_e_vao_juntos_para_totais(tmp_path, monkeypatch):
    from promax_http import mapear_nota_fiscal_diversas as fluxo

    cliente = _ClienteFalso(alerta_50="NF: 244601/003   Mapa: 097760")
    monkeypatch.setattr(fluxo, "LOGS_DIR", tmp_path)
    monkeypatch.setattr(fluxo, "ClientePromax", lambda *args, **kwargs: cliente)
    monkeypatch.setattr(fluxo, "Transporte", lambda **_kwargs: None)

    resultado = fluxo.mapear(_args_varios_itens())

    assert cliente.opcoes == ["2", "23", "6", "9", "9", "10", "27", "10", "27", "10", "27", "12", "50"]
    carregados = [c["codigoLista"] for c in cliente.enviados if c["opcao"] == "10"]
    assert carregados == ["104195", "9092", "10175"]
    # LimpaDetalhe: a quantidade do item anterior não acompanha o próximo.
    assert all(c.get("quantidadeLista", "") == "" for c in cliente.enviados if c["opcao"] == "10")
    totais = next(c for c in cliente.enviados if c["opcao"] == "12")
    assert (totais["numeroItens"], totais["qtdLinhasTabProduto"]) == ("3", "3")
    registro = len(fluxo.serializar_item_para_totais({"codigoLista": "1"}))
    lista = totais["itensLista"]
    assert len(lista) == 3 * registro
    assert [lista[i * registro : i * registro + 7] for i in range(3)] == ["0104195", "0009092", "0010175"]
    assert resultado["status"] == "emissao_confirmada"


def test_item_que_nao_carrega_bloqueia_a_nota_inteira(tmp_path, monkeypatch):
    cliente = _ClienteFalso(alerta_50="NF: 244601/003   Mapa: 097760", itens_inexistentes=("9092",))
    from promax_http import mapear_nota_fiscal_diversas as fluxo

    monkeypatch.setattr(fluxo, "LOGS_DIR", tmp_path)
    monkeypatch.setattr(fluxo, "ClientePromax", lambda *args, **kwargs: cliente)
    monkeypatch.setattr(fluxo, "Transporte", lambda **_kwargs: None)

    resultado = fluxo.mapear(_args_varios_itens())

    assert "50" not in cliente.opcoes
    assert resultado["status"] == "bloqueado_antes_da_emissao"
    assert "item 9092" in resultado["emissao"]["mensagem"]

