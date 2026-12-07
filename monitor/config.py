"""Leitura do viagens.yaml e geração das combinações de datas."""
from __future__ import annotations

import datetime as dt
from pathlib import Path

import yaml

# Companhias aéreas abrem a venda ~330 dias antes; buscar antes disso gasta API à toa.
HORIZONTE_PADRAO = 330


def carregar(caminho: str | Path = "viagens.yaml") -> dict:
    with open(caminho, encoding="utf-8") as f:
        cfg = yaml.safe_load(f)
    cfg.setdefault("moeda", "BRL")
    cfg.setdefault("idioma", "pt-br")
    cfg.setdefault("pais", "br")
    for v in cfg.get("viagens", []):
        v.setdefault("ativo", True)
        v.setdefault("voo", {})
        v.setdefault("hospedagem", {})
        v.setdefault("pontos_de_interesse", [])
        v.setdefault("deslocamento", {})
        v.setdefault("custos_extras_diarios", 0)
        v.setdefault("observacoes", [])
        _normalizar_grupo(v)
    return cfg


def _normalizar_grupo(v: dict):
    """Aceita:
      grupo: {familias: [{nome, adultos, idades_criancas}, ...]}   (cada família com suas idades)
      grupo: {familias: 3, por_familia: {adultos, criancas, idades_criancas}}
      passageiros: {adultos, criancas, idades_criancas}             (viagem simples)

    Cria:
      v["lista_familias"] -> [{nome, adultos, idades_criancas}]  (idades NA DATA DA VIAGEM)
      v["familias"]       -> nº de famílias
      v["por_familia"]    -> a primeira família (usado em textos)
      v["passageiros"]    -> totais do grupo
    """
    g = v.get("grupo")
    lista = []
    if g and isinstance(g.get("familias"), list):
        for i, f in enumerate(g["familias"], 1):
            lista.append({"nome": f.get("nome", f"Família {i}"), "adultos": int(f.get("adultos", 2)),
                          "idades_criancas": [int(x) for x in f.get("idades_criancas") or []]})
    else:
        fam = int(g.get("familias", 1)) if g else 1
        pf = dict((g or {}).get("por_familia") or v.get("passageiros") or {"adultos": 1})
        n = int(pf.get("criancas", len(pf.get("idades_criancas") or [])))
        idades = (list(pf.get("idades_criancas") or []) + [6] * n)[:n]
        for i in range(fam):
            lista.append({"nome": f"Família {i + 1}" if fam > 1 else "Grupo",
                          "adultos": int(pf.get("adultos", 1)), "idades_criancas": idades})
    for f in lista:
        f["criancas"] = len(f["idades_criancas"])
    v["lista_familias"] = lista
    v["familias"] = len(lista)
    v["por_familia"] = lista[0]
    todas = [i for f in lista for i in f["idades_criancas"]]
    v["passageiros"] = {"adultos": sum(f["adultos"] for f in lista), "criancas": len(todas),
                        "idades_criancas": todas}


def composicao_voo(f: dict) -> tuple[int, int, int]:
    """(adultos, crianças com assento, bebês de colo). Menor de 2 anos vai no colo."""
    colo = sum(1 for i in f["idades_criancas"] if i < 2)
    return (f["adultos"], f["criancas"] - colo, colo)


def composicao_hotel(f: dict) -> tuple[int, tuple[int, ...]]:
    return (f["adultos"], tuple(sorted(f["idades_criancas"])))


def _data(x) -> dt.date:
    return x if isinstance(x, dt.date) else dt.date.fromisoformat(str(x))


def combinacoes(viagem: dict, hoje: dt.date | None = None, respeitar_horizonte: bool = True) -> list[dict]:
    """Todas as combinações (ida, volta) a testar, ignorando datas já passadas
    e (por padrão) datas que ainda não estão à venda."""
    hoje = hoje or dt.date.today()
    d = viagem["datas"]
    inicio, fim = _data(d["ida_mais_cedo"]), _data(d["ida_mais_tarde"])
    passo = max(1, int(d.get("passo_dias", 1)))
    noites = d.get("noites", [7])
    if isinstance(noites, int):
        noites = [noites]
    horizonte = int(d.get("horizonte_dias", HORIZONTE_PADRAO))

    out = []
    ida = inicio
    while ida <= fim:
        volta_ok = all((ida + dt.timedelta(days=int(n)) - hoje).days <= horizonte for n in noites)
        if ida > hoje and (volta_ok or not respeitar_horizonte):
            for n in noites:
                out.append({"ida": ida.isoformat(),
                            "volta": (ida + dt.timedelta(days=int(n))).isoformat(),
                            "noites": int(n)})
        ida += dt.timedelta(days=passo)
    return out


def inicio_da_coleta(viagem: dict) -> dt.date:
    """Data a partir da qual a primeira combinação entra no horizonte de venda."""
    d = viagem["datas"]
    noites = d.get("noites", [7])
    n = max(noites) if isinstance(noites, list) else int(noites)
    horizonte = int(d.get("horizonte_dias", HORIZONTE_PADRAO))
    return _data(d["ida_mais_cedo"]) + dt.timedelta(days=n - horizonte)


# ------------------------------------------------------------- estimativa
def pascoa(ano: int) -> dt.date:
    a, b, c = ano % 19, ano // 100, ano % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    mes = (h + l - 7 * m + 114) // 31
    dia = (h + l - 7 * m + 114) % 31 + 1
    return dt.date(ano, mes, dia)


def carnaval(ano: int) -> dt.date:
    """Terça-feira de Carnaval."""
    return pascoa(ano) - dt.timedelta(days=47)


def referencia_estimativa(viagem: dict, hoje: dt.date | None = None) -> dict | None:
    """Datas de um ano antes (mesmo dia da semana), já à venda, para estimar a viagem.

    Usa o meio da janela de ida e foge da semana de Carnaval do ano de referência,
    que distorceria os preços. Retorna None se a referência já passou.
    """
    hoje = hoje or dt.date.today()
    d = viagem["datas"]
    inicio, fim = _data(d["ida_mais_cedo"]), _data(d["ida_mais_tarde"])
    noites = d.get("noites", [7])
    n = int(noites[0] if isinstance(noites, list) else noites)
    alvo = inicio + (fim - inicio) / 2
    ref = alvo - dt.timedelta(days=364)
    folia = carnaval(ref.year)
    if abs((ref - folia).days) <= 5 or abs((ref + dt.timedelta(days=n) - folia).days) <= 5:
        ref = folia + dt.timedelta(days=6)   # começa depois da Quarta de Cinzas + folga
    if ref <= hoje + dt.timedelta(days=1):
        return None
    return {"ida": ref.isoformat(), "volta": (ref + dt.timedelta(days=n)).isoformat(), "noites": n,
            "ida_alvo": alvo.isoformat(), "volta_alvo": (alvo + dt.timedelta(days=n)).isoformat()}
