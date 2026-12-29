from __future__ import annotations

import shutil
from pathlib import Path

from core.execution.execution_result import ExecutionResult, ExecutionStatus
from core.services.publication_service import PublicationPlan
from core.services.report_orchestration_service import ReportOrchestrationService, RoutineTask


class DummyLogger:
    def info(self, *_args, **_kwargs):
        return None

    def warning(self, *_args, **_kwargs):
        return None

    def error(self, *_args, **_kwargs):
        return None

    def critical(self, *_args, **_kwargs):
        return None


class FakeTracker:
    def __init__(self, registros=None):
        self.registros = list(registros or [])

    def gerar_csv(self, _destino):
        return None


def test_repescagem_automatica_reexecuta_apenas_unidades_falhas():
    chamadas_runner = []
    chamadas_retry = []
    tracker = FakeTracker(
        [
            {"Status": "FALHA DOWNLOAD", "Rotina": "Rotina 120601", "Unidade": "3610007"},
            {"Status": "SUCESSO", "Rotina": "Rotina 120601", "Unidade": "3610008"},
        ]
    )

    service = ReportOrchestrationService(
        logger=DummyLogger(),
        tracker=tracker,
        iniciar_sessao=lambda: None,
        executar_tarefa_com_retry=lambda nome, funcao: chamadas_retry.append((nome, funcao())),
        encerrar_sessao=lambda: None,
    )
    tarefas = {
        "120601": RoutineTask(
            key="120601",
            name="Rotina 120601",
            runner=lambda unidades=None: chamadas_runner.append(unidades),
        )
    }

    resultado = service.executar_repescagem_automatica(tarefas)

    assert resultado.status == ExecutionStatus.SUCCESS
    assert chamadas_retry == [("Rotina 120601 (REPESCAGEM)", None)]
    assert chamadas_runner == [["3610007"]]


def test_repescagem_distingue_duas_variantes_020220_pelo_nome_exato():
    chamadas = []
    tracker = FakeTracker(
        [
            {
                "Status": "FALHA DOWNLOAD",
                "Rotina": "Rotina 020220 Auditool",
                "Unidade": "3610006",
            },
            {
                "Status": "ERRO SISTEMA",
                "Rotina": "Rotina 020220 Recolhas",
                "Unidade": "3610008",
            },
        ]
    )
    service = ReportOrchestrationService(
        logger=DummyLogger(),
        tracker=tracker,
        iniciar_sessao=lambda: None,
        executar_tarefa_com_retry=lambda nome, funcao: (nome, funcao()),
        encerrar_sessao=lambda: None,
    )
    tarefas = {
        "020220_AUDITOOL": RoutineTask(
            key="020220_AUDITOOL",
            name="Rotina 020220 Auditool",
            runner=lambda unidades=None: chamadas.append(("auditool", unidades)),
        ),
        "020220_RECOLHAS": RoutineTask(
            key="020220_RECOLHAS",
            name="Rotina 020220 Recolhas",
            runner=lambda unidades=None: chamadas.append(("recolhas", unidades)),
        ),
    }

    resultado = service.executar_repescagem_automatica(tarefas)

    assert resultado.status == ExecutionStatus.SUCCESS
    assert chamadas == [
        ("auditool", ["3610006"]),
        ("recolhas", ["3610008"]),
    ]


def test_repescagem_legada_nao_escolhe_variante_020220_ambiguamente():
    tracker = FakeTracker(
        [
            {
                "Status": "FALHA DOWNLOAD",
                "Rotina": "Rotina 020220",
                "Unidade": "3610006",
            }
        ]
    )
    service = ReportOrchestrationService(
        logger=DummyLogger(),
        tracker=tracker,
        iniciar_sessao=lambda: None,
        executar_tarefa_com_retry=lambda _nome, funcao: funcao(),
        encerrar_sessao=lambda: None,
    )
    tarefas = {
        "020220_AUDITOOL": RoutineTask(
            key="020220_AUDITOOL",
            name="Rotina 020220 Auditool",
            runner=lambda _unidades=None: None,
        ),
        "020220_RECOLHAS": RoutineTask(
            key="020220_RECOLHAS",
            name="Rotina 020220 Recolhas",
            runner=lambda _unidades=None: None,
        ),
    }

    assert service._coletar_falhas_por_rotina(tarefas) == {}


def test_execucao_normal_preserva_defaults_do_runner():
    chamadas_runner = []
    service = ReportOrchestrationService(
        logger=DummyLogger(),
        tracker=FakeTracker(),
        iniciar_sessao=lambda: None,
        executar_tarefa_com_retry=lambda _nome, funcao: funcao(),
        encerrar_sessao=lambda: None,
    )
    tarefas = {
        "030237": RoutineTask(
            key="030237",
            name="Rotina 030237 Giro",
            runner=lambda unidades=("3610006", "3610007"): chamadas_runner.append(unidades),
        )
    }

    resultado = service.executar_rotinas(tarefas)

    assert resultado.status == ExecutionStatus.SUCCESS
    assert chamadas_runner == [("3610006", "3610007")]


def test_execucao_normal_reflete_falha_retornada_pela_tarefa():
    service = ReportOrchestrationService(
        logger=DummyLogger(),
        tracker=FakeTracker(),
        iniciar_sessao=lambda: None,
        executar_tarefa_com_retry=lambda _nome, funcao: funcao(),
        encerrar_sessao=lambda: None,
    )
    tarefas = {
        "030206_BOT": RoutineTask(
            key="030206_BOT",
            name="Rotina 030206 Bot",
            runner=lambda _unidades=None: ExecutionResult(
                status=ExecutionStatus.TECHNICAL_FAILURE,
                message="SEM_DOWNLOAD_030206",
                retry=True,
            ),
        )
    }

    resultado = service.executar_rotinas(tarefas)

    assert resultado.status == ExecutionStatus.TECHNICAL_FAILURE
    assert "SEM_DOWNLOAD_030206" in resultado.message


def test_run_protege_artefatos_quando_execucao_falha(monkeypatch):
    pasta_base = Path.cwd() / ".test_tmp_orquestrador"
    shutil.rmtree(pasta_base, ignore_errors=True)
    pasta_base.mkdir(parents=True, exist_ok=True)
    try:
        tracker = FakeTracker()
        service = ReportOrchestrationService(
            logger=DummyLogger(),
            tracker=tracker,
            iniciar_sessao=lambda: None,
            executar_tarefa_com_retry=lambda _nome, funcao: funcao(),
            encerrar_sessao=lambda: None,
        )
        tarefas = {
            "120601": RoutineTask(
                key="120601",
                name="Rotina 120601",
                runner=lambda _unidades=None: (_ for _ in ()).throw(RuntimeError("falha fatal")),
            )
        }
        chamadas = {"pos": 0, "pub": 0}

        monkeypatch.setattr(
            "core.services.report_orchestration_service.exportar_tracker_csv",
            lambda *_args, **_kwargs: ExecutionResult(
                status=ExecutionStatus.SUCCESS,
                message="tracker exportado",
            ),
        )

        def fake_higienizar(*_args, **_kwargs):
            chamadas["pos"] += 1
            return ExecutionResult(status=ExecutionStatus.SUCCESS, message="ok")

        monkeypatch.setattr(
            "core.services.report_orchestration_service.higienizar_relatorios_intermediarios",
            fake_higienizar,
        )

        def fake_publicar(_self, _plan):
            chamadas["pub"] += 1
            return ExecutionResult(status=ExecutionStatus.SUCCESS, message="ok")

        monkeypatch.setattr(ReportOrchestrationService, "publicar", fake_publicar)

        resultado = service.run(
            tasks=tarefas,
            tracker_output_dir=pasta_base / "tracker",
            intermediate_dir=pasta_base / "intermediario",
            publication_plan=PublicationPlan(mapping={"origem": "destino"}),
            protect_artifacts_on_failure=True,
        )

        assert resultado.status == ExecutionStatus.TECHNICAL_FAILURE
        assert chamadas == {"pos": 0, "pub": 0}
    finally:
        shutil.rmtree(pasta_base, ignore_errors=True)






def _servico_com_repescagem(resultados_por_chamada, tracker, publicacoes):
    chamadas = iter(resultados_por_chamada)

    service = ReportOrchestrationService(
        logger=DummyLogger(),
        tracker=tracker,
        iniciar_sessao=lambda: None,
        executar_tarefa_com_retry=lambda nome, funcao: (funcao(), next(chamadas))[1],
        encerrar_sessao=lambda: None,
    )
    service.publicar = lambda plano: publicacoes.append(plano) or ExecutionResult(
        status=ExecutionStatus.SUCCESS, message="publicado"
    )
    return service


def _run_protegido(service, tarefas, tmp_path, monkeypatch, **extra):
    import core.services.report_download_service as downloads
    import core.services.report_orchestration_service as orquestracao

    ok = ExecutionResult(status=ExecutionStatus.SUCCESS, message="ok")
    monkeypatch.setattr(orquestracao, "higienizar_relatorios_intermediarios", lambda *_a, **_k: ok)
    monkeypatch.setattr(orquestracao, "exportar_tracker_csv", lambda *_a, **_k: ok)
    monkeypatch.setattr(downloads, "ativar_pool_downloads", lambda **_k: None)
    monkeypatch.setattr(downloads, "aguardar_downloads_pendentes", lambda: ok)
    monkeypatch.setattr(downloads, "desativar_pool_downloads", lambda: None)
    return service.run(
        tasks=tarefas,
        tracker_output_dir=tmp_path,
        intermediate_dir=tmp_path,
        publication_plan="plano",
        automatic_repescagem=True,
        protect_artifacts_on_failure=True,
        **extra,
    )


def test_repescagem_que_resolve_as_falhas_libera_a_publicacao(tmp_path, monkeypatch):
    publicacoes = []
    tracker = FakeTracker([{"Status": "ERRO SISTEMA", "Rotina": "Rotina 030237", "Unidade": "3610006"}])
    service = _servico_com_repescagem(
        [
            ExecutionResult(status=ExecutionStatus.SUCCESS, message="8/8"),
            ExecutionResult(status=ExecutionStatus.PARTIAL_SUCCESS, message="6/8"),
            ExecutionResult(status=ExecutionStatus.SUCCESS, message="2/2"),
        ],
        tracker,
        publicacoes,
    )
    tarefas = {
        "031120": RoutineTask(key="031120", name="Rotina 031120", runner=lambda unidades=None: None),
        "030237": RoutineTask(key="030237", name="Rotina 030237", runner=lambda unidades=None: None),
    }

    resultado = _run_protegido(service, tarefas, tmp_path, monkeypatch)

    assert resultado.status == ExecutionStatus.SUCCESS
    assert publicacoes == ["plano"]


def test_repescagem_que_continua_parcial_mantem_a_protecao(tmp_path, monkeypatch):
    publicacoes = []
    tracker = FakeTracker([{"Status": "ERRO SISTEMA", "Rotina": "Rotina 030237", "Unidade": "3610006"}])
    service = _servico_com_repescagem(
        [
            ExecutionResult(status=ExecutionStatus.PARTIAL_SUCCESS, message="6/8"),
            ExecutionResult(status=ExecutionStatus.PARTIAL_SUCCESS, message="1/2"),
        ],
        tracker,
        publicacoes,
    )
    tarefas = {"030237": RoutineTask(key="030237", name="Rotina 030237", runner=lambda unidades=None: None)}

    resultado = _run_protegido(service, tarefas, tmp_path, monkeypatch)

    assert resultado.status == ExecutionStatus.PARTIAL_SUCCESS
    assert publicacoes == []


class LoginRecusado(RuntimeError):
    pass


def _servico_que_lanca(falhas, publicacoes, executadas):
    def executar(nome, _funcao):
        executadas.append(nome)
        for trecho, erro in falhas.items():
            if trecho in nome:
                raise erro
        return ExecutionResult(status=ExecutionStatus.SUCCESS, message="8/8")

    service = _servico_com_repescagem([], FakeTracker(), publicacoes)
    service.executar_tarefa_com_retry = executar
    return service


def _titulos_e_boletos():
    return {
        "030206_BOT": RoutineTask(key="030206_BOT", name="Rotina 030206 Bot", runner=lambda u=None: None),
        "120601_BOT": RoutineTask(key="120601_BOT", name="Rotina 120601 Bot", runner=lambda u=None: None),
    }


def test_boleto_com_erro_nao_impede_os_titulos(tmp_path, monkeypatch):
    publicacoes, executadas = [], []
    service = _servico_que_lanca({"030206": RuntimeError("sem PDF")}, publicacoes, executadas)

    resultado = _run_protegido(service, _titulos_e_boletos(), tmp_path, monkeypatch, publicar_parcial=True)

    assert resultado.status == ExecutionStatus.PARTIAL_SUCCESS
    assert "sem PDF" in resultado.message
    assert publicacoes == ["plano"]
    assert "Rotina 120601 Bot" in executadas


def test_repescagem_que_falha_mantem_as_unidades_boas(tmp_path, monkeypatch):
    publicacoes = []
    service = _servico_que_lanca({"REPESCAGEM": RuntimeError("0/1")}, publicacoes, [])
    service.tracker = FakeTracker([{"Status": "ERRO SISTEMA", "Rotina": "Rotina 030206 Bot", "Unidade": "0640001"}])

    resultado = _run_protegido(service, _titulos_e_boletos(), tmp_path, monkeypatch, publicar_parcial=True)

    assert resultado.ok or resultado.status == ExecutionStatus.PARTIAL_SUCCESS
    assert publicacoes == ["plano"]


def test_parcial_nao_publica_quando_tudo_falhou(tmp_path, monkeypatch):
    publicacoes = []
    service = _servico_que_lanca({"Rotina": RuntimeError("fora do ar")}, publicacoes, [])

    resultado = _run_protegido(service, _titulos_e_boletos(), tmp_path, monkeypatch, publicar_parcial=True)

    assert resultado.status == ExecutionStatus.TECHNICAL_FAILURE
    assert publicacoes == []


def test_login_recusado_para_na_primeira_rotina(tmp_path, monkeypatch):
    publicacoes, executadas = [], []
    service = _servico_que_lanca({"Rotina": LoginRecusado("senha")}, publicacoes, executadas)

    resultado = _run_protegido(service, _titulos_e_boletos(), tmp_path, monkeypatch, publicar_parcial=True)

    assert resultado.status == ExecutionStatus.TECHNICAL_FAILURE
    assert executadas == ["Rotina 030206 Bot"]
    assert publicacoes == []


def test_sem_publicar_parcial_o_comportamento_antigo_continua(tmp_path, monkeypatch):
    publicacoes = []
    service = _servico_que_lanca({"030206": RuntimeError("sem PDF")}, publicacoes, [])

    resultado = _run_protegido(service, _titulos_e_boletos(), tmp_path, monkeypatch)

    assert resultado.status == ExecutionStatus.TECHNICAL_FAILURE
    assert publicacoes == []
