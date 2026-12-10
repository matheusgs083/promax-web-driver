"""Teste visual da Nota Fiscal Diversas; não salva nem emite nota."""
from __future__ import annotations

from selenium.common.exceptions import TimeoutException

from core.config.settings import get_settings
from core.execution.entrypoint_helpers import encerrar_driver, iniciar_sessao_padrao
from core.observability.logger import get_logger
from pages.processes.nota_fiscal_diversas_page import NotaFiscalDiversasPage


ROTINA_NOTA_FISCAL_DIVERSAS = "030202000000"


def main() -> None:
    logger = get_logger("TESTE_NOTA_FISCAL_DIVERSAS")
    settings = get_settings()
    driver = None
    try:
        driver, menu_page = iniciar_sessao_padrao(logger, settings, settings.unidade_pedidos)
        janela = menu_page.acessar_rotina(ROTINA_NOTA_FISCAL_DIVERSAS)
        page = NotaFiscalDiversasPage(janela.driver, janela.handle_menu)
        page.preencher_teste()
        logger.info("Tela preenchida: operação 9, Normal, cliente 3007 e Segmentado.")
        input("Tela mantida aberta. Pressione Enter neste console para fechar sem emitir nota... ")
    except Exception as exc:
        logger.exception("Teste interrompido antes da emissão: %s", exc)
        input("O Edge foi mantido aberto no último estado. Pressione Enter para fechar... ")
    finally:
        encerrar_driver(driver)


if __name__ == "__main__":
    main()
