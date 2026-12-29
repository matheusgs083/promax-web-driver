from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from core.execution.execution_result import ExecutionResult, ExecutionStatus
from core.services.publication_service import PublicationPlan, publicar_mapeamento_relatorios
from core.services.report_post_processing_service import exportar_tracker_csv, higienizar_relatorios_intermediarios


@dataclass(frozen=True)
class RoutineTask:
    key: str
    name: str
    runner: Callable[[list[str] | None], object]


class ReportOrchestrationService:
    def __init__(
        self,
        *,
        logger,
        tracker,
        iniciar_sessao,
        executar_tarefa_com_retry,
        encerrar_sessao,
    ) -> None:
        self.logger = logger
        self.tracker = tracker
        self.iniciar_sessao = iniciar_sessao
        self.executar_tarefa_com_retry = executar_tarefa_com_retry
        self.encerrar_sessao = encerrar_sessao
        # Resultado da primeira tentativa de cada rotina, atualizado quando a
        # repescagem automatica resolve as unidades que falharam.
        self._resultados_por_tarefa: dict[str, ExecutionResult] = {}
        self._isolar_rotinas = False

    def run(
        self,
        *,
        tasks: dict[str, RoutineTask],
        tracker_output_dir,
        intermediate_dir,
        auxiliary_sheet=None,
        publication_plan: PublicationPlan | None = None,
        post_process_dirs: list[str | Path] | tuple[str | Path, ...] | None = None,
        run_initial_execution: bool = True,
        automatic_repescagem: bool = False,
        manual_repescagem: dict[str, list[str]] | None = None,
        protect_artifacts_on_failure: bool = False,
        download_workers: int = 5,
        download_html_retries: int = 1,
        publicar_parcial: bool = False,
    ) -> ExecutionResult:
        """Executa as rotinas, trata os arquivos e publica.

        Com ``publicar_parcial`` uma rotina (ou unidade) que falha nao descarta
        o que as outras baixaram: o job termina como sucesso parcial. Sem isso,
        um unico PDF de boleto com erro deixava os titulos parados por dias.
        """
        self._isolar_rotinas = publicar_parcial
        execution_result = ExecutionResult(
            status=ExecutionStatus.SUCCESS,
            message="Execucao principal concluida.",
        )
        download_result = ExecutionResult(
            status=ExecutionStatus.SUCCESS,
            message="Nenhum download HTTP pendente.",
        )
        pool_downloads_ativo = False

        try:
            from core.services.report_download_service import ativar_pool_downloads

            ativar_pool_downloads(
                max_workers=download_workers,
                max_retentativas_html=download_html_retries,
            )
            pool_downloads_ativo = True

            if tasks or manual_repescagem:
                self.iniciar_sessao()

            if run_initial_execution:
                execution_result = self.executar_rotinas(tasks)

            if automatic_repescagem:
                automatic_result = self.executar_repescagem_automatica(tasks)
                if run_initial_execution and self._resultados_por_tarefa:
                    # A repescagem substitui o resultado da rotina que ela
                    # resolveu. Sem isso, a falha da primeira tentativa
                    # continuava valendo e o job cancelava a publicacao
                    # mesmo com todas as unidades baixadas.
                    execution_result = self._merge_results(
                        *self._resultados_por_tarefa.values(),
                        success_message=f"{len(tasks)} rotina(s) executada(s) com sucesso.",
                    )
                execution_result = self._merge_results(
                    execution_result,
                    automatic_result,
                    success_message="Execucao e repescagem automatica concluidas.",
                )

            if manual_repescagem:
                manual_result = self.executar_repescagem_manual(tasks, manual_repescagem)
                execution_result = self._merge_results(
                    execution_result,
                    manual_result,
                    success_message="Execucao manual de repescagem concluida.",
                )
        except Exception as exc:
            self.logger.critical(f"ERRO FATAL NA ORQUESTRACAO DE RELATORIOS: {exc}", exc_info=True)
            execution_result = ExecutionResult(
                status=ExecutionStatus.TECHNICAL_FAILURE,
                message=f"Falha critica na execucao das rotinas: {exc}",
            )
        finally:
            if pool_downloads_ativo:
                try:
                    from core.services.report_download_service import (
                        aguardar_downloads_pendentes,
                        desativar_pool_downloads,
                    )

                    self.logger.info(
                        "Aguardando a fila HTTP concluir antes de encerrar a sessão e processar os arquivos."
                    )
                    download_result = aguardar_downloads_pendentes()
                except Exception as exc:
                    self.logger.error(
                        "Falha ao aguardar a fila de downloads HTTP: %s",
                        exc,
                        exc_info=True,
                    )
                    download_result = ExecutionResult(
                        status=ExecutionStatus.TECHNICAL_FAILURE,
                        message=f"Falha na fila de downloads HTTP: {exc}",
                    )
                finally:
                    try:
                        desativar_pool_downloads()
                    except Exception as exc:
                        self.logger.error(
                            "Falha ao encerrar o pool de downloads HTTP: %s",
                            exc,
                            exc_info=True,
                        )
                        download_result = self._merge_results(
                            download_result,
                            ExecutionResult(
                                status=ExecutionStatus.TECHNICAL_FAILURE,
                                message=f"Falha ao encerrar o pool HTTP: {exc}",
                            ),
                            success_message="Fila de downloads HTTP concluida.",
                        )
            self.encerrar_sessao()

        execution_result = self._merge_results(
            execution_result,
            download_result,
            success_message="Execucao das rotinas e downloads HTTP concluida.",
        )

        if publicar_parcial and self._pode_publicar_parcial(execution_result, download_result):
            self.logger.warning(
                "Parte das rotinas falhou. O que foi baixado sera publicado. %s",
                execution_result.message,
            )
            execution_result = ExecutionResult(
                status=ExecutionStatus.PARTIAL_SUCCESS,
                message=execution_result.message,
                metadata=execution_result.metadata,
            )
            protect_artifacts_on_failure = False

        tracker_result = exportar_tracker_csv(self.tracker, tracker_output_dir, self.logger)

        if protect_artifacts_on_failure and not execution_result.ok:
            self.logger.warning(
                "Execucao abortada precocemente. Pos-processamento e publicacao foram cancelados para proteger os artefatos."
            )
            return self._merge_results(
                execution_result,
                tracker_result,
                success_message="Job finalizado sem pos-processamento.",
            )

        post_process_targets = list(post_process_dirs or (intermediate_dir,))
        post_process_results = [
            higienizar_relatorios_intermediarios(
                target_dir,
                auxiliary_sheet,
                self.logger,
            )
            for target_dir in post_process_targets
        ]
        publication_result = self.publicar(publication_plan)
        return self._merge_results(
            execution_result,
            tracker_result,
            *post_process_results,
            publication_result,
            success_message="Job concluido com sucesso, incluindo pos-processamento e publicacao.",
        )

    def executar_rotinas(self, tasks: dict[str, RoutineTask]) -> ExecutionResult:
        if not tasks:
            mensagem = "Nenhuma rotina configurada para execucao."
            self.logger.info(mensagem)
            return ExecutionResult(status=ExecutionStatus.SUCCESS, message=mensagem)

        self.logger.info("================ FASE: EXECUCAO DAS ROTINAS ================")
        self._resultados_por_tarefa = {}
        resultados: list[ExecutionResult] = []
        for task in tasks.values():
            resultado = self._executar_isolada(task.name, lambda runner=task.runner: runner())
            if isinstance(resultado, ExecutionResult):
                resultados.append(resultado)
                self._resultados_por_tarefa[task.key] = resultado

        if not resultados:
            return ExecutionResult(
                status=ExecutionStatus.SUCCESS,
                message=f"{len(tasks)} rotina(s) executada(s) com sucesso.",
            )

        return self._merge_results(
            *resultados,
            success_message=f"{len(tasks)} rotina(s) executada(s) com sucesso.",
        )

    def _executar_isolada(self, nome: str, funcao: Callable[[], object]):
        """Roda uma rotina; com isolamento, a excecao vira resultado de falha."""
        if not self._isolar_rotinas:
            return self.executar_tarefa_com_retry(nome, funcao)
        try:
            return self.executar_tarefa_com_retry(nome, funcao)
        except Exception as exc:
            # Login recusado vale para todas: insistir rotina a rotina so
            # arriscaria bloquear o usuario no Promax.
            if type(exc).__name__ == "LoginRecusado":
                raise
            self.logger.error("%s falhou; as demais rotinas continuam. Detalhe: %s", nome, exc)
            return ExecutionResult(status=ExecutionStatus.TECHNICAL_FAILURE, message=str(exc))

    def _pode_publicar_parcial(
        self, execucao: ExecutionResult, downloads: ExecutionResult
    ) -> bool:
        aproveitaveis = {ExecutionStatus.SUCCESS, ExecutionStatus.PARTIAL_SUCCESS}
        return (
            not execucao.ok
            and downloads.ok
            and any(r.status in aproveitaveis for r in self._resultados_por_tarefa.values())
        )

    def executar_repescagem_automatica(self, tasks: dict[str, RoutineTask]) -> ExecutionResult:
        falhas_por_rotina = self._coletar_falhas_por_rotina(tasks)
        if not falhas_por_rotina:
            mensagem = "Nenhuma falha detectada para repescagem automatica."
            self.logger.info(mensagem)
            return ExecutionResult(status=ExecutionStatus.SUCCESS, message=mensagem)

        self.logger.info("================ FASE: REPESCAGEM AUTOMATICA ===============")
        self.logger.info(f"Falhas detectadas! Iniciando retentativas: {falhas_por_rotina}")

        resolvidas = 0
        for key, unidades_com_erro in falhas_por_rotina.items():
            task = tasks[key]
            if unidades_com_erro == ["TODAS"] or len(unidades_com_erro) == 0:
                self.logger.info(f">>> Retentando {task.name} para TODAS as unidades")
                resultado = self._executar_isolada(
                    f"{task.name} (REPESCAGEM)", lambda runner=task.runner: runner()
                )
            else:
                self.logger.info(f">>> Retentando {task.name} apenas para as unidades: {unidades_com_erro}")
                resultado = self._executar_isolada(
                    f"{task.name} (REPESCAGEM)",
                    lambda runner=task.runner, unidades=unidades_com_erro: runner(unidades),
                )
            if isinstance(resultado, ExecutionResult) and resultado.ok and key in self._resultados_por_tarefa:
                anterior = self._resultados_por_tarefa[key]
                if not anterior.ok:
                    self._resultados_por_tarefa[key] = ExecutionResult(
                        status=ExecutionStatus.SUCCESS,
                        message=f"{task.name}: falhas resolvidas na repescagem automatica. {resultado.message}",
                        metadata=anterior.metadata,
                    )
                    resolvidas += 1
                    self.logger.info(f"{task.name}: repescagem resolveu as falhas da primeira tentativa.")

        return ExecutionResult(
            status=ExecutionStatus.SUCCESS,
            message=(
                f"Repescagem automatica executada para {len(falhas_por_rotina)} rotina(s); "
                f"{resolvidas} resolvida(s)."
            ),
        )

    def executar_repescagem_manual(
        self,
        tasks: dict[str, RoutineTask],
        manual_repescagem: dict[str, list[str]],
    ) -> ExecutionResult:
        if not manual_repescagem:
            mensagem = "Nenhum alvo configurado para repescagem manual."
            self.logger.info(mensagem)
            return ExecutionResult(status=ExecutionStatus.SUCCESS, message=mensagem)

        faltantes = [key for key in manual_repescagem if key not in tasks]
        if faltantes:
            return ExecutionResult(
                status=ExecutionStatus.TECHNICAL_FAILURE,
                message=f"Rotinas nao encontradas para repescagem manual: {faltantes}",
            )

        self.logger.info("================ FASE: REPESCAGEM MANUAL ===============")
        for key, unidades_alvo in manual_repescagem.items():
            task = tasks[key]
            self.logger.info(f">>> Executando {task.name} apenas para as unidades: {unidades_alvo}")
            self.executar_tarefa_com_retry(
                f"{task.name} (REPESCAGEM)",
                lambda runner=task.runner, unidades=unidades_alvo: runner(unidades),
            )

        return ExecutionResult(
            status=ExecutionStatus.SUCCESS,
            message=f"Repescagem manual executada para {len(manual_repescagem)} rotina(s).",
        )

    def publicar(self, publication_plan: PublicationPlan | None) -> ExecutionResult:
        if not publication_plan or not publication_plan.mapping:
            mensagem = "Nenhum mapeamento de publicacao configurado."
            self.logger.info(mensagem)
            return ExecutionResult(status=ExecutionStatus.SUCCESS, message=mensagem)

        self.logger.info("================ FASE: PUBLICACAO ===============")
        return publicar_mapeamento_relatorios(
            self.logger,
            publication_plan.mapping,
            success_message=publication_plan.success_message,
            partial_prefix=publication_plan.partial_prefix,
            technical_prefix=publication_plan.technical_prefix,
        )

    def _coletar_falhas_por_rotina(self, tasks: dict[str, RoutineTask]) -> dict[str, list[str]]:
        falhas_por_rotina: dict[str, list[str]] = {}
        status_sem_repescagem = {"SEM CONTEUDO", "SEM CONTEÚDO", "SEM DADOS"}
        for registro in getattr(self.tracker, "registros", []):
            status = str(registro.get("Status", "")).strip().upper()
            rotina_registrada = registro.get("Rotina", "")
            unidade_falhou = str(registro.get("Unidade", "TODAS")).strip()

            if status == "SUCESSO" or rotina_registrada == "RESUMO FINAL":
                continue
            if status in status_sem_repescagem:
                self.logger.info(
                    "Ignorando registro sem repescagem: rotina=%s unidade=%s status=%s",
                    rotina_registrada,
                    unidade_falhou,
                    status,
                )
                continue

            key = self._resolver_chave_rotina(rotina_registrada, tasks)
            if not key:
                continue

            falhas_por_rotina.setdefault(key, [])

            if unidade_falhou == "TODAS":
                falhas_por_rotina[key] = ["TODAS"]
                continue

            if "TODAS" in falhas_por_rotina[key]:
                continue

            if unidade_falhou not in falhas_por_rotina[key]:
                falhas_por_rotina[key].append(unidade_falhou)

        return falhas_por_rotina

    @classmethod
    def _resolver_chave_rotina(
        cls,
        nome_rotina,
        tasks: dict[str, RoutineTask],
    ) -> str | None:
        nome_normalizado = str(nome_rotina or "").strip()
        if not nome_normalizado:
            return None

        for key, task in tasks.items():
            if task.name == nome_normalizado:
                return key

        legacy_key = cls._extrair_chave_rotina(nome_rotina)
        return legacy_key if legacy_key in tasks else None

    @staticmethod
    def _extrair_chave_rotina(nome_rotina) -> str | None:
        if not nome_rotina:
            return None
        match = re.search(r"\b(\d{4,6})\b", str(nome_rotina))
        return match.group(1) if match else None

    @staticmethod
    def _merge_results(*results: ExecutionResult, success_message: str) -> ExecutionResult:
        status_final = ExecutionStatus.SUCCESS
        detalhes: list[str] = []
        metadata: dict[str, object] = {}

        for result in results:
            if not result:
                continue
            if result.metadata:
                metadata.update(result.metadata)

            if result.status in {ExecutionStatus.ABORTED, ExecutionStatus.TECHNICAL_FAILURE}:
                status_final = ExecutionStatus.TECHNICAL_FAILURE
            elif (
                result.status is ExecutionStatus.BUSINESS_FAILURE
                and status_final is not ExecutionStatus.TECHNICAL_FAILURE
            ):
                status_final = ExecutionStatus.BUSINESS_FAILURE
            elif (
                result.status is ExecutionStatus.PARTIAL_SUCCESS
                and status_final is ExecutionStatus.SUCCESS
            ):
                status_final = ExecutionStatus.PARTIAL_SUCCESS

            if result.message and (not result.ok or result.status is not ExecutionStatus.SUCCESS):
                detalhes.append(result.message)

        if status_final is ExecutionStatus.SUCCESS:
            return ExecutionResult(
                status=ExecutionStatus.SUCCESS,
                message=success_message,
                metadata=metadata or None,
            )

        prefix = {
            ExecutionStatus.PARTIAL_SUCCESS: "Job concluido com pendencias:",
            ExecutionStatus.BUSINESS_FAILURE: "Job concluido com falhas de negocio:",
            ExecutionStatus.TECHNICAL_FAILURE: "Job concluido com falhas tecnicas:",
        }[status_final]
        mensagem = prefix if not detalhes else f"{prefix} " + " | ".join(detalhes)
        return ExecutionResult(status=status_final, message=mensagem, metadata=metadata or None)



