from __future__ import annotations

import json
import sys
import threading
import unittest
from datetime import date
from pathlib import Path
from typing import Any

import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from config import BeesSettings  # noqa: E402
from login import LoginRecusado, token_nas_chamadas  # noqa: E402
from painel import atender  # noqa: E402
from rotas import LeitorBees, ler_e_enviar  # noqa: E402

SETTINGS = BeesSettings(usuario="u", senha="s3nh4", central="http://central", token_central="t0k3n", filiais=("3", "4"))
RESUMO = {"id": "abc", "displayId": "99103", "driverId": "x", "lastUpdateTimestamp": "1"}
DETALHE = {"driver": {"phone": "83999"}, "deviceInformation": {"batteryLevel": 9, "firebaseToken": "f"}, "trips": [{"visits": [{"accountExternalId": "1", "accountId": "zz"}]}]}
NOTAS = {"driver": {"phone": "83999"}, "trips": [{"visits": [{"account": {"accountExternalId": "1", "taxId": "CPF123", "owner": {"firstName": "Ana", "phone": "83 98888-0000"}}, "documents": [{"externalId": "0747530-000254766-003", "total": 10.5, "items": [{"sku": "0000503", "quantity": 2, "package": {"name": "Caixa Com 6 Unidades.", "packageId": "1"}}]}]}]}]}


class Resposta:
    def __init__(self, status: int, corpo: Any = None) -> None:
        self.status_code, self._corpo = status, corpo

    def json(self) -> Any:
        return self._corpo

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise requests.HTTPError(response=self)  # type: ignore[arg-type]


class Sessao:
    def __init__(self, *, sem_acesso: str = "", vencer: int = 0) -> None:
        self.gets: list[str] = []
        self.posts: list[dict[str, Any]] = []
        self.sem_acesso, self.vencer = sem_acesso, vencer

    def get(self, url: str, *, params: Any, headers: Any, timeout: int) -> Resposta:
        self.gets.append(url)
        if self.vencer:
            self.vencer -= 1
            return Resposta(401)
        if "summaries" in url:
            return Resposta(403) if params["distributionCenterId"] == self.sem_acesso else Resposta(200, {"content": [{**RESUMO, "id": params["distributionCenterId"]}], "pagination": {"totalElements": 1}})
        return Resposta(200, {"content": [NOTAS]}) if "v2/tours" in url else Resposta(200, DETALHE)

    def post(self, url: str, *, json: Any, headers: Any, timeout: int) -> Resposta:
        self.posts.append(json)
        return Resposta(200, {"ok": True})


def _leitor(sessao: Sessao) -> LeitorBees:
    return LeitorBees(SETTINGS, sessao=sessao, log=lambda _: None, dormir=lambda _: None)


class BeesTest(unittest.TestCase):
    def _volta(self, leitor: LeitorBees, logins: list[int]) -> dict[str, int]:
        return ler_e_enviar(leitor, lambda: logins.append(1) or "tok", hoje=lambda: date(2026, 12, 29))

    def test_pula_operacao_sem_acesso(self) -> None:
        sessao = Sessao(sem_acesso="0747548")
        self.assertEqual(self._volta(_leitor(sessao), []), {"3": 1})

    def test_so_pede_detalhe_de_rota_que_mudou(self) -> None:
        sessao, logins = Sessao(sem_acesso="0747548"), []
        leitor = _leitor(sessao)
        self._volta(leitor, logins)
        self._volta(leitor, logins)
        self.assertEqual((sum("details" in u for u in sessao.gets), sum("v2/tours" in u for u in sessao.gets)), (1, 1))
        self.assertEqual([len(p["rotas"]) for p in sessao.posts], [1, 0])
        self.assertEqual(len(logins), 1)

    def test_sessao_vencida_entra_de_novo_uma_vez(self) -> None:
        logins: list[int] = []
        self.assertEqual(self._volta(_leitor(Sessao(vencer=1)), logins), {"3": 1, "4": 1})
        self.assertEqual(len(logins), 2)

    def test_dado_pessoal_nao_sai_do_pc(self) -> None:
        sessao = Sessao()
        self._volta(_leitor(sessao), [])
        enviado = json.dumps(sessao.posts)
        for proibido in ("83999", "CPF123", "packageId", "firebase", "accountId\"", "driverId"):
            self.assertNotIn(proibido, enviado)
        self.assertIn("accountExternalId", enviado)
        self.assertEqual(sessao.posts[0]["rotas"][0]["documentos"]["trips"][0]["visits"][0]["documents"][0]["items"][0]["quantity"], 2)

    def test_painel_manda_ler_e_recebe_o_fim(self) -> None:
        self.assertEqual(self._atender(lambda: "tok"), [{"worker": "pc", "erro": "", "bloqueado": False}])

    def test_senha_recusada_trava_pela_central(self) -> None:
        def recusar() -> str:
            raise LoginRecusado("O BEES recusou o login.")

        fim = self._atender(recusar)[0]
        self.assertTrue(fim["bloqueado"])
        self.assertNotIn("s3nh4", fim["erro"])

    def _atender(self, entrar: Any) -> list[dict[str, Any]]:
        parar, fins = threading.Event(), []

        class Central:
            def post(self, url: str, *, json: Any, headers: Any, timeout: int) -> Resposta:
                if url.endswith("/vez"):
                    return Resposta(200, {"ler": True})
                fins.append(json)
                parar.set()
                return Resposta(200, {"ok": True})

        atender(SETTINGS, entrar, parar=parar, log=lambda _: None, leitor=_leitor(Sessao()), http=Central(), computador="pc", espera=0)
        return fins

    def test_senha_e_token_fora_do_repr(self) -> None:
        self.assertNotIn("s3nh4", repr(SETTINGS))
        self.assertNotIn("t0k3n", repr(SETTINGS))

    def test_token_so_do_destino_certo(self) -> None:
        def registro(url: str) -> dict[str, str]:
            return {"message": json.dumps({"message": {"method": "Network.requestWillBeSent", "params": {"request": {"url": url, "headers": {"Authorization": f"Bearer {url}"}}}}})}

        api = "https://services.bees-platform.com/api"
        self.assertEqual(token_nas_chamadas([registro("https://outro.com/x"), {"message": "lixo"}], api), "")
        self.assertEqual(token_nas_chamadas([registro(f"{api}/x")], api), f"{api}/x")


if __name__ == "__main__":
    unittest.main()
