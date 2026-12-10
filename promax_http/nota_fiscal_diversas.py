"""Retorno HTTP da PW02072C, sem dependência do alerta visual do Edge."""
from __future__ import annotations

import re
from collections.abc import Iterable

from core.execution.execution_result import ExecutionResult, ExecutionStatus


_NOTA_RE = re.compile(r"\bNF\s*:\s*(\d+)\s*/\s*(\d+)\b", re.IGNORECASE)
_MAPA_RE = re.compile(r"\bMapa\s*:\s*(\d+)\b", re.IGNORECASE)


def interpretar_confirmacao_emissao(alertas: Iterable[str]) -> ExecutionResult:
    """Converte os ``alert(...)`` da resposta HTTP em resultado do worker.

    O Promax só confirmou a emissão quando devolve NF/série e mapa no mesmo
    alerta. Qualquer outra resposta fica como falha de negócio, preservando os
    alertas originais para diagnóstico.
    """
    recebidos = [" ".join(str(alerta or "").replace("\\n", " ").split()) for alerta in alertas]
    for alerta in recebidos:
        nota = _NOTA_RE.search(alerta)
        mapa = _MAPA_RE.search(alerta)
        if not nota or not mapa:
            continue
        numero, serie = nota.groups()
        mapa_numero = mapa.group(1)
        nota_fiscal = f"{numero}/{serie}"
        return ExecutionResult(
            status=ExecutionStatus.SUCCESS,
            message=(
                "Nota Fiscal gerada eletronicamente.\n"
                f"NF: {nota_fiscal}\n"
                f"Mapa: {mapa_numero}\n"
                "Verifique a impressão do DANFE."
            ),
            metadata={
                "numero": numero,
                "serie": serie,
                "nota_fiscal": nota_fiscal,
                "mapa": mapa_numero,
            },
        )
    return ExecutionResult(
        status=ExecutionStatus.BUSINESS_FAILURE,
        message="Emissão não confirmada pelo Promax.",
        metadata={"alertas": recebidos},
    )
