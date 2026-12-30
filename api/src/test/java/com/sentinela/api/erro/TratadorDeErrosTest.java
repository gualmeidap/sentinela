package com.sentinela.api.erro;

import static org.assertj.core.api.Assertions.assertThat;

import ch.qos.logback.classic.Level;
import ch.qos.logback.classic.Logger;
import ch.qos.logback.classic.spi.ILoggingEvent;
import ch.qos.logback.core.read.ListAppender;
import java.util.List;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.slf4j.LoggerFactory;

/**
 * As recusas de autenticacao precisam deixar rastro no log, porque o 401 e o
 * 403 sao o unico sinal de que um publicador esta mandando coisa errada, e do
 * lado do cliente nao ha como saber. O rastro leva o codigo da recusa e nada
 * que tenha vindo da requisicao.
 */
class TratadorDeErrosTest {

    private final TratadorDeErros tratador = new TratadorDeErros();
    private final Logger logger = (Logger) LoggerFactory.getLogger(TratadorDeErros.class);
    private ListAppender<ILoggingEvent> registros;

    @BeforeEach
    void capturarLog() {
        registros = new ListAppender<>();
        registros.start();
        logger.addAppender(registros);
    }

    @AfterEach
    void soltarLog() {
        logger.detachAppender(registros);
    }

    @Test
    @DisplayName("chave de aplicacao invalida registra o codigo da recusa")
    void chaveInvalidaVaiParaOLog() {
        tratador.chaveInvalida(new ChaveInvalida());

        assertThat(mensagens()).containsExactly("publicacao recusada: codigo=chave_invalida");
        assertThat(registros.list.get(0).getLevel()).isEqualTo(Level.WARN);
    }

    @Test
    @DisplayName("chave de leitura invalida registra o codigo da recusa")
    void leituraRecusadaVaiParaOLog() {
        tratador.leituraNaoAutorizada(new LeituraNaoAutorizada());

        assertThat(mensagens()).containsExactly("leitura recusada: codigo=chave_de_leitura_invalida");
    }

    @Test
    @DisplayName("publicacao para outro sistema registra de quem e a chave, e so isso")
    void publicacaoNaoAutorizadaRegistraODonoDaChave() {
        tratador.publicacaoNaoAutorizada(new PublicacaoNaoAutorizada("portal-servicos"));

        assertThat(mensagens()).containsExactly(
                "publicacao recusada: codigo=publicacao_nao_autorizada sistemaDaChave=portal-servicos");
    }

    private List<String> mensagens() {
        return registros.list.stream().map(ILoggingEvent::getFormattedMessage).toList();
    }
}
