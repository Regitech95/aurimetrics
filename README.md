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

## Arquitetura

```
aurimetrics/
├── backend/
│   ├── app.py            # servidor Flask: rotas, segurança e limites
│   ├── modelos.py        # definição dos modelos por área (colunas e aliases)
│   ├── processamento.py  # leitura da planilha e cálculo dos indicadores
│   └── relatorio.py      # geração do relatório em PDF para reunião
├── frontend/
│   ├── index.html        # página do portal
│   ├── estilo.css        # identidade visual
│   └── script.js         # upload, chamada à API e gráficos (Chart.js)
├── tests/
│   └── test_processamento.py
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
| `/api/modelos` | GET | Lista os modelos e as colunas esperadas |
| `/api/processar` | POST | Recebe `planilha` (arquivo) e `modelo` (texto) e devolve o dashboard em JSON |
| `/api/relatorio-pdf` | POST | Recebe o resultado do dashboard em JSON e devolve o relatório em PDF |

## Como rodar

### Com Docker (recomendado)

```bash
docker compose up --build
```

- Portal: http://127.0.0.1:8080 (também abre em http://localhost:8080)
- API (via proxy do portal): http://127.0.0.1:8080/api/saude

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

## Segurança

- Upload limitado a 50 MB, com validação de extensão e nome de arquivo
  sanitizado (`secure_filename`)
- A planilha é processada em memória e **não fica gravada** no servidor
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
- [ ] Login de usuários e empresas isoladas (multi-tenant)
- [ ] Histórico de relatórios gerados por empresa
- [ ] Exportação em Excel e apresentação (slides) para reunião
- [ ] Comparativo com o período anterior e relatório agendado
- [ ] Processamento em fila para planilhas grandes e muitos acessos simultâneos
- [ ] Planos por assinatura (pequena, média e grande empresa)
- [ ] Termos de uso e política de privacidade (LGPD)

## Licença

Projeto em desenvolvimento. Todos os direitos reservados.
