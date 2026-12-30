"""Leitura comandada pelo painel: o worker abre este processo e ele fica à espera.

A agenda (ligado, intervalo, horário) e o botão "Atualizar BEES" ficam na aba Monitoramento.
Roda ao lado da fila do Promax: uma leitura não espera um relatório nem segura um.
"""

from __future__ import annotations

import socket
import threading
from collections.abc import Callable
from typing import Any

import requests

from config import BeesSettings
from login import LoginRecusado
from rotas import LeitorBees, ler_e_enviar

SEGUNDOS_ENTRE_PERGUNTAS = 15.0


def atender(settings: BeesSettings, entrar: Callable[[], str], *, parar: threading.Event, log: Callable[[str], None], leitor: LeitorBees | None = None, http: Any = None, computador: str = "", espera: float = SEGUNDOS_ENTRE_PERGUNTAS) -> None:
    leitor = leitor or LeitorBees(settings, log=log)
    http = http or requests.Session()
    computador = computador or socket.gethostname()

    def falar(caminho: str, **corpo: Any) -> dict[str, Any]:
        resposta = http.post(
            f"{settings.central}/api/internal/bees/{caminho}", json={"worker": computador, **corpo},
            headers={"x-promax-worker-token": settings.token_central, "User-Agent": "bees-web-driver"}, timeout=20,
        )
        resposta.raise_for_status()
        return resposta.json()

    fora_do_ar = False
    while not parar.is_set():
        try:
            minha_vez = falar("vez").get("ler") is True
            fora_do_ar = False
        except (requests.RequestException, ValueError) as exc:
            if not fora_do_ar:
                log(f"Central não respondeu ({type(exc).__name__}); tentando de novo.")
            fora_do_ar, minha_vez = True, False
        if minha_vez:
            erro, bloqueado = "", False
            try:
                ler_e_enviar(leitor, entrar)
            except LoginRecusado as exc:
                # A central para de chamar até um administrador conferir: insistir bloqueia a conta.
                erro, bloqueado = f"{exc} Confira BEES_USER e BEES_PASS no .env do PC {computador}.", True
            except Exception as exc:
                erro = f"{type(exc).__name__}: {str(exc).splitlines()[0] if str(exc) else 'sem detalhe'}"
            if erro:
                log(erro)
            try:
                falar("fim", erro=erro[:300], bloqueado=bloqueado)
            except requests.RequestException as exc:
                log(f"Não consegui avisar o fim da leitura ({type(exc).__name__}).")
        parar.wait(espera)
