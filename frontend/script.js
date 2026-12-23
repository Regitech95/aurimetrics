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

  try {
    const resposta = await chamarApi("/api/processar", {
      method: "POST",
      body: formulario,
    }, 120000);
    const dados = await resposta.json().catch(() => ({}));
    if (!resposta.ok) {
      mostrarMensagem(dados.erro || "Não foi possível processar a planilha.", "erro");
      return;
    }
    mostrarMensagem("Dashboard gerado com sucesso.", "sucesso");
    desenharDashboard(dados);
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
      headers: { "Content-Type": "application/json" },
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

configurarEnvio();
carregarModelos();
