"""Provedor SIMULADO — gera preços fictícios, porém com comportamento realista
(oscilação diária, alta perto da data de embarque, diferença entre datas).

Serve para testar o sistema e ver o dashboard sem gastar buscas de API.
Nada aqui é preço real.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import math
import random


def _seed(*partes) -> int:
    return int(hashlib.sha256("|".join(map(str, partes)).encode()).hexdigest()[:12], 16)


def _ruido(chave, dia: dt.date) -> float:
    """Passeio aleatório suave e determinístico (mesmo dia → mesmo valor)."""
    base = dt.date(2026, 1, 1)
    n = (dia - base).days
    rnd = random.Random(_seed(chave))
    fases = [rnd.uniform(0, 6.28) for _ in range(3)]
    periodos = [rnd.uniform(9, 14), rnd.uniform(23, 31), rnd.uniform(50, 70)]
    v = sum(math.sin(2 * math.pi * n / p + f) * a
            for p, f, a in zip(periodos, fases, (0.05, 0.07, 0.06)))
    v += random.Random(_seed(chave, n)).gauss(0, 0.025)
    return v


class Simulado:
    nome = "simulado"

    def _preco_voo(self, viagem, combo, dia: dt.date) -> float:
        pessoas = 0.0
        for f in viagem["lista_familias"]:
            pessoas += f["adultos"] + sum(0.9 if i >= 2 else 0.1 for i in f["idades_criancas"])
        rota = "".join(viagem["origem"]) + "".join(viagem["destino"])
        base = 3600 + (_seed(rota) % 1800)
        ida = dt.date.fromisoformat(combo["ida"])
        dias = (ida - dia).days
        # perto do embarque o preço sobe
        urgencia = 1 + max(0, 50 - dias) / 50 * 0.45
        # algumas datas são naturalmente mais caras (fim de semana, feriado...)
        data_fator = 1 + ((_seed(combo["ida"]) % 15) - 5) / 100
        extra_noite = 1 + (combo["noites"] - 7) * 0.01
        return round(base * pessoas * urgencia * data_fator * extra_noite
                     * (1 + _ruido(rota + combo["ida"], dia)), 0)

    def buscar_voo(self, viagem, combo, cfg, agora=None):
        dia = (agora or dt.datetime.now(dt.timezone.utc)).date()
        preco = self._preco_voo(viagem, combo, dia)
        hist = []
        for k in range(60, 0, -1):
            d = dia - dt.timedelta(days=k)
            hist.append([d.isoformat(), self._preco_voo(viagem, combo, d)])
        precos = sorted(p for _, p in hist)
        lo, hi = precos[len(precos) // 5], precos[len(precos) * 4 // 5]
        nivel = "low" if preco < lo else "high" if preco > hi else "typical"
        rnd = random.Random(_seed(combo["ida"], combo["noites"]))
        escalas = rnd.choice([0, 1, 1])
        o, d_ = viagem["origem"][0], viagem["destino"][0]
        return {
            "preco": preco,
            "preco_por_familia": round(preco / viagem["familias"], 0),
            "companhia": rnd.choice(["Companhia Simulada A", "Companhia Simulada B"]),
            "escalas": escalas,
            "duracao_min": 640 + escalas * 180,
            "resumo": f"{o} → {d_}" if not escalas else f"{o} → MAD → {d_}",
            "link": None,
            "nivel_google": nivel,
            "faixa_tipica": [lo, hi],
            "historico_google": hist,
        }

    def buscar_hospedagens(self, viagem, combo, cfg, agora=None):
        dia = (agora or dt.datetime.now(dt.timezone.utc)).date()
        pois = viagem.get("pontos_de_interesse") or [{"lat": 0, "lon": 0, "peso": 1}]
        pesos = sum(p.get("peso", 1) for p in pois)
        clat = sum(p["lat"] * p.get("peso", 1) for p in pois) / pesos
        clon = sum(p["lon"] * p.get("peso", 1) for p in pois) / pesos
        h = viagem["hospedagem"]
        tipos = [t for t in h.get("tipos", ["hotel"]) if t != "pousada"] or ["hotel"]
        fam = viagem["familias"]
        teto = float(h.get("diaria_maxima") or (5000 if h.get("regime") == "all_inclusive" else 900))  # por família
        rnd = random.Random(_seed(viagem["id"], "hospedagens"))
        out = []
        for i in range(15):
            tipo = tipos[i % len(tipos)]
            unidades = 1 if tipo == "casa_grupo" else fam
            ang, raio = rnd.uniform(0, 6.28), rnd.uniform(0.002, 0.05)
            lat = clat + raio * math.sin(ang)
            lon = clon + raio * math.cos(ang) * 1.3
            dist_fator = 1.25 - min(raio / 0.05, 1) * 0.5   # mais perto = mais caro
            nota = round(rnd.uniform(3.9, 4.9), 1)
            por_fam = rnd.uniform(0.45, 0.85) * teto * dist_fator * (1 + (nota - 4.3) * 0.2)
            if tipo == "apartamento":
                por_fam *= 0.8
            diaria_unid = por_fam * (fam * 0.75 if tipo == "casa_grupo" else 1)
            diaria_unid = diaria_unid * (1 + _ruido(f"h{i}{combo['ida']}", dia) * 0.6)
            if diaria_unid > teto * (fam if tipo == "casa_grupo" else 1):
                continue
            diaria = round(diaria_unid * unidades, 0)
            ai = h.get("regime") == "all_inclusive"
            nome = {"hotel": "Resort All Inclusive" if ai else "Resort", "apartamento": "Apartamentos",
                    "casa_grupo": "Villa"}.get(tipo, tipo)
            comod = [c for c in ["Kids' club", "Kids' pool", "Beach access", "Pool", "Free Wi-Fi"]
                     if rnd.random() < 0.6]
            out.append({
                "nome": f"{nome} Simulado {chr(65 + i)}",
                "tipo": tipo,
                "unidades": unidades,
                "preco_total": diaria * combo["noites"],
                "diaria": diaria,
                "nota": nota,
                "avaliacoes": rnd.randint(40, 2400),
                "lat": round(lat, 5),
                "lon": round(lon, 5),
                "link": None,
                "all_inclusive": ("garantido" if i % 3 else "opcional") if ai and tipo == "hotel" else None,
                "preco_ai_confirmado": (i % 3 != 0) if ai and tipo == "hotel" else None,
                "comodidades": comod + (["All-inclusive available"] if ai and tipo == "hotel" else []),
            })
        opcoes = [x for x in out if not h.get("nota_minima") or x["nota"] >= h["nota_minima"]]
        sem_preco = []
        if h.get("regime") == "all_inclusive":
            for nome in ("Resort Simulado Sem Preço X", "Resort Simulado Sem Preço Y"):
                sem_preco.append({"nome": nome, "tipo": "hotel", "nota": 4.4, "avaliacoes": 900,
                                  "link": None, "all_inclusive": "garantido"})
        return {"opcoes": opcoes, "sem_preco": sem_preco}
