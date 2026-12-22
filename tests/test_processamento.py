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
