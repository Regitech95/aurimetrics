// Página de vendas do Aurimetrics.
//
// O botão de cada plano leva ao cadastro do portal já com o plano
// escolhido, onde começa o teste grátis de 7 dias. A cobrança mensal
// só liga quando houver plataforma de pagamento escolhida: nesse
// momento, preencha URL_PAGAMENTO com o endereço de checkout da
// plataforma (ou ligue o provedor no backend, em assinaturas.py) —
// até lá, nenhum link de pagamento falso é mostrado ao cliente.
const URL_PAGAMENTO = "";
const PORTAL = "../";

document.querySelectorAll(".btn-assinar").forEach((botao) => {
  botao.addEventListener("click", () => {
    const plano = botao.dataset.plano;
    if (URL_PAGAMENTO) {
      window.location.href =
        `${URL_PAGAMENTO}${URL_PAGAMENTO.includes("?") ? "&" : "?"}plano=${plano}`;
      return;
    }
    const mensagem = document.getElementById("mensagem-assinatura");
    mensagem.textContent =
      "Levando você ao cadastro: o teste grátis de 7 dias começa " +
      "agora e nada é cobrado sem você assinar.";
    window.location.href = `${PORTAL}?plano=${plano}`;
  });
});
