from __future__ import annotations

import json
import sys
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from config import OneSettings  # noqa: E402
from excecoes import AcessoVencido, BeesOne, Recusada, SemResposta, acesso_nas_chamadas, atender  # noqa: E402
import login  # noqa: E402
from login import LoginRecusado  # noqa: E402

SETTINGS = OneSettings(usuario="u", senha="s3nh4", central="http://central", token_central="t0k3n")
PEDIDO = {"id": 7, "filial": "4", "centro": "747548", "cliente": "11633", "documento": "91056551453", "nome": "RC", "tipo": "inclusao", "data_entrega": "2026-12-31", "prazo_data": "2026-12-30", "prazo_hora": "17:00"}
CLIENTES = [{"code": "11633", "document": "20637911000131"}, {"code": "11633", "document": "91056551453"}]


def _gravada(**muda: Any) -> dict[str, Any]:
    return {"id": "abc-1", "type": "Inclusion", "date": "2026-12-31", "expiration": {"date": "2026-12-30", "time": "17:00:00"}, "ddc": {"code": "747548", "name": "Sumé"}, "client": {"vendorAccountId": "91056551453"}, **muda}


class Resposta:
    is_redirect = False

    def __init__(self, status: int, corpo: Any = None) -> None:
        self.status_code, self._corpo, self.text = status, corpo, json.dumps(corpo)
        self.content = b"" if corpo is None else self.text.encode()

    def json(self) -> Any:
        return self._corpo


class Portal:
    """BEES One de mentira: grava o que recebe, como a tela."""

    def __init__(self, existentes: Any = (), *, post: Any = None, gravar: Any = True) -> None:
        self.lista, self.post, self.gravar = list(existentes), post, gravar
        self.lancados: list[Any] = []
        self.urls: list[str] = []

    def request(self, metodo: str, url: str, *, headers: Any, timeout: int, allow_redirects: bool, json: Any = None) -> Resposta:
        self.urls.append(url)
        if metodo == "POST":
            self.lancados.append(json)
            if isinstance(self.post, Exception):
                raise self.post
            if self.gravar:
                self.lista.append(self.gravar if isinstance(self.gravar, dict) else _gravada())
            return self.post or Resposta(201, {"successes": [1], "failures": []})
        if "distribution-centers" in url:
            return Resposta(200, {"content": [{"ddcCode": "747548"}, {"ddcCode": "747530"}]})
        consulta = parse_qs(urlsplit(url).query)
        return Resposta(200, CLIENTES if "resumed" in consulta["urlRequest"][0] else {"content": self.lista, "totalPages": 1})


FIXO = {**PEDIDO, "tipo": "fixo", "data_entrega": "", "prazo_data": "", "prazo_hora": "", "dias_fixos": ["WEDNESDAY", "FRIDAY"]}
SEMANA = ("SUNDAY", "MONDAY", "TUESDAY", "WEDNESDAY", "THURSDAY", "FRIDAY", "SATURDAY")


def _conta(**muda: Any) -> dict[str, Any]:
    dias = [{"day": d, "minimumOrderValue": 50 if d == "FRIDAY" else None, "fee": 5 if d == "FRIDAY" else None, "type": {"TUESDAY": "REGULAR", "FRIDAY": "FLEX"}.get(d, "NO_DELIVERY")} for d in SEMANA]
    return {"id": "c1", "vendorAccountId": "91056551453", "deliveryCenter": {"code": "0747548", "erpCode": "747548", "name": "Sumé"}, "isException": True, "deliveryFrequency": "BIWEEKLY", "deliveryMethod": "DELIVERY_WINDOW", "daysOfWeek": dias, **muda}


class PortalFixo(Portal):
    def __init__(self, contas: Any, **k: Any) -> None:
        super().__init__(**k)
        self.contas = contas

    def request(self, metodo: str, url: str, **k: Any) -> Resposta:
        if "v1/accounts" not in url:
            return super().request(metodo, url, **k)
        if metodo == "GET":
            return Resposta(200, {"content": self.contas})
        self.lancados.append(k["json"])
        if isinstance(self.post, Exception):
            raise self.post
        if self.gravar:
            self.contas[0] = {**self.contas[0], "isException": True, "daysOfWeek": k["json"][0]["daysOfWeek"]}
        return self.post or Resposta(200, [{"vendorAccountId": "91056551453"}])


def _one(portal: Any) -> BeesOne:
    one = BeesOne(SETTINGS, http=portal, dormir=lambda _: None)
    one.usar({"authorization": "Bearer x", "vendorid": "v"})
    return one


class LancarTest(unittest.TestCase):
    def test_lanca_igual_a_tela_no_cliente_do_documento(self) -> None:
        portal = Portal()
        self.assertEqual(_one(portal).lancar(PEDIDO), ("salva", "", "abc-1"))
        self.assertEqual(portal.lancados[0]["postRuleInclusion"], [{
            "deliveryDate": "2026-12-31", "audienceName": None, "type": "ClientOnly", "clientDocument": "91056551453", "flexible": False,
            "localExpirationDate": "2026-12-30", "localExpirationTime": "17:00",
        }])
        self.assertTrue(portal.urls[0].endswith("api?urlRequest=delivery-window/api/v2/Client/resumed&search=11633"))

    def test_exclusao_vai_sem_prazo(self) -> None:
        portal = Portal(gravar=_gravada(type="Exclusion", expiration=None))
        self.assertEqual(_one(portal).lancar({**PEDIDO, "tipo": "exclusao", "prazo_data": "", "prazo_hora": ""})[0], "salva")
        self.assertEqual((portal.lancados[0]["postRuleInclusion"], len(portal.lancados[0]["postRuleExclusion"])), ([], 1))

    def test_nao_repete_o_que_ja_existe(self) -> None:
        portal = Portal([_gravada()])
        self.assertEqual(_one(portal).lancar(PEDIDO)[0], "ja_existia")
        for outra in (_gravada(expiration={"date": "2026-12-30", "time": "12:00:00"}), _gravada(ddc={"code": "747530"})):
            portal = Portal([outra])
            with self.assertRaises(Recusada):
                _one(portal).lancar(PEDIDO)
            self.assertEqual(portal.lancados, [])

    def test_documento_diferente_nao_lanca(self) -> None:
        portal = Portal()
        with self.assertRaises(Recusada):
            _one(portal).lancar({**PEDIDO, "documento": "11111111111"})
        with self.assertRaisesRegex(Recusada, "dRevendas"):
            _one(portal).lancar({**PEDIDO, "centro": ""})
        self.assertEqual(portal.lancados, [])

    def test_so_diz_salva_quando_aparece_na_lista(self) -> None:
        self.assertEqual(_one(Portal(gravar=False)).lancar(PEDIDO)[0], "conferir")
        self.assertEqual(_one(Portal(gravar=_gravada(ddc={"code": "747530"}))).lancar(PEDIDO)[0], "conferir")

    def test_recusa_e_falta_de_resposta(self) -> None:
        with self.assertRaisesRegex(Recusada, "a data já passou"):
            _one(Portal(post=Resposta(200, {"successes": [], "failures": [{"reason": "EarlierDate"}]}), gravar=False)).lancar(PEDIDO)
        with self.assertRaises(Recusada):
            _one(Portal(post=Resposta(400, {}), gravar=False)).lancar(PEDIDO)
        for ruim in (requests.Timeout(), Resposta(502)):
            with self.assertRaises(SemResposta):
                _one(Portal(post=ruim, gravar=False)).lancar(PEDIDO)


class FixoTest(unittest.TestCase):
    def test_troca_os_dias_e_guarda_os_de_antes(self) -> None:
        portal = PortalFixo([_conta()])
        self.assertEqual(_one(portal).lancar(FIXO), ("salva", "Antes: terça, sexta.", "c1"))
        corpo = portal.lancados[0][0]
        self.assertEqual({k: v for k, v in corpo.items() if k != "daysOfWeek"}, {"vendorAccountId": "91056551453", "deliveryFrequency": "BIWEEKLY", "deliveryMethod": "DELIVERY_WINDOW", "deliveryRange": None, "clickAndCollectEnabled": None, "exception": True})
        # Sexta já era Flex e continua: não perde o mínimo nem a taxa.
        self.assertEqual({d["day"]: (d["type"], d["fee"]) for d in corpo["daysOfWeek"] if d["type"] != "NO_DELIVERY"}, {"WEDNESDAY": ("REGULAR", None), "FRIDAY": ("FLEX", 5)})
        self.assertEqual(len(corpo["daysOfWeek"]), 7)

    def test_cliente_no_padrao_passa_a_ter_fixo_proprio(self) -> None:
        mesmos = {**FIXO, "dias_fixos": ["TUESDAY", "FRIDAY"]}
        portal = PortalFixo([_conta(isException=False)])
        self.assertEqual(_one(portal).lancar(mesmos)[:2], ("salva", "Antes: terça, sexta (padrão da operação)."))
        self.assertEqual((_one(portal).lancar(mesmos)[0], len(portal.lancados)), ("ja_existia", 1))

    def test_nao_mexe_quando_ha_duvida(self) -> None:
        for contas, pedido in (([], FIXO), ([_conta(), _conta()], FIXO), ([_conta(deliveryCenter={"erpCode": "747530"})], FIXO), ([_conta(deliveryMethod="DELIVERY_RANGE")], FIXO), ([_conta()], {**FIXO, "dias_fixos": []})):
            portal = PortalFixo(contas)
            with self.assertRaises(Recusada):
                _one(portal).lancar(pedido)
            self.assertEqual(portal.lancados, [])

    def test_so_diz_salva_quando_os_dias_mudaram(self) -> None:
        self.assertEqual(_one(PortalFixo([_conta()], gravar=False)).lancar(FIXO)[0], "conferir")
        self.assertEqual(_one(PortalFixo([_conta()], post=Resposta(200))).lancar(FIXO)[0], "salva")  # resposta vazia
        with self.assertRaises(Recusada):
            _one(PortalFixo([_conta()], gravar=False, post=Resposta(200, [{"errors": [{"code": "ValidationFailed"}]}]))).lancar(FIXO)
        with self.assertRaises(SemResposta):
            _one(PortalFixo([_conta()], gravar=False, post=requests.Timeout())).lancar(FIXO)


class AcessoTest(unittest.TestCase):
    def _registro(self, url: str, **cabecalhos: str) -> dict[str, Any]:
        return {"message": json.dumps({"message": {"method": "Network.requestWillBeSent", "params": {"request": {"url": url, "headers": cabecalhos}}}})}

    def test_so_pega_o_token_mandado_para_o_bees_one(self) -> None:
        certo = {"Authorization": "Bearer abc", "vendorId": "v", "country": "BR", "Cookie": "x"}
        api = "/api/flexdelivery-bff/api?urlRequest=x"
        self.assertEqual(acesso_nas_chamadas([self._registro(f"https://outro.com{api}", **certo), self._registro(f"https://one.bees.com{api}")], SETTINGS.portal), {})
        self.assertEqual(acesso_nas_chamadas([self._registro(f"https://one.bees.com{api}", **certo)], SETTINGS.portal), {"authorization": "Bearer abc", "vendorid": "v", "country": "BR"})
        self.assertNotIn("s3nh4", repr(SETTINGS))

    def test_serve_o_acesso_da_tela_de_cdds_que_abre_depois_do_login(self) -> None:
        cdds = "https://one.bees.com/api/bees-one-da-distribution-center-bff/api/v1/distribution-centers?page=1"
        self.assertTrue(acesso_nas_chamadas([self._registro(cdds, Authorization="Bearer abc", vendorId="v")], SETTINGS.portal))
        self.assertEqual(acesso_nas_chamadas([self._registro(cdds, Authorization="Bearer abc")], SETTINGS.portal), {})

    def test_reabre_a_tela_se_entrar_e_nada_aparecer(self) -> None:
        class Navegador:
            current_url = "https://one.bees.com/outra"
            abertas: list[str] = []

            def get(self, url: str) -> None:
                self.abertas.append(url)

            def set_page_load_timeout(self, _: float) -> None: ...

            def quit(self) -> None: ...

        senha = object()
        visiveis = iter([senha])  # a senha aparece uma vez; depois já está dentro
        nav = Navegador()
        with patch.object(login, "_visivel", lambda *_: next(visiveis, None)), patch.object(login, "_texto_visivel", lambda *_: ""), patch.object(login, "_preencher", lambda *_: None), patch.object(
            login, "_registros", lambda n: n.abertas), patch.object(login, "SEGUNDOS_PARA_REABRIR", 0.1), patch.object(login.time, "sleep", lambda _: None):
            self.assertEqual(login.entrar(SETTINGS, "https://one.bees.com/x", lambda abertas: len(abertas) == 2 and "ok", abrir=lambda _: nav, reabrir=True), "ok")

    def test_espera_o_continuar_em_vez_de_clicar_em_entrar_com_outra_conta(self) -> None:
        class Botao:
            def __init__(self, nome: str, ligado: bool) -> None:
                self.nome, self.ligado = nome, ligado

            def is_displayed(self) -> bool:
                return True

            def is_enabled(self) -> bool:
                agora, self.ligado = self.ligado, True  # habilita logo depois da validação
                return agora

            def click(self) -> None:
                cliques.append(self.nome)

        cliques: list[str] = []
        continuar, outra_conta = Botao("continuar", False), Botao("outra conta", True)
        nav = SimpleNamespace(find_elements=lambda _, seletor: [continuar] if "#next" in seletor else [continuar, outra_conta])
        campo = SimpleNamespace(clear=lambda: None, send_keys=lambda _: None, submit=lambda: cliques.append("submit"))
        with patch.object(login.time, "sleep", lambda _: None):
            login._preencher(nav, campo, "x")
        self.assertEqual(cliques, ["continuar"])


class Central:
    def __init__(self, parar: threading.Event) -> None:
        self.parar, self.falas = parar, []

    def post(self, url: str, *, json: Any, headers: Any, timeout: int) -> Any:
        self.falas.append((url.rsplit("excecoes/", 1)[1], json))
        primeira = len(self.falas) == 1
        if not primeira:
            self.parar.set()

        class R:
            def raise_for_status(self) -> None: ...

            def json(self) -> Any:
                return {"excecoes": [PEDIDO] if primeira else []}

        return R()


class AtenderTest(unittest.TestCase):
    def _rodar(self, one: Any, entrar: Any) -> list[Any]:
        parar = threading.Event()
        central = Central(parar)
        atender(SETTINGS, entrar, parar=parar, log=lambda _: None, one=one, http=central, computador="PC", espera=0)
        return central.falas

    def test_devolve_o_resultado(self) -> None:
        falas = self._rodar(BeesOne(SETTINGS, http=Portal(), dormir=lambda _: None), lambda: {"authorization": "Bearer x"})
        self.assertEqual((falas[0][1]["ligou"], falas[0][1]["centros"]), (True, []))
        self.assertEqual(falas[1], ("7/resultado", {"worker": "PC", "status": "salva", "mensagem": "", "protocolo": "abc-1"}))

    def test_acesso_vencido_entra_de_novo_uma_vez(self) -> None:
        class Vencido(BeesOne):
            vezes = 0

            def lancar(self, pedido: Any) -> Any:
                self.vezes += 1
                if self.vezes == 1:
                    raise AcessoVencido
                return "salva", "", ""

        entradas: list[int] = []
        falas = self._rodar(Vencido(SETTINGS, http=Portal()), lambda: entradas.append(1) or {"authorization": "x"})
        self.assertEqual((len(entradas), falas[1][1]["status"]), (2, "salva"))

    def test_descobre_os_cdds_da_conta(self) -> None:
        parar = threading.Event()

        class Ociosa(Central):
            def post(self, url: str, **k: Any) -> Any:
                resposta = super().post(url, **k)
                resposta.json = lambda: {"excecoes": []}
                return resposta

        central = Ociosa(parar)
        atender(SETTINGS, lambda: {"authorization": "Bearer x"}, parar=parar, log=lambda _: None, one=BeesOne(SETTINGS, http=Portal()), http=central, computador="PC", espera=0)
        self.assertEqual([f[1]["centros"] for f in central.falas], [[], ["747548", "747530"]])

    def test_senha_recusada_trava_e_nao_insiste(self) -> None:
        def recusar() -> Any:
            raise LoginRecusado("Senha errada.")

        self.assertEqual([f[0] for f in self._rodar(BeesOne(SETTINGS, http=Portal()), recusar)], ["proximas", "travar"])


if __name__ == "__main__":
    unittest.main()
