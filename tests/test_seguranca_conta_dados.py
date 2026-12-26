"""Testes da segunda leva de segurança: senha forte obrigatória
(senha comum recusada com aviso), desconectar todos os aparelhos,
registro de acessos do dono e exportação de todos os dados da
empresa sem segredos e sem vazar outra empresa."""

import io
import json
import os
import sys
import zipfile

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
    return cliente.post("/api/cadastro", json={
        "empresa": empresa, "nome": nome, "email": email, "senha": senha,
    })


def entrar(cliente, email="ana@alfa.com.br", senha="senha-forte-123"):
    return cliente.post("/api/login", json={"email": email, "senha": senha})


def csrf(cliente):
    return cliente.get("/api/eu").get_json()["csrf"]


def sair(cliente):
    return cliente.post("/api/sair", headers={"X-CSRF-Token": csrf(cliente)})


# ---------- Senha forte ----------

def test_senha_comum_e_fraca_recusada_com_aviso(cliente):
    for senha in ("senha123456", "Password123", "futebol2026",
                  "123456789012", "aaaaaaaaaaaa", "qwerty123456"):
        resposta = cadastrar(cliente, senha=senha)
        assert resposta.status_code == 400, senha
        assert "comum" in resposta.get_json()["erro"], senha
    # Só minúsculas e números, sem símbolo/maiúscula: fraca.
    fraca = cadastrar(cliente, senha="cavaloazul123")
    assert fraca.status_code == 400
    assert "fraca" in fraca.get_json()["erro"]
    # Senha contendo o e-mail também não passa.
    com_email = cadastrar(cliente, senha="Ana-alfa-12345")
    assert com_email.status_code == 400
    # Frase longa com espaços passa; senha misturada também.
    assert cadastrar(
        cliente, senha="minha frase secreta de verdade").status_code == 201


def test_senha_forte_vale_no_convite_e_na_redefinicao(cliente):
    import banco
    token_convite = None
    cadastrar(cliente)
    convite = cliente.post(
        "/api/equipe/convites",
        json={"email": "bia@alfa.com.br", "papel": "membro"},
        headers={"X-CSRF-Token": csrf(cliente)})
    assert convite.status_code == 201
    # Token de convite não aparece na API; cria direto no banco para
    # testar a aceitação com senha comum.
    empresa_id = banco.buscar_usuario_por_email(
        "ana@alfa.com.br")["empresa_id"]
    token_convite = banco.criar_convite(
        empresa_id, "bia@alfa.com.br", "membro", None)
    recusado = cliente.post("/api/convites/aceitar", json={
        "token": token_convite, "nome": "Bia", "senha": "senha123456"})
    assert recusado.status_code == 400
    assert "comum" in recusado.get_json()["erro"]
    aceito = cliente.post("/api/convites/aceitar", json={
        "token": token_convite, "nome": "Bia", "senha": "Bia-forte-456"})
    assert aceito.status_code == 201

    usuario = banco.buscar_usuario_por_email("ana@alfa.com.br")
    token = banco.criar_recuperacao(usuario["id"])
    recusado = cliente.post("/api/redefinir-senha", json={
        "token": token, "senha": "password123"})
    assert recusado.status_code == 400
    assert "comum" in recusado.get_json()["erro"]
    # O token continua valendo para a senha boa.
    assert cliente.post("/api/redefinir-senha", json={
        "token": token, "senha": "Nova-forte-789"}).status_code == 200


# ---------- Desconectar todos os aparelhos ----------

def test_desconectar_todos_exige_senha_e_derruba_tudo(cliente):
    cadastrar(cliente)
    token = csrf(cliente)
    # Segunda "sessão" (outro aparelho) do mesmo usuário.
    import banco
    usuario = banco.buscar_usuario_por_email("ana@alfa.com.br")
    outro_token, _ = banco.criar_sessao(usuario["id"])

    errada = cliente.post(
        "/api/seguranca/desconectar-todos",
        json={"senha": "senha-errada-123"},
        headers={"X-CSRF-Token": token})
    assert errada.status_code == 401
    assert cliente.get("/api/eu").status_code == 200

    resposta = cliente.post(
        "/api/seguranca/desconectar-todos",
        json={"senha": "senha-forte-123"},
        headers={"X-CSRF-Token": token})
    assert resposta.status_code == 200
    assert resposta.get_json()["sessoes_encerradas"] == 2
    # Nem esta sessão nem a do outro aparelho valem mais.
    assert cliente.get("/api/eu").status_code == 401
    assert banco.buscar_sessao(outro_token) is None
    # E dá para entrar de novo normalmente.
    assert entrar(cliente).status_code == 200


# ---------- Registro de acessos ----------

def test_registro_de_acessos_so_dono_e_sem_dado_sensivel(cliente):
    cadastrar(cliente)
    sair(cliente)
    entrar(cliente)
    resposta = cliente.get("/api/seguranca/acessos")
    assert resposta.status_code == 200
    acessos = resposta.get_json()["acessos"]
    eventos = [a["evento"] for a in acessos]
    assert "login" in eventos and "cadastro" in eventos
    assert all(a["usuario_nome"] == "Ana" for a in acessos)
    # Nada de IP, aparelho ou localização no registro.
    assert all(set(a) == {"id", "usuario_nome", "evento", "criado_em"}
               for a in acessos)

    # Membro não vê o registro da empresa.
    import banco
    empresa_id = banco.buscar_usuario_por_email(
        "ana@alfa.com.br")["empresa_id"]
    token = banco.criar_convite(empresa_id, "bia@alfa.com.br",
                                 "membro", None)
    sair(cliente)
    cliente.post("/api/convites/aceitar", json={
        "token": token, "nome": "Bia", "senha": "Bia-forte-456"})
    assert cliente.get("/api/seguranca/acessos").status_code == 403


def test_acesso_de_outra_empresa_nao_aparece(cliente):
    cadastrar(cliente)
    sair(cliente)
    cadastrar(cliente, empresa="Empresa Beta", email="bob@beta.com.br",
              nome="Bob")
    acessos = cliente.get("/api/seguranca/acessos").get_json()["acessos"]
    assert acessos
    assert all(a["usuario_nome"] == "Bob" for a in acessos)


# ---------- Exportar todos os dados ----------

def _exportar(cliente, senha="senha-forte-123"):
    return cliente.post(
        "/api/seguranca/exportar-dados", json={"senha": senha},
        headers={"X-CSRF-Token": csrf(cliente)})


def test_exportar_dados_zip_completo_sem_segredos(cliente):
    cadastrar(cliente)
    # Gera um relatório para a cópia ter conteúdo de verdade.
    planilha = io.BytesIO(
        "Data;Produto;Quantidade;Valor\n05/01/2026;Camiseta;2;100,00\n"
        .encode("utf-8"))
    gerado = cliente.post(
        "/api/processar",
        data={"planilha": (planilha, "vendas.csv"), "modelo": "vendas"},
        headers={"X-CSRF-Token": csrf(cliente)},
        content_type="multipart/form-data")
    assert gerado.status_code == 200, gerado.get_json()

    assert _exportar(cliente, senha="senha-errada-123").status_code == 401

    resposta = _exportar(cliente)
    assert resposta.status_code == 200
    assert resposta.mimetype == "application/zip"
    pacote = zipfile.ZipFile(io.BytesIO(resposta.data))
    nomes = set(pacote.namelist())
    assert {"LEIA-ME.txt", "manifesto.json", "empresa.json",
            "usuarios.json", "relatorios.json", "auditoria.json",
            "acessos.json", "contabilidade.json"} <= nomes
    empresa = json.loads(pacote.read("empresa.json"))
    assert empresa["nome"] == "Empresa Alfa"
    relatorios = json.loads(pacote.read("relatorios.json"))
    assert len(relatorios) == 1
    assert relatorios[0]["resultado"]["modelo"] == "vendas"
    usuarios = json.loads(pacote.read("usuarios.json"))
    assert usuarios[0]["email"] == "ana@alfa.com.br"
    # Nenhum segredo em nenhum arquivo da cópia.
    tudo = b"".join(pacote.read(nome) for nome in nomes).decode("utf-8")
    for proibido in ("senha_hash", "token_hash", "segredo_guardado",
                     "codigo_hash", "provedor_assinatura_id", "scrypt"):
        assert proibido not in tudo
    # A exportação fica registrada na auditoria.
    acoes = [r["acao"] for r in
             cliente.get("/api/auditoria").get_json()["registros"]]
    assert "dados_exportados" in acoes


def test_exportar_nao_vaza_outra_empresa_nem_para_membro(cliente):
    cadastrar(cliente, empresa="Empresa Beta", email="bob@beta.com.br",
              nome="Bob")
    sair(cliente)
    cadastrar(cliente)
    resposta = _exportar(cliente)
    pacote = zipfile.ZipFile(io.BytesIO(resposta.data))
    tudo = b"".join(pacote.read(nome)
                    for nome in pacote.namelist()).decode("utf-8")
    assert "Empresa Beta" not in tudo
    assert "bob@beta.com.br" not in tudo

    # Membro não exporta os dados da empresa.
    import banco
    empresa_id = banco.buscar_usuario_por_email(
        "ana@alfa.com.br")["empresa_id"]
    token = banco.criar_convite(empresa_id, "bia@alfa.com.br",
                                 "membro", None)
    sair(cliente)
    cliente.post("/api/convites/aceitar", json={
        "token": token, "nome": "Bia", "senha": "Bia-forte-456"})
    assert _exportar(cliente, senha="Bia-forte-456").status_code == 403
    # Mas membro pode desconectar os próprios aparelhos.
    resposta = cliente.post(
        "/api/seguranca/desconectar-todos",
        json={"senha": "Bia-forte-456"},
        headers={"X-CSRF-Token": csrf(cliente)})
    assert resposta.status_code == 200
