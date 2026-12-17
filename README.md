# AI Creative Studio

Plataforma visual para criar e analisar anúncios em vídeo (TikTok, Kwai, Reels). Sem terminal de comandos:
tudo é feito pelo navegador em `http://localhost:8000`.

## Como usar

```bash
pip install -e ".[dev,kokoro]"
export GEMINI_API_KEY=...        # chave gratuita em aistudio.google.com/apikey
uvicorn criativo.api.app:app
```

Abra `http://localhost:8000`. Não precisa de Redis: as produções rodam em segundo plano no próprio servidor
(`CRIATIVO_JOB_RUNNER=thread`, padrão). Para usar a fila Celery/Redis, `CRIATIVO_JOB_RUNNER=celery`.
O Painel mostra o que ainda falta instalar ou configurar.

| Aba | O que faz |
| --- | --- |
| Painel | Total de criativos, em processamento, finalizados, análises realizadas, últimas produções e o que falta configurar |
| Criar criativo | Envio de exatamente dois vídeos (prévia, duração, tamanho, substituir e remover), configurações e o botão GERAR CRIATIVO com as 7 etapas ao vivo. No fim: player, baixar, nova versão, refazer copy, alterar narração, editar título e editar configurações |
| Analisar criativo | Vídeo do anúncio + prints das métricas. A IA assiste ao vídeo (quadros e áudio), lê os números dos prints e entrega o relatório em 6 partes |
| Vozes | Biblioteca: vozes prontas (Kokoro) e clonadas por áudio de referência com autorização registrada, amostra, voz padrão, características, editar, substituir áudio e excluir |
| Galeria | Todos os criativos com vídeo, data, produto, copy, voz, configurações e vídeos originais. Assistir, baixar, excluir e criar nova versão |

### Como o estúdio une os dois vídeos (`criativo/studio.py`)

1. **Analisando vídeos**: cada vídeo é dividido em cenas pela IA com visão (`intel/video_analysis.py`).
2. **Selecionando cenas**: análise conjunta (`intel/combined_analysis.py`) com quadros dos dois vídeos e o áudio
   original: mesmo produto? características reais, cenas repetidas ou fracas, melhores ganchos, estratégia e
   sequência. Se os vídeos não tiverem relação, a plataforma para e pergunta antes de produzir.
3. **Criando copy**: copy original no estilo White, Moderada ou Agressiva, uma fala por cena, intercalando os dois
   vídeos. É conferida automaticamente e reescrita se: repetir 5 palavras seguidas da narração ou do texto original,
   usar cena marcada para evitar, deixar de usar um dos vídeos, tiver frase genérica, ou citar preço, desconto,
   frete, escassez ou promessa que não foram informados.
4. **Gerando narração**: voz da biblioteca; valores como "R$ 89,90" são lidos por extenso. Sem narração, a copy vira texto na tela.
5. **Sincronizando legendas**: legenda limpa, sem caixa colorida, sincronizada com a fala.
6. **Editando vídeo**: cortes nas cenas escolhidas, na ordem decidida pelo roteiro (`edit/planner.py`, `sequence_timeline`).
7. **Renderizando**: MP4 1080x1920. Título discreto no topo (opcional), preço discreto só no fim (opcional),
   música do usuário em volume moderado (opcional). O áudio original dos vídeos não entra.

API usada pela interface: `/api/...` (documentação em `http://localhost:8000/docs`).

---

# Motor (detalhes técnicos)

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
| Edição | `criativo/edit/planner.py` | Um vídeo de origem por padrão (no máximo dois), ordem original preservada, cada fala começa onde a imagem mostra o que ela diz (trecho fixado ou dica de cena), estilo `natural` ou `dinamico` |
| Análise visual | `criativo/media/vision.py` | CLIP local e gratuito: compara quadros do vídeo com a dica de cena de cada fala |
| Render | `criativo/edit/render.py` | 1080x1920, corte seco, narração normalizada a -14 LUFS. O áudio original dos vídeos é sempre descartado; música só se for autorizada |
| Tarefas | `criativo/jobs.py`, `criativo/worker.py` | Fila Celery/Redis, vários vídeos em paralelo, progresso, cancelamento e erro visível |
| API | `criativo/api/app.py` | Endpoints para produtos, materiais, vozes, projetos, criativos, versões e tarefas (com SSE) |

## Fase 2: inteligência criativa

| Módulo | Arquivo | O que faz |
| --- | --- | --- |
| Provedores de IA | `criativo/intel/llm.py` | Gemini (plano gratuito, padrão), Ollama (local, gratuito) ou Claude (pago), todos com saída estruturada |
| Diretrizes | `criativo/intel/principles.py` | Filosofia de resposta direta, modos white/moderado/agressivo e padrão de edição |
| Análise de produto | `criativo/intel/product_analysis.py` | As 10 perguntas, características em benefícios, ângulos e cuidados |
| Análise visual | `criativo/intel/video_analysis.py` | Divide o vídeo em cenas, descreve ações, qualidade, texto queimado e marca visível |
| Copywriter | `criativo/intel/copywriter.py` | Escreve o roteiro a partir das cenas, na ordem do vídeo, e corrige sozinho o que a conformidade reprovar |
| Variações | `criativo/intel/variations.py` | N estratégias com ângulo e gancho diferentes |
| Geração | `criativo/generation.py` | Tarefa em segundo plano: analisa, escreve e produz os N vídeos |

Configuração da IA:

```bash
export GEMINI_API_KEY=...                 # chave gratuita em aistudio.google.com (padrão)
# ou, 100% local:
export CRIATIVO_LLM_PROVIDER=ollama CRIATIVO_LLM_MODEL=qwen3-vl:8b
```

No plano gratuito do Gemini o Google pode usar o conteúdo enviado para melhorar os produtos dele.
Com Ollama nada sai da máquina, mas é preciso placa de vídeo para ficar rápido.

Uso: `POST /projects/{id}/generate {"count": 5, "mode": "moderado"}`.

## Instalação

Requisitos do sistema: Python 3.11 ou 3.12, `ffmpeg`, `espeak-ng` (usado pelo Kokoro), `fonts-inter`, Redis.

```bash
python3.12 -m venv .venv && . .venv/bin/activate
pip install -e ".[dev,kokoro]"          # voz Kokoro (leve, roda em CPU)
pip install -e ".[chatterbox]"          # opcional: clonagem de voz autorizada (melhor com GPU)
pip install -e ".[vision]"              # opcional: análise visual com CLIP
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
python scripts/produzir_exemplo.py --video esteira.mp4 --script scripts/exemplos/esteira_heroi_sem_tempo.json \
    --provider kokoro --voice pf_dora
```

## Fluxo pela API

1. `POST /products` com os fatos comprovados; `PUT /products/{id}/offer` com a oferta real.
2. `POST /assets/upload` com o vídeo, a origem (`user_upload`, `supplier`, `licensed_stock`, `own_production`) e quem autoriza.
3. `POST /voices` com `reference_audio` (MP3 ou WAV, 5 a 20 s de fala limpa) para criar uma voz clonada.
   É obrigatório informar `consent_holder` (dona da voz) e a autorização: o termo em `consent_proof`,
   ou `consent_declared_by` + `consent_note` (quem declara e como a pessoa autorizou). Sem isso a voz é recusada.
   `DELETE /voices/{id}` desativa a voz; os criativos antigos continuam registrados.
4. `POST /projects` com as configurações (estilo de edição, mostrar preço e vozes). Para usar várias vozes num lote:
   `"voice_ids": ["id1", "id2"]` e `"voice_strategy": "alternar"` (1, 2, 1, 2...) ou `"sortear"`
   (aleatório, sem repetir a mesma voz em vídeos seguidos). Cada criativo guarda qual voz usou.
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
