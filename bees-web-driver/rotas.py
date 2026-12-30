"""Leitura das rotas do dia na API do portal e envio para a central."""

from __future__ import annotations

import json
import time
import uuid
from collections.abc import Callable
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from datetime import date, datetime, timezone
from typing import Any

import requests
from requests.adapters import HTTPAdapter

from config import CENTROS, BeesSettings


SIMULTANEAS = 5  # chamadas ao mesmo tempo; o próprio portal abre várias por tela
TENTATIVAS = 3
SEGUNDOS_RECONFERIR = 30 * 60.0  # rota em andamento é lida de novo mesmo que o resumo pareça igual


class SessaoVencida(RuntimeError):
    pass


def _sessao() -> requests.Session:
    sessao = requests.Session()
    sessao.mount("https://", HTTPAdapter(pool_connections=4, pool_maxsize=SIMULTANEAS + 1))
    return sessao


class LeitorBees:
    def __init__(self, settings: BeesSettings, *, sessao: Any = None, log: Callable[[str], None] = print, dormir: Callable[[float], None] = time.sleep, relogio: Callable[[], float] = time.monotonic) -> None:
        self.settings = settings
        self.http = sessao or _sessao()
        self.log = log
        self._dormir, self._relogio = dormir, relogio
        self._token = ""
        self._dia: date | None = None
        # Rota que não mudou desde o último envio não é pedida de novo: id -> (versão, quando).
        self._vistas: dict[str, tuple[str, float]] = {}
        # O faturamento é uma vez por dia: notas e produtos são lidos uma vez por rota. id -> (ocorrências, notas).
        self._notas: dict[str, tuple[str, dict[str, Any]]] = {}

    def usar_token(self, token: str) -> None:
        self._token = token

    @property
    def tem_token(self) -> bool:
        return bool(self._token)

    def virar_dia(self, dia: date) -> None:
        if dia != self._dia:
            self._dia = dia
            self._vistas.clear()
            self._notas.clear()

    def listar(self, filial: str, dia: date) -> list[dict[str, Any]] | None:
        """Resumo das rotas que mudaram; ``None`` quando este usuário não enxerga a operação."""
        resposta = self._get("tour-business-service/v1/tours-summaries", {"date": dia.isoformat(), "distributionCenterId": CENTROS[filial]})
        if resposta is None:
            return None
        resumos = [r for r in resposta.get("content") or [] if isinstance(r, dict) and r.get("id")]
        total = (resposta.get("pagination") or {}).get("totalElements")
        if isinstance(total, int) and total > len(resumos):
            self.log(f"Filial {filial}: o BEES informou {total} rotas e mandou {len(resumos)}.")
        novas = [r for r in resumos if not self._ja_enviada(r)]
        # Quem está na rua agora chega primeiro na tela.
        return sorted(novas, key=lambda r: not (r.get("actualStartTimestamp") and not r.get("actualEndTimestamp")))

    @staticmethod
    def _andamento(resumo: dict[str, Any]) -> str:
        return json.dumps([resumo.get(k) for k in ("status", "visitsAmount", "documentPendencies", "actualEndTimestamp")], sort_keys=True, default=str)

    @staticmethod
    def _ocorrencias(resumo: dict[str, Any]) -> str:
        """Só isto faz reler as notas: o motivo da devolução vem junto delas. Entrega concluída não conta."""
        visitas = {k: v for k, v in (resumo.get("visitsAmount") or {}).items() if k != "concluded"}
        return json.dumps([visitas, bool(resumo.get("actualEndTimestamp"))], sort_keys=True, default=str)

    @classmethod
    def _versao(cls, resumo: dict[str, Any]) -> str:
        # Só o lastUpdateTimestamp não basta: há rota em que ele fica parado na hora da saída.
        return json.dumps([resumo.get("lastUpdateTimestamp"), resumo.get("radiusAdherencePercentage")], default=str) + cls._andamento(resumo)

    def _ja_enviada(self, resumo: dict[str, Any]) -> bool:
        versao, quando = self._vistas.get(str(resumo["id"]), ("", 0.0))
        if versao != self._versao(resumo):
            return False
        return bool(resumo.get("actualEndTimestamp")) or self._relogio() - quando < SEGUNDOS_RECONFERIR

    def marcar_enviadas(self, rotas: list[dict[str, Any]]) -> None:
        for rota in rotas:
            # Sem as notas ou as visitas, a rota é pedida de novo na próxima volta.
            if rota["detalhe"] is not None and rota["documentos"] is not None:
                self._vistas[str(rota["resumo"]["id"])] = (self._versao(rota["resumo"]), self._relogio())

    def completar(self, resumo: dict[str, Any], filial: str, dia: date) -> dict[str, Any]:
        codigo = str(resumo["id"])
        detalhe = self._get(f"tour-business-service/v1/tours-details/{codigo}", {})
        ocorrencias = self._ocorrencias(resumo)
        guardado = self._notas.get(codigo)
        if guardado and guardado[0] == ocorrencias:
            return {"resumo": resumo, "detalhe": detalhe, "documentos": guardado[1]}
        # Uma chamada traz as notas e os produtos de todos os clientes da rota.
        corpo = self._get("tour-business-service/v2/tours", {"id": codigo, "date": dia.isoformat(), "distributionCenterId": CENTROS[filial], "projection": "DOCUMENTS"})
        documentos = _enxugar_documentos(next(iter((corpo or {}).get("content") or []), None))
        # Lida antes de o faturamento chegar ao BEES, a rota vem sem notas: não vale para o dia.
        if documentos is not None and any(v["documents"] for viagem in documentos["trips"] for v in viagem["visits"]):
            self._notas[codigo] = (ocorrencias, documentos)
        return {"resumo": resumo, "detalhe": detalhe, "documentos": documentos}

    def _get(self, caminho: str, parametros: dict[str, str]) -> dict[str, Any] | None:
        for tentativa in range(TENTATIVAS):
            token = self._token
            if not token:
                raise SessaoVencida("A sessão do BEES venceu.")
            resposta = self.http.get(
                f"{self.settings.api}/{caminho}",
                params=parametros,
                headers={"Authorization": f"Bearer {token}", "Accept": "application/json", "country": "BR", "requestTraceId": str(uuid.uuid4())},
                timeout=30,
            )
            if resposta.status_code not in (429, 502, 503, 504) or tentativa == TENTATIVAS - 1:
                break
            # O portal pediu calma: espera o que ele disser, até um limite.
            pedido = str(getattr(resposta, "headers", {}).get("Retry-After") or "")
            self._dormir(min(float(pedido) if pedido.isdigit() else 2.0 * (tentativa + 1), 30.0))
        if resposta.status_code == 401:
            self._token = ""
            raise SessaoVencida("A sessão do BEES venceu.")
        if resposta.status_code in (403, 404):
            return None
        resposta.raise_for_status()
        corpo = resposta.json()
        return corpo if isinstance(corpo, dict) else {}

    def enviar(self, filial: str, dia: date, rotas: list[dict[str, Any]], lido_em: datetime) -> dict[str, Any]:
        resposta = self.http.post(
            f"{self.settings.central}/api/internal/bees/rotas",
            json={"filial": filial, "data": dia.isoformat(), "lido_em": lido_em.isoformat(), "rotas": [_enxugar(r) for r in rotas]},
            headers={"x-promax-worker-token": self.settings.token_central, "User-Agent": "bees-web-driver"},
            timeout=60,
        )
        resposta.raise_for_status()
        return resposta.json()


ROTAS_POR_ENVIO = 10
CAMPOS_RESUMO = (
    "displayId", "driverName", "vehicle", "status", "actualStartTimestamp", "actualEndTimestamp", "visitsAmount",
    "documentPendencies", "radiusAdherencePercentage", "lastUpdateTimestamp",
)
CAMPOS_VISITA = (
    "accountExternalId", "accountName", "status", "arrivedAt", "arrivesAt", "actualDeliveryTime", "expectedDeliveryTime", "totalPending", "tags",
)


CAMPOS_NOTA = ("externalId", "accessKey", "type", "status", "total", "paymentType", "paymentCollected")
CAMPOS_ITEM = ("sku", "itemName", "quantity", "total")


def _enxugar(rota: dict[str, Any]) -> dict[str, Any]:
    """Só o que o painel usa sai deste PC: nada de CPF, dado do motorista ou identificador do aparelho."""
    resumo, detalhe = rota["resumo"], rota.get("detalhe")
    documentos = rota.get("documentos")  # já enxuto desde a leitura
    if detalhe is None:
        return {"resumo": {k: resumo.get(k) for k in CAMPOS_RESUMO}, "detalhe": None, "documentos": documentos}
    aparelho = detalhe.get("deviceInformation") or {}
    return {
        "documentos": documentos,
        "resumo": {k: resumo.get(k) for k in CAMPOS_RESUMO},
        "detalhe": {
            "lastUpdateTimestamp": detalhe.get("lastUpdateTimestamp"),
            "deviceInformation": {k: aparelho.get(k) for k in ("batteryLevel", "gpsEnabled")},
            "trips": [{"visits": [{k: v.get(k) for k in CAMPOS_VISITA} for v in viagem.get("visits") or []]} for viagem in detalhe.get("trips") or []],
        },
    }


def _enxugar_documentos(documentos: dict[str, Any] | None) -> dict[str, Any] | None:
    if documentos is None:
        return None
    return {"trips": [{"visits": [_enxugar_visita(v) for v in viagem.get("visits") or []]} for viagem in documentos.get("trips") or []]}


def _enxugar_visita(visita: dict[str, Any]) -> dict[str, Any]:
    conta = visita.get("account") or {}
    return {
        "account": {
            **{k: conta.get(k) for k in ("accountExternalId", "displayName", "name")},
            "owner": {k: (conta.get("owner") or {}).get(k) for k in ("firstName", "lastName", "phone")},
            "salesRepresentative": {"name": (conta.get("salesRepresentative") or {}).get("name")},
        },
        "documents": [
            {
                **{k: d.get(k) for k in CAMPOS_NOTA},
                "updates": [{k: u.get(k) for k in ("status", "reason", "reasonId")} for u in (d.get("updates") or [])[:1]],
                "items": [{**{k: i.get(k) for k in CAMPOS_ITEM}, "package": {"name": (i.get("package") or {}).get("name")}} for i in d.get("items") or []],
            }
            for d in visita.get("documents") or []
        ],
    }


def ler_e_enviar(leitor: LeitorBees, entrar: Callable[[], str], *, hoje: Callable[[], date] = date.today) -> dict[str, int]:
    """Uma volta completa. Devolve ``{filial: rotas}`` só das operações enviadas."""
    if not leitor.tem_token:
        leitor.usar_token(entrar())
    inicio = time.monotonic()
    enviadas: dict[str, int] = {}
    try:
        falhas = _volta(leitor, hoje(), enviadas)
    except SessaoVencida:
        # O que já foi enviado está marcado: a segunda passada só pega o que faltou.
        leitor.usar_token(entrar())
        falhas = _volta(leitor, hoje(), enviadas)
    if not enviadas:
        raise RuntimeError("Nenhuma operação foi enviada." + (f" Falharam: {', '.join(sorted(falhas))}." if falhas else " O usuário do BEES não enxerga nenhuma."))
    leitor.log(f"BEES lido em {time.monotonic() - inicio:.0f} s: " + ", ".join(f"filial {f} {n} com novidade" for f, n in sorted(enviadas.items())) + ".")
    return enviadas


def _volta(leitor: LeitorBees, dia: date, enviadas: dict[str, int]) -> set[str]:
    """Lê todas as operações ao mesmo tempo e envia cada parte assim que fica pronta."""
    leitor.virar_dia(dia)
    lido_em = datetime.now(timezone.utc)
    falhas: set[str] = set()
    prontas: dict[str, list[dict[str, Any]]] = {}
    faltam: dict[str, int] = {}

    def anotar_falha(filial: str, exc: requests.RequestException) -> None:
        # Uma operação com problema não impede as outras.
        if filial not in falhas:
            codigo = exc.response.status_code if exc.response is not None else "sem resposta"
            leitor.log(f"Filial {filial}: falhou ({type(exc).__name__}, {codigo}).")
        falhas.add(filial)

    def enviar(filial: str) -> None:
        parte = prontas.pop(filial, [])
        # Se a filial só teve falha, um envio vazio diria na tela que ela está em dia.
        if not parte and (filial in falhas or filial in enviadas):
            return
        try:
            leitor.enviar(filial, dia, parte, lido_em)
        except requests.RequestException as exc:
            anotar_falha(filial, exc)
            return
        leitor.marcar_enviadas(parte)
        enviadas[filial] = enviadas.get(filial, 0) + len(parte)

    executor = ThreadPoolExecutor(max_workers=SIMULTANEAS, thread_name_prefix="bees")
    try:
        listas: dict[Future[Any], str] = {executor.submit(leitor.listar, f, dia): f for f in leitor.settings.filiais}
        rotas: dict[Future[Any], str] = {}
        while listas or rotas:
            for pronta in wait([*listas, *rotas], return_when=FIRST_COMPLETED).done:
                eh_lista = pronta in listas
                filial = (listas if eh_lista else rotas).pop(pronta)
                try:
                    resultado = pronta.result()
                except requests.RequestException as exc:
                    anotar_falha(filial, exc)
                    resultado = None
                    if eh_lista:
                        continue
                if eh_lista:
                    if resultado is None:
                        leitor.log(f"Filial {filial}: este usuário do BEES não tem acesso.")
                        continue
                    faltam[filial] = len(resultado)
                    rotas.update({executor.submit(leitor.completar, r, filial, dia): filial for r in resultado})
                    if not resultado:
                        enviar(filial)  # sem mudança: só renova a hora da leitura
                    continue
                faltam[filial] -= 1
                if resultado is not None:
                    prontas.setdefault(filial, []).append(resultado)
                if len(prontas.get(filial, ())) >= ROTAS_POR_ENVIO or not faltam[filial]:
                    enviar(filial)
    finally:
        executor.shutdown(wait=True, cancel_futures=True)
    return falhas
