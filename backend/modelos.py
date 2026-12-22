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
