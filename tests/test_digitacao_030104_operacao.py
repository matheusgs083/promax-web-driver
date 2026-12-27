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


class _DigitacaoComRecusa(_DigitacaoFalsa):
    def __init__(self, recusas, erro=None):
        super().__init__()
        self.recusas, self.erro = recusas, erro

    def enviar(self, opcao, nome, campos=None, **kwargs):
        texto = super().enviar(opcao, nome, campos, **kwargs)
        produto = self.form.get("codProduto")
        if opcao == "7" and produto in self.recusas:
            self.form["codProduto"] = ""  # o Promax limpa a tela ao recusar
            if self.erro:
                raise self.erro
            raise entrada.Parada(f"{nome}: Promax respondeu", [self.recusas[produto]])
        return texto


def _varios():
    return _pedido(itens=[{"produto": p, "quantidade": 5, "preco": "10,00"} for p in ("1", "2", "3", "4")])


def test_lista_todos_os_produtos_recusados_e_nao_salva():
    d = _DigitacaoComRecusa({"2": "Saldo Insuficiente na Cora: 0.", "4": "Produto bloqueado."})
    with pytest.raises(entrada.ItensRecusados) as erro:
        entrada._prepare_order(d, _varios(), {"408"})
    assert str(erro.value) == "Produto 2 (qtd. 5): Saldo Insuficiente na Cora: 0. | Produto 4 (qtd. 5): Produto bloqueado."
    assert [i["produto"] for i in erro.value.itens] == ["2", "4"]
    itens = [form for opcao, _campos, form in d.enviados if opcao == "7"]
    assert len(itens) == 4 and not any(opcao == "6" for opcao, *_ in d.enviados)
    assert itens[2]["itensLista"] == itens[1]["itensLista"]  # o recusado não entra na lista


def test_falha_de_rede_no_item_interrompe_na_hora():
    d = _DigitacaoComRecusa({"2": ""}, erro=RuntimeError("Promax fora do ar"))
    with pytest.raises(RuntimeError, match="fora do ar"):
        entrada._prepare_order(d, _varios(), {"408"})
    assert sum(opcao == "7" for opcao, *_ in d.enviados) == 2
