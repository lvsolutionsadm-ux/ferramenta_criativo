# Inteligência criativa — fase 1

Pipeline real de produção de criativos de vídeo 9:16 para TikTok, Kwai e Reels, orientado à conversão:
roteiro → verificação da copy → narração → cenas → legendas → render, com fila assíncrona, progresso,
cancelamento e controle de origem dos materiais.

O plano completo (5 fases) está no documento "Plano de implementação da inteligência criativa".

## O que a fase 1 entrega

| Módulo | Arquivo | O que faz |
| --- | --- | --- |
| Produtos e ofertas | `criativo/models.py` | Fatos comprovados do produto; preço, desconto, frete, estoque limitado e validade da oferta |
| Biblioteca de materiais | `criativo/library.py` | Origem, licença, prova e validade da autorização. Só material autorizado entra no render. Vídeos de TikTok/YouTube/Kwai de terceiros só entram como referência |
| Verificador de conformidade | `criativo/compliance.py` | Bloqueia preço, desconto, frete, escassez, urgência e promessas que não estão cadastrados |
| Narração | `criativo/voice/` | Provedores plugáveis (Kokoro e Chatterbox Multilingual, ambos gratuitos), controles de velocidade, energia, emoção, pausas e intensidade, consentimento obrigatório para voz clonada |
| Legendas | `criativo/edit/overlays.py` | Blocos curtos sincronizados com a fala, uma palavra destacada no máximo, título e selo discretos |
| Edição | `criativo/edit/planner.py` | Cortes acompanham as frases, estilo `natural` (planos longos) ou `dinamico`, sem repetir trechos |
| Render | `criativo/edit/render.py` | 1080x1920, corte seco, narração normalizada a -14 LUFS, som original a 12%, música opcional |
| Tarefas | `criativo/jobs.py`, `criativo/worker.py` | Fila Celery/Redis, vários vídeos em paralelo, progresso, cancelamento e erro visível |
| API | `criativo/api/app.py` | Endpoints para produtos, materiais, vozes, projetos, criativos, versões e tarefas (com SSE) |

## Instalação

Requisitos do sistema: Python 3.11 ou 3.12, `ffmpeg`, `espeak-ng` (usado pelo Kokoro), `fonts-inter`, Redis.

```bash
python3.12 -m venv .venv && . .venv/bin/activate
pip install -e ".[dev,kokoro]"          # voz Kokoro (leve, roda em CPU)
pip install -e ".[chatterbox]"          # opcional: clonagem de voz autorizada (melhor com GPU)
```

Variáveis principais (prefixo `CRIATIVO_`): `DATABASE_URL` (padrão SQLite; use PostgreSQL em produção),
`REDIS_URL`, `STORAGE` (`local` ou `s3`), `STORAGE_ROOT`, `S3_BUCKET`, `WORK_DIR`, `FONT_BOLD`.

## Rodando

```bash
redis-server &
celery -A criativo.worker worker --concurrency=2 --loglevel=info &
uvicorn criativo.api.app:app --reload
```

Documentação interativa da API em `http://localhost:8000/docs`.

Exemplo sem servidor:

```bash
python scripts/produzir_exemplo.py --video esteira1.mp4 --video esteira2.mp4 --provider kokoro --voice pf_dora
```

## Fluxo pela API

1. `POST /products` com os fatos comprovados; `PUT /products/{id}/offer` com a oferta real.
2. `POST /assets/upload` com o vídeo, a origem (`user_upload`, `supplier`, `licensed_stock`, `own_production`) e quem autoriza.
3. `POST /voices` (com áudio de referência só junto do termo de consentimento do titular).
4. `POST /projects` com as configurações (voz, estilo de edição, mostrar preço).
5. `POST /projects/{id}/creatives` com o roteiro; `POST /creatives/{id}/check` mostra problemas da copy.
6. `POST /creatives/{id}/produce` cria a tarefa; acompanhe em `GET /jobs/{id}/events`; cancele com `POST /jobs/{id}/cancel`.
7. `POST /creatives/{id}/versions` gera nova versão mudando só o que foi pedido.

## Testes

```bash
pytest
```

Os testes usam `espeak-ng` como voz de teste (robótica, nunca usada em produção).

## Próximas fases

2. Análise de produto, copywriter com os modos white/moderado/agressivo, planejador de variações e análise visual das cenas.
3. Terminal do diretor criativo.
4. Biblioteca de vozes e ajuste fino por categoria de produto.
5. Resultados de campanha e aprendizado.
