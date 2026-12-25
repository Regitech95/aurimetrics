"""Exportação do dashboard em Excel (.xlsx) e apresentação (.pptx).

Recebe o mesmo dicionário que a API devolve para a tela — só entram
os dados reais do resultado, nada é inventado. O Excel traz abas de
resumo, dados dos gráficos e tabela de detalhes, com números de
verdade (dá para somar e filtrar). A apresentação monta slides de
reunião: capa, indicadores, comparação, um gráfico por slide,
alertas e detalhes.
"""

import io
from datetime import date

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from relatorio import _formatar

MARINHO = "0A2342"
DOURADO = "F2B63C"
FUNDO = "EEF3FB"
BRANCO = "FFFFFF"

MAX_KPIS = 12
MAX_GRAFICOS = 8
MAX_ROTULOS = 60
MAX_SERIES = 4
MAX_LINHAS_TABELA = 500
MAX_COLUNAS_TABELA = 10
MAX_ALERTAS = 20


def _numero(valor):
    try:
        return float(valor)
    except (TypeError, ValueError):
        return None


def _formato_excel(formato):
    return {"moeda": 'R$ #,##0.00', "percentual": '0.0"%"',
            "multiplo": '0.00"x"'}.get(formato, '#,##0.##')


def _cabecalho(planilha, linha, valores):
    preenchimento = PatternFill("solid", fgColor=MARINHO)
    fonte = Font(bold=True, color=BRANCO)
    for coluna, valor in enumerate(valores, start=1):
        celula = planilha.cell(row=linha, column=coluna, value=valor)
        celula.fill = preenchimento
        celula.font = fonte
        celula.alignment = Alignment(vertical="center")


def _ajustar_larguras(planilha, larguras):
    for indice, largura in enumerate(larguras, start=1):
        planilha.column_dimensions[get_column_letter(indice)].width = largura


def gerar_excel(resultado):
    """Monta a planilha de reunião e devolve os bytes do .xlsx."""
    if not isinstance(resultado, dict):
        raise ValueError("Resultado inválido para exportar.")
    livro = Workbook()
    modelo_nome = str(resultado.get("modelo_nome", "Relatório"))[:80]
    hoje = date.today().strftime("%d/%m/%Y")

    # ---- Aba Resumo: indicadores, comparação e alertas ----
    resumo = livro.active
    resumo.title = "Resumo"
    resumo["A1"] = "Aurimetrics"
    resumo["A1"].font = Font(bold=True, size=16, color=MARINHO)
    resumo["A2"] = f"Relatório — {modelo_nome}"
    resumo["A3"] = (f"Gerado em {hoje} · "
                    f"{resultado.get('linhas_processadas', '')} linhas da planilha")
    linha = 5
    kpis = [k for k in resultado.get("kpis", [])[:MAX_KPIS]
            if isinstance(k, dict)]
    if kpis:
        resumo.cell(row=linha, column=1, value="Indicadores principais").font = \
            Font(bold=True, size=12, color=MARINHO)
        linha += 1
        _cabecalho(resumo, linha, ["Indicador", "Valor"])
        linha += 1
        for kpi in kpis:
            resumo.cell(row=linha, column=1,
                        value=str(kpi.get("rotulo", ""))[:120])
            numero = _numero(kpi.get("valor"))
            celula = resumo.cell(row=linha, column=2,
                                 value=numero if numero is not None
                                 else str(kpi.get("valor", ""))[:120])
            if numero is not None:
                celula.number_format = _formato_excel(kpi.get("formato"))
            if linha % 2 == 0:
                for coluna in (1, 2):
                    resumo.cell(row=linha, column=coluna).fill = \
                        PatternFill("solid", fgColor=FUNDO)
            linha += 1
        linha += 1

    comparacoes = [c for c in resultado.get("comparacao", [])
                   if isinstance(c, dict)]
    if comparacoes:
        resumo.cell(row=linha, column=1,
                    value="Comparação com o período anterior").font = \
            Font(bold=True, size=12, color=MARINHO)
        linha += 1
        _cabecalho(resumo, linha, ["Indicador", "Período anterior",
                                   "Valor anterior", "Período atual",
                                   "Valor atual", "Variação"])
        linha += 1
        for comp in comparacoes:
            resumo.cell(row=linha, column=1,
                        value=str(comp.get("rotulo", ""))[:120])
            resumo.cell(row=linha, column=2,
                        value=str(comp.get("periodo_anterior", "")))
            anterior = resumo.cell(row=linha, column=3,
                                   value=_numero(comp.get("valor_anterior")))
            anterior.number_format = _formato_excel(comp.get("formato"))
            resumo.cell(row=linha, column=4,
                        value=str(comp.get("periodo_atual", "")))
            atual = resumo.cell(row=linha, column=5,
                                value=_numero(comp.get("valor_atual")))
            atual.number_format = _formato_excel(comp.get("formato"))
            variacao = _numero(comp.get("variacao_percentual"))
            celula_var = resumo.cell(
                row=linha, column=6,
                value=variacao if variacao is not None
                else "sem base no mês anterior")
            if variacao is not None:
                celula_var.number_format = '+0.0"%";-0.0"%"'
            linha += 1
        linha += 1

    alertas = [a for a in resultado.get("alertas", [])[:MAX_ALERTAS]
               if isinstance(a, dict)]
    if alertas:
        resumo.cell(row=linha, column=1, value="Alertas").font = \
            Font(bold=True, size=12, color=MARINHO)
        linha += 1
        _cabecalho(resumo, linha, ["Nível", "Alerta", "Descrição"])
        linha += 1
        niveis = {"critico": "Crítico", "atencao": "Atenção", "info": "Info"}
        for alerta in alertas:
            resumo.cell(row=linha, column=1,
                        value=niveis.get(alerta.get("nivel"), ""))
            resumo.cell(row=linha, column=2,
                        value=str(alerta.get("titulo", ""))[:160])
            resumo.cell(row=linha, column=3,
                        value=str(alerta.get("descricao", ""))[:300])
            linha += 1
    analises = [a for a in resultado.get("analises", [])
                if isinstance(a, dict)]
    if analises:
        resumo.cell(row=linha, column=1,
                    value="Análises de decisão").font = \
            Font(bold=True, size=12, color=MARINHO)
        linha += 1
        for analise in analises:
            resumo.cell(row=linha, column=1,
                        value=str(analise.get("titulo", ""))[:120]).font = \
                Font(bold=True)
            linha += 1
            for item in analise.get("itens", []):
                if not isinstance(item, dict):
                    continue
                resumo.cell(row=linha, column=1,
                            value=str(item.get("rotulo", ""))[:160])
                numero = _numero(item.get("valor"))
                celula = resumo.cell(
                    row=linha, column=2,
                    value=numero if numero is not None
                    else str(item.get("valor", ""))[:60])
                if numero is not None:
                    celula.number_format = _formato_excel(item.get("formato"))
                resumo.cell(row=linha, column=3,
                            value=str(item.get("detalhe", ""))[:200])
                linha += 1
            if analise.get("aviso"):
                resumo.cell(row=linha, column=1,
                            value=str(analise["aviso"])[:240])
                linha += 1
            linha += 1
    _ajustar_larguras(resumo, [34, 20, 20, 18, 20, 22])
    resumo.sheet_properties.pageSetUpPr.fitToPage = True

    # ---- Aba Gráficos: os dados por trás de cada gráfico ----
    graficos = [g for g in resultado.get("graficos", [])[:MAX_GRAFICOS]
                if isinstance(g, dict) and g.get("rotulos")]
    if graficos:
        aba = livro.create_sheet("Gráficos")
        linha = 1
        for grafico in graficos:
            rotulos = [str(r)[:80] for r in grafico["rotulos"]][:MAX_ROTULOS]
            series = grafico.get("series", [])[:MAX_SERIES]
            aba.cell(row=linha, column=1,
                     value=str(grafico.get("titulo", "Gráfico"))[:120]).font = \
                Font(bold=True, size=12, color=MARINHO)
            linha += 1
            _cabecalho(aba, linha,
                       [""] + [str(s.get("nome", ""))[:60] for s in series])
            linha += 1
            for indice, rotulo in enumerate(rotulos):
                aba.cell(row=linha, column=1, value=rotulo)
                for coluna, serie in enumerate(series, start=2):
                    valores = serie.get("valores", [])
                    valor = valores[indice] if indice < len(valores) else None
                    celula = aba.cell(row=linha, column=coluna,
                                      value=_numero(valor))
                    celula.number_format = '#,##0.##'
                linha += 1
            linha += 1
        _ajustar_larguras(aba, [30, 20, 20, 20, 20])

    # ---- Aba Detalhes: a tabela do dashboard ----
    tabela = resultado.get("tabela") or {}
    colunas = [str(c)[:80] for c in tabela.get("colunas", [])][:MAX_COLUNAS_TABELA]
    registros = tabela.get("linhas", [])[:MAX_LINHAS_TABELA]
    if colunas and registros:
        aba = livro.create_sheet("Detalhes")
        aba.cell(row=1, column=1,
                 value=str(tabela.get("titulo", "Detalhes"))[:120]).font = \
            Font(bold=True, size=12, color=MARINHO)
        _cabecalho(aba, 2, colunas)
        for numero_linha, registro in enumerate(registros, start=3):
            for coluna in range(1, len(colunas) + 1):
                valor = registro[coluna - 1] if coluna - 1 < len(registro) else ""
                numero = _numero(valor) if isinstance(valor, (int, float)) else None
                celula = aba.cell(row=numero_linha, column=coluna,
                                  value=numero if numero is not None
                                  else str(valor)[:200])
                if numero is not None:
                    celula.number_format = '#,##0.##'
        aba.freeze_panes = "A3"
        aba.auto_filter.ref = (
            f"A2:{get_column_letter(len(colunas))}{2 + len(registros)}")
        _ajustar_larguras(aba, [24] * len(colunas))

    buffer = io.BytesIO()
    livro.save(buffer)
    return buffer.getvalue()


# ---------- Apresentação (slides) ----------

def gerar_apresentacao(resultado):
    """Monta os slides de reunião e devolve os bytes do .pptx."""
    if not isinstance(resultado, dict):
        raise ValueError("Resultado inválido para exportar.")
    from pptx import Presentation
    from pptx.chart.data import CategoryChartData
    from pptx.dml.color import RGBColor
    from pptx.enum.chart import XL_CHART_TYPE
    from pptx.util import Cm, Pt

    marinho = RGBColor(0x0A, 0x23, 0x42)
    dourado = RGBColor(0xF2, 0xB6, 0x3C)
    cinza = RGBColor(0x5A, 0x6B, 0x82)
    branco = RGBColor(0xFF, 0xFF, 0xFF)

    apresentacao = Presentation()
    apresentacao.slide_width = Cm(28)
    apresentacao.slide_height = Cm(15.75)
    em_branco = apresentacao.slide_layouts[6]
    modelo_nome = str(resultado.get("modelo_nome", "Relatório"))[:80]
    hoje = date.today().strftime("%d/%m/%Y")

    def fundo(slide, cor):
        preenchimento = slide.background.fill
        preenchimento.solid()
        preenchimento.fore_color.rgb = cor

    def texto(slide, esquerda, topo, largura, altura, conteudo,
              tamanho=18, negrito=False, cor=marinho):
        caixa = slide.shapes.add_textbox(Cm(esquerda), Cm(topo),
                                         Cm(largura), Cm(altura))
        paragrafo = caixa.text_frame.paragraphs[0]
        paragrafo.text = conteudo
        paragrafo.font.size = Pt(tamanho)
        paragrafo.font.bold = negrito
        paragrafo.font.color.rgb = cor
        caixa.text_frame.word_wrap = True
        return caixa

    def linhas(slide, esquerda, topo, largura, itens, tamanho=16):
        caixa = slide.shapes.add_textbox(Cm(esquerda), Cm(topo),
                                         Cm(largura), Cm(10))
        quadro = caixa.text_frame
        quadro.word_wrap = True
        for indice, item in enumerate(itens):
            paragrafo = (quadro.paragraphs[0] if indice == 0
                         else quadro.add_paragraph())
            paragrafo.text = item
            paragrafo.font.size = Pt(tamanho)
            paragrafo.font.color.rgb = marinho
            paragrafo.space_after = Pt(10)

    # Capa
    slide = apresentacao.slides.add_slide(em_branco)
    fundo(slide, marinho)
    texto(slide, 2, 4.2, 24, 2, "Aurimetrics", 40, True, dourado)
    texto(slide, 2, 6.6, 24, 1.5, f"Relatório — {modelo_nome}", 26, False,
          branco)
    texto(slide, 2, 8.6, 24, 1,
          f"Gerado em {hoje} · {resultado.get('linhas_processadas', '')} "
          f"linhas da planilha", 16, False, branco)

    # Indicadores
    kpis = [k for k in resultado.get("kpis", [])[:MAX_KPIS]
            if isinstance(k, dict)]
    if kpis:
        slide = apresentacao.slides.add_slide(em_branco)
        texto(slide, 2, 1, 24, 1.5, "Indicadores principais", 28, True)
        linhas(slide, 2, 3, 24, [
            f"{kpi.get('rotulo', '')}: "
            f"{_formatar(kpi.get('valor'), kpi.get('formato'))}"
            for kpi in kpis], tamanho=20)

    # Comparação de períodos
    comparacoes = [c for c in resultado.get("comparacao", [])
                   if isinstance(c, dict)]
    if comparacoes:
        slide = apresentacao.slides.add_slide(em_branco)
        texto(slide, 2, 1, 24, 1.5, "Comparação com o período anterior",
              28, True)
        itens = []
        for comp in comparacoes:
            variacao = comp.get("variacao_percentual")
            seta = {"subiu": "▲", "caiu": "▼"}.get(comp.get("direcao"), "■")
            texto_variacao = (
                f"{seta} {abs(variacao):.1f}%".replace(".", ",")
                if isinstance(variacao, (int, float))
                else "sem base no mês anterior")
            itens.append(
                f"{comp.get('rotulo', '')} — {comp.get('periodo_atual', '')}: "
                f"{_formatar(comp.get('valor_atual'), comp.get('formato'))} "
                f"(antes {_formatar(comp.get('valor_anterior'), comp.get('formato'))}) "
                f"· {texto_variacao}")
        linhas(slide, 2, 3, 24, itens, tamanho=20)

    # Um gráfico por slide, com gráfico de verdade (editável)
    for grafico in [g for g in resultado.get("graficos", [])[:MAX_GRAFICOS]
                    if isinstance(g, dict) and g.get("rotulos")]:
        rotulos = [str(r)[:40] for r in grafico["rotulos"]][:24]
        series = grafico.get("series", [])[:MAX_SERIES]
        if not series:
            continue
        slide = apresentacao.slides.add_slide(em_branco)
        texto(slide, 2, 0.8, 24, 1.4,
              str(grafico.get("titulo", "Gráfico"))[:100], 26, True)
        dados = CategoryChartData()
        dados.categories = rotulos
        for serie in series:
            valores = []
            for indice in range(len(rotulos)):
                bruto = serie.get("valores", [])
                numero = _numero(bruto[indice]) if indice < len(bruto) else None
                valores.append(numero if numero is not None else 0.0)
            dados.add_series(str(serie.get("nome", ""))[:60], valores)
        tipo = (XL_CHART_TYPE.LINE if grafico.get("tipo") == "linha"
                else XL_CHART_TYPE.COLUMN_CLUSTERED)
        slide.shapes.add_chart(tipo, Cm(2), Cm(2.6), Cm(24), Cm(11.5), dados)

    # Alertas
    alertas = [a for a in resultado.get("alertas", [])[:MAX_ALERTAS]
               if isinstance(a, dict)]
    if alertas:
        slide = apresentacao.slides.add_slide(em_branco)
        texto(slide, 2, 1, 24, 1.5, "Alertas", 28, True)
        linhas(slide, 2, 3, 24, [
            f"{alerta.get('titulo', '')} — {alerta.get('descricao', '')}"
            for alerta in alertas], tamanho=17)

    # Análises de decisão
    analises = [a for a in resultado.get("analises", [])
                if isinstance(a, dict)]
    if analises:
        slide = apresentacao.slides.add_slide(em_branco)
        texto(slide, 2, 1, 24, 1.5, "Análises de decisão", 28, True)
        itens = []
        for analise in analises:
            for item in analise.get("itens", [])[:3]:
                if isinstance(item, dict):
                    valor = (_formatar(item.get("valor"),
                                       item.get("formato"))
                             if item.get("formato") != "texto"
                             else str(item.get("valor", "")))
                    itens.append(f"{item.get('rotulo', '')}: {valor}")
            if analise.get("aviso"):
                itens.append(str(analise["aviso"]))
        linhas(slide, 2, 3, 24, itens[:10], tamanho=16)

    # Encerramento
    slide = apresentacao.slides.add_slide(em_branco)
    fundo(slide, marinho)
    texto(slide, 2, 6, 24, 2, "Aurimetrics", 34, True, dourado)
    texto(slide, 2, 8.2, 24, 1.2,
          "Relatório gerado a partir da planilha enviada pela empresa.",
          16, False, branco)

    buffer = io.BytesIO()
    apresentacao.save(buffer)
    return buffer.getvalue()
