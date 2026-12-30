"""Leitura das rotas do dia na API do portal e envio para a central."""

from __future__ import annotations

import time
import uuid
from collections.abc import Callable
from datetime import date, datetime, timezone
from typing import Any

import requests

from config import CENTROS, BeesSettings


class SessaoVencida(RuntimeError):
    pass


class LeitorBees:
    def __init__(self, settings: BeesSettings, *, sessao: Any = None, log: Callable[[str], None] = print, pausa: float = 0.2, dormir: Callable[[float], None] = time.sleep) -> None:
        self.settings = settings
        self.http = sessao or requests.Session()
        self.log = log
        self._pausa, self._dormir = pausa, dormir
        self._token = ""
        # Rota que não mudou desde o último envio não é pedida de novo.
        self._vistas: dict[str, str] = {}

    def usar_token(self, token: str) -> None:
        self._token = token

    @property
    def tem_token(self) -> bool:
        return bool(self._token)

    def ler_filial(self, filial: str, dia: date) -> list[dict[str, Any]] | None:
        """Rotas do dia que mudaram; ``None`` quando este usuário não enxerga a operação."""
        resposta = self._get("tour-business-service/v1/tours-summaries", {"date": dia.isoformat(), "distributionCenterId": CENTROS[filial]})
        if resposta is None:
            return None
        resumos = [r for r in resposta.get("content") or [] if isinstance(r, dict) and r.get("id")]
        total = (resposta.get("pagination") or {}).get("totalElements")
        if isinstance(total, int) and total > len(resumos):
            self.log(f"Filial {filial}: o BEES informou {total} rotas e mandou {len(resumos)}.")
        return [self._completar(r, filial, dia) for r in resumos if not self._ja_enviada(r)]

    @staticmethod
    def _versao(resumo: dict[str, Any]) -> str:
        return str(resumo.get("lastUpdateTimestamp") or "")

    def _ja_enviada(self, resumo: dict[str, Any]) -> bool:
        versao = self._versao(resumo)
        return bool(versao) and self._vistas.get(str(resumo["id"])) == versao

    def marcar_enviadas(self, rotas: list[dict[str, Any]]) -> None:
        for rota in rotas:
            # Sem as notas ou as visitas, a rota é pedida de novo na próxima volta.
            if rota["detalhe"] is not None and rota["documentos"] is not None:
                self._vistas[str(rota["resumo"]["id"])] = self._versao(rota["resumo"])

    def _completar(self, resumo: dict[str, Any], filial: str, dia: date) -> dict[str, Any]:
        codigo = str(resumo["id"])
        self._dormir(self._pausa)
        detalhe = self._get(f"tour-business-service/v1/tours-details/{codigo}", {})
        self._dormir(self._pausa)
        # Uma chamada traz as notas e os produtos de todos os clientes da rota.
        corpo = self._get("tour-business-service/v2/tours", {"id": codigo, "date": dia.isoformat(), "distributionCenterId": CENTROS[filial], "projection": "DOCUMENTS"})
        return {"resumo": resumo, "detalhe": detalhe, "documentos": next(iter((corpo or {}).get("content") or []), None)}

    def _get(self, caminho: str, parametros: dict[str, str]) -> dict[str, Any] | None:
        resposta = self.http.get(
            f"{self.settings.api}/{caminho}",
            params=parametros,
            headers={"Authorization": f"Bearer {self._token}", "Accept": "application/json", "country": "BR", "requestTraceId": str(uuid.uuid4())},
            timeout=30,
        )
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
    documentos = _enxugar_documentos(rota.get("documentos"))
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
    enviadas: dict[str, int] = {}
    falhas: list[str] = []
    for filial in leitor.settings.filiais:
        dia, lido_em = hoje(), datetime.now(timezone.utc)
        try:
            try:
                rotas = leitor.ler_filial(filial, dia)
            except SessaoVencida:
                leitor.usar_token(entrar())
                rotas = leitor.ler_filial(filial, dia)
            if rotas is None:
                leitor.log(f"Filial {filial}: este usuário do BEES não tem acesso.")
                continue
            # Em partes, para o envio não ficar grande. Sem mudança, vai um envio vazio que renova a hora da leitura.
            for inicio in range(0, max(len(rotas), 1), ROTAS_POR_ENVIO):
                parte = rotas[inicio:inicio + ROTAS_POR_ENVIO]
                leitor.enviar(filial, dia, parte, lido_em)
                leitor.marcar_enviadas(parte)
            enviadas[filial] = len(rotas)
            leitor.log(f"Filial {filial}: {len(rotas)} rotas com novidade.")
        except requests.RequestException as exc:
            # Uma operação com problema não impede as outras.
            falhas.append(filial)
            codigo = exc.response.status_code if exc.response is not None else "sem resposta"
            leitor.log(f"Filial {filial}: falhou ({type(exc).__name__}, {codigo}).")
    if not enviadas:
        raise RuntimeError("Nenhuma operação foi enviada." + (f" Falharam: {', '.join(falhas)}." if falhas else " O usuário do BEES não enxerga nenhuma."))
    return enviadas
