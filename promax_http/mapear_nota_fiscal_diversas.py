"""Mapeia e, com confirmação explícita, emite Nota Fiscal pela PW02072C.

Executa somente as opções necessárias para carregar operação, finalidade,
cliente, perfil de vendas e cada item da nota (uma ou várias mercadorias). Por padrão, não envia Totais nem Emissão.
A opção 50 só é enviada junto de ``--emitir --confirmacao EMITIR``. Cada
resposta bruta fica em ``logs/promax_http/...`` para auditoria do teste.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

from core.config.project_paths import LOGS_DIR
from core.config.settings import get_settings
from core.observability.logger import get_logger
from promax_http import html
from promax_http.cliente import ClientePromax
from promax_http.explorar_030104 import podar_ramos, valores_da_resposta
from promax_http.nota_fiscal_diversas import interpretar_confirmacao_emissao
from promax_http.transporte import Transporte


ROTINA_NOTA_FISCAL_DIVERSAS = "030202000000"


def _texto(item: dict[str, object], campo: str, padrao: str = "") -> str:
    return str(item.get(campo, padrao) or padrao).strip()


def _numerico(item: dict[str, object], campo: str, tamanho: int, padrao: str = "0") -> str:
    """Replica o ``replace(',', '')`` seguido de ``Replicate('0', ...)`` do Promax."""
    valor = _texto(item, campo, padrao).replace(",", "").replace(" ", "")
    return ("0" * max(0, tamanho - len(valor))) + valor


def _texto_fixo(item: dict[str, object], campo: str, tamanho: int, padrao: str = "") -> str:
    valor = _texto(item, campo, padrao)
    return valor + (" " * max(0, tamanho - len(valor)))


def _percentual(item: dict[str, object], campo: str, tamanho: int, casas: int) -> str:
    """Porta a montagem legada que remove a vírgula decimal antes de enviar."""
    valor = _texto(item, campo, "0")
    base = valor[:-casas - 1] if len(valor) > casas else ""
    fracao = valor[-casas:] if len(valor) >= casas else valor.rjust(casas, "0")
    return ("0" * max(0, tamanho - len(valor))) + base + fracao


def serializar_item_para_totais(item: dict[str, object]) -> str:
    """Serializa um item exatamente no layout de ``CarregaTabelaMercadoria``.

    A página antiga mantém a lista apenas no navegador. Para chegar a Totais
    pela API HTTP é preciso transportar o mesmo campo ``itensLista``.
    """
    codigo = _texto(item, "codigoLista", "0")
    codigo = codigo.zfill(7)
    partes = [
        codigo,
        _texto_fixo(item, "unidadeLista", 5),
        _texto_fixo(item, "nomeLista", 30),
        _numerico(item, "quantidadeLista", 8),
        _numerico(item, "precoUnitLista", 13),
        _numerico(item, "aliqIpiLista", 5),
        _numerico(item, "unitAdicFinanLista", 11),
        _numerico(item, "origemLista", 1),
        _numerico(item, "ipiTotalIcmsLista", 11),
        _numerico(item, "unitDesctoLista", 15),
        _numerico(item, "tribIcmsLista", 2),
        _texto_fixo(item, "zeraQuantidadeLista", 1),
        _numerico(item, "ipiUnitLista", 13),
        _numerico(item, "tabIcmsLista", 3),
        _numerico(item, "classFiscalLista", 11),
        _numerico(item, "basePisLista", 13),
        _numerico(item, "vlPisLista", 9),
        _numerico(item, "baseCofinsLista", 13),
        _numerico(item, "vlCofinsLista", 9),
        _texto_fixo(item, "codigoProprioLista", 3),
        _numerico(item, "codigoIcmsLista", 1),
        _numerico(item, "tabelaIcmsLista", 3),
        _texto_fixo(item, "tipoIcmsLista", 1),
        _numerico(item, "codigoClassFiscalLista", 2),
        _numerico(item, "codigoUnidadeLista", 3),
        _percentual(item, "redIcmsLista", 8, 4),
        _percentual(item, "prDiferimentoIcmsLista", 8, 4),
        _percentual(item, "aliqIcmsLista", 6, 2),
        _percentual(item, "aliqIcmsStLista", 6, 2),
        _numerico(item, "fatorConversaoLista", 3),
        _texto_fixo(item, "siglaUnidadeLista", 2),
        _numerico(item, "totalVarejoLista", 11),
        _numerico(item, "unitarioIcmsfLista", 13),
        _numerico(item, "unitarioFreteDespLista", 15),
        _numerico(item, "totalItemLista", 13),
        _numerico(item, "totalAdicFinanLista", 11),
        _numerico(item, "totalDesctoLista", 13),
        _numerico(item, "totalFreteDespLista", 11),
        _numerico(item, "totalIcmsfLista", 11),
        _numerico(item, "totalIpiLista", 11),
        _numerico(item, "baseIcmsProprioLista", 13),
        _numerico(item, "valorIcmsProprioLista", 15),
        _numerico(item, "baseIcmsSubstLista", 15),
        _numerico(item, "valorIcmsSubstLista", 15),
        _numerico(item, "baseFecop", 13),
        _numerico(item, "baseFecopSt", 13),
        _numerico(item, "valorFecop", 13),
        _numerico(item, "valorFecopSt", 13),
        _numerico(item, "aliqMargemAgregacaoLista", 5),
        _texto_fixo(item, "cdBeneficioLista", 10),
        # AdicionaLista() sempre guarda S ou N neste ponto. Vazio encurta o
        # registro em uma posição e desloca os campos IBS/CBS subsequentes.
        _texto(item, "idDestICMSDesonLista", "N"),
        _numerico(item, "valorIcmsOperacaoLista", 11),
        _numerico(item, "valorIcmsDiferidoLista", 11),
        _texto_fixo(item, "idMediaDeducaoIcmsStAplicadaLista", 1),
        _texto_fixo(item, "idVlDeducaoIcmsAplicadaLista", 1),
        _numerico(item, "cdCstIbsEstadual", 3),
        _numerico(item, "cdClasTribIbsEst", 6),
        _numerico(item, "vlBaseIbsEstadual", 11),
        _numerico(item, "vlIbsEstadual", 11),
        _numerico(item, "cdCstCbs", 3),
        _numerico(item, "cdClasTribCbs", 6),
        _numerico(item, "vlBaseCbs", 11),
        _numerico(item, "vlCbs", 11),
        _numerico(item, "aliqIbsEst", 7),
        _numerico(item, "aliqCbs", 7),
        _numerico(item, "vlEstornoCreditoIbs", 11),
        _numerico(item, "vlEstornoCreditoCbs", 11),
        _numerico(item, "idExibeGrpEstCredito", 1),
        _numerico(item, "seqChAcessoNfRefLista", 3),
        _numerico(item, "seqItemNfRefLista", 3),
    ]
    return "".join(partes)


def registro_do_item(item_carregado: dict[str, object], *, codigo_item: str, quantidade: str) -> dict[str, object]:
    """Fotografia de um item já carregado (opções 10 e 27), pronta para a lista."""
    item = dict(item_carregado)
    item.update({"codigoLista": str(codigo_item), "quantidadeLista": str(quantidade)})
    return item


def campos_para_totais_varios(registros: list[dict[str, object]]) -> dict[str, str]:
    """``CarregaTabelaMercadoria`` com N linhas: os registros vão colados, sem separador.

    Não inclui ``opcao`` para garantir que a função, isoladamente, não emita
    nem acione qualquer botão da tela.
    """
    if not registros:
        raise ValueError("Nota sem itens.")
    return {
        "numeroItens": str(len(registros)),
        "qtdLinhasTabProduto": str(len(registros)),
        "itensLista": "".join(serializar_item_para_totais(registro) for registro in registros),
    }


def campos_para_totais(item_carregado: dict[str, object], *, codigo_item: str, quantidade: str) -> dict[str, str]:
    """Monta os campos que ``Totais()`` manda para uma nota de um item só."""
    return campos_para_totais_varios(
        [registro_do_item(item_carregado, codigo_item=codigo_item, quantidade=quantidade)]
    )


# ``LimpaDetalhe()`` da tela: o que o navegador zera antes de digitar o
# próximo item. Os demais campos do item são sobrescritos pela opção 10.
CAMPOS_LIMPA_DETALHE = ("codigoLista", "unidadeLista", "quantidadeLista", "guardaSequencia", "seqItemNfRefLista")


def itens_da_nota(args: argparse.Namespace) -> list[tuple[str, str]]:
    """``[(item, quantidade), ...]`` a partir de ``args.itens`` ou do par antigo."""
    itens = getattr(args, "itens", None)
    if itens:
        return [(str(codigo), str(quantidade)) for codigo, quantidade in itens]
    return [(str(args.item), str(args.quantidade))]


def campos_para_carregar_classificacao_ibs_cbs(campos: dict[str, object]) -> dict[str, str]:
    """Replica o pós-item da tela antes de ``SalvarItem``.

    A PW02072C copia o CST/classificação lidos do item para os campos CBS,
    limpa os combos IBS e envia a opção 27. O servidor então devolve a
    classificação fiscal completa que precisa entrar no ``itensLista``.
    """
    return {
        "idCarregarDado": "S",
        "cdCstIbsEstadual": "",
        "cdClasTribIbsEst": "",
        "cdCstCbs": str(campos.get("cdCstIbsEstadual") or ""),
        "cdClasTribCbs": str(campos.get("cdClasTribIbsEst") or ""),
    }


# Aviso que a PW02072C mostra para todo cliente sem grade de estoque no setor;
# o fluxo já responde a ele reenviando o Grupo Perfil de Vendas (opção 9).
ALERTAS_ESPERADOS = ("setor sem grade de estoque",)


def _valor_total(campos: dict[str, object]) -> Decimal:
    texto = str(campos.get("totalNF") or "").strip().replace(".", "").replace(",", ".")
    try:
        return Decimal(texto) if texto else Decimal(0)
    except InvalidOperation:
        return Decimal(0)


def bloqueios_antes_da_emissao(
    etapas: list[dict[str, object]], campos: dict[str, object], itens_nao_carregados: list[str] | None = None
) -> list[str]:
    """Motivos para NÃO enviar a opção 50.

    Qualquer aviso do Promax fora dos esperados (cliente bloqueado, código
    fiscal não cadastrado, item inexistente...) ou um total zerado indica que
    a tela não ficou como deveria. Melhor falhar sem nota do que emitir errado.
    """
    motivos: list[str] = []
    for etapa in etapas:
        status_http = etapa.get("status_http")
        if status_http not in (None, 200):
            motivos.append(f"{etapa.get('nome')}: HTTP {status_http}")
        for alerta in etapa.get("alertas") or []:
            texto = " ".join(str(alerta or "").split())
            if texto and not any(esperado in texto.lower() for esperado in ALERTAS_ESPERADOS):
                motivos.append(f"{etapa.get('nome')}: {texto}")
    for codigo in itens_nao_carregados or []:
        # Sem descrição o registro levaria os dados do item anterior.
        motivos.append(f"item {codigo}: o Promax não devolveu a mercadoria")
    if _valor_total(campos) <= 0:
        motivos.append("Totais: valor total da nota zerado ou ausente")
    return motivos


def campos_para_emitir(
    campos: dict[str, object], *, impressora: str, confirmacao: str, agora: datetime | None = None
) -> dict[str, object]:
    """Prepara a emissão somente após a confirmação literal do operador."""
    if confirmacao != "EMITIR":
        raise ValueError("Emissão bloqueada: informe exatamente EMITIR para confirmar.")
    agora = agora or datetime.now()
    data_tela = agora.strftime("%d/%m/%Y")
    data_interna = agora.strftime("%Y%m%d")
    return {
        **campos,
        "cdImpressora": str(impressora),
        "dataEmissao": data_tela,
        "dataSaida": data_tela,
        "horaSaida": agora.strftime("%H:%M"),
        "dataMovimentoI": data_interna,
        "dataEmissaoI": data_interna,
    }


def _valor_legivel(valor: object) -> str:
    """Converte 00000000440,00 do formulário antigo em 440,00."""
    texto = str(valor or "").strip()
    if not texto:
        return ""
    inteiro, separador, centavos = texto.partition(",")
    inteiro = inteiro.lstrip("0") or "0"
    return inteiro + (separador + centavos if separador else "")


def resumo_para_worker(
    resultado: dict[str, object],
    *,
    operacao: str,
    cliente: str,
    item: str,
    quantidade: str,
    impressora: str,
    itens: list[tuple[str, str]] | None = None,
) -> dict[str, object]:
    """Contrato curto e estável para o worker; detalhes permanecem no rastro."""
    emissao = resultado.get("emissao") if isinstance(resultado.get("emissao"), dict) else {}
    dados = emissao.get("dados") if isinstance(emissao.get("dados"), dict) else {}
    campos = resultado.get("campos_finais") if isinstance(resultado.get("campos_finais"), dict) else {}
    status = str(emissao.get("status") or resultado.get("status") or "FALHA_TECNICA")
    return {
        "evento": "nota_fiscal_diversas_resultado",
        "status": status,
        "sucesso": status == "SUCESSO",
        "mensagem": str(emissao.get("mensagem") or "Emissão não confirmada pelo Promax."),
        "nota_fiscal": dados.get("nota_fiscal", ""),
        "numero": dados.get("numero", ""),
        "serie": dados.get("serie", ""),
        "mapa": dados.get("mapa", ""),
        "valor_total": _valor_legivel(campos.get("totalNF")),
        "operacao": str(operacao),
        "cliente": str(cliente),
        "item": str(item),
        "quantidade": str(quantidade),
        "itens": [{"item": str(c), "quantidade": str(q)} for c, q in (itens or [(item, quantidade)])],
        "impressora": str(impressora),
        "rastro": str(resultado.get("rastro") or ""),
    }


def passos_mapeamento(*, operacao: str, cliente: str, perfil_vendas: str, item: str) -> list[dict[str, object]]:
    """Postbacks da PW02072C observados no JavaScript da própria rotina.

    O perfil é enviado duas vezes porque a primeira tentativa pode retornar o
    alerta de setor sem grade; a segunda registra o estado após esse aviso.
    """
    return [
        {"nome": "operacao", "opcao": "2", "campos": {"codOperacao": str(operacao)}},
        {"nome": "finalidade", "opcao": "23", "campos": {"cdFinalidadeEmissao": "1"}},
        {"nome": "cliente", "opcao": "6", "campos": {"codCliente": str(cliente)}},
        {
            "nome": "perfil_vendas_primeira_tentativa",
            "opcao": "9",
            "campos": {"grPerfilVenda": str(perfil_vendas)},
        },
        {
            "nome": "perfil_vendas_confirmacao",
            "opcao": "9",
            "campos": {"grPerfilVenda": str(perfil_vendas)},
        },
        {"nome": "item", "opcao": "10", "campos": {"codigoLista": str(item)}},
    ]


def _campos_visiveis(campos: dict[str, object]) -> dict[str, object]:
    """Evita gravar campos nulos que o navegador não enviaria."""
    return {str(chave): valor for chave, valor in campos.items() if valor is not None}


def mapear(args: argparse.Namespace, resultado: dict[str, object] | None = None) -> dict[str, object]:
    """Executa o fluxo HTTP da PW02072C.

    ``resultado`` pode ser informado pelo chamador para continuar legível mesmo
    se uma exceção interromper o fluxo: ``opcao_50_enviada`` é gravado antes de
    a emissão sair, e é a informação que impede uma nova tentativa automática.
    """
    settings = get_settings()
    logger = get_logger("MAPEAR_NF_DIVERSAS_HTTP")
    rastro = Path(LOGS_DIR) / "promax_http" / f"{datetime.now():%Y%m%d_%H%M%S}_mapa_pw02072c"
    rastro.mkdir(parents=True, exist_ok=True)
    cliente = ClientePromax(settings.promax_url, transporte=Transporte(pasta_rastro=rastro), logger=logger)
    rotina = None
    campos: dict[str, object] = {}
    if resultado is None:
        resultado = {}
    resultado.update({"status": "iniciado", "rastro": str(rastro), "etapas": [], "opcao_50_enviada": False})
    itens = itens_da_nota(args)
    numero_arquivo = 0

    def enviar(nome: str, opcao: str) -> tuple[dict[str, str], list[str]]:
        """Manda a opção, grava a resposta no rastro e registra a etapa."""
        nonlocal numero_arquivo
        numero_arquivo += 1
        resposta = cliente._enviar_frame9(rotina, _campos_visiveis(campos) | {"opcao": opcao})
        arquivo = rastro / f"{numero_arquivo:02d}_{nome}_opcao_{opcao}.html"
        arquivo.write_text(resposta.texto, encoding="utf-8")
        texto_execucao = podar_ramos(resposta.texto, campos)
        valores = valores_da_resposta(texto_execucao)
        campos.update(valores)
        alertas = html.alertas(texto_execucao)
        resultado["etapas"].append(
            {
                "nome": nome,
                "opcao": opcao,
                "status_http": resposta.status,
                "alertas": alertas,
                "campos_devolvidos": valores,
                "resposta": arquivo.name,
            }
        )
        logger.info("PW02072C HTTP | %s | opcao=%s | alertas=%s", nome, opcao, alertas)
        return valores, alertas

    try:
        cliente.login(settings.promax_user, settings.promax_pass, unidade=args.unidade)
        rotina = cliente.abrir_rotina(ROTINA_NOTA_FISCAL_DIVERSAS)
        campos.update(rotina.form.campos)
        passos = passos_mapeamento(
            operacao=args.operacao,
            cliente=args.cliente,
            perfil_vendas=args.perfil_vendas,
            item=itens[0][0],
        )
        for passo in passos[:-1]:
            campos.update(passo["campos"])
            enviar(str(passo["nome"]), str(passo["opcao"]))
        registros: list[dict[str, object]] = []
        nao_carregados: list[str] = []
        for posicao, (codigo, quantidade) in enumerate(itens, start=1):
            # Uma mercadoria mantém os nomes de etapa de sempre ("item: ...").
            sufixo = "" if len(itens) == 1 else f"_{posicao}_{codigo}"
            if posicao > 1:
                campos.update({campo: "" for campo in CAMPOS_LIMPA_DETALHE})
            campos["codigoLista"] = codigo
            valores, _ = enviar(f"item{sufixo}", "10")
            if not str(valores.get("nomeLista") or "").strip():
                nao_carregados.append(codigo)
            if args.totais or args.emitir:
                campos.update(campos_para_carregar_classificacao_ibs_cbs(campos))
                enviar(f"classificacao_ibs_cbs{sufixo}", "27")
                registros.append(registro_do_item(campos, codigo_item=codigo, quantidade=quantidade))
        resultado["itens_nao_carregados"] = nao_carregados
        if args.totais or args.emitir:
            campos.update(campos_para_totais_varios(registros))
            numero_arquivo += 1
            resposta = cliente._enviar_frame9(rotina, _campos_visiveis(campos) | {"opcao": "12"})
            arquivo = rastro / f"{numero_arquivo:02d}_totais_opcao_12.html"
            arquivo.write_text(resposta.texto, encoding="utf-8")
            texto_execucao = podar_ramos(resposta.texto, campos)
            valores = valores_da_resposta(texto_execucao)
            campos.update(valores)
            resultado["etapas"].append(
                {
                    "nome": "totais",
                    "opcao": "12",
                    "status_http": resposta.status,
                    "alertas": html.alertas(texto_execucao),
                    "campos_devolvidos": valores,
                    "resposta": arquivo.name,
                }
            )
        bloqueios = bloqueios_antes_da_emissao(resultado["etapas"], campos, nao_carregados) if args.emitir else []
        if bloqueios:
            resultado["emissao"] = {
                "status": "FALHA_NEGOCIO",
                "mensagem": "Emissão não enviada ao Promax: " + "; ".join(bloqueios),
                "dados": {},
            }
            resultado["bloqueios"] = bloqueios
            resultado["status"] = "bloqueado_antes_da_emissao"
            logger.warning("PW02072C HTTP | emissão bloqueada antes da opção 50 | %s", bloqueios)
        elif args.emitir:
            campos_emissao = campos_para_emitir(campos, impressora=args.impressora, confirmacao=args.confirmacao)
            # Daqui em diante a nota pode ter sido emitida mesmo que a resposta
            # se perca; o worker usa esta marca para exigir revisão humana.
            resultado["opcao_50_enviada"] = True
            resposta = cliente._enviar_frame9(rotina, _campos_visiveis(campos_emissao) | {"opcao": "50"})
            arquivo = rastro / f"{numero_arquivo + 1:02d}_emitir_nota_opcao_50.html"
            arquivo.write_text(resposta.texto, encoding="utf-8")
            texto_execucao = podar_ramos(resposta.texto, campos_emissao)
            confirmacao = interpretar_confirmacao_emissao(html.alertas(texto_execucao))
            resultado["etapas"].append(
                {
                    "nome": "emitir_nota",
                    "opcao": "50",
                    "status_http": resposta.status,
                    "alertas": html.alertas(texto_execucao),
                    "resposta": arquivo.name,
                }
            )
            resultado["emissao"] = {
                "status": confirmacao.status.value,
                "mensagem": confirmacao.message,
                "dados": confirmacao.metadata or {},
            }
            resultado["status"] = "emissao_confirmada" if confirmacao.ok else "emissao_nao_confirmada"
        else:
            resultado["status"] = "mapeado_sem_emissao"
        resultado["campos_finais"] = _campos_visiveis(campos)
        return resultado
    finally:
        # Falha ao fechar a rotina ou sair do Promax não pode esconder uma
        # emissão já confirmada: registra o aviso e preserva o resultado.
        try:
            if rotina is not None:
                cliente.fechar_rotina(rotina)
        except Exception as erro:  # noqa: BLE001
            logger.warning("PW02072C HTTP | falha ao fechar a rotina: %s", erro)
        try:
            cliente.logoff()
        except Exception as erro:  # noqa: BLE001
            logger.warning("PW02072C HTTP | falha no logoff: %s", erro)
        (rastro / "resultado.json").write_text(json.dumps(resultado, ensure_ascii=False, indent=2), encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--unidade", default="2210003")
    parser.add_argument("--operacao", default="9")
    parser.add_argument("--cliente", default="3007")
    parser.add_argument("--perfil-vendas", default="05")
    parser.add_argument("--item", default="104195")
    parser.add_argument("--quantidade", default="20,00")
    parser.add_argument(
        "--itens",
        nargs="+",
        metavar="ITEM=QTD",
        help="Vários itens na mesma nota, ex.: --itens 104195=20,00 9092=5,00 (substitui --item/--quantidade).",
    )
    parser.add_argument("--totais", action="store_true", help="Envia somente a opção 12 para validar a tela de Totais; não emite nota.")
    parser.add_argument("--impressora", default="302")
    parser.add_argument("--emitir", action="store_true", help="Emite a nota; exige --confirmacao EMITIR.")
    parser.add_argument("--confirmacao", default="", help="Confirmação literal exigida para --emitir.")
    args = parser.parse_args(argv)
    if args.emitir and args.confirmacao != "EMITIR":
        parser.error("--emitir exige --confirmacao EMITIR")
    if args.itens:
        pares = [texto.partition("=") for texto in args.itens]
        if any(not codigo.isdigit() or not sep or not qtd for codigo, sep, qtd in pares):
            parser.error("--itens usa o formato ITEM=QTD, ex.: 104195=20,00")
        args.itens = [(codigo, qtd) for codigo, _, qtd in pares]
        args.item, args.quantidade = args.itens[0]
    codigo_saida = 0
    try:
        resultado = mapear(args)
    except Exception as erro:  # noqa: BLE001 - o worker precisa de um retorno consumível
        resultado = {
            "status": "falha_tecnica",
            "emissao": {"status": "FALHA_TECNICA", "mensagem": str(erro), "dados": {}},
        }
        codigo_saida = 3
    print(
        json.dumps(
            resumo_para_worker(
                resultado,
                operacao=args.operacao,
                cliente=args.cliente,
                item=args.item,
                quantidade=args.quantidade,
                impressora=args.impressora,
                itens=itens_da_nota(args),
            ),
            ensure_ascii=False,
        ),
        flush=True,
    )
    if resultado.get("status") in {"emissao_nao_confirmada", "bloqueado_antes_da_emissao"}:
        return 2
    return codigo_saida


if __name__ == "__main__":
    sys.exit(main())
