"""Importação de planilha do Google Sheets.

Dois caminhos, do mais simples para o completo:

1. Link compartilhado (funciona já, sem credencial nenhuma): a pessoa
   compartilha a planilha como "qualquer pessoa com o link pode ver"
   e cola o link no portal. O servidor baixa o CSV direto do Google.
   Por segurança, só aceitamos links de docs.google.com, montamos o
   endereço de exportação nós mesmos a partir do código da planilha
   (nunca seguimos um endereço qualquer vindo do usuário) e os
   redirecionamentos só podem ir para domínios do Google. Limite de
   50 MB, igual ao upload.

2. Planilhas privadas (fluxo preparado, exige OAuth do Google): para
   importar sem deixar o link público, cada empresa conecta a conta
   Google dela. Isso pede um projeto no Google Cloud com a tela de
   consentimento OAuth e as credenciais em GOOGLE_CLIENT_ID /
   GOOGLE_CLIENT_SECRET (ver .env.example e o README). Nenhuma
   credencial fica no código nem no repositório; quando esse fluxo
   for ligado, o token de cada empresa deve ser guardado cifrado no
   banco e o escopo pedido é somente leitura
   (https://www.googleapis.com/auth/spreadsheets.readonly).
   Enquanto as variáveis não existirem, /api/google/status responde
   que a conexão privada não está configurada e o caminho 1 segue
   valendo.
"""

import os
import re
import urllib.error
import urllib.request

LIMITE_BYTES = 50 * 1024 * 1024
_PADRAO_LINK = re.compile(
    r"^https://docs\.google\.com/spreadsheets/d/([A-Za-z0-9\-_]{20,})(?:[/?#]|$)")
_PADRAO_ID = re.compile(r"^[A-Za-z0-9\-_]{20,}$")
_HOSTS_REDIRECIONAMENTO = ("docs.google.com", "googleusercontent.com")


class ErroGoogleSheets(Exception):
    """Mensagem segura para mostrar na tela."""


def extrair_id_planilha(link_ou_id):
    """Código da planilha a partir do link compartilhado, ou None."""
    if not isinstance(link_ou_id, str):
        return None
    texto = link_ou_id.strip()
    encontrado = _PADRAO_LINK.match(texto)
    if encontrado:
        return encontrado.group(1)
    if _PADRAO_ID.match(texto):
        return texto
    return None


class _RedirecionamentoSeguro(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        from urllib.parse import urlparse
        host = (urlparse(newurl).hostname or "").lower()
        if not any(host == dominio or host.endswith("." + dominio)
                   for dominio in _HOSTS_REDIRECIONAMENTO):
            raise ErroGoogleSheets(
                "O Google redirecionou para um endereço inesperado; "
                "importação cancelada por segurança.")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def baixar_csv_publico(planilha_id, abrir=None):
    """Baixa o CSV da planilha compartilhada. Devolve os bytes.

    abrir: função substituível nos testes; padrão, urllib com
    redirecionamento restrito aos domínios do Google.
    """
    endereco = (f"https://docs.google.com/spreadsheets/d/{planilha_id}"
                f"/export?format=csv")
    if abrir is None:
        abridor = urllib.request.build_opener(_RedirecionamentoSeguro())
        abrir = lambda url: abridor.open(url, timeout=30)  # noqa: E731
    try:
        with abrir(endereco) as resposta:
            conteudo = resposta.read(LIMITE_BYTES + 1)
    except ErroGoogleSheets:
        raise
    except urllib.error.HTTPError as erro:
        if erro.code in (401, 403, 404):
            raise ErroGoogleSheets(
                "Não consegui abrir essa planilha. Confira se o link está "
                "certo e se o compartilhamento está como "
                "\"qualquer pessoa com o link pode ver\".") from erro
        raise ErroGoogleSheets(
            "O Google respondeu com erro ao baixar a planilha. "
            "Tente de novo em alguns minutos.") from erro
    except Exception as erro:
        raise ErroGoogleSheets(
            "Não consegui falar com o Google para baixar a planilha. "
            "Confira a conexão e tente de novo.") from erro
    if len(conteudo) > LIMITE_BYTES:
        raise ErroGoogleSheets(
            "A planilha do Google passa de 50 MB. Reduza e tente de novo.")
    if not conteudo.strip():
        raise ErroGoogleSheets("A planilha do Google veio vazia.")
    # Planilha privada devolve a página de login em HTML, não CSV.
    inicio = conteudo[:200].lstrip().lower()
    if inicio.startswith(b"<!doctype") or inicio.startswith(b"<html"):
        raise ErroGoogleSheets(
            "Essa planilha não está compartilhada como "
            "\"qualquer pessoa com o link pode ver\". Ajuste o "
            "compartilhamento no Google Sheets e tente de novo.")
    return conteudo


def status_conexao_privada():
    """Se o OAuth para planilhas privadas já foi configurado."""
    configurado = bool(os.environ.get("GOOGLE_CLIENT_ID")
                       and os.environ.get("GOOGLE_CLIENT_SECRET"))
    return {
        "link_compartilhado": True,
        "planilhas_privadas": configurado,
        "mensagem": (
            "Importação por link compartilhado ativa."
            if not configurado else
            "Conexão com conta Google configurada no servidor."),
    }
