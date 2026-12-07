# Monitor de Viagens

Acompanha o **preço total de uma viagem** (voo + hospedagem + deslocamento + gastos diários) ao longo do tempo e diz:

- **quando comprar** a passagem (comprar agora / acompanhar / esperar, com os motivos);
- **qual o melhor itinerário** (a combinação de datas mais barata dentro da sua janela);
- **onde ficar**, pelo *custo efetivo* = estadia + quanto você vai gastar se deslocando até os lugares que quer visitar.

```
viagens.yaml ──► coletar.py (cron, 1x/dia) ──► dados/*.jsonl ──► gerar_dashboard.py ──► docs/index.html
                      │                         (histórico)                              (dashboard)
                      └─► alerta no Telegram (opcional)
```

## Testar agora (sem API, preços fictícios)

```bash
pip install -r requirements.txt
python coletar.py --simulado --historico 45 --limpar   # cria 45 dias de histórico fictício
python gerar_dashboard.py
# abra docs/index.html no navegador
```

## Usar com preços reais

1. Crie uma conta em [serpapi.com](https://serpapi.com) e copie a API key. Ela dá acesso a Google Flights e Google Hotels.
2. Apague os dados simulados: `rm dados/*.jsonl`
3. Edite `viagens.yaml` com a sua viagem.
4. Rode a coleta:
   ```bash
   export SERPAPI_KEY=sua_chave
   python coletar.py && python gerar_dashboard.py
   ```

### Rodar todo dia, de graça, sem servidor (GitHub Actions)

1. Suba esta pasta para um repositório no GitHub (pode ser privado).
2. Em **Settings → Secrets and variables → Actions**, crie o secret `SERPAPI_KEY`.
3. Em **Settings → Pages**, escolha *Deploy from a branch*, branch `main`, pasta `/docs`.
   - Em repositório privado, o GitHub Pages exige um plano pago. Sem ele, baixe o `docs/index.html` do repositório e abra no navegador.
4. Pronto. O workflow `.github/workflows/monitor.yml` roda 1x por dia, grava o histórico em `dados/`, atualiza o dashboard e faz commit. A aba **Actions** tem o botão *Run workflow* para rodar na hora.

Prefere um servidor seu? Use o cron comum:
```
17 7 * * *  cd /caminho/monitor-viagens && SERPAPI_KEY=... python3 coletar.py && python3 gerar_dashboard.py
```

### Avisos no celular (push, via ntfy)

1. Instale o app **ntfy** (App Store ou Google Play). É gratuito e não precisa de conta.
2. No app, toque em **+** e assine um tópico com nome difícil de adivinhar (ex.: `viagens-` seguido de letras e números aleatórios). Quem souber o nome recebe os avisos.
3. No GitHub, em **Settings → Secrets and variables → Actions**, crie o secret `NTFY_TOPIC` com esse nome.
4. Opcional: na aba *Variables* da mesma tela, crie `DASHBOARD_URL` com o link do dashboard. Tocar na notificação abre o link.
5. Teste: aba **Actions → Monitor de viagens → Run workflow**, marque *Só mandar uma notificação de teste*.

Você recebe push quando:
- a coleta começa (primeiro preço real);
- a recomendação muda para **comprar** (prioridade máxima);
- o total atinge o **menor valor já visto**;
- o total entra no **orçamento-alvo**;
- e um **resumo semanal**, para saber que está tudo rodando.

Telegram também funciona: defina `TELEGRAM_BOT_TOKEN` e `TELEGRAM_CHAT_ID`.

## Viagens em grupo

Use `grupo` no lugar de `passageiros`:

```yaml
grupo:
  familias: 3
  por_familia: { adultos: 2, criancas: 2, idades_criancas: [4, 4] }
```

- **Voo:** é buscado para uma família e multiplicado pelo número de famílias. O Google Flights aceita no máximo 9 passageiros por busca, e em grupo cada família costuma pagar a própria passagem.
- **Hospedagem:** `hotel` = 1 quarto por família, `apartamento` = 1 apartamento por família, `casa_grupo` = um imóvel único para todos. O dashboard compara as três opções pelo custo efetivo.
- **`evitar_conexoes`:** lista de aeroportos de conexão a evitar (ex.: os dos EUA, para quem não tem visto americano).
- **`duracao_max_horas`:** descarta voos muito longos.
- **`observacoes`:** lembretes que aparecem no dashboard.

## Datas que ainda não estão à venda: estimativa

As companhias aéreas abrem a venda cerca de 330 dias antes do voo, e os hotéis também só mostram preço perto disso. Antes, o monitor não consegue o preço real, mas faz uma **estimativa semanal**: busca a mesma época do ano anterior (mesmo dia da semana, fugindo do Carnaval), que já está à venda, e aplica às datas da viagem.

- Voo: meio da faixa de preço típica do Google para a rota; se o Google não informar a faixa, o preço do dia.
- Resorts: preços do dia para a semana de referência. Se o Google não tiver o preço de alguma família, ela é estimada pela média das outras (o dashboard marca isso).
- Gasta ~4 buscas por semana e fica em `dados/<viagem>-estimativa.jsonl`, separada dos dados reais.
- A estimativa não diz quando comprar. Quando as datas reais entram à venda (`datas.horizonte_dias`, padrão 330), a coleta real começa sozinha e o dashboard passa a usá-la.

## Quantas buscas de API isso gasta?

O plano gratuito da SerpApi tem **250 buscas por mês**. Por execução:
- **Voo:** 1 busca por combinação de datas × composições de família distintas. Famílias com a mesma composição (adultos, crianças com assento, bebês de colo) compartilham a busca. Para Aruba são 8 combinações × 1 composição = 8.
- **Hospedagem:** 1 busca por composição distinta (as idades mudam o preço) × `quantas_combinacoes`, só a cada `frequencia_dias`. Para Aruba são 3 × 2 = 6, a cada 6 dias.

Com a coleta a cada 2 dias, a configuração de Aruba gasta **~150 buscas por mês**, a partir de quando as datas entram à venda. O coletor mostra no final quantas buscas usou.

## All inclusive: o que o Google mostra (testado com dados reais em dez/2026)

- O Google marca "All inclusive available" tanto em resorts 100% all inclusive quanto em hotéis onde é só um opcional. O monitor classifica:
  - **all inclusive** (garantido): o nome ou a descrição diz all inclusive / tudo incluído;
  - **AI opcional**: só a comodidade diz. O preço costuma ser só do quarto, então precisa ser conferido.
- Vários resorts all inclusive (Barceló, Divi, Tamarijn...) **não mostram preço no Google**. Eles aparecem numa lista "cotar direto"; registre a cotação em `cotacoes.yaml`.
- Resorts só para adultos nem sempre são marcados como tal. Use `excluir` no `viagens.yaml`.

## Como a recomendação é calculada

Para a melhor combinação de datas, o sistema soma ou subtrai pontos:

| Sinal | Efeito |
|---|---|
| Voo abaixo / acima da faixa típica do Google | +2 / −2 |
| Mais barato que 80% / mais caro que 70% do histórico | +1,5 / −1 |
| Faltam ≤ 21 dias / ≤ 45 dias / > 150 dias para embarcar | +2 / +1 / −1 |
| Preço subindo / caindo mais de 5% nos últimos dias | +1 / −0,5 |
| Total dentro do orçamento-alvo | +1 |

**≥ 2 pontos → Comprar agora · ≤ −1 → Esperar · entre os dois → Acompanhar.** Também aparece um *preço-alvo* (o menor entre a borda inferior da faixa típica e o 20º percentil do histórico).

A **confiança** depende de quantos dias o monitor já coletou: baixa (< 7), média (< 21), alta (≥ 21). O histórico do próprio Google Flights para as datas (≈ 60 dias) é usado desde o primeiro dia, então o sistema já começa com alguma referência.

> Ninguém prevê preço de passagem com certeza. A recomendação é uma estimativa baseada em histórico.

## Onde ficar: custo efetivo

Para cada hospedagem, o sistema mede a distância até cada ponto de interesse (ponderada pelo `peso`). O que fica além de `raio_a_pe_km` vira custo de transporte: `distância × custo_por_km × viagens_por_dia × noites`. A lista é ordenada por **estadia + deslocamento**, então um lugar barato e longe pode perder para um um pouco mais caro e bem localizado.

## Estrutura

| Arquivo | O que faz |
|---|---|
| `viagens.yaml` | suas viagens e preferências |
| `coletar.py` | coleta, calcula o total, grava histórico e manda alertas |
| `gerar_dashboard.py` | gera `docs/index.html` a partir do histórico |
| `monitor/analise.py` | custo efetivo, séries e regras de recomendação |
| `monitor/provedores/serpapi.py` | preços reais (Google Flights / Hotels via SerpApi) |
| `monitor/provedores/simulado.py` | preços fictícios para teste |
| `dashboard/template.html` | o dashboard (HTML/JS puro, sem dependências externas) |
