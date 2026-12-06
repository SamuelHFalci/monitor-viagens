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
    """Aceita `grupo: {familias, por_familia}` ou o formato simples `passageiros`.

    Cria:
      v["familias"]      -> nº de famílias/unidades (voo e quarto são buscados por família)
      v["por_familia"]   -> {adultos, criancas, idades_criancas}
      v["passageiros"]   -> totais do grupo
    """
    g = v.get("grupo")
    if g:
        fam = int(g.get("familias", 1))
        pf = dict(g.get("por_familia", {"adultos": 1}))
    else:
        fam = 1
        pf = dict(v.get("passageiros", {"adultos": 1}))
    pf.setdefault("adultos", 1)
    pf.setdefault("criancas", 0)
    idades = pf.get("idades_criancas") or []
    pf["idades_criancas"] = (list(idades) + [6] * pf["criancas"])[: pf["criancas"]]
    v["familias"] = fam
    v["por_familia"] = pf
    v["passageiros"] = {"adultos": pf["adultos"] * fam, "criancas": pf["criancas"] * fam,
                        "idades_criancas": pf["idades_criancas"] * fam}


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
