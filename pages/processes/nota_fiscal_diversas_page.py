import re

from selenium.common.exceptions import NoAlertPresentException, TimeoutException, UnexpectedAlertPresentException
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait

from core.execution.execution_result import ExecutionResult, ExecutionStatus
from pages.common.rotina_page import RotinaPage


class NotaFiscalDiversasPage(RotinaPage):
    """PW02072C — preenche somente a tela principal da Nota Fiscal Diversas."""

    FRAME_ROTINA = 1

    @staticmethod
    def interpretar_alerta_de_emissao(alerta: str) -> ExecutionResult:
        """Converte a confirmação nativa do Promax em retorno do worker.

        A emissão só é considerada concluída quando o alerta informa tanto a
        nota (número/série) quanto o mapa. O texto original fica no log do
        Selenium; o worker recebe campos estáveis em ``metadata``.
        """
        texto = " ".join(str(alerta or "").split())
        nota = re.search(r"\bNF\s*:\s*(\d+)\s*/\s*(\d+)\b", texto, flags=re.IGNORECASE)
        mapa = re.search(r"\bMapa\s*:\s*(\d+)\b", texto, flags=re.IGNORECASE)
        if not nota or not mapa:
            return ExecutionResult(
                status=ExecutionStatus.BUSINESS_FAILURE,
                message="Emissão não confirmada pelo Promax.",
                metadata={"alerta": texto},
            )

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

    def _aguardar_campo(self, nome: str, timeout: int = 30) -> None:
        self.entrar_frame_rotina_blindado(self.FRAME_ROTINA, timeout=timeout)
        WebDriverWait(self.driver, timeout).until(EC.presence_of_element_located((By.NAME, nome)))

    def _preencher_e_recarregar(self, campo: str, valor: str, gatilho: str, aguardar: str) -> None:
        self._aguardar_campo(campo)
        resultado = self.driver.execute_script(
            "var el=document.getElementsByName(arguments[0])[0];"
            "if(!el) return {ok:false,error:'campo-ausente'};"
            "el.value=arguments[1];"
            "if(typeof window[arguments[2]] !== 'function') return {ok:false,error:'gatilho-ausente'};"
            "window[arguments[2]](); return {ok:true};",
            campo,
            str(valor),
            gatilho,
        )
        if not resultado or not resultado.get("ok"):
            raise RuntimeError(f"Falha ao carregar {campo}: {resultado}")
        self.switch_to_default_content()
        self._aguardar_campo(aguardar)

    def preencher_teste(self) -> None:
        """Carrega Operação 9, Normal, Cliente 3007 e Perfil Segmentado.

        Não abre Mercadorias/Totais e não aciona Emitir Nota.
        """
        self._preencher_e_recarregar("codOperacao", "9", "CarregaOperacao", "cdFinalidadeEmissao")
        self._preencher_e_recarregar("cdFinalidadeEmissao", "1", "CarregaFinalidade", "codCliente")
        self._preencher_e_recarregar("codCliente", "3007", "CarregaCliente", "grPerfilVenda")

        # A primeira seleção exibe o aviso de setor sem grade e volta ao perfil
        # padrão. Depois de aceitar o modal, a tela permite reaplicar Segmentada.
        try:
            self._preencher_e_recarregar("grPerfilVenda", "05", "GruHomologada", "grPerfilVenda")
        except UnexpectedAlertPresentException:
            try:
                alerta = self.driver.switch_to.alert
                self.logger.warning("Aviso esperado ao selecionar Segmentada: %s", alerta.text)
                alerta.accept()
            except NoAlertPresentException:
                pass
            self.switch_to_default_content()
            self._preencher_e_recarregar("grPerfilVenda", "05", "GruHomologada", "grPerfilVenda")

        self._aguardar_campo("grPerfilVenda")
        valores = self.driver.execute_script(
            "return {operacao:document.all.codOperacao.value,"
            "finalidade:document.all.cdFinalidadeEmissao.value,"
            "cliente:document.all.codCliente.value,"
            "homologado:document.all.grPerfilVenda.value};"
        )
        esperado = {"operacao": "9", "finalidade": "1", "cliente": "3007", "homologado": "05"}
        if valores != esperado:
            raise RuntimeError(f"Tela carregada com valores diferentes: {valores}")

        botao_mercadorias = self.find_element((By.NAME, "BotMercadorias"))
        self.js_click_ie(botao_mercadorias)
