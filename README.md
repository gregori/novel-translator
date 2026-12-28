# Novel Translator

CLI local e auditável para traduzir capítulos de web novels do japonês para o inglês. A aplicação mantém runs imutáveis, registra aprovações append-only e exporta Markdown sem publicação automática.

## Instalação

```powershell
uv sync --extra dev
```

## Configuração do provider

O MVP usa o SDK oficial da OpenAI para acessar o endpoint OpenAI-compatible do provider suportado, `opencode-go`. A CLI carrega automaticamente o arquivo `.env` do diretório atual, sem sobrescrever variáveis já exportadas pelo sistema. Copie `.env.example` para `.env` e preencha os valores:

```powershell
Copy-Item .env.example .env
# Edite .env e defina a URL, o modelo e a chave.
```

| Variável | Obrigatória | Finalidade |
|---|---:|---|
| `NOVEL_TRANSLATOR_BASE_URL` | Sim | URL-base do endpoint OpenAI-compatible, incluindo o prefixo necessário, como `/v1`. |
| `NOVEL_TRANSLATOR_MODEL` | Não | Substitui o modelo padrão da novel selecionada. |
| `NOVEL_TRANSLATOR_API_KEY` | Sim | Chave de API enviada como Bearer token; nunca a grave em YAML, commits ou artefatos de run. |

Também é possível informar os mesmos valores diretamente como `--base-url`, `--model` e `--api-key`. `--provider opencode-go` seleciona explicitamente o adapter suportado; outros valores são rejeitados antes da criação do run.

Variáveis já definidas no PowerShell ou no gerenciador de segredos do sistema têm precedência sobre `.env`.

## Catálogo de novels

O arquivo `novels.yaml` registra cada novel, sua translation bible, diretório
de sources, destino de exportação e padrões de provider, modelo e volume.
Paths são resolvidos em relação ao próprio arquivo. `run_aliases` associa
identificadores históricos sem alterar os metadados imutáveis dos runs.
Segredos continuam exclusivamente no ambiente.

O `export.directory` é o caminho do conteúdo **dentro do checkout local do
repositório de publicação** (por exemplo, `src/content/novels/gariben`); paths
absolutos ou com `..` são rejeitados. A localização do checkout não fica no
catálogo versionado: `export` exige `--site-root CAMINHO` (ou a variável
`NOVEL_TRANSLATOR_SITE_ROOT`), que deve apontar para um diretório existente —
nenhuma árvore externa é criada silenciosamente.

`kakuyomu_episode_root` registra a raiz de episódios da obra no Kakuyomu, no
formato `https://kakuyomu.jp/works/<work_id>/episodes`; outros hosts ou
formatos são rejeitados na carga do catálogo. Com essa raiz registrada, basta
informar o identificador numérico do episódio:

```powershell
novel-translator translate --novel gariben --chapter 34 --episode 16818093089356093553
```

`--episode` compõe a URL a partir do catálogo e dispensa colar o endereço
completo. Ele é mutuamente exclusivo com `--source`, e o identificador precisa
ser numérico.

## Fontes Syosetu (Narou)

Para uma web novel serializada em `ncode.syosetu.com`, registre a URL da
obra em `syosetu_episode_root` (por exemplo,
`https://ncode.syosetu.com/n1234ab/`) ou use a opção
`novel register --syosetu-work`. O formulário de cadastro e as configurações
da novel na web também aceitam essa URL. Configure somente uma plataforma
por novel.

A CLI aceita `--source https://ncode.syosetu.com/n1234ab/5/` ou,
com a raiz cadastrada, `--episode 5`. Na web, selecione a fonte episódio
e informe o número do episódio da obra. O número editorial do capítulo
continua sendo uma escolha explícita e pode diferir do número do episódio.

A ingestão inclui apenas o título e o corpo da história, sem os comentários
iniciais/finais do autor. Não segue redirecionamentos e rejeita páginas sem
episódio. A seleção em lote pelo índice continua exclusiva do Kakuyomu.

## Uso

```powershell
novel-translator novels
novel-translator chapters gariben
novel-translator translate --novel gariben --chapter 29
novel-translator inspect --novel gariben --chapter 29
novel-translator approve --novel gariben --chapter 29
novel-translator export --novel gariben --chapter 29 --site-root ../novels-site
```

`translate` não exige escolher entre runs existentes: uma nova tradução usa
apenas o source configurado e cria um run novo. `--source` explícito ignora
qualquer ambiguidade do source configurado. Quando um capítulo possui vários
runs válidos, `chapters` mostra escolhas ordinais e os comandos editoriais
(`inspect`, `approve`, `export`, `revise` etc.) exigem `--run-choice N`. O
fluxo normal não exibe IDs completos. `RUN_ID`, `--source`, `--bible`,
`--provider`, `--model` e `--destination` continuam disponíveis para operação
técnica ou overrides sobre a novel registrada.

Entradas do workspace que não podem ser listadas são reportadas
individualmente em `novels` e `chapters` com o motivo: `foreign` (nome fora do
padrão), `incomplete` (run sem `run.json`), `corrupt` (metadados inválidos),
`orphan` (run de novel não registrada em nenhuma chave/alias do catálogo) e
`editorial` (run íntegro cujas revisões/aprovações/exportações não puderam ser
lidas — o run continua listado com seu estado persistido). O estado
"exportado" é um fato histórico: revogações posteriores não o desfazem.

`--volume` é opcional. Quando informado, deve ser inteiro positivo; ele é salvo no `run.json` e incluído como `volume` no front matter do Markdown exportado.

`--source` aceita um arquivo UTF-8 ou a URL de um episódio do Kakuyomu ou Syosetu. Para URLs, somente o título do episódio (`.widget-episodeTitle`) e o corpo (`.js-episode-body`) são enviados ao modelo; navegação, rodapé e demais elementos da página são descartados.

O export usa o título do episódio detectado no draft. Use `--title "Título"` somente para substituí-lo explicitamente. O front matter inclui `publishDate` com a data da exportação; use `--publish-date YYYY-MM-DD` para informar a data original do capítulo. O `draft.md` permanece o texto cru da tradução; o front matter é criado apenas no arquivo exportado.

Durante a tradução, a CLI informa o segmento e a tentativa em andamento. Por padrão, um capítulo de até 60.000 caracteres é enviado em uma única chamada. Capítulos maiores são divididos por parágrafos; cada segmento posterior recebe os últimos 12.000 caracteres da tradução anterior somente como contexto de continuidade. Ajuste o limite com `--segment-limit CARACTERES`. Cada chamada ao provedor tem um prazo total de 90 segundos por padrão; ajuste-o com `--request-timeout SEGUNDOS`.

## Interface web de revisão

A Fase 3 adiciona uma sala de revisão web responsiva. A tradução ainda é
iniciada pela CLI; dashboard, busca, leitura, working copy, preview, diff,
revisões, aprovação, revogação e exportação ficam disponíveis no navegador.

```powershell
novel-translator-web
```

Por padrão, o servidor escuta apenas em `127.0.0.1:8000`, usa `novels.yaml`,
o workspace `.novel-translator` e o banco SQLite
`.novel-translator/working-copies.sqlite`. As migrações Alembic são aplicadas
na inicialização. As opções operacionais podem ser definidas no ambiente:

| Variável | Padrão | Finalidade |
|---|---|---|
| `NOVEL_TRANSLATOR_CATALOG` | `novels.yaml` | Catálogo versionado de novels. |
| `NOVEL_TRANSLATOR_WORKSPACE` | `.novel-translator` | Workspace compartilhado com a CLI. |
| `NOVEL_TRANSLATOR_DATABASE` | SQLite dentro do workspace | Banco das working copies mutáveis. |
| `NOVEL_TRANSLATOR_WEB_HOST` | `127.0.0.1` | Interface de rede do servidor. |
| `NOVEL_TRANSLATOR_WEB_PORT` | `8000` | Porta HTTP local. |
| `NOVEL_TRANSLATOR_SITE_ROOT` | não definido | Checkout externo necessário para exportar. |

Cada salvamento envia a identidade e a versão da working copy aberta. Se outra
aba tiver salvo primeiro, o autosave é suspenso e o servidor mostra as duas
versões; nenhuma versão é adotada até a escolha explícita do revisor. Uma aba
antiga também não pode gravar sobre uma working copy recriada. O backup local
é isolado por working copy e removido após descarte ou criação de revisão.
Criar uma revisão congela o conteúdo e seu parent exato; o `draft.md` original
nunca é modificado. Timestamps técnicos são exibidos explicitamente em UTC.


## Cadastro de uma obra no site

Com `NOVEL_TRANSLATOR_GITHUB_TOKEN` configurado, a tela de progresso verifica o cadastro da obra no Forgotten Translations. Se faltar, confirme os dados editoriais em **Register this title on Forgotten Translations**. Você pode enviar uma capa PNG ou JPEG ou usar a capa provisória. A mesma ação fica disponível em **Site registration**, na página da obra.

O PR cadastra a obra no diretório `src/content/titles/<slug>/` configurado para exportação. Ele inclui `index.md` e a capa no mesmo commit. Enquanto estiver aberto, o app mostra seu link ao iniciar outros capítulos. A obra entra no índice depois do merge e do deploy do site. A tradução segue em segundo plano durante o cadastro.

## Tradução em lote pelo Kakuyomu

Para novels com `kakuyomu_episode_root`, a aplicação lê o índice da obra e numera os capítulos pelo título `第N話`; episódios especiais sem número nunca entram no lote.

```powershell
novel-translator kakuyomu episodes gariben
novel-translator translate-batch --novel gariben --from 35 --to 40
novel-translator-worker
```

Na web, a página **Kakuyomu episodes** da novel lista o índice e enfileira um intervalo. `translate-batch` enfileira um job por capítulo novo (até 20 por pedido) e pula capítulos já traduzidos ou na fila; o worker processa a fila um capítulo por vez.

## Revisão editorial

Nunca edite `draft.md` diretamente: ele é a saída imutável do modelo e seu hash é validado antes de aprovar ou exportar. Para editar um capítulo, crie uma revisão completa e imutável:

```powershell
novel-translator revise --novel gariben --chapter 29 --input reviewed.md --note "Correções editoriais"
novel-translator revise --novel gariben --chapter 29 --input reviewed-v2.md --parent REVISION_ID
novel-translator diff --novel gariben --chapter 29 --revision REVISION_ID
novel-translator approve --novel gariben --chapter 29 --revision REVISION_ID
novel-translator export --novel gariben --chapter 29 --revision REVISION_ID
```

A primeira revisão referencia o draft gerado. Revisões posteriores exigem `--parent`; o sistema nunca escolhe a revisão mais recente automaticamente. Aprovações e exportações são vinculadas ao hash exato do artefato selecionado.

Para capítulos legados cujo `draft.md` foi editado antes desse fluxo, crie explicitamente um snapshot publicado:

```powershell
novel-translator migrate-legacy-draft RUN_ID --as-published --note "Published chapter 27"
```

Quando o hash de `draft.md` divergir de `draft.sha256`, o conteúdo gerado original é marcado como indisponível. O sistema não o reconstrói e diffs históricos contra ele não podem ser calculados. Execute a migração uma vez para cada run publicado dos capítulos 27–31 listado na issue #22.

## Texto publicado de volta

Edições feitas direto no novels-site depois da aprovação voltam como revisão aprovada do run. A fonte é o checkout local (`--site-root`) ou, sem ele, o branch padrão no GitHub com `NOVEL_TRANSLATOR_GITHUB_TOKEN`:

```bash
novel-translator site import gariben --site-root ../novels-site --dry-run
```

Sem `--dry-run`, cada capítulo cujo texto publicado difere do artefato aprovado vira uma revisão filha dele, já aprovada. Repetir não cria nada; o checkout do site não é alterado.

Na web, com checkout do site ou token do GitHub configurado, a página do capítulo mostra o diff entre o artefato aprovado e o texto publicado, com o botão "Import as revision".

## Verificações automáticas

Antes da revisão humana, `review checks` aponta problemas prováveis no draft gerado: termo da bible ausente, nome em ordem invertida, japonês remanescente, itálico com `*` (o site usa `_`), parágrafo repetido, draft curto demais e substituições que o revisor já fez em pelo menos três outros capítulos. Os achados são sugestões; nada é alterado.

```powershell
novel-translator review checks --novel gariben --chapter 35
```

Na web, a página do capítulo mostra os achados da working copy salva (ou do draft). "Apply" altera o editor e o autosave grava; "Dismiss" registra a decisão em `editorial/review_decisions.jsonl` e oculta o achado.

`review evaluate NOVEL` repete as verificações nos capítulos aprovados e mostra, por regra, a precisão (achados confirmados por edições humanas) e a cobertura das edições. Cada capítulo é avaliado só com o histórico dos outros. Com `--uncovered`, lista as edições que nenhum achado apontou; dispensas feitas na web aparecem por regra.

## Métricas editoriais

Mede o trabalho editorial entre o draft gerado e o artefato aprovado vigente (linhas, palavras, taxa de edição, revisões e tempo até a aprovação), sem alterar o workspace:

```powershell
novel-translator metrics chapter --novel gariben --chapter 29
novel-translator metrics chapter --novel gariben --chapter 29 --json
novel-translator metrics candidates gariben --min-chapters 3
novel-translator metrics export gariben --output gariben-eval.jsonl
```

`metrics chapter` também mostra sinais da translation bible do run: aderência terminológica (termos presentes no source, com a forma esperada antes de qualquer explicação entre parênteses), contagem de nomes e aliases, honoríficos e substituições curtas feitas na revisão. `metrics candidates` lista substituições repetidas em vários capítulos aprovados como candidatas a entrada na bible; a bible nunca é alterada automaticamente.

Na web, a página **Metrics** de cada novel (link no dashboard e na página da novel) resume a taxa de edição, a aderência terminológica e o tempo até a aprovação por modelo e versão de prompt, com uma tabela por capítulo.

`metrics export` grava um JSONL com um registro por run aprovado (source, draft, texto aprovado, métricas e hashes verificáveis), base para comparar modelos e prompts fora da aplicação; um arquivo existente só é substituído com `--overwrite`.

Runs sem draft gerado íntegro (legados migrados) não têm métricas.

## Proveniência dos prompts

Runs novos usam `schema_version: 2`. Runs antigos, sem esse campo, continuam
legíveis e preservam o significado legado de `prompt_hash`.

No schema v2, os hashes SHA-256 usam os bytes UTF-8 exatos:

- `source_hash`: source normalizado completo salvo em `source.txt`;
- `bible_hash`: JSON emitido pelo Pydantic para a translation bible validada;
- `prompt_template_hash`: template estático identificado por `prompt_template_version`;
- `context_hash`: contexto renderizado da translation bible;
- `source_segment_hash`: source exato do segmento;
- `continuity_context_hash`: bloco de continuidade exato, incluindo a instrução;
- `rendered_prompt_hash`: prompt completo enviado ao gateway;
- `prompt_hash`: digest da lista JSON compacta e ordenada de `rendered_prompt_hash`.

`prompt_version` é mantido como alias de compatibilidade de
`prompt_template_version`. No primeiro segmento, o contexto de continuidade é a
string vazia.

`segment_manifest` preserva a ordem e `gateway_calls` registra cada tentativa com
seu `rendered_prompt_hash`. O `run.json` armazena apenas hashes e metadados nesse
manifesto, sem duplicar conteúdo sensível.

## Arquitetura da aplicação

A CLI e a web são adaptadores de entrada. Os fluxos reutilizáveis ficam em
`novel_translator.application` e recebem/retornam tipos Python, sem dependência
de Typer, FastAPI ou HTML. Regras puras ficam em `novel_translator.domain`;
workspace, banco SQLite, providers e leitura de fontes ficam em
`novel_translator.infrastructure`.

Os casos de uso incluem catálogo e resolução amigável, tradução, inspeção,
working copies com optimistic locking, criação de revisões imutáveis, diff,
aprovação, revogação e exportação. O adaptador web usa FastAPI, Jinja2 e HTMX;
regras editoriais não ficam nas rotas HTTP.

## Desenvolvimento

```powershell
uv run pytest
uv run ruff check src tests
uv run ruff format --check src tests
uv run pyright
```

Esses mesmos comandos rodam no CI em todo pull request. O escopo de lint e
formatação inclui somente o código Python de produção e testes (`src` e `tests`),
não os blocos de exemplo da documentação.

## Discovery — candidatas a novas traduções

A aba **Discovery** recebe lotes JSON de pesquisa externa. Ela não consulta
Novel Updates nem baixa capítulos, não modifica o catálogo de novels durante
a importação e não inicia jobs. Os dados ficam em
`<workspace>/discovery/catalog.json`, protegidos pelo mesmo acesso da
interface web. O arquivo de resultados não pertence ao repositório Git.

Use **Import discovery** para importar o JSON que o agente de descoberta
preparou. O lote é validado integralmente antes de alterar o estado, e os
registros são conciliados por `candidate_id`; os anteriores são preservados.
Lotes cronologicamente antigos, conflitos de identidade (incluindo a URL
canônica da mesma obra) e URLs inválidas são rejeitados. Uma reimportação
idêntica não cria duplicatas. O tamanho máximo de upload é 5 MB, e o catálogo
aceita até 5.000 registros.

Use filtros por decisão/prioridade ou texto. **Export CSV (filtered)** produz
CSV UTF-8 com BOM para Excel; **Export JSON (all)** exporta o catálogo completo
no mesmo contrato versionado.

**Prepare new novel** abre o formulário de registro existente, sem gravar
nada. Preenche o identificador, título, uma das URLs de origem suportadas e
uma bible YAML válida com regras gerais. Personagens e termos não
confirmados ficam vazios; o revisor deve completá-los, selecionar o modelo,
conferir a edição, a fonte e as permissões. Só **Register novel** grava o
cadastro, e a tradução continua sendo uma etapa posterior. Obras excluídas,
licenciadas, sem fonte WN compatível ou já cadastradas não oferecem o botão.
O sistema não determina direitos de tradução/publicação; cabe verificar
permissões antes de usar a obra.

### Contrato de importação (v1)

JSON de exemplo com dados fictícios:

```json
{
  "schema_version": 1,
  "generated_at": "2026-12-27T12:00:00Z",
  "candidates": [
    {
      "candidate_id": "example-story",
      "title": "Example Story",
      "original_title": "架空の物語",
      "author": "Example Author",
      "list_status": "on_hold",
      "edition": "web_novel",
      "work_url": "https://kakuyomu.jp/works/1234567890123456789",
      "original_status": "complete",
      "original_episodes": 79,
      "original_main_chapters": 76,
      "latest_translation": "c10 (indexed)",
      "latest_translation_date": "2025-01-01",
      "gap_status": "apparent",
      "estimated_gap": 66,
      "rights_status": "unknown",
      "decision": "candidate",
      "priority": "high",
      "synopsis": "Brief, spoiler-free summary.",
      "notes": "Chapter alignment and rights still need checking.",
      "checked_at": "2026-12-27",
      "evidence": [
        {
          "label": "Japanese original",
          "url": "https://kakuyomu.jp/works/1234567890123456789"
        }
      ]
    }
  ]
}
```

- `candidate_id`: identidade estável, minúsculas ASCII, números e hífens.
  Preserve-a em atualizações, mesmo quando o título mudar.
- `generated_at`: ISO 8601, com fuso explícito. `checked_at`: data da
  consulta. Use `null` para campos desconhecidos; não invente datas ou
  números.
- `list_status`: `on_hold`, `reading`, `other`; `edition`:
  `web_novel`, `light_novel`, `unknown`.
- `work_url`: apenas a raiz canônica pública de Kakuyomu ou Syosetu da
  mesma edição analisada. Para outra plataforma, LN, ou identidade não
  confirmada, use `null` e inclua links das evidências.
- `original_status`: `ongoing`, `complete`, `hiatus`, `unknown`.
  Diferencie episódios totais de capítulos principais; nunca subtraia
  automaticamente números de capítulos/partes/volumes não alinhados.
- `gap_status`: `apparent`, `verified`, `none`, `unknown`.
  Só preencha `estimated_gap` quando houver comparação defensável de
  capítulos principais. `none` significa sem lacuna relevante; quantia
  exata pode ser desconhecida. Uma lacuna verificada exige quantidade
  e evidência. Uma tradução completa atrás de pagamento não é lacuna.
- `rights_status`: `unknown`, `licensed`, `permission_verified`.
  Não presuma autorização a partir de acesso público.
- `decision`: `candidate`, `recheck`, `excluded`;
  `priority`: `high`, `medium`, `low`.
- `evidence`: lista de links HTTPS com rótulos, sem texto de capítulos,
  cookies, chaves ou credenciais.

O schema de código é `novel_translator.domain.discovery.DiscoveryCatalog`.
Por enquanto, o transporte é arquivo JSON enviado manualmente; uma futura
sincronização autenticada pode utilizar o mesmo contrato, sem dar ao agente
acesso à fila nem à publicação.
