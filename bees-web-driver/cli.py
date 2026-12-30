from __future__ import annotations

import argparse
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

import dotenv

dotenv.load_dotenv(Path(__file__).resolve().parents[1] / ".env")

from config import BeesSettings  # noqa: E402
from login import LoginIncompleto, LoginRecusado, obter_token  # noqa: E402
from painel import atender  # noqa: E402
from rotas import LeitorBees, ler_e_enviar  # noqa: E402

FALHAS_SEGUIDAS_MAX = 5


def log(texto: str) -> None:
    print(f"{datetime.now():%d/%m %H:%M:%S} {texto}", flush=True)


def main() -> int:
    parser = argparse.ArgumentParser(description="Lê as rotas do BEES Deliver e manda para a aba Monitoramento.")
    parser.add_argument("--intervalo", type=int, default=0, help="Minutos entre as leituras; sem ele, lê uma vez e sai.")
    parser.add_argument("--mostrar", action="store_true", help="Mostra a janela do Edge durante o login.")
    parser.add_argument("--painel", action="store_true", help="Uso do worker: lê quando a aba Monitoramento mandar.")
    args = parser.parse_args()
    if args.intervalo and args.intervalo < 3:
        parser.error("o intervalo mínimo é 3 minutos")
    try:
        settings = BeesSettings.from_env()
    except ValueError as exc:
        log(str(exc))
        return 2
    if args.mostrar:
        settings = BeesSettings(**{**vars(settings), "mostrar_navegador": True})
    leitor = LeitorBees(settings, log=log)

    def entrar() -> str:
        log("Entrando no BEES ...")
        return obter_token(settings)

    if args.painel:
        parar = threading.Event()
        # O worker segura a outra ponta da entrada: quando ele fecha, este processo também sai.
        threading.Thread(target=lambda: (sys.stdin.read(), parar.set()), daemon=True).start()
        log("Pronto: esperando a aba Monitoramento mandar ler.")
        atender(settings, entrar, parar=parar, log=log)
        return 0

    falhas = 0
    while True:
        try:
            ler_e_enviar(leitor, entrar)
            falhas = 0
        except LoginRecusado as exc:
            log(f"{exc} Parei para não bloquear a conta: confira BEES_USER e BEES_PASS no .env.")
            return 30
        except (LoginIncompleto, RuntimeError, OSError) as exc:
            falhas += 1
            log(str(exc) or type(exc).__name__)
            if not args.intervalo or falhas >= FALHAS_SEGUIDAS_MAX:
                return 30
        except KeyboardInterrupt:
            return 0
        except Exception as exc:  # Edge que não abre, por exemplo: só o tipo e a primeira linha
            falhas += 1
            log(f"{type(exc).__name__}: {str(exc).splitlines()[0] if str(exc) else ''}")
            if not args.intervalo or falhas >= FALHAS_SEGUIDAS_MAX:
                return 30
        if not args.intervalo:
            return 0
        try:
            time.sleep(args.intervalo * 60)
        except KeyboardInterrupt:
            return 0


if __name__ == "__main__":
    sys.exit(main())
