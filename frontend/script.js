// A API é chamada pelo mesmo endereço que serviu a página: no Docker, o
// nginx do frontend faz proxy de /api para o backend. Assim funciona em
// 127.0.0.1, localhost ou qualquer domínio, sem endereço fixo no código.
// Sem Docker (frontend servido à parte), cai para o mesmo host na porta 5000.
const API_BASE = "";
const API_RESERVA = window.location.hostname
  ? `${window.location.protocol}//${window.location.hostname}:5000`
  : "";
const LIMITE_MB = 50;

class ErroTempoEsgotado extends Error {}

async function buscarComTimeout(endereco, opcoes, limiteMs) {
  const controlador = new AbortController();
  const relogio = setTimeout(() => controlador.abort(), limiteMs);
  try {
    return await fetch(endereco, { ...opcoes, signal: controlador.signal });
  } catch (erro) {
    if (erro.name === "AbortError") throw new ErroTempoEsgotado();
    throw erro;
  } finally {
    clearTimeout(relogio);
  }
}

// Chama a API com tempo limite: nunca fica carregando para sempre.
// Se o caminho relativo não responder (frontend sem proxy), tenta o
// mesmo host na porta 5000 antes de desistir.
async function chamarApi(caminho, opcoes = {}, limiteMs = 60000) {
  // credentials: envia o cookie de sessão junto com cada pedido.
  opcoes = { credentials: "include", ...opcoes };
  try {
    const resposta = await buscarComTimeout(API_BASE + caminho, opcoes, limiteMs);
    if (![404, 502, 503, 504].includes(resposta.status) || !API_RESERVA) {
      return resposta;
    }
  } catch (erro) {
    if (erro instanceof ErroTempoEsgotado || !API_RESERVA) throw erro;
  }
  return buscarComTimeout(API_RESERVA + caminho, opcoes, limiteMs);
}

function mensagemFalhaServidor(erro, acao) {
  if (erro instanceof ErroTempoEsgotado) {
    return `O servidor demorou demais para ${acao}. Confira se ele continua ` +
           "rodando e tente de novo; se a planilha for muito grande, " +
           "tente uma menor para testar.";
  }
  return `Não consegui falar com o servidor para ${acao}. ` +
         "Confira se o Aurimetrics continua rodando e tente de novo.";
}

function marcarStatusServidor(conectado) {
  const selo = el("status-servidor");
  if (!selo) return;
  selo.classList.toggle("conectado", conectado);
  selo.classList.toggle("indisponivel", !conectado);
  selo.lastChild.textContent = conectado
    ? "Servidor conectado" : "Servidor indisponível";
}

const CORES = ["#f2b63c", "#4db2ff", "#5fd68b", "#ff8a5c",
               "#b18cff", "#ff7a9c", "#4dd8d0", "#d8e04d"];

let modeloSelecionado = "vendas";
let arquivoSelecionado = null;
let modelosDisponiveis = [];
let graficosAtivos = [];
let ultimoResultado = null;
let tokenCsrf = "";
let modoAcesso = "entrar";
let planoAtual = null;
let desafioDoisFatores = "";

function cabecalhosCsrf(extra = {}) {
  return { ...extra, "X-CSRF-Token": tokenCsrf };
}

const el = (id) => document.getElementById(id);

function mostrarMensagem(texto, tipo = "") {
  const mensagem = el("mensagem");
  mensagem.textContent = texto;
  mensagem.className = "mensagem " + tipo;
}

function formatarValor(valor, formato) {
  if (formato === "moeda") {
    return valor.toLocaleString("pt-BR", { style: "currency", currency: "BRL" });
  }
  if (formato === "percentual") {
    return Number(valor).toLocaleString("pt-BR") + "%";
  }
  if (formato === "multiplo") {
    return Number(valor).toLocaleString("pt-BR") + "x";
  }
  return Number(valor).toLocaleString("pt-BR");
}

// ---------- Modelos ----------

async function carregarModelos() {
  try {
    const resposta = await chamarApi("/api/modelos", {}, 15000);
    if (!resposta.ok) throw new Error();
    modelosDisponiveis = (await resposta.json()).modelos;
    marcarStatusServidor(true);
  } catch (erro) {
    marcarStatusServidor(false);
    mostrarMensagem(mensagemFalhaServidor(erro, "carregar os modelos") +
                    " Recarregue a página depois de conferir.", "erro");
    return;
  }
  desenharModelos();
}

function desenharModelos() {
  if (modelosDisponiveis.length &&
      !modelosDisponiveis.some((m) => m.id === modeloSelecionado)) {
    modeloSelecionado = modelosDisponiveis[0].id;
  }
  const caixa = el("modelos");
  caixa.innerHTML = "";
  for (const modelo of modelosDisponiveis) {
    const botao = document.createElement("button");
    botao.type = "button";
    botao.className = "modelo" + (modelo.id === modeloSelecionado ? " selecionado" : "");
    botao.setAttribute("role", "radio");
    botao.setAttribute("aria-checked", modelo.id === modeloSelecionado);
    botao.innerHTML = `<h3></h3><p></p>`;
    botao.querySelector("h3").textContent = modelo.nome;
    botao.querySelector("p").textContent = modelo.descricao;
    botao.addEventListener("click", () => {
      modeloSelecionado = modelo.id;
      desenharModelos();
    });
    caixa.appendChild(botao);
  }
  const atual = modelosDisponiveis.find((m) => m.id === modeloSelecionado);
  if (atual) {
    const opcionais = atual.colunas_opcionais.length
      ? ` Opcionais: ${atual.colunas_opcionais.join(", ")}.`
      : "";
    el("colunas-esperadas").innerHTML =
      `Colunas obrigatórias da planilha: <strong></strong>.${opcionais}`;
    el("colunas-esperadas").querySelector("strong").textContent =
      atual.colunas_obrigatorias.join(", ");
  }
}

// ---------- Envio do arquivo ----------

function selecionarArquivo(arquivo) {
  if (arquivo && arquivo.size > LIMITE_MB * 1024 * 1024) {
    arquivoSelecionado = null;
    el("nome-arquivo").textContent = "";
    el("btn-gerar").disabled = true;
    mostrarMensagem(
      `Arquivo maior que ${LIMITE_MB} MB. Reduza a planilha e tente de novo.`,
      "erro");
    return;
  }
  arquivoSelecionado = arquivo;
  el("nome-arquivo").textContent = arquivo ? `Arquivo: ${arquivo.name}` : "";
  el("btn-gerar").disabled = !arquivo;
  mostrarMensagem("");
}

function configurarEnvio() {
  const area = el("area-envio");
  const entrada = el("arquivo");

  area.addEventListener("click", () => entrada.click());
  area.addEventListener("keydown", (evento) => {
    if (evento.key === "Enter" || evento.key === " ") entrada.click();
  });
  entrada.addEventListener("change", () => {
    if (entrada.files.length) selecionarArquivo(entrada.files[0]);
  });
  for (const evento of ["dragover", "dragenter"]) {
    area.addEventListener(evento, (e) => {
      e.preventDefault();
      area.classList.add("arrastando");
    });
  }
  for (const evento of ["dragleave", "drop"]) {
    area.addEventListener(evento, (e) => {
      e.preventDefault();
      area.classList.remove("arrastando");
    });
  }
  area.addEventListener("drop", (e) => {
    const arquivo = e.dataTransfer.files[0];
    if (arquivo) selecionarArquivo(arquivo);
  });

  el("btn-gerar").addEventListener("click", gerarDashboard);
  el("btn-exemplo").addEventListener("click", usarExemplo);
  el("btn-pdf").addEventListener("click", baixarPdf);
}

async function gerarDashboard() {
  if (!arquivoSelecionado) return;
  const botao = el("btn-gerar");
  botao.disabled = true;
  mostrarMensagem("Processando a planilha...", "carregando");

  const formulario = new FormData();
  formulario.append("planilha", arquivoSelecionado);
  formulario.append("modelo", modeloSelecionado);
  formulario.append("unidade", el("unidade").value.trim());

  try {
    const resposta = await chamarApi("/api/processar", {
      method: "POST",
      headers: cabecalhosCsrf(),
      body: formulario,
    }, 120000);
    const dados = await resposta.json().catch(() => ({}));
    if (!resposta.ok) {
      mostrarMensagem(dados.erro || "Não foi possível processar a planilha.", "erro");
      return;
    }
    mostrarMensagem(dados.aviso_historico ||
                    "Dashboard gerado e salvo no histórico.", "sucesso");
    desenharDashboard(dados);
    carregarHistorico();
    carregarAlertas();
    carregarMetas();
    carregarAuditoria();
  } catch (erro) {
    marcarStatusServidor(false);
    mostrarMensagem(mensagemFalhaServidor(erro, "gerar o dashboard"), "erro");
  } finally {
    botao.disabled = false;
  }
}

// ---------- Planilha de exemplo ----------

const EXEMPLOS = {
  vendas: [
    "Data;Produto;Categoria;Vendedor;Região;Quantidade;Valor",
    "05/01/2026;Camiseta básica;Vestuário;Ana;Sudeste;3;179,70",
    "12/01/2026;Tênis corrida;Calçados;Bruno;Sul;1;349,90",
    "20/01/2026;Mochila urbana;Acessórios;Ana;Sudeste;2;259,80",
    "03/02/2026;Camiseta básica;Vestuário;Carla;Nordeste;5;299,50",
    "14/02/2026;Relógio esportivo;Acessórios;Bruno;Sul;1;499,00",
    "25/02/2026;Tênis corrida;Calçados;Ana;Sudeste;2;699,80",
  ],
  contabilidade: [
    "Data;Descrição;Categoria;Tipo;Valor",
    "05/01/2026;Honorários cliente A;Serviços;Receita;4500,00",
    "10/01/2026;Aluguel do escritório;Estrutura;Despesa;1800,00",
    "15/01/2026;Software contábil;Tecnologia;Despesa;349,90",
    "05/02/2026;Honorários cliente B;Serviços;Receita;5200,00",
    "10/02/2026;Aluguel do escritório;Estrutura;Despesa;1800,00",
    "18/02/2026;Material de escritório;Estrutura;Despesa;220,50",
  ],
  advocacia: [
    "Processo;Cliente;Área;Status;Prazo;Honorários",
    "1001234-56.2026;Empresa Alfa;Cível;Em andamento;10/01/2027;12000,00",
    "1002345-67.2026;João Silva;Trabalhista;Aguardando audiência;20/01/2027;6500,00",
    "1003456-78.2026;Maria Souza;Família;Em andamento;05/03/2027;8000,00",
    "1004567-89.2026;Comércio Beta;Tributário;Encerrado;15/11/2026;15000,00",
  ],
  financeiro: [
    "Vencimento;Descrição;Categoria;Tipo;Valor;Status",
    "10/01/2026;Mensalidade cliente A;Clientes;Receber;2500,00;Recebido",
    "15/01/2026;Aluguel;Estrutura;Pagar;1800,00;Pago",
    "10/02/2026;Mensalidade cliente A;Clientes;Receber;2500,00;Pendente",
    "12/02/2026;Fornecedor de material;Operação;Pagar;940,00;Pendente",
    "20/02/2026;Mensalidade cliente B;Clientes;Receber;1700,00;Pendente",
    "05/03/2026;Impostos;Tributos;Pagar;620,00;Pendente",
  ],
  estoque: [
    "Produto;Categoria;Quantidade em estoque;Estoque mínimo;Custo unitário;Fornecedor",
    "Camiseta básica;Vestuário;120;30;25,00;Confecção Sul",
    "Tênis corrida;Calçados;18;20;180,00;Esporte Total",
    "Mochila urbana;Acessórios;45;15;70,00;Bolsas Prime",
    "Relógio esportivo;Acessórios;4;10;220,00;Tech Time",
    "Boné aba reta;Vestuário;0;12;18,00;Confecção Sul",
  ],
  rh: [
    "Funcionário;Departamento;Cargo;Admissão;Salário;Status",
    "Ana Souza;Comercial;Vendedora;10/01/2025;3200,00;Ativo",
    "Bruno Lima;Comercial;Gerente;15/03/2024;7500,00;Ativo",
    "Carla Mendes;Financeiro;Analista;02/06/2025;4800,00;Ativo",
    "Diego Rocha;Operação;Auxiliar;20/01/2026;2400,00;Ativo",
    "Elisa Prado;Comercial;Vendedora;05/05/2023;3100,00;Desligado",
  ],
  marketing: [
    "Data;Campanha;Canal;Investimento;Cliques;Conversões;Receita gerada",
    "05/01/2026;Verão 2026;Instagram;800,00;2400;96;5200,00",
    "12/01/2026;Busca marca;Google;600,00;1500;75;4300,00",
    "03/02/2026;Verão 2026;Instagram;950,00;2900;121;6800,00",
    "10/02/2026;Remarketing;Google;400,00;900;54;3100,00",
  ],
  atendimento: [
    "Data;Cliente;Canal;Atendente;Assunto;Status;Tempo de resposta (h);Satisfação",
    "05/01/2026;Loja Alfa;WhatsApp;Ana;Dúvida de produto;Resolvido;0,5;5",
    "06/01/2026;Mercado Beta;E-mail;Bruno;Troca;Resolvido;4;4",
    "12/01/2026;Padaria Sol;WhatsApp;Ana;Orçamento;Em andamento;1;",
    "03/02/2026;Loja Alfa;Telefone;Carla;Suporte;Resolvido;2;5",
    "10/02/2026;Oficina Reis;WhatsApp;Bruno;Reclamação;Resolvido;6;3",
  ],
};

function usarExemplo() {
  const linhas = EXEMPLOS[modeloSelecionado] || EXEMPLOS.vendas;
  const arquivo = new File([linhas.join("\n")], `exemplo-${modeloSelecionado}.csv`,
                           { type: "text/csv" });
  selecionarArquivo(arquivo);
  gerarDashboard();
}

// ---------- Dashboard ----------

async function baixarPdf() {
  if (!ultimoResultado) return;
  const botao = el("btn-pdf");
  botao.disabled = true;
  botao.textContent = "Gerando PDF...";
  try {
    const resposta = await chamarApi("/api/relatorio-pdf", {
      method: "POST",
      headers: cabecalhosCsrf({ "Content-Type": "application/json" }),
      body: JSON.stringify(ultimoResultado),
    }, 60000);
    if (!resposta.ok) {
      const dados = await resposta.json().catch(() => ({}));
      mostrarMensagem(dados.erro || "Não foi possível gerar o PDF.", "erro");
      return;
    }
    const arquivo = await resposta.blob();
    const endereco = URL.createObjectURL(arquivo);
    const link = document.createElement("a");
    link.href = endereco;
    link.download = "relatorio-aurimetrics.pdf";
    link.click();
    URL.revokeObjectURL(endereco);
    mostrarMensagem("Relatório em PDF baixado.", "sucesso");
  } catch (erro) {
    marcarStatusServidor(false);
    mostrarMensagem(mensagemFalhaServidor(erro, "gerar o PDF"), "erro");
  } finally {
    botao.disabled = false;
    botao.textContent = "Baixar relatório em PDF";
  }
}

function desenharDashboard(dados) {
  ultimoResultado = dados;
  el("estado-vazio").hidden = true;
  el("resultado").hidden = false;
  el("titulo-resultado").textContent = `Dashboard — ${dados.modelo_nome}`;
  el("resultado-info").textContent =
    `${dados.linhas_processadas} linhas processadas da sua planilha`;

  desenharSaude(dados.saude);
  desenharQualidade(dados.qualidade);
  desenharSimulador(dados.simulador);
  desenharAlertas(el("alertas-resultado"), dados.alertas || []);
  desenharComparacao(dados.comparacao || []);
  desenharAnalises(dados.analises || []);

  const caixaKpis = el("kpis");
  caixaKpis.innerHTML = "";
  for (const kpi of dados.kpis) {
    const cartao = document.createElement("div");
    cartao.className = "kpi";
    cartao.innerHTML = `<div class="kpi-rotulo"></div><div class="kpi-valor"></div>`;
    cartao.querySelector(".kpi-rotulo").textContent = kpi.rotulo;
    cartao.querySelector(".kpi-valor").textContent = formatarValor(kpi.valor, kpi.formato);
    caixaKpis.appendChild(cartao);
  }

  for (const grafico of graficosAtivos) grafico.destroy();
  graficosAtivos = [];
  const caixaGraficos = el("graficos");
  caixaGraficos.innerHTML = "";
  for (const grafico of dados.graficos) {
    const cartao = document.createElement("div");
    cartao.className = "grafico";
    cartao.innerHTML = `<h3></h3><div class="grafico-canvas"><canvas></canvas></div>`;
    cartao.querySelector("h3").textContent = grafico.titulo;
    caixaGraficos.appendChild(cartao);
    graficosAtivos.push(criarGrafico(cartao.querySelector("canvas"), grafico));
  }

  el("titulo-tabela").textContent = dados.tabela.titulo || "Detalhes";
  desenharTabela(dados.tabela);
  el("resultado").scrollIntoView({ behavior: "smooth", block: "start" });
}

function criarGrafico(canvas, grafico) {
  const tipos = { barra: "bar", linha: "line", rosca: "doughnut" };
  const ehRosca = grafico.tipo === "rosca";
  return new Chart(canvas, {
    type: tipos[grafico.tipo] || "bar",
    data: {
      labels: grafico.rotulos,
      datasets: grafico.series.map((serie, indice) => ({
        label: serie.nome,
        data: serie.valores,
        backgroundColor: ehRosca ? CORES : CORES[indice % CORES.length] + "cc",
        borderColor: CORES[indice % CORES.length],
        borderWidth: 2,
        tension: 0.35,
        fill: grafico.tipo === "linha" ? "origin" : false,
      })),
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: {
        legend: { display: ehRosca || grafico.series.length > 1,
                  labels: { color: "#a9bcd8" } },
      },
      scales: ehRosca ? {} : {
        x: { ticks: { color: "#a9bcd8" }, grid: { color: "#23406e55" } },
        y: { ticks: { color: "#a9bcd8" }, grid: { color: "#23406e55" } },
      },
    },
  });
}

function desenharTabela(tabela) {
  const elemento = el("tabela");
  elemento.innerHTML = "";
  const cabecalho = document.createElement("thead");
  const linhaCabecalho = document.createElement("tr");
  for (const coluna of tabela.colunas) {
    const th = document.createElement("th");
    th.textContent = coluna;
    linhaCabecalho.appendChild(th);
  }
  cabecalho.appendChild(linhaCabecalho);
  elemento.appendChild(cabecalho);

  const corpo = document.createElement("tbody");
  if (!tabela.linhas.length) {
    const linha = document.createElement("tr");
    const celula = document.createElement("td");
    celula.colSpan = tabela.colunas.length || 1;
    celula.textContent = "Nenhum registro para mostrar neste recorte.";
    linha.appendChild(celula);
    corpo.appendChild(linha);
  }
  for (const registro of tabela.linhas) {
    const linha = document.createElement("tr");
    registro.forEach((valor, indice) => {
      const celula = document.createElement("td");
      const ehDinheiro = typeof valor === "number" &&
        /valor|receita|honor|sal[aá]rio|investimento|custo/i.test(tabela.colunas[indice] || "");
      celula.textContent = ehDinheiro ? formatarValor(valor, "moeda") : valor;
      linha.appendChild(celula);
    });
    corpo.appendChild(linha);
  }
  elemento.appendChild(corpo);
}

// ---------- Alertas e comparação de períodos ----------

function desenharAlertas(caixa, alertas) {
  caixa.innerHTML = "";
  caixa.hidden = !alertas.length;
  for (const alerta of alertas) {
    const cartao = document.createElement("div");
    cartao.className = "alerta " + alerta.nivel;
    cartao.innerHTML = "<h3></h3><p></p>";
    cartao.querySelector("h3").textContent =
      (alerta.nivel === "critico" ? "🔴 " : "🟡 ") + alerta.titulo;
    cartao.querySelector("p").textContent = alerta.descricao;
    if (alerta.itens && alerta.itens.length) {
      const lista = document.createElement("ul");
      for (const item of alerta.itens) {
        const li = document.createElement("li");
        li.textContent = item;
        lista.appendChild(li);
      }
      cartao.appendChild(lista);
    }
    if (alerta.modelo_nome) {
      const origem = document.createElement("p");
      origem.className = "alerta-origem";
      origem.textContent = `Área: ${alerta.modelo_nome}`;
      cartao.appendChild(origem);
    }
    caixa.appendChild(cartao);
  }
}

function desenharComparacao(comparacoes) {
  const caixa = el("comparacao");
  caixa.innerHTML = "";
  caixa.hidden = !comparacoes.length;
  for (const comp of comparacoes) {
    const cartao = document.createElement("div");
    cartao.className = "comparacao-cartao";
    const seta = comp.direcao === "subiu" ? "▲" :
                 comp.direcao === "caiu" ? "▼" : "■";
    const variacao = comp.variacao_percentual === null
      ? "sem base no mês anterior"
      : `${seta} ${Math.abs(comp.variacao_percentual).toLocaleString("pt-BR")}%`;
    cartao.innerHTML =
      `<div class="kpi-rotulo"></div>
       <div class="comparacao-valores"></div>
       <div class="comparacao-variacao"></div>`;
    cartao.querySelector(".kpi-rotulo").textContent =
      `${comp.rotulo} — ${comp.periodo_atual} x ${comp.periodo_anterior}`;
    cartao.querySelector(".comparacao-valores").textContent =
      `${formatarValor(comp.valor_atual, comp.formato)} neste mês, ` +
      `${formatarValor(comp.valor_anterior, comp.formato)} no mês anterior`;
    const elementoVariacao = cartao.querySelector(".comparacao-variacao");
    elementoVariacao.textContent = variacao;
    elementoVariacao.classList.add(comp.direcao);
    caixa.appendChild(cartao);
  }
}

async function carregarAlertas() {
  try {
    const resposta = await chamarApi("/api/alertas", {}, 15000);
    if (!resposta.ok) return;
    const alertas = (await resposta.json()).alertas;
    el("painel-alertas").hidden = !alertas.length;
    desenharAlertas(el("lista-alertas"), alertas);
  } catch (erro) { /* painel de alertas é complementar */ }
}

// ---------- Histórico ----------

function formatarDataHora(iso) {
  const data = new Date(iso);
  return data.toLocaleString("pt-BR", { dateStyle: "short", timeStyle: "short" });
}

async function carregarHistorico() {
  const caixa = el("lista-historico");
  try {
    const resposta = await chamarApi("/api/historico", {}, 15000);
    if (!resposta.ok) return;
    const relatorios = (await resposta.json()).relatorios;
    caixa.innerHTML = "";
    if (!relatorios.length) {
      caixa.innerHTML = `<p class="historico-vazio">Nenhum relatório salvo ainda.
        Gere o primeiro dashboard e ele aparece aqui.</p>`;
      return;
    }
    for (const relatorio of relatorios) {
      const item = document.createElement("div");
      item.className = "historico-item";
      item.innerHTML =
        `<div class="historico-info"><strong></strong><span></span></div>
         <button class="btn btn-secundario" type="button">Abrir</button>
         <button class="btn btn-secundario" type="button">Excluir</button>`;
      item.querySelector("strong").textContent =
        `${relatorio.modelo_nome} — ${relatorio.nome_arquivo}` +
        (relatorio.unidade ? ` · ${relatorio.unidade}` : "");
      item.querySelector("span").textContent =
        `${formatarDataHora(relatorio.criado_em)} · ` +
        `${relatorio.linhas_processadas} linhas · por ${relatorio.usuario_nome}`;
      const [btnAbrir, btnExcluir] = item.querySelectorAll("button");
      btnAbrir.addEventListener("click", () => abrirRelatorio(relatorio.id));
      btnExcluir.hidden = meuPapel !== "dono";
      btnExcluir.addEventListener("click", () => excluirRelatorio(relatorio.id));
      caixa.appendChild(item);
    }
  } catch (erro) { /* histórico recarrega na próxima ação */ }
}

async function abrirRelatorio(id) {
  try {
    const resposta = await chamarApi(`/api/historico/${id}`, {}, 30000);
    const dados = await resposta.json().catch(() => ({}));
    if (!resposta.ok) {
      mostrarMensagem(dados.erro || "Não consegui abrir o relatório.", "erro");
      return;
    }
    mostrarMensagem("Relatório do histórico aberto.", "sucesso");
    desenharDashboard(dados);
  } catch (erro) {
    mostrarMensagem(mensagemFalhaServidor(erro, "abrir o relatório"), "erro");
  }
}

async function excluirRelatorio(id) {
  if (!window.confirm("Excluir este relatório do histórico?")) return;
  try {
    const resposta = await chamarApi(`/api/historico/${id}`, {
      method: "DELETE", headers: cabecalhosCsrf(),
    }, 15000);
    if (!resposta.ok) {
      const dados = await resposta.json().catch(() => ({}));
      mostrarMensagem(dados.erro || "Não consegui excluir.", "erro");
      return;
    }
    mostrarMensagem("Relatório excluído do histórico.", "sucesso");
    carregarHistorico();
    carregarAlertas();
  } catch (erro) {
    mostrarMensagem(mensagemFalhaServidor(erro, "excluir o relatório"), "erro");
  }
}

// ---------- Acesso (login e cadastro da empresa) ----------

function mostrarMensagemAcesso(texto, tipo = "") {
  const mensagem = el("mensagem-acesso");
  mensagem.textContent = texto;
  mensagem.className = "mensagem " + tipo;
}

function trocarModoAcesso(modo) {
  modoAcesso = modo;
  const criando = modo === "criar";
  el("aba-entrar").classList.toggle("selecionada", !criando);
  el("aba-criar").classList.toggle("selecionada", criando);
  el("aba-entrar").setAttribute("aria-selected", !criando);
  el("aba-criar").setAttribute("aria-selected", criando);
  el("campo-empresa").hidden = !criando;
  el("campo-plano").hidden = !criando;
  el("campo-nome").hidden = !criando;
  el("ajuda-senha").hidden = !criando;
  el("acesso-senha").autocomplete = criando ? "new-password" : "current-password";
  el("btn-acesso").textContent = criando ? "Criar conta e entrar" : "Entrar";
  el("titulo-acesso").textContent = criando
    ? "Crie a conta da sua empresa" : "Entre na sua empresa";
  mostrarMensagemAcesso("");
}

// Seções da tela por módulo: fora do plano, a seção some (e a API
// também bloqueia — esconder na tela é só a parte visível).
const PAINEL_POR_MODULO = {
  historico: "painel-historico",
  metas: "painel-metas",
  comparar_unidades: "painel-unidades",
  equipe: "painel-equipe",
  agendamento: "painel-agendamento",
  contabilidade_terceirizada: "painel-contabilidade",
};

function temModulo(modulo) {
  return !planoAtual || planoAtual.modulos.includes(modulo);
}

function aplicarPlano(plano) {
  planoAtual = plano || null;
  for (const [modulo, painel] of Object.entries(PAINEL_POR_MODULO)) {
    el(painel).hidden = !temModulo(modulo);
  }
  el("btn-tv").hidden = !temModulo("painel_tv");
  if (planoAtual) {
    el("plano-atual").textContent =
      `Plano atual: ${planoAtual.nome}. ${planoAtual.descricao} ` +
      "Trocar de plano não apaga nada do que já foi gerado.";
  }
}

function mostrarAssinatura(assinatura) {
  const caixa = el("assinatura-atual");
  if (!caixa || !assinatura) return;
  const preco = `R$ ${assinatura.preco_mensal}/mês`;
  if (assinatura.status === "teste") {
    caixa.textContent =
      `Teste grátis: faltam ${assinatura.dias_restantes} dia(s). ` +
      `Depois, o plano custa ${preco}. Nada é cobrado sem você assinar.`;
  } else if (assinatura.status === "ativa") {
    caixa.textContent = assinatura.dias_restantes > 0
      ? `Assinatura ativa (${preco}), renovação em ` +
        `${assinatura.dias_restantes} dia(s).`
      : `Assinatura ativa (${preco}).`;
  } else {
    caixa.textContent =
      "Assinatura pausada: você continua consultando tudo o que já " +
      `foi gerado. Para voltar a gerar relatórios, assine por ${preco}.`;
  }
  if (assinatura.desktop && assinatura.desktop.ativo) {
    caixa.textContent +=
      ` Desktop ativo: +R$ ${assinatura.desktop.adicional_mensal}/mês` +
      ` (total R$ ${assinatura.preco_total_mensal}/mês).`;
  }
}

function mostrarAreaEmpresa(dados) {
  tokenCsrf = dados.csrf || tokenCsrf;
  meuPapel = dados.usuario.papel || "dono";
  el("painel-acesso").hidden = true;
  el("area-empresa").hidden = false;
  el("topo-usuario").hidden = false;
  const nomePlano = dados.empresa.plano ? dados.empresa.plano.nome : "";
  el("topo-empresa").textContent =
    `${dados.empresa.nome} · ${dados.usuario.nome} (${meuPapel})` +
    (nomePlano ? ` · ${nomePlano}` : "");
  // Leitor só consulta: o painel de envio some para ele.
  el("painel-envio").hidden = meuPapel === "leitor";
  aplicarPlano(dados.empresa.plano);
  mostrarAssinatura(dados.empresa.assinatura);
  carregarModelos();
  carregarHistorico();
  carregarAlertas();
  el("painel-seguranca").hidden = false;
  carregarSeguranca();
  carregarEquipe();
  carregarAgendamento();
  carregarMetas();
  carregarAuditoria();
  carregarPlanos();
  if (temModulo("contabilidade_terceirizada")) carregarContabilidade();
}

// ---------- Planos ----------

function mensagemPlano(texto, tipo = "") {
  const mensagem = el("mensagem-plano");
  mensagem.textContent = texto;
  mensagem.className = "mensagem " + tipo;
}

async function carregarPlanos() {
  try {
    const resposta = await chamarApi("/api/planos", {}, 15000);
    if (!resposta.ok) return;
    const dados = await resposta.json();
    if (dados.atual) aplicarPlano(dados.atual);
    const caixa = el("lista-planos");
    caixa.innerHTML = "";
    for (const plano of dados.planos) {
      const atual = planoAtual && plano.id === planoAtual.id;
      const cartao = document.createElement("div");
      cartao.className = "modelo" + (atual ? " selecionado" : "");
      const modelos = plano.modelos.map((m) => m.nome).join(", ");
      const modulos = plano.modulos.map((m) => m.nome).join(" · ");
      cartao.innerHTML = `<h3></h3><p class="plano-preco"></p>
        <p class="plano-descricao"></p>
        <p><strong>Modelos:</strong> <span class="plano-modelos"></span></p>
        <p><strong>Módulos:</strong> <span class="plano-modulos"></span></p>`;
      cartao.querySelector(".plano-preco").textContent =
        `R$ ${plano.preco_mensal}/mês · ${plano.teste_gratis_dias} dias grátis`;
      cartao.querySelector("h3").textContent = plano.nome;
      cartao.querySelector(".plano-descricao").textContent = plano.descricao;
      cartao.querySelector(".plano-modelos").textContent = modelos;
      cartao.querySelector(".plano-modulos").textContent = modulos;
      const botao = document.createElement("button");
      botao.type = "button";
      botao.className = "btn " + (atual ? "btn-secundario" : "btn-principal");
      botao.textContent = atual ? "Plano atual" : "Trocar para este plano";
      botao.disabled = atual || meuPapel !== "dono";
      if (!atual && meuPapel !== "dono") {
        botao.title = "Só o dono da empresa troca de plano.";
      }
      botao.addEventListener("click", () => trocarPlano(plano.id));
      cartao.appendChild(botao);
      if (atual && meuPapel === "dono") {
        const assinar = document.createElement("button");
        assinar.type = "button";
        assinar.className = "btn btn-principal";
        assinar.textContent = "Assinar este plano";
        assinar.addEventListener("click", () => assinarPlano(plano.id));
        cartao.appendChild(assinar);
      }
      caixa.appendChild(cartao);
    }
    if (meuPapel !== "dono") {
      mensagemPlano("Só o dono da empresa pode trocar de plano.");
    }
  } catch (erro) {
    mensagemPlano(mensagemFalhaServidor(erro, "carregar os planos"),
                  "erro");
  }
}

async function assinarPlano(planoId) {
  mensagemPlano("Preparando a assinatura...", "carregando");
  try {
    const resposta = await chamarApi("/api/assinatura/checkout", {
      method: "POST",
      headers: cabecalhosCsrf({ "Content-Type": "application/json" }),
      body: JSON.stringify({ plano: planoId }),
    }, 20000);
    const dados = await resposta.json().catch(() => ({}));
    if (resposta.ok && dados.url_pagamento) {
      window.location.href = dados.url_pagamento;
      return;
    }
    // Cobrança ainda não ligada: mensagem clara, sem link falso.
    mensagemPlano(dados.erro || "Não consegui iniciar a assinatura.",
                  resposta.status === 503 ? "" : "erro");
    if (dados.assinatura) mostrarAssinatura(dados.assinatura);
  } catch (erro) {
    mensagemPlano(mensagemFalhaServidor(erro, "iniciar a assinatura"),
                  "erro");
  }
}

async function trocarPlano(planoId) {
  mensagemPlano("Trocando de plano...", "carregando");
  try {
    const resposta = await chamarApi("/api/plano", {
      method: "PUT",
      headers: cabecalhosCsrf({ "Content-Type": "application/json" }),
      body: JSON.stringify({ plano: planoId }),
    }, 20000);
    const dados = await resposta.json().catch(() => ({}));
    if (!resposta.ok) {
      mensagemPlano(dados.erro || "Não consegui trocar de plano.", "erro");
      return;
    }
    aplicarPlano(dados.plano);
    mostrarAssinatura(dados.assinatura);
    mensagemPlano(`Plano alterado para ${dados.plano.nome}. ` +
                  "Nada do que já foi gerado foi apagado.", "sucesso");
    carregarModelos();
    carregarHistorico();
    carregarAlertas();
    carregarMetas();
    carregarPlanos();
    if (temModulo("contabilidade_terceirizada")) carregarContabilidade();
  } catch (erro) {
    mensagemPlano(mensagemFalhaServidor(erro, "trocar de plano"), "erro");
  }
}

function mostrarTelaAcesso() {
  tokenCsrf = "";
  desafioDoisFatores = "";
  el("painel-acesso").hidden = false;
  el("form-acesso").hidden = false;
  el("form-dois-fatores").hidden = true;
  el("form-token").hidden = true;
  document.querySelector(".acesso-abas").hidden = false;
  el("area-empresa").hidden = true;
  el("topo-usuario").hidden = true;
}

async function enviarAcesso(evento) {
  evento.preventDefault();
  const botao = el("btn-acesso");
  botao.disabled = true;
  mostrarMensagemAcesso("Um momento...", "carregando");
  const corpo = {
    email: el("acesso-email").value.trim(),
    senha: el("acesso-senha").value,
  };
  if (modoAcesso === "criar") {
    corpo.empresa = el("acesso-empresa").value.trim();
    corpo.nome = el("acesso-nome").value.trim();
    corpo.plano = el("acesso-plano").value;
  }
  try {
    const resposta = await chamarApi(
      modoAcesso === "criar" ? "/api/cadastro" : "/api/login",
      { method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(corpo) },
      30000);
    const dados = await resposta.json().catch(() => ({}));
    if (!resposta.ok) {
      mostrarMensagemAcesso(
        dados.erro || "Não foi possível entrar. Confira os dados.", "erro");
      return;
    }
    el("acesso-senha").value = "";
    if (dados.dois_fatores_necessario) {
      desafioDoisFatores = dados.desafio || "";
      el("form-acesso").hidden = true;
      document.querySelector(".acesso-abas").hidden = true;
      el("form-dois-fatores").hidden = false;
      el("codigo-dois-fatores").value = "";
      el("mensagem-dois-fatores").textContent = dados.mensagem || "";
      el("codigo-dois-fatores").focus();
      return;
    }
    mostrarAreaEmpresa(dados);
  } catch (erro) {
    marcarStatusServidor(false);
    mostrarMensagemAcesso(mensagemFalhaServidor(erro, "entrar"), "erro");
  } finally {
    botao.disabled = false;
  }
}

async function sair() {
  try {
    await chamarApi("/api/sair", {
      method: "POST", headers: cabecalhosCsrf(),
    }, 15000);
  } catch (erro) { /* mesmo sem resposta, volta para a tela de acesso */ }
  mostrarTelaAcesso();
}

async function verificarSessao() {
  if (verificarTokenNaUrl()) {
    mostrarTelaAcesso();
    el("form-acesso").hidden = true;
    document.querySelector(".acesso-abas").hidden = true;
    el("form-token").hidden = false;
    carregarModelos();
    return;
  }
  try {
    const resposta = await chamarApi("/api/eu", {}, 15000);
    marcarStatusServidor(true);
    if (resposta.ok) {
      mostrarAreaEmpresa(await resposta.json());
      return;
    }
  } catch (erro) {
    marcarStatusServidor(false);
  }
  mostrarTelaAcesso();
  carregarModelos();
}

async function enviarDoisFatores(evento) {
  evento.preventDefault();
  const botao = el("btn-dois-fatores");
  botao.disabled = true;
  const mensagem = el("mensagem-dois-fatores");
  mensagem.textContent = "Conferindo o código...";
  mensagem.className = "mensagem carregando";
  try {
    const resposta = await chamarApi("/api/login/dois-fatores", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        desafio: desafioDoisFatores,
        codigo: el("codigo-dois-fatores").value.trim(),
      }),
    }, 30000);
    const dados = await resposta.json().catch(() => ({}));
    if (!resposta.ok) {
      mensagem.textContent = dados.erro || "Código incorreto.";
      mensagem.className = "mensagem erro";
      if (dados.codigo === "desafio_expirado") mostrarTelaAcesso();
      return;
    }
    desafioDoisFatores = "";
    el("codigo-dois-fatores").value = "";
    mostrarAreaEmpresa(dados);
    if (dados.aviso) mostrarMensagem(dados.aviso, "erro");
  } catch (erro) {
    mensagem.textContent = mensagemFalhaServidor(erro, "entrar");
    mensagem.className = "mensagem erro";
  } finally {
    botao.disabled = false;
  }
}

// ---------- Segurança da conta ----------

function mensagemSeguranca(texto, tipo = "") {
  const mensagem = el("mensagem-seguranca");
  mensagem.textContent = texto;
  mensagem.className = "mensagem " + tipo;
}

function mostrarCodigosRecuperacao(codigos) {
  el("seguranca-codigos").textContent = (codigos || []).join("\n");
  el("seguranca-codigos-caixa").hidden = !(codigos || []).length;
}

const NOMES_ACESSO = {
  cadastro: "Criou a conta e entrou",
  login: "Entrou com e-mail e senha",
  login_dois_fatores: "Entrou com verificação em duas etapas",
  convite_aceito: "Aceitou o convite e entrou",
};

async function carregarAcessos() {
  if (meuPapel !== "dono") return;
  try {
    const resposta = await chamarApi("/api/seguranca/acessos", {}, 15000);
    if (!resposta.ok) return;
    const acessos = (await resposta.json()).acessos;
    const caixa = el("lista-acessos");
    caixa.innerHTML = "";
    if (!acessos.length) {
      caixa.innerHTML = `<p class="historico-vazio">Nenhum acesso
        registrado ainda.</p>`;
      return;
    }
    for (const acesso of acessos) {
      const item = document.createElement("div");
      item.className = "historico-item";
      item.innerHTML =
        `<div class="historico-info"><strong></strong><span></span></div>`;
      item.querySelector("strong").textContent =
        `${acesso.usuario_nome || "usuário"} — ` +
        `${NOMES_ACESSO[acesso.evento] || acesso.evento}`;
      item.querySelector("span").textContent =
        formatarDataHora(acesso.criado_em);
      caixa.appendChild(item);
    }
  } catch (erro) { /* registro recarrega na próxima abertura */ }
}

async function carregarSeguranca() {
  const souDono = meuPapel === "dono";
  el("seguranca-dono").hidden = !souDono;
  el("seguranca-dois-fatores").hidden = !souDono;
  if (souDono) carregarAcessos();
  try {
    const resposta = await chamarApi(
      "/api/seguranca/dois-fatores", {}, 15000);
    if (!resposta.ok) return;
    const dados = await resposta.json();
    const minutos = dados.sessao_inatividade_minutos;
    const expira = minutos
      ? ` A sessão expira após ${minutos} minutos sem uso.` : "";
    el("seguranca-estado").textContent = !souDono
      ? `Sua conta está protegida por senha forte.${expira}`
      : dados.ativo
        ? `Verificação em duas etapas ativa. Códigos de recuperação ` +
          `restantes: ${dados.codigos_recuperacao_restantes}.${expira}`
        : `Verificação em duas etapas ainda não ativada.${expira}`;
    el("btn-seguranca-iniciar").hidden = dados.ativo;
    el("btn-seguranca-confirmar").hidden = true;
    el("btn-seguranca-codigos").hidden = !dados.ativo;
    el("btn-seguranca-desativar").hidden = !dados.ativo;
    el("campo-seguranca-codigo").hidden = !dados.ativo;
    if (!dados.ativo) el("seguranca-chave").hidden = true;
  } catch (erro) { /* painel é reforço; não trava o restante */ }
}

async function chamarSeguranca(rota, corpo, acao) {
  mensagemSeguranca("Um momento...", "carregando");
  try {
    const resposta = await chamarApi(rota, {
      method: "POST",
      headers: cabecalhosCsrf({ "Content-Type": "application/json" }),
      body: JSON.stringify(corpo),
    }, 30000);
    const dados = await resposta.json().catch(() => ({}));
    if (!resposta.ok) {
      mensagemSeguranca(dados.erro || `Não foi possível ${acao}.`, "erro");
      return null;
    }
    return dados;
  } catch (erro) {
    mensagemSeguranca(mensagemFalhaServidor(erro, acao), "erro");
    return null;
  }
}

async function iniciarDoisFatores() {
  const dados = await chamarSeguranca(
    "/api/seguranca/dois-fatores/iniciar",
    { senha: el("seguranca-senha").value }, "iniciar a ativação");
  if (!dados) return;
  el("seguranca-segredo").textContent = dados.segredo;
  el("seguranca-chave").hidden = false;
  el("campo-seguranca-codigo").hidden = false;
  el("btn-seguranca-confirmar").hidden = false;
  el("btn-seguranca-iniciar").hidden = true;
  mensagemSeguranca(dados.mensagem || "");
  el("seguranca-codigo").focus();
}

async function confirmarDoisFatores() {
  const dados = await chamarSeguranca(
    "/api/seguranca/dois-fatores/confirmar",
    { codigo: el("seguranca-codigo").value.trim() }, "ativar");
  if (!dados) return;
  el("seguranca-senha").value = "";
  el("seguranca-codigo").value = "";
  el("seguranca-chave").hidden = true;
  mostrarCodigosRecuperacao(dados.codigos_recuperacao);
  mensagemSeguranca(dados.mensagem || "Ativada.", "sucesso");
  carregarSeguranca();
}

async function gerarCodigosRecuperacao() {
  const dados = await chamarSeguranca(
    "/api/seguranca/dois-fatores/codigos-recuperacao",
    { senha: el("seguranca-senha").value,
      codigo: el("seguranca-codigo").value.trim() },
    "gerar códigos novos");
  if (!dados) return;
  el("seguranca-senha").value = "";
  el("seguranca-codigo").value = "";
  mostrarCodigosRecuperacao(dados.codigos_recuperacao);
  mensagemSeguranca(dados.mensagem || "Códigos gerados.", "sucesso");
  carregarSeguranca();
}

async function desativarDoisFatores() {
  const dados = await chamarSeguranca(
    "/api/seguranca/dois-fatores/desativar",
    { senha: el("seguranca-senha").value,
      codigo: el("seguranca-codigo").value.trim() }, "desativar");
  if (!dados) return;
  el("seguranca-senha").value = "";
  el("seguranca-codigo").value = "";
  mostrarCodigosRecuperacao([]);
  mensagemSeguranca(dados.mensagem || "Desativada.", "sucesso");
  carregarSeguranca();
}

async function desconectarTodosAparelhos() {
  if (!window.confirm(
      "Desconectar todos os aparelhos, inclusive este? " +
      "Você vai precisar entrar de novo com e-mail e senha.")) return;
  const dados = await chamarSeguranca(
    "/api/seguranca/desconectar-todos",
    { senha: el("seguranca-senha").value },
    "desconectar os aparelhos");
  if (!dados) return;
  el("seguranca-senha").value = "";
  mostrarTelaAcesso();
  mostrarMensagemAcesso(dados.mensagem || "Aparelhos desconectados.",
                        "sucesso");
}

async function exportarDadosEmpresa() {
  mensagemSeguranca("Preparando a cópia dos dados...", "carregando");
  try {
    const resposta = await chamarApi("/api/seguranca/exportar-dados", {
      method: "POST",
      headers: cabecalhosCsrf({ "Content-Type": "application/json" }),
      body: JSON.stringify({ senha: el("seguranca-senha").value }),
    }, 120000);
    if (!resposta.ok) {
      const dados = await resposta.json().catch(() => ({}));
      mensagemSeguranca(
        dados.erro || "Não foi possível baixar a cópia dos dados.",
        "erro");
      return;
    }
    const arquivo = await resposta.blob();
    const endereco = URL.createObjectURL(arquivo);
    const link = document.createElement("a");
    link.href = endereco;
    link.download = "aurimetrics-dados-da-empresa.zip";
    link.click();
    URL.revokeObjectURL(endereco);
    el("seguranca-senha").value = "";
    mensagemSeguranca(
      "Cópia baixada. Guarde o arquivo num lugar seguro.", "sucesso");
    carregarAuditoria();
  } catch (erro) {
    mensagemSeguranca(
      mensagemFalhaServidor(erro, "baixar a cópia dos dados"), "erro");
  }
}

function configurarSeguranca() {
  el("form-dois-fatores").addEventListener("submit", enviarDoisFatores);
  el("btn-dois-fatores-voltar").addEventListener(
    "click", mostrarTelaAcesso);
  el("btn-seguranca-iniciar").addEventListener(
    "click", iniciarDoisFatores);
  el("btn-seguranca-confirmar").addEventListener(
    "click", confirmarDoisFatores);
  el("btn-seguranca-codigos").addEventListener(
    "click", gerarCodigosRecuperacao);
  el("btn-seguranca-desativar").addEventListener(
    "click", desativarDoisFatores);
  el("btn-desconectar-todos").addEventListener(
    "click", desconectarTodosAparelhos);
  el("btn-exportar-dados").addEventListener(
    "click", exportarDadosEmpresa);
}

function configurarAcesso() {
  el("aba-entrar").addEventListener("click", () => trocarModoAcesso("entrar"));
  el("aba-criar").addEventListener("click", () => trocarModoAcesso("criar"));
  el("form-acesso").addEventListener("submit", enviarAcesso);
  el("btn-sair").addEventListener("click", sair);
}

configurarEnvio();
configurarAcesso();
configurarSeguranca();
configurarEquipeAgendamento();
configurarMetasUnidadesTv();
const planoDaUrl = new URLSearchParams(window.location.search).get("plano");
if (["contabilidade", "lojas", "servicos", "completo"].includes(planoDaUrl)) {
  el("acesso-plano").value = planoDaUrl;
  trocarModoAcesso("criar");
}
verificarSessao();

// ---------- Equipe, agendamento, recuperação e exportações ----------

let meuPapel = "";
let meuId = null;

async function baixarRelatorio(rota, nomeArquivo, rotulo) {
  if (!ultimoResultado) return;
  try {
    const resposta = await chamarApi(rota, {
      method: "POST",
      headers: cabecalhosCsrf({ "Content-Type": "application/json" }),
      body: JSON.stringify(ultimoResultado),
    }, 60000);
    if (!resposta.ok) {
      const dados = await resposta.json().catch(() => ({}));
      mostrarMensagem(dados.erro || `Não foi possível gerar ${rotulo}.`, "erro");
      return;
    }
    const arquivo = await resposta.blob();
    const endereco = URL.createObjectURL(arquivo);
    const link = document.createElement("a");
    link.href = endereco;
    link.download = nomeArquivo;
    link.click();
    URL.revokeObjectURL(endereco);
    mostrarMensagem(`Relatório ${rotulo} baixado.`, "sucesso");
  } catch (erro) {
    marcarStatusServidor(false);
    mostrarMensagem(mensagemFalhaServidor(erro, `gerar ${rotulo}`), "erro");
  }
}

function mensagemEquipe(texto, tipo = "") {
  const mensagem = el("mensagem-equipe");
  mensagem.textContent = texto;
  mensagem.className = "mensagem " + tipo;
}

async function carregarEquipe() {
  try {
    const resposta = await chamarApi("/api/equipe", {}, 15000);
    if (!resposta.ok) return;
    const dados = await resposta.json();
    meuId = dados.meu_id;
    const souDono = meuPapel === "dono";
    el("form-convite").hidden = !souDono;
    const caixa = el("lista-equipe");
    caixa.innerHTML = "";
    for (const membro of dados.membros) {
      const item = document.createElement("div");
      item.className = "historico-item";
      item.innerHTML =
        `<div class="historico-info"><strong></strong><span></span></div>`;
      item.querySelector("strong").textContent =
        membro.nome + (membro.id === meuId ? " (você)" : "");
      item.querySelector("span").innerHTML =
        `${membro.email} · <span class="equipe-papel">${membro.papel}</span>`;
      if (souDono && membro.id !== meuId) {
        const seletor = document.createElement("select");
        seletor.setAttribute("aria-label", `Papel de ${membro.nome}`);
        for (const papel of ["dono", "membro", "leitor"]) {
          const opcao = document.createElement("option");
          opcao.value = papel;
          opcao.textContent = papel;
          opcao.selected = papel === membro.papel;
          seletor.appendChild(opcao);
        }
        seletor.addEventListener("change", () =>
          alterarPapel(membro.id, seletor.value));
        const btnRemover = document.createElement("button");
        btnRemover.className = "btn btn-secundario";
        btnRemover.type = "button";
        btnRemover.textContent = "Remover";
        btnRemover.addEventListener("click", () => removerMembro(membro));
        item.append(seletor, btnRemover);
      }
      caixa.appendChild(item);
    }
    const caixaConvites = el("convites-pendentes");
    caixaConvites.innerHTML = "";
    for (const convite of dados.convites || []) {
      const item = document.createElement("div");
      item.className = "historico-item";
      item.innerHTML =
        `<div class="historico-info"><strong></strong><span></span></div>
         <button class="btn btn-secundario" type="button">Cancelar convite</button>`;
      item.querySelector("strong").textContent = convite.email;
      item.querySelector("span").textContent =
        `Convite pendente · papel ${convite.papel} · expira em ` +
        formatarDataHora(convite.expira_em);
      item.querySelector("button").addEventListener("click", () =>
        cancelarConvite(convite.id));
      caixaConvites.appendChild(item);
    }
  } catch (erro) { /* equipe recarrega na próxima ação */ }
}

async function alterarPapel(usuarioId, papel) {
  try {
    const resposta = await chamarApi(`/api/equipe/${usuarioId}`, {
      method: "PATCH",
      headers: cabecalhosCsrf({ "Content-Type": "application/json" }),
      body: JSON.stringify({ papel }),
    }, 15000);
    const dados = await resposta.json().catch(() => ({}));
    mensagemEquipe(resposta.ok ? "Papel atualizado." :
                   dados.erro || "Não consegui alterar o papel.",
                   resposta.ok ? "sucesso" : "erro");
  } catch (erro) {
    mensagemEquipe(mensagemFalhaServidor(erro, "alterar o papel"), "erro");
  }
  carregarEquipe();
}

async function removerMembro(membro) {
  if (!window.confirm(`Remover ${membro.nome} da empresa? ` +
                      "O acesso dela é cortado na hora.")) return;
  try {
    const resposta = await chamarApi(`/api/equipe/${membro.id}`, {
      method: "DELETE", headers: cabecalhosCsrf(),
    }, 15000);
    const dados = await resposta.json().catch(() => ({}));
    mensagemEquipe(resposta.ok ? "Pessoa removida da empresa." :
                   dados.erro || "Não consegui remover.",
                   resposta.ok ? "sucesso" : "erro");
  } catch (erro) {
    mensagemEquipe(mensagemFalhaServidor(erro, "remover"), "erro");
  }
  carregarEquipe();
}

async function cancelarConvite(conviteId) {
  try {
    await chamarApi(`/api/equipe/convites/${conviteId}`, {
      method: "DELETE", headers: cabecalhosCsrf(),
    }, 15000);
    mensagemEquipe("Convite cancelado.", "sucesso");
  } catch (erro) {
    mensagemEquipe(mensagemFalhaServidor(erro, "cancelar o convite"), "erro");
  }
  carregarEquipe();
}

async function enviarConvite(evento) {
  evento.preventDefault();
  const email = el("convite-email").value.trim();
  const papel = el("convite-papel").value;
  try {
    const resposta = await chamarApi("/api/equipe/convites", {
      method: "POST",
      headers: cabecalhosCsrf({ "Content-Type": "application/json" }),
      body: JSON.stringify({ email, papel }),
    }, 30000);
    const dados = await resposta.json().catch(() => ({}));
    if (!resposta.ok) {
      mensagemEquipe(dados.erro || "Não consegui criar o convite.", "erro");
      return;
    }
    el("convite-email").value = "";
    mensagemEquipe(dados.email_enviado
      ? `Convite enviado para ${email}.`
      : "Convite criado, mas o envio de e-mail ainda não está ligado " +
        "no servidor. Avise a pessoa e configure o SMTP (ver README).",
      dados.email_enviado ? "sucesso" : "erro");
  } catch (erro) {
    mensagemEquipe(mensagemFalhaServidor(erro, "enviar o convite"), "erro");
  }
  carregarEquipe();
}

function mensagemAgendamento(texto, tipo = "") {
  const mensagem = el("mensagem-agendamento");
  mensagem.textContent = texto;
  mensagem.className = "mensagem " + tipo;
}

async function carregarAgendamento() {
  try {
    const resposta = await chamarApi("/api/agendamento", {}, 15000);
    if (!resposta.ok) return;
    const agendamento = (await resposta.json()).agendamento;
    el("agendamento-ativo").checked = agendamento.ativo;
    el("agendamento-dia").value = String(agendamento.dia_semana);
    el("agendamento-hora").value = agendamento.hora;
    el("agendamento-email").value = agendamento.email_destino || "";
    const souDono = meuPapel === "dono";
    for (const id of ["agendamento-ativo", "agendamento-dia",
                      "agendamento-hora", "agendamento-email",
                      "btn-agendamento"]) {
      el(id).disabled = !souDono;
    }
    if (agendamento.ultimo_envio_em) {
      mensagemAgendamento("Último envio: " +
                          formatarDataHora(agendamento.ultimo_envio_em));
    }
  } catch (erro) { /* agendamento recarrega na próxima ação */ }
}

async function salvarAgendamento(evento) {
  evento.preventDefault();
  try {
    const resposta = await chamarApi("/api/agendamento", {
      method: "PUT",
      headers: cabecalhosCsrf({ "Content-Type": "application/json" }),
      body: JSON.stringify({
        ativo: el("agendamento-ativo").checked,
        dia_semana: Number(el("agendamento-dia").value),
        hora: el("agendamento-hora").value,
        email_destino: el("agendamento-email").value.trim(),
      }),
    }, 15000);
    const dados = await resposta.json().catch(() => ({}));
    mensagemAgendamento(resposta.ok ? "Agendamento salvo." :
                        dados.erro || "Não consegui salvar.",
                        resposta.ok ? "sucesso" : "erro");
  } catch (erro) {
    mensagemAgendamento(mensagemFalhaServidor(erro, "salvar"), "erro");
  }
}

// Link de convite (?convite=...) ou de recuperação (?recuperar=...)
let tokenUrl = null;
let tipoTokenUrl = null;

function verificarTokenNaUrl() {
  const parametros = new URLSearchParams(window.location.search);
  if (parametros.get("convite")) {
    tipoTokenUrl = "convite";
    tokenUrl = parametros.get("convite");
    el("titulo-acesso").textContent = "Aceite o convite da empresa";
    el("token-ajuda").textContent =
      "Você foi convidado(a) para uma empresa no Aurimetrics. " +
      "Informe seu nome e crie a sua senha para entrar.";
    el("campo-token-nome").hidden = false;
    el("btn-token").textContent = "Aceitar convite e entrar";
  } else if (parametros.get("recuperar")) {
    tipoTokenUrl = "recuperar";
    tokenUrl = parametros.get("recuperar");
    el("titulo-acesso").textContent = "Crie uma senha nova";
    el("token-ajuda").textContent =
      "Este link vale por 1 hora e só pode ser usado uma vez.";
    el("btn-token").textContent = "Salvar senha nova";
  } else {
    return false;
  }
  el("form-acesso").hidden = true;
  document.querySelector(".acesso-abas").hidden = true;
  el("form-token").hidden = false;
  return true;
}

async function enviarToken(evento) {
  evento.preventDefault();
  const mensagem = el("mensagem-token");
  const corpo = { token: tokenUrl, senha: el("token-senha").value };
  if (tipoTokenUrl === "convite") corpo.nome = el("token-nome").value.trim();
  try {
    const resposta = await chamarApi(
      tipoTokenUrl === "convite" ? "/api/convites/aceitar"
                                 : "/api/redefinir-senha",
      { method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(corpo) },
      30000);
    const dados = await resposta.json().catch(() => ({}));
    if (!resposta.ok) {
      mensagem.textContent = dados.erro || "Não foi possível concluir.";
      mensagem.className = "mensagem erro";
      return;
    }
    // Limpa o token da barra de endereço: ele não fica no histórico.
    window.history.replaceState(null, "", window.location.pathname);
    el("token-senha").value = "";
    if (tipoTokenUrl === "convite") {
      el("form-token").hidden = true;
      mostrarAreaEmpresa(dados);
    } else {
      el("form-token").hidden = true;
      el("form-acesso").hidden = false;
      document.querySelector(".acesso-abas").hidden = false;
      mostrarMensagemAcesso("Senha redefinida. Entre com a senha nova.",
                            "sucesso");
    }
  } catch (erro) {
    mensagem.textContent = mensagemFalhaServidor(erro, "concluir");
    mensagem.className = "mensagem erro";
  }
}

async function esqueciSenha() {
  const email = el("acesso-email").value.trim();
  if (!email) {
    mostrarMensagemAcesso("Informe o seu e-mail acima e clique de novo.",
                          "erro");
    el("acesso-email").focus();
    return;
  }
  try {
    const resposta = await chamarApi("/api/recuperar-senha", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email }),
    }, 30000);
    const dados = await resposta.json().catch(() => ({}));
    mostrarMensagemAcesso(dados.mensagem ||
      "Se esse e-mail tiver conta, enviamos um link para redefinir a senha.",
      "sucesso");
  } catch (erro) {
    mostrarMensagemAcesso(mensagemFalhaServidor(erro, "pedir o link"),
                          "erro");
  }
}

function configurarEquipeAgendamento() {
  el("btn-excel").addEventListener("click", () =>
    baixarRelatorio("/api/relatorio-excel", "relatorio-aurimetrics.xlsx",
                    "em Excel"));
  el("btn-apresentacao").addEventListener("click", () =>
    baixarRelatorio("/api/relatorio-apresentacao",
                    "relatorio-aurimetrics.pptx", "em slides"));
  el("form-convite").addEventListener("submit", enviarConvite);
  el("form-agendamento").addEventListener("submit", salvarAgendamento);
  el("form-token").addEventListener("submit", enviarToken);
  el("btn-esqueci").addEventListener("click", esqueciSenha);
}

// ---------- Metas, unidades, Google Sheets, auditoria e painel TV ----------

function preencherSeletoresModelo() {
  for (const id of ["meta-modelo", "unidades-modelo"]) {
    const seletor = el(id);
    if (!seletor || seletor.options.length) continue;
    for (const modelo of modelosDisponiveis) {
      const opcao = document.createElement("option");
      opcao.value = modelo.id;
      opcao.textContent = modelo.nome;
      seletor.appendChild(opcao);
    }
  }
}

function mensagemMetas(texto, tipo = "") {
  const mensagem = el("mensagem-metas");
  mensagem.textContent = texto;
  mensagem.className = "mensagem " + tipo;
}

async function carregarMetas() {
  preencherSeletoresModelo();
  el("form-meta").hidden = meuPapel !== "dono";
  try {
    const resposta = await chamarApi("/api/metas", {}, 15000);
    if (!resposta.ok) return;
    const metas = (await resposta.json()).metas;
    const caixa = el("lista-metas");
    caixa.innerHTML = "";
    if (!metas.length) {
      caixa.innerHTML = `<p class="historico-vazio">Nenhuma meta definida
        ainda.</p>`;
      return;
    }
    for (const meta of metas) {
      const cartao = document.createElement("div");
      cartao.className = "meta-cartao";
      const percentual = meta.percentual === null ? 0 :
        Math.min(meta.percentual, 100);
      const realizado = meta.realizado === null
        ? "sem relatório ainda"
        : formatarValor(meta.realizado, meta.formato);
      cartao.innerHTML =
        `<div class="meta-cabecalho"><strong></strong>
           <span class="meta-valores"></span></div>
         <div class="meta-barra" role="progressbar" aria-valuemin="0"
              aria-valuemax="100"><div class="meta-preenchimento"></div></div>
         <div class="meta-percentual"></div>`;
      cartao.querySelector("strong").textContent =
        `${meta.indicador} · ${meta.modelo_nome}`;
      cartao.querySelector(".meta-valores").textContent =
        `${realizado} de ${formatarValor(meta.valor_meta, meta.formato)}`;
      cartao.querySelector(".meta-preenchimento").style.width =
        percentual + "%";
      cartao.querySelector(".meta-barra").setAttribute(
        "aria-valuenow", Math.round(percentual));
      cartao.querySelector(".meta-percentual").textContent =
        meta.percentual === null ? "Aguardando o primeiro relatório da área"
        : meta.percentual >= 100 ? `Meta batida: ${meta.percentual}%`
        : `${meta.percentual}% da meta`;
      if (meuPapel === "dono") {
        const btn = document.createElement("button");
        btn.className = "btn btn-secundario";
        btn.type = "button";
        btn.textContent = "Excluir meta";
        btn.addEventListener("click", () => excluirMeta(meta.id));
        cartao.appendChild(btn);
      }
      caixa.appendChild(cartao);
    }
  } catch (erro) { /* metas recarregam na próxima ação */ }
}

async function salvarMeta(evento) {
  evento.preventDefault();
  try {
    const resposta = await chamarApi("/api/metas", {
      method: "PUT",
      headers: cabecalhosCsrf({ "Content-Type": "application/json" }),
      body: JSON.stringify({
        modelo: el("meta-modelo").value,
        indicador: el("meta-indicador").value.trim(),
        valor_meta: Number(el("meta-valor").value),
      }),
    }, 15000);
    const dados = await resposta.json().catch(() => ({}));
    mensagemMetas(resposta.ok ? "Meta salva." :
                  dados.erro || "Não consegui salvar a meta.",
                  resposta.ok ? "sucesso" : "erro");
  } catch (erro) {
    mensagemMetas(mensagemFalhaServidor(erro, "salvar a meta"), "erro");
  }
  carregarMetas();
}

async function excluirMeta(metaId) {
  try {
    await chamarApi(`/api/metas/${metaId}`, {
      method: "DELETE", headers: cabecalhosCsrf(),
    }, 15000);
    mensagemMetas("Meta excluída.", "sucesso");
  } catch (erro) {
    mensagemMetas(mensagemFalhaServidor(erro, "excluir a meta"), "erro");
  }
  carregarMetas();
}

async function compararUnidades() {
  preencherSeletoresModelo();
  const modelo = el("unidades-modelo").value || modeloSelecionado;
  const caixa = el("comparacao-unidades");
  try {
    const resposta = await chamarApi(
      `/api/comparar-unidades?modelo=${encodeURIComponent(modelo)}`,
      {}, 15000);
    if (!resposta.ok) return;
    const dados = await resposta.json();
    if (!dados.unidades.length) {
      caixa.innerHTML = `<p class="historico-vazio">Nenhum relatório com
        unidade nesta área ainda. Informe a filial/unidade ao enviar a
        planilha.</p>`;
      return;
    }
    const tabela = document.createElement("table");
    const cabecalho = document.createElement("thead");
    const linhaCab = document.createElement("tr");
    for (const titulo of ["Indicador",
                          ...dados.unidades.map((u) => u.unidade)]) {
      const th = document.createElement("th");
      th.textContent = titulo;
      linhaCab.appendChild(th);
    }
    cabecalho.appendChild(linhaCab);
    tabela.appendChild(cabecalho);
    const corpo = document.createElement("tbody");
    for (const indicador of dados.indicadores) {
      const linha = document.createElement("tr");
      const celulaNome = document.createElement("td");
      celulaNome.textContent = indicador;
      linha.appendChild(celulaNome);
      for (const unidade of dados.unidades) {
        const celula = document.createElement("td");
        const kpi = unidade.kpis[indicador];
        celula.textContent = kpi
          ? formatarValor(kpi.valor, kpi.formato) : "—";
        linha.appendChild(celula);
      }
      corpo.appendChild(linha);
    }
    tabela.appendChild(corpo);
    caixa.innerHTML = "";
    caixa.appendChild(tabela);
  } catch (erro) {
    caixa.innerHTML = `<p class="historico-vazio">Não consegui comparar
      agora. Tente de novo.</p>`;
  }
}

async function importarGoogle() {
  const link = el("google-link").value.trim();
  if (!link) {
    mostrarMensagem("Cole o link da planilha do Google Sheets.", "erro");
    return;
  }
  const botao = el("btn-google");
  botao.disabled = true;
  mostrarMensagem("Baixando a planilha do Google...", "carregando");
  try {
    const resposta = await chamarApi("/api/importar-google-sheets", {
      method: "POST",
      headers: cabecalhosCsrf({ "Content-Type": "application/json" }),
      body: JSON.stringify({ link, modelo: modeloSelecionado,
                             unidade: el("unidade").value.trim() }),
    }, 120000);
    const dados = await resposta.json().catch(() => ({}));
    if (!resposta.ok) {
      mostrarMensagem(dados.erro || "Não consegui importar.", "erro");
      return;
    }
    mostrarMensagem("Planilha do Google importada e salva no histórico.",
                    "sucesso");
    desenharDashboard(dados);
    carregarHistorico();
    carregarAlertas();
    carregarMetas();
  } catch (erro) {
    mostrarMensagem(mensagemFalhaServidor(erro, "importar do Google"),
                    "erro");
  } finally {
    botao.disabled = false;
  }
}

const NOMES_ACAO = {
  relatorio_gerado: "Gerou relatório",
  relatorio_excluido: "Excluiu relatório",
  convite_criado: "Criou convite",
  convite_cancelado: "Cancelou convite",
  convite_aceito: "Aceitou convite",
  papel_alterado: "Alterou papel",
  membro_removido: "Removeu pessoa da equipe",
  senha_redefinida: "Redefiniu a senha",
  agendamento_alterado: "Alterou o agendamento",
  meta_definida: "Definiu meta",
  meta_excluida: "Excluiu meta",
  importacao_google_sheets: "Importou do Google Sheets",
  plano_alterado: "Trocou de plano",
  dois_fatores_ativado: "Ativou a verificação em duas etapas",
  dois_fatores_desativado: "Desativou a verificação em duas etapas",
  codigos_recuperacao_gerados: "Gerou códigos de recuperação novos",
  codigo_recuperacao_usado: "Entrou com código de recuperação",
  desconectou_todos_aparelhos: "Desconectou todos os aparelhos",
  dados_exportados: "Baixou a cópia dos dados da empresa",
};

async function carregarAuditoria() {
  el("painel-auditoria").hidden = meuPapel !== "dono";
  if (meuPapel !== "dono") return;
  try {
    const resposta = await chamarApi("/api/auditoria", {}, 15000);
    if (!resposta.ok) return;
    const registros = (await resposta.json()).registros;
    const caixa = el("lista-auditoria");
    caixa.innerHTML = "";
    if (!registros.length) {
      caixa.innerHTML = `<p class="historico-vazio">Nenhuma ação
        registrada ainda.</p>`;
      return;
    }
    for (const registro of registros) {
      const item = document.createElement("div");
      item.className = "historico-item";
      item.innerHTML =
        `<div class="historico-info"><strong></strong><span></span></div>`;
      item.querySelector("strong").textContent =
        `${NOMES_ACAO[registro.acao] || registro.acao} — ` +
        `${registro.usuario_nome || "sistema"}`;
      item.querySelector("span").textContent =
        `${formatarDataHora(registro.criado_em)}` +
        (registro.detalhe ? ` · ${registro.detalhe}` : "");
      caixa.appendChild(item);
    }
  } catch (erro) { /* auditoria recarrega na próxima ação */ }
}

// Painel para TV: tela cheia, números grandes, atualização automática.
let relogioTv = null;

async function atualizarPainelTv() {
  el("tv-relogio").textContent = new Date().toLocaleString("pt-BR", {
    dateStyle: "short", timeStyle: "short" });
  try {
    const resposta = await chamarApi("/api/historico", {}, 15000);
    if (!resposta.ok) return;
    const relatorios = (await resposta.json()).relatorios;
    if (!relatorios.length) {
      el("tv-titulo").textContent = "Nenhum relatório gerado ainda";
      el("tv-kpis").innerHTML = "";
      return;
    }
    const detalhe = await chamarApi(
      `/api/historico/${relatorios[0].id}`, {}, 15000);
    if (!detalhe.ok) return;
    const dados = await detalhe.json();
    el("tv-titulo").textContent = `Dashboard — ${dados.modelo_nome}` +
      (relatorios[0].unidade ? ` · ${relatorios[0].unidade}` : "");
    desenharAlertas(el("tv-alertas"), dados.alertas || []);
    const caixa = el("tv-kpis");
    caixa.innerHTML = "";
    for (const kpi of dados.kpis) {
      const cartao = document.createElement("div");
      cartao.className = "kpi";
      cartao.innerHTML = `<div class="kpi-rotulo"></div>
                          <div class="kpi-valor"></div>`;
      cartao.querySelector(".kpi-rotulo").textContent = kpi.rotulo;
      cartao.querySelector(".kpi-valor").textContent =
        formatarValor(kpi.valor, kpi.formato);
      caixa.appendChild(cartao);
    }
    el("tv-info").textContent = "Atualizado em " +
      new Date().toLocaleTimeString("pt-BR") +
      " · relatório de " + formatarDataHora(relatorios[0].criado_em);
  } catch (erro) { /* tenta de novo no próximo ciclo */ }
}

async function abrirPainelTv() {
  el("tv-empresa").textContent = el("topo-empresa").textContent;
  el("painel-tv").hidden = false;
  try {
    await document.documentElement.requestFullscreen();
  } catch (erro) { /* sem tela cheia, o painel cobre a janela do mesmo jeito */ }
  atualizarPainelTv();
  relogioTv = setInterval(atualizarPainelTv, 60000);
}

function fecharPainelTv() {
  el("painel-tv").hidden = true;
  if (relogioTv) clearInterval(relogioTv);
  relogioTv = null;
  if (document.fullscreenElement) document.exitFullscreen();
}

function configurarMetasUnidadesTv() {
  el("form-meta").addEventListener("submit", salvarMeta);
  el("btn-unidades").addEventListener("click", compararUnidades);
  el("btn-google").addEventListener("click", importarGoogle);
  el("btn-tv").addEventListener("click", abrirPainelTv);
  el("btn-tv-sair").addEventListener("click", fecharPainelTv);
  document.addEventListener("keydown", (evento) => {
    if (evento.key === "Escape" && !el("painel-tv").hidden) fecharPainelTv();
  });
}


function desenharAnalises(analises) {
  const caixa = el("analises");
  caixa.innerHTML = "";
  caixa.hidden = !analises.length;
  for (const analise of analises) {
    const cartao = document.createElement("div");
    cartao.className = "analise-cartao";
    cartao.innerHTML = "<h3></h3><p class='analise-descricao'></p>";
    cartao.querySelector("h3").textContent = analise.titulo;
    cartao.querySelector(".analise-descricao").textContent = analise.descricao;
    for (const item of analise.itens || []) {
      const linha = document.createElement("div");
      linha.className = "analise-item";
      linha.innerHTML = `<span class="analise-rotulo"></span>
                         <strong class="analise-valor"></strong>
                         <span class="analise-detalhe"></span>`;
      linha.querySelector(".analise-rotulo").textContent = item.rotulo;
      linha.querySelector(".analise-valor").textContent =
        item.formato === "texto" ? item.valor
        : formatarValor(item.valor, item.formato);
      linha.querySelector(".analise-detalhe").textContent = item.detalhe || "";
      cartao.appendChild(linha);
    }
    if (analise.aviso) {
      const aviso = document.createElement("p");
      aviso.className = "analise-aviso";
      aviso.textContent = analise.aviso;
      cartao.appendChild(aviso);
    }
    caixa.appendChild(cartao);
  }
}

// ---------- Saúde financeira, qualidade e simulador ----------

function desenharSaude(saude) {
  const caixa = el("saude");
  caixa.innerHTML = "";
  caixa.hidden = !saude;
  if (!saude) return;
  const titulo = document.createElement("h3");
  titulo.textContent = "Saúde financeira";
  caixa.appendChild(titulo);
  if (saude.nota === null || saude.nota === undefined) {
    const aviso = document.createElement("p");
    aviso.className = "saude-leitura";
    aviso.textContent = saude.aviso || "Sem dados para calcular a nota.";
    caixa.appendChild(aviso);
    return;
  }
  const nota = document.createElement("div");
  nota.className = "saude-nota";
  nota.textContent = `${String(saude.nota).replace(".", ",")} de 10`;
  caixa.appendChild(nota);
  const leitura = document.createElement("p");
  leitura.className = "saude-leitura";
  leitura.textContent = saude.leitura || "";
  caixa.appendChild(leitura);
  for (const componente of saude.componentes || []) {
    const linha = document.createElement("div");
    linha.className = "saude-motivo";
    const nome = document.createElement("strong");
    nome.textContent = (componente.positivo ? "✓ " : "⚠ ") +
      componente.nome + ": ";
    linha.appendChild(nome);
    linha.appendChild(document.createTextNode(componente.motivo));
    caixa.appendChild(linha);
  }
}

function desenharQualidade(qualidade) {
  const caixa = el("qualidade");
  caixa.innerHTML = "";
  caixa.hidden = !qualidade;
  if (!qualidade) return;
  const titulo = document.createElement("h3");
  titulo.textContent = "Qualidade da planilha";
  caixa.appendChild(titulo);
  const resumo = document.createElement("p");
  resumo.className = "qualidade-resumo";
  resumo.textContent = qualidade.resumo;
  caixa.appendChild(resumo);
  for (const problema of qualidade.problemas || []) {
    const bloco = document.createElement("div");
    bloco.className = "qualidade-problema";
    const cabecalho = document.createElement("strong");
    cabecalho.textContent = `${problema.titulo} — ` +
      `${problema.quantidade} linha(s): ${problema.linhas.join(", ")}` +
      (problema.quantidade > problema.linhas.length ? "…" : "");
    bloco.appendChild(cabecalho);
    const detalhe = document.createElement("p");
    detalhe.textContent = problema.detalhe;
    bloco.appendChild(detalhe);
    caixa.appendChild(bloco);
  }
}

function desenharSimulador(simulador) {
  const caixa = el("simulador");
  caixa.innerHTML = "";
  caixa.hidden = !simulador;
  if (!simulador) return;
  const titulo = document.createElement("h3");
  titulo.textContent = "Simulador “e se…”";
  caixa.appendChild(titulo);
  const base = document.createElement("p");
  base.className = "qualidade-resumo";
  const partes = [];
  if (simulador.receita_atual !== null) {
    partes.push(`${simulador.rotulo_receita}: ` +
      formatarValor(simulador.receita_atual, "moeda"));
  }
  if (simulador.despesa_atual !== null) {
    partes.push(`${simulador.rotulo_despesa}: ` +
      formatarValor(simulador.despesa_atual, "moeda"));
  }
  if (simulador.resultado_atual !== null) {
    partes.push(`Resultado: ` +
      formatarValor(simulador.resultado_atual, "moeda"));
  }
  base.textContent = partes.join(" · ") || "Sem base para simular.";
  caixa.appendChild(base);
  if (simulador.aviso) {
    const aviso = document.createElement("p");
    aviso.className = "analise-aviso";
    aviso.textContent = simulador.aviso;
    caixa.appendChild(aviso);
  }
  for (const cenario of simulador.cenarios || []) {
    const linha = document.createElement("div");
    linha.className = "simulador-cenario";
    const valor = cenario.resultado !== null
      ? `resultado ${formatarValor(cenario.resultado, "moeda")}`
      : cenario.receita !== null
        ? formatarValor(cenario.receita, "moeda")
        : cenario.despesa !== null
          ? formatarValor(cenario.despesa, "moeda") : "—";
    linha.textContent = `${cenario.nome}: ${valor}`;
    caixa.appendChild(linha);
  }
  if (simulador.receita_atual === null && simulador.despesa_atual === null) {
    return;
  }
  const controles = document.createElement("div");
  controles.className = "simulador-controles";
  controles.innerHTML =
    `<div class="campo"><label>Variação da receita (%)</label>` +
    `<input type="range" min="-50" max="100" step="5" value="0" ` +
    `id="sim-receita"></div>` +
    `<div class="campo"><label>Corte na despesa (%)</label>` +
    `<input type="range" min="0" max="80" step="5" value="0" ` +
    `id="sim-despesa"></div>`;
  caixa.appendChild(controles);
  const resultado = document.createElement("p");
  resultado.className = "simulador-resultado";
  caixa.appendChild(resultado);
  const atualizar = () => {
    const variacao = Number(el("sim-receita").value);
    const corte = Number(el("sim-despesa").value);
    const receita = simulador.receita_atual === null ? null
      : simulador.receita_atual * (1 + variacao / 100);
    const despesa = simulador.despesa_atual === null ? null
      : simulador.despesa_atual * (1 - corte / 100);
    let texto = `Receita ${variacao >= 0 ? "+" : ""}${variacao}% · ` +
      `despesa -${corte}% → `;
    if (receita !== null && despesa !== null) {
      texto += `resultado ${formatarValor(receita - despesa, "moeda")}`;
    } else if (receita !== null) {
      texto += formatarValor(receita, "moeda");
    } else {
      texto += formatarValor(despesa, "moeda");
    }
    resultado.textContent = texto;
  };
  controles.querySelector("#sim-receita")
    .addEventListener("input", atualizar);
  controles.querySelector("#sim-despesa")
    .addEventListener("input", atualizar);
  atualizar();
}

async function baixarModeloPronto() {
  try {
    const resposta = await chamarApi(
      `/api/modelos/${modeloSelecionado}/planilha-modelo`, {}, 30000);
    if (!resposta.ok) {
      const dados = await resposta.json().catch(() => ({}));
      mostrarMensagem(dados.erro || "Não foi possível baixar o modelo.",
                      "erro");
      return;
    }
    const arquivo = await resposta.blob();
    const endereco = URL.createObjectURL(arquivo);
    const link = document.createElement("a");
    link.href = endereco;
    link.download = `modelo-aurimetrics-${modeloSelecionado}.xlsx`;
    link.click();
    URL.revokeObjectURL(endereco);
    mostrarMensagem("Planilha-modelo baixada. Apague as linhas de " +
                    "exemplo e preencha com os seus dados.", "sucesso");
  } catch (erro) {
    mostrarMensagem(mensagemFalhaServidor(erro, "baixar o modelo"), "erro");
  }
}

// ---------- Contabilidade terceirizada ----------

let clientesContabeis = [];

function mensagemContabilidade(texto, tipo = "") {
  const mensagem = el("mensagem-contabilidade");
  mensagem.textContent = texto;
  mensagem.className = "mensagem " + tipo;
}

function competenciaConta() {
  const valor = el("conta-competencia").value;
  if (valor) return valor;
  const hoje = new Date();
  return `${hoje.getFullYear()}-${String(hoje.getMonth() + 1)
    .padStart(2, "0")}`;
}

function clienteContaSelecionado() {
  const id = Number(el("conta-cliente").value);
  return clientesContabeis.find((c) => c.id === id) || null;
}

function linhaHistorico(texto, botoes = []) {
  const item = document.createElement("div");
  item.className = "historico-item";
  const rotulo = document.createElement("span");
  rotulo.textContent = texto;
  item.appendChild(rotulo);
  for (const { rotulo: textoBotao, acao } of botoes) {
    const botao = document.createElement("button");
    botao.className = "btn btn-secundario";
    botao.type = "button";
    botao.textContent = textoBotao;
    botao.addEventListener("click", acao);
    item.appendChild(botao);
  }
  return item;
}

async function acaoContabilidade(caminho, opcoes, sucesso) {
  try {
    const resposta = await chamarApi(caminho, {
      ...opcoes,
      headers: cabecalhosCsrf({ "Content-Type": "application/json" }),
    }, 30000);
    const dados = await resposta.json().catch(() => ({}));
    if (!resposta.ok) {
      mensagemContabilidade(dados.erro || "Não foi possível concluir.",
                            "erro");
      return null;
    }
    if (sucesso) mensagemContabilidade(sucesso, "sucesso");
    return dados;
  } catch (erro) {
    mensagemContabilidade(
      mensagemFalhaServidor(erro, "concluir a ação"), "erro");
    return null;
  }
}

async function carregarContabilidade() {
  if (!el("conta-competencia").value) {
    el("conta-competencia").value = competenciaConta();
  }
  const competencia = competenciaConta();
  try {
    const resposta = await chamarApi(
      `/api/contabilidade/carteira?competencia=${competencia}`, {}, 20000);
    if (!resposta.ok) return;
    const dados = await resposta.json();
    clientesContabeis = dados.carteira;
    const seletor = el("conta-cliente");
    const selecionado = seletor.value;
    seletor.innerHTML = "";
    for (const cliente of clientesContabeis) {
      const opcao = document.createElement("option");
      opcao.value = cliente.id;
      opcao.textContent = cliente.nome;
      seletor.appendChild(opcao);
    }
    if (selecionado) seletor.value = selecionado;
    el("conta-resumo").textContent =
      `${dados.resumo.clientes} cliente(s) na carteira · ` +
      `${dados.resumo.em_dia} em dia · ` +
      `${dados.resumo.com_pendencia} com pendência em ${competencia}.`;
    const lista = el("lista-carteira");
    lista.innerHTML = "";
    if (!clientesContabeis.length) {
      lista.appendChild(linhaHistorico(
        "Nenhum cliente cadastrado ainda. Adicione a primeira empresa " +
        "atendida abaixo."));
    }
    for (const cliente of clientesContabeis) {
      const estado = cliente.em_dia
        ? "em dia"
        : "pendências: " + cliente.pendencias.join("; ");
      lista.appendChild(linhaHistorico(
        `${cliente.nome} — ${estado}`));
    }
    await Promise.all([carregarObrigacoesTarefas(competencia),
                       carregarFechamento(competencia),
                       carregarHonorarios(competencia)]);
  } catch (erro) { /* painel complementar */ }
}

async function carregarObrigacoesTarefas(competencia) {
  const cliente = clienteContaSelecionado();
  const filtro = cliente ? `&cliente_id=${cliente.id}` : "";
  const [respObrigacoes, respTarefas] = await Promise.all([
    chamarApi(`/api/contabilidade/obrigacoes?competencia=${competencia}` +
              filtro, {}, 20000).catch(() => null),
    chamarApi(`/api/contabilidade/tarefas?abertas=0` +
              (cliente ? `&cliente_id=${cliente.id}` : ""), {}, 20000)
      .catch(() => null),
  ]);
  const listaObrigacoes = el("lista-obrigacoes");
  listaObrigacoes.innerHTML = "";
  if (respObrigacoes && respObrigacoes.ok) {
    const dados = await respObrigacoes.json();
    if (!dados.obrigacoes.length) {
      listaObrigacoes.appendChild(linhaHistorico(
        "Nenhuma obrigação nesta competência."));
    }
    for (const obrigacao of dados.obrigacoes) {
      const botoes = [];
      if (meuPapel !== "leitor" && obrigacao.status !== "concluida") {
        botoes.push({ rotulo: "Concluir", acao: async () => {
          await acaoContabilidade(
            `/api/contabilidade/obrigacoes/${obrigacao.id}`,
            { method: "PATCH",
              body: JSON.stringify({ status: "concluida" }) },
            "Obrigação concluída.");
          carregarContabilidade();
        } });
      }
      listaObrigacoes.appendChild(linhaHistorico(
        `${obrigacao.cliente_nome} · ${obrigacao.titulo} ` +
        `(${obrigacao.tipo}) — vence ${obrigacao.vencimento} · ` +
        obrigacao.situacao.replace("_", " "), botoes));
    }
  }
  const listaTarefas = el("lista-tarefas");
  listaTarefas.innerHTML = "";
  if (respTarefas && respTarefas.ok) {
    const dados = await respTarefas.json();
    const abertas = dados.tarefas.filter((t) => t.status === "aberta");
    if (!abertas.length) {
      listaTarefas.appendChild(linhaHistorico("Nenhuma tarefa aberta."));
    }
    for (const tarefa of abertas) {
      const botoes = [];
      if (meuPapel !== "leitor") {
        botoes.push({ rotulo: "Concluir", acao: async () => {
          await acaoContabilidade(
            `/api/contabilidade/tarefas/${tarefa.id}`,
            { method: "PATCH",
              body: JSON.stringify({ status: "concluida" }) },
            "Tarefa concluída.");
          carregarContabilidade();
        } });
      }
      listaTarefas.appendChild(linhaHistorico(
        `${tarefa.cliente_nome} · ${tarefa.titulo} — prazo ` +
        `${tarefa.prazo} · prioridade ${tarefa.prioridade}` +
        (tarefa.responsavel_nome ? ` · ${tarefa.responsavel_nome}` : "") +
        (tarefa.situacao === "atrasada" ? " · ATRASADA" : ""), botoes));
    }
  }
}

async function carregarFechamento(competencia) {
  const lista = el("lista-fechamento");
  lista.innerHTML = "";
  const cliente = clienteContaSelecionado();
  if (!cliente) {
    lista.appendChild(linhaHistorico(
      "Cadastre um cliente para acompanhar o fechamento."));
    return;
  }
  const resposta = await chamarApi(
    `/api/contabilidade/fechamento?cliente_id=${cliente.id}` +
    `&competencia=${competencia}`, {}, 20000).catch(() => null);
  if (!resposta || !resposta.ok) return;
  const fechamento = (await resposta.json()).fechamento;
  lista.appendChild(linhaHistorico(
    `${fechamento.cliente_nome} · ${competencia}: ` +
    `${fechamento.percentual}% fechado` +
    (fechamento.faltando.length
      ? ` — falta: ${fechamento.faltando.join(", ")}` : " — mês fechado!")));
  for (const item of fechamento.itens) {
    const botoes = [];
    if (item.origem === "manual" && meuPapel !== "leitor") {
      botoes.push({
        rotulo: item.concluido ? "Reabrir" : "Marcar concluído",
        acao: async () => {
          await acaoContabilidade("/api/contabilidade/fechamento", {
            method: "PUT",
            body: JSON.stringify({
              cliente_id: cliente.id, competencia,
              item: item.chave, concluido: !item.concluido }),
          }, "Fechamento atualizado.");
          carregarContabilidade();
        },
      });
    }
    lista.appendChild(linhaHistorico(
      `${item.concluido ? "✓" : "○"} ${item.rotulo}` +
      (item.detalhe ? ` — ${item.detalhe}` : ""), botoes));
  }
}

async function carregarHonorarios(competencia) {
  const lista = el("lista-honorarios");
  lista.innerHTML = "";
  const resposta = await chamarApi(
    `/api/contabilidade/honorarios?competencia=${competencia}`,
    {}, 20000).catch(() => null);
  if (!resposta || !resposta.ok) return;
  const dados = await resposta.json();
  const resumo = dados.resumo;
  el("honorarios-resumo").textContent =
    `Cobrado ${formatarValor(resumo.total_cobrado, "moeda")} · ` +
    `recebido ${formatarValor(resumo.total_recebido, "moeda")} · ` +
    `em aberto ${formatarValor(resumo.total_em_aberto, "moeda")} · ` +
    `atrasado ${formatarValor(resumo.total_atrasado, "moeda")} ` +
    `(${resumo.quantidade_atrasada} cobrança(s)).`;
  if (!dados.honorarios.length) {
    lista.appendChild(linhaHistorico(
      "Nenhuma cobrança nesta competência. Use o botão acima para " +
      "gerar a partir do honorário mensal de cada cliente."));
  }
  for (const honorario of dados.honorarios) {
    const botoes = [];
    if (meuPapel !== "leitor" && honorario.situacao !== "pago") {
      botoes.push({ rotulo: "Marcar pago", acao: async () => {
        await acaoContabilidade(
          `/api/contabilidade/honorarios/${honorario.id}`,
          { method: "PATCH", body: JSON.stringify({ pago: true }) },
          "Honorário marcado como pago.");
        carregarContabilidade();
      } });
    }
    lista.appendChild(linhaHistorico(
      `${honorario.cliente_nome} — ` +
      `${formatarValor(honorario.valor, "moeda")} · vence ` +
      `${honorario.vencimento} · ${honorario.situacao.replace("_", " ")}`,
      botoes));
  }
}

function configurarContabilidade() {
  el("btn-modelo-pronto").addEventListener("click", baixarModeloPronto);
  el("btn-conta-atualizar").addEventListener("click",
                                             carregarContabilidade);
  el("conta-competencia").addEventListener("change",
                                           carregarContabilidade);
  el("conta-cliente").addEventListener("change", carregarContabilidade);
  el("form-cliente-contabil").addEventListener("submit", async (evento) => {
    evento.preventDefault();
    const dados = await acaoContabilidade("/api/contabilidade/clientes", {
      method: "POST",
      body: JSON.stringify({
        nome: el("cliente-nome").value.trim(),
        regime: el("cliente-regime").value.trim(),
        honorario_mensal: Number(el("cliente-honorario").value || 0),
        dia_vencimento_honorario: Number(el("cliente-dia").value || 10),
        documentos_esperados: el("cliente-documentos").value.trim(),
      }),
    }, "Cliente adicionado à carteira.");
    if (dados) {
      el("cliente-nome").value = "";
      carregarContabilidade();
    }
  });
  el("form-documento").addEventListener("submit", async (evento) => {
    evento.preventDefault();
    const cliente = clienteContaSelecionado();
    if (!cliente) return;
    const dados = await acaoContabilidade("/api/contabilidade/documentos", {
      method: "POST",
      body: JSON.stringify({
        cliente_id: cliente.id, competencia: competenciaConta(),
        tipo_documento: el("documento-tipo").value.trim(),
      }),
    }, "Recebimento registrado.");
    if (dados) {
      el("documento-tipo").value = "";
      carregarContabilidade();
    }
  });
  el("form-obrigacao").addEventListener("submit", async (evento) => {
    evento.preventDefault();
    const cliente = clienteContaSelecionado();
    if (!cliente) return;
    const dados = await acaoContabilidade("/api/contabilidade/obrigacoes", {
      method: "POST",
      body: JSON.stringify({
        cliente_id: cliente.id, competencia: competenciaConta(),
        titulo: el("obrigacao-titulo").value.trim(),
        tipo: el("obrigacao-tipo").value,
        vencimento: el("obrigacao-vencimento").value,
      }),
    }, "Obrigação adicionada ao calendário.");
    if (dados) {
      el("obrigacao-titulo").value = "";
      carregarContabilidade();
    }
  });
  el("form-tarefa").addEventListener("submit", async (evento) => {
    evento.preventDefault();
    const cliente = clienteContaSelecionado();
    if (!cliente) return;
    const dados = await acaoContabilidade("/api/contabilidade/tarefas", {
      method: "POST",
      body: JSON.stringify({
        cliente_id: cliente.id,
        titulo: el("tarefa-titulo").value.trim(),
        prazo: el("tarefa-prazo").value,
        prioridade: el("tarefa-prioridade").value,
      }),
    }, "Tarefa criada para a equipe.");
    if (dados) {
      el("tarefa-titulo").value = "";
      carregarContabilidade();
    }
  });
  el("btn-honorarios-gerar").addEventListener("click", async () => {
    const dados = await acaoContabilidade(
      "/api/contabilidade/honorarios/gerar", {
        method: "POST",
        body: JSON.stringify({ competencia: competenciaConta() }),
      }, "Cobranças da competência geradas.");
    if (dados) carregarContabilidade();
  });
  el("btn-conta-relatorio").addEventListener("click", async () => {
    const cliente = clienteContaSelecionado();
    if (!cliente) {
      mensagemContabilidade("Cadastre um cliente primeiro.", "erro");
      return;
    }
    try {
      const resposta = await chamarApi(
        "/api/contabilidade/relatorio-cliente", {
          method: "POST",
          headers: cabecalhosCsrf({ "Content-Type": "application/json" }),
          body: JSON.stringify({
            cliente_id: cliente.id,
            competencia: competenciaConta(),
            resultado: ultimoResultado || undefined,
          }),
        }, 60000);
      if (!resposta.ok) {
        const dados = await resposta.json().catch(() => ({}));
        mensagemContabilidade(dados.erro || "Não foi possível gerar o PDF.",
                              "erro");
        return;
      }
      const arquivo = await resposta.blob();
      const endereco = URL.createObjectURL(arquivo);
      const link = document.createElement("a");
      link.href = endereco;
      link.download = `relatorio-${competenciaConta()}.pdf`;
      link.click();
      URL.revokeObjectURL(endereco);
      mensagemContabilidade("PDF do cliente baixado, pronto para enviar.",
                            "sucesso");
    } catch (erro) {
      mensagemContabilidade(
        mensagemFalhaServidor(erro, "gerar o PDF"), "erro");
    }
  });
}

configurarContabilidade();
