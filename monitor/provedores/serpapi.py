"""Provedor real: Google Flights e Google Hotels via SerpApi (https://serpapi.com).

Precisa da variável de ambiente SERPAPI_KEY.

Grupos: o Google Flights aceita no máximo 9 passageiros por busca, e em grupo
cada família costuma comprar separado. Por isso o voo é buscado para UMA família
e multiplicado pelo nº de famílias. Do mesmo jeito, hotel e apartamento são
buscados para uma família e multiplicados (1 quarto/apto por família);
"casa_grupo" busca um imóvel único para o grupo inteiro.

Buscas por execução: 1 por combinação de datas (voo) + 1 por tipo de hospedagem
em cada combinação finalista.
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

TERMOS_AI = ("all-inclusive", "all inclusive", "tudo incluído", "tudo incluido")
TERMOS_SO_ADULTOS = ("adults only", "adults-only", "adult only", "somente adultos", "apenas adultos",
                     "só adultos", "adults-only resort")


def _texto(p: dict) -> str:
    partes = [p.get("name") or "", p.get("description") or "", p.get("type") or ""]
    partes += p.get("amenities") or []
    partes += [e.get("name", "") if isinstance(e, dict) else str(e) for e in p.get("essential_info") or []]
    return " | ".join(partes).lower()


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
            # "Google hasn't returned any results" = sem voos/hotéis à venda: não é falha
            if "returned any results" in dados["error"]:
                return {}
            raise RuntimeError(dados["error"])
        return dados

    # ---------------------------------------------------------------- voos
    def buscar_voo(self, viagem, combo, cfg, agora=None):
        pf = viagem["por_familia"]
        voo = viagem["voo"]
        params = {
            "engine": "google_flights",
            "departure_id": ",".join(viagem["origem"]),
            "arrival_id": ",".join(viagem["destino"]),
            "outbound_date": combo["ida"],
            "return_date": combo["volta"],
            "type": 1,
            "adults": pf["adultos"],
            "children": pf["criancas"],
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
            return None
        o = min(opcoes, key=lambda x: x["price"])
        trechos = o.get("flights", [])
        cias = sorted({t.get("airline", "?") for t in trechos})
        resumo = " → ".join(
            [trechos[0]["departure_airport"]["id"]] + [t["arrival_airport"]["id"] for t in trechos]
        ) if trechos else ""
        if trechos:
            resumo += f" · sai {trechos[0]['departure_airport'].get('time', '')}"

        fam = viagem["familias"]
        pi = d.get("price_insights") or {}
        hist = []
        for ts, preco in pi.get("price_history") or []:
            data = dt.datetime.fromtimestamp(ts, dt.timezone.utc).date().isoformat()
            hist.append([data, preco * fam])
        faixa = pi.get("typical_price_range")

        return {
            "preco": float(o["price"]) * fam,
            "preco_por_familia": float(o["price"]),
            "companhia": ", ".join(cias),
            "escalas": max(0, len(trechos) - 1),
            "duracao_min": o.get("total_duration"),
            "resumo": resumo,
            "link": d.get("search_metadata", {}).get("google_flights_url"),
            "nivel_google": pi.get("price_level"),
            "faixa_tipica": [faixa[0] * fam, faixa[1] * fam] if faixa else None,
            "historico_google": hist,
        }

    # --------------------------------------------------------- hospedagens
    def buscar_hospedagens(self, viagem, combo, cfg, agora=None):
        h = viagem["hospedagem"]
        tipos = list(h.get("tipos", ["hotel"]))
        ai = h.get("regime") == "all_inclusive"
        com_criancas = viagem["por_familia"]["criancas"] > 0
        excluir = [x.lower() for x in h.get("excluir") or []]
        fam = viagem["familias"]
        pf, tot = viagem["por_familia"], viagem["passageiros"]

        # (rótulo, aluguel por temporada?, pessoas da busca, unidades a multiplicar)
        buscas = []
        if "hotel" in tipos or "pousada" in tipos:
            buscas.append(("hotel", False, pf, fam))
        if "apartamento" in tipos:
            buscas.append(("apartamento", True, pf, fam))
        if "casa_grupo" in tipos:
            buscas.append(("casa_grupo", True, tot, 1))

        resultado = []
        for rotulo, temporada, pessoas, unidades in buscas:
            params = {
                "engine": "google_hotels",
                "q": (f"resorts all inclusive {viagem['cidade_hospedagem']}" if ai and not temporada
                      else viagem["cidade_hospedagem"]),
                "check_in_date": combo["ida"],
                "check_out_date": combo["volta"],
                "adults": pessoas["adultos"],
                "currency": cfg["moeda"],
                "hl": cfg["idioma"],
                "gl": cfg["pais"],
            }
            if pessoas["criancas"]:
                params["children"] = pessoas["criancas"]
                params["children_ages"] = ",".join(str(i) for i in pessoas["idades_criancas"])
            if temporada:
                params["vacation_rentals"] = "true"
            if rotulo == "casa_grupo":
                params["bedrooms"] = int(h.get("quartos_casa_grupo", fam))
            nota = h.get("nota_minima")
            if nota:
                for limite, codigo in NOTAS:
                    if nota >= limite:
                        params["rating"] = codigo
                        break
            if h.get("diaria_maxima"):
                # diaria_maxima é por família; a casa do grupo pode custar até fam × isso
                params["max_price"] = int(h["diaria_maxima"] * (fam if rotulo == "casa_grupo" else 1))

            d = self._get(params)
            for p in d.get("properties") or []:
                total = (p.get("total_rate") or {}).get("extracted_lowest")
                diaria = (p.get("rate_per_night") or {}).get("extracted_lowest")
                gps = p.get("gps_coordinates") or {}
                if not (total or diaria) or not gps:
                    continue
                txt = _texto(p)
                if any(x in (p.get("name") or "").lower() for x in excluir):
                    continue
                if ai and not any(t in txt for t in TERMOS_AI):
                    continue
                if com_criancas and any(t in txt for t in TERMOS_SO_ADULTOS):
                    continue
                total = float(total) if total else float(diaria) * combo["noites"]
                diaria = float(diaria) if diaria else total / combo["noites"]
                resultado.append({
                    "nome": p.get("name"),
                    "tipo": rotulo,
                    "unidades": unidades,
                    "preco_total": total * unidades,
                    "diaria": diaria * unidades,
                    "nota": p.get("overall_rating"),
                    "avaliacoes": p.get("reviews"),
                    "lat": gps.get("latitude"),
                    "lon": gps.get("longitude"),
                    "link": p.get("link"),
                    "comodidades": p.get("amenities") or [],
                    "property_token": p.get("property_token"),
                    # o Google pode mostrar a tarifa só do quarto mesmo em resort all inclusive
                    "preco_ai_confirmado": False if ai else None,
                })
        return resultado
