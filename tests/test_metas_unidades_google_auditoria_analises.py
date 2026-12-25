"""Testes de meta x realizado, comparar unidades, importação do
Google Sheets, auditoria de ações e análises de decisão."""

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


def cadastrar(cliente, email="ana@alfa.com.br", nome="Ana",
              empresa="Empresa Alfa"):
    return cliente.post("/api/cadastro", json={
        "empresa": empresa, "nome": nome, "email": email,
        "senha": "senha-forte-123"})


def enviar(cliente, csrf, linhas, modelo, unidade=""):
    return cliente.post(
        "/api/processar",
        data={"planilha": (io.BytesIO(("\n".join(linhas)).encode()),
                           "planilha.csv"),
              "modelo": modelo, "unidade": unidade},
        headers={"X-CSRF-Token": csrf},
        content_type="multipart/form-data")


VENDAS = [
    "Data;Produto;Quantidade;Valor",
    "05/01/2026;Camiseta;2;200,00",
    "10/02/2026;Tênis;1;300,00",
]


# ---------- Meta x realizado ----------

def test_meta_com_realizado_e_percentual(cliente):
    csrf = cadastrar(cliente).get_json()["csrf"]
    enviar(cliente, csrf, VENDAS, "vendas")  # receita total 500
    resposta = cliente.put("/api/metas", json={
        "modelo": "vendas", "indicador": "Receita total",
        "valor_meta": 1000}, headers={"X-CSRF-Token": csrf})
    assert resposta.status_code == 200
    meta = resposta.get_json()["metas"][0]
    assert meta["realizado"] == 500.0
    assert meta["percentual"] == 50.0
    assert meta["formato"] == "moeda"
    # Validações e exclusão.
    assert cliente.put("/api/metas", json={
        "modelo": "vendas", "indicador": "Receita total", "valor_meta": 0},
        headers={"X-CSRF-Token": csrf}).status_code == 400
    assert cliente.put("/api/metas", json={
        "modelo": "inexistente", "indicador": "X", "valor_meta": 10},
        headers={"X-CSRF-Token": csrf}).status_code == 400
    assert cliente.delete(f"/api/metas/{meta['id']}",
                          headers={"X-CSRF-Token": csrf}).status_code == 200
    assert cliente.get("/api/metas").get_json()["metas"] == []


def test_meta_sem_relatorio_avisa_sem_inventar(cliente):
    csrf = cadastrar(cliente).get_json()["csrf"]
    cliente.put("/api/metas", json={
        "modelo": "vendas", "indicador": "Receita total",
        "valor_meta": 1000}, headers={"X-CSRF-Token": csrf})
    meta = cliente.get("/api/metas").get_json()["metas"][0]
    assert meta["realizado"] is None
    assert meta["percentual"] is None


# ---------- Comparar unidades ----------

def test_comparar_unidades_lado_a_lado(cliente):
    csrf = cadastrar(cliente).get_json()["csrf"]
    enviar(cliente, csrf, VENDAS, "vendas", unidade="Loja Centro")
    enviar(cliente, csrf, [
        "Data;Produto;Quantidade;Valor",
        "05/01/2026;Camiseta;1;100,00",
    ], "vendas", unidade="Loja Sul")
    # Relatório mais novo da Centro substitui o anterior na comparação.
    enviar(cliente, csrf, [
        "Data;Produto;Quantidade;Valor",
        "05/03/2026;Camiseta;4;800,00",
    ], "vendas", unidade="Loja Centro")
    dados = cliente.get("/api/comparar-unidades?modelo=vendas").get_json()
    assert [u["unidade"] for u in dados["unidades"]] == [
        "Loja Centro", "Loja Sul"]
    centro, sul = dados["unidades"]
    assert centro["kpis"]["Receita total"]["valor"] == 800.0
    assert sul["kpis"]["Receita total"]["valor"] == 100.0
    assert "Receita total" in dados["indicadores"]
    # Histórico guarda a unidade.
    historico = cliente.get("/api/historico").get_json()["relatorios"]
    assert {r["unidade"] for r in historico} == {"Loja Centro", "Loja Sul"}


# ---------- Google Sheets ----------

def test_google_extrair_id_e_recusar_link_estranho():
    import google_sheets
    planilha_id = "1AbCdEfGhIjKlMnOpQrStUvWxYz0123456789"
    assert google_sheets.extrair_id_planilha(
        f"https://docs.google.com/spreadsheets/d/{planilha_id}/edit#gid=0"
    ) == planilha_id
    assert google_sheets.extrair_id_planilha(planilha_id) == planilha_id
    # Nada de endereço qualquer: só docs.google.com.
    assert google_sheets.extrair_id_planilha(
        "https://exemplo.com/spreadsheets/d/" + planilha_id) is None
    assert google_sheets.extrair_id_planilha(
        "http://docs.google.com/spreadsheets/d/" + planilha_id) is None
    assert google_sheets.extrair_id_planilha("") is None
    assert google_sheets.extrair_id_planilha(None) is None


def test_google_baixar_csv_e_planilha_privada():
    import google_sheets

    class Resposta:
        def __init__(self, conteudo):
            self.conteudo = conteudo

        def read(self, _limite):
            return self.conteudo

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    csv = b"Data;Produto;Valor\n05/01/2026;Camiseta;100,00\n"
    assert google_sheets.baixar_csv_publico(
        "x" * 30, abrir=lambda url: Resposta(csv)) == csv
    # Planilha privada devolve HTML de login: aviso honesto.
    with pytest.raises(google_sheets.ErroGoogleSheets, match="compartilhada"):
        google_sheets.baixar_csv_publico(
            "x" * 30,
            abrir=lambda url: Resposta(b"<!DOCTYPE html><html>login"))


def test_importar_google_sheets_rota(cliente, monkeypatch):
    csrf = cadastrar(cliente).get_json()["csrf"]
    import google_sheets
    csv = ("\n".join(VENDAS)).encode()
    monkeypatch.setattr(google_sheets, "baixar_csv_publico",
                        lambda planilha_id: csv)
    link = ("https://docs.google.com/spreadsheets/d/"
            "1AbCdEfGhIjKlMnOpQrStUvWxYz0123456789/edit")
    resposta = cliente.post("/api/importar-google-sheets", json={
        "link": link, "modelo": "vendas", "unidade": "Loja Centro"},
        headers={"X-CSRF-Token": csrf})
    assert resposta.status_code == 200
    assert resposta.get_json()["relatorio_id"]
    assert resposta.get_json()["unidade"] == "Loja Centro"
    # Link inválido é recusado antes de baixar qualquer coisa.
    assert cliente.post("/api/importar-google-sheets", json={
        "link": "https://exemplo.com/planilha", "modelo": "vendas"},
        headers={"X-CSRF-Token": csrf}).status_code == 400
    status = cliente.get("/api/google/status").get_json()
    assert status["link_compartilhado"] is True


# ---------- Auditoria ----------

def test_auditoria_registra_acoes_e_so_dono_ve(cliente):
    csrf = cadastrar(cliente).get_json()["csrf"]
    dados = enviar(cliente, csrf, VENDAS, "vendas").get_json()
    cliente.put("/api/metas", json={
        "modelo": "vendas", "indicador": "Receita total",
        "valor_meta": 1000}, headers={"X-CSRF-Token": csrf})
    cliente.delete(f"/api/historico/{dados['relatorio_id']}",
                   headers={"X-CSRF-Token": csrf})
    registros = cliente.get("/api/auditoria").get_json()["registros"]
    acoes = [r["acao"] for r in registros]
    assert acoes == ["relatorio_excluido", "meta_definida",
                     "relatorio_gerado"]
    assert all(r["usuario_nome"] == "Ana" for r in registros)
    assert all(r["criado_em"] for r in registros)


# ---------- Análises de decisão ----------

def analise(resultado, titulo):
    return next(a for a in resultado["analises"] if a["titulo"] == titulo)


def test_analise_produto_lucrativo_e_parado():
    from processamento import processar
    resultado = processar(("\n".join([
        "Data;Produto;Quantidade;Valor;Custo total",
        "05/01/2026;Camiseta;10;1000,00;400,00",
        "06/01/2026;Boné;1;50,00;45,00",
    ])).encode(), "v.csv", "vendas")
    itens = analise(resultado, "Produto mais lucrativo x produto parado")["itens"]
    assert itens[0]["rotulo"] == "Mais lucrativo: Camiseta"
    assert itens[0]["valor"] == 600.0
    assert "margem 60,0%" in itens[0]["detalhe"]
    assert itens[-1]["rotulo"] == "Mais parado: Boné"


def test_analise_sem_custo_avisa_e_usa_receita():
    from processamento import processar
    resultado = processar(("\n".join(VENDAS)).encode(), "v.csv", "vendas")
    analise_produto = analise(resultado,
                              "Produto mais lucrativo x produto parado")
    assert "Custo total" in analise_produto["aviso"]
    assert analise_produto["itens"][0]["rotulo"].startswith("Maior receita")


def test_analise_dia_e_horario_maior_venda():
    from processamento import processar
    # 05/01/2026 é segunda-feira; 06/01 é terça.
    resultado = processar(("\n".join([
        "Data;Produto;Valor;Hora",
        "05/01/2026;Camiseta;100,00;10:00",
        "06/01/2026;Camiseta;300,00;14:30",
        "13/01/2026;Tênis;200,00;14:00",
    ])).encode(), "v.csv", "vendas")
    itens = analise(resultado, "Dia e horário de maior venda")["itens"]
    assert itens[0]["rotulo"] == "Melhor dia: terça-feira"
    assert itens[0]["valor"] == 500.0
    assert any(i["rotulo"] == "Horário de pico: 14h" for i in itens)
    # Sem coluna Hora: aviso honesto, sem inventar horário.
    sem_hora = processar(("\n".join(VENDAS)).encode(), "v.csv", "vendas")
    assert "Hora" in analise(sem_hora, "Dia e horário de maior venda")["aviso"]


def test_analise_clientes_que_atrasam():
    from processamento import processar
    hoje = date.today()
    vencida = (hoje - timedelta(days=10)).strftime("%d/%m/%Y")
    vencida2 = (hoje - timedelta(days=5)).strftime("%d/%m/%Y")
    resultado = processar(("\n".join([
        "Vencimento;Descrição;Cliente;Tipo;Valor;Status",
        f"{vencida};Mensalidade;Loja Alfa;Receber;1000,00;Pendente",
        f"{vencida2};Mensalidade;Loja Alfa;Receber;500,00;Pendente",
        f"{vencida};Serviço;Mercado Beta;Receber;200,00;Pendente",
        f"{vencida};Aluguel;Imobiliária;Pagar;1800,00;Pendente",
    ])).encode(), "f.csv", "financeiro")
    itens = analise(resultado, "Clientes que mais atrasam pagamento")["itens"]
    assert itens[0]["rotulo"] == "Loja Alfa"
    assert itens[0]["valor"] == 1500.0
    assert "maior atraso de 10 dia(s)" in itens[0]["detalhe"]


def test_analise_despesas_que_cresceram():
    from processamento import processar
    resultado = processar(("\n".join([
        "Data;Descrição;Categoria;Tipo;Valor",
        "05/01/2026;Aluguel;Estrutura;Despesa;1000,00",
        "06/01/2026;Anúncios;Marketing;Despesa;200,00",
        "05/02/2026;Aluguel;Estrutura;Despesa;1000,00",
        "06/02/2026;Anúncios;Marketing;Despesa;500,00",
        "07/02/2026;Honorários;Serviços;Receita;5000,00",
    ])).encode(), "c.csv", "contabilidade")
    itens = analise(resultado,
                    "Despesas que mais cresceram (vazamento)")["itens"]
    assert itens[0]["rotulo"] == "Marketing"
    assert itens[0]["valor"] == 300.0
    assert "+150,0%" in itens[0]["detalhe"]


def test_analise_prazos_da_semana_advocacia():
    from processamento import processar
    hoje = date.today()
    semana = (hoje + timedelta(days=3)).strftime("%d/%m/%Y")
    longe = (hoje + timedelta(days=30)).strftime("%d/%m/%Y")
    resultado = processar(("\n".join([
        "Processo;Cliente;Status;Prazo",
        f"001;Empresa Alfa;Em andamento;{semana}",
        f"002;João Silva;Em andamento;{longe}",
        f"003;Maria Souza;Encerrado;{semana}",
    ])).encode(), "a.csv", "advocacia")
    analise_prazos = analise(resultado, "Prazos e vencimentos da semana")
    assert len(analise_prazos["itens"]) == 1
    assert "Empresa Alfa" in analise_prazos["itens"][0]["rotulo"]


def test_analise_previsao_estimativa_e_base_curta():
    from processamento import processar
    resultado = processar(("\n".join([
        "Data;Produto;Valor",
        "05/01/2026;Camiseta;100,00",
        "05/02/2026;Camiseta;200,00",
        "05/03/2026;Camiseta;300,00",
    ])).encode(), "v.csv", "vendas")
    previsao = analise(resultado, "Previsão do próximo mês (estimativa)")
    # Média 200 + tendência +100 = 300, rotulado como estimativa.
    assert previsao["itens"][0]["valor"] == 300.0
    assert "abr/26" in previsao["itens"][0]["rotulo"]
    assert "não é garantia" in previsao["descricao"]
    # Com 2 meses não prevê: aviso honesto.
    curto = processar(("\n".join(VENDAS)).encode(), "v.csv", "vendas")
    assert "3 meses" in analise(
        curto, "Previsão do próximo mês (estimativa)")["aviso"]


# ---------- Análises generalizadas ----------

VENDAS_COMPLETA = [
    "Data;Produto;Quantidade;Valor;Vendedor;Cliente;Canal",
    "05/01/2026;Camiseta;2;200,00;Ana;Loja Alfa;Loja física",
    "06/01/2026;Boné;1;50,00;Bruno;Mercado Beta;WhatsApp",
    "10/02/2026;Camiseta;1;100,00;Ana;Loja Alfa;WhatsApp",
    "20/03/2026;Camiseta;3;300,00;Ana;Loja Alfa;WhatsApp",
]


def test_ranking_vendedores_e_ticket_por_canal():
    from processamento import processar
    resultado = processar(("\n".join(VENDAS_COMPLETA)).encode(),
                          "v.csv", "vendas")
    ranking = analise(resultado, "Ranking de vendedores/equipe")["itens"]
    assert ranking[0]["rotulo"] == "Ana"
    assert ranking[0]["valor"] == 600.0
    ticket = analise(resultado, "Ticket médio por canal")["itens"]
    assert ticket[0]["rotulo"] == "Loja física"
    assert ticket[0]["valor"] == 200.0


def test_clientes_inativos_que_sumiram():
    from processamento import processar
    resultado = processar(("\n".join(VENDAS_COMPLETA)).encode(),
                          "v.csv", "vendas")
    itens = analise(resultado, "Clientes inativos que sumiram")["itens"]
    assert len(itens) == 1
    assert itens[0]["rotulo"] == "Mercado Beta"
    assert itens[0]["valor"] > 60
    # Sem coluna Cliente: aviso honesto.
    sem_cliente = processar(("\n".join(VENDAS)).encode(), "v.csv", "vendas")
    assert "Cliente" in analise(
        sem_cliente, "Clientes inativos que sumiram")["aviso"]


def test_itens_acabando_x_encalhados_estoque():
    from processamento import processar
    resultado = processar(("\n".join([
        "Produto;Quantidade em estoque;Estoque mínimo;Custo unitário",
        "Camiseta;100;30;25,00",
        "Tênis;2;20;180,00",
        "Boné;0;10;18,00",
    ])).encode(), "e.csv", "estoque")
    itens = analise(resultado, "Itens acabando x encalhados")["itens"]
    rotulos = [i["rotulo"] for i in itens]
    assert "Acabando: Boné" in rotulos
    assert "Acabando: Tênis" in rotulos
    assert rotulos[-1] == "Encalhado: Camiseta"
    assert itens[-1]["valor"] == 2500.0


def test_sazonalidade_e_resumo_da_semana():
    from processamento import processar
    resultado = processar(("\n".join(VENDAS_COMPLETA)).encode(),
                          "v.csv", "vendas")
    sazonalidade = analise(resultado, "Sazonalidade por mês")["itens"]
    assert sazonalidade[0]["rotulo"] == "Mês mais forte: mar/26"
    assert sazonalidade[0]["valor"] == 300.0
    resumo = analise(resultado, "Resumo da semana")["itens"]
    assert "receita somou R$ 300,00" in resumo[0]["rotulo"]
    assert resumo[0]["valor"] == 300.0
