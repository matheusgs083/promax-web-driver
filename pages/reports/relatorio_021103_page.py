from selenium.common.exceptions import TimeoutException, UnexpectedAlertPresentException
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait

from pages.common.rotina_page import RotinaPage


class Relatorio021103Page(RotinaPage):
    """02.11.03 (PW03017R) — Relatório de Validade de Estoque."""

    FRAME_ROTINA = 1

    def gerar_relatorio(
        self,
        *,
        unidade=None,
        acao="BotVisualizar",
        clicar_csv_apos_visualizar=True,
        timeout_csv=360,
        nome_arquivo="02.11.03.csv",
    ):
        if unidade is None or isinstance(unidade, list):
            return self.loop_unidades(
                nome_arquivo=nome_arquivo,
                unidades_alvo=unidade if isinstance(unidade, list) else None,
                fn_execucao_unica=lambda codigo, arquivo: self.gerar_relatorio(
                    unidade=codigo,
                    acao=acao,
                    clicar_csv_apos_visualizar=clicar_csv_apos_visualizar,
                    timeout_csv=timeout_csv,
                    nome_arquivo=arquivo,
                ),
            )

        self.selecionar_unidade(unidade)
        self.entrar_frame_rotina_blindado(self.FRAME_ROTINA, timeout=15)
        try:
            WebDriverWait(self.driver, 15).until(EC.presence_of_element_located((By.NAME, "cdArmazem")))
        except TimeoutException:
            self.logger.warning("Formulário 02.11.03 demorou a renderizar.")
        try:
            self.js_set_input_by_name("cdArmazem", "1")
            self.js_click_ie(self.find_element((By.NAME, acao)))
        except UnexpectedAlertPresentException:
            self.lidar_com_alertas()
            raise
        self.switch_to_default_content()
        if acao == "BotVisualizar" and clicar_csv_apos_visualizar:
            return self._fluxo_exportar_csv(
                timeout_csv=timeout_csv,
                nome_arquivo=nome_arquivo,
                timeout_botao=timeout_csv,
            )
        return True
