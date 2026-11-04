package com.sentinela.api.erro;

/**
 * A chave e valida, mas o evento diz respeito a outro sistema. Vira 403.
 *
 * Uma chave publica pelo seu proprio sistema e por mais nenhum. Sem esta regra,
 * uma aplicacao comprometida poderia forjar eventos em nome das outras e o
 * painel inteiro deixaria de ser confiavel.
 *
 * Guarda o id do sistema dono da chave, que vem da configuracao e nao da
 * requisicao, para o log dizer de quem era a chave sem registrar o que o
 * cliente mandou.
 */
public class PublicacaoNaoAutorizada extends RuntimeException {

    private final String sistemaDaChave;

    public PublicacaoNaoAutorizada(String sistemaDaChave) {
        super("a chave apresentada nao publica para o sistema informado");
        this.sistemaDaChave = sistemaDaChave;
    }

    public String sistemaDaChave() {
        return sistemaDaChave;
    }
}
