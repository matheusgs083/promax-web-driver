from core.execution.execution_result import ExecutionStatus
from promax_http.nota_fiscal_diversas import interpretar_confirmacao_emissao


def test_interpretar_confirmacao_http_retorna_nota_e_mapa_sem_interface():
    resultado = interpretar_confirmacao_emissao(
        [
            "Nota Fiscal gerada eletronicamente. Verifique a impressão do DANFE!\\n"
            "NF: 244600/003   Mapa: 097756"
        ]
    )

    assert resultado.status == ExecutionStatus.SUCCESS
    assert resultado.message == (
        "Nota Fiscal gerada eletronicamente.\n"
        "NF: 244600/003\n"
        "Mapa: 097756\n"
        "Verifique a impressão do DANFE."
    )
    assert resultado.metadata == {
        "numero": "244600",
        "serie": "003",
        "nota_fiscal": "244600/003",
        "mapa": "097756",
    }


def test_interpretar_confirmacao_http_sem_alerta_de_sucesso_falha():
    resultado = interpretar_confirmacao_emissao(["Informação inválida"])

    assert resultado.status == ExecutionStatus.BUSINESS_FAILURE
    assert resultado.metadata == {"alertas": ["Informação inválida"]}
