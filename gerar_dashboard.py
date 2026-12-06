#!/usr/bin/env python3
"""Lê dados/*.jsonl e gera docs/index.html (dashboard estático, sem servidor).

Abra docs/index.html no navegador ou publique a pasta docs/ (GitHub Pages).
"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

from coletar import ler_snapshots
from monitor import analise, config


def montar_viagem(viagem: dict) -> dict | None:
    snaps = ler_snapshots(viagem["id"])
    base = {
        "id": viagem["id"], "nome": viagem["nome"],
        "origem": viagem["origem"], "destino": viagem["destino"],
        "passageiros": viagem["passageiros"],
        "familias": viagem["familias"], "por_familia": viagem["por_familia"],
        "janela": viagem["datas"],
        "orcamento_alvo": viagem.get("orcamento_alvo"),
        "observacoes": viagem.get("observacoes", []),
        "inicio_coleta": config.inicio_da_coleta(viagem).isoformat(),
        "pontos_de_interesse": viagem.get("pontos_de_interesse", []),
    }
    if not snaps:
        return {**base, "sem_dados": True}
    rec = analise.recomendar(viagem, snaps)
    ultimo = snaps[-1]
    melhor = rec["melhor"] if rec else None

    voo_nosso, voo_google, faixa = [], [], None
    if melhor:
        voo_nosso = analise.serie_voo_combo(snaps, melhor["ida"], melhor["volta"])
        voo_google = melhor["voo"].get("historico_google") or []
        faixa = melhor["voo"].get("faixa_tipica")

    combos = []
    for c in ultimo["combinacoes"]:
        v = c.get("voo") or {}
        hs = c.get("hospedagens") or []
        serie = analise.serie_voo_combo(snaps, c["ida"], c["volta"])
        combos.append({
            "ida": c["ida"], "volta": c["volta"], "noites": c["noites"],
            "voo": v.get("preco"), "nivel": v.get("nivel_google"),
            "voo_min_visto": min((p for _, p in serie), default=None),
            "companhia": v.get("companhia"), "escalas": v.get("escalas"),
            "hospedagem": hs[0]["custo_efetivo"] if hs else None,
            "hospedagem_nome": hs[0]["nome"] if hs else None,
            "extras": c.get("extras"), "total": c.get("total"),
        })
    combos.sort(key=lambda c: (c["total"] is None, c["total"] or 0, c["voo"] or 1e12))

    hosp = []
    if melhor:
        mais_barata = min(melhor["hospedagens"], key=lambda h: h["preco_total"])["nome"]
        for h in melhor["hospedagens"]:
            hosp.append({**h, "mais_barata_no_papel": h["nome"] == mais_barata})

    if rec:
        rec = {k: v for k, v in rec.items() if k != "melhor"}
        m = dict(melhor)
        m["voo"] = {k: v for k, v in m["voo"].items() if k != "historico_google"}
        m.pop("hospedagens", None)
        rec["melhor"] = m

    return {
        **base,
        "fonte": ultimo["fonte"],
        "ultima_coleta": ultimo["coletado_em"],
        "serie": analise.serie_diaria(snaps),
        "voo_nosso": voo_nosso, "voo_google": voo_google, "faixa": faixa,
        "recomendacao": rec,
        "combinacoes": combos,
        "hospedagens": hosp,
    }


def main():
    cfg = config.carregar()
    viagens = [montar_viagem(v) for v in cfg["viagens"] if v.get("ativo", True)]
    payload = {"gerado_em": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
               "moeda": cfg["moeda"], "viagens": viagens}
    js = json.dumps(payload, ensure_ascii=False, default=str).replace("</", "<\\/")
    tpl = Path("dashboard/template.html").read_text(encoding="utf-8")
    Path("docs").mkdir(exist_ok=True)
    Path("docs/index.html").write_text(tpl.replace("/*__DADOS__*/null", js), encoding="utf-8")
    Path("docs/data.json").write_text(json.dumps(payload, ensure_ascii=False, indent=1, default=str),
                                      encoding="utf-8")
    print(f"dashboard gerado: docs/index.html ({len(viagens)} viagem(ns))")


if __name__ == "__main__":
    main()
