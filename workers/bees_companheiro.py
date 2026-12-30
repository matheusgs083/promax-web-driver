"""Liga os robôs do BEES junto com o worker, fora da fila do Promax.

Cada um (rotas do Deliver e exceções do One) é outro processo: não usa a trava visual, não ocupa a vez de nenhum job e, se
cair, é religado. Só liga quando o usuário dele está no .env deste PC.
"""

from __future__ import annotations

import logging
import os
import subprocess
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

LOGGER = logging.getLogger("bees")
SEGUNDOS_PARA_RELIGAR = 60.0


class LeitorBeesCompanheiro:
    def __init__(self, *, pasta: Path, python: str, usuario_env: str = "BEES_USER", script: str = "cli.py", nome: str = "Leitor do BEES", abrir: Callable[..., Any] = subprocess.Popen, espera: float = SEGUNDOS_PARA_RELIGAR) -> None:
        self.pasta, self.python, self._abrir, self._espera = Path(pasta), python, abrir, espera
        self.usuario_env, self.script, self.nome = usuario_env, script, nome
        self._parar = threading.Event()
        self._processo: Any = None
        self._thread: threading.Thread | None = None

    def ligar(self) -> bool:
        if not os.environ.get(self.usuario_env, "").strip() or not (self.pasta / self.script).is_file():
            return False
        self._thread = threading.Thread(target=self._manter, name="bees-companheiro", daemon=True)
        self._thread.start()
        return True

    def desligar(self) -> None:
        self._parar.set()
        processo = self._processo
        if processo is None or processo.poll() is not None:
            return
        try:
            processo.stdin.close()  # é o sinal de parada do leitor
            processo.wait(timeout=5)
        except (OSError, subprocess.TimeoutExpired):
            processo.kill()

    def _manter(self) -> None:
        while not self._parar.is_set():
            try:
                self._processo = self._abrir(
                    [self.python, self.script, "--painel"], cwd=str(self.pasta), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                    text=True, encoding="utf-8", errors="replace", env={**os.environ, "PYTHONIOENCODING": "utf-8"},
                )
                for linha in self._processo.stdout:
                    if linha.strip():
                        LOGGER.info("%s", linha.rstrip())
                codigo = self._processo.wait()
            except Exception as exc:  # o BEES nunca pode derrubar o worker
                LOGGER.warning("%s: não consegui ligar (%s).", self.nome, exc)
                codigo = -1
            if self._parar.wait(self._espera):
                return
            LOGGER.warning("%s parou (código %s); ligando de novo.", self.nome, codigo)
