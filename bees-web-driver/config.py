from __future__ import annotations

import os
from dataclasses import dataclass, field

PORTAL = "https://deliver-portal.bees-platform.com"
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
        filiais = tuple(p.strip() for p in os.environ.get("BEES_FILIAIS", "").split(",") if p.strip()) or tuple(CENTROS)
        desconhecidas = [f for f in filiais if f not in CENTROS]
        if desconhecidas:
            raise ValueError(f"BEES_FILIAIS tem filial desconhecida: {', '.join(desconhecidas)} (use 1 a 8).")
        dados = cls(
            usuario=os.environ.get("BEES_USER", "").strip(),
            senha=os.environ.get("BEES_PASS", ""),
            central=os.environ.get("PROMAX_API_BASE_URL", "").strip().rstrip("/"),
            token_central=os.environ.get("PROMAX_WORKER_TOKEN", "").strip(),
            portal=os.environ.get("BEES_URL", "").strip().rstrip("/") or PORTAL,
            filiais=filiais,
            mostrar_navegador=os.environ.get("BEES_MOSTRAR_NAVEGADOR", "0").strip().lower() in {"1", "true", "sim"},
        )
        faltando = [nome for nome, valor in (("BEES_USER", dados.usuario), ("BEES_PASS", dados.senha), ("PROMAX_API_BASE_URL", dados.central), ("PROMAX_WORKER_TOKEN", dados.token_central)) if not valor]
        if faltando:
            raise ValueError(f"Falta preencher no .env: {', '.join(faltando)}.")
        return dados
