"""Modelos de relatório por área de atuação.

Cada modelo descreve as colunas que a planilha precisa ter para gerar o
dashboard daquela área. Os aliases permitem reconhecer a mesma coluna
escrita de jeitos diferentes (com ou sem acento, maiúsculas, sinônimos
comuns), porque cada empresa monta a planilha do seu jeito.
"""

MODELOS = {
    "vendas": {
        "nome": "Vendas e lojas",
        "descricao": "Receita, produtos, vendedores e regiões a partir da planilha de vendas.",
        "colunas": {
            "data": {"rotulo": "Data", "obrigatoria": True,
                     "aliases": ["data", "data da venda", "dia"]},
            "produto": {"rotulo": "Produto", "obrigatoria": True,
                        "aliases": ["produto", "item", "mercadoria"]},
            "categoria": {"rotulo": "Categoria", "obrigatoria": False,
                          "aliases": ["categoria", "grupo", "departamento"]},
            "vendedor": {"rotulo": "Vendedor", "obrigatoria": False,
                         "aliases": ["vendedor", "vendedora", "atendente", "responsavel"]},
            "regiao": {"rotulo": "Região", "obrigatoria": False,
                       "aliases": ["regiao", "cidade", "uf", "estado", "loja"]},
            "quantidade": {"rotulo": "Quantidade", "obrigatoria": False,
                           "aliases": ["quantidade", "qtd", "qtde", "itens"]},
            "valor": {"rotulo": "Valor", "obrigatoria": True,
                      "aliases": ["valor", "valor total", "total", "receita", "preco"]},
            "custo": {"rotulo": "Custo total", "obrigatoria": False,
                      "aliases": ["custo total", "custo da venda", "custo"]},
            "cliente": {"rotulo": "Cliente", "obrigatoria": False,
                        "aliases": ["cliente", "comprador"]},
            "hora": {"rotulo": "Hora", "obrigatoria": False,
                     "aliases": ["hora", "horario", "hora da venda"]},
            "canal": {"rotulo": "Canal", "obrigatoria": False,
                      "aliases": ["canal", "canal de venda", "origem",
                                  "meio de venda"]},
        },
    },
    "contabilidade": {
        "nome": "Contabilidade e financeiro",
        "descricao": "Fluxo de caixa, receitas e despesas do escritório ou da empresa.",
        "colunas": {
            "data": {"rotulo": "Data", "obrigatoria": True,
                     "aliases": ["data", "vencimento", "data de vencimento", "dia"]},
            "descricao": {"rotulo": "Descrição", "obrigatoria": True,
                          "aliases": ["descricao", "historico", "lancamento"]},
            "categoria": {"rotulo": "Categoria", "obrigatoria": False,
                          "aliases": ["categoria", "conta", "centro de custo", "grupo"]},
            "tipo": {"rotulo": "Tipo", "obrigatoria": True,
                     "aliases": ["tipo", "natureza", "receita/despesa", "entrada/saida"]},
            "valor": {"rotulo": "Valor", "obrigatoria": True,
                      "aliases": ["valor", "montante", "total"]},
        },
    },
    "advocacia": {
        "nome": "Advocacia",
        "descricao": "Processos, prazos e honorários do escritório.",
        "colunas": {
            "processo": {"rotulo": "Processo", "obrigatoria": True,
                         "aliases": ["processo", "numero do processo", "numero", "caso"]},
            "cliente": {"rotulo": "Cliente", "obrigatoria": True,
                        "aliases": ["cliente", "parte", "contratante"]},
            "area": {"rotulo": "Área", "obrigatoria": False,
                     "aliases": ["area", "ramo", "especialidade", "materia"]},
            "status": {"rotulo": "Status", "obrigatoria": False,
                       "aliases": ["status", "situacao", "fase", "etapa"]},
            "prazo": {"rotulo": "Prazo", "obrigatoria": False,
                      "aliases": ["prazo", "data limite", "vencimento", "proxima audiencia"]},
            "honorarios": {"rotulo": "Honorários", "obrigatoria": False,
                           "aliases": ["honorarios", "valor", "honorario", "contrato"]},
        },
    },
    "financeiro": {
        "nome": "Financeiro — contas a pagar e receber",
        "descricao": "Vencimentos, valores a pagar e a receber e saldo previsto do caixa.",
        "colunas": {
            "data": {"rotulo": "Vencimento", "obrigatoria": True,
                     "aliases": ["vencimento", "data de vencimento", "data", "prazo"]},
            "descricao": {"rotulo": "Descrição", "obrigatoria": True,
                          "aliases": ["descricao", "historico", "conta", "lancamento"]},
            "categoria": {"rotulo": "Categoria", "obrigatoria": False,
                          "aliases": ["categoria", "centro de custo", "grupo", "tipo de conta"]},
            "tipo": {"rotulo": "Tipo", "obrigatoria": True,
                     "aliases": ["tipo", "pagar/receber", "natureza", "entrada/saida"]},
            "valor": {"rotulo": "Valor", "obrigatoria": True,
                      "aliases": ["valor", "montante", "total"]},
            "status": {"rotulo": "Status", "obrigatoria": False,
                       "aliases": ["status", "situacao", "pago", "baixado"]},
            "cliente": {"rotulo": "Cliente/Fornecedor", "obrigatoria": False,
                        "aliases": ["cliente", "fornecedor", "pagador",
                                    "favorecido"]},
            "data_pagamento": {"rotulo": "Data de pagamento",
                               "obrigatoria": False,
                               "aliases": ["data de pagamento",
                                           "data do pagamento", "pagamento",
                                           "data da baixa"]},
        },
    },
    "estoque": {
        "nome": "Estoque",
        "descricao": "Saldo, valor parado em estoque e itens que precisam de reposição.",
        "colunas": {
            "produto": {"rotulo": "Produto", "obrigatoria": True,
                        "aliases": ["produto", "item", "mercadoria", "descricao"]},
            "categoria": {"rotulo": "Categoria", "obrigatoria": False,
                          "aliases": ["categoria", "grupo", "departamento", "familia"]},
            "quantidade": {"rotulo": "Quantidade em estoque", "obrigatoria": True,
                           "aliases": ["quantidade em estoque", "estoque", "saldo",
                                       "quantidade", "qtd", "estoque atual"]},
            "estoque_minimo": {"rotulo": "Estoque mínimo", "obrigatoria": False,
                               "aliases": ["estoque minimo", "minimo", "ponto de reposicao"]},
            "custo": {"rotulo": "Custo unitário", "obrigatoria": False,
                      "aliases": ["custo unitario", "custo", "preco de custo", "valor unitario"]},
            "fornecedor": {"rotulo": "Fornecedor", "obrigatoria": False,
                           "aliases": ["fornecedor", "fabricante", "marca"]},
            "preco": {"rotulo": "Preço de venda", "obrigatoria": False,
                      "aliases": ["preco de venda", "preco", "valor de venda"]},
            "ultima_venda": {"rotulo": "Última venda", "obrigatoria": False,
                             "aliases": ["ultima venda", "data da ultima venda",
                                         "ultimo giro"]},
        },
    },
    "rh": {
        "nome": "Recursos humanos",
        "descricao": "Quadro de funcionários, folha salarial e departamentos.",
        "colunas": {
            "funcionario": {"rotulo": "Funcionário", "obrigatoria": True,
                            "aliases": ["funcionario", "colaborador", "nome", "empregado"]},
            "departamento": {"rotulo": "Departamento", "obrigatoria": False,
                             "aliases": ["departamento", "setor", "area", "equipe"]},
            "cargo": {"rotulo": "Cargo", "obrigatoria": False,
                      "aliases": ["cargo", "funcao", "posicao"]},
            "data_admissao": {"rotulo": "Admissão", "obrigatoria": False,
                              "aliases": ["admissao", "data de admissao", "data admissao",
                                          "inicio", "contratacao"]},
            "salario": {"rotulo": "Salário", "obrigatoria": True,
                        "aliases": ["salario", "remuneracao", "vencimento", "valor"]},
            "status": {"rotulo": "Status", "obrigatoria": False,
                       "aliases": ["status", "situacao", "vinculo"]},
        },
    },
    "marketing": {
        "nome": "Marketing e campanhas",
        "descricao": "Investimento, cliques, conversões e retorno por campanha e canal.",
        "colunas": {
            "data": {"rotulo": "Data", "obrigatoria": True,
                     "aliases": ["data", "dia", "data da campanha"]},
            "campanha": {"rotulo": "Campanha", "obrigatoria": True,
                         "aliases": ["campanha", "anuncio", "acao", "nome da campanha"]},
            "canal": {"rotulo": "Canal", "obrigatoria": False,
                      "aliases": ["canal", "midia", "plataforma", "origem"]},
            "investimento": {"rotulo": "Investimento", "obrigatoria": True,
                             "aliases": ["investimento", "custo", "gasto", "valor investido",
                                         "orcamento"]},
            "cliques": {"rotulo": "Cliques", "obrigatoria": False,
                        "aliases": ["cliques", "clique", "acessos", "visitas"]},
            "conversoes": {"rotulo": "Conversões", "obrigatoria": False,
                           "aliases": ["conversoes", "conversao", "leads", "vendas geradas",
                                       "resultados"]},
            "receita": {"rotulo": "Receita gerada", "obrigatoria": False,
                        "aliases": ["receita gerada", "receita", "faturamento", "retorno"]},
        },
    },
    "atendimento": {
        "nome": "Atendimento ao cliente",
        "descricao": "Chamados, tempo de resposta, resolução e satisfação por canal e atendente.",
        "colunas": {
            "data": {"rotulo": "Data", "obrigatoria": True,
                     "aliases": ["data", "dia", "data do atendimento", "abertura"]},
            "cliente": {"rotulo": "Cliente", "obrigatoria": False,
                        "aliases": ["cliente", "solicitante", "nome"]},
            "canal": {"rotulo": "Canal", "obrigatoria": False,
                      "aliases": ["canal", "meio", "origem"]},
            "atendente": {"rotulo": "Atendente", "obrigatoria": False,
                          "aliases": ["atendente", "responsavel", "agente", "operador"]},
            "assunto": {"rotulo": "Assunto", "obrigatoria": False,
                        "aliases": ["assunto", "categoria", "motivo", "tipo"]},
            "status": {"rotulo": "Status", "obrigatoria": True,
                       "aliases": ["status", "situacao", "estado"]},
            "tempo_resposta": {"rotulo": "Tempo de resposta (h)", "obrigatoria": False,
                               "aliases": ["tempo de resposta (h)", "tempo de resposta",
                                           "tempo resposta", "horas", "tempo (h)"]},
            "satisfacao": {"rotulo": "Satisfação", "obrigatoria": False,
                           "aliases": ["satisfacao", "nota", "avaliacao", "csat"]},
        },
    },
}


def listar_modelos():
    """Resumo dos modelos para a tela de escolha (sem expor os aliases)."""
    return [
        {
            "id": modelo_id,
            "nome": modelo["nome"],
            "descricao": modelo["descricao"],
            "colunas_obrigatorias": [
                coluna["rotulo"]
                for coluna in modelo["colunas"].values()
                if coluna["obrigatoria"]
            ],
            "colunas_opcionais": [
                coluna["rotulo"]
                for coluna in modelo["colunas"].values()
                if not coluna["obrigatoria"]
            ],
        }
        for modelo_id, modelo in MODELOS.items()
    ]
