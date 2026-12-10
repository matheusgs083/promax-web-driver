"""Emissão de Nota Fiscal Diversas (PW02072C) para jobs do worker.

Usa o fluxo HTTP já validado em ``promax_http.mapear_nota_fiscal_diversas``:
operação, finalidade Normal, cliente, perfil de vendas, cada item da nota
(um ou vários), Totais, impressora e opção 50. O job só termina com sucesso quando o Promax devolve
NF, série e mapa. Qualquer outro retorno vira falha sem nova tentativa: depois
que a opção 50 sai, só uma pessoa pode decidir se a nota precisa ser refeita.
"""
from __future__ import annotations

import argparse
import json
import re
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from core.execution.execution_result import ExecutionResult, ExecutionStatus
from core.observability.logger import get_logger
from promax_http import mapear_nota_fiscal_diversas as fluxo


logger = get_logger("NOTA_FISCAL_DIVERSAS")

CONFIRMACAO = "EMITIR"
FINALIDADE_NORMAL = "1"
_CAMPOS_NUMERICOS = {
    "unidade": 7,
    "operacao": 4,
    "cliente": 9,
    "perfil_vendas": 3,
    "impressora": 4,
}
MAX_ITENS = 30
_QUANTIDADE_RE = re.compile(r"^\d{1,6}(,\d{1,2})?$")


def _quantidade(valor: Any) -> str:
    texto = str(valor or "").strip()
    if not _QUANTIDADE_RE.fullmatch(texto):
        raise ValueError("Quantidade inválida: use o formato 20,00.")
    try:
        numero = Decimal(texto.replace(",", "."))
    except InvalidOperation as exc:
        raise ValueError("Quantidade inválida.") from exc
    if numero <= 0:
        raise ValueError("Quantidade deve ser maior que zero.")
    return f"{numero:.2f}".replace(".", ",")


def _item(valor: Any) -> str:
    texto = str(valor or "").strip()
    if not texto.isdigit() or len(texto) > 7:
        raise ValueError("Campo item deve ter de 1 a 7 dígitos.")
    return texto


def _itens(dados: dict[str, Any]) -> list[dict[str, str]]:
    """Mercadorias da nota: ``itens`` (lista) ou o par antigo ``item``/``quantidade``.

    Se vierem os dois formatos, precisam descrever a mesma nota de um item;
    qualquer divergência recusa o pedido em vez de escolher um deles.
    """
    lista = dados.get("itens")
    antigo = dados.get("item") not in (None, "") or dados.get("quantidade") not in (None, "")
    if lista is None:
        itens = [{"item": _item(dados.get("item")), "quantidade": _quantidade(dados.get("quantidade"))}]
    else:
        if not isinstance(lista, list) or not 1 <= len(lista) <= MAX_ITENS:
            raise ValueError(f"Campo itens deve ser uma lista de 1 a {MAX_ITENS} mercadorias.")
        itens = []
        for linha in lista:
            if not isinstance(linha, dict) or set(linha) - {"item", "quantidade"}:
                raise ValueError("Cada linha de itens deve ter só item e quantidade.")
            itens.append({"item": _item(linha.get("item")), "quantidade": _quantidade(linha.get("quantidade"))})
        if antigo:
            par = {"item": _item(dados.get("item")), "quantidade": _quantidade(dados.get("quantidade"))}
            if itens != [par]:
                raise ValueError("Campos item/quantidade divergem da lista itens.")
    codigos = [linha["item"] for linha in itens]
    if len(set(codigos)) != len(codigos):
        raise ValueError("Item repetido na nota.")
    return itens


def carregar_solicitacao(arquivo: str, *, unidade: str | None = None) -> dict[str, Any]:
    """Lê e valida o JSON gravado pelo worker em ``data/job_inputs``.

    A API já valida o pedido; esta checagem repete as regras porque o driver
    é a última barreira antes de uma nota fiscal real.
    """
    try:
        dados = json.loads(Path(arquivo).read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"Arquivo da nota inválido: {exc}") from exc
    if not isinstance(dados, dict):
        raise ValueError("Arquivo da nota deve conter um objeto JSON.")

    solicitacao: dict[str, Any] = {}
    for campo, tamanho in _CAMPOS_NUMERICOS.items():
        valor = str(dados.get(campo) or "").strip()
        if not valor.isdigit() or len(valor) > tamanho:
            raise ValueError(f"Campo {campo} deve ter de 1 a {tamanho} dígitos.")
        solicitacao[campo] = valor
    if unidade and str(unidade).strip() != solicitacao["unidade"]:
        raise ValueError("Unidade do job diverge da unidade da nota.")
    if str(dados.get("finalidade_emissao") or "").strip() != FINALIDADE_NORMAL:
        raise ValueError("Somente a finalidade 1 (Normal) é aceita.")
    if str(dados.get("confirmacao") or "") != CONFIRMACAO:
        raise ValueError("Emissão bloqueada: confirmação EMITIR ausente.")
    # A tela trabalha com o grupo de perfil em 2 dígitos ("05").
    solicitacao["perfil_vendas"] = solicitacao["perfil_vendas"].zfill(2)
    solicitacao["finalidade_emissao"] = FINALIDADE_NORMAL
    solicitacao["itens"] = _itens(dados)
    # Campos antigos com os códigos separados por ";": logs e resumo legíveis.
    solicitacao["item"] = ";".join(linha["item"] for linha in solicitacao["itens"])
    solicitacao["quantidade"] = ";".join(linha["quantidade"] for linha in solicitacao["itens"])
    solicitacao["confirmacao"] = CONFIRMACAO
    expira_em = str(dados.get("expira_em") or "").strip()
    if expira_em:
        try:
            limite = datetime.fromisoformat(expira_em.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError("Campo expira_em inválido.") from exc
        if limite.tzinfo is None:
            limite = limite.replace(tzinfo=timezone.utc)
        if datetime.now(timezone.utc) > limite:
            raise ValueError("Pedido expirou na fila antes da emissão; envie um novo pedido se ainda precisar da nota.")
    return solicitacao


def _pares(solicitacao: dict[str, Any]) -> list[tuple[str, str]]:
    return [(linha["item"], linha["quantidade"]) for linha in solicitacao["itens"]]


def _argumentos(solicitacao: dict[str, Any]) -> argparse.Namespace:
    pares = _pares(solicitacao)
    return argparse.Namespace(
        unidade=solicitacao["unidade"],
        operacao=solicitacao["operacao"],
        cliente=solicitacao["cliente"],
        perfil_vendas=solicitacao["perfil_vendas"],
        item=pares[0][0],
        quantidade=pares[0][1],
        itens=pares,
        impressora=solicitacao["impressora"],
        totais=True,
        emitir=True,
        confirmacao=solicitacao["confirmacao"],
    )


def interpretar_resultado(
    resultado: dict[str, object], solicitacao: dict[str, Any], *, erro: Exception | None = None
) -> ExecutionResult:
    """Converte o retorno do fluxo HTTP no resultado do job."""
    if erro is not None and not isinstance(resultado.get("emissao"), dict):
        # Se o Promax já respondeu à opção 50, a resposta dele vale mais que
        # a exceção posterior (ex.: gravar o resultado.json).
        resultado = {
            **resultado,
            "status": "falha_tecnica",
            "emissao": {"status": "FALHA_TECNICA", "mensagem": str(erro), "dados": {}},
        }
    resumo = fluxo.resumo_para_worker(
        resultado,
        operacao=solicitacao["operacao"],
        cliente=solicitacao["cliente"],
        item=solicitacao["item"],
        quantidade=solicitacao["quantidade"],
        impressora=solicitacao["impressora"],
        itens=_pares(solicitacao),
    )
    opcao_50_enviada = bool(resultado.get("opcao_50_enviada"))
    confirmada = bool(resumo.get("sucesso")) and all(resumo.get(campo) for campo in ("numero", "serie", "mapa"))
    metadata = {
        **resumo,
        "unidade": solicitacao["unidade"],
        "opcao_50_enviada": opcao_50_enviada,
        "revisao_humana": opcao_50_enviada and not confirmada,
    }
    if confirmada:
        metadata["sucesso"] = True
        return ExecutionResult(
            status=ExecutionStatus.SUCCESS,
            message=f"Nota Fiscal {resumo['nota_fiscal']} emitida. Mapa {resumo['mapa']}.",
            retry=False,
            metadata=metadata,
        )
    metadata["sucesso"] = False
    if opcao_50_enviada:
        return ExecutionResult(
            status=ExecutionStatus.BUSINESS_FAILURE,
            message=(
                "Emissão enviada ao Promax sem confirmação de NF, série e mapa. "
                "Confira no Promax antes de qualquer nova emissão. "
                f"Retorno: {resumo.get('mensagem') or '-'}"
            ),
            retry=False,
            metadata=metadata,
        )
    return ExecutionResult(
        status=ExecutionStatus.TECHNICAL_FAILURE if erro is not None else ExecutionStatus.BUSINESS_FAILURE,
        message=f"Nota não emitida: {resumo.get('mensagem') or 'fluxo interrompido antes da emissão.'}",
        retry=False,
        metadata=metadata,
    )


def main(*, arquivo: str, unidade: str | None = None, job_id: str = "") -> ExecutionResult:
    try:
        solicitacao = carregar_solicitacao(arquivo, unidade=unidade)
    except ValueError as erro:
        # Recusado antes de abrir o Promax: nenhuma nota pode ter saído.
        return ExecutionResult(
            status=ExecutionStatus.BUSINESS_FAILURE,
            message=f"Nota não emitida: {erro}",
            retry=False,
            metadata={
                "evento": "nota_fiscal_diversas_resultado",
                "status": ExecutionStatus.BUSINESS_FAILURE.value,
                "sucesso": False,
                "mensagem": str(erro),
                "opcao_50_enviada": False,
                "revisao_humana": False,
            },
        )
    logger.info(
        "Job %s | NF diversas | unidade=%s operacao=%s cliente=%s itens=%s quantidades=%s impressora=%s",
        job_id or "-",
        solicitacao["unidade"],
        solicitacao["operacao"],
        solicitacao["cliente"],
        solicitacao["item"],
        solicitacao["quantidade"],
        solicitacao["impressora"],
    )
    resultado: dict[str, object] = {}
    try:
        fluxo.mapear(_argumentos(solicitacao), resultado)
    except Exception as erro:  # noqa: BLE001 - o job precisa do rastro e da marca da opção 50
        logger.exception("Job %s | NF diversas interrompida: %s", job_id or "-", erro)
        return interpretar_resultado(resultado, solicitacao, erro=erro)
    return interpretar_resultado(resultado, solicitacao)
