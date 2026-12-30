"""Datas de entrega no BEES One: pega na central o que foi pedido no painel e lança.

Dois pedidos: a exceção (tela "Adicionar exceção") e o fixo, os dias da semana do cliente (tela
"Configurações de datas de entrega"). Usa as mesmas chamadas dessas telas. Cada lançamento é conferido na lista
do próprio BEES One; antes de lançar, também, para nunca repetir uma exceção.
"""

from __future__ import annotations

import argparse
import json
import socket
import sys
import threading
import time
import uuid
from collections.abc import Callable
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlencode, urlsplit

import dotenv
import requests

dotenv.load_dotenv(Path(__file__).resolve().parents[1] / ".env")

from config import OneSettings  # noqa: E402
from login import LoginRecusado, entrar  # noqa: E402

SEGUNDOS_ENTRE_PERGUNTAS = 5.0
SEGUNDOS_PARA_ENTRAR_DE_NOVO = 120.0
# Depois do login o portal abre a tela de CDDs, não a pedida: vale o acesso de qualquer uma das duas.
APIS = ("/api/flexdelivery-bff/", "/api/bees-one-da-distribution-center-bff/")
CABECALHOS = ("authorization", "country", "vendorid", "noorders")
TIPOS = {"inclusao": "Inclusion", "exclusao": "Exclusion"}
DIAS = {"MONDAY": "segunda", "TUESDAY": "terça", "WEDNESDAY": "quarta", "THURSDAY": "quinta", "FRIDAY": "sexta", "SATURDAY": "sábado", "SUNDAY": "domingo"}
SEM_ENTREGA, GRATIS = "NO_DELIVERY", "REGULAR"
CONTAS = "bees-one-da-deliverywindow-service/v1/accounts"
MOTIVOS = {
    "AlreadyExists": "já existe uma exceção para este cliente nesta data",
    "ClientNotFound": "cliente não encontrado",
    "DdcNotFound": "centro de distribuição não encontrado",
    "DuplicatedParams": "exceção repetida",
    "EarlierDate": "a data já passou",
    "LocalExpirationDate": "o prazo do pedido não foi aceito",
    "DayOfWeekError": "este dia da semana não foi aceito",
    "ValidationFailed": "os dados não foram aceitos",
}


class AcessoVencido(RuntimeError):
    pass


class Recusada(RuntimeError):
    """O BEES One não aceita este pedido; tentar igual não adianta."""


class SemResposta(RuntimeError):
    """A resposta do lançamento não chegou: pode ter gravado ou não."""


def acesso_nas_chamadas(registros: list[dict[str, Any]], portal: str) -> dict[str, str]:
    """Token e dados da revenda que a própria tela mandou para a API do BEES One (e só para ela)."""
    destino = urlsplit(portal).netloc
    for registro in registros:
        try:
            mensagem = json.loads(registro["message"])["message"]
        except (KeyError, TypeError, ValueError):
            continue
        if mensagem.get("method") != "Network.requestWillBeSent":
            continue
        pedido = mensagem.get("params", {}).get("request", {})
        endereco = urlsplit(str(pedido.get("url") or ""))
        if endereco.scheme != "https" or endereco.netloc != destino or not endereco.path.startswith(APIS):
            continue
        cabecalhos = {nome.lower(): str(valor) for nome, valor in (pedido.get("headers") or {}).items() if nome.lower() in CABECALHOS}
        if cabecalhos.get("authorization", "").startswith("Bearer ") and cabecalhos.get("vendorid"):
            return cabecalhos
    return {}


class BeesOne:
    def __init__(self, settings: OneSettings, *, http: Any = None, dormir: Callable[[float], None] = time.sleep) -> None:
        self.settings = settings
        self.http = http or requests.Session()
        self._dormir = dormir
        self._acesso: dict[str, str] = {}

    @property
    def tem_acesso(self) -> bool:
        return bool(self._acesso)

    def usar(self, acesso: dict[str, str]) -> None:
        self._acesso = acesso

    def _pedir(self, metodo: str, caminho: str, **dados: Any) -> Any:
        resposta = self.http.request(
            metodo, f"{self.settings.portal}/api/{caminho}", timeout=40, allow_redirects=False,
            headers={**self._acesso, "accept": "application/json", "requestTraceId": str(uuid.uuid4())}, **dados,
        )
        if resposta.status_code in (401, 403):
            raise AcessoVencido("O BEES One negou o acesso.")
        if resposta.status_code in (400, 422):
            raise Recusada(f"O BEES One recusou: {_motivo(resposta.text)}.")
        if resposta.status_code >= 400 or resposta.is_redirect:
            raise RuntimeError(f"O BEES One respondeu {resposta.status_code}.")
        if metodo == "PUT" and not resposta.content:
            return []  # gravou sem dizer nada; quem chamou relê para confirmar
        return resposta.json()

    def _consultar(self, recurso: str, **filtros: Any) -> Any:
        # As barras do urlRequest vão sem codificar, igual à tela.
        return self._pedir("GET", "flexdelivery-bff/api?" + urlencode({"urlRequest": recurso, **filtros}, safe="/"))

    # -------------------------------------------------------------- consultas
    def centros(self) -> list[str]:
        """Cód. CDD das operações que esta conta alcança."""
        corpo = self._pedir("GET", "bees-one-da-distribution-center-bff/api/v1/distribution-centers?page=1&pageSize=100")
        return [str(c["ddcCode"]) for c in corpo.get("content") or [] if c.get("ddcCode")]

    def documento_do_cliente(self, nb: str, documento: str) -> str:
        """CPF/CNPJ como o BEES One escreve. O NB se repete entre operações; quem decide é o documento."""
        achados = self._consultar("delivery-window/api/v2/Client/resumed", search=nb)
        do_nb = [c for c in achados if _numero(c.get("code")) == _numero(nb)]
        certos = {str(c.get("document") or "") for c in do_nb if _numero(c.get("document")) == _numero(documento)}
        if len(certos) != 1:
            raise Recusada("O BEES One não tem este NB com o CPF/CNPJ do nosso cadastro." if do_nb else "O BEES One não encontrou este NB.")
        return certos.pop()

    def do_dia(self, dia: str) -> list[dict[str, Any]]:
        saida: list[dict[str, Any]] = []
        for pagina in range(1, 41):
            corpo = self._consultar("rules/api/v1/exceptions", page=pagina, pageSize=50, level="client", startDate=dia, endDate=dia)
            saida += corpo.get("content") or []
            if pagina >= int(corpo.get("totalPages") or 1):
                return saida
        raise RuntimeError("O BEES One tem exceções demais neste dia para conferir.")

    def achar(self, documento: str, pedido: dict[str, Any]) -> dict[str, Any] | None:
        return next(
            (
                e for e in self.do_dia(pedido["data_entrega"])
                if e.get("type") == TIPOS[pedido["tipo"]] and str(e.get("date") or "")[:10] == pedido["data_entrega"]
                and _numero((e.get("client") or {}).get("vendorAccountId")) == _numero(documento)
            ),
            None,
        )

    # ------------------------------------------------------------- lançamento
    def lancar(self, pedido: dict[str, Any]) -> tuple[str, str, str]:
        """Situação, mensagem e o id da exceção no BEES One (a prova de que ela está lá)."""
        if not _numero(pedido["centro"]):
            raise Recusada("Esta operação está sem PUXADA na dRevendas.")
        documento = self.documento_do_cliente(pedido["cliente"], pedido["documento"])
        if pedido["tipo"] == "fixo":
            return self._mudar_fixo(documento, pedido)
        existente = self.achar(documento, pedido)
        if existente:
            if _operacao(existente) not in ("", _numero(pedido["centro"])):
                raise Recusada("Este CPF/CNPJ já tem exceção nesta data em outra operação. Confira no BEES One.")
            if _prazo(existente) == _prazo_pedido(pedido):
                return "ja_existia", "", _id(existente)
            raise Recusada(f"Já existe no BEES One para esta data, com {_prazo_texto(_prazo(existente))}. Para mudar, edite ou apague lá.")
        self._gravar(documento, pedido)
        gravada = None
        for espera in (0, 2, 4):  # a lista deles pode demorar um instante para mostrar
            self._dormir(espera)
            if gravada := self.achar(documento, pedido):
                break
        if gravada is None:
            return "conferir", "O BEES One não recusou, mas a exceção não apareceu na lista. Confira lá antes de enviar de novo.", ""
        if _operacao(gravada) not in ("", _numero(pedido["centro"])):
            return "conferir", f"O BEES One gravou em outra operação ({(gravada.get('ddc') or {}).get('name') or 'sem nome'}). Confira lá.", _id(gravada)
        if _prazo(gravada) != _prazo_pedido(pedido):
            return "conferir", f"Gravou com {_prazo_texto(_prazo(gravada))}, diferente do pedido. Confira lá.", _id(gravada)
        return "salva", "", _id(gravada)

    # ------------------------------------------------------------------ fixo
    def conta(self, documento: str, pedido: dict[str, Any]) -> dict[str, Any]:
        corpo = self._consultar(CONTAS, page=1, pageSize=100, vendorAccountId=documento, projection="DETAILS,DAYS_OF_WEEK,DELIVERY_CENTER,AUDIENCE,DELIVERY_RANGE")
        contas = [c for c in corpo.get("content") or [] if _numero(c.get("vendorAccountId")) == _numero(documento)]
        # O BEES One grava pelo CPF/CNPJ: com dois cadastros no mesmo documento não dá para saber qual mudaria.
        if len(contas) != 1:
            raise Recusada("Este CPF/CNPJ tem mais de um cadastro no BEES One. Mude o fixo direto lá." if contas else "O BEES One não encontrou este NB.")
        conta = contas[0]
        centro = conta.get("deliveryCenter") or {}
        if _numero(centro.get("erpCode") or centro.get("code")) != _numero(pedido["centro"]):
            raise Recusada(f"Este cliente está em outra operação no BEES One ({centro.get('name') or 'sem nome'}).")
        return conta

    def _mudar_fixo(self, documento: str, pedido: dict[str, Any]) -> tuple[str, str, str]:
        conta, quer = self.conta(documento, pedido), set(pedido["dias_fixos"])
        antes = _dias(conta)
        if not quer or not quer <= set(DIAS):
            raise Recusada("Nenhum dia da semana válido foi escolhido.")
        if conta.get("deliveryMethod") != "DELIVERY_WINDOW" or len(conta.get("daysOfWeek") or []) != len(DIAS):
            raise Recusada("Este cliente usa outro tipo de configuração de entrega. Mude direto no BEES One.")
        if conta.get("isException") and antes == quer:
            return "ja_existia", "", str(conta.get("id") or "")
        era = f"Antes: {_nomes(antes)}{'' if conta.get('isException') else ' (padrão da operação)'}."
        self._gravar_fixo(conta, quer)
        for espera in (0, 2, 4):
            self._dormir(espera)
            agora = self.conta(documento, pedido)
            if agora.get("isException") and _dias(agora) == quer:
                return "salva", era, str(agora.get("id") or "")
        return "conferir", f"O BEES One não recusou, mas os dias fixos lá estão em {_nomes(_dias(agora))}. {era}", str(agora.get("id") or "")

    def _gravar_fixo(self, conta: dict[str, Any], quer: set[str]) -> None:
        dias = []
        for dia in conta["daysOfWeek"]:
            # Dia que já era entrega e continua fica como estava (inclusive Flex, com mínimo e taxa).
            mantem = dia["day"] in quer and dia.get("type") not in (None, SEM_ENTREGA)
            dias.append({
                "day": dia["day"], "type": dia["type"] if mantem else GRATIS if dia["day"] in quer else SEM_ENTREGA,
                "minimumOrderValue": dia.get("minimumOrderValue") if mantem else None, "fee": dia.get("fee") if mantem else None,
            })
        corpo = [{
            "vendorAccountId": conta["vendorAccountId"], "deliveryFrequency": conta.get("deliveryFrequency"), "deliveryMethod": conta["deliveryMethod"],
            "deliveryRange": None, "clickAndCollectEnabled": None, "exception": True, "daysOfWeek": dias,
        }]
        resposta = self._enviar("PUT", f"flexdelivery-bff/api?urlRequest={CONTAS}", corpo)
        erros = [r.get("errors") for r in resposta if isinstance(r, dict) and r.get("errors")] if isinstance(resposta, list) else []
        if erros:
            raise Recusada(f"O BEES One recusou: {_motivo(erros)}.")

    def _enviar(self, metodo: str, caminho: str, corpo: Any) -> Any:
        try:
            return self._pedir(metodo, caminho, json=corpo)
        except (requests.RequestException, ValueError, RuntimeError) as exc:
            if isinstance(exc, (AcessoVencido, Recusada)):
                raise  # negado ou recusado: com certeza não gravou
            raise SemResposta(str(exc)) from exc

    # --------------------------------------------------------------- exceção
    def _gravar(self, documento: str, pedido: dict[str, Any]) -> None:
        regra: dict[str, Any] = {"deliveryDate": pedido["data_entrega"], "audienceName": None, "type": "ClientOnly", "clientDocument": documento}
        corpo: dict[str, list[Any]] = {"postRuleInclusion": [], "updateRuleInclusion": [], "deleteRuleInclusion": [], "postRuleExclusion": [], "deleteRuleExclusion": []}
        if pedido["tipo"] == "inclusao":
            regra["flexible"] = False
            if pedido["prazo_data"]:
                regra |= {"localExpirationDate": pedido["prazo_data"], "localExpirationTime": pedido["prazo_hora"]}
            corpo["postRuleInclusion"].append(regra)
        else:
            corpo["postRuleExclusion"].append(regra)
        resposta = self._enviar("POST", "flexdelivery-bff/api/rule", corpo)
        if not (resposta.get("successes") if isinstance(resposta, dict) else None):
            raise Recusada(f"O BEES One recusou: {_motivo(resposta)}.")


def _numero(valor: Any) -> str:
    return "".join(c for c in str(valor or "") if c.isdigit()).lstrip("0")


def _dias(conta: dict[str, Any]) -> set[str]:
    return {d["day"] for d in conta.get("daysOfWeek") or [] if d.get("type") not in (None, SEM_ENTREGA)}


def _nomes(dias: set[str]) -> str:
    return ", ".join(nome for dia, nome in DIAS.items() if dia in dias) or "nenhum dia"


def _id(excecao: dict[str, Any]) -> str:
    return str(excecao.get("id") or "")


def _operacao(excecao: dict[str, Any]) -> str:
    return _numero((excecao.get("ddc") or {}).get("code"))


def _prazo(excecao: dict[str, Any]) -> str:
    prazo = excecao.get("expiration") or {}
    return f"{prazo.get('date')} {str(prazo.get('time') or '')[:5]}" if prazo.get("date") else ""


def _prazo_pedido(pedido: dict[str, Any]) -> str:
    return f"{pedido['prazo_data']} {pedido['prazo_hora']}" if pedido["prazo_data"] else ""


def _prazo_texto(prazo: str) -> str:
    return f"prazo {prazo[8:10]}/{prazo[5:7]} às {prazo[11:]}" if prazo else "nenhum prazo"


def _motivo(resposta: Any) -> str:
    texto = json.dumps(resposta.get("failures") if isinstance(resposta, dict) else resposta, ensure_ascii=False)
    return next((frase for codigo, frase in MOTIVOS.items() if codigo.lower() in texto.lower()), "sem explicação")


def atender(settings: OneSettings, entrar_no_one: Callable[[], dict[str, str]], *, parar: threading.Event, log: Callable[[str], None], one: BeesOne | None = None, http: Any = None, computador: str = "", espera: float = SEGUNDOS_ENTRE_PERGUNTAS) -> None:
    one = one or BeesOne(settings)
    http = http or requests.Session()
    computador = computador or socket.gethostname()

    def falar(caminho: str, **corpo: Any) -> dict[str, Any]:
        resposta = http.post(
            f"{settings.central}/api/internal/bees/excecoes/{caminho}", json={"worker": computador, **corpo},
            headers={"x-promax-worker-token": settings.token_central, "User-Agent": "bees-web-driver"}, timeout=20,
        )
        resposta.raise_for_status()
        return resposta.json()

    def lancar(pedido: dict[str, Any]) -> tuple[str, str, str]:
        for tentativa in (1, 2):
            if not one.tem_acesso:
                one.usar(entrar_no_one())
            try:
                return one.lancar(pedido)
            except AcessoVencido:
                one.usar({})
                if tentativa == 2:
                    raise
            except Recusada as exc:
                return "recusada", str(exc), ""
            except SemResposta as exc:
                log(f"NB {pedido['cliente']}: {exc}")
                return "conferir", "O BEES One não confirmou o lançamento. Veja lá se a mudança entrou antes de enviar de novo.", ""
        raise AssertionError

    centros: list[str] = []
    nota = ""  # por que ainda não entrou, para aparecer no painel
    entrar_em = 0.0  # descobre os CDDs assim que liga; se falhar, tenta mais tarde
    ligou, fora_do_ar = True, False

    def travar(exc: Exception) -> None:
        # Insistir com senha errada bloqueia a conta: a central para de mandar até religar o worker.
        texto = f"{exc} Confira BEES_ONE_USER e BEES_ONE_PASS no .env do PC {computador} e religue o worker."
        log(texto)
        _sem_cair(lambda: falar("travar", erro=texto[:300]), log)

    while not parar.is_set():
        try:
            pedidos = falar("proximas", centros=centros, ligou=ligou, nota=nota, fixo=True)["excecoes"]
            ligou = fora_do_ar = False
        except (requests.RequestException, ValueError, KeyError) as exc:
            if not fora_do_ar:
                log(f"Central não respondeu ({type(exc).__name__}); tentando de novo.")
            fora_do_ar, pedidos = True, []
        for pedido in pedidos:
            if parar.is_set():
                break  # o que não foi lançado volta para a fila sozinho
            try:
                status, mensagem, protocolo = lancar(pedido)
            except LoginRecusado as exc:
                travar(exc)
                entrar_em = float("inf")
                break
            except Exception as exc:
                status, mensagem, protocolo = "falhou", f"{str(exc).splitlines()[0] if str(exc) else type(exc).__name__}"[:300], ""
            log(f"NB {pedido['cliente']}: {status} {mensagem}".rstrip())
            _sem_cair(lambda: falar(f"{pedido['id']}/resultado", status=status, mensagem=mensagem, protocolo=protocolo), log)
        if not centros and not fora_do_ar and time.monotonic() >= entrar_em:
            entrar_em = time.monotonic() + SEGUNDOS_PARA_ENTRAR_DE_NOVO
            try:
                if not one.tem_acesso:
                    one.usar(entrar_no_one())
                centros = one.centros()
                nota = "" if centros else "a conta não tem nenhum CDD."
                log(f"CDDs desta conta: {', '.join(centros) or 'nenhum'}.")
            except LoginRecusado as exc:
                travar(exc)
                entrar_em = float("inf")
            except Exception as exc:
                one.usar({})
                nota = (str(exc).splitlines()[0] if str(exc) else type(exc).__name__)[:300]
                log(f"Ainda não li os CDDs: {nota}")
        parar.wait(espera)


def _sem_cair(chamada: Callable[[], Any], log: Callable[[str], None]) -> None:
    for _ in range(3):
        try:
            chamada()
            return
        except requests.RequestException as exc:
            erro = type(exc).__name__
    log(f"Não consegui avisar a central ({erro}).")


def log(texto: str) -> None:
    print(f"{datetime.now():%d/%m %H:%M:%S} [exceções] {texto}", flush=True)


def main() -> int:
    parser = argparse.ArgumentParser(description="Lança no BEES One as exceções de entrega pedidas no painel.")
    parser.add_argument("--painel", action="store_true", help="Uso do worker: lança o que o painel mandar.")
    parser.add_argument("--mostrar", action="store_true", help="Mostra a janela do Edge durante o login.")
    args = parser.parse_args()
    try:
        settings = OneSettings.from_env()
    except ValueError as exc:
        log(str(exc))
        return 2
    if args.mostrar:
        settings = OneSettings(**{**vars(settings), "mostrar_navegador": True})

    def entrar_no_one() -> dict[str, str]:
        log("Entrando no BEES One ...")
        return entrar(settings, f"{settings.portal}/delivery-window/Exceptions", lambda registros: acesso_nas_chamadas(registros, settings.portal), reabrir=True)

    if args.painel:
        parar = threading.Event()
        threading.Thread(target=lambda: (sys.stdin.read(), parar.set()), daemon=True).start()
        log("Pronto: esperando as exceções do painel.")
        atender(settings, entrar_no_one, parar=parar, log=log)
        return 0

    # Sem --painel é só um teste: entra e conta o que já existe. Não grava nada.
    try:
        one = BeesOne(settings)
        one.usar(entrar_no_one())
        log(f"CDDs desta conta: {', '.join(one.centros()) or 'nenhum'}.")
        for passo in (0, 1):
            dia = (date.today() + timedelta(days=passo)).isoformat()
            log(f"{dia}: {len(one.do_dia(dia))} exceção(ões) por cliente no BEES One.")
    except Exception as exc:
        log(f"Não deu certo: {str(exc).splitlines()[0] if str(exc) else type(exc).__name__}")
        return 30
    log("Tudo certo: o acesso funciona. Nada foi gravado.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
