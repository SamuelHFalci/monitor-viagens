"""Leitura do viagens.yaml e geração das combinações de datas."""
from __future__ import annotations

import datetime as dt
from pathlib import Path

import yaml


def carregar(caminho: str | Path = "viagens.yaml") -> dict:
    with open(caminho, encoding="utf-8") as f:
        cfg = yaml.safe_load(f)
    cfg.setdefault("moeda", "BRL")
    cfg.setdefault("idioma", "pt-br")
    cfg.setdefault("pais", "br")
    for v in cfg.get("viagens", []):
        v.setdefault("ativo", True)
        v.setdefault("passageiros", {"adultos": 1, "criancas": 0})
        v.setdefault("voo", {})
        v.setdefault("hospedagem", {})
        v.setdefault("pontos_de_interesse", [])
        v.setdefault("deslocamento", {})
        v.setdefault("custos_extras_diarios", 0)
    return cfg


def _data(x) -> dt.date:
    return x if isinstance(x, dt.date) else dt.date.fromisoformat(str(x))


def combinacoes(viagem: dict, hoje: dt.date | None = None) -> list[dict]:
    """Todas as combinações (ida, volta) a testar, ignorando datas já passadas."""
    hoje = hoje or dt.date.today()
    d = viagem["datas"]
    inicio, fim = _data(d["ida_mais_cedo"]), _data(d["ida_mais_tarde"])
    passo = max(1, int(d.get("passo_dias", 1)))
    noites = d.get("noites", [7])
    if isinstance(noites, int):
        noites = [noites]

    out = []
    ida = inicio
    while ida <= fim:
        if ida > hoje:
            for n in noites:
                out.append({"ida": ida.isoformat(),
                            "volta": (ida + dt.timedelta(days=int(n))).isoformat(),
                            "noites": int(n)})
        ida += dt.timedelta(days=passo)
    return out
