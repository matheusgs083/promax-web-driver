"""Login no portal BEES Deliver pelo Edge, como uma pessoa faria.

O portal usa o login da Microsoft (e-mail numa tela, senha na outra). Depois de entrar,
o próprio portal chama a API com um token; o robô usa esse mesmo token, só em memória.
Se aparecer código por celular, CAPTCHA ou outra confirmação, o robô para e avisa.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from typing import Any
from urllib.parse import urlsplit

from selenium.common.exceptions import StaleElementReferenceException, WebDriverException
from selenium.webdriver.common.by import By

from config import BeesSettings

CAMPO_EMAIL = "input#signInName, input[placeholder*='email' i], input#email, input#i0116, input[type='email'], input[name='loginfmt']"
CAMPO_SENHA = "input[type='password']"
BOTAO = "#continue, #next, #idSIButton9"
# Só quando a tela não tem nenhum dos de cima: "entrar com outra conta" também é um botão de enviar.
BOTAO_QUALQUER = "button[type='submit'], input[type='submit']"
ERROS = ".error.itemLevel, .error.pageLevel, #claimVerificationServerError, #usernameError, #passwordError"
SEGUNDOS_PARA_REABRIR = 20.0
HOSTS_LOGIN = ("b2clogin.com", "login.microsoftonline.com")


class LoginRecusado(RuntimeError):
    """Usuário ou senha recusados: tentar de novo pode bloquear a conta."""


class LoginIncompleto(RuntimeError):
    """A tela não chegou ao fim (lenta, mudou ou pediu uma confirmação)."""


def abrir_navegador(settings: BeesSettings) -> Any:
    from selenium import webdriver

    opcoes = webdriver.EdgeOptions()
    opcoes.add_argument("--inprivate")
    opcoes.add_argument("--disable-notifications")
    opcoes.add_argument("--window-size=1280,900")
    if not settings.mostrar_navegador:
        opcoes.add_argument("--headless=new")
    opcoes.set_capability("ms:loggingPrefs", {"performance": "ALL"})
    return webdriver.Edge(options=opcoes)


def obter_token(settings: BeesSettings, *, abrir: Callable[[BeesSettings], Any] = abrir_navegador) -> str:
    return entrar(settings, f"{settings.portal}/routes", lambda registros: token_nas_chamadas(registros, settings.api), abrir=abrir)


def entrar(settings: Any, inicio: str, extrair: Callable[[list[dict[str, Any]]], Any], *, abrir: Callable[[Any], Any] = abrir_navegador, reabrir: bool = False) -> Any:
    """Entra no portal e devolve o que ``extrair`` achar nas chamadas que a própria tela fez.

    ``reabrir``: já dentro do portal e sem achar nada, abre ``inicio`` mais uma vez.
    """
    navegador = abrir(settings)
    try:
        navegador.set_page_load_timeout(settings.espera_login)
        navegador.get(inicio)
        limite = time.monotonic() + settings.espera_login
        email_enviado = senha_enviada = False
        dentro_desde = 0.0
        while time.monotonic() < limite:
            achado = extrair(_registros(navegador))
            if achado:
                return achado
            try:
                erro = _texto_visivel(navegador, ERROS)
                if erro and email_enviado:
                    raise LoginRecusado(f"O BEES recusou o login: {erro}")
                senha = _visivel(navegador, CAMPO_SENHA)
                if senha is not None and not senha_enviada:
                    _preencher(navegador, senha, settings.senha)
                    senha_enviada = True
                elif not email_enviado and (campo := _visivel(navegador, CAMPO_EMAIL)) is not None:
                    _preencher(navegador, campo, settings.usuario)
                    email_enviado = True
                elif senha_enviada and (nao := _visivel(navegador, "#idBtn_Back")) is not None:
                    nao.click()  # "Continuar conectado?": não
                elif reabrir and senha_enviada and urlsplit(navegador.current_url).hostname == urlsplit(inicio).hostname:
                    dentro_desde = dentro_desde or time.monotonic()
                    if time.monotonic() - dentro_desde > SEGUNDOS_PARA_REABRIR:
                        reabrir = False
                        navegador.get(inicio)
            except StaleElementReferenceException:
                pass  # a tela trocou no meio da leitura
            time.sleep(0.5)
        onde = urlsplit(navegador.current_url).hostname or ""
        if any(onde.endswith(host) for host in HOSTS_LOGIN):
            raise LoginIncompleto("O login do BEES não terminou. Pode ter pedido um código ou outra confirmação: entre uma vez pelo navegador e confira.")
        raise LoginIncompleto("Entrei no portal, mas ele não carregou a tela a tempo.")
    finally:
        try:
            navegador.quit()
        except WebDriverException:
            pass


def token_nas_chamadas(registros: list[dict[str, Any]], api: str) -> str:
    """Token que o portal mandou para a API de rotas (e só para ela)."""
    destino = urlsplit(api).netloc
    for registro in registros:
        try:
            mensagem = json.loads(registro["message"])["message"]
        except (KeyError, TypeError, ValueError):
            continue
        if mensagem.get("method") != "Network.requestWillBeSent":
            continue
        pedido = mensagem.get("params", {}).get("request", {})
        if urlsplit(str(pedido.get("url") or "")).netloc != destino:
            continue
        for nome, valor in (pedido.get("headers") or {}).items():
            if nome.lower() == "authorization" and str(valor).startswith("Bearer "):
                return str(valor)[7:]
    return ""


def _registros(navegador: Any) -> list[dict[str, Any]]:
    try:
        return navegador.get_log("performance")
    except WebDriverException:
        return []


def _visivel(navegador: Any, seletor: str) -> Any | None:
    return next((e for e in navegador.find_elements(By.CSS_SELECTOR, seletor) if e.is_displayed() and e.is_enabled()), None)


def _texto_visivel(navegador: Any, seletor: str) -> str:
    return next((e.text.strip() for e in navegador.find_elements(By.CSS_SELECTOR, seletor) if e.is_displayed() and e.text.strip()), "")


def _preencher(navegador: Any, campo: Any, valor: str) -> None:
    campo.clear()
    campo.send_keys(valor)
    limite = time.monotonic() + 5
    while time.monotonic() < limite:  # o botão só habilita depois da validação do campo
        certos = [e for e in navegador.find_elements(By.CSS_SELECTOR, BOTAO) if e.is_displayed()]
        botao = next((e for e in certos if e.is_enabled()), None) if certos else _visivel(navegador, BOTAO_QUALQUER)
        if botao is not None:
            botao.click()
            return
        time.sleep(0.2)
    campo.submit()
