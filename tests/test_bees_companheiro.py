from __future__ import annotations

import sys
import time

from workers.bees_companheiro import LeitorBeesCompanheiro

ESPERAR = "import sys; print('pronto', flush=True); sys.stdin.read()"


def _leitor(tmp_path, codigo, **k):
    (tmp_path / "cli.py").write_text(codigo, encoding="utf-8")
    return LeitorBeesCompanheiro(pasta=tmp_path, python=sys.executable, **k)


def _ate(condicao):
    limite = time.monotonic() + 10
    while not condicao():
        assert time.monotonic() < limite
        time.sleep(0.02)


def test_sem_usuario_no_env_nao_liga(tmp_path, monkeypatch):
    monkeypatch.delenv("BEES_USER", raising=False)
    assert _leitor(tmp_path, ESPERAR).ligar() is False


def test_fecha_junto_com_o_worker(tmp_path, monkeypatch):
    monkeypatch.setenv("BEES_USER", "u")
    leitor = _leitor(tmp_path, ESPERAR)
    assert leitor.ligar()
    _ate(lambda: leitor._processo is not None)
    leitor.desligar()
    assert leitor._processo.poll() == 0


def test_religa_quando_cai(tmp_path, monkeypatch):
    monkeypatch.setenv("BEES_USER", "u")
    marca = tmp_path / "vezes"
    leitor = _leitor(tmp_path, f"open(r'{marca}', 'a').write('x')", espera=0.05)
    leitor.ligar()
    _ate(lambda: marca.exists() and len(marca.read_text()) >= 2)
    leitor.desligar()
