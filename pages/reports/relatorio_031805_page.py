from selenium.common.exceptions import TimeoutException, UnexpectedAlertPresentException
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait

from pages.common.rotina_page import RotinaPage


class Relatorio031805Page(RotinaPage):
    """03.18.05 (PW02609R) — Relatório de Reposição."""

    FRAME_ROTINA = 1

    def gerar_relatorio(
        self,
        *,
        unidade=None,
        data_inicial,
        data_final,
        acao="BotVisualizar",
        clicar_csv_apos_visualizar=True,
        timeout_csv=360,
        nome_arquivo="03.18.05.csv",
    ):
        if unidade is None or isinstance(unidade, list):
            return self.loop_unidades(
                nome_arquivo=nome_arquivo,
                unidades_alvo=unidade if isinstance(unidade, list) else None,
                fn_execucao_unica=lambda codigo, arquivo: self.gerar_relatorio(
                    unidade=codigo,
                    data_inicial=data_inicial,
                    data_final=data_final,
                    acao=acao,
                    clicar_csv_apos_visualizar=clicar_csv_apos_visualizar,
                    timeout_csv=timeout_csv,
                    nome_arquivo=arquivo,
                ),
            )

        self.selecionar_unidade(unidade)
        self.entrar_frame_rotina_blindado(self.FRAME_ROTINA, timeout=15)
        try:
            WebDriverWait(self.driver, 15).until(EC.presence_of_element_located((By.NAME, "opcaoRel")))
        except TimeoutException:
            self.logger.warning("Formulário 03.18.05 demorou a renderizar.")
        try:
            self.js_set_select_by_name("opcaoRel", "3")
            self.driver.execute_script(
                "if (typeof TrataMelhoriaReposicao === 'function') TrataMelhoriaReposicao();"
            )
            for nome, valor in (
                ("dtReposicaoInicial", data_inicial),
                ("dtReposicaoFinal", data_final),
                ("cdClienteInicial", "0"),
                ("cdClienteFinal", "9999999"),
                ("cdSolicitacaoInicial", "0"),
                ("cdSolicitacaoFinal", "999999"),
                ("nrNotaFiscalInicial", "0"),
                ("nrNotaFiscalFinal", "999999999"),
            ):
                self.js_set_input_by_name(nome, valor)
            for nome, marcado in (
                ("idPendentes", True),
                ("idAprovadas", True),
                ("idReprovadas", True),
                ("idNotaEmitida", True),
                ("idNotaPendenteEmiss", True),
                ("idConverteHecto", False),
                ("idGerarCsvQlikview", False),
                ("idZeSeller", False),
            ):
                self.js_set_checkbox_by_name(nome, marcado, force_click=True)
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
