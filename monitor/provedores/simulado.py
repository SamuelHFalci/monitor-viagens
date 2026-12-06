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
        pax = viagem["passageiros"]
        pessoas = pax.get("adultos", 1) + 0.75 * pax.get("criancas", 0)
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
        clat = sum(p["lat"] for p in pois) / len(pois)
        clon = sum(p["lon"] for p in pois) / len(pois)
        tipos = viagem["hospedagem"].get("tipos", ["hotel"])
        rnd = random.Random(_seed(viagem["id"], "hospedagens"))
        out = []
        for i in range(14):
            tipo = tipos[i % len(tipos)]
            ang, raio = rnd.uniform(0, 6.28), rnd.uniform(0.002, 0.06)
            lat = clat + raio * math.sin(ang)
            lon = clon + raio * math.cos(ang) * 1.3
            dist_fator = 1.35 - min(raio / 0.06, 1) * 0.55   # mais perto = mais caro
            nota = round(rnd.uniform(3.9, 4.9), 1)
            diaria0 = rnd.uniform(280, 560) * dist_fator * (1 + (nota - 4.3) * 0.25)
            diaria = round(diaria0 * (1 + _ruido(f"h{i}{combo['ida']}", dia) * 0.6), 0)
            out.append({
                "nome": f"{tipo.capitalize()} Simulado {chr(65 + i)}",
                "tipo": tipo,
                "preco_total": diaria * combo["noites"],
                "diaria": diaria,
                "nota": nota,
                "avaliacoes": rnd.randint(40, 2400),
                "lat": round(lat, 5),
                "lon": round(lon, 5),
                "link": None,
            })
        h = viagem["hospedagem"]
        return [x for x in out
                if (not h.get("nota_minima") or x["nota"] >= h["nota_minima"])
                and (not h.get("diaria_maxima") or x["diaria"] <= h["diaria_maxima"])]
