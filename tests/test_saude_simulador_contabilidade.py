"""Testes da leva de decisão e da contabilidade terceirizada.

Saúde financeira 0-10, simulador "e se", comparar com o passado,
qualidade da planilha, planilhas-modelo e os serviços para escritório
que atende várias empresas: carteira, documentos, obrigações,
fechamento mensal, honorários, tarefas e PDF do cliente.
"""

import io
import os
import sys
from datetime import date, timedelta

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))


@pytest.fixture()
def cliente(tmp_path, monkeypatch):
    monkeypatch.setenv("AURIMETRICS_BANCO", str(tmp_path / "teste.db"))
    import banco
    banco.inicializar()
    import app as servidor
    servidor.app.config["TESTING"] = True
    with servidor.app.test_client() as cliente_teste:
        yield cliente_teste


def cadastrar(cliente, email="ana@escritorio.com.br", nome="Ana",
              empresa="Escritório Alfa"):
    return cliente.post("/api/cadastro", json={
        "empresa": empresa, "nome": nome, "email": email,
        "senha": "senha-forte-123"})


def enviar(cliente, csrf, linhas, modelo):
    return cliente.post(
        "/api/processar",
        data={"planilha": (io.BytesIO(("\n".join(linhas)).encode()),
                           "planilha.csv"),
              "modelo": modelo},
        headers={"X-CSRF-Token": csrf},
        content_type="multipart/form-data")


VENDAS = [
    "Data;Produto;Categoria;Quantidade;Valor;Custo total",
    "05/01/2026;Camiseta;Vestuário;2;200,00;80,00",
    "10/02/2026;Tênis;Calçados;1;300,00;120,00",
    "15/03/2026;Camiseta;Vestuário;4;600,00;240,00",
]


# ---------- Qualidade da planilha ----------

def test_qualidade_aponta_duplicados_faltantes_e_datas(cliente):
    csrf = cadastrar(cliente).get_json()["csrf"]
    resposta = enviar(cliente, csrf, [
        "Data;Produto;Quantidade;Valor",
        "05/01/2026;Camiseta;2;200,00",
        "05/01/2026;Camiseta;2;200,00",      # duplicada (linha 3)
        "99/99/2026;Tênis;1;300,00",          # data errada (linha 4)
        "10/02/2026;;1;150,00",               # produto faltando (linha 5)
        "12/02/2026;Boné;1;abc",              # número errado (linha 6)
        "15/02/2026;Meia;-2;50,00",           # negativo (linha 7)
    ], "vendas")
    assert resposta.status_code == 200
    qualidade = resposta.get_json()["qualidade"]
    tipos = {p["tipo"]: p for p in qualidade["problemas"]}
    assert tipos["duplicadas"]["linhas"] == [3]
    assert tipos["data_errada"]["linhas"] == [4]
    assert tipos["faltando"]["linhas"] == [5]
    assert tipos["numero_errado"]["linhas"] == [6]
    assert tipos["negativo"]["linhas"] == [7]
    assert qualidade["linhas_com_problema"] == 5
    assert qualidade["total_linhas"] == 6


def test_qualidade_planilha_limpa_sem_problema(cliente):
    csrf = cadastrar(cliente).get_json()["csrf"]
    qualidade = enviar(cliente, csrf, VENDAS, "vendas") \
        .get_json()["qualidade"]
    assert qualidade["problemas"] == []
    assert qualidade["linhas_com_problema"] == 0
    assert "Nenhum problema" in qualidade["resumo"]


# ---------- Saúde financeira ----------

def test_saude_nota_com_motivos(cliente):
    csrf = cadastrar(cliente).get_json()["csrf"]
    saude = enviar(cliente, csrf, VENDAS, "vendas").get_json()["saude"]
    assert 0 <= saude["nota"] <= 10
    nomes = {c["nome"] for c in saude["componentes"]}
    assert "Crescimento da receita" in nomes
    assert "Margem sobre a receita" in nomes
    assert "Qualidade dos dados" in nomes
    assert all(c["motivo"] for c in saude["componentes"])
    assert saude["leitura"]


def test_saude_contabilidade_despesa_maior_que_receita(cliente):
    csrf = cadastrar(cliente).get_json()["csrf"]
    saude = enviar(cliente, csrf, [
        "Data;Descrição;Tipo;Valor",
        "05/01/2026;Honorários;Receita;1000,00",
        "10/01/2026;Aluguel;Despesa;1800,00",
    ], "contabilidade").get_json()["saude"]
    componente = next(c for c in saude["componentes"]
                      if c["nome"] == "Saldo sobre as receitas")
    assert componente["positivo"] is False
    assert saude["nota"] < 6


def test_saude_sem_dados_avisa_sem_inventar():
    import pandas as pd
    from decisoes import saude_financeira
    df = pd.DataFrame({"funcionario": ["Ana"], "salario": [3000]})
    saude = saude_financeira(df, "rh", qualidade=None)
    assert saude["nota"] is None
    assert saude["aviso"]


# ---------- Simulador "e se" ----------

def test_simulador_cenarios_e_base_real(cliente):
    csrf = cadastrar(cliente).get_json()["csrf"]
    simulador = enviar(cliente, csrf, VENDAS, "vendas") \
        .get_json()["simulador"]
    # Receita 1100, custo 440, resultado 660.
    assert simulador["receita_atual"] == 1100.0
    assert simulador["despesa_atual"] == 440.0
    assert simulador["resultado_atual"] == 660.0
    cenarios = {c["nome"]: c for c in simulador["cenarios"]}
    assert cenarios["Vender 10% mais"]["resultado"] == 770.0
    assert cenarios["Cortar 10% da despesa"]["resultado"] == 704.0
    assert cenarios["Os dois juntos"]["resultado"] == 814.0


def test_simulador_sem_custo_avisa(cliente):
    csrf = cadastrar(cliente).get_json()["csrf"]
    simulador = enviar(cliente, csrf, [
        "Data;Produto;Valor",
        "05/01/2026;Camiseta;200,00",
    ], "vendas").get_json()["simulador"]
    assert simulador["despesa_atual"] is None
    assert simulador["resultado_atual"] is None
    assert "Custo total" in simulador["aviso"]


def test_simular_funcao_pura():
    from decisoes import simular
    assert simular(1000, 600, 10, 10) == {
        "receita": 1100.0, "despesa": 540.0, "resultado": 560.0}
    assert simular(None, 600)["resultado"] is None


# ---------- Comparar com o próprio passado ----------

def test_comparar_com_passado_melhor_pior_e_mudanca(cliente):
    csrf = cadastrar(cliente).get_json()["csrf"]
    analises = enviar(cliente, csrf, VENDAS, "vendas") \
        .get_json()["analises"]
    passado = next(a for a in analises
                   if a["titulo"] == "Comparar com o próprio passado")
    rotulos = [item["rotulo"] for item in passado["itens"]]
    assert any("Melhor mês: mar/26" in r for r in rotulos)
    assert any("Pior mês: jan/26" in r for r in rotulos)
    assert any("Diferença entre os dois" in r for r in rotulos)
    assert any("puxou para cima" in r for r in rotulos)


def test_comparar_com_passado_um_mes_so_avisa(cliente):
    csrf = cadastrar(cliente).get_json()["csrf"]
    analises = enviar(cliente, csrf, [
        "Data;Produto;Valor",
        "05/01/2026;Camiseta;200,00",
    ], "vendas").get_json()["analises"]
    passado = next(a for a in analises
                   if a["titulo"] == "Comparar com o próprio passado")
    assert passado["aviso"]


# ---------- Planilhas-modelo prontas ----------

def test_planilha_modelo_baixa_e_processa(cliente):
    csrf = cadastrar(cliente).get_json()["csrf"]
    resposta = cliente.get("/api/modelos/contabilidade/planilha-modelo")
    assert resposta.status_code == 200
    assert resposta.data[:2] == b"PK"  # arquivo .xlsx
    # O modelo baixado entra no próprio processamento sem erro.
    processada = cliente.post(
        "/api/processar",
        data={"planilha": (io.BytesIO(resposta.data), "modelo.xlsx"),
              "modelo": "contabilidade"},
        headers={"X-CSRF-Token": csrf},
        content_type="multipart/form-data")
    assert processada.status_code == 200
    assert cliente.get(
        "/api/modelos/inexistente/planilha-modelo").status_code == 404


def test_planilha_modelo_exige_login(cliente):
    assert cliente.get(
        "/api/modelos/vendas/planilha-modelo").status_code == 401


# ---------- Contabilidade terceirizada ----------

def criar_cliente(cliente, csrf, nome="Loja Beta", **extras):
    corpo = {"nome": nome, "regime": "Simples Nacional",
             "honorario_mensal": 1500, "dia_vencimento_honorario": 10,
             "documentos_esperados": "Extrato bancário, Notas fiscais"}
    corpo.update(extras)
    resposta = cliente.post("/api/contabilidade/clientes", json=corpo,
                            headers={"X-CSRF-Token": csrf})
    assert resposta.status_code == 201, resposta.get_json()
    return resposta.get_json()["cliente"]


def test_carteira_documentos_e_pendencias(cliente):
    csrf = cadastrar(cliente).get_json()["csrf"]
    beta = criar_cliente(cliente, csrf)
    criar_cliente(cliente, csrf, nome="Padaria Sol",
                  documentos_esperados="")
    hoje = date.today()
    competencia = f"{hoje.year:04d}-{hoje.month:02d}"
    resposta = cliente.post("/api/contabilidade/documentos", json={
        "cliente_id": beta["id"], "competencia": competencia,
        "tipo_documento": "extrato bancário"},
        headers={"X-CSRF-Token": csrf})
    assert resposta.status_code == 201
    carteira = cliente.get(
        f"/api/contabilidade/carteira?competencia={competencia}") \
        .get_json()
    assert carteira["resumo"] == {"clientes": 2, "em_dia": 1,
                                  "com_pendencia": 1}
    item = next(c for c in carteira["carteira"]
                if c["nome"] == "Loja Beta")
    assert item["documentos"]["faltando"] == ["Notas fiscais"]
    assert item["em_dia"] is False
    # Validações.
    assert cliente.post("/api/contabilidade/clientes", json={"nome": "X"},
                        headers={"X-CSRF-Token": csrf}).status_code == 400
    assert cliente.post("/api/contabilidade/documentos", json={
        "cliente_id": 9999, "competencia": competencia,
        "tipo_documento": "Extrato"},
        headers={"X-CSRF-Token": csrf}).status_code == 404
    assert cliente.get(
        "/api/contabilidade/carteira?competencia=2026-13") \
        .status_code == 400


def test_obrigacoes_calendario_e_atraso(cliente):
    csrf = cadastrar(cliente).get_json()["csrf"]
    beta = criar_cliente(cliente, csrf)
    ontem = (date.today() - timedelta(days=1)).isoformat()
    competencia = ontem[:7]
    resposta = cliente.post("/api/contabilidade/obrigacoes", json={
        "cliente_id": beta["id"], "titulo": "DAS do Simples",
        "tipo": "imposto", "competencia": competencia,
        "vencimento": ontem}, headers={"X-CSRF-Token": csrf})
    assert resposta.status_code == 201
    obrigacao_id = resposta.get_json()["obrigacao_id"]
    dados = cliente.get(
        f"/api/contabilidade/obrigacoes?competencia={competencia}") \
        .get_json()
    assert dados["resumo"]["atrasadas"] == 1
    assert dados["obrigacoes"][0]["situacao"] == "atrasada"
    # Concluir tira do atraso.
    assert cliente.patch(
        f"/api/contabilidade/obrigacoes/{obrigacao_id}",
        json={"status": "concluida"},
        headers={"X-CSRF-Token": csrf}).status_code == 200
    dados = cliente.get(
        f"/api/contabilidade/obrigacoes?competencia={competencia}") \
        .get_json()
    assert dados["resumo"] == {"pendentes": 0, "atrasadas": 0,
                               "vencem_hoje": 0}
    assert cliente.post("/api/contabilidade/obrigacoes", json={
        "cliente_id": beta["id"], "titulo": "X", "tipo": "imposto",
        "competencia": competencia, "vencimento": "31/12/2026"},
        headers={"X-CSRF-Token": csrf}).status_code == 400


def test_fechamento_mensal_checklist(cliente):
    csrf = cadastrar(cliente).get_json()["csrf"]
    beta = criar_cliente(cliente, csrf)
    competencia = "2026-01"
    for documento in ("Extrato bancário", "Notas fiscais"):
        cliente.post("/api/contabilidade/documentos", json={
            "cliente_id": beta["id"], "competencia": competencia,
            "tipo_documento": documento},
            headers={"X-CSRF-Token": csrf})
    fechamento = cliente.get(
        f"/api/contabilidade/fechamento?cliente_id={beta['id']}"
        f"&competencia={competencia}").get_json()["fechamento"]
    itens = {i["chave"]: i for i in fechamento["itens"]}
    assert itens["documentos"]["concluido"] is True
    assert itens["obrigacoes"]["concluido"] is False  # nenhuma cadastrada
    assert itens["lancamentos_conferidos"]["origem"] == "manual"
    assert fechamento["fechado"] is False
    # Item manual marca e desmarca; automático não aceita marcação.
    resposta = cliente.put("/api/contabilidade/fechamento", json={
        "cliente_id": beta["id"], "competencia": competencia,
        "item": "lancamentos_conferidos", "concluido": True},
        headers={"X-CSRF-Token": csrf})
    assert resposta.status_code == 200
    itens = {i["chave"]: i
             for i in resposta.get_json()["fechamento"]["itens"]}
    assert itens["lancamentos_conferidos"]["concluido"] is True
    assert cliente.put("/api/contabilidade/fechamento", json={
        "cliente_id": beta["id"], "competencia": competencia,
        "item": "documentos", "concluido": True},
        headers={"X-CSRF-Token": csrf}).status_code == 400


def test_honorarios_gerar_pagar_e_resumo(cliente):
    csrf = cadastrar(cliente).get_json()["csrf"]
    beta = criar_cliente(cliente, csrf)
    criar_cliente(cliente, csrf, nome="Padaria Sol", honorario_mensal=900,
                  dia_vencimento_honorario=31)
    competencia = "2020-02"  # passado: nasce atrasado; fev tem 29 dias
    dados = cliente.post("/api/contabilidade/honorarios/gerar",
                         json={"competencia": competencia},
                         headers={"X-CSRF-Token": csrf}).get_json()
    assert dados["criados"] == 2
    assert dados["resumo"]["total_cobrado"] == 2400.0
    assert dados["resumo"]["quantidade_atrasada"] == 2
    vencimentos = {h["cliente_nome"]: h["vencimento"]
                   for h in dados["honorarios"]}
    assert vencimentos["Padaria Sol"] == "2020-02-29"
    # Gerar de novo não duplica.
    dados = cliente.post("/api/contabilidade/honorarios/gerar",
                         json={"competencia": competencia},
                         headers={"X-CSRF-Token": csrf}).get_json()
    assert dados["criados"] == 0
    # Pagar um deles atualiza o resumo e a receita por cliente.
    honorario_beta = next(h for h in dados["honorarios"]
                          if h["cliente_nome"] == "Loja Beta")
    assert cliente.patch(
        f"/api/contabilidade/honorarios/{honorario_beta['id']}",
        json={"pago": True, "forma_pagamento": "Pix"},
        headers={"X-CSRF-Token": csrf}).status_code == 200
    resumo = cliente.get(
        f"/api/contabilidade/honorarios?competencia={competencia}") \
        .get_json()["resumo"]
    assert resumo["total_recebido"] == 1500.0
    assert resumo["total_atrasado"] == 900.0
    assert resumo["receita_por_cliente"][0]["cliente_nome"] == "Loja Beta"
    assert beta["id"]


def test_tarefas_equipe_por_cliente_e_prazo(cliente):
    csrf = cadastrar(cliente).get_json()["csrf"]
    beta = criar_cliente(cliente, csrf)
    ontem = (date.today() - timedelta(days=2)).isoformat()
    resposta = cliente.post("/api/contabilidade/tarefas", json={
        "cliente_id": beta["id"], "titulo": "Conferir notas do mês",
        "prazo": ontem, "prioridade": "alta"},
        headers={"X-CSRF-Token": csrf})
    assert resposta.status_code == 201
    dados = cliente.get("/api/contabilidade/tarefas?abertas=1").get_json()
    assert dados["resumo"] == {"abertas": 1, "atrasadas": 1}
    tarefa_id = dados["tarefas"][0]["id"]
    cliente.patch(f"/api/contabilidade/tarefas/{tarefa_id}",
                  json={"status": "concluida"},
                  headers={"X-CSRF-Token": csrf})
    assert cliente.get("/api/contabilidade/tarefas?abertas=1") \
        .get_json()["resumo"]["abertas"] == 0
    # Responsável precisa ser da equipe do escritório.
    assert cliente.post("/api/contabilidade/tarefas", json={
        "cliente_id": beta["id"], "titulo": "Outra", "prazo": ontem,
        "responsavel_id": 9999},
        headers={"X-CSRF-Token": csrf}).status_code == 400


def test_relatorio_pdf_para_cliente_do_escritorio(cliente):
    csrf = cadastrar(cliente).get_json()["csrf"]
    beta = criar_cliente(cliente, csrf)
    competencia = "2026-01"
    cliente.post("/api/contabilidade/honorarios/gerar",
                 json={"competencia": competencia},
                 headers={"X-CSRF-Token": csrf})
    resultado = enviar(cliente, csrf, VENDAS, "vendas").get_json()
    resposta = cliente.post("/api/contabilidade/relatorio-cliente", json={
        "cliente_id": beta["id"], "competencia": competencia,
        "resultado": resultado}, headers={"X-CSRF-Token": csrf})
    assert resposta.status_code == 200
    assert resposta.data[:4] == b"%PDF"
    assert cliente.post("/api/contabilidade/relatorio-cliente", json={
        "cliente_id": 9999, "competencia": competencia},
        headers={"X-CSRF-Token": csrf}).status_code == 404


def test_isolamento_entre_escritorios(cliente):
    csrf_alfa = cadastrar(cliente).get_json()["csrf"]
    beta = criar_cliente(cliente, csrf_alfa)
    cliente.post("/api/sair", headers={"X-CSRF-Token": csrf_alfa})
    csrf_outro = cadastrar(cliente, email="bia@outro.com.br", nome="Bia",
                           empresa="Escritório Bia").get_json()["csrf"]
    # O outro escritório não enxerga nem mexe na carteira da Alfa.
    assert cliente.get("/api/contabilidade/clientes") \
        .get_json()["clientes"] == []
    assert cliente.get(
        f"/api/contabilidade/fechamento?cliente_id={beta['id']}"
        "&competencia=2026-01").status_code == 404
    assert cliente.patch(f"/api/contabilidade/clientes/{beta['id']}",
                         json={"nome": "Invadido"},
                         headers={"X-CSRF-Token": csrf_outro}) \
        .status_code == 404
    assert cliente.delete(f"/api/contabilidade/clientes/{beta['id']}",
                          headers={"X-CSRF-Token": csrf_outro}) \
        .status_code == 404
    assert cliente.post("/api/contabilidade/documentos", json={
        "cliente_id": beta["id"], "competencia": "2026-01",
        "tipo_documento": "Extrato"},
        headers={"X-CSRF-Token": csrf_outro}).status_code == 404


def test_permissoes_leitor_so_consulta(cliente, monkeypatch):
    csrf = cadastrar(cliente).get_json()["csrf"]
    beta = criar_cliente(cliente, csrf)
    # Convida um leitor e aceita o convite capturando o token do e-mail.
    import app as servidor
    tokens = {}
    monkeypatch.setattr(
        servidor.email_envio, "enviar_convite",
        lambda email, empresa, papel, token: tokens.update(
            {email: token}) or True)
    cliente.post("/api/equipe/convites",
                 json={"email": "leitor@escritorio.com.br",
                       "papel": "leitor"},
                 headers={"X-CSRF-Token": csrf})
    cliente.post("/api/sair", headers={"X-CSRF-Token": csrf})
    aceito = cliente.post("/api/convites/aceitar", json={
        "token": tokens["leitor@escritorio.com.br"], "nome": "Leo Leitor",
        "senha": "senha-forte-456"})
    assert aceito.status_code == 201
    csrf_leitor = aceito.get_json()["csrf"]
    # Consulta pode; registrar e excluir não.
    assert cliente.get("/api/contabilidade/carteira").status_code == 200
    assert cliente.post("/api/contabilidade/clientes",
                        json={"nome": "Nova Loja"},
                        headers={"X-CSRF-Token": csrf_leitor}) \
        .status_code == 403
    assert cliente.delete(f"/api/contabilidade/clientes/{beta['id']}",
                          headers={"X-CSRF-Token": csrf_leitor}) \
        .status_code == 403
    assert cliente.post("/api/contabilidade/honorarios/gerar",
                        json={"competencia": "2026-01"},
                        headers={"X-CSRF-Token": csrf_leitor}) \
        .status_code == 403
