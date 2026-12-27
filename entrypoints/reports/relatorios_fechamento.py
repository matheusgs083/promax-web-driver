import os
import dotenv
from datetime import datetime, timedelta
from pathlib import Path
import pandas as pd

from core.execution.entrypoint_helpers import (
    encerrar_driver,
    executar_tarefa_com_retry as executar_tarefa_com_retry_base,
    iniciar_sessao_padrao,
)
from core.observability.logger import get_logger
from core.config.project_paths import DATA_DIR, LOGS_DIR
from core.files.nomes_relatorios import nome_arquivo_0512
from core.services.publication_service import PublicationPlan
from core.observability.relatorio_execucao import tracker
from core.services.report_orchestration_service import ReportOrchestrationService, RoutineTask
from core.services.report_post_processing_service import encontrar_primeira_planilha_excel
from core.config.settings import get_settings

from pages.reports.relatorio_030237_page import Relatorio030237Page
from pages.reports.relatorio_120601_page import Relatorio120601Page
from pages.reports.relatorio_0513_page import Relatorio0513Page
from pages.reports.relatorio_120616_page import Relatorio120616Page
from pages.reports.relatorio_0512_page import Relatorio0512Page
from pages.reports.relatorio_150501_page import Relatorio150501Page
from pages.reports.relatorio_020220_page import Relatorio020220Page
from pages.reports.relatorio_020502_page import Relatorio020502Page
from pages.reports.relatorio_120606_page import Relatorio120606Page
from pages.reports.relatorio_140506_page import Relatorio140506Page
from promax_http.integracao import PedidoRelatorio, SessaoHttp, gerar_relatorio_http, rotinas_em_http
from promax_http.receitas import (
    PASSOS_150501,
    campos_020220,
    campos_020502,
    campos_030237,
    campos_0512,
    campos_0513,
    campos_120601,
    campos_120606,
    campos_120616,
    campos_140506,
    campos_150501,
)

dotenv.load_dotenv()
logger = get_logger("MAIN_PROMAX_FECHAMENTO")
settings = get_settings()

driver = None
menu_page = None

hoje = datetime.now()
ontem = hoje - timedelta(days=1)

ano_atual = hoje.strftime('%Y')
mes_atual = hoje.strftime('%m')
mes_ano_atual = hoje.strftime("%m/%Y")
data_hoje_arquivo = hoje.strftime('%d-%m-%Y')
data_ontem_formatada = ontem.strftime('%d/%m/%Y')
primeiro_dia_mes_atual = hoje.replace(day=1).strftime('%d/%m/%Y')

data_ultimo_dia_mes_passado = hoje.replace(day=1) - timedelta(days=1)
ano_mes_passado = data_ultimo_dia_mes_passado.strftime('%Y')
mes_passado = data_ultimo_dia_mes_passado.strftime('%m')
mes_ano_passado = data_ultimo_dia_mes_passado.strftime("%m/%Y")
ultimo_dia_mes_passado = data_ultimo_dia_mes_passado.strftime('%d/%m/%Y')
primeiro_dia_mes_passado = data_ultimo_dia_mes_passado.replace(day=1).strftime('%d/%m/%Y')
ultimo_dia_util_mes_passado = (
    pd.Timestamp(data_ultimo_dia_mes_passado) + pd.offsets.BMonthEnd(0)
).strftime('%d/%m/%Y')

data_ultimo_dia_mes_retrasado = data_ultimo_dia_mes_passado.replace(day=1) - timedelta(days=1)
primeiro_dia_mes_retrasado = data_ultimo_dia_mes_retrasado.replace(day=1).strftime('%d/%m/%Y')

mes_retrasado = data_ultimo_dia_mes_retrasado.strftime('%m')
ano_mes_retrasado = data_ultimo_dia_mes_retrasado.strftime("%m/%Y")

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

def _normalizar_lista_identificadores(valores):
    return [str(valor).strip() for valor in (valores or []) if str(valor).strip()]


def main(
    *,
    units=None,
    routines=None,
    publish=True,
    job_id="",
    download_workers=5,
    **_kwargs,
):
    logger.info("=== INICIANDO ROBÔ PROMAX FECHAMENTO (COM AUTO-RECOVERY) ===")
    logger.info(
        "Grupo de fechamento selecionado: botzapfechamento | rotinas=%s | unidades=%s",
        ", ".join(_normalizar_lista_identificadores(routines)) or "todas",
        ", ".join(_normalizar_lista_identificadores(units)) or "todas",
    )

    def tarefa_0513(unidades_alvo=None):
        janela = menu_page.acessar_rotina("0513")
        page = Relatorio0513Page(janela.driver, janela.handle_menu)
        resultado = page.gerar_relatorio(
            unidade=unidades_alvo,
            opcao_rel="12",
            volume_fin="F",
            tp_equipe="E",
            mes_ano_inicial=mes_ano_passado,
            mes_ano_final=mes_ano_passado,
            quantos_clientes="99999",
            nome_arquivo=f"{ultimo_dia_mes_passado.replace('/','-')} (nUnidade) nomeUnidade0513",
        )
        page.fechar_e_voltar()
        return resultado

    def tarefa_120616(unidades_alvo=None):
        janela = menu_page.acessar_rotina("120616")
        page = Relatorio120616Page(janela.driver, janela.handle_menu)
        resultado = page.gerar_relatorio(
            unidade=unidades_alvo,
            opcao_rel="3",
            mes_ano=mes_ano_passado,
            nome_arquivo=f"{ultimo_dia_mes_passado.replace('/','-')} (nUnidade) 120616_nomeUnidade120616",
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
            ini_vencimento=primeiro_dia_mes_retrasado,
            fim_vencimento=ultimo_dia_mes_passado,
            ini_especie=4,
            fim_especie=4,
            nome_arquivo=f"{ultimo_dia_mes_passado.replace('/','-')} 120601_nomeUnidade120601",
        )
        page.fechar_e_voltar()
        return resultado

    def tarefa_0512(unidades_alvo=None):
        janela = menu_page.acessar_rotina("0512")
        page = Relatorio0512Page(janela.driver, janela.handle_menu)
        resultado = page.gerar_relatorio(
            unidade=unidades_alvo,
            opcao_rel="11",
            ano=ano_mes_passado,
            id_converte_hecto=True,
            nome_arquivo=nome_arquivo_0512(ano_mes_passado),
        )
        page.fechar_e_voltar()
        return resultado

    def tarefa_150501(unidades_alvo=["3610006", "3610007", "3610008"]):
        janela = menu_page.acessar_rotina("150501")
        page = Relatorio150501Page(janela.driver, janela.handle_menu)
        resultado = page.gerar_relatorio(
            unidade=unidades_alvo,
            visao="02",
            periodo="M",
            mes_ano=mes_ano_passado,
            totaliza_periodo=True,
            nome_arquivo=f"{ano_mes_passado}-{mes_passado} nomeUnidade150501",
        )
        page.fechar_e_voltar()
        return resultado
    def tarefa_030237(unidades_alvo=None):
        janela = menu_page.acessar_rotina("030237")
        page = Relatorio030237Page(janela.driver, janela.handle_menu)
        page.subpasta_download = "030237"
        resultado = page.gerar_relatorio(
            unidade=unidades_alvo,
            quebra1="14",
            quebra2="12",
            quebra3="16",
            data_inicial=primeiro_dia_mes_passado,
            data_final=ultimo_dia_mes_passado,
            nome_arquivo=f"{mes_passado}-{ano_mes_passado} nomeUnidade030237",
        )
        page.fechar_e_voltar()
        return resultado

    def tarefa_030237_Giro(unidades_alvo=None):
        janela = menu_page.acessar_rotina("030237")
        page = Relatorio030237Page(janela.driver, janela.handle_menu)
        page.subpasta_download = "030237 Giro"
        resultado = page.gerar_relatorio(
            unidade=unidades_alvo,
            quebra1="14",
            itens="s",
            data_inicial=primeiro_dia_mes_passado,
            data_final=ultimo_dia_mes_passado,
            nome_arquivo=f"{mes_passado}-{ano_mes_passado} nomeUnidade150501",
        )
        page.fechar_e_voltar()
        return resultado

    def tarefa_020220(unidades_alvo=None):
        janela = menu_page.acessar_rotina("020220")
        page = Relatorio020220Page(janela.driver, janela.handle_menu)
        resultado = page.gerar_relatorio(
            unidade=unidades_alvo,
            opcao_rel="01",
            mercadoria_todos=False,
            mercadoria_garrafeira=True,
            mercadoria_vasilhame=True,
            selecao_comodatos="T",
            nome_arquivo="020220 - nomeUnidade020220",
        )
        page.fechar_e_voltar()
        return resultado

    def tarefa_140506(unidades_alvo=None):
        janela = menu_page.acessar_rotina("140506")
        page = Relatorio140506Page(janela.driver, janela.handle_menu)
        page.subpasta_download = "140506"
        resultado = page.gerar_relatorio(
            unidade=unidades_alvo,
            opcao_rel="01",
            tipo_data="C",
            iniDat=primeiro_dia_mes_passado,
            fimDat=ultimo_dia_mes_passado,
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
            iniDat=primeiro_dia_mes_passado,
            fimDat=ultimo_dia_mes_passado,
            nome_arquivo="12,06,06_nUnidade",
        )
        page.fechar_e_voltar()
        return resultado

    def tarefa_020502_fluxodecaixa(unidades_alvo=None):
        janela = menu_page.acessar_rotina("020502")
        page = Relatorio020502Page(janela.driver, janela.handle_menu)
        page.subpasta_download = "020502 fluxo de caixa"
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

    def tarefa_150501_fluxodecaixa(unidades_alvo=None):
        janela = menu_page.acessar_rotina("150501")
        page = Relatorio150501Page(janela.driver, janela.handle_menu)
        page.subpasta_download = "150501 fluxo de caixa"
        resultado = page.gerar_relatorio(
            unidade=unidades_alvo,
            visao="01",
            periodo="M",
            mes_ano=mes_ano_passado,
            totaliza_periodo=True,
            nome_arquivo=f"{ano_mes_passado}-{mes_passado} nomeUnidade150501",
        )
        page.fechar_e_voltar()
        return resultado


    # ------------------------------------------------------------------ HTTP
    # Mesmas tarefas acima, pelo cliente HTTP (sem Edge). Valem quando o grupo
    # botzapfechamento esta em PROMAX_HTTP_GRUPOS. Pastas, nomes e trackers
    # seguem os da versao Edge deste fechamento.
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

    def _pedido(rotina, tracker_name, subpasta, nome_arquivo, campos, **extras):
        return PedidoRelatorio(
            rotina=rotina, tracker_name=tracker_name, subpasta=subpasta,
            nome_arquivo=nome_arquivo, campos=campos, **extras,
        )

    def tarefa_0513_http(unidades_alvo=None):
        return _gerar_http(_pedido(
            "0513", "Rotina 0513", "",
            f"{ultimo_dia_mes_passado.replace('/','-')} (nUnidade) nomeUnidade0513",
            campos_0513(
                opcao_rel="12", volume_fin="F", tp_equipe="E",
                mes_ano_inicial=mes_ano_passado, mes_ano_final=mes_ano_passado, quantos_clientes="99999",
            ),
        ), unidades_alvo)

    def tarefa_120616_http(unidades_alvo=None):
        return _gerar_http(_pedido(
            "120616", "Rotina 120616", "",
            f"{ultimo_dia_mes_passado.replace('/','-')} (nUnidade) 120616_nomeUnidade120616",
            campos_120616(opcao_rel="3", mes_ano=mes_ano_passado),
        ), unidades_alvo)

    def tarefa_120601_http(unidades_alvo=None):
        return _gerar_http(_pedido(
            "120601", "Rotina 120601", "",
            f"{ultimo_dia_mes_passado.replace('/','-')} 120601_nomeUnidade120601",
            campos_120601(
                opcao_rel="01", notas_tit_nao_atualizados=False,
                vencimento_inicial=primeiro_dia_mes_retrasado, vencimento_final=ultimo_dia_mes_passado,
                especie_inicial=4, especie_final=4,
            ),
        ), unidades_alvo)

    def tarefa_0512_http(unidades_alvo=None):
        return _gerar_http(_pedido(
            "0512", "Rotina 0512", "", nome_arquivo_0512(ano_mes_passado),
            campos_0512(opcao_rel="11", ano=ano_mes_passado, converte_hecto=True),
        ), unidades_alvo)

    def tarefa_150501_http(unidades_alvo=["3610006", "3610007", "3610008"]):
        return _gerar_http(_pedido(
            "150501", "Rotina 150501", "", f"{ano_mes_passado}-{mes_passado} nomeUnidade150501",
            campos_150501(visao="02", periodo="M", mes_ano=mes_ano_passado, totaliza_periodo=True),
            passos_previos=PASSOS_150501, opcao_visualizar="1",
        ), unidades_alvo)

    def tarefa_030237_http(unidades_alvo=None):
        return _gerar_http(_pedido(
            "030237", "Rotina 030237", "030237", f"{mes_passado}-{ano_mes_passado} nomeUnidade030237",
            campos_030237(
                quebra1="14", quebra2="12", quebra3="16",
                data_inicial=primeiro_dia_mes_passado, data_final=ultimo_dia_mes_passado,
            ),
        ), unidades_alvo)

    def tarefa_030237_giro_http(unidades_alvo=None):
        # O nome com "nomeUnidade150501" e o mesmo da versao Edge deste fechamento.
        return _gerar_http(_pedido(
            "030237", "Rotina 030237", "030237 Giro", f"{mes_passado}-{ano_mes_passado} nomeUnidade150501",
            campos_030237(
                quebra1="14", itens="S",
                data_inicial=primeiro_dia_mes_passado, data_final=ultimo_dia_mes_passado,
            ),
        ), unidades_alvo)

    def tarefa_020220_http(unidades_alvo=None):
        return _gerar_http(_pedido(
            "020220", "Rotina 020220", "", "020220 - nomeUnidade020220",
            campos_020220(opcao_rel="01", mercadorias={"garrafeira", "vasilhame"}, selecao="T"),
        ), unidades_alvo)

    def tarefa_140506_http(unidades_alvo=None):
        return _gerar_http(_pedido(
            "140506", "Rotina 140506", "140506", "14,05,06_nUnidade",
            campos_140506(
                opcao_rel="01", tipo_data="C",
                data_inicial=primeiro_dia_mes_passado, data_final=ultimo_dia_mes_passado,
            ),
        ), unidades_alvo)

    def tarefa_120606_http(unidades_alvo=None):
        return _gerar_http(_pedido(
            "120606", "Rotina 120606", "120606", "12,06,06_nUnidade",
            campos_120606(
                opcao_rel="01", tipo_data="C",
                data_inicial=primeiro_dia_mes_passado, data_final=ultimo_dia_mes_passado,
                titulos={"normais": True},
            ),
        ), unidades_alvo)

    def tarefa_020502_fluxodecaixa_http(unidades_alvo=None):
        return _gerar_http(_pedido(
            "020502", "Rotina 020502", "020502 fluxo de caixa", "02,05,02_nUnidade",
            campos_020502(
                opcao_rel="1", listar_produtos=True, listar_vasilhames_garrafeiras=False,
                tipo_data="E", periodo_inicial=data_ontem_formatada, periodo_final=data_ontem_formatada,
            ),
        ), unidades_alvo)

    def tarefa_150501_fluxodecaixa_http(unidades_alvo=None):
        return _gerar_http(_pedido(
            "150501", "Rotina 150501", "150501 fluxo de caixa", f"{ano_mes_passado}-{mes_passado} nomeUnidade150501",
            campos_150501(visao="01", periodo="M", mes_ano=mes_ano_passado, totaliza_periodo=True),
            passos_previos=PASSOS_150501, opcao_visualizar="1",
        ), unidades_alvo)

    rotinas_http = {
        "0513": tarefa_0513_http,
        "120616": tarefa_120616_http,
        "120601": tarefa_120601_http,
        "0512": tarefa_0512_http,
        "150501": tarefa_150501_http,
        "030237": tarefa_030237_http,
        "030237_GIRO": tarefa_030237_giro_http,
        "020220": tarefa_020220_http,
        "140506": tarefa_140506_http,
        "120606": tarefa_120606_http,
        "020502_FLUXO_DE_CAIXA": tarefa_020502_fluxodecaixa_http,
        "150501_FLUXO_DE_CAIXA": tarefa_150501_fluxodecaixa_http,
    }
    tarefas = {
        "0513": RoutineTask(key="0513", name="Rotina 0513", runner=tarefa_0513),
        "120616": RoutineTask(key="120616", name="Rotina 120616", runner=tarefa_120616),
        "120601": RoutineTask(key="120601", name="Rotina 120601", runner=tarefa_120601),
        "0512": RoutineTask(key="0512", name="Rotina 0512", runner=tarefa_0512),
        "150501": RoutineTask(key="150501", name="Rotina 150501", runner=tarefa_150501),
        "030237": RoutineTask(key="030237", name="Rotina 030237", runner=tarefa_030237),
        "030237_GIRO": RoutineTask(key="030237_GIRO", name="Rotina 030237 Giro", runner=tarefa_030237_Giro),
        "020220": RoutineTask(key="020220", name="Rotina 020220", runner=tarefa_020220),
        #fluxo de caixa
        "140506": RoutineTask(key="140506", name="Rotina 140506", runner=tarefa_140506),
        "120606": RoutineTask(key="120606", name="Rotina 120606", runner=tarefa_120606),
        "020502_FLUXO_DE_CAIXA": RoutineTask(key="020502_FLUXO_DE_CAIXA", name="Rotina 020502 Fluxo de Caixa", runner=tarefa_020502_fluxodecaixa),
        "150501_FLUXO_DE_CAIXA": RoutineTask(key="150501_FLUXO_DE_CAIXA", name="Rotina 150501 Fluxo de Caixa", runner=tarefa_150501_fluxodecaixa),
    }

    selected_routines = _normalizar_lista_identificadores(routines)
    if selected_routines:
        invalid_routines = [routine for routine in selected_routines if routine not in tarefas]
        if invalid_routines:
            raise ValueError(
                "Rotinas indisponiveis no fechamento: " + ", ".join(invalid_routines)
            )
        tarefas = {routine: tarefas[routine] for routine in selected_routines}


    rotinas_http_ativas = rotinas_em_http("botzapfechamento", list(tarefas), set(rotinas_http))
    somente_http = bool(rotinas_http_ativas) and len(rotinas_http_ativas) == len(tarefas)
    if rotinas_http_ativas:
        logger.info(
            "Rotinas em modo HTTP (sem Edge): %s%s",
            ", ".join(sorted(rotinas_http_ativas)),
            "" if somente_http else ". As demais seguem no Edge.",
        )
        tarefas = {
            key: RoutineTask(key=task.key, name=task.name, runner=rotinas_http[key])
            if key in rotinas_http_ativas else task
            for key, task in tarefas.items()
        }
    selected_units = _normalizar_lista_identificadores(units)
    if selected_units:
        tarefas = {
            key: RoutineTask(
                key=task.key,
                name=task.name,
                runner=lambda unidades=selected_units, original=task.runner: original(unidades),
            )
            for key, task in tarefas.items()
        }

    pasta_intermediaria = Path(settings.download_dir)
    pasta_data = DATA_DIR
    caminho_planilha_auxiliar = encontrar_primeira_planilha_excel(pasta_data)

    meses_pt = {
        "01": "Janeiro", "02": "Fevereiro", "03": "Março", "04": "Abril",
        "05": "Maio", "06": "Junho", "07": "Julho", "08": "Agosto",
        "09": "Setembro", "10": "Outubro", "11": "Novembro", "12": "Dezembro",
    }
    nome_mes_passado = meses_pt[mes_passado]

    publication_plan = PublicationPlan(
        mapping={
            os.path.join(str(pasta_intermediaria), "0513"): fr"\\dc01n\PUBLICO\REVENDA\Power BI\Inadimplência\05.13\{ano_mes_passado}\{mes_passado}. {nome_mes_passado}",
            os.path.join(str(pasta_intermediaria), "120616"): fr"\\dc01n\PUBLICO\REVENDA\Power BI\Inadimplência\12.06.16\{ano_mes_passado}\{mes_passado}. {nome_mes_passado}",
            os.path.join(str(pasta_intermediaria), "120601"): fr"\\dc01n\PUBLICO\REVENDA\Power BI\Inadimplência\12.06.01\{ano_mes_passado}\{mes_passado}. {nome_mes_passado}",
            os.path.join(str(pasta_intermediaria), "0512"): fr"\\dc01n\PUBLICO\REVENDA\Power BI\OBZ\Fato\05.12\{ano_mes_passado}",
            os.path.join(str(pasta_intermediaria), "150501", f"{ano_mes_passado}-{mes_passado} Sousa.csv"): fr"\\dc01n\PUBLICO\REVENDA\Power BI\OBZ\Fato\15.05.01\{ano_mes_passado}\1. SOUSA",
            os.path.join(str(pasta_intermediaria), "150501", f"{ano_mes_passado}-{mes_passado} Itaporanga.csv"): fr"\\dc01n\PUBLICO\REVENDA\Power BI\OBZ\Fato\15.05.01\{ano_mes_passado}\2. ITAPORANGA",
            os.path.join(str(pasta_intermediaria), "150501", f"{ano_mes_passado}-{mes_passado} Patos.csv"): fr"\\dc01n\PUBLICO\REVENDA\Power BI\OBZ\Fato\15.05.01\{ano_mes_passado}\3. PATOS",
            os.path.join(str(pasta_intermediaria), "150501", f"{ano_mes_passado}-{mes_passado} Sumé.csv"): fr"\\dc01n\PUBLICO\REVENDA\Power BI\OBZ\Fato\15.05.01\{ano_mes_passado}\4. SUMÉ",
            os.path.join(str(pasta_intermediaria), "150501", f"{ano_mes_passado}-{mes_passado} Guarabira.csv"): fr"\\dc01n\PUBLICO\REVENDA\Power BI\OBZ\Fato\15.05.01\{ano_mes_passado}\5. GUARABIRA",
            os.path.join(str(pasta_intermediaria), "150501", f"{ano_mes_passado}-{mes_passado} Brumado.csv"): fr"\\dc01n\PUBLICO\REVENDA\Power BI\OBZ\Fato\15.05.01\{ano_mes_passado}\6. BRUMADO",
            os.path.join(str(pasta_intermediaria), "150501", f"{ano_mes_passado}-{mes_passado} Barra.csv"): fr"\\dc01n\PUBLICO\REVENDA\Power BI\OBZ\Fato\15.05.01\{ano_mes_passado}\7. BARRA",
            os.path.join(str(pasta_intermediaria), "150501", f"{ano_mes_passado}-{mes_passado} Caculé.csv"): fr"\\dc01n\PUBLICO\REVENDA\Power BI\OBZ\Fato\15.05.01\{ano_mes_passado}\8. CACULÉ",
            os.path.join(str(pasta_intermediaria), "030237"): r"\\dc01n\PUBLICO\REVENDA\Power BI\ADF",
            os.path.join(str(pasta_intermediaria), "030237 Giro", f"{mes_passado}-{ano_mes_passado} Sousa.csv"): fr"\\dc01n\PUBLICO\REVENDA\Power BI\Giro\Fato\03.02.37\Total\{ano_mes_passado}\01. Sousa",
            os.path.join(str(pasta_intermediaria), "030237 Giro", f"{mes_passado}-{ano_mes_passado} Itaporanga.csv"): fr"\\dc01n\PUBLICO\REVENDA\Power BI\Giro\Fato\03.02.37\Total\{ano_mes_passado}\02. Itaporanga",
            os.path.join(str(pasta_intermediaria), "030237 Giro", f"{mes_passado}-{ano_mes_passado} Patos.csv"): fr"\\dc01n\PUBLICO\REVENDA\Power BI\Giro\Fato\03.02.37\Total\{ano_mes_passado}\03. Patos",
            os.path.join(str(pasta_intermediaria), "030237 Giro", f"{mes_passado}-{ano_mes_passado} Sumé.csv"): fr"\\dc01n\PUBLICO\REVENDA\Power BI\Giro\Fato\03.02.37\Total\{ano_mes_passado}\04. Sumé",
            os.path.join(str(pasta_intermediaria), "030237 Giro", f"{mes_passado}-{ano_mes_passado} Guarabira.csv"): fr"\\dc01n\PUBLICO\REVENDA\Power BI\Giro\Fato\03.02.37\Total\{ano_mes_passado}\05. Guarabira",
            os.path.join(str(pasta_intermediaria), "030237 Giro", f"{mes_passado}-{ano_mes_passado} Brumado.csv"): fr"\\dc01n\PUBLICO\REVENDA\Power BI\Giro\Fato\03.02.37\Total\{ano_mes_passado}\06. Brumado",
            os.path.join(str(pasta_intermediaria), "030237 Giro", f"{mes_passado}-{ano_mes_passado} Barra.csv"): fr"\\dc01n\PUBLICO\REVENDA\Power BI\Giro\Fato\03.02.37\Total\{ano_mes_passado}\07. Barra",
            os.path.join(str(pasta_intermediaria), "030237 Giro", f"{mes_passado}-{ano_mes_passado} Caculé.csv"): fr"\\dc01n\PUBLICO\REVENDA\Power BI\Giro\Fato\03.02.37\Total\{ano_mes_passado}\08. Caculé",
            os.path.join(str(pasta_intermediaria), "140506"): fr"\\dc01n\PUBLICO\REVENDA\Power BI\Fluxo de Caixa\{ano_mes_passado}\{mes_passado}. {nome_mes_passado}",
            os.path.join(str(pasta_intermediaria), "120606"): fr"\\dc01n\PUBLICO\REVENDA\Power BI\Fluxo de Caixa\{ano_mes_passado}\{mes_passado}. {nome_mes_passado}",
            os.path.join(str(pasta_intermediaria), "020502 fluxo de caixa"): fr"\\dc01n\PUBLICO\REVENDA\Power BI\Fluxo de Caixa\{ano_mes_passado}\{mes_passado}. {nome_mes_passado}",
            os.path.join(str(pasta_intermediaria), "150501 fluxo de caixa"): fr"\\dc01n\PUBLICO\REVENDA\Power BI\Fluxo de Caixa\{ano_mes_passado}\{mes_passado}. {nome_mes_passado}",
        },
        success_message="Movimentação concluída com sucesso.",
        partial_prefix="Movimentação concluída com pendências de publicação.",
        technical_prefix="Movimentação finalizada com falha técnica de publicação.",
    ) if publish else None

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
    return orchestrator.run(
        tasks=tarefas,
        tracker_output_dir=LOGS_DIR / "relatorios_baixados",
        intermediate_dir=pasta_intermediaria,
        auxiliary_sheet=caminho_planilha_auxiliar,
        publication_plan=publication_plan,
        automatic_repescagem=True,
        download_workers=download_workers,
    )

if __name__ == "__main__":
    main()
