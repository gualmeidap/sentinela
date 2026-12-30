# Infraestrutura

O que sobe para a AWS, quanto custa e como remover.

**Estado em 08/09/2026, ambiente `publico`: tudo no ar.** As quatro pilhas
rodam de verdade na conta AWS — tabelas, coletor, API e página, confirmado com
invocação manual, leitura do DynamoDB e um teste de ponta a ponta no
navegador.

**[O painel](https://ajswegtqzqq75cxnsidkrk4jxy0qqzjt.lambda-url.us-east-1.on.aws/)**
é o link único. A API por baixo responde em
`https://44nv32cezgzqgenpffiwenvwua0yfaed.lambda-url.us-east-1.on.aws/`.

## Antes de qualquer coisa: o alerta de gastos

O maior risco deste projeto não é uma conta alta — é uma conta pequena que
ninguém percebe por seis meses. Configure o **AWS Budgets** antes de criar o
primeiro recurso:

1. Console da AWS → **Billing and Cost Management** → **Budgets**
2. *Create budget* → **Zero spend budget** (avisa no primeiro centavo)
3. E um segundo, de custo mensal com limite baixo (US$ 1, por exemplo)

Isso é feito por você, no console. Não faz parte destes arquivos.

## Publicar a instância pública sem digitar nada

```bash
python infra/publicar.py pagina       # monta, empacota, envia, atualiza e confere
EMAIL_DE_AVISO=<seu-email> python infra/publicar.py disjuntor
```

O `publicar.py` descobre sozinho o que antes era digitado: o número da conta
(que entra no nome do bucket), o endereço da API (que vai embutido no
`painel.js`) e o nome do arquivo novo no bucket. **Não há segredo nisso:** a
"chave" do deploy (`ChaveDoCodigo`) é só o *nome* do arquivo no bucket, com data
e hora, porque o CloudFormation só troca o código da Lambda quando esse nome
muda. Nenhuma chave de API, de leitura ou de aplicação passa por ali. No fim, ele
baixa o `painel.js` que está no ar e compara com o que acabou de montar, porque
"o deploy terminou" não prova que a página mudou. Só a instância pública, de
propósito: a privada tem chaves e um perfil próprios.

## O que cada pilha cria

| Arquivo | Cria | Por que separado |
|---|---|---|
| `tabelas.yaml` | As duas tabelas do DynamoDB | Os dados sobrevivem à recriação das outras pilhas |
| `coletor.yaml` | Lambda, papel IAM, grupo de log e o agendamento de 5 em 5 min | Pode ser derrubado e recriado sem perder histórico |
| `api.yaml` | Lambda da API, papel IAM, grupo de log e o endereço público (Function URL) | Mesmo motivo: reimplantar a API não deve apagar dado nenhum |
| `pagina.yaml` | Lambda da página, papel IAM, grupo de log e outro endereço público | Não depende de tabela nenhuma — só serve arquivo |
| `disjuntor.yaml` | Cinco alarmes do CloudWatch, um tópico SNS (e-mail) e uma Lambda que desliga a API e a página | Só a instância pública; pode ser removida sem afetar nada (ver "O disjuntor") |

As pilhas de coletor e API **dependem** da de tabelas: importam os nomes e
ARNs de lá. A página não depende de nenhuma outra pilha diretamente — ela só
precisa *saber* o endereço da API, e isso é resolvido em tempo de
empacotamento, não de infraestrutura (ver `infra/preparar_pagina.py`).

## Por que a API também é Lambda, e não EC2

O briefing original previa a API numa instância EC2. Mudou depois de revisar
com o Gustavo: **EC2 só é gratuita nos primeiros 12 meses da conta**, contados
da criação da conta — não do uso. Essa conta AWS já existe há mais tempo que
isso, e confirmar a data exata exigiria mais uma permissão de leitura só para
essa checagem. Dado que o objetivo declarado é nunca pagar nada, não valeu a
pena arriscar.

A solução: a mesma arquitetura Always Free que já valida o coletor. O
código Spring Boot **não mudou uma linha** — quem torna isso possível é o
[AWS Lambda Web Adapter](https://github.com/awslabs/aws-lambda-web-adapter),
mantido pela AWS. É uma extensão que roda ao lado da aplicação: recebe cada
invocação da Lambda, encaminha como uma requisição HTTP comum para
`http://localhost:8080` (a mesma porta de sempre), e devolve a resposta. A
aplicação não sabe que está numa Lambda.

O único arquivo novo é um `run.sh` de duas linhas que dá `java -jar` no mesmo
jar que já roda local. Ver `infra/empacotar_api.py`.

**Function URL, não API Gateway.** API Gateway nunca teve Always Free — só um
nível gratuito de 12 meses, hoje descontinuado para contas novas. Function URL
não é um serviço separado: é só um endereço HTTPS direto para a Lambda,
cobrado como a própria invocação — ou seja, dentro do Always Free de novo.

## Por que a página também é Lambda, e não S3 + CloudFront

Mesma investigação, resultado parecido. Verificado direto nas páginas oficiais
de preço antes de decidir, e não por memória:

- **S3 não tem Always Free** — só os 12 meses da conta, iguais aos da EC2. O
  custo real seria minúsculo (a página inteira tem menos de 30 KB), mas não
  seria *garantido* zero.
- **CloudFront tem Always Free de verdade** — 1 TB de saída e 10 milhões de
  requisições por mês, para sempre, independente da idade da conta. Mas
  normalmente precisa de uma origem, e essa origem costuma ser o próprio S3
  que acabou de ser descartado.

A saída: a mesma arquitetura Always Free, de novo. Só que esta Lambda **não**
usa o AWS Lambda Web Adapter que a API usa — não há Spring Boot nenhum para
adaptar. É um handler nativo (`com.sentinela.pagina.ManipuladorDaPagina::handleRequest`),
sem processo externo, sem adaptador, sem servidor HTTP embutido: os três
arquivos da página (`index.html`, `estilo.css`, `painel.js`) ficam empacotados
como recursos dentro do próprio jar, e o handler decide qual devolver a partir
do `rawPath` da requisição. Nenhuma dependência de execução além de
`aws-lambda-java-core` — nem o AWS SDK, já que esta função nunca fala com
DynamoDB nem com nenhum outro serviço.

O cold start é uma fração do da API: não há JVM de framework para subir, só
uma classe e um `Map`.

## Custo estimado

Com 3 alvos verificados a cada 5 minutos e uso ocasional do painel:

| Serviço | Uso mensal | Nível gratuito | Custo |
|---|---|---|---|
| Lambda (coletor) — invocações | ~8.640 | 1.000.000 | US$ 0 |
| Lambda (coletor) — computação | ~4.300 GB-s | 400.000 GB-s | US$ 0 |
| Lambda (API) — invocações | algumas centenas a poucos milhares | 1.000.000 | US$ 0 |
| Lambda (API) — computação | folga larga mesmo em 1 GB de memória | 400.000 GB-s | US$ 0 |
| Lambda (página) — invocações | 1 por visita + 2 por arquivo estático | 1.000.000 | US$ 0 |
| Lambda (página) — computação | cold start em milissegundos, 256 MB | 400.000 GB-s | US$ 0 |
| DynamoDB — capacidade | 10 de leitura, 10 de escrita | 25 e 25 | US$ 0 |
| DynamoDB — armazenamento | poucos MB | 25 GB | US$ 0 |
| EventBridge — regra agendada | 8.640 disparos | ilimitado | US$ 0 |
| CloudWatch Logs | poucos MB | 5 GB | US$ 0 |
| S3 — jars/zips do deploy | ~30 MB | 5 GB (12 meses) | ~US$ 0 |
| CloudWatch — alarmes do disjuntor | 5 | 10 alarmes | US$ 0 |
| SNS — e-mail do disjuntor | só quando desarma | 1.000 notificações | US$ 0 |
| Lambda (disjuntor) | só quando desarma | 1.000.000 | US$ 0 |

**Total esperado: US$ 0/mês, para sempre** — nada aqui depende da idade da
conta. O uso fica uma ou duas ordens de grandeza abaixo de cada limite.

Uma ressalva sobre o S3 da tabela: ele não some do projeto, só deixa de
**hospedar a página**. Ainda é usado como um repositório temporário — o lugar
de onde o CloudFormation lê o `.jar`/`.zip` na hora de criar cada Lambda. Isso
não é Always Free, mas o volume (~30 MB, parado a maior parte do tempo)
custaria uma fração de centavo por mês mesmo fora de qualquer nível gratuito —
diferente de hospedar algo que o público acessa direto, que é o uso que o
combinado deste projeto evita.

Coisas que mudariam essa conta:

- **Muitos alvos no coletor.** A capacidade de escrita provisionada é 5/s por
  tabela. Cada alvo é uma escrita a cada 5 minutos; caberiam centenas antes de
  apertar.
- **Painel deixado aberto.** `painel.js` atualiza a cada 30s; cada ciclo
  dispara 7 requisições (sistemas + disponibilidade + eventos, por sistema).
  Uma aba esquecida aberta o mês inteiro gastaria de 300 mil a 600 mil das
  1.000.000 gratuitas, então duas ou três já estourariam. Por isso a página
  **para de se atualizar quando a aba vai para segundo plano e quando ninguém
  mexe nela por 10 minutos**, e qualquer movimento a retoma na hora
  (`web/painel.test.mjs`). O pior caso por aba esquecida fica em ~150
  chamadas, e não em centenas de milhares. Isso vale também para quem abre o
  painel privado pelo `ver_painel_privado.py`, que serve a mesma página.

## O disjuntor

O link da demonstração é público e sem login, e a AWS **não para** de atender
quando o plano gratuito acaba: ela cobra. Não existe "pare no limite" na AWS;
existem alarmes e a possibilidade de um programa reagir a eles. O
`disjuntor.yaml` liga os dois:

```
CloudWatch conta as chamadas → alarme dispara → tópico SNS
      ├─→ e-mail para você
      └─→ Lambda "disjuntor": põe a concorrência reservada da API e da página em 0
```

Concorrência reservada 0 é o botão de desligar da Lambda: toda chamada nova
recebe erro 429 na hora e **não é cobrada**, porque nem chega a executar. Os
dados no DynamoDB não são tocados.

**Os e-mails que chegam**, todos para o endereço informado no deploy:

| Quando | Assunto | O que significa |
|---|---|---|
| Um alarme de volume dispara | `ALARM: "sentinela-publico-api-rajada"...` | A AWS avisa que o limite foi passado (texto padrão do CloudWatch) |
| Logo depois do corte | `Sentinela: demonstracao DESLIGADA pelo disjuntor` | O disjuntor **confirma que desligou** e traz os dois comandos para religar |
| O próprio disjuntor dá erro | `ALARM: "sentinela-publico-disjuntor-falhou"...` | A proteção falhou (permissão, erro de código): o volume pode estar passando sem corte, investigue |

Só os quatro alarmes de volume desligam (lista `ALARMES` da função). O de falha
do disjuntor só avisa, e os avisos que o disjuntor publica no próprio tópico
passam por ele sem efeito (há teste para cada um).

Há dois alarmes de volume por função, porque há dois jeitos de estourar:

| Alarme | Dispara quando | Protege contra |
|---|---|---|
| rajada | API > 600 chamadas em 5 min (≈ 8 pessoas olhando ao mesmo tempo) ou página > 300 | alguém martelando o link |
| sustentado | API > 1.500 chamadas em 1 hora (1 milhão ÷ 720 horas) ou página > 600 | abas abertas hora após hora |

Os limites são parâmetros do template. **O teto da conta ajuda, mas não
basta:** esta conta só roda 10 execuções simultâneas (confirmado com
`aws lambda get-account-settings`), o que limita o estrago de um pico, mas não
impede um gasto pequeno e constante. Um teto positivo por função ("no máximo 2
simultâneas") não foi usado porque a AWS exige uma folga mínima de execuções
sem reserva, e com um teto de 10 a conta quase não tem folga; reservar 0 não a
reduz, e é o que o disjuntor faz.

Para subir (o e-mail é digitado na hora, nunca fica no repositório):

```bash
aws cloudformation deploy --template-file infra/disjuntor.yaml \
  --stack-name sentinela-publico-disjuntor --capabilities CAPABILITY_NAMED_IAM \
  --parameter-overrides Ambiente=publico EmailDeAviso=<seu-email>
```

A AWS manda uma mensagem pedindo para confirmar o e-mail; sem confirmar, o
aviso não chega (o disjuntor desarma do mesmo jeito).

### Testar de ponta a ponta

Um disjuntor que nunca foi desarmado é uma promessa, não uma garantia. Depois
de subir a pilha (e de confirmar o e-mail), force o alarme sem precisar de
tráfego nenhum:

```bash
aws cloudwatch set-alarm-state --alarm-name sentinela-publico-api-rajada \
  --state-value ALARM --state-reason "teste do disjuntor"
```

Em alguns segundos: o e-mail chega, `aws lambda get-function-concurrency
--function-name sentinela-publico-pagina` mostra `0` e o link devolve
`Rate Exceeded`. Aí religue (abaixo). Se o `0` não aparecer, olhe
`aws logs tail /aws/lambda/sentinela-publico-disjuntor`.

### Religar a demonstração

Desarmado, o link devolve `Rate Exceeded` (429). Descubra primeiro o que causou
o volume (`aws logs tail /aws/lambda/sentinela-publico-api`), e então:

```bash
aws lambda delete-function-concurrency --function-name sentinela-publico-api
aws lambda delete-function-concurrency --function-name sentinela-publico-pagina
```

Para conferir se está ligado ou desligado, `aws lambda get-function-concurrency`
com o mesmo nome: devolve `{}` se está ligado e `ReservedConcurrentExecutions: 0`
se está desligado.

**Fora do escopo, de propósito:** a instância privada. Lá a API recebe eventos
de sistemas reais, e desligá-la faria esses eventos serem perdidos. O endereço
dela é secreto e exige chave, o que já a protege de quem não o conhece.
- **Retenção de log.** Fixada em 7 dias nos dois templates. Se a Lambda criar o
  grupo sozinha, a retenção é *infinita* e o armazenamento cresce para sempre.

## Decisões que valem revisar

### Do coletor

**Permissão mínima no IAM.** O papel do coletor concede apenas `PutItem` e
`BatchWriteItem`, apenas na tabela de verificações. Sem leitura, sem `DeleteItem`
e sem `Resource: "*"`. Se a função for comprometida, o alcance dela para aí.

**A lista de alvos entra na hora do deploy.** É o parâmetro `Alvos`, marcado com
`NoEcho` para não aparecer no console nem nos eventos da pilha. Numa instância
privada ela carrega URL interna, e por isso não tem valor padrão nem aparece em
arquivo versionado.

### Da API

**Permissão dividida por operação, não por tabela.** O papel da API só tem
`Query` na tabela de verificações (ela nunca escreve lá — quem grava é o
coletor) e `Query` + `PutItem` na de eventos (lê e recebe `POST /eventos`).
Reflete exatamente o que `RepositorioDeVerificacoesDynamo` e
`RepositorioDeEventosDynamo` chamam no código, nem uma permissão a mais.

**CORS resolvido só num lugar.** A `AWS::Lambda::Url` não declara bloco `Cors`
— quem trata isso é a própria aplicação Spring (`ConfiguracaoCors.java`, já
testado). Configurar CORS nos dois lugares faria o navegador ver dois valores
de `Access-Control-Allow-Origin` na mesma resposta e recusar por inconsistência.

**Sem permissão de criar tabela.** `SENTINELA_DYNAMO_CRIAR_TABELAS` fica de
fora das variáveis de ambiente da API, e o papel IAM não inclui `CreateTable`.
As tabelas já existem, criadas pela pilha de tabelas — a API só lê e grava
item, nunca administra schema.

**Partida a frio medida na AWS de verdade, não estimada.** Primeiro deploy:
`Started SentinelaApiApplication in 8.229 seconds`. Isso passou dos ~9,8s de
inicialização com CPU extra que a Lambda oferece antes de cobrar tempo normal
(`Init Duration: 9838.68 ms` no log), e `AWS_LWA_ASYNC_INIT` funcionou
exatamente como documentado: em vez de reiniciar a função do zero, empurrou o
resto da espera para a primeira invocação (`Billed Duration: 10616 ms` nela),
dentro do `Timeout` de 30s configurado. As invocações seguintes, com a função
já quente, vieram em milissegundos: 15 ms, 126 ms, 4 ms. Na prática: a
primeira visita ao painel depois de um período ocioso demora alguns segundos
a mais; visitas seguintes são rápidas.

### Da página

**Sem SDK da AWS, sem chamada de rede nenhuma.** A única dependência de
execução é `aws-lambda-java-core` — a interface do handler, nada mais. Não há
DynamoDB, não há nenhum outro serviço envolvido; a resposta inteira já está
dentro do jar antes da primeira requisição chegar.

**Sem CORS configurado.** A página nunca faz requisição *para si mesma* de
outra origem — carregar o próprio HTML/CSS/JS é sempre same-origin. Quem
precisa de CORS é o `fetch()` dentro de `painel.js` chamando a API, e isso já
é resolvido do lado da API.

**Menor papel IAM do projeto.** Só `logs:CreateLogStream` e `logs:PutLogEvents`
na própria função. Nada de leitura, nada de escrita em nenhum outro recurso.

### Comuns às três

**Nenhuma chave de acesso.** As Lambdas recebem credenciais temporárias pelo
papel IAM, que giram sozinhas. Não há `AWS_ACCESS_KEY_ID` em lugar nenhum do
código, do template ou da configuração.

**ARM em vez de x86.** As Lambdas em Graviton custam cerca de 20% menos pelo
mesmo trabalho, e o código Java roda igual nas duas arquiteturas.

**Memória proporcional ao trabalho, não um valor fixo.** Na Lambda, memória e
CPU andam juntas, e a cobrança é por gigabyte-segundo — dobrar a memória de uma
função que termina na metade do tempo custa o mesmo. A página usa 256 MB (o
mínimo realista: só leitura de recurso e devolução de texto); o coletor usa
512 MB; a API usa 1024 MB, porque subir um contexto Spring inteiro processa
muito mais classe do que as outras duas, e é exatamente nesse momento que
alguém está esperando a tela carregar.

**`DeletionPolicy: Delete` nas tabelas.** Remover a pilha remove os dados. É
deliberado: o risco real aqui é recurso esquecido gerando custo, e "apaga tudo"
protege mais que "deixa órfão". Numa instância com dado que importe, troque para
`Retain`.

## Roteiro

Requer o [AWS CLI](https://aws.amazon.com/cli/) configurado (`aws configure`)
e Python 3 — usado para empacotar o zip da API com a permissão de execução
certa no `run.sh` (ver o comentário em `infra/empacotar_api.py` sobre por que
o `zip` comum do Windows não serve para isso) e para preparar os recursos da
página (`infra/preparar_pagina.py`).

```bash
./infra/implantar.sh
```

O script não faz nada sozinho: ele imprime cada comando e pede confirmação antes
de executar. Leia antes de rodar.

A ordem importa: a API é publicada **antes** da página, porque a página
precisa saber o endereço real da API para embutir em `painel.js` no momento do
empacotamento. Depois que a página existe, o script faz uma segunda
atualização da pilha da API, agora liberando por CORS a origem da própria
página — sem isso, o navegador recusaria as respostas por causa da regra em
`ConfiguracaoCors.java`.

## Como remover tudo

Na ordem inversa — página, API e coletor primeiro, porque as duas últimas
dependem das tabelas:

```bash
aws cloudformation delete-stack --stack-name sentinela-publico-pagina
aws cloudformation delete-stack --stack-name sentinela-publico-api
aws cloudformation delete-stack --stack-name sentinela-publico-coletor
aws cloudformation delete-stack --stack-name sentinela-publico-tabelas
```

Isso apaga as funções, o agendamento, os papéis IAM, os logs e as tabelas.
Sobra apenas o bucket com o código, que precisa ser esvaziado antes de removido:

```bash
aws s3 rm s3://sentinela-publico-codigo-<sua-conta> --recursive
aws s3 rb s3://sentinela-publico-codigo-<sua-conta>
```

Depois de remover, confirme que não sobrou nada cobrando:

```bash
aws cloudformation list-stacks --stack-status-filter CREATE_COMPLETE UPDATE_COMPLETE
```

## Eventos de exemplo (só na instância pública)

```bash
python infra/publicar.py demo
```

Cria a pilha `sentinela-publico-publicador-demo`: uma Lambda em Python que, a
cada 30 minutos, envia de 1 a 3 eventos inventados pelo `POST /eventos`. O
comando também troca a chave da aplicação de exemplo por uma aleatória, porque
o padrão do `application.yml` é público. Rodar de novo troca a chave outra vez.

Para remover:

```bash
aws cloudformation delete-stack --stack-name sentinela-publico-publicador-demo
```
