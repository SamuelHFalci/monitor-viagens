"""Provedores de preço.

Cada provedor implementa:
    buscar_voo(viagem, combo, cfg, agora)          -> dict | None
    buscar_hospedagens(viagem, combo, cfg, agora)  -> list[dict]

Formato do voo:
    {preco, companhia, escalas, duracao_min, resumo, link,
     nivel_google, faixa_tipica: [min, max] | None, historico_google: [[iso_data, preco], ...]}

Formato de cada hospedagem:
    {nome, tipo, preco_total, diaria, nota, avaliacoes, lat, lon, link}
"""


def obter(nome: str):
    if nome == "serpapi":
        from .serpapi import SerpApi
        return SerpApi()
    if nome == "simulado":
        from .simulado import Simulado
        return Simulado()
    raise ValueError(f"provedor desconhecido: {nome}")
