# Aurimetrics

Portal de automação de relatórios: a empresa envia a planilha e recebe um
dashboard completo em segundos — indicadores, gráficos e tabela de detalhes —
sem montar gráfico na mão e sem depender de fórmula quebrada.

Pensado para empresas de todos os tamanhos, com modelos de relatório por área
de atuação. A arquitetura separa frontend, backend e cálculo, para crescer
por módulos sem reconstruir a base.

![Python](https://img.shields.io/badge/Python-3776AB?style=for-the-badge&logo=python&logoColor=white)
![Flask](https://img.shields.io/badge/Flask-000000?style=for-the-badge&logo=flask&logoColor=white)
![Pandas](https://img.shields.io/badge/Pandas-150458?style=for-the-badge&logo=pandas&logoColor=white)
![JavaScript](https://img.shields.io/badge/JavaScript-F7DF1E?style=for-the-badge&logo=javascript&logoColor=black)
![Docker](https://img.shields.io/badge/Docker-2496ED?style=for-the-badge&logo=docker&logoColor=white)

## Funcionalidades

- Upload de planilha Excel (.xlsx) ou CSV, com arrastar e soltar
- Reconhecimento tolerante das colunas: aceita acento, caixa alta e sinônimos
  comuns ("valor total", "data da venda", "vendedora"...)
- Valores no formato brasileiro (1.234,56) e datas dd/mm/aaaa
- Dashboard com KPIs, gráficos e tabela — somente com os dados reais da
  planilha enviada, sem número fictício misturado
- Planilha de exemplo embutida para cada modelo, para testar sem ter arquivo em mãos
- **Relatório em PDF** pronto para reunião: cabeçalho, indicadores, gráficos
  de barras com os agrupamentos e tabela de detalhes, gerado no servidor
  a partir do resultado da tela (botão "Baixar relatório em PDF")
- Mensagens de erro claras em português quando falta coluna ou o arquivo
  está inválido
- **Conta por empresa (multi-tenant)**: cadastro com nome da empresa,
  usuário e senha; cada empresa enxerga somente os próprios relatórios
- **Histórico salvo**: cada dashboard gerado fica guardado para reabrir
  depois (a planilha original não é armazenada, só o resultado calculado)
- **Comparação de períodos**: mês mais recente da planilha contra o mês
  anterior, com variação percentual e seta de subiu/caiu
- **Alertas automáticos**: produtos zerados ou abaixo do estoque mínimo,
  contas vencidas e vencendo em 7 dias, prazos vencidos e chegando,
  além de sinais de saúde como despesas maiores que receitas
- **Equipe com papéis**: o dono convida funcionários por e-mail —
  **dono** gerencia tudo, **membro** gera dashboards e exporta,
  **leitor** só consulta e exporta. Dono pode alterar papel e remover
  (o acesso cai na hora); a empresa nunca fica sem dono
- **Recuperação de senha por e-mail**: link de uso único válido por
  1 hora, resposta sempre igual exista o e-mail ou não, sessões
  antigas encerradas ao trocar a senha
- **Verificação em duas etapas para o dono**: código de aplicativo
  autenticador (padrão TOTP, sem custo) além da senha, com códigos
  de recuperação de uso único para quando perder o celular; ativar
  ou desativar encerra as sessões de outros aparelhos
- **Sessão que expira por inatividade**: depois de 60 minutos sem
  uso (ajustável), pede login de novo, mesmo dentro do prazo
  máximo de 7 dias
- **Senha forte obrigatória**: pelo menos 12 caracteres misturando
  três tipos (minúscula, maiúscula, número, símbolo) ou frase longa
  com espaços; senha comum, sequência óbvia ou contendo
  e-mail/nome/empresa é recusada com aviso no cadastro, no convite
  e na redefinição
- **Desconectar todos os aparelhos**: botão no painel de segurança
  (com a senha atual) encerra todas as sessões do usuário,
  inclusive a atual
- **Registro de acessos**: o dono vê quem entrou na empresa e
  quando (cadastro, login, login com duas etapas, convite aceito),
  guardado por 180 dias, sem IP nem localização
- **Exportar todos os dados da empresa**: o dono baixa, com a senha
  atual, um .zip com um JSON por área (empresa, assinatura,
  usuários, convites pendentes, relatórios, metas, agendamento,
  auditoria, acessos e contabilidade); segredos nunca vão na cópia
- **Privacidade e termos**: páginas claras em `frontend/privacidade/`
  e `frontend/termos/`, ligadas no portal, no cadastro e na página
  de vendas
- **Exportação em Excel e apresentação (slides)**, além do PDF:
  Excel com abas de resumo, dados dos gráficos e detalhes (números de
  verdade); slides de reunião com capa, indicadores, comparação,
  gráficos editáveis, alertas e análises
- **Relatório agendado por e-mail**: dia da semana, horário e destino
  por empresa; resumo com indicadores e alertas + PDF em anexo
- **Meta x realizado** com barra de progresso por indicador
- **Importação do Google Sheets** por link compartilhado, sem
  credencial; planilhas privadas têm o fluxo OAuth preparado e
  documentado (ver "E-mail e Google Sheets" abaixo)
- **Painel para TV** em tela cheia: números grandes do relatório mais
  recente, alertas e atualização automática a cada minuto
- **Comparar filiais/unidades**: informe a unidade ao enviar cada
  planilha e compare os indicadores lado a lado
- **Auditoria de ações**: quem enviou, excluiu ou alterou o quê, e
  quando (visível só para o dono)
- **Análises de decisão** só com dados reais da planilha: produto mais
  lucrativo x produto parado, clientes que mais atrasam pagamento,
  dia/horário de maior venda, despesas que mais cresceram
  (vazamento), prazos/vencimentos da semana e previsão simples do
  próximo mês (estimativa rotulada, com a base usada). Quando falta
  coluna, a análise mostra aviso honesto em vez de inventar número
- **Saúde financeira em nota de 0 a 10**, com o motivo de cada
  componente (crescimento, margem, contas vencidas, prazos,
  satisfação, qualidade dos dados...). Componente sem dado na
  planilha não entra na conta
- **Simulador "e se"**: vender X% mais, cortar Y% da despesa e ver o
  resultado antes de decidir, com cenários prontos de +10%/-10%
- **Comparar com o próprio passado**: melhor mês, pior mês, a
  diferença entre eles e o que mais puxou para cima ou caiu
- **Qualidade da planilha**: antes do relatório, o sistema aponta
  linhas duplicadas, valores faltando nas colunas obrigatórias,
  datas e números inválidos e valores negativos, com o número das
  linhas para corrigir na origem
- **Planilhas-modelo prontas por área** para baixar (.xlsx com as
  colunas certas, linhas de exemplo e aba de instruções)
- **Planos por tipo de empresa, dentro do mesmo sistema**:
  Aurimetrics Contabilidade, Aurimetrics Lojas, Aurimetrics Serviços
  e Aurimetrics Completo. Cada empresa escolhe o plano no cadastro
  (ou começa no Completo) e vê na tela só os módulos e modelos do
  plano dela; o dono troca de plano quando quiser, sem cobrança por
  enquanto e sem apagar nada do que já foi gerado (ver "Planos")
- **Contabilidade terceirizada** (escritório que atende várias
  empresas): carteira de clientes com quem enviou documentos e quem
  está pendente, calendário de obrigações e vencimentos por cliente
  (impostos, folha, fechamento) com alerta de atraso, fechamento
  mensal por cliente com checklist automático + manual, relatório
  mensal em PDF com a identidade do escritório para enviar ao
  cliente, honorários do escritório (quem pagou, quem atrasou,
  receita por cliente) e tarefas da equipe por cliente e prazo

## Modelos por área

| Modelo | Colunas obrigatórias | O que entrega |
| --- | --- | --- |
| **Vendas e lojas** | Data, Produto, Valor | Receita total, ticket médio, itens vendidos, receita por mês/categoria/vendedor/região e ranking de produtos |
| **Contabilidade e financeiro** | Data, Descrição, Tipo, Valor | Receitas, despesas, saldo do período, fluxo mensal e despesas por categoria |
| **Advocacia** | Processo, Cliente | Processos ativos, honorários previstos, prazos dos próximos 30 dias, processos por status e honorários por área |
| **Financeiro** | Vencimento, Descrição, Tipo, Valor | A receber e a pagar em aberto, saldo previsto, contas vencidas, fluxo por mês de vencimento e próximos vencimentos |
| **Estoque** | Produto, Quantidade em estoque | Unidades e valor em estoque, itens abaixo do mínimo, valor por categoria e lista de reposição |
| **Recursos humanos** | Funcionário, Salário | Funcionários ativos, folha salarial mensal, salário médio, folha e quadro por departamento, admissões por mês |
| **Marketing** | Data, Campanha, Investimento | Investimento, cliques, conversões, custo por conversão, receita e retorno sobre investimento, por mês/canal/campanha |
| **Atendimento** | Data, Status | Atendimentos, taxa de resolução, tempo médio de resposta, satisfação média, por mês/canal/assunto/atendente |

Colunas opcionais de cada modelo enriquecem o dashboard quando presentes
(ex.: Categoria, Vendedor e Região em Vendas; Prazo e Honorários em Advocacia).

## Planos

Um sistema só, organizado em pacotes — não são sistemas separados.
Cada empresa tem um plano e alcança (na tela e na API) somente os
módulos e modelos dele:

| Plano | Preço | Para quem | Modelos de relatório | Módulos especializados |
| --- | --- | --- | --- | --- |
| **Aurimetrics Contabilidade** | R$ 99/mês | Escritório contábil/financeiro que atende várias empresas | Contabilidade, Financeiro, Recursos humanos | Contabilidade terceirizada (carteira, obrigações, fechamento, honorários, tarefas) |
| **Aurimetrics Lojas** | R$ 49/mês | Comércio e lojas, com ou sem filiais | Vendas, Estoque, Marketing, Financeiro | Comparar filiais/unidades, Painel para TV |
| **Aurimetrics Serviços** | R$ 49/mês | Prestadores de serviço | Atendimento, Advocacia, Financeiro, Recursos humanos, Marketing | Comparar filiais/unidades |
| **Aurimetrics Completo** | R$ 149/mês | Empresa que faz de tudo um pouco | Todos os 8 modelos | Todos os módulos |

Módulos-base em **todos** os planos: dashboard de planilhas,
histórico, alertas automáticos, exportações (PDF/Excel/slides),
equipe com papéis, auditoria, meta x realizado, relatório agendado
por e-mail, importação do Google Sheets e planilhas-modelo dos
modelos do plano.

Regras:

- A empresa escolhe o plano no cadastro; sem escolha (e empresas
  criadas antes dos planos) começam no **Completo**.
- O **dono** troca de plano na tela "Plano da empresa" (rota
  `PUT /api/plano`). Membro e leitor não trocam. A troca vale na hora
  e fica registrada na auditoria.
- Módulo ou modelo fora do plano responde **403** com explicação
  clara (`codigo: "fora_do_plano"`, plano atual e planos que incluem
  o recurso), sem entregar dado nenhum. Na tela, a seção do módulo
  fora do plano simplesmente não aparece.
- Trocar para um plano menor **não apaga nada**: relatórios, metas,
  alertas e registros de módulos fora do plano ficam guardados e
  voltam a aparecer se a empresa retornar a um plano que os inclua.
  Nem excluir um relatório fora do plano é permitido enquanto ele
  estiver escondido.
- O isolamento entre empresas continua valendo dentro de cada plano:
  dado de outra empresa responde 404, como se não existisse.

## Assinatura, página de vendas e desktop

Estrutura de lançamento pronta **sem custo e sem cobrança ligada**:
nada é cobrado enquanto não houver plataforma de pagamento
escolhida (e CNPJ para receber no nome da empresa).

- **Teste grátis de 7 dias** para conta nova, sem cartão. Cliente de
  site da Skyauri entra com o **primeiro mês grátis** (30 dias;
  cross-selling) — marcação `cliente_site` no cadastro, com código
  opcional em `CODIGO_CLIENTE_SITE`.
- **Status por empresa** (`GET /api/assinatura`): `teste`, `ativa`
  ou `pausada`, com preço do plano, dias restantes e vencimento.
  Teste ou período vencidos pausam sozinhos na leitura.
- **Pausada = somente leitura**: a empresa continua entrando e
  consultando tudo o que já gerou (nada é apagado); gerar, importar,
  exportar e alterar respondem **402** (`codigo:
  "assinatura_pausada"`). Entrar, sair, recuperar senha, trocar de
  plano e assinar continuam funcionando.
- **Desktop é adicional pago e opcional**: o uso pelo navegador já
  está incluso em todos os planos. Quem prefere os dados no próprio
  PC paga implantação de **R$ 297** (taxa única) + **R$ 29/mês**
  sobre o plano — valores de referência, ajustáveis por
  `DESKTOP_IMPLANTACAO`/`DESKTOP_ADICIONAL_MENSAL`. Ver
  [desktop/README.md](desktop/README.md).
- **Checkout desacoplado** (`POST /api/assinatura/checkout`, só o
  dono): sem `PAGAMENTO_PROVEDOR`, responde **503** claro
  (`codigo: "pagamento_nao_ligado"`) — nenhum link falso é entregue.
  Para ligar a cobrança, implemente o provedor em
  `backend/assinaturas.py` (passo a passo no topo do arquivo) e
  aponte o aviso da plataforma para `POST /api/pagamentos/webhook`
  (assinado com HMAC-SHA256 e `PAGAMENTO_WEBHOOK_SEGREDO`; evento
  repetido é ignorado; pagamento aprovado ativa por 30 dias, falha
  ou cancelamento pausam sem apagar dados).
- **Página de vendas** estática em `frontend/vendas/` (servida em
  `/vendas/` no Docker): planos com preços, 7 dias grátis, primeiro
  mês grátis para cliente de site, desktop opcional e dúvidas. O
  botão de cada plano leva ao cadastro já com o plano escolhido
  (`?plano=lojas` etc.); o endereço de checkout entra em
  `URL_PAGAMENTO` (`frontend/vendas/vendas.js`) quando a cobrança
  for ligada.
- **Documento para o cliente** que acha o navegador inseguro:
  [docs/seguranca-para-clientes.md](docs/seguranca-para-clientes.md)
  — criptografia, login, isolamento entre empresas, backup e a
  opção desktop/local, em linguagem simples e sem promessa absoluta.
- Empresas criadas antes das assinaturas entram como ativas sem
  vencimento (já usavam o sistema antes da cobrança existir).

## Arquitetura

```
aurimetrics/
├── backend/
│   ├── app.py            # servidor Flask: rotas, sessão, papéis e limites
│   ├── banco.py          # SQLite: empresas, usuários/papéis, convites,
│   │                     #   sessões, histórico, metas, auditoria, agendamento
│   ├── modelos.py        # definição dos modelos por área (colunas e aliases)
│   ├── processamento.py  # cálculo, comparação de períodos e alertas
│   ├── analises.py       # análises de decisão (lucro, atraso, previsão...)
│   ├── decisoes.py       # saúde 0-10, simulador "e se", qualidade da planilha
│   ├── modelos_prontos.py # planilhas-modelo .xlsx por área para baixar
│   ├── contabilidade.py  # regras da contabilidade terceirizada
│   ├── planos.py         # planos/pacotes e preços: módulos/modelos por plano
│   ├── assinaturas.py    # assinatura: teste, pausa suave e pagamento desacoplado
│   ├── relatorio.py      # geração do relatório em PDF para reunião
│   ├── exportacao.py     # exportação em Excel (.xlsx) e slides (.pptx)
│   ├── seguranca.py      # senha forte + verificação em duas etapas (TOTP)
│   ├── email_envio.py    # envio de e-mail desacoplado (SMTP por ambiente)
│   ├── google_sheets.py  # importação do Google Sheets (link/OAuth)
│   └── agendador.py      # relatório agendado por e-mail (processo/cron)
├── frontend/
│   ├── index.html        # página do portal
│   ├── estilo.css        # identidade visual
│   ├── script.js         # upload, chamada à API e gráficos (Chart.js)
│   ├── vendas/           # página de vendas estática (planos e preços)
│   ├── privacidade/      # política de privacidade
│   ├── termos/           # termos de uso
│   └── legal.css         # estilo das páginas legais
├── desktop/
│   ├── aurimetrics_desktop.py  # modo local no PC da empresa (127.0.0.1)
│   ├── aurimetrics.spec        # empacotamento PyInstaller (sem assinatura)
│   └── README.md               # o que está pronto e o que falta
├── docs/
│   └── seguranca-para-clientes.md  # resposta simples sobre segurança
├── tests/
│   ├── test_processamento.py
│   ├── test_contas_historico_alertas.py
│   ├── test_equipe_recuperacao_exportacao_agendamento.py
│   ├── test_metas_unidades_google_auditoria_analises.py
│   ├── test_saude_simulador_contabilidade.py
│   ├── test_planos.py
│   ├── test_assinatura_lancamento.py
│   └── test_seguranca_dois_fatores.py
├── Dockerfile            # imagem do backend
├── nginx/default.conf    # frontend + proxy /api para o backend
├── docker-compose.yml    # backend + frontend juntos
├── requirements.txt
└── .env.example
```

O cálculo (`processamento.py`) não conhece HTTP: recebe os bytes da planilha
e devolve um dicionário. Isso permite testar os indicadores sem subir o
servidor e, no futuro, processar planilhas em fila sem mudar a lógica.

### Rotas da API

| Rota | Método | Descrição |
| --- | --- | --- |
| `/api/saude` | GET | Verificação de saúde do serviço |
| `/api/modelos` | GET | Lista os modelos e as colunas esperadas (com login, só os do plano da empresa) |
| `/api/planos` | GET | Catálogo de planos/módulos e, com login, o plano atual da empresa |
| `/api/plano` | PUT | Dono troca o plano da empresa |
| `/api/assinatura` | GET | Status da assinatura: teste/ativa/pausada, preço, desktop e total mensal |
| `/api/assinatura/checkout` | POST | Dono começa a assinatura paga (503 claro enquanto a cobrança não estiver ligada) |
| `/api/pagamentos/webhook` | POST | Aviso assinado da plataforma de pagamento (aprovado/falhou/cancelou) |
| `/api/cadastro` | POST | Cria a empresa e o primeiro usuário e abre a sessão |
| `/api/login` | POST | Entra com e-mail e senha (se o dono ativou a verificação em duas etapas, devolve o desafio da segunda etapa, sem abrir sessão) |
| `/api/login/dois-fatores` | POST | Segunda etapa do login: código do autenticador ou de recuperação |
| `/api/seguranca/dois-fatores` | GET | Estado da verificação em duas etapas do usuário |
| `/api/seguranca/dois-fatores/iniciar` | POST | Dono, com a senha atual: gera a chave para cadastrar no autenticador |
| `/api/seguranca/dois-fatores/confirmar` | POST | Dono confirma o código, ativa e recebe os códigos de recuperação (uma única vez) |
| `/api/seguranca/dois-fatores/codigos-recuperacao` | POST | Dono gera códigos de recuperação novos (os antigos morrem) |
| `/api/seguranca/dois-fatores/desativar` | POST | Dono desativa, com senha atual e código válido |
| `/api/seguranca/acessos` | GET | Registro de acessos da empresa: quem entrou e quando (só o dono) |
| `/api/seguranca/desconectar-todos` | POST | Com a senha atual, encerra todas as sessões do usuário, inclusive esta |
| `/api/seguranca/exportar-dados` | POST | Dono, com a senha atual: baixa .zip com todos os dados da empresa (sem segredos) |
| `/api/sair` | POST | Encerra a sessão |
| `/api/eu` | GET | Empresa e usuário da sessão atual |
| `/api/processar` | POST | Recebe `planilha` (arquivo) e `modelo` (texto), devolve o dashboard e salva no histórico da empresa |
| `/api/historico` | GET | Relatórios salvos da empresa da sessão |
| `/api/historico/<id>` | GET / DELETE | Reabre ou exclui um relatório da própria empresa |
| `/api/alertas` | GET | Alertas do relatório mais recente de cada modelo |
| `/api/relatorio-pdf` | POST | Recebe o resultado do dashboard em JSON e devolve o relatório em PDF |
| `/api/relatorio-excel` | POST | Idem, devolve a planilha Excel (.xlsx) |
| `/api/relatorio-apresentacao` | POST | Idem, devolve os slides (.pptx) |
| `/api/equipe` | GET | Membros da empresa (convites pendentes só para o dono) |
| `/api/equipe/convites` | POST | Dono convida por e-mail com papel (dono/membro/leitor) |
| `/api/equipe/convites/<id>` | DELETE | Dono cancela um convite pendente |
| `/api/convites/aceitar` | POST | Público: aceita o convite do link e cria a senha |
| `/api/equipe/<id>` | PATCH / DELETE | Dono altera o papel ou remove a pessoa |
| `/api/recuperar-senha` | POST | Público: pede o link de redefinição (resposta genérica) |
| `/api/redefinir-senha` | POST | Público: troca a senha com o token do link |
| `/api/agendamento` | GET / PUT | Relatório agendado da empresa (PUT só o dono) |
| `/api/metas` | GET / PUT | Metas com realizado e percentual (PUT só o dono) |
| `/api/metas/<id>` | DELETE | Dono exclui uma meta |
| `/api/google/status` | GET | Estado da importação do Google Sheets |
| `/api/importar-google-sheets` | POST | Importa planilha por link compartilhado e gera o dashboard |
| `/api/comparar-unidades` | GET | Indicadores do relatório mais recente de cada unidade |
| `/api/auditoria` | GET | Ações registradas na empresa (só o dono) |
| `/api/modelos/<id>/planilha-modelo` | GET | Baixa a planilha-modelo da área (.xlsx) |
| `/api/contabilidade/clientes` | GET / POST | Carteira de empresas atendidas pelo escritório |
| `/api/contabilidade/clientes/<id>` | PATCH / DELETE | Atualiza ou exclui cliente (excluir só o dono) |
| `/api/contabilidade/carteira` | GET | Visão da carteira na competência: documentos, pendências, honorário, tarefas |
| `/api/contabilidade/documentos` | POST | Registra documento recebido do cliente |
| `/api/contabilidade/documentos/<id>` | DELETE | Exclui registro de documento (só o dono) |
| `/api/contabilidade/obrigacoes` | GET / POST | Calendário de obrigações por cliente, com situação (atrasada, vence hoje) |
| `/api/contabilidade/obrigacoes/<id>` | PATCH / DELETE | Conclui/atualiza ou exclui obrigação |
| `/api/contabilidade/fechamento` | GET / PUT | Checklist do fechamento mensal do cliente (PUT marca item manual) |
| `/api/contabilidade/honorarios` | GET / POST | Honorários do escritório com resumo e receita por cliente |
| `/api/contabilidade/honorarios/gerar` | POST | Gera as cobranças da competência a partir do honorário mensal |
| `/api/contabilidade/honorarios/<id>` | PATCH / DELETE | Marca pago/atualiza ou exclui honorário |
| `/api/contabilidade/tarefas` | GET / POST | Tarefas da equipe por cliente e prazo |
| `/api/contabilidade/tarefas/<id>` | PATCH / DELETE | Conclui/atualiza ou exclui tarefa |
| `/api/contabilidade/relatorio-cliente` | POST | PDF mensal com a identidade do escritório para enviar ao cliente |

Rotas além de `/api/saude`, `/api/modelos`, `/api/planos`,
`/api/convites/aceitar`, `/api/recuperar-senha` e
`/api/redefinir-senha` exigem login. Módulo ou modelo fora do plano
da empresa responde 403 (`codigo: "fora_do_plano"`) em qualquer rota
dele — inclusive gerar dashboard, importar, baixar planilha-modelo,
definir meta, reabrir/excluir relatório e exportar resultado de
modelo fora do plano. Pedidos
que alteram dados levam o cabeçalho `X-CSRF-Token` entregue no login e
em `/api/eu`. Papéis: gerar dashboard e importar pedem dono ou membro;
gerenciar equipe, metas, agendamento, excluir histórico e ver a
auditoria pedem dono; leitor consulta e exporta. Na contabilidade
terceirizada, leitor só consulta a carteira; dono e membro registram
documentos, obrigações, fechamento, honorários e tarefas; excluir
cliente, documento, obrigação, honorário ou tarefa pede o dono. A
carteira é isolada por escritório: cliente de outro escritório
responde 404, como se não existisse.

## Como rodar

### Com Docker (recomendado)

```bash
docker compose up --build
```

- Portal: http://127.0.0.1:8080 (também abre em http://localhost:8080)
- API (via proxy do portal): http://127.0.0.1:8080/api/saude

Na primeira abertura, use **Criar conta da empresa** (nome da empresa,
seu nome, e-mail e senha forte de pelo menos 12 caracteres). Empresas,
usuários e histórico ficam num volume do Docker (`aurimetrics-dados`),
então continuam lá ao reiniciar os containers. Para apagar tudo e
começar do zero: `docker compose down -v`.

### Sem Docker

Backend:

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cd backend
python app.py                    # http://localhost:5000
```

Frontend (em outro terminal, na raiz do projeto):

```bash
python -m http.server 8080 --directory frontend
```

Abra http://127.0.0.1:8080 (ou http://localhost:8080). O frontend chama a API
pelo mesmo endereço da página (proxy no Docker) e, sem Docker, pelo mesmo
host na porta 5000 — nenhum endereço fixo precisa ser editado.

### Testes

```bash
pip install -r requirements-dev.txt
python -m pytest tests/ -v
```

## E-mail, agendamento e Google Sheets

O envio de e-mail (convites, recuperação de senha e relatório
agendado) é desacoplado em `backend/email_envio.py` e ligado por
variáveis de ambiente — sem elas o sistema funciona, mas nenhum
e-mail sai. Defina `SMTP_HOST`, `SMTP_PORTA`, `SMTP_USUARIO`,
`SMTP_SENHA`, `SMTP_REMETENTE`, `SMTP_TLS` e `AURIMETRICS_URL_BASE`
(endereço público do portal, usado nos links). Qualquer provedor com
SMTP serve; nenhum serviço pago é obrigatório. Tokens de convite e
recuperação vão só dentro do e-mail — nunca aparecem em log.

O relatório agendado roda de dois jeitos, sem serviço externo:

```bash
# processo contínuo, verificando a cada minuto
cd backend && python agendador.py
# ou uma verificação por vez, pelo cron do sistema
cd backend && python agendador.py --uma-vez
# no Docker, o serviço opcional:
docker compose --profile agendador up -d
```

O horário é o do fuso `FUSO_HORARIO` (padrão America/Sao_Paulo) e
cada empresa recebe no máximo um relatório por dia.

Google Sheets: a importação por **link compartilhado** ("qualquer
pessoa com o link pode ver") funciona sem credencial nenhuma — o
servidor só aceita links de `docs.google.com`, monta o endereço de
exportação a partir do código da planilha e limita a 50 MB. Para
**planilhas privadas**, cada empresa conecta a própria conta Google
via OAuth: crie um projeto no Google Cloud, configure a tela de
consentimento com o escopo somente leitura de planilhas e preencha
`GOOGLE_CLIENT_ID`/`GOOGLE_CLIENT_SECRET` no ambiente (ver
`.env.example`). Nenhuma credencial fica no código ou no
repositório; ao ligar esse fluxo, o token de cada empresa deve ser
guardado cifrado no banco.

## Segurança

- Senhas guardadas com hash forte (scrypt); senha nova precisa ser
  forte (12+ caracteres, três tipos ou frase longa) e senha comum,
  sequência óbvia ou contendo e-mail/nome/empresa é recusada com
  aviso (`validar_senha` em `backend/seguranca.py`, conferência
  local, sem enviar a senha para fora). Tentativas de login
  repetidas são bloqueadas por alguns minutos. Conta antiga com
  senha mais curta continua entrando; a regra vale para senha nova
  (cadastro, convite, redefinição)
- **Desconectar todos os aparelhos** com a senha atual encerra todas
  as sessões do usuário (inclusive a atual) e fica na auditoria
- **Registro de acessos** (`acessos_conta`): quem entrou e quando,
  visível só para o dono, retenção de 180 dias, sem IP, aparelho ou
  localização; falha ao registrar nunca derruba o login
- **Exportação completa da empresa** só para o dono e com a senha
  atual: .zip com JSON por área, sempre filtrado por `empresa_id` e
  só com colunas de negócio — nunca resumo de senha, token de
  sessão/convite/recuperação, segredo/códigos de duas etapas nem
  identificador do provedor de pagamento; a exportação fica na
  auditoria
- **Privacidade e termos** em páginas próprias
  (`frontend/privacidade/`, `frontend/termos/`), ligadas no portal,
  no cadastro e na página de vendas, sem promessa absoluta
- Sessão com token aleatório em cookie `HttpOnly` + `SameSite=Lax`; o banco
  guarda só o resumo (hash) do token, nunca o token em si. Em produção com
  HTTPS, defina `COOKIE_SEGURO=1`. A sessão expira por inatividade
  (60 minutos sem uso por padrão, ajustável em
  `AURIMETRICS_SESSAO_INATIVIDADE_MINUTOS`; 0 desliga no uso local),
  além do prazo máximo de 7 dias
- **Verificação em duas etapas do dono** (`backend/seguranca.py`, padrão
  TOTP/RFC 6238 só com a biblioteca padrão): senha certa não abre a
  conta sem o código de 6 dígitos do aplicativo autenticador ou um
  código de recuperação. O desafio pós-senha dura 5 minutos e aceita
  poucas tentativas; código do autenticador já usado não vale de novo
  (trava de replay) e código de recuperação é de uso único, guardado
  só como hash. Ativar, desativar e gerar códigos novos pedem a senha
  atual (e um código válido, quando já ativa) e ficam na auditoria;
  ativar/desativar encerra as sessões de outros aparelhos. O segredo
  do autenticador é guardado cifrado quando há chave no ambiente
  (`AURIMETRICS_CHAVE_2FA`, ou `SECRET_KEY`): defina a chave **antes**
  de ativar em produção e não a troque depois, senão os códigos param
  de conferir (a saída passa a ser um código de recuperação). Sem
  chave (uso local), o segredo fica legível no banco — por isso a
  chave é obrigatória na prática em produção
- Isolamento entre empresas em todas as consultas (histórico, alertas,
  equipe, metas, unidades, auditoria e carteira de clientes da
  contabilidade terceirizada): dado de outra empresa responde
  404, como se não existisse
- Papéis por empresa (dono/membro/leitor) conferidos no servidor em
  cada rota; remover uma pessoa encerra as sessões dela na hora e a
  empresa nunca fica sem dono
- Convites e recuperação de senha com token de uso único e expiração
  (7 dias / 1 hora), guardado no banco só como resumo (hash), nunca em
  log; recuperação responde igual exista o e-mail ou não e limita os
  pedidos por hora
- Auditoria de ações por empresa (quem enviou/excluiu/alterou, quando),
  sem gravar senha nem token; registro de acessos separado, só com
  quem/quando
- Importação do Google restrita a links de `docs.google.com`, com
  redirecionamento só para domínios do Google e limite de 50 MB
- Pedidos que alteram dados exigem token anti-CSRF da sessão
- Upload limitado a 50 MB, com validação de extensão e nome de arquivo
  sanitizado (`secure_filename`)
- A planilha é processada em memória e **não fica gravada** no servidor;
  o histórico guarda apenas o resultado calculado do dashboard
- Erros internos não são expostos ao cliente; o detalhe vai só para o log
- CORS restrito às origens configuradas em `CORS_ORIGENS` (ver `.env.example`)
- Servidor sem modo debug; em produção roda com Gunicorn e usuário não-root
  dentro do container
- Planilhas e dados de clientes estão no `.gitignore` e nunca vão para o
  repositório

## Roadmap

- [x] Modelos por área: vendas, contabilidade, advocacia, financeiro,
      estoque, recursos humanos, marketing e atendimento
- [x] Exportação do relatório em PDF para reunião
- [x] Login de usuários e empresas isoladas (multi-tenant)
- [x] Histórico de relatórios gerados por empresa
- [x] Comparativo com o período anterior (mês atual x mês anterior)
- [x] Alertas automáticos (estoque, vencimentos e prazos)
- [x] Convidar outros usuários para a mesma empresa, com permissões
      (dono/membro/leitor)
- [x] Recuperação de senha por e-mail (token de uso único)
- [x] Exportação em Excel e apresentação (slides) para reunião
- [x] Relatório agendado por e-mail
- [x] Meta x realizado com barra de progresso
- [x] Importar do Google Sheets (link compartilhado; OAuth de
      planilhas privadas preparado e documentado)
- [x] Painel para TV em tela cheia
- [x] Comparar filiais/unidades
- [x] Auditoria de ações (quem enviou/excluiu/alterou, quando)
- [x] Senha forte obrigatória com recusa de senha comum, desconectar
      todos os aparelhos, registro de acessos do dono, exportação de
      todos os dados da empresa e páginas de privacidade/termos
- [x] Análises de decisão: produto lucrativo x parado, clientes que
      atrasam, dia/horário de maior venda, despesas que cresceram,
      prazos da semana e previsão do próximo mês (estimativa)
- [x] Análises generalizadas para todo tipo de empresa: ranking de
      vendedores/equipe, clientes inativos que sumiram, itens
      acabando x encalhados, ticket médio por canal, sazonalidade
      por mês e resumo da semana em linguagem simples
- [x] Saúde financeira em nota de 0 a 10 com motivos, simulador
      "e se" (vender mais / cortar despesa), comparar com o próprio
      passado (melhor/pior mês e o que mudou), qualidade da planilha
      (duplicados, faltantes, datas erradas) e planilhas-modelo
      prontas por área para baixar
- [x] Contabilidade terceirizada: carteira de clientes do escritório
      (documentos enviados x pendentes), calendário de obrigações e
      vencimentos por cliente com alerta de atraso, fechamento
      mensal por cliente com checklist, relatório mensal em PDF com
      a identidade do escritório, honorários (quem pagou, quem
      atrasou, receita por cliente) e tarefas da equipe por cliente
      e prazo
- [x] Planos/pacotes dentro do mesmo sistema: Aurimetrics
      Contabilidade, Lojas, Serviços e Completo — cada empresa vê só
      os módulos/modelos do plano dela, dono troca sem apagar dados,
      rota fora do plano responde 403 claro
- [ ] Processamento em fila para planilhas grandes e muitos acessos simultâneos

### Etapa de lançamento (quando for vender)

- [x] Estrutura de assinatura sem custo: preços aprovados (Lojas e
      Serviços R$ 49, Contabilidade R$ 99, Completo R$ 149), teste
      grátis de 7 dias, primeiro mês grátis para cliente de site,
      status teste/ativa/pausada com pausa suave em somente leitura
      e pagamento desacoplado/documentado
- [x] Página de vendas do Aurimetrics, com teste grátis e desktop
      como adicional pago opcional (implantação R$ 297 + R$ 29/mês;
      navegador incluso no plano)
- [x] Opção desktop/local no PC da empresa (lançador + empacotamento
      documentado) e documento de segurança para o cliente
- [ ] Ligar a cobrança de verdade: escolher a plataforma de
      pagamento, CNPJ para receber no nome da empresa e implementar
      o provedor em `backend/assinaturas.py` — nada é cobrado antes
      disso
- [ ] Hospedagem do portal na internet com domínio e HTTPS
- [ ] Termos de uso e política de privacidade (LGPD)
- [ ] Instalador desktop assinado digitalmente (certificado pago,
      quando houver receita)

## Licença

Projeto em desenvolvimento. Todos os direitos reservados.
