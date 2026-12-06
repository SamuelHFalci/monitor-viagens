"""Provedor real: Google Flights e Google Hotels via SerpApi (https://serpapi.com).

Precisa da variável de ambiente SERPAPI_KEY.
Cada chamada de buscar_voo / buscar_hospedagens consome 1 busca do seu plano
(hospedagem com hotel + apartamento consome 2).
"""
from __future__ import annotations

import datetime as dt
import os

import requests

URL = "https://serpapi.com/search.json"

CLASSES = {"economica": 1, "premium": 2, "executiva": 3, "primeira": 4}
# SerpApi: 0 = qualquer, 1 = só direto, 2 = até 1 escala, 3 = até 2 escalas
ESCALAS = {0: 1, 1: 2, 2: 3}
# SerpApi google_hotels: 7 = 3.5+, 8 = 4.0+, 9 = 4.5+
NOTAS = [(4.5, 9), (4.0, 8), (3.5, 7)]


class SerpApi:
    nome = "serpapi"

    def __init__(self):
        self.chave = os.environ.get("SERPAPI_KEY")
        if not self.chave:
            raise SystemExit("Defina a variável de ambiente SERPAPI_KEY (ou use --simulado).")

    def _get(self, params: dict) -> dict:
        params = {**params, "api_key": self.chave}
        r = requests.get(URL, params=params, timeout=90)
        r.raise_for_status()
        dados = r.json()
        if "error" in dados:
            raise RuntimeError(dados["error"])
        return dados

    # ---------------------------------------------------------------- voos
    def buscar_voo(self, viagem, combo, cfg, agora=None):
        pax = viagem["passageiros"]
        voo = viagem["voo"]
        params = {
            "engine": "google_flights",
            "departure_id": ",".join(viagem["origem"]),
            "arrival_id": ",".join(viagem["destino"]),
            "outbound_date": combo["ida"],
            "return_date": combo["volta"],
            "type": 1,
            "adults": pax.get("adultos", 1),
            "children": pax.get("criancas", 0),
            "travel_class": CLASSES.get(voo.get("classe", "economica"), 1),
            "currency": cfg["moeda"],
            "hl": cfg["idioma"],
            "gl": cfg["pais"],
        }
        esc = voo.get("max_escalas", "qualquer")
        params["stops"] = ESCALAS.get(esc, 0) if isinstance(esc, int) else 0

        d = self._get(params)
        opcoes = (d.get("best_flights") or []) + (d.get("other_flights") or [])
        opcoes = [o for o in opcoes if o.get("price")]
        if not opcoes:
            return None
        o = min(opcoes, key=lambda x: x["price"])
        trechos = o.get("flights", [])
        cias = sorted({t.get("airline", "?") for t in trechos})
        resumo = " → ".join(
            [trechos[0]["departure_airport"]["id"]] + [t["arrival_airport"]["id"] for t in trechos]
        ) if trechos else ""
        if trechos:
            resumo += f" · sai {trechos[0]['departure_airport'].get('time', '')}"

        pi = d.get("price_insights") or {}
        hist = []
        for ts, preco in pi.get("price_history") or []:
            data = dt.datetime.fromtimestamp(ts, dt.timezone.utc).date().isoformat()
            hist.append([data, preco])

        return {
            "preco": float(o["price"]),
            "companhia": ", ".join(cias),
            "escalas": max(0, len(trechos) - 1),
            "duracao_min": o.get("total_duration"),
            "resumo": resumo,
            "link": d.get("search_metadata", {}).get("google_flights_url"),
            "nivel_google": pi.get("price_level"),
            "faixa_tipica": pi.get("typical_price_range"),
            "historico_google": hist,
        }

    # --------------------------------------------------------- hospedagens
    def buscar_hospedagens(self, viagem, combo, cfg, agora=None):
        h = viagem["hospedagem"]
        pax = viagem["passageiros"]
        tipos = set(h.get("tipos", ["hotel"]))
        buscas = []
        if tipos & {"hotel", "pousada"}:
            buscas.append(False)
        if "apartamento" in tipos:
            buscas.append(True)

        resultado = []
        for temporada in buscas:
            params = {
                "engine": "google_hotels",
                "q": viagem["cidade_hospedagem"],
                "check_in_date": combo["ida"],
                "check_out_date": combo["volta"],
                "adults": pax.get("adultos", 1),
                "children": pax.get("criancas", 0),
                "currency": cfg["moeda"],
                "hl": cfg["idioma"],
                "gl": cfg["pais"],
            }
            if temporada:
                params["vacation_rentals"] = "true"
            nota = h.get("nota_minima")
            if nota:
                for limite, codigo in NOTAS:
                    if nota >= limite:
                        params["rating"] = codigo
                        break
            if h.get("diaria_maxima"):
                params["max_price"] = int(h["diaria_maxima"])

            d = self._get(params)
            for p in d.get("properties") or []:
                total = (p.get("total_rate") or {}).get("extracted_lowest")
                diaria = (p.get("rate_per_night") or {}).get("extracted_lowest")
                gps = p.get("gps_coordinates") or {}
                if not (total or diaria) or not gps:
                    continue
                tipo = "apartamento" if temporada else (
                    "pousada" if "pousada" in (p.get("type") or "").lower() else "hotel")
                if tipo not in tipos and not (tipo == "pousada" and "hotel" in tipos):
                    continue
                resultado.append({
                    "nome": p.get("name"),
                    "tipo": tipo,
                    "preco_total": float(total) if total else float(diaria) * combo["noites"],
                    "diaria": float(diaria) if diaria else float(total) / combo["noites"],
                    "nota": p.get("overall_rating"),
                    "avaliacoes": p.get("reviews"),
                    "lat": gps.get("latitude"),
                    "lon": gps.get("longitude"),
                    "link": p.get("link"),
                })
        return resultado
