# Plano de implementação — Novel Translator Web

## 1. Objetivo

Transformar o Novel Translator em uma aplicação web pessoal, acessível por celular e diferentes computadores, preservando:

- drafts e revisões imutáveis;
- proveniência e hashes;
- separação entre tradução e publicação;
- compatibilidade com a CLI;
- segurança das credenciais;
- possibilidade de auditoria e recuperação.

O fluxo final desejado é:

```text
Adicionar source
→ iniciar tradução
→ acompanhar o processamento
→ revisar em uma working copy
→ criar revisão imutável
→ aprovar
→ exportar/publicar
```

Hashes, run IDs e caminhos continuam existindo internamente, mas não fazem parte do uso cotidiano.

## 2. Princípios arquiteturais

- A CLI e a interface web devem chamar os mesmos casos casos de use cases.
- Nenhuma regra de negócio deve ficar nas rotas HTTP.
- O navegador nunca acessa diretamente o workspace.
- O servidor é a autoridade central para diferentes dispositivos.
- O draft original nunca pode ser edit.
- Working copies são mutáveis; revisões são imutáveis.
- Traduções são jobs persistentes executados fora da requisição HTTP.
- Publicação continua separada de tradução e aprovação.
- Falhas não podem causar perda silenciosa de conteúdo.

## 3. Stack recomendada

### Backend

- FastAPI;
- Pydantic;
- SQLAlchemy e Alembic;
- SQLite em modo WAL inicialmente;
- workspace persistente para artefatos;
- worker Python separado.

### Frontend

- Jinja2;
- HTMX para atualizações parciais;
- JavaScript mínimo para autosave e editor;
- layout mobile-first;
- textarea Markdown inicialmente, com preview e diff.

### Execução

Um deployment com dois processos:

```text
web     → interface e API
worker  → tradução e tarefas demoradas
```

Ambos compartilham:

- banco SQLite;
- volume do workspace;
- configuração do provider.

Não introduzir Redis, Celery, React ou PostgreSQL até existir uma necessidade concreta.

---

# Fase 1 — Extrair uma camada de aplicação

## Objetivo

Preparar o código para ser usado tanto pela CLI quanto pela web.

## Estrutura sugerida

```text
novel_translator/
├── domain/
│   ├── models.py
│   ├── revisions.py
│   └── errors.py
├── application/
│   ├── translate.py
│   ├── review.py
│   ├── approve.py
│   ├── export.py
│   └── inspect.py
├── infrastructure/
│   ├── workspace.py
│   ├── providers.py
│   └── database.py
├── cli/
└── web/
```

Não é necessário seguir exatamente esses nomes, mas é importante retirar responsabilidades editoriais, workspace e orquestração do atual `core.py`.

## Casos de uso mínimos

- `ListNovels`;
- `ListChapters`;
- `GetChapter`;
- `StartTranslation`;
- `CreateRevision`;
- `ListRevisions`;
- `GetDiff`;
- `ApproveArtifact`;
- `RevokeApproval`;
- `ExportArtifact`.

Cada caso de uso deve receber dados tipados e retornar resultados tipados, sem depender de Typer, FastAPI ou HTML.

## Critérios de aceite

- CLI continua funcionando;
- web pode chamar os mesmos casos de uso;
- regras não são duplicadas;
- testes existentes permanecem verdes.

---

# Fase 2 — Catálogo de novels e capítulos

## Objetivo

Eliminar paths e configurações repetitivas.

## Configuração por novel

```yaml
novels:
  gariben:
    title: The Studious Boy and the Secret Account Girl
    bible: config/gariben.translation-bible.yaml
    source_directory: novel-sources/gariben-kun-to-uraaka-san
    export:
      repository: gregori/novels-site
      directory: src/content/novels/gariben
      filename_template: "{chapter:03}.md"
    translation:
      provider: opencode-go
      model: glm-5.3-flash
      default_volume: 3
```

Segredos permanecem em variáveis de ambiente ou secret store.

## Entregas

- cadastro e listagem de novels;
- resolução de capítulo para run;
- estado agregado por capítulo;
- seleção amigável sem copiar hashes;
- indexação dos runs existentes.

## Estados apresentados

```text
Sem source
Pronto para traduzir
Traduzindo
Draft disponível
Em revisão
Aprovado
Exportado
Falhou
```

## Critérios de aceite

- run IDs completos ficam ocultos no fluxo normal;
- ambiguidades são apresentadas para escolha;
- nenhum run é escolhido silenciosamente quando houver mais de um candidato válido.

---

# Fase 3 — Web MVP de leitura e revisão

Nesta fase, traduções ainda podem ser iniciadas pela CLI.

## Páginas

### Dashboard

- novels;
- capítulos recentes;
- traduções em andamento;
- itens aguardando revisão;
- itens aprovados e exportados.

### Página da novel

- lista de capítulos;
- busca;
- filtros por estado;
- ação para abrir o capítulo.

### Página do capítulo

- source japonês;
- draft gerado;
- working copy;
- preview Markdown;
- diff;
- histórico de revisões;
- detalhes técnicos recolhidos por padrão.

## Working copy

A working copy é mutável e armazenada no banco:

```text
id
run_id
base_artifact_kind
base_artifact_id
base_content_hash
content
version
created_at
updated_at
```

## Concorrência

Usar optimistic locking:

- cada salvamento envia a versão lida;
- o servidor aceita apenas se ela ainda for atual;
- conflito preserva os dois conteúdos;
- nunca aplicar “último salvamento vence” silenciosamente.

## Ações

- iniciar working copy;
- salvar automaticamente;
- descartar working copy;
- mostrar diff;
- criar revisão imutável;
- aprovar ou revogar;
- exportar revisão aprovada.

## Mobile

- leitura em coluna única;
- alternância entre source, edição e preview;
- botões grandes;
- autosave visível;
- nenhuma tabela larga obrigatória;
- recuperação do texto após perda de conexão.

## Critérios de aceite

- revisão completa utilizável pelo celular;
- troca entre celular e computador sem copiar arquivos;
- conflito entre duas abas não perde dados;
- hashes permanecem ocultos, mas consultáveis;
- nenhuma edição modifica o draft original.

---

# Fase 4 — Acesso remoto e operação segura

## Deployment inicial

- aplicação em uma máquina sempre ligada ou VPS;
- Docker Compose com `web` e `worker`;
- volume persistente;
- HTTPS;
- acesso preferencialmente protegido por Tailscale ou Cloudflare Access.

Não criar autenticação própria com senha se um proxy de identidade puder cuidar disso.

## Segurança

- credenciais do LLM somente no servidor;
- cookies seguros;
- proteção CSRF;
- limites de upload;
- validação UTF-8;
- nenhum path fornecido pelo navegador;
- logs sem chaves, prompts completos ou conteúdo sensível;
- permissões mínimas para integração com GitHub.

## Backups

Backup conjunto de:

- banco;
- workspace;
- configuração das novels.

Testar restauração, não apenas criação do backup.

## Critérios de aceite

- acesso pelo celular fora da máquina de desenvolvimento;
- reinício não perde working copies;
- backup pode ser restaurado em ambiente limpo.

---

# Fase 5 — Tradução iniciada pela web

## Formulário

A interface deve permitir:

- selecionar novel;
- informar capítulo e volume;
- enviar arquivo japonês ou escolher source existente;
- selecionar provider/model permitido;
- ajustar opções avançadas;
- iniciar tradução.

A maioria dos campos vem preenchida pela configuração da novel.

## Job persistente

Schema conceitual:

```text
job_id
job_type
status
run_id
novel
chapter
progress_current
progress_total
attempt
created_at
started_at
heartbeat_at
completed_at
error_type
cancel_requested
```

Estados:

```text
queued
running
succeeded
failed
interrupted
cancel_requested
cancelled
```

## Worker

O worker deve:

1. reservar atomicamente um job;
2. registrar lease e heartbeat;
3. executar o caso de uso `StartTranslation` existente;
4. atualizar progresso por segmento;
5. persistir o run imediatamente;
6. registrar falha segura;
7. liberar ou finalizar o job.

## Recuperação

Após reinício:

- jobs `queued` continuam disponíveis;
- jobs `running` com heartbeat expirado tornam-se `interrupted`;
- não reiniciar automaticamente chamadas ao modelo cuja conclusão seja desconhecida;
- oferecer ação explícita de retry;
- retry cria uma execução auditável.

## Interface de progresso

```text
Capítulo 32
Traduzindo segmento 2 de 4
Tentativa 1 de 3
Iniciado há 3 minutos
```

A tela pode usar polling com HTMX. WebSocket não é necessário inicialmente.

## Critérios de aceite

- tradução pode ser iniciada e acompanhada pelo celular;
- fechar o navegador não interrompe o job;
- reiniciar o servidor não apaga o estado;
- falhas aparecem sem expor segredos;
- o resultado aparece automaticamente como draft disponível para revisão.

---

# Fase 6 — Exportação e publicação

## Primeira entrega

Exportar o Markdown aprovado no servidor e permitir:

- download;
- visualização;
- cópia;
- gravação em um checkout configurado do `novels-site`.

## Entrega posterior

Integração com GitHub:

1. criar branch;
2. adicionar o Markdown;
3. criar commit;
4. abrir pull request;
5. apresentar o link na interface.

Preferir pull request a push direto em `main`.

## Proveniência da exportação

Registrar:

```text
run_id
artifact_kind
revision_id
content_hash
destination
exported_at
git_commit
pull_request_url
```

## Critérios de aceite

- somente revisão aprovada é exportada;
- publicação aponta para o hash exato;
- reexportação idêntica é idempotente;
- conteúdo diferente exige confirmação;
- falha no GitHub não altera a aprovação.

---

# Fase 7 — Dados editoriais e avaliação

## Objetivo

Medir o trabalho editorial entre o draft gerado e o texto aprovado, para
comparar modelos e prompts, atualizar a translation bible e, futuramente,
construir um revisor automático.

Esses dados formarão o conjunto de avaliação para:

- comparar modelos;
- modificar prompts;
- atualizar a translation bible;
- construir futuramente um revisor automático.

Não implementar RAG antes de identificar uma necessidade recorrente que a bible
não resolva.

## Princípios

- Métricas são uma **projeção derivada**, recalculável, nunca fonte de verdade.
  Nenhum artefato existente (run, draft, revisão, aprovação, exportação) muda.
- Entradas são fatos endereçados por hash: o `draft` do run e o artefato
  aprovado vigente. Os bytes são verificados antes do cálculo.
- Cada resultado registra `metrics_version`, `draft_hash`, `approved_hash` e
  `bible_hash`; mudar o algoritmo incrementa a versão.
- Calcular sob demanda a partir de um único índice de runs (lição da fase 2).
  Persistir cache só quando houver lentidão medida.
- Runs sem aprovação, corrompidos ou com artefato ilegível degradam
  individualmente como issues tipadas e não interrompem a agregação.
- Nenhuma chamada a LLM nesta fase: todas as métricas são determinísticas.

## Fonte dos dados

| Dado | Origem existente |
|---|---|
| draft | artefato `draft` do run (`RunRecord`) |
| texto aprovado | artefato aprovado vigente (ver regra abaixo) |
| cadeia de revisões | `RevisionRecord.parent` |
| modelo, provider, prompt | `RunRecord.model`, `provider`, `prompt_version`, `prompt_hash` |
| bible | `RunRecord.bible_hash`, `bible_version` |
| custo e duração | `RunCompletion` (`duration_seconds`, tokens) |
| tempo até aprovação | `RunRecord.timestamp` → `EditorialApproval.timestamp` |

A aprovação é por artefato, então um run pode ter mais de um artefato
aprovado ao mesmo tempo. O **artefato aprovado vigente** de um run é aquele
cuja última decisão é `approved=true` e cujo evento de aprovação é o mais
recente entre esses. Um run sem artefato nessas condições fica fora do
conjunto.

Vários runs do mesmo capítulo (modelos ou prompts diferentes) são registros
independentes. Isso é desejado para comparar modelos sobre o mesmo source.

Se o draft for aprovado sem revisão, as métricas de edição são zero; o
capítulo continua no conjunto, pois isso é um resultado legítimo do modelo.

## Entregas incrementais

### 7.1 Métricas de edição por capítulo

Caso de uso `ChapterEditMetrics` (camada de aplicação, entrada e resultado
tipados), com diff `difflib` entre draft e texto aprovado, após normalizar
linhas para `\n`:

- linhas adicionadas, removidas e alteradas;
- palavras alteradas e taxa de edição (`palavras alteradas / palavras do draft`);
- número de revisões até a aprovada;
- tempo entre tradução e aprovação;
- modelo, provider, `prompt_version` e `bible_version`.

Superfície: comando CLI `metrics chapter` com saída legível e `--json`.

### 7.2 Sinais da translation bible

Usando a bible do hash registrado no run:

- **aderência terminológica**: para cada termo da `terminology` cuja forma
  japonesa aparece no source, verificar se a tradução esperada aparece no draft
  e no aprovado;
- **nomes e aliases**: nomes de `characters` presentes no aprovado e ausentes
  ou grafados de outra forma no draft;
- **honoríficos**: contagem de sufixos (`-san`, `-kun`, `-sama`, `-chan`,
  `-senpai`, `-sensei`) no draft e no aprovado;
- **substituições recorrentes**: pares de palavras trocadas pelo revisor
  (`draft → aprovado`), extraídos do diff palavra a palavra.

Substituições que se repetem em três ou mais capítulos são listadas como
**candidatas a entrada na bible**. A sugestão é só informativa: a bible não é
alterada automaticamente.

### 7.3 Agregação e página web

- Agregação por novel, por modelo e por `prompt_version`: média e mediana da
  taxa de edição, aderência terminológica e tempo até aprovação.
- Página web somente leitura "Métricas", acessível a partir do dashboard e da
  página da novel, com tabela por capítulo e ligação para a revisão do capítulo.
- Hashes e IDs completos ficam apenas na superfície de detalhes técnicos.

### 7.4 Conjunto de avaliação exportável

Comando CLI `metrics export` que gera um JSONL, um registro por capítulo
aprovado, com: identidade, metadados do run, source, draft, aprovado,
métricas e hashes. Este arquivo é a base para comparar modelos e prompts fora
da aplicação e para o revisor automático futuro.

## Fora do escopo

- avaliação de qualidade por LLM (LLM-as-judge);
- métricas de referência (BLEU, COMET);
- alteração automática da bible;
- revisor automático;
- RAG ou embeddings.

## Critérios de aceite

- métricas de um capítulo são reproduzíveis: mesmos hashes e mesma
  `metrics_version` produzem o mesmo resultado;
- só o artefato aprovado vigente é usado; aprovação revogada tira o capítulo
  do conjunto;
- draft aprovado sem revisão produz edição zero e permanece no conjunto;
- artefato com hash divergente vira issue tipada e não interrompe a agregação;
- agregação lê o workspace uma única vez por requisição;
- nenhum artefato existente é escrito ou alterado;
- página de métricas funciona no celular;
- JSONL exportado tem um registro por capítulo aprovado, com hashes
  verificáveis.

## Testes

- unidade: diff com CRLF, texto idêntico, capítulo vazio, aderência
  terminológica com termo ausente no source, honoríficos;
- integração: múltiplos runs do mesmo capítulo, aprovação revogada, revisão
  aprovada sobre revisão, artefato corrompido;
- interface: página renderizada com e sem dados, verificada no celular.

---

# Fase 8 — Tradução em lote a partir do índice do Kakuyomu

## Objetivo

Enfileirar vários capítulos de uma novel de uma vez, descobrindo os episódios
pelo índice da obra no Kakuyomu, sem copiar IDs de episódio manualmente.

## Índice da obra

- A página pública `https://kakuyomu.jp/works/<work_id>` contém o índice
  completo no JSON `__NEXT_DATA__` (estado Apollo): `Work.tableOfContentsV2`
  → `TableOfContentsChapter.episodeUnions` → `Episode` (`id`, `title`,
  `publishedAt`). Uma única requisição por listagem.
- O `work_id` vem do `kakuyomu_episode_root` já registrado na novel.
- O número do capítulo vem do título `第N話`, após normalização NFKC (dígitos
  de largura total). A posição no índice não é usada: episódios especiais
  (`第？？話`) deslocariam a numeração.
- Episódios sem número são listados à parte e nunca entram no lote.
- Números duplicados no índice são um erro explícito, nunca uma escolha
  silenciosa.

## Lote

- Cada capítulo selecionado vira um job `episode` na fila existente; o worker
  continua processando um job por vez, o que limita as requisições ao
  Kakuyomu.
- Capítulos que já têm run ou job ativo são pulados e reportados.
- O lote é limitado (no máximo 20 capítulos por pedido).

## Entregas

1. Adapter do índice e caso de uso de listagem com estado por capítulo; CLI
   `kakuyomu episodes`.
2. Caso de uso de enfileiramento em lote; CLI `translate-batch`.
3. Página web de episódios com seleção por intervalo e progresso pela página
   de jobs.

## Critérios de aceite

- a listagem mostra número, título, data e estado (traduzido, na fila, novo);
- especiais e números duplicados são reportados, nunca enfileirados;
- reenfileirar o mesmo intervalo não cria jobs duplicados;
- falha ao baixar ou interpretar o índice é um erro orientador, sem jobs
  parciais.

---

# Fase 9 — Contexto do capítulo anterior

## Objetivo

Dar ao modelo o final do capítulo anterior em inglês, para manter tom, cena,
falante e fio narrativo entre capítulos. Hoje a continuidade existe só entre
segmentos do mesmo capítulo (`PREVIOUS_TRANSLATION_CONTEXT_CHARS`); como um
capítulo costuma caber em um segmento, quase toda tradução começa sem
continuidade alguma.

## Fonte do contexto

- O capítulo `N-1` da mesma novel, resolvido entre todos os runs da novel
  (ID e `run_aliases`, via `NovelRegistry.run_identities`).
- Ordem de preferência:
  1. artefato aprovado vigente (draft ou revisão aprovada);
  2. draft do run concluído mais recente, quando não houver aprovação.
- Run falho ou incompleto nunca é fonte.
- O artefato é verificado por hash antes do uso; hash divergente cancela o
  contexto (tradução segue sem ele) e é reportado, nunca usado em silêncio.
- Usa-se o final do texto, limitado a `PREVIOUS_TRANSLATION_CONTEXT_CHARS`,
  cortado em limite de parágrafo.
- Sem capítulo anterior disponível (capítulo 1, capítulos traduzidos fora da
  ferramenta), a tradução segue como hoje, sem contexto.

## Prompt

- O contexto entra apenas no primeiro segmento, com a mesma instrução de
  continuidade já usada entre segmentos ("continuity only; do not repeat it").
- Os segmentos seguintes mantêm a continuidade interna atual.
- `PROMPT_TEMPLATE_VERSION` passa para `v2`, para que as métricas da Fase 7
  comparem taxa de edição entre `v1` e `v2`.

## Proveniência

- O `run.json` registra a origem do contexto: `run_id`, tipo do artefato
  (draft, revisão), hash do artefato e hash do trecho usado; ou o motivo de
  ausência (`none`, `integrity`).
- `continuity_context_hash` do primeiro segmento passa a cobrir esse trecho.
- Runs antigos sem o campo continuam legíveis.

## Lote

- O worker processa um job por vez, em ordem de criação; no lote, o capítulo
  `N` encontra o draft de `N-1` já concluído.
- Se `N-1` falhar, `N` segue sem contexto e o run registra a ausência.
- O contexto é resolvido quando o job começa a executar, não ao enfileirar.

## Entregas

1. Caso de uso de resolução do contexto anterior (aprovado → draft), com
   verificação por hash e motivo de ausência tipado.
2. Integração em `StartTranslation`: contexto no primeiro segmento, prompt
   `v2` e proveniência no `run.json`.
3. Exibição da origem do contexto nos detalhes técnicos do capítulo na web.

## Critérios de aceite

- capítulo com anterior aprovado usa o texto aprovado; sem aprovação, usa o
  draft mais recente concluído;
- runs gravados sob alias contam como capítulo anterior;
- hash divergente ou ausência de anterior não falham a tradução e ficam
  registrados;
- o prompt renderizado e o manifesto são reproduzíveis a partir dos hashes
  gravados;
- lote `N..N+k` usa o draft de cada capítulo anterior do próprio lote;
- métricas agrupam `v1` e `v2` separadamente.

## Fora do escopo

- resumo do capítulo anterior ou da novel gerado por LLM. Só entra se as
  métricas do prompt `v2` e a revisão mostrarem erros recorrentes de contexto
  longo que a bible não resolve; mesmo então, começa por um resumo curto dos
  últimos capítulos, como artefato revisável e endereçado por hash;
- contexto de mais de um capítulo;
- RAG ou busca por trechos relevantes.

---

# Fase 10 — Revisor automático

## Objetivo

Apontar problemas prováveis no draft antes da revisão humana, para encurtar o
trabalho editorial sem tirar do revisor a decisão. O revisor automático sugere;
só o humano edita, revisa e aprova.

## Princípios

- Achados são **sugestões**, nunca edições: nenhum run, draft, revisão,
  aprovação ou exportação é alterado pelo revisor.
- Aplicar uma sugestão é uma edição comum na working copy, com
  `working_copy_id` e `version` otimista; congelar revisão e aprovar seguem
  como hoje.
- Todo achado aponta para o hash do artefato revisado. Achados localizados
  citam um trecho exato (offset, linha e texto); achados de capítulo (termo
  ausente, draft curto) não têm trecho e só podem ser dispensados. Achado cujo
  trecho não existe mais no texto atual é descartado como obsoleto, nunca
  reposicionado por aproximação.
- Começar por verificações determinísticas, baratas e reproduzíveis; LLM só
  entra depois de medir o que as regras não alcançam.
- A utilidade é medida contra as edições humanas reais (conjunto da Fase 7),
  não por impressão.

## Verificações determinísticas

Projeção derivada, recalculada a cada leitura a partir do artefato e da bible
snapshot do run (verificados por hash); nada é persistido.

- **Terminologia:** termo japonês da bible presente na fonte cuja forma
  esperada (`expected_form`) não aparece no draft, ou aparece uma variante
  conhecida.
- **Nomes:** nome ou alias de personagem da bible grafado fora da forma
  canônica.
- **Japonês remanescente:** kana ou kanji no texto em inglês fora de citações
  intencionais.
- **Omissão provável:** draft com menos de 1,5× o tamanho da fonte. Nos runs
  reais a razão fica entre 2,3× e 2,6×; a contagem de parágrafos não serve,
  porque o modelo junta e divide parágrafos livremente (59→118, 210→100).
- **Repetição:** trecho repetido literalmente em sequência (laço do modelo).
- **Estilo de itálico:** `*texto*` no draft; o novels-site usa `_texto_` em
  todos os capítulos publicados. Nos capítulos 29, 32 e 33, todas as 22
  ocorrências foram trocadas antes da publicação.
- **Substituições recorrentes:** pares `rascunho → aprovado` que o revisor
  humano aplicou em vários capítulos (`word_substitutions` da Fase 7), quando a
  forma rejeitada reaparece no draft.

Cada regra tem identificador e versão (`checks_version`), para que as métricas
comparem regras entre si.

## Revisor por LLM (opcional, posterior)

Só depois que as verificações determinísticas estiverem medidas.

- Entrada: fonte, draft, bible e o contexto do capítulo anterior já gravado no
  run.
- Saída estruturada (JSON): categoria, trecho citado do draft, explicação e
  sugestão. Achado sem citação exata no draft é descartado.
- O resultado é um artefato imutável e endereçado por hash em
  `runs/<run_id>/reviews/<review_id>.json`, com provedor, modelo, versão do
  prompt, hash do artefato revisado e hash do prompt renderizado.
- Executado como job na fila existente (`job_type = review`), nunca dentro da
  requisição web.

## Decisões do revisor humano

- Cada achado exibido pode ser aplicado (vira edição na working copy) ou
  dispensado.
- Decisões são eventos append-only em `editorial/review_decisions.jsonl`:
  run, hash do artefato, identificador da regra ou do review, trecho, decisão e
  timestamp. Nada é apagado.
- Achado dispensado não reaparece para o mesmo artefato e trecho.

## Avaliação

- Reprocessar os capítulos aprovados do conjunto da Fase 7: um achado é
  **confirmado** quando o revisor humano alterou aquele trecho entre draft e
  aprovado.
- Métricas por regra e por versão: precisão (achados confirmados / achados) e
  cobertura (trechos editados que algum achado apontou).
- Taxa de aplicação e de dispensa na web, por regra.
- Regra com precisão baixa é ajustada ou removida antes de ganhar destaque na
  interface.
- Edições feitas no novels-site depois da aprovação não aparecem para a
  avaliação: nos capítulos 29 e 32 elas eram a maior parte do trabalho.
  Precisão baixa pode ser cegueira da avaliação, não erro da regra; conferir
  contra o texto publicado antes de descartar uma regra.

## Interface

- Página do capítulo: painel de achados agrupados por categoria, com contagem
  no topo e o trecho destacado no texto.
- Aplicar e dispensar funcionam no celular, sem perder a working copy em
  conflito (`409` segue as regras da Fase 3).
- Lista da novel mostra quantos achados abertos cada capítulo tem.

## Entregas

1. Verificações determinísticas no domínio e caso de uso que lista achados de
   um artefato; CLI `review checks NOVEL CHAPTER`.
2. Avaliação das regras contra o conjunto aprovado; CLI `review evaluate NOVEL`
   com precisão e cobertura por regra.
3. Painel de achados na página do capítulo, com aplicar e dispensar e o log de
   decisões.
   Implementado: o painel carrega à parte e verifica a working copy salva (ou
   o draft); aplicar edita o editor e só o autosave grava; um trecho que não
   está mais no offset nem é único não é aplicado; dispensas valem para a
   mesma regra e o mesmo trecho no run.
4. Revisor por LLM como job, somente se a avaliação mostrar lacunas que as
   regras não cobrem.

## Critérios de aceite

- achados são reproduzíveis: mesmo artefato, bible e `checks_version` geram os
  mesmos achados;
- nenhum artefato existente é escrito ou alterado pelo revisor;
- aplicar uma sugestão passa pela working copy com controle de versão;
- achado obsoleto (trecho ausente) nunca é aplicado;
- precisão e cobertura de cada regra são calculadas sobre os capítulos
  aprovados reais antes de a regra aparecer na interface;
- a página do capítulo continua utilizável no celular com o painel aberto.

## Fora do escopo

- aplicar sugestões sem ação humana;
- alterar a bible automaticamente;
- métricas de referência (BLEU, COMET) e LLM-as-judge para notas globais;
- RAG ou embeddings.

---

# Estratégia de testes

## Unidade

- casos de uso;
- working copy e controle de versão;
- integridade;
- transições de jobs;
- resolução de novels/capítulos;
- aprovação e exportação.

## Integração

- API + SQLite;
- workspace real temporário;
- worker com provider fake;
- reinício e recuperação de job;
- migração dos runs atuais;
- exportação para repositório Git temporário.

## Interface

- fluxo completo no navegador;
- viewport de celular;
- autosave;
- conflito entre abas;
- perda e recuperação de conexão;
- tradução em background;
- revisão, aprovação e exportação.

## Quality gates

```text
pytest
ruff check
ruff format --check
pyright
```

Adicionar também migrações de banco a um teste em banco vazio.

---

# Fase 11 — Importação do texto publicado

## Motivação

Nos capítulos 29 e 32 a maior parte das edições humanas foi feita no
novels-site depois da aprovação: 16 e 18 trocas, contra 11 feitas na
ferramenta. Métricas, avaliação do revisor e futuras decisões (revisor por LLM,
RAG) medem só o artefato aprovado e por isso enxergam uma fração do trabalho
real. A fase traz o texto publicado de volta como revisão do run que o
exportou, sem mudar o fluxo de quem prefere editar no site.

## Princípios

- O texto publicado vira uma revisão imutável comum, com pai verificado; nada
  existente é reescrito.
- O run é o que tem aprovação atual para o capítulo, entre as identidades da
  novel (incluindo `run_aliases`); com mais de um, nada é escolhido em silêncio.
- Importar é idempotente: repetir não cria revisões duplicadas.
- A fonte publicada é somente leitura: nada é escrito no checkout nem no
  GitHub por esta fase.

## Resolução

Os dados reais desmentiram a ideia inicial de resolver pelo histórico de
exportação: os capítulos 27–33 foram publicados à mão (PRs #5–#7 do
novels-site) e o único evento de exportação aponta para um caminho antigo.
Para cada capítulo com run aprovado da novel:

1. o destino vem de `export_destination(novel, chapter, site_root)`;
2. com mais de um run aprovado no capítulo, vira issue pedindo que se revogue
   os demais; capítulos publicados sem run (1–26) nem entram na lista;
3. o pai é o artefato aprovado atual (draft ou revisão), verificado pelo hash
   da aprovação; falha de integridade vira issue do capítulo;
4. o corpo publicado é o arquivo sem o bloco de front matter gerado pela
   exportação, com finais de linha normalizados para `\n`.

## Decisão por capítulo

| Situação | Resultado |
| --- | --- |
| corpo igual ao artefato exportado | sem edições, nada é criado |
| revisão com o mesmo conteúdo e o mesmo pai já existe | já importado, nada é criado |
| corpo diferente | nova revisão, filha do artefato exportado |
| arquivo ausente ou front matter inválido | issue do capítulo |

A revisão importada recebe a nota `importado do novels-site` com o commit do
checkout (`git rev-parse HEAD`) quando disponível, e é aprovada: a publicação
já foi a decisão humana, e a aprovação passa a apontar para o texto que o
leitor vê. Nenhum evento de exportação é criado, porque o arquivo não saiu da
ferramenta. Uma working copy ativa não é tocada; a página avisa que existe
revisão mais nova.

## Efeito nas métricas e na avaliação

Métricas e `review evaluate` passam a comparar o draft com o texto publicado
sem mudança de código, porque leem o artefato aprovado. Ao fim da fase,
`review evaluate gariben` é repetido e o resultado registrado aqui: hoje a
regra `italic-style` mede 19% de precisão só por cegueira da avaliação, contra
22 de 22 confirmações no texto publicado.

## Interface

- CLI `site import NOVEL [--chapter N] [--dry-run]`: lista por capítulo o
  resultado da tabela acima e cria as revisões fora do `--dry-run`.
- Web, na página do capítulo com `NOVEL_TRANSLATOR_SITE_ROOT` definido (ou,
  após a entrega 4, com o token do GitHub): "Published text differs" com o
  diff contra o artefato exportado e o botão "Import as revision".

## Leitura pelo GitHub

O fluxo real de publicação é a web no k3s abrindo PR no novels-site: os
capítulos 35–44 saíram assim, e seus runs e aprovações existem só no volume
do k3s. Lá não há checkout do site, então o painel nunca aparece e a CLI
local não alcança esses runs. A entrega 4 lê o texto publicado do branch
padrão do repositório pelo GitHub.

- Porta `PublishedSource` na aplicação, com dois adaptadores: o checkout
  (comportamento atual: `export_destination` e `git rev-parse HEAD`) e o
  GitHub. O caso de uso recebe a fonte no lugar de `site_root`.
- O caminho no repositório é o mesmo da publicação (`directory` +
  `filename_template` do catálogo); vale só o branch padrão, ou seja, o que
  o leitor vê. Edições feitas no PR antes do merge voltam quando o PR é
  mergeado; PR aberto não é texto publicado.
- Cada execução resolve uma vez o commit do branch padrão e lê todos os
  arquivos nesse commit (não pelo nome do branch), para que conteúdo e nota
  `Imported from novels-site at <commit>` correspondam mesmo se houver push
  no meio.
- Seleção da fonte: checkout se `NOVEL_TRANSLATOR_SITE_ROOT` estiver
  definido; senão GitHub se houver `NOVEL_TRANSLATOR_GITHUB_TOKEN`; senão o
  painel não aparece e a CLI pede uma das duas.
- Somente `GET` na API; o token de publicação existente basta. Arquivo
  inexistente (404) é issue "Not published"; falha de rede, limite de taxa
  ou outra resposta HTTP degrada o painel para "unavailable" e vira issue na
  CLI, sem 500.
- Custo: o painel faz duas chamadas por abertura (commit do branch e
  arquivo), carregado sob demanda como hoje; a CLI faz uma por capítulo
  aprovado mais a do commit.

## Entregas

1. Caso de uso de importação com resolução pela aprovação atual,
   idempotência e issues; CLI com `--dry-run`. Implementado; numa cópia dos
   dados reais importou 27, 28, 29 e 32 (os mesmos capítulos editados após a
   aprovação na investigação), repetir não gravou nada, e `review evaluate`
   passou de 11 para 45 edições, com `italic-style` em 22/27 (81%) — os 5
   restantes são do capítulo 34, ainda não publicado.
2. Aviso, diff e importação na página do capítulo. Implementado: painel
   "Published text" carregado sob demanda quando o host tem checkout do site;
   mostra o diff aprovado × publicado e importa com um botão. Se a aprovação
   voltou para o pai depois de uma importação, o botão reaprova a revisão já
   importada, sem duplicar. Working copy ativa baseada em outro artefato
   recebe aviso e não é tocada. No k3s o painel só aparece se o pod tiver o
   checkout montado.
3. Importação dos capítulos reais, nova avaliação do revisor e registro dos
   números nesta fase. Feito em 2026-12-20 no workspace local, contra o
   novels-site em `3ada19e`: importados 27, 28, 29 e 32; 30, 31, 33 e 34
   inalterados; repetir não gravou nada (18 aprovações). `review evaluate
   gariben`: 4 runs aprovados avaliáveis, 45 edições (eram 11), cobertura
   87%; `italic-style` 22/27 confirmados (81%, eram 19%), 39 edições
   cobertas. Os capítulos 35–44, publicados pela web, têm runs só no volume
   do k3s e ficaram fora desta medição.
4. Leitura pelo GitHub, em três passos:
   1. porta `PublishedSource`, adaptadores de checkout e GitHub, CLI
      `site import` usando o GitHub sem `--site-root`; testes com
      `httpx.MockTransport` provando commit fixo, 404 como issue, falha HTTP
      degradada e nenhuma requisição além de `GET`. Implementado: dry-run
      real pelo GitHub no workspace local deu 27–33 inalterados e o 34 como
      "Not published" (não está no `main`);
   2. painel e importação na página do capítulo usando a fonte selecionada;
      deploy no k3s e verificação no celular. Código implementado e
      verificado localmente pelo GitHub (mobile; a nota da revisão importada
      traz o commit do `main`). Em produção desde o PR #40 (2026-12-20):
      painel conferido no celular, lendo pelo GitHub só com o token;
   3. importação dos capítulos 35–44 no k3s (painel ou `site import` dentro
      do pod), `review evaluate gariben` lá e registro dos números aqui.
      Feito: os 10 capítulos estão iguais ao aprovado (nenhuma edição no PR
      antes do merge), então nada foi importado e a avaliação no k3s não
      ganha dados do site; o 34 aparece como "Not published".

## Critérios de aceite

- repetir a importação não cria revisões nem aprovações novas;
- pelo GitHub, conteúdo e nota da revisão vêm do mesmo commit, e nenhuma
  requisição de escrita é feita;
- a revisão importada tem como pai exatamente o artefato exportado;
- capítulo sem run, arquivo ausente ou artefato corrompido degrada sozinho e
  aparece como issue;
- o checkout do novels-site não é escrito;
- CRLF e o front matter da exportação não geram revisão espúria.

## Fora do escopo

- capítulos publicados antes da ferramenta, sem run;
- sincronizar no sentido inverso ou observar o repositório automaticamente;
- importar edições de PRs ainda não mergeados;
- importar em lote pela web (o lote fica na CLI, inclusive dentro do pod).

# Fase 12 — Avaliação do revisor na web

## Motivação

A entrega 4 da Fase 10 (revisor por LLM) só se justifica se a avaliação
mostrar lacunas que as regras não cobrem. Hoje `review evaluate` roda só na
CLI, sobre o workspace local: 4 runs avaliáveis, cobertura de 87%. Os
capítulos 35–44 existem só no volume do k3s, e ao menos 36, 37, 41 e 44 foram
aprovados como revisão, com edição humana. Além disso a avaliação devolve só
contagens: não mostra quais edições nenhum achado apontou, que é exatamente o
que decide se um revisor por LLM ajudaria.

## Princípios

- A avaliação continua uma projeção derivada: reprocessa os runs aprovados,
  verifica hashes e não escreve nada no workspace (Fase 7).
- Mesma implementação na CLI e na web: o caso de uso `EvaluateReviewChecks`
  ganha os dados novos, e as duas interfaces só apresentam.
- Calcular sob demanda; cache somente se a lentidão for medida no k3s.
- Uma edição não coberta é um fato (trecho do draft → trecho aprovado), não
  um julgamento; a classificação delas é humana.

## Dados novos da avaliação

- **Edições não cobertas**: para cada run avaliado, as edições que nenhum
  achado apontou, com capítulo, trecho do draft e trecho aprovado, na mesma
  tokenização por espaços que a avaliação já usa para confirmar achados.
- **Dispensas por regra**: quantos achados foram dispensados na web, lidos de
  `editorial/review_decisions.jsonl` para os runs avaliados. Aplicações não
  têm registro próprio (passam pelo autosave) e ficam fora.
- Issues por run continuam degradando sozinhas, como hoje.

## Interface

- Página de métricas da novel ganha a seção "Reviewer evaluation", carregada
  sob demanda (`hx-trigger="load"`), como o painel de achados:
  - resumo: `checks_version`, runs avaliados, edições e cobertura;
  - tabela por regra: achados, confirmados, precisão, edições cobertas e
    dispensas;
  - edições não cobertas, agrupadas por capítulo, recolhidas por padrão
    (`details`), com antes → depois;
  - issues por run, como na CLI.
- Funciona no celular: tabela com rolagem própria, sem rolagem horizontal da
  página.
- CLI `review evaluate NOVEL --uncovered` lista as edições não cobertas.

## Decisão sobre o revisor por LLM

Com a avaliação de produção em mãos:

1. registrar aqui os números do k3s (runs, edições, cobertura, precisão por
   regra);
2. classificar manualmente as edições não cobertas em categorias
   (sentido/erro de tradução, estilo, nome/termo, pontuação, outros);
3. se uma categoria fora do alcance de regras determinísticas (sentido,
   naturalidade) concentrar parte relevante das edições, a entrega 4 da
   Fase 10 é detalhada e priorizada; se as lacunas forem expressáveis como
   regra, criar ou ajustar regras primeiro.

## Entregas

1. Edições não cobertas e dispensas no resultado do caso de uso; CLI
   `--uncovered`; testes com edições cobertas e não cobertas e com dispensas
   de outra regra e de outro run. Implementado: no workspace local, 45
   edições, 39 cobertas e 6 não cobertas (negrito do título no 29, "IN" →
   "in" e "which" → "that" no 32, reticências e "that" → "your" no 33).
2. Seção "Reviewer evaluation" na página de métricas, verificada no celular;
   deploy no k3s e tempo de resposta medido lá. Implementado e verificado
   localmente (mobile sem rolagem horizontal; mesmos números da CLI;
   ~0,7 s para 4 runs avaliáveis e 4 com issue). Em produção desde o PR #42:
   ~1,5 s para 14 runs no celular.
3. Avaliação de produção registrada, classificação das edições não cobertas e
   a decisão sobre o revisor por LLM escrita nesta fase. Feito; ver abaixo.

## Resultado da avaliação de produção (2026-12-20)

`checks v2` no k3s: 14 runs aprovados avaliáveis (4 legados com falha de
integridade do draft), 42 edições, cobertura 21%. Por regra: `italic-style`
5/56 confirmados (9%), 9 edições cobertas; `name-order` 0/1.

A precisão de `italic-style` caiu de 81% (local) para 9% por um motivo de
processo, não de regra: os capítulos 27–33 foram publicados à mão, com o
itálico convertido para `_` no site; os 35–44 saíram pela web, que até o PR
#40 não tinha o painel de achados, e mantiveram `*` (só o 38 usa `_`). O
site renderiza os dois. A convenção do itálico precisa ser decidida antes de
a regra valer como sinal.

Classificação manual das 33 edições não cobertas:

| Categoria | Edições | Capítulos | Alcance |
| --- | --- | --- | --- |
| Itálico de pensamento interno ausente | 9 | 38, 44 | a bible já pede; decidir o que é pensamento exige leitura |
| Nome e tratamento (`Otou-san`/`Okaa-san` → stepfather/mother; `he` → Tsutomu) | 9 | 41, 37 | 7 cobríveis com o termo 義父 na bible (`term-missing`); 2 de clareza |
| Sentido (`they` → `she`, perspectiva) | 6 | 38, 41, 33 | fora de regras; 4 são o mesmo erro de gênero no 38 |
| Nota do tradutor inserida | 4 | 36, 41 | acréscimo editorial, não erro do draft |
| Estilo e naturalidade | 3 | 37 | fora de regras |
| Pontuação e caixa | 2 | 33, 38 | parcial |

## Decisão sobre o revisor por LLM

Não priorizar agora. Das 33 edições, 11 (33%) estão fora do alcance de
regras (sentido, estilo, clareza), concentradas em três capítulos, e 4 delas
são um único erro de gênero que a bible pode prevenir no prompt. O restante
se resolve na bible ou em convenção:

1. bible: gênero dos personagens principais e o termo 義父 → stepfather, com
   a regra de tratamento correspondente. Feito na versão `chapters-01-44`,
   que também pede itálico com `_`. Vale só para traduções novas: cada run
   guarda o snapshot da bible com que foi gerado. Em produção a bible é a
   cópia do volume (`/data/config/`), atualizada à parte;
2. convenção de itálico: decidido `_` (2026-12-20). A regra `italic-style`
   continua; sua precisão só vale como sinal nos capítulos revisados com o
   painel em uso, e a bible passa a pedir `_` para que o draft já saia na
   convenção;
3. reavaliar depois do próximo lote de capítulos revisados com o painel de
   achados em uso. Se sentido e estilo continuarem acima de 25% das edições
   não cobertas com a bible atualizada, a entrega 4 da Fase 10 é detalhada.

## Critérios de aceite

- CLI e web mostram os mesmos números para o mesmo workspace;
- toda edição do run avaliado é coberta ou listada como não coberta, nunca
  as duas;
- nenhuma escrita no workspace durante a avaliação;
- run corrompido ou ilegível aparece como issue sem derrubar a página;
- a seção é utilizável no celular.

## Fora do escopo

- o revisor por LLM em si (decidido na entrega 3);
- classificação automática das edições não cobertas;
- registrar aplicações de achados como eventos;
- comparar versões de regras (`checks_version`) entre si.

# Ordem recomendada das entregas

1. Workflow editorial e migração — issue #22.
2. Extração da camada de aplicação.
3. Catálogo de novels e resolução por capítulo.
4. Web MVP para revisão.
5. Deployment privado, autenticação e backups.
6. Jobs persistentes e tradução pela web.
7. Exportação/publicação via GitHub.
8. Métricas editoriais e avaliações.
9. Tradução em lote pelo índice do Kakuyomu.
10. Contexto do capítulo anterior.
11. Revisor automático.
12. Importação do texto publicado.
13. Avaliação do revisor na web e decisão sobre o revisor por LLM.
14. RAG somente se os dados demonstrarem necessidade.

# Definição de sucesso

O projeto alcança a nova etapa quando for possível, pelo celular:

```text
abrir a aplicação
→ enviar ou selecionar o capítulo japonês
→ iniciar tradução
→ fechar o navegador
→ voltar mais tarde
→ revisar com autosave
→ criar e aprovar uma revisão
→ exportar ou abrir PR no novels-site
```

sem copiar run IDs, hashes ou paths e sem perder a proveniência técnica.

# Discovery — importação de pesquisa externa

A descoberta é uma etapa anterior ao cadastro de novas novels. A aplicação
não executa a pesquisa nem armazena capítulos nessa interface. Recebe um
catálogo JSON versionado, com evidência, estado da publicação, maior tradução
conhecida, avaliação da lacuna, edição e classificação.

- Importação atômica de lotes, com IDs estáveis, merge sem perda de registros,
  rejeição de conflitos e persistência privada no workspace.
- Interface responsiva, busca, filtros, paginação e exportação CSV/JSON.
- Pré-cadastro no formulário existente, com título, fonte WN compatível e
  bible inicial válida. O botão apenas prepara; a confirmação de cadastro
  continua separada do enfileiramento e da publicação.
- Revalidar a versão selecionada e a identidade da fonte no cadastro; não
  criar registros duplicados a partir de uma mesma candidata.

Aceite: importar o mesmo lote duas vezes sem duplicá-lo; reter registros de
lotes anteriores; rejeitar lote inválido sem alterar o existente; mostrar e
exportar os dados com distinção entre lacuna aparente e verificada; preparar
Kakuyomu e Syosetu sem escrita no catálogo até a confirmação explícita.
Não expor dados de leitura ou criar endpoint de sincronização pública.
