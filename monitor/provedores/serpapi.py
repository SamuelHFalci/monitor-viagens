"""Provedor real: Google Flights e Google Hotels via SerpApi (https://serpapi.com).

Precisa da variável de ambiente SERPAPI_KEY.

Grupos
------
- Voo: uma busca por COMPOSIÇÃO de família distinta (adultos, crianças com assento,
  bebês de colo). Famílias iguais compartilham a busca, e o preço é multiplicado.
  O Google Flights aceita no máximo 9 passageiros por busca.
- Hotel/apartamento: uma busca por composição distinta (adultos + idades), porque
  a idade das crianças muda o preço. O resort só entra no ranking se tiver preço
  para TODAS as famílias. "casa_grupo" busca um imóvel único para o grupo todo.

O que aprendemos testando com dados reais (dez/2026):
- O Google marca com "All inclusive available" tanto resorts 100% all inclusive
  quanto hotéis em que o all inclusive é só um opcional. Nesses últimos, o preço
  mostrado costuma ser só do quarto. Por isso classificamos:
    "garantido": o nome ou a descrição diz all inclusive / tudo incluído
    "opcional":  só a comodidade diz → o preço precisa ser conferido
- Vários resorts all inclusive (ex.: Barceló, Divi, Tamarijn) aparecem SEM preço,
  porque vendem só no site próprio. Eles vão para a lista "sem_preco", para
  cotação manual.
- Resorts só para adultos nem sempre são marcados; a descrição às vezes diz
  "exclusivo para adultos". Use também a lista `excluir` do viagens.yaml.
"""
from __future__ import annotations

import datetime as dt
import os
from collections import Counter

import requests

from monitor.config import composicao_hotel, composicao_voo

URL = "https://serpapi.com/search.json"

CLASSES = {"economica": 1, "premium": 2, "executiva": 3, "primeira": 4}
# SerpApi: 0 = qualquer, 1 = só direto, 2 = até 1 escala, 3 = até 2 escalas
ESCALAS = {0: 1, 1: 2, 2: 3}
# SerpApi google_hotels: 7 = 3.5+, 8 = 4.0+, 9 = 4.5+
NOTAS = [(4.5, 9), (4.0, 8), (3.5, 7)]

TERMOS_AI = ("all-inclusive", "all inclusive", "tudo incluído", "tudo incluido", "todo incluido")
TERMOS_SO_ADULTOS = ("adults only", "adults-only", "adult only", "somente adultos", "apenas adultos",
                     "só adultos", "exclusivo para adultos", "somente para adultos", "solo adultos")


def _classificar_ai(p: dict) -> str | None:
    nome_desc = f"{p.get('name') or ''} {p.get('description') or ''}".lower()
    if any(t in nome_desc for t in TERMOS_AI):
        return "garantido"
    if any(any(t in a.lower() for t in TERMOS_AI) for a in p.get("amenities") or []):
        return "opcional"
    return None


def _so_adultos(p: dict) -> bool:
    txt = " ".join([p.get("name") or "", p.get("description") or ""] + (p.get("amenities") or [])).lower()
    return any(t in txt for t in TERMOS_SO_ADULTOS)


class SerpApi:
    nome = "serpapi"

    def __init__(self):
        self.chave = os.environ.get("SERPAPI_KEY")
        if not self.chave:
            raise SystemExit("Defina a variável de ambiente SERPAPI_KEY (ou use --simulado).")
        self.buscas = 0

    def _get(self, params: dict) -> dict:
        params = {**params, "api_key": self.chave}
        r = requests.get(URL, params=params, timeout=90)
        self.buscas += 1
        r.raise_for_status()
        dados = r.json()
        if "error" in dados:
            # "Google hasn't returned any results" = sem voos/hotéis à venda: não é falha
            if "returned any results" in dados["error"]:
                return {}
            raise RuntimeError(dados["error"])
        return dados

    # ---------------------------------------------------------------- voos
    def _voo_uma_composicao(self, viagem, combo, cfg, comp):
        adultos, criancas, colo = comp
        voo = viagem["voo"]
        params = {
            "engine": "google_flights",
            "departure_id": ",".join(viagem["origem"]),
            "arrival_id": ",".join(viagem["destino"]),
            "outbound_date": combo["ida"],
            "return_date": combo["volta"],
            "type": 1,
            "adults": adultos,
            "children": criancas,
            "infants_on_lap": colo,
            "travel_class": CLASSES.get(voo.get("classe", "economica"), 1),
            "currency": cfg["moeda"],
            "hl": cfg["idioma"],
            "gl": cfg["pais"],
        }
        esc = voo.get("max_escalas", "qualquer")
        params["stops"] = ESCALAS.get(esc, 0) if isinstance(esc, int) else 0
        evitar = [a.upper() for a in voo.get("evitar_conexoes") or []]
        if evitar:
            params["exclude_conns"] = ",".join(evitar)
        dur_max = voo.get("duracao_max_horas")
        if dur_max:
            params["max_duration"] = int(dur_max * 60)

        d = self._get(params)
        opcoes = (d.get("best_flights") or []) + (d.get("other_flights") or [])

        def ok(o):
            if not o.get("price"):
                return False
            trechos = o.get("flights", [])
            conexoes = {t["arrival_airport"]["id"] for t in trechos[:-1]}
            if conexoes & set(evitar):
                return False
            if dur_max and o.get("total_duration") and o["total_duration"] > dur_max * 60:
                return False
            return True

        opcoes = [o for o in opcoes if ok(o)]
        if not opcoes:
            return None, d
        return min(opcoes, key=lambda x: x["price"]), d

    def buscar_voo(self, viagem, combo, cfg, agora=None):
        comps = Counter(composicao_voo(f) for f in viagem["lista_familias"])
        total, principal, d_principal = 0.0, None, None
        for comp, qtd in comps.most_common():
            o, d = self._voo_uma_composicao(viagem, combo, cfg, comp)
            if not o:
                return None  # se uma família não tem voo, a combinação não serve
            total += float(o["price"]) * qtd
            if principal is None:
                principal, d_principal = o, d

        trechos = principal.get("flights", [])
        cias = sorted({t.get("airline", "?") for t in trechos})
        resumo = " → ".join(
            [trechos[0]["departure_airport"]["id"]] + [t["arrival_airport"]["id"] for t in trechos]
        ) if trechos else ""
        if trechos:
            resumo += f" · sai {trechos[0]['departure_airport'].get('time', '')[-5:]}"

        # histórico e faixa do Google são da família "principal"; escala para o grupo
        fator = total / float(principal["price"])
        pi = d_principal.get("price_insights") or {}
        hist = []
        for ts, preco in pi.get("price_history") or []:
            data = dt.datetime.fromtimestamp(ts, dt.timezone.utc).date().isoformat()
            hist.append([data, round(preco * fator, 0)])
        faixa = pi.get("typical_price_range")

        return {
            "preco": round(total, 0),
            "preco_por_familia": round(total / viagem["familias"], 0),
            "companhia": ", ".join(cias),
            "escalas": max(0, len(trechos) - 1),
            "duracao_min": principal.get("total_duration"),
            "resumo": resumo,
            "link": d_principal.get("search_metadata", {}).get("google_flights_url"),
            "nivel_google": pi.get("price_level"),
            "faixa_tipica": [round(faixa[0] * fator), round(faixa[1] * fator)] if faixa else None,
            "historico_google": hist,
        }

    # --------------------------------------------------------- hospedagens
    def _hoteis(self, viagem, combo, cfg, adultos, idades, rotulo):
        h = viagem["hospedagem"]
        ai = h.get("regime") == "all_inclusive"
        temporada = rotulo != "hotel"
        params = {
            "engine": "google_hotels",
            "q": (f"resorts all inclusive {viagem['cidade_hospedagem']}" if ai and not temporada
                  else viagem["cidade_hospedagem"]),
            "check_in_date": combo["ida"],
            "check_out_date": combo["volta"],
            "adults": adultos,
            "currency": cfg["moeda"],
            "hl": cfg["idioma"],
            "gl": cfg["pais"],
        }
        if idades:
            params["children"] = len(idades)
            # o Google Hotels aceita idades de 1 a 17; bebê de meses entra como 1
            params["children_ages"] = ",".join(str(max(1, i)) for i in idades)
        if temporada:
            params["vacation_rentals"] = "true"
        if rotulo == "casa_grupo":
            params["bedrooms"] = int(h.get("quartos_casa_grupo", viagem["familias"]))
        nota = h.get("nota_minima")
        if nota:
            for limite, codigo in NOTAS:
                if nota >= limite:
                    params["rating"] = codigo
                    break
        if h.get("diaria_maxima"):
            fator = viagem["familias"] if rotulo == "casa_grupo" else 1
            params["max_price"] = int(h["diaria_maxima"] * fator)
        return self._get(params).get("properties") or []

    def buscar_hospedagens(self, viagem, combo, cfg, agora=None):
        h = viagem["hospedagem"]
        tipos = list(h.get("tipos", ["hotel"]))
        ai = h.get("regime") == "all_inclusive"
        com_criancas = viagem["passageiros"]["criancas"] > 0
        excluir = [x.lower() for x in h.get("excluir") or []]
        noites = combo["noites"]

        def aceitavel(p, rotulo="hotel"):
            nome = (p.get("name") or "").lower()
            if any(x in nome for x in excluir):
                return False
            if com_criancas and _so_adultos(p):
                return False
            if rotulo == "hotel" and p.get("type") and p.get("type") != "hotel":
                # a busca de hotéis também devolve aluguéis de temporada; eles já vêm
                # (com o preço certo) na busca de apartamentos, se ela estiver ativa
                return False
            if ai and rotulo == "hotel" and not _classificar_ai(p):
                return False
            return True

        def preco(p):
            total = (p.get("total_rate") or {}).get("extracted_lowest")
            diaria = (p.get("rate_per_night") or {}).get("extracted_lowest")
            if total:
                return float(total)
            return float(diaria) * noites if diaria else None

        opcoes, sem_preco = [], []
        comps = Counter(composicao_hotel(f) for f in viagem["lista_familias"])

        for rotulo in [t for t in ("hotel", "apartamento") if t in tipos or (t == "hotel" and "pousada" in tipos)]:
            # uma busca por composição; resort precisa ter preço para todas
            por_comp = {}
            for (adultos, idades), qtd in comps.items():
                por_comp[(adultos, idades)] = (qtd, self._hoteis(viagem, combo, cfg, adultos, list(idades), rotulo))
            primeira = next(iter(por_comp.values()))[1]
            for p in primeira:
                if not aceitavel(p, rotulo) or not p.get("gps_coordinates"):
                    continue
                chave = p.get("property_token") or p.get("name")
                # preço por família; se o Google não mostrar para alguma, usa a média das outras
                fam_total, fam_com_preco, soma = 0, 0, 0.0
                for qtd, lista in por_comp.values():
                    fam_total += qtd
                    igual = next((x for x in lista if (x.get("property_token") or x.get("name")) == chave), None)
                    v = preco(igual) if igual else None
                    if v is not None:
                        fam_com_preco += qtd
                        soma += v * qtd
                completo = fam_com_preco > 0
                total = soma + (soma / fam_com_preco) * (fam_total - fam_com_preco) if completo else 0.0
                classe_ai = _classificar_ai(p) if ai else None
                base = {
                    "nome": p.get("name"),
                    "tipo": rotulo,
                    "unidades": viagem["familias"],
                    "nota": p.get("overall_rating"),
                    "avaliacoes": p.get("reviews"),
                    "lat": p["gps_coordinates"].get("latitude"),
                    "lon": p["gps_coordinates"].get("longitude"),
                    "link": p.get("link"),
                    "comodidades": p.get("amenities") or [],
                    "property_token": p.get("property_token"),
                    "all_inclusive": classe_ai,
                    # garantido = resort 100% AI; opcional = preço pode ser só do quarto
                    "preco_ai_confirmado": (classe_ai == "garantido") if ai else None,
                }
                if completo:
                    opcoes.append({**base, "preco_total": round(total, 0), "diaria": round(total / noites, 0),
                                   "familias_com_preco": fam_com_preco, "familias_total": fam_total})
                elif rotulo == "hotel":
                    sem_preco.append(base)

        if "casa_grupo" in tipos:
            tot = viagem["passageiros"]
            for p in self._hoteis(viagem, combo, cfg, tot["adultos"], tot["idades_criancas"], "casa_grupo"):
                v = preco(p)
                if v is None or not p.get("gps_coordinates") or not aceitavel(p, "casa_grupo"):
                    continue
                opcoes.append({
                    "nome": p.get("name"), "tipo": "casa_grupo", "unidades": 1,
                    "preco_total": round(v, 0), "diaria": round(v / noites, 0),
                    "nota": p.get("overall_rating"), "avaliacoes": p.get("reviews"),
                    "lat": p["gps_coordinates"].get("latitude"), "lon": p["gps_coordinates"].get("longitude"),
                    "link": p.get("link"), "comodidades": p.get("amenities") or [],
                    "property_token": p.get("property_token"), "all_inclusive": None,
                    "preco_ai_confirmado": None,
                })

        return {"opcoes": opcoes, "sem_preco": sem_preco}
