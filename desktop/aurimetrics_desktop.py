"""Aurimetrics no computador da empresa (modo local/desktop).

Para o cliente que prefere não usar pelo navegador na internet: o
mesmo sistema roda na própria máquina, escutando só em 127.0.0.1
(ninguém de fora alcança), e os dados ficam num arquivo na pasta do
usuário. A tela abre no navegador padrão, mas tudo acontece local —
sem internet, sem servidor de terceiros.

Uso direto (com Python instalado):

    pip install -r requirements.txt
    python desktop/aurimetrics_desktop.py

Para virar programa instalável (.exe no Windows), o empacotamento
com PyInstaller está em desktop/aurimetrics.spec e documentado em
desktop/README.md. O instalador gerado não é assinado digitalmente:
o Windows pode mostrar o aviso de "editor desconhecido" na primeira
abertura — isso só some com certificado de assinatura de código,
que é custo futuro, quando houver receita.

Variáveis opcionais:
- AURIMETRICS_DADOS: pasta dos dados (padrão: ~/Aurimetrics/dados)
- AURIMETRICS_PORTA: porta local (padrão: livre, escolhida na hora)
"""

import os
import socket
import sys
import threading
import webbrowser

_RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_BACKEND = os.path.join(_RAIZ, "backend")
_FRONTEND = os.path.join(_RAIZ, "frontend")
# No programa empacotado, os arquivos vão junto do executável.
if getattr(sys, "frozen", False):
    _RAIZ = getattr(sys, "_MEIPASS", os.path.dirname(sys.executable))
    _BACKEND = os.path.join(_RAIZ, "backend")
    _FRONTEND = os.path.join(_RAIZ, "frontend")
sys.path.insert(0, _BACKEND)


def pasta_dados():
    pasta = os.environ.get(
        "AURIMETRICS_DADOS",
        os.path.join(os.path.expanduser("~"), "Aurimetrics", "dados"))
    os.makedirs(pasta, exist_ok=True)
    return pasta


def criar_aplicacao():
    """Aplicação completa: /api vai ao backend, o resto é a tela.

    Os dados (empresas, usuários, histórico) ficam na pasta do
    usuário, nunca dentro da pasta do programa — atualizar o
    programa não apaga dado nenhum.
    """
    os.environ.setdefault(
        "AURIMETRICS_BANCO",
        os.path.join(pasta_dados(), "aurimetrics.db"))
    os.environ.setdefault("CORS_ORIGENS",
                          "http://127.0.0.1,http://localhost")
    from werkzeug.middleware.shared_data import SharedDataMiddleware
    from werkzeug.wrappers import Response

    import app as servidor
    import banco
    banco.inicializar()

    def nao_encontrado(environ, start_response):
        return Response("Página não encontrada.", status=404,
                        mimetype="text/plain; charset=utf-8")(
                            environ, start_response)

    tela = SharedDataMiddleware(nao_encontrado, {"/": _FRONTEND})

    def aplicacao(environ, start_response):
        # A API mantém o caminho completo (/api/...), como no servidor.
        if environ.get("PATH_INFO", "").startswith("/api/"):
            return servidor.app(environ, start_response)
        caminho = environ.get("PATH_INFO", "")
        if caminho == "" or caminho.endswith("/"):
            environ = {**environ, "PATH_INFO": caminho + "index.html"}
        return tela(environ, start_response)

    return aplicacao


def _porta_livre():
    configurada = os.environ.get("AURIMETRICS_PORTA", "")
    if configurada.isdigit():
        return int(configurada)
    with socket.socket() as soquete:
        soquete.bind(("127.0.0.1", 0))
        return soquete.getsockname()[1]


def main():
    from werkzeug.serving import run_simple

    aplicacao = criar_aplicacao()
    porta = _porta_livre()
    endereco = f"http://127.0.0.1:{porta}/"
    print("Aurimetrics rodando neste computador em", endereco)
    print("Dados em:", pasta_dados())
    print("Para encerrar, feche esta janela ou aperte Ctrl+C.")
    if os.environ.get("AURIMETRICS_SEM_NAVEGADOR") != "1":
        threading.Timer(1.0, webbrowser.open, args=[endereco]).start()
    # Só 127.0.0.1: nenhum outro computador da rede alcança o sistema.
    run_simple("127.0.0.1", porta, aplicacao, threaded=True)


if __name__ == "__main__":
    main()
