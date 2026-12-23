"""Servidor do Aurimetrics.

Recebe a planilha, delega o cálculo para processamento.py e devolve o
dashboard em JSON. Nenhum arquivo enviado fica gravado no servidor:
o conteúdo é lido em memória e descartado ao fim da requisição.
"""

import logging
import os

from flask import Flask, Response, jsonify, request
from flask_cors import CORS
from werkzeug.utils import secure_filename

from modelos import listar_modelos
from processamento import ErroPlanilha, processar
from relatorio import gerar_pdf

logging.basicConfig(level=logging.INFO,
                    format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("aurimetrics")

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 50 * 1024 * 1024  # 50 MB

# Origens autorizadas a chamar a API, separadas por vírgula no .env.
# Sem configuração, libera só o frontend local de desenvolvimento.
origens = os.environ.get(
    "CORS_ORIGENS", "http://localhost:8080,http://127.0.0.1:8080")
CORS(app, resources={r"/api/*": {"origins": [o.strip() for o in origens.split(",")]}})

EXTENSOES_ACEITAS = {".xlsx", ".xls", ".csv"}


@app.get("/api/saude")
def saude():
    return jsonify({"status": "ok", "servico": "aurimetrics"})


@app.get("/api/modelos")
def modelos():
    return jsonify({"modelos": listar_modelos()})


@app.post("/api/processar")
def processar_planilha():
    arquivo = request.files.get("planilha")
    modelo = request.form.get("modelo", "vendas")

    if arquivo is None or not arquivo.filename:
        return jsonify({"erro": "Envie a planilha no campo 'planilha'."}), 400

    nome_seguro = secure_filename(arquivo.filename)
    extensao = os.path.splitext(nome_seguro)[1].lower()
    if extensao not in EXTENSOES_ACEITAS:
        return jsonify({"erro": "Formato não suportado. Envie um arquivo .xlsx ou .csv."}), 400

    try:
        resultado = processar(arquivo.read(), nome_seguro, modelo)
    except ErroPlanilha as erro:
        return jsonify({"erro": str(erro)}), 422
    except Exception:
        logger.exception("Falha inesperada ao processar planilha")
        return jsonify({"erro": "Algo deu errado ao processar a planilha. Tente novamente."}), 500

    return jsonify(resultado)


@app.post("/api/relatorio-pdf")
def relatorio_pdf():
    """Gera o PDF de reunião a partir do resultado já calculado na tela."""
    resultado = request.get_json(silent=True)
    if not isinstance(resultado, dict) or not resultado.get("kpis"):
        return jsonify({"erro": "Gere o dashboard antes de baixar o relatório."}), 400
    try:
        pdf = gerar_pdf(resultado)
    except Exception:
        logger.exception("Falha inesperada ao gerar relatório em PDF")
        return jsonify({"erro": "Algo deu errado ao gerar o PDF. Tente novamente."}), 500
    return Response(pdf, mimetype="application/pdf", headers={
        "Content-Disposition": "attachment; filename=relatorio-aurimetrics.pdf",
    })


@app.errorhandler(413)
def arquivo_grande(_erro):
    return jsonify({"erro": "Arquivo maior que 50 MB. Reduza a planilha e tente de novo."}), 413


@app.errorhandler(404)
def nao_encontrado(_erro):
    return jsonify({"erro": "Endereço não encontrado."}), 404


if __name__ == "__main__":
    porta = int(os.environ.get("PORTA", "5000"))
    app.run(host="0.0.0.0", port=porta, debug=False)
