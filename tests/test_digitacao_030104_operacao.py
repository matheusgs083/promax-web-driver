import json

import pytest

from entrypoints.processes import digitacao_030104 as entrada


class _DigitacaoFalsa:
    """Guarda o que seria enviado ao Promax; responde como se tudo fosse aceito."""

    def __init__(self):
        self.enviados = []
        self.form = {"cdCondicaoPagto": "408"}
        self.opcoes_novas = {}
        self.condicao_travada = False

    def enviar(self, opcao, nome, campos=None, **_kwargs):
        self.enviados.append((opcao, dict(campos or {}), dict(self.form)))
        self.form.update(campos or {})
        return "AdicionaLista"

    def informar_cliente(self, cliente):
        self.cliente = cliente


def _pedido(**extra):
    return {"vendedor": "992", "cliente": "16883", "itens": [{"produto": "2349", "quantidade": 2, "preco": "44,00"}], **extra}


def test_venda_continua_operacao_1_com_preco():
    d = _DigitacaoFalsa()
    entrada._prepare_order(d, _pedido(), {"408"})
    assert d.enviados[1][:2] == ("4", {"cdOperacao": "1"})
    assert d.form["valorTTV"] != ""


def test_bonificacao_e_operacao_2_sem_preco():
    d = _DigitacaoFalsa()
    entrada._prepare_order(d, _pedido(operacao="2"), {"408"})
    assert d.enviados[1][:2] == ("4", {"cdOperacao": "2"})
    assert d.form["valorTTV"] == ""  # preço da tabela do Promax


def test_operacao_invalida_e_recusada(tmp_path):
    arquivo = tmp_path / "pedido.json"
    arquivo.write_text(json.dumps({"unidade": "0640002", "pedidos": [_pedido(operacao="33")]}), encoding="utf-8")
    with pytest.raises(ValueError, match="operação"):
        entrada._load(str(arquivo))
