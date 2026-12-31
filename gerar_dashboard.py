#!/usr/bin/env python3
"""Lê dados/*.jsonl e gera docs/index.html (dashboard estático, sem servidor).

Abra docs/index.html no navegador ou publique a pasta docs/ (GitHub Pages).
"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import yaml

from coletar import ler_snapshots
from monitor import analise, config


def carregar_cotacoes(caminho="cotacoes.yaml") -> list[dict]:
    f = Path(caminho)
    if not f.exists():
        return []
    dados = yaml.safe_load(f.read_text(encoding="utf-8")) or {}
    return dados.get("cotacoes") or []


def comparar_cotacoes(viagem: dict, snaps: list[dict], cotacoes: list[dict]) -> list[dict]:
    """Para cada cotação, o valor equivalente que o monitor achou (mesmas datas, se houver)."""
    ultimo = snaps[-1] if snaps else None
    out = []
    for c in cotacoes:
        if c.get("viagem") != viagem["id"]:
            continue
        inclui = set(c.get("inclui") or ["voo", "hospedagem"])
        equivalente, base = None, None
        if ultimo:
            combos = [x for x in ultimo["combinacoes"] if x.get("total")]
            mesmas = [x for x in combos if x["ida"] == str(c.get("ida")) and x["volta"] == str(c.get("volta"))]
            alvo = min(mesmas or combos, key=lambda x: x["total"], default=None)
            if alvo:
                partes = {"voo": alvo["voo"]["preco"], "hospedagem": alvo["hospedagens"][0]["custo_efetivo"]}
                equivalente = round(sum(v for k, v in partes.items() if k in inclui), 0)
                base = "mesmas datas" if mesmas else f"melhor datas ({alvo['ida']})"
        out.append({**{k: (str(v) if k in ("data", "ida", "volta") else v) for k, v in c.items()},
                    "inclui": sorted(inclui), "monitor": equivalente, "monitor_base": base})
    return out


def previa_simulada(viagem: dict, dias: int = 45) -> list[dict]:
    """Histórico fictício, só em memória, para mostrar como o dashboard vai ficar."""
    from coletar import coletar_viagem
    from monitor.provedores.simulado import Simulado
    prov, snaps = Simulado(), []
    agora = dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
    for k in range(dias, -1, -1):
        snap = coletar_viagem(viagem, {"moeda": "BRL"}, prov, agora - dt.timedelta(days=k), snaps)
        if snap:
            snaps.append(snap)
    return snaps


def montar_viagem(viagem: dict, cotacoes: list[dict], snaps: list[dict] | None = None) -> dict | None:
    previa = snaps is not None
    if snaps is None:
        snaps = ler_snapshots(viagem["id"])
    base = {
        "id": viagem["id"], "nome": viagem["nome"],
        "origem": viagem["origem"], "destino": viagem["destino"],
        "passageiros": viagem["passageiros"],
        "familias": viagem["familias"], "por_familia": viagem["por_familia"],
        "lista_familias": viagem["lista_familias"],
        "janela": viagem["datas"],
        "orcamento_alvo": viagem.get("orcamento_alvo"),
        "observacoes": viagem.get("observacoes", []),
        "inicio_coleta": config.inicio_da_coleta(viagem).isoformat(),
        "pontos_de_interesse": viagem.get("pontos_de_interesse", []),
        "passeios": viagem.get("passeios", []),
        "cidade_hospedagem": viagem.get("cidade_hospedagem"),
        "link_airbnb": bool(viagem["hospedagem"].get("link_airbnb")),
        "tipo_preferido": viagem["hospedagem"].get("tipo_preferido"),
    }
    base["cotacoes"] = comparar_cotacoes(viagem, snaps, cotacoes)
    base["regime"] = viagem["hospedagem"].get("regime")
    base["preferencias"] = viagem["hospedagem"].get("preferencias") or []
    if not snaps:
        out = {**base, "sem_dados": True}
        if not previa:
            est = ler_snapshots(viagem["id"], estimativa=True)
            est = [x for x in est if any(c.get("total") for c in x["combinacoes"])]
            if est:
                out["estimativa"] = montar_viagem(viagem, cotacoes, est)
            else:
                sim = previa_simulada(viagem)
                if sim:
                    out["previa"] = montar_viagem(viagem, [], sim)
        return out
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
        # compatibilidade com coletas antigas, feitas antes do custo ajustado
        # recalcula o ranking com as regras atuais (coletas antigas usavam outras)
        melhor["hospedagens"] = sorted((analise.pontuar(h, viagem) for h in melhor["hospedagens"]),
                                       key=lambda h: h["custo_ajustado"])
        for h in melhor["hospedagens"]:
            hosp.append({**h, "mais_barata_no_papel": h["nome"] == mais_barata})

    if rec:
        rec = {k: v for k, v in rec.items() if k != "melhor"}
        m = dict(melhor)
        m["voo"] = {k: v for k, v in m["voo"].items() if k != "historico_google"}
        m.pop("hospedagens", None)
        m.pop("sem_preco", None)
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
        "sem_preco": (melhor or {}).get("sem_preco", []),
        "referencia": (melhor or {}).get("referencia"),
        "voo_estimado_por": ((melhor or {}).get("voo") or {}).get("estimado_por"),
        "voo_preco_hoje_referencia": ((melhor or {}).get("voo") or {}).get("preco_hoje_referencia"),
        "hospedagem_cotada_em": (melhor or {}).get("hospedagem_reaproveitada") or ultimo["coletado_em"],
    }


def main():
    cfg = config.carregar()
    cot = carregar_cotacoes()
    viagens = [montar_viagem(v, cot) for v in cfg["viagens"] if v.get("ativo", True)]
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
