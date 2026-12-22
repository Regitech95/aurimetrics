"""Testes do cálculo dos dashboards (sem subir o servidor)."""

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))

from processamento import ErroPlanilha, processar  # noqa: E402


def csv(linhas):
    return ("\n".join(linhas)).encode("utf-8")


def kpi(resultado, rotulo):
    return next(k["valor"] for k in resultado["kpis"] if k["rotulo"] == rotulo)


def test_vendas_calcula_receita_e_ticket():
    planilha = csv([
        "Data;Produto;Categoria;Vendedor;Quantidade;Valor",
        "05/01/2026;Camiseta;Vestuário;Ana;2;100,00",
        "15/02/2026;Tênis;Calçados;Bruno;1;300,00",
        "20/02/2026;Camiseta;Vestuário;Ana;1;50,00",
    ])
    resultado = processar(planilha, "vendas.csv", "vendas")
    assert kpi(resultado, "Receita total") == 450.00
    assert kpi(resultado, "Vendas realizadas") == 3
    assert kpi(resultado, "Itens vendidos") == 4
    assert kpi(resultado, "Ticket médio") == 150.00
    # Jan e fev separados, em ordem cronológica.
    receita_mes = resultado["graficos"][0]
    assert receita_mes["rotulos"] == ["jan/26", "fev/26"]
    assert receita_mes["series"][0]["valores"] == [100.00, 350.00]


def test_vendas_aceita_colunas_sem_acento_e_alias():
    planilha = csv([
        "data da venda,item,regiao,valor total",
        "2026-01-05,Camiseta,Sudeste,80.50",
    ])
    resultado = processar(planilha, "vendas.csv", "vendas")
    assert kpi(resultado, "Receita total") == 80.50


def test_contabilidade_separa_receitas_e_despesas():
    planilha = csv([
        "Data;Descrição;Categoria;Tipo;Valor",
        "05/01/2026;Honorários;Serviços;Receita;1000,00",
        "10/01/2026;Aluguel;Estrutura;Despesa;400,00",
        "05/02/2026;Honorários;Serviços;Receita;500,00",
    ])
    resultado = processar(planilha, "financeiro.csv", "contabilidade")
    assert kpi(resultado, "Receitas") == 1500.00
    assert kpi(resultado, "Despesas") == 400.00
    assert kpi(resultado, "Saldo do período") == 1100.00
    fluxo = resultado["graficos"][0]
    assert fluxo["rotulos"] == ["jan/26", "fev/26"]
    assert fluxo["series"][0]["valores"] == [1000.00, 500.00]
    assert fluxo["series"][1]["valores"] == [400.00, 0]


def test_advocacia_conta_ativos_e_honorarios():
    planilha = csv([
        "Processo;Cliente;Área;Status;Honorários",
        "001;Empresa Alfa;Cível;Em andamento;10000,00",
        "002;João Silva;Trabalhista;Encerrado;5000,00",
        "003;Maria Souza;Família;Em andamento;7000,00",
    ])
    resultado = processar(planilha, "processos.csv", "advocacia")
    assert kpi(resultado, "Processos cadastrados") == 3
    assert kpi(resultado, "Processos ativos") == 2
    assert kpi(resultado, "Honorários previstos") == 22000.00


def test_coluna_obrigatoria_faltando():
    planilha = csv([
        "Data;Produto",
        "05/01/2026;Camiseta",
    ])
    with pytest.raises(ErroPlanilha, match="Valor"):
        processar(planilha, "vendas.csv", "vendas")


def test_arquivo_invalido():
    with pytest.raises(ErroPlanilha):
        processar(b"isto nao e uma planilha", "vendas.xlsx", "vendas")


def test_extensao_nao_suportada():
    with pytest.raises(ErroPlanilha, match="Formato não suportado"):
        processar(b"qualquer coisa", "documento.pdf", "vendas")


def test_modelo_desconhecido():
    with pytest.raises(ErroPlanilha, match="Modelo"):
        processar(csv(["a;b", "1;2"]), "x.csv", "inexistente")


def test_planilha_vazia():
    with pytest.raises(ErroPlanilha, match="nenhuma linha"):
        processar(csv(["Data;Produto;Valor"]), "vendas.csv", "vendas")


def test_financeiro_contas_a_pagar_e_receber():
    planilha = csv([
        "Vencimento;Descrição;Categoria;Tipo;Valor;Status",
        "10/01/2026;Mensalidade A;Clientes;Receber;1000,00;Recebido",
        "10/02/2026;Mensalidade A;Clientes;Receber;1000,00;Pendente",
        "15/02/2026;Aluguel;Estrutura;Pagar;600,00;Pendente",
        "20/02/2026;Fornecedor;Operação;Pagar;200,00;Pago",
    ])
    resultado = processar(planilha, "contas.csv", "financeiro")
    assert kpi(resultado, "A receber (em aberto)") == 1000.00
    assert kpi(resultado, "A pagar (em aberto)") == 600.00
    assert kpi(resultado, "Saldo previsto") == 400.00
    assert resultado["tabela"]["titulo"] == "Próximos vencimentos em aberto"
    assert resultado["tabela"]["total_linhas"] == 2


def test_estoque_valor_e_reposicao():
    planilha = csv([
        "Produto;Categoria;Estoque;Estoque mínimo;Custo unitário;Fornecedor",
        "Camiseta;Vestuário;100;30;25,00;Confecção Sul",
        "Tênis;Calçados;5;20;180,00;Esporte Total",
        "Boné;Vestuário;0;10;18,00;Confecção Sul",
    ])
    resultado = processar(planilha, "estoque.csv", "estoque")
    assert kpi(resultado, "Itens cadastrados") == 3
    assert kpi(resultado, "Unidades em estoque") == 105
    assert kpi(resultado, "Valor em estoque") == 3400.00
    assert kpi(resultado, "Abaixo do mínimo") == 2
    # Reposição lista tênis e boné.
    assert resultado["tabela"]["total_linhas"] == 2


def test_rh_folha_e_ativos():
    planilha = csv([
        "Colaborador;Setor;Cargo;Admissão;Salário;Status",
        "Ana;Comercial;Vendedora;10/01/2025;3000,00;Ativo",
        "Bruno;Comercial;Gerente;15/03/2024;7000,00;Ativo",
        "Elisa;Financeiro;Analista;05/05/2023;4000,00;Desligado",
    ])
    resultado = processar(planilha, "rh.csv", "rh")
    assert kpi(resultado, "Funcionários ativos") == 2
    assert kpi(resultado, "Folha salarial mensal") == 10000.00
    assert kpi(resultado, "Salário médio (ativos)") == 5000.00


def test_marketing_investimento_e_retorno():
    planilha = csv([
        "Data;Campanha;Canal;Investimento;Cliques;Conversões;Receita gerada",
        "05/01/2026;Verão;Instagram;800,00;2400;80;4000,00",
        "10/02/2026;Busca;Google;200,00;600;20;1000,00",
    ])
    resultado = processar(planilha, "campanhas.csv", "marketing")
    assert kpi(resultado, "Investimento total") == 1000.00
    assert kpi(resultado, "Conversões") == 100
    assert kpi(resultado, "Custo por conversão") == 10.00
    assert kpi(resultado, "Retorno sobre investimento") == 5.00


def test_atendimento_resolucao_e_satisfacao():
    planilha = csv([
        "Data;Cliente;Canal;Atendente;Assunto;Status;Tempo de resposta (h);Satisfação",
        "05/01/2026;Loja Alfa;WhatsApp;Ana;Dúvida;Resolvido;1;5",
        "06/01/2026;Mercado Beta;E-mail;Bruno;Troca;Resolvido;3;3",
        "07/01/2026;Padaria Sol;WhatsApp;Ana;Orçamento;Em andamento;2;",
    ])
    resultado = processar(planilha, "atendimento.csv", "atendimento")
    assert kpi(resultado, "Atendimentos") == 3
    assert kpi(resultado, "Resolvidos") == 2
    assert kpi(resultado, "Taxa de resolução") == 66.7
    assert kpi(resultado, "Tempo médio de resposta (h)") == 2.00
    assert kpi(resultado, "Satisfação média") == 4.00


def test_relatorio_pdf_gera_arquivo_valido():
    from relatorio import gerar_pdf

    planilha = csv([
        "Data;Produto;Categoria;Quantidade;Valor",
        "05/01/2026;Camiseta;Vestuário;2;100,00",
        "15/02/2026;Tênis;Calçados;1;300,00",
    ])
    resultado = processar(planilha, "vendas.csv", "vendas")
    pdf = gerar_pdf(resultado)
    assert pdf.startswith(b"%PDF")
    assert len(pdf) > 2000
