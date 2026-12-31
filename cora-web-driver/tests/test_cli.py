import json
import os
import sys
from datetime import date
from types import SimpleNamespace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1]))

import pytest

from cli import baixar_critica_da_proxima_entrega, main
from cora_http import CoraErro


def test_health_reads_cora_configuration(monkeypatch, capsys):
    monkeypatch.setenv("CORA_URL", "https://cora.example.test/")
    monkeypatch.setenv("CORA_HEADLESS", "1")
    monkeypatch.setattr(sys, "argv", ["cli.py", "health"])
    assert main() == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload == {"site": "cora", "url": "https://cora.example.test/", "headless": True}


def test_unknown_operation_fails_explicitly(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["cli.py", "executar", "--operacao", "pedidos"])
    assert main() == 30
    assert "não implementada" in json.loads(capsys.readouterr().out)["message"]


class _ClienteFalso:
    def __init__(self, pasta, com_pedidos):
        self.pasta, self.com_pedidos, self.pedidas = pasta, com_pedidos, []

    def baixar_critica(self, entrega, _pasta):
        self.pedidas.append(entrega)
        arquivo = self.pasta / f"{entrega}.csv"
        arquivo.write_bytes("\ufeffCód. cliente;Peso item\r\n".encode() + (b"1;2,5\r\n" if entrega in self.com_pedidos else b""))
        return arquivo


def _buscar(tmp_path, hoje, com_pedidos):
    cliente = _ClienteFalso(tmp_path, com_pedidos)
    settings = SimpleNamespace(holidays=frozenset({date(2027, 1, 1)}), download_dir=tmp_path)
    return cliente, lambda: baixar_critica_da_proxima_entrega(cliente, settings, hoje, lambda _msg: None)


def test_sabado_vazio_depois_do_feriado_vai_para_segunda(tmp_path):
    cliente, buscar = _buscar(tmp_path, date(2026, 12, 31), {date(2027, 1, 4)})
    assert buscar()[0] == date(2027, 1, 4)
    assert cliente.pedidas == [date(2027, 1, 2), date(2027, 1, 4)]


def test_sabado_com_pedido_continua_sabado(tmp_path):
    cliente, buscar = _buscar(tmp_path, date(2026, 12, 31), {date(2027, 1, 2), date(2027, 1, 4)})
    assert buscar()[0] == date(2027, 1, 2)
    assert len(cliente.pedidas) == 1


def test_dia_normal_vazio_nao_pula_para_outro_dia(tmp_path):
    cliente, buscar = _buscar(tmp_path, date(2026, 12, 28), {date(2026, 12, 30)})
    with pytest.raises(CoraErro, match="29/12/2026"):
        buscar()
    assert cliente.pedidas == [date(2026, 12, 29)]
