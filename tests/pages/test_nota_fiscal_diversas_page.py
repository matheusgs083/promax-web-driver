from core.execution.execution_result import ExecutionStatus
from pages.processes.nota_fiscal_diversas_page import NotaFiscalDiversasPage


def test_interpretar_alerta_de_emissao_retorna_nota_e_mapa_para_o_worker():
    resultado = NotaFiscalDiversasPage.interpretar_alerta_de_emissao(
        "Nota Fiscal gerada eletronicamente. Verifique a impressão do DANFE!\n"
        "NF: 244600/003   Mapa: 097756"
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


def test_interpretar_alerta_sem_numero_e_mapa_nao_confirma_emissao():
    resultado = NotaFiscalDiversasPage.interpretar_alerta_de_emissao("Falha ao emitir a nota fiscal")

    assert resultado.status == ExecutionStatus.BUSINESS_FAILURE
    assert resultado.should_retry is True
    assert resultado.metadata == {"alerta": "Falha ao emitir a nota fiscal"}
