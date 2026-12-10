"""Nomes estáveis dos relatórios publicados na rede."""


def nome_arquivo_0512(ano: str) -> str:
    """Mantém o separador que o pós-processamento converte em ``05.12``."""
    return f"05,12 {str(ano).strip()} nomeUnidade0512"
