"""Geração do relatório em PDF a partir do resultado do dashboard.

Recebe o mesmo dicionário que a API devolve para a tela e monta um PDF
pronto para reunião: cabeçalho, indicadores, gráficos de barras com os
agrupamentos e a tabela de detalhes. Só entram os dados do resultado —
nada é inventado aqui.
"""

import io
from datetime import date
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import cm
from reportlab.graphics.shapes import Drawing, Line, Rect, String
from reportlab.platypus import (Paragraph, SimpleDocTemplate, Spacer, Table,
                                TableStyle)

MARINHO = colors.HexColor("#0a2342")
DOURADO = colors.HexColor("#f2b63c")
CEU = colors.HexColor("#2f8fe0")
CINZA = colors.HexColor("#5a6b82")
FUNDO = colors.HexColor("#eef3fb")
SERIES_CORES = [DOURADO, CEU, colors.HexColor("#3aa655"),
                colors.HexColor("#e07b39")]

# Limites para o PDF não virar um arquivo gigante nem travar o servidor.
MAX_KPIS = 12
MAX_GRAFICOS = 8
MAX_ROTULOS = 24
MAX_SERIES = 4
MAX_LINHAS_TABELA = 100
MAX_COLUNAS_TABELA = 8


def _texto(valor, limite=120):
    return escape(str(valor))[:limite]


def _formatar(valor, formato="numero"):
    try:
        numero = float(valor)
    except (TypeError, ValueError):
        return _texto(valor)
    if formato == "moeda":
        texto = f"{numero:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
        return f"R$ {texto}"
    if formato == "percentual":
        return f"{numero:.1f}".replace(".", ",") + "%"
    if formato == "multiplo":
        return f"{numero:.2f}".replace(".", ",") + "x"
    if numero == int(numero):
        return f"{int(numero):,}".replace(",", ".")
    return f"{numero:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _estilos():
    return {
        "titulo": ParagraphStyle("titulo", fontName="Helvetica-Bold",
                                 fontSize=20, leading=24, textColor=MARINHO),
        "subtitulo": ParagraphStyle("subtitulo", fontName="Helvetica",
                                    fontSize=11, leading=15, textColor=CINZA),
        "secao": ParagraphStyle("secao", fontName="Helvetica-Bold",
                                fontSize=13, leading=17, textColor=MARINHO,
                                spaceBefore=16, spaceAfter=8),
        "celula": ParagraphStyle("celula", fontName="Helvetica",
                                 fontSize=9.5, leading=13, textColor=MARINHO),
        "celula_cabecalho": ParagraphStyle(
            "celula_cabecalho", fontName="Helvetica-Bold", fontSize=9.5,
            leading=13, textColor=colors.white),
        "rodape": ParagraphStyle("rodape", fontName="Helvetica",
                                 fontSize=8.5, leading=12, textColor=CINZA),
    }


def _grafico_barras(grafico, largura=17 * cm, altura=6.2 * cm):
    """Desenha as séries do gráfico como barras agrupadas por rótulo."""
    rotulos = [str(r) for r in grafico.get("rotulos", [])][:MAX_ROTULOS]
    series = grafico.get("series", [])[:MAX_SERIES]
    if not rotulos or not series:
        return None
    valores_series = []
    maior = 0.0
    for serie in series:
        valores = []
        for valor in list(serie.get("valores", []))[:len(rotulos)]:
            try:
                valores.append(float(valor))
            except (TypeError, ValueError):
                valores.append(0.0)
        valores += [0.0] * (len(rotulos) - len(valores))
        valores_series.append(valores)
        maior = max(maior, max(valores) if valores else 0)
    if maior <= 0:
        maior = 1.0

    desenho = Drawing(largura, altura)
    margem_esq, margem_dir = 12, 8
    base, topo = 34, altura - 26
    area_largura = largura - margem_esq - margem_dir
    grupo = area_largura / len(rotulos)
    largura_barra = max(3, (grupo * 0.72) / len(series))

    desenho.add(Line(margem_esq, base, largura - margem_dir, base,
                     strokeColor=CINZA, strokeWidth=0.7))
    for indice, rotulo in enumerate(rotulos):
        centro = margem_esq + grupo * indice + grupo / 2
        inicio = centro - (largura_barra * len(series)) / 2
        for s, valores in enumerate(valores_series):
            altura_barra = (valores[indice] / maior) * (topo - base)
            desenho.add(Rect(inicio + s * largura_barra, base,
                             largura_barra - 1, max(altura_barra, 0),
                             fillColor=SERIES_CORES[s % len(SERIES_CORES)],
                             strokeColor=None))
        texto = rotulo if len(rotulo) <= 14 else rotulo[:13] + "…"
        desenho.add(String(centro, base - 13, texto, fontName="Helvetica",
                           fontSize=7.5, fillColor=CINZA, textAnchor="middle"))
    # Legenda das séries no topo.
    x = margem_esq
    for s, serie in enumerate(series):
        desenho.add(Rect(x, altura - 14, 10, 8,
                         fillColor=SERIES_CORES[s % len(SERIES_CORES)],
                         strokeColor=None))
        nome = str(serie.get("nome", ""))[:28]
        desenho.add(String(x + 14, altura - 13, nome, fontName="Helvetica",
                           fontSize=8.5, fillColor=MARINHO))
        x += 18 + len(nome) * 5.2
    return desenho


def gerar_pdf(resultado):
    """Monta o PDF do relatório e devolve os bytes."""
    if not isinstance(resultado, dict):
        raise ValueError("Resultado inválido para gerar o relatório.")
    estilos = _estilos()
    buffer = io.BytesIO()
    documento = SimpleDocTemplate(
        buffer, pagesize=A4,
        leftMargin=1.8 * cm, rightMargin=1.8 * cm,
        topMargin=1.8 * cm, bottomMargin=1.8 * cm,
        title="Relatório Aurimetrics", author="Aurimetrics")

    modelo_nome = _texto(resultado.get("modelo_nome", "Relatório"))
    linhas = resultado.get("linhas_processadas", "")
    hoje = date.today().strftime("%d/%m/%Y")

    elementos = [
        Paragraph("Aurimetrics", estilos["titulo"]),
        Paragraph(f"Relatório — {modelo_nome}", estilos["subtitulo"]),
        Paragraph(f"Gerado em {hoje} · {escape(str(linhas))} linhas da planilha",
                  estilos["subtitulo"]),
        Spacer(1, 0.35 * cm),
    ]

    kpis = resultado.get("kpis", [])[:MAX_KPIS]
    if kpis:
        elementos.append(Paragraph("Indicadores principais", estilos["secao"]))
        dados = [[Paragraph(_texto(kpi.get("rotulo", "")), estilos["celula"]),
                  Paragraph(f"<b>{_formatar(kpi.get('valor'), kpi.get('formato'))}</b>",
                            estilos["celula"])]
                 for kpi in kpis if isinstance(kpi, dict)]
        tabela_kpis = Table(dados, colWidths=[9 * cm, 8 * cm])
        tabela_kpis.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), FUNDO),
            ("BOX", (0, 0), (-1, -1), 0.7, MARINHO),
            ("INNERGRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#c9d6ea")),
            ("LINEBELOW", (0, 0), (-1, 0), 2, DOURADO),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("TOPPADDING", (0, 0), (-1, -1), 6),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ("LEFTPADDING", (0, 0), (-1, -1), 9),
        ]))
        elementos.append(tabela_kpis)

    for grafico in resultado.get("graficos", [])[:MAX_GRAFICOS]:
        if not isinstance(grafico, dict):
            continue
        desenho = _grafico_barras(grafico)
        if desenho is None:
            continue
        elementos.append(Paragraph(_texto(grafico.get("titulo", "Gráfico")),
                                   estilos["secao"]))
        elementos.append(desenho)

    tabela = resultado.get("tabela") or {}
    colunas = [str(c) for c in tabela.get("colunas", [])][:MAX_COLUNAS_TABELA]
    registros = tabela.get("linhas", [])[:MAX_LINHAS_TABELA]
    if colunas and registros:
        titulo = _texto(tabela.get("titulo", "Detalhes"))
        elementos.append(Paragraph(titulo, estilos["secao"]))
        cabecalho = [Paragraph(_texto(c), estilos["celula_cabecalho"])
                     for c in colunas]
        corpo = []
        for registro in registros:
            celulas = []
            for indice, coluna in enumerate(colunas):
                valor = registro[indice] if indice < len(registro) else ""
                eh_dinheiro = isinstance(valor, (int, float)) and any(
                    termo in coluna.lower()
                    for termo in ("valor", "receita", "honor", "salário",
                                  "salario", "investimento", "custo"))
                texto = (_formatar(valor, "moeda") if eh_dinheiro
                         else _formatar(valor) if isinstance(valor, (int, float))
                         else _texto(valor))
                celulas.append(Paragraph(texto, estilos["celula"]))
            corpo.append(celulas)
        largura_coluna = (17 * cm) / len(colunas)
        tabela_pdf = Table([cabecalho] + corpo,
                           colWidths=[largura_coluna] * len(colunas),
                           repeatRows=1)
        tabela_pdf.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), MARINHO),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1),
             [colors.white, FUNDO]),
            ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#c9d6ea")),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("TOPPADDING", (0, 0), (-1, -1), 5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
            ("LEFTPADDING", (0, 0), (-1, -1), 7),
        ]))
        elementos.append(tabela_pdf)

    analises = [a for a in resultado.get("analises", [])
                if isinstance(a, dict)]
    if analises:
        elementos.append(Paragraph("Análises de decisão", estilos["secao"]))
        for analise in analises:
            elementos.append(Paragraph(
                f"<b>{_texto(analise.get('titulo', ''))}</b>",
                estilos["celula"]))
            for item in analise.get("itens", []):
                if not isinstance(item, dict):
                    continue
                valor = (_texto(item.get("valor"))
                         if item.get("formato") == "texto"
                         else _formatar(item.get("valor"),
                                        item.get("formato")))
                detalhe = _texto(item.get("detalhe", ""), 200)
                elementos.append(Paragraph(
                    f"{_texto(item.get('rotulo', ''), 160)}: <b>{valor}</b>"
                    + (f" — {detalhe}" if detalhe else ""),
                    estilos["celula"]))
            if analise.get("aviso"):
                elementos.append(Paragraph(_texto(analise["aviso"], 240),
                                           estilos["subtitulo"]))
            elementos.append(Spacer(1, 0.25 * cm))

    elementos.append(Spacer(1, 0.7 * cm))
    elementos.append(Paragraph(
        "Relatório gerado pelo Aurimetrics a partir da planilha enviada pela empresa.",
        estilos["rodape"]))

    documento.build(elementos)
    return buffer.getvalue()


def _tabela_simples(estilos, cabecalho, linhas, larguras):
    dados = [[Paragraph(_texto(coluna), estilos["celula_cabecalho"])
              for coluna in cabecalho]]
    for linha in linhas:
        dados.append([Paragraph(_texto(valor, 200), estilos["celula"])
                      for valor in linha])
    tabela = Table(dados, colWidths=larguras, repeatRows=1)
    tabela.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), MARINHO),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, FUNDO]),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#c9d6ea")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("LEFTPADDING", (0, 0), (-1, -1), 7),
    ]))
    return tabela


def _data_br(valor):
    texto = str(valor or "")[:10]
    partes = texto.split("-")
    if len(partes) == 3:
        return f"{partes[2]}/{partes[1]}/{partes[0]}"
    return texto


def gerar_pdf_cliente(escritorio, cliente, competencia, fechamento,
                      obrigacoes, honorario, resultado=None):
    """Relatório mensal para o escritório enviar ao cliente atendido.

    Leva a identidade do escritório no cabeçalho e só os registros
    reais daquele cliente na competência: fechamento, obrigações,
    honorário e, se houver, os indicadores do dashboard gerado.
    """
    estilos = _estilos()
    buffer = io.BytesIO()
    documento = SimpleDocTemplate(
        buffer, pagesize=A4,
        leftMargin=1.8 * cm, rightMargin=1.8 * cm,
        topMargin=1.8 * cm, bottomMargin=1.8 * cm,
        title=f"Relatório mensal — {cliente.get('nome', '')}",
        author=str(escritorio)[:80])
    ano, mes = competencia.split("-")
    elementos = [
        Paragraph(_texto(escritorio), estilos["titulo"]),
        Paragraph("Relatório mensal de contabilidade", estilos["subtitulo"]),
        Paragraph(
            f"Cliente: <b>{_texto(cliente.get('nome', ''))}</b> · "
            f"Competência: {mes}/{ano} · "
            f"Gerado em {date.today().strftime('%d/%m/%Y')}",
            estilos["subtitulo"]),
        Spacer(1, 0.35 * cm),
    ]
    if cliente.get("regime"):
        elementos.append(Paragraph(
            f"Regime tributário: {_texto(cliente['regime'])}",
            estilos["subtitulo"]))

    elementos.append(Paragraph(
        f"Fechamento do mês — {fechamento['percentual']}% concluído",
        estilos["secao"]))
    elementos.append(_tabela_simples(
        estilos, ["Item", "Situação", "Detalhe"],
        [[item["rotulo"],
          "Concluído" if item["concluido"] else "Pendente",
          item.get("detalhe", "")]
         for item in fechamento["itens"]],
        [6 * cm, 3.5 * cm, 7.5 * cm]))

    elementos.append(Paragraph("Obrigações da competência",
                               estilos["secao"]))
    if obrigacoes:
        situacoes = {"concluida": "Concluída", "atrasada": "Atrasada",
                     "vence_hoje": "Vence hoje", "em_dia": "Em dia"}
        elementos.append(_tabela_simples(
            estilos, ["Obrigação", "Tipo", "Vencimento", "Situação"],
            [[o["titulo"], o["tipo"], _data_br(o["vencimento"]),
              situacoes.get(o.get("situacao"), o["status"])]
             for o in obrigacoes],
            [7 * cm, 3.5 * cm, 3.5 * cm, 3 * cm]))
    else:
        elementos.append(Paragraph(
            "Nenhuma obrigação cadastrada nesta competência.",
            estilos["celula"]))

    elementos.append(Paragraph("Honorários do escritório",
                               estilos["secao"]))
    if honorario:
        situacoes = {"pago": "Pago", "atrasado": "Atrasado",
                     "vence_hoje": "Vence hoje", "em_aberto": "Em aberto"}
        elementos.append(_tabela_simples(
            estilos, ["Valor", "Vencimento", "Situação"],
            [[_formatar(honorario["valor"], "moeda"),
              _data_br(honorario["vencimento"]),
              situacoes.get(honorario.get("situacao"), "")]],
            [6 * cm, 5.5 * cm, 5.5 * cm]))
    else:
        elementos.append(Paragraph(
            "Honorário desta competência ainda não gerado.",
            estilos["celula"]))

    if isinstance(resultado, dict) and resultado.get("kpis"):
        elementos.append(Paragraph(
            "Indicadores da empresa no período", estilos["secao"]))
        elementos.append(_tabela_simples(
            estilos, ["Indicador", "Valor"],
            [[kpi.get("rotulo", ""),
              _formatar(kpi.get("valor"), kpi.get("formato"))]
             for kpi in resultado["kpis"][:MAX_KPIS]
             if isinstance(kpi, dict)],
            [9 * cm, 8 * cm]))
        saude = resultado.get("saude") or {}
        if saude.get("nota") is not None:
            elementos.append(Paragraph(
                f"Saúde financeira: <b>{str(saude['nota']).replace('.', ',')}"
                f" de 10</b> — {_texto(saude.get('leitura', ''), 200)}",
                estilos["celula"]))

    elementos.append(Spacer(1, 0.7 * cm))
    elementos.append(Paragraph(
        f"Relatório preparado por {_texto(escritorio)} com o Aurimetrics, "
        "a partir dos registros do escritório.",
        estilos["rodape"]))
    documento.build(elementos)
    return buffer.getvalue()
