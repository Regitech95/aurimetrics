"""Testes de login, isolamento entre empresas, histórico, comparação
de períodos e alertas automáticos, usando o cliente de teste do Flask
com um banco temporário por teste."""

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


def cadastrar(cliente, empresa="Empresa Alfa", email="ana@alfa.com.br",
              senha="senha-forte-123", nome="Ana"):
    resposta = cliente.post("/api/cadastro", json={
        "empresa": empresa, "nome": nome, "email": email, "senha": senha,
    })
    return resposta


def entrar(cliente, email="ana@alfa.com.br", senha="senha-forte-123"):
    return cliente.post("/api/login", json={"email": email, "senha": senha})


def enviar_planilha(cliente, csrf, linhas, modelo, nome="planilha.csv"):
    conteudo = ("\n".join(linhas)).encode("utf-8")
    return cliente.post(
        "/api/processar",
        data={"planilha": (io.BytesIO(conteudo), nome), "modelo": modelo},
        headers={"X-CSRF-Token": csrf},
        content_type="multipart/form-data",
    )


VENDAS = [
    "Data;Produto;Quantidade;Valor",
    "05/01/2026;Camiseta;2;100,00",
    "10/02/2026;Tênis;1;300,00",
    "20/02/2026;Camiseta;1;50,00",
]


# ---------- Cadastro e login ----------

def test_cadastro_cria_empresa_e_abre_sessao(cliente):
    resposta = cadastrar(cliente)
    assert resposta.status_code == 201
    dados = resposta.get_json()
    assert dados["empresa"]["nome"] == "Empresa Alfa"
    assert dados["usuario"]["email"] == "ana@alfa.com.br"
    assert dados["csrf"]
    # Cookie de sessão HttpOnly, sem o token exposto ao JavaScript.
    cookie = resposta.headers.get("Set-Cookie", "")
    assert "aurimetrics_sessao=" in cookie
    assert "HttpOnly" in cookie
    eu = cliente.get("/api/eu")
    assert eu.status_code == 200
    assert eu.get_json()["empresa"]["nome"] == "Empresa Alfa"


def test_cadastro_valida_campos_e_senha_curta(cliente):
    assert cadastrar(cliente, empresa="").status_code == 400
    assert cadastrar(cliente, email="sem-arroba").status_code == 400
    resposta = cadastrar(cliente, senha="curta")
    assert resposta.status_code == 400
    assert "10 caracteres" in resposta.get_json()["erro"]


def test_cadastro_email_repetido(cliente):
    assert cadastrar(cliente).status_code == 201
    resposta = cadastrar(cliente, empresa="Outra Empresa")
    assert resposta.status_code == 409


def test_login_certo_e_errado(cliente):
    cadastrar(cliente)
    cliente.post("/api/sair", headers={
        "X-CSRF-Token": cliente.get("/api/eu").get_json()["csrf"]})
    assert cliente.get("/api/eu").status_code == 401

    errada = entrar(cliente, senha="senha-errada-123")
    assert errada.status_code == 401
    # E-mail inexistente recebe a mesma resposta da senha errada.
    inexistente = entrar(cliente, email="ninguem@x.com.br")
    assert inexistente.status_code == 401
    assert inexistente.get_json()["erro"] == errada.get_json()["erro"]

    certa = entrar(cliente)
    assert certa.status_code == 200
    assert cliente.get("/api/eu").status_code == 200


def test_login_bloqueia_apos_muitas_tentativas(cliente):
    cadastrar(cliente)
    for _ in range(8):
        entrar(cliente, senha="errada-errada")
    resposta = entrar(cliente)  # mesmo com a senha certa
    assert resposta.status_code == 429


def test_rotas_protegidas_sem_login(cliente):
    assert cliente.get("/api/historico").status_code == 401
    assert cliente.get("/api/alertas").status_code == 401
    resposta = enviar_planilha(cliente, "qualquer", VENDAS, "vendas")
    assert resposta.status_code == 401
    # Públicas continuam abertas.
    assert cliente.get("/api/saude").status_code == 200
    assert cliente.get("/api/modelos").status_code == 200
    assert len(cliente.get("/api/modelos").get_json()["modelos"]) == 8


def test_pedido_sem_csrf_e_recusado(cliente):
    cadastrar(cliente)
    resposta = enviar_planilha(cliente, "", VENDAS, "vendas")
    assert resposta.status_code == 403
    resposta = enviar_planilha(cliente, "token-inventado", VENDAS, "vendas")
    assert resposta.status_code == 403


# ---------- Histórico e isolamento entre empresas ----------

def test_processar_salva_no_historico_e_reabre(cliente):
    csrf = cadastrar(cliente).get_json()["csrf"]
    resposta = enviar_planilha(cliente, csrf, VENDAS, "vendas", "vendas-fev.csv")
    assert resposta.status_code == 200
    dados = resposta.get_json()
    assert dados["relatorio_id"]

    historico = cliente.get("/api/historico").get_json()["relatorios"]
    assert len(historico) == 1
    assert historico[0]["nome_arquivo"] == "vendas-fev.csv"
    assert historico[0]["modelo"] == "vendas"

    reaberto = cliente.get(f"/api/historico/{dados['relatorio_id']}")
    assert reaberto.status_code == 200
    assert reaberto.get_json()["kpis"] == dados["kpis"]

    excluido = cliente.delete(f"/api/historico/{dados['relatorio_id']}",
                              headers={"X-CSRF-Token": csrf})
    assert excluido.status_code == 200
    assert cliente.get("/api/historico").get_json()["relatorios"] == []


def test_empresa_nao_ve_historico_da_outra(cliente):
    csrf_alfa = cadastrar(cliente).get_json()["csrf"]
    relatorio_id = enviar_planilha(
        cliente, csrf_alfa, VENDAS, "vendas").get_json()["relatorio_id"]

    # Segunda empresa, em outra sessão do mesmo servidor.
    import app as servidor
    with servidor.app.test_client() as outro:
        csrf_beta = cadastrar(
            outro, empresa="Empresa Beta", email="bia@beta.com.br",
            nome="Bia").get_json()["csrf"]
        assert outro.get("/api/historico").get_json()["relatorios"] == []
        # Nem abrir, nem excluir, nem ver alertas do relatório alheio.
        assert outro.get(f"/api/historico/{relatorio_id}").status_code == 404
        assert outro.delete(
            f"/api/historico/{relatorio_id}",
            headers={"X-CSRF-Token": csrf_beta}).status_code == 404
        assert outro.get("/api/alertas").get_json()["alertas"] == []

    # O relatório da Alfa continua intacto.
    assert cliente.get(f"/api/historico/{relatorio_id}").status_code == 200


def test_limite_de_50mb_continua_valendo(cliente):
    csrf = cadastrar(cliente).get_json()["csrf"]
    grande = b"a" * (50 * 1024 * 1024 + 1)
    resposta = cliente.post(
        "/api/processar",
        data={"planilha": (io.BytesIO(grande), "grande.csv"),
              "modelo": "vendas"},
        headers={"X-CSRF-Token": csrf},
        content_type="multipart/form-data",
    )
    assert resposta.status_code == 413
    assert "50 MB" in resposta.get_json()["erro"]


def test_pdf_exige_login_e_gera_arquivo(cliente):
    csrf = cadastrar(cliente).get_json()["csrf"]
    dados = enviar_planilha(cliente, csrf, VENDAS, "vendas").get_json()
    resposta = cliente.post("/api/relatorio-pdf", json=dados,
                            headers={"X-CSRF-Token": csrf})
    assert resposta.status_code == 200
    assert resposta.data.startswith(b"%PDF")


# ---------- Comparação de períodos ----------

def test_comparacao_vendas_mes_atual_contra_anterior(cliente):
    csrf = cadastrar(cliente).get_json()["csrf"]
    dados = enviar_planilha(cliente, csrf, VENDAS, "vendas").get_json()
    comparacao = dados["comparacao"][0]
    assert comparacao["rotulo"] == "Receita"
    assert comparacao["periodo_anterior"] == "jan/26"
    assert comparacao["periodo_atual"] == "fev/26"
    assert comparacao["valor_anterior"] == 100.00
    assert comparacao["valor_atual"] == 350.00
    assert comparacao["variacao_percentual"] == 250.0
    assert comparacao["direcao"] == "subiu"


def test_comparacao_queda_e_mes_unico():
    from processamento import processar

    queda = processar(("\n".join([
        "Data;Produto;Valor",
        "05/01/2026;Camiseta;400,00",
        "05/02/2026;Camiseta;100,00",
    ])).encode(), "v.csv", "vendas")
    assert queda["comparacao"][0]["variacao_percentual"] == -75.0
    assert queda["comparacao"][0]["direcao"] == "caiu"

    um_mes = processar(("\n".join([
        "Data;Produto;Valor",
        "05/02/2026;Camiseta;100,00",
    ])).encode(), "v.csv", "vendas")
    # Um mês só: sem comparação inventada.
    assert um_mes["comparacao"] == []

    meses_distantes = processar(("\n".join([
        "Data;Produto;Valor",
        "05/01/2026;Camiseta;100,00",
        "05/04/2026;Camiseta;100,00",
    ])).encode(), "v.csv", "vendas")
    # Meses não vizinhos não são comparados como se fossem seguidos.
    assert meses_distantes["comparacao"] == []


def test_comparacao_contabilidade_saldo():
    from processamento import processar

    resultado = processar(("\n".join([
        "Data;Descrição;Tipo;Valor",
        "05/01/2026;Honorários;Receita;1000,00",
        "10/01/2026;Aluguel;Despesa;400,00",
        "05/02/2026;Honorários;Receita;900,00",
        "10/02/2026;Aluguel;Despesa;600,00",
    ])).encode(), "c.csv", "contabilidade")
    comparacao = resultado["comparacao"][0]
    assert comparacao["rotulo"] == "Saldo"
    assert comparacao["valor_anterior"] == 600.00
    assert comparacao["valor_atual"] == 300.00
    assert comparacao["variacao_percentual"] == -50.0


# ---------- Alertas automáticos ----------

def test_alerta_estoque_zerado_e_abaixo_do_minimo(cliente):
    csrf = cadastrar(cliente).get_json()["csrf"]
    dados = enviar_planilha(cliente, csrf, [
        "Produto;Quantidade em estoque;Estoque mínimo;Custo unitário",
        "Camiseta;100;30;25,00",
        "Tênis;5;20;180,00",
        "Boné;0;10;18,00",
    ], "estoque").get_json()
    titulos = [a["titulo"] for a in dados["alertas"]]
    assert "Produtos zerados no estoque" in titulos
    assert "Produtos abaixo do estoque mínimo" in titulos
    zerados = next(a for a in dados["alertas"] if a["nivel"] == "critico")
    assert zerados["itens"] == ["Boné"]
    # O painel de alertas traz o mesmo, vindo do histórico.
    painel = cliente.get("/api/alertas").get_json()["alertas"]
    assert {a["titulo"] for a in painel} == set(titulos)
    assert all(a["modelo"] == "estoque" for a in painel)


def test_alerta_contas_vencidas_e_vencendo():
    from processamento import processar

    hoje = date.today()
    vencida = (hoje - timedelta(days=3)).strftime("%d/%m/%Y")
    vencendo = (hoje + timedelta(days=2)).strftime("%d/%m/%Y")
    resultado = processar(("\n".join([
        "Vencimento;Descrição;Tipo;Valor;Status",
        f"{vencida};Aluguel;Pagar;1800,00;Pendente",
        f"{vencendo};Fornecedor;Pagar;940,00;Pendente",
        f"{vencida};Mensalidade;Receber;1000,00;Recebido",
    ])).encode(), "f.csv", "financeiro")
    titulos = [a["titulo"] for a in resultado["alertas"]]
    assert "Contas vencidas em aberto" in titulos
    assert "Contas vencendo nos próximos 7 dias" in titulos
    vencidas = next(a for a in resultado["alertas"]
                    if a["titulo"] == "Contas vencidas em aberto")
    # A mensalidade já recebida não entra no alerta.
    assert vencidas["quantidade"] == 1
    assert "Aluguel" in vencidas["itens"][0]


def test_alerta_prazos_advocacia():
    from processamento import processar

    hoje = date.today()
    vencido = (hoje - timedelta(days=1)).strftime("%d/%m/%Y")
    proximo = (hoje + timedelta(days=5)).strftime("%d/%m/%Y")
    resultado = processar(("\n".join([
        "Processo;Cliente;Status;Prazo;Honorários",
        f"001;Empresa Alfa;Em andamento;{vencido};10000,00",
        f"002;João Silva;Em andamento;{proximo};5000,00",
        f"003;Maria Souza;Encerrado;{vencido};7000,00",
    ])).encode(), "a.csv", "advocacia")
    titulos = [a["titulo"] for a in resultado["alertas"]]
    assert "Prazos vencidos em processos ativos" in titulos
    assert "Prazos nos próximos 7 dias" in titulos
    vencidos = next(a for a in resultado["alertas"]
                    if a["titulo"] == "Prazos vencidos em processos ativos")
    # Processo encerrado não gera alerta.
    assert vencidos["quantidade"] == 1


def test_sem_alertas_quando_esta_tudo_certo():
    from processamento import processar

    resultado = processar(("\n".join([
        "Produto;Quantidade em estoque;Estoque mínimo;Custo unitário",
        "Camiseta;100;30;25,00",
    ])).encode(), "e.csv", "estoque")
    assert resultado["alertas"] == []
