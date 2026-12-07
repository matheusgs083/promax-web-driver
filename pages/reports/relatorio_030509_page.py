from selenium.common.exceptions import TimeoutException, UnexpectedAlertPresentException
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait

from pages.common.rotina_page import RotinaPage


class Relatorio030509Page(RotinaPage):
    """03.05.09 (PW02160R) — Preço Médio."""

    FRAME_ROTINA = 1

    def gerar_relatorio(
        self,
        *,
        unidade=None,
        periodo_inicial,
        periodo_final,
        acao="BotVisualizar",
        clicar_csv_apos_visualizar=True,
        timeout_csv=360,
        nome_arquivo="03.05.09.csv",
    ):
        if unidade is None or isinstance(unidade, list):
            return self.loop_unidades(
                nome_arquivo=nome_arquivo,
                unidades_alvo=unidade if isinstance(unidade, list) else None,
                fn_execucao_unica=lambda codigo, arquivo: self.gerar_relatorio(
                    unidade=codigo,
                    periodo_inicial=periodo_inicial,
                    periodo_final=periodo_final,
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
            self.logger.warning("Formulario 03.05.09 demorou a renderizar.")
        try:
            self.js_set_select_by_name("opcaoRel", "01")
            self.driver.execute_script("if (typeof Habilita === 'function') Habilita();")
            for nome, valor in (
                ("periodoInicial", periodo_inicial), ("periodoFinal", periodo_final),
                ("campo1Inicial", "0"), ("campo1Final", "99999"),
                ("tipoMarcaInicial", "0"), ("tipoMarcaFinal", "99"),
                ("embalagemInicial", "0"), ("embalagemFinal", "999"),
                ("produtoInicial", "0"), ("produtoFinal", "9999999"),
                ("cdVisao", ""),
            ):
                self.js_set_input_by_name(nome, valor)
            self.js_set_radio_by_name("fatorConversao", "C")
            self.js_set_radio_by_name("tpConsolidacao", "1")
            for nome, marcado in (("consideraCarreto", True), ("quebraPagina", False), ("totalizaEmbalagem", False), ("consolidaProduto", False)):
                self.js_set_checkbox_by_name(nome, marcado, force_click=True)
            botao = self.find_element((By.NAME, acao))
            self.js_click_ie(botao)
        except UnexpectedAlertPresentException:
            self.lidar_com_alertas()
            raise
        self.switch_to_default_content()
        if acao == "BotVisualizar" and clicar_csv_apos_visualizar:
            return self._fluxo_exportar_csv(timeout_csv=timeout_csv, nome_arquivo=nome_arquivo, timeout_botao=timeout_csv)
        return True
