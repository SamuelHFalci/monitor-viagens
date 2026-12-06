#!/usr/bin/env python3
"""Coleta os preços de todas as viagens ativas e grava em dados/<id>.jsonl.

Uso:
    python coletar.py                      # provedor real (SerpApi), precisa de SERPAPI_KEY
    python coletar.py --simulado           # preços fictícios, para testar
    python coletar.py --simulado --historico 45   # cria 45 dias de histórico fictício

Rode isto pelo cron (ou GitHub Actions) 1–2x por dia.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
from pathlib import Path

import requests

from monitor import analise, avisos, config, provedores

DADOS = Path("dados")


def arquivo(viagem_id: str) -> Path:
    return DADOS / f"{viagem_id}.jsonl"


def ler_snapshots(viagem_id: str) -> list[dict]:
    f = arquivo(viagem_id)
    if not f.exists():
        return []
    return [json.loads(l) for l in f.read_text(encoding="utf-8").splitlines() if l.strip()]


def _hospedagem_recente(anteriores: list[dict], combo: dict, agora: dt.datetime, dias: float):
    """Hospedagem já coletada para essas datas há menos de `dias` dias (para reaproveitar)."""
    for s in reversed(anteriores):
        quando = dt.datetime.fromisoformat(s["coletado_em"])
        if (agora - quando).total_seconds() > dias * 86400:
            return None
        for c in s["combinacoes"]:
            if c["ida"] == combo["ida"] and c["volta"] == combo["volta"] and c.get("hospedagens"):
                if c.get("hospedagem_reaproveitada"):
                    continue  # procura a coleta original
                return c, s["coletado_em"]
    return None


def coletar_viagem(viagem: dict, cfg: dict, prov, agora: dt.datetime, anteriores: list[dict] | None = None) -> dict:
    anteriores = anteriores or []
    # no modo simulado ignoramos o horizonte de venda, para a demo ter dados
    combos = config.combinacoes(viagem, hoje=agora.date(), respeitar_horizonte=prov.nome != "simulado")
    if not combos:
        inicio = config.inicio_da_coleta(viagem)
        if inicio > agora.date():
            print(f"  [{viagem['id']}] datas ainda não estão à venda; a coleta começa sozinha em {inicio:%d/%m/%Y}")
        else:
            print(f"  [{viagem['id']}] nenhuma data futura na janela — nada a coletar")
        return {}

    # 1) voos para todas as combinações
    for c in combos:
        try:
            c["voo"] = prov.buscar_voo(viagem, c, cfg, agora)
        except Exception as e:  # uma falha não derruba a coleta toda
            print(f"  ! voo {c['ida']}→{c['volta']}: {e}", file=sys.stderr)
            c["voo"] = None
        if c["voo"]:
            c["voo"]["preco"] += float(viagem["voo"].get("custo_bagagem_estimado", 0) or 0)

    # 2) hospedagem só nas N combinações com voo mais barato (economiza buscas)
    n = int(viagem["hospedagem"].get("quantas_combinacoes", 2))
    com_voo = sorted([c for c in combos if c["voo"]], key=lambda c: c["voo"]["preco"])
    # hotel muda de preço mais devagar que voo: reaproveita a última coleta por N dias
    freq = float(viagem["hospedagem"].get("frequencia_dias", 1))
    for c in com_voo[:n]:
        recente = _hospedagem_recente(anteriores, c, agora, freq - 0.1) if freq > 1 else None
        if recente:
            antigo, quando = recente
            c["hospedagens"] = antigo["hospedagens"]
            c["sem_preco"] = antigo.get("sem_preco", [])
            c["hospedagem_reaproveitada"] = quando
            continue
        try:
            brutas = prov.buscar_hospedagens(viagem, c, cfg, agora)
        except Exception as e:
            print(f"  ! hospedagem {c['ida']}: {e}", file=sys.stderr)
            brutas = []
        if isinstance(brutas, dict):
            c["sem_preco"] = brutas.get("sem_preco", [])
            brutas = brutas.get("opcoes", [])
        c["hospedagens"] = analise.ranquear_hospedagens(brutas, viagem, c["noites"])

    # 3) preço total da viagem
    for c in combos:
        c["extras"] = float(viagem.get("custos_extras_diarios", 0)) * c["noites"]
        if c.get("voo") and c.get("hospedagens"):
            c["total"] = round(c["voo"]["preco"] + c["hospedagens"][0]["custo_efetivo"] + c["extras"], 0)
        else:
            c["total"] = None
            if c.get("voo"):  # histórico do Google só importa nas finalistas; poupa espaço
                c["voo"].pop("historico_google", None)

    return {
        "viagem": viagem["id"],
        "coletado_em": agora.isoformat(timespec="seconds"),
        "fonte": prov.nome,
        "combinacoes": combos,
    }


def gravar(snap: dict):
    DADOS.mkdir(exist_ok=True)
    with open(arquivo(snap["viagem"]), "a", encoding="utf-8") as f:
        f.write(json.dumps(snap, ensure_ascii=False) + "\n")


# ------------------------------------------------------------- alertas
ESTADO = DADOS / "estado.json"


def _estado() -> dict:
    try:
        return json.loads(ESTADO.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _salvar_estado(e: dict):
    DADOS.mkdir(exist_ok=True)
    ESTADO.write_text(json.dumps(e, ensure_ascii=False, indent=1), encoding="utf-8")


def _resumo(viagem: dict, rec: dict) -> str:
    m = rec["melhor"]
    ida = dt.date.fromisoformat(m["ida"]).strftime("%d/%m")
    volta = dt.date.fromisoformat(m["volta"]).strftime("%d/%m")
    hotel = m["hospedagens"][0]["nome"]
    fam = viagem["familias"]
    linhas = [f"Total {analise._r(m['total'])}" + (f" ({analise._r(m['total'] / fam)} por família)" if fam > 1 else ""),
              f"Ida {ida} · volta {volta}",
              f"Voo {analise._r(m['voo']['preco'])} · {m['voo']['companhia']}",
              f"Hospedagem: {hotel}",
              f"Recomendação: {rec['decisao'].upper()} (confiança {rec['confianca']})"]
    return "\n".join(linhas)


def alertar(viagem: dict, antes: dict | None, depois: dict | None, snaps: list[dict], estado: dict):
    """Manda push quando algo importante acontece, e um resumo a cada 7 dias."""
    if not depois or not avisos.configurado():
        return
    est = estado.setdefault(viagem["id"], {})
    agora = dt.datetime.now(dt.timezone.utc)
    total = depois["melhor"]["total"]
    anteriores = [l["total"] for l in analise.serie_diaria(snaps[:-1])]

    eventos, prioridade, tags = [], 3, []
    if not est.get("primeira_coleta"):
        eventos.append("A coleta de preços começou.")
        tags.append("airplane")
    if depois["decisao"] == "comprar" and (not antes or antes["decisao"] != "comprar"):
        eventos.append("Recomendação mudou para COMPRAR.")
        prioridade, tags = 5, tags + ["rotating_light"]
    if anteriores and total < min(anteriores):
        eventos.append(f"Novo menor preço total: {analise._r(total)}.")
        prioridade, tags = max(prioridade, 4), tags + ["chart_with_downwards_trend"]
    alvo = viagem.get("orcamento_alvo")
    if alvo and total <= alvo and anteriores and min(anteriores) > alvo:
        eventos.append(f"Total entrou no orçamento-alvo ({analise._r(alvo)}).")
        prioridade, tags = max(prioridade, 4), tags + ["dart"]

    ultimo_resumo = est.get("ultimo_resumo")
    semanal = not ultimo_resumo or (agora - dt.datetime.fromisoformat(ultimo_resumo)).days >= 7

    if eventos:
        ok = avisos.enviar(viagem["nome"], "\n".join(eventos) + "\n\n" + _resumo(viagem, depois), prioridade, tags)
    elif semanal:
        ok = avisos.enviar(f"Resumo semanal: {viagem['nome']}", _resumo(viagem, depois), 2, ["calendar"])
    else:
        return
    if ok:
        est["primeira_coleta"] = est.get("primeira_coleta") or agora.isoformat(timespec="seconds")
        est["ultimo_resumo"] = agora.isoformat(timespec="seconds")


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="viagens.yaml")
    ap.add_argument("--simulado", action="store_true", help="usa preços fictícios")
    ap.add_argument("--historico", type=int, default=0,
                    help="(só com --simulado) gera N dias de histórico retroativo")
    ap.add_argument("--limpar", action="store_true", help="apaga os dados antes de coletar")
    ap.add_argument("--testar-aviso", action="store_true", help="só manda uma notificação de teste")
    args = ap.parse_args()

    if args.testar_aviso:
        if not avisos.configurado():
            sys.exit("Nenhum canal de aviso configurado (defina NTFY_TOPIC).")
        ok = avisos.enviar("Monitor de viagens: teste", "Se você está vendo isto, os avisos estão funcionando.",
                           3, ["white_check_mark"])
        print("aviso enviado" if ok else "falha ao enviar aviso")
        sys.exit(0 if ok else 1)

    cfg = config.carregar(args.config)
    prov = provedores.obter("simulado" if args.simulado else "serpapi")
    if args.historico and not args.simulado:
        sys.exit("--historico só funciona com --simulado (não existe coleta retroativa real).")

    agora = dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
    momentos = [agora - dt.timedelta(days=k) for k in range(args.historico, 0, -1)] + [agora]

    estado = _estado()
    for viagem in cfg["viagens"]:
        if not viagem.get("ativo", True):
            continue
        if args.limpar and arquivo(viagem["id"]).exists():
            arquivo(viagem["id"]).unlink()
        print(f"→ {viagem['nome']}")
        anteriores = ler_snapshots(viagem["id"])
        rec_antes = analise.recomendar(viagem, anteriores)
        for t in momentos:
            snap = coletar_viagem(viagem, cfg, prov, t, anteriores)
            if snap:
                gravar(snap)
                anteriores.append(snap)
        snaps = ler_snapshots(viagem["id"])
        rec = analise.recomendar(viagem, snaps)
        if rec:
            m = rec["melhor"]
            print(f"  total {analise._r(m['total'])} (ida {m['ida']}, {m['noites']} noites) "
                  f"→ {rec['decisao'].upper()} (confiança {rec['confianca']})")
            if not args.historico and not args.simulado:
                alertar(viagem, rec_antes, rec, snaps, estado)
    if not args.simulado:
        _salvar_estado(estado)
    if getattr(prov, "buscas", None) is not None:
        print(f"buscas de API usadas nesta execução: {prov.buscas}")


if __name__ == "__main__":
    main()
