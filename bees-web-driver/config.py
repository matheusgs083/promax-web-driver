from __future__ import annotations

import os
from dataclasses import dataclass, field

PORTAL = "https://deliver-portal.bees-platform.com"
PORTAL_ONE = "https://one.bees.com"
API = "https://services.bees-platform.com/api"

# Filial do painel -> centro de distribuição no BEES (o mesmo código da unidade na 17.06).
CENTROS = {
    "1": "0487570",  # Sousa
    "2": "0820288",  # Itaporanga
    "3": "0747530",  # Patos
    "4": "0747548",  # Sumé
    "5": "1036580",  # Guarabira
    "6": "1044303",  # Brumado
    "7": "1044591",  # Barra
    "8": "1045180",  # Caculé
}


def _filiais(nome: str) -> tuple[str, ...]:
    filiais = tuple(p.strip() for p in os.environ.get(nome, "").split(",") if p.strip()) or tuple(CENTROS)
    desconhecidas = [f for f in filiais if f not in CENTROS]
    if desconhecidas:
        raise ValueError(f"{nome} tem filial desconhecida: {', '.join(desconhecidas)} (use 1 a 8).")
    return filiais


def _central() -> dict[str, str]:
    return {"central": os.environ.get("PROMAX_API_BASE_URL", "").strip().rstrip("/"), "token_central": os.environ.get("PROMAX_WORKER_TOKEN", "").strip()}


def _exigir(**valores: str) -> None:
    faltando = [nome for nome, valor in valores.items() if not valor]
    if faltando:
        raise ValueError(f"Falta preencher no .env: {', '.join(faltando)}.")


def _mostrar() -> bool:
    return os.environ.get("BEES_MOSTRAR_NAVEGADOR", "0").strip().lower() in {"1", "true", "sim"}


@dataclass(frozen=True)
class OneSettings:
    """BEES One (exceções de entrega). É outra conta: não usa a do BEES Deliver."""

    usuario: str
    senha: str = field(repr=False)
    central: str = ""
    token_central: str = field(default="", repr=False)
    portal: str = PORTAL_ONE
    mostrar_navegador: bool = False
    espera_login: float = 90.0

    @classmethod
    def from_env(cls) -> "OneSettings":
        dados = cls(usuario=os.environ.get("BEES_ONE_USER", "").strip(), senha=os.environ.get("BEES_ONE_PASS", ""), mostrar_navegador=_mostrar(), **_central())
        _exigir(BEES_ONE_USER=dados.usuario, BEES_ONE_PASS=dados.senha, PROMAX_API_BASE_URL=dados.central, PROMAX_WORKER_TOKEN=dados.token_central)
        return dados


@dataclass(frozen=True)
class BeesSettings:
    usuario: str
    # repr=False: a senha e o token nunca saem num log ou numa mensagem de erro.
    senha: str = field(repr=False)
    central: str = ""
    token_central: str = field(default="", repr=False)
    portal: str = PORTAL
    api: str = API
    filiais: tuple[str, ...] = tuple(CENTROS)
    mostrar_navegador: bool = False
    espera_login: float = 60.0

    @classmethod
    def from_env(cls) -> "BeesSettings":
        dados = cls(
            usuario=os.environ.get("BEES_USER", "").strip(),
            senha=os.environ.get("BEES_PASS", ""),
            portal=os.environ.get("BEES_URL", "").strip().rstrip("/") or PORTAL,
            filiais=_filiais("BEES_FILIAIS"),
            mostrar_navegador=_mostrar(),
            **_central(),
        )
        _exigir(BEES_USER=dados.usuario, BEES_PASS=dados.senha, PROMAX_API_BASE_URL=dados.central, PROMAX_WORKER_TOKEN=dados.token_central)
        return dados
