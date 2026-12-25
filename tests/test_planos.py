"""Testes dos planos/pacotes: Contabilidade, Lojas, Serviços e
Completo dentro do mesmo sistema.

Cobrem o mapeamento de módulos/modelos, a visibilidade por plano, o
bloqueio claro (403) de módulo/modelo fora do plano sem vazar dado, a
troca de plano pelo dono sem apagar o que já foi gerado, o isolamento
entre empresas e a migração de banco criado antes dos planos.
"""

import io
import os
import sqlite3
import sys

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
              senha="senha-forte-123", nome="Ana", plano=None):
    corpo = {"empresa": empresa, "nome": nome, "email": email,
             "senha": senha}
    if plano is not None:
        corpo["plano"] = plano
    return cliente.post("/api/cadastro", json=corpo)


def outro_cliente():
    import app as servidor
    return servidor.app.test_client()


def csrf_de(cliente):
    return cliente.get("/api/eu").get_json()["csrf"]


def trocar_plano(cliente, plano, csrf=None):
    return cliente.put("/api/plano", json={"plano": plano},
                       headers={"X-CSRF-Token": csrf or csrf_de(cliente)})


def enviar_planilha(cliente, csrf, linhas, modelo):
    conteudo = ("\n".join(linhas)).encode("utf-8")
    return cliente.post(
        "/api/processar",
        data={"planilha": (io.BytesIO(conteudo), "planilha.csv"),
              "modelo": modelo},
        headers={"X-CSRF-Token": csrf},
        content_type="multipart/form-data")


VENDAS = [
    "Data;Produto;Quantidade;Valor",
    "05/01/2026;Camiseta;2;100,00",
    "10/02/2026;Tênis;1;300,00",
]
ADVOCACIA = [
    "Processo;Cliente;Status;Honorários",
    "0001;Cliente Um;Ativo;5000",
]
ESTOQUE_ZERADO = [
    "Produto;Quantidade em estoque;Estoque mínimo",
    "Boné;0;5",
]


# ---------- Mapeamento de módulos e modelos ----------

def test_mapeamento_dos_planos():
    import planos
    assert set(planos.PLANOS) == {"contabilidade", "lojas", "servicos",
                                  "completo"}
    # Módulos-base em todos os planos.
    for plano in planos.PLANOS.values():
        for modulo in planos.MODULOS_BASE:
            assert modulo in plano["modulos"]
    # Módulos especializados só onde fazem sentido.
    assert planos.planos_com_modulo("contabilidade_terceirizada") == [
        "contabilidade", "completo"]
    assert planos.planos_com_modulo("painel_tv") == ["lojas", "completo"]
    assert planos.planos_com_modulo("comparar_unidades") == [
        "lojas", "servicos", "completo"]
    # Completo tem tudo; os demais são recortes.
    assert set(planos.modelos_do_plano("completo")) == set(
        planos.TODOS_MODELOS)
    assert set(planos.modulos_do_plano("completo")) == set(planos.MODULOS)
    assert "vendas" in planos.modelos_do_plano("lojas")
    assert "advocacia" not in planos.modelos_do_plano("lojas")
    assert "contabilidade" in planos.modelos_do_plano("contabilidade")
    assert "estoque" not in planos.modelos_do_plano("servicos")
    # Plano desconhecido cai no padrão sem quebrar.
    assert planos.normalizar("inventado") == planos.PLANO_PADRAO
    assert planos.normalizar(None) == planos.PLANO_PADRAO


def test_catalogo_publico_e_plano_atual(cliente):
    dados = cliente.get("/api/planos").get_json()
    assert [p["id"] for p in dados["planos"]] == [
        "contabilidade", "lojas", "servicos", "completo"]
    assert dados["atual"] is None
    contabilidade = dados["planos"][0]
    assert contabilidade["nome"] == "Aurimetrics Contabilidade"
    assert {m["id"] for m in contabilidade["modelos"]} == {
        "contabilidade", "financeiro", "rh"}
    assert "contabilidade_terceirizada" in {
        m["id"] for m in contabilidade["modulos"]}

    cadastrar(cliente, plano="lojas")
    dados = cliente.get("/api/planos").get_json()
    assert dados["atual"]["id"] == "lojas"
    assert dados["atual"]["nome"] == "Aurimetrics Lojas"


# ---------- Cadastro e visibilidade ----------

def test_cadastro_sem_plano_comeca_no_completo(cliente):
    resposta = cadastrar(cliente)
    assert resposta.status_code == 201
    assert resposta.get_json()["empresa"]["plano"]["id"] == "completo"
    # Compatibilidade: tudo que já existia continua liberado.
    modelos = cliente.get("/api/modelos").get_json()["modelos"]
    assert len(modelos) == 8
    assert cliente.get("/api/contabilidade/clientes").status_code == 200


def test_cadastro_com_plano_e_plano_invalido(cliente):
    assert cadastrar(cliente, plano="premium").status_code == 400
    resposta = cadastrar(cliente, plano="lojas")
    assert resposta.status_code == 201
    plano = resposta.get_json()["empresa"]["plano"]
    assert plano["id"] == "lojas"
    assert "comparar_unidades" in plano["modulos"]
    assert "contabilidade_terceirizada" not in plano["modulos"]

    eu = cliente.get("/api/eu").get_json()
    assert eu["empresa"]["plano"]["id"] == "lojas"
    modelos = cliente.get("/api/modelos").get_json()
    assert {m["id"] for m in modelos["modelos"]} == {
        "vendas", "estoque", "marketing", "financeiro"}
    assert modelos["plano"]["id"] == "lojas"


def test_modelos_publico_mostra_todos_sem_login(cliente):
    modelos = cliente.get("/api/modelos").get_json()["modelos"]
    assert len(modelos) == 8


# ---------- Bloqueio fora do plano ----------

def test_lojas_bloqueia_modelo_e_modulo_fora_do_plano(cliente):
    csrf = cadastrar(cliente, plano="lojas").get_json()["csrf"]
    # Dentro do plano funciona.
    assert enviar_planilha(cliente, csrf, VENDAS, "vendas").status_code == 200
    assert cliente.get(
        "/api/comparar-unidades?modelo=vendas").status_code == 200
    assert cliente.get(
        "/api/modelos/vendas/planilha-modelo").status_code == 200

    # Modelo fora do plano: 403 claro, dizendo onde está incluído.
    resposta = enviar_planilha(cliente, csrf, ADVOCACIA, "advocacia")
    assert resposta.status_code == 403
    dados = resposta.get_json()
    assert dados["codigo"] == "fora_do_plano"
    assert dados["plano_atual"] == "lojas"
    assert dados["planos_que_incluem"] == ["servicos", "completo"]
    assert "Aurimetrics Serviços" in dados["erro"]

    assert cliente.get(
        "/api/modelos/advocacia/planilha-modelo").status_code == 403
    assert cliente.get(
        "/api/comparar-unidades?modelo=rh").status_code == 403
    meta = cliente.put("/api/metas", json={
        "modelo": "advocacia", "indicador": "Honorários previstos",
        "valor_meta": 10000}, headers={"X-CSRF-Token": csrf})
    assert meta.status_code == 403
    importar = cliente.post("/api/importar-google-sheets", json={
        "link": "https://docs.google.com/spreadsheets/d/abc",
        "modelo": "advocacia"}, headers={"X-CSRF-Token": csrf})
    assert importar.status_code == 403

    # Módulo de contabilidade terceirizada inteiro bloqueado.
    for metodo, rota in [("get", "/api/contabilidade/clientes"),
                         ("get", "/api/contabilidade/carteira"),
                         ("get", "/api/contabilidade/honorarios")]:
        resposta = getattr(cliente, metodo)(rota)
        assert resposta.status_code == 403, rota
        assert resposta.get_json()["codigo"] == "fora_do_plano"
    criar = cliente.post("/api/contabilidade/clientes",
                         json={"nome": "Cliente X"},
                         headers={"X-CSRF-Token": csrf})
    assert criar.status_code == 403


def test_contabilidade_bloqueia_lojas_e_unidades(cliente):
    csrf = cadastrar(cliente, plano="contabilidade").get_json()["csrf"]
    assert cliente.get("/api/contabilidade/clientes").status_code == 200
    assert enviar_planilha(cliente, csrf, VENDAS, "vendas").status_code == 403
    resposta = cliente.get("/api/comparar-unidades?modelo=financeiro")
    assert resposta.status_code == 403
    assert resposta.get_json()["planos_que_incluem"] == [
        "lojas", "servicos", "completo"]
    modelos = cliente.get("/api/modelos").get_json()["modelos"]
    assert {m["id"] for m in modelos} == {
        "contabilidade", "financeiro", "rh"}


def test_servicos_sem_contabilidade_nem_painel_tv(cliente):
    cadastrar(cliente, plano="servicos")
    plano = cliente.get("/api/eu").get_json()["empresa"]["plano"]
    assert "comparar_unidades" in plano["modulos"]
    assert "painel_tv" not in plano["modulos"]
    assert "contabilidade_terceirizada" not in plano["modulos"]
    assert cliente.get("/api/contabilidade/clientes").status_code == 403
    assert cliente.get(
        "/api/comparar-unidades?modelo=atendimento").status_code == 200


def test_sem_login_continua_401_nao_403(cliente):
    assert cliente.get("/api/contabilidade/clientes").status_code == 401
    assert cliente.get("/api/comparar-unidades").status_code == 401
    assert cliente.put("/api/plano", json={"plano": "lojas"}).status_code == 401


# ---------- Troca de plano ----------

def test_dono_troca_de_plano_e_libera_modulo(cliente):
    csrf = cadastrar(cliente, plano="lojas").get_json()["csrf"]
    assert cliente.get("/api/contabilidade/clientes").status_code == 403

    resposta = trocar_plano(cliente, "contabilidade", csrf)
    assert resposta.status_code == 200
    assert resposta.get_json()["plano"]["id"] == "contabilidade"
    assert cliente.get("/api/contabilidade/clientes").status_code == 200
    # E o que era de lojas fecha.
    assert enviar_planilha(cliente, csrf, VENDAS, "vendas").status_code == 403
    assert cliente.get("/api/eu").get_json()["empresa"]["plano"]["id"] == \
        "contabilidade"

    # Troca registrada na auditoria.
    registros = cliente.get("/api/auditoria").get_json()["registros"]
    trocas = [r for r in registros if r["acao"] == "plano_alterado"]
    assert len(trocas) == 1
    assert "Aurimetrics Lojas" in trocas[0]["detalhe"]
    assert "Aurimetrics Contabilidade" in trocas[0]["detalhe"]


def test_troca_invalida_sem_csrf_e_mesmo_plano(cliente):
    csrf = cadastrar(cliente, plano="lojas").get_json()["csrf"]
    assert trocar_plano(cliente, "premium", csrf).status_code == 400
    sem_csrf = cliente.put("/api/plano", json={"plano": "servicos"})
    assert sem_csrf.status_code == 403
    # Trocar para o mesmo plano é aceito e não gera auditoria.
    assert trocar_plano(cliente, "lojas", csrf).status_code == 200
    registros = cliente.get("/api/auditoria").get_json()["registros"]
    assert not [r for r in registros if r["acao"] == "plano_alterado"]


def test_membro_e_leitor_nao_trocam_de_plano(cliente):
    import banco
    cadastrar(cliente, plano="lojas")
    empresa_id = banco.buscar_usuario_por_email(
        "ana@alfa.com.br")["empresa_id"]
    for papel, email in [("membro", "bia@alfa.com.br"),
                         ("leitor", "caio@alfa.com.br")]:
        token = banco.criar_convite(empresa_id, email, papel, None)
        convidado = outro_cliente()
        aceito = convidado.post("/api/convites/aceitar", json={
            "token": token, "nome": "Convidado",
            "senha": "senha-do-convidado-123"})
        assert aceito.status_code == 201
        # O convidado enxerga o plano da empresa...
        assert aceito.get_json()["empresa"]["plano"]["id"] == "lojas"
        # ...mas não troca.
        resposta = trocar_plano(convidado, "completo",
                                aceito.get_json()["csrf"])
        assert resposta.status_code == 403
    assert cliente.get("/api/eu").get_json()["empresa"]["plano"]["id"] == \
        "lojas"


def test_downgrade_esconde_sem_apagar(cliente):
    csrf = cadastrar(cliente).get_json()["csrf"]  # completo
    vendas = enviar_planilha(cliente, csrf, VENDAS, "vendas").get_json()
    estoque = enviar_planilha(
        cliente, csrf, ESTOQUE_ZERADO, "estoque").get_json()
    cliente.put("/api/metas", json={
        "modelo": "vendas", "indicador": "Receita total",
        "valor_meta": 1000}, headers={"X-CSRF-Token": csrf})
    assert len(cliente.get("/api/historico").get_json()["relatorios"]) == 2
    assert cliente.get("/api/alertas").get_json()["alertas"]

    # Desce para Contabilidade: vendas/estoque somem da tela e da API.
    assert trocar_plano(cliente, "contabilidade", csrf).status_code == 200
    assert cliente.get("/api/historico").get_json()["relatorios"] == []
    assert cliente.get("/api/alertas").get_json()["alertas"] == []
    assert cliente.get("/api/metas").get_json()["metas"] == []
    detalhe = cliente.get(f"/api/historico/{vendas['relatorio_id']}")
    assert detalhe.status_code == 403
    assert detalhe.get_json()["codigo"] == "fora_do_plano"
    # Nem excluir o que está fora do plano pode.
    excluir = cliente.delete(f"/api/historico/{vendas['relatorio_id']}",
                             headers={"X-CSRF-Token": csrf})
    assert excluir.status_code == 403
    # Exportar resultado de modelo fora do plano também bloqueia.
    pdf = cliente.post("/api/relatorio-pdf", json=estoque,
                       headers={"X-CSRF-Token": csrf})
    assert pdf.status_code == 403

    # Volta para o Completo: tudo reaparece, nada foi apagado.
    assert trocar_plano(cliente, "completo", csrf).status_code == 200
    assert len(cliente.get("/api/historico").get_json()["relatorios"]) == 2
    assert cliente.get(
        f"/api/historico/{vendas['relatorio_id']}").status_code == 200
    assert len(cliente.get("/api/metas").get_json()["metas"]) == 1
    assert cliente.get("/api/alertas").get_json()["alertas"]


# ---------- Isolamento entre empresas com planos diferentes ----------

def test_isolamento_entre_empresas_e_planos(cliente):
    # Escritório no plano Contabilidade, com um cliente na carteira.
    csrf_a = cadastrar(cliente, plano="contabilidade").get_json()["csrf"]
    criado = cliente.post("/api/contabilidade/clientes", json={
        "nome": "Padaria do Escritório A"},
        headers={"X-CSRF-Token": csrf_a})
    assert criado.status_code == 201
    cliente_id = criado.get_json()["cliente"]["id"]

    # Outra empresa, plano Lojas: módulo bloqueado e sem vazar o nome.
    outra = outro_cliente()
    cadastrar(outra, empresa="Loja Beta", email="bia@beta.com.br",
              nome="Bia", plano="lojas")
    resposta = outra.get("/api/contabilidade/clientes")
    assert resposta.status_code == 403
    assert "Padaria" not in resposta.get_data(as_text=True)

    # Mesmo trocando para o Completo, a carteira da outra é invisível.
    trocar_plano(outra, "completo")
    carteira = outra.get("/api/contabilidade/clientes").get_json()
    assert carteira["clientes"] == []
    assert outra.patch(f"/api/contabilidade/clientes/{cliente_id}",
                       json={"nome": "Invadido"},
                       headers={"X-CSRF-Token": csrf_de(outra)}
                       ).status_code == 404
    # O plano de uma não muda o da outra.
    assert cliente.get("/api/eu").get_json()["empresa"]["plano"]["id"] == \
        "contabilidade"


# ---------- Migração de banco antigo ----------

def test_banco_antigo_sem_coluna_plano_entra_no_completo(
        tmp_path, monkeypatch):
    caminho = tmp_path / "antigo.db"
    conexao = sqlite3.connect(caminho)
    conexao.executescript("""
        CREATE TABLE empresas (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            nome TEXT NOT NULL,
            criada_em TEXT NOT NULL
        );
        INSERT INTO empresas (nome, criada_em)
        VALUES ('Empresa Antiga', '2026-01-01T00:00:00+00:00');
    """)
    conexao.commit()
    conexao.close()

    monkeypatch.setenv("AURIMETRICS_BANCO", str(caminho))
    import banco
    banco.inicializar()
    assert banco.obter_plano_empresa(1) == "completo"
    assert banco.definir_plano_empresa(1, "lojas")
    assert banco.obter_plano_empresa(1) == "lojas"
    # Inicializar de novo não desfaz a troca.
    banco.inicializar()
    assert banco.obter_plano_empresa(1) == "lojas"
