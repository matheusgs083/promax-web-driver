from core.files.nomes_relatorios import nome_arquivo_0512


def test_0512_usa_prefixo_pontuado_para_manter_substituicao_mensal():
    assert nome_arquivo_0512("2026") == "05,12 2026 nomeUnidade0512"
