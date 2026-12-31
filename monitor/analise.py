"""Regras de decisão: custo efetivo da hospedagem, preço total e
recomendação de quando comprar."""
from __future__ import annotations

import datetime as dt
import math
from statistics import median


# ------------------------------------------------------------ hospedagem
def distancia_km(lat1, lon1, lat2, lon2) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def custo_efetivo(hosp: dict, viagem: dict, noites: int) -> dict:
    """Diária + quanto você vai gastar se deslocando até os pontos de interesse."""
    pois = viagem.get("pontos_de_interesse") or []
    desl = viagem.get("deslocamento") or {}
    raio = float(desl.get("raio_a_pe_km", 1.0))
    custo_km = float(desl.get("custo_por_km", 0))
    viagens_dia = float(desl.get("viagens_por_dia", 2))

    dist = 0.0
    custo_transp = 0.0
    if pois and hosp.get("lat") is not None:
        peso_total = sum(p.get("peso", 1) for p in pois)
        for p in pois:
            d = distancia_km(hosp["lat"], hosp["lon"], p["lat"], p["lon"])
            w = p.get("peso", 1) / peso_total
            dist += d * w
            if d > raio:
                # dias que você vai a esse ponto ~ proporcional ao peso
                custo_transp += d * custo_km * viagens_dia * noites * w
    return {**hosp,
            "dist_km": round(dist, 2),
            "custo_deslocamento": round(custo_transp, 0),
            "custo_efetivo": round(hosp["preco_total"] + custo_transp, 0)}


def pontuar(h: dict, viagem: dict) -> dict:
    """Custo ajustado = custo efetivo com desconto por qualidade.

    - nota: cada 0,1 acima de 4,0 vale 1% de desconto (abaixo, acréscimo)
    - cada preferência atendida (kids club, piscina infantil...) vale 3%
    O desconto é só para ordenar; o preço mostrado continua o real.
    """
    hosp = viagem.get("hospedagem") or {}
    prefs = [p.lower() for p in hosp.get("preferencias") or []]
    texto = " ".join(h.get("comodidades") or []).lower()
    atendidas = [p for p in prefs if any(t in texto for t in SINONIMOS.get(p, [p]))]
    ajuste = 0.0
    # nota só conta com avaliações suficientes (nota 5 com 1 avaliação não diz muito)
    if h.get("nota") is not None and (h.get("avaliacoes") or 0) >= 10:
        ajuste += (h["nota"] - 4.0) * 0.10
    ajuste += 0.03 * len(atendidas)
    if hosp.get("tipo_preferido") and h.get("tipo") == hosp["tipo_preferido"]:
        ajuste += 0.05
    ajuste = max(-0.25, min(0.25, ajuste))
    return {**h, "preferencias_atendidas": atendidas,
            "custo_ajustado": round(h["custo_efetivo"] * (1 - ajuste), 0)}


# termos que o Google usa nas comodidades (inglês e português)
SINONIMOS = {
    "aquecimento": ["heating", "aquecimento", "calefacción", "calefaccion", "fireplace", "lareira"],
    "cozinha": ["kitchen", "cozinha", "cocina"],
    "berço": ["crib", "berço", "cuna", "cot"],
    "máquina de lavar": ["washer", "washing machine", "máquina de lavar", "lavarropas", "lavadora", "laundry"],
    "bom para crianças": ["kid-friendly", "ideal para crianças", "good for kids", "family-friendly"],
    "kids club": ["kids' club", "kids club", "clube infantil", "clube para crianças"],
    "piscina infantil": ["kids' pool", "children's pool", "piscina infantil", "piscina para crianças", "wading pool"],
    "praia": ["beach access", "beachfront", "acesso à praia", "beira-mar", "pé na areia"],
    "piscina": ["pool", "piscina"],
}


def ranquear_hospedagens(lista: list[dict], viagem: dict, noites: int, top: int = 8) -> list[dict]:
    avaliadas = [pontuar(custo_efetivo(h, viagem, noites), viagem) for h in lista]
    avaliadas.sort(key=lambda h: h["custo_ajustado"])
    return avaliadas[:top]


# ----------------------------------------------------------- séries
def serie_diaria(snapshots: list[dict]) -> list[dict]:
    """Uma linha por dia com o melhor total (e o voo/hospedagem dele)."""
    por_dia: dict[str, dict] = {}
    for s in snapshots:
        dia = s["coletado_em"][:10]
        validas = [c for c in s["combinacoes"] if c.get("total")]
        if not validas:
            continue
        m = min(validas, key=lambda c: c["total"])
        voo_min = min(c["voo"]["preco"] for c in s["combinacoes"] if c.get("voo"))
        linha = {"dia": dia, "total": m["total"], "voo": m["voo"]["preco"],
                 "hospedagem": m["hospedagens"][0]["custo_efetivo"],
                 "extras": m["extras"], "voo_mais_barato": voo_min,
                 "ida": m["ida"], "volta": m["volta"]}
        if dia not in por_dia or linha["total"] < por_dia[dia]["total"]:
            por_dia[dia] = linha
    return [por_dia[d] for d in sorted(por_dia)]


def serie_voo_combo(snapshots: list[dict], ida: str, volta: str) -> list[tuple[str, float]]:
    por_dia = {}
    for s in snapshots:
        for c in s["combinacoes"]:
            if c["ida"] == ida and c["volta"] == volta and c.get("voo"):
                dia = s["coletado_em"][:10]
                por_dia[dia] = min(por_dia.get(dia, math.inf), c["voo"]["preco"])
    return sorted(por_dia.items())


def _percentil(valor: float, amostra: list[float]) -> float:
    if not amostra:
        return 50.0
    abaixo = sum(1 for x in amostra if x < valor)
    iguais = sum(1 for x in amostra if x == valor)
    return 100 * (abaixo + 0.5 * iguais) / len(amostra)


# ------------------------------------------------------- recomendação
def recomendar(viagem: dict, snapshots: list[dict], hoje: dt.date | None = None) -> dict | None:
    if not snapshots:
        return None
    hoje = hoje or dt.date.today()
    ultimo = snapshots[-1]
    validas = [c for c in ultimo["combinacoes"] if c.get("total")]
    if not validas:
        return None
    melhor = min(validas, key=lambda c: c["total"])
    voo = melhor["voo"]
    p = voo["preco"]

    nossa = serie_voo_combo(snapshots, melhor["ida"], melhor["volta"])
    google = voo.get("historico_google") or []
    amostra = {d: v for d, v in google}
    amostra.update(dict(nossa))  # nossa coleta prevalece no mesmo dia
    valores = list(amostra.values())
    pct = _percentil(p, valores)

    dias = (dt.date.fromisoformat(melhor["ida"]) - hoje).days
    faixa = voo.get("faixa_tipica")

    pontos = 0.0
    motivos = []

    if faixa:
        lo, hi = faixa
        if p <= lo:
            pontos += 2
            motivos.append(f"Voo abaixo da faixa típica do Google ({_r(lo)}–{_r(hi)}).")
        elif p > hi:
            pontos -= 2
            motivos.append(f"Voo acima da faixa típica do Google ({_r(lo)}–{_r(hi)}).")
        else:
            motivos.append(f"Voo dentro da faixa típica do Google ({_r(lo)}–{_r(hi)}).")

    if len(valores) >= 5:
        if pct <= 20:
            pontos += 1.5
            motivos.append(f"Mais barato que {100 - pct:.0f}% dos preços já vistos para essas datas.")
        elif pct >= 70:
            pontos -= 1
            motivos.append(f"Mais caro que {pct:.0f}% dos preços já vistos para essas datas.")

    if dias <= 21:
        pontos += 2
        motivos.append(f"Faltam {dias} dias: nessa fase os preços quase sempre sobem.")
    elif dias <= 45:
        pontos += 1
        motivos.append(f"Faltam {dias} dias: a janela de preços bons está se fechando.")
    elif dias > 150:
        pontos -= 1
        motivos.append(f"Faltam {dias} dias: ainda é cedo, há tempo para esperar uma queda.")

    tendencia = None
    if len(nossa) >= 8:
        ant = median(v for _, v in nossa[-8:-4])
        rec = median(v for _, v in nossa[-4:])
        tendencia = (rec - ant) / ant
        if tendencia > 0.05:
            pontos += 1
            motivos.append(f"Preço subindo ({tendencia:+.0%} nos últimos dias).")
        elif tendencia < -0.05:
            pontos -= 0.5
            motivos.append(f"Preço caindo ({tendencia:+.0%} nos últimos dias); pode cair mais.")

    alvo = viagem.get("orcamento_alvo")
    if alvo and melhor["total"] <= alvo:
        pontos += 1
        motivos.append(f"Total ({_r(melhor['total'])}) dentro do orçamento-alvo ({_r(alvo)}).")

    if pontos >= 2:
        decisao = "comprar"
    elif pontos <= -1:
        decisao = "esperar"
    else:
        decisao = "acompanhar"

    ordenados = sorted(valores)
    p20 = ordenados[len(ordenados) // 5] if ordenados else None
    preco_alvo = min(x for x in [p20, faixa[0] if faixa else None] if x) if (p20 or faixa) else None

    dias_coleta = len({s["coletado_em"][:10] for s in snapshots})
    confianca = "baixa" if dias_coleta < 7 else "média" if dias_coleta < 21 else "alta"

    return {
        "decisao": decisao,
        "pontos": pontos,
        "confianca": confianca,
        "dias_de_coleta": dias_coleta,
        "motivos": motivos,
        "preco_alvo_voo": preco_alvo,
        "percentil": round(pct, 0),
        "dias_ate_embarque": dias,
        "tendencia": tendencia,
        "melhor": melhor,
    }


def _r(v) -> str:
    return f"R$ {v:,.0f}".replace(",", ".")
