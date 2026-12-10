import os
import dotenv
from calendar import monthrange
from datetime import date, datetime, timedelta
from pathlib import Path
import pandas as pd

from core.config.report_group_loader import (
    load_report_groups,
    select_report_group,
)
from core.execution.entrypoint_helpers import (
    encerrar_driver,
    executar_tarefa_com_retry as executar_tarefa_com_retry_base,
    iniciar_sessao_padrao,
)
from core.execution.execution_result import ExecutionResult, ExecutionStatus
from core.observability.logger import get_logger
from core.config.project_paths import DATA_DIR, LOGS_DIR
from core.files.nomes_relatorios import nome_arquivo_0512
from core.services.publication_service import PublicationPlan
from core.observability.relatorio_execucao import tracker
from core.services.report_orchestration_service import ReportOrchestrationService, RoutineTask
from core.services.report_post_processing_service import encontrar_primeira_planilha_excel
from core.config.settings import get_settings
from promax_http.integracao import (
    PedidoArquivoDvs,
    PedidoRelatorio,
    PedidoRelatorioPdf,
    PedidoRelatorioPh,
    SessaoHttp,
    gerar_arquivo_dvs_http,
    gerar_pdf_http,
    gerar_relatorio_http,
    gerar_relatorio_ph_http,
    rotinas_em_http,
)
from promax_http.receitas import (
    OPCAO_PDF_030206,
    PREFIXO_DVS_1706,
    PASSOS_150501,
    campos_020220,
    campos_020304,
    campos_020502,
    campos_020502_app_estoque,
    campos_021103,
    campos_030509,
    campos_030519,
    campos_031805,
    periodo_031805_mes_atual,
    campos_030224,
    campos_030206,
    campos_030111,
    campos_030237,
    campos_031120,
    campos_031129,
    campos_031702,
    campos_0512,
    campos_0513,
    campos_030805,
    campos_120601,
    campos_120606,
    campos_120616,
    campos_140501,
    campos_140506,
    campos_150501,
    campos_1706,
    nome_dvs_030805,
    pedido_csv_0105070402,
    pedido_csv_03114902,
)

from pages.reports.relatorio_030224_page import Relatorio030224Page
from pages.reports.relatorio_030237_page import Relatorio030237Page
from pages.reports.relatorio_030805_page import Relatorio030805Page
from pages.reports.relatorio_120601_page import Relatorio120601Page
from pages.reports.relatorio_0513_page import Relatorio0513Page
from pages.reports.relatorio_120616_page import Relatorio120616Page
from pages.reports.relatorio_0512_page import Relatorio0512Page
from pages.reports.relatorio_150501_page import Relatorio150501Page
from pages.reports.relatorio_020220_page import Relatorio020220Page
from pages.reports.relatorio_020502_page import Relatorio020502Page
from pages.reports.relatorio_021103_page import Relatorio021103Page
from pages.reports.relatorio_030509_page import Relatorio030509Page
from pages.reports.relatorio_030519_page import Relatorio030519Page
from pages.reports.relatorio_031805_page import Relatorio031805Page
from pages.reports.relatorio_140506_page import Relatorio140506Page
from pages.reports.relatorio_140501_page import Relatorio140501Page
from pages.reports.relatorio_120606_page import Relatorio120606Page
from pages.reports.relatorio_030206_page import Relatorio030206Page
from pages.reports.relatorio_0105070402_page import Relatorio0105070402Page
from pages.reports.relatorio_030111_page import Relatorio030111Page
from pages.reports.relatorio_031702_page import Relatorio031702Page
from pages.reports.relatorio_020304_page import Relatorio020304Page
from pages.reports.relatorio_031120_page import Relatorio031120Page
from pages.reports.relatorio_031129_page import Relatorio031129Page
from pages.reports.relatorio_03114902_page import Relatorio03114902Page
from pages.reports.relatorio_1706_page import Relatorio1706Page

dotenv.load_dotenv()
logger = get_logger("MAIN_PROMAX")


def _resultado_sem_conteudo(resultado) -> bool:
    """Indica que a rotina não tinha dados, sem confundir esse caso com erro de negócio."""
    if not isinstance(resultado, ExecutionResult):
        return False
    if (resultado.metadata or {}).get("sem_conteudo"):
        return True
    return (
        resultado.status is ExecutionStatus.BUSINESS_FAILURE
        and not resultado.should_retry
        and "relatorio sem conteudo" in str(resultado.message or "").lower()
    )


def _resultado_aceito(resultado) -> bool:
    return (
        resultado is True
        or (isinstance(resultado, tuple) and bool(resultado[0]))
        or _resultado_sem_conteudo(resultado)
    )

settings = get_settings()

driver = None
menu_page = None

hoje = datetime.now()
ontem = hoje - timedelta(days=1)
data_anterior = pd.Timestamp.now() - pd.offsets.BusinessDay(1)
ultimo_dia_util = data_anterior.strftime("%d-%m-%Y")

ano_atual = hoje.strftime("%Y")
mes_atual = hoje.strftime("%m")
mes_ano_atual = hoje.strftime("%m/%Y")
data_hoje_arquivo = hoje.strftime("%d-%m-%Y")
data_ontem_formatada = ontem.strftime("%d/%m/%Y")
data_hoje_formatada = hoje.strftime("%d/%m/%Y")
data_30_dias_atras_formatada = (hoje - timedelta(days=30)).strftime("%d/%m/%Y")
data_duas_semanas_atras_formatada = (hoje - timedelta(days=14)).strftime("%d/%m/%Y")
primeiro_dia_mes_atual = hoje.replace(day=1).strftime("%d/%m/%Y")
primeiro_dia_mes_atual_traco = hoje.replace(day=1).strftime("%d-%m-%Y")
ultimo_dia_util_mes_atual = data_anterior.strftime("%d/%m/%Y")

ultimo_dia_mes_passado_dt = hoje.replace(day=1) - timedelta(days=1)
primeiro_dia_mes_passado = ultimo_dia_mes_passado_dt.replace(day=1).strftime("%d/%m/%Y")
ultimo_dia_mes_passado = ultimo_dia_mes_passado_dt.strftime("%d/%m/%Y")
ano_mes_passado = ultimo_dia_mes_passado_dt.strftime("%Y")
mes_passado = ultimo_dia_mes_passado_dt.strftime("%m")
mes_ano_passado = ultimo_dia_mes_passado_dt.strftime("%m/%Y")

ultimo_dia_mes_retrasado_dt = ultimo_dia_mes_passado_dt.replace(day=1) - timedelta(days=1)
primeiro_dia_mes_retrasado = ultimo_dia_mes_retrasado_dt.replace(day=1).strftime("%d/%m/%Y")




def _datas_periodo(inicio: date, fim: date):
    atual = inicio
    while atual <= fim:
        yield atual
        atual += timedelta(days=1)


def _dias_uteis_periodo(inicio: date, fim: date):
    for atual in _datas_periodo(inicio, fim):
        if atual.weekday() < 5:
            yield atual


def _ultimo_dia_util(ref: date) -> date:
    atual = ref - timedelta(days=1)
    while atual.weekday() >= 5:
        atual -= timedelta(days=1)
    return atual


def _data_entrega_anterior_liga(ref: date) -> date:
    # A Liga consulta a entrega anterior: segunda busca sabado;
    # nos demais dias, busca o dia imediatamente anterior.
    dias_voltar = 2 if ref.weekday() == 0 else 1
    return ref - timedelta(days=dias_voltar)

def iniciar_sessao():
    global driver, menu_page
    encerrar_driver(driver)
    driver = None
    menu_page = None

    logger.info(">>> Iniciando nova sessão (Browser + Login)...")
    driver, menu_page = iniciar_sessao_padrao(logger, settings, settings.unidade_relatorios)
    return driver, menu_page


def executar_tarefa_com_retry(nome_tarefa, funcao_logica, tentativas=3, espera_segundos=3):
    global driver, menu_page
    return executar_tarefa_com_retry_base(
        nome_tarefa,
        funcao_logica,
        logger=logger,
        iniciar_sessao=iniciar_sessao,
        tentativas=tentativas,
        espera_segundos=espera_segundos,
    )


def encerrar_sessao():
    global driver, menu_page
    encerrar_driver(driver)
    driver = None
    menu_page = None


def _parse_iso_date(value, *, field_name):
    if not value:
        return None
    try:
        return date.fromisoformat(str(value))
    except ValueError as exc:
        raise ValueError(f"{field_name} deve usar o formato YYYY-MM-DD.") from exc


def _normalize_list(values):
    normalized = []
    for value in values or []:
        for item in str(value).replace(";", ",").split(","):
            cleaned = item.strip()
            if cleaned and cleaned not in normalized:
                normalized.append(cleaned)
    return normalized


LIGA_UNIDADE_NOMES = {
    "0640001": "SOUSA",
    "0640002": "ITAPORANGA",
    "2210003": "PATOS",
    "2210004": "SUME",
    "3480005": "GUARABIRA",
    "3610006": "BRUMADO",
    "3610007": "BARRA",
    "3610008": "CACULE",
}

LIGA_MESES_ABREV = {
    1: "JAN",
    2: "FEV",
    3: "MAR",
    4: "ABR",
    5: "MAI",
    6: "JUN",
    7: "JUL",
    8: "AGO",
    9: "SET",
    10: "OUT",
    11: "NOV",
    12: "DEZ",
}


def _liga_nome_unidade(codigo_unidade) -> str:
    codigo = str(codigo_unidade or "").strip()
    return LIGA_UNIDADE_NOMES.get(codigo, codigo or "UNIDADE")


def _liga_mes_abrev(ref: date | None = None) -> str:
    data_ref = ref or hoje.date()
    return LIGA_MESES_ABREV[data_ref.month]


def _liga_nome_mensal(rotina: str, codigo_unidade, ref: date | None = None) -> str:
    return f"{rotina}_{_liga_nome_unidade(codigo_unidade)}_{_liga_mes_abrev(ref)}.csv"


# 17.06: o Promax grava um .inf que ja e o CSV do BI. A higienizacao e so trocar
# a extensao e salvar como <UNIDADE>_<MES>.csv na pasta que o Power BI le.
SUBPASTA_1706_MES = os.path.join("17.06", "17.06 - BI - MES")


def _nome_1706_mes(codigo_unidade, data_inicial: str) -> str:
    """data_inicial dd/mm/aaaa -> PATOS_DEZ.csv"""
    mes = int(str(data_inicial)[3:5])
    return f"{_liga_nome_unidade(codigo_unidade)}_{LIGA_MESES_ABREV[mes]}.csv"


def _liga_nome_diario(codigo_unidade, data_ref: date) -> str:
    return f"{_liga_nome_unidade(codigo_unidade)}_{data_ref.strftime('%d_%m')}.csv"


def _primeira_unidade_geo(unidades_alvo):
    unidades = _normalize_list(unidades_alvo)
    return unidades[0] if unidades else "0640001"


def main(
    *,
    profile="fluxo_caixa",
    date_start=None,
    date_end=None,
    units=None,
    routines=None,
    publish=True,
    job_id="",
    download_workers=5,
    use_api_dates=True,
):
    if str(profile or "").strip().lower() == "botzapfechamento":
        from entrypoints.reports.relatorios_fechamento import main as fechamento_main

        logger.warning(
            "Perfil botzapfechamento recebido no entrypoint normal; "
            "redirecionando para o entrypoint de fechamento."
        )
        return fechamento_main(
            units=units,
            routines=routines,
            publish=publish,
            job_id=job_id,
            download_workers=download_workers,
        )

    logger.info("=== INICIANDO ROBÔ PROMAX (COM AUTO-RECOVERY) ===")
    requested_units = _normalize_list(units)
    requested_routines = _normalize_list(routines)
    requested_start = _parse_iso_date(date_start, field_name="data-inicial") if use_api_dates else None
    requested_end = _parse_iso_date(date_end, field_name="data-final") if use_api_dates else None
    if requested_start and requested_end and requested_start > requested_end:
        raise ValueError("data-inicial nao pode ser posterior a data-final.")
    if int(download_workers) < 1 or int(download_workers) > 8:
        raise ValueError("download-workers deve estar entre 1 e 8.")

    groups = load_report_groups()
    report_group, selected_routines = select_report_group(
        groups,
        profile or "fluxo_caixa",
        requested_routines,
    )
    report_start_text = requested_start.strftime("%d/%m/%Y") if requested_start else None
    report_end_text = requested_end.strftime("%d/%m/%Y") if requested_end else None
    logger.info(
        "Grupo de relatorios selecionado: %s (%s)",
        report_group.name,
        report_group.key,
    )
    is_liga_fechamento = report_group.key == "liga_entrega_fechamento"
    is_liga_entrega = report_group.key in {"liga_entrega", "liga_entrega_fechamento"}
    liga_030805_base_start = requested_start or hoje.date()
    liga_030805_base_end = requested_end or liga_030805_base_start
    liga_030805_datas_entrega = []
    if is_liga_entrega:
        for data_base in _datas_periodo(liga_030805_base_start, liga_030805_base_end):
            data_entrega = _data_entrega_anterior_liga(data_base)
            if data_entrega not in liga_030805_datas_entrega:
                liga_030805_datas_entrega.append(data_entrega)
        logger.info(
            "Liga Entrega 030805: periodo base %s a %s convertido para data(s) anterior(es) de entrega: %s",
            liga_030805_base_start,
            liga_030805_base_end,
            liga_030805_datas_entrega,
        )
    if requested_start or requested_end:
        logger.info(
            "Periodo recebido pelo job: %s a %s. "
            "Os filtros informados substituirao as datas padrao das rotinas.",
            requested_start.isoformat() if requested_start else "-",
            requested_end.isoformat() if requested_end else "-",
        )
    elif not use_api_dates and (date_start or date_end):
        logger.info(
            "Datas externas ignoradas no modo local. Rotinas usarao suas datas padrao."
        )
    if job_id:
        logger.info("Job Promax controlado pelo bot_api: %s", job_id)

    # Os dados da Liga do dia corrente ainda podem estar incompletos. Sem um
    # intervalo informado pelo job, todos os relatórios devem fechar em ontem.
    # No fechamento, isso também mantém a referência no último mês encerrado.
    liga_mes_referencia = requested_end or requested_start or (
        hoje.date().replace(day=1) - timedelta(days=1)
        if is_liga_fechamento
        else hoje.date() - timedelta(days=1)
    )

    def periodo_mensal_liga():
        """Resolve o período mensal dos relatórios da Liga.

        Uma competência já encerrada nunca pode ser publicada parcialmente.
        Uma agenda antiga pode carregar, por exemplo, ``01/10`` a ``20/10``
        e ser executada somente no início de novembro; nesse caso a 03.02.24
        precisa baixar todo outubro, não perpetuar o corte do dia 20. O mês
        corrente permanece incremental para não antecipar dados futuros.
        """
        competencia_encerrada = bool(
            requested_start
            and requested_end
            and requested_start.year == requested_end.year
            and requested_start.month == requested_end.month
            and requested_end < hoje.date().replace(day=1)
        )
        if is_liga_fechamento or competencia_encerrada:
            referencia = requested_end or requested_start or liga_mes_referencia
            inicio = referencia.replace(day=1)
            fim = referencia.replace(day=monthrange(referencia.year, referencia.month)[1])
            return inicio.strftime("%d/%m/%Y"), fim.strftime("%d/%m/%Y")
        if requested_start and requested_end:
            return report_start_text, report_end_text
        referencia = requested_end or requested_start or liga_mes_referencia
        inicio = requested_start or referencia.replace(day=1)
        fim = requested_end or referencia
        return inicio.strftime("%d/%m/%Y"), fim.strftime("%d/%m/%Y")

    def periodo_atual_03114902():
        """Mantém a rotina operacional no mês que está em andamento."""
        if requested_start and requested_end:
            return report_start_text, report_end_text
        referencia = requested_end or requested_start or liga_mes_referencia
        return (
            referencia.replace(day=1).strftime("%d/%m/%Y"),
            referencia.strftime("%d/%m/%Y"),
        )

    def _unidades_liga_relatorio(page, unidades_alvo=None, *, bloqueadas=None, rotina="Liga"):
        unidades_solicitadas = _normalize_list(unidades_alvo)
        unidades_disponiveis = [str(item.get("valor") or "").strip() for item in page.listar_unidades()]
        unidades_disponiveis = [item for item in unidades_disponiveis if item]
        if unidades_solicitadas and unidades_disponiveis:
            unidades = [unit for unit in unidades_solicitadas if unit in unidades_disponiveis]
            ignoradas = [unit for unit in unidades_solicitadas if unit not in unidades_disponiveis]
            if ignoradas:
                logger.info("%s: ignorando unidade(s) ausente(s) no combo da rotina: %s", rotina, ignoradas)
            if not unidades:
                unidades = unidades_disponiveis
                logger.info("%s: nenhuma unidade solicitada existe no combo; usando unidade(s) disponivel(is): %s", rotina, unidades)
        else:
            unidades = unidades_disponiveis or unidades_solicitadas
        if not unidades:
            unidades = list(LIGA_UNIDADE_NOMES)
            logger.info("%s: usando unidades padrao da Liga Entrega: %s", rotina, unidades)

        bloqueadas = {str(unit) for unit in (bloqueadas or [])}
        bloqueadas_presentes = [unit for unit in unidades if str(unit) in bloqueadas]
        if bloqueadas_presentes:
            logger.info("%s: ignorando unidade(s) sem permissao no Promax: %s", rotina, bloqueadas_presentes)
            unidades = [unit for unit in unidades if str(unit) not in bloqueadas]
        return unidades

    def tarefa_0513(unidades_alvo=None):
        janela = menu_page.acessar_rotina("0513")
        page = Relatorio0513Page(janela.driver, janela.handle_menu)
        resultado = page.gerar_relatorio(
            unidade=unidades_alvo,
            opcao_rel="12",
            volume_fin="F",
            tp_equipe="A",
            mes_ano_inicial=mes_ano_atual,
            mes_ano_final=mes_ano_atual,
            quantos_clientes="99999",
            nome_arquivo=f"{primeiro_dia_mes_atual_traco} (nUnidade) nomeUnidade0513",
        )
        page.fechar_e_voltar()
        return resultado

    def tarefa_120616(unidades_alvo=None):
        janela = menu_page.acessar_rotina("120616")
        page = Relatorio120616Page(janela.driver, janela.handle_menu)
        resultado = page.gerar_relatorio(
            unidade=unidades_alvo,
            opcao_rel="3",
            mes_ano=mes_ano_atual,
            nome_arquivo=f"{primeiro_dia_mes_atual_traco} (nUnidade) 120616_nomeUnidade120616",
        )
        page.fechar_e_voltar()
        return resultado

    def tarefa_120601(unidades_alvo=None):
        janela = menu_page.acessar_rotina("120601")
        page = Relatorio120601Page(janela.driver, janela.handle_menu)
        resultado = page.gerar_relatorio(
            unidade=unidades_alvo,
            opcao_rel="01",
            id_notas_tit_nao_atu=False,
            ini_vencimento=report_start_text or primeiro_dia_mes_passado,
            fim_vencimento=report_end_text or data_ontem_formatada,
            ini_especie=4,
            fim_especie=4,
            nome_arquivo=f"{primeiro_dia_mes_atual_traco} 120601_nomeUnidade120601",
        )
        page.fechar_e_voltar()
        return resultado

    def tarefa_0512(unidades_alvo=None):
        janela = menu_page.acessar_rotina("0512")
        page = Relatorio0512Page(janela.driver, janela.handle_menu)
        resultado = page.gerar_relatorio(
            unidade=unidades_alvo,
            opcao_rel="11",
            ano=ano_atual,
            id_converte_hecto=True,
            nome_arquivo=nome_arquivo_0512(ano_atual),
        )
        page.fechar_e_voltar()
        return resultado

    def tarefa_150501(unidades_alvo=None):
        janela = menu_page.acessar_rotina("150501")
        page = Relatorio150501Page(janela.driver, janela.handle_menu)
        page.subpasta_download = "150501"
        resultado = page.gerar_relatorio(
            unidade=unidades_alvo,
            visao="02",
            periodo="M",
            mes_ano=mes_ano_atual,
            totaliza_periodo=True,
            nome_arquivo=f"{ano_atual}-{mes_atual} nomeUnidade150501",
        )
        page.fechar_e_voltar()
        return resultado

    def tarefa_030237(unidades_alvo=None):
        janela = menu_page.acessar_rotina("030237")
        page = Relatorio030237Page(janela.driver, janela.handle_menu)
        page.subpasta_download = "03.02.37 - Entregas" if is_liga_entrega else "030237"
        if is_liga_entrega:
            inicio_liga, fim_liga = periodo_mensal_liga()
            resultados = []
            unidades = _unidades_liga_relatorio(page, unidades_alvo, rotina="030237 Liga Entrega")
            for unidade_alvo in unidades or [None]:
                resultados.append(page.gerar_relatorio(
                    unidade=unidade_alvo,
                    quebra1="25",
                    quebra2="36",
                    quebra3="37",
                    itens="s",  # itens trazem produto/qtde para a ocupacao por peso
                    data_inicial=inicio_liga,
                    data_final=fim_liga,
                    nome_arquivo=_liga_nome_mensal("03.02.37", unidade_alvo, liga_mes_referencia),
                ))
            page.fechar_e_voltar()
            falhas = [resultado for resultado in resultados if not _resultado_aceito(resultado)]
            if falhas:
                return False, f"Falha em uma ou mais unidades da 030237 Liga Entrega: {falhas}"
            return True, f"030237 Liga Entrega gerada para {len(resultados)} unidade(s)."

        resultado = page.gerar_relatorio(
            unidade=unidades_alvo,
            quebra1="14",
            quebra2="12",
            quebra3="16",
            data_inicial=report_start_text or primeiro_dia_mes_atual,
            data_final=report_end_text or data_ontem_formatada,
            nome_arquivo=f"{mes_atual}-{ano_atual} nomeUnidade030237",
        )
        page.fechar_e_voltar()
        return resultado

    def tarefa_030237_Giro(unidades_alvo=None):
        janela = menu_page.acessar_rotina("030237")
        page = Relatorio030237Page(janela.driver, janela.handle_menu)
        # Mantém os parâmetros do Giro, mas a carga é consumida pelo Bot Zap.
        page.subpasta_download = "030237 bot" if report_group.key == "bot_zap" else "030237 Giro"
        page.tracker_name = "Rotina 030237 com itens"
        resultado = page.gerar_relatorio(
            unidade=unidades_alvo,
            quebra1="14",
            itens="s",
            data_inicial=report_start_text or primeiro_dia_mes_atual,
            data_final=report_end_text or data_hoje_formatada,
            nome_arquivo=f"{mes_atual}-{ano_atual} nomeUnidade030237",
        )
        page.fechar_e_voltar()
        return resultado
    
    def tarefa_030237_estoque(unidades_alvo=None):
        janela = menu_page.acessar_rotina("030237")
        page = Relatorio030237Page(janela.driver, janela.handle_menu)
        page.subpasta_download = "030237 Estoque"
        page.tracker_name = "Rotina 030237 Estoque"
        resultado = page.gerar_relatorio(
            unidade=unidades_alvo,
            quebra1="14",
            quebra2="16",
            itens="s",
            data_inicial=report_start_text or primeiro_dia_mes_passado,
            data_final=report_end_text or data_hoje_formatada,
            nome_arquivo=f"03,02,37_nomeUnidade030237estoque",
        )
        page.fechar_e_voltar()
        return resultado

    def tarefa_030237_entrada(unidades_alvo=None):
        janela = menu_page.acessar_rotina("030237")
        page = Relatorio030237Page(janela.driver, janela.handle_menu)
        page.subpasta_download = "030237 Entrada"
        page.tracker_name = "Rotina 030237 Entrada"
        resultado = page.gerar_relatorio(
            unidade=unidades_alvo,
            quebra1="14",
            quebra2="12",
            quebra3="39",
            tipo_nota="NE",
            quebra1_inicial="251",
            quebra1_final="314",
            quebra2_inicial="1",
            quebra2_final="2",
            itens="s",
            lista_nota_compra=True,
            data_inicial=report_start_text or "28/08/2026",
            data_final=report_end_text or data_hoje_formatada,
            nome_arquivo=f"{mes_atual}-{ano_atual} nomeUnidade030237",
        )
        page.fechar_e_voltar()
        return resultado

    def tarefa_020220_Auditool(unidades_alvo=None):
        janela = menu_page.acessar_rotina("020220")
        page = Relatorio020220Page(janela.driver, janela.handle_menu)
        page.subpasta_download = "020220 Auditool"
        page.tracker_name = "Rotina 020220 Auditool"
        resultado = page.gerar_relatorio(
            unidade=unidades_alvo,
            opcao_rel="01",
            mercadoria_todos=False,
            mercadoria_garrafeira=True,
            mercadoria_vasilhame=True,
            mercadoria_sopi_visa=True,
            exibe_inf_documentos=True,
            selecao_comodatos="P",
            nome_arquivo="020220 Auditool - nomeUnidade020220",
        )
        page.fechar_e_voltar()
        return resultado

    def tarefa_020220_Giro(unidades_alvo=None):
        janela = menu_page.acessar_rotina("020220")
        page = Relatorio020220Page(janela.driver, janela.handle_menu)
        page.subpasta_download = "020220 Giro"
        page.tracker_name = "Rotina 020220 Giro"
        resultado = page.gerar_relatorio(
            unidade=unidades_alvo,
            opcao_rel="01",
            mercadoria_todos=False,
            mercadoria_garrafeira=True,
            mercadoria_sopi_visa=True,
            selecao_comodatos="T",
            nome_arquivo="02,02,20_nUnidade",
        )
        page.fechar_e_voltar()
        return resultado

    def tarefa_020220_Recolhas(unidades_alvo=None):
        janela = menu_page.acessar_rotina("020220")
        page = Relatorio020220Page(janela.driver, janela.handle_menu)
        page.subpasta_download = "020220 Recolhas"
        page.tracker_name = "Rotina 020220 Recolhas"
        resultado = page.gerar_relatorio(
            unidade=unidades_alvo,
            opcao_rel="01",
            mercadoria_todos=False,
            mercadoria_garrafeira=True,
            mercadoria_vasilhame=True,
            selecao_comodatos="T",
            nome_arquivo="020220 Recolhas - nomeUnidade020220",
        )
        page.fechar_e_voltar()
        return resultado
    

    # --- Versoes HTTP (sem navegador), ligadas por PROMAX_HTTP_GRUPOS ---
    # Entra na mesma unidade que o login do Edge (PROMAX_REPORT_UNIT).
    sessao_http = SessaoHttp(
        settings=settings,
        logger=logger,
        pasta_rastro=LOGS_DIR / "promax_http",
        unidade_login=settings.unidade_relatorios,
    )

    def _gerar_http(pedido, unidades_alvo):
        return gerar_relatorio_http(
            sessao_http,
            pedido,
            unidades_alvo=unidades_alvo,
            pasta_base=Path(settings.download_dir),
            tracker=tracker,
            logger=logger,
        )

    def _gerar_ph_http(pedido):
        return gerar_relatorio_ph_http(
            sessao_http,
            pedido,
            pasta_base=Path(settings.download_dir),
            tracker=tracker,
            logger=logger,
        )

    def tarefa_012012_bot_http(unidades_alvo=None):
        return _gerar_http(
            PedidoRelatorio(
                rotina="012012",
                tracker_name="Rotina 012012 Bot",
                subpasta="012012 bot",
                nome_arquivo="012012_relatorio_400.csv",
                campos={"codRelatorio": "400", "opcaoOrdenacao": "01"},
                opcao_visualizar="1",
                opcao_exportar="2",  # Salvar, nao Gerar CSV.
                download_em_serie=True,  # O Promax reutiliza o nome .inf.
            ),
            unidades_alvo,
        )

    def _tarefa_0120_colaboradores_bot_http(
        *,
        rotina: str,
        tracker_name: str,
        subpasta: str,
        nome_arquivo: str,
        unidades_alvo=None,
    ):
        """Baixa o cadastro de colaboradores ordenado por matrícula."""
        return _gerar_http(
            PedidoRelatorio(
                rotina=rotina,
                tracker_name=tracker_name,
                subpasta=subpasta,
                nome_arquivo=nome_arquivo,
                # As duas rotinas só exigem a classificação; "2" é Numérica.
                campos={"opcaoRel": "2"},
            ),
            unidades_alvo,
        )

    def tarefa_01200147_motoristas_bot_http(unidades_alvo=None):
        return _tarefa_0120_colaboradores_bot_http(
            rotina="01200147",
            tracker_name="Rotina 01200147 Motoristas",
            subpasta="01200147 bot",
            nome_arquivo="01200147_motoristas.csv",
            unidades_alvo=unidades_alvo,
        )

    def tarefa_01200148_ajudantes_bot_http(unidades_alvo=None):
        return _tarefa_0120_colaboradores_bot_http(
            rotina="01200148",
            tracker_name="Rotina 01200148 Ajudantes",
            subpasta="01200148 bot",
            nome_arquivo="01200148_ajudantes.csv",
            unidades_alvo=unidades_alvo,
        )

    def tarefa_0105070402_bot_http(unidades_alvo=None):
        # Como no Edge: uma geracao so, na unidade da sessao (o relatorio nao e por unidade).
        return _gerar_ph_http(
            PedidoRelatorioPh(
                rotina="0105070402",
                tracker_name="Rotina 0105070402 Bot",
                subpasta="0105070402 bot",
                nome_arquivo="0105070402 bot - dClientes.csv",
                csv=pedido_csv_0105070402(),
                marca_tela="btnGerarCSV",
            )
        )

    def _pedido_03114902_liga(unidade, tracker_name, subpasta, periodo):
        inicio_mensal, fim_mensal = periodo
        return PedidoRelatorioPh(
            rotina="03114902",
            tracker_name=tracker_name,
            subpasta=subpasta,
            nome_arquivo=_liga_nome_mensal("03.11.49.02", unidade, liga_mes_referencia),
            csv=pedido_csv_03114902(
                classificacao="Mapa",
                tipo_mapa_rota=True,
                tipo_mapa_as=True,
                todas_operacoes=True,
                mapas_roteirizados=True,
                data_inicial=inicio_mensal,
                data_final=fim_mensal,
                roadshow_inicial="0",
                roadshow_final="99",
                transportadora_inicial="0",
                transportadora_final="999999",
                armazem="01 - ARMAZEM CENTRAL",
                csv_geo=False,
            ),
            marca_tela="botGerarCSV",
            unidade=unidade,
        )

    def _gerar_03114902_liga_http(unidades_alvo, tracker_name, subpasta, periodo, rotulo):
        unidades = _normalize_list(unidades_alvo) or list(LIGA_UNIDADE_NOMES)
        resultados = [
            _gerar_ph_http(_pedido_03114902_liga(unidade, tracker_name, subpasta, periodo))
            for unidade in unidades
        ]
        falhas = [r for r in resultados if r.status is not ExecutionStatus.SUCCESS]
        if falhas:
            return False, f"Falha em uma ou mais unidades da {rotulo}: {[r.message for r in falhas]}"
        return True, f"{rotulo} gerada para {len(resultados)} unidade(s)."

    def tarefa_03114902_bot_http(unidades_alvo=None):
        if is_liga_entrega:
            periodo = periodo_mensal_liga() if is_liga_fechamento else periodo_atual_03114902()
            return _gerar_03114902_liga_http(
                unidades_alvo, "Rotina 03114902 Liga Entrega", "03.11.49.02", periodo, "03114902 Liga Entrega"
            )
        unidade_base = unidades_alvo[0] if isinstance(unidades_alvo, list) and unidades_alvo else unidades_alvo
        return _gerar_ph_http(
            PedidoRelatorioPh(
                rotina="03114902",
                tracker_name="Rotina 03114902 Geo Bot",
                subpasta="03114902 bot",
                nome_arquivo="03114902 bot - geo.csv",
                csv=pedido_csv_03114902(
                    classificacao="Mapa",
                    tipo_mapa_rota=True,
                    tipo_mapa_as=True,
                    todas_operacoes=True,
                    mapas_roteirizados=True,
                    data_inicial=report_start_text or data_duas_semanas_atras_formatada,
                    data_final=report_end_text or data_hoje_formatada,
                    roadshow_inicial="0",
                    roadshow_final="99",
                    transportadora_inicial="0",
                    transportadora_final="999999",
                    armazem="Todos",
                    csv_geo=True,
                ),
                marca_tela="botGerarCSV",
                unidade=unidade_base,
            )
        )

    def tarefa_03114902_mensal_liga_http(unidades_alvo=None):
        if not is_liga_fechamento:
            return False, "A 03114902 mensal deve ser executada pelo Fechamento da Liga."
        return _gerar_03114902_liga_http(
            unidades_alvo,
            "Rotina 03114902 Mensal Fechamento Liga",
            "03.11.49.02 Mensal",
            periodo_mensal_liga(),
            "03114902 mensal",
        )

    def tarefa_030206_bot_http(unidades_alvo=None):
        # PDF de boletos, uma unidade por vez, com o nome do loop_unidades (03,02,06_<codigo>.pdf).
        return gerar_pdf_http(
            sessao_http,
            PedidoRelatorioPdf(
                rotina="030206",
                tracker_name="Rotina 030206 Bot",
                subpasta="030206 bot",
                nome_arquivo="03,02,06.pdf",
                campos=campos_030206(
                    banco="237",
                    armazem="01",
                    emissao_inicial=report_start_text or primeiro_dia_mes_passado,
                    emissao_final=report_end_text or data_hoje_formatada,
                ),
                opcao=OPCAO_PDF_030206,
            ),
            unidades_alvo=unidades_alvo,
            pasta_base=Path(settings.download_dir),
            tracker=tracker,
            logger=logger,
        )

    def tarefa_120601_bot_http(unidades_alvo=None):
        return _gerar_http(
            PedidoRelatorio(
                rotina="120601",
                tracker_name="Rotina 120601 Bot",
                subpasta="120601 bot",
                nome_arquivo=f"{primeiro_dia_mes_atual_traco} 120601_nomeUnidade120601",
                campos=campos_120601(
                    opcao_rel="01",
                    notas_tit_nao_atualizados=False,
                    especie_inicial=4,
                    especie_final=4,
                ),
            ),
            unidades_alvo,
        )

    def tarefa_020220_bot_http(unidades_alvo=None):
        # Como no Edge: so a primeira unidade (Geo), com a visao 2 consolidada.
        return _gerar_http(
            PedidoRelatorio(
                rotina="020220",
                tracker_name="Rotina 020220 Bot",
                subpasta="020220 bot",
                nome_arquivo="020220 bot - nomeUnidade020220",
                campos=campos_020220(opcao_rel="01", selecao="T", cd_visao="2"),
            ),
            [_primeira_unidade_geo(unidades_alvo)],
        )

    def tarefa_030111_bot_http(unidades_alvo=None):
        return _gerar_http(
            PedidoRelatorio(
                rotina="030111",
                tracker_name="Rotina 030111 Bot",
                subpasta="030111 bot",
                nome_arquivo="030111 bot - nomeUnidade030111",
                campos=campos_030111(),
            ),
            unidades_alvo,
        )

    def tarefa_031702_bot_http(unidades_alvo=None):
        return _gerar_http(
            PedidoRelatorio(
                rotina="031702",
                tracker_name="Rotina 031702 Bot",
                subpasta="031702 bot",
                nome_arquivo="031702 bot - nomeUnidade031702",
                campos=campos_031702(
                    tipos_documento=("001", "003", "004", "005", "016", "019"),
                    toda_geografia=True,
                    documentos_faltantes=True,
                    situacao_todos=True,
                ),
            ),
            unidades_alvo,
        )

    def tarefa_020304_bot_http(unidades_alvo=None):
        return _gerar_http(
            PedidoRelatorio(
                rotina="020304",
                tracker_name="Rotina 020304 Bot",
                subpasta="020304 bot",
                nome_arquivo="020304 bot - nomeUnidade020304",
                campos=campos_020304(),
            ),
            unidades_alvo,
        )

    def tarefa_031120_bot_http(unidades_alvo=None):
        if is_liga_entrega:
            inicio_liga, fim_liga = periodo_mensal_liga()
            return _gerar_http(
                PedidoRelatorio(
                    rotina="031120",
                    tracker_name="Rotina 031120 Liga Entrega",
                    subpasta="03.11.20",
                    nome_arquivo="03.11.20",
                    campos=campos_031120(data_inicial=inicio_liga, data_final=fim_liga, cod_armazem="01"),
                    nome_por_unidade=lambda codigo: _liga_nome_mensal("03.11.20", codigo, liga_mes_referencia),
                ),
                unidades_alvo,
            )
        return _gerar_http(
            PedidoRelatorio(
                rotina="031120",
                tracker_name="Rotina 031120 Bot",
                subpasta="031120 bot",
                nome_arquivo="031120 bot - nomeUnidade031120",
                campos=campos_031120(
                    data_inicial=report_start_text or data_duas_semanas_atras_formatada,
                    data_final=report_end_text or data_hoje_formatada,
                    cod_armazem="01",
                ),
            ),
            unidades_alvo,
        )

    def _pedido_liga_mensal(rotina, prefixo, tracker_name, subpasta, campos):
        """Liga: um arquivo mensal por unidade, <prefixo>_<PATOS|SUME>_<MES>.csv."""
        return PedidoRelatorio(
            rotina=rotina,
            tracker_name=tracker_name,
            subpasta=subpasta,
            nome_arquivo=prefixo,
            campos=campos,
            nome_por_unidade=lambda codigo: _liga_nome_mensal(prefixo, codigo, liga_mes_referencia),
        )

    def _gerar_030224_liga_http(unidades_alvo, *, opcao_rel, subpasta, tracker_name, **receita):
        inicio_liga, fim_liga = periodo_mensal_liga()
        return _gerar_http(
            _pedido_liga_mensal(
                "030224", "03.02.24", tracker_name, subpasta,
                campos_030224(opcao_rel=opcao_rel, data_inicial=inicio_liga, data_final=fim_liga, **receita),
            ),
            unidades_alvo,
        )

    def tarefa_030224_resumo_liga_http(unidades_alvo=None):
        return _gerar_030224_liga_http(
            unidades_alvo, opcao_rel="03", subpasta="03.02.24/Resumo",
            tracker_name="Rotina 030224 Resumo Liga Entrega", somente_resumo=True, resumo_visao="P",
        )

    def tarefa_030224_motorista_liga_http(unidades_alvo=None):
        return _gerar_030224_liga_http(
            unidades_alvo, opcao_rel="08", subpasta="03.02.24/Motorista",
            tracker_name="Rotina 030224 Motorista Liga Entrega",
        )

    def tarefa_030224_ajudante_liga_http(unidades_alvo=None):
        return _gerar_030224_liga_http(
            unidades_alvo, opcao_rel="10", subpasta="03.02.24/Ajudante",
            tracker_name="Rotina 030224 Ajudante Liga Entrega",
        )

    def tarefa_031129_liga_http(unidades_alvo=None):
        inicio_liga, fim_liga = periodo_mensal_liga()
        return _gerar_http(
            _pedido_liga_mensal(
                "031129", "03.11.29", "Rotina 031129 Liga Entrega", "03.11.29",
                campos_031129(data_inicial=inicio_liga, data_final=fim_liga),
            ),
            unidades_alvo,
        )

    def tarefa_030237_liga_http(unidades_alvo=None):
        inicio_liga, fim_liga = periodo_mensal_liga()
        return _gerar_http(
            _pedido_liga_mensal(
                "030237", "03.02.37", "Rotina 030237", "03.02.37 - Entregas",
                campos_030237(quebra1="25", quebra2="36", quebra3="37", itens="S", data_inicial=inicio_liga, data_final=fim_liga),
            ),
            unidades_alvo,
        )

    def _gerar_dvs_http(pedido, unidades_alvo):
        return gerar_arquivo_dvs_http(
            sessao_http,
            pedido,
            unidades_alvo=unidades_alvo,
            pasta_base=Path(settings.download_dir),
            tracker=tracker,
            logger=logger,
        )

    def tarefa_030805_liga_http(unidades_alvo=None):
        # Igual ao Edge: uma geracao por data de entrega anterior e por unidade.
        dias = list(liga_030805_datas_entrega)
        if not dias:
            return False, f"Nenhuma data de entrega para a 030805 no periodo {liga_030805_base_start} a {liga_030805_base_end}"
        resultados = []
        for data_ref in dias:
            data_texto = data_ref.strftime("%d/%m/%Y")
            resultados.append(_gerar_dvs_http(
                PedidoArquivoDvs(
                    rotina="030805",
                    tracker_name="Rotina 030805 Liga Entrega",
                    subpasta="03.08.05",
                    campos_da_unidade=lambda codigo, data_texto=data_texto: campos_030805(data=data_texto),
                    nome_final_da_unidade=lambda codigo, data_ref=data_ref: _liga_nome_diario(codigo, data_ref),
                    localizar=lambda busca, codigo, instante, data_texto=data_texto: busca.por_nome(
                        nome_dvs_030805(data=data_texto, unidade=codigo), instante
                    ),
                ),
                unidades_alvo,
            ))
        falhas = [r.message for r in resultados if r.status is not ExecutionStatus.SUCCESS]
        if falhas:
            return False, f"Falha em uma ou mais datas da 030805: {falhas}"
        return True, f"030805 gerada para {len(dias)} data(s) de entrega."

    def tarefa_1706_bi_indicadores_http(unidades_alvo=None):
        if report_start_text and report_end_text:
            inicio_1706, fim_1706 = report_start_text, report_end_text
        else:
            referencia_1706 = requested_end or requested_start or (hoje.date() - timedelta(days=1))
            inicio_1706 = referencia_1706.replace(day=1).strftime("%d/%m/%Y")
            fim_1706 = referencia_1706.strftime("%d/%m/%Y")
        return _gerar_dvs_http(
            PedidoArquivoDvs(
                rotina="1706",
                tracker_name="Rotina 17.06 Indicadores BI",
                subpasta=SUBPASTA_1706_MES,
                campos_da_unidade=lambda codigo: campos_1706(
                    unidade=codigo, data_inicial=inicio_1706, data_final=fim_1706
                ),
                nome_final_da_unidade=lambda codigo: _nome_1706_mes(codigo, inicio_1706),
                localizar=lambda busca, codigo, instante: busca.por_prefixo(PREFIXO_DVS_1706[codigo], instante),
                # So as unidades com PUXADA conhecida (prefixo do arquivo no DVS).
                unidade_permitida=lambda codigo: codigo in PREFIXO_DVS_1706,
            ),
            unidades_alvo,
        )

    def tarefa_030237_estoque_http(unidades_alvo=None):
        return _gerar_http(
            PedidoRelatorio(
                rotina="030237",
                tracker_name="Rotina 030237 Estoque",
                subpasta="030237 Estoque",
                nome_arquivo="03,02,37_nomeUnidade030237estoque",
                campos=campos_030237(
                    quebra1="14",
                    quebra2="16",
                    itens="S",
                    data_inicial=report_start_text or primeiro_dia_mes_passado,
                    data_final=report_end_text or data_hoje_formatada,
                ),
            ),
            unidades_alvo,
        )

    def tarefa_020502_http(unidades_alvo=None):
        return _gerar_http(
            PedidoRelatorio(
                rotina="020502",
                tracker_name="Rotina 020502",
                subpasta="020502",
                nome_arquivo="02,05,02_nomeUnidade020502",
                campos=campos_020502(
                    opcao_rel="1",
                    listar_produtos=True,
                    listar_vasilhames_garrafeiras=False,
                    tipo_data="E",
                ),
            ),
            unidades_alvo,
        )

    def tarefa_020502_app_estoque_http(unidades_alvo=None):
        return _gerar_http(
            PedidoRelatorio(
                rotina="020502",
                tracker_name="Rotina 02.05.02 APP ESTOQUE",
                subpasta="02.05.02",
                nome_arquivo="02.05.02.csv",
                campos=campos_020502_app_estoque(data_atual=data_hoje_formatada),
            ),
            unidades_alvo,
        )

    def tarefa_030509_app_estoque_http(unidades_alvo=None):
        return _gerar_http(
            PedidoRelatorio(
                rotina="030509",
                tracker_name="Rotina 03.05.09 APP ESTOQUE",
                subpasta="03.05.09",
                nome_arquivo="03.05.09.csv",
                campos=campos_030509(
                    periodo_inicial=mes_ano_passado,
                    periodo_final=mes_ano_atual,
                ),
            ),
            unidades_alvo,
        )

    def tarefa_030519_app_estoque_http(unidades_alvo=None):
        return _gerar_http(
            PedidoRelatorio(
                rotina="030519",
                tracker_name="Rotina 03.05.19 APP ESTOQUE",
                subpasta="03.05.19",
                nome_arquivo="03.05.19.csv",
                campos=campos_030519(
                    data_inicial=data_30_dias_atras_formatada,
                    data_final=data_hoje_formatada,
                ),
            ),
            unidades_alvo,
        )

    def tarefa_021103_app_estoque_http(unidades_alvo=None):
        return _gerar_http(
            PedidoRelatorio(
                rotina="021103",
                tracker_name="Rotina 02.11.03 APP ESTOQUE",
                subpasta="02.11.03",
                nome_arquivo="02.11.03.csv",
                campos=campos_021103(),
            ),
            unidades_alvo,
        )

    def tarefa_031805_app_estoque_http(unidades_alvo=None):
        periodo = periodo_031805_mes_atual(hoje.date())
        if periodo is None:
            return ExecutionResult(
                status=ExecutionStatus.BUSINESS_FAILURE,
                message=(
                    "03.18.05 não executada: no primeiro dia do mês o intervalo "
                    "do mês atual é inválido; arquivo anterior preservado."
                ),
                retry=False,
                metadata={"preservou_arquivo_anterior": True, "motivo": "intervalo_mes_atual_invalido"},
            )
        data_inicial, data_final = periodo
        return _gerar_http(
            PedidoRelatorio(
                rotina="031805",
                tracker_name="Rotina 03.18.05 APP ESTOQUE",
                subpasta="03.18.05",
                nome_arquivo="03.18.05.csv",
                campos=campos_031805(data_inicial=data_inicial, data_final=data_final),
            ),
            unidades_alvo,
        )

    def _pedido_030237(subpasta, tracker_name, nome_arquivo, **receita):
        return PedidoRelatorio(
            rotina="030237",
            tracker_name=tracker_name,
            subpasta=subpasta,
            nome_arquivo=nome_arquivo,
            campos=campos_030237(**receita),
        )

    def tarefa_030237_http(unidades_alvo=None):
        return _gerar_http(
            _pedido_030237(
                "030237",
                "Rotina 030237",
                f"{mes_atual}-{ano_atual} nomeUnidade030237",
                quebra1="14",  # Operacao
                quebra2="07",  # Cliente
                itens="S",
                notas="NS",
                data_inicial=report_start_text or primeiro_dia_mes_atual,
                data_final=report_end_text or data_ontem_formatada,
                # Situacao Emitida, data Fiscal e PIS/COFINS marcado, como na tela do ADF.
                extras={"statusNota": "E", "visao": "F", "pisCofins": "S"},
            ),
            unidades_alvo,
        )

    def tarefa_030237_giro_http(unidades_alvo=None):
        pasta_saida = "030237 bot" if report_group.key == "bot_zap" else "030237 Giro"
        return _gerar_http(
            _pedido_030237(
                pasta_saida,
                "Rotina 030237 com itens",
                f"{mes_atual}-{ano_atual} nomeUnidade030237",
                quebra1="14",
                itens="S",
                data_inicial=report_start_text or primeiro_dia_mes_atual,
                data_final=report_end_text or data_hoje_formatada,
            ),
            unidades_alvo,
        )

    def tarefa_030237_entrada_http(unidades_alvo=None):
        return _gerar_http(
            _pedido_030237(
                "030237 Entrada",
                "Rotina 030237 Entrada",
                f"{mes_atual}-{ano_atual} nomeUnidade030237",
                quebra1="14",
                quebra2="12",
                quebra3="39",
                notas="NE",
                faixas={1: ("251", "314"), 2: ("1", "2")},
                itens="S",
                lista_nota_compra=True,
                data_inicial=report_start_text or "28/08/2026",
                data_final=report_end_text or data_hoje_formatada,
            ),
            unidades_alvo,
        )

    def _pedido_020220(subpasta, tracker_name, nome_arquivo, **receita):
        return PedidoRelatorio(
            rotina="020220",
            tracker_name=tracker_name,
            subpasta=subpasta,
            nome_arquivo=nome_arquivo,
            campos=campos_020220(**receita),
        )

    def tarefa_020220_auditool_http(unidades_alvo=None):
        return _gerar_http(
            _pedido_020220(
                "020220 Auditool",
                "Rotina 020220 Auditool",
                "020220 Auditool - nomeUnidade020220",
                opcao_rel="01",
                mercadorias={"garrafeira", "vasilhame", "sopi_visa"},
                exibe_inf_documentos=True,
                selecao="P",
            ),
            unidades_alvo,
        )

    def tarefa_020220_giro_http(unidades_alvo=None):
        return _gerar_http(
            _pedido_020220(
                "020220 Giro",
                "Rotina 020220 Giro",
                "02,02,20_nUnidade",
                opcao_rel="01",
                mercadorias={"garrafeira", "sopi_visa"},
                selecao="T",
            ),
            unidades_alvo,
        )

    def tarefa_020220_recolhas_http(unidades_alvo=None):
        return _gerar_http(
            _pedido_020220(
                "020220 Recolhas",
                "Rotina 020220 Recolhas",
                "020220 Recolhas - nomeUnidade020220",
                opcao_rel="01",
                mercadorias={"garrafeira", "vasilhame"},
                selecao="T",
            ),
            unidades_alvo,
        )

    def tarefa_0512_http(unidades_alvo=None):
        return _gerar_http(
            PedidoRelatorio(
                rotina="0512",
                tracker_name="Rotina 0512",
                subpasta="",
                nome_arquivo=nome_arquivo_0512(ano_atual),
                campos=campos_0512(opcao_rel="11", ano=ano_atual, converte_hecto=True),
            ),
            unidades_alvo,
        )

    def tarefa_150501_http(unidades_alvo=None):
        return _gerar_http(
            PedidoRelatorio(
                rotina="150501",
                tracker_name="Rotina 150501",
                subpasta="150501",
                nome_arquivo=f"{ano_atual}-{mes_atual} nomeUnidade150501",
                campos=campos_150501(visao="02", periodo="M", mes_ano=mes_ano_atual, totaliza_periodo=True),
                passos_previos=PASSOS_150501,
                opcao_visualizar="1",
            ),
            unidades_alvo,
        )

    def tarefa_140501_http(unidades_alvo=None):
        return _gerar_http(
            PedidoRelatorio(
                rotina="140501",
                tracker_name="Rotina 140501 Fluxo de Caixa",
                subpasta="140501",
                nome_arquivo="14,05,01_nUnidade",
                # Faixas abertas conforme PW04210R; datas do job nao restringem os titulos em aberto.
                campos=campos_140501(opcao_rel="01"),
            ),
            unidades_alvo,
        )

    def tarefa_140506_http(unidades_alvo=None):
        return _gerar_http(
            PedidoRelatorio(
                rotina="140506",
                tracker_name="Rotina 140506",
                subpasta="140506",
                nome_arquivo="14,05,06_nUnidade",
                campos=campos_140506(
                    opcao_rel="01",
                    tipo_data="C",
                    data_inicial=report_start_text or primeiro_dia_mes_atual,
                    data_final=report_end_text or data_ontem_formatada,
                ),
            ),
            unidades_alvo,
        )

    def tarefa_120606_http(unidades_alvo=None):
        return _gerar_http(
            PedidoRelatorio(
                rotina="120606",
                tracker_name="Rotina 120606",
                subpasta="120606",
                nome_arquivo="12,06,06_nUnidade",
                campos=campos_120606(
                    opcao_rel="01",
                    tipo_data="C",
                    data_inicial=report_start_text or primeiro_dia_mes_atual,
                    data_final=report_end_text or data_ontem_formatada,
                    titulos={"normais": True},
                ),
            ),
            unidades_alvo,
        )

    def tarefa_020502_fluxodecaixa_http(unidades_alvo=None):
        return _gerar_http(
            PedidoRelatorio(
                rotina="020502",
                tracker_name="Rotina 020502 Fluxo de Caixa",
                subpasta="020502 fluxo de caixa",
                nome_arquivo="02,05,02_nUnidade",
                campos=campos_020502(
                    opcao_rel="1",
                    listar_produtos=True,
                    listar_vasilhames_garrafeiras=False,
                    tipo_data="E",
                    periodo_inicial=data_ontem_formatada,
                    periodo_final=data_ontem_formatada,
                ),
            ),
            unidades_alvo,
        )

    def tarefa_150501_fluxodecaixa_http(unidades_alvo=None):
        return _gerar_http(
            PedidoRelatorio(
                rotina="150501",
                tracker_name="Rotina 150501 Fluxo de Caixa",
                subpasta="150501 fluxo de caixa",
                nome_arquivo=f"{ano_atual}-{mes_atual} nomeUnidade150501",
                campos=campos_150501(visao="01", periodo="M", mes_ano=mes_ano_atual, totaliza_periodo=True),
                passos_previos=PASSOS_150501,
                opcao_visualizar="1",
            ),
            unidades_alvo,
        )

    def tarefa_0513_http(unidades_alvo=None):
        return _gerar_http(
            PedidoRelatorio(
                rotina="0513",
                tracker_name="Rotina 0513",
                subpasta="",
                nome_arquivo=f"{primeiro_dia_mes_atual_traco} (nUnidade) nomeUnidade0513",
                campos=campos_0513(
                    opcao_rel="12",
                    volume_fin="F",
                    tp_equipe="A",
                    mes_ano_inicial=mes_ano_atual,
                    mes_ano_final=mes_ano_atual,
                    quantos_clientes="99999",
                ),
            ),
            unidades_alvo,
        )

    def tarefa_120616_http(unidades_alvo=None):
        return _gerar_http(
            PedidoRelatorio(
                rotina="120616",
                tracker_name="Rotina 120616",
                subpasta="",
                nome_arquivo=f"{primeiro_dia_mes_atual_traco} (nUnidade) 120616_nomeUnidade120616",
                campos=campos_120616(opcao_rel="3", mes_ano=mes_ano_atual),
            ),
            unidades_alvo,
        )

    def tarefa_120601_http(unidades_alvo=None):
        return _gerar_http(
            PedidoRelatorio(
                rotina="120601",
                tracker_name="Rotina 120601",
                subpasta="",
                nome_arquivo=f"{primeiro_dia_mes_atual_traco} 120601_nomeUnidade120601",
                campos=campos_120601(
                    opcao_rel="01",
                    vencimento_inicial=report_start_text or primeiro_dia_mes_passado,
                    vencimento_final=report_end_text or data_ontem_formatada,
                    especie_inicial=4,
                    especie_final=4,
                    notas_tit_nao_atualizados=False,
                ),
            ),
            unidades_alvo,
        )

    rotinas_http = {
        "012012_BOT": tarefa_012012_bot_http,
        "01200147_BOT": tarefa_01200147_motoristas_bot_http,
        "01200148_BOT": tarefa_01200148_ajudantes_bot_http,
        "0105070402_BOT": tarefa_0105070402_bot_http,
        "030206_BOT": tarefa_030206_bot_http,
        "120601_BOT": tarefa_120601_bot_http,
        "020220_BOT": tarefa_020220_bot_http,
        "030111_BOT": tarefa_030111_bot_http,
        "031702_BOT": tarefa_031702_bot_http,
        "020304_BOT": tarefa_020304_bot_http,
        "031120_BOT": tarefa_031120_bot_http,
        "030224_RESUMO_LIGA": tarefa_030224_resumo_liga_http,
        "030224_MOTORISTA_LIGA": tarefa_030224_motorista_liga_http,
        "030224_AJUDANTE_LIGA": tarefa_030224_ajudante_liga_http,
        "031129_LIGA": tarefa_031129_liga_http,
        "030805_LIGA": tarefa_030805_liga_http,
        "1706_BI_INDICADORES": tarefa_1706_bi_indicadores_http,
        "03114902_BOT": tarefa_03114902_bot_http,
        "03114902_MENSAL_LIGA": tarefa_03114902_mensal_liga_http,
        "0513": tarefa_0513_http,
        "120616": tarefa_120616_http,
        "120601": tarefa_120601_http,
        "030237_ESTOQUE": tarefa_030237_estoque_http,
        "140501": tarefa_140501_http,
        "140506": tarefa_140506_http,
        "120606": tarefa_120606_http,
        "020502_FLUXO_DE_CAIXA": tarefa_020502_fluxodecaixa_http,
        "150501_FLUXO_DE_CAIXA": tarefa_150501_fluxodecaixa_http,
        "0512": tarefa_0512_http,
        "150501": tarefa_150501_http,
        "020502": tarefa_020502_http,
        "020502_APP_ESTOQUE": tarefa_020502_app_estoque_http,
        "030509_APP_ESTOQUE": tarefa_030509_app_estoque_http,
        "030519_APP_ESTOQUE": tarefa_030519_app_estoque_http,
        "021103_APP_ESTOQUE": tarefa_021103_app_estoque_http,
        "031805_APP_ESTOQUE": tarefa_031805_app_estoque_http,
        "030237_GIRO": tarefa_030237_giro_http,
        "030237_ENTRADA": tarefa_030237_entrada_http,
        "020220_AUDITOOL": tarefa_020220_auditool_http,
        "020220_GIRO": tarefa_020220_giro_http,
        "020220_RECOLHAS": tarefa_020220_recolhas_http,
    }
    # A 030237 da Liga e outro relatorio (motorista/ajudantes, mensal por unidade).
    rotinas_http["030237"] = tarefa_030237_liga_http if is_liga_entrega else tarefa_030237_http

    def tarefa_020502(unidades_alvo=None):
        janela = menu_page.acessar_rotina("020502")
        page = Relatorio020502Page(janela.driver, janela.handle_menu)
        page.subpasta_download = "020502"
        resultado = page.gerar_relatorio(
            unidade=unidades_alvo,
            opcao_rel="1",  
            listar_produtos=True,
            listar_vasilhames_garrafeiras=False,
            tipo_data="E",
            nome_arquivo="02,05,02_nomeUnidade020502",
        )
        page.fechar_e_voltar()
        return resultado

    def tarefa_020502_app_estoque(unidades_alvo=None):
        janela = menu_page.acessar_rotina("020502")
        page = Relatorio020502Page(janela.driver, janela.handle_menu)
        page.subpasta_download = "02.05.02"
        page.tracker_name = "Rotina 02.05.02 APP ESTOQUE"
        try:
            return page.gerar_relatorio(
                unidade=unidades_alvo,
                opcao_rel="1",
                listar_produtos=True,
                listar_vasilhames_garrafeiras=False,
                tipo_data="E",
                periodo_inicial=data_hoje_formatada,
                periodo_final=data_hoje_formatada,
                mercadoria_inicial="0",
                mercadoria_final="9999999",
                armazem_inicial="1",
                armazem_final="1",
                deposito_inicial="1",
                deposito_final="1",
                nome_arquivo="02.05.02.csv",
            )
        finally:
            page.fechar_e_voltar()

    def tarefa_030509_app_estoque(unidades_alvo=None):
        janela = menu_page.acessar_rotina("030509")
        page = Relatorio030509Page(janela.driver, janela.handle_menu)
        page.subpasta_download = "03.05.09"
        page.tracker_name = "Rotina 03.05.09 APP ESTOQUE"
        try:
            return page.gerar_relatorio(
                unidade=unidades_alvo,
                periodo_inicial=mes_ano_passado,
                periodo_final=mes_ano_atual,
                nome_arquivo="03.05.09.csv",
            )
        finally:
            page.fechar_e_voltar()

    def tarefa_030519_app_estoque(unidades_alvo=None):
        janela = menu_page.acessar_rotina("030519")
        page = Relatorio030519Page(janela.driver, janela.handle_menu)
        page.subpasta_download = "03.05.19"
        page.tracker_name = "Rotina 03.05.19 APP ESTOQUE"
        try:
            return page.gerar_relatorio(
                unidade=unidades_alvo,
                data_inicial=data_30_dias_atras_formatada,
                data_final=data_hoje_formatada,
                nome_arquivo="03.05.19.csv",
            )
        finally:
            page.fechar_e_voltar()

    def tarefa_021103_app_estoque(unidades_alvo=None):
        janela = menu_page.acessar_rotina("021103")
        page = Relatorio021103Page(janela.driver, janela.handle_menu)
        page.subpasta_download = "02.11.03"
        page.tracker_name = "Rotina 02.11.03 APP ESTOQUE"
        try:
            return page.gerar_relatorio(
                unidade=unidades_alvo,
                nome_arquivo="02.11.03.csv",
            )
        finally:
            page.fechar_e_voltar()

    def tarefa_031805_app_estoque(unidades_alvo=None):
        periodo = periodo_031805_mes_atual(hoje.date())
        if periodo is None:
            return ExecutionResult(
                status=ExecutionStatus.BUSINESS_FAILURE,
                message=(
                    "03.18.05 não executada: no primeiro dia do mês o intervalo "
                    "do mês atual é inválido; arquivo anterior preservado."
                ),
                retry=False,
                metadata={"preservou_arquivo_anterior": True, "motivo": "intervalo_mes_atual_invalido"},
            )
        data_inicial, data_final = periodo
        janela = menu_page.acessar_rotina("031805")
        page = Relatorio031805Page(janela.driver, janela.handle_menu)
        page.subpasta_download = "03.18.05"
        page.tracker_name = "Rotina 03.18.05 APP ESTOQUE"
        try:
            return page.gerar_relatorio(
                unidade=unidades_alvo,
                data_inicial=data_inicial,
                data_final=data_final,
                nome_arquivo="03.18.05.csv",
            )
        finally:
            page.fechar_e_voltar()

    def tarefa_140501(unidades_alvo=None):
        janela = menu_page.acessar_rotina("140501")
        page = Relatorio140501Page(janela.driver, janela.handle_menu)
        page.subpasta_download = "140501"
        page.tracker_name = "Rotina 140501 Fluxo de Caixa"
        try:
            # Faixas abertas conforme PW04210R; datas do job não restringem
            # os títulos em aberto deste relatório.
            return page.gerar_relatorio(
                unidade=unidades_alvo,
                opcao_rel="01",
                nome_arquivo="14,05,01_nUnidade",
            )
        finally:
            page.fechar_e_voltar()

    def tarefa_140506(unidades_alvo=None):
        janela = menu_page.acessar_rotina("140506")
        page = Relatorio140506Page(janela.driver, janela.handle_menu)
        page.subpasta_download = "140506"
        resultado = page.gerar_relatorio(
            unidade=unidades_alvo,
            opcao_rel="01",
            tipo_data="C",
            iniDat=report_start_text or primeiro_dia_mes_atual,
            fimDat=report_end_text or data_ontem_formatada,
            nome_arquivo="14,05,06_nUnidade",
        )
        page.fechar_e_voltar()
        return resultado

    def tarefa_120606(unidades_alvo=None):
        janela = menu_page.acessar_rotina("120606")
        page = Relatorio120606Page(janela.driver, janela.handle_menu)
        page.subpasta_download = "120606"
        resultado = page.gerar_relatorio(
            unidade=unidades_alvo,
            opcao_rel="01",
            tpData="C",
            idTitulosNormais=True,
            iniDat=report_start_text or primeiro_dia_mes_atual,
            fimDat=report_end_text or data_ontem_formatada,
            nome_arquivo="12,06,06_nUnidade",
        )
        page.fechar_e_voltar()
        return resultado
    
    def tarefa_020502_fluxodecaixa(unidades_alvo=None):
        janela = menu_page.acessar_rotina("020502")
        page = Relatorio020502Page(janela.driver, janela.handle_menu)
        page.subpasta_download = "020502 fluxo de caixa"
        page.tracker_name = "Rotina 020502 Fluxo de Caixa"
        resultado = page.gerar_relatorio(
            unidade=unidades_alvo,
            opcao_rel="1",  
            listar_produtos=True,
            listar_vasilhames_garrafeiras=False,
            tipo_data="E",
            periodo_inicial=data_ontem_formatada,
            periodo_final=data_ontem_formatada,
            nome_arquivo="02,05,02_nUnidade",
        )
        page.fechar_e_voltar()
        return resultado

    def tarefa_030206_bot(unidades_alvo=None):
        janela = menu_page.acessar_rotina("030206")
        page = Relatorio030206Page(janela.driver, janela.handle_menu)
        page.subpasta_download = "030206 bot"
        page.tracker_name = "Rotina 030206 Bot"
        resultado = page.testar_pdf_intervalo_direto(
            unidade=unidades_alvo,
            banco="237",
            armazem="01",
            emissao_inicial=report_start_text or primeiro_dia_mes_passado,
            emissao_final=report_end_text or data_hoje_formatada,
            nome_arquivo="03,02,06.pdf",
        )
        page.fechar_e_voltar()
        return resultado
    
    def tarefa_150501_fluxodecaixa(unidades_alvo=None):
        janela = menu_page.acessar_rotina("150501")
        page = Relatorio150501Page(janela.driver, janela.handle_menu)
        page.subpasta_download = "150501 fluxo de caixa"
        page.tracker_name = "Rotina 150501 Fluxo de Caixa"
        resultado = page.gerar_relatorio(
            unidade=unidades_alvo,
            visao="01",
            periodo="M",
            mes_ano=mes_ano_atual,
            totaliza_periodo=True,
            nome_arquivo=f"{ano_atual}-{mes_atual} nomeUnidade150501",
        )
        page.fechar_e_voltar()
        return resultado
    
    def tarefa_120601_bot(unidades_alvo=None):
        janela = menu_page.acessar_rotina("120601")
        page = Relatorio120601Page(janela.driver, janela.handle_menu)
        page.subpasta_download = "120601 bot"
        page.tracker_name = "Rotina 120601 Bot"
        resultado = page.gerar_relatorio(
            unidade=unidades_alvo,
            opcao_rel="01",
            id_notas_tit_nao_atu=False,
            ini_especie=4,
            fim_especie=4,
            nome_arquivo=f"{primeiro_dia_mes_atual_traco} 120601_nomeUnidade120601",
        )
        page.fechar_e_voltar()
        return resultado
    
    def tarefa_020220_bot(unidades_alvo=None):
        janela = menu_page.acessar_rotina("020220")
        page = Relatorio020220Page(janela.driver, janela.handle_menu)
        page.subpasta_download = "020220 bot"
        page.tracker_name = "Rotina 020220 Bot"
        unidade_geo = _primeira_unidade_geo(unidades_alvo)
        resultado = page.gerar_relatorio(
            unidade=unidade_geo,
            opcao_rel="01",
            mercadoria_todos=True,
            selecao_comodatos="T",
            cd_visao="2",
            nome_arquivo="020220 bot - nomeUnidade020220",
        )       
        page.fechar_e_voltar()
        return resultado

    def tarefa_0105070402_bot(unidades_alvo=None):
        janela = menu_page.acessar_rotina("0105070402")
        page = Relatorio0105070402Page(janela.driver, janela.handle_menu)
        page.subpasta_download = "0105070402 bot"
        page.tracker_name = "Rotina 0105070402 Bot"
        resultado = page.gerar_relatorio(
            nome_arquivo="0105070402 bot - dClientes.csv",
        )
        page.fechar_e_voltar()
        return resultado

    def tarefa_030111_bot(unidades_alvo=None):
        janela = menu_page.acessar_rotina("030111")
        page = Relatorio030111Page(janela.driver, janela.handle_menu)
        page.subpasta_download = "030111 bot"
        page.tracker_name = "Rotina 030111 Bot"
        resultado = page.gerar_relatorio(
            unidade=unidades_alvo,
            nome_arquivo="030111 bot - nomeUnidade030111",
        )
        page.fechar_e_voltar()
        return resultado

    def tarefa_031702_bot(unidades_alvo=None):
        janela = menu_page.acessar_rotina("031702")
        page = Relatorio031702Page(janela.driver, janela.handle_menu)
        page.subpasta_download = "031702 bot"
        page.tracker_name = "Rotina 031702 Bot"
        resultado = page.gerar_relatorio(
            unidade=unidades_alvo,
            tipos_documento=["001", "003", "004", "005", "016", "019"],
            situacao_todos=True,
            toda_geografia=True,
            documentos_faltantes=True,
            nome_arquivo="031702 bot - nomeUnidade031702",
        )
        page.fechar_e_voltar()
        return resultado

    def tarefa_020304_bot(unidades_alvo=None):
        janela = menu_page.acessar_rotina("020304")
        page = Relatorio020304Page(janela.driver, janela.handle_menu)
        page.subpasta_download = "020304 bot"
        page.tracker_name = "Rotina 020304 Bot"
        resultado = page.gerar_relatorio(
            unidade=unidades_alvo,
            nome_arquivo="020304 bot - nomeUnidade020304",
        )
        page.fechar_e_voltar()
        return resultado



    def tarefa_030805_liga(unidades_alvo=None):
        janela = menu_page.acessar_rotina("030805")
        page = Relatorio030805Page(janela.driver, janela.handle_menu)
        page.subpasta_download = "03.08.05"
        page.tracker_name = "Rotina 030805 Liga Entrega"
        inicio = liga_030805_base_start
        fim = liga_030805_base_end
        dias = list(liga_030805_datas_entrega)
        logger.info("030805: periodo base %s a %s; usando data(s) anterior(es) de entrega: %s", inicio, fim, dias)
        resultados = []
        unidades = _unidades_liga_relatorio(
            page,
            unidades_alvo,
            rotina="030805",
        )
        for data_ref in dias:
            data_texto = data_ref.strftime("%d/%m/%Y")
            alvos = unidades or [None]
            for unidade_alvo in alvos:
                resultado = page.gerar_relatorio(
                    unidade=unidade_alvo,
                    opcao_rel="1",
                    data_inicial=data_texto,
                    data_final=data_texto,
                    transportadora="1",
                    nome_arquivo=_liga_nome_diario(unidade_alvo, data_ref),
                )
                resultados.append(resultado)
        page.fechar_e_voltar()
        if not resultados:
            return False, f"Nenhuma unidade disponivel para a 030805 no periodo {inicio} a {fim}"
        falhas = [resultado for resultado in resultados if not _resultado_aceito(resultado)]
        if falhas:
            return False, f"Falha em uma ou mais datas da 030805: {falhas}"
        return True, f"030805 gerada para {len(resultados)} execucao(oes) na(s) data(s) anterior(es) de entrega."

    def tarefa_1706_bi_indicadores(unidades_alvo=None):
        janela = menu_page.acessar_rotina("1706")
        page = Relatorio1706Page(janela.driver, janela.handle_menu)
        page.subpasta_download = SUBPASTA_1706_MES
        page.tracker_name = "Rotina 17.06 Indicadores BI"
        unidades = _unidades_liga_relatorio(page, unidades_alvo, rotina="17.06 Indicadores BI")
        unidades_nao_mapeadas = [unit for unit in unidades if unit not in Relatorio1706Page.DVS_INF_BY_UNIT]
        if unidades_nao_mapeadas:
            logger.info("17.06 Indicadores BI: ignorando unidades sem arquivo DVS mapeado: %s", unidades_nao_mapeadas)
        unidades = [unit for unit in unidades if unit in Relatorio1706Page.DVS_INF_BY_UNIT]
        if not unidades:
            return False, "17.06 não encontrou Patos ou Sumé entre as unidades disponíveis da rotina."
        if report_start_text and report_end_text:
            inicio_1706, fim_1706 = report_start_text, report_end_text
        else:
            referencia_1706 = requested_end or requested_start or (hoje.date() - timedelta(days=1))
            inicio_1706 = referencia_1706.replace(day=1).strftime("%d/%m/%Y")
            fim_1706 = referencia_1706.strftime("%d/%m/%Y")
        resultados = []
        try:
            for unidade_alvo in unidades or []:
                resultados.append(page.gerar_relatorio(
                    unidade=unidade_alvo,
                    data_inicial=inicio_1706,
                    data_final=fim_1706,
                    nome_arquivo=_nome_1706_mes(unidade_alvo, inicio_1706),
                ))
        finally:
            page.fechar_e_voltar()
        falhas = [resultado for resultado in resultados if not _resultado_aceito(resultado)]
        if falhas:
            return False, f"Falha em uma ou mais unidades da 17.06: {falhas}"
        return True, f"17.06 gerada para {len(resultados)} unidade(s)."

    def _gerar_030224_liga(
        *,
        unidades_alvo=None,
        opcao_rel,
        subpasta,
        tracker_name,
        nome_arquivo=None,
        somente_resumo=False,
        resumo_visao=None,
    ):
        inicio_liga, fim_liga = periodo_mensal_liga()
        resultados = []
        unidades = list(unidades_alvo or []) or None
        if unidades is None:
            janela_base = menu_page.acessar_rotina("030224")
            page_base = Relatorio030224Page(janela_base.driver, janela_base.handle_menu)
            unidades = _unidades_liga_relatorio(page_base, unidades_alvo, rotina=tracker_name) or [None]
            page_base.fechar_e_voltar()
        for unidade_alvo in unidades:
            janela = menu_page.acessar_rotina("030224")
            page = Relatorio030224Page(janela.driver, janela.handle_menu)
            page.subpasta_download = subpasta
            page.tracker_name = tracker_name
            try:
                resultados.append(page.gerar_relatorio(
                    unidade=unidade_alvo,
                    opcao_rel=opcao_rel,
                    data_inicial=inicio_liga,
                    data_final=fim_liga,
                    somente_resumo=somente_resumo,
                    resumo_visao=resumo_visao,
                    nome_arquivo=_liga_nome_mensal("03.02.24", unidade_alvo, liga_mes_referencia),
                    subpasta_download=subpasta,
                ))
            finally:
                page.fechar_e_voltar()
        falhas = [resultado for resultado in resultados if not _resultado_aceito(resultado)]
        if falhas:
            return False, f"Falha em uma ou mais unidades da {tracker_name}: {falhas}"
        return True, f"{tracker_name} gerada para {len(resultados)} unidade(s)."

    def tarefa_030224_resumo_liga(unidades_alvo=None):
        return _gerar_030224_liga(
            unidades_alvo=unidades_alvo,
            opcao_rel="03",
            subpasta="03.02.24/Resumo",
            tracker_name="Rotina 030224 Resumo Liga Entrega",
            somente_resumo=True,
            resumo_visao="P",
        )

    def tarefa_030224_motorista_liga(unidades_alvo=None):
        return _gerar_030224_liga(
            unidades_alvo=unidades_alvo,
            opcao_rel="08",
            subpasta="03.02.24/Motorista",
            tracker_name="Rotina 030224 Motorista Liga Entrega",
        )

    def tarefa_030224_ajudante_liga(unidades_alvo=None):
        return _gerar_030224_liga(
            unidades_alvo=unidades_alvo,
            opcao_rel="10",
            subpasta="03.02.24/Ajudante",
            tracker_name="Rotina 030224 Ajudante Liga Entrega",
        )

    def tarefa_030224_mapa_liga(unidades_alvo=None):
        return _gerar_030224_liga(
            unidades_alvo=unidades_alvo,
            opcao_rel="03",
            subpasta="03.02.24/Mapa",
            tracker_name="Rotina 030224 Mapa Liga Entrega",
        )

    def tarefa_030224_setor_liga(unidades_alvo=None):
        return _gerar_030224_liga(
            unidades_alvo=unidades_alvo,
            opcao_rel="02",
            subpasta="03.02.24/SETOR",
            tracker_name="Rotina 030224 Setor Liga Entrega",
        )


    def tarefa_031129_liga(unidades_alvo=None):
        janela = menu_page.acessar_rotina("031129")
        page = Relatorio031129Page(janela.driver, janela.handle_menu)
        page.subpasta_download = "03.11.29"
        page.tracker_name = "Rotina 031129 Liga Entrega"
        resultados = []
        inicio_liga, fim_liga = periodo_mensal_liga()
        unidades = _unidades_liga_relatorio(page, unidades_alvo, rotina="031129 Liga Entrega")
        for unidade_alvo in unidades or [None]:
            resultados.append(page.gerar_relatorio(
                unidade=unidade_alvo,
                opcao_rel="3",
                data_inicial=inicio_liga,
                data_final=fim_liga,
                nome_arquivo=_liga_nome_mensal("03.11.29", unidade_alvo, liga_mes_referencia),
            ))
        page.fechar_e_voltar()
        falhas = [resultado for resultado in resultados if not _resultado_aceito(resultado)]
        if falhas:
            return False, f"Falha em uma ou mais unidades da 031129 Liga Entrega: {falhas}"
        return True, f"031129 Liga Entrega gerada para {len(resultados)} unidade(s)."

    def tarefa_031120_bot(unidades_alvo=None):
        janela = menu_page.acessar_rotina("031120")
        page = Relatorio031120Page(janela.driver, janela.handle_menu)
        page.subpasta_download = "03.11.20" if is_liga_entrega else "031120 bot"
        page.tracker_name = "Rotina 031120 Liga Entrega" if is_liga_entrega else "Rotina 031120 Bot"
        if is_liga_entrega:
            resultados = []
            inicio_liga, fim_liga = periodo_mensal_liga()
            unidades = _unidades_liga_relatorio(page, unidades_alvo, rotina="031120 Liga Entrega")
            for unidade_alvo in unidades or [None]:
                resultados.append(page.gerar_relatorio(
                    unidade=unidade_alvo,
                    opcao_rel="1",
                    data_inicial=inicio_liga,
                    data_final=fim_liga,
                    cod_armazem="01",
                    nome_arquivo=_liga_nome_mensal("03.11.20", unidade_alvo, liga_mes_referencia),
                ))
            page.fechar_e_voltar()
            falhas = [resultado for resultado in resultados if not _resultado_aceito(resultado)]
            if falhas:
                return False, f"Falha em uma ou mais unidades da 031120 Liga Entrega: {falhas}"
            return True, f"031120 Liga Entrega gerada para {len(resultados)} unidade(s)."

        resultado = page.gerar_relatorio(
            unidade=unidades_alvo,
            opcao_rel="1",
            data_inicial=report_start_text or data_duas_semanas_atras_formatada,
            data_final=report_end_text or data_hoje_formatada,
            cod_armazem="01",
            nome_arquivo="031120 bot - nomeUnidade031120",
        )
        page.fechar_e_voltar()
        return resultado

    def tarefa_03114902_bot(unidades_alvo=None):
        janela = menu_page.acessar_rotina("03114902")
        page = Relatorio03114902Page(janela.driver, janela.handle_menu)
        page.subpasta_download = "03.11.49.02" if is_liga_entrega else "03114902 bot"
        page.tracker_name = "Rotina 03114902 Liga Entrega" if is_liga_entrega else "Rotina 03114902 Geo Bot"
        if is_liga_entrega:
            inicio_mensal, fim_mensal = (
                periodo_mensal_liga()
                if is_liga_fechamento
                else periodo_atual_03114902()
            )
            resultados = []
            unidades = _normalize_list(unidades_alvo) or list(LIGA_UNIDADE_NOMES)
            for unidade_alvo in unidades:
                resultados.append(page.gerar_relatorio(
                    unidade=unidade_alvo,
                    classificacao="Mapa",
                    tipo_mapa_rota=True,
                    tipo_mapa_as=True,
                    todas_operacoes=True,
                    mapas_roteirizados=True,
                    data_inicial=inicio_mensal,
                    data_final=fim_mensal,
                    roadshow_inicial="0",
                    roadshow_final="99",
                    transportadora_inicial="0",
                    transportadora_final="999999",
                    armazem="01 - ARMAZEM CENTRAL",
                    csv_geo=False,
                    nome_arquivo=_liga_nome_mensal("03.11.49.02", unidade_alvo, liga_mes_referencia),
                ))
            page.fechar_e_voltar()
            falhas = [resultado for resultado in resultados if not _resultado_aceito(resultado)]
            if falhas:
                return False, f"Falha em uma ou mais unidades da 03114902 Liga Entrega: {falhas}"
            return True, f"03114902 Liga Entrega gerada para {len(resultados)} unidade(s)."

        unidade_base = unidades_alvo[0] if isinstance(unidades_alvo, list) and unidades_alvo else unidades_alvo
        resultado = page.gerar_relatorio(
            unidade=unidade_base,
            classificacao="Mapa",
            tipo_mapa_rota=True,
            tipo_mapa_as=True,
            todas_operacoes=True,
            mapas_roteirizados=True,
            data_inicial=report_start_text or data_duas_semanas_atras_formatada,
            data_final=report_end_text or data_hoje_formatada,
            roadshow_inicial="0",
            roadshow_final="99",
            transportadora_inicial="0",
            transportadora_final="999999",
            armazem="Todos",
            csv_geo=True,
            nome_arquivo="03114902 bot - geo.csv",
        )
        page.fechar_e_voltar()
        return resultado

    def tarefa_03114902_mensal_liga(unidades_alvo=None):
        if not is_liga_fechamento:
            return False, "A 03114902 mensal deve ser executada pelo Fechamento da Liga."
        janela = menu_page.acessar_rotina("03114902")
        page = Relatorio03114902Page(janela.driver, janela.handle_menu)
        page.subpasta_download = "03.11.49.02 Mensal"
        page.tracker_name = "Rotina 03114902 Mensal Fechamento Liga"
        inicio_mensal, fim_mensal = periodo_mensal_liga()
        resultados = []
        try:
            for unidade_alvo in _normalize_list(unidades_alvo) or list(LIGA_UNIDADE_NOMES):
                resultados.append(page.gerar_relatorio(
                    unidade=unidade_alvo,
                    classificacao="Mapa", tipo_mapa_rota=True, tipo_mapa_as=True,
                    todas_operacoes=True, mapas_roteirizados=True,
                    data_inicial=inicio_mensal, data_final=fim_mensal,
                    roadshow_inicial="0", roadshow_final="99",
                    transportadora_inicial="0", transportadora_final="999999",
                    armazem="01 - ARMAZEM CENTRAL", csv_geo=False,
                    nome_arquivo=_liga_nome_mensal("03.11.49.02", unidade_alvo, liga_mes_referencia),
                ))
        finally:
            page.fechar_e_voltar()
        falhas = [item for item in resultados if not _resultado_aceito(item)]
        if falhas:
            return False, f"Falha em uma ou mais unidades da 03114902 mensal: {falhas}"
        return True, f"03114902 mensal gerada para {len(resultados)} unidade(s)."

    routine_runners = {
        "0513": tarefa_0513,
        "120616": tarefa_120616,
        "120601": tarefa_120601,
        "0512": tarefa_0512,
        "150501": tarefa_150501,
        "030237": tarefa_030237,
        "020220_AUDITOOL": tarefa_020220_Auditool,
        "020220_RECOLHAS": tarefa_020220_Recolhas,
        "030237_GIRO": tarefa_030237_Giro,
        "020220_GIRO": tarefa_020220_Giro,
        "030237_ESTOQUE": tarefa_030237_estoque,
        "030237_ENTRADA": tarefa_030237_entrada,
        "020502": tarefa_020502,
        "020502_APP_ESTOQUE": tarefa_020502_app_estoque,
        "030509_APP_ESTOQUE": tarefa_030509_app_estoque,
        "030519_APP_ESTOQUE": tarefa_030519_app_estoque,
        "021103_APP_ESTOQUE": tarefa_021103_app_estoque,
        "031805_APP_ESTOQUE": tarefa_031805_app_estoque,
        "140506": tarefa_140506,
        "140501": tarefa_140501,
        "120606": tarefa_120606,
        "020502_FLUXO_DE_CAIXA": tarefa_020502_fluxodecaixa,
        "150501_FLUXO_DE_CAIXA": tarefa_150501_fluxodecaixa,
        "030206_BOT": tarefa_030206_bot,
        "120601_BOT": tarefa_120601_bot,
        "020220_BOT": tarefa_020220_bot,
        "0105070402_BOT": tarefa_0105070402_bot,
        "030111_BOT": tarefa_030111_bot,
        "031702_BOT": tarefa_031702_bot,
        "020304_BOT": tarefa_020304_bot,
        "030805_LIGA": tarefa_030805_liga,
        "1706_BI_INDICADORES": tarefa_1706_bi_indicadores,
        "030224_RESUMO_LIGA": tarefa_030224_resumo_liga,
        "030224_MOTORISTA_LIGA": tarefa_030224_motorista_liga,
        "030224_AJUDANTE_LIGA": tarefa_030224_ajudante_liga,
        "030224_MAPA_LIGA": tarefa_030224_mapa_liga,
        "030224_SETOR_LIGA": tarefa_030224_setor_liga,
        "031129_LIGA": tarefa_031129_liga,
        "031120_BOT": tarefa_031120_bot,
        "03114902_BOT": tarefa_03114902_bot,
        "03114902_MENSAL_LIGA": tarefa_03114902_mensal_liga,
    }
    rotinas_http_ativas = rotinas_em_http(
        report_group.key,
        [routine.id for routine in selected_routines],
        set(rotinas_http),
    )
    # Os cadastros 01.20.01 são implementados exclusivamente por HTTP,
    # independentemente da configuração das demais rotinas do grupo.
    rotinas_http_ativas.update(
        r.id
        for r in selected_routines
        if r.id in {"012012_BOT", "01200147_BOT", "01200148_BOT"}
    )
    somente_http = bool(rotinas_http_ativas) and len(rotinas_http_ativas) == len(selected_routines)
    if rotinas_http_ativas:
        logger.info(
            "Rotinas em modo HTTP (sem Edge): %s%s",
            ", ".join(sorted(rotinas_http_ativas)),
            "" if somente_http else ". As demais seguem no Edge.",
        )
        routine_runners.update({rotina: rotinas_http[rotina] for rotina in rotinas_http_ativas})

    missing_runners = [
        routine.id
        for routine in selected_routines
        if routine.id not in routine_runners
    ]
    if missing_runners:
        raise ValueError(
            "Rotinas sem implementacao no entrypoint: " + ", ".join(missing_runners)
        )

    def bind_runner(runner):
        def selected_runner(retry_units=None):
            if retry_units is not None:
                return runner(retry_units)
            if requested_units:
                return runner(requested_units)
            return runner()

        return selected_runner

    tarefas = {
        routine.id: RoutineTask(
            key=routine.id,
            name=routine.name,
            runner=bind_runner(routine_runners[routine.id]),
        )
        for routine in selected_routines
    }

    pasta_intermediaria = Path(settings.download_dir)
    pasta_data = DATA_DIR
    caminho_planilha_auxiliar = Path(pasta_data / "dRevendas.xlsx")
    if not caminho_planilha_auxiliar.is_file():
        caminho_planilha_auxiliar = encontrar_primeira_planilha_excel(pasta_data)

    meses_pt = {
        "01": "Janeiro", "02": "Fevereiro", "03": "Março", "04": "Abril",
        "05": "Maio", "06": "Junho", "07": "Julho", "08": "Agosto",
        "09": "Setembro", "10": "Outubro", "11": "Novembro", "12": "Dezembro",
    }
    nome_mes_atual = meses_pt[mes_atual]

    liga_entrega_relatorios_dir = fr"\\dc01n\publico_patos\REVENDA\SDPO {ano_atual}\DPO\PILAR ENTREGA\RELATORIOS"

    publication_mapping = {
            os.path.join(str(pasta_intermediaria), "0513"): fr"\\dc01n\PUBLICO\REVENDA\Power BI\Inadimplência\05.13",
            os.path.join(str(pasta_intermediaria), "120616"): fr"\\dc01n\PUBLICO\REVENDA\Power BI\Inadimplência\12.06.16",
            os.path.join(str(pasta_intermediaria), "120601"): fr"\\dc01n\PUBLICO\REVENDA\Power BI\Inadimplência\12.06.01",
            os.path.join(str(pasta_intermediaria), "0512"): fr"\\dc01n\PUBLICO\REVENDA\Power BI\OBZ\Fato\05.12\{ano_atual}",
            os.path.join(str(pasta_intermediaria), "150501", f"{ano_atual}-{mes_atual} Sousa.csv"): fr"\\dc01n\PUBLICO\REVENDA\Power BI\OBZ\Fato\15.05.01\{ano_atual}\1. SOUSA",
            os.path.join(str(pasta_intermediaria), "150501", f"{ano_atual}-{mes_atual} Itaporanga.csv"): fr"\\dc01n\PUBLICO\REVENDA\Power BI\OBZ\Fato\15.05.01\{ano_atual}\2. ITAPORANGA",
            os.path.join(str(pasta_intermediaria), "150501", f"{ano_atual}-{mes_atual} Patos.csv"): fr"\\dc01n\PUBLICO\REVENDA\Power BI\OBZ\Fato\15.05.01\{ano_atual}\3. PATOS",
            os.path.join(str(pasta_intermediaria), "150501", f"{ano_atual}-{mes_atual} Sumé.csv"): fr"\\dc01n\PUBLICO\REVENDA\Power BI\OBZ\Fato\15.05.01\{ano_atual}\4. SUMÉ",
            os.path.join(str(pasta_intermediaria), "150501", f"{ano_atual}-{mes_atual} Guarabira.csv"): fr"\\dc01n\PUBLICO\REVENDA\Power BI\OBZ\Fato\15.05.01\{ano_atual}\5. GUARABIRA",
            os.path.join(str(pasta_intermediaria), "150501", f"{ano_atual}-{mes_atual} Brumado.csv"): fr"\\dc01n\PUBLICO\REVENDA\Power BI\OBZ\Fato\15.05.01\{ano_atual}\6. BRUMADO",
            os.path.join(str(pasta_intermediaria), "150501", f"{ano_atual}-{mes_atual} Barra.csv"): fr"\\dc01n\PUBLICO\REVENDA\Power BI\OBZ\Fato\15.05.01\{ano_atual}\7. BARRA",
            os.path.join(str(pasta_intermediaria), "150501", f"{ano_atual}-{mes_atual} Caculé.csv"): fr"\\dc01n\PUBLICO\REVENDA\Power BI\OBZ\Fato\15.05.01\{ano_atual}\8. CACULÉ",
            os.path.join(str(pasta_intermediaria), "030237"): fr"\\dc01n\PUBLICO\REVENDA\Power BI\ADF",
            os.path.join(str(pasta_intermediaria), "030237 Entrada"): fr"\\dc01n\publico_patos\ADMINISTRATIVO\FINANCEIRO\GERÊNCIA\Relatorios\030237 - Incentivo",
            os.path.join(str(pasta_intermediaria), "020220 Auditool"):fr"\\dc01n\publico_patos\ADMINISTRATIVO\FINANCEIRO\GERÊNCIA\Relatorios\02.02.20 - auditool",
            os.path.join(str(pasta_intermediaria), "020220 Recolhas"):fr"\\dc01n\publico_patos\ADMINISTRATIVO\FINANCEIRO\GERÊNCIA\Relatorios\02.02.20 - recolhas",
            os.path.join(str(pasta_intermediaria), "030237 Giro", f"{mes_atual}-{ano_atual} Sousa.csv"): fr"\\dc01n\PUBLICO\REVENDA\Power BI\Giro\Fato\03.02.37\Total\{ano_atual}\01. Sousa",
            os.path.join(str(pasta_intermediaria), "030237 Giro", f"{mes_atual}-{ano_atual} Itaporanga.csv"): fr"\\dc01n\PUBLICO\REVENDA\Power BI\Giro\Fato\03.02.37\Total\{ano_atual}\02. Itaporanga",
            os.path.join(str(pasta_intermediaria), "030237 Giro", f"{mes_atual}-{ano_atual} Patos.csv"): fr"\\dc01n\PUBLICO\REVENDA\Power BI\Giro\Fato\03.02.37\Total\{ano_atual}\03. Patos",
            os.path.join(str(pasta_intermediaria), "030237 Giro", f"{mes_atual}-{ano_atual} Sumé.csv"): fr"\\dc01n\PUBLICO\REVENDA\Power BI\Giro\Fato\03.02.37\Total\{ano_atual}\04. Sumé",
            os.path.join(str(pasta_intermediaria), "030237 Giro", f"{mes_atual}-{ano_atual} Guarabira.csv"): fr"\\dc01n\PUBLICO\REVENDA\Power BI\Giro\Fato\03.02.37\Total\{ano_atual}\05. Guarabira",
            os.path.join(str(pasta_intermediaria), "030237 Giro", f"{mes_atual}-{ano_atual} Brumado.csv"): fr"\\dc01n\PUBLICO\REVENDA\Power BI\Giro\Fato\03.02.37\Total\{ano_atual}\06. Brumado",
            os.path.join(str(pasta_intermediaria), "030237 Giro", f"{mes_atual}-{ano_atual} Barra.csv"): fr"\\dc01n\PUBLICO\REVENDA\Power BI\Giro\Fato\03.02.37\Total\{ano_atual}\07. Barra",
            os.path.join(str(pasta_intermediaria), "030237 Giro", f"{mes_atual}-{ano_atual} Caculé.csv"): fr"\\dc01n\PUBLICO\REVENDA\Power BI\Giro\Fato\03.02.37\Total\{ano_atual}\08. Caculé",
            os.path.join(str(pasta_intermediaria), "020220 Giro"): fr"\\dc01n\PUBLICO\REVENDA\Power BI\Giro\Fato\02.02.20",
            os.path.join(str(pasta_intermediaria), "030237 Estoque"): fr"\\dc01n\publico_patos\ADMINISTRATIVO\FINANCEIRO\GERÊNCIA\Relatorios\03.02.37\2026",
            os.path.join(str(pasta_intermediaria), "020502"): fr"\\dc01n\publico_patos\ADMINISTRATIVO\FINANCEIRO\GERÊNCIA\Relatorios\02.05.02",
            os.path.join(str(pasta_intermediaria), "02.05.02"): fr"\\dc01n\publico_patos\REVENDA\SDPO 2026\DPO\ARMAZÉM\Arquivos de Apoio\Power BI\APP ESTOQUES\02.05.02",
            os.path.join(str(pasta_intermediaria), "03.05.09"): fr"\\dc01n\publico_patos\REVENDA\SDPO 2026\DPO\ARMAZÉM\Arquivos de Apoio\Power BI\APP ESTOQUES\03.05.09",
            os.path.join(str(pasta_intermediaria), "03.05.19"): fr"\\dc01n\publico_patos\REVENDA\SDPO 2026\DPO\ARMAZÉM\Arquivos de Apoio\Power BI\APP ESTOQUES\03.05.19",
            os.path.join(str(pasta_intermediaria), "02.11.03"): fr"\\dc01n\publico_patos\REVENDA\SDPO 2026\DPO\ARMAZÉM\Arquivos de Apoio\Power BI\APP ESTOQUES\02.11.03",
            os.path.join(str(pasta_intermediaria), "03.18.05"): fr"\\dc01n\publico_patos\REVENDA\SDPO 2026\DPO\ARMAZÉM\Arquivos de Apoio\Power BI\APP ESTOQUES\03.18.05",
            os.path.join(str(pasta_intermediaria), "140506"): fr"\\dc01n\PUBLICO\REVENDA\Power BI\Fluxo de Caixa\{ano_atual}\{mes_atual}. {nome_mes_atual}",
            os.path.join(str(pasta_intermediaria), "140501"): fr"\\dc01n\PUBLICO\REVENDA\Power BI\Fluxo de Caixa\{ano_atual}\{mes_atual}. {nome_mes_atual}",
            os.path.join(str(pasta_intermediaria), "120606"): fr"\\dc01n\PUBLICO\REVENDA\Power BI\Fluxo de Caixa\{ano_atual}\{mes_atual}. {nome_mes_atual}",
            os.path.join(str(pasta_intermediaria), "020502 fluxo de caixa"): fr"\\dc01n\PUBLICO\REVENDA\Power BI\Fluxo de Caixa\{ano_atual}\{mes_atual}. {nome_mes_atual}",
            os.path.join(str(pasta_intermediaria), "150501 fluxo de caixa"): fr"\\dc01n\PUBLICO\REVENDA\Power BI\Fluxo de Caixa\{ano_atual}\{mes_atual}. {nome_mes_atual}",
            os.path.join(str(pasta_intermediaria), "012012 bot"): r"\\dc01n\publico_patos\ADMINISTRATIVO\FINANCEIRO\Bot Zap\012012",
            os.path.join(str(pasta_intermediaria), "030206 bot"): fr"\\dc01n\publico_patos\ADMINISTRATIVO\FINANCEIRO\Bot Zap\030206",
            os.path.join(str(pasta_intermediaria), "120601 bot"): fr"\\dc01n\publico_patos\ADMINISTRATIVO\FINANCEIRO\Bot Zap\120601",
            os.path.join(str(pasta_intermediaria), "020220 bot"): fr"\\dc01n\publico_patos\ADMINISTRATIVO\FINANCEIRO\Bot Zap\020220",
            os.path.join(str(pasta_intermediaria), "0105070402 bot"): fr"\\dc01n\publico_patos\ADMINISTRATIVO\FINANCEIRO\Bot Zap\0105070402",
            os.path.join(str(pasta_intermediaria), "030111 bot"): fr"\\dc01n\publico_patos\ADMINISTRATIVO\FINANCEIRO\Bot Zap\030111",
            os.path.join(str(pasta_intermediaria), "031702 bot"): fr"\\dc01n\publico_patos\ADMINISTRATIVO\FINANCEIRO\Bot Zap\031702",
            os.path.join(str(pasta_intermediaria), "020304 bot"): fr"\\dc01n\publico_patos\ADMINISTRATIVO\FINANCEIRO\Bot Zap\020304",
            os.path.join(str(pasta_intermediaria), "031120 bot"): fr"\\dc01n\publico_patos\ADMINISTRATIVO\FINANCEIRO\Bot Zap\031120",
            os.path.join(str(pasta_intermediaria), "03114902 bot"): fr"\\dc01n\publico_patos\ADMINISTRATIVO\FINANCEIRO\Bot Zap\03114902",
            os.path.join(str(pasta_intermediaria), "030237 bot"): fr"\\dc01n\publico_patos\ADMINISTRATIVO\FINANCEIRO\Bot Zap\030237",
            os.path.join(str(pasta_intermediaria), "01200147 bot"): fr"\\dc01n\publico_patos\ADMINISTRATIVO\FINANCEIRO\Bot Zap\01200147",
            os.path.join(str(pasta_intermediaria), "01200148 bot"): fr"\\dc01n\publico_patos\ADMINISTRATIVO\FINANCEIRO\Bot Zap\01200148",


        }
    if is_liga_entrega:
        publication_mapping = {
            os.path.join(str(pasta_intermediaria), "03.08.05"): os.path.join(liga_entrega_relatorios_dir, "03.08.05"),
            os.path.join(str(pasta_intermediaria), "03.02.24", "Motorista"): os.path.join(liga_entrega_relatorios_dir, "03.02.24", "Motorista"),
            os.path.join(str(pasta_intermediaria), "03.02.24", "Ajudante"): os.path.join(liga_entrega_relatorios_dir, "03.02.24", "Ajudante"),
            os.path.join(str(pasta_intermediaria), "03.02.24", "Resumo"): os.path.join(liga_entrega_relatorios_dir, "03.02.24", "Resumo"),
            os.path.join(str(pasta_intermediaria), "03.11.20"): os.path.join(liga_entrega_relatorios_dir, "03.11.20"),
            os.path.join(str(pasta_intermediaria), "03.11.29"): os.path.join(liga_entrega_relatorios_dir, "03.11.29"),
            # A Liga salva em subpasta explícita, preservada pelo renomeador.
            os.path.join(str(pasta_intermediaria), "03.11.49.02"): os.path.join(liga_entrega_relatorios_dir, "03.11.49.02"),
            os.path.join(str(pasta_intermediaria), "03.11.49.02 Mensal"): os.path.join(liga_entrega_relatorios_dir, "03.11.49.02 Mensal"),
            os.path.join(str(pasta_intermediaria), "17.06"): os.path.join(liga_entrega_relatorios_dir, "17.06"),
            os.path.join(str(pasta_intermediaria), SUBPASTA_1706_MES): os.path.join(liga_entrega_relatorios_dir, SUBPASTA_1706_MES),
            os.path.join(str(pasta_intermediaria), "03.02.37 - Entregas"): os.path.join(liga_entrega_relatorios_dir, "03.02.37 - Entregas"),
        }
    selected_output_folders = tuple(
        folder
        for routine in selected_routines
        for folder in routine.output_folders
    )

    def selected_output_aliases(folder):
        """Return names that can represent a post-processed output folder."""
        normalized = str(folder).replace("\\", "/").strip("/")
        aliases = [normalized]
        if normalized.casefold() == "03.11.49.02":
            aliases.append("031149")
        return tuple(aliases)

    def belongs_to_selected_output(source):
        try:
            relative_source = Path(source).relative_to(pasta_intermediaria)
        except ValueError:
            return False
        return any(
            relative_source == Path(alias) or Path(alias) in relative_source.parents
            for folder in selected_output_folders
            for alias in selected_output_aliases(folder)
        )

    publication_mapping = {
        source: destination
        for source, destination in publication_mapping.items()
        if belongs_to_selected_output(source)
    }

    publication_plan = PublicationPlan(
        mapping=publication_mapping if publish else {},
        success_message="Movimentação concluída com sucesso.",
        partial_prefix="Movimentação concluída com pendências de publicação.",
        technical_prefix="Movimentação finalizada com falha técnica de publicação.",
    )

    def executar_tarefa_com_retry_http(nome_tarefa, funcao_logica, tentativas=3, espera_segundos=3):
        return executar_tarefa_com_retry_base(
            nome_tarefa,
            funcao_logica,
            logger=logger,
            iniciar_sessao=sessao_http.iniciar,
            tentativas=tentativas,
            espera_segundos=espera_segundos,
        )

    def encerrar_sessoes():
        sessao_http.encerrar()
        encerrar_sessao()

    orchestrator = ReportOrchestrationService(
        logger=logger,
        tracker=tracker,
        iniciar_sessao=sessao_http.iniciar if somente_http else iniciar_sessao,
        executar_tarefa_com_retry=executar_tarefa_com_retry_http if somente_http else executar_tarefa_com_retry,
        encerrar_sessao=encerrar_sessoes,
    )

    result = orchestrator.run(
        tasks=tarefas,
        tracker_output_dir=LOGS_DIR / "relatorios_baixados",
        intermediate_dir=pasta_intermediaria,
        auxiliary_sheet=caminho_planilha_auxiliar,
        publication_plan=publication_plan,
        post_process_dirs=[pasta_intermediaria],
        automatic_repescagem=True,
        protect_artifacts_on_failure=True,
        download_workers=int(download_workers),
    )
    metadata = dict(result.metadata or {})
    metadata["publication_mapping"] = {
        str(source): str(destination)
        for source, destination in publication_mapping.items()
    }
    return ExecutionResult(
        status=result.status,
        message=result.message,
        retry=result.retry,
        metadata=metadata,
    )


def main_local(
    *,
    profile="fluxo_caixa",
    units=None,
    routines=None,
    publish=True,
    download_workers=5,
):
    return main(
        profile=profile,
        date_start=None,
        date_end=None,
        units=units,
        routines=routines,
        publish=publish,
        job_id="",
        download_workers=download_workers,
        use_api_dates=False,
    )

if __name__ == "__main__":
    main_local()
